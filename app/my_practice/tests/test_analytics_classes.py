"""
Tests for analytics utility classes.
Tests the refactored class-based analytics utilities.
"""

from datetime import date, timedelta
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone

from ..models import (
    ALL_PRACTICES,
    CompanyExpense,
    CompanyWithdrawal,
    Invoice,
    InvoiceItem,
    Practice,
    ServiceType,
    Session,
    TimeOff,
    allow_issued_invoice_writes,
)
from ..utils import DateRangeHelper
from ..utils.analytics_utils import (
    ClientAnalyzer,
    ExpenseAnalyzer,
    ProfitCalculator,
    RevenueAnalyzer,
    SessionAnalyzer,
)
from .test_helpers import create_test_client, create_test_invoice, create_test_practice


class RevenueAnalyzerTests(TestCase):
    """Test RevenueAnalyzer class"""

    def setUp(self):
        """Create test fixtures"""
        # Create practice
        self.practice = create_test_practice(name="Test Practice", slug="analytics_classes-1")

        self.client = create_test_client(
            self.practice, "TEST", "Test Client", language="de", hourly_rate_90=Decimal("130.00")
        )

    def test_get_monthly_trends_returns_correct_format(self):
        """Test that get_monthly_trends returns properly formatted data"""
        # Create test invoice
        Invoice.objects.create(
            client=self.client,
            invoice_number="TEST-1",
            invoice_date=date.today(),
            paid_date=date.today(),
            status="paid",
            total=Decimal("90.00"),
            practice=self.practice,
        )

        trends = RevenueAnalyzer.get_monthly_trends(
            start_year=date.today().year, end_date=date.today(), practice=self.practice
        )

        self.assertIsInstance(trends, list)
        self.assertGreater(len(trends), 0)

        # Check data structure
        for item in trends:
            self.assertIn("month", item)
            self.assertIn("month_name", item)
            self.assertIn("year", item)
            self.assertIn("revenue", item)
            self.assertIn("date", item)

    def test_get_monthly_trends_with_no_data(self):
        """Test that get_monthly_trends works with no invoices"""
        trends = RevenueAnalyzer.get_monthly_trends(
            start_year=date.today().year, end_date=date.today(), practice=self.practice
        )

        self.assertIsInstance(trends, list)
        # Should still return months, just with 0 revenue
        self.assertGreater(len(trends), 0)
        self.assertEqual(trends[0]["revenue"], 0.0)

    def test_get_yearly_comparison_includes_all_years(self):
        """Test that yearly comparison includes all requested years"""
        # Create invoices in different years
        Invoice.objects.create(
            client=self.client,
            invoice_number="TEST-2020",
            invoice_date=date(2020, 6, 1),
            paid_date=date(2020, 6, 1),
            status="paid",
            total=Decimal("100.00"),
            practice=self.practice,
        )

        Invoice.objects.create(
            client=self.client,
            invoice_number="TEST-2021",
            invoice_date=date(2021, 6, 1),
            paid_date=date(2021, 6, 1),
            status="paid",
            total=Decimal("200.00"),
            practice=self.practice,
        )

        comparison = RevenueAnalyzer.get_yearly_comparison(start_year=2020, practice=self.practice)

        self.assertIsInstance(comparison, list)
        years = [item["year"] for item in comparison]
        self.assertIn(2020, years)
        self.assertIn(2021, years)

    def test_get_monthly_trends_revenue_matches_invoice_totals(self):
        """Monthly revenue should equal the sum of that month's paid invoices."""
        Invoice.objects.create(
            client=self.client,
            invoice_number="TEST-JAN",
            invoice_date=date(2025, 1, 15),
            paid_date=date(2025, 1, 20),
            status="paid",
            total=Decimal("180.00"),
            practice=self.practice,
        )
        Invoice.objects.create(
            client=self.client,
            invoice_number="TEST-FEB",
            invoice_date=date(2025, 2, 15),
            paid_date=date(2025, 2, 20),
            status="paid",
            total=Decimal("270.00"),
            practice=self.practice,
        )

        trends = RevenueAnalyzer.get_monthly_trends(
            start_year=2025, end_date=date(2025, 2, 28), practice=self.practice
        )

        jan_data = [t for t in trends if t["year"] == 2025 and t["month_name"] == "January"][0]
        self.assertEqual(jan_data["revenue"], 180.0)

        feb_data = [t for t in trends if t["year"] == 2025 and t["month_name"] == "February"][0]
        self.assertEqual(feb_data["revenue"], 270.0)

    def test_get_yearly_comparison_computes_remaining(self):
        """remaining = revenue - expenses - withdrawals for the year."""
        Invoice.objects.create(
            client=self.client,
            invoice_number="TEST-1",
            invoice_date=date(2025, 1, 15),
            paid_date=date(2025, 1, 20),
            status="paid",
            total=Decimal("450.00"),
            practice=self.practice,
        )
        CompanyExpense.objects.create(
            date=date(2025, 1, 15),
            amount=Decimal("50.00"),
            category="software",
            practice=self.practice,
        )
        CompanyWithdrawal.objects.create(
            date=date(2025, 1, 20),
            amount=Decimal("100.00"),
            category="salary",
            practice=self.practice,
        )

        comparison = RevenueAnalyzer.get_yearly_comparison(start_year=2025, practice=self.practice)
        data_2025 = [d for d in comparison if d["year"] == 2025][0]

        self.assertEqual(data_2025["revenue"], 450.0)
        self.assertEqual(data_2025["expenses"], 50.0)
        self.assertEqual(data_2025["withdrawals"], 100.0)
        self.assertEqual(data_2025["remaining"], 300.0)

    def test_a_range_from_mid_year_still_compares_whole_years(self):
        """Half a year's revenue beside the whole year's expenses looked like a loss."""
        create_test_invoice(
            self.client,
            number="TEST-1",
            status="paid",
            total=Decimal("450.00"),
            invoice_date=date(2024, 2, 1),
            paid_date=date(2024, 2, 1),
        )
        CompanyExpense.objects.create(
            date=date(2024, 1, 15), amount=Decimal("50.00"), practice=self.practice
        )
        [year] = RevenueAnalyzer.get_yearly_comparison(
            start_date=date(2024, 7, 1), end_date=date(2024, 9, 30), practice=self.practice
        )
        self.assertEqual((year["revenue"], year["expenses"]), (450.0, 50.0))


