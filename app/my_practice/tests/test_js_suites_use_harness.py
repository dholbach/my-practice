"""Every ``*.test.js`` suite runs on ``static/js/test_harness.js``.

Nine suites used to carry their own ``test()``, assertions and failure count, each
ending in its own ``process.exit``. Two of them knew that a promise which never
settles lets node exit 0 with the remaining tests skipped; the rest did not. The
harness counts a suite as failed until ``done()`` runs, so one runner gets that
right for all of them.

A suite may still keep a helper of its own (a fixture, a queue of async tests, a
one-off assertion), but not a failure count or an exit. ``KNOWN_OWN_RUNNERS`` is a
ratchet like the other guardrails: shrink it, never grow it to make a new suite pass.
"""

import re
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

JS_DIR = Path(settings.BASE_DIR) / "static" / "js"

# Suites that still run themselves.
KNOWN_OWN_RUNNERS: set[str] = set()

REQUIRES_HARNESS = re.compile(r"require\(\s*['\"]\./test_harness\.js['\"]\s*\)")
OWN_RUNNER = re.compile(r"\blet\s+failures\b|\bprocess\.exit(Code)?\b")


class JsSuitesUseHarnessTests(SimpleTestCase):
    def test_every_suite_runs_on_the_harness(self):
        suites = sorted(JS_DIR.glob("*.test.js"))
        self.assertTrue(suites, "no *.test.js suites found")
        own = {
            path.name
            for path in suites
            if not REQUIRES_HARNESS.search(text := path.read_text()) or OWN_RUNNER.search(text)
        }
        self.assertEqual(
            own - KNOWN_OWN_RUNNERS,
            set(),
            "Use test()/check() and done() from test_harness.js instead of a runner of your own.",
        )
        self.assertEqual(
            KNOWN_OWN_RUNNERS - own,
            set(),
            "These suites use the harness now: remove them from KNOWN_OWN_RUNNERS.",
        )
