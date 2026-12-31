"""The app says when a cancelled entry left a session or changed a draft (CAL-07).

Also Q11: a deleted entry never cancels a session with a log. See docs/DOMAIN_RULES.md.
"""

from datetime import timedelta
from io import StringIO
from unittest.mock import MagicMock, patch

from django.core.management import call_command
from django.urls import reverse
from django.utils import timezone

from ..models import Invoice, PracticeTodo, Session, SessionLog
from ..utils.google_calendar import EventLookup
from .test_drafts_follow_cancellations import DraftCancellationBase, Row
from .test_helpers import create_test_user

Type = PracticeTodo.TaskType


class CalendarNoticeBase(DraftCancellationBase):
    def open_notices(self):
        return PracticeTodo.objects.filter(
            task_type__startswith="calendar_", completed_at__isnull=True
        )

    def assert_one_notice(self, task_type, related_object):
        notice = self.open_notices().get()
        self.assertEqual(notice.task_type, task_type)
        self.assertEqual(notice.practice, self.practice)
        self.assertEqual(notice.related_object, related_object)
        self.assertTrue(
            notice.title.startswith(f"TC · {self.session.session_date:%d.%m.%Y} 10:00"),
            notice.title,
        )
        return notice


class IssuedInvoiceTest(CalendarNoticeBase):
    def test_a_deleted_entry_is_reported_once(self):
        self.drafted(Invoice.Status.SENT)
        self.delete_entry()
        self.assert_unchanged()
        self.assert_one_notice(Type.CALENDAR_SESSION_KEPT, self.invoice).mark_completed()

        self.delete_entry()
        self.assertFalse(self.open_notices().exists())

    def test_a_renamed_entry_is_reported_once(self):
        self.drafted(Invoice.Status.SENT)
        self.upsert(is_cancelled=True)
        self.assert_one_notice(Type.CALENDAR_SESSION_KEPT, self.invoice).mark_completed()

        self.upsert(is_cancelled=True)
        self.assertFalse(self.open_notices().exists())

    def test_the_focus_queue_sync_leaves_it_open(self):
        self.drafted(Invoice.Status.SENT)
        self.delete_entry()
        call_command("sync_focus_queue_tasks", stdout=StringIO())
        self.assert_one_notice(Type.CALENDAR_SESSION_KEPT, self.invoice)

    def test_the_focus_queue_links_to_the_invoice(self):
        self.drafted(Invoice.Status.SENT)
        self.delete_entry()
        create_test_user(self.practice, username="owner", password="testpass123")
        self.client.login(username="owner", password="testpass123")

        page = self.client.get(reverse("focus_queue"))

        self.assertContains(page, reverse("invoice_detail", args=[self.invoice.pk]))
        self.assertContains(page, "TC-1")
        self.assertContains(page, "task-type-calendar_session_kept")

    def test_it_goes_when_the_entry_comes_back(self):
        self.drafted(Invoice.Status.SENT)
        self.delete_entry()
        self.upsert()
        self.assertFalse(self.open_notices().exists())
        self.assertEqual(self.row().status, Row.IMPORTED, "billed, so not back in the queue")

    def test_a_billed_fee_needs_no_notice(self):
        self.upsert()
        self.upsert(is_cancelled=True)
        self.drafted(Invoice.Status.SENT, is_cancelled=True)
        self.upsert(is_cancelled=True)
        self.assertFalse(self.open_notices().exists())

    def test_an_entry_replaced_by_a_new_one_is_no_deletion(self):
        self.drafted(Invoice.Status.SENT)
        start, end = timezone.now(), timezone.now() + timedelta(days=20)
        self.cmd.supersede_moved_events(
            self.practice, start, end, [self.event(id="evt-2", hour=15)], {"evt-2"}, False
        )
        self.assertEqual(self.row().google_event_id, "evt-2")
        self.assert_unchanged()

    def look_up_past(self, window_days):
        with patch(
            "my_practice.management.commands.fetch_calendar_events.lookup_event",
            return_value=EventLookup.GONE,
        ) as lookup:
            self.cmd.resolve_past_missing_events(
                MagicMock(),
                "cal-1",
                self.practice,
                False,
                set(),
                fetched=(timezone.localdate() - timedelta(days=window_days), set()),
            )
        return lookup

    def test_deleted_after_its_day(self):
        self.drafted(Invoice.Status.PAID, day=timezone.localdate() - timedelta(days=2))
        self.look_up_past(7)
        self.assert_one_notice(Type.CALENDAR_SESSION_KEPT, self.invoice)

    def test_old_invoiced_entries_are_not_dug_up(self):
        """Flagged long ago and invoiced since: settled, whatever the calendar says now."""
        self.drafted(Invoice.Status.PAID, day=timezone.localdate() - timedelta(days=60))
        type(self.row()).objects.update(missing_since=timezone.now())
        self.look_up_past(7).assert_not_called()


class DraftTest(CalendarNoticeBase):
    def test_a_line_that_became_a_fee(self):
        self.drafted()
        self.upsert(is_cancelled=True)
        self.assert_one_notice(Type.CALENDAR_DRAFT_CHANGED, self.invoice)

    def test_a_removed_line(self):
        self.drafted()
        self.delete_entry()
        self.assert_one_notice(Type.CALENDAR_DRAFT_CHANGED, self.invoice)

    def test_a_line_kept_because_of_a_log(self):
        self.drafted()
        SessionLog.objects.create(session=self.session)
        self.delete_entry()
        self.assert_unchanged()
        self.assert_one_notice(Type.CALENDAR_SESSION_KEPT, self.invoice)

    def test_deleted_and_entered_again_as_cancelled(self):
        """The new entry makes the fee due; the old one being gone does not take it back."""
        self.drafted()
        self.upsert(id="evt-2", is_cancelled=True)
        self.assert_fee_line()
        self.delete_entry()
        self.assert_fee_line()
        self.assert_one_notice(Type.CALENDAR_DRAFT_CHANGED, self.invoice)


class UnbilledSessionTest(CalendarNoticeBase):
    def booked(self, *, log):
        self.upsert()
        self.session = Session.objects.get()
        if log:
            SessionLog.objects.create(session=self.session)

    def test_a_deleted_entry_keeps_a_session_with_a_log(self):
        self.booked(log=True)
        self.delete_entry()
        self.session.refresh_from_db()
        self.assertFalse(self.session.cancelled)
        self.assertQuerySetEqual(Session.objects.unbilled(), [self.session])
        self.assertEqual(self.row().status, Row.CANCELLED)
        self.assert_one_notice(Type.CALENDAR_SESSION_KEPT, self.test_client)

    def test_without_a_log_it_is_cancelled_without_a_notice(self):
        self.booked(log=False)
        self.delete_entry()
        self.session.refresh_from_db()
        self.assertTrue(self.session.cancelled)
        self.assertFalse(self.open_notices().exists())

    def test_a_renamed_entry_makes_the_fee_due_even_with_a_log(self):
        """The log can be a note about the no-show."""
        self.booked(log=True)
        self.upsert(is_cancelled=True)
        self.session.refresh_from_db()
        self.assertTrue(self.session.cancellation_fee_due)
        self.assertFalse(self.open_notices().exists())
