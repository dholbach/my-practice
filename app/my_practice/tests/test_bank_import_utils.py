"""
Tests for BankStatementImporter utility class.

Covers: CSV parsing, invoice number extraction, invoice matching,
withdrawal/expense auto-detection, duplicate prevention, and end-to-end CSV processing.
"""

from datetime import date
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from ..models import (
    BankTransaction,
    Client,
    ClientAlias,
    CompanyExpense,
    CompanyWithdrawal,
    ExpenseCategoryRule,
    Invoice,
    InvoiceItem,
    ServiceType,
    Session,
    allow_issued_invoice_writes,
)
from ..utils import BankStatementImporter, build_counterparty_key
from .test_helpers import create_test_practice, mark_paid_fails_for

PRACTICE_IBAN = "DE89370400440532013000"
PRIVATE_IBAN = "DE73200400600056789000"


def _make_importer(practice, rows, csv_iban=PRACTICE_IBAN):
    """Build a BankStatementImporter with a fake CSV file."""
    header = (
        "IBAN Auftragskonto;Buchungstag;Valutadatum;"
        "Name Zahlungsbeteiligter;IBAN Zahlungsbeteiligter;"
        "Betrag;Saldo nach Buchung;Verwendungszweck"
    )
    lines = [header]
    lines.extend(
        ";".join(
            [
                csv_iban,
                r.get("date", "15.01.2026"),
                r.get("date", "15.01.2026"),
                r.get("payer", "Test Zahler"),
                r.get("payer_iban", ""),
                r.get("amount", "90,00"),
                "1000,00",
                r.get("ref", "Überweisung"),
            ]
        )
        for r in rows
    )
    content = "\n".join(lines).encode("utf-8")
    csv_file = SimpleUploadedFile("test.csv", content, content_type="text/csv")
    return BankStatementImporter(csv_file, practice)


def _make_practice(**kwargs):
    return create_test_practice(**{"slug": "bank-util-test", "iban": PRACTICE_IBAN, **kwargs})


@allow_issued_invoice_writes()
def _make_invoice_item(invoice, practice, client_obj, rate=Decimal("90.00"), duration=60):
    """Create the minimum required objects for an InvoiceItem."""
    service_type, _ = ServiceType.objects.get_or_create(
        code=f"test_therapy_{duration}",
        defaults={"practice": practice, "name": f"Therapy {duration}min"},
    )
    session = Session.objects.create(
        client=client_obj,
        session_date=date(2026, 1, 1),
        duration=duration,
    )
    return InvoiceItem.objects.create(
        invoice=invoice,
        service_type=service_type,
        session=session,
        rate=rate,
        quantity=1,
    )


# ── parse_german_decimal ──────────────────────────────────────────────────────


class ParseGermanDecimalTest(TestCase):
    def setUp(self):
        self.practice = _make_practice(slug="parse-decimal")
        self.importer = _make_importer(self.practice, [])

    def test_positive(self):
        self.assertEqual(self.importer.parse_german_decimal("90,00"), Decimal("90.00"))

    def test_negative(self):
        self.assertEqual(self.importer.parse_german_decimal("-300,00"), Decimal("-300.00"))

    def test_zero(self):
        self.assertEqual(self.importer.parse_german_decimal("0,00"), Decimal("0.00"))

    def test_thousands_separator(self):
        self.assertEqual(self.importer.parse_german_decimal("1.234,56"), Decimal("1234.56"))

    def test_negative_thousands_separator(self):
        self.assertEqual(self.importer.parse_german_decimal("-2.500,00"), Decimal("-2500.00"))

    def test_non_finite_raises(self):
        for value in ("NaN", "Infinity", "-Infinity"):
            with self.subTest(value=value), self.assertRaises(InvalidOperation):
                self.importer.parse_german_decimal(value)

    def test_invalid_raises(self):
        with self.assertRaises(InvalidOperation):
            self.importer.parse_german_decimal("nicht-eine-zahl")

    def test_amount_the_column_cannot_hold_raises(self):
        """An exponent like 1E+999999 parses as a finite Decimal but fails only when
        saved, which aborted the whole import with a 500. It is now a parse error."""
        for value in ("1E+999999", "100000000,00", "-100.000.000,00"):
            with self.subTest(value=value), self.assertRaises(InvalidOperation):
                self.importer.parse_german_decimal(value)
        self.assertEqual(
            self.importer.parse_german_decimal("99.999.999,99"), Decimal("99999999.99")
        )


# ── parse_german_date ─────────────────────────────────────────────────────────


class ParseGermanDateTest(TestCase):
    def setUp(self):
        self.practice = _make_practice(slug="parse-date")
        self.importer = _make_importer(self.practice, [])

    def test_valid_date(self):
        self.assertEqual(self.importer.parse_german_date("02.02.2026"), date(2026, 2, 2))

    def test_leading_zeros(self):
        self.assertEqual(self.importer.parse_german_date("01.01.2026"), date(2026, 1, 1))

    def test_iso_format_raises(self):
        with self.assertRaises(ValueError):
            self.importer.parse_german_date("2026-02-02")


# ── extract_invoice_number ────────────────────────────────────────────────────


