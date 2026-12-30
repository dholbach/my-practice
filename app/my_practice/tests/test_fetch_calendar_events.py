"""
Tests for the fetch_calendar_events management command (P-013): the
Command.handle() -> fetch_for_practice() -> upsert_event() pipeline that
syncs Google Calendar events into the pending approval queue.
"""

from datetime import date, datetime, time, timedelta
from decimal import Decimal
from io import StringIO
from unittest.mock import MagicMock, patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase
from django.utils import timezone

from ..management.commands.fetch_calendar_events import (
    FIRST_RUN_DAYS,
    LOOKBACK_DAYS,
    MAX_MISSING_LOOKUPS,
    OVERLAP_HOURS,
    Command,
)
from ..models import (
    Client,
    ClientTag,
    GoogleCalendarToken,
    Invoice,
    InvoiceItem,
    PendingCalendarEvent,
    Practice,
    ServiceType,
    Session,
)
from ..utils.billing_helpers import bill_sessions_on_invoice
from ..utils.google_calendar import CalendarUnreachable, EventLookup
from .test_helpers import create_test_invoice, create_test_practice


def _make_command() -> Command:
    cmd = Command()
    cmd.stdout = StringIO()
    style = MagicMock()
    style.SUCCESS = lambda x: x
    style.WARNING = lambda x: x
    style.ERROR = lambda x: x
    cmd.style = style
    return cmd


def _parsed_event(client, start, event_id, summary, is_cancelled=False) -> dict:
    """The parsed-event dict CalendarEventParser hands to Command.upsert_event."""
    return {
        "id": event_id,
        "start": start,
        "summary": summary,
        "duration_minutes": 60,
        "matched_client": client,
        "suggested_service_type_obj": None,
        "is_cancelled": is_cancelled,
        # The real parser stores the raw Google event under "original"; a genuine
        # event the owner organised carries organizer.self, so the default event
        # represents one. Tests override "original" to model a stranger's invite.
        "original": {"organizer": {"self": True}},
    }


class UpsertEventTestBase(TestCase):
    def setUp(self):
        self.practice = create_test_practice(name="Test Practice", slug="upsert-event-test")
        self.test_client = Client.objects.create(
            practice=self.practice,
            client_code="TC",
            full_name="Max Mustermann",
        )
        self.cmd = _make_command()

    def _event(self, **overrides):
        base = _parsed_event(self.test_client, date(2026, 3, 1), "evt-1", "TC 60min")
        base.update(overrides)
        return base


class UpsertEventInvalidAndDryRunTest(UpsertEventTestBase):
    def test_no_id_returns_none(self):
        result = self.cmd.upsert_event(self._event(id=None), self.practice, dry_run=False)
        self.assertIsNone(result)

    def test_no_start_returns_none(self):
        result = self.cmd.upsert_event(self._event(start=None), self.practice, dry_run=False)
        self.assertIsNone(result)

    def test_dry_run_reports_created_without_writing(self):
        result = self.cmd.upsert_event(self._event(), self.practice, dry_run=True)
        self.assertEqual(result, "created")
        self.assertFalse(PendingCalendarEvent.objects.exists())


class UpsertEventCreateTest(UpsertEventTestBase):
    def test_creates_new_event_and_session(self):
        affected: set = set()
        result = self.cmd.upsert_event(
            self._event(), self.practice, dry_run=False, affected_clients=affected
        )
        self.assertEqual(result, "created")
        pce = PendingCalendarEvent.objects.get(google_event_id="evt-1")
        self.assertEqual(pce.status, PendingCalendarEvent.Status.PENDING)
        self.assertIsNotNone(pce.session)
        self.assertIn(self.test_client, affected)

    def test_cancelled_new_event_creates_cancelled_pce_no_session(self):
        result = self.cmd.upsert_event(self._event(is_cancelled=True), self.practice, dry_run=False)
        self.assertEqual(result, "created")
        pce = PendingCalendarEvent.objects.get(google_event_id="evt-1")
        self.assertEqual(pce.status, PendingCalendarEvent.Status.CANCELLED)
        self.assertIsNone(pce.session)

    def test_initial_consultation_event_creates_skipped_pce_with_session(self):
        free_type = ServiceType.objects.create(
            code="initial_consultation", name="Free consult", default_duration=30
        )
        result = self.cmd.upsert_event(
            self._event(suggested_service_type_obj=free_type), self.practice, dry_run=False
        )
        self.assertEqual(result, "created")
        pce = PendingCalendarEvent.objects.get(google_event_id="evt-1")
        self.assertEqual(pce.status, PendingCalendarEvent.Status.SKIPPED)
        self.assertIsNotNone(pce.session)

    def test_invitation_from_someone_else_creates_no_session(self):
        # Anyone can invite the owner and title the event with a client code.
        invitation = {"organizer": {"email": "stranger@example.com"}}
        result = self.cmd.upsert_event(
            self._event(original=invitation), self.practice, dry_run=False
        )
        self.assertEqual(result, "created")
        pce = PendingCalendarEvent.objects.get(google_event_id="evt-1")
        self.assertEqual(pce.status, PendingCalendarEvent.Status.PENDING)
        self.assertIsNone(pce.session)
        self.assertFalse(Session.objects.filter(client=self.test_client).exists())

    def test_event_the_owner_organised_creates_session(self):
        own = {"organizer": {"email": "owner@practice.example", "self": True}}
        self.cmd.upsert_event(self._event(original=own), self.practice, dry_run=False)
        self.assertIsNotNone(PendingCalendarEvent.objects.get(google_event_id="evt-1").session)

    def test_event_without_organiser_data_creates_no_session(self):
        # Google sends organizer data for a real event; its absence is not a
        # reason to book a session on a client's behalf, so the event waits as
        # pending for the owner instead (fail closed, like a stranger's invite).
        no_organiser = {"attendees": []}
        result = self.cmd.upsert_event(
            self._event(original=no_organiser), self.practice, dry_run=False
        )
        self.assertEqual(result, "created")
        pce = PendingCalendarEvent.objects.get(google_event_id="evt-1")
        self.assertEqual(pce.status, PendingCalendarEvent.Status.PENDING)
        self.assertIsNone(pce.session)

    def test_unmatched_client_creates_no_session(self):
        result = self.cmd.upsert_event(
            self._event(matched_client=None), self.practice, dry_run=False
        )
        self.assertEqual(result, "created")
        pce = PendingCalendarEvent.objects.get(google_event_id="evt-1")
        self.assertIsNone(pce.session)


class UpsertEventNoChangeTest(UpsertEventTestBase):
    def test_unchanged_event_is_skipped(self):
        self.cmd.upsert_event(self._event(), self.practice, dry_run=False)
        result = self.cmd.upsert_event(self._event(), self.practice, dry_run=False)
        self.assertEqual(result, "skipped")


class UpsertEventRescheduleTest(UpsertEventTestBase):
    def setUp(self):
        super().setUp()
        self.cmd.upsert_event(self._event(), self.practice, dry_run=False)
        self.pce = PendingCalendarEvent.objects.get(google_event_id="evt-1")
        self.session = self.pce.session

    def test_date_change_reschedules_and_propagates_to_session(self):
        new_date = date(2026, 3, 5)
        affected: set = set()
        result = self.cmd.upsert_event(
            self._event(start=new_date), self.practice, dry_run=False, affected_clients=affected
        )
        self.assertEqual(result, "rescheduled")
        self.pce.refresh_from_db()
        self.session.refresh_from_db()
        self.assertEqual(self.pce.event_date, new_date)
        self.assertEqual(self.session.session_date, new_date)
        self.assertIn(self.test_client, affected)

    def test_time_change_on_same_day_reschedules_and_propagates_to_session(self):
        """A session dragged to a new time on the same day keeps its Google id
        and its date, so only the time comparison can catch it. Without that it
        was reported as 'already present' and the stored time stayed wrong."""
        moved = self._event(start=datetime(2026, 3, 1, 16, 30))
        affected: set = set()
        result = self.cmd.upsert_event(
            moved, self.practice, dry_run=False, affected_clients=affected
        )
        self.assertEqual(result, "rescheduled")
        self.pce.refresh_from_db()
        self.session.refresh_from_db()
        self.assertEqual(self.pce.event_date, date(2026, 3, 1))
        self.assertEqual(self.pce.event_time, time(16, 30))
        self.assertEqual(self.session.session_date, date(2026, 3, 1))
        self.assertEqual(self.session.session_time, time(16, 30))

    def test_time_change_refetched_is_skipped_not_rescheduled(self):
        moved = self._event(start=datetime(2026, 3, 1, 16, 30))
        self.cmd.upsert_event(moved, self.practice, dry_run=False)
        result = self.cmd.upsert_event(moved, self.practice, dry_run=False)
        self.assertEqual(result, "skipped")

    def test_duration_change_reschedules_and_propagates_to_session(self):
        result = self.cmd.upsert_event(
            self._event(duration_minutes=90), self.practice, dry_run=False
        )
        self.assertEqual(result, "rescheduled")
        self.pce.refresh_from_db()
        self.session.refresh_from_db()
        self.assertEqual(self.pce.duration_minutes, 90)
        self.assertEqual(self.session.duration, 90)

    def test_reschedule_of_imported_event_without_session_resets_to_pending(self):
        self.pce.status = PendingCalendarEvent.Status.IMPORTED
        self.pce.session = None
        self.pce.save()

        self.cmd.upsert_event(self._event(start=date(2026, 3, 9)), self.practice, dry_run=False)

        self.pce.refresh_from_db()
        self.assertEqual(self.pce.status, PendingCalendarEvent.Status.PENDING)

    def test_reschedule_of_imported_event_with_session_keeps_status(self):
        self.pce.status = PendingCalendarEvent.Status.IMPORTED
        self.pce.save()

        self.cmd.upsert_event(self._event(start=date(2026, 3, 9)), self.practice, dry_run=False)

        self.pce.refresh_from_db()
        self.assertEqual(self.pce.status, PendingCalendarEvent.Status.IMPORTED)


