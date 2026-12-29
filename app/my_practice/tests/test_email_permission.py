"""A client's recorded email agreement and preferred channel, wherever the app emails them."""

import tempfile
from datetime import date, timedelta
from pathlib import Path

from django.core import mail
from django.test import TestCase
from django.urls import reverse

from ..models import Client, ClientInquiry, Invoice, Session, TimeOff
from .test_helpers import (
    create_test_client,
    create_test_invoice,
    create_test_practice,
    create_test_user,
)

OTHER_CHANNEL = "bevorzugt einen anderen Kontaktweg"
NOT_RECORDED = "keine Zustimmung zu E-Mails erfasst"


class EmailPermissionTestCase(TestCase):
    """A practice with one client who has an email address and nothing recorded."""

    def setUp(self):
        self.practice = create_test_practice(
            name="Test Practice", slug="email-permission", email="contact@practice.example"
        )
        create_test_user(self.practice, username="permissionuser", password="testpass123")
        self.client.login(username="permissionuser", password="testpass123")
        self.person = create_test_client(self.practice, "AB")

    def _set(self, **fields) -> None:
        Client.objects.filter(pk=self.person.pk).update(**fields)


class ClientContactChannelTest(EmailPermissionTestCase):
    """The two fields on the client."""

    def test_only_a_recorded_non_email_channel_counts_as_another_channel(self):
        for channel, expected in [
            ("", False),
            (Client.ContactChannel.EMAIL, False),
            (Client.ContactChannel.ITS_COMPLICATED, True),
            (Client.ContactChannel.PHONE, True),
            (Client.ContactChannel.POST, True),
        ]:
            with self.subTest(channel=channel):
                self._set(preferred_channel=channel)
                self.person.refresh_from_db()
                self.assertIs(self.person.prefers_other_channel, expected)
                others = Client.objects.preferring_other_channel()
                self.assertIs(others.filter(pk=self.person.pk).exists(), expected)
                rest = Client.objects.not_preferring_other_channel()
                self.assertIs(rest.filter(pk=self.person.pk).exists(), not expected)

    def test_intake_form_records_both_and_a_withdrawal_clears_the_date(self):
        url = reverse("client_edit", kwargs={"pk": self.person.pk})
        data = {
            "client_code": "AB",
            "full_name": "Max Mustermann",
            "email": "ab@example.com",
            "language": "de",
            "hourly_rate_60": "90.00",
            "hourly_rate_90": "130.00",
            "active": True,
            "preferred_channel": "its_complicated",
            "email_agreed_date": "2026-01-15",
        }
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.person.refresh_from_db()
        self.assertEqual(self.person.preferred_channel, "its_complicated")
        self.assertEqual(self.person.email_agreed_date, date(2026, 1, 15))

        self.client.post(url, {**data, "email_agreed_date": ""})
        self.person.refresh_from_db()
        self.assertIsNone(self.person.email_agreed_date)


class SendPageNoticeTest(EmailPermissionTestCase):
    """Every form that emails one client says what is recorded, and never blocks."""

    def setUp(self):
        super().setUp()
        self.invoice = create_test_invoice(self.person, "INV-001", Invoice.Status.DRAFT)
        create_test_invoice(
            self.person, "INV-002", Invoice.Status.SENT
        )  # the reminder needs an open one
        docs = self.settings(MY_PRACTICE_DATA_DIR=self._data_dir())
        docs.enable()
        self.addCleanup(docs.disable)

    def _data_dir(self) -> Path:
        """A data directory holding the questionnaire that its send page looks for."""
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        documents = Path(directory.name) / "documents"
        documents.mkdir()
        (documents / "Anamnesebogen.docx").write_bytes(b"docx")
        return Path(directory.name)

    def _urls(self) -> list[str]:
        by_client = [
            "send_cancellation_email",
            "send_contract_email",
            "send_intake_form_email",
            "send_payment_reminder",
            "send_questionnaire_docx",
        ]
        return [
            *(reverse(name, kwargs={"pk": self.person.pk}) for name in by_client),
            reverse("send_questionnaire_pdf_email", args=[self.person.pk, "gad7"]),
            reverse("send_invoice_email", kwargs={"invoice_id": self.invoice.pk}),
        ]

    def _assert_all_pages(self, *, contain: str | None, lack: list[str]) -> None:
        for url in self._urls():
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                if contain:
                    self.assertContains(response, contain)
                for text in lack:
                    self.assertNotContains(response, text)

    def test_missing_agreement_is_pointed_out(self):
        self._assert_all_pages(contain=NOT_RECORDED, lack=[OTHER_CHANNEL])

    def test_other_channel_is_named_even_with_an_agreement(self):
        self._set(preferred_channel="its_complicated", email_agreed_date=date(2026, 1, 15))
        self._assert_all_pages(contain=OTHER_CHANNEL, lack=[NOT_RECORDED])

    def test_no_notice_once_the_client_agreed(self):
        self._set(preferred_channel="email", email_agreed_date=date(2026, 1, 15))
        self._assert_all_pages(contain=None, lack=[OTHER_CHANNEL, NOT_RECORDED])

    def test_quick_send_stops_at_the_form_for_another_channel(self):
        self._set(preferred_channel="phone")
        url = reverse("send_invoice_email", kwargs={"invoice_id": self.invoice.pk})
        response = self.client.post(url, {"quick_send": "1"})
        self.assertRedirects(response, url)
        self.assertEqual(mail.outbox, [])
        self.invoice.refresh_from_db()
        self.assertEqual(self.invoice.status, Invoice.Status.DRAFT)

    def test_the_form_still_sends_after_the_warning(self):
        self._set(preferred_channel="phone")
        self.client.post(
            reverse("send_cancellation_email", kwargs={"pk": self.person.pk}),
            {"recipient": "ab@example.com", "subject": "Absage", "body": "Hallo"},
        )
        self.assertEqual([m.to for m in mail.outbox], [["ab@example.com"]])


