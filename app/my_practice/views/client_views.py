"""
Client-related views.
"""

import contextlib
import logging
import os
from datetime import date
from typing import Any, cast

from dateutil.relativedelta import relativedelta
from django.contrib import messages
from django.db import models, transaction
from django.db.models import Max, Q, QuerySet
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from django.views.decorators.http import require_POST

from ..forms import ClientIntakeForm
from ..models import (
    INVOICE_RETENTION_YEARS,
    Client,
    ClientDocument,
    ClientTag,
    Invoice,
    InvoiceItem,
    Leistungserfassung,
    PendingCalendarEvent,
    Session,
)
from ..typed_request import AuthenticatedRequest
from ..utils import (
    RevenueCalculator,
    annotate_activity_status,
    annotate_client_counts,
    sort_tags_by_category,
)
from ..utils.calculations import held_sessions
from ..utils.email_utils import build_email, get_gdpr_deletion_email_content
from ..utils.file_processing import process_upload
from ..utils.google_calendar import CalendarEventParser
from ..utils.name_search import search_name
from ..utils.tag_helpers import get_sessions_missing_log
from ..utils.view_helpers import get_practice_object_or_404, get_scoped_client, json_error
from .crud_mixins import NextRedirectMixin, PracticeScopedListView, PracticeScopedUpdateView

logger = logging.getLogger(__name__)

GDPR_RETENTION_YEARS = 10


class ClientListView(PracticeScopedListView):
    """List all clients with workflow-focused card layout"""

    model = Client
    template_name = "my_practice/client_list_cards.html"
    context_object_name = "clients"
    # No pagination: the template has no page-navigation UI, so paginate_by
    # here would silently truncate the needs-attention/active/inactive
    # grouping to whatever fits on "page 1" with no way to reach the rest.
    ordering = ["client_code"]

    def get_queryset(self) -> QuerySet[Client]:
        # Get practice-scoped queryset from parent
        queryset = cast(QuerySet[Client], super().get_queryset())

        # PostgreSQL FTS for the name, icontains for code/email. Notes are
        # encrypted at rest, so the database cannot search them.
        search_query = self.request.GET.get("search", "").strip()
        if search_query:
            queryset, name_match = search_name(queryset, search_query, rank="_name_rank")
            queryset = queryset.filter(
                name_match
                | models.Q(client_code__icontains=search_query)
                | models.Q(email__icontains=search_query)
            )

        # Filter by tag
        tag_filter = self.request.GET.get("tag")
        if tag_filter:
            queryset = queryset.filter(tags__slug=tag_filter).distinct()

        # Prefetch tags for efficient display (prevents N+1 queries)
        queryset = queryset.prefetch_related("tags")

        queryset = queryset.annotate(
            total_revenue=RevenueCalculator.get_client_revenue_subquery(),
            **self._session_annotations(),
        )

        return queryset

    @staticmethod
    def _session_annotations() -> dict[str, Any]:
        """Last session, session count and "one is booked", as the client page means them.

        ``latest_session_date`` is the exception: any session at all, cancelled and future
        ones included, because GDPR deletion is checked against that.
        """
        today = timezone.localdate()
        own = Session.objects.filter(client=models.OuterRef("pk"))
        held = held_sessions(own, today=today)
        count = held.order_by().values("client").annotate(n=models.Count("pk")).values("n")
        return {
            "last_session_date": models.Subquery(
                held.order_by("-session_date").values("session_date")[:1]
            ),
            "total_sessions": models.Subquery(count),
            "has_upcoming_session": models.Exists(
                own.filter(cancelled=False, session_date__gt=today)
            ),
            "latest_session_date": models.Subquery(
                own.order_by("-session_date").values("session_date")[:1]
            ),
        }

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        today = timezone.localdate()
        all_clients = list(context["clients"])
        annotate_activity_status(all_clients, today=today)

        # Use centralized grouping function from client_helpers
        from ..utils.client_helpers import group_clients_by_activity

        # Free-form-items practices (P-122) bill without sessions, so their
        # clients never have a last_session_date — don't flag them as
        # needing attention purely for being session-inactive.
        track_session_inactivity = not self.request.current_practice.allows_free_form_items
        grouped = group_clients_by_activity(
            all_clients,
            use_attention_category=True,
            track_session_inactivity=track_session_inactivity,
        )

        clients_needs_attention = grouped["needs_attention"]
        clients_active_ok = grouped["active_ok"]
        clients_inactive = grouped["inactive"]

        context["clients_needs_attention"] = clients_needs_attention
        context["clients_active_ok"] = clients_active_ok
        context["clients_inactive"] = clients_inactive

        clients_inactive_by_year: dict[int | None, list] = {}
        for client in clients_inactive:
            year = client.last_session_year if client.last_session_year else None

            if year not in clients_inactive_by_year:
                clients_inactive_by_year[year] = []
            clients_inactive_by_year[year].append(client)

        # Sort years descending (most recent first), with None (no sessions) last
        context["clients_inactive_by_year"] = dict(
            sorted(
                clients_inactive_by_year.items(),
                key=lambda x: (
                    x[0] is None,
                    -x[0] if isinstance(x[0], int) else 0,
                ),
            )
        )

        # Clients eligible for GDPR deletion (inactive + last session 10+ years ago)
        retention_cutoff = _gdpr_cutoff()
        clients_deletion_eligible = [
            c
            for c in clients_inactive
            if c.latest_session_date and c.latest_session_date <= retention_cutoff
        ]
        context["clients_deletion_eligible"] = clients_deletion_eligible

        # Stats for header
        context["stats"] = {
            "needs_attention": len(clients_needs_attention),
            "active_ok": len(clients_active_ok),
            "inactive": len(clients_inactive),
            "total": len(all_clients),
        }

        context["current_filter"] = self.request.GET.get("filter", "all")
        context["search_query"] = self.request.GET.get("search", "")
        context["current_tag"] = self.request.GET.get("tag", "")

        # Clients with past sessions that have no SessionLog yet — live query for the 📝 indicator.
        clients_needing_log = set(
            get_sessions_missing_log(practice=self.request.current_practice).values_list(
                "client_id", flat=True
            )
        )
        context["clients_needing_log"] = clients_needing_log

        # Get all tags with client counts for filter UI
        # Sort by category priority (attention → general → exit), then alphabetically
        all_tags = annotate_client_counts(
            ClientTag.objects.all(), practice=self.request.current_practice
        )
        context["all_tags"] = sort_tags_by_category(all_tags)

        return context


