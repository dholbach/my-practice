"""
Helper functions for calendar event import to InvoiceItems.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal

from django.db import transaction
from django.db.models import Q
from django.utils.translation import gettext as _

from ..models import Client, Invoice, InvoiceItem, ServiceType, Session
from .billing_helpers import (
    build_service_type_maps,
    cancellation_service_type,
    create_invoice_item_for_session,
    is_session_already_billed,
    lock_sessions,
    resolve_session_rate,
    service_type_for_minutes,
)
from .invoice_helpers import get_next_invoice_number
from .tag_helpers import sync_no_next_session_tag

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Refusal:
    """Why an event can't be billed: the message the user sees.

    ``skipped`` says whether it counts among the skipped events in the import
    summary; an event with no service type or no date is reported as an error
    only. The resolvers below return their value or a Refusal, so a caller
    checks ``isinstance(value, Refusal)`` and never holds a value that may be
    missing. Not an exception on purpose: its text is written for the user,
    and no exception's text reaches the user (test_exception_text_not_shown).
    """

    message: str
    skipped: bool = True


# ── Private resolution helpers ────────────────────────────────────────────────


def _resolve_client(event: dict, overrides: dict, practice) -> Client | Refusal:
    """The event's client in the importing practice."""
    client_id = overrides.get("client_id")
    if client_id:
        try:
            return Client.objects.for_practice(practice).get(id=client_id)
        except Client.DoesNotExist:
            return Refusal(
                _("Client ID %(id)s not found for event %(summary)s")
                % {"id": client_id, "summary": event.get("summary")}
            )
    matched: Client | None = event.get("matched_client")
    # A stored match from before matching was scoped may name another
    # practice's client; never write sessions or invoice items onto it.
    if matched and practice is not None and matched.practice_id == practice.id:
        return matched
    return Refusal(_("No client for event: %(summary)s") % {"summary": event.get("summary")})


def _resolve_service_type(event: dict, overrides: dict, practice) -> ServiceType | Refusal:
    """The chosen, suggested or default service type."""
    service_type_id = overrides.get("service_type_id")
    if service_type_id:
        service_type = ServiceType.objects.filter(
            Q(practice=practice) | Q(practice__isnull=True), id=service_type_id
        ).first()
        if service_type is None:
            return Refusal(
                _("Service type ID %(id)s not found") % {"id": service_type_id}, skipped=False
            )
        return service_type
    suggested: ServiceType | None = event.get("suggested_service_type_obj")
    if suggested:
        return suggested
    default = default_service_type(practice)
    if default is None:
        return Refusal(
            _("No default service type found for event: %(summary)s")
            % {"summary": event.get("summary")},
            skipped=False,
        )
    return default


def _resolve_invoice(
    client: Client, event_date: datetime, overrides: dict, new_invoices: dict[int, Invoice]
) -> Invoice | Refusal:
    """The invoice the event's item goes on.

    Honors an explicit invoice_id override (e.g. the invoice picked in the
    calendar approval queue's dropdown) instead of always falling back to the
    client's current draft invoice. Scoped to the resolved client so a
    user-supplied id can't reference another client's/practice's invoice.

    "new" means one new invoice for the batch, not one per event: the invoice
    created for a client is kept in new_invoices and reused for the rest.
    """
    invoice_id = overrides.get("invoice_id")
    if invoice_id == "new":
        if client.pk not in new_invoices:
            new_invoices[client.pk] = create_draft_invoice(client, event_date)
        return new_invoices[client.pk]
    if invoice_id:
        try:
            return Invoice.objects.get(pk=invoice_id, client=client)
        except Invoice.DoesNotExist:
            return Refusal(
                _("Invoice ID %(id)s not found for client %(code)s")
                % {"id": invoice_id, "code": client.client_code}
            )
    return get_or_create_invoice_for_month(client, event_date)


def resolve_rate(
    client: Client, service_type: ServiceType, session: Session | None = None
) -> Decimal | Refusal:
    """The suggested rate, or a Refusal when the client has no hourly rate.

    Delegates to billing_helpers.resolve_session_rate — the single source of
    truth for rate resolution shared with the manual invoice-creation and
    calendar-approval flows — and only adds the "no hourly rate configured"
    error this import flow surfaces to the user.
    """
    if session is None:
        rate = resolve_session_rate(client, service_type)
    else:
        rate = resolve_session_rate(
            client, service_type, minutes=session.duration, group_size=session.group_size
        )
    if rate == Decimal("0") and service_type.code != ServiceType.INITIAL_CONSULTATION:
        return Refusal(
            _("Client %(code)s has no hourly rate — set it in client settings")
            % {"code": client.client_code}
        )
    return rate


@dataclass(frozen=True)
class SlotFee:
    """What a calendar slot is billed as."""

    service_type: ServiceType
    minutes: int
    rate: Decimal


