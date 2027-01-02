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


class NewLineTest(InvoiceFormSessionBase):
    """A new line on a date with an unbilled session bills that one, and says so (SES-10)."""

    def create(self, *, day, minutes, **fields):
        return self.client.post(
            reverse("invoice_create"),
            {
                "client": str(self.client_obj.pk),
                "invoice_number": "XX-2",
                "invoice_date": timezone.localdate().isoformat(),
                "status": Invoice.Status.DRAFT,
                "tax_rate": "0.00",
                "notes": "",
                "items-TOTAL_FORMS": "1",
                "items-INITIAL_FORMS": "0",
                "items-MIN_NUM_FORMS": "1",
                "items-MAX_NUM_FORMS": "1000",
                "items-0-service_type": str(self.service_type.pk),
                "items-0-rate": "90.00",
                "items-0-session_date": day.isoformat(),
                "items-0-duration": str(minutes),
                **fields,
            },
            follow=True,
        )

    def warnings(self, response):
        return [str(m) for m in response.context["messages"] if m.level_tag == "warning"]

    def test_another_length_is_ignored_with_a_message(self):
        other = self.make_session(self.day - timedelta(days=7), duration=90)

        response = self.create(day=other.session_date, minutes=60)

        self.assertEqual(Invoice.objects.get(invoice_number="XX-2").items.get().session, other)
        other.refresh_from_db()
        self.assertEqual(other.duration, 90)
        (warning,) = self.warnings(response)
        self.assertIn(f"{other.session_date:%d.%m.%Y}", warning)
        self.assertIn("90", warning)
        self.assertIn("60", warning)

    def test_the_same_length_needs_no_message(self):
        other = self.make_session(self.day - timedelta(days=7), duration=90)
        self.assertEqual(self.warnings(self.create(day=other.session_date, minutes=90)), [])

    def test_a_new_session_takes_the_typed_length(self):
        response = self.create(day=self.day - timedelta(days=7), minutes=90)
        item = Invoice.objects.get(invoice_number="XX-2").items.get()
        self.assertEqual(item.session.duration, 90)
        self.assertEqual(self.warnings(response), [])

    def test_a_refused_invoice_shows_no_length_message(self):
        """That date's only session is billed already, at another length."""
        response = self.create(day=self.day, minutes=90)
        self.assertFalse(Invoice.objects.filter(invoice_number="XX-2").exists())
        self.assertEqual(self.warnings(response), [])

    def test_a_line_moved_to_a_session_of_another_length_says_so(self):
        other = self.make_session(self.day - timedelta(days=7), duration=90)
        response = self.submit(self.invoice, day=other.session_date)
        self.assertEqual(response.status_code, 302)
        page = self.client.get(response.url)
        self.assertEqual(len(self.warnings(page)), 1)


