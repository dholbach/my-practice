"""Guardrails for what the app promises, rather than how its code is written (P-007).

Each class reads the non-test Python with ``ast`` and fails on anything new that breaks
a rule. The rules are the ones the survey of 2026-12-02 found a live case of:

* **Time**: the clock is read through ``timezone`` (``USE_TZ`` with ``Europe/Berlin``).
  ``date.today()`` reads the container's clock, which is UTC, so between midnight and
  01:00/02:00 Berlin time it names yesterday.
* **Email**: every client email is built by ``build_email``, so the From address (with
  the practice's display name) and anything added later are decided in one place. The
  GDPR deletion notice once went out from the bare address because it built its own.

What they cannot see: a clock read through a variable that holds the ``date`` class
(``today = date.today`` then ``today()``), and a message class imported under another
name.
"""

import ast
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

APP_DIR = Path(settings.BASE_DIR) / "my_practice"

# "path:line" of a deliberate exception. Shrink, never grow.
KNOWN_NAIVE_TIME: set[str] = set()
KNOWN_OTHER_EMAIL_BUILDERS: set[str] = set()

# Where an EmailMessage may be built.
EMAIL_BUILDER = "utils/email_utils.py"
EMAIL_CLASSES = {"EmailMessage", "EmailMultiAlternatives"}
CLOCK_CLASSES = {"date", "datetime", "date_type"}
EMAIL_FUNCTIONS = {"send_mail", "send_mass_mail", "mail_admins", "mail_managers"}


def _non_test_python():
    for path in sorted(APP_DIR.rglob("*.py")):
        parts = path.relative_to(APP_DIR).parts
        if "tests" not in parts and "migrations" not in parts:
            yield path, ast.parse(path.read_text(encoding="utf-8"))


def _name(node: ast.AST) -> str:
    return node.id if isinstance(node, ast.Name) else getattr(node, "attr", "")


def _naive_time_nodes(tree: ast.AST) -> list[ast.Attribute]:
    """``date.today``, ``datetime.utcnow`` and ``datetime.now()`` without a zone.

    The attribute counts called or not, because ``initial=date.today`` reads the clock
    just the same. ``datetime.now(tz)`` is zone-aware and passes.
    """
    zoned = {
        id(node.func)
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and (node.args or node.keywords)
    }
    return [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute)
        and _name(node.value) in CLOCK_CLASSES
        and (node.attr in {"today", "utcnow"} or (node.attr == "now" and id(node) not in zoned))
    ]


class NoNaiveTimeTests(SimpleTestCase):
    def test_clock_is_read_through_timezone(self):
        found = {
            f"{path.relative_to(APP_DIR)}:{node.lineno}"
            for path, tree in _non_test_python()
            for node in _naive_time_nodes(tree)
        }
        self.assertEqual(
            sorted(found - KNOWN_NAIVE_TIME),
            [],
            "use timezone.localdate() / timezone.localtime() / timezone.now()",
        )
        self.assertEqual(sorted(KNOWN_NAIVE_TIME - found), [], "stale entry, remove it")

    def test_self_check(self):
        """The matcher flags the spellings it exists for and passes the sanctioned ones."""
        flagged = ["date.today()", "datetime.now()", "datetime.utcnow()", "date.today"]
        passed = ["timezone.localdate()", "timezone.now()", "datetime.now(tz)"]
        for source in flagged:
            self.assertTrue(_naive_time_nodes(ast.parse(source)), source)
        for source in passed:
            self.assertFalse(_naive_time_nodes(ast.parse(source)), source)


class SingleEmailSenderTests(SimpleTestCase):
    def test_client_emails_are_built_in_one_place(self):
        found = set()
        for path, tree in _non_test_python():
            relative = str(path.relative_to(APP_DIR))
            if relative == EMAIL_BUILDER:
                continue
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.Call)
                    and _name(node.func) in EMAIL_CLASSES | EMAIL_FUNCTIONS
                ):
                    found.add(f"{relative}:{node.lineno}")
        self.assertEqual(
            sorted(found - KNOWN_OTHER_EMAIL_BUILDERS),
            [],
            "build the message with utils.email_utils.build_email()",
        )
        self.assertEqual(sorted(KNOWN_OTHER_EMAIL_BUILDERS - found), [], "stale entry, remove it")

    def test_build_email_uses_the_practice_from_address(self):
        from ..utils.email_utils import build_email

        class FakePractice:
            email = "contact@practice.example"
            email_from_name = "Max Mustermann"

        msg = build_email(FakePractice(), "mail@example.com", "Subject", "Body")
        self.assertEqual(msg.from_email, "Max Mustermann <contact@practice.example>")
        self.assertEqual(msg.to, ["mail@example.com"])
        self.assertEqual(msg.attachments, [])

    def test_build_email_attaches_files(self):
        from ..utils.email_utils import build_email

        class FakePractice:
            email = "contact@practice.example"
            email_from_name = ""

        msg = build_email(
            FakePractice(), "mail@example.com", "S", "B", [("a.pdf", b"x", "application/pdf")]
        )
        self.assertEqual(msg.from_email, "contact@practice.example")
        self.assertEqual(msg.attachments, [("a.pdf", b"x", "application/pdf")])