class ExtractInvoiceNumberTest(TestCase):
    def setUp(self):
        self.practice = _make_practice(slug="extract-inv")
        self.importer = _make_importer(self.practice, [])

    def test_direct_code(self):
        self.assertEqual(self.importer.extract_invoice_number("XX-1"), "XX-1")

    def test_direct_code_longer(self):
        self.assertEqual(self.importer.extract_invoice_number("ABCD-123"), "ABCD-123")

    def test_german_invoice_keyword(self):
        self.assertEqual(self.importer.extract_invoice_number("Rechnung Nr. YY-2"), "YY-2")

    def test_invoice_keyword(self):
        self.assertEqual(self.importer.extract_invoice_number("Invoice No. AB-3"), "AB-3")

    def test_therapie_context(self):
        self.assertEqual(self.importer.extract_invoice_number("3x Therapie CD-4"), "CD-4")

    def test_uppercase_normalised(self):
        self.assertEqual(self.importer.extract_invoice_number("ab-12"), "AB-12")

    def test_no_match_time(self):
        self.assertIsNone(self.importer.extract_invoice_number("Mi 9-10"))

    def test_no_match_plain_text(self):
        self.assertIsNone(self.importer.extract_invoice_number("Überweisung Miete"))

    def test_no_match_single_letter(self):
        # Single letter codes must not be extracted (min 2 letters)
        self.assertIsNone(self.importer.extract_invoice_number("A-1"))

    def test_longest_code_that_fits_the_column(self):
        # 4 letters + dash + 15 digits = 20 chars, the extracted_invoice_number limit
        self.assertEqual(
            self.importer.extract_invoice_number("ABCD-" + "1" * 15), "ABCD-" + "1" * 15
        )

    def test_over_long_digit_run_not_extracted(self):
        # The reference is written by the sender; a longer token used to reach
        # the INSERT into a varchar(20) and abort the whole import.
        for reference in (
            "AB-" + "9" * 30,
            "Rechnung Nr. AB-" + "9" * 30,
            "Therapie AB-" + "9" * 30,
        ):
            with self.subTest(reference=reference):
                self.assertIsNone(self.importer.extract_invoice_number(reference))


# ── find_matching_invoice ─────────────────────────────────────────────────────


class FindMatchingInvoiceTest(TestCase):
    def setUp(self):
        self.practice = _make_practice(slug="find-invoice")
        self.client_obj = Client.objects.create(
            practice=self.practice,
            full_name="Anna Schmidt",
            client_code="AS",
        )
        self.invoice = Invoice.objects.create(
            practice=self.practice,
            client=self.client_obj,
            invoice_number="AS-1",
            status="sent",
            invoice_date=date(2026, 1, 1),
        )
        _make_invoice_item(self.invoice, self.practice, self.client_obj)
        self.importer = _make_importer(self.practice, [])

    def test_exact_name_match(self):
        result = self.importer.find_matching_invoice("AS-1", Decimal("90.00"), "Anna Schmidt")
        self.assertIsNotNone(result)
        invoice, confidence = result
        self.assertEqual(invoice, self.invoice)
        self.assertEqual(confidence, "exact")

    def test_different_name_still_exact(self):
        # Name mismatch but no alias → still returns exact (user can add alias later)
        result = self.importer.find_matching_invoice("AS-1", Decimal("90.00"), "Unbekannt")
        self.assertIsNotNone(result)
        _, confidence = result
        self.assertEqual(confidence, "exact")

    def test_fuzzy_match_via_alias(self):
        ClientAlias.objects.create(client=self.client_obj, alias_name="A. Schmidt")
        result = self.importer.find_matching_invoice("AS-1", Decimal("90.00"), "A. Schmidt")
        self.assertIsNotNone(result)
        _, confidence = result
        self.assertEqual(confidence, "fuzzy")

    def test_amount_mismatch_returns_none(self):
        result = self.importer.find_matching_invoice("AS-1", Decimal("80.00"), "Anna Schmidt")
        self.assertIsNone(result)

    def test_wrong_invoice_number(self):
        result = self.importer.find_matching_invoice("XX-99", Decimal("90.00"), "Anna Schmidt")
        self.assertIsNone(result)

    def test_paid_invoice_not_matched(self):
        self.invoice.status = "paid"
        self.invoice.save()
        result = self.importer.find_matching_invoice("AS-1", Decimal("90.00"), "Anna Schmidt")
        self.assertIsNone(result)


# ── detect_and_create_financial_record ───────────────────────────────────────


