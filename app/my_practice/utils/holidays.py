"""Berlin public holidays (with their names), shared by every working-day count.

One list: berlin_holiday_names() is the source, and berlin_public_holidays() is
its dates. Other German states or countries need this module replaced (#12).
"""

from datetime import date, timedelta


def _easter(year: int) -> date:
    """Compute Easter Sunday via the Anonymous Gregorian algorithm."""
    a = year % 19
    b = year // 100
    c = year % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    ll = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * ll) // 451
    month = (h + ll - 7 * m + 114) // 31
    day = ((h + ll - 7 * m + 114) % 31) + 1
    return date(year, month, day)


def berlin_holiday_names(year: int) -> dict[date, str]:
    """Berlin public holidays of ``year`` with their German names.

    All federal holidays observed in Berlin plus the Berlin-specific ones
    (Reformationstag since 2018, Internationaler Frauentag since 2019); not
    Heilige Drei Könige, which Berlin doesn't observe. Ostersonntag and
    Pfingstsonntag fall on Sundays anyway and are listed for completeness.
    """
    easter = _easter(year)
    names: dict[date, str] = {
        date(year, 1, 1): "Neujahr",
        easter - timedelta(days=2): "Karfreitag",
        easter: "Ostersonntag",
        easter + timedelta(days=1): "Ostermontag",
        date(year, 5, 1): "Tag der Arbeit",
        easter + timedelta(days=39): "Christi Himmelfahrt",
        easter + timedelta(days=49): "Pfingstsonntag",
        easter + timedelta(days=50): "Pfingstmontag",
        date(year, 10, 3): "Tag der Deutschen Einheit",
        date(year, 12, 25): "1. Weihnachtstag",
        date(year, 12, 26): "2. Weihnachtstag",
    }
    if year >= 2018:
        names[date(year, 10, 31)] = "Reformationstag"
    if year >= 2019:
        names[date(year, 3, 8)] = "Internationaler Frauentag"
    return names


def berlin_public_holidays(year: int) -> set[date]:
    """The dates of berlin_holiday_names(year)."""
    return set(berlin_holiday_names(year))


def berlin_public_holidays_between(start_year: int, end_year: int) -> set[date]:
    """Return the Berlin public holidays for every year in [start_year, end_year]."""
    holidays: set[date] = set()
    for year in range(start_year, end_year + 1):
        holidays |= berlin_public_holidays(year)
    return holidays