class ClientIntakeView(NextRedirectMixin, PracticeScopedUpdateView):
    """Client intake/edit form - supports both creating and updating clients"""

    model = Client
    form_class = ClientIntakeForm
    template_name = "my_practice/client_intake.html"
    success_url = reverse_lazy("client_list")
    success_message = _("Client {obj.full_name} saved successfully!")

    def get_form_kwargs(self):
        """Pass request so the form can hide therapy-only fields for
        free-form-items (P-122) practices."""
        kwargs = super().get_form_kwargs()
        kwargs["request"] = self.request
        return kwargs

    def get_object(self, queryset=None):
        """Get existing client if pk is provided, else return new instance"""
        # Check if we have a pk in URL kwargs (for /clients/<pk>/edit/)
        pk = self.kwargs.get("pk")

        if pk:
            # Edit mode: Load existing client
            if queryset is None:
                queryset = self.get_queryset()
            return get_object_or_404(queryset, pk=pk)

        # Check legacy client parameter (for ?client=ID style URLs)
        client_id = self.request.GET.get("client") or self.request.POST.get("client_id")
        if client_id and client_id != "None":
            if queryset is None:
                queryset = self.get_queryset()
            return get_object_or_404(queryset, pk=client_id)

        # Create mode: Return new instance
        return Client()

    def form_valid(self, form):
        """Save with practice assignment for new clients"""
        # Set practice if creating new client (no pk yet)
        if not form.instance.pk and not form.instance.practice_id:
            form.instance.practice = self.request.current_practice

        return super().form_valid(form)


def client_detail(request, pk):
    """Client detail view with invoice history and statistics."""
    from django.db.models import Prefetch

    from ..utils import ClientDetailContextBuilder

    client = get_object_or_404(
        Client.objects.for_current_practice(request).prefetch_related(
            Prefetch(
                "invoices",
                queryset=Invoice.objects.order_by("-invoice_date").prefetch_related(
                    Prefetch(
                        "items",
                        queryset=InvoiceItem.objects.select_related("session", "service_type"),
                    ),
                    "allocations",
                ),
            ),
            "tags",
            Prefetch(
                "documents",
                queryset=ClientDocument.objects.order_by("-document_date", "-created_at"),
            ),
        ),
        pk=pk,
    )
    context = ClientDetailContextBuilder(client, request).build()
    context["can_delete"] = client.is_empty()
    return render(request, "my_practice/client_detail.html", context)