class DaysToPaymentTrendsTests(TestCase):
    """RevenueAnalyzer.get_days_to_payment_trends: average days to payment per paid month."""

    def setUp(self):
        self.practice = create_test_practice(name="Payment Practice", slug="days-to-payment")
        self.client_obj = create_test_client(self.practice, "DP")
        self.number = 0
        first_of_month = timezone.localdate().replace(day=1)
        self.this_month = first_of_month
        self.last_month = DateRangeHelper.add_months(first_of_month, -1)

    def paid(self, invoice_date, paid_date, *, client=None, status=Invoice.Status.PAID):
        self.number += 1
        return create_test_invoice(
            client or self.client_obj,
            f"DP-{self.number}",
            status,
            invoice_date=invoice_date,
            paid_date=paid_date,
        )

    def trends(self, months=24):
        return RevenueAnalyzer.get_days_to_payment_trends(months, practice=self.practice)

    def test_average_per_paid_month_oldest_first(self):
        last = self.last_month
        self.paid(last, last + timedelta(days=10))
        self.paid(last, last + timedelta(days=20))
        self.paid(self.this_month, self.this_month)

        rows = self.trends()

        self.assertEqual([row["year"] for row in rows], [last.year, self.this_month.year])
        self.assertEqual([row["count"] for row in rows], [2, 1])
        self.assertEqual([row["avg_days"] for row in rows], [15.0, 0.0])

    def test_only_paid_invoices_inside_the_window_of_this_practice(self):
        other = create_test_practice(name="Other Practice", slug="days-to-payment-other")
        other_client = create_test_client(other, "OT")
        old = DateRangeHelper.add_months(self.this_month, -3)
        self.paid(old, old + timedelta(days=5))  # paid three months ago: outside a 2-month window
        self.paid(self.this_month, None, status=Invoice.Status.SENT)
        self.paid(self.this_month, self.this_month + timedelta(days=0), client=other_client)

        self.assertEqual(self.trends(months=2), [])

    def test_nothing_paid_is_an_empty_list(self):
        self.assertEqual(self.trends(), [])