class DetectFinancialRecordTest(TestCase):
    def setUp(self):
        self.practice = _make_practice(
            slug="detect-financial",
            private_bank_account=PRIVATE_IBAN,
        )
        self.importer = _make_importer(self.practice, [])
        self.txn_date = date(2026, 2, 1)

    def test_iban_match_creates_withdrawal(self):
        result = self.importer.detect_and_create_financial_record(
            self.txn_date, Decimal("-300.00"), "Entnahme", payer_iban=PRIVATE_IBAN
        )
        self.assertIsNotNone(result)
        self.assertEqual(result["type"], "CompanyWithdrawal")
        self.assertEqual(CompanyWithdrawal.objects.filter(practice=self.practice).count(), 1)

    def test_withdrawal_category_private_transfer(self):
        result = self.importer.detect_and_create_financial_record(
            self.txn_date, Decimal("-300.00"), "Überweisung", payer_iban=PRIVATE_IBAN
        )
        self.assertEqual(result["record"].category, "private_transfer")

    def test_correction_keyword_sets_category(self):
        result = self.importer.detect_and_create_financial_record(
            self.txn_date, Decimal("-50.00"), "Fehlbuchung Korrektur", payer_iban=PRIVATE_IBAN
        )
        self.assertEqual(result["record"].category, "correction")

    def test_salary_keyword_sets_category(self):
        result = self.importer.detect_and_create_financial_record(
            self.txn_date, Decimal("-2000.00"), "Entnahme Unternehmerlohn", payer_iban=PRIVATE_IBAN
        )
        self.assertEqual(result["record"].category, "salary")

    def test_keyword_fallback_without_iban(self):
        # No private IBAN configured → keyword-only fallback
        practice_no_iban = _make_practice(slug="no-private-iban")
        importer = _make_importer(practice_no_iban, [])
        result = importer.detect_and_create_financial_record(
            self.txn_date, Decimal("-2000.00"), "Unternehmerlohn Jan 2026"
        )
        self.assertEqual(result["type"], "CompanyWithdrawal")

    def test_unrelated_expense_creates_expense(self):
        practice_no_iban = _make_practice(slug="expense-test")
        importer = _make_importer(practice_no_iban, [])
        result = importer.detect_and_create_financial_record(
            self.txn_date, Decimal("-120.00"), "Miete Praxisraum"
        )
        self.assertEqual(result["type"], "CompanyExpense")
        self.assertEqual(CompanyExpense.objects.filter(practice=practice_no_iban).count(), 1)

    def test_idempotent_duplicate(self):
        r1 = self.importer.detect_and_create_financial_record(
            self.txn_date, Decimal("-300.00"), "Entnahme", payer_iban=PRIVATE_IBAN
        )
        r2 = self.importer.detect_and_create_financial_record(
            self.txn_date, Decimal("-300.00"), "Entnahme", payer_iban=PRIVATE_IBAN
        )
        self.assertEqual(r1["record"].id, r2["record"].id)
        self.assertEqual(CompanyWithdrawal.objects.filter(practice=self.practice).count(), 1)

    def test_expense_uses_learned_rule_by_iban(self):
        practice_no_iban = _make_practice(slug="learned-rule-iban")
        landlord_iban = "DE12500105170648489890"
        ExpenseCategoryRule.objects.create(
            practice=practice_no_iban,
            match_key=build_counterparty_key(landlord_iban, ""),
            category="miete",
        )
        importer = _make_importer(practice_no_iban, [])
        result = importer.detect_and_create_financial_record(
            self.txn_date, Decimal("-800.00"), "Miete August", payer_iban=landlord_iban
        )
        self.assertEqual(result["record"].category, "miete")

    def test_expense_uses_learned_rule_by_name_fallback(self):
        practice_no_iban = _make_practice(slug="learned-rule-name")
        ExpenseCategoryRule.objects.create(
            practice=practice_no_iban,
            match_key=build_counterparty_key("", "Telekom Deutschland"),
            category="telefon",
        )
        importer = _make_importer(practice_no_iban, [])
        result = importer.detect_and_create_financial_record(
            self.txn_date,
            Decimal("-40.00"),
            "Rechnung",
            payer_name="Telekom Deutschland",
        )
        self.assertEqual(result["record"].category, "telefon")

    def test_no_rule_still_defaults_to_other(self):
        practice_no_iban = _make_practice(slug="no-learned-rule")
        importer = _make_importer(practice_no_iban, [])
        result = importer.detect_and_create_financial_record(
            self.txn_date, Decimal("-40.00"), "Unbekannt", payer_name="Irgendwer GmbH"
        )
        self.assertEqual(result["record"].category, "other")

    def test_rule_from_other_practice_is_ignored(self):
        landlord_iban = "DE12500105170648489890"
        other_practice = _make_practice(slug="other-practice-rule")
        ExpenseCategoryRule.objects.create(
            practice=other_practice,
            match_key=build_counterparty_key(landlord_iban, ""),
            category="miete",
        )
        practice_no_iban = _make_practice(slug="my-practice-no-rule")
        importer = _make_importer(practice_no_iban, [])
        result = importer.detect_and_create_financial_record(
            self.txn_date, Decimal("-800.00"), "Miete August", payer_iban=landlord_iban
        )
        self.assertEqual(result["record"].category, "other")