def client_onboarding_step(request, pk):
    """Mark or reset a single onboarding step for a client (POST only)."""

    from django.http import HttpResponseNotAllowed

    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])

    client = get_scoped_client(request, pk)

    step = request.POST.get("step", "")
    reset = request.POST.get("reset") == "1"

    if step in Client.ONBOARDING_STEP_FIELDS:
        client.mark_onboarding_step(step, None if reset else timezone.localdate())

    return redirect(reverse("client_detail", kwargs={"pk": pk}) + "#ptab-profil")


@require_POST
def client_document_upload(request: AuthenticatedRequest, pk: int) -> JsonResponse:
    """Upload a document for a client. Returns JSON with document metadata.

    Side effect: if the document type maps to an onboarding step (intake,
    contract, anamnese) and that step is not yet marked complete, the
    corresponding Client date field is set to the document date.  The JSON
    response includes ``onboarding_step_completed`` (step name or null) so
    the caller can reload the page to reflect the updated sidebar.
    """
    from datetime import date as date_type
    from pathlib import Path

    client = get_scoped_client(request, pk)
    raw_file = request.FILES.get("file")
    if not raw_file:
        return json_error(_("No file selected."))
    try:
        doc_file = process_upload(raw_file)
    except ValueError as exc:
        return json_error(exc)

    doc_type = request.POST.get("document_type", ClientDocument.DocumentType.OTHER)
    valid_types = {dt.value for dt in ClientDocument.DocumentType}
    if doc_type not in valid_types:
        doc_type = ClientDocument.DocumentType.OTHER

    description = request.POST.get("description", "")[:200]
    doc_date_str = request.POST.get("document_date", "")
    try:
        doc_date = date_type.fromisoformat(doc_date_str) if doc_date_str else timezone.localdate()
    except ValueError:
        doc_date = timezone.localdate()

    doc = ClientDocument.objects.create(
        client=client,
        document_type=doc_type,
        file=doc_file,
        description=description,
        document_date=doc_date,
    )

    dt = ClientDocument.DocumentType
    onboarding_step = {
        dt.INTAKE.value: "intake",
        dt.CONTRACT.value: "contract",
        dt.ANAMNESE.value: "questionnaire",
    }.get(doc_type)
    onboarding_step_completed = None
    if onboarding_step and client.mark_onboarding_step(
        onboarding_step, doc_date, only_if_unset=True
    ):
        onboarding_step_completed = onboarding_step

    return JsonResponse(
        {
            "id": doc.pk,
            "document_type": doc.document_type,
            "document_type_display": doc.get_document_type_display(),
            "description": doc.description,
            "document_date": str(doc.document_date),
            "filename": Path(doc.file.name or "").name,
            "url": doc.file.url,
            "onboarding_step_completed": onboarding_step_completed,
        },
        status=201,
    )


@require_POST
def client_document_delete(request: AuthenticatedRequest, pk: int) -> JsonResponse:
    """Delete a client document. Returns JSON."""
    doc = get_practice_object_or_404(
        ClientDocument, request, pk=pk, practice_getter=lambda d: d.client.practice
    )
    doc.file.delete(save=False)
    doc.delete()
    return JsonResponse({"success": True})


@require_POST
def client_delete(request: AuthenticatedRequest, pk: int) -> HttpResponse:
    """Delete a client that has no sessions and no invoices."""
    client = get_scoped_client(request, pk)
    if not client.is_empty():
        messages.error(
            request,
            _("Client %(code)s has sessions or invoices and cannot be deleted.")
            % {"code": client.client_code},
        )
        return redirect("client_detail", pk=client.pk)

    client_code = client.client_code
    doc_file_paths = _collect_document_file_paths(client)
    # The Client pre_delete signal anonymises the inquiry it came from; documents,
    # notes and aliases cascade.
    with transaction.atomic():
        _delete_calendar_events_naming(client)
        client.delete()
    _delete_files_from_disk(doc_file_paths)

    messages.success(request, _("Client %(code)s has been deleted.") % {"code": client_code})
    return redirect("client_list")


