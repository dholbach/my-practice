"""Withdrawal views for the payments application.
Handles company withdrawal tracking and reporting.
"""

from django.db.models import QuerySet, Sum
from django.http import HttpResponse
from django.shortcuts import render
from django.urls import reverse_lazy
from django.utils.translation import gettext_lazy

from ..forms import CompanyWithdrawalForm
from ..models import CompanyWithdrawal
from ..typed_request import AuthenticatedRequest
from ..utils.financial_list_context_builder import FinancialListContextBuilder
from ..utils.view_helpers import get_year_from_request
from .crud_mixins import (
    NextRedirectMixin,
    PracticeScopedCreateView,
    PracticeScopedDeleteView,
    PracticeScopedUpdateView,
)


def withdrawal_list(request: AuthenticatedRequest) -> HttpResponse:
    """List all company withdrawals with yearly/monthly summaries"""

    # Get year filter from request
    year_filter = get_year_from_request(request, "year", None)

    all_qs = CompanyWithdrawal.objects.for_current_practice(request)

    # Build stat cards (grand_total, yearly_totals) from outgoing-only so that    # Kapitaleinlagen (stored as positive amounts) don't inflate the totals.
    outgoing_qs = all_qs.filter(category__in=CompanyWithdrawal.OUTGOING_CATEGORIES)
    builder = FinancialListContextBuilder(outgoing_qs, year_filter=year_filter)
    context, outgoing = builder.build_context()

    # Incoming / adjustments come from the full queryset with the same year filter
    incoming_qs: QuerySet = all_qs.filter(category__in=CompanyWithdrawal.INCOMING_CATEGORIES)
    incoming_qs = FinancialListContextBuilder.apply_year_filter(incoming_qs, year_filter)
    incoming = incoming_qs.order_by("-date")

    outgoing_total = outgoing.aggregate(t=Sum("amount"))["t"] or 0
    # Contributions (Kapitaleinlagen) are stored as positive amounts but represent
    # money flowing INTO the business, so they offset corrections in the net total.
    corrections_total = incoming.filter(category="correction").aggregate(t=Sum("amount"))["t"] or 0
    contributions_total = (
        incoming.filter(category="contribution").aggregate(t=Sum("amount"))["t"] or 0
    )
    incoming_total = corrections_total - contributions_total

    context.update(
        {
            "outgoing": outgoing,
            "incoming": incoming,
            "outgoing_total": outgoing_total,
            "incoming_total": incoming_total,
            "current_year": year_filter or "all",
        }
    )

    return render(request, "my_practice/withdrawal_list.html", context)


class WithdrawalCreateView(NextRedirectMixin, PracticeScopedCreateView):
    """Create a new withdrawal"""

    model = CompanyWithdrawal
    form_class = CompanyWithdrawalForm
    template_name = "my_practice/withdrawal_form.html"
    success_url = reverse_lazy("withdrawal_list")
    success_message = gettext_lazy("Withdrawal from {obj.date:%d.%m.%Y} created successfully.")

    def get_initial(self):
        """Pre-fill category from ?category= query param (e.g. ?category=tax)."""
        initial = super().get_initial()
        category = self.request.GET.get("category")
        valid_categories = {c[0] for c in CompanyWithdrawal.CATEGORY_CHOICES}
        if category and category in valid_categories:
            initial["category"] = category
        return initial


class WithdrawalUpdateView(NextRedirectMixin, PracticeScopedUpdateView):
    """Update an existing withdrawal"""

    model = CompanyWithdrawal
    form_class = CompanyWithdrawalForm
    template_name = "my_practice/withdrawal_form.html"
    success_url = reverse_lazy("withdrawal_list")
    success_message = gettext_lazy("Withdrawal from {obj.date:%d.%m.%Y} updated successfully.")
    context_object_name = "withdrawal"


class WithdrawalDeleteView(NextRedirectMixin, PracticeScopedDeleteView):
    """Delete a withdrawal"""

    model = CompanyWithdrawal
    template_name = "my_practice/withdrawal_confirm_delete.html"
    success_url = reverse_lazy("withdrawal_list")
    context_object_name = "withdrawal"
    success_message = gettext_lazy(
        "Withdrawal from {obj.date:%d.%m.%Y} of {obj.amount}€ deleted successfully."
    )