class PrivateAccountAndKeywordHelperTest(TestCase):
    """The two rules detect_and_create_financial_record and ingest_transaction share."""

    def setUp(self):
        self.practice = _make_practice(slug="helpers-private", private_bank_account=PRIVATE_IBAN)
        self.importer = _make_importer(self.practice, [])

    def test_the_private_iban_as_payer_counts_however_it_is_spaced_or_cased(self):
        self.assertTrue(
            self.importer._is_private_account("de73 2004 0060 0056 7890 00", "Entnahme")
        )

    def test_the_private_iban_inside_the_reference_counts(self):
        reference = "Rueckzahlung von DE73 2004 0060 0056 7890 00 Danke"
        self.assertTrue(self.importer._is_private_account("", reference))

    def test_another_iban_does_not(self):
        self.assertFalse(
            self.importer._is_private_account("DE89370400440532013000", "Miete August")
        )

    def test_without_a_private_account_nothing_counts(self):
        practice = _make_practice(slug="helpers-no-private")
        importer = _make_importer(practice, [])
        self.assertFalse(importer._is_private_account(PRIVATE_IBAN, PRIVATE_IBAN))

    def test_a_keyword_is_found_whatever_the_case(self):
        importer = self.importer
        self.assertTrue(
            importer._has_keyword("Unternehmerlohn Oktober", importer.WITHDRAWAL_KEYWORDS)
        )
        self.assertTrue(importer._has_keyword("FEHLBUCHUNG", importer.CORRECTION_KEYWORDS))

    def test_a_keyword_of_the_other_list_or_none_is_not(self):
        importer = self.importer
        self.assertFalse(importer._has_keyword("Fehlbuchung", importer.WITHDRAWAL_KEYWORDS))
        self.assertFalse(importer._has_keyword("Miete August", importer.CORRECTION_KEYWORDS))
        self.assertFalse(importer._has_keyword("Entnahme", []))


class BuildCounterpartyKeyTest(TestCase):
    def test_iban_takes_priority(self):
        key = build_counterparty_key("DE89 3704 0044 0532 0130 00", "Some Name")
        self.assertEqual(key, "iban:DE89370400440532013000")

    def test_falls_back_to_normalized_name(self):
        key = build_counterparty_key("", "  Max Mustermann  ")
        self.assertEqual(key, "name:max mustermann")

    def test_name_key_fits_match_key_column(self):
        key = build_counterparty_key("", "x" * 200)
        self.assertEqual(len(key), 200)

    def test_blank_inputs_return_none(self):
        self.assertIsNone(build_counterparty_key("", ""))


# ── process (end-to-end CSV) ──────────────────────────────────────────────────


class ProcessCSVTest(TestCase):
    def setUp(self):
        self.practice = _make_practice(slug="process-csv")
        self.client_obj = Client.objects.create(
            practice=self.practice, full_name="Max Mustermann", client_code="MM"
        )
        self.invoice = Invoice.objects.create(
            practice=self.practice,
            client=self.client_obj,
            invoice_number="MM-1",
            status="sent",
            invoice_date=date(2026, 1, 1),
        )
        _make_invoice_item(self.invoice, self.practice, self.client_obj)

    def test_matched_invoice_marks_paid(self):
        importer = _make_importer(
            self.practice,
            [
                {"date": "15.01.2026", "payer": "Max Mustermann", "amount": "90,00", "ref": "MM-1"},
            ],
        )
        results = importer.process(skip_negatives=False)
        self.assertEqual(results["matched"], 1)
        self.invoice.refresh_from_db()
        self.assertEqual(self.invoice.status, "paid")

    def test_unmatched_transaction(self):
        importer = _make_importer(
            self.practice,
            [
                {
                    "date": "15.01.2026",
                    "payer": "Unbekannt",
                    "amount": "50,00",
                    "ref": "Überweisung",
                },
            ],
        )
        results = importer.process(skip_negatives=False)
        self.assertEqual(results["unmatched"], 1)
        self.assertEqual(BankTransaction.objects.count(), 1)

    def test_duplicate_row_ignored(self):
        importer = _make_importer(
            self.practice,
            [
                {"date": "15.01.2026", "payer": "Jemand", "amount": "50,00", "ref": "Test Ref"},
                {"date": "15.01.2026", "payer": "Jemand", "amount": "50,00", "ref": "Test Ref"},
            ],
        )
        results = importer.process(skip_negatives=False)
        self.assertEqual(results["total"], 2)
        self.assertEqual(BankTransaction.objects.count(), 1)

    def test_account_mismatch_aborts(self):
        importer = _make_importer(
            self.practice,
            [{"date": "15.01.2026", "payer": "Jemand", "amount": "100,00", "ref": "Test"}],
            csv_iban="DE00000000000000000000",
        )
        results = importer.process()
        self.assertTrue(results.get("account_mismatch"))
        self.assertEqual(BankTransaction.objects.count(), 0)

    def test_auto_withdrawal_is_processed_and_not_counted_for_review(self):
        practice = _make_practice(slug="auto-withdrawal-done", private_bank_account=PRIVATE_IBAN)
        importer = _make_importer(
            practice,
            [
                {
                    "payer": "Max Mustermann",
                    "payer_iban": PRIVATE_IBAN,
                    "amount": "-300,00",
                    "ref": "Entnahme",
                }
            ],
        )
        results = importer.process(skip_negatives=True)
        self.assertEqual(results["needs_review"], 0)
        transaction = BankTransaction.objects.get(practice=practice)
        self.assertEqual(transaction.match_confidence, BankTransaction.Confidence.AUTO_WITHDRAWAL)
        self.assertTrue(transaction.processed)

    def test_auto_contribution_and_correction_are_processed_and_not_counted_for_review(self):
        # No review page lists these rows, so they must not count as pending.
        for slug, ref, confidence in [
            ("auto-contribution-done", "Einlage", BankTransaction.Confidence.AUTO_CONTRIBUTION),
            ("auto-correction-done", "Fehlbuchung", BankTransaction.Confidence.AUTO_CORRECTION),
        ]:
            with self.subTest(confidence=confidence):
                practice = _make_practice(slug=slug, private_bank_account=PRIVATE_IBAN)
                importer = _make_importer(
                    practice,
                    [
                        {
                            "payer": "Max Mustermann",
                            "payer_iban": PRIVATE_IBAN,
                            "amount": "300,00",
                            "ref": ref,
                        }
                    ],
                )
                results = importer.process(skip_negatives=True)
                self.assertEqual(results["needs_review"], 0)
                transaction = BankTransaction.objects.get(practice=practice)
                self.assertEqual(transaction.match_confidence, confidence)
                self.assertTrue(transaction.processed)

    def test_negative_skipped_when_not_withdrawal(self):
        # No private IBAN → no withdrawal detection → auto-expense is created regardless
        # but skip_negatives=True should still ignore unknown negatives after auto-create fails
        importer = _make_importer(
            self.practice,
            [
                {"date": "15.01.2026", "payer": "Vermieter", "amount": "-500,00", "ref": "Miete"},
            ],
        )
        results = importer.process(skip_negatives=True)
        # With no private IBAN, "Miete" has no keyword match → CompanyExpense created,
        # transaction recorded with auto-expense confidence
        self.assertEqual(results["needs_review"], 1)

    def test_negative_not_skipped_when_skip_negatives_false(self):
        importer = _make_importer(
            self.practice,
            [
                {"date": "15.01.2026", "payer": "Vermieter", "amount": "-500,00", "ref": "Miete"},
            ],
        )
        results = importer.process(skip_negatives=False)
        self.assertEqual(results["needs_review"], 1)


