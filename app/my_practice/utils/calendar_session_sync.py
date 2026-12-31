"""What a change in the calendar does to the session behind an event.

fetch_calendar_events reads the calendar and reports; the rules for sessions are here:
when a cancellation costs a fee, what an invoice protects, and what happens when a
cancelled entry comes back. Nothing here prints. A function returns what the owner has
to be told, and the command words it.
"""

from datetime import date, time
from typing import Any, NamedTuple

from django.db import transaction

from ..models import (
    Client,
    Invoice,
    InvoiceItem,
    PendingCalendarEvent,
    Session,
    SessionLog,
)
from ..models.invoice import LOCKED_SESSION_FIELDS
from .billing_helpers import (
    FREE_SERVICE_CODES,
    cancellation_service_type,
    follow_session_on_drafts,
    is_session_already_billed,
)
from .google_calendar import CalendarEventParser


class SessionUpdate(NamedTuple):
    """What update_event_session did."""

    session: Session
    held_by: Invoice | None = None  # issued invoice that kept the old date or duration
    drafts_to_check: tuple[Invoice, ...] = ()  # drafts whose item kept its rate


class Reinstatement(NamedTuple):
    """What reinstate_event_session did."""

    fee_billed_on: Invoice | None = None  # issued invoice; the session stays cancelled
    update: SessionUpdate | None = None


class SessionCancellation(NamedTuple):
    """What cancel_event_session did."""

    changed: bool = False  # the session is cancelled now; the client's tags need a resync
    draft: Invoice | None = None  # draft whose line became a fee or was removed


def cancellation_costs_a_fee(practice, minutes: int) -> bool:
    """Whether a cancelled event of this length can be billed as a fee: the
    practice has a cancellation type, and the session itself isn't free."""
    service_type, _description = CalendarEventParser.map_duration_to_service_type(
        minutes, practice=practice
    )
    return (
        service_type is not None
        and service_type.code not in FREE_SERVICE_CODES
        and cancellation_service_type(practice) is not None
    )


def cancel_event_session(
    event: PendingCalendarEvent, *, fee_due: bool = False
) -> SessionCancellation:
    """Mark the event's session cancelled, and bring its draft invoice along.

    On a draft the session's line becomes a cancellation fee at the same rate when one
    is due, and is removed when not (SES-07 in docs/DOMAIN_RULES.md). Nothing changes when
    the session is on an issued invoice, which the owner has to sort out, or when no fee
    is due but the session has a log: that says it took place. A fee already on
    the draft stays one, whoever put it there.

    A row that was cancelled before leaves the draft alone, so a line the owner
    changed back by hand is not changed again by the next fetch.
    """
    if not event.session_id:
        return SessionCancellation()
    with transaction.atomic():
        # Locked, so the draft cannot be sent while its line changes.
        drafts = list(
            Invoice.objects.select_for_update().filter(
                practice=event.practice,
                status=Invoice.Status.DRAFT,
                pk__in=InvoiceItem.objects.filter(session=event.session).values("invoice"),
            )
        )
        line = None
        if event.status != PendingCalendarEvent.Status.CANCELLED:
            line = (
                InvoiceItem.objects.filter(session=event.session, invoice__in=drafts)
                .without_cancellation_fees()
                .select_related("invoice")
                .first()
            )
        fee_type = cancellation_service_type(event.practice) if fee_due else None
        if line is None:
            if is_session_already_billed(event.session_id):
                return SessionCancellation()
        elif fee_type is not None:
            line.service_type = fee_type
            line.save()
        elif SessionLog.objects.filter(session=event.session).exists():
            return SessionCancellation()
        else:
            line.delete()
        # Only ever set here: the row of an entry that was replaced by a renamed
        # one is cancelled later, and must not take the fee back.
        fee = {"cancellation_fee_due": True} if fee_due else {}
        Session.objects.filter(pk=event.session_id).update(cancelled=True, **fee)
    return SessionCancellation(changed=True, draft=line.invoice if line else None)


