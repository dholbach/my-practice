"""
Invoice-related views (CRUD operations).
"""

import logging
from decimal import Decimal
from typing import Any

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import QuerySet
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.utils.html import format_html
from django.utils.translation import gettext_lazy as _
from django.utils.translation import ngettext
from django.views.decorators.http import require_POST
from django.views.generic import DetailView

from ..invoice_forms import InvoiceForm
from ..models import Client, Invoice, InvoiceEvent, IssuedInvoicePdf, Session, scope_to_practice
from ..typed_request import AuthenticatedRequest
from ..utils import RevenueCalculator, get_next_invoice_number
from ..utils.billing_helpers import (
    bill_sessions_on_invoice,
    build_service_type_maps,
    is_session_already_billed,
    lock_sessions,
    session_fee,
)
from ..utils.calendar_preflight import CalendarPreflightChecker
from ..utils.case_sheet import working_diagnosis
from ..utils.formatting import format_currency_de
from ..utils.gebueh_helpers import build_gebueh_blocks, gebueh_total_for_blocks
from ..utils.invoice_filter_helper import InvoiceFilterHelper
from ..utils.payment_allocation import apply_credit, client_credit
from ..utils.view_helpers import get_year_from_request, safe_next
from .crud_mixins import (
    InvoiceFormsetMixin,
    NextRedirectMixin,
    PracticeScopedCreateView,
    PracticeScopedListView,
    PracticeScopedUpdateView,
)

logger = logging.getLogger(__name__)


def _issue_after_items(invoice: Invoice, target_status: str, invoice_date) -> None:
    """Move a just-saved draft to the status the form asked for.

    The form's status is applied only after the line items are saved: an
    issued invoice is locked (signals.py), so saving it as "sent" first would
    refuse its own items. The form's invoice date is restored too, since the
    draft-only date recalculation may have moved it while the items were saved.
    """
    if target_status == Invoice.Status.DRAFT:
        return
    invoice.refresh_from_db()
    invoice.invoice_date = invoice_date
    invoice.transition_to(target_status)


class InvoiceListView(PracticeScopedListView):
    """List all invoices"""

    model = Invoice
    template_name = "my_practice/invoice_list.html"
    context_object_name = "invoices"
    paginate_by = 20
    ordering = ["-invoice_date", "-invoice_number"]  # Newest invoice date first

    def get_queryset(self) -> QuerySet[Invoice]:
        """Get filtered invoice queryset using InvoiceFilterHelper."""
        # Get practice-scoped queryset from parent
        queryset = super().get_queryset().select_related("client")

        # Use InvoiceFilterHelper to apply all filters
        filter_helper = InvoiceFilterHelper(queryset)

        return filter_helper.apply_filters(
            search_query=self.request.GET.get("search", "").strip(),
            status_filter=self.request.GET.get("status"),
            multi_status=self.request.GET.get("statuses"),
            year_filter=get_year_from_request(self.request, "year", None),
            start_date=self.request.GET.get("start_date"),
            end_date=self.request.GET.get("end_date"),
            min_amount=self.request.GET.get("min_amount"),
            max_amount=self.request.GET.get("max_amount"),
        )

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        context = super().get_context_data(**kwargs)

        # Base queryset respecting year filter
        year_filter = get_year_from_request(self.request, "year", None)

        # Get status breakdown with year-aware filtering AND practice filter
        # (paid invoices filtered by paid_date, others by invoice_date)
        status_stats = RevenueCalculator.get_status_breakdown(
            year=year_filter, practice=self.request.current_practice
        )

        # Calculate total across all statuses
        total_count = sum(status_stats[status]["count"] for status in status_stats)
        total_amount = sum(status_stats[status]["total"] for status in status_stats)

        context["stats"] = {
            "total": total_count,
            "total_amount": total_amount,
            "draft": status_stats["draft"]["count"],
            "draft_amount": status_stats["draft"]["total"],
            "sent": status_stats["sent"]["count"],
            "sent_amount": status_stats["sent"]["total"],
            "paid": status_stats["paid"]["count"],
            "paid_amount": status_stats["paid"]["total"],
            "written_off": status_stats["written_off"]["count"],
            "written_off_amount": status_stats["written_off"]["total"],
        }
        context["current_status"] = self.request.GET.get("status", "all")
        context["current_year"] = year_filter or "all"

        # Advanced filter parameters for UI
        context["search_query"] = self.request.GET.get("search", "")
        context["start_date"] = self.request.GET.get("start_date", "")
        context["end_date"] = self.request.GET.get("end_date", "")
        context["min_amount"] = self.request.GET.get("min_amount", "")
        context["max_amount"] = self.request.GET.get("max_amount", "")

        # Get available years for filter dropdown (practice-scoped)
        years = Invoice.objects.for_current_practice(self.request).dates(
            "invoice_date", "year", order="DESC"
        )
        context["available_years"] = [date.year for date in years]

        context["unbilled"] = self._unbilled_summary()
        return context

    def _unbilled_summary(self) -> dict:
        """Count clients and estimate revenue for sessions not yet on any invoice.

        Priced like the billing overviews (`session_fee`), so the banner and the
        overviews agree on what the same session is worth.
        """
        practice = self.request.current_practice
        unbilled = (
            scope_to_practice(Session.objects.all(), practice, "client__practice")
            .unbilled()
            .select_related("client")
        )
        maps = build_service_type_maps(practice)
        amount = Decimal("0")
        client_ids = set()
        for session in unbilled:
            client_ids.add(session.client_id)
            amount += session_fee(session.client, session, maps)
        return {"client_count": len(client_ids), "amount": amount}