def price_calendar_slot(
    client: Client,
    service_type: ServiceType,
    *,
    session_date: date,
    session_time: time | None,
    event_minutes: int | None,
) -> SlotFee | Refusal:
    """Price a calendar slot like every other screen prices its session (ADR-0009).

    ``service_type`` is normally the type billing itself picks for the event's
    length. Then the fee follows the session's own length, which may have been
    edited since the event was fetched; without a session yet, the event's. Any
    other type was picked by hand (or is a free intro call that ran a few minutes
    off) and keeps its own length and full price.
    """
    minutes = event_minutes or service_type.default_duration
    maps = build_service_type_maps(client.practice)
    if service_type_for_minutes(maps.individual, minutes) != service_type:
        rate = resolve_rate(client, service_type)
        if isinstance(rate, Refusal):
            return rate
        return SlotFee(service_type, service_type.default_duration, rate)

    session = Session.objects.filter(
        client=client, session_date=session_date, session_time=session_time
    ).first() or Session(client=client, duration=minutes)
    if session.duration <= 0:
        # Booked from an all-day event: no length of its own to price by.
        session.duration = minutes
    own_type = service_type_for_minutes(maps.for_session(session), session.duration)
    service_type = own_type or service_type
    rate = resolve_rate(client, service_type, session)
    if isinstance(rate, Refusal):
        return rate
    return SlotFee(service_type, session.duration, rate)


def session_slot_billed(client: Client, session_date, session_time, *, lock: bool = False) -> bool:
    """Whether the client's session in this slot already has an item on a
    non-cancelled invoice, however it was billed (session log, quick action,
    an earlier import). A pending event doesn't learn about those, so a stale
    queue page can still submit it. lock=True holds the Session row until the
    transaction ends, so two imports of the same slot can't both pass."""
    sessions = Session.objects.filter(
        client=client, session_date=session_date, session_time=session_time
    )
    if lock:
        sessions = sessions.select_for_update()
    return InvoiceItem.objects.filter(session__in=sessions).on_live_invoices().exists()


class AlreadyBilled(Exception):
    """The slot was billed between the first check and the locked one; nothing was written."""


def default_service_type(practice) -> ServiceType | None:
    """The 60-minute therapy type, for a session with no calendar-matched type."""
    return ServiceType.objects.filter(
        Q(practice=practice) | Q(practice__isnull=True),
        code=ServiceType.THERAPY_60,
    ).first()


def bill_calendar_slot(
    *,
    client: Client,
    fee: SlotFee,
    session_date: date,
    session_time: time | None,
    calendar_event_id: str,
    invoice: "Invoice | Callable[[], Invoice]",
    already_billed: Callable[..., bool] | None = None,
) -> tuple[Session, InvoiceItem]:
    """Bill one calendar slot, in one transaction: the core of both the bulk
    import and the quick action on a single pending event.

    Gets or creates the slot's session, then checks again with the session row
    locked that it is not billed (``already_billed(lock=True)``, by default the
    slot check), so two imports of the same slot can't both pass; raises
    AlreadyBilled with nothing written if it is. Only then resolves ``invoice``
    (a callable is called here, so a refused slot leaves no empty new invoice
    behind), adds the item and updates the client's no-next-session tag. A
    first initial consultation sets the client's first-seen date.
    """
    service_type = fee.service_type
    with transaction.atomic():
        if service_type.code == ServiceType.INITIAL_CONSULTATION and not client.first_seen_date:
            client.first_seen_date = session_date
            client.save(update_fields=["first_seen_date"])
        session, _created = Session.objects.get_or_create(
            client=client,
            session_date=session_date,
            session_time=session_time,
            defaults={
                "duration": fee.minutes,
                "calendar_event_id": calendar_event_id,
            },
        )
        if already_billed is not None:
            billed = already_billed(lock=True)
        else:
            billed = session_slot_billed(client, session_date, session_time, lock=True)
        if billed:
            raise AlreadyBilled
        item = InvoiceItem.objects.create(
            invoice=invoice() if callable(invoice) else invoice,
            service_type=service_type,
            quantity=Decimal("1.00"),
            rate=fee.rate,
            session=session,
        )
        sync_no_next_session_tag(client)
    return session, item


