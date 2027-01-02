"""One session, one invoice: every screen that asks the same question gets the same answer.

The guardrail tests catch how a rule is spelled. They cannot see two paths that each
have a rule of their own and disagree, so these ask the question on every path.
"""

import json
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from ..models import (
    Invoice,
    InvoiceItem,
    PendingCalendarEvent,
    ServiceType,
    Session,
    allow_issued_invoice_writes,
)
from ..utils.calendar_event_processor import CalendarImportProcessor
from ..utils.payment_allocation import apply_transfer
from .test_helpers import (
    create_test_bank_transaction,
    create_test_client,
    create_test_invoice,
    create_test_practice,
    create_test_user,
    login_to_practice,
)


class SameAnswerBase(TestCase):
    def setUp(self):
        self.practice = create_test_practice(slug="same-answer")
        user = create_test_user(self.practice, username="same-answer")
        self.http = login_to_practice(user, self.practice)
        self.client_obj = create_test_client(
            self.practice,
            code="AB-1",
            hourly_rate_60=Decimal("100.00"),
            hourly_rate_90=Decimal("140.00"),
        )
        self.therapy_60 = self.service_type("therapy_60", 60)
        self.therapy_90 = self.service_type("therapy_90", 90)
        self.fee_type = self.service_type("cancellation", 0)
        self.day = timezone.localdate() - timedelta(days=3)

    def service_type(self, code, minutes):
        return ServiceType.objects.create(
            code=code, name_de=code, name_en=code, default_duration=minutes
        )

    def session(self, **fields):
        return Session.objects.create(client=self.client_obj, session_date=self.day, **fields)

    def sent_invoice(self, session, service_type=None, **item_fields):
        invoice = create_test_invoice(self.client_obj, number="INV-001")
        InvoiceItem.objects.create(
            invoice=invoice,
            session=session,
            service_type=service_type or self.therapy_60,
            quantity=1,
            rate=Decimal("100.00"),
            **item_fields,
        )
        invoice.refresh_from_db()
        invoice.transition_to(Invoice.Status.SENT)
        return invoice

    def event(self, **fields):
        return PendingCalendarEvent.objects.create(
            **{
                "practice": self.practice,
                "google_event_id": "event-1",
                "summary": "AB-1",
                "event_date": self.day,
                "event_time": time(10),
                "duration_minutes": 60,
                "matched_client": self.client_obj,
                "suggested_service_type": self.therapy_60,
                **fields,
            }
        )


