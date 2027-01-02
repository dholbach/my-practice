"""What deleting a row takes with it is decided in one table (P-007).

``on_delete`` is chosen field by field, and the choice is invisible in review: a
``CASCADE`` that looks harmless on a new model quietly makes "delete the practice" or
"delete the client" remove records that must be kept. ADR-0007 keeps invoices ten years
(§ 147 AO), and the records they are built from go with them.

* ``ON_DELETE`` pins the rule of every foreign key between the app's models. A new key,
  or a changed rule, fails until the table says so.
* A record held for retention (``RETAINED``) is never removed by deleting what it points
  at: its keys are ``PROTECT``. ``InvoiceItem`` goes with its invoice, and an invoice can
  only be deleted once its retention period is over (``test_invoice_lock``).

Decided (2026-12-03): ``BankTransaction`` is retained. Bank statement rows are the
vouchers the expenses and withdrawals are booked against, so a practice with imported
statements cannot be deleted. ``TaxYearNote`` (the owner's own working notes) and
``ClientInquiry`` (contacts who never became clients, so data minimisation says delete them
with the practice) stay ``CASCADE``.

What it cannot see: a key declared outside the app, and deletes done by raw SQL.
"""

from django.apps import apps
from django.db import models
from django.test import SimpleTestCase

# "Model.field": on_delete rule. Changing a rule or adding a key is a decision: edit here.
ON_DELETE = {
    "BankTransaction.client": "SET_NULL",
    "BankTransaction.linked_expense": "SET_NULL",
    "BankTransaction.linked_withdrawal": "SET_NULL",
    "BankTransaction.matched_invoice": "SET_NULL",
    "BankTransaction.practice": "PROTECT",
    "CapacityPeriod.practice": "CASCADE",
    "CaseReview.client": "CASCADE",
    "Client.practice": "PROTECT",
    "ClientAlias.client": "CASCADE",
    "ClientDocument.client": "CASCADE",
    "ClientInquiry.converted_client": "SET_NULL",
    "ClientInquiry.practice": "CASCADE",
    "ClientNote.client": "CASCADE",
    "ClinicalFact.client": "CASCADE",
    "ClinicalFact.source_session": "SET_NULL",
    "ClinicalFact.superseded_by": "SET_NULL",
    "CompanyExpense.practice": "PROTECT",
    "CompanyWithdrawal.practice": "PROTECT",
    "ExpenseCategoryRule.practice": "PROTECT",
    "ExpenseReceipt.expense": "CASCADE",
    "GoogleCalendarToken.practice": "CASCADE",
    "Invoice.client": "PROTECT",
    "Invoice.practice": "PROTECT",
    "InvoiceItem.invoice": "CASCADE",
    "InvoiceItem.service_type": "PROTECT",
    "InvoiceItem.session": "PROTECT",
    "IssuedInvoicePdf.invoice": "CASCADE",
    "Leistungserfassung.session": "PROTECT",
    "Leistungserfassung.ziffer": "PROTECT",
    "MarketingPeriod.practice": "CASCADE",
    "PaymentAllocation.bank_transaction": "CASCADE",
    "PaymentAllocation.invoice": "PROTECT",
    "InvoiceEvent.client": "CASCADE",
    "InvoiceEvent.invoice": "CASCADE",
    "PendingCalendarEvent.matched_client": "SET_NULL",
    "PendingCalendarEvent.practice": "CASCADE",
    "PendingCalendarEvent.session": "SET_NULL",
    "PendingCalendarEvent.suggested_service_type": "SET_NULL",
    "PracticeTodo.practice": "PROTECT",
    "RecoveryCode.device": "CASCADE",
    "ScratchItem.client": "CASCADE",
    "ScratchItem.covered_in_session": "SET_NULL",
    "ServiceType.practice": "PROTECT",
    "Session.client": "PROTECT",
    "SessionLog.session": "CASCADE",
    "SupervisionItem.client": "CASCADE",
    "TaxYearNote.practice": "CASCADE",
    "TimeOffNotice.client": "CASCADE",
    "TimeOffNotice.time_off": "CASCADE",
    "UserPractice.practice": "CASCADE",
}

# Records held for retention: nothing they point at may take them along when deleted.
RETAINED = {
    "BankTransaction",
    "Invoice",
    "Session",
    "CompanyExpense",
    "CompanyWithdrawal",
    "Leistungserfassung",
}


def _foreign_keys() -> dict[str, str]:
    rules = {}
    for model in apps.get_app_config("my_practice").get_models():
        for field in model._meta.get_fields():
            if (
                field.is_relation
                and field.concrete
                and (field.many_to_one or field.one_to_one)
                and field.related_model._meta.app_label == "my_practice"
            ):
                rules[f"{model.__name__}.{field.name}"] = field.remote_field.on_delete.__name__
    return rules


class OnDeleteRulesTests(SimpleTestCase):
    def test_every_foreign_key_has_its_rule_in_the_table(self):
        actual = _foreign_keys()
        self.assertEqual(
            {k: v for k, v in actual.items() if ON_DELETE.get(k) != v},
            {},
            "a new key, or a changed on_delete: decide it, then edit ON_DELETE",
        )
        self.assertEqual(sorted(set(ON_DELETE) - set(actual)), [], "stale entry, remove it")

    def test_retained_records_are_protected_from_what_they_point_at(self):
        offenders = {
            key: rule
            for key, rule in _foreign_keys().items()
            if key.split(".")[0] in RETAINED and rule == models.CASCADE.__name__
        }
        self.assertEqual(offenders, {}, "deleting the target would delete a retained record")
