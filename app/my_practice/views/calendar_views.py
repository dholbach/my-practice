"""
Google Calendar integration views for session import.
Includes OAuth2 flow and event approval/import functionality.
"""

import json
import logging
from datetime import datetime
from decimal import Decimal

from django.contrib import messages
from django.db.models import Count, Exists, OuterRef
from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from ..models import Client, Invoice, InvoiceItem, PendingCalendarEvent, ServiceType
from ..typed_request import AuthenticatedRequest
from ..utils.billing_helpers import is_session_already_billed, resolve_session_rate
from ..utils.calendar_event_processor import (
    CalendarImportProcessor,
    build_user_overrides,
    parse_date_range,
)
from ..utils.calendar_import_helpers import session_slot_billed
from ..utils.google_calendar import (
    CalendarUnreachable,
    GoogleCalendarOAuth,
    list_calendars,
)
from ..utils.view_helpers import json_error

logger = logging.getLogger(__name__)


def _calendar_unreachable_message() -> str:
    """Shown when the token refresh couldn't reach Google (#756): the
    connection is fine as far as anyone knows, so don't suggest reconnecting."""
    return _(
        "Google Calendar could not be reached. Check the network connection and try "
        "again; the calendar connection itself was not changed."
    )


@require_POST
def calendar_authorize(request: AuthenticatedRequest) -> HttpResponse:
    """
    Initiate OAuth2 flow to authorize Google Calendar access.

    POST only, so another site can't start a consent flow (and overwrite the
    session's pending OAuth state) by linking here.
    """
    redirect_uri = request.build_absolute_uri(reverse("calendar_oauth2callback"))
    flow = GoogleCalendarOAuth.create_flow(redirect_uri)

    # Generate authorization URL with PKCE (required by Google)
    authorization_url, state = flow.authorization_url(
        access_type="offline",
        include_granted_scopes="true",
        prompt="consent",  # Force consent to get refresh token
        code_challenge_method="S256",
    )

    # Store state and PKCE verifier in session
    request.session["oauth_state"] = state
    request.session["oauth_code_verifier"] = flow.code_verifier

    return redirect(authorization_url)


def calendar_oauth2callback(request: AuthenticatedRequest) -> HttpResponse:
    """
    Handle OAuth2 callback from Google.
    Store tokens in database.
    """
    # Verify state to prevent CSRF
    state = request.session.get("oauth_state")
    if not state or state != request.GET.get("state"):
        messages.error(request, _("OAuth state mismatch. Please try again."))
        return redirect("dashboard")

    # Create flow and exchange code for tokens
    redirect_uri = request.build_absolute_uri(reverse("calendar_oauth2callback"))
    flow = GoogleCalendarOAuth.create_flow(redirect_uri)
    flow.state = state
    flow.code_verifier = request.session.pop("oauth_code_verifier", None)

    try:
        flow.fetch_token(code=request.GET.get("code"))
        practice = getattr(request, "current_practice", None)
        GoogleCalendarOAuth.save_token(flow.credentials, practice=practice)

        messages.success(request, _("✅ Google Calendar connected successfully!"))
        return redirect("calendar_import")

    except Exception:
        logger.exception("Google Calendar authorization failed")
        messages.error(request, _("Authorization error. Details are in the server log."))
        return redirect("dashboard")


