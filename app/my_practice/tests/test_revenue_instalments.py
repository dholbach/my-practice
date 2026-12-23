"""P-008 step 3: instalments are income on the day the money arrives (EÜR).

An invoice paid in instalments is no longer counted at its paid date; its client's
transfers kept on account are, each on its own day, whether or not an invoice has been
applied to them. Data without instalments is covered by ``test_revenue_characterisation``.
"""

from datetime import date
from decimal import Decimal

from django.urls import reverse

from ..models import BankTransaction, Client
from ..utils.payment_allocation import (
    allocate_payment,
    apply_transfer,
    assign_to_client,
    settle_invoices,
)
from ..utils.revenue_helpers import RevenueCalculator
from ..utils.tax_context_builder import TaxYearContextBuilder
from .test_helpers import create_test_invoice, create_test_user
from .test_revenue_characterisation import RevenueCharacterisationBase


class InstalmentRevenueBase(RevenueCharacterisationBase):
    """Adds a client paying a 300.00 invoice in three instalments of 100.00."""

    def transfer(self, amount, day):
        self._rows += 1
        return BankTransaction.objects.create(
            practice=self.practice,
            transaction_date=day,
            value_date=day,
            payer_name="Max Mustermann",
            reference=f"instalment {self._rows}",
            amount=Decimal(amount),
            balance_after=Decimal("1000.00"),
            match_confidence="unmatched",
        )

    def make_instalment_invoice(self, total="300.00", number="INV-20"):
        return create_test_invoice(
            self.client_obj,
            number,
            status="sent",
            invoice_date=date(2026, 5, 2),
            total=Decimal(total),
        )

    def pay_in_instalments(self, invoice, days):
        """One transfer of 100 per day, each kept on account then applied to ``invoice``."""
        for day in days:
            apply_transfer(self.transfer("100.00", day), [invoice], confidence="manual")


