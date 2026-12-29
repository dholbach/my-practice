"""
Tests for a client's preferred contact channel and permission to use email (#973).
"""

from datetime import date, timedelta

from django.core import mail
from django.db import connection
from django.test import Client as TestClient
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from ..forms import ClientIntakeForm
from ..models import Client, Invoice, TimeOff
from .test_helpers import (
    create_test_client,
    create_test_invoice,
    create_test_practice,
    create_test_user,
    select_practice,
)

OTHER_CHANNEL = 'data-email-concern="other_channel"'
NO_CONSENT = 'data-email-concern="no_consent"'


class ContactPermissionTestCase(TestCase):
    """A practice with one client that has an email address and nothing recorded."""

    def setUp(self):
        self.practice = create_test_practice(
            name="Test Practice", slug="contact-permission", email="practice@test.com"
        )
        create_test_user(self.practice, username="contactuser", password="12345")
        self.browser = TestClient()
        self.browser.login(username="contactuser", password="12345")
        select_practice(self.browser, self.practice)
        self.person = create_test_client(self.practice, "DE")

    def record(self, **fields) -> None:
        Client.objects.filter(pk=self.person.pk).update(**fields)
        self.person.refresh_from_db()


class EmailConcernTest(ContactPermissionTestCase):
    """Client.email_concern: why email may not be the right way to reach a client."""

    def test_nothing_recorded_counts_as_no_consent(self):
        self.assertEqual(self.person.email_concern, Client.EmailConcern.NO_CONSENT)

    def test_consent_settles_it_with_or_without_a_preferred_channel(self):
        self.record(email_consent_date=date(2026, 1, 5))
        self.assertIsNone(self.person.email_concern)
        self.record(contact_channel=Client.ContactChannel.EMAIL)
        self.assertIsNone(self.person.email_concern)

    def test_preferring_email_is_not_yet_consent(self):
        self.record(contact_channel=Client.ContactChannel.EMAIL)
        self.assertEqual(self.person.email_concern, Client.EmailConcern.NO_CONSENT)

    def test_another_channel_wins_over_consent(self):
        self.record(
            contact_channel=Client.ContactChannel.ITS_COMPLICATED,
            email_consent_date=date(2026, 1, 5),
        )
        self.assertEqual(self.person.email_concern, Client.EmailConcern.OTHER_CHANNEL)

    def test_company_counterparties_are_not_asked(self):
        self.practice.allows_free_form_items = True
        self.practice.save()
        self.person.refresh_from_db()
        self.assertIsNone(self.person.email_concern)


class ClientFormTest(ContactPermissionTestCase):
    """The client form records both answers."""

    def test_edit_page_saves_channel_and_consent_date(self):
        url = reverse("client_edit", kwargs={"pk": self.person.pk})
        form = self.browser.get(url).context["form"]
        data = {name: form[name].value() for name in form.fields}
        data = {k: v for k, v in data.items() if v not in (None, False)}
        data |= {"contact_channel": "its_complicated", "email_consent_date": "2026-01-05"}

        self.assertEqual(self.browser.post(url, data).status_code, 302)

        self.person.refresh_from_db()
        self.assertEqual(self.person.contact_channel, Client.ContactChannel.ITS_COMPLICATED)
        self.assertEqual(self.person.email_consent_date, date(2026, 1, 5))

    def test_consent_date_cannot_be_in_the_future(self):
        form = ClientIntakeForm(
            {"email_consent_date": (date.today() + timedelta(days=2)).isoformat()},
            instance=self.person,
        )
        self.assertIn("email_consent_date", form.errors)

    def test_detail_page_shows_both(self):
        self.record(
            contact_channel=Client.ContactChannel.ITS_COMPLICATED,
            email_consent_date=date(2026, 1, 5),
        )
        response = self.browser.get(reverse("client_detail", kwargs={"pk": self.person.pk}))
        self.assertContains(response, "It&#x27;s Complicated")
        self.assertContains(response, "05.01.2026")


class SendPageWarningTest(ContactPermissionTestCase):
    """The pages that email one client warn, and still send."""

    def client_page(self) -> str:
        return reverse("send_cancellation_email", kwargs={"pk": self.person.pk})

    def test_warns_until_consent_is_recorded(self):
        self.assertContains(self.browser.get(self.client_page()), NO_CONSENT)
        self.record(email_consent_date=date(2026, 1, 5))
        self.assertNotContains(self.browser.get(self.client_page()), "data-email-concern")

    def test_names_the_preferred_channel(self):
        self.record(contact_channel=Client.ContactChannel.PHONE)
        self.assertContains(self.browser.get(self.client_page()), OTHER_CHANNEL)

    def test_every_client_email_page_carries_the_warning(self):
        create_test_invoice(self.person, status=Invoice.Status.SENT)
        for name in ("send_intake_form_email", "send_contract_email", "send_payment_reminder"):
            with self.subTest(name):
                url = reverse(name, kwargs={"pk": self.person.pk})
                self.assertContains(self.browser.get(url), NO_CONSENT)

    def test_the_invoice_page_carries_the_warning(self):
        invoice = create_test_invoice(self.person)
        url = reverse("send_invoice_email", kwargs={"invoice_id": invoice.pk})
        self.assertContains(self.browser.get(url), NO_CONSENT)

    def test_the_warning_does_not_block_sending(self):
        self.browser.post(
            self.client_page(),
            {"recipient": self.person.email, "subject": "Absage", "body": "Text"},
        )
        self.assertEqual(len(mail.outbox), 1)


class TimeOffNoticeTest(ContactPermissionTestCase):
    """The bulk notice leaves out clients who prefer another channel, visibly."""

    def setUp(self):
        super().setUp()
        self.time_off = TimeOff.objects.create(
            title="Sommerurlaub",
            type="vacation",
            start_date=date.today() + timedelta(days=10),
            end_date=date.today() + timedelta(days=20),
        )
        self.elsewhere = create_test_client(self.practice, "EN", contact_channel="its_complicated")

    def get_page(self):
        return self.browser.get(reverse("timeoff_notify"), {"ids": [self.time_off.pk]})

    def test_other_channel_clients_start_unticked_but_listed(self):
        response = self.get_page()
        self.assertEqual(response.context["checked_ids"], {str(self.person.pk)})
        self.assertContains(response, f'value="{self.elsewhere.pk}"')
        self.assertEqual(response.context["form"].other_channel_clients, [self.elsewhere])

    def test_missing_consent_is_marked_but_stays_ticked(self):
        response = self.get_page()
        self.assertEqual(response.context["form"].no_consent_count, 1)
        self.assertContains(response, NO_CONSENT, count=1)

    def test_a_client_ticked_by_hand_is_still_sent_to(self):
        self.browser.post(
            reverse("timeoff_notify"),
            {
                "ids": [self.time_off.pk],
                "recipients": [self.elsewhere.pk],
                "subject_de": "S",
                "body_de": "{salutation}",
                "subject_en": "S",
                "body_en": "{salutation}",
            },
        )
        self.assertEqual([m.to for m in mail.outbox], [[self.elsewhere.email]])

    def test_the_page_does_not_query_per_client(self):
        def queries() -> int:
            with CaptureQueriesContext(connection) as ctx:
                self.get_page()
            return len(ctx)

        self.get_page()  # warm caches
        before = queries()
        for i in range(5):
            create_test_client(self.practice, f"X{i}")
        self.assertEqual(queries(), before)