class InvoiceCreateView(InvoiceFormsetMixin, PracticeScopedCreateView):
    """Create new invoice"""

    model = Invoice
    form_class = InvoiceForm
    template_name = "my_practice/invoice_form.html"
    success_url = reverse_lazy("invoice_list")
    # Note: Success message handled in form_valid() due to complex transaction logic

    def get_initial(self):
        """Pre-fill client and suggest next invoice number based on URL param"""
        initial = super().get_initial()

        # Set current practice as default
        initial["practice"] = self.request.current_practice

        client_id = self.request.GET.get("client")
        if client_id:
            try:
                # Only allow clients from current practice (or accessible practices)
                client = Client.objects.for_current_practice(self.request).get(pk=client_id)
                initial["client"] = client
                suggested_number = get_next_invoice_number(client)
                initial["invoice_number"] = suggested_number
            except Client.DoesNotExist:
                # Client doesn't exist or doesn't belong to current practice
                pass
        return initial

    def get_form_kwargs(self):
        """Pass request to form for practice-scoped client filtering"""
        kwargs = super().get_form_kwargs()
        kwargs["request"] = self.request
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        return self.get_formset_context(context)

    def form_valid(self, form):
        context = self.get_context_data()
        items = context["items"]

        # Validate the item formset *before* touching the DB, so an invalid
        # formset never leaves a stray draft invoice behind. form_invalid()
        # (InvoiceFormsetMixin) reports its errors.
        if not items.is_valid():
            return self.form_invalid(form)

        try:
            with transaction.atomic():
                # Practice assignment handled by PracticeScopedCreateView base class
                # but we need to ensure it's set before generating invoice number
                if not form.instance.practice_id:
                    form.instance.practice = self.request.current_practice

                # Generate invoice number only if not provided
                if not form.instance.invoice_number:
                    form.instance.invoice_number = get_next_invoice_number(form.instance.client)

                target_status = form.instance.status
                form.instance.status = Invoice.Status.DRAFT
                self.object = form.save()
                items.instance = self.object
                notes = self.attach_sessions_to_formset(items)
                items.save()  # signals handle total + date recalculation
                _issue_after_items(self.object, target_status, form.cleaned_data["invoice_date"])
                self.object.refresh_from_db()
        except ValidationError as e:
            # A model's own validation text is written for the user.
            messages.error(
                self.request,
                _("Error creating invoice: %(error)s") % {"error": "; ".join(e.messages)},
            )
            return self.form_invalid(form)
        except Exception:
            logger.exception("Error creating invoice")
            messages.error(
                self.request,
                _("Error creating invoice. Details are in the server log."),
            )
            return self.form_invalid(form)

        messages.success(
            self.request,
            _("Invoice %(num)s created successfully!") % {"num": self.object.invoice_number},
        )
        for note in notes:
            messages.warning(self.request, note)
        return redirect(self.success_url)


