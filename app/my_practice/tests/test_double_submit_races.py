"""The same form sent twice at once must not bill or book anything twice."""

from datetime import date
from decimal import Decimal

from django.core import mail
from django.urls import reverse

from ..models import (
    BankTransaction,
    CompanyExpense,
    Invoice,
    InvoiceItem,
    ServiceType,
    Session,
)
from ..utils.calendar_import_helpers import bill_session
from .race_helpers import RaceTestCase
from .test_bank_matching import BankMatchingFixtures
from .test_helpers import (
    create_test_client,
    create_test_invoice,
    create_test_user,
    login_to_practice,
)


class DoubleSubmitRaceTests(BankMatchingFixtures, RaceTestCase):
    def setUp(self):
        super().setUp()
        self.user = create_test_user(self.practice, username=self.USERNAME)

    def poster(self, name, data=None, args=()):
        """A function posting the form from a browser of its own."""
        http = login_to_practice(self.user, self.practice)
        return lambda: http.post(reverse(name, args=args), data or {})

    def unbilled_session(self):
        ServiceType.objects.create(
            practice=self.practice,
            code=ServiceType.THERAPY_60,
            name="Therapy 60min",
            default_duration=60,
        )
        client = create_test_client(self.practice, code="AA")
        return Session.objects.create(client=client, session_date=date(2026, 1, 5), duration=60)

    def test_cancel_and_correct_twice_makes_one_correction(self):
        invoice = self.make_invoice("AA-1")

        error = self.race(
            invoice,
            self.poster("invoice_cancel_and_correct", args=[invoice.pk]),
            self.poster("invoice_cancel_and_correct", args=[invoice.pk]),
        )

        self.assertIsNone(error)
        self.assertEqual(
            sorted(self.practice.invoices.values_list("invoice_number", "status")),
            [("AA-1", "cancelled"), ("AA-2", "draft")],
        )

    def test_a_double_click_sends_the_invoice_once(self):
        client = create_test_client(self.practice, code="AA", email="mail@example.com")
        invoice = create_test_invoice(client, "AA-1")
        send = {"data": {"quick_send": "1"}, "args": [invoice.pk]}

        error = self.race(
            invoice,
            self.poster("send_invoice_email", **send),
            self.poster("send_invoice_email", **send),
        )

        self.assertIsNone(error)
        self.assertEqual(len(mail.outbox), 1)

    def test_a_session_is_added_to_one_of_two_invoices(self):
        session = self.unbilled_session()
        first = create_test_invoice(session.client, "AA-1")
        second = create_test_invoice(session.client, "AA-2")
        data = {"session_ids": [session.pk]}

        error = self.race(
            session,
            self.poster("invoice_add_sessions", data, args=[first.pk]),
            self.poster("invoice_add_sessions", data, args=[second.pk]),
        )

        self.assertIsNone(error)
        self.assertEqual(InvoiceItem.objects.get(session=session).invoice, first)

    def test_no_new_invoice_for_a_session_billed_in_the_meantime(self):
        session = self.unbilled_session()
        first = create_test_invoice(session.client, "AA-1")
        data = {"session_ids": [session.pk], "client_id": session.client_id}

        error = self.race(
            session,
            self.poster("invoice_add_sessions", data, args=[first.pk]),
            self.poster("invoice_create_with_sessions", data),
        )

        self.assertIsNone(error)
        self.assertEqual(InvoiceItem.objects.get(session=session).invoice, first)
        self.assertEqual(Invoice.objects.get(practice=self.practice), first)

    def test_billing_from_the_client_page_checks_again(self):
        session = self.unbilled_session()
        first = create_test_invoice(session.client, "AA-1")
        create_test_invoice(session.client, "AA-2")  # the draft bill_session would pick
        results = []

        error = self.race(
            session,
            self.poster("invoice_add_sessions", {"session_ids": [session.pk]}, args=[first.pk]),
            lambda: results.append(bill_session(session, self.practice)[0]),
        )

        self.assertIsNone(error)
        self.assertEqual(results, [False])
        self.assertEqual(InvoiceItem.objects.get(session=session).invoice, first)

    def test_grouping_twice_books_one_expense(self):
        transfer = self.make_transaction()
        BankTransaction.objects.filter(pk=transfer.pk).update(amount=Decimal("-40.00"))
        data = {"action": "group", "category": "other", "transactions": [transfer.pk]}

        error = self.race(
            transfer,
            self.poster("bank_expense_review", data),
            self.poster("bank_expense_review", data),
        )

        self.assertIsNone(error)
        self.assertEqual(
            CompanyExpense.objects.get(practice=self.practice).amount, Decimal("40.00")
        )
