"""A draft follows a cancellation (SES-07), and a fee typed by hand is one (SES-08).

See docs/DOMAIN_RULES.md. The calendar passes are driven one at a time, as in
test_fetch_calendar_events.
"""

from datetime import datetime, time, timedelta
from decimal import Decimal
from importlib import import_module
from unittest.mock import MagicMock, patch

from django.apps import apps
from django.utils import timezone

from ..models import (
    Invoice,
    InvoiceItem,
    PendingCalendarEvent,
    ServiceType,
    Session,
    SessionLog,
)
from ..utils.billing_helpers import bill_sessions_on_invoice
from ..utils.google_calendar import EventLookup
from .test_fetch_calendar_events import UpsertEventTestBase
from .test_helpers import create_test_invoice

Row = PendingCalendarEvent.Status


class DraftCancellationBase(UpsertEventTestBase):
    def setUp(self):
        super().setUp()
        self.therapy = ServiceType.objects.create(
            code="therapy_60", name="60 Min", default_duration=60, practice=self.practice
        )
        self.fee_type = ServiceType.objects.create(
            code="cancellation", name="Cancellation", default_duration=0, practice=self.practice
        )
        self.test_client.hourly_rate_60 = Decimal("80")
        self.test_client.save()
        self.day = timezone.localdate() + timedelta(days=5)

    def event(self, **overrides):
        start = timezone.make_aware(
            datetime.combine(overrides.pop("day", self.day), time(overrides.pop("hour", 10)))
        )
        return self._event(start=start, **overrides)

    def upsert(self, **overrides):
        self.cmd.upsert_event(self.event(**overrides), self.practice, dry_run=False)

    def drafted(self, status=None, **overrides):
        """A session from the calendar, on a draft (or on an invoice moved to ``status``)."""
        self.upsert(**overrides)
        self.session = Session.objects.get()
        self.invoice = create_test_invoice(self.test_client, "TC-1", status=Invoice.Status.DRAFT)
        bill_sessions_on_invoice(self.invoice, [self.session], self.practice)
        self.invoice.recalculate_and_save()
        if status:
            self.invoice.transition_to(status)

    def delete_entry(self):
        """The entry is missing from two fetches in a row."""
        start, end = timezone.now(), timezone.now() + timedelta(days=20)
        for _ in range(2):
            self.cmd.cancel_stale_future_events(self.practice, start, end, set(), False, set())

    def refresh(self):
        self.session.refresh_from_db()
        self.invoice.refresh_from_db()

    def assert_fee_line(self, rate="80.00"):
        self.refresh()
        item = self.invoice.items.get()
        self.assertEqual((item.service_type, item.rate), (self.fee_type, Decimal(rate)))
        self.assertTrue(self.session.cancelled)
        self.assertTrue(self.session.cancellation_fee_due)

    def assert_unchanged(self):
        self.refresh()
        self.assertEqual(self.invoice.items.get().service_type, self.therapy)
        self.assertFalse(self.session.cancelled)

    def row(self):
        return PendingCalendarEvent.objects.get()


class RenamedEntryTest(DraftCancellationBase):
    def test_the_line_becomes_a_fee_at_the_same_price(self):
        self.drafted()
        self.upsert(is_cancelled=True)
        self.assert_fee_line()
        self.assertEqual(self.invoice.total, Decimal("80.00"))
        self.assertIn("TC-1", self.cmd.stdout.getvalue())

    def test_a_rate_typed_by_hand_is_kept(self):
        self.drafted()
        InvoiceItem.objects.update(rate=Decimal("33.00"))
        self.upsert(is_cancelled=True)
        self.assert_fee_line("33.00")

    def test_renaming_back_makes_it_the_session_again(self):
        self.drafted()
        self.upsert(is_cancelled=True)
        self.upsert()
        self.assert_unchanged()
        self.assertFalse(self.session.cancellation_fee_due)

    def test_the_next_fetch_leaves_a_line_changed_back_by_hand(self):
        self.drafted()
        self.upsert(is_cancelled=True)
        item = self.invoice.items.get()
        item.service_type = self.therapy
        item.save()
        self.upsert(is_cancelled=True)
        self.assert_unchanged()

    def test_without_a_cancellation_type_the_line_goes(self):
        self.drafted()
        self.fee_type.delete()
        self.upsert(is_cancelled=True)
        self.refresh()
        self.assertFalse(self.invoice.items.exists())
        self.assertTrue(self.session.cancelled)
        self.assertFalse(Session.objects.unbilled().exists())

    def test_an_issued_invoice_is_left_alone(self):
        self.drafted(Invoice.Status.SENT)
        self.upsert(is_cancelled=True)
        self.assert_unchanged()

    def test_renaming_back_after_the_invoice_was_cancelled(self):
        """The row used to stay imported, so the session never came back."""
        self.drafted(Invoice.Status.SENT)
        self.invoice.transition_to(Invoice.Status.CANCELLED)
        self.upsert(is_cancelled=True)
        self.upsert()
        self.refresh()
        self.assertFalse(self.session.cancelled)
        self.assertQuerySetEqual(Session.objects.unbilled(), [self.session])