def calendar_import(request: AuthenticatedRequest) -> HttpResponse:
    """Show calendar import interface — list events from Google Calendar and allow import."""
    practice = getattr(request, "current_practice", None)
    try:
        service = GoogleCalendarOAuth.get_service(practice=practice)
    except CalendarUnreachable:
        messages.error(request, _calendar_unreachable_message())
        return redirect("dashboard")
    if not service:
        messages.warning(request, _("Please connect your Google Calendar first."))
        return render(request, "my_practice/calendar_connect.html")

    token = GoogleCalendarOAuth.get_active_token(practice)

    if request.method == "POST":
        if request.POST.get("clear_calendar"):
            if token:
                token.calendar_id = ""
                token.save(update_fields=["calendar_id"])
            return redirect("calendar_import")

        calendar_id = request.POST.get("calendar_id")
        if calendar_id and token:
            token.calendar_id = calendar_id
            token.save(update_fields=["calendar_id"])
            messages.success(request, _("Calendar selected."))
        return redirect("calendar_import")

    if not token or not token.calendar_id:
        try:
            calendars = list_calendars(service)
        except Exception:
            logger.exception("Listing Google calendars failed")
            messages.error(request, _("Error loading calendars. Details are in the server log."))
            calendars = []
        return render(request, "my_practice/calendar_select.html", {"calendars": calendars})

    calendar_id = token.calendar_id
    start_date, end_date = parse_date_range(request)

    try:
        processor = CalendarImportProcessor(request)
        parsed_events = processor.fetch_and_parse(service, calendar_id, start_date, end_date)
        request.session["cached_events"] = processor.build_cache(
            parsed_events, start_date, end_date
        )
        processor.mark_duplicates(parsed_events)

        already_imported_count = sum(1 for e in parsed_events if e.get("already_imported"))
        parsed_events = [e for e in parsed_events if not e.get("already_imported")]

        clients = (
            Client.objects.for_current_practice(request)
            .only("id", "client_code", "full_name")
            .order_by("full_name")
        )
        service_types = (
            ServiceType.objects.for_current_practice_with_globals(request).all().order_by("code")
        )

        context = {
            "events": parsed_events,
            "clients": clients,
            "service_types": service_types,
            "start_date": start_date,
            "end_date": end_date,
            "total_events": len(parsed_events),
            "already_imported_count": already_imported_count,
            **_event_category_counts(parsed_events),
        }
        return render(request, "my_practice/calendar_import.html", context)

    except Exception:
        logger.exception("Loading calendar events failed")
        messages.error(request, _("Error loading calendar events. Details are in the server log."))
        return redirect("dashboard")


def _is_ready_event(e: dict) -> bool:
    return bool(e["matched_client"]) and not e["is_cancelled"] and not e.get("is_duplicate")


def _is_unknown_event(e: dict) -> bool:
    return not e["matched_client"] and not e["is_cancelled"] and not e.get("is_duplicate")


def _event_category_counts(parsed_events: list[dict]) -> dict:
    """Summary counts for the calendar-import event list, by category.

    Note: categories are not mutually exclusive — an event can be both
    cancelled and a duplicate, so ready/unknown counts explicitly exclude
    both, while duplicate/cancelled counts don't exclude each other.
    """
    return {
        "ready_count": sum(1 for e in parsed_events if _is_ready_event(e)),
        "duplicate_count": sum(1 for e in parsed_events if e.get("is_duplicate")),
        "cancelled_count": sum(1 for e in parsed_events if e["is_cancelled"]),
        "unknown_count": sum(1 for e in parsed_events if _is_unknown_event(e)),
    }