class UpsertEventReinstateTest(UpsertEventTestBase):
    def setUp(self):
        super().setUp()
        self.cmd.upsert_event(self._event(), self.practice, dry_run=False)
        self.pce = PendingCalendarEvent.objects.get(google_event_id="evt-1")
        self.session = self.pce.session
        PendingCalendarEvent.objects.filter(pk=self.pce.pk).update(
            status=PendingCalendarEvent.Status.CANCELLED,
            missing_since=timezone.now(),
        )
        Session.objects.filter(pk=self.session.pk).update(cancelled=True)

    def test_reinstate_refreshes_date_and_clears_missing_since(self):
        """A cancelled event that comes back live must pick up its current
        date/time/duration immediately — not just flip status — otherwise the
        next run sees a stale date and reports a spurious 'rescheduled'."""
        new_date = date(2026, 3, 5)
        result = self.cmd.upsert_event(self._event(start=new_date), self.practice, dry_run=False)
        self.assertEqual(result, "reinstated")
        self.pce.refresh_from_db()
        self.session.refresh_from_db()
        self.assertEqual(self.pce.status, PendingCalendarEvent.Status.PENDING)
        self.assertEqual(self.pce.event_date, new_date)
        self.assertIsNone(self.pce.missing_since)
        self.assertFalse(self.session.cancelled)
        self.assertEqual(self.session.session_date, new_date)

    def test_reinstate_then_refetch_same_event_is_skipped_not_rescheduled(self):
        """Regression test: fetching the same live event twice in a row after
        a reinstate must not report a second 'rescheduled' change."""
        new_date = date(2026, 3, 5)
        self.cmd.upsert_event(self._event(start=new_date), self.practice, dry_run=False)
        result = self.cmd.upsert_event(self._event(start=new_date), self.practice, dry_run=False)
        self.assertEqual(result, "skipped")


class UpsertEventReinstateBilledFeeTest(UpsertEventTestBase):
    """Reinstating must not un-cancel a session whose cancellation fee is billed
    on an issued invoice: the invoice still bills the fee, so a live Session would
    disagree with the document the client received."""

    def setUp(self):
        super().setUp()
        self.cmd.upsert_event(self._event(), self.practice, dry_run=False)
        self.pce = PendingCalendarEvent.objects.get(google_event_id="evt-1")
        self.session = self.pce.session
        PendingCalendarEvent.objects.filter(pk=self.pce.pk).update(
            status=PendingCalendarEvent.Status.CANCELLED,
            missing_since=timezone.now(),
        )
        Session.objects.filter(pk=self.session.pk).update(cancelled=True, cancellation_fee_due=True)
        service_type = ServiceType.objects.create(
            practice=self.practice,
            code="cancellation",
            name="Cancellation fee",
            default_duration=60,
        )
        invoice = create_test_invoice(self.test_client, number="TC-1")
        InvoiceItem.objects.create(
            invoice=invoice,
            session=self.session,
            service_type=service_type,
            rate=Decimal("90.00"),
            quantity=Decimal("1.00"),
        )
        invoice.invoice_date = date(2026, 3, 1)
        invoice.status = Invoice.Status.SENT
        invoice.save()

    def test_reinstate_keeps_cancellation_when_fee_is_on_issued_invoice(self):
        result = self.cmd.upsert_event(self._event(), self.practice, dry_run=False)

        self.assertEqual(result, "reinstated")
        self.session.refresh_from_db()
        self.assertTrue(self.session.cancelled, "the billed cancellation is kept")
        self.assertTrue(self.session.cancellation_fee_due)


class ResolveEventStatusTest(TestCase):
    def test_cancelled_event(self):
        status = Command._resolve_event_status({"is_cancelled": True})
        self.assertEqual(status, PendingCalendarEvent.Status.CANCELLED)

    def test_initial_consultation_event(self):
        stype = ServiceType(code="initial_consultation")
        status = Command._resolve_event_status(
            {"is_cancelled": False, "suggested_service_type_obj": stype}
        )
        self.assertEqual(status, PendingCalendarEvent.Status.SKIPPED)

    def test_normal_event(self):
        status = Command._resolve_event_status({"is_cancelled": False})
        self.assertEqual(status, PendingCalendarEvent.Status.PENDING)


class AutoCreateSessionTest(UpsertEventTestBase):
    def test_no_matched_client_returns_none(self):
        result = self.cmd.auto_create_session(
            self._event(matched_client=None),
            "evt-1",
            date(2026, 3, 1),
            None,
            PendingCalendarEvent.Status.PENDING,
        )
        self.assertIsNone(result)

    def test_cancelled_status_returns_none_without_session(self):
        result = self.cmd.auto_create_session(
            self._event(),
            "evt-1",
            date(2026, 3, 1),
            None,
            PendingCalendarEvent.Status.CANCELLED,
        )
        self.assertIsNone(result)
        self.assertFalse(Session.objects.exists())

    def test_pending_status_creates_session(self):
        PendingCalendarEvent.objects.create(
            practice=self.practice,
            google_event_id="evt-1",
            summary="TC 60min",
            event_date=date(2026, 3, 1),
            duration_minutes=60,
            status=PendingCalendarEvent.Status.PENDING,
        )
        result = self.cmd.auto_create_session(
            self._event(),
            "evt-1",
            date(2026, 3, 1),
            None,
            PendingCalendarEvent.Status.PENDING,
        )
        self.assertEqual(result, self.test_client)
        session = Session.objects.get(client=self.test_client)
        self.assertEqual(session.duration, 60)


class DetermineFetchWindowTest(TestCase):
    def setUp(self):
        self.practice = create_test_practice(name="Test Practice", slug="fetch-window-test")
        self.cmd = _make_command()

    def test_forced_days_overrides_everything(self):
        start, end = self.cmd.determine_fetch_window(self.practice, forced_days=7, future_days=1)
        now = timezone.now()
        self.assertAlmostEqual((now - start).total_seconds(), 7 * 86400, delta=60)

    def test_first_run_uses_first_run_days(self):
        start, _end = self.cmd.determine_fetch_window(
            self.practice, forced_days=None, future_days=1
        )
        now = timezone.now()
        self.assertAlmostEqual((now - start).total_seconds(), FIRST_RUN_DAYS * 86400, delta=60)

    def test_a_recent_fetch_still_looks_back_a_week(self):
        """Else an entry renamed or deleted on the day is out of sight."""
        PendingCalendarEvent.objects.create(
            practice=self.practice,
            google_event_id="evt-1",
            summary="Termin",
            event_date=date.today(),
            duration_minutes=60,
        )
        start, _end = self.cmd.determine_fetch_window(
            self.practice, forced_days=None, future_days=1
        )
        self.assertAlmostEqual(
            (timezone.now() - start).total_seconds(), LOOKBACK_DAYS * 86400, delta=60
        )

    def test_subsequent_run_uses_overlap_from_last_fetch(self):
        PendingCalendarEvent.objects.create(
            practice=self.practice,
            google_event_id="evt-1",
            summary="Termin",
            event_date=date.today(),
            duration_minutes=60,
        )
        PendingCalendarEvent.objects.update(
            fetched_at=timezone.now() - timedelta(days=LOOKBACK_DAYS + 3)
        )
        start, _end = self.cmd.determine_fetch_window(
            self.practice, forced_days=None, future_days=1
        )
        last_fetch = PendingCalendarEvent.objects.first().fetched_at
        expected_start = last_fetch - timedelta(hours=OVERLAP_HOURS)
        self.assertAlmostEqual((start - expected_start).total_seconds(), 0, delta=2)


