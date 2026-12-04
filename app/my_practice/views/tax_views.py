"""
Tax year summary view - provides comprehensive financial overview for tax purposes.
"""

from datetime import date
from decimal import Decimal
from typing import cast
from urllib.parse import urlencode

from django.core.exceptions import ValidationError
from django.db.models import Sum
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from ..forms import TaxYearNoteForm
from ..models import CompanyExpense, CompanyWithdrawal, TaxYearNote
from ..typed_request import AuthenticatedRequest
from ..utils import DateRangeHelper, RevenueCalculator, TaxYearContextBuilder
from ..utils.bank_review_helpers import count_unreviewed_auto_expenses
from ..utils.tax_context_builder import available_data_years
from ..utils.view_helpers import get_year_from_request, json_error
from ..utils.workday_audit import WorkdayAuditCalculator


def _unreviewed_auto_expenses(practice, year: int) -> int:
    """Count of unreviewed auto-booked expenses in *year* for the tax-page notice."""
    return count_unreviewed_auto_expenses(
        practice=practice, date_from=date(year, 1, 1), date_to=date(year, 12, 31)
    )


def tax_year_summary(request: AuthenticatedRequest) -> HttpResponse:
    """Generate comprehensive tax year summary with revenue, expenses, and deductions."""
    year = (
        get_year_from_request(request, "year", timezone.localdate().year)
        or timezone.localdate().year
    )
    context = TaxYearContextBuilder(year, request.current_practice, request.user).build(
        expense_sort=request.GET.get("sort", "date")
    )
    context["unreviewed_auto_expenses"] = _unreviewed_auto_expenses(request.current_practice, year)
    return render(request, "my_practice/tax_year_summary.html", context)


@require_POST
def save_tax_year_note(request: AuthenticatedRequest) -> JsonResponse:
    """
    Save (upsert) a TaxYearNote for the current practice and a given year.

    Accepts a POST body with:
      - year   (int)
      - note   (str, may be blank to clear)

    Returns JSON {saved: true, updated_at: "..."}.
    """
    practice = request.current_practice
    if not practice:
        return json_error(_("No practice selected"))

    try:
        year = int(request.POST.get("year", 0))
    except TypeError, ValueError:
        return json_error(_("Invalid year"))

    if not (1900 <= year <= 2100):
        return json_error(_("Invalid year"))

    note_form = TaxYearNoteForm()

    defaults: dict = {}
    if "note" in request.POST:
        defaults["allocation_note"] = request.POST.get("note", "").strip()

    raw_amount = request.POST.get("settlement_amount", "").strip()
    if raw_amount != "":
        try:
            defaults["settlement_amount"] = note_form.fields["settlement_amount"].clean(
                raw_amount.replace(",", ".")
            )
        except ValidationError:
            return json_error(_("Invalid amount"))
    elif "settlement_amount" in request.POST:
        defaults["settlement_amount"] = None

    raw_date = request.POST.get("settlement_date", "").strip()
    if raw_date != "":
        try:
            defaults["settlement_date"] = note_form.fields["settlement_date"].clean(raw_date)
        except ValidationError:
            return json_error(_("Invalid date"))
    elif "settlement_date" in request.POST:
        defaults["settlement_date"] = None

    obj, _created = TaxYearNote.objects.update_or_create(
        practice=practice,
        year=year,
        defaults=defaults,
    )
    return JsonResponse({"saved": True, "updated_at": obj.updated_at.strftime("%d.%m.%Y %H:%M")})


def tax_workday_audit(request: AuthenticatedRequest) -> HttpResponse:
    """
    Printable day-by-day workday audit list for a tax year.

    Classifies every Mon–Fri as: practice day, home-office day, public holiday,
    or time-off. Includes session count per day for verification.
    """
    year = (
        get_year_from_request(request, "year", timezone.localdate().year)
        or timezone.localdate().year
    )
    practice = request.current_practice

    audit = WorkdayAuditCalculator(practice, year).calculate() if practice else None

    available_years = available_data_years(practice) if practice else []

    return render(
        request,
        "my_practice/tax_workday_audit.html",
        {"year": year, "audit": audit, "practice": practice, "available_years": available_years},
    )


