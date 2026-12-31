"""
Date range utility functions.
Centralized logic for date calculations and range handling.
"""

import calendar
from collections.abc import Iterator
from datetime import date, timedelta

from dateutil.relativedelta import relativedelta
from django.utils import timezone


class DateRangeHelper:
    """
    Consistent date range calculations throughout the application.

    Provides helper methods for common date operations like getting
    month ranges, year ranges, and calculating date offsets.
    """

    @staticmethod
    def get_year_range(year_date: date | int) -> tuple[date, date]:
        """
        Get start and end dates for a year.

        Args:
            year_date: date object or int year

        Returns:
            tuple: (year_start, year_end) as date objects

        Example:
            >>> DateRangeHelper.get_year_range(2025)
            (date(2025, 1, 1), date(2025, 12, 31))
            >>> DateRangeHelper.get_year_range(date(2025, 6, 15))
            (date(2025, 1, 1), date(2025, 12, 31))
        """
        year = year_date if isinstance(year_date, int) else year_date.year

        year_start = date(year, 1, 1)
        year_end = date(year, 12, 31)
        return year_start, year_end

    @staticmethod
    def get_month_range(month_date: date) -> tuple[date, date]:
        """
        Get start and end dates for a month.

        Args:
            month_date: date object (any day in the month)

        Returns:
            tuple: (month_start, month_end) as date objects

        Example:
            >>> DateRangeHelper.get_month_range(date(2025, 2, 15))
            (date(2025, 2, 1), date(2025, 2, 28))
            >>> DateRangeHelper.get_month_range(date(2024, 2, 15))  # Leap year
            (date(2024, 2, 1), date(2024, 2, 29))
        """
        month_start = month_date.replace(day=1)
        last_day = calendar.monthrange(month_date.year, month_date.month)[1]
        month_end = date(month_date.year, month_date.month, last_day)
        return month_start, month_end

    @staticmethod
    def get_last_of_month(month_date: date) -> date:
        """
        Get the last day of the month for a given date.

        Args:
            month_date: date object

        Returns:
            date: Last day of the month

        Example:
            >>> DateRangeHelper.get_last_of_month(date(2025, 2, 15))
            date(2025, 2, 28)
        """
        last_day = calendar.monthrange(month_date.year, month_date.month)[1]
        return date(month_date.year, month_date.month, last_day)

    @staticmethod
    def complete_month_range(
        start_year: int = 2020, end_date: date | None = None, start_date: date | None = None
    ) -> tuple[date, date]:
        """Bounds of a monthly trend series: whole months, the last one complete.

        The current month is cut off even when ``end_date`` lies inside it, so the
        last data point isn't anomalously low (two working days are not a month).
        A bound inside another month is moved out to that month's edge for the same
        reason: every point stands for a full month. Without ``start_date`` the series
        starts on 1 January of ``start_year``.
        """
        last_complete = timezone.localdate().replace(day=1) - timedelta(days=1)
        if end_date is None or end_date > last_complete:
            end_date = last_complete
        start_date = start_date or date(start_year, 1, 1)
        return start_date.replace(day=1), DateRangeHelper.get_last_of_month(end_date)

    @staticmethod
    def iter_months(start_date: date, end_date: date) -> Iterator[date]:
        """``start_date`` and the same day of each following month up to ``end_date``."""
        current = start_date
        while current <= end_date:
            yield current
            current = DateRangeHelper.add_months(current, 1)

    @staticmethod
    def add_months(start_date: date, months: int) -> date:
        """
        Add or subtract months from a date.

        Args:
            start_date: date object
            months: int (positive to add, negative to subtract)

        Returns:
            date: New date with months added/subtracted

        Example:
            >>> DateRangeHelper.add_months(date(2025, 1, 15), 2)
            date(2025, 3, 15)
            >>> DateRangeHelper.add_months(date(2025, 3, 15), -1)
            date(2025, 2, 15)
        """
        return start_date + relativedelta(months=months)

    @staticmethod
    def format_month_year(month_date: date, short: bool = False) -> str:
        """
        Format a date as month-year string.

        Args:
            month_date: date object
            short: bool, if True use short format (Feb 25), otherwise long (February 2025)

        Returns:
            str: Formatted month-year string

        Example:
            >>> DateRangeHelper.format_month_year(date(2025, 2, 15))
            'February 2025'
            >>> DateRangeHelper.format_month_year(date(2025, 2, 15), short=True)
            'Feb 25'
        """
        if short:
            return month_date.strftime("%b %y")
        return month_date.strftime("%B %Y")

    @staticmethod
    def get_quarter_range(year: int, quarter: int) -> tuple[date, date]:
        """
        Get start and end dates for a calendar quarter.

        Args:
            year: int year
            quarter: int quarter (1-4)

        Returns:
            tuple: (quarter_start, quarter_end) as date objects

        Example:
            >>> DateRangeHelper.get_quarter_range(2026, 1)
            (date(2026, 1, 1), date(2026, 3, 31))
            >>> DateRangeHelper.get_quarter_range(2026, 2)
            (date(2026, 4, 1), date(2026, 6, 30))
        """
        if not 1 <= quarter <= 4:
            raise ValueError(f"quarter must be 1-4, got {quarter}")
        start_month = (quarter - 1) * 3 + 1
        end_month = start_month + 2
        start = date(year, start_month, 1)
        end = date(year, end_month, calendar.monthrange(year, end_month)[1])
        return start, end

    @staticmethod
    def get_quarter_for_date(target_date: date) -> tuple[int, date, date]:
        """
        Get the quarter number and boundaries for the quarter containing a date.

        Args:
            target_date: date object

        Returns:
            tuple: (quarter_number, quarter_start, quarter_end)

        Example:
            >>> DateRangeHelper.get_quarter_for_date(date(2026, 7, 2))
            (3, date(2026, 7, 1), date(2026, 9, 30))
        """
        quarter = (target_date.month - 1) // 3 + 1
        start, end = DateRangeHelper.get_quarter_range(target_date.year, quarter)
        return quarter, start, end

    @staticmethod
    def count_working_days(
        start_date: date,
        end_date: date,
        holidays: frozenset[date] | set[date] = frozenset(),
    ) -> int:
        """
        Count working days (Monday-Friday, excluding holidays) between two dates (inclusive).

        Args:
            start_date: Start date
            end_date: End date (inclusive)
            holidays: Optional set of dates to exclude (e.g. public holidays).
                      Defaults to empty — i.e. only weekends are excluded.

        Returns:
            int: Number of working days in the period

        Example:
            >>> # Week with weekend
            >>> DateRangeHelper.count_working_days(
            ...     date(2025, 11, 1), date(2025, 11, 7)
            ... )
            5
            >>> # Single day (Friday)
            >>> DateRangeHelper.count_working_days(
            ...     date(2025, 11, 14), date(2025, 11, 14)
            ... )
            1
            >>> # Weekend only
            >>> DateRangeHelper.count_working_days(
            ...     date(2025, 11, 1), date(2025, 11, 2)
            ... )
            0
        """
        from datetime import timedelta

        current = start_date
        working_days = 0

        while current <= end_date:
            if current.weekday() < 5 and current not in holidays:  # Mon-Fri, not a holiday
                working_days += 1
            current += timedelta(days=1)

        return working_days


def checklist_period_start(checklist_type: str, today: date | None = None) -> date:
    """First day of the current period of an operational checklist.

    "weekly" starts on Monday, "monthly" and "quarterly" on the first day of the
    month or calendar quarter; anything else is the annual checklist. The date is
    the key a completion is stored under, so the dashboard and the checklist views
    have to agree on it.
    """
    today = today or timezone.localdate()
    if checklist_type == "weekly":
        return today - timedelta(days=today.weekday())
    if checklist_type == "monthly":
        return date(today.year, today.month, 1)
    if checklist_type == "quarterly":
        return date(today.year, ((today.month - 1) // 3) * 3 + 1, 1)
    return date(today.year, 1, 1)
