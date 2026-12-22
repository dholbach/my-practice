"""
Analytics views for the payments application.
"""

from datetime import date
from decimal import Decimal
from typing import Any

from django.http import HttpResponse
from django.shortcuts import render
from django.utils import timezone

from ..typed_request import AuthenticatedRequest
from ..utils import AnalyticsDashboardBuilder, RevenueCalculator
from ..utils.heatmap_utils import heatmap_page_context
from ..utils.practice_analysis import PracticeAnalyzer, calculate_quarter_trends
from ..utils.view_helpers import get_year_from_request

# Heatmap paging: five years on screen, a century in either direction
HEATMAP_MAX_MONTHS = 60
HEATMAP_MAX_OFFSET = 1200


def analytics_dashboard(request: AuthenticatedRequest) -> HttpResponse:
    """Unified analytics dashboard with revenue, clients, capacity, and expenses.

    P-004: Consolidated analytics + practice_analysis into tab-based view.
    Combines financial trends (revenue, expenses, profit) with practice metrics
    (client classification, capacity utilization, trends).
    """
    # Extract filter parameters
    period = request.GET.get("period", "all")
    custom_start = request.GET.get("start_date")
    custom_end = request.GET.get("end_date")
    active_tab = request.GET.get("tab", "revenue")  # Default to revenue tab

    # Build analytics context using builder class (practice-scoped)
    builder = AnalyticsDashboardBuilder(request, period, custom_start, custom_end)
    context = builder.build_context()
    context["active_tab"] = active_tab

    # Reuse the dates already parsed by the builder for practice analysis
    start_date = builder.start_date
    end_date = builder.end_date

    # Run practice analysis if we have date range (for Clients/Capacity tabs)
    if start_date and end_date:
        analyzer = PracticeAnalyzer(start_date, end_date, practice=request.current_practice)
        analysis = analyzer.analyze_with_insights()
        trends = calculate_quarter_trends(end_date, practice=request.current_practice)

        context.update(
            {
                "practice_analysis": analysis,
                "practice_trends": trends,
                "analysis_start_date": start_date.isoformat(),
                "analysis_end_date": end_date.isoformat(),
            }
        )

    # Heatmap data — only built when the clients tab is active
    if active_tab == "clients":
        today = timezone.localdate()
        try:
            months_to_show = int(request.GET.get("months", 12))
        except ValueError, TypeError:
            months_to_show = 12
        try:
            start_offset = int(float(request.GET.get("offset", "0").replace(",", "")))
        except ValueError, TypeError:
            start_offset = 0
        # Beyond these, the heatmap's month arithmetic leaves the calendar (a 500)
        months_to_show = min(max(months_to_show, 1), HEATMAP_MAX_MONTHS)
        start_offset = min(max(start_offset, -HEATMAP_MAX_OFFSET), HEATMAP_MAX_OFFSET)
        _sort = request.GET.get("sort")
        heatmap_sort = _sort if _sort in ("total", "recent") else "total"
        context.update(
            heatmap_page_context(
                today,
                months_to_show,
                start_offset,
                practice=request.current_practice,
                sort=heatmap_sort,
            )
        )

    return render(request, "my_practice/analytics.html", context)


def revenue_report(request: AuthenticatedRequest) -> HttpResponse:
    """Detailed revenue report by payment year"""
    # Get available years from paid invoices (filtered by current practice)
    available_years = RevenueCalculator.paid_years(practice=request.current_practice)

    # A plain visit shows the current year rather than an empty page. Before
    # the year has any payments (early January, or a brand-new practice) that
    # would be a report of nothing, so fall back to the most recent year that
    # does have data.
    current_year = timezone.localdate().year
    if current_year in available_years or not available_years:
        default_year = current_year
    else:
        default_year = available_years[0]
    selected_year = get_year_from_request(request, "year", default_year)

    # Keep the dropdown in sync with what is on screen: a year with no paid
    # invoices (an explicit ?year=, or the default above on an empty practice)
    # is absent from available_years and would leave the select blank.
    if selected_year not in available_years:
        available_years = sorted([*available_years, selected_year], reverse=True)

    context: dict[str, Any] = {
        "available_years": available_years,
        "selected_year": selected_year,
    }

    invoices = RevenueCalculator.paid_invoices_in_year(
        selected_year, practice=request.current_practice
    )

    # Flag invoices paid in a later year than issued (for the template) and total
    # them up in the same pass.
    invoice_list = []
    total = Decimal(0)
    same_year_total = Decimal(0)
    prev_year_total = Decimal(0)
    same_year_count = 0
    prev_year_count = 0
    for inv in invoices:
        paid_year = inv.paid_date.year if inv.paid_date else inv.invoice_date.year
        year_diff = paid_year != inv.invoice_date.year
        inv.year_diff = year_diff  # type: ignore[attr-defined]
        invoice_list.append(inv)
        total += inv.total
        if year_diff:
            prev_year_total += inv.total
            prev_year_count += 1
        else:
            same_year_total += inv.total
            same_year_count += 1

    # Instalments count when the money arrives (P-008): their own rows and total.
    instalment_income = RevenueCalculator.instalment_income(
        date(selected_year, 1, 1), date(selected_year, 12, 31), practice=request.current_practice
    )
    instalment_total = sum((item.amount for item in instalment_income), Decimal(0))

    summary: dict[str, Any] = {
        "total": total + instalment_total,
        "invoice_total": total,
        "instalment_total": instalment_total,
        "count": len(invoice_list),
        "same_year_count": same_year_count,
        "same_year_total": same_year_total,
        "prev_year_count": prev_year_count,
        "prev_year_total": prev_year_total,
    }

    context.update(
        {
            "invoices": invoice_list,
            "instalment_income": instalment_income,
            "summary": summary,
        }
    )

    return render(request, "my_practice/revenue_report.html", context)
