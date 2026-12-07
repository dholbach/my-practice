"""
Shared helpers for session → InvoiceItem creation.

Four call sites need consistent service-type resolution, rate computation, and
already-billed detection:
  1. invoice_views.add_sessions_to_invoice
  2. invoice_views.create_invoice_with_sessions
  3. calendar_views (approval flow)
  4. calendar_import_helpers (manual calendar import flow, via resolve_session_rate)

Keeping this logic in one place means bugs fixed here fix all four.
"""

from decimal import Decimal

from django.db.models import F, Q

from ..models import ALL_PRACTICES, InvoiceItem, ServiceType
from ..models.base import PracticeScope


def build_service_type_map(
    practice: PracticeScope, *, group: bool = False
) -> dict[int, ServiceType]:
    """
    Return a {default_duration: ServiceType} dict for a practice.

    Includes global service types (practice=None); None gives only those, and
    ALL_PRACTICES every row. A session with one person never gets a group type,
    so the default map leaves them out; the map for group sessions
    (``group=True``) has them too, and a group type beats an individual one of
    the same length. Otherwise, when two types share a default_duration, the
    practice's own type beats a global one, and between types of the same
    scope the higher code (alphabetically) wins: the dict is built in that
    order, so later entries overwrite earlier ones and iteration order is
    stable.
    """
    service_types = ServiceType.objects.all()
    if practice is not ALL_PRACTICES:
        global_types = Q(practice__isnull=True)
        service_types = service_types.filter(
            global_types | Q(practice=practice) if practice else global_types
        )
    if not group:
        service_types = service_types.filter(is_group=False)
    return {
        st.default_duration: st
        for st in service_types.order_by("is_group", F("practice").asc(nulls_first=True), "code")
    }


FREE_SERVICE_CODES = frozenset({ServiceType.INITIAL_CONSULTATION})


def _is_charged(service_type: ServiceType) -> bool:
    """Whether a type has a price to scale: not free, not zero-length (cancellation)."""
    return service_type.default_duration > 0 and service_type.code not in FREE_SERVICE_CODES


def service_type_for_minutes(
    service_type_map: dict[int, ServiceType], minutes: int
) -> ServiceType | None:
    """
    Return the practice's service type for a session of `minutes`.

    An exact duration match wins. Otherwise the nearest charged type (ties go to
    the shorter one), so a 50-minute session is labelled and priced from the
    60-minute type. Free and zero-length types are never a fallback: the
    cancellation type used to be, and priced an unmatched session at nothing.
    """
    if minutes in service_type_map:
        return service_type_map[minutes]
    charged = [st for st in service_type_map.values() if _is_charged(st)]
    if not charged:
        return None
    return min(charged, key=lambda st: (abs(st.default_duration - minutes), st.default_duration))


def price_basis(service_type: ServiceType) -> str:
    """Which of the client's fees a type's price comes from.

    "free" (the intro call), "rate_90" (the separately negotiated 90-min fee,
    flat: practices often discount double sessions rather than charging 1.5x
    the 60-min fee; group types of 90 minutes or more keep it too), or
    "rate_60", scaled by the type's length: a 15-min check-in is a quarter, an
    individual 2-hour session two 60-minute sessions. The invoice form prices
    its rows by the same basis (invoice_items.js).
    """
    if service_type.code in FREE_SERVICE_CODES:
        return "free"
    duration = service_type.default_duration
    if duration == 90 or (service_type.is_group and duration >= 90):
        return "rate_90"
    return "rate_60"


def _type_price(client, service_type) -> Decimal:
    """The client's price for one session of exactly this type's length."""
    basis = price_basis(service_type)
    if basis == "free":
        return Decimal("0")
    if basis == "rate_90":
        return Decimal(str(client.hourly_rate_90 or client.hourly_rate_60 or 0))
    hourly_rate_60 = Decimal(str(client.hourly_rate_60 or 0))
    proration = Decimal(service_type.default_duration) / Decimal("60")
    return (hourly_rate_60 * proration).quantize(Decimal("0.01"))