class InvoiceDetailView(DetailView):
    """View invoice details"""

    request: AuthenticatedRequest
    model = Invoice
    template_name = "my_practice/invoice_detail.html"
    context_object_name = "invoice"

    def get_queryset(self):
        """Ensure invoice belongs to current practice"""
        return (
            Invoice.objects.for_current_practice(self.request)
            .select_related("client")
            .prefetch_related(
                "items__service_type",
                "items__session__gebueh_leistungen__ziffer",
            )
        )

    def get_object(self, queryset=None):
        invoice = super().get_object(queryset)
        invoice.sync_invoice_date()
        return invoice

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        """Add calendar pre-flight check for draft/sent invoices (P-013)."""
        context = super().get_context_data(**kwargs)
        invoice = self.object
        if invoice.is_locked:
            history = list(invoice.events.all())
            context["history"] = history
            if not any(event.action == InvoiceEvent.Action.ISSUED for event in history):
                context["history_since"] = InvoiceEvent.recorded_since()
        context["rebuilt_pdf"] = IssuedInvoicePdf.objects.filter(
            invoice=invoice, rebuilt=True
        ).first()
        if invoice.status == Invoice.Status.SENT:
            # Instalments (P-008): what has arrived so far on a still-open invoice, and
            # the client's money on account that could pay it.
            context["amount_received"] = invoice.amount_received
            context["client_credit"] = client_credit(invoice.client)
        if invoice.status in (Invoice.Status.DRAFT, Invoice.Status.SENT):
            checker = CalendarPreflightChecker(invoice)
            if checker.has_calendar_events():
                context["calendar_preflight"] = checker.check()
        if invoice.client.needs_gebueh_invoice:
            context["gebueh_blocks"] = build_gebueh_blocks(invoice)
            context["gebueh_total"] = gebueh_total_for_blocks(context["gebueh_blocks"])
            context["working_diagnosis"] = working_diagnosis(invoice.client)
        return context


class InvoiceEditView(NextRedirectMixin, InvoiceFormsetMixin, PracticeScopedUpdateView):
    """Edit invoice with inline items using formset"""

    model = Invoice
    form_class = InvoiceForm
    template_name = "my_practice/invoice_edit.html"
    context_object_name = "invoice"
    formset_context_key = "formset"
    success_message = _("Invoice {obj.invoice_number} updated successfully!")

    def get_queryset(self):
        """Optimize query with select_related/prefetch_related"""
        queryset = super().get_queryset()  # Already practice-scoped
        return queryset.select_related("client").prefetch_related("items")

    def dispatch(self, request, *args, **kwargs):
        invoice = self.get_object()
        if invoice.is_locked:
            messages.error(
                request,
                _(
                    "Invoice %(number)s has been issued and can no longer be changed. "
                    "Cancel it and create a corrected copy instead."
                )
                % {"number": invoice.invoice_number},
            )
            return redirect("invoice_detail", pk=invoice.pk)
        return super().dispatch(request, *args, **kwargs)

    def get_success_url(self) -> str:
        return safe_next(
            self.request,
            fallback=reverse("invoice_detail", kwargs={"pk": self.object.pk}),
        )

    def get_form_kwargs(self):
        """Pass request to form for practice-scoped client filtering"""
        kwargs = super().get_form_kwargs()
        kwargs["request"] = self.request
        return kwargs

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        context: dict[str, Any] = super().get_context_data(**kwargs)
        return self.get_formset_context(context)

    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        if not form.is_bound and self.object and self.object.status == Invoice.Status.DRAFT:
            self.object.sync_invoice_date()
            form.initial["invoice_date"] = self.object.invoice_date
        return form

    def form_valid(self, form):
        context = self.get_context_data()
        formset = context["formset"]

        if not formset.is_valid():
            # form_invalid() (InvoiceFormsetMixin) reports the formset errors.
            return self.form_invalid(form)

        try:
            with transaction.atomic():
                target_status = form.instance.status
                form.instance.status = Invoice.Status.DRAFT
                invoice = form.save()
                formset.instance = invoice
                notes = self.attach_sessions_to_formset(formset)

                # Save formset (this will trigger signals for each item)
                formset.save()

                # Signals handle total/date recalculation when items change.
                # Where no items changed, ensure the draft's date is still
                # refreshed to max(today, latest_session_date).
                invoice.recalculate_and_save()
                _issue_after_items(invoice, target_status, form.cleaned_data["invoice_date"])

                # Refresh invoice from DB to get updated values
                invoice.refresh_from_db()
        except ValidationError as e:
            # A model's own validation text is written for the user.
            messages.error(
                self.request,
                _("Error updating invoice: %(error)s") % {"error": "; ".join(e.messages)},
            )
            return self.form_invalid(form)
        except Exception:
            logger.exception("Error updating invoice")
            messages.error(
                self.request,
                _("Error updating invoice. Details are in the server log."),
            )
            return self.form_invalid(form)

        self.object = invoice
        for note in notes:
            messages.warning(self.request, note)
        # Success message handled by PracticeScopedUpdateView
        return redirect(self.get_success_url())


