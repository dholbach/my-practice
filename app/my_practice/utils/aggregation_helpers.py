"""
Reusable aggregation helper functions for consistent data aggregation patterns.
"""

from decimal import Decimal
from typing import Any, cast

from django.db.models import Count, Q, QuerySet, Sum

from ..type_aliases import StrOrPromise


def get_yearly_totals(
    queryset: QuerySet,
    date_field: str = "date",
    amount_field: str = "amount",
    order: str = "desc",
) -> QuerySet:
    """
    Aggregate data by year with totals.

    Args:
        queryset: Django QuerySet to aggregate
        date_field: Name of the date field to group by (default: 'date')
        amount_field: Name of the amount field to sum (default: 'amount')
        order: Sort order - 'desc' or 'asc' (default: 'desc')

    Returns:
        QuerySet with yearly aggregations: [{date__year: int, total: Decimal}, ...]

    Example:
        yearly_totals = get_yearly_totals(CompanyExpense.objects.all())
        # Returns: [{'date__year': 2025, 'total': Decimal('50000.00')}, ...]
    """
    order_prefix = "-" if order == "desc" else ""
    year_field = f"{date_field}__year"

    return cast(
        QuerySet,
        queryset.values(year_field)
        .annotate(total=Sum(amount_field))
        .order_by(f"{order_prefix}{year_field}"),
    )


def get_category_breakdown(
    queryset: QuerySet,
    category_field: str = "category",
    amount_field: str = "amount",
    category_choices: dict[str, StrOrPromise] | None = None,
    order_by_total: bool = True,
) -> list[dict[str, Any]]:
    """
    Aggregate data by category with totals and counts.

    Args:
        queryset: Django QuerySet to aggregate
        category_field: Name of the category field (default: 'category')
        amount_field: Name of the amount field to sum (default: 'amount')
        category_choices: Optional dict mapping category codes to human-readable names
        order_by_total: Whether to sort by total amount (default: True)

    Returns:
        QuerySet with category aggregations including human-readable names

    Example:
        categories = get_category_breakdown(
            CompanyExpense.objects.all(),
            category_choices=dict(CompanyExpense.CATEGORY_CHOICES)
        )
        # Returns: [{'category': 'rent', 'category_name': 'Miete',
        #            'total': Decimal('24000.00'), 'count': 12}, ...]
    """
    results = queryset.values(category_field).annotate(total=Sum(amount_field), count=Count("id"))

    results = results.order_by("-total") if order_by_total else results.order_by(category_field)

    # Add human-readable category names
    if category_choices:
        results_list = list(results)
        for item in results_list:
            item["category_name"] = category_choices.get(item[category_field], item[category_field])
        return cast(list[dict[str, Any]], results_list)

    return cast(list[dict[str, Any]], results)


def get_grand_total(
    queryset: QuerySet[Any],
    amount_field: str = "amount",
    filter_condition: Q | None = None,
) -> Decimal:
    """
    Calculate grand total for a queryset with optional filtering.

    Args:
        queryset: Django QuerySet to aggregate
        amount_field: Name of the amount field to sum (default: 'amount')
        filter_condition: Optional Q object for additional filtering

    Returns:
        Decimal: Total amount

    Example:
        total = get_grand_total(CompanyExpense.objects.all())
        tax_deductible = get_grand_total(
            CompanyExpense.objects.all(),
            filter_condition=Q(is_tax_deductible=True)
        )
    """
    if filter_condition:
        queryset = queryset.filter(filter_condition)

    result = queryset.aggregate(total=Sum(amount_field))["total"]
    return result or Decimal("0")