@require_POST
def calendar_import_events(request: AuthenticatedRequest) -> JsonResponse:
    """
    Bulk-import selected calendar events as InvoiceItems.
    Uses session-cached event data when fresh; falls back to Google API.
    """
    try:
        data = json.loads(request.body)
        events_to_process = data.get("events", [])
        if not events_to_process:
            return json_error(_("No events selected"))

        user_overrides = build_user_overrides(events_to_process)
        processor = CalendarImportProcessor(request)
        event_ids = {e.get("id") for e in events_to_process}

        parsed_events = None
        cached_data = request.session.get("cached_events")
        if cached_data:
            parsed_events = processor.rehydrate_from_cache(cached_data, event_ids)

        if not parsed_events:
            practice = getattr(request, "current_practice", None)
            try:
                service = GoogleCalendarOAuth.get_service(practice=practice)
            except CalendarUnreachable:
                return json_error(_calendar_unreachable_message(), 503)
            if not service:
                return json_error(_("Google Calendar not connected"), 401)
            token = GoogleCalendarOAuth.get_active_token(practice)
            calendar_id = token.calendar_id if token else ""
            if not calendar_id:
                return json_error(_("No calendar selected"), 404)
            try:
                parsed_events = processor.fetch_specific_events(
                    service, calendar_id, list(event_ids)
                )
            except Exception:
                logger.exception("Loading calendar events for import failed")
                return json_error(
                    _("Import failed due to an unexpected error. Details are in the server log."),
                    500,
                )

        from ..utils.calendar_import_helpers import create_invoice_items_from_events

        created, skipped, errors = create_invoice_items_from_events(
            approved_events=parsed_events, user_overrides=user_overrides, request=request
        )
        return JsonResponse(
            {"success": True, "created": created, "skipped": skipped, "errors": errors}
        )

    except json.JSONDecodeError:
        return json_error(_("Invalid JSON"))
    except Exception:
        logger.exception("Calendar import failed")
        return json_error(
            _("Import failed due to an unexpected error. Details are in the server log."), 500
        )


# ---------------------------------------------------------------------------
# P-013: Calendar Approval Queue
# ---------------------------------------------------------------------------


def calendar_approval_queue(request: AuthenticatedRequest) -> HttpResponse:
    """
    Show all pending calendar events grouped by client and billing month.

    Events are grouped so the practitioner can review them client-by-client
    and month-by-month before turning them into invoice items.
    """
    from itertools import groupby

    practice = getattr(request, "current_practice", None)
    if not practice:
        messages.error(request, _("No active practice found."))
        return redirect("dashboard")

    # Subquery: does an InvoiceItem already exist for this client/date/duration?
    duplicate_subquery = InvoiceItem.objects.filter(
        invoice__client=OuterRef("matched_client"),
        session__session_date=OuterRef("event_date"),
        session__duration__gte=OuterRef("duration_minutes") - 5,
        session__duration__lte=OuterRef("duration_minutes") + 5,
    )

    # Stale count: already-billed events still sitting as pending (shown separately, not in list)
    stale_count = (
        PendingCalendarEvent.objects.filter(
            practice=practice,
            status=PendingCalendarEvent.Status.PENDING,
        )
        .annotate(is_duplicate=Exists(duplicate_subquery))
        .filter(is_duplicate=True)
        .count()
    )

    pending_events = (
        PendingCalendarEvent.objects.filter(
            practice=practice,
            status=PendingCalendarEvent.Status.PENDING,
        )
        .select_related("matched_client", "suggested_service_type")
        .exclude(Exists(duplicate_subquery))
        .order_by("matched_client__client_code", "event_date")
    )

    # Group by (matched_client, billing_month)
    grouped = []
    for (client, month), events_iter in groupby(
        pending_events,
        key=lambda e: (e.matched_client, e.billing_month),
    ):
        events = list(events_iter)
        grouped.append(
            {
                "client": client,
                "month": month,
                "events": events,
                "count": len(events),
            }
        )

    # Build a client → list[invoice] map for draft invoices with item count + total.
    # This avoids N+1 queries and lets the template show useful info in the dropdown.
    client_ids = [g["client"].pk for g in grouped if g["client"] is not None]
    draft_invoices = (
        Invoice.objects.for_practice(practice)
        .filter(client_id__in=client_ids, status=Invoice.Status.DRAFT)
        .annotate(item_count=Count("items"))
        .order_by("-invoice_date")
    )
    draft_invoice_map: dict[int, list] = {}
    for inv in draft_invoices:
        draft_invoice_map.setdefault(inv.client_id, []).append(inv)

    for group in grouped:
        group["invoices"] = draft_invoice_map.get(group["client"].pk, []) if group["client"] else []

    total_pending = pending_events.count()

    return render(
        request,
        "my_practice/calendar_approval_queue.html",
        {
            "grouped": grouped,
            "total_pending": total_pending,
            "stale_count": stale_count,
        },
    )


