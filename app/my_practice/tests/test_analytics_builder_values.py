"""Value-level tests for AnalyticsDashboardBuilder's own logic.

It mostly delegates to the analyzers in analytics_utils (covered by
test_analytics_*.py), so what is asserted here is period parsing, the
earliest-data-year probe and the reshaping of capacity trends.
"""

from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model

from my_practice.models import (
    CompanyExpense,
    CompanyWithdrawal,
    Practice,
    TimeOff,
)
from my_practice.utils.analytics_dashboard_builder import AnalyticsDashboardBuilder

from .bases import BuilderTestBase

User = get_user_model()

YEAR = 2026


class AnalyticsDateRangeTest(BuilderTestBase):
    def builder(self, **kwargs):
        return AnalyticsDashboardBuilder(self.make_request(), **kwargs)

    def test_month_period_spans_the_last_month(self):
        builder = self.builder(period="month")
        builder._parse_date_range()

        self.assertEqual(builder.end_date, builder.today)
        self.assertEqual(builder.start_year, builder.start_date.year)
        self.assertLess(builder.start_date, builder.end_date)

    def test_custom_period_uses_the_supplied_iso_dates(self):
        builder = self.builder(period="custom", custom_start="2024-02-01", custom_end="2024-04-30")
        builder._parse_date_range()

        self.assertEqual(builder.start_date, date(2024, 2, 1))
        self.assertEqual(builder.end_date, date(2024, 4, 30))
        self.assertEqual(builder.start_year, 2024)

    def test_invalid_custom_dates_fall_back_to_all_time(self):
        builder = self.builder(period="custom", custom_start="not-a-date", custom_end="2024-04-30")
        builder._parse_date_range()

        self.assertEqual(builder.period, "all")
        self.assertIsNone(builder.start_date)
        self.assertIsNone(builder.end_date)

    def test_custom_period_without_dates_falls_back_to_all_time(self):
        builder = self.builder(period="custom")
        builder._parse_date_range()

        self.assertEqual(builder.period, "all")

    def test_unknown_period_falls_back_to_all_time(self):
        builder = self.builder(period="fortnight")
        builder._parse_date_range()

        self.assertEqual(builder.period, "all")

    def test_filter_data_exposes_dates_only_for_custom_periods(self):
        custom = self.builder(period="custom", custom_start="2024-02-01", custom_end="2024-04-30")
        custom._parse_date_range()
        self.assertEqual(custom._get_filter_data()["start_date"], "2024-02-01")

        month = self.builder(period="month")
        month._parse_date_range()
        self.assertEqual(month._get_filter_data()["start_date"], "")
        self.assertEqual(month._get_filter_data()["selected_period"], "month")


class AnalyticsEarliestDataYearTest(BuilderTestBase):
    def earliest(self, practice=None):
        builder = AnalyticsDashboardBuilder(self.make_request(practice))
        return builder._get_earliest_data_year()

    def test_falls_back_to_the_current_year_without_data(self):
        self.assertEqual(self.earliest(), date.today().year)

    def test_takes_the_minimum_across_invoices_expenses_and_withdrawals(self):
        self.make_invoice(invoice_date=date(2021, 6, 1))
        CompanyExpense.objects.create(
            practice=self.practice,
            amount=Decimal("10"),
            date=date(2019, 6, 1),
            category="other",
            description="x",
        )
        CompanyWithdrawal.objects.create(
            practice=self.practice,
            amount=Decimal("10"),
            date=date(2023, 6, 1),
            category="withdrawal",
        )

        self.assertEqual(self.earliest(), 2019)

    def test_other_practices_data_does_not_move_the_start_year(self):
        other = Practice.objects.create(name="Other", slug="rb-other")
        CompanyExpense.objects.create(
            practice=other,
            amount=Decimal("10"),
            date=date(2005, 6, 1),
            category="other",
            description="x",
        )
        self.make_invoice(invoice_date=date(2021, 6, 1))

        self.assertEqual(self.earliest(), 2021)


class AnalyticsSeasonalityTest(BuilderTestBase):
    """_get_seasonality_from_capacity reshapes capacity trends — a pure function."""

    def seasonality(self, trends):
        return AnalyticsDashboardBuilder(self.make_request())._get_seasonality_from_capacity(trends)

    @staticmethod
    def trend(year, month, booked, capacity=100.0, pct=50):
        return {
            "year": year,
            "month_num": month,
            "booked_hours": booked,
            "capacity_hours": capacity,
            "capacity_percentage": pct,
        }

    def test_always_returns_twelve_months_january_first(self):
        result = self.seasonality([])

        self.assertEqual(len(result), 12)
        self.assertEqual([r["month_num"] for r in result], list(range(1, 13)))

    def test_months_without_bookings_report_zero_years(self):
        result = self.seasonality([self.trend(2025, 3, booked=10.0)])

        march = result[2]
        january = result[0]
        self.assertEqual(march["years_count"], 1)
        self.assertEqual(january["years_count"], 0)
        self.assertEqual(january["avg_capacity_pct"], 0)

    def test_averages_across_years_for_the_same_month(self):
        result = self.seasonality(
            [
                self.trend(2024, 3, booked=10.0, pct=40),
                self.trend(2025, 3, booked=20.0, pct=60),
            ]
        )

        march = result[2]
        self.assertEqual(march["years_count"], 2)
        self.assertEqual(march["avg_booked_hours"], 15.0)
        self.assertEqual(march["avg_capacity_pct"], 50)

    def test_zero_booked_months_are_excluded_from_the_average(self):
        """A vacation month must not drag the seasonal average down."""
        result = self.seasonality(
            [
                self.trend(2024, 3, booked=0.0, pct=0),
                self.trend(2025, 3, booked=20.0, pct=60),
            ]
        )

        march = result[2]
        self.assertEqual(march["years_count"], 1)
        self.assertEqual(march["avg_booked_hours"], 20.0)
        self.assertEqual(march["avg_capacity_pct"], 60)


