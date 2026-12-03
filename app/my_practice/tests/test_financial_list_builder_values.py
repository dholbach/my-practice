"""Value-level tests for FinancialListContextBuilder."""

from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model

from my_practice.models import (
    CompanyExpense,
)
from my_practice.utils.financial_list_context_builder import FinancialListContextBuilder

from .bases import BuilderTestBase

User = get_user_model()

YEAR = 2026


class FinancialListContextBuilderTest(BuilderTestBase):
    def make_expense(self, *, amount, expense_date, category="other", deductible=True):
        return CompanyExpense.objects.create(
            practice=self.practice,
            amount=Decimal(amount),
            date=expense_date,
            category=category,
            description="Test expense",
            is_tax_deductible=deductible,
        )

    def build(self, year_filter=None, **kwargs):
        builder = FinancialListContextBuilder(
            CompanyExpense.objects.filter(practice=self.practice), year_filter=year_filter
        )
        return builder.build_context(**kwargs)

    def test_grand_total_spans_all_years_even_when_filtered(self):
        self.make_expense(amount="100.00", expense_date=date(YEAR, 5, 1))
        self.make_expense(amount="50.00", expense_date=date(YEAR - 1, 5, 1))

        context, _items = self.build(year_filter=YEAR)

        self.assertEqual(context["grand_total"], Decimal("150.00"))
        self.assertEqual(context["filtered_total"], Decimal("100.00"))
        self.assertEqual(context["selected_year"], YEAR)

    def test_unfiltered_context_omits_the_filtered_keys(self):
        self.make_expense(amount="100.00", expense_date=date(YEAR, 5, 1))

        context, _items = self.build()

        self.assertNotIn("filtered_total", context)
        self.assertNotIn("selected_year", context)

    def test_items_are_year_filtered_and_newest_first(self):
        older = self.make_expense(amount="10.00", expense_date=date(YEAR, 1, 5))
        newer = self.make_expense(amount="20.00", expense_date=date(YEAR, 9, 5))
        self.make_expense(amount="99.00", expense_date=date(YEAR - 1, 9, 5))

        _context, items = self.build(year_filter=YEAR)

        self.assertEqual([i.pk for i in items], [newer.pk, older.pk])

    def test_limit_caps_the_item_list_but_not_the_totals(self):
        for month in range(1, 6):
            self.make_expense(amount="10.00", expense_date=date(YEAR, month, 1))

        context, items = self.build(limit=2)

        self.assertEqual(len(items), 2)
        self.assertEqual(context["grand_total"], Decimal("50.00"))

    def test_yearly_totals_group_by_year(self):
        self.make_expense(amount="100.00", expense_date=date(YEAR, 5, 1))
        self.make_expense(amount="25.00", expense_date=date(YEAR - 1, 5, 1))

        context, _items = self.build()

        totals = {row["date__year"]: row["total"] for row in context["yearly_totals"]}
        self.assertEqual(totals[YEAR], Decimal("100.00"))
        self.assertEqual(totals[YEAR - 1], Decimal("25.00"))

    def test_category_breakdown_is_opt_in(self):
        self.make_expense(amount="100.00", expense_date=date(YEAR, 5, 1), category="office")

        without, _ = self.build()
        with_categories, _ = self.build(include_categories=True)

        self.assertNotIn("category_totals", without)
        self.assertIn("category_totals", with_categories)

    def test_tax_deductible_total_counts_only_deductible_rows(self):
        self.make_expense(amount="100.00", expense_date=date(YEAR, 5, 1))
        self.make_expense(amount="70.00", expense_date=date(YEAR, 5, 2), deductible=False)

        context, _items = self.build(include_tax_deductible=True)

        self.assertEqual(context["tax_deductible_total"], Decimal("100.00"))
        self.assertEqual(context["grand_total"], Decimal("170.00"))

    def test_apply_year_filter_is_reusable_for_a_second_queryset(self):
        self.make_expense(amount="100.00", expense_date=date(YEAR, 5, 1))
        self.make_expense(amount="50.00", expense_date=date(YEAR - 1, 5, 1))
        qs = CompanyExpense.objects.filter(practice=self.practice)

        self.assertEqual(FinancialListContextBuilder.apply_year_filter(qs, YEAR).count(), 1)
        self.assertEqual(FinancialListContextBuilder.apply_year_filter(qs, None).count(), 2)
