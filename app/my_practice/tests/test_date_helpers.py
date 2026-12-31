"""Tests for date helper utilities."""

from datetime import date
from unittest.mock import patch

from django.test import TestCase

from my_practice.utils import DateRangeHelper
from my_practice.utils.date_helpers import checklist_period_start


class TestDateRangeHelper(TestCase):
    """Test suite for DateRangeHelper class."""

    def test_get_year_range_from_date(self):
        """Test get_year_range returns correct tuple for given date."""
        test_date = date(2024, 6, 15)
        start, end = DateRangeHelper.get_year_range(test_date)

        self.assertEqual(start, date(2024, 1, 1))
        self.assertEqual(end, date(2024, 12, 31))

    def test_get_year_range_edge_cases(self):
        """Test get_year_range on first and last day of year."""
        # First day
        start, end = DateRangeHelper.get_year_range(date(2024, 1, 1))
        self.assertEqual(start, date(2024, 1, 1))
        self.assertEqual(end, date(2024, 12, 31))

        # Last day
        start, end = DateRangeHelper.get_year_range(date(2024, 12, 31))
        self.assertEqual(start, date(2024, 1, 1))
        self.assertEqual(end, date(2024, 12, 31))

    def test_get_month_range_regular_month(self):
        """Test get_month_range for regular 30-day month."""
        test_date = date(2024, 6, 15)
        start, end = DateRangeHelper.get_month_range(test_date)

        self.assertEqual(start, date(2024, 6, 1))
        self.assertEqual(end, date(2024, 6, 30))

    def test_get_month_range_31_day_month(self):
        """Test get_month_range for 31-day month."""
        test_date = date(2024, 1, 15)
        start, end = DateRangeHelper.get_month_range(test_date)

        self.assertEqual(start, date(2024, 1, 1))
        self.assertEqual(end, date(2024, 1, 31))

    def test_get_month_range_february_leap_year(self):
        """Test get_month_range for February in leap year."""
        test_date = date(2024, 2, 15)
        start, end = DateRangeHelper.get_month_range(test_date)

        self.assertEqual(start, date(2024, 2, 1))
        self.assertEqual(end, date(2024, 2, 29))

    def test_get_month_range_february_non_leap_year(self):
        """Test get_month_range for February in non-leap year."""
        test_date = date(2023, 2, 15)
        start, end = DateRangeHelper.get_month_range(test_date)

        self.assertEqual(start, date(2023, 2, 1))
        self.assertEqual(end, date(2023, 2, 28))

    def test_get_last_of_month(self):
        """Test get_last_of_month returns last day of month."""
        test_cases = [
            (date(2024, 6, 15), date(2024, 6, 30)),
            (date(2024, 1, 1), date(2024, 1, 31)),
            (date(2024, 2, 10), date(2024, 2, 29)),  # Leap year
            (date(2023, 2, 10), date(2023, 2, 28)),  # Non-leap year
        ]

        for input_date, expected in test_cases:
            result = DateRangeHelper.get_last_of_month(input_date)
            self.assertEqual(result, expected, f"Failed for {input_date}")

    def test_add_months_positive(self):
        """Test add_months with positive month offset."""
        start_date = date(2024, 1, 15)

        # Add 1 month
        result = DateRangeHelper.add_months(start_date, 1)
        self.assertEqual(result, date(2024, 2, 15))

        # Add 6 months
        result = DateRangeHelper.add_months(start_date, 6)
        self.assertEqual(result, date(2024, 7, 15))

        # Add 12 months (cross year)
        result = DateRangeHelper.add_months(start_date, 12)
        self.assertEqual(result, date(2025, 1, 15))

    def test_add_months_negative(self):
        """Test add_months with negative month offset."""
        start_date = date(2024, 6, 15)

        # Subtract 1 month
        result = DateRangeHelper.add_months(start_date, -1)
        self.assertEqual(result, date(2024, 5, 15))

        # Subtract 6 months
        result = DateRangeHelper.add_months(start_date, -6)
        self.assertEqual(result, date(2023, 12, 15))

    def test_add_months_edge_case_end_of_month(self):
        """Test add_months handles end-of-month edge cases."""
        # January 31 + 1 month = February 29 (leap year)
        result = DateRangeHelper.add_months(date(2024, 1, 31), 1)
        self.assertEqual(result, date(2024, 2, 29))

        # January 31 + 1 month = February 28 (non-leap year)
        result = DateRangeHelper.add_months(date(2023, 1, 31), 1)
        self.assertEqual(result, date(2023, 2, 28))

    def test_format_month_year_long(self):
        """Test format_month_year with long format."""
        test_date = date(2024, 6, 15)

        result = DateRangeHelper.format_month_year(test_date, short=False)

        # Depends on locale, but should contain month name and year
        self.assertIn("2024", result)
        # Should be longer format (e.g., "June 2024" or "Juni 2024")

    def test_format_month_year_short(self):
        """Test format_month_year with short format."""
        test_date = date(2024, 6, 15)

        result = DateRangeHelper.format_month_year(test_date, short=True)

        # Should be short format (e.g., "Jun 24")
        self.assertIn("Jun", result)
        self.assertIn("24", result)

    def test_count_working_days_single_week(self):
        """Test count_working_days for a single week."""
        # Monday to Friday (5 working days)
        start = date(2025, 11, 17)  # Monday
        end = date(2025, 11, 21)  # Friday

        result = DateRangeHelper.count_working_days(start, end)
        self.assertEqual(result, 5)

    def test_count_working_days_with_weekend(self):
        """Test count_working_days spanning a weekend."""
        # Friday to Monday (2 working days: Fri + Mon)
        start = date(2025, 11, 14)  # Friday
        end = date(2025, 11, 17)  # Monday

        result = DateRangeHelper.count_working_days(start, end)
        self.assertEqual(result, 2)

    def test_count_working_days_weekend_only(self):
        """Test count_working_days for weekend days only."""
        # Saturday to Sunday (0 working days)
        start = date(2025, 11, 15)  # Saturday
        end = date(2025, 11, 16)  # Sunday

        result = DateRangeHelper.count_working_days(start, end)
        self.assertEqual(result, 0)

    def test_count_working_days_single_day_weekday(self):
        """Test count_working_days for single weekday."""
        # Single Monday
        start = date(2025, 11, 17)  # Monday
        end = date(2025, 11, 17)  # Same Monday

        result = DateRangeHelper.count_working_days(start, end)
        self.assertEqual(result, 1)

    def test_count_working_days_single_day_weekend(self):
        """Test count_working_days for single weekend day."""
        # Single Saturday
        start = date(2025, 11, 15)  # Saturday
        end = date(2025, 11, 15)  # Same Saturday

        result = DateRangeHelper.count_working_days(start, end)
        self.assertEqual(result, 0)

    def test_count_working_days_full_month(self):
        """Test count_working_days for full month."""
        # November 2025: 30 days total, 21 working days (Mon-Fri)
        start = date(2025, 11, 1)
        end = date(2025, 11, 30)

        result = DateRangeHelper.count_working_days(start, end)
        self.assertEqual(result, 20)  # Nov 2025 has 20 weekdays

    def test_count_working_days_with_holidays_span(self):
        """Test count_working_days for end-of-year period."""
        # Dec 23-31, 2025: 9 total days, 7 working days
        start = date(2025, 12, 23)  # Tuesday
        end = date(2025, 12, 31)  # Wednesday

        result = DateRangeHelper.count_working_days(start, end)
        self.assertEqual(result, 7)  # Tue-Fri + Mon-Wed

    def test_get_quarter_range_all_quarters(self):
        """Test get_quarter_range boundaries for all four quarters."""
        self.assertEqual(
            DateRangeHelper.get_quarter_range(2026, 1), (date(2026, 1, 1), date(2026, 3, 31))
        )
        self.assertEqual(
            DateRangeHelper.get_quarter_range(2026, 2), (date(2026, 4, 1), date(2026, 6, 30))
        )
        self.assertEqual(
            DateRangeHelper.get_quarter_range(2026, 3), (date(2026, 7, 1), date(2026, 9, 30))
        )
        self.assertEqual(
            DateRangeHelper.get_quarter_range(2026, 4), (date(2026, 10, 1), date(2026, 12, 31))
        )

    def test_get_quarter_range_invalid_quarter(self):
        """Test get_quarter_range rejects quarters outside 1-4."""
        with self.assertRaises(ValueError):
            DateRangeHelper.get_quarter_range(2026, 0)
        with self.assertRaises(ValueError):
            DateRangeHelper.get_quarter_range(2026, 5)

    def test_get_quarter_for_date(self):
        """Test get_quarter_for_date returns quarter number and boundaries."""
        q, start, end = DateRangeHelper.get_quarter_for_date(date(2026, 7, 2))
        self.assertEqual(q, 3)
        self.assertEqual(start, date(2026, 7, 1))
        self.assertEqual(end, date(2026, 9, 30))

        # First and last day of a quarter belong to that quarter
        self.assertEqual(DateRangeHelper.get_quarter_for_date(date(2026, 1, 1))[0], 1)
        self.assertEqual(DateRangeHelper.get_quarter_for_date(date(2026, 12, 31))[0], 4)

    # Note: The following methods are not yet implemented in DateRangeHelper
    # They can be added in the future if needed:
    # - is_same_month()
    # - is_same_year()
    # - datetime_to_date()