class SessionAnalyzerTests(TestCase):
    """Test SessionAnalyzer class"""

    def setUp(self):
        """Create test fixtures"""
        # Create practice
        self.practice = create_test_practice(name="Test Practice", slug="analytics_classes-2")

        self.client = create_test_client(
            self.practice, "TEST", "Test Client", language="de", hourly_rate_90=Decimal("130.00")
        )

        self.service_type_60 = ServiceType.objects.create(
            code="test_60",
            name="Test 60min",
            name_de="Test 60 Min",
            default_duration=60,
            practice=self.practice,
        )

        self.service_type_90 = ServiceType.objects.create(
            code="test_90",
            name="Test 90min",
            name_de="Test 90 Min",
            default_duration=90,
            practice=self.practice,
        )

    def test_get_type_distribution_empty(self):
        """Test session type distribution with no data"""
        result = SessionAnalyzer.get_type_distribution(practice=self.practice)

        self.assertEqual(result["total"], 0)
        self.assertEqual(result["types"], [])

    @allow_issued_invoice_writes()
    def test_get_type_distribution_with_sessions(self):
        """Test session type distribution with actual sessions"""
        invoice = Invoice.objects.create(
            client=self.client,
            invoice_number="TEST-1",
            invoice_date=date.today(),
            status="paid",
            total=Decimal("180.00"),
            practice=self.practice,
        )

        # Create 60min session
        session_60 = Session.objects.create(
            client=self.client,
            session_date=date.today(),
            duration=60,
        )
        InvoiceItem.objects.create(
            invoice=invoice,
            session=session_60,
            service_type=self.service_type_60,
            rate=Decimal("90.00"),
            quantity=Decimal("1.00"),
            total=Decimal("90.00"),
        )

        # Create 90min session
        session_90 = Session.objects.create(
            client=self.client,
            session_date=date.today(),
            duration=90,
        )
        InvoiceItem.objects.create(
            invoice=invoice,
            session=session_90,
            service_type=self.service_type_90,
            rate=Decimal("90.00"),
            quantity=Decimal("1.00"),
            total=Decimal("90.00"),
        )

        result = SessionAnalyzer.get_type_distribution(practice=self.practice)

        self.assertEqual(result["total"], 2)
        self.assertIn("types", result)
        self.assertGreater(len(result["types"]), 0)