class InstalmentRevenueTests(InstalmentRevenueBase):
    def test_each_instalment_counts_on_its_own_day(self):
        invoice = self.make_instalment_invoice()
        self.pay_in_instalments(invoice, [date(2026, 5, 20), date(2026, 6, 20), date(2026, 7, 20)])

        # 530 from before, plus 300 in instalments; the invoice itself is not counted again.
        self.assertEqual(
            RevenueCalculator.get_year_revenue(2026, practice=self.practice)["total"],
            Decimal("830.00"),
        )
        months = {
            month: RevenueCalculator.get_month_revenue(2026, month, practice=self.practice)
            for month in (5, 6, 7)
        }
        self.assertEqual([months[m]["total"] for m in (5, 6, 7)], [Decimal("100.00")] * 3)
        self.assertEqual([months[m]["count"] for m in (5, 6, 7)], [0, 0, 0])
        self.assertEqual(months[6]["instalments"], Decimal("100.00"))

    def test_quarters_add_up_to_the_year(self):
        invoice = self.make_instalment_invoice()
        self.pay_in_instalments(invoice, [date(2026, 5, 20), date(2026, 6, 20), date(2026, 7, 20)])
        quarters = {
            1: (date(2026, 1, 1), date(2026, 3, 31)),
            2: (date(2026, 4, 1), date(2026, 6, 30)),
            3: (date(2026, 7, 1), date(2026, 9, 30)),
            4: (date(2026, 10, 1), date(2026, 12, 31)),
        }
        totals = {
            q: RevenueCalculator.get_paid_revenue_for_range(start, end, practice=self.practice)
            for q, (start, end) in quarters.items()
        }
        # Q2 = 150 (April, usual way) + 200 instalments (May, June); Q3 = July's 100.
        self.assertEqual(
            totals,
            {1: Decimal("380.00"), 2: Decimal("350.00"), 3: Decimal("100.00"), 4: Decimal("0")},
        )
        self.assertEqual(
            sum(totals.values()),
            RevenueCalculator.get_year_revenue(2026, practice=self.practice)["total"],
        )

    def test_money_on_account_counts_before_any_invoice_exists(self):
        assign_to_client(
            self.transfer("100.00", date(2026, 8, 5)), self.client_obj, confidence="manual"
        )
        self.assertEqual(
            RevenueCalculator.get_month_revenue(2026, 8, practice=self.practice)["total"],
            Decimal("100.00"),
        )

    def test_an_instalment_invoice_is_not_counted_at_its_paid_date_as_well(self):
        invoice = self.make_instalment_invoice(total="100.00")
        self.pay_in_instalments(invoice, [date(2026, 5, 20)])
        invoice.refresh_from_db()
        self.assertEqual(invoice.status, "paid")
        listed = [
            inv.invoice_number
            for inv in RevenueCalculator.paid_invoices_in_year(2026, practice=self.practice)
        ]
        self.assertNotIn("INV-20", listed)
        self.assertEqual(
            RevenueCalculator.get_year_revenue(2026, practice=self.practice)["total"],
            Decimal("630.00"),
        )

    def test_a_credit_applied_in_a_later_year_is_income_in_the_year_it_arrived(self):
        assign_to_client(
            self.transfer("100.00", date(2025, 12, 15)), self.client_obj, confidence="manual"
        )
        invoice = self.make_instalment_invoice(total="100.00")
        # The credit is applied in 2026, the income stays in 2025.
        from ..utils.payment_allocation import apply_credit

        apply_credit(invoice)
        self.assertEqual(
            RevenueCalculator.get_year_revenue(2025, practice=self.practice)["total"],
            Decimal("200.00"),
        )
        self.assertEqual(
            RevenueCalculator.get_year_revenue(2026, practice=self.practice)["total"],
            Decimal("530.00"),
        )

    def test_the_rest_of_an_instalment_invoice_paid_by_a_normal_transfer_counts_once(self):
        invoice = self.make_instalment_invoice()
        self.pay_in_instalments(invoice, [date(2026, 5, 20), date(2026, 6, 20)])
        invoice.refresh_from_db()
        last = self.transfer("100.00", date(2026, 7, 20))
        settle_invoices(last, [invoice], confidence="manual")

        self.assertEqual(
            RevenueCalculator.get_year_revenue(2026, practice=self.practice)["total"],
            Decimal("830.00"),
        )

    def test_a_transfer_applied_without_on_account_is_not_instalment_income(self):
        # allocate_payment as the importer or old flows use it: no on_account flag.
        invoice = self.make_instalment_invoice(total="100.00")
        allocate_payment(
            self.transfer("100.00", date(2026, 5, 20)),
            [(invoice, Decimal("100.00"))],
            confidence="manual",
        )
        invoice.refresh_from_db()
        # Counted the usual way, by the invoice's paid date.
        self.assertEqual(
            RevenueCalculator.get_year_revenue(2026, practice=self.practice)["total"],
            Decimal("630.00"),
        )

    def test_scoping_keeps_other_practices_out(self):
        invoice = self.make_instalment_invoice()
        self.pay_in_instalments(invoice, [date(2026, 5, 20)])
        self.assertEqual(
            RevenueCalculator.get_year_revenue(2026, practice=None)["total"], Decimal("0")
        )
        from .test_helpers import create_test_practice

        other = create_test_practice(slug="instalment-revenue-other")
        self.assertEqual(
            RevenueCalculator.get_year_revenue(2026, practice=other)["total"], Decimal("0")
        )

    def test_paid_years_include_a_year_with_only_instalments(self):
        assign_to_client(
            self.transfer("50.00", date(2027, 2, 1)), self.client_obj, confidence="manual"
        )
        self.assertIn(2027, RevenueCalculator.paid_years(practice=self.practice))