class TimezoneLocaldateBoundaryTest(TestCase):
    """Regression: date.today()/timezone.now().date() read the OS clock's UTC date,
    ignoring Django's TIME_ZONE ("Europe/Berlin") — wrong near UTC midnight, when
    Berlin has already rolled over to the next day. timezone.localdate() is correct."""


class ChecklistPeriodStartTests(TestCase):
    """The key a checklist completion is stored under: the first day of its period."""

    def test_weekly_starts_on_monday(self):
        # Wednesday 2026-11-18 -> Monday 2026-11-16; a Monday and a Sunday of the same week
        self.assertEqual(checklist_period_start("weekly", date(2026, 11, 18)), date(2026, 11, 16))
        self.assertEqual(checklist_period_start("weekly", date(2026, 11, 16)), date(2026, 11, 16))
        self.assertEqual(checklist_period_start("weekly", date(2026, 11, 22)), date(2026, 11, 16))

    def test_monthly_starts_on_the_first(self):
        self.assertEqual(checklist_period_start("monthly", date(2026, 11, 30)), date(2026, 11, 1))

    def test_quarterly_starts_on_the_first_of_the_quarter(self):
        for day, start in (
            (date(2026, 1, 31), date(2026, 1, 1)),
            (date(2026, 3, 31), date(2026, 1, 1)),
            (date(2026, 4, 1), date(2026, 4, 1)),
            (date(2026, 11, 16), date(2026, 10, 1)),
            (date(2026, 12, 31), date(2026, 10, 1)),
        ):
            self.assertEqual(checklist_period_start("quarterly", day), start, day)

    def test_anything_else_is_annual(self):
        self.assertEqual(checklist_period_start("annual", date(2026, 11, 16)), date(2026, 1, 1))
        self.assertEqual(checklist_period_start("whatever", date(2026, 11, 16)), date(2026, 1, 1))

    def test_defaults_to_today(self):
        with patch(
            "my_practice.utils.date_helpers.timezone.localdate", return_value=date(2026, 5, 20)
        ):
            self.assertEqual(checklist_period_start("monthly"), date(2026, 5, 1))