def invoice_delete(request, pk):
    """Delete an invoice (with confirmation page)"""
    invoice = get_object_or_404(Invoice.objects.for_current_practice(request), pk=pk)

    if invoice.is_protected:
        messages.error(
            request,
            _(
                "Invoice %(number)s has been issued and must be kept until the end of "
                "%(year)s. Cancel it instead of deleting it."
            )
            % {"number": invoice.invoice_number, "year": invoice.retention_end_year},
        )
        return redirect("invoice_detail", pk=invoice.pk)

    if request.method == "POST":
        # Store data for success message
        invoice_number = invoice.invoice_number
        client_code = invoice.client.client_code

        # Delete the invoice (cascade will delete items)
        invoice.delete()

        messages.success(
            request,
            _("Invoice %(num)s for %(code)s was deleted successfully.")
            % {"num": invoice_number, "code": client_code},
        )
        return redirect(safe_next(request, fallback=reverse("invoice_list")))

    # GET request - show confirmation page
    return render(
        request,
        "my_practice/invoice_confirm_delete.html",
        {"invoice": invoice, "next": safe_next(request, fallback="")},
    )


@require_POST
def invoice_cancel_and_correct(request, pk):
    """Cancel a sent invoice and open an editable draft copy of it.

    The way to fix a mistake on an issued invoice: the original stays on record
    as cancelled (it was sent, so it is kept unchanged), and the copy gets a new
    number, carries the same line items, and is a normal draft to edit and send.
    Limited to SENT — a paid invoice has money against it, and a cancelled or
    written-off one is already closed.
    """
    with transaction.atomic():
        # Locked before the check: a double click would otherwise make two corrections,
        # each billing the same sessions.
        invoice = get_object_or_404(
            Invoice.objects.for_current_practice(request)
            .select_related("client")
            .select_for_update(of=("self",)),
            pk=pk,
        )
        if invoice.status != Invoice.Status.SENT:
            messages.error(request, _("Only a sent invoice can be cancelled and corrected."))
            return redirect("invoice_detail", pk=invoice.pk)

        # A payment allocated here would otherwise be stranded on the cancelled
        # invoice instead of returning to the client's money on account. Read under
        # the row lock, so a payment landing concurrently is not missed.
        if invoice.amount_received > 0:
            messages.error(
                request,
                _(
                    "This invoice has a payment against it. Unmatch the payment in "
                    "Bank first, then cancel and correct the invoice."
                ),
            )
            return redirect("invoice_detail", pk=invoice.pk)

        invoice.transition_to(Invoice.Status.CANCELLED)

        correction = Invoice.objects.create(
            practice=invoice.practice,
            client=invoice.client,
            invoice_number=get_next_invoice_number(invoice.client),
            tax_rate=invoice.tax_rate,
            notes=_("Corrects invoice %(number)s.") % {"number": invoice.invoice_number},
        )
        for item in invoice.items.all():
            item.pk = None
            item.invoice = correction
            item.save()

    messages.success(
        request,
        _(
            "Invoice %(old)s was cancelled. %(new)s is an editable copy — "
            "correct it and send it as usual."
        )
        % {"old": invoice.invoice_number, "new": correction.invoice_number},
    )
    return redirect("invoice_edit", pk=correction.pk)