class TimeOffNoticePermissionTest(EmailPermissionTestCase):
    """The bulk notice leaves out clients who prefer another channel, and lists them."""

    def setUp(self):
        super().setUp()
        start = date.today() + timedelta(days=10)
        self.time_off = TimeOff.objects.create(
            title="Urlaub", start_date=start, end_date=start + timedelta(days=4)
        )
        self.by_phone = create_test_client(self.practice, "XX", preferred_channel="phone")
        self.by_post = create_test_client(self.practice, "YY", preferred_channel="post", email="")
        create_test_client(self.practice, "ZZ", preferred_channel="phone", active=False)

    def _get(self):
        return self.client.get(reverse("timeoff_notify"), {"ids": [self.time_off.pk]})

    def test_other_channel_clients_are_listed_not_offered(self):
        response = self._get()
        form = response.context["form"]
        self.assertEqual(list(form.fields["recipients"].queryset), [self.person])
        self.assertEqual(list(form.other_channel_clients), [self.by_phone, self.by_post])
        self.assertContains(response, "XX</a>: Telefon")
        self.assertContains(response, "YY</a>: Post")

    def test_missing_agreement_is_counted_but_the_client_stays_a_recipient(self):
        self.assertEqual(self._get().context["form"].no_email_agreement_count, 1)
        self._set(email_agreed_date=date(2026, 1, 15))
        self.assertEqual(self._get().context["form"].no_email_agreement_count, 0)

    def test_posting_an_other_channel_client_is_refused(self):
        response = self.client.post(
            reverse("timeoff_notify"),
            {
                "ids": [self.time_off.pk],
                "recipients": [self.person.pk, self.by_phone.pk],
                "subject_de": "Praxis geschlossen",
                "body_de": "Hallo",
                "subject_en": "Practice closed",
                "body_en": "Hello",
            },
        )
        self.assertTrue(response.context["form"].errors)
        self.assertEqual(mail.outbox, [])

    def test_preview_never_takes_an_other_channel_client(self):
        self._set(preferred_channel="phone")
        response = self.client.post(
            reverse("timeoff_notice_preview"),
            {"language": "de", "recipients": [self.by_phone.pk], "subject": "", "body": "Hallo"},
        )
        self.assertNotIn("XX", response.json()["heading"])


class GdprDeletionPermissionTest(EmailPermissionTestCase):
    """The automatic deletion notice respects another preferred channel."""

    def setUp(self):
        super().setUp()
        self._set(active=False, preferred_channel="post")
        Session.objects.create(
            client=self.person, session_date=date.today() - timedelta(days=365 * 11), duration=60
        )

    def test_confirm_page_says_no_email_goes_out(self):
        response = self.client.get(
            reverse("client_gdpr_delete_confirm", kwargs={"pk": self.person.pk})
        )
        self.assertContains(response, "Kontaktdaten notieren")
        self.assertNotContains(response, "ab@example.com")

    def test_deletion_sends_no_email(self):
        self.client.post(reverse("client_gdpr_delete", kwargs={"pk": self.person.pk}))
        self.assertFalse(Client.objects.filter(pk=self.person.pk).exists())
        self.assertEqual(mail.outbox, [])


class InquiryConversionChannelTest(EmailPermissionTestCase):
    """Converting an inquiry suggests the platform it came through, and saves the choice."""

    def _url(self, source: str) -> str:
        inquiry = ClientInquiry.objects.create(
            practice=self.practice,
            full_name="Anna Schmidt",
            email="mail@example.com",
            source=source,
            inquiry_date=date.today(),
        )
        return reverse("inquiry_convert", kwargs={"pk": inquiry.pk})

    def test_only_an_its_complicated_inquiry_preselects_a_channel(self):
        for source, expected in [("its_complicated", "its_complicated"), ("website", "")]:
            with self.subTest(source=source):
                form = self.client.get(self._url(source)).context["form"]
                self.assertEqual(form["preferred_channel"].value(), expected)

    def test_the_submitted_choice_wins_over_the_suggestion(self):
        for code, choice in [("XX", "its_complicated"), ("YY", "email"), ("ZZ", "")]:
            with self.subTest(choice=choice):
                self.client.post(
                    self._url("its_complicated"),
                    {
                        "client_code": code,
                        "default_hourly_rate": "90.00",
                        "preferred_channel": choice,
                    },
                )
                self.assertEqual(Client.objects.get(client_code=code).preferred_channel, choice)
