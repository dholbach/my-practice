"""Invoice status changes follow one table (P-007 step 6).

``Invoice.ALLOWED_STATUS_CHANGES`` says which status may follow which; a pre_save
signal refuses the rest on every path that saves an invoice. These tests pin the
table as the owner decided it (2026-12-03), try every pair through a real save, and
scan the code for status writes that would skip the signal or the table.

What the scan cannot see: a status written through a variable whose name does not
say "invoice" and whose value does not name ``Invoice.Status``, and raw SQL.
"""

import ast
from datetime import date
from itertools import product

from django.conf import settings
from django.core.exceptions import ValidationError
from django.test import Client as TestClient
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from ..invoice_forms import InvoiceForm
from ..models import Invoice
from .test_helpers import (
    create_test_client,
    create_test_invoice,
    create_test_practice,
    create_test_user,
)

S = Invoice.Status

DECIDED = {
    (S.DRAFT, S.SENT),
    (S.DRAFT, S.PAID),  # issued and paid on the spot
    (S.SENT, S.PAID),
    (S.SENT, S.CANCELLED),
    (S.SENT, S.WRITTEN_OFF),
    (S.PAID, S.SENT),  # undo a mistaken "paid"
    (S.WRITTEN_OFF, S.PAID),  # a late payment after all
}

APP_DIR = settings.BASE_DIR / "my_practice"
STATUS_OWNER = "models/invoice.py"

# "path:function" -> why it writes an invoice's status itself. Shrink, never grow.
KNOWN_STATUS_WRITES = {
    "views/invoice_views.py:form_valid": (
        "stages the form's invoice as a draft until its items are saved; "
        "_issue_after_items then moves it on through transition_to"
    ),
}


class StatusTableTests(TestCase):
    def setUp(self):
        self.practice = create_test_practice(name="Status Practice", slug="status-table")
        self.client_obj = create_test_client(self.practice, "ST")
        self.number = 0

    def invoice(self, status):
        self.number += 1
        paid_date = date(2026, 1, 20) if status == S.PAID else None
        return create_test_invoice(
            self.client_obj,
            f"ST-{self.number}",
            status,
            invoice_date=date(2026, 1, 10),
            paid_date=paid_date,
        )

    def test_the_table_is_the_decided_one(self):
        table = {
            (current, new)
            for current, targets in Invoice.ALLOWED_STATUS_CHANGES.items()
            for new in targets
        }
        self.assertEqual(table, DECIDED)
        self.assertEqual(set(Invoice.ALLOWED_STATUS_CHANGES), set(S))

    def test_every_pair_through_a_save(self):
        for current, new in product(S, S):
            with self.subTest(f"{current} -> {new}"):
                invoice = self.invoice(current)
                if current == new or (current, new) in DECIDED:
                    invoice.transition_to(new)
                    invoice.refresh_from_db()
                    self.assertEqual(invoice.status, new)
                    self.assertEqual(invoice.paid_date is not None, new == S.PAID)
                else:
                    with self.assertRaises(ValidationError):
                        invoice.transition_to(new)
                    invoice.refresh_from_db()
                    self.assertEqual(invoice.status, current)

    def test_a_plain_save_is_held_to_the_table_too(self):
        invoice = self.invoice(S.CANCELLED)
        invoice.status = S.PAID
        with self.assertRaises(ValidationError):
            invoice.save()

    def test_creating_in_any_status_is_not_a_change(self):
        for status in S:
            with self.subTest(status):
                self.assertEqual(self.invoice(status).status, status)