class ConfigurableCsvFormatTest(TestCase):
    """A non-GLS delimiter/column mapping (issue #11) should parse and match correctly."""

    def setUp(self):
        # Pipe delimiter (not comma): the German comma-decimal amount parsing
        # isn't configurable, so a comma delimiter would collide with it.
        self.practice = _make_practice(
            slug="custom-csv-format",
            csv_delimiter="|",
            csv_column_date="Date",
            csv_column_value_date="ValueDate",
            csv_column_payer_name="Payee",
            csv_column_payer_iban="PayeeIBAN",
            csv_column_reference="Reference",
            csv_column_amount="Amount",
            csv_column_balance="Balance",
            csv_column_account_iban="AccountIBAN",
        )
        self.client_obj = Client.objects.create(
            practice=self.practice, full_name="Max Mustermann", client_code="MM"
        )
        self.invoice = Invoice.objects.create(
            practice=self.practice,
            client=self.client_obj,
            invoice_number="MM-1",
            status="sent",
            invoice_date=date(2026, 1, 1),
        )
        _make_invoice_item(self.invoice, self.practice, self.client_obj)

    def _make_custom_importer(self, rows, csv_iban=PRACTICE_IBAN):
        header = "AccountIBAN|Date|ValueDate|Payee|PayeeIBAN|Amount|Balance|Reference"
        lines = [header]
        lines.extend(
            "|".join(
                [
                    csv_iban,
                    r.get("date", "15.01.2026"),
                    r.get("date", "15.01.2026"),
                    r.get("payer", "Test Payer"),
                    r.get("payer_iban", ""),
                    r.get("amount", "90,00"),
                    "1000,00",
                    r.get("ref", "Transfer"),
                ]
            )
            for r in rows
        )
        content = "\n".join(lines).encode("utf-8")
        csv_file = SimpleUploadedFile("test.csv", content, content_type="text/csv")
        return BankStatementImporter(csv_file, self.practice)

    def test_matches_invoice_with_custom_delimiter_and_columns(self):
        importer = self._make_custom_importer(
            [{"date": "15.01.2026", "payer": "Max Mustermann", "amount": "90,00", "ref": "MM-1"}]
        )
        results = importer.process(skip_negatives=False)
        self.assertEqual(results["matched"], 1)
        self.invoice.refresh_from_db()
        self.assertEqual(self.invoice.status, "paid")

    def test_account_mismatch_uses_configured_iban_column(self):
        importer = self._make_custom_importer(
            [{"date": "15.01.2026", "payer": "Jemand", "amount": "100,00", "ref": "Test"}],
            csv_iban="DE00000000000000000000",
        )
        results = importer.process()
        self.assertTrue(results.get("account_mismatch"))
        self.assertEqual(BankTransaction.objects.count(), 0)


