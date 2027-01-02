"""
TimeOff calculation utilities.

Centralized logic for calculating vacation days, workdays off, and
other time-off statistics.
"""

from collections.abc import Sequence
from datetime import date

from django.utils import timezone

from ..models import Client, TimeOff, TimeOffNotice
from .date_helpers import DateRangeHelper
from .holidays import berlin_public_holidays_between


def overlap(time_off, start_date, end_date):
    """The (start, end) of the part of ``time_off`` inside the period, or None if it misses it."""
    actual_start = max(time_off.start_date, start_date)
    actual_end = min(time_off.end_date, end_date)
    return (actual_start, actual_end) if actual_start <= actual_end else None


def merged_periods(time_offs, start_date, end_date) -> list[tuple[date, date]]:
    """The parts of ``time_offs`` inside the period as (start, end) pairs that never overlap.

    Two entries may cover the same days (a training week inside a longer leave); a day
    off is one day off, so totals are counted over these and not entry by entry.
    """
    parts = sorted(filter(None, (overlap(t, start_date, end_date) for t in time_offs)))
    merged: list[tuple[date, date]] = []
    for start, end in parts:
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def workdays_off(time_offs, start_date, end_date, holidays) -> int:
    """Workdays (Mon-Fri, minus ``holidays``) in the period covered by any of ``time_offs``."""
    return sum(
        DateRangeHelper.count_working_days(start, end, holidays)
        for start, end in merged_periods(time_offs, start_date, end_date)
    )


def workdays_by_type(entries: list[dict]) -> dict[str, int]:
    """Sum the ``period_workdays`` of ``calculate_timeoff_for_period`` entries by time-off type.

    A day covered by entries of two types counts for both, so the types can add up to
    more than ``total_workdays``.
    """
    by_type: dict[str, int] = {}
    for entry in entries:
        by_type[entry["type"]] = by_type.get(entry["type"], 0) + entry["period_workdays"]
    return by_type


def calculate_timeoff_for_year(year: int) -> dict:
    """Calculate total time-off days, weeks, and workdays for a given year."""
    return calculate_timeoff_for_period(date(year, 1, 1), date(year, 12, 31))  # type: ignore[no-any-return]


def calculate_timeoff_for_period(start_date, end_date):
    """
    Calculate total time-off days, weeks, and workdays for a specific date range.

    Handles time-off periods that span beyond the date range by only
    counting the days that actually fall within the specified range. A day covered
    by two entries counts once in the totals.

    Args:
        start_date (date): Start of the period
        end_date (date): End of the period

    Returns:
        dict: Contains:
            - total_days: int, total days off within the period
            - total_weeks: float, weeks off (rounded to 1 decimal)
            - total_workdays: int, exact workdays off (Mon–Fri only)
            - entries: list of dicts with details about each time-off period
              (including ``period_workdays``, its workdays inside the period)

    Example:
        >>> from datetime import date
        >>> result = calculate_timeoff_for_period(date(2025, 10, 1), date(2025, 12, 31))
        >>> result['total_days']
        10
    """
    from ..models import TimeOff

    # Get all timeoff that overlaps with this period
    timeoff_filtered = list(
        TimeOff.objects.filter(start_date__lte=end_date, end_date__gte=start_date)
    )

    # Build holiday set once, covering all years in the range
    _holidays = berlin_public_holidays_between(start_date.year, end_date.year)

    total_days_off = sum(
        (end - start).days + 1
        for start, end in merged_periods(timeoff_filtered, start_date, end_date)
    )
    total_workdays_off = workdays_off(timeoff_filtered, start_date, end_date, _holidays)
    entries = []

    for t in timeoff_filtered:
        period = overlap(t, start_date, end_date)
        if period is None:
            continue
        actual_start, actual_end = period
        days_in_period = (actual_end - actual_start).days + 1
        workdays_in_period = DateRangeHelper.count_working_days(actual_start, actual_end, _holidays)

        entries.append(
            {
                "title": t.title,
                "type": t.type,
                "full_start": t.start_date,
                "full_end": t.end_date,
                "full_days": t.duration_days,
                "period_start": actual_start,
                "period_end": actual_end,
                "period_days": days_in_period,
                "period_workdays": workdays_in_period,
            }
        )

    total_weeks_off = round(total_days_off / 7, 1)

    return {
        "total_days": total_days_off,
        "total_weeks": total_weeks_off,
        "total_workdays": total_workdays_off,
        "entries": entries,
    }


def record_notice(client: Client, time_offs: Sequence[TimeOff], opened_at: float | None) -> bool:
    """Note that ``client`` is being told about ``time_offs``; False if that is done already.

    ``opened_at`` (a timestamp) is when the form was opened. Whoever was told after that
    is refused: the same form was sent twice, or again after an interruption. Whoever was
    told before was shown as such and ticked on purpose. Without it everyone told counts
    as done.

    Call it in the transaction that sends the email, which undoes the record if sending
    fails. It holds the client's row until then, so a second request waits for the first.
    """
    Client.objects.select_for_update(of=("self",), no_key=True).get(pk=client.pk)
    sent_at = TimeOffNotice.objects.told([client], time_offs).get(client.pk)
    if sent_at is not None and (opened_at is None or sent_at.timestamp() >= opened_at):
        return False
    for time_off in time_offs:
        TimeOffNotice.objects.update_or_create(
            client=client,
            time_off=time_off,
            defaults={
                "start_date": time_off.start_date,
                "end_date": time_off.end_date,
                "sent_at": timezone.now(),
            },
        )
    return True