def _gdpr_cutoff() -> date:
    return timezone.localdate() - relativedelta(years=GDPR_RETENTION_YEARS)


def _has_retained_invoices(client: Client) -> bool:
    """True if any issued invoice of this client is still within § 147 AO retention.

    Checked before anything else happens — the notification email included —
    because those invoices refuse deletion (signals.py) and would abort the
    erasure halfway.
    """
    return any(invoice.is_protected for invoice in client.invoices.all())


def client_gdpr_delete_confirm(request: AuthenticatedRequest, pk: int) -> HttpResponse:
    """Confirmation page before GDPR deletion of a client record."""

    client = get_scoped_client(request, pk)
    last_session = client.sessions.aggregate(last=Max("session_date"))["last"]

    if client.active or not last_session or last_session > _gdpr_cutoff():
        messages.error(
            request,
            _(
                "Client %(code)s does not meet the requirements for GDPR deletion "
                "(inactive + last session more than %(years)s years ago)."
            )
            % {"code": client.client_code, "years": GDPR_RETENTION_YEARS},
        )
        return redirect("client_list")
    if _has_retained_invoices(client):
        messages.error(
            request,
            _(
                "Client %(code)s still has invoices within their %(years)s-year retention "
                "period (§ 147 AO) and cannot be deleted yet."
            )
            % {"code": client.client_code, "years": INVOICE_RETENTION_YEARS},
        )
        return redirect("client_list")

    return render(
        request,
        "my_practice/client_gdpr_delete_confirm.html",
        {
            "client": client,
            "last_session": last_session,
            "invoice_count": client.invoices.count(),
            "document_count": client.documents.count(),
            "has_email": bool(client.email),
        },
    )


def _send_gdpr_deletion_email(request: AuthenticatedRequest, client: Client, practice) -> None:
    """Best-effort notification email to the client once their data has been erased."""
    if not (client.email and practice):
        return
    try:
        subject, body = get_gdpr_deletion_email_content(client, practice)
        build_email(practice, client.email, subject, body).send()
        logger.info("GDPR deletion email sent for %s", client.client_code)
    except Exception:
        logger.exception("Failed to send GDPR deletion email for %s", client.client_code)
        messages.warning(
            request,
            _(
                "Note: The notification email to %(email)s could not be sent. "
                "Please inform the client manually."
            )
            % {"email": client.email},
        )


def _collect_document_file_paths(client: Client) -> list[str]:
    """Absolute paths of a client's document files, before their DB records are deleted."""
    paths = []
    for doc in client.documents.all():
        if doc.file and doc.file.name:
            with contextlib.suppress(ValueError):
                paths.append(doc.file.path)
    return paths


def _delete_files_from_disk(paths: list[str]) -> None:
    for path in paths:
        try:
            os.unlink(path)
        except OSError:
            logger.warning("Could not delete media file after GDPR erasure: %s", path)


def _unmatched_events_naming(client: Client) -> list[int]:
    """Ids of the practice's unmatched calendar events that name the client.

    Events the sync never matched (it only matches by code, and an inactive
    client's later events may still name them) have no link to follow, so their
    titles are searched for the client's code, full name and payment aliases.
    """
    names = [client.full_name, *client.payment_aliases.values_list("alias_name", flat=True)]
    names = [name.casefold() for name in names if name.strip()]
    events = PendingCalendarEvent.objects.filter(
        practice=client.practice, matched_client__isnull=True
    ).only("id", "summary")
    return [
        event.id
        for event in events
        if CalendarEventParser.match_client(event.summary, [client])
        or any(name in event.summary.casefold() for name in names)
    ]


def _delete_calendar_events_naming(client: Client) -> None:
    """Delete the calendar queue rows that belong to or name the client.

    Their link to the client is SET_NULL, so they would otherwise outlive it with
    its name in the event title. Both ways of deleting a client call this.
    """
    PendingCalendarEvent.objects.filter(
        Q(matched_client=client)
        | Q(session__client=client)
        | Q(pk__in=_unmatched_events_naming(client))
    ).delete()