def _build_quarter_data(year: int, practice, today, current_quarter: int, q: int) -> dict:
    """Revenue/expenses/tax-prepayment data for one quarter of *year*."""
    start, end = DateRangeHelper.get_quarter_range(year, q)

    # Same paid-date rule (with invoice_date fallback) as the year summary,
    # so quarters sum to the year total
    revenue = RevenueCalculator.get_paid_revenue_for_range(start, end, practice=practice)

    expenses = CompanyExpense.objects.filter(
        practice=practice,
        date__range=(start, end),
        is_tax_deductible=True,
    ).aggregate(total=Sum("amount"))["total"] or Decimal("0")

    tax_withdrawals = CompanyWithdrawal.objects.filter(
        practice=practice,
        category="tax",
        date__range=(start, end),
    ).order_by("date")
    tax_paid = sum(w.amount for w in tax_withdrawals)

    # A quarter is "complete" once its last day has passed
    is_complete = today > end
    is_current = q == current_quarter and year == today.year
    # Flag quarters where money was earned but no prepayment recorded
    needs_attention = (is_complete or is_current) and revenue > 0 and not tax_withdrawals.exists()

    return {
        "number": q,
        "label": f"Q{q}",
        "start": start,
        "end": end,
        "revenue": revenue,
        "expenses": expenses,
        "net_profit": revenue - expenses,
        "tax_withdrawals": tax_withdrawals,
        "tax_paid": tax_paid,
        "is_complete": is_complete,
        "is_current": is_current,
        "needs_attention": needs_attention,
    }


def _tax_note_context(practice, year: int, total_tax_paid: Decimal) -> dict:
    """Settlement amount/date from TaxYearNote, plus the resulting net tax position."""
    tax_note = (
        TaxYearNote.objects.filter(practice=practice, year=year).first() if practice else None
    )
    settlement_amount = tax_note.settlement_amount if tax_note else None
    settlement_date = tax_note.settlement_date if tax_note else None
    net_tax_position = total_tax_paid + settlement_amount if settlement_amount is not None else None
    return {
        "settlement_amount": settlement_amount,
        "settlement_date": settlement_date,
        "net_tax_position": net_tax_position,
    }


def _add_tax_payment_url(year: int) -> str:
    """Quick-add URL for a tax prepayment, returning to this year's overview.

    The withdrawal form honours ?next= (NextRedirectMixin), so saving or
    cancelling comes back here rather than dropping the user on the withdrawal
    list. The year rides along so it is the same view, not just the same page.
    """
    back = f"{reverse('tax_quarter_overview')}?{urlencode({'year': year})}"
    return f"{reverse('withdrawal_create')}?{urlencode({'category': 'tax', 'next': back})}"


def tax_quarter_overview(request: AuthenticatedRequest) -> HttpResponse:
    """
    Quarterly tax overview for Steuervorauszahlung tracking (P-013 Phase 2).

    Shows per-quarter revenue, deductible expenses, and net profit for the
    selected year, plus a history of tax prepayment withdrawals (category='tax').
    Provides a quick-add link to record a new prepayment.
    """
    year = (
        get_year_from_request(request, "year", timezone.localdate().year)
        or timezone.localdate().year
    )
    practice = request.current_practice
    today = timezone.localdate()
    current_quarter = DateRangeHelper.get_quarter_for_date(today)[0]

    quarters = [_build_quarter_data(year, practice, today, current_quarter, q) for q in range(1, 5)]

    total_revenue: Decimal = sum((cast(Decimal, q["revenue"]) for q in quarters), Decimal("0"))
    total_expenses: Decimal = sum((cast(Decimal, q["expenses"]) for q in quarters), Decimal("0"))
    total_tax_paid: Decimal = sum((cast(Decimal, q["tax_paid"]) for q in quarters), Decimal("0"))

    available_years = available_data_years(practice, include_expenses=False) or [today.year]

    return render(
        request,
        "my_practice/tax_quarter_overview.html",
        {
            "quarters": quarters,
            "year": year,
            "unreviewed_auto_expenses": _unreviewed_auto_expenses(practice, year),
            "available_years": available_years,
            "total_revenue": total_revenue,
            "total_expenses": total_expenses,
            "total_tax_paid": total_tax_paid,
            "total_net_profit": total_revenue - total_expenses,
            "current_quarter": current_quarter,
            "add_payment_url": _add_tax_payment_url(year),
            "save_note_url": reverse("save_tax_year_note"),
            **_tax_note_context(practice, year, total_tax_paid),
        },
    )