class CancellationTrendsTests(TestCase):
    """SessionAnalyzer.get_cancellation_trends — what counts as a client cancellation."""

    def setUp(self):
        self.practice = Practice.objects.create(
            name="Test Practice", slug="cancellation-trends", email="test@practice.com"
        )
        self.client = create_test_client(self.practice, "XX-1")
        today = timezone.localdate()
        # The last complete month, so that every day of it has passed.
        self.this_month = DateRangeHelper.add_months(date(today.year, today.month, 1), -1)
        self.last_month = DateRangeHelper.add_months(self.this_month, -1)

    def _session(self, day, *, cancelled=False, synced=True):
        return Session.objects.create(
            client=self.client,
            session_date=day,
            cancelled=cancelled,
            calendar_event_id="evt" if synced else "",
        )

    def _trends(self):
        return SessionAnalyzer.get_cancellation_trends(practice=self.practice)

    def test_counts_cancelled_share_per_month(self):
        self._session(self.this_month)
        self._session(self.this_month, cancelled=True)

        [row] = self._trends()
        self.assertEqual((row["total"], row["cancelled"], row["rate"]), (2, 1, 50.0))

    def test_sessions_still_to_come_do_not_lower_the_rate(self):
        today = timezone.localdate()
        self._session(today)
        self._session(today, cancelled=True)
        for days in (1, 40):
            self._session(today + timedelta(days=days))

        self.assertEqual([row["rate"] for row in self._trends()], [50.0])

    def test_cancellation_during_time_off_is_not_counted(self):
        """Clearing the diary for a vacation is not a client cancelling."""
        self._session(self.this_month)
        self._session(self.this_month, cancelled=True)
        off_day = self.this_month.replace(day=2)
        TimeOff.objects.create(start_date=off_day, end_date=off_day, type="vacation")
        self._session(off_day, cancelled=True)

        [row] = self._trends()
        self.assertEqual((row["total"], row["cancelled"]), (2, 1))

    def test_session_held_during_time_off_still_counts(self):
        off_day = self.this_month.replace(day=2)
        TimeOff.objects.create(start_date=off_day, end_date=off_day, type="vacation")
        self._session(off_day)

        [row] = self._trends()
        self.assertEqual((row["total"], row["cancelled"]), (1, 0))

    def test_starts_at_first_calendar_linked_month(self):
        """Before the calendar sync only invoiced no-shows were marked cancelled."""
        self._session(self.last_month, synced=False)
        self._session(self.this_month)

        rows = self._trends()
        self.assertEqual([r["date"] for r in rows], [self.this_month])

    def test_keeps_full_window_without_calendar_sync(self):
        self._session(self.last_month, synced=False)
        self._session(self.this_month, synced=False)

        self.assertEqual(len(self._trends()), 2)


class ClientAnalyzerTests(TestCase):
    """Test ClientAnalyzer class"""

    def setUp(self):
        """Create test fixtures"""
        # Create practice
        self.practice = create_test_practice(name="Test Practice", slug="analytics_classes-3")

        self.client1 = create_test_client(self.practice, "CL1", "Client One", language="de")

        self.client2 = create_test_client(self.practice, "CL2", "Client Two", language="de")

    def test_get_top_by_revenue_empty(self):
        """Test top clients with no invoices"""
        result = ClientAnalyzer.get_top_by_revenue(limit=10, practice=self.practice)

        self.assertEqual(len(result), 0)

    def test_get_top_by_revenue_ordering(self):
        """Test that clients are ordered by revenue"""
        # Client 1: 200 EUR
        Invoice.objects.create(
            client=self.client1,
            invoice_number="CL1-1",
            invoice_date=date.today(),
            status="paid",
            total=Decimal("200.00"),
            practice=self.practice,
        )

        # Client 2: 500 EUR
        Invoice.objects.create(
            client=self.client2,
            invoice_number="CL2-1",
            invoice_date=date.today(),
            status="paid",
            total=Decimal("500.00"),
            practice=self.practice,
        )

        result = ClientAnalyzer.get_top_by_revenue(limit=10, practice=self.practice)

        self.assertEqual(len(result), 2)
        # Client 2 should be first (higher revenue)
        self.assertEqual(result[0]["client"].client_code, "CL2")
        self.assertEqual(result[1]["client"].client_code, "CL1")
        self.assertEqual(result[0]["total_revenue"], 500.0)

    def test_get_top_by_revenue_respects_limit(self):
        """Test that limit parameter works"""
        # Create 3 clients with invoices
        for i in range(3):
            client = create_test_client(
                self.practice,
                f"CL{i + 10}",
                f"Client {i + 10}",
                email=f"client{i + 10}@example.com",
                language="de",
            )
            Invoice.objects.create(
                client=client,
                invoice_number=f"CL{i + 10}-1",
                invoice_date=date.today(),
                status="paid",
                total=Decimal("100.00"),
                practice=self.practice,
            )

        result = ClientAnalyzer.get_top_by_revenue(limit=2, practice=self.practice)

        self.assertEqual(len(result), 2)

    @allow_issued_invoice_writes()
    def test_get_top_by_revenue_sums_invoice_items(self):
        """Revenue aggregates from invoice items, not just a stored invoice.total."""
        service = ServiceType.objects.create(
            code="therapy_60",
            name="60-Min Session",
            default_duration=60,
            practice=self.practice,
        )
        invoice = Invoice.objects.create(
            client=self.client1,
            invoice_number="CL1-ITEMS",
            invoice_date=date.today(),
            status="paid",
            practice=self.practice,
        )
        for _ in range(5):
            session = Session.objects.create(
                client=self.client1,
                session_date=date.today(),
                duration=60,
            )
            InvoiceItem.objects.create(
                invoice=invoice,
                session=session,
                service_type=service,
                rate=Decimal("100.00"),
                quantity=Decimal("1.00"),
                total=Decimal("100.00"),
            )

        result = ClientAnalyzer.get_top_by_revenue(limit=10, practice=self.practice)

        self.assertEqual(result[0]["client"].client_code, "CL1")
        self.assertEqual(result[0]["total_revenue"], 500.0)


