"""
Tests for the clearbanktransactions management command.

Covers: filter modes (default/--all/--since/--imported-on/--today),
--with-financials, --yes bypass, empty result, invalid date errors.
"""

from datetime import date, timedelta
from decimal import Decimal
from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from ..models import BankTransaction, CompanyExpense, CompanyWithdrawal
from .test_helpers import create_test_practice

PRACTICE_IBAN = "DE89370400440532013000"


def _make_practice(slug="cmd-test"):
    return create_test_practice(slug=slug, iban=PRACTICE_IBAN)


def _make_transaction(practice, **kwargs):
    defaults = {
        "transaction_date": date(2026, 1, 15),
        "value_date": date(2026, 1, 15),
        "payer_name": "Test Zahler",
        "payer_iban": "",
        "reference": "Test Überweisung",
        "amount": Decimal("90.00"),
        "balance_after": Decimal("1090.00"),
        "account_iban": PRACTICE_IBAN,
        "match_confidence": "unmatched",
        "processed": False,
    }
    defaults.update(kwargs)
    return BankTransaction.objects.create(practice=practice, **defaults)


def _run(practice, *args):
    """Run the command for ``practice`` and return stdout."""
    out = StringIO()
    call_command("clearbanktransactions", "--practice", practice.slug, *args, "--yes", stdout=out)
    return out.getvalue()


class ClearDefaultModeTest(TestCase):
    """Default mode: deletes only unprocessed transactions."""

    def setUp(self):
        self.practice = _make_practice("cmd-default")

    def test_deletes_unprocessed(self):
        _make_transaction(self.practice, processed=False)
        output = _run(
            self.practice,
        )
        self.assertEqual(BankTransaction.objects.count(), 0)
        self.assertIn("deleted", output)

    def test_keeps_processed(self):
        _make_transaction(
            self.practice, processed=True, reference="Processed Ref", match_confidence="manual"
        )
        _run(
            self.practice,
        )
        self.assertEqual(BankTransaction.objects.count(), 1)

    def test_no_transactions_prints_error(self):
        out = StringIO()
        call_command("clearbanktransactions", "--practice", self.practice.slug, "--yes", stdout=out)
        self.assertIn("No", out.getvalue())


class ClearAllFlagTest(TestCase):
    def setUp(self):
        self.practice = _make_practice("cmd-all")

    def test_deletes_processed_and_unprocessed(self):
        _make_transaction(self.practice, processed=False)
        _make_transaction(
            self.practice, processed=True, reference="Done", match_confidence="manual"
        )
        _run(self.practice, "--all")
        self.assertEqual(BankTransaction.objects.count(), 0)


class ClearSinceDateTest(TestCase):
    def setUp(self):
        self.practice = _make_practice("cmd-since")

    def test_deletes_on_or_after_date(self):
        _make_transaction(self.practice, transaction_date=date(2026, 1, 15), reference="Ref A")
        _make_transaction(self.practice, transaction_date=date(2026, 1, 10), reference="Ref B")
        _run(self.practice, "--since", "2026-01-12")
        # Ref A (Jan 15) deleted; Ref B (Jan 10) kept
        self.assertEqual(BankTransaction.objects.count(), 1)
        self.assertEqual(BankTransaction.objects.first().reference, "Ref B")

    def test_invalid_date_raises(self):
        with self.assertRaises(CommandError):
            call_command(
                "clearbanktransactions",
                "--practice",
                self.practice.slug,
                "--since",
                "not-a-date",
                "--yes",
                stdout=StringIO(),
            )


class ClearImportedOnTest(TestCase):
    def setUp(self):
        self.practice = _make_practice("cmd-imported-on")

    def test_deletes_imported_today(self):
        # imported_at is auto_now_add so transactions created now have today's date
        _make_transaction(self.practice)
        today_str = date.today().isoformat()
        _run(self.practice, "--imported-on", today_str)
        self.assertEqual(BankTransaction.objects.count(), 0)

    def test_different_date_keeps_transaction(self):
        _make_transaction(self.practice)
        yesterday_str = (date.today() - timedelta(days=1)).isoformat()
        _run(self.practice, "--imported-on", yesterday_str)
        self.assertEqual(BankTransaction.objects.count(), 1)

    def test_invalid_date_raises(self):
        with self.assertRaises(CommandError):
            call_command(
                "clearbanktransactions",
                "--practice",
                self.practice.slug,
                "--imported-on",
                "32.13.2026",
                "--yes",
                stdout=StringIO(),
            )


class ClearTodayFlagTest(TestCase):
    def setUp(self):
        self.practice = _make_practice("cmd-today")

    def test_today_deletes_todays_imports(self):
        _make_transaction(self.practice)
        _run(self.practice, "--today")
        self.assertEqual(BankTransaction.objects.count(), 0)


