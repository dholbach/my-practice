"""New tests build invoices and clients with the shared helpers, not by hand.

``create_test_invoice`` and ``create_test_client`` (test_helpers.py) fill the
fields a valid row needs — practice, number, rates — so a model change touches
one helper instead of hundreds of hand-built fixtures. Refactoring review 8
counted 232 ``Invoice.objects.create(`` and 264 ``Client.objects.create(`` calls
against 33 helper calls.

A ratchet, like the other guardrails: the counts may fall, never rise. When a
change brings one down, lower its ceiling here in the same commit.

What it cannot see: a fixture built through another manager method
(``bulk_create``, ``get_or_create``) or through a local wrapper function.
"""

from pathlib import Path

from django.test import SimpleTestCase

TESTS_DIR = Path(__file__).resolve().parent

# The modules that define the helpers themselves, and this one (it names the calls).
SKIPPED = {"test_helpers.py", "bases.py", Path(__file__).name}

# Hand-built calls allowed across the test suite. Lower, never raise.
CEILINGS = {
    "Invoice.objects.create(": 231,
    "Client.objects.create(": 263,
}


def _count(needle: str) -> int:
    return sum(
        path.read_text(encoding="utf-8").count(needle)
        for path in TESTS_DIR.glob("*.py")
        if path.name not in SKIPPED
    )


class FixtureRatchetTests(SimpleTestCase):
    def test_hand_built_fixtures_do_not_grow(self):
        for needle, ceiling in CEILINGS.items():
            with self.subTest(needle):
                count = _count(needle)
                self.assertLessEqual(
                    count,
                    ceiling,
                    f"{count} hand-built {needle}...) calls (ceiling {ceiling}): use "
                    "create_test_invoice / create_test_client from test_helpers.py",
                )
