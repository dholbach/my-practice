"""P-008: the review page proposes the client of a recognised instalment payer.

Only a proposal: nothing is recorded until the practitioner presses the button.
"""

from datetime import date
from decimal import Decimal

from django.conf import settings
from django.urls import reverse

from ..models import BankTransaction
from ..utils.bank_review_helpers import annotate_review_rows, instalment_payers
from ..utils.payment_allocation import assign_to_client, client_credit
from .bank_import_helpers import PRACTICE_IBAN
from .test_bank_review_views import BankReviewViewBase
from .test_helpers import create_test_client, create_test_practice

PAYER_IBAN = "DE02 1203 0000 0000 2020 51"


class InstalmentProposalTests(BankReviewViewBase):
    def setUp(self):
        super().setUp()
        self.http.cookies[settings.LANGUAGE_COOKIE_NAME] = "en"
        self.client_obj = create_test_client(self.practice, code="AA", full_name="Max Mustermann")

    def transfer(self, day, iban=PAYER_IBAN, amount="100.00", processed=False):
        return BankTransaction.objects.create(
            practice=self.practice,
            transaction_date=day,
            value_date=day,
            payer_name="Max Mustermann",
            payer_iban=iban,
            reference=f"monthly {day}",
            amount=Decimal(amount),
            balance_after=Decimal("1000.00"),
            account_iban=PRACTICE_IBAN,
            match_confidence="unmatched",
            processed=processed,
        )

    def keep_first_on_account(self):
        first = self.transfer(date(2026, 1, 15))
        assign_to_client(first, self.client_obj, confidence="manual")
        return first

    def test_a_new_transfer_from_the_same_account_gets_the_proposal(self):
        self.keep_first_on_account()
        second = self.transfer(date(2026, 2, 15))
        annotate_review_rows([second], practice=self.practice)
        self.assertEqual(second.instalment_client, self.client_obj)

    def test_the_iban_is_compared_without_spaces_or_case(self):
        self.keep_first_on_account()
        second = self.transfer(date(2026, 2, 15), iban=PAYER_IBAN.replace(" ", "").lower())
        annotate_review_rows([second], practice=self.practice)
        self.assertEqual(second.instalment_client, self.client_obj)

    def test_no_proposal_for_an_unknown_account_or_without_an_iban(self):
        self.keep_first_on_account()
        other = self.transfer(date(2026, 2, 15), iban="DE89 3704 0044 0532 0130 00")
        blank = self.transfer(date(2026, 2, 16), iban="")
        annotate_review_rows([other, blank], practice=self.practice)
        self.assertIsNone(other.instalment_client)
        self.assertIsNone(blank.instalment_client)

    def test_an_ordinary_payer_is_not_an_instalment_payer(self):
        """A transfer that settled an invoice normally does not make its account one."""
        ordinary = self.transfer(date(2026, 1, 15))
        assign_to_client(ordinary, self.client_obj, confidence="manual")
        BankTransaction.objects.filter(pk=ordinary.pk).update(on_account=False)
        self.assertEqual(instalment_payers(practice=self.practice), {})

    def test_the_most_recent_client_wins_when_an_account_is_shared(self):
        self.keep_first_on_account()
        newer = create_test_client(self.practice, code="BB", full_name="Anna Schmidt")
        assign_to_client(self.transfer(date(2026, 2, 15)), newer, confidence="manual")
        third = self.transfer(date(2026, 3, 15))
        annotate_review_rows([third], practice=self.practice)
        self.assertEqual(third.instalment_client, newer)

    def test_another_practices_transfers_do_not_propose(self):
        other_practice = create_test_practice(slug="proposal-other")
        other_client = create_test_client(other_practice, code="ZZ", full_name="Anna Schmidt")
        foreign = BankTransaction.objects.create(
            practice=other_practice,
            transaction_date=date(2026, 1, 15),
            value_date=date(2026, 1, 15),
            payer_name="Anna Schmidt",
            payer_iban=PAYER_IBAN,
            reference="x",
            amount=Decimal("100.00"),
            balance_after=Decimal("1000.00"),
            account_iban="DE00 0000 0000 0000 0000 99",
            match_confidence="unmatched",
        )
        assign_to_client(foreign, other_client, confidence="manual")
        mine = self.transfer(date(2026, 2, 15))
        annotate_review_rows([mine], practice=self.practice)
        self.assertIsNone(mine.instalment_client)

    def test_the_review_page_shows_the_proposal_and_keeps_nothing_yet(self):
        self.keep_first_on_account()
        second = self.transfer(date(2026, 2, 15))
        response = self.http.get(reverse("bank_review"))
        self.assertContains(
            response, "Earlier transfers from this account were kept on account for"
        )
        self.assertContains(response, "Keep on account for AA")
        second.refresh_from_db()
        self.assertFalse(second.on_account)

    def test_pressing_the_button_keeps_it_on_account(self):
        self.keep_first_on_account()
        second = self.transfer(date(2026, 2, 15))
        response = self.http.post(
            reverse("bank_review"),
            {
                "action": "on_account_proposed",
                "transaction_id": second.pk,
                "proposed_client_id": self.client_obj.pk,
            },
            follow=True,
        )
        second.refresh_from_db()
        self.assertEqual((second.on_account, second.client), (True, self.client_obj))
        self.assertEqual(client_credit(self.client_obj), Decimal("200.00"))
        self.assertContains(response, "kept as money on account for AA")

    def test_a_client_of_another_practice_is_refused(self):
        other_practice = create_test_practice(slug="proposal-other-2")
        foreign = create_test_client(other_practice, code="ZZ", full_name="Anna Schmidt")
        tx = self.transfer(date(2026, 2, 15))
        response = self.http.post(
            reverse("bank_review"),
            {
                "action": "on_account_proposed",
                "transaction_id": tx.pk,
                "proposed_client_id": foreign.pk,
            },
            follow=True,
        )
        tx.refresh_from_db()
        self.assertFalse(tx.on_account)
        self.assertContains(response, "Please choose a client.")
