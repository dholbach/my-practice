"""
Bank statement import and matching utilities.

Handles CSV parsing, invoice number extraction, and automatic payment matching.
"""

import csv
import io
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from django.core.exceptions import ValidationError
from django.db import DatabaseError, transaction
from django.utils.translation import gettext as _

from ..models import (
    BankTransaction,
    ClientAlias,
    CompanyExpense,
    CompanyWithdrawal,
    ExpenseCategoryRule,
    Invoice,
)
from .payment_allocation import settle_invoices

# Bank amounts and invoice totals are compared to the cent: a difference below this
# counts as the same amount, anything from it upwards as a different one.
AMOUNT_TOLERANCE = Decimal("0.01")


def amounts_match(first: Decimal, second: Decimal) -> bool:
    """True if two amounts are the same to the cent (the importer's exact-match rule)."""
    return abs(first - second) < AMOUNT_TOLERANCE


# What BankTransaction.amount and balance_after (max_digits=10, decimal_places=2) hold.
MAX_AMOUNT = Decimal(10) ** 8


class BankStatementImporter:
    """
    Import and match bank transactions from CSV files.

    The delimiter and column headers are read from the practice's
    csv_delimiter/csv_column_* settings (Practice model), so any bank's
    export can be supported without touching code. Defaults match GLS
    Bank's export format.

    Format details (defaults, all configurable per practice):
    - Encoding: UTF-8
    - Delimiter: Semicolon (;)
    - Decimal separator: Comma (,)
    - Date format: DD.MM.YYYY

    Usage:
        importer = BankStatementImporter(csv_file, practice)
        results = importer.process()
    """

    # Invoice number extraction patterns (priority order). The digit run is
    # bounded so a match always fits Invoice.invoice_number and
    # BankTransaction.extracted_invoice_number (max_length=20): the reference
    # is written by whoever sends the transfer, and an over-long token used to
    # reach the INSERT and abort the whole import.
    INVOICE_PATTERNS = [
        # Pattern 1: Direct codes (XX-1, YY-2, AB-3)
        r"\b([A-Z]{2,4}-\d{1,15})\b",
        # Pattern 2: with a keyword prefix before the code (see the German/
        # English invoice-label variants in the regex below)
        r"(?:Rechnung|Invoice|ReNr|Re)\s*(?:Nr\.?|No\.?)?\s*([A-Z]{2,4}-\d{1,15})\b",
        # Pattern 3: In context (3x Therapie CD-4)
        r"Therapie\s+([A-Z]{2,4}-\d{1,15})\b",
    ]

    # Keywords for salary / owner-pay withdrawal detection
    WITHDRAWAL_KEYWORDS = [
        "entnahme",
        "unternehmerlohn",
        "payr",
        "gehalt",
    ]

    # Keywords for correction / reversal detection
    CORRECTION_KEYWORDS = [
        "fehlbuchung",
        "korrektur",
        "storno",
        "rückbuchung",
        "ausgleich",
    ]

    @staticmethod
    def _normalize_iban(iban: str) -> str:
        """Normalize IBAN by removing spaces and uppercasing."""
        return iban.replace(" ", "").upper()

    def _is_private_account(self, payer_iban: str, reference: str) -> bool:
        """True if the practice's private account is the payer or is named in the reference.

        Banks embed IBANs in the reference text as well as in the payer field, so both
        count. Always False when no private account is configured.
        """
        return bool(
            self.private_iban
            and (
                self._normalize_iban(payer_iban) == self.private_iban
                or self.private_iban in self._normalize_iban(reference)
            )
        )

    @staticmethod
    def _has_keyword(reference: str, keywords: list[str]) -> bool:
        """True if any of the (lowercase) keywords occurs in the reference, ignoring case."""
        reference_lower = reference.lower()
        return any(keyword in reference_lower for keyword in keywords)

    @classmethod
    def for_account(cls, practice, account_iban: str) -> "BankStatementImporter":
        """
        Build an importer for a non-CSV source (e.g. a bank API fetcher).

        ``process()`` is unavailable on the result — there is no file to read
        and no CSV header to validate the account against — so the caller is
        responsible for producing normalized dicts and feeding them to
        ``ingest_transaction()`` itself. The account IBAN is supplied up front
        because it would otherwise be read from the CSV by
        ``_validate_csv_account()``.

        Args:
            practice: Practice instance for scoping
            account_iban: IBAN of the account the transactions belong to

        Returns:
            An importer with only the source-agnostic half wired up.
        """
        importer = cls(None, practice)
        importer.account_iban = cls._normalize_iban(account_iban)
        return importer

    def __init__(self, csv_file, practice):
        """
        Initialize importer.

        Args:
            csv_file: File object with CSV content, or None when the
                transactions come from somewhere other than a CSV upload
                (see ``for_account()``)
            practice: Practice instance for scoping
        """
        self.csv_file = csv_file
        self.practice = practice
        # Normalized private IBAN for withdrawal/contribution detection
        self.private_iban = (
            self._normalize_iban(practice.private_bank_account)
            if practice.private_bank_account
            else ""
        )
        # IBAN of the source account from the CSV (populated during process())
        self.account_iban: str = ""
        self.results: dict[str, Any] = {
            "total": 0,
            "matched": 0,
            "unmatched": 0,
            "needs_review": 0,
            "ignored": 0,
            "errors": [],
            "early_payments": [],
            "transactions": [],
        }

    def parse_german_decimal(self, value: str) -> Decimal:
        """
        Parse German decimal format to Decimal.

        Args:
            value: String like "90,00", "-300,00", or "1.234,56" (with a "." thousands
                separator, as German bank exports use for amounts >= 1000)

        Returns:
            Decimal object

        Raises:
            InvalidOperation: If parsing fails
        """
        # German format uses "." as thousands separator and "," as decimal separator.
        normalized = value.replace(".", "").replace(",", ".")
        amount = Decimal(normalized)
        # Decimal() also accepts "NaN" and "Infinity"; a NaN amount would make
        # the later "amount < 0" comparison raise mid-import.
        if not amount.is_finite():
            raise InvalidOperation(f"Not a finite amount: {value!r}")
        # Decimal() also takes exponents ("1E+999999"); a value the amount column
        # cannot hold failed only on save, which aborted the whole import.
        if abs(amount) >= MAX_AMOUNT:
            raise InvalidOperation(f"Amount out of range: {value!r}")
        return amount

    def parse_german_date(self, value: str) -> "date":
        """
        Parse German date format to datetime.

        Args:
            value: String like "02.02.2026"

        Returns:
            datetime.date object

        Raises:
            ValueError: If parsing fails
        """
        return datetime.strptime(value, "%d.%m.%Y").date()

    def extract_invoice_number(self, reference: str) -> str | None:
        """
        Extract invoice number from reference text using regex patterns.

        Args:
            reference: Payment reference text (Verwendungszweck)

        Returns:
            Extracted invoice number (uppercase) or None

        Examples:
            "XX-1" → "XX-1"
            "Rechnung Nr. YY-2" → "YY-2"
            "3x Therapie CD-4" → "CD-4"
            "Mi 9-10" → None
        """
        for pattern in self.INVOICE_PATTERNS:
            match = re.search(pattern, reference, re.IGNORECASE)
            if match:
                # Extract captured group and normalize to uppercase
                invoice_number = match.group(1).upper()
                return invoice_number
        return None

    def find_matching_invoice(
        self, invoice_number: str, amount: Decimal, payer_name: str
    ) -> tuple[Invoice, BankTransaction.Confidence] | None:
        """
        Find invoice matching the extracted number and amount exactly.

        Uses fuzzy name matching via ClientAlias for name variations
        (parent payments, legal name changes, bank account differences).

        Args:
            invoice_number: Extracted invoice number
            amount: Transaction amount (must match exactly)
            payer_name: Name from bank statement

        Returns:
            Tuple of (Invoice, confidence) or None
            Confidence values: "exact" (direct match), "fuzzy" (via alias)
        """
        try:
            # Find invoice by number with exact amount
            invoice = Invoice.objects.filter(
                practice=self.practice,
                invoice_number=invoice_number,
                status=Invoice.Status.SENT,  # Only match unpaid invoices
            ).first()

            if not invoice:
                return None

            # Calculate invoice total
            invoice_total = invoice.calculate_total()

            # Require exact amount match (no tolerance)
            if not amounts_match(invoice_total, amount):
                return None

            # Direct match
            if invoice.client.full_name.lower() == payer_name.lower():
                return (invoice, BankTransaction.Confidence.EXACT)

            # Fuzzy match via ClientAlias
            alias = ClientAlias.objects.filter(
                client=invoice.client, alias_name__iexact=payer_name
            ).first()

            if alias:
                return (invoice, BankTransaction.Confidence.FUZZY)

            # Amount matches but name doesn't - still return as exact
            # (user can create alias if needed)
            return (invoice, BankTransaction.Confidence.EXACT)

        except Invoice.MultipleObjectsReturned:
            # Should not happen with unique invoice_number
            return None

    def detect_and_create_financial_record(
        self, transaction_date, amount, reference, payer_iban: str = "", payer_name: str = ""
    ) -> dict | None:
        """
        Detect if a negative transaction is a withdrawal or expense and create it.

        Detection priority and category assignment:
        - IBAN match + correction keywords → CompanyWithdrawal(correction)
        - IBAN match + salary keywords    → CompanyWithdrawal(salary)
        - IBAN match, no keywords         → CompanyWithdrawal(private_transfer)
        - No IBAN configured, correction keywords → CompanyWithdrawal(correction)
        - No IBAN configured, salary keywords    → CompanyWithdrawal(salary)
        - Otherwise → CompanyExpense, category from a learned ExpenseCategoryRule
          for this counterparty if one exists, else "other"

        Args:
            transaction_date: Date of transaction
            amount: Transaction amount (negative)
            reference: Transaction reference text
            payer_iban: IBAN of the counterparty (recipient for outgoing payments)
            payer_name: Name of the counterparty, used as a fallback categorization key

        Returns:
            Dictionary with type and created record, or None if not auto-created
        """
        abs_amount = abs(amount)

        # IBAN-based detection: if the private account is configured and the
        # transaction goes to/from it (via payer_iban field OR mention in reference
        # text), it's treated as a private-account transaction.
        iban_match = self._is_private_account(payer_iban, reference)

        # Keyword sub-classification — used to assign category regardless of how
        # the withdrawal was detected (IBAN or fallback).
        salary_keyword_hit = self._has_keyword(reference, self.WITHDRAWAL_KEYWORDS)
        correction_keyword_hit = self._has_keyword(reference, self.CORRECTION_KEYWORDS)

        # Keyword fallback: only fires when no private IBAN is configured, to avoid
        # false positives on client payments that mention salary-related words.
        keyword_match = not self.private_iban and (salary_keyword_hit or correction_keyword_hit)

        is_withdrawal = iban_match or keyword_match

        if is_withdrawal:
            # Check if withdrawal already exists
            # Only a record no transaction claims yet (one entered by hand, or
            # left over from a cleared import); one already linked belongs to a
            # different booking with the same date, amount and text.
            existing_withdrawal = CompanyWithdrawal.objects.filter(
                practice=self.practice,
                date=transaction_date,
                amount=abs_amount,
                description=reference,
                bank_transactions__isnull=True,
            ).first()

            if existing_withdrawal:
                return {"type": "CompanyWithdrawal", "record": existing_withdrawal}

            # Category priority:
            # 1. Correction keywords (fehlbuchung/storno) → correction
            # 2. Salary keywords (entnahme/gehalt) → salary
            # 3. IBAN match only (pure capital transfer, no keywords) → private_transfer
            if correction_keyword_hit:
                withdrawal_category = "correction"
            elif salary_keyword_hit:
                withdrawal_category = "salary"
            else:
                withdrawal_category = "private_transfer"
            withdrawal = CompanyWithdrawal.objects.create(
                practice=self.practice,
                date=transaction_date,
                amount=abs_amount,
                description=reference,
                category=withdrawal_category,
            )
            return {"type": "CompanyWithdrawal", "record": withdrawal}
        else:
            # Check if expense already exists
            existing_expense = CompanyExpense.objects.filter(
                practice=self.practice,
                date=transaction_date,
                amount=abs_amount,
                description=reference,
                bank_transactions__isnull=True,
            ).first()

            if existing_expense:
                return {"type": "CompanyExpense", "record": existing_expense}

            # Create CompanyExpense for other negative amounts, using a learned
            # category for this counterparty when one is on file.
            match_key = build_counterparty_key(payer_iban, payer_name)
            rule = (
                ExpenseCategoryRule.objects.filter(
                    practice=self.practice, match_key=match_key
                ).first()
                if match_key
                else None
            )
            expense = CompanyExpense.objects.create(
                practice=self.practice,
                date=transaction_date,
                amount=abs_amount,
                description=reference,
                category=rule.category if rule else "other",
                has_invoice=False,
                is_tax_deductible=True,
            )
            return {"type": "CompanyExpense", "record": expense}

    def parse_csv_row(self, row: dict[str, str]) -> dict | None:
        """
        Parse a single CSV row into transaction data.

        Args:
            row: Dictionary with CSV column headers as keys

        Returns:
            Dictionary with parsed transaction data or None if parsing fails
        """
        practice = self.practice
        required = (
            practice.csv_column_date,
            practice.csv_column_value_date,
            practice.csv_column_payer_name,
            practice.csv_column_reference,
            practice.csv_column_amount,
            practice.csv_column_balance,
        )
        try:
            # A short row leaves its missing columns as None; refuse it as a parse error.
            if any(row[column] is None for column in required):
                return None
            return {
                "transaction_date": self.parse_german_date(row[practice.csv_column_date]),
                "value_date": self.parse_german_date(row[practice.csv_column_value_date]),
                "payer_name": row[practice.csv_column_payer_name],
                "payer_iban": row.get(practice.csv_column_payer_iban, ""),
                "reference": row[practice.csv_column_reference],
                "amount": self.parse_german_decimal(row[practice.csv_column_amount]),
                "balance_after": self.parse_german_decimal(row[practice.csv_column_balance]),
            }
        except KeyError, ValueError, InvalidOperation, AttributeError:
            return None

    def _validate_csv_account(self, rows: list) -> bool:
        """Verify the CSV belongs to this practice's bank account. Returns False and sets error if mismatch."""
        if not rows:
            return True
        # A short row has no value for the column at all (None, not "").
        csv_account_iban = (rows[0].get(self.practice.csv_column_account_iban) or "").strip()
        self.account_iban = csv_account_iban
        practice_iban_norm = self._normalize_iban(self.practice.iban)
        csv_iban_norm = self._normalize_iban(csv_account_iban)
        if csv_iban_norm and practice_iban_norm and csv_iban_norm != practice_iban_norm:
            self.results["errors"].append(
                _(
                    "Wrong account: the CSV file belongs to IBAN %(csv_iban)s, "
                    "expected the practice IBAN %(practice_iban)s. Import aborted."
                )
                % {"csv_iban": csv_account_iban, "practice_iban": self.practice.iban}
            )
            self.results["account_mismatch"] = True
            return False
        return True

    def _is_duplicate(self, parsed: dict) -> bool:
        """
        Whether this transaction is already stored.

        Same booking date, amount and reference is not enough on its own: two
        clients paying the same amount with the same reference on one day are
        two payments, and the second used to be dropped without a trace. The
        payer IBAN has to match too. An IBAN missing on either side still
        counts as a match, so a row seen once through a source that leaves the
        IBAN out and once through one that fills it in is not stored twice.
        """
        payer_iban = self._normalize_iban(parsed["payer_iban"])
        stored_ibans = (
            BankTransaction.objects.for_practice(self.practice)
            .filter(
                transaction_date=parsed["transaction_date"],
                amount=parsed["amount"],
                reference=parsed["reference"],
            )
            .values_list("payer_iban", flat=True)
        )
        return any(
            not payer_iban or not stored or self._normalize_iban(stored) == payer_iban
            for stored in stored_ibans
        )

    def _handle_negative_row(self, parsed: dict, skip_negatives: bool) -> bool:
        """Handle a negative-amount row. Returns True if fully processed (caller should continue)."""
        if self._is_duplicate(parsed):
            self.results["ignored"] += 1
            return True

        withdrawal_or_expense = self.detect_and_create_financial_record(
            parsed["transaction_date"],
            parsed["amount"],
            parsed["reference"],
            payer_iban=parsed["payer_iban"],
            payer_name=parsed["payer_name"],
        )
        if withdrawal_or_expense:
            record_type = withdrawal_or_expense["type"]
            record = withdrawal_or_expense["record"]
            if record_type == "CompanyWithdrawal":
                match_confidence, linked_expense, linked_withdrawal = (
                    BankTransaction.Confidence.AUTO_WITHDRAWAL,
                    None,
                    record,
                )
            else:
                match_confidence, linked_expense, linked_withdrawal = (
                    BankTransaction.Confidence.AUTO_EXPENSE,
                    record,
                    None,
                )
            BankTransaction.objects.create(
                practice=self.practice,
                transaction_date=parsed["transaction_date"],
                value_date=parsed["value_date"],
                payer_name=parsed["payer_name"],
                payer_iban=parsed["payer_iban"],
                reference=parsed["reference"],
                amount=parsed["amount"],
                balance_after=parsed["balance_after"],
                account_iban=self.account_iban,
                match_confidence=match_confidence,
                linked_expense=linked_expense,
                linked_withdrawal=linked_withdrawal,
                notes=f"Auto-created {record_type}: {record}",
                processed=record_type == "CompanyWithdrawal",
            )
            # Auto-withdrawals are trusted (own-IBAN transfers); only expenses need review.
            if record_type != "CompanyWithdrawal":
                self.results["needs_review"] += 1
            return True

        if skip_negatives:
            self.results["ignored"] += 1
            return True

        return False

    def _classify_transaction(
        self,
        parsed: dict,
        is_private_contribution: bool,
        is_self_payment: bool,
        invoice_number: str | None,
    ) -> tuple[str, str, Invoice | None, CompanyWithdrawal | None]:
        """Classify a transaction and update result counters. Returns (confidence, notes, matched_invoice, linked_withdrawal)."""
        confidence = BankTransaction.Confidence.UNMATCHED
        notes = ""
        linked_withdrawal = None
        matched_invoice = None

        if is_private_contribution:
            correction_keyword_hit = self._has_keyword(
                parsed["reference"], self.CORRECTION_KEYWORDS
            )
            # Positive transactions from private IBAN with a correction keyword
            # (e.g. "Fehlbuchung") are bank errors, not real contributions.
            if correction_keyword_hit:
                withdrawal_category = "correction"
                confidence = BankTransaction.Confidence.AUTO_CORRECTION
                notes = _("Erroneous booking / correction from private account")
            else:
                withdrawal_category = "contribution"
                confidence = BankTransaction.Confidence.AUTO_CONTRIBUTION
                notes = _("Capital contribution from private account")
            # Only create for positive (incoming) amounts
            if parsed["amount"] > 0:
                # filter().first() rather than get_or_create(): the model has no
                # uniqueness here, and two identical hand-entered withdrawals
                # would make get_or_create raise on every import of this row.
                withdrawal_fields = {
                    "practice": self.practice,
                    "date": parsed["transaction_date"],
                    "amount": parsed["amount"],
                    "description": parsed["reference"],
                }
                linked_withdrawal = CompanyWithdrawal.objects.filter(
                    **withdrawal_fields, bank_transactions__isnull=True
                ).first() or CompanyWithdrawal.objects.create(
                    **withdrawal_fields, category=withdrawal_category
                )
                # Trusted like auto-withdrawals: no review page lists these rows.
            else:
                self.results["needs_review"] += 1
        elif is_self_payment:
            confidence = BankTransaction.Confidence.IGNORED
            notes = _("Own payment (capital contribution), ignored automatically")
            self.results["ignored"] += 1
        elif invoice_number:
            match_result = self.find_matching_invoice(
                invoice_number, parsed["amount"], parsed["payer_name"]
            )
            if match_result:
                matched_invoice, confidence = match_result
                self.results["matched"] += 1
            else:
                self.results["unmatched"] += 1
        else:
            self.results["unmatched"] += 1

        return confidence, notes, matched_invoice, linked_withdrawal

    @staticmethod
    def _decode(raw: bytes) -> str:
        """Text of a bank export: UTF-8 (with or without BOM), else Windows-1252.

        German banks often export Windows-1252 or ISO-8859-1; Latin-1 maps every byte, so
        the last fallback cannot fail and leaves bad rows to the row checks.
        """
        for encoding in ("utf-8-sig", "cp1252", "latin-1"):
            try:
                return raw.decode(encoding)
            except UnicodeDecodeError:
                continue
        raise AssertionError("latin-1 decodes every byte")

    @transaction.atomic
    def process(self, skip_negatives: bool = True) -> dict[str, Any]:
        """
        Process CSV file and match transactions to invoices.

        Args:
            skip_negatives: If True, ignore negative amounts (expenses)

        Returns:
            Dictionary with processing results
        """
        content = self._decode(self.csv_file.read())
        # newline="" leaves line endings to the csv module, which honours
        # quoting. str.splitlines() would also split on \x0b, \x1c-\x1e,
        # \x85 and \u2028 inside a quoted reference.
        try:
            rows = list(
                csv.DictReader(
                    io.StringIO(content, newline=""), delimiter=self.practice.csv_delimiter
                )
            )
        except csv.Error:
            self.results["errors"].append(_("The file is not a readable CSV."))
            return self.results

        if not self._validate_csv_account(rows):
            return self.results

        for row in rows:
            parsed = self.parse_csv_row(row)
            if not parsed:
                self.results["total"] += 1
                self.results["errors"].append(_("Failed to parse row: %(row)s") % {"row": row})
                continue

            try:
                self.ingest_transaction(parsed, skip_negatives=skip_negatives)
            except (DatabaseError, ValidationError) as exc:
                # ingest_transaction is its own savepoint, so only this row is
                # rolled back; one bad row must not discard the whole statement.
                self.results["errors"].append(
                    _("Row from %(date)s over %(amount)s could not be imported: %(error)s")
                    % {
                        "date": parsed["transaction_date"].strftime("%d.%m.%Y"),
                        "amount": parsed["amount"],
                        "error": exc,
                    }
                )

        return self.results

    @transaction.atomic
    def ingest_transaction(
        self, parsed: dict[str, Any], skip_negatives: bool = True
    ) -> "BankTransaction | None":
        """
        Classify one already-parsed transaction and record it.

        This is the source-agnostic half of the import: everything from the
        duplicate check onwards depends only on the normalized dict, never on
        where it came from. ``process()`` feeds it rows parsed from CSV; a
        fetcher for a bank API can build the same dict and call this directly
        (see ``for_account()``).

        Args:
            parsed: Normalized transaction dict with the keys produced by
                ``parse_csv_row``: transaction_date, value_date, payer_name,
                payer_iban, reference, amount, balance_after
            skip_negatives: If True, ignore negative amounts (expenses)

        Returns:
            The created BankTransaction, or None if the row was ignored as a
            duplicate or handled as a negative/expense row.

        Atomic: the BankTransaction and the invoice it marks paid are written
        together or not at all. A caller outside ``process()`` has no
        surrounding transaction, and a committed match whose invoice save then
        failed would be skipped as a duplicate on every later import, leaving
        the invoice unpaid for good.
        """
        self.results["total"] += 1

        payer_name_lower = parsed["payer_name"].lower().strip()
        practice_name_lower = self.practice.name.lower().strip()
        # A blank practice name would otherwise equal every blank payer name.
        is_self_payment = bool(practice_name_lower) and payer_name_lower == practice_name_lower

        # IBAN-based capital contribution detection takes priority over name matching.
        # Check both the payer_iban field AND the reference text (bank embeds IBANs there).
        is_private_contribution = self._is_private_account(
            parsed["payer_iban"], parsed["reference"]
        )

        if parsed["amount"] < 0 and self._handle_negative_row(parsed, skip_negatives):
            return None

        # Duplicate check for non-negative (and unhandled negative) rows
        if self._is_duplicate(parsed):
            self.results["ignored"] += 1
            return None

        invoice_number = self.extract_invoice_number(parsed["reference"])
        confidence, notes, matched_invoice, linked_withdrawal = self._classify_transaction(
            parsed, is_private_contribution, is_self_payment, invoice_number
        )

        bank_transaction = BankTransaction.objects.create(
            practice=self.practice,
            transaction_date=parsed["transaction_date"],
            value_date=parsed["value_date"],
            payer_name=parsed["payer_name"],
            payer_iban=parsed["payer_iban"],
            reference=parsed["reference"],
            amount=parsed["amount"],
            balance_after=parsed["balance_after"],
            account_iban=self.account_iban,
            matched_invoice=matched_invoice,
            match_confidence=confidence,
            extracted_invoice_number=invoice_number or "",
            linked_withdrawal=linked_withdrawal,
            notes=notes,
            processed=matched_invoice is not None or linked_withdrawal is not None,
        )

        if matched_invoice:
            settle_invoices(bank_transaction, [matched_invoice], confidence=confidence)
            if matched_invoice.paid_before_invoice_date:
                self.results["early_payments"].append(matched_invoice.invoice_number)

        self.results["transactions"].append(bank_transaction)
        return bank_transaction


def build_counterparty_key(payer_iban: str, payer_name: str) -> str | None:
    """
    Build the ExpenseCategoryRule.match_key for a bank counterparty.

    IBAN is preferred when present (more reliable than free-text names on
    statements); falls back to the normalized payer name. Returns None when
    neither is available.
    """
    normalized_iban = BankStatementImporter._normalize_iban(payer_iban) if payer_iban else ""
    if normalized_iban:
        return f"iban:{normalized_iban}"
    # Capped to fit ExpenseCategoryRule.match_key (max_length=200); payer_name
    # allows 200 characters on its own, so the prefixed key could overflow.
    normalized_name = payer_name.strip().lower()[: 200 - len("name:")]
    return f"name:{normalized_name}" if normalized_name else None