@require_POST
def calendar_queue_import(request: AuthenticatedRequest) -> JsonResponse:
    """
    Import selected pending calendar events as invoice items (P-013).

    Expects JSON: {"event_ids": [1, 2, 3], "invoice_id": 42}
    If invoice_id is omitted, events go onto each client's current draft
    invoice (or a newly created one).

    Returns JSON with counts of created/skipped/errors.
    """
    try:
        data = json.loads(request.body)
        event_ids = data.get("event_ids", [])
        invoice_id = data.get("invoice_id")

        if not event_ids:
            return json_error(_("No events selected."))

        practice = getattr(request, "current_practice", None)
        events = PendingCalendarEvent.objects.filter(
            pk__in=event_ids,
            practice=practice,
            status=PendingCalendarEvent.Status.PENDING,
        ).select_related("matched_client", "suggested_service_type")

        from ..utils.calendar_import_helpers import create_invoice_items_from_events

        overrides = {"invoice_id": invoice_id} if invoice_id else {}
        created = skipped = 0
        errors: list[str] = []
        imported_ids: list[int] = []
        new_invoices: dict[int, Invoice] = {}
        # One call per event, so only the events that really produced an invoice item are
        # marked imported. The rest stay pending, to be fixed or skipped from the queue.
        for ev in events:
            parsed_event = {
                "id": ev.google_event_id,
                "summary": ev.summary,
                "start": (
                    datetime.combine(ev.event_date, ev.event_time) if ev.event_time else None
                ),
                "duration_minutes": ev.duration_minutes,
                "matched_client": ev.matched_client,
                "suggested_service_type_obj": ev.suggested_service_type,
            }
            ev_created, ev_skipped, ev_errors = create_invoice_items_from_events(
                approved_events=[parsed_event],
                user_overrides={ev.google_event_id: overrides},
                request=request,
                new_invoices=new_invoices,
            )
            created += ev_created
            skipped += ev_skipped
            errors.extend(ev_errors)
            if ev_created:
                imported_ids.append(ev.pk)

        events.filter(pk__in=imported_ids).update(status=PendingCalendarEvent.Status.IMPORTED)

        return JsonResponse(
            {
                "success": True,
                "created": created,
                "skipped": skipped,
                "errors": errors,
                "imported_ids": imported_ids,
            }
        )

    except json.JSONDecodeError:
        return json_error(_("Invalid JSON"))
    except Exception:
        logger.exception("Calendar queue import failed")
        return json_error(
            _("Import failed due to an unexpected error. Details are in the server log."), 500
        )


@require_POST
def calendar_queue_skip_duplicates(request: AuthenticatedRequest) -> JsonResponse:
    """
    Mark all pending events that already have a matching InvoiceItem as skipped.

    A match is: same client, same date, duration within ±5 min.
    """
    practice = getattr(request, "current_practice", None)

    duplicate_subquery = InvoiceItem.objects.filter(
        invoice__client=OuterRef("matched_client"),
        session__session_date=OuterRef("event_date"),
        session__duration__gte=OuterRef("duration_minutes") - 5,
        session__duration__lte=OuterRef("duration_minutes") + 5,
    )

    duplicates = (
        PendingCalendarEvent.objects.filter(
            practice=practice,
            status=PendingCalendarEvent.Status.PENDING,
        )
        .annotate(is_duplicate=Exists(duplicate_subquery))
        .filter(is_duplicate=True)
    )

    count = duplicates.count()
    duplicates.update(status=PendingCalendarEvent.Status.SKIPPED)

    return JsonResponse({"success": True, "skipped": count})


