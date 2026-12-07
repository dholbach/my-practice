"""Page scripts read JSON through ``MPHttp.readJson`` and report through ``MPToast``.

Review 9 (#841) found 19 ``alert()`` calls and 14 ``response.json()`` reads that
never looked at ``response.ok``: a refused request (a 400 with a reason, or a 502
HTML page) either crashed silently on the parse or was treated as success, so
the user saw nothing and the page went out of step with the server. Neither is
visible to the Django test client. ``MPHttp.readJson`` (``post_json.js``) turns a
non-2xx response into a rejection that carries the server's reason, and
``MPToast`` (``toast.js``) shows it without blocking the page.

The scan is plain text over the non-test scripts with comments stripped. The
allowlists are ratchets like the other guardrails: shrink them, never grow them
to make a new script pass.
"""

import re

from django.test import SimpleTestCase

from .test_js_csrf_single_source import _code_lines, _scripts

# The one file that may call response.json() itself.
JSON_READER = "post_json.js"

KNOWN_ALERT_CALLERS: set[str] = set()
KNOWN_BARE_JSON_READERS: set[str] = set()

ALERT_CALL = re.compile(r"(?<![\w.])(?:window\.)?alert\s*\(")
JSON_CALL = re.compile(r"\.json\s*\(\s*\)")


def _offenders(pattern, skip=frozenset()):
    found: dict[str, list[int]] = {}
    for path in _scripts():
        if path.name in skip:
            continue
        for number, line in _code_lines(path):
            if pattern.search(line):
                found.setdefault(path.name, []).append(number)
    return found


class JsFetchAndFeedbackTests(SimpleTestCase):
    def test_no_new_alert_calls(self):
        found = _offenders(ALERT_CALL)
        new = {name: lines for name, lines in found.items() if name not in KNOWN_ALERT_CALLERS}
        self.assertEqual(new, {}, "Use MPToast.show() (static/js/toast.js) instead of alert().")
        self.assertEqual(
            KNOWN_ALERT_CALLERS - set(found),
            set(),
            "Remove fixed scripts from KNOWN_ALERT_CALLERS.",
        )

    def test_json_goes_through_read_json(self):
        found = _offenders(JSON_CALL, skip={JSON_READER})
        new = {name: lines for name, lines in found.items() if name not in KNOWN_BARE_JSON_READERS}
        self.assertEqual(
            new, {}, "Read responses with MPHttp.readJson, which checks response.ok first."
        )
        self.assertEqual(
            KNOWN_BARE_JSON_READERS - set(found),
            set(),
            "Remove fixed scripts from KNOWN_BARE_JSON_READERS.",
        )

    def test_the_helpers_exist(self):
        self.assertTrue(dict(_offenders(re.compile(r"readJson"))).get(JSON_READER))
        self.assertTrue(dict(_offenders(re.compile(r"MPToast\s*="))).get("toast.js"))