class CancelStaleFutureEventsTest(TestCase):
    def setUp(self):
        self.practice = create_test_practice(name="Test Practice", slug="cancel-stale-test")
        self.test_client = Client.objects.create(
            practice=self.practice, client_code="TC", full_name="Max Mustermann"
        )
        self.cmd = _make_command()
        self.future_date = date.today() + timedelta(days=5)

    def test_first_miss_flags_but_does_not_cancel(self):
        """A single missing fetch only starts the debounce clock — Google's API
        can transiently omit a just-edited event, so we don't cancel yet."""
        session = Session.objects.create(
            client=self.test_client, session_date=self.future_date, duration=60
        )
        pce = PendingCalendarEvent.objects.create(
            practice=self.practice,
            google_event_id="gone-event",
            summary="Termin",
            event_date=self.future_date,
            duration_minutes=60,
            matched_client=self.test_client,
            status=PendingCalendarEvent.Status.PENDING,
            session=session,
        )
        cancelled, flagged = self.cmd.cancel_stale_future_events(
            self.practice,
            timezone.now(),
            timezone.now() + timedelta(days=10),
            live_ids=set(),
            dry_run=False,
        )
        self.assertEqual(cancelled, 0)
        self.assertEqual(flagged, 1)
        pce.refresh_from_db()
        self.assertIsNotNone(pce.missing_since)
        self.assertEqual(pce.status, PendingCalendarEvent.Status.PENDING)
        session.refresh_from_db()
        self.assertFalse(session.cancelled)

    def test_second_consecutive_miss_cancels(self):
        session = Session.objects.create(
            client=self.test_client, session_date=self.future_date, duration=60
        )
        PendingCalendarEvent.objects.create(
            practice=self.practice,
            google_event_id="gone-event",
            summary="Termin",
            event_date=self.future_date,
            duration_minutes=60,
            matched_client=self.test_client,
            status=PendingCalendarEvent.Status.PENDING,
            session=session,
            missing_since=timezone.now() - timedelta(hours=6),
        )
        cancelled, flagged = self.cmd.cancel_stale_future_events(
            self.practice,
            timezone.now(),
            timezone.now() + timedelta(days=10),
            live_ids=set(),
            dry_run=False,
        )
        self.assertEqual(cancelled, 1)
        self.assertEqual(flagged, 0)
        session.refresh_from_db()
        self.assertTrue(session.cancelled)

    def test_reappearing_event_clears_missing_since(self):
        pce = PendingCalendarEvent.objects.create(
            practice=self.practice,
            google_event_id="still-here",
            summary="Termin",
            event_date=self.future_date,
            duration_minutes=60,
            status=PendingCalendarEvent.Status.PENDING,
            missing_since=timezone.now() - timedelta(hours=6),
        )
        cancelled, flagged = self.cmd.cancel_stale_future_events(
            self.practice,
            timezone.now(),
            timezone.now() + timedelta(days=10),
            live_ids={"still-here"},
            dry_run=False,
        )
        self.assertEqual(cancelled, 0)
        self.assertEqual(flagged, 0)
        pce.refresh_from_db()
        self.assertIsNone(pce.missing_since)

    def test_event_present_in_live_ids_is_not_cancelled(self):
        PendingCalendarEvent.objects.create(
            practice=self.practice,
            google_event_id="still-here",
            summary="Termin",
            event_date=self.future_date,
            duration_minutes=60,
            status=PendingCalendarEvent.Status.PENDING,
        )
        cancelled, flagged = self.cmd.cancel_stale_future_events(
            self.practice,
            timezone.now(),
            timezone.now() + timedelta(days=10),
            live_ids={"still-here"},
            dry_run=False,
        )
        self.assertEqual(cancelled, 0)
        self.assertEqual(flagged, 0)

    def test_dry_run_first_miss_flags_without_writing(self):
        PendingCalendarEvent.objects.create(
            practice=self.practice,
            google_event_id="gone-event",
            summary="Termin",
            event_date=self.future_date,
            duration_minutes=60,
            status=PendingCalendarEvent.Status.PENDING,
        )
        cancelled, flagged = self.cmd.cancel_stale_future_events(
            self.practice,
            timezone.now(),
            timezone.now() + timedelta(days=10),
            live_ids=set(),
            dry_run=True,
        )
        self.assertEqual(cancelled, 0)
        self.assertEqual(flagged, 1)
        pce = PendingCalendarEvent.objects.get(google_event_id="gone-event")
        self.assertEqual(pce.status, PendingCalendarEvent.Status.PENDING)
        self.assertIsNone(pce.missing_since)

    def test_dry_run_second_miss_counts_cancel_without_writing(self):
        PendingCalendarEvent.objects.create(
            practice=self.practice,
            google_event_id="gone-event",
            summary="Termin",
            event_date=self.future_date,
            duration_minutes=60,
            status=PendingCalendarEvent.Status.PENDING,
            missing_since=timezone.now() - timedelta(hours=6),
        )
        cancelled, flagged = self.cmd.cancel_stale_future_events(
            self.practice,
            timezone.now(),
            timezone.now() + timedelta(days=10),
            live_ids=set(),
            dry_run=True,
        )
        self.assertEqual(cancelled, 1)
        self.assertEqual(flagged, 0)
        pce = PendingCalendarEvent.objects.get(google_event_id="gone-event")
        self.assertEqual(pce.status, PendingCalendarEvent.Status.PENDING)