def resolve_session_rate(
    client, service_type, *, minutes: int | None = None, group_size: int = 1
) -> Decimal:
    """
    Return the suggested fee for a session of this service type for the client.

    A session as long as its service type, a group session, or a call without
    `minutes` costs the type's price (`_type_price`; free consultations cost 0).
    Any other length scales a charged type's price by minutes (ADR-0009): a
    session ended by agreement after 30 minutes of a 60-minute type suggests half
    the fee. Pass the type `service_type_for_minutes` picks, so the base is never
    a free one. It is only a suggestion; the invoice line's rate stays editable.
    """
    price = _type_price(client, service_type)
    if (
        minutes is None
        or minutes == service_type.default_duration
        or group_size > 1
        or not _is_charged(service_type)
    ):
        return price
    return (price * Decimal(minutes) / Decimal(service_type.default_duration)).quantize(
        Decimal("0.01")
    )


def _map_for(
    session,
    service_type_map: dict[int, ServiceType],
    group_type_map: dict[int, ServiceType] | None,
) -> dict[int, ServiceType]:
    """The map a session's type is chosen from: the group map for a group session."""
    if session.group_size > 1 and group_type_map is not None:
        return group_type_map
    return service_type_map


def session_fee(
    client,
    session,
    service_type_map: dict[int, ServiceType],
    group_type_map: dict[int, ServiceType] | None = None,
) -> Decimal:
    """Suggested fee for an existing session, from its own length and group size.

    Pass ``group_type_map`` (``build_service_type_map(practice, group=True)``)
    whenever the sessions may include group sessions, so those get group types.
    """
    service_type = service_type_for_minutes(
        _map_for(session, service_type_map, group_type_map), session.duration
    )
    if service_type is None:
        return Decimal("0")
    return resolve_session_rate(
        client, service_type, minutes=session.duration, group_size=session.group_size
    )


def is_session_already_billed(session) -> bool:
    """
    Return True if the session is attached to any non-cancelled InvoiceItem.

    Cancelled invoices are excluded so that a re-billed session (after
    cancellation) is not refused.
    """
    return InvoiceItem.objects.filter(session=session).on_live_invoices().exists()


def create_invoice_item_for_session(
    invoice,
    session,
    service_type_map: dict[int, ServiceType],
    fallback_service_type: ServiceType | None = None,
) -> InvoiceItem | None:
    """
    Create an InvoiceItem for a session on a draft invoice.

    Returns the created InvoiceItem, or None when:
    - the session is already billed on a non-cancelled invoice, or
    - no service type could be resolved.

    Does NOT call Invoice.recalculate_and_save — the caller is responsible for
    that after all items have been created.
    """
    if is_session_already_billed(session):
        return None

    service_type = service_type_map.get(session.duration, fallback_service_type)
    if service_type is None:
        return None

    rate = resolve_session_rate(
        invoice.client, service_type, minutes=session.duration, group_size=session.group_size
    )
    return InvoiceItem.objects.create(
        invoice=invoice,
        session=session,
        service_type=service_type,
        rate=rate,
        quantity=Decimal("1.00"),
        total=rate,
    )


def bill_sessions_on_invoice(invoice, sessions, practice) -> int:
    """
    Add an item for each session to a draft invoice; return how many were added.

    Sessions that are already billed or have no resolvable service type are
    skipped. Does NOT call Invoice.recalculate_and_save — the caller does that.
    """
    maps = (build_service_type_map(practice), build_service_type_map(practice, group=True))
    added = 0
    for session in sessions:
        service_type_map = _map_for(session, *maps)
        if create_invoice_item_for_session(
            invoice,
            session,
            service_type_map,
            service_type_for_minutes(service_type_map, session.duration),
        ):
            added += 1
    return added