class ExpenseAnalyzerTests(TestCase):
    """Test ExpenseAnalyzer class"""

    def setUp(self):
        """Create test practice"""
        self.practice = create_test_practice(name="Test Practice", slug="analytics-expense")

    def test_get_monthly_trends_returns_correct_structure(self):
        """Test monthly expense trends structure"""
        trends = ExpenseAnalyzer.get_monthly_trends(
            start_year=date.today().year, end_date=date.today(), practice=self.practice
        )

        self.assertIsInstance(trends, list)
        self.assertGreater(len(trends), 0)

        for item in trends:
            self.assertIn("month", item)
            self.assertIn("expenses", item)
            self.assertIn("year", item)

    def test_get_monthly_trends_distributes_evenly_across_months(self):
        """A yearly expense total is distributed equally across all 12 months."""
        CompanyExpense.objects.create(
            date=date(2025, 12, 31),
            amount=Decimal("100.00"),
            category="software",
            is_tax_deductible=True,
            practice=self.practice,
        )
        CompanyExpense.objects.create(
            date=date(2025, 12, 31),
            amount=Decimal("50.00"),
            category="materialien",
            is_tax_deductible=True,
            practice=self.practice,
        )

        trends = ExpenseAnalyzer.get_monthly_trends(
            start_year=2025, end_date=date(2025, 2, 28), practice=self.practice
        )

        expected_monthly = 12.5  # 150.00 / 12 months
        jan_data = [t for t in trends if t["month_name"] == "January"][0]
        self.assertAlmostEqual(jan_data["expenses"], expected_monthly, places=2)
        feb_data = [t for t in trends if t["month_name"] == "February"][0]
        self.assertAlmostEqual(feb_data["expenses"], expected_monthly, places=2)

    def test_get_category_breakdown_with_no_expenses(self):
        """Test category breakdown with no data"""
        result = ExpenseAnalyzer.get_expense_breakdown(practice=self.practice)

        self.assertEqual(result["total"], 0)
        self.assertEqual(result["categories"], [])

    def test_get_category_breakdown_with_expenses(self):
        """Test category breakdown with actual expenses"""
        CompanyExpense.objects.create(
            date=date.today(),
            amount=Decimal("100.00"),
            category="software",
            practice=self.practice,
        )

        CompanyExpense.objects.create(
            date=date.today(),
            amount=Decimal("200.00"),
            category="miete",
            practice=self.practice,
        )

        result = ExpenseAnalyzer.get_expense_breakdown(practice=self.practice)

        self.assertEqual(result["total"], 300.0)
        self.assertEqual(len(result["categories"]), 2)
        # Should be ordered by amount descending
        self.assertEqual(result["categories"][0]["amount"], 200.0)
        self.assertEqual(result["categories"][0]["percentage"], 66.7)