class SameDayTest(InvoiceFormSessionBase):
    """Two lines on one date bill two sessions, and the page says so (SES-11)."""

    def setUp(self):
        super().setUp()
        self.fee = ServiceType.objects.create(
            code="cancellation", name="Cancellation fee", practice=self.practice
        )
        self.free_day = self.day - timedelta(days=7)

    def line(self, day, service=None, minutes=60, item=None, delete=False):
        row = {
            "service_type": (service or self.service_type).pk,
            "rate": "90.00",
            "session_date": day.isoformat(),
            "duration": minutes,
        }
        if item:
            row["id"] = item.pk
        if delete:
            row["DELETE"] = "on"
        return row

    def post(self, *lines, invoice=None):
        data = {
            "client": self.client_obj.pk,
            "invoice_number": invoice.invoice_number if invoice else "XX-2",
            "invoice_date": timezone.localdate().isoformat(),
            "status": Invoice.Status.DRAFT,
            "tax_rate": "0.00",
            "notes": "",
            "items-TOTAL_FORMS": len(lines),
            "items-INITIAL_FORMS": sum("id" in line for line in lines),
            "items-MIN_NUM_FORMS": 1,
            "items-MAX_NUM_FORMS": 1000,
        }
        for i, line in enumerate(lines):
            data |= {f"items-{i}-{name}": value for name, value in line.items()}
        url = (
            reverse("invoice_edit", kwargs={"pk": invoice.pk})
            if invoice
            else reverse("invoice_create")
        )
        return self.client.post(url, data, follow=True)

    def warnings(self, response):
        return [str(m) for m in response.context["messages"] if m.level_tag == "warning"]

    def billed_on(self, number):
        items = InvoiceItem.objects.filter(invoice__invoice_number=number)
        return {item.service_type.code: item.session for item in items.order_by("pk")}

    def test_two_new_lines_make_two_sessions_and_say_so(self):
        response = self.post(self.line(self.free_day), self.line(self.free_day, minutes=90))

        sessions = Session.objects.filter(session_date=self.free_day).billed()
        self.assertEqual(sorted(s.duration for s in sessions), [60, 90])
        (warning,) = self.warnings(response)
        self.assertIn(f"{self.free_day:%d.%m.%Y}", warning)
        self.assertIn("2", warning)

    def test_an_existing_session_is_used_before_one_is_made(self):
        existing = self.make_session(self.free_day)
        self.post(self.line(self.free_day), self.line(self.free_day))
        sessions = Session.objects.filter(session_date=self.free_day).billed()
        self.assertEqual(sessions.count(), 2)
        self.assertIn(existing, sessions)

    def test_a_line_added_beside_one_of_the_same_day(self):
        item = self.invoice.items.get()
        response = self.post(
            self.line(self.day, item=item), self.line(self.day), invoice=self.invoice
        )
        self.assertEqual(self.invoice.items.count(), 2)
        self.assertEqual(Session.objects.filter(session_date=self.day).billed().count(), 2)
        self.assertEqual(len(self.warnings(response)), 1)

    def test_saving_again_repeats_nothing(self):
        self.post(
            self.line(self.day, item=self.invoice.items.get()),
            self.line(self.day),
            invoice=self.invoice,
        )
        lines = [self.line(self.day, item=item) for item in self.invoice.items.all()]
        response = self.post(*lines, invoice=self.invoice)
        self.assertEqual(Session.objects.count(), 2)
        self.assertEqual(self.warnings(response), [])

    def test_a_stale_page_sent_twice_adds_the_line_once(self):
        lines = (self.line(self.day, item=self.invoice.items.get()), self.line(self.day))
        self.post(*lines, invoice=self.invoice)
        self.post(*lines, invoice=self.invoice)
        self.assertEqual(self.invoice.items.count(), 2)
        self.assertEqual(Session.objects.count(), 2)

    def test_no_show_and_a_later_session_in_either_order(self):
        for number, services in (
            ("fee first", (self.fee, self.service_type)),
            ("session first", (self.service_type, self.fee)),
        ):
            with self.subTest(number):
                InvoiceItem.objects.filter(invoice__invoice_number="XX-2").delete()
                Invoice.objects.filter(invoice_number="XX-2").delete()
                Session.objects.filter(session_date=self.free_day).delete()
                no_show = self.make_session(
                    self.free_day, cancelled=True, cancellation_fee_due=True
                )

                self.post(*(self.line(self.free_day, service) for service in services))

                billed = self.billed_on("XX-2")
                self.assertEqual(billed["cancellation"], no_show)
                self.assertTrue(billed["cancellation"].cancelled)
                self.assertNotEqual(billed["therapy_60"], no_show)
                self.assertFalse(billed["therapy_60"].cancelled)

    def test_the_fee_takes_the_no_show_not_the_session_held(self):
        held = self.make_session(self.free_day)
        no_show = self.make_session(self.free_day, cancelled=True, cancellation_fee_due=True)
        self.post(self.line(self.free_day, self.fee), self.line(self.free_day))
        self.assertEqual(self.billed_on("XX-2"), {"cancellation": no_show, "therapy_60": held})

    def test_a_cancelled_entry_without_a_fee_is_not_the_second_session(self):
        self.make_session(self.free_day)
        leftover = self.make_session(self.free_day, cancelled=True)
        self.post(self.line(self.free_day), self.line(self.free_day))
        self.assertFalse(leftover.is_billed())
        self.assertEqual(Session.objects.filter(session_date=self.free_day).billed().count(), 2)

    def test_a_day_billed_on_another_invoice_is_still_refused(self):
        self.post(self.line(self.day))
        self.assertFalse(Invoice.objects.filter(invoice_number="XX-2").exists())
        self.assertEqual(Session.objects.count(), 1)

    def test_two_lines_moved_to_a_day_with_one_unbilled_session(self):
        second = self.make_session(self.day - timedelta(days=1))
        InvoiceItem.objects.create(
            invoice=self.invoice, session=second, service_type=self.service_type, rate=90
        )
        unbilled = self.make_session(self.free_day)
        lines = [self.line(self.free_day, item=item) for item in self.invoice.items.all()]
        response = self.post(*lines, invoice=self.invoice)
        sessions = Session.objects.filter(session_date=self.free_day).billed()
        self.assertEqual(sessions.count(), 2)
        self.assertIn(unbilled, sessions)
        self.assertEqual(len(self.warnings(response)), 1)

    def test_a_line_replaced_by_one_of_the_same_day_keeps_the_session(self):
        self.post(
            self.line(self.day, item=self.invoice.items.get(), delete=True),
            self.line(self.day),
            invoice=self.invoice,
        )
        self.assertEqual(self.invoice.items.get().session, self.session)
        self.assertEqual(Session.objects.count(), 1)

    def test_a_session_of_a_cancelled_invoice_is_billed_again(self):
        self.invoice.transition_to(Invoice.Status.SENT)
        self.invoice.transition_to(Invoice.Status.CANCELLED)
        self.post(self.line(self.day))
        self.assertEqual(self.billed_on("XX-2"), {"therapy_60": self.session})
        self.assertEqual(Session.objects.count(), 1)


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