class ClearWithFinancialsTest(TestCase):
    def setUp(self):
        self.practice = _make_practice("cmd-financials")

    def test_since_with_financials_deletes_linked_expense(self):
        expense = CompanyExpense.objects.create(
            practice=self.practice,
            date=date(2026, 1, 15),
            amount=Decimal("120.00"),
            description="Miete",
            category="other",
        )
        trans = _make_transaction(
            self.practice,
            transaction_date=date(2026, 1, 15),
            amount=Decimal("-120.00"),
            reference="Miete Ref",
            match_confidence="auto-expense",
        )
        trans.linked_expense = expense
        trans.save()

        _run(self.practice, "--since", "2026-01-01", "--with-financials")

        self.assertEqual(BankTransaction.objects.count(), 0)
        self.assertFalse(CompanyExpense.objects.filter(id=expense.id).exists())

    def test_since_with_financials_deletes_linked_withdrawal(self):
        wd = CompanyWithdrawal.objects.create(
            practice=self.practice,
            date=date(2026, 1, 15),
            amount=Decimal("500.00"),
            description="Entnahme",
            category="salary",
        )
        trans = _make_transaction(
            self.practice,
            transaction_date=date(2026, 1, 15),
            amount=Decimal("-500.00"),
            reference="Entnahme Ref",
            match_confidence="auto-withdrawal",
        )
        trans.linked_withdrawal = wd
        trans.save()

        _run(self.practice, "--since", "2026-01-01", "--with-financials")

        self.assertEqual(BankTransaction.objects.count(), 0)
        self.assertFalse(CompanyWithdrawal.objects.filter(id=wd.id).exists())

    def test_imported_on_with_financials_deletes_linked_expense(self):
        expense = CompanyExpense.objects.create(
            practice=self.practice,
            date=date(2026, 1, 15),
            amount=Decimal("120.00"),
            description="Auto expense",
            category="other",
        )
        _make_transaction(self.practice, reference="Some import", linked_expense=expense)

        _run(self.practice, "--imported-on", date.today().isoformat(), "--with-financials")

        self.assertEqual(BankTransaction.objects.count(), 0)
        self.assertFalse(CompanyExpense.objects.filter(id=expense.id).exists())

    def test_imported_on_with_financials_keeps_unlinked_same_day_expense(self):
        # Entered by hand on the import day, never linked to a transaction:
        # selecting by created_at date used to delete it with the batch.
        manual = CompanyExpense.objects.create(
            practice=self.practice,
            date=date(2026, 1, 15),
            amount=Decimal("120.00"),
            description="Entered by hand",
            category="other",
        )
        _make_transaction(self.practice, reference="Some import")

        _run(self.practice, "--imported-on", date.today().isoformat(), "--with-financials")

        self.assertEqual(BankTransaction.objects.count(), 0)
        self.assertTrue(CompanyExpense.objects.filter(id=manual.id).exists())


class ClearDryRunTest(TestCase):
    """--dry-run shows the preview and stops: nothing deleted, nothing asked."""

    def setUp(self):
        self.practice = _make_practice("cmd-dry-run")

    def test_dry_run_deletes_nothing_even_with_yes(self):
        _make_transaction(self.practice)
        out = StringIO()
        call_command(
            "clearbanktransactions",
            "--practice",
            self.practice.slug,
            "--dry-run",
            "--yes",
            stdout=out,
        )
        self.assertEqual(BankTransaction.objects.count(), 1)
        self.assertIn("DRY RUN", out.getvalue())

    def test_dry_run_does_not_prompt(self):
        _make_transaction(self.practice)
        with mock.patch("builtins.input", side_effect=AssertionError("prompted")):
            call_command(
                "clearbanktransactions",
                "--practice",
                self.practice.slug,
                "--dry-run",
                stdout=StringIO(),
            )
        self.assertEqual(BankTransaction.objects.count(), 1)


class PracticeScopeTest(TestCase):
    """Only the named practice's transactions are touched; no practice, no run."""

    def setUp(self):
        self.practice = _make_practice("cmd-scope-a")
        self.other = create_test_practice(slug="cmd-scope-b", iban="DE02120300000000202051")

    def test_other_practices_transactions_stay(self):
        _make_transaction(self.practice, reference="Mine")
        _make_transaction(self.other, reference="Theirs")
        _run(self.practice, "--all")
        self.assertEqual(
            list(BankTransaction.objects.values_list("reference", flat=True)), ["Theirs"]
        )

    def test_practice_is_required(self):
        with self.assertRaises(CommandError):
            call_command("clearbanktransactions", "--all", "--yes", stdout=StringIO())

    def test_unknown_practice_is_an_error(self):
        with self.assertRaises(CommandError):
            call_command(
                "clearbanktransactions", "--practice", "nope", "--all", "--yes", stdout=StringIO()
            )

    def test_date_options_exclude_each_other(self):
        with self.assertRaises(CommandError):
            _run(self.practice, "--today", "--since", "2026-01-01")

    def test_financials_without_a_date_option_is_an_error(self):
        with self.assertRaises(CommandError):
            _run(self.practice, "--all", "--with-financials")
