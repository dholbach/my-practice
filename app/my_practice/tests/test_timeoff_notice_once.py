"""A time-off email reaches each client once, however often the form is sent."""

import threading
from datetime import date, timedelta
from unittest.mock import patch

from django.core import mail
from django.db import transaction
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from ..models import Client, TimeOff, TimeOffNotice
from ..utils.timeoff_helpers import record_notice
from .race_helpers import RaceTestCase
from .test_helpers import create_test_client, create_test_practice, create_test_user

SEND = "django.core.mail.backends.locmem.EmailBackend.send_messages"


class NoticeRows:
    def create_rows(self):
        self.practice = create_test_practice(name="Notice", slug="notice-once")
        self.time_off = TimeOff.objects.create(
            title="Urlaub", start_date=date(2027, 7, 1), end_date=date(2027, 7, 14)
        )
        self.clients = [create_test_client(self.practice, code) for code in ("AA", "BB", "CC")]


@override_settings(EMAIL_BULK_PAUSE_SECONDS=0)
class NoticeSentOnceTest(NoticeRows, TestCase):
    def setUp(self):
        self.create_rows()
        create_test_user(self.practice, username="notice", password="testpass123")
        self.client.login(username="notice", password="testpass123")
        self.url = reverse("timeoff_notify")

    def open_page(self, *time_offs):
        ids = [t.pk for t in time_offs or (self.time_off,)]
        return self.client.get(self.url, {"ids": ids})

    def form_data(self, page, clients=None):
        """What the browser sends for the page as it was opened."""
        return {
            "ids": [t.pk for t in page.context["time_offs"]],
            "opened_at": page.context["form"]["opened_at"].value(),
            "recipients": [c.pk for c in (self.clients if clients is None else clients)],
            "subject_de": "Praxis geschlossen",
            "body_de": "{salutation}",
            "subject_en": "Practice closed",
            "body_en": "{salutation}",
        }

    def send(self, page, clients=None):
        return self.client.post(self.url, self.form_data(page, clients), follow=True)

    def texts(self, response):
        return [str(m) for m in response.context["messages"]]

    def recipients(self):
        return [m.to[0][:2].upper() for m in mail.outbox]

    def test_the_same_page_sent_twice_mails_everyone_once(self):
        page = self.open_page()
        self.send(page)
        response = self.send(page)

        self.assertEqual(self.recipients(), ["AA", "BB", "CC"])
        (text,) = self.texts(response)
        self.assertIn("AA, BB, CC", text)

    def test_sending_again_after_an_interruption_reaches_only_the_rest(self):
        page = self.open_page()
        sent = []

        def dies_at_the_second(backend, messages):
            if sent:
                raise SystemExit  # the worker is killed
            sent.append(messages[0].to[0])
            return 1

        with (
            patch(SEND, autospec=True, side_effect=dies_at_the_second),
            self.assertRaises(SystemExit),
        ):
            self.send(page)
        self.assertEqual(sent, ["aa@example.com"])

        self.send(page)

        self.assertEqual(self.recipients(), ["BB", "CC"])

    def test_a_failed_mail_is_tried_again(self):
        page = self.open_page()
        with patch(SEND, return_value=0):
            self.send(page, self.clients[:1])
        self.send(page, self.clients[:1])
        self.assertEqual(self.recipients(), ["AA"])

    def test_the_page_shows_who_was_told_and_leaves_them_unticked(self):
        self.send(self.open_page(), self.clients[:1])

        page = self.open_page()

        self.assertEqual(
            page.context["checked_ids"], {str(client.pk) for client in self.clients[1:]}
        )
        self.assertContains(page, "data-told-on", count=1)
        self.assertContains(page, timezone.localdate().strftime("%d.%m.%Y"))

    def test_ticking_a_told_client_on_a_new_page_mails_them_again(self):
        self.send(self.open_page(), self.clients[:1])
        again = self.open_page()
        self.send(again, self.clients[:1])
        self.send(again, self.clients[:1])
        self.assertEqual(self.recipients(), ["AA", "AA"])

    def test_new_dates_are_news(self):
        self.send(self.open_page())
        self.time_off.end_date += timedelta(days=7)
        self.time_off.save()

        page = self.open_page()

        self.assertEqual(len(page.context["checked_ids"]), 3)
        self.assertNotContains(page, "data-told-on")

    def test_a_second_period_in_the_same_mail_is_news(self):
        other = TimeOff.objects.create(
            title="Weihnachten", start_date=date(2027, 12, 20), end_date=date(2027, 12, 31)
        )
        self.send(self.open_page())
        self.assertEqual(len(self.open_page(self.time_off, other).context["checked_ids"]), 3)

    def test_without_the_time_the_page_was_opened_nobody_is_told_twice(self):
        page = self.open_page()
        self.send(page)
        for opened_at in ("", "nonsense", "nan"):
            with self.subTest(opened_at=opened_at):
                self.client.post(self.url, self.form_data(page) | {"opened_at": opened_at})
                self.assertEqual(len(mail.outbox), 3)

    def test_a_form_shown_again_with_an_error_still_knows_when_it_was_opened(self):
        page = self.open_page()
        broken = self.client.post(self.url, self.form_data(page) | {"subject_de": ""})
        self.assertEqual(broken.status_code, 200)
        self.assertEqual(
            str(broken.context["form"]["opened_at"].value()),
            str(page.context["form"]["opened_at"].value()),
        )

    def test_deleting_the_client_or_the_time_off_deletes_the_record(self):
        self.send(self.open_page())
        Client.objects.get(pk=self.clients[0].pk).delete()
        self.assertEqual(TimeOffNotice.objects.count(), 2)
        self.time_off.delete()
        self.assertEqual(TimeOffNotice.objects.count(), 0)


class ConcurrentNoticeTest(NoticeRows, RaceTestCase):
    """With two workers, a double click runs both requests at the same time."""

    def setUp(self):
        self.create_rows()
        self.addCleanup(self.time_off.delete)

    def test_two_sends_at_once_claim_a_client_once(self):
        client, opened_at = self.clients[0], timezone.now().timestamp()
        claimed = []
        lock = threading.Lock()

        def claim():
            with transaction.atomic():
                result = record_notice(client, [self.time_off], opened_at)
            with lock:
                claimed.append(result)

        self.assertIsNone(self.race(client, competing=claim, action=claim))
        self.assertEqual(claimed, [True, False])
