"""
Management command to fetch Google Calendar events into the pending queue (P-013).

Run every few hours via systemd timer. Idempotent: the (practice, google_event_id)
unique constraint prevents duplicates. On each run, also marks previously-fetched events as 'cancelled'
if they no longer appear in Google Calendar — unless the same session simply moved
to a new Google event id, which supersede_moved_events() re-binds first.
"""

import logging
from datetime import date, datetime, time, timedelta

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from ...models import (
    GoogleCalendarToken,
    PendingCalendarEvent,
    Practice,
    ServiceType,
    Session,
)
from ...models.invoice import LOCKED_SESSION_FIELDS
from ...utils.billing_helpers import (
    FREE_SERVICE_CODES,
    cancellation_service_type,
    follow_session_on_drafts,
    is_session_already_billed,
)
from ...utils.date_helpers import DateRangeHelper
from ...utils.google_calendar import (
    CalendarEventParser,
    CalendarUnreachable,
    EventLookup,
    GoogleCalendarOAuth,
    fetch_all_events,
    lookup_event,
    practice_clients,
)
from ...utils.tag_helpers import sync_no_next_session_tag

logger = logging.getLogger(__name__)

OVERLAP_HOURS = 2  # Re-fetch this many hours of overlap to catch late additions
# Every run looks at least this far back, so an entry renamed to "(cancel)" or
# deleted on the day itself or shortly after is still noticed.
LOOKBACK_DAYS = 7
# Bounds the one-by-one lookups of past flagged events per practice and run.
MAX_MISSING_LOOKUPS = 25
FIRST_RUN_DAYS = 30  # How far back to go on the very first run per practice


def _stored_summary(event) -> str:
    """The event title cut to the column's length. Titles come from whoever
    created the event, invitations included, and Google doesn't cap them at 500."""
    max_length = PendingCalendarEvent._meta.get_field("summary").max_length
    return (event.get("summary") or "")[:max_length]


def _code(client) -> str:
    """A client's code for the console; "?" for an event matched to nobody."""
    return client.client_code if client else "?"


def _format_time(value) -> str:
    """Render an event time for the console; all-day events have none."""
    return value.strftime("%H:%M") if value else "–"