class StatusApiTests(TestCase):
    def setUp(self):
        self.practice = create_test_practice(name="Status API Practice", slug="status-api")
        create_test_user(self.practice, username="statususer", password="testpass123")
        self.http = TestClient()
        self.http.login(username="statususer", password="testpass123")
        client_obj = create_test_client(self.practice, "SA")
        self.invoice = create_test_invoice(client_obj, "SA-1", S.CANCELLED)

    def test_a_refused_change_is_an_error_and_changes_nothing(self):
        response = self.http.post(
            reverse("update_invoice_status", kwargs={"pk": self.invoice.pk}), {"status": S.PAID}
        )
        self.assertEqual(response.status_code, 400)
        self.assertTrue(response.json()["error"])
        self.invoice.refresh_from_db()
        self.assertEqual(self.invoice.status, S.CANCELLED)

    def test_a_draft_is_deleted_not_cancelled(self):
        """A cancelled invoice is kept for ten years; a draft was never sent (INV-03)."""
        draft = create_test_invoice(self.invoice.client, "SA-2", S.DRAFT)
        response = self.http.post(
            reverse("update_invoice_status", kwargs={"pk": draft.pk}), {"status": S.CANCELLED}
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("gelöscht", response.json()["error"])
        draft.refresh_from_db()
        self.assertEqual(draft.status, S.DRAFT)

    def test_the_page_offers_a_draft_deletion_only(self):
        draft = create_test_invoice(self.invoice.client, "SA-2", S.DRAFT)
        page = self.http.get(reverse("invoice_detail", kwargs={"pk": draft.pk}))
        self.assertContains(page, '<option value="cancelled" hidden disabled>')
        self.assertContains(page, reverse("invoice_delete", kwargs={"pk": draft.pk}))
        draft.transition_to(S.SENT)
        page = self.http.get(reverse("invoice_detail", kwargs={"pk": draft.pk}))
        self.assertContains(page, '<option value="cancelled">')


class StatusChoicesTests(TestCase):
    def test_a_new_invoice_is_offered_what_a_draft_may_become(self):
        practice = create_test_practice(name="Choices Practice", slug="status-choices")
        create_test_user(practice, username="choiceuser", password="testpass123")
        http = TestClient()
        http.login(username="choiceuser", password="testpass123")
        request = http.get(reverse("invoice_create")).wsgi_request
        form = InvoiceForm(request=request)
        self.assertEqual(
            [value for value, _label in form.fields["status"].choices],
            [S.DRAFT, S.SENT, S.PAID],
        )


def _names_invoice_status(node: ast.AST) -> bool:
    """Whether an expression mentions ``Invoice.Status`` or a name with "invoice" in it."""
    for sub in ast.walk(node):
        if (
            isinstance(sub, ast.Attribute)
            and sub.attr == "Status"
            and isinstance(sub.value, ast.Name)
            and sub.value.id == "Invoice"
        ):
            return True
        if isinstance(sub, ast.Name) and "invoice" in sub.id.lower():
            return True
        if isinstance(sub, ast.Attribute) and "invoice" in sub.attr.lower():
            return True
    return False


def _is_status_write(node: ast.AST) -> bool:
    """``<invoice>.status = …`` or ``<invoices>.update(status=…)``."""
    if isinstance(node, ast.Assign | ast.AugAssign):
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        return any(
            isinstance(target, ast.Attribute)
            and target.attr == "status"
            and (_names_invoice_status(target.value) or _names_invoice_status(node.value))
            for target in targets
        )
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        return node.func.attr == "update" and any(
            keyword.arg == "status"
            and (_names_invoice_status(keyword.value) or _names_invoice_status(node.func.value))
            for keyword in node.keywords
        )
    return False


def _status_writes(tree: ast.AST) -> list[ast.AST]:
    return [node for node in ast.walk(tree) if _is_status_write(node)]


def _function_at(tree: ast.AST, node: ast.AST) -> str:
    best = ""
    for func in ast.walk(tree):
        if isinstance(
            func, ast.FunctionDef | ast.AsyncFunctionDef
        ) and func.lineno <= node.lineno <= (func.end_lineno or func.lineno):
            best = func.name
    return best


class StatusWritesTests(SimpleTestCase):
    def test_statuses_change_only_through_the_model(self):
        found = set()
        for path in sorted(APP_DIR.rglob("*.py")):
            rel = str(path.relative_to(APP_DIR))
            parts = path.relative_to(APP_DIR).parts
            if "tests" in parts or "migrations" in parts or rel == STATUS_OWNER:
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in _status_writes(tree):
                found.add(f"{rel}:{_function_at(tree, node)}")
        self.assertEqual(
            sorted(found - set(KNOWN_STATUS_WRITES)),
            [],
            "change an invoice's status with invoice.transition_to() (or mark_paid())",
        )
        self.assertEqual(sorted(set(KNOWN_STATUS_WRITES) - found), [], "stale entry, remove it")

    def test_self_check(self):
        flagged = [
            "invoice.status = new_status",
            "obj.status = Invoice.Status.SENT",
            "Invoice.objects.filter(pk=1).update(status='sent')",
            "queryset.update(status=Invoice.Status.CANCELLED)",
        ]
        passed = [
            "event.status = PendingCalendarEvent.Status.CANCELLED",
            "item.status = SupervisionItem.Status.OFFEN",
            "PendingCalendarEvent.objects.filter(pk=1).update(status='cancelled')",
            "invoice.transition_to(Invoice.Status.SENT)",
        ]
        for source in flagged:
            self.assertTrue(_status_writes(ast.parse(source)), source)
        for source in passed:
            self.assertFalse(_status_writes(ast.parse(source)), source)