class AnalyticsCumulativeYearDataTest(BuilderTestBase):
    def cumulative(self, trends):
        return AnalyticsDashboardBuilder(self.make_request())._get_cumulative_year_data(trends)

    @staticmethod
    def trend(year, month, booked):
        return {
            "year": year,
            "month_num": month,
            "booked_hours": booked,
            "capacity_hours": 100.0,
            "capacity_percentage": 50,
        }

    def test_empty_input_yields_an_empty_dict(self):
        self.assertEqual(self.cumulative([]), {})

    def test_each_year_becomes_twelve_slots_with_none_for_missing_months(self):
        result = self.cumulative([self.trend(2025, 3, 10.0)])

        series = result["datasets"]["2025"]
        self.assertEqual(len(series), 12)
        self.assertEqual(series[2], 10.0)
        self.assertIsNone(series[0])

    def test_keeps_only_the_last_four_years(self):
        trends = [self.trend(year, 3, 10.0) for year in range(2019, 2027)]

        result = self.cumulative(trends)

        self.assertEqual(result["years"], [2023, 2024, 2025, 2026])

    def test_average_ignores_missing_months(self):
        result = self.cumulative(
            [
                self.trend(2024, 3, 10.0),
                self.trend(2025, 3, 20.0),
                self.trend(2025, 4, 8.0),
            ]
        )

        self.assertEqual(result["average"][2], 15.0)  # March: both years
        self.assertEqual(result["average"][3], 8.0)  # April: only 2025
        self.assertIsNone(result["average"][0])  # January: neither

    def test_zero_booked_months_are_not_recorded(self):
        result = self.cumulative([self.trend(2025, 3, 0.0), self.trend(2025, 4, 5.0)])

        self.assertIsNone(result["datasets"]["2025"][2])
        self.assertEqual(result["datasets"]["2025"][3], 5.0)


class AnalyticsTimeOffTest(BuilderTestBase):
    def builder(self, **kwargs):
        b = AnalyticsDashboardBuilder(self.make_request(), **kwargs)
        b._parse_date_range()
        return b

    def test_timeoff_by_type_clamps_periods_to_the_year(self):
        TimeOff.objects.create(
            start_date=date(YEAR - 1, 12, 28),
            end_date=date(YEAR, 1, 6),
            title="Weihnachten",
            type="vacation",
        )

        breakdown = self.builder()._get_timeoff_by_type_for_year(YEAR)

        # Only the January portion counts, and only its working days.
        self.assertGreater(breakdown["vacation"], 0)
        self.assertLessEqual(breakdown["vacation"], 5)

    def test_timeoff_types_are_tracked_separately(self):
        TimeOff.objects.create(
            start_date=date(YEAR, 3, 2), end_date=date(YEAR, 3, 3), title="Urlaub", type="vacation"
        )
        TimeOff.objects.create(
            start_date=date(YEAR, 4, 13),
            end_date=date(YEAR, 4, 14),
            title="Fortbildung",
            type="training",
        )

        breakdown = self.builder()._get_timeoff_by_type_for_year(YEAR)

        self.assertEqual(breakdown["vacation"], 2)
        self.assertEqual(breakdown["training"], 2)

    def test_yearly_breakdown_is_newest_first_and_derives_weeks(self):
        TimeOff.objects.create(
            start_date=date(2024, 3, 4), end_date=date(2024, 3, 8), title="Urlaub", type="vacation"
        )
        TimeOff.objects.create(
            start_date=date(2025, 3, 3), end_date=date(2025, 3, 7), title="Urlaub", type="vacation"
        )

        rows = self.builder()._get_yearly_timeoff_breakdown()

        self.assertEqual([r["year"] for r in rows], [2025, 2024])
        self.assertEqual(rows[0]["total_weeks"], round(rows[0]["workdays"] / 5, 1))

    def test_month_period_label_names_the_month(self):
        builder = self.builder(period="month")

        self.assertEqual(builder._generate_timeoff_label(), builder.start_date.strftime("%B %Y"))

    def test_quarter_period_label_is_a_quarter(self):
        builder = self.builder(period="quarter")

        self.assertRegex(builder._generate_timeoff_label(), r"^Q[1-4] \d{4}$")

    def test_full_calendar_year_custom_range_collapses_to_the_year(self):
        builder = self.builder(period="custom", custom_start="2024-01-15", custom_end="2024-12-20")

        self.assertEqual(builder._generate_timeoff_label(), "2024")