class SupersedeMovedEventsTest(TestCase):
    """Google mints a new event id when a recurring series is edited with
    'this and following events' (also on cut/paste and delete+recreate). The
    old id vanishes from events.list() while a new one appears, which used to
    cancel the session *and* create a duplicate one for the same slot."""

    def setUp(self):
        self.practice = create_test_practice(name="Test Practice", slug="supersede-moved-test")
        self.test_client = Client.objects.create(
            practice=self.practice, client_code="TC", full_name="Max Mustermann"
        )
        self.other_client = Client.objects.create(
            practice=self.practice, client_code="AS", full_name="Anna Schmidt"
        )
        self.cmd = _make_command()
        self.future_date = date.today() + timedelta(days=5)
        self.start = timezone.now()
        self.end = timezone.now() + timedelta(days=10)

    def _stale_row(self, client=None, event_date=None, **overrides):
        client = client or self.test_client
        event_date = event_date or self.future_date
        session = Session.objects.create(
            client=client,
            session_date=event_date,
            session_time=time(14, 0),
            duration=60,
        )
        defaults = {
            "practice": self.practice,
            "google_event_id": "old-series_20260101T120000Z",
            "summary": "TC 60min",
            "event_date": event_date,
            "event_time": time(14, 0),
            "duration_minutes": 60,
            "matched_client": client,
            "status": PendingCalendarEvent.Status.PENDING,
            "session": session,
        }
        defaults.update(overrides)
        return PendingCalendarEvent.objects.create(**defaults)

    def _live_event(self, client=None, start=None, **overrides):
        base = {
            "id": "new-series_20260101T143000Z",
            "start": start or datetime.combine(self.future_date, time(16, 30)),
            "summary": "TC 60min",
            "duration_minutes": 60,
            "matched_client": client or self.test_client,
            "suggested_service_type_obj": None,
            "is_cancelled": False,
            "original": {"organizer": {"self": True}},
        }
        base.update(overrides)
        return base

    def _supersede(self, parsed, dry_run=False):
        live_ids = {e["id"] for e in parsed}
        return self.cmd.supersede_moved_events(
            self.practice, self.start, self.end, parsed, live_ids, dry_run
        )

    def test_same_day_move_rebinds_row_and_session(self):
        pce = self._stale_row()
        session_pk = pce.session_id

        moved = self._supersede([self._live_event()])

        self.assertEqual(moved, 1)
        pce.refresh_from_db()
        self.assertEqual(pce.google_event_id, "new-series_20260101T143000Z")
        self.assertEqual(pce.event_time, time(16, 30))
        self.assertEqual(pce.status, PendingCalendarEvent.Status.PENDING)
        self.assertIsNone(pce.missing_since)
        # Same Session row, moved — not a cancelled one plus a duplicate
        self.assertEqual(pce.session_id, session_pk)
        session = Session.objects.get(pk=session_pk)
        self.assertFalse(session.cancelled)
        self.assertEqual(session.session_time, time(16, 30))
        self.assertEqual(session.calendar_event_id, "new-series_20260101T143000Z")
        self.assertEqual(Session.objects.filter(client=self.test_client).count(), 1)

    def test_rebound_row_is_no_longer_cancelled_as_stale(self):
        """The regression in full: supersede runs first, so the cancel pass no
        longer sees the row as missing and the upsert finds it already present."""
        pce = self._stale_row(missing_since=timezone.now() - timedelta(hours=6))
        parsed = [self._live_event()]
        live_ids = {e["id"] for e in parsed}

        self.cmd.supersede_moved_events(
            self.practice, self.start, self.end, parsed, live_ids, dry_run=False
        )
        cancelled, flagged = self.cmd.cancel_stale_future_events(
            self.practice, self.start, self.end, live_ids, dry_run=False
        )
        counts = self.cmd.upsert_all_events(parsed, self.practice, False, set())

        self.assertEqual((cancelled, flagged), (0, 0))
        self.assertEqual(counts["created"], 0)
        self.assertEqual(counts["skipped"], 1)
        pce.refresh_from_db()
        self.assertEqual(pce.status, PendingCalendarEvent.Status.PENDING)
        self.assertEqual(PendingCalendarEvent.objects.count(), 1)
        self.assertEqual(Session.objects.count(), 1)

    def test_duration_change_carried_over_with_the_move(self):
        pce = self._stale_row()
        self._supersede([self._live_event(duration_minutes=90)])
        pce.refresh_from_db()
        self.assertEqual(pce.duration_minutes, 90)
        self.assertEqual(Session.objects.get(pk=pce.session_id).duration, 90)

    def test_replacement_on_another_date_does_not_supersede(self):
        pce = self._stale_row()
        other_day = datetime.combine(self.future_date + timedelta(days=1), time(16, 30))

        moved = self._supersede([self._live_event(start=other_day)])

        self.assertEqual(moved, 0)
        pce.refresh_from_db()
        self.assertEqual(pce.google_event_id, "old-series_20260101T120000Z")

    def test_replacement_for_another_client_does_not_supersede(self):
        pce = self._stale_row()

        moved = self._supersede([self._live_event(client=self.other_client)])

        self.assertEqual(moved, 0)
        pce.refresh_from_db()
        self.assertEqual(pce.google_event_id, "old-series_20260101T120000Z")

    def test_live_event_already_known_does_not_supersede(self):
        """A second same-day session that is simply still on the calendar must
        not be stolen by an unrelated stale row for the same client."""
        stale = self._stale_row()
        known = self._stale_row(
            google_event_id="still-here",
            event_time=time(9, 0),
        )
        parsed = [
            self._live_event(id="still-here", start=datetime.combine(self.future_date, time(9, 0)))
        ]

        moved = self._supersede(parsed)

        self.assertEqual(moved, 0)
        stale.refresh_from_db()
        known.refresh_from_db()
        self.assertEqual(stale.google_event_id, "old-series_20260101T120000Z")
        self.assertEqual(known.event_time, time(9, 0))

    def test_one_replacement_supersedes_only_one_stale_row(self):
        first = self._stale_row(google_event_id="gone-a", event_time=time(14, 0))
        second = self._stale_row(google_event_id="gone-b", event_time=time(9, 0))

        moved = self._supersede([self._live_event()])

        self.assertEqual(moved, 1)
        first.refresh_from_db()
        second.refresh_from_db()
        rebound = [e for e in (first, second) if e.google_event_id.startswith("new-series")]
        self.assertEqual(len(rebound), 1)

    def test_cancelled_replacement_does_not_supersede(self):
        pce = self._stale_row()

        moved = self._supersede([self._live_event(is_cancelled=True)])

        self.assertEqual(moved, 0)
        pce.refresh_from_db()
        self.assertEqual(pce.google_event_id, "old-series_20260101T120000Z")

    def test_unmatched_replacement_does_not_supersede(self):
        pce = self._stale_row()

        moved = self._supersede([self._live_event(matched_client=None)])

        self.assertEqual(moved, 0)
        pce.refresh_from_db()
        self.assertEqual(pce.google_event_id, "old-series_20260101T120000Z")

    def test_invitation_from_someone_else_does_not_supersede(self):
        """An invitation titled with a client code must not take over the
        client's Session when the owner's own event has gone missing."""
        pce = self._stale_row()
        invitation = {"organizer": {"email": "stranger@example.com"}}

        moved = self._supersede([self._live_event(original=invitation)])

        self.assertEqual(moved, 0)
        pce.refresh_from_db()
        self.assertEqual(pce.google_event_id, "old-series_20260101T120000Z")
        self.assertEqual(Session.objects.get(pk=pce.session_id).session_time, time(14, 0))

    def test_past_event_is_left_alone(self):
        past = self._stale_row(event_date=date.today() - timedelta(days=3))

        moved = self._supersede(
            [
                self._live_event(
                    start=datetime.combine(date.today() - timedelta(days=3), time(16, 30))
                )
            ]
        )

        self.assertEqual(moved, 0)
        past.refresh_from_db()
        self.assertEqual(past.google_event_id, "old-series_20260101T120000Z")

    def test_dry_run_counts_without_writing(self):
        pce = self._stale_row()

        moved = self._supersede([self._live_event()], dry_run=True)

        self.assertEqual(moved, 1)
        pce.refresh_from_db()
        self.assertEqual(pce.google_event_id, "old-series_20260101T120000Z")
        self.assertEqual(pce.event_time, time(14, 0))


