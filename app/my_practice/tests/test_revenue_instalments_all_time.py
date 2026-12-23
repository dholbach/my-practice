"""P-008: the all-time and per-client figures follow the same instalment rule.

Dashboard total, status breakdown, the client's own revenue and the client list,
the top-clients ranking and the practice analysis read the same 300.00 in three
instalments as the tax summary does, and an invoice paid the usual way is unchanged.
"""

from datetime import date
from decimal import Decimal

from ..models import Client
from ..utils.analytics_utils import ClientAnalyzer
from ..utils.practice_analysis import PracticeAnalyzer
from ..utils.revenue_helpers import RevenueCalculator
from .test_helpers import create_test_client
from .test_revenue_instalments import InstalmentRevenueBase

DAYS = [date(2026, 5, 20), date(2026, 6, 20), date(2026, 7, 20)]


class AllTimeInstalmentFigures(InstalmentRevenueBase):
    def setUp(self):
        super().setUp()
        self.before = {
            "total": RevenueCalculator.get_total_revenue(practice=self.practice),
            "year": RevenueCalculator.get_total_revenue(
                {"paid_date__year": 2026}, practice=self.practice
            ),
            "client": RevenueCalculator.get_client_revenue(self.client_obj),
            "status": RevenueCalculator.get_status_breakdown(practice=self.practice),
            "status_2026": RevenueCalculator.get_status_breakdown(
                year=2026, practice=self.practice
            ),
        }
        self.invoice = self.make_instalment_invoice()
        self.pay_in_instalments(self.invoice, DAYS)

    def test_dashboard_total_counts_the_instalments_once(self):
        total = RevenueCalculator.get_total_revenue(practice=self.practice)
        self.assertEqual(total, self.before["total"] + Decimal("300.00"))

    def test_total_with_a_year_or_client_filter(self):
        year = RevenueCalculator.get_total_revenue(
            {"paid_date__year": 2026}, practice=self.practice
        )
        self.assertEqual(year, self.before["year"] + Decimal("300.00"))
        mine = RevenueCalculator.get_total_revenue(
            {"client": self.client_obj}, practice=self.practice
        )
        self.assertEqual(mine, self.before["total"] + Decimal("300.00"))

    def test_client_revenue(self):
        stats = RevenueCalculator.get_client_revenue(self.client_obj)
        self.assertEqual(stats["total"], self.before["client"]["total"] + Decimal("300.00"))

    def test_client_list_subquery_agrees_with_the_client_page(self):
        annotated = Client.objects.annotate(
            total_revenue=RevenueCalculator.get_client_revenue_subquery()
        ).get(pk=self.client_obj.pk)
        self.assertEqual(
            annotated.total_revenue, RevenueCalculator.get_client_revenue(self.client_obj)["total"]
        )

    def test_a_client_without_income_still_has_none(self):
        other = create_test_client(self.practice, code="BB", full_name="Anna Schmidt")
        annotated = Client.objects.annotate(
            total_revenue=RevenueCalculator.get_client_revenue_subquery()
        ).get(pk=other.pk)
        self.assertIsNone(annotated.total_revenue)

    def test_status_breakdown_all_time(self):
        paid = RevenueCalculator.get_status_breakdown(practice=self.practice)["paid"]
        self.assertEqual(paid["count"], self.before["status"]["paid"]["count"] + 1)
        self.assertEqual(paid["total"], self.before["status"]["paid"]["total"] + Decimal("300.00"))

    def test_status_breakdown_for_the_year(self):
        paid = RevenueCalculator.get_status_breakdown(year=2026, practice=self.practice)["paid"]
        self.assertEqual(paid["count"], self.before["status_2026"]["paid"]["count"] + 1)
        self.assertEqual(
            paid["total"], self.before["status_2026"]["paid"]["total"] + Decimal("300.00")
        )

    def test_a_part_paid_sent_invoice_is_not_repeated_in_the_breakdown(self):
        """Two allocations on a sent invoice must not double its row in the aggregate.

        500 billed, two instalments of 100 received: 300 is still owed.
        """
        sent = self.make_instalment_invoice(total="500.00", number="INV-21")
        for day in DAYS[:2]:
            self.pay_in_instalments(sent, [day])
        status = RevenueCalculator.get_status_breakdown(practice=self.practice)
        self.assertEqual(status["sent"]["count"], self.before["status"]["sent"]["count"] + 1)
        self.assertEqual(
            status["sent"]["total"], self.before["status"]["sent"]["total"] + Decimal("300.00")
        )

    def test_top_clients_rank_by_what_was_received(self):
        top = ClientAnalyzer.get_top_by_revenue(practice=self.practice)
        self.assertEqual(
            top[0]["total_revenue"], self.before["client"]["total"] + Decimal("300.00")
        )

    def test_practice_analysis_counts_instalments_in_the_period(self):
        analysis = PracticeAnalyzer(date(2026, 6, 1), date(2026, 6, 30), practice=self.practice)
        client = analysis._annotate_clients(Client.objects.filter(pk=self.client_obj.pk)).get()
        row = analysis._analyze_client(client, {client.id: 1.0})
        revenue = {row["client_code"]: row["revenue_in_period"]}
        self.assertEqual(revenue[self.client_obj.client_code], Decimal("100.00"))


class InstalmentFilterKeyTests(InstalmentRevenueBase):
    def setUp(self):
        super().setUp()
        self.pay_in_instalments(self.make_instalment_invoice(), DAYS)

    def test_an_unknown_filter_key_raises_instead_of_understating(self):
        with self.assertRaisesMessage(ValueError, "invoice_number"):
            RevenueCalculator.get_total_revenue({"invoice_number": "INV-1"}, practice=self.practice)
        with self.assertRaises(ValueError):
            RevenueCalculator.get_revenue_stats({"total__gt": 0}, practice=self.practice)

    def test_a_client_date_range_counts_the_instalments_inside_it(self):
        june = RevenueCalculator.get_client_revenue(
            self.client_obj, start_date=date(2026, 6, 1), end_date=date(2026, 6, 30)
        )
        everything = RevenueCalculator.get_client_revenue(self.client_obj)
        self.assertGreaterEqual(everything["total"] - june["total"], Decimal("200.00"))
        self.assertGreaterEqual(june["total"], Decimal("100.00"))
