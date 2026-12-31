"""A date or length changed on the invoice form changes the session (DOMAIN_RULES Q1, Q2).

The line used to move to a second session on the new date, which left the first one
listed as unbilled, and a new length was dropped without a message.
"""

from datetime import timedelta
from decimal import Decimal

from django.urls import reverse
from django.utils import timezone

from ..models import (
    Invoice,
    InvoiceItem,
    InvoiceLockedError,
    IssuedInvoicePdf,
    ServiceType,
    Session,
)
from .test_helpers import BaseTestCase, create_test_client


class InvoiceFormSessionBase(BaseTestCase):
    def setUp(self):
        super().setUp()
        self.client.login(username="testuser", password="testpass123")
        self.service_type = ServiceType.objects.create(
            code="therapy_60", name="60 Min", default_duration=60, practice=self.practice
        )
        self.client_obj = create_test_client(self.practice, "XX")
        self.day = timezone.localdate() - timedelta(days=10)
        self.session = self.make_session(self.day)
        self.invoice = Invoice.objects.create(
            practice=self.practice, client=self.client_obj, invoice_number="XX-1"
        )
        InvoiceItem.objects.create(
            invoice=self.invoice,
            session=self.session,
            service_type=self.service_type,
            rate=Decimal("90.00"),
        )
        self.invoice.refresh_from_db()

    def make_session(self, day, **fields):
        return Session.objects.create(
            client=self.client_obj, session_date=day, **{"duration": 60, **fields}
        )

    def submit(self, invoice, *, day=None, minutes=60, rate="90.00"):
        """Post the edit form of an invoice with one line."""
        return self.client.post(
            reverse("invoice_edit", kwargs={"pk": invoice.pk}),
            {
                "client": str(self.client_obj.pk),
                "invoice_number": invoice.invoice_number,
                "invoice_date": timezone.localdate().isoformat(),
                "status": Invoice.Status.DRAFT,
                "tax_rate": "0.00",
                "notes": "",
                "items-TOTAL_FORMS": "1",
                "items-INITIAL_FORMS": "1",
                "items-MIN_NUM_FORMS": "1",
                "items-MAX_NUM_FORMS": "1000",
                "items-0-id": str(invoice.items.get().pk),
                "items-0-service_type": str(self.service_type.pk),
                "items-0-rate": rate,
                "items-0-session_date": (day or self.day).isoformat(),
                "items-0-duration": str(minutes),
            },
        )

    def assert_only_session(self, *, day, minutes):
        """The one session was changed: no second one, and nothing left to bill."""
        session = Session.objects.get()
        self.assertEqual(session.pk, self.session.pk)
        self.assertEqual((session.session_date, session.duration), (day, minutes))
        self.assertFalse(Session.objects.unbilled().exists())


class DraftTest(InvoiceFormSessionBase):
    def test_a_new_date_moves_the_session(self):
        new_day = self.day - timedelta(days=2)
        self.assertEqual(self.submit(self.invoice, day=new_day).status_code, 302)
        self.assert_only_session(day=new_day, minutes=60)

    def test_a_new_length_reaches_the_session_and_the_typed_rate_stays(self):
        self.submit(self.invoice, minutes=90, rate="120.00")
        self.assert_only_session(day=self.day, minutes=90)
        self.assertEqual(self.invoice.items.get().rate, Decimal("120.00"))

    def test_a_date_with_an_unbilled_session_picks_that_one(self):
        """The wrong session was on the line: the right one replaces it at its own length."""
        other = self.make_session(self.day - timedelta(days=7), duration=90)

        self.submit(self.invoice, day=other.session_date)

        self.assertEqual(self.invoice.items.get().session, other)
        other.refresh_from_db()
        self.assertEqual(other.duration, 90)
        self.assertQuerySetEqual(Session.objects.unbilled(), [self.session])

    def test_a_cancelled_session_on_the_new_date_is_not_picked(self):
        new_day = self.day - timedelta(days=2)
        self.make_session(new_day, cancelled=True)

        self.submit(self.invoice, day=new_day)

        self.assertEqual(self.invoice.items.get().session, self.session)


class CorrectionTest(InvoiceFormSessionBase):
    """ "Cancel & correct" can correct the date and the length (ADR-0014)."""

    def correct(self, *, pdf=True):
        self.invoice.transition_to(Invoice.Status.SENT)
        if pdf:
            IssuedInvoicePdf.objects.create(invoice=self.invoice, file="invoices/x.pdf")
        self.client.post(reverse("invoice_cancel_and_correct", kwargs={"pk": self.invoice.pk}))
        return Invoice.objects.get(status=Invoice.Status.DRAFT)

    def test_a_new_date_and_length_move_the_session(self):
        new_day = self.day - timedelta(days=2)
        self.submit(self.correct(), day=new_day, minutes=90)
        self.assert_only_session(day=new_day, minutes=90)

    def test_without_a_stored_pdf_the_session_stays_frozen(self):
        """What was sent could only be rebuilt from the session, so it must not change."""
        response = self.submit(self.correct(pdf=False), day=self.day - timedelta(days=2))

        self.assertEqual(response.status_code, 200)
        self.assert_only_session(day=self.day, minutes=60)

    def test_the_corrected_invoice_freezes_the_session_again(self):
        self.correct().transition_to(Invoice.Status.SENT)
        session = Session.objects.get()
        session.duration = 90
        with self.assertRaises(InvoiceLockedError):
            session.save()

    def test_the_cancelled_invoice_says_that_the_pdf_shows_what_was_sent(self):
        self.correct()
        page = self.client.get(reverse("invoice_detail", kwargs={"pk": self.invoice.pk}))
        self.assertContains(page, 'id="cancelled-lines-note"')

    def test_the_client_page_offers_the_length_again(self):
        self.correct()
        page = self.client.get(reverse("client_detail", args=[self.client_obj.pk]))
        self.assertContains(
            page, reverse("session_duration_edit", args=[self.client_obj.pk, self.session.pk])
        )