class HandPaidRestTests(InstalmentRevenueBase):
    """A 300.00 invoice instalments began to pay, and the owner marked paid by hand."""

    def setUp(self):
        super().setUp()
        self.invoice = self.make_instalment_invoice()
        self.pay_in_instalments(self.invoice, [date(2026, 5, 20)])
        self.invoice.refresh_from_db()

    def year_total(self, year=2026):
        return RevenueCalculator.get_year_revenue(year, practice=self.practice)["total"]

    def test_the_rest_counts_on_the_day_it_was_marked_paid(self):
        self.invoice.mark_paid(date(2026, 7, 1))
        self.assertEqual(self.year_total(), Decimal("830.00"))
        july = RevenueCalculator.get_month_revenue(2026, 7, practice=self.practice)
        self.assertEqual(july["instalments"], Decimal("200.00"))

    def test_the_rest_counts_in_the_year_it_was_paid(self):
        self.invoice.mark_paid(date(2027, 1, 5))
        self.assertEqual(self.year_total(), Decimal("630.00"))
        self.assertEqual(self.year_total(2027), Decimal("200.00"))

    def test_nothing_is_added_while_the_invoice_is_open(self):
        self.assertEqual(self.year_total(), Decimal("630.00"))

    def test_the_shortfall_of_a_final_transfer_is_not_income(self):
        settle_invoices(
            self.transfer("197.00", date(2026, 7, 20)), [self.invoice], confidence="fuzzy"
        )
        self.assertEqual(self.year_total(), Decimal("827.00"))

    def test_the_client_figures_include_the_rest(self):
        before = RevenueCalculator.get_client_revenue(self.client_obj)["total"]
        self.invoice.mark_paid(date(2026, 7, 1))
        after = RevenueCalculator.get_client_revenue(self.client_obj)["total"]
        self.assertEqual(after - before, Decimal("200.00"))
        listed = Client.objects.annotate(
            revenue=RevenueCalculator.get_client_revenue_subquery()
        ).get(pk=self.client_obj.pk)
        self.assertEqual(listed.revenue, after)


class SentTotalTests(InstalmentRevenueBase):
    def test_the_sent_total_is_what_is_still_owed(self):
        for year in (None, 2026):
            with self.subTest(year=year):
                invoice = self.make_instalment_invoice(number=f"INV-3{year or 0}")
                before = RevenueCalculator.get_status_breakdown(year=year, practice=self.practice)
                self.pay_in_instalments(invoice, [date(2026, 5, 20)])
                after = RevenueCalculator.get_status_breakdown(year=year, practice=self.practice)
                self.assertEqual(
                    before["sent"]["total"] - after["sent"]["total"], Decimal("100.00")
                )
                self.assertEqual(before["sent"]["count"], after["sent"]["count"])


class InstalmentRevenuePagesTests(InstalmentRevenueBase):
    def setUp(self):
        super().setUp()
        self.invoice = self.make_instalment_invoice()
        self.pay_in_instalments(
            self.invoice, [date(2026, 5, 20), date(2026, 6, 20), date(2026, 7, 20)]
        )

    def test_the_tax_summary_totals_and_lists_the_receipts(self):
        user = create_test_user(self.practice, username="instalment-tax")
        context = TaxYearContextBuilder(2026, self.practice, user).build()
        self.assertEqual(context["total_revenue"], Decimal("830.00"))
        self.assertEqual(len(context["instalment_income"]), 3)
        by_month = {m["month"]: m for m in context["monthly_revenue"]}
        self.assertEqual(sum(m["amount"] for m in by_month.values()), Decimal("830.00"))
        self.assertNotIn("INV-20", [i.invoice_number for i in context["paid_invoices"]])

    def test_the_revenue_report_includes_the_receipts(self):
        user = create_test_user(self.practice, username="instalment-report")
        self.client.force_login(user)
        response = self.client.get(reverse("revenue_report"), {"year": 2026})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["summary"]["total"], Decimal("830.00"))
        self.assertEqual(response.context["summary"]["instalment_total"], Decimal("300.00"))
        self.assertEqual(len(response.context["instalment_income"]), 3)


class InstalmentTrendTests(InstalmentRevenueBase):
    def test_the_monthly_trend_matches_the_year_total(self):
        from ..utils.analytics_utils import RevenueAnalyzer

        invoice = self.make_instalment_invoice()
        self.pay_in_instalments(invoice, [date(2026, 5, 20), date(2026, 6, 20), date(2026, 7, 20)])
        trend = RevenueAnalyzer.get_monthly_trends(
            start_date=date(2026, 1, 1), end_date=date(2026, 12, 31), practice=self.practice
        )
        months = {(row["date"].year, row["date"].month): row["revenue"] for row in trend}
        self.assertEqual(months[(2026, 5)], 100.0)
        self.assertEqual(months[(2026, 7)], 100.0)
        self.assertEqual(
            Decimal(str(sum(row["revenue"] for row in trend))),
            RevenueCalculator.get_year_revenue(2026, practice=self.practice)["total"],
        )
