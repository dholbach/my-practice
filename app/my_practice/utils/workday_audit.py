"""Workday audit (P-042): the year day by day, each day classified.

Shows the practitioner which days counted as practice days, home-office days,
public holidays, time off or weekend, so the tax figures can be checked.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import TYPE_CHECKING

from .holidays import berlin_holiday_names, berlin_public_holidays
from .practice_days import timeoff_dates_for_year

if TYPE_CHECKING:
    from ..models import Practice


@dataclass
class DayAuditEntry:
    """A single row in the workday audit list."""

    day: date
    day_type: str  # "practice" | "home_office" | "holiday" | "timeoff" | "weekend"
    sessions: int  # number of sessions on this day (0 if none / non-session day)
    holiday_name: str  # non-empty only for public holidays


@dataclass
class WorkdayAuditResult:
    """Full year workday audit data."""

    year: int
    entries: list[DayAuditEntry]
    practice_days: int
    home_office_days: int
    holiday_count: int
    timeoff_days: int


class WorkdayAuditCalculator:
    """
    Build a full-year day-by-day audit list showing each weekday's classification.

    Only weekdays (Mon–Fri) are included; Sat/Sun are skipped.
    Day types:
      - "practice"     — a configured practice weekday, not holiday/timeoff
      - "home_office"  — a non-practice weekday, not holiday/timeoff
      - "holiday"      — a Berlin public holiday (any weekday)
      - "timeoff"      — within a TimeOff period (practice or HO day, not holiday)
    """

    def __init__(self, practice: "Practice", year: int) -> None:
        self.practice = practice
        self.year = year

    def _session_counts(self) -> dict[date, int]:
        """Return {date: session_count} for all non-cancelled sessions in the year."""
        from ..models import Session

        qs = Session.objects.filter(
            client__practice=self.practice,
            session_date__year=self.year,
            cancelled=False,
        ).values_list("session_date", flat=True)
        counts: dict[date, int] = {}
        for d in qs:
            counts[d] = counts.get(d, 0) + 1
        return counts

    def calculate(self) -> WorkdayAuditResult:
        """Build the audit list for the full year."""
        practice_weekdays = {
            int(d) for d in (self.practice.practice_weekdays or []) if 0 <= int(d) <= 4
        }
        holidays = berlin_public_holidays(self.year)
        holiday_names = berlin_holiday_names(self.year)
        timeoff = timeoff_dates_for_year(self.year)
        session_counts = self._session_counts()

        entries: list[DayAuditEntry] = []
        practice_days = home_office_days = holiday_count = timeoff_days = 0

        current = date(self.year, 1, 1)
        year_end = date(self.year, 12, 31)
        while current <= year_end:
            wd = current.weekday()
            if wd >= 5:  # skip weekends
                current += timedelta(days=1)
                continue

            sessions = session_counts.get(current, 0)

            if current in holidays:
                day_type = "holiday"
                holiday_count += 1
            elif current in timeoff:
                day_type = "timeoff"
                timeoff_days += 1
            elif wd in practice_weekdays:
                day_type = "practice"
                practice_days += 1
            else:
                day_type = "home_office"
                home_office_days += 1

            entries.append(
                DayAuditEntry(
                    day=current,
                    day_type=day_type,
                    sessions=sessions,
                    holiday_name=holiday_names.get(current, ""),
                )
            )
            current += timedelta(days=1)

        return WorkdayAuditResult(
            year=self.year,
            entries=entries,
            practice_days=practice_days,
            home_office_days=home_office_days,
            holiday_count=holiday_count,
            timeoff_days=timeoff_days,
        )