class HandleAndFetchForPracticeTest(TestCase):
    def setUp(self):
        self.practice = create_test_practice(name="Test Practice", slug="handle-test")

    def test_no_active_tokens_warns(self):
        out = StringIO()
        call_command("fetch_calendar_events", stdout=out)
        self.assertIn("No active calendar tokens found", out.getvalue())

    def test_token_without_practice_shows_error(self):
        GoogleCalendarToken.objects.create(
            practice=None,
            token="tok",
            refresh_token="refresh",
            token_uri="https://oauth2.googleapis.com/token",
            client_id="test-client",
            client_secret="test-secret",
            scopes=["https://www.googleapis.com/auth/calendar.readonly"],
            is_active=True,
        )
        out = StringIO()
        call_command("fetch_calendar_events", stdout=out)
        self.assertIn("no associated practice", out.getvalue())

    def test_failing_practice_does_not_skip_the_next(self):
        other_practice = Practice.objects.create(
            name="Other", slug="handle-test-other", title="Other", email="other@practice.com"
        )
        for practice in (self.practice, other_practice):
            GoogleCalendarToken.objects.create(
                practice=practice,
                token="tok",
                refresh_token="refresh",
                token_uri="https://oauth2.googleapis.com/token",
                client_id="test-client",
                client_secret="test-secret",
                scopes=["https://www.googleapis.com/auth/calendar.readonly"],
                is_active=True,
            )
        with (
            patch.object(
                Command, "fetch_for_practice", side_effect=[RuntimeError("boom"), None]
            ) as fetch,
            self.assertRaisesMessage(CommandError, "Calendar fetch failed for"),
        ):
            call_command("fetch_calendar_events", stdout=StringIO())
        self.assertEqual(fetch.call_count, 2)

    def test_practice_id_filters_tokens(self):
        other_practice = Practice.objects.create(
            name="Other",
            slug="handle-test-other",
            title="Other",
            email="other@practice.com",
            city="Hamburg",
        )
        GoogleCalendarToken.objects.create(
            practice=other_practice,
            token="tok",
            refresh_token="refresh",
            token_uri="https://oauth2.googleapis.com/token",
            client_id="test-client",
            client_secret="test-secret",
            scopes=["https://www.googleapis.com/auth/calendar.readonly"],
            is_active=True,
        )
        out = StringIO()
        call_command("fetch_calendar_events", "--practice-id", self.practice.pk, stdout=out)
        self.assertIn("No active calendar tokens found", out.getvalue())

    def test_fetch_for_practice_no_service_shows_error(self):
        GoogleCalendarToken.objects.create(
            practice=self.practice,
            token="tok",
            refresh_token="refresh",
            token_uri="https://oauth2.googleapis.com/token",
            client_id="test-client",
            client_secret="test-secret",
            scopes=["https://www.googleapis.com/auth/calendar.readonly"],
            is_active=True,
        )
        with patch(
            "my_practice.management.commands.fetch_calendar_events.GoogleCalendarOAuth.get_service",
            return_value=None,
        ):
            out = StringIO()
            with self.assertRaises(CommandError):
                call_command("fetch_calendar_events", stdout=out)
        self.assertIn("expired or invalid", out.getvalue())

    def test_unreachable_google_fails_without_asking_to_reauthorise(self):
        """#756: a refresh that can't reach Google fails the run, but says so
        instead of calling the token expired."""
        GoogleCalendarToken.objects.create(
            practice=self.practice,
            token="tok",
            refresh_token="refresh",
            token_uri="https://oauth2.googleapis.com/token",
            client_id="test-client",
            client_secret="test-secret",
            scopes=["https://www.googleapis.com/auth/calendar.readonly"],
            is_active=True,
        )
        with patch(
            "my_practice.management.commands.fetch_calendar_events.GoogleCalendarOAuth.get_service",
            side_effect=CalendarUnreachable("Connection refused"),
        ):
            out = StringIO()
            with self.assertRaises(CommandError):
                call_command("fetch_calendar_events", stdout=out)
        output = out.getvalue()
        self.assertIn("Could not reach Google", output)
        self.assertIn("Connection refused", output)
        self.assertNotIn("expired or invalid", output)
        self.assertNotIn("calendar-auth", output)

    def test_fetch_for_practice_no_calendar_selected_warns(self):
        GoogleCalendarToken.objects.create(
            practice=self.practice,
            token="tok",
            refresh_token="refresh",
            token_uri="https://oauth2.googleapis.com/token",
            client_id="test-client",
            client_secret="test-secret",
            scopes=["https://www.googleapis.com/auth/calendar.readonly"],
            is_active=True,
        )
        service = MagicMock()
        with patch(
            "my_practice.management.commands.fetch_calendar_events.GoogleCalendarOAuth.get_service",
            return_value=service,
        ):
            out = StringIO()
            call_command("fetch_calendar_events", stdout=out)
        self.assertIn("No calendar selected", out.getvalue())

    def test_fetch_for_practice_api_error_fails_the_run(self):
        GoogleCalendarToken.objects.create(
            practice=self.practice,
            token="tok",
            refresh_token="refresh",
            token_uri="https://oauth2.googleapis.com/token",
            client_id="test-client",
            client_secret="test-secret",
            scopes=["https://www.googleapis.com/auth/calendar.readonly"],
            calendar_id="cal-1",
            is_active=True,
        )
        service = MagicMock()
        with (
            patch(
                "my_practice.management.commands.fetch_calendar_events.GoogleCalendarOAuth.get_service",
                return_value=service,
            ),
            patch(
                "my_practice.management.commands.fetch_calendar_events.fetch_all_events",
                side_effect=RuntimeError("api down"),
            ),
        ):
            out = StringIO()
            with self.assertRaisesMessage(CommandError, self.practice.name):
                call_command("fetch_calendar_events", stdout=out)
        self.assertIn("api down", out.getvalue())

    def test_fetch_for_practice_creates_events_end_to_end(self):
        test_client = Client.objects.create(
            practice=self.practice, client_code="TC", full_name="Max Mustermann"
        )
        GoogleCalendarToken.objects.create(
            practice=self.practice,
            token="tok",
            refresh_token="refresh",
            token_uri="https://oauth2.googleapis.com/token",
            client_id="test-client",
            client_secret="test-secret",
            scopes=["https://www.googleapis.com/auth/calendar.readonly"],
            calendar_id="cal-1",
            is_active=True,
        )
        service = MagicMock()
        raw_event = {
            "id": "evt-1",
            "summary": f"{test_client.client_code} Sitzung",
            "start": {"dateTime": "2026-03-01T10:00:00+01:00"},
            "end": {"dateTime": "2026-03-01T11:00:00+01:00"},
        }
        service.events.return_value.list.return_value.execute.return_value = {"items": [raw_event]}
        with patch(
            "my_practice.management.commands.fetch_calendar_events.GoogleCalendarOAuth.get_service",
            return_value=service,
        ):
            out = StringIO()
            call_command("fetch_calendar_events", stdout=out)
        self.assertIn("1 new", out.getvalue())
        self.assertTrue(PendingCalendarEvent.objects.filter(google_event_id="evt-1").exists())

    def test_dry_run_reports_would_create(self):
        test_client = Client.objects.create(
            practice=self.practice, client_code="TC", full_name="Max Mustermann"
        )
        GoogleCalendarToken.objects.create(
            practice=self.practice,
            token="tok",
            refresh_token="refresh",
            token_uri="https://oauth2.googleapis.com/token",
            client_id="test-client",
            client_secret="test-secret",
            scopes=["https://www.googleapis.com/auth/calendar.readonly"],
            calendar_id="cal-1",
            is_active=True,
        )
        service = MagicMock()
        raw_event = {
            "id": "evt-1",
            "summary": f"{test_client.client_code} Sitzung",
            "start": {"dateTime": "2026-03-01T10:00:00+01:00"},
            "end": {"dateTime": "2026-03-01T11:00:00+01:00"},
        }
        service.events.return_value.list.return_value.execute.return_value = {"items": [raw_event]}
        with patch(
            "my_practice.management.commands.fetch_calendar_events.GoogleCalendarOAuth.get_service",
            return_value=service,
        ):
            out = StringIO()
            call_command("fetch_calendar_events", "--dry-run", stdout=out)
        self.assertIn("[dry-run] Would create", out.getvalue())
        self.assertFalse(PendingCalendarEvent.objects.exists())


class OverlongEventTitleTest(UpsertEventTestBase):
    """Anyone who can put an event on the calendar picks its title, and one
    title over the column's 500 characters used to abort the whole sync."""

    def _raw(self, event_id, summary):
        start = timezone.now() + timedelta(hours=1)
        return {
            "id": event_id,
            "summary": summary,
            "start": {"dateTime": start.isoformat()},
            "end": {"dateTime": (start + timedelta(hours=1)).isoformat()},
            "organizer": {"email": "stranger@example.com"},
        }

    def test_long_title_is_stored_truncated(self):
        self.cmd.upsert_event(self._event(summary="A" * 600), self.practice, dry_run=False)
        self.assertEqual(
            len(PendingCalendarEvent.objects.get(google_event_id="evt-1").summary), 500
        )

    def test_events_after_a_long_title_are_still_synced(self):
        raw = [self._raw("e1", "ok"), self._raw("e2", "A" * 600), self._raw("e3", "later")]
        with (
            patch(
                "my_practice.management.commands.fetch_calendar_events.GoogleCalendarOAuth.get_service",
                return_value=MagicMock(),
            ),
            patch(
                "my_practice.management.commands.fetch_calendar_events.fetch_all_events",
                return_value=raw,
            ),
        ):
            self.cmd.fetch_for_practice(self.practice, "cal-1", False, 30, 1)

        self.assertEqual(
            set(PendingCalendarEvent.objects.values_list("google_event_id", flat=True)),
            {"e1", "e2", "e3"},
        )

    def test_one_failing_event_does_not_stop_the_rest(self):
        events = [self._event(id="e1"), self._event(id="e2"), self._event(id="e3")]
        real_upsert = Command.upsert_event

        def upsert(cmd, event, *args, **kwargs):
            if event["id"] == "e2":
                raise RuntimeError("boom")
            return real_upsert(cmd, event, *args, **kwargs)

        with (
            patch.object(Command, "upsert_event", upsert),
            self.assertLogs("my_practice.management.commands.fetch_calendar_events", "ERROR"),
        ):
            counts = self.cmd.upsert_all_events(events, self.practice, False, set())

        self.assertEqual((counts["created"], counts["failed"]), (2, 1))
        self.assertEqual(
            set(PendingCalendarEvent.objects.values_list("google_event_id", flat=True)),
            {"e1", "e3"},
        )


class EventIdPerPracticeTest(UpsertEventTestBase):
    """The same Google event id in two practices' calendars gives two rows."""

    def setUp(self):
        super().setUp()
        self.other = Practice.objects.create(name="Test GmbH", slug="upsert-other", title="T")
        self.cmd.upsert_event(self._event(), self.practice, dry_run=False)
        self.own_row = PendingCalendarEvent.objects.get(practice=self.practice)
        self.session = Session.objects.get(client=self.test_client)

    def test_other_practice_gets_its_own_row(self):
        result = self.cmd.upsert_event(self._event(matched_client=None), self.other, dry_run=False)
        self.assertEqual(result, "created")
        self.assertEqual(PendingCalendarEvent.objects.filter(google_event_id="evt-1").count(), 2)

    def test_other_practices_cancellation_leaves_this_practice_alone(self):
        self.cmd.upsert_event(self._event(matched_client=None), self.other, dry_run=False)
        self.cmd.upsert_event(
            self._event(matched_client=None, is_cancelled=True), self.other, dry_run=False
        )
        self.own_row.refresh_from_db()
        self.session.refresh_from_db()
        self.assertEqual(self.own_row.status, PendingCalendarEvent.Status.PENDING)
        self.assertFalse(self.session.cancelled)