@require_POST
def client_gdpr_delete(request: AuthenticatedRequest, pk: int) -> HttpResponse:
    """GDPR Art. 17 deletion: erase client data, then send the notification email."""

    client = get_scoped_client(request, pk)
    last_session = client.sessions.aggregate(last=Max("session_date"))["last"]

    if (
        client.active
        or not last_session
        or last_session > _gdpr_cutoff()
        or _has_retained_invoices(client)
    ):
        messages.error(request, _("Requirements for GDPR deletion not met."))
        return redirect("client_list")

    practice = request.current_practice
    client_code = client.client_code

    doc_file_paths = _collect_document_file_paths(client)

    # Delete in FK dependency order: invoices and GebueH service records first,
    # because InvoiceItem.session and Leistungserfassung.session are PROTECT —
    # deleting the sessions while either still points at them raises
    # ProtectedError. Imported calendar events only SET_NULL their link, so they
    # would otherwise keep the client's details after the erasure the email
    # announces. The inquiry the client was converted from is anonymised by the
    # Client pre_delete signal. Bank transactions are kept on purpose: they are
    # the practice's bookkeeping records, and the confirm page and the email
    # both say so.
    with transaction.atomic():
        _delete_calendar_events_naming(client)
        Leistungserfassung.objects.filter(session__client=client).delete()
        client.invoices.all().delete()  # cascades InvoiceItem
        client.sessions.all().delete()  # cascades SessionLog
        client.delete()  # cascades ClientDocument records, ClinicalFact,
        # SupervisionItem, ClientNote, ClientAlias

    # Only after the erasure has committed: the email says it has happened.
    _send_gdpr_deletion_email(request, client, practice)

    # Delete document files from disk after DB records are gone
    _delete_files_from_disk(doc_file_paths)

    messages.success(
        request,
        _("Client %(code)s has been deleted pursuant to GDPR Art. 17.") % {"code": client_code},
    )
    return redirect("client_list")


def _extract_alpha_parts(full_name: str) -> list[str]:
    """Split a name into uppercase alpha-only tokens, dropping empty ones."""
    tokens = [p for p in full_name.upper().split() if any(c.isalpha() for c in p)]
    tokens = ["".join(c for c in p if c.isalpha()) for p in tokens]
    return [p for p in tokens if p]


def _dedupe_preserve_order(items: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        if item not in seen:
            seen.add(item)
            result.append(item)
    return result


def _generate_code_candidates(full_name: str) -> list[str]:
    """
    Generate candidate client codes from a full name, in priority order.

    Returns uppercase 2- and 3-letter strings derived from initials,
    first-N-of-first-name, first-N-of-last-name, and combinations.
    Only alpha characters are considered; digits and punctuation are stripped.
    """
    parts = _extract_alpha_parts(full_name)
    if not parts:
        return []

    first = parts[0]
    last = parts[-1] if len(parts) > 1 else ""

    # (condition, candidate) pairs, in priority order: 2-letter initials/prefixes
    # first, then 3-letter combinations.
    candidate_specs = [
        (bool(last), first[:1] + last[:1]),
        (len(first) >= 2, first[:2]),
        (len(last) >= 2, last[:2]),
        (bool(last) and len(first) >= 2, first[:2] + last[:1]),
        (bool(last) and len(last) >= 2, first[:1] + last[:2]),
        (len(parts) >= 3, "".join(p[0] for p in parts[:3])),
        (len(first) >= 3, first[:3]),
        (len(last) >= 3, last[:3]),
    ]
    candidates = [code for condition, code in candidate_specs if condition]

    return _dedupe_preserve_order(candidates)


def suggest_client_code(request: AuthenticatedRequest) -> JsonResponse:
    """
    Return available client code suggestions for a given name.

    GET /clients/suggest-code/?name=Anna+Schmidt
    → {"suggestions": ["AS", "AN", "SC", "ANS", "ASC"]}

    Checks all existing client codes across all practices so the suggestions
    are globally unique (since calendar entries are not practice-scoped).
    """
    name = request.GET.get("name", "").strip()
    if not name:
        return JsonResponse({"suggestions": []})

    candidates = _generate_code_candidates(name)
    taken = set(Client.objects.values_list("client_code", flat=True))
    available = [c for c in candidates if c not in taken]
    return JsonResponse({"suggestions": available[:6]})