class MonthSeriesTests(TestCase):
    """complete_month_range and iter_months: the shared frame of every monthly trend."""

    @patch("my_practice.utils.date_helpers.timezone.localdate", return_value=date(2026, 5, 14))
    def test_range_ends_with_the_last_complete_month(self, _today):
        self.assertEqual(
            DateRangeHelper.complete_month_range(2025),
            (date(2025, 1, 1), date(2026, 4, 30)),
        )
        # An end inside the current month is cut back too; an earlier one stays.
        self.assertEqual(
            DateRangeHelper.complete_month_range(2025, end_date=date(2026, 5, 10))[1],
            date(2026, 4, 30),
        )
        self.assertEqual(
            DateRangeHelper.complete_month_range(2025, end_date=date(2026, 2, 28))[1],
            date(2026, 2, 28),
        )
        self.assertEqual(
            DateRangeHelper.complete_month_range(start_date=date(2026, 3, 1))[0],
            date(2026, 3, 1),
        )

    @patch("my_practice.utils.date_helpers.timezone.localdate", return_value=date(2026, 5, 14))
    def test_a_range_inside_months_covers_them_whole(self, _today):
        """Or the first month is half empty, and one ending early in a month drops it."""
        bounds = DateRangeHelper.complete_month_range(
            start_date=date(2026, 1, 20), end_date=date(2026, 3, 10)
        )
        self.assertEqual(bounds, (date(2026, 1, 1), date(2026, 3, 31)))
        self.assertEqual(len(list(DateRangeHelper.iter_months(*bounds))), 3)

    def test_iter_months_steps_one_month_up_to_the_end(self):
        self.assertEqual(
            list(DateRangeHelper.iter_months(date(2025, 11, 1), date(2026, 2, 28))),
            [date(2025, 11, 1), date(2025, 12, 1), date(2026, 1, 1), date(2026, 2, 1)],
        )
        self.assertEqual(list(DateRangeHelper.iter_months(date(2026, 3, 1), date(2026, 2, 1))), [])