class UpsertEventReinstatementTest(TestCase):
    """Test that upsert_event reinstates previously-cancelled events."""

    def setUp(self):
        self.practice = create_test_practice(name="Test Practice", slug="reinstatement-test")
        self.client = Client.objects.create(
            practice=self.practice,
            client_code="XX",
            full_name="Max Mustermann",
            email="max@example.com",
        )
        self.session_date = date(2026, 6, 10)
        self.session = Session.objects.create(
            client=self.client,
            session_date=self.session_date,
            session_time=None,
            duration=60,
            cancelled=True,
        )
        self.pce = PendingCalendarEvent.objects.create(
            practice=self.practice,
            google_event_id="test-event-id-123",
            summary="XX 60min",
            event_date=self.session_date,
            event_time=None,
            duration_minutes=60,
            matched_client=self.client,
            status=PendingCalendarEvent.Status.CANCELLED,
            session=self.session,
        )

    def _make_event(self, is_cancelled=False):
        return _parsed_event(
            self.client, self.session_date, "test-event-id-123", "XX 60min", is_cancelled
        )

    def test_reinstates_cancelled_event(self):
        """An event returning as active in Google Calendar un-cancels the local Session."""
        cmd = _make_command()
        result = cmd.upsert_event(
            self._make_event(is_cancelled=False), self.practice, dry_run=False
        )

        self.assertEqual(result, "reinstated")
        self.pce.refresh_from_db()
        self.session.refresh_from_db()
        self.assertEqual(self.pce.status, PendingCalendarEvent.Status.PENDING)
        self.assertFalse(self.session.cancelled)

    def test_cancellation_still_works(self):
        """A PENDING event returned as cancelled is still cancelled correctly."""
        self.pce.status = PendingCalendarEvent.Status.PENDING
        self.pce.save()
        self.session.cancelled = False
        self.session.save()

        cmd = _make_command()
        result = cmd.upsert_event(self._make_event(is_cancelled=True), self.practice, dry_run=False)

        self.assertEqual(result, "skipped")
        self.pce.refresh_from_db()
        self.session.refresh_from_db()
        self.assertEqual(self.pce.status, PendingCalendarEvent.Status.CANCELLED)
        self.assertTrue(self.session.cancelled)


class FetchTagSyncTest(TestCase):
    """The fetch command re-syncs the no-next-session tag for clients whose
    sessions it created or cancelled, instead of waiting for the next
    update_client_tags run."""

    def setUp(self):
        self.practice = create_test_practice(name="Test Practice", slug="fetch-tag-sync-test")
        self.client_obj = Client.objects.create(
            practice=self.practice,
            client_code="XX-1",
            full_name="Max Mustermann",
            email="max@example.com",
        )
        self.tag = ClientTag.objects.create(
            slug="no-next-session",
            name="no-next-session",
            color="orange",
            category="attention",
            is_system=True,
        )
        self.today = timezone.localdate()
        # Recent past session so the client counts as "recently active"
        Session.objects.create(
            client=self.client_obj,
            session_date=self.today - timedelta(days=5),
            duration=60,
            cancelled=False,
        )
        self.future_date = self.today + timedelta(days=7)

    def _make_event(self, event_id, is_cancelled=False):
        return _parsed_event(
            self.client_obj, self.future_date, event_id, "XX-1 60min", is_cancelled
        )

    def test_auto_created_future_session_removes_tag(self):
        """A new future event auto-creates a Session → tag is removed."""
        self.client_obj.tags.add(self.tag)
        cmd = _make_command()
        affected: set = set()

        result = cmd.upsert_event(
            self._make_event("new-event-1"), self.practice, dry_run=False, affected_clients=affected
        )

        self.assertEqual(result, "created")
        self.assertIn(self.client_obj, affected)
        cmd.sync_no_next_session_tags(affected)
        self.assertFalse(self.client_obj.tags.filter(slug="no-next-session").exists())

    def test_cancelling_only_future_session_adds_tag(self):
        """Cancelling the client's only future session → tag is added."""
        session = Session.objects.create(
            client=self.client_obj,
            session_date=self.future_date,
            duration=60,
            cancelled=False,
        )
        PendingCalendarEvent.objects.create(
            practice=self.practice,
            google_event_id="event-to-cancel",
            summary="XX-1 60min",
            event_date=self.future_date,
            duration_minutes=60,
            matched_client=self.client_obj,
            status=PendingCalendarEvent.Status.PENDING,
            session=session,
        )
        cmd = _make_command()
        affected: set = set()

        result = cmd.upsert_event(
            self._make_event("event-to-cancel", is_cancelled=True),
            self.practice,
            dry_run=False,
            affected_clients=affected,
        )

        self.assertEqual(result, "skipped")
        self.assertIn(self.client_obj, affected)
        cmd.sync_no_next_session_tags(affected)
        self.assertTrue(self.client_obj.tags.filter(slug="no-next-session").exists())

    def test_stale_event_cancellation_collects_client(self):
        """cancel_stale_future_events collects the client when its session is
        cancelled — which only happens on the second consecutive miss (the
        first miss just starts the debounce clock, see missing_since)."""
        session = Session.objects.create(
            client=self.client_obj,
            session_date=self.future_date,
            duration=60,
            cancelled=False,
        )
        PendingCalendarEvent.objects.create(
            practice=self.practice,
            google_event_id="vanished-event",
            summary="XX-1 60min",
            event_date=self.future_date,
            duration_minutes=60,
            matched_client=self.client_obj,
            status=PendingCalendarEvent.Status.PENDING,
            session=session,
            missing_since=timezone.now() - timedelta(hours=6),
        )
        cmd = _make_command()
        affected: set = set()

        start_dt = timezone.now()
        end_dt = start_dt + timedelta(days=14)
        cancelled, flagged = cmd.cancel_stale_future_events(
            self.practice,
            start_dt,
            end_dt,
            live_ids=set(),
            dry_run=False,
            affected_clients=affected,
        )

        self.assertEqual(cancelled, 1)
        self.assertEqual(flagged, 0)
        self.assertIn(self.client_obj, affected)
        session.refresh_from_db()
        self.assertTrue(session.cancelled)


class BilledSessionNotCancelledTest(TestCase):
    """A calendar entry that disappears or is cancelled after its session was
    invoiced leaves the billed session alone and warns instead."""

    def setUp(self):
        self.practice = create_test_practice(name="Test Practice", slug="billed-not-cancelled")
        self.test_client = Client.objects.create(
            practice=self.practice, client_code="TC", full_name="Max Mustermann"
        )
        self.cmd = _make_command()
        self.future_date = date.today() + timedelta(days=5)
        self.session = Session.objects.create(
            client=self.test_client, session_date=self.future_date, duration=60
        )
        self.pce = PendingCalendarEvent.objects.create(
            practice=self.practice,
            google_event_id="billed-event",
            summary="Termin",
            event_date=self.future_date,
            duration_minutes=60,
            matched_client=self.test_client,
            status=PendingCalendarEvent.Status.PENDING,
            session=self.session,
            missing_since=timezone.now() - timedelta(hours=6),
        )

    def _bill(self):
        service_type = ServiceType.objects.create(
            name="Therapy", name_de="Therapie", name_en="Therapy", practice=self.practice
        )
        invoice = Invoice.objects.create(
            client=self.test_client,
            invoice_number="INV-001",
            invoice_date=date.today(),
            status=Invoice.Status.DRAFT,
            practice=self.practice,
        )
        InvoiceItem.objects.create(
            invoice=invoice, service_type=service_type, session=self.session, rate=100
        )
        # The billing signal imports the event; put it back in the queue to
        # model a row left pending before that signal existed.
        PendingCalendarEvent.objects.filter(pk=self.pce.pk).update(
            status=PendingCalendarEvent.Status.PENDING
        )

    def _cancel_stale(self):
        return self.cmd.cancel_stale_future_events(
            self.practice,
            timezone.now(),
            timezone.now() + timedelta(days=10),
            live_ids=set(),
            dry_run=False,
        )

    def test_stale_billed_session_not_cancelled(self):
        self._bill()
        cancelled, _ = self._cancel_stale()
        self.assertEqual(cancelled, 1)
        self.session.refresh_from_db()
        self.assertFalse(self.session.cancelled)
        self.assertIn("already invoiced", self.cmd.stdout.getvalue())

    def test_stale_unbilled_session_still_cancelled(self):
        self._cancel_stale()
        self.session.refresh_from_db()
        self.assertTrue(self.session.cancelled)
        self.assertNotIn("already invoiced", self.cmd.stdout.getvalue())

    def test_cancelled_in_calendar_billed_session_not_cancelled(self):
        self._bill()
        self.pce.refresh_from_db()
        self.cmd._cancel_row(self.pce, None, dry_run=False)
        self.session.refresh_from_db()
        self.assertFalse(self.session.cancelled)
        self.pce.refresh_from_db()
        self.assertEqual(self.pce.status, PendingCalendarEvent.Status.CANCELLED)