def is_billed_as_held(event: PendingCalendarEvent) -> bool:
    """Whether the event's session is billed as one that took place.

    Billed as a cancellation fee is what a cancelled entry should end up as.
    """
    if not event.session_id:
        return False
    return Session.objects.filter(pk=event.session_id, cancelled=False).billed().exists()


def update_event_session(event: PendingCalendarEvent, **updates: Any) -> SessionUpdate | None:
    """Carry a calendar change over to the event's session; None if it has none.

    A session billed on an issued invoice keeps its date and duration: the
    invoice PDF reads them from the session, and QuerySet.update() skips the
    freeze in signals.py, so the check has to happen here. The time and the
    calendar link still follow the calendar; they are not on the invoice.
    A draft invoice follows the session's new date and length.
    """
    session = Session.objects.filter(pk=event.session_id).first() if event.session_id else None
    if session is None:
        return None
    held_by = None
    invoice = session.protected_invoice()
    if invoice is not None:
        held = [
            field
            for field in LOCKED_SESSION_FIELDS
            if field in updates and updates.pop(field) != getattr(session, field)
        ]
        held_by = invoice if held else None
    if updates:
        Session.objects.filter(pk=session.pk).update(**updates)
    drafts: list[Invoice] = []
    if any(field in updates for field in LOCKED_SESSION_FIELDS):
        old_duration = session.duration
        session.refresh_from_db()
        drafts = follow_session_on_drafts(session, old_duration)
    return SessionUpdate(session, held_by, tuple(drafts))


def reinstate_event_session(
    event: PendingCalendarEvent, *, event_date: date, event_time: time | None, duration: int
) -> Reinstatement:
    """Bring back the session of an entry that is live again in the calendar.

    A cancellation fee billed on an issued invoice stays: clearing the
    cancellation would leave the session looking live while the invoice still
    bills the fee. That invoice comes back as ``fee_billed_on``.
    """
    session = Session.objects.filter(pk=event.session_id).first() if event.session_id else None
    if session is None:
        return Reinstatement()
    updates: dict[str, Any] = {
        "session_date": event_date,
        "session_time": event_time,
        "duration": duration,
    }
    fee_billed_on = None
    if session.cancelled or session.cancellation_fee_due:
        # Not protected_invoice(): a cancelled invoice bills no fee any more.
        items = session.invoice_items.on_live_invoices().select_related("invoice")
        fee_billed_on = next((i.invoice for i in items if i.invoice.is_protected), None)
    if fee_billed_on is None:
        updates |= {"cancelled": False, "cancellation_fee_due": False}
    return Reinstatement(fee_billed_on, update_event_session(event, **updates))


def book_event_session(
    client: Client,
    *,
    event_id: str,
    event_date: date,
    event_time: time | None,
    duration: int,
    cancelled: bool,
) -> Session | None:
    """Get or create the session of a newly seen event, and link the event to it.

    An event first seen as "(cancel)" gets a cancelled one, if its
    cancellation costs a fee; without a fee there is nothing to keep (None).
    """
    if cancelled and not cancellation_costs_a_fee(client.practice, duration):
        return None
    session, created = Session.objects.get_or_create(
        client=client,
        session_date=event_date,
        session_time=event_time,
        defaults={
            "duration": duration,
            "calendar_event_id": event_id,
            "cancelled": cancelled,
            "cancellation_fee_due": cancelled,
        },
    )
    if cancelled and not created and not is_session_already_billed(session):
        # The slot was deleted and entered again as "(cancel)".
        Session.objects.filter(pk=session.pk).update(cancelled=True, cancellation_fee_due=True)
    if not PendingCalendarEvent.objects.filter(session=session).exists():
        # The client is one of the practice's own, so its practice is the one
        # whose row this is.
        PendingCalendarEvent.objects.filter(
            practice_id=client.practice_id, google_event_id=event_id
        ).update(session=session)
    return session
