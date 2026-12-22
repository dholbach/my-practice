"""P-008: the invoice email and the payment reminder say what already arrived in instalments.

The builders are bilingual authored text, so every assertion is on distinguishing
German or English wording, never on "some note exists".
"""

from datetime import date
from decimal import Decimal

from ..models import Client
from ..utils.email_utils import get_invoice_email_content, get_payment_reminder_email_content
from ..utils.formatting import format_currency_de
from ..utils.payment_allocation import allocate_payment, assign_to_client
from .test_bank_matching import BankMatchingBase


class InstalmentNoteBase(BankMatchingBase):
    """make_invoice builds a sent 90.00 invoice; the client speaks ``language``."""

    def invoice_in(self, language, number="AA-1"):
        invoice = self.make_invoice(number)
        Client.objects.filter(pk=invoice.client_id).update(language=language)
        invoice.refresh_from_db()
        return invoice

    def pay(self, invoice, amount, day=date(2026, 2, 1), on_account=False):
        transfer = self.make_transaction(day=day)
        transfer.amount = Decimal(amount)
        transfer.save()
        if on_account:
            assign_to_client(transfer, invoice.client, confidence="manual")
        else:
            allocate_payment(transfer, [(invoice, Decimal(amount))], confidence="manual")
        return transfer


class InvoiceEmailNoteTests(InstalmentNoteBase):
    def test_nothing_is_added_when_nothing_arrived(self):
        for language in ("de", "en"):
            with self.subTest(language=language):
                invoice = self.invoice_in(language, number=f"N{language[0].upper()}-1")
                _, body = get_invoice_email_content(invoice, self.practice)
                self.assertNotIn("Bisher", body)
                self.assertNotIn("so far", body)

    def test_received_and_open_in_german(self):
        invoice = self.invoice_in("de")
        self.pay(invoice, "30.00")
        _, body = get_invoice_email_content(invoice, self.practice)
        self.assertIn(
            f"Bisher auf diese Rechnung eingegangen: {format_currency_de(Decimal('30'))}. "
            f"Noch offen: {format_currency_de(Decimal('60'))}.",
            body,
        )

    def test_received_and_open_in_english(self):
        invoice = self.invoice_in("en")
        self.pay(invoice, "30.00")
        _, body = get_invoice_email_content(invoice, self.practice)
        self.assertIn(
            f"Received on this invoice so far: {format_currency_de(Decimal('30'))}. "
            f"Still open: {format_currency_de(Decimal('60'))}.",
            body,
        )

    def test_money_on_account_is_mentioned_in_both_languages(self):
        for language, expected in (
            ("de", "Bisher als Guthaben gezahlt, noch keiner Rechnung zugeordnet"),
            ("en", "Paid on account so far, not yet applied to an invoice"),
        ):
            with self.subTest(language=language):
                invoice = self.invoice_in(language, number=f"M{language[0].upper()}-1")
                self.pay(invoice, "40.00", on_account=True)
                _, body = get_invoice_email_content(invoice, self.practice)
                self.assertIn(f"{expected}: {format_currency_de(Decimal('40'))}.", body)

    def test_the_note_comes_before_a_custom_message_and_the_signature(self):
        invoice = self.invoice_in("de")
        self.pay(invoice, "30.00")
        _, body = get_invoice_email_content(invoice, self.practice, custom_message="Bis bald!")
        self.assertLess(body.index("Bisher auf diese Rechnung"), body.index("Bis bald!"))
        self.assertLess(body.index("Bis bald!"), body.index("-- \n"))


class PaymentReminderNoteTests(InstalmentNoteBase):
    def test_the_total_outstanding_is_what_is_still_owed(self):
        invoice = self.invoice_in("de")
        self.pay(invoice, "30.00")
        _, body = get_payment_reminder_email_content(invoice.client, self.practice, [invoice])
        self.assertIn(f"Gesamtbetrag offen: {format_currency_de(Decimal('60'))}", body)
        self.assertIn(f"(davon bezahlt: {format_currency_de(Decimal('30'))})", body)

    def test_english_reminder(self):
        invoice = self.invoice_in("en")
        self.pay(invoice, "30.00")
        _, body = get_payment_reminder_email_content(invoice.client, self.practice, [invoice])
        self.assertIn(f"Total outstanding: {format_currency_de(Decimal('60'))}", body)
        self.assertIn(f"(paid: {format_currency_de(Decimal('30'))})", body)

    def test_money_on_account_is_shown_under_the_total(self):
        invoice = self.invoice_in("de")
        self.pay(invoice, "40.00", on_account=True)
        _, body = get_payment_reminder_email_content(invoice.client, self.practice, [invoice])
        self.assertIn(
            f"Gesamtbetrag offen: {format_currency_de(Decimal('90'))}\n"
            f"Als Guthaben gezahlt, noch keiner Rechnung zugeordnet: {format_currency_de(Decimal('40'))}",
            body,
        )

    def test_a_reminder_without_instalments_reads_as_before(self):
        invoice = self.invoice_in("de")
        _, body = get_payment_reminder_email_content(invoice.client, self.practice, [invoice])
        self.assertIn(f"Gesamtbetrag offen: {format_currency_de(Decimal('90'))}", body)
        self.assertNotIn("davon bezahlt", body)
        self.assertNotIn("Guthaben", body)