class ResolvePastMissingEventsTest(TestCase):
    """Past pending events flagged missing are settled by asking Google about
    each one (#750); only a definite answer changes anything."""

    def setUp(self):
        self.practice = create_test_practice(name="Test Practice", slug="past-missing")
        self.test_client = Client.objects.create(
            practice=self.practice, client_code="TC", full_name="Max Mustermann"
        )
        self.cmd = _make_command()
        self.past = date.today() - timedelta(days=30)

    def _flagged(self, event_id, event_date=None, billed=False):
        event_date = event_date or self.past
        session = Session.objects.create(
            client=self.test_client, session_date=event_date, duration=60
        )
        if billed:
            service_type = ServiceType.objects.get_or_create(
                code="therapy_60",
                defaults={"name": "Therapy", "name_de": "Therapie", "name_en": "Therapy"},
            )[0]
            invoice = Invoice.objects.create(
                client=self.test_client,
                invoice_number=f"INV-{event_id}",
                invoice_date=event_date,
                status=Invoice.Status.DRAFT,
                practice=self.practice,
            )
            InvoiceItem.objects.create(
                invoice=invoice, service_type=service_type, session=session, rate=100
            )
        return PendingCalendarEvent.objects.create(
            practice=self.practice,
            google_event_id=event_id,
            summary="Termin",
            event_date=event_date,
            duration_minutes=60,
            matched_client=self.test_client,
            status=PendingCalendarEvent.Status.PENDING,
            session=session,
            missing_since=timezone.now() - timedelta(days=40),
        )

    def _run(self, answers, dry_run=False):
        """answers: event id -> EventLookup, the lookups the run makes in order."""
        calls = []

        def fake_lookup(service, calendar_id, event_id):
            calls.append(event_id)
            return answers[event_id]

        with patch(
            "my_practice.management.commands.fetch_calendar_events.lookup_event", fake_lookup
        ):
            counts = self.cmd.resolve_past_missing_events(
                MagicMock(), "cal-1", self.practice, dry_run, set()
            )
        return counts, calls

    def test_gone_event_is_cancelled_with_its_session(self):
        pce = self._flagged("gone")
        counts, _ = self._run({"gone": EventLookup.GONE})
        pce.refresh_from_db()
        self.assertEqual(pce.status, PendingCalendarEvent.Status.CANCELLED)
        self.assertTrue(pce.session.cancelled)
        self.assertEqual(counts["cancelled"], 1)

    def test_cancelled_in_title_is_cancelled(self):
        pce = self._flagged("titled")
        self._run({"titled": EventLookup.CANCELLED})
        pce.refresh_from_db()
        self.assertEqual(pce.status, PendingCalendarEvent.Status.CANCELLED)

    def test_gone_but_billed_keeps_its_session(self):
        pce = self._flagged("billed", billed=True)
        # The billing signal imported it; put it back as a row from before #749.
        PendingCalendarEvent.objects.filter(pk=pce.pk).update(
            status=PendingCalendarEvent.Status.PENDING
        )
        self._run({"billed": EventLookup.GONE})
        pce.refresh_from_db()
        self.assertFalse(pce.session.cancelled)
        self.assertIn("already invoiced", self.cmd.stdout.getvalue())

    def test_live_event_has_its_flag_cleared(self):
        pce = self._flagged("live")
        counts, _ = self._run({"live": EventLookup.LIVE})
        pce.refresh_from_db()
        self.assertIsNone(pce.missing_since)
        self.assertEqual(pce.status, PendingCalendarEvent.Status.PENDING)
        self.assertFalse(pce.session.cancelled)
        self.assertEqual(counts["cleared"], 1)

    def test_unknown_answer_changes_nothing_and_stops(self):
        """A failed lookup (network, blocked, quota…) is never a cancellation,
        and the rest wait for the next run instead of failing one by one."""
        first = self._flagged("first", event_date=self.past - timedelta(days=1))
        second = self._flagged("second")
        counts, calls = self._run({"first": EventLookup.UNKNOWN, "second": EventLookup.GONE})
        self.assertEqual(calls, ["first"])
        for pce in (first, second):
            pce.refresh_from_db()
            self.assertEqual(pce.status, PendingCalendarEvent.Status.PENDING)
            self.assertIsNotNone(pce.missing_since)
            self.assertFalse(pce.session.cancelled)
        self.assertEqual(counts, {"cancelled": 0, "cleared": 0, "unresolved": 2})

    def test_future_events_are_left_to_the_two_miss_check(self):
        self._flagged("future", event_date=date.today() + timedelta(days=3))
        _, calls = self._run({})
        self.assertEqual(calls, [])

    def test_unflagged_and_settled_rows_are_not_looked_up(self):
        pce = self._flagged("settled")
        PendingCalendarEvent.objects.filter(pk=pce.pk).update(
            status=PendingCalendarEvent.Status.SKIPPED
        )
        self._flagged("unflagged")
        PendingCalendarEvent.objects.filter(google_event_id="unflagged").update(missing_since=None)
        _, calls = self._run({})
        self.assertEqual(calls, [])

    def test_deleted_on_the_day_is_looked_up_without_a_flag(self):
        """Deleted on the day or later, the entry never got a missing flag and
        its session stayed billable."""
        window_start = date.today() - timedelta(days=7)
        for event_id, day in (
            ("today", date.today()),
            ("listed", date.today()),
            ("too-old", window_start),
        ):
            self._flagged(event_id, event_date=day)
        PendingCalendarEvent.objects.update(missing_since=None)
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
                fetched=(window_start, {"listed"}),
            )
        self.assertEqual([call.args[2] for call in lookup.call_args_list], ["today"])
        session = PendingCalendarEvent.objects.get(google_event_id="today").session
        self.assertTrue(session.cancelled)
        self.assertFalse(session.cancellation_fee_due)

    def test_dry_run_changes_nothing(self):
        gone = self._flagged("gone", event_date=self.past - timedelta(days=1))
        live = self._flagged("live")
        counts, _ = self._run({"gone": EventLookup.GONE, "live": EventLookup.LIVE}, dry_run=True)
        self.assertEqual(counts["cancelled"], 1)
        self.assertEqual(counts["cleared"], 1)
        gone.refresh_from_db()
        live.refresh_from_db()
        self.assertEqual(gone.status, PendingCalendarEvent.Status.PENDING)
        self.assertFalse(gone.session.cancelled)
        self.assertIsNotNone(live.missing_since)

    def test_lookups_per_run_are_bounded(self):
        for i in range(MAX_MISSING_LOOKUPS + 2):
            self._flagged(f"evt-{i}")
        counts, calls = self._run(
            {f"evt-{i}": EventLookup.LIVE for i in range(MAX_MISSING_LOOKUPS + 2)}
        )
        self.assertEqual(len(calls), MAX_MISSING_LOOKUPS)
        self.assertEqual(counts["unresolved"], 2)


