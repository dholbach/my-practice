"""The per-year chart palette must reach a few years past today.

``.year-<n>`` (tailwind.css) and ``YEAR_COLORS`` (analytics_charts.js) are keyed
by calendar year. A year with no entry renders a bar with no background (CSS) or
grey (JS), which looks like missing data and only shows once that year starts.
"""

import re
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase
from django.utils import timezone

YEARS_AHEAD = 2
FIRST_YEAR = 2020

STATIC = Path(settings.BASE_DIR) / "static"


class YearPaletteTests(SimpleTestCase):
    def _needed_years(self) -> set[int]:
        return set(range(FIRST_YEAR, timezone.localdate().year + YEARS_AHEAD + 1))

    def test_css_has_a_colour_for_every_year(self):
        css = (STATIC / "css" / "tailwind.css").read_text(encoding="utf-8")
        have = {int(y) for y in re.findall(r"\.year-(20\d\d)\s*\{\s*--year-color", css)}
        self.assertEqual(sorted(self._needed_years() - have), [])

    def test_js_has_a_colour_for_every_year(self):
        js = (STATIC / "js" / "analytics_charts.js").read_text(encoding="utf-8")
        block = js.split("YEAR_COLORS = {", 1)[1].split("};", 1)[0]
        have = {int(y) for y in re.findall(r"(20\d\d):\s*\"#", block)}
        self.assertEqual(sorted(self._needed_years() - have), [])