@require_POST
def calendar_queue_skip(request: AuthenticatedRequest, pk: int) -> JsonResponse:
    """Mark a single pending calendar event as skipped (P-013)."""
    practice = getattr(request, "current_practice", None)
    try:
        event = PendingCalendarEvent.objects.get(
            pk=pk,
            practice=practice,
            status=PendingCalendarEvent.Status.PENDING,
        )
        event.skip()
        return JsonResponse({"success": True, "event_id": pk})
    except PendingCalendarEvent.DoesNotExist:
        return json_error(_("Event not found."), 404)


def _fetch_pending_event(pk: int, practice) -> "PendingCalendarEvent | None":
    try:
        return PendingCalendarEvent.objects.select_related(
            "matched_client", "suggested_service_type"
        ).get(pk=pk, practice=practice, status=PendingCalendarEvent.Status.PENDING)
    except PendingCalendarEvent.DoesNotExist:
        return None


def _skip_pending_event(
    request: AuthenticatedRequest, event: "PendingCalendarEvent", redirect_target
):
    event.skip()
    messages.success(
        request,
        _("Event on %(date)s skipped.") % {"date": event.event_date.strftime("%d.%m.%Y")},
    )
    return redirect_target


def _resolve_quick_action_service_type(
    event: "PendingCalendarEvent", practice
) -> "ServiceType | None":
    """Prefer the calendar-matched service type, fall back to the default 60min type."""
    if event.suggested_service_type is not None:
        return event.suggested_service_type

    from django.db.models import Q

    return ServiceType.objects.filter(
        Q(practice=practice) | Q(practice__isnull=True),
        code="therapy_60",
    ).first()


def _resolve_billing_inputs(
    request: AuthenticatedRequest, event: "PendingCalendarEvent", client, practice
) -> tuple | None:
    """Resolve (service_type, rate) for a quick-action import.

    Emits its own error message and returns None if either can't be resolved.
    """
    service_type = _resolve_quick_action_service_type(event, practice)
    if service_type is None:
        messages.error(request, _("No matching service type found."))
        return None

    rate = resolve_session_rate(client, service_type)
    if rate == Decimal("0") and service_type.code != "initial_consultation":
        messages.error(
            request,
            _("No hourly rate set for %(code)s.") % {"code": client.client_code},
        )
        return None

    return service_type, rate


def _resolve_quick_action_invoice(action: str, client, event: "PendingCalendarEvent") -> Invoice:
    from datetime import datetime as dt

    from ..utils import get_next_invoice_number
    from ..utils.calendar_import_helpers import get_or_create_invoice_for_month

    if action == "new_invoice":
        return Invoice.objects.create(
            client=client,
            invoice_date=event.event_date.replace(day=1),
            invoice_number=get_next_invoice_number(client),
            status=Invoice.Status.DRAFT,
            practice=client.practice,
        )
    event_dt = dt.combine(event.event_date, event.event_time or dt.min.time())
    return get_or_create_invoice_for_month(client, event_dt)


class _AlreadyBilled(Exception):
    """The event's session was billed between the first check and the locked one."""


def _event_already_billed(
    client, event: "PendingCalendarEvent", service_type, *, lock: bool = False
) -> bool:
    """Whether the event is already on a non-cancelled invoice.

    Three ways to tell, any one is enough:
    - its slot (client, date, time) is billed, under any service type;
    - the session the calendar fetch linked to it is billed;
    - the client has the same service type billed that day, which catches a
      session entered by hand without a time.

    The first two are new (#751): the old check was only the third, so an
    event billed under another type (say 90 min, or a cancellation fee) could
    be charged twice. lock=True holds the slot's Session row, as the bulk
    import does, so two quick actions can't both pass.
    """
    if session_slot_billed(client, event.event_date, event.event_time, lock=lock):
        return True
    if event.session_id is not None and is_session_already_billed(event.session_id):
        return True
    return (
        InvoiceItem.objects.filter(
            invoice__client=client,
            session__session_date=event.event_date,
            service_type=service_type,
        )
        .on_live_invoices()
        .exists()
    )