class ProfitCalculatorTests(TestCase):
    """Test ProfitCalculator class"""

    def setUp(self):
        """Create test fixtures"""
        # Create practice
        self.practice = create_test_practice(name="Test Practice", slug="analytics_classes-4")

        self.client = create_test_client(self.practice, "TEST", "Test Client", language="de")

    def test_calculate_yearly_basic(self):
        """Test basic profit calculation"""
        # Use a fixed past year to avoid issues with future dates in current year
        year = 2023

        # Revenue
        Invoice.objects.create(
            client=self.client,
            invoice_number="TEST-1",
            invoice_date=date(year, 6, 1),
            paid_date=date(year, 6, 1),
            status="paid",
            total=Decimal("1000.00"),
            practice=self.practice,
        )

        # Expense
        CompanyExpense.objects.create(
            date=date(year, 6, 1),
            amount=Decimal("300.00"),
            category="software",
            practice=self.practice,
        )

        # Withdrawal
        CompanyWithdrawal.objects.create(
            date=date(year, 6, 1),
            amount=Decimal("200.00"),
            category="salary",
            practice=self.practice,
        )

        result = ProfitCalculator.calculate_yearly(
            start_year=year, end_year=year, practice=self.practice
        )

        self.assertEqual(len(result), 1)
        year_data = result[0]

        self.assertEqual(year_data["revenue"], 1000.0)
        self.assertEqual(year_data["expenses"], 300.0)
        self.assertEqual(year_data["profit"], 700.0)  # 1000 - 300
        self.assertEqual(year_data["withdrawals"], 200.0)
        self.assertEqual(year_data["cumulative_profit"], 700.0)  # only year in range

    def test_calculate_yearly_cumulative_profit(self):
        """Test cumulative profit calculation across years"""
        # Year 1: 500 profit
        Invoice.objects.create(
            client=self.client,
            invoice_number="TEST-2020",
            invoice_date=date(2020, 6, 1),
            paid_date=date(2020, 6, 1),
            status="paid",
            total=Decimal("800.00"),
            practice=self.practice,
        )
        CompanyExpense.objects.create(
            date=date(2020, 6, 1),
            amount=Decimal("300.00"),
            category="software",
            practice=self.practice,
        )

        # Year 2: 400 profit
        Invoice.objects.create(
            client=self.client,
            invoice_number="TEST-2021",
            invoice_date=date(2021, 6, 1),
            paid_date=date(2021, 6, 1),
            status="paid",
            total=Decimal("600.00"),
            practice=self.practice,
        )
        CompanyExpense.objects.create(
            date=date(2021, 6, 1),
            amount=Decimal("200.00"),
            category="software",
            practice=self.practice,
        )

        result = ProfitCalculator.calculate_yearly(
            start_year=2020, end_year=2021, practice=self.practice
        )

        self.assertEqual(len(result), 2)
        self.assertEqual(result[0]["cumulative_profit"], 500.0)
        self.assertEqual(result[1]["cumulative_profit"], 900.0)  # 500 + 400


class AnalyzerAPITests(TestCase):
    """Test that analyzer class APIs work correctly"""

    def test_analyzer_class_methods_work(self):
        """Test that class-based methods return expected types"""
        from ..utils.analytics_utils import (
            ClientAnalyzer,
            ExpenseAnalyzer,
            ProfitCalculator,
            RevenueAnalyzer,
            SessionAnalyzer,
        )

        # Just check they're callable and return expected types
        self.assertIsInstance(RevenueAnalyzer.get_monthly_trends(practice=ALL_PRACTICES), list)
        self.assertIsInstance(SessionAnalyzer.get_type_distribution(practice=ALL_PRACTICES), dict)
        self.assertIsInstance(ClientAnalyzer.get_top_by_revenue(practice=ALL_PRACTICES), list)
        self.assertIsInstance(SessionAnalyzer.get_busiest_months(practice=ALL_PRACTICES), list)
        self.assertIsInstance(RevenueAnalyzer.get_yearly_comparison(practice=ALL_PRACTICES), list)
        self.assertIsInstance(ExpenseAnalyzer.get_monthly_trends(practice=ALL_PRACTICES), list)
        self.assertIsInstance(ExpenseAnalyzer.get_expense_breakdown(practice=ALL_PRACTICES), dict)
        self.assertIsInstance(ProfitCalculator.calculate_yearly(practice=ALL_PRACTICES), list)