class IsTheEventBilledTest(SameAnswerBase):
    """A pending event of a session on a cancelled invoice is still work to bill."""

    def counts(self):
        queue = self.http.get(reverse("calendar_approval_queue")).context
        overview = self.http.get(
            reverse("monthly_billing_overview", args=[f"{self.day:%Y-%m}"])
        ).context
        return (
            queue["total_pending"],
            queue["stale_count"],
            sum(row["pending_count"] for row in overview["rows"]),
        )

    def skip_duplicates(self):
        self.http.post(reverse("calendar_queue_skip_duplicates"))
        return PendingCalendarEvent.objects.get().status

    def test_on_a_live_invoice(self):
        self.sent_invoice(self.session())
        self.event()
        self.assertEqual(self.counts(), (0, 1, 0))
        self.assertEqual(self.skip_duplicates(), PendingCalendarEvent.Status.SKIPPED)

    def test_a_second_session_that_day(self):
        """Same day and length as a billed one, but a session of its own (CAL-09)."""
        self.sent_invoice(self.session(session_time=time(8)))
        event = self.event(session=self.session(session_time=time(10)))
        self.assertEqual(self.counts(), (1, 0, 1))
        self.assertEqual(self.skip_duplicates(), PendingCalendarEvent.Status.PENDING)

        self.http.post(
            reverse("calendar_event_quick_action", args=[event.pk]), {"action": "new_invoice"}
        )
        self.assertTrue(event.session.is_billed())

    def test_a_second_session_that_day_on_the_import_page(self):
        self.sent_invoice(self.session(session_time=time(8)))
        self.event(session=self.session(session_time=time(10)))
        start = timezone.make_aware(datetime.combine(self.day, time(10)))
        parsed = {
            "id": "event-1",
            "start": start,
            "duration_minutes": 60,
            "matched_client": self.client_obj,
            "suggested_service_type_obj": self.therapy_60,
        }
        request = self.http.get(reverse("calendar_approval_queue")).wsgi_request
        CalendarImportProcessor(request).mark_duplicates([parsed])
        self.assertFalse(parsed["is_duplicate"])

    def test_two_sessions_that_day_go_on_one_invoice(self):
        self.event(session=self.session(session_time=time(8)), event_time=time(8))
        self.event(session=self.session(session_time=time(10)), google_event_id="event-2")
        self.http.post(
            reverse("calendar_queue_import"),
            json.dumps(
                {
                    "event_ids": list(PendingCalendarEvent.objects.values_list("pk", flat=True)),
                    "overrides": {},
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(Session.objects.billed().count(), 2)
        self.assertEqual(Invoice.objects.count(), 1)

    def test_its_own_session_is_billed_at_another_length(self):
        self.event(session=self.sent_invoice(self.session(duration=90)).items.get().session)
        self.assertEqual(self.counts(), (0, 1, 0))

    def test_on_a_cancelled_invoice(self):
        self.sent_invoice(self.session()).transition_to(Invoice.Status.CANCELLED)
        self.event()
        self.assertEqual(self.counts(), (1, 0, 1))
        self.assertEqual(self.skip_duplicates(), PendingCalendarEvent.Status.PENDING)


class SessionFeeTest(SameAnswerBase):
    """ADR-0009: the fee follows the session's length, whichever screen bills it."""

    def quick_action(self, event):
        self.http.post(
            reverse("calendar_event_quick_action", args=[event.pk]), {"action": "current_invoice"}
        )

    def queue_import(self, event):
        self.http.post(
            reverse("calendar_queue_import"),
            data=json.dumps({"event_ids": [event.pk]}),
            content_type="application/json",
        )

    def invoice_with_sessions(self, event):
        self.http.post(
            reverse("invoice_create_with_sessions"),
            {"client_id": self.client_obj.pk, "session_ids": [event.session_id]},
        )

    def billed_as(self, bill, event):
        """(type, rate, session minutes) of the one item that billing ``event`` makes."""
        bill(event)
        item = InvoiceItem.objects.get()
        result = (item.service_type.code, item.rate, item.session.duration)
        Invoice.objects.all().delete()
        PendingCalendarEvent.objects.all().delete()
        Session.objects.all().delete()
        return result

    def assert_every_path(self, session_minutes, expected, *, event_minutes=None):
        for bill in (self.quick_action, self.queue_import, self.invoice_with_sessions):
            with self.subTest(path=bill.__name__):
                session = self.session(session_time=time(10), duration=session_minutes)
                event = self.event(
                    session=session, duration_minutes=event_minutes or session_minutes
                )
                self.assertEqual(self.billed_as(bill, event), expected)

    def test_a_short_session_is_prorated(self):
        self.assert_every_path(45, ("therapy_60", Decimal("75.00"), 45))

    def test_a_session_of_the_usual_length(self):
        self.assert_every_path(60, ("therapy_60", Decimal("100.00"), 60))

    def test_a_session_edited_after_the_event_was_fetched(self):
        self.assert_every_path(90, ("therapy_90", Decimal("140.00"), 90), event_minutes=60)

    def test_an_event_without_a_session_yet_keeps_its_length(self):
        for bill in (self.quick_action, self.queue_import):
            with self.subTest(path=bill.__name__):
                event = self.event(duration_minutes=45)
                self.assertEqual(self.billed_as(bill, event), ("therapy_60", Decimal("75.00"), 45))

    def test_an_all_day_event_costs_the_default_session(self):
        for bill in (self.quick_action, self.queue_import):
            for booked in (False, True):
                with self.subTest(path=bill.__name__, session_booked=booked):
                    if booked:
                        self.session(session_time=time(10), duration=0)
                    event = self.event(duration_minutes=0, suggested_service_type=None)
                    self.assertEqual(
                        self.billed_as(bill, event)[:2], ("therapy_60", Decimal("100.00"))
                    )

    def test_a_type_picked_by_hand_keeps_its_full_price(self):
        for bill in (self.quick_action, self.queue_import):
            with self.subTest(path=bill.__name__):
                event = self.event(suggested_service_type=self.therapy_90)
                self.assertEqual(self.billed_as(bill, event), ("therapy_90", Decimal("140.00"), 90))


class CorrectedInvoiceTest(SameAnswerBase):
    """The session follows the corrected copy, not the cancelled original."""

    def corrected_item(self, invoice):
        self.http.post(reverse("invoice_cancel_and_correct", args=[invoice.pk]))
        return InvoiceItem.objects.exclude(invoice=invoice).get()

    def test_a_wrong_cancellation_fee(self):
        session = self.session()
        item = self.corrected_item(self.sent_invoice(session, self.fee_type))
        session.refresh_from_db()
        self.assertTrue(session.cancelled)
        item.service_type = self.therapy_60
        item.save()
        session.refresh_from_db()
        self.assertFalse(session.cancelled)

    def test_a_wrong_group_size(self):
        session = self.session()
        item = self.corrected_item(self.sent_invoice(session, group_size=5))
        item.group_size = 1
        item.save()
        session.refresh_from_db()
        self.assertEqual(session.group_size, 1)

    def test_deleting_the_copy_keeps_the_group_size_for_the_next_invoice(self):
        session = self.session()
        self.corrected_item(self.sent_invoice(session, group_size=5)).invoice.delete()
        session.refresh_from_db()
        self.assertEqual(session.group_size, 5)


class OpenAmountTest(SameAnswerBase):
    """Instalments received are not open any more."""

    def test_after_an_instalment(self):
        invoice = self.sent_invoice(self.session())
        transfer = create_test_bank_transaction(self.practice, amount=Decimal("40.00"))
        apply_transfer(transfer, [invoice], confidence="manual")
        still_open = Decimal("60.00")
        self.assertEqual(Invoice.objects.get(pk=invoice.pk).amount_open, still_open)

        page = self.http.get(reverse("client_detail", args=[self.client_obj.pk]))
        self.assertEqual(page.context["stats"]["open_amount"], still_open)

        reminder = self.http.get(reverse("send_payment_reminder", args=[self.client_obj.pk]))
        self.assertEqual(reminder.context["open_invoices_total"], still_open)
        self.assertEqual([i.amount_open for i in reminder.context["open_invoices"]], [still_open])


class WrittenOffInvoiceTest(SameAnswerBase):
    def test_the_list_can_be_filtered_and_counts_it(self):
        self.sent_invoice(self.session()).transition_to(Invoice.Status.WRITTEN_OFF)
        create_test_invoice(self.client_obj, number="INV-002")
        for query in ("?status=written_off", f"?status=written_off&year={self.day.year}"):
            if "year" in query:
                with allow_issued_invoice_writes():
                    Invoice.objects.filter(status=Invoice.Status.WRITTEN_OFF).update(
                        invoice_date=self.day
                    )
            with self.subTest(query=query):
                page = self.http.get(reverse("invoice_list") + query)
                numbers = [i.invoice_number for i in page.context["invoices"]]
                self.assertEqual(numbers, ["INV-001"])
                self.assertEqual(page.context["stats"]["written_off"], 1)
                self.assertEqual(page.context["stats"]["written_off_amount"], Decimal("100.00"))
        page = self.http.get(reverse("invoice_list"))
        self.assertEqual(page.context["stats"]["total"], 2)


class ClientListTest(SameAnswerBase):
    """The client list means "last session" and "sessions" like the client page."""

    def list_and_page(self):
        client = self.http.get(reverse("client_list")).context["clients"][0]
        stats = self.http.get(reverse("client_detail", args=[client.pk])).context["stats"]
        return client, stats

    def assert_same(self, last_session, count):
        client, stats = self.list_and_page()
        self.assertEqual(client.last_session_date, last_session)
        self.assertEqual(stats["last_session_date"], last_session)
        self.assertEqual(client.total_sessions or 0, count)
        self.assertEqual(stats["session_count"], count)

    def test_held_cancelled_and_booked_sessions(self):
        self.session()
        for days, cancelled in ((1, True), (-30, False)):
            Session.objects.create(
                client=self.client_obj,
                session_date=timezone.localdate() - timedelta(days=days),
                cancelled=cancelled,
            )
        self.assert_same(self.day, 1)

    def test_only_a_booked_session(self):
        Session.objects.create(
            client=self.client_obj, session_date=timezone.localdate() + timedelta(days=7)
        )
        self.assert_same(None, 0)
        # A new client waiting for the first session is not one who stopped coming.
        self.assertEqual(self.http.get(reverse("client_list")).context["stats"]["active_ok"], 1)

    def test_a_recent_cancelled_session_still_blocks_gdpr_deletion(self):
        self.client_obj.active = False
        self.client_obj.save()
        Session.objects.create(
            client=self.client_obj, session_date=timezone.localdate() - timedelta(days=4100)
        )
        page = self.http.get(reverse("client_list"))
        self.assertEqual(page.context["clients_deletion_eligible"], [self.client_obj])
        self.session(cancelled=True)
        page = self.http.get(reverse("client_list"))
        self.assertEqual(page.context["clients_deletion_eligible"], [])