class Command(BaseCommand):
    help = "Fetch calendar events into the pending approval queue (P-013)"

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Show what would be fetched without writing to the database",
        )
        parser.add_argument(
            "--days",
            type=int,
            default=None,
            help="Override the fetch window (days back from now)",
        )
        parser.add_argument(
            "--future-days",
            type=int,
            default=1,
            help="How many days into the future to fetch (default: 1)",
        )
        parser.add_argument(
            "--practice-id",
            type=int,
            default=None,
            help="Only fetch for a specific practice",
        )

    def handle(self, *args, **options):
        dry_run = options["dry_run"]
        forced_days = options["days"]
        future_days = options["future_days"]
        practice_id = options["practice_id"]

        # Find practices with active calendar tokens
        token_qs = GoogleCalendarToken.objects.filter(is_active=True).select_related("practice")
        if practice_id:
            token_qs = token_qs.filter(practice_id=practice_id)

        if not token_qs.exists():
            self.stdout.write(self.style.WARNING("No active calendar tokens found."))
            return

        failed = []
        for token in token_qs:
            practice = token.practice
            if not practice:
                self.stdout.write(
                    self.style.ERROR(
                        f"  ✗ Token #{token.id} has no associated practice. "
                        "Please re-authorise the calendar connection."
                    )
                )
                continue
            self.stdout.write(f"\n📅 Practice: {practice.name}")
            # One practice's failure (bad data, a database error) must not
            # skip the practices after it; the run still fails at the end.
            try:
                fetched = self.fetch_for_practice(
                    practice, token.calendar_id, dry_run, forced_days, future_days
                )
                # An expired token fetches nothing; a scheduled run must not
                # report that as success.
                if fetched is False:
                    failed.append(practice.name)
            except Exception as e:
                logger.exception("Calendar fetch failed for practice %s", practice.pk)
                self.stdout.write(self.style.ERROR(f"  ✗ Failed: {e}"))
                failed.append(practice.name)

        if failed:
            raise CommandError(f"Calendar fetch failed for: {', '.join(failed)}")

    # The pipeline stages below (fetch_for_practice … auto_create_session) have no
    # leading underscore on purpose: the tests drive them one at a time, so their
    # names are a contract and a rename should be a decision, not a refactor side effect.
    def fetch_for_practice(self, practice, calendar_id, dry_run, forced_days, future_days=1):
        try:
            service = GoogleCalendarOAuth.get_service(practice=practice)
        except CalendarUnreachable as e:
            self.stdout.write(
                self.style.ERROR(
                    "  ✗ Could not reach Google to refresh the calendar token; nothing fetched.\n"
                    f"    {e}\n"
                    "    → The token was not changed and is probably fine: check the network\n"
                    "      (a firewall or DNS blocker refusing oauth2.googleapis.com shows up\n"
                    "      as 'Connection refused') and run again. Don't re-authorise for this."
                )
            )
            # Fails the run like an expired token, so a lasting outage shows up.
            return False
        if not service:
            self.stdout.write(
                self.style.ERROR(
                    f"  ✗ Calendar token for practice '{practice.name}' is expired or invalid.\n"
                    "    → Re-authorise: use 'Connect with Google' on /calendar/import/ "
                    "(./dev.py calendar-auth opens it).\n"
                    "    ℹ️  Note: Google caps refresh tokens at 7 days while the OAuth consent\n"
                    "       screen's publishing status is 'Testing' — being on the Test users\n"
                    "       list does NOT bypass this. Publish the app to 'In production' in\n"
                    "       the Google Cloud Console (Audience → App veröffentlichen) to remove\n"
                    "       the 7-day cap, then re-run ./dev.py calendar-auth once."
                )
            )
            return False

        if not calendar_id:
            self.stdout.write(
                self.style.WARNING(
                    f"  ⚠️  No calendar selected for practice '{practice.name}'. "
                    "Open /calendar/import/ in the app to choose one."
                )
            )
            return

        start_dt, end_dt = self.determine_fetch_window(practice, forced_days, future_days)
        self.stdout.write(
            f"  Window: {start_dt.strftime('%d.%m.%Y')} – {end_dt.strftime('%d.%m.%Y')}"
        )

        # An API error propagates: handle() logs it with the traceback, carries on
        # with the other practices and fails the run, so a persistent outage shows
        # up as a failed job. The overlap window makes a one-off failure harmless.
        raw_events = fetch_all_events(service, calendar_id, start_dt, end_dt)

        live_ids = {e.get("id") for e in raw_events if e.get("id")}
        parsed = CalendarEventParser.parse_events(
            raw_events, practice_clients(practice), practice=practice
        )

        # Clients whose Session rows changed in this run — their
        # no-next-session tag is re-synced at the end instead of waiting
        # for the next update_client_tags timer run.
        affected_clients: set = set()

        # Must run before both passes below: it re-binds rows whose Google id
        # changed, so they are neither cancelled as stale nor re-created as new.
        moved_count = self.supersede_moved_events(
            practice, start_dt, end_dt, parsed, live_ids, dry_run
        )
        cancelled_count, flagged_count = self.cancel_stale_future_events(
            practice, start_dt, end_dt, live_ids, dry_run, affected_clients
        )
        counts = self.upsert_all_events(parsed, practice, dry_run, affected_clients)
        self._report_fetch_summary(dry_run, cancelled_count, flagged_count, moved_count, counts)
        # After the list call above succeeded, so the calendar is reachable and
        # a 404 from a lookup is about the event, not the calendar.
        self.resolve_past_missing_events(
            service,
            calendar_id,
            practice,
            dry_run,
            affected_clients,
            fetched=(start_dt.date(), live_ids),
        )

        if not dry_run:
            self.sync_no_next_session_tags(affected_clients)
            self.store_upcoming_bookings(service, calendar_id, practice)
        if counts["failed"]:
            # The other events are stored; failing the run keeps it visible.
            raise RuntimeError(f"{counts['failed']} calendar event(s) could not be stored")

    def upsert_all_events(
        self, parsed_events: list, practice, dry_run: bool, affected_clients: set
    ) -> dict[str, int]:
        counts = {"created": 0, "skipped": 0, "rescheduled": 0, "reinstated": 0, "failed": 0}
        for event in parsed_events:
            # One event that can't be stored must not keep the rest of the
            # window out of the approval queue.
            try:
                with transaction.atomic():
                    result = self.upsert_event(event, practice, dry_run, affected_clients)
            except Exception:
                logger.exception("Could not store calendar event %s", event.get("id"))
                counts["failed"] += 1
                continue
            if result in counts:
                counts[result] += 1
        return counts

    def _report_fetch_summary(
        self,
        dry_run: bool,
        cancelled_count: int,
        flagged_count: int,
        moved_count: int,
        counts: dict,
    ) -> None:
        action = "[dry-run] Would create" if dry_run else "Created"
        parts = [
            f"{counts['created']} new",
            f"{cancelled_count} marked as cancelled",
            f"{counts['skipped']} already present",
        ]
        if moved_count:
            parts.append(f"{moved_count} moved to a new calendar entry")
        if flagged_count:
            parts.append(f"{flagged_count} newly missing (cancels next run if still absent)")
        if counts["rescheduled"]:
            parts.append(f"{counts['rescheduled']} rescheduled")
        if counts["reinstated"]:
            parts.append(f"{counts['reinstated']} reinstated")
        if counts["failed"]:
            parts.append(f"{counts['failed']} failed (see log)")
        self.stdout.write(self.style.SUCCESS(f"  ✅ {action}: {', '.join(parts)}"))

    def sync_no_next_session_tags(self, clients: set) -> None:
        for client in clients:
            changed = sync_no_next_session_tag(client)
            if changed is True:
                self.stdout.write(
                    self.style.WARNING(f"  🏷  +no-next-session: {client.client_code}")
                )
            elif changed is False:
                self.stdout.write(
                    self.style.SUCCESS(f"  🏷  -no-next-session: {client.client_code}")
                )

    def store_upcoming_bookings(self, service, calendar_id, practice) -> None:
        """Remember the rest of this month's bookings for the capacity widget.

        They lie beyond the fetch window, so they get no Session and no queue
        row yet. Only event id, date and length are kept.
        """
        month_end = DateRangeHelper.get_month_range(timezone.localdate())[1]
        end = timezone.make_aware(datetime.combine(month_end, time.max))
        parsed = CalendarEventParser.parse_events(
            fetch_all_events(service, calendar_id, timezone.now(), end),
            practice_clients(practice),
            practice=practice,
        )
        bookings = [
            {
                "id": event["id"],
                "date": event["start"].date().isoformat(),
                "minutes": event["duration_minutes"],
            }
            for event in parsed
            if event["id"]
            and event["start"]
            and event["duration_minutes"]
            and event["matched_client"]
            and not event["is_cancelled"]
            and self._organised_on_this_calendar(event)
        ]
        GoogleCalendarToken.objects.filter(practice=practice, is_active=True).update(
            upcoming_bookings=bookings
        )

    def determine_fetch_window(self, practice, forced_days, future_days):
        now = timezone.now()
        if forced_days:
            start_dt = now - timedelta(days=forced_days)
        else:
            last_fetch = (
                PendingCalendarEvent.objects.filter(practice=practice)
                .order_by("-fetched_at")
                .values_list("fetched_at", flat=True)
                .first()
            )
            start_dt = (
                min(
                    last_fetch - timedelta(hours=OVERLAP_HOURS),
                    now - timedelta(days=LOOKBACK_DAYS),
                )
                if last_fetch
                else now - timedelta(days=FIRST_RUN_DAYS)
            )
        return start_dt, now + timedelta(days=future_days)

    @staticmethod
    def _pending_events_in_window(practice, start_dt, end_dt):
        """Future PENDING rows inside the fetch window — the set both the
        supersede and the cancel pass reason about."""
        return PendingCalendarEvent.objects.filter(
            practice=practice,
            event_date__range=(start_dt.date(), end_dt.date()),
            event_date__gt=timezone.localdate(),
            status=PendingCalendarEvent.Status.PENDING,
        )

    def supersede_moved_events(
        self, practice, start_dt, end_dt, parsed_events: list, live_ids: set, dry_run: bool
    ) -> int:
        """Re-bind a pending event whose Google id changed but whose session is
        still on the calendar, same client and same day.

        Google mints a *new* event id when a recurring series is edited with
        "this and following events" — and when an event is cut/pasted or
        deleted and recreated. The old id then vanishes from events.list()
        while a new one appears, so without this pass a session that merely
        moved to another time gets cancelled *and* duplicated: the stale row is
        cancelled (along with its Session) and the new id creates a second row
        and Session for the same slot.

        Matching on (client, date) keeps the original row and its Session, so
        anything already linked to them survives the move. The stale row must
        have vanished from live_ids and the replacement must not be known yet,
        so two genuinely separate same-day sessions never collapse into one.

        Returns the number of rows re-bound.
        """
        replacements = self._collect_replacement_candidates(parsed_events, live_ids, practice)
        if not replacements:
            return 0

        moved = 0
        stale = self._pending_events_in_window(practice, start_dt, end_dt).exclude(
            google_event_id__in=live_ids
        )
        for db_event in stale.select_related("matched_client"):
            candidates = replacements.get((db_event.matched_client_id, db_event.event_date))
            if not candidates:
                continue
            # One replacement can only stand in for one stale row
            candidate = candidates.pop(0)
            moved += 1
            if not dry_run:
                self._rebind_to_replacement(db_event, candidate)
            self._report_move(db_event, candidate)
        return moved

    @classmethod
    def _collect_replacement_candidates(
        cls, parsed_events: list, live_ids: set, practice: "Practice"
    ) -> dict:
        """Group live events that have no PendingCalendarEvent row yet by
        (client_id, date) — the pool a stale row can be re-bound to.

        Only events the owner organised qualify: an invitation titled with a
        client code must not take over that client's Session."""
        known_ids = set(
            PendingCalendarEvent.objects.filter(
                practice=practice, google_event_id__in=live_ids
            ).values_list("google_event_id", flat=True)
        )
        candidates: dict = {}
        for event in parsed_events:
            client = event.get("matched_client")
            if not event.get("id") or not event.get("start") or not client:
                continue
            if event["id"] in known_ids:
                continue
            if not cls._organised_on_this_calendar(event):
                continue
            if cls._resolve_event_status(event) != PendingCalendarEvent.Status.PENDING:
                continue
            event_date, _ = cls._split_event_datetime(event["start"])
            candidates.setdefault((client.pk, event_date), []).append(event)
        return candidates

    def _rebind_to_replacement(self, db_event: "PendingCalendarEvent", candidate) -> None:
        """Point an existing row (and its Session) at the replacement event's id
        and start time. The date is the match key, so it cannot have changed."""
        _, event_time = self._split_event_datetime(candidate["start"])
        new_duration = candidate.get("duration_minutes") or db_event.duration_minutes
        PendingCalendarEvent.objects.filter(pk=db_event.pk).update(
            google_event_id=candidate["id"],
            summary=_stored_summary(candidate),
            event_time=event_time,
            duration_minutes=new_duration,
            missing_since=None,
        )
        self._update_session(
            db_event,
            session_time=event_time,
            duration=new_duration,
            calendar_event_id=candidate["id"],
        )

    def _update_session(self, obj: "PendingCalendarEvent", **updates) -> None:
        """Carry a calendar change over to the event's session, if it has one.

        A session billed on an issued invoice keeps its date and duration: the
        invoice PDF reads them from the session, and QuerySet.update() skips the
        freeze in signals.py, so the check has to happen here. The time and the
        calendar link still follow the calendar; they are not on the invoice.
        A draft invoice follows the session's new date and length.
        """
        if not obj.session_id:
            return
        session = Session.objects.filter(pk=obj.session_id).first()
        if session is None:
            return
        invoice = session.protected_invoice()
        if invoice is not None:
            held = [
                field
                for field in LOCKED_SESSION_FIELDS
                if field in updates and updates.pop(field) != getattr(session, field)
            ]
            if held:
                self.stdout.write(
                    self.style.WARNING(
                        f"  ⚠️  {_code(obj.matched_client)} on {session.session_date} moved in "
                        f"the calendar, but its session is on invoice {invoice.invoice_number}; "
                        "kept its date and duration"
                    )
                )
        if updates:
            Session.objects.filter(pk=session.pk).update(**updates)
        if any(field in updates for field in LOCKED_SESSION_FIELDS):
            old_duration = session.duration
            session.refresh_from_db()
            for draft in follow_session_on_drafts(session, old_duration):
                self.stdout.write(
                    self.style.WARNING(
                        f"  ⚠️  {_code(obj.matched_client)} on {session.session_date} changed "
                        f"length; draft {draft.invoice_number} kept its rate, check it"
                    )
                )

    def _report_move(self, db_event: "PendingCalendarEvent", candidate) -> None:
        _, event_time = self._split_event_datetime(candidate["start"])
        code = _code(db_event.matched_client)
        self.stdout.write(
            self.style.WARNING(
                f"  🔀 Moved: {code} on {db_event.event_date} "
                f"{_format_time(db_event.event_time)} → {_format_time(event_time)} "
                "(new calendar entry)"
            )
        )

    def cancel_stale_future_events(
        self,
        practice,
        start_dt,
        end_dt,
        live_ids: set,
        dry_run: bool,
        affected_clients: set | None = None,
    ) -> tuple[int, int]:
        """Cancel PENDING events missing from live_ids — but only on the second
        consecutive miss. Google's events.list() can transiently omit an event
        right after it was edited server-side; requiring two misses avoids
        cancelling a still-live session on that kind of blip.

        Returns (cancelled_count, newly_flagged_count).
        """
        cancelled = 0
        flagged = 0
        existing = self._pending_events_in_window(practice, start_dt, end_dt).select_related(
            "matched_client"
        )
        for db_event in existing:
            if db_event.google_event_id in live_ids:
                if db_event.missing_since and not dry_run:
                    db_event.missing_since = None
                    db_event.save(update_fields=["missing_since"])
                continue

            if not db_event.missing_since:
                flagged += 1
                if not dry_run:
                    db_event.missing_since = timezone.now()
                    db_event.save(update_fields=["missing_since"])
                continue

            cancelled += 1
            self.stdout.write(
                f"  🚫 Cancelled: {_code(db_event.matched_client)} on {db_event.event_date}"
            )
            self._cancel_row(db_event, affected_clients, dry_run)
        return cancelled, flagged

    def resolve_past_missing_events(
        self,
        service,
        calendar_id: str,
        practice,
        dry_run: bool,
        affected_clients: set | None,
        *,
        fetched: tuple[date, set] | None = None,
    ) -> dict[str, int]:
        """Settle pending events flagged missing whose date has passed (#750).

        cancel_stale_future_events only looks at future events, so one that
        missed a single fetch shortly before its date kept its flag forever.
        These are looked up by id instead: gone or cancelled in Google cancels
        them as the second miss would have, still there clears the flag. A
        lookup without a definite answer (network, auth, quota, server error)
        changes nothing and stops the pass, so an outage never counts as a
        cancellation; the next run tries again.

        `fetched` is this run's window start and the event ids it returned. An
        event of today or earlier inside that window that was not returned was
        deleted on the day or later, too late for a flag, and is looked up too.
        """
        counts = {"cancelled": 0, "cleared": 0, "unresolved": 0}
        missing = Q(missing_since__isnull=False)
        if fetched:
            window_start, live_ids = fetched
            # The first day is only partly inside the window.
            missing |= Q(event_date__gt=window_start) & ~Q(google_event_id__in=live_ids)
        flagged = (
            PendingCalendarEvent.objects.filter(
                missing,
                practice=practice,
                status=PendingCalendarEvent.Status.PENDING,
                event_date__lte=timezone.localdate(),
            )
            .select_related("matched_client")
            .order_by("event_date")
        )
        remaining = flagged.count()
        for db_event in flagged[:MAX_MISSING_LOOKUPS]:
            result = lookup_event(service, calendar_id, db_event.google_event_id)
            if result == EventLookup.UNKNOWN:
                break
            remaining -= 1
            if result == EventLookup.LIVE:
                counts["cleared"] += 1
                if not dry_run:
                    PendingCalendarEvent.objects.filter(pk=db_event.pk).update(missing_since=None)
                continue
            counts["cancelled"] += 1
            code = _code(db_event.matched_client)
            self.stdout.write(
                f"  🚫 Cancelled (gone from calendar): {code} on {db_event.event_date}"
            )
            self._cancel_row(
                db_event,
                affected_clients,
                dry_run,
                in_title=result == EventLookup.CANCELLED,
            )
        counts["unresolved"] = remaining
        if any(counts.values()):
            self.stdout.write(
                f"  🔎 Past events missing from the calendar: {counts['cancelled']} cancelled, "
                f"{counts['cleared']} still there, {counts['unresolved']} left for the next run"
            )
        return counts

    def upsert_event(
        self, event, practice, dry_run, affected_clients: set | None = None
    ) -> str | None:
        """Return 'created', 'skipped', 'rescheduled', 'reinstated', or None (invalid/no-id/no-start)."""
        event_id = event.get("id")
        start = event.get("start")
        if not event_id or not start:
            return None

        status = self._resolve_event_status(event)
        event_date, event_time = self._split_event_datetime(start)

        if dry_run:
            self._report_dry_run_event(event, event_date, status)
            return "created"

        obj, was_created = PendingCalendarEvent.objects.get_or_create(
            practice=practice,
            google_event_id=event_id,
            defaults={
                "summary": _stored_summary(event),
                "event_date": event_date,
                "event_time": event_time,
                "duration_minutes": event.get("duration_minutes", 0),
                "matched_client": event.get("matched_client"),
                "suggested_service_type": event.get("suggested_service_type_obj"),
                "status": status,
            },
        )
        if was_created:
            session_client = self.auto_create_session(
                event, event_id, event_date, event_time, status
            )
            if session_client and affected_clients is not None:
                affected_clients.add(session_client)
            return "created"

        if status == PendingCalendarEvent.Status.CANCELLED:
            self._cancel_row(obj, affected_clients, dry_run=False, in_title=True)
            return "skipped"

        if obj.status == PendingCalendarEvent.Status.CANCELLED:
            self._transition_to_reinstated(obj, event, event_date, event_time, affected_clients)
            return "reinstated"

        if self._apply_reschedule_if_changed(obj, event, event_date, event_time, affected_clients):
            return "rescheduled"

        return "skipped"

    @staticmethod
    def _split_event_datetime(start) -> tuple:
        event_date = start.date() if hasattr(start, "date") else start
        event_time = (
            start.time() if hasattr(start, "time") and (start.hour or start.minute) else None
        )
        return event_date, event_time

    def _report_dry_run_event(self, event, event_date, status) -> None:
        code = _code(event.get("matched_client"))
        self.stdout.write(
            f"  [dry-run] {code} on {event_date} "
            f"({event.get('duration_minutes')} min) status={status}"
        )

    def _cancel_row(
        self,
        db_event: "PendingCalendarEvent",
        affected_clients: set | None,
        dry_run: bool,
        *,
        in_title: bool = False,
    ) -> None:
        """Cancel a pending row and its session, unless the session is already billed.

        The one way every pass (cancelled in Google, missing twice, gone when
        looked up by id) cancels an event, so the PENDING guard, the billed-session
        rule and the tag resync can't drift apart. The billed warning prints in a
        dry run too: it is what the real run would leave for the owner.

        `in_title` means the entry is still there, renamed to "(cancel)": a
        no-show or short notice, so a cancellation fee is due. An entry that is
        gone was called off in time and costs nothing.
        """
        if not dry_run:
            PendingCalendarEvent.objects.filter(
                pk=db_event.pk, status=PendingCalendarEvent.Status.PENDING
            ).update(status=PendingCalendarEvent.Status.CANCELLED)
            fee_due = in_title and self._cancellation_costs_a_fee(
                db_event.practice, db_event.duration_minutes
            )
            if self._cancel_unbilled_session(db_event, fee_due) and affected_clients is not None:
                affected_clients.add(db_event.matched_client)
        self._warn_if_billed(db_event)

    @staticmethod
    def _session_is_billed(obj: "PendingCalendarEvent") -> bool:
        return bool(obj.session_id) and is_session_already_billed(obj.session_id)

    @staticmethod
    def _cancellation_costs_a_fee(practice, minutes: int) -> bool:
        """Whether a cancelled event of this length can be billed as a fee: the
        practice has a cancellation type, and the session itself isn't free."""
        service_type, _ = CalendarEventParser.map_duration_to_service_type(
            minutes, practice=practice
        )
        return (
            service_type is not None
            and service_type.code not in FREE_SERVICE_CODES
            and cancellation_service_type(practice) is not None
        )

    @classmethod
    def _cancel_unbilled_session(cls, obj: "PendingCalendarEvent", fee_due: bool = False) -> bool:
        """Mark the event's session cancelled, unless it is already on an invoice.

        A calendar entry deleted or cancelled after the session was billed must
        not silently flip a billed (maybe paid) session to cancelled; the owner
        sorts that out on the invoice. Returns True when the session changed and
        the client's tags need a resync.
        """
        if not obj.session_id or cls._session_is_billed(obj):
            return False
        # Only ever set here: the row of an entry that was replaced by a renamed
        # one is cancelled later, and must not take the fee back.
        fee = {"cancellation_fee_due": True} if fee_due else {}
        Session.objects.filter(pk=obj.session_id).update(cancelled=True, **fee)
        return obj.matched_client is not None

    def _warn_if_billed(self, obj: "PendingCalendarEvent") -> None:
        # Billed as a cancellation fee is what a cancelled entry should end up as.
        if not obj.session_id:
            return
        if Session.objects.filter(pk=obj.session_id, cancelled=False).billed().exists():
            code = _code(obj.matched_client)
            self.stdout.write(
                self.style.WARNING(
                    f"  ⚠️  {code} on {obj.event_date} is cancelled in the calendar but its "
                    "session is already invoiced; left the session as it is"
                )
            )

    def _transition_to_reinstated(
        self,
        obj: "PendingCalendarEvent",
        event,
        event_date,
        event_time,
        affected_clients: set | None,
    ) -> None:
        """Reinstate a previously-cancelled event (e.g. un-cancelled in Google Calendar).

        Also refreshes event_date/event_time/duration_minutes and clears
        missing_since — the cancelled row can be stale on a moved event, and a
        stale missing_since would let the two-miss cancel debounce fire on the
        very next run even though nothing actually changed.
        """
        new_duration = event.get("duration_minutes") or obj.duration_minutes
        PendingCalendarEvent.objects.filter(pk=obj.pk).update(
            status=PendingCalendarEvent.Status.PENDING,
            event_date=event_date,
            event_time=event_time,
            duration_minutes=new_duration,
            missing_since=None,
        )
        if obj.session_id:
            updates = {
                "session_date": event_date,
                "session_time": event_time,
                "duration": new_duration,
            }
            session = Session.objects.filter(pk=obj.session_id).first()
            invoice = session.protected_invoice() if session is not None else None
            if (
                session is not None
                and invoice is not None
                and (session.cancelled or session.cancellation_fee_due)
            ):
                # The cancellation fee is billed on an issued invoice. Clearing the
                # cancellation here would leave the session looking live while the
                # invoice still bills the fee; keep it and let the admin reconcile.
                self.stdout.write(
                    self.style.WARNING(
                        f"  ⚠️  {_code(obj.matched_client)} on {event_date} came back live in "
                        f"the calendar, but its cancellation fee is billed on invoice "
                        f"{invoice.invoice_number}; kept the session cancelled — correct the "
                        "invoice by hand if the session really took place"
                    )
                )
            else:
                updates["cancelled"] = False
                updates["cancellation_fee_due"] = False
            self._update_session(obj, **updates)
            if obj.matched_client and affected_clients is not None:
                affected_clients.add(obj.matched_client)
        code = _code(event.get("matched_client"))
        self.stdout.write(self.style.SUCCESS(f"  ✅ Reinstated: {code} on {event_date}"))

    def _apply_reschedule_if_changed(
        self,
        obj: "PendingCalendarEvent",
        event,
        event_date,
        event_time,
        affected_clients: set | None,
    ) -> bool:
        """Detect a rescheduled or updated event (date, time or duration
        changed), apply the change, and report it. Returns True if anything
        changed.

        The time is compared separately from the date: an event dragged to a
        new time on the *same* day keeps both its Google id and its date, so
        without that comparison the move is silently dropped and the stored
        session time stays wrong forever.
        """
        new_duration = event.get("duration_minutes", 0)
        changes = {
            "date": obj.event_date != event_date,
            "time": obj.event_time != event_time,
            "duration": bool(new_duration and obj.duration_minutes != new_duration),
        }

        if not any(changes.values()):
            return False

        self._apply_reschedule_updates(obj, event_date, event_time, new_duration, changes)
        self._propagate_reschedule_to_session(
            obj, event_date, event_time, new_duration, changes, affected_clients
        )
        self._report_reschedule(obj, event, event_date, event_time, new_duration, changes)
        return True

    @staticmethod
    def _apply_reschedule_updates(
        obj: "PendingCalendarEvent",
        event_date,
        event_time,
        new_duration,
        changes: dict,
    ) -> None:
        updates: dict = {}
        if changes["date"]:
            updates["event_date"] = event_date
        if changes["time"]:
            updates["event_time"] = event_time
        if changes["duration"]:
            updates["duration_minutes"] = new_duration
        if obj.status == PendingCalendarEvent.Status.IMPORTED and obj.session is None:
            updates["status"] = PendingCalendarEvent.Status.PENDING
        PendingCalendarEvent.objects.filter(pk=obj.pk).update(**updates)

    def _propagate_reschedule_to_session(
        self,
        obj: "PendingCalendarEvent",
        event_date,
        event_time,
        new_duration,
        changes: dict,
        affected_clients: set | None,
    ) -> None:
        if not obj.session_id:
            return
        session_updates: dict = {}
        if changes["duration"]:
            session_updates["duration"] = new_duration
        if changes["time"]:
            session_updates["session_time"] = event_time
        if changes["date"]:
            session_updates["session_date"] = event_date
            # A date change can move the session across the
            # past/future boundary the tag depends on
            if obj.matched_client and affected_clients is not None:
                affected_clients.add(obj.matched_client)
        if session_updates:
            self._update_session(obj, **session_updates)

    def _report_reschedule(
        self,
        obj: "PendingCalendarEvent",
        event,
        event_date,
        event_time,
        new_duration,
        changes: dict,
    ) -> None:
        code = _code(event.get("matched_client"))
        if changes["date"]:
            self.stdout.write(
                self.style.WARNING(
                    f"  📅 Rescheduled: {code} moved from {obj.event_date} → {event_date}"
                )
            )
        elif changes["time"]:
            self.stdout.write(
                self.style.WARNING(
                    f"  🕑 Time changed: {code} on {event_date} "
                    f"{_format_time(obj.event_time)} → {_format_time(event_time)}"
                )
            )
        if changes["duration"]:
            self.stdout.write(
                self.style.WARNING(
                    f"  ⏱ Duration updated: {code} on {event_date} "
                    f"{obj.duration_minutes} → {new_duration} min"
                )
            )

    @staticmethod
    def _organised_on_this_calendar(event) -> bool:
        """
        Whether the calendar owner organised the event, per Google's organizer.self.

        "self" is true when the organiser is the calendar this copy of the event
        appears on, which also holds for events created on a secondary calendar.
        Google always sends organiser data for a real event; its absence is not a
        reason to book a session on a client's behalf, so an event with none
        counts as not own (fail closed) and waits for the owner to approve it.
        """
        organizer = (event.get("original") or {}).get("organizer")
        return organizer is not None and organizer.get("self") is True

    @staticmethod
    def _resolve_event_status(event) -> str:
        if event.get("is_cancelled"):
            return PendingCalendarEvent.Status.CANCELLED
        stype = event.get("suggested_service_type_obj")
        if stype and stype.code == ServiceType.INITIAL_CONSULTATION:
            return PendingCalendarEvent.Status.SKIPPED
        return PendingCalendarEvent.Status.PENDING

    def auto_create_session(self, event, event_id, event_date, event_time, status):
        """Create a Session for a matched event; return its client (or None).

        An event first seen as "(cancel)" gets a cancelled one, if its
        cancellation costs a fee; without a fee there is nothing to keep.
        """
        matched_client = event.get("matched_client")
        if not matched_client:
            return None
        if not self._organised_on_this_calendar(event):
            # An invitation someone else sent: anyone can put one on the
            # calendar and title it with a client code, so it waits as a
            # pending event for the owner to approve instead of booking a
            # session for that client on its own.
            return None
        fee_due = status == PendingCalendarEvent.Status.CANCELLED
        if fee_due and not self._cancellation_costs_a_fee(
            matched_client.practice, event.get("duration_minutes", 0)
        ):
            return None
        session, created = Session.objects.get_or_create(
            client=matched_client,
            session_date=event_date,
            session_time=event_time,
            defaults={
                "duration": event.get("duration_minutes", 60),
                "calendar_event_id": event_id,
                "cancelled": fee_due,
                "cancellation_fee_due": fee_due,
            },
        )
        if fee_due and not created and not is_session_already_billed(session):
            # The slot was deleted and entered again as "(cancel)".
            Session.objects.filter(pk=session.pk).update(cancelled=True, cancellation_fee_due=True)
        if not PendingCalendarEvent.objects.filter(session=session).exists():
            # matched_client comes from the practice's own clients, so its
            # practice is the one whose row this is.
            PendingCalendarEvent.objects.filter(
                practice_id=matched_client.practice_id, google_event_id=event_id
            ).update(session=session)
        return matched_client