class IngestTransactionTest(TestCase):
    """
    The source-agnostic half of the importer, driven without any CSV.

    These exercise the seam a bank-API fetcher would use: build the importer
    with for_account(), hand it normalized dicts, and get the same matching,
    duplicate suppression and invoice bookkeeping the CSV path gets.
    """

    def setUp(self):
        self.practice = _make_practice(slug="ingest-tx")
        self.client_obj = Client.objects.create(
            practice=self.practice, full_name="Anna Schmidt", client_code="AS"
        )
        self.invoice = Invoice.objects.create(
            practice=self.practice,
            client=self.client_obj,
            invoice_number="AS-1",
            status="sent",
            invoice_date=date(2026, 1, 1),
        )
        _make_invoice_item(self.invoice, self.practice, self.client_obj)

    def _parsed(self, **overrides):
        """Build a normalized transaction dict, as a non-CSV fetcher would."""
        parsed = {
            "transaction_date": date(2026, 1, 15),
            "value_date": date(2026, 1, 15),
            "payer_name": "Anna Schmidt",
            "payer_iban": "",
            "reference": "AS-1",
            "amount": Decimal("90.00"),
            "balance_after": Decimal("1000.00"),
        }
        parsed.update(overrides)
        return parsed

    def test_for_account_sets_normalized_iban(self):
        importer = BankStatementImporter.for_account(self.practice, "de89 3704 0044 0532 0130 00")
        self.assertEqual(importer.account_iban, PRACTICE_IBAN)

    def test_ingest_matches_invoice_without_csv(self):
        importer = BankStatementImporter.for_account(self.practice, PRACTICE_IBAN)
        transaction = importer.ingest_transaction(self._parsed(), skip_negatives=False)

        self.assertIsNotNone(transaction)
        self.assertEqual(importer.results["total"], 1)
        self.assertEqual(importer.results["matched"], 1)
        self.assertEqual(transaction.account_iban, PRACTICE_IBAN)
        self.invoice.refresh_from_db()
        self.assertEqual(self.invoice.status, "paid")
        self.assertEqual(self.invoice.paid_date, date(2026, 1, 15))

    def test_ingest_suppresses_duplicate(self):
        importer = BankStatementImporter.for_account(self.practice, PRACTICE_IBAN)
        importer.ingest_transaction(self._parsed(), skip_negatives=False)
        second = importer.ingest_transaction(self._parsed(), skip_negatives=False)

        self.assertIsNone(second)
        self.assertEqual(importer.results["total"], 2)
        self.assertEqual(importer.results["ignored"], 1)
        self.assertEqual(BankTransaction.objects.count(), 1)

    def test_ingest_routes_negative_to_expense(self):
        """Negatives take the same auto-expense path they take from CSV."""
        importer = BankStatementImporter.for_account(self.practice, PRACTICE_IBAN)
        transaction = importer.ingest_transaction(
            self._parsed(amount=Decimal("-40.00"), reference="Miete"), skip_negatives=True
        )

        # _handle_negative_row owns the row, so ingest_transaction returns None
        # even though a BankTransaction and a CompanyExpense were created.
        self.assertIsNone(transaction)
        self.assertEqual(importer.results["total"], 1)
        self.assertEqual(importer.results["needs_review"], 1)
        self.assertEqual(CompanyExpense.objects.count(), 1)
        self.assertEqual(BankTransaction.objects.get().account_iban, PRACTICE_IBAN)

    def test_csv_and_ingest_agree(self):
        """The CSV path and a hand-built dict produce the same stored row."""
        csv_importer = _make_importer(
            self.practice,
            [{"date": "15.01.2026", "payer": "Anna Schmidt", "amount": "90,00", "ref": "AS-1"}],
        )
        csv_importer.process(skip_negatives=False)
        via_csv = BankTransaction.objects.get()

        self.invoice.status = "sent"
        self.invoice.paid_date = None
        self.invoice.save()
        via_csv.delete()

        api_importer = BankStatementImporter.for_account(self.practice, PRACTICE_IBAN)
        via_api = api_importer.ingest_transaction(self._parsed(), skip_negatives=False)

        for field in (
            "transaction_date",
            "value_date",
            "payer_name",
            "reference",
            "amount",
            "balance_after",
            "account_iban",
            "match_confidence",
            "extracted_invoice_number",
        ):
            self.assertEqual(getattr(via_csv, field), getattr(via_api, field), f"{field} differs")
        self.assertEqual(via_csv.matched_invoice_id, via_api.matched_invoice_id)