class DeletedEntryTest(DraftCancellationBase):
    def test_the_line_goes_and_nothing_is_left_to_bill(self):
        self.drafted()
        self.delete_entry()
        self.refresh()
        self.assertFalse(self.invoice.items.exists())
        self.assertEqual(self.invoice.total, Decimal("0.00"))
        self.assertTrue(self.session.cancelled)
        self.assertFalse(self.session.cancellation_fee_due)
        self.assertFalse(Session.objects.unbilled().exists())
        self.assertEqual(self.row().status, Row.CANCELLED)
        self.assertIn("TC-1", self.cmd.stdout.getvalue())

    def test_missing_once_changes_nothing(self):
        self.drafted()
        start, end = timezone.now(), timezone.now() + timedelta(days=20)
        self.cmd.cancel_stale_future_events(self.practice, start, end, set(), False, set())
        self.assert_unchanged()

    def test_an_entry_that_comes_back_can_be_billed_again(self):
        self.drafted()
        self.delete_entry()
        self.upsert()
        self.assertQuerySetEqual(Session.objects.unbilled(), [self.session])

    def test_deleted_after_its_day(self):
        self.drafted(day=timezone.localdate() - timedelta(days=2))
        with patch(
            "my_practice.management.commands.fetch_calendar_events.lookup_event",
            return_value=EventLookup.GONE,
        ):
            self.cmd.resolve_past_missing_events(
                MagicMock(),
                "cal-1",
                self.practice,
                False,
                set(),
                fetched=(timezone.localdate() - timedelta(days=7), set()),
            )
        self.refresh()
        self.assertFalse(self.invoice.items.exists())

    def test_a_session_with_a_log_stays_on_the_draft(self):
        """The log says it took place; the owner decides."""
        self.drafted()
        SessionLog.objects.create(session=self.session)
        self.delete_entry()
        self.assert_unchanged()
        self.assertIn("already invoiced", self.cmd.stdout.getvalue())
        self.assertEqual(self.row().status, Row.CANCELLED)

    def test_a_fee_put_on_the_draft_by_hand_stays(self):
        self.drafted()
        item = self.invoice.items.get()
        item.service_type = self.fee_type
        item.save()
        self.delete_entry()
        self.assert_fee_line()

    def test_an_issued_invoice_is_left_alone(self):
        self.drafted(Invoice.Status.SENT)
        self.delete_entry()
        self.assert_unchanged()

    def test_an_entry_replaced_by_a_new_one_moves_the_drafted_session(self):
        """Google gives a new id when a series is edited; that is no deletion."""
        self.drafted()
        replacement = self.event(id="evt-2", hour=15)
        start, end = timezone.now(), timezone.now() + timedelta(days=20)
        moved = self.cmd.supersede_moved_events(
            self.practice, start, end, [replacement], {"evt-2"}, False
        )
        self.assertEqual(moved, 1)
        self.assert_unchanged()
        self.assertEqual(self.session.session_time, time(15))
        self.assertEqual(self.row().google_event_id, "evt-2")


class FeeByHandTest(DraftCancellationBase):
    def setUp(self):
        super().setUp()
        self.session = Session.objects.create(
            client=self.test_client, session_date=self.day, duration=60
        )
        self.invoice = create_test_invoice(self.test_client, "TC-1", status=Invoice.Status.DRAFT)
        self.item = InvoiceItem.objects.create(
            invoice=self.invoice, session=self.session, service_type=self.fee_type, rate=80
        )
        self.invoice.refresh_from_db()

    def assert_fee_is_unbilled(self):
        self.refresh()
        self.assertTrue(self.session.cancelled)
        self.assertQuerySetEqual(Session.objects.unbilled(), [self.session])

    def test_removing_the_line_leaves_the_fee_due(self):
        self.item.delete()
        self.assert_fee_is_unbilled()

    def test_cancelling_the_invoice_leaves_the_fee_due(self):
        self.invoice.transition_to(Invoice.Status.SENT)
        self.invoice.transition_to(Invoice.Status.CANCELLED)
        self.assert_fee_is_unbilled()

    def test_picking_another_type_takes_the_fee_back(self):
        self.item.service_type = self.therapy
        self.item.save()
        self.item.delete()
        self.refresh()
        self.assertFalse(self.session.cancelled)
        self.assertFalse(self.session.cancellation_fee_due)

    def test_the_migration_marks_fees_billed_before(self):
        Session.objects.update(cancellation_fee_due=False)
        held = Session.objects.create(client=self.test_client, session_date=self.day, duration=60)
        import_module("my_practice.migrations.0037_billed_fees_are_due").mark_billed_fees(
            apps, None
        )
        self.refresh()
        held.refresh_from_db()
        self.assertTrue(self.session.cancellation_fee_due)
        self.assertFalse(held.cancellation_fee_due)


class ReinstatedTest(DraftCancellationBase):
    """An entry that comes back makes its session billable again (CAL-08)."""

    def setUp(self):
        super().setUp()
        self.upsert()
        self.session = Session.objects.get()

    def test_a_waived_fee_is_cleared(self):
        self.upsert(is_cancelled=True)
        Session.objects.update(billable=False)
        self.upsert()
        self.session.refresh_from_db()
        self.assertFalse(self.session.cancellation_fee_due)
        self.assertQuerySetEqual(Session.objects.unbilled(), [self.session])

    def test_a_session_marked_not_billable_stays_so(self):
        """No fee was due, so the mark was about the session itself."""
        Session.objects.update(billable=False)
        self.delete_entry()
        self.upsert()
        self.session.refresh_from_db()
        self.assertFalse(self.session.cancelled)
        self.assertFalse(self.session.billable)