def _import_event(
    event: dict,
    event_id: str,
    overrides: dict,
    practice,
    new_invoices: dict[int, Invoice],
) -> Refusal | None:
    """Bill one approved event; the Refusal says why it couldn't be, None that it was."""
    client = _resolve_client(event, overrides, practice)
    if isinstance(client, Refusal):
        return client
    service_type = _resolve_service_type(event, overrides, practice)
    if isinstance(service_type, Refusal):
        return service_type

    event_date = event.get("start")
    if not event_date:
        return Refusal(
            _("No date for event: %(summary)s") % {"summary": event.get("summary")},
            skipped=False,
        )

    session_time = event_date.time() if isinstance(event_date, datetime) else None
    # Before the invoice: a missing rate must not leave an empty new draft behind.
    fee = price_calendar_slot(
        client,
        service_type,
        session_date=event_date.date(),
        session_time=session_time,
        event_minutes=event.get("duration_minutes"),
    )
    if isinstance(fee, Refusal):
        return fee

    duplicate = Refusal(
        _("Duplicate: %(summary)s on %(date)s")
        % {"summary": event.get("summary"), "date": event_date.date()}
    )
    # Also before the invoice, for the same reason.
    if session_slot_billed(client, event_date.date(), session_time):
        return duplicate

    invoice = _resolve_invoice(client, event_date, overrides, new_invoices)
    if isinstance(invoice, Refusal):
        return invoice
    if InvoiceItem.objects.filter(
        invoice=invoice,
        session__session_date=event_date.date(),
        service_type=fee.service_type,
    ).exists():
        return duplicate

    try:
        bill_calendar_slot(
            client=client,
            fee=fee,
            session_date=event_date.date(),
            session_time=session_time,
            calendar_event_id=event_id,
            invoice=invoice,
        )
    except AlreadyBilled:
        return duplicate
    except Exception:
        # Only around the billing itself, which runs in its own transaction, so a
        # failure here leaves the rest of the batch importable.
        logger.exception("Creating an invoice item from a calendar event failed")
        return Refusal(
            _("Error creating %(summary)s. Details are in the server log.")
            % {"summary": event.get("summary")},
            skipped=False,
        )
    return None


# ── Public API ────────────────────────────────────────────────────────────────


def create_invoice_items_from_events(
    approved_events: list[dict],
    user_overrides: dict[str, dict],
    request,
    *,
    new_invoices: dict[int, Invoice] | None = None,
) -> tuple[int, int, list[str]]:
    """
    Create InvoiceItems from approved calendar events.

    Args:
        approved_events: List of event dicts from CalendarEventParser
        user_overrides: Dict mapping event IDs to override data
            {
                'event_id': {
                    'client_id': int,
                    'service_type_id': int,
                    'invoice_id': int,
                    'action': 'import' | 'skip'
                }
            }
            When invoice_id is omitted, the client's current draft invoice is
            used (or a new one is created).
        request: HttpRequest with current_practice
        new_invoices: Invoices already created for an invoice_id of "new", by
            client pk. Pass the same dict when one batch is imported over
            several calls, so the batch still gets a single new invoice.

    Returns:
        Tuple of (created_count, skipped_count, errors)
    """
    created = 0
    skipped = 0
    errors = []
    if new_invoices is None:
        new_invoices = {}

    for event in approved_events:
        event_id = event.get("id") or ""
        overrides = user_overrides.get(event_id, {})

        if overrides.get("action") == "skip":
            skipped += 1
            continue

        refusal = _import_event(event, event_id, overrides, request.current_practice, new_invoices)
        if refusal is None:
            created += 1
            continue
        errors.append(refusal.message)
        if refusal.skipped:
            skipped += 1

    return created, skipped, errors


def get_or_create_invoice_for_month(client: Client, day: date) -> Invoice:
    """
    Get or create a draft invoice for the given client.
    Uses a single running draft invoice per client instead of monthly invoices.

    Args:
        client: Client object
        day: Date within the target period (used for invoice_date if creating new)

    Returns:
        Invoice object (existing draft or newly created)
    """
    # Check if draft invoice exists for this client
    existing = Invoice.objects.filter(client=client, status=Invoice.Status.DRAFT).first()

    if existing:
        return existing

    return create_draft_invoice(client, day)


def create_draft_invoice(client: Client, day: date) -> Invoice:
    """Create a new draft invoice, first day of the given date's month as invoice_date."""
    first_day = day.replace(day=1)
    invoice_number = get_next_invoice_number(client)
    return Invoice.objects.create(
        client=client,
        invoice_date=first_day,
        invoice_number=invoice_number,
        status=Invoice.Status.DRAFT,
        practice=client.practice,
    )


def bill_session(session: "Session", practice) -> tuple[bool, str]:
    """
    Add an unbilled Session to the client's draft invoice (P-036 Phase 2).

    Priced like the billing overview does it (create_invoice_item_for_session):
    by the session's own length, and as a cancellation fee if one is due.

    Returns:
        (success: bool, message: str)
    """
    client = session.client
    if session.cancelled and not session.cancellation_fee_due:
        return False, _("The session was cancelled and no fee is due for it.")

    type_map = build_service_type_maps(practice).for_session(session)
    cancellation_type = cancellation_service_type(practice)
    service_type = service_type_for_minutes(type_map, session.duration)
    if service_type is None or (session.cancelled and cancellation_type is None):
        return False, _("No matching service type found.")

    if isinstance(resolve_rate(client, service_type, session), Refusal):
        return False, _("No hourly rate set for %(code)s.") % {"code": client.client_code}

    try:
        with transaction.atomic():
            lock_sessions([session])
            if is_session_already_billed(session):
                return False, _("Session is already billed.")
            invoice = get_or_create_invoice_for_month(client, session.session_date)
            create_invoice_item_for_session(invoice, session, type_map, cancellation_type)
            sync_no_next_session_tag(client)
    except Exception:
        logger.exception("Billing session %s failed", session.pk)
        return False, _("The session could not be billed.")

    return True, _("Session on %(date)s was billed.") % {
        "date": session.session_date.strftime("%d.%m.%Y")
    }