@require_POST
def invoice_apply_credit(request, pk):
    """Pay a sent invoice from its client's money on account (P-008)."""
    invoice = get_object_or_404(
        Invoice.objects.for_current_practice(request).select_related("client"), pk=pk
    )
    if invoice.status != Invoice.Status.SENT:
        messages.error(request, _("Only a sent invoice can be paid from money on account."))
        return redirect("invoice_detail", pk=invoice.pk)

    try:
        applied = apply_credit(invoice)
    except ValidationError:
        logger.exception("Applying credit to invoice %s failed", invoice.pk)
        messages.error(
            request, _("The credit could not be applied. Details are in the server log.")
        )
        return redirect("invoice_detail", pk=invoice.pk)

    if applied <= 0:
        messages.warning(request, _("There is no money on account to apply to this invoice."))
    else:
        invoice.refresh_from_db()
        messages.success(
            request,
            _("%(amount)s of the money on account was applied to invoice %(number)s.")
            % {"amount": format_currency_de(applied), "number": invoice.invoice_number},
        )
        if invoice.status == Invoice.Status.SENT:
            messages.info(
                request,
                _("%(open)s is still open on this invoice.")
                % {"open": format_currency_de(invoice.amount_open)},
            )
    return redirect("invoice_detail", pk=invoice.pk)


def add_sessions_to_invoice(request, pk):
    """Add one or more unbilled sessions to an existing draft invoice as line items."""
    if request.method != "POST":
        return redirect("invoice_detail", pk=pk)

    practice = request.current_practice
    invoice = get_object_or_404(Invoice, pk=pk, practice=practice, status=Invoice.Status.DRAFT)

    session_ids = request.POST.getlist("session_ids")
    if not session_ids:
        messages.warning(request, _("No sessions specified."))
        return redirect("invoice_detail", pk=pk)

    sessions = Session.objects.chargeable().filter(pk__in=session_ids, client=invoice.client)

    added = bill_sessions_on_invoice(invoice, sessions, practice)

    if added:
        invoice.recalculate_and_save()
        messages.success(
            request,
            ngettext(
                "%(count)s session added to %(invoice)s.",
                "%(count)s sessions added to %(invoice)s.",
                added,
            )
            % {"count": added, "invoice": invoice.invoice_number},
        )
    else:
        messages.warning(request, _("No new sessions added (already billed?)."))

    return redirect(safe_next(request, fallback=reverse("invoice_detail", kwargs={"pk": pk})))


def create_invoice_with_sessions(request):
    """Create a new draft invoice for a client and immediately attach unbilled sessions."""
    if request.method != "POST":
        return redirect("invoice_list")

    practice = request.current_practice
    client_id = request.POST.get("client_id")
    client = get_object_or_404(Client, pk=client_id, practice=practice)

    session_ids = request.POST.getlist("session_ids")
    sessions = list(
        Session.objects.chargeable()
        .filter(pk__in=session_ids, client=client)
        .order_by("session_date")
    )
    if not sessions:
        messages.warning(request, _("No sessions specified."))
        return redirect(safe_next(request, fallback=reverse("invoice_list")))

    with transaction.atomic():
        # Before the invoice is created, so that no empty one is left behind.
        lock_sessions(sessions)
        sessions = [session for session in sessions if not is_session_already_billed(session)]
        if not sessions:
            messages.warning(request, _("No new sessions added (already billed?)."))
            return redirect(safe_next(request, fallback=reverse("invoice_list")))
        invoice = Invoice.objects.create(
            practice=practice,
            client=client,
            invoice_number=get_next_invoice_number(client),
            status=Invoice.Status.DRAFT,
            invoice_date=timezone.localdate(),
        )
        added = bill_sessions_on_invoice(invoice, sessions, practice)
        invoice.recalculate_and_save()

    msg_template = ngettext(
        'Invoice <a href="{}">{}</a> with {} session created.',
        'Invoice <a href="{}">{}</a> with {} sessions created.',
        added,
    )
    messages.success(
        request,
        format_html(
            msg_template,
            reverse("invoice_detail", kwargs={"pk": invoice.pk}),
            invoice.invoice_number,
            added,
        ),
    )
    return redirect(
        safe_next(request, fallback=reverse("invoice_detail", kwargs={"pk": invoice.pk}))
    )
