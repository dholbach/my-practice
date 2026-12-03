"""Guardrails for the numbered patterns that were rules in CLAUDE.md only.

Each exists because the bug it prevents is invisible in review (see M-PAT-01 …
M-PAT-09 in docs/guides/CODEBASE_STANDARDS.md). These read source as text, so they
catch the spelled-out form of a violation, not one built dynamically.

- M-PAT-02: a date-filtered invoice figure goes through ``RevenueCalculator``,
- M-PAT-03: a Chart.js chart is made by ``MPChart`` (``charts.js``), nowhere else,
- M-PAT-04: no ``<style>`` block in a page template (PDF templates are exempt),
- M-PAT-05: working days are counted with ``DateRangeHelper``, never ``days * 5/7``.
"""

import re
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

from .test_helpers import PDF_TEMPLATES

BASE = Path(settings.BASE_DIR)
APP = BASE / "my_practice"
TEMPLATES = BASE / "templates"
JS = BASE / "static" / "js"

INVOICE_DATE_FILTER = re.compile(r"invoice_date__(?:year|month)")
CHART_CONSTRUCTOR = re.compile(r"\bnew\s+Chart\s*\(")
STYLE_BLOCK = re.compile(r"<style\b", re.IGNORECASE)
FIVE_SEVENTHS = re.compile(r"\*\s*5\s*/\s*7\b|\b5\s*/\s*7\s*\*")

# Where an ``invoice_date__year``/``__month`` lookup may be written by hand, as the
# number of occurrences, and why. ``revenue_helpers.py`` is the calculator itself.
# Shrink this list, never grow it.
INVOICE_DATE_FILTER_ALLOWED = {
    "utils/revenue_helpers.py": 7,
    # Archive download by invoice-date year regardless of status (not revenue).
    "views/api_views.py": 1,
    # The monthly billing overview groups billed work by invoice month on purpose
    # (its docstring explains why); revenue figures there use RevenueCalculator.
    "views/billing_views.py": 6,
    # A count of invoices per practice next to RevenueCalculator's revenue figure.
    "utils/dashboard_context_builder.py": 1,
}

# Templates that may carry a ``<style>`` block: PDF renderers do not load our CSS.
# Anything else belongs in tailwind.css (``@layer components``).
STYLE_BLOCK_ALLOWED = PDF_TEMPLATES


def _python_sources():
    for path in sorted(APP.rglob("*.py")):
        parts = path.relative_to(APP).parts
        if "tests" not in parts and "migrations" not in parts:
            yield path.relative_to(APP).as_posix(), path.read_text(encoding="utf-8")


class RevenueGoesThroughCalculatorTests(SimpleTestCase):
    """M-PAT-02: a hand-built ``invoice_date__year`` filter forgets the status and
    cancelled-invoice rules that ``RevenueCalculator`` applies, so a figure drifts
    from the dashboard's."""

    def test_invoice_date_lookups_only_where_listed(self):
        found = {
            name: len(INVOICE_DATE_FILTER.findall(text))
            for name, text in _python_sources()
            if INVOICE_DATE_FILTER.search(text)
        }
        self.assertEqual(
            found,
            INVOICE_DATE_FILTER_ALLOWED,
            "Date-filtered invoice figures go through RevenueCalculator (M-PAT-02). "
            "If a lookup really is not revenue, list it in INVOICE_DATE_FILTER_ALLOWED "
            "with the reason; shrink the list, never grow it.",
        )


class ChartsGoThroughMPChartTests(SimpleTestCase):
    """M-PAT-03: ``MPChart`` sets the theme colours, fixed-height wrapper handling and
    teardown. A chart built with ``new Chart`` elsewhere ignores dark mode."""

    def test_only_charts_js_constructs_a_chart(self):
        offenders = [
            path.name
            for path in sorted(JS.glob("*.js"))
            if path.name not in {"charts.js", "chart.umd.min.js"}
            and not path.name.endswith(".test.js")
            and CHART_CONSTRUCTOR.search(path.read_text(encoding="utf-8"))
        ]
        offenders.extend(name for name, text in _templates() if CHART_CONSTRUCTOR.search(text))
        self.assertEqual(offenders, [], "Use MPChart (static/js/charts.js), not new Chart().")


def _templates():
    for path in sorted(TEMPLATES.rglob("*.html")):
        yield path.relative_to(TEMPLATES).as_posix(), path.read_text(encoding="utf-8")


class NoStyleBlocksTests(SimpleTestCase):
    """M-PAT-04: page CSS lives in ``tailwind.css``. A ``<style>`` block also needs a
    CSP nonce or style-src ``'unsafe-inline'``."""

    def test_style_blocks_only_in_pdf_templates(self):
        found = {name for name, text in _templates() if STYLE_BLOCK.search(text)}
        self.assertEqual(
            sorted(found - STYLE_BLOCK_ALLOWED),
            [],
            "Move this CSS into app/static/css/tailwind.css (@layer components).",
        )
        self.assertEqual(
            sorted(STYLE_BLOCK_ALLOWED - found),
            [],
            "These entries are stale; remove them from STYLE_BLOCK_ALLOWED.",
        )


class WorkingDaysAreCountedTests(SimpleTestCase):
    """M-PAT-05: ``days * 5/7`` ignores holidays and where the range starts."""

    def test_no_five_sevenths_arithmetic(self):
        offenders = [name for name, text in _python_sources() if FIVE_SEVENTHS.search(text)]
        self.assertEqual(offenders, [], "Use DateRangeHelper.count_working_days (M-PAT-05).")

    def test_the_check_sees_the_shortcut(self):
        self.assertTrue(FIVE_SEVENTHS.search("round(days * 5 / 7)"))
        self.assertTrue(FIVE_SEVENTHS.search("days*5/7"))
        self.assertFalse(FIVE_SEVENTHS.search("version = 5 / 70"))


class PdfTemplateListTests(SimpleTestCase):
    """PDF_TEMPLATES (the UI guardrails' shared exemption) names every *_pdf.html."""

    def test_list_matches_the_pdf_templates_on_disk(self):
        on_disk = {
            str(path.relative_to(BASE / "templates"))
            for path in (BASE / "templates").rglob("*_pdf.html")
        }
        self.assertEqual(set(PDF_TEMPLATES), on_disk)