def _mark_event_imported(event: "PendingCalendarEvent") -> None:
    """The event's session is billed already: take it out of the queue."""
    PendingCalendarEvent.objects.filter(
        pk=event.pk, status=PendingCalendarEvent.Status.PENDING
    ).update(status=PendingCalendarEvent.Status.IMPORTED)


def _create_session_and_invoice_item(
    action: str, event: "PendingCalendarEvent", client, service_type, rate
) -> Invoice:
    """Bill the event; raise _AlreadyBilled, with nothing written, if its
    session was billed in the meantime."""
    from django.db import transaction

    from ..models import InvoiceItem, Session
    from ..utils import sync_no_next_session_tag

    with transaction.atomic():
        session, _created = Session.objects.get_or_create(
            client=client,
            session_date=event.event_date,
            session_time=event.event_time,
            defaults={
                "duration": service_type.default_duration,
                "calendar_event_id": event.google_event_id,
            },
        )
        if _event_already_billed(client, event, service_type, lock=True):
            raise _AlreadyBilled
        # Resolved inside the transaction so a refused import leaves no empty
        # new invoice behind.
        invoice = _resolve_quick_action_invoice(action, client, event)
        InvoiceItem.objects.create(
            invoice=invoice,
            service_type=service_type,
            quantity=Decimal("1.00"),
            rate=rate,
            total=rate,
            session=session,
        )
        event.status = PendingCalendarEvent.Status.IMPORTED
        event.session = session
        event.save(update_fields=["status", "session"])
        sync_no_next_session_tag(client)
    return invoice


@require_POST
def calendar_event_quick_action(request: AuthenticatedRequest, pk: int) -> HttpResponse:
    """
    Handle inline import/ignore of a single pending calendar event from the client detail page.

    POST fields:
    - action: "current_invoice" | "new_invoice" | "ignore"

    For import actions, creates a Session + InvoiceItem and marks the event as IMPORTED.
    For "ignore", marks the event as SKIPPED.
    Redirects back to the client detail page.
    """
    from django.shortcuts import redirect

    practice = getattr(request, "current_practice", None)
    action = request.POST.get("action")

    event = _fetch_pending_event(pk, practice)
    if event is None:
        messages.error(request, _("Event not found."))
        return redirect("client_list")

    client = event.matched_client
    # A match stored before matching was scoped may name another practice's client.
    if client and client.practice_id != event.practice_id:
        client = None
    redirect_target = (
        redirect("client_detail", pk=client.pk) if client else redirect("calendar_approval_queue")
    )

    if action == "ignore":
        return _skip_pending_event(request, event, redirect_target)

    if action not in ("current_invoice", "new_invoice"):
        messages.error(request, _("Unknown action."))
        return redirect_target

    if not client:
        messages.error(request, _("No client assigned to this event."))
        return redirect("calendar_approval_queue")

    billing_inputs = _resolve_billing_inputs(request, event, client, practice)
    if billing_inputs is None:
        return redirect_target
    service_type, rate = billing_inputs

    already_billed_message = _("Session on %(date)s is already billed.") % {
        "date": event.event_date.strftime("%d.%m.%Y")
    }
    if _event_already_billed(client, event, service_type):
        _mark_event_imported(event)
        messages.warning(request, already_billed_message)
        return redirect_target

    try:
        invoice = _create_session_and_invoice_item(action, event, client, service_type, rate)
        messages.success(
            request,
            _("Event on %(date)s added to invoice %(number)s.")
            % {"date": event.event_date.strftime("%d.%m.%Y"), "number": invoice.invoice_number},
        )
    except _AlreadyBilled:
        _mark_event_imported(event)
        messages.warning(request, already_billed_message)
    except Exception:
        logger.exception("Quick action import of a calendar event failed")
        messages.error(request, _("Import error. Details are in the server log."))

    return redirect_target