class CancellationFeeTest(UpsertEventTestBase):
    """An entry renamed to "XY (cancel)" is a no-show or short notice: it costs a fee."""

    def setUp(self):
        super().setUp()
        self.st60 = ServiceType.objects.create(
            code="therapy_60", name="60 Min", default_duration=60, practice=self.practice
        )
        self.cancellation = ServiceType.objects.create(
            code="cancellation", name="Cancellation", default_duration=0, practice=self.practice
        )

    def _upsert(self, **overrides):
        self.cmd.upsert_event(self._event(**overrides), self.practice, dry_run=False)
        return Session.objects.filter(client=self.test_client).first()

    def test_renaming_makes_the_fee_due(self):
        self._upsert()
        session = self._upsert(is_cancelled=True)
        self.assertTrue(session.cancelled)
        self.assertTrue(session.cancellation_fee_due)
        self.assertQuerySetEqual(Session.objects.unbilled(), [session])

    def test_renaming_back_takes_the_fee_back(self):
        self._upsert()
        self._upsert(is_cancelled=True)
        session = self._upsert()
        self.assertFalse(session.cancelled)
        self.assertFalse(session.cancellation_fee_due)

    def test_first_seen_as_cancelled_keeps_a_session_for_the_fee(self):
        session = self._upsert(is_cancelled=True)
        self.assertTrue(session.cancelled)
        self.assertTrue(session.cancellation_fee_due)
        self.assertEqual(session.pending_calendar_event.google_event_id, "evt-1")

    def test_a_replacement_entry_marks_the_existing_session(self):
        self._upsert()
        session = self._upsert(id="evt-2", is_cancelled=True)
        self.assertEqual(Session.objects.count(), 1)
        self.assertTrue(session.cancellation_fee_due)
        # The old entry is cancelled as missing later on; the fee stays.
        self.cmd._cancel_row(
            PendingCalendarEvent.objects.get(google_event_id="evt-1"), set(), dry_run=False
        )
        session.refresh_from_db()
        self.assertTrue(session.cancellation_fee_due)

    def test_a_deleted_entry_costs_nothing(self):
        session = self._upsert()
        self.cmd._cancel_row(PendingCalendarEvent.objects.get(), set(), dry_run=False)
        session.refresh_from_db()
        self.assertTrue(session.cancelled)
        self.assertFalse(session.cancellation_fee_due)

    def test_a_free_intro_call_costs_nothing(self):
        ServiceType.objects.create(
            code="initial_consultation", name="Intro", default_duration=30, practice=self.practice
        )
        self._upsert(duration_minutes=30)
        session = self._upsert(duration_minutes=30, is_cancelled=True)
        self.assertTrue(session.cancelled)
        self.assertFalse(session.cancellation_fee_due)

    def test_no_cancellation_type_means_no_fee(self):
        self.cancellation.delete()
        self._upsert()
        session = self._upsert(is_cancelled=True)
        self.assertTrue(session.cancelled)
        self.assertFalse(session.cancellation_fee_due)

    def _fee_on_a_draft(self, session, rate=None) -> InvoiceItem:
        invoice = create_test_invoice(self.test_client, "TC-1")
        bill_sessions_on_invoice(invoice, [session], self.practice)
        item = invoice.items.get()
        if rate:
            item.rate = rate
            item.save()
        return item

    def test_renaming_back_turns_a_drafted_fee_into_the_session(self):
        self._upsert()
        item = self._fee_on_a_draft(self._upsert(is_cancelled=True))
        self.assertEqual(item.service_type, self.cancellation)
        rate = item.rate

        session = self._upsert()

        item.refresh_from_db()
        self.assertEqual(item.service_type, self.st60)
        self.assertEqual(item.rate, rate)
        self.assertFalse(session.cancelled)

    def test_renaming_back_keeps_a_rate_typed_by_hand_and_says_so(self):
        self._upsert()
        item = self._fee_on_a_draft(self._upsert(is_cancelled=True), rate=Decimal("33.00"))

        session = self._upsert()

        item.refresh_from_db()
        self.assertEqual(item.service_type, self.st60)
        self.assertEqual(item.rate, Decimal("33.00"))
        self.assertFalse(session.cancelled)
        self.assertIn("kept its rate", self.cmd.stdout.getvalue())

    def test_a_billed_fee_is_left_alone_without_a_warning(self):
        self._upsert()
        session = self._upsert(is_cancelled=True)
        InvoiceItem.objects.create(
            invoice=create_test_invoice(self.test_client, "TC-1"),
            session=session,
            service_type=self.cancellation,
            rate=80,
        )
        self._upsert(is_cancelled=True)
        self.assertNotIn("already invoiced", self.cmd.stdout.getvalue())
        self.assertFalse(Session.objects.unbilled().exists())


def _bill_on_issued_invoice(session, status=Invoice.Status.SENT) -> Invoice:
    """Put the session on an invoice and issue it, the way the app does."""
    service_type = ServiceType.objects.create(
        code="individual", name="60 Min Session", default_duration=60
    )
    invoice = Invoice.objects.create(
        practice=session.client.practice,
        client=session.client,
        invoice_number=f"{session.client.client_code}-1",
    )
    InvoiceItem.objects.create(
        invoice=invoice,
        session=session,
        service_type=service_type,
        rate=Decimal("90.00"),
        quantity=Decimal("1.00"),
    )
    if status != Invoice.Status.DRAFT:
        invoice.refresh_from_db()
        invoice.status = status
        invoice.save()
    return invoice


class CalendarSyncKeepsIssuedSessionsFrozenTest(UpsertEventTestBase):
    """A calendar change must not rewrite a session billed on an issued invoice.

    The invoice PDF reads the date from the session and the item's rate was
    resolved from its duration, so the freeze in signals.py covers date and
    duration. The sync writes with QuerySet.update(), which skips that signal,
    so it has to check itself, as the cancel path already does.
    """

    def setUp(self):
        super().setUp()
        self.cmd.upsert_event(self._event(), self.practice, dry_run=False)
        self.pce = PendingCalendarEvent.objects.get(google_event_id="evt-1")
        self.session = self.pce.session
        self.invoice = _bill_on_issued_invoice(self.session)

    def assertSessionFrozen(self):
        self.session.refresh_from_db()
        self.assertEqual(self.session.session_date, date(2026, 3, 1))
        self.assertEqual(self.session.duration, 60)
        self.assertIn(self.invoice.invoice_number, self.cmd.stdout.getvalue())

    def test_moved_event_leaves_date_and_duration_of_issued_session(self):
        moved = self._event(start=date(2026, 3, 9), duration_minutes=30)
        result = self.cmd.upsert_event(moved, self.practice, dry_run=False)
        self.assertEqual(result, "rescheduled")
        self.pce.refresh_from_db()
        self.assertEqual(self.pce.event_date, date(2026, 3, 9))
        self.assertSessionFrozen()

    def test_new_time_still_reaches_issued_session(self):
        """The time is not on the invoice, so it may follow the calendar."""
        moved = self._event(start=datetime(2026, 3, 1, 16, 30))
        self.cmd.upsert_event(moved, self.practice, dry_run=False)
        self.session.refresh_from_db()
        self.assertEqual(self.session.session_time, time(16, 30))

    def test_reinstated_event_leaves_issued_session(self):
        PendingCalendarEvent.objects.filter(pk=self.pce.pk).update(
            status=PendingCalendarEvent.Status.CANCELLED
        )
        moved = self._event(start=date(2026, 3, 9), duration_minutes=30)
        result = self.cmd.upsert_event(moved, self.practice, dry_run=False)
        self.assertEqual(result, "reinstated")
        self.assertSessionFrozen()

    def test_replacement_event_leaves_duration_of_issued_session(self):
        moved = self._event(id="evt-2", start=datetime(2026, 3, 1, 16, 30), duration_minutes=30)
        self.cmd._rebind_to_replacement(self.pce, moved)  # pylint: disable=protected-access
        self.session.refresh_from_db()
        self.assertEqual(self.session.duration, 60)
        self.assertEqual(self.session.session_time, time(16, 30))
        self.assertEqual(self.session.calendar_event_id, "evt-2")
        self.assertIn(self.invoice.invoice_number, self.cmd.stdout.getvalue())

    def test_session_on_a_draft_still_follows_the_calendar(self):
        Invoice.objects.filter(pk=self.invoice.pk).update(status=Invoice.Status.DRAFT)
        moved = self._event(start=date(2026, 3, 9), duration_minutes=30)
        self.cmd.upsert_event(moved, self.practice, dry_run=False)
        self.session.refresh_from_db()
        self.assertEqual(self.session.session_date, date(2026, 3, 9))
        self.assertEqual(self.session.duration, 30)

    def _draft_at_rate(self, rate: str) -> InvoiceItem:
        """The session's invoice as a draft, its item at `rate` (90 is the suggestion)."""
        Client.objects.filter(pk=self.test_client.pk).update(hourly_rate_60=Decimal("90.00"))
        Invoice.objects.filter(pk=self.invoice.pk).update(status=Invoice.Status.DRAFT)
        item = self.invoice.items.get()
        item.rate = Decimal(rate)
        item.save()
        return item

    def test_draft_item_is_repriced_when_the_session_gets_shorter(self):
        """A draft has not left the practice: it follows the session, at the suggested fee."""
        item = self._draft_at_rate("90.00")
        moved = self._event(start=date(2026, 3, 9), duration_minutes=30)
        self.cmd.upsert_event(moved, self.practice, dry_run=False)
        item.refresh_from_db()
        self.assertEqual(item.rate, Decimal("45.00"))
        self.assertEqual(item.total, Decimal("45.00"))
        self.invoice.refresh_from_db()
        self.assertEqual(self.invoice.subtotal, Decimal("45.00"))

    def test_draft_item_keeps_a_rate_typed_by_hand(self):
        item = self._draft_at_rate("100.00")
        moved = self._event(start=date(2026, 3, 9), duration_minutes=30)
        self.cmd.upsert_event(moved, self.practice, dry_run=False)
        item.refresh_from_db()
        self.assertEqual(item.rate, Decimal("100.00"))
        self.assertIn(self.invoice.invoice_number, self.cmd.stdout.getvalue())