class IngestFailureIsolationTest(TestCase):
    """A row whose invoice cannot be marked paid leaves no half-written state behind."""

    def setUp(self):
        self.practice = _make_practice(slug="ingest-failure")
        self.client_obj = Client.objects.create(
            practice=self.practice, full_name="Maria Musterfrau", client_code="MF"
        )
        self.paid_ok = Invoice.objects.create(
            practice=self.practice,
            client=self.client_obj,
            invoice_number="MF-1",
            status="sent",
            invoice_date=date(2026, 1, 1),
        )
        _make_invoice_item(self.paid_ok, self.practice, self.client_obj)
        # Stands in for an invoice that fails validation when marked paid.
        self.future_dated = Invoice.objects.create(
            practice=self.practice,
            client=self.client_obj,
            invoice_number="MF-2",
            status="sent",
            invoice_date=date(2026, 2, 1),
        )
        _make_invoice_item(self.future_dated, self.practice, self.client_obj)

    def _parsed(self, reference):
        return {
            "transaction_date": date(2026, 1, 15),
            "value_date": date(2026, 1, 15),
            "payer_name": "Maria Musterfrau",
            "payer_iban": "",
            "reference": reference,
            "amount": Decimal("90.00"),
            "balance_after": Decimal("1000.00"),
        }

    def test_failed_invoice_save_rolls_back_the_transaction_row(self):
        importer = BankStatementImporter.for_account(self.practice, PRACTICE_IBAN)
        with mark_paid_fails_for("MF-2"), self.assertRaises(ValidationError):
            importer.ingest_transaction(self._parsed("MF-2"), skip_negatives=False)

        # Nothing committed, so the next import retries instead of skipping
        # the row as a duplicate with the invoice still unpaid.
        self.assertFalse(BankTransaction.objects.exists())
        self.future_dated.refresh_from_db()
        self.assertEqual(self.future_dated.status, "sent")

    def test_a_transfer_before_the_invoice_date_is_recorded_and_reported(self):
        importer = BankStatementImporter.for_account(self.practice, PRACTICE_IBAN)
        importer.ingest_transaction(self._parsed("MF-2"), skip_negatives=False)

        self.future_dated.refresh_from_db()
        self.assertEqual(
            (self.future_dated.status, self.future_dated.paid_date), ("paid", date(2026, 1, 15))
        )
        self.assertEqual(importer.results["early_payments"], ["MF-2"])

    def test_csv_import_skips_only_the_failing_row(self):
        importer = _make_importer(
            self.practice,
            [
                {
                    "date": "15.01.2026",
                    "payer": "Maria Musterfrau",
                    "amount": "90,00",
                    "ref": "MF-1",
                },
                {
                    "date": "15.01.2026",
                    "payer": "Maria Musterfrau",
                    "amount": "90,00",
                    "ref": "MF-2",
                },
            ],
        )
        with mark_paid_fails_for("MF-2"):
            results = importer.process(skip_negatives=False)

        self.assertEqual(len(results["errors"]), 1)
        self.assertEqual(BankTransaction.objects.count(), 1)
        self.paid_ok.refresh_from_db()
        self.assertEqual(self.paid_ok.status, "paid")
        self.future_dated.refresh_from_db()
        self.assertEqual(self.future_dated.status, "sent")


class SelfPaymentTest(TestCase):
    def test_blank_practice_name_does_not_ignore_blank_payer(self):
        practice = _make_practice(slug="blank-name", name="")
        importer = BankStatementImporter.for_account(practice, PRACTICE_IBAN)
        transaction = importer.ingest_transaction(
            {
                "transaction_date": date(2026, 1, 15),
                "value_date": date(2026, 1, 15),
                "payer_name": "",
                "payer_iban": "",
                "reference": "Zahlung",
                "amount": Decimal("90.00"),
                "balance_after": Decimal("1000.00"),
            },
            skip_negatives=False,
        )
        self.assertEqual(transaction.match_confidence, "unmatched")


class CsvParsingTest(TestCase):
    def test_line_separator_inside_quoted_reference_stays_one_row(self):
        practice = _make_practice(slug="csv-u2028")
        header = (
            "IBAN Auftragskonto;Buchungstag;Valutadatum;"
            "Name Zahlungsbeteiligter;IBAN Zahlungsbeteiligter;"
            "Betrag;Saldo nach Buchung;Verwendungszweck"
        )
        row = f'{PRACTICE_IBAN};15.01.2026;15.01.2026;Max Mustermann;;90,00;1000,00;"Teil 1\u2028Teil 2"'
        content = f"{header}\n{row}\n".encode()
        importer = BankStatementImporter(
            SimpleUploadedFile("test.csv", content, content_type="text/csv"), practice
        )
        results = importer.process(skip_negatives=False)

        self.assertEqual(results["errors"], [])
        self.assertEqual(BankTransaction.objects.get().reference, "Teil 1\u2028Teil 2")


class PrivateContributionReuseTest(TestCase):
    def test_duplicate_hand_entered_withdrawals_do_not_abort_the_row(self):
        practice = _make_practice(slug="contrib-dup", private_bank_account=PRIVATE_IBAN)
        for _ in range(2):
            CompanyWithdrawal.objects.create(
                practice=practice,
                date=date(2026, 1, 15),
                amount=Decimal("500.00"),
                description="Einlage",
                category="contribution",
            )
        importer = BankStatementImporter.for_account(practice, PRACTICE_IBAN)
        transaction = importer.ingest_transaction(
            {
                "transaction_date": date(2026, 1, 15),
                "value_date": date(2026, 1, 15),
                "payer_name": "Max Mustermann",
                "payer_iban": PRIVATE_IBAN,
                "reference": "Einlage",
                "amount": Decimal("500.00"),
                "balance_after": Decimal("1500.00"),
            },
            skip_negatives=False,
        )
        self.assertEqual(transaction.match_confidence, "auto-contribution")
        self.assertEqual(CompanyWithdrawal.objects.filter(practice=practice).count(), 2)


