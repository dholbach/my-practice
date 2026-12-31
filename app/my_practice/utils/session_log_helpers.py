"""Rules behind the session-log views: which session a log belongs to, its duration, and the
context shown beside the form."""

from datetime import date
from typing import NamedTuple

from django.contrib import messages
from django.utils.translation import gettext as _

from ..models import Client, ClinicalFact, Invoice, ScratchItem, Session, SessionLog
from ..models.case_sheet import ROWS_BY_KIND
from ..models.invoice import locked_message
from ..type_aliases import StrOrPromise
from .billing_helpers import follow_session_on_drafts
from .case_sheet import lines_to_markdown

# A whole day: room for intensive or workshop days, while keeping out typos and values
# that would overflow the integer column. The duration inputs use the same max.
MAX_SESSION_MINUTES = 24 * 60


def parse_duration(raw: str | None) -> int | None:
    """Return the duration in minutes, or None unless it is 1 to MAX_SESSION_MINUTES."""
    try:
        minutes = int((raw or "").strip())
    except ValueError:
        return None
    return minutes if 0 < minutes <= MAX_SESSION_MINUTES else None


def find_or_create_session(
    client: Client, session_date: date, duration: int, *, free_of: str = "log"
) -> Session:
    """The session on ``session_date`` a new log (or invoice item) attaches to, created
    if there is none.

    A client can have several sessions on one date (calendar import keys on date +
    time, and a reschedule can leave a cancelled twin behind), so this takes the
    first live one still free of ``free_of`` ("log" for a session log,
    "invoice_items" for an invoice item) rather than get_or_create, which raises
    MultipleObjectsReturned. Cancelled sessions are only considered when no live
    one exists that day.
    """
    same_day = Session.objects.filter(client=client, session_date=session_date).order_by(
        "session_time", "pk"
    )
    live = same_day.filter(cancelled=False)
    pool = live if live.exists() else same_day
    session = pool.filter(**{f"{free_of}__isnull": True}).first() or pool.first()
    if session is None:
        session = Session.objects.create(
            client=client, session_date=session_date, duration=duration
        )
    return session


def session_for_invoice_row(
    current: Session | None, client: Client, session_date: date, duration: int
) -> Session:
    """The session an invoice form row bills, brought in line with the row.

    A new date or length on an existing row changes its session, as a change in the
    calendar does. Attaching another session instead would leave the first one listed
    as unbilled. The exception is a date that already has an unbilled session: then
    the wrong one was on the row, and that one takes its place, at its own length
    unless a new length was typed too. The row's rate is not touched.

    A session frozen by an issued invoice raises InvoiceLockedError (signals.py).
    """
    if current is None or current.client_id != client.pk:
        return find_or_create_session(client, session_date, duration, free_of="invoice_items")
    session = current
    new_values: dict[str, date | int] = {}
    if session_date != current.session_date:
        same_day = Session.objects.filter(
            client=client, session_date=session_date, cancelled=False
        ).order_by("session_time", "pk")
        other = next((s for s in same_day if not s.is_billed()), None)
        if other is not None:
            session = other
        else:
            new_values["session_date"] = session_date
    if duration != current.duration:
        new_values["duration"] = duration
    if new_values:
        for field, value in new_values.items():
            setattr(session, field, value)
        session.save(update_fields=list(new_values))
    return session


class DurationChange(NamedTuple):
    """What set_session_duration did."""

    frozen_by: Invoice | None = None  # issued invoice that keeps the old length; nothing saved
    drafts_to_check: tuple[Invoice, ...] = ()  # drafts whose item kept its rate


def set_session_duration(session: Session, minutes: int) -> DurationChange:
    """Save a new duration, and bring the session's draft invoices along.

    An issued invoice shows the length to the client, so it freezes the session
    (signals.py): nothing is saved and that invoice comes back as ``frozen_by``.
    A draft follows: its item is re-priced for the new length unless its rate
    was typed by hand, in which case the draft comes back in ``drafts_to_check``.
    """
    invoice = session.protected_invoice()
    if invoice is not None:
        return DurationChange(frozen_by=invoice)
    old_duration = session.duration
    session.duration = minutes
    session.save(update_fields=["duration"])
    return DurationChange(drafts_to_check=tuple(follow_session_on_drafts(session, old_duration)))


def duration_change_messages(change: DurationChange) -> list[tuple[int, str]]:
    """The (level, text) messages a view shows after set_session_duration."""
    if change.frozen_by is not None:
        return [(messages.ERROR, locked_message(change.frozen_by.invoice_number))]
    return [
        (
            messages.WARNING,
            _(
                "Draft invoice %(number)s kept the rate typed in by hand for this session. "
                "Check that it fits the new length."
            )
            % {"number": draft.invoice_number},
        )
        for draft in change.drafts_to_check
    ]


# What the form shows from the case sheet while a log is written: the rows' kinds, in order.
CASE_SHEET_EXCERPT_KINDS: tuple[str, ...] = (
    "hypothesis",
    "current_triggers",
    "resources",
    "future_work",
)
RECENT_LOGS_SHOWN = 3
RECENT_COVERED_SHOWN = 5


def case_sheet_excerpt(client: Client) -> list[tuple[StrOrPromise, str]]:
    """The ``(row label, markdown)`` pairs of CASE_SHEET_EXCERPT_KINDS that have current lines."""
    lines: dict[str, list[ClinicalFact]] = {}
    for fact in ClinicalFact.objects.filter(
        client=client, kind__in=CASE_SHEET_EXCERPT_KINDS, status=ClinicalFact.Status.ACTIVE
    ):
        lines.setdefault(fact.kind, []).append(fact)
    return [
        (ROWS_BY_KIND[kind].label, lines_to_markdown(lines[kind]))
        for kind in CASE_SHEET_EXCERPT_KINDS
        if kind in lines
    ]


def build_log_context(client: Client, *, before: date | None, exclude_log_pk: int | None) -> dict:
    """What to show beside the log form: the last logs, their ideas, the case sheet excerpt.

    ``before`` limits it to sessions dated earlier (the day being logged), None for all;
    ``exclude_log_pk`` keeps the log being edited out of its own context.
    """
    logs = SessionLog.objects.filter(session__client=client).select_related("session")
    if before is not None:
        logs = logs.filter(session__session_date__lt=before)
    if exclude_log_pk is not None:
        logs = logs.exclude(pk=exclude_log_pk)
    recent = list(logs.order_by("-session__session_date", "-pk")[:RECENT_LOGS_SHOWN])
    return {
        "scratch_items": list(ScratchItem.objects.filter(client=client, done_at__isnull=True)),
        "covered_scratch_items": list(
            ScratchItem.objects.filter(client=client, done_at__isnull=False).order_by("-done_at")[
                :RECENT_COVERED_SHOWN
            ]
        ),
        "previous_log": recent[0] if recent and recent[0].next_session_ideas.strip() else None,
        "recent_logs": [log for log in recent if log.summary],
        "case_sheet_excerpt": case_sheet_excerpt(client),
    }