class DuplicateDetectionTest(TestCase):
    """Same date, amount and reference is only a duplicate when the payer matches too."""

    def setUp(self):
        self.practice = _make_practice(slug="dedupe-payer")
        self.importer = BankStatementImporter.for_account(self.practice, PRACTICE_IBAN)

    def _parsed(self, payer_iban, amount="90.00", payer_name="Max Mustermann", reference="Danke"):
        return {
            "transaction_date": date(2026, 1, 15),
            "value_date": date(2026, 1, 15),
            "payer_name": payer_name,
            "payer_iban": payer_iban,
            "reference": reference,
            "amount": Decimal(amount),
            "balance_after": Decimal("1000.00"),
        }

    def test_two_payers_with_same_reference_are_both_kept(self):
        self.importer.ingest_transaction(
            self._parsed("DE02120300000000202051"), skip_negatives=False
        )
        self.importer.ingest_transaction(
            self._parsed("DE02500105170137075030", payer_name="Anna Schmidt"),
            skip_negatives=False,
        )
        self.assertEqual(BankTransaction.objects.count(), 2)
        self.assertEqual(self.importer.results["ignored"], 0)

    def test_same_payer_differently_formatted_is_a_duplicate(self):
        self.importer.ingest_transaction(
            self._parsed("DE02120300000000202051"), skip_negatives=False
        )
        self.importer.ingest_transaction(
            self._parsed("de02 1203 0000 0000 2020 51"), skip_negatives=False
        )
        self.assertEqual(BankTransaction.objects.count(), 1)
        self.assertEqual(self.importer.results["ignored"], 1)

    def test_missing_iban_on_either_side_is_a_duplicate(self):
        # One source may leave the counterparty IBAN out; that must not double the row.
        self.importer.ingest_transaction(self._parsed(""), skip_negatives=False)
        self.importer.ingest_transaction(
            self._parsed("DE02120300000000202051"), skip_negatives=False
        )
        self.assertEqual(BankTransaction.objects.count(), 1)

    def test_two_creditors_debiting_the_same_amount_get_two_expenses(self):
        # Reusing the first debit's expense would leave the second unbooked.
        for iban, name in (
            ("DE02120300000000202051", "Test GmbH"),
            ("DE02500105170137075030", "M. Schmidt"),
        ):
            self.importer.ingest_transaction(
                self._parsed(iban, amount="-40.00", payer_name=name, reference="Beitrag"),
                skip_negatives=False,
            )
        self.assertEqual(BankTransaction.objects.count(), 2)
        self.assertEqual(CompanyExpense.objects.filter(practice=self.practice).count(), 2)


class HostileCsvTest(TestCase):
    """Odd files answer with a result, not an exception (a 500 in the view)."""

    def setUp(self):
        self.practice = _make_practice(slug="hostile-csv")

    def _importer(self, content: bytes):
        return BankStatementImporter(
            SimpleUploadedFile("x.csv", content, content_type="text/csv"), self.practice
        )

    HEADER = (
        "IBAN Auftragskonto;Buchungstag;Valutadatum;Name Zahlungsbeteiligter;"
        "IBAN Zahlungsbeteiligter;Betrag;Saldo nach Buchung;Verwendungszweck\n"
    )

    def test_a_windows_1252_export_is_read(self):
        row = f"{PRACTICE_IBAN};15.01.2026;15.01.2026;Müller;;90,00;1000,00;Überweisung\n"
        results = self._importer((self.HEADER + row).encode("cp1252")).process()
        self.assertEqual(results["errors"], [])
        self.assertEqual(results["total"], 1)

    def test_a_utf8_export_with_a_byte_order_mark_is_read(self):
        row = f"{PRACTICE_IBAN};15.01.2026;15.01.2026;Müller;;90,00;1000,00;Überweisung\n"
        results = self._importer(b"\xef\xbb\xbf" + (self.HEADER + row).encode("utf-8")).process()
        self.assertEqual(results["errors"], [])
        self.assertEqual(results["total"], 1)

    def test_binary_junk_gives_errors_not_an_exception(self):
        results = self._importer(bytes(range(256)) * 20).process()
        self.assertTrue(results["errors"])
        self.assertEqual(BankTransaction.objects.count(), 0)

    def test_a_short_row_is_a_parse_error_not_an_exception(self):
        results = self._importer((self.HEADER + "only;two\n").encode()).process()
        self.assertTrue(results["errors"])
        self.assertEqual(BankTransaction.objects.count(), 0)

    def test_a_short_row_after_a_good_one_is_a_parse_error(self):
        good = f"{PRACTICE_IBAN};15.01.2026;15.01.2026;Max;;90,00;1000,00;Ref\n"
        results = self._importer(
            (self.HEADER + good + f"{PRACTICE_IBAN};15.01.2026\n").encode()
        ).process()
        self.assertEqual(results["total"], 2)
        self.assertEqual(len(results["errors"]), 1)

    def test_an_unterminated_quote_is_reported(self):
        results = self._importer((self.HEADER + '"' * 50000 + "\n").encode()).process()
        self.assertTrue(results["errors"])
