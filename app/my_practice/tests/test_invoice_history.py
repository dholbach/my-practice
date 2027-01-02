"""What happened to an issued invoice is recorded by the database (ADR-0018, P-048 step 2)."""

from datetime import date
from decimal import Decimal
from io import StringIO
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core import mail
from django.core.management import call_command
from django.db import IntegrityError, connection, transaction
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import override

from ..models import (
    INVOICE_RETENTION_YEARS,
    Invoice,
    InvoiceEvent,
    allow_issued_invoice_writes,
)
from ..utils.payment_allocation import allocate_payment, remove_allocation
from .race_helpers import RaceTestCase
from .test_helpers import (
    BaseTestCase,
    create_test_bank_transaction,
    create_test_client,
    create_test_invoice,
    create_test_practice,
)
from .test_invoice_lock import InvoiceLockFixtureMixin

Action = InvoiceEvent.Action
Status = Invoice.Status
TODAY = timezone.localdate().isoformat


class HistoryBase(InvoiceLockFixtureMixin, BaseTestCase):
    def history(self, invoice=None):
        """(action, old, new), oldest first."""
        events = InvoiceEvent.objects.order_by("pk")
        if invoice is not None:
            events = events.filter(invoice=invoice)
        return list(events.values_list("action", "old", "new"))

    def sent(self, **kwargs):
        """An issued invoice whose history starts empty."""
        invoice = self.make_invoice(Status.SENT, **kwargs)
        self.forget()
        return invoice

    def forget(self):
        with allow_issued_invoice_writes():
            InvoiceEvent.objects.all()._raw_delete("default")
            connection.check_constraints()


class StatusTest(HistoryBase):
    def test_issuing(self):
        invoice = self.make_invoice()
        self.assertEqual(self.history(), [])
        invoice.transition_to(Status.SENT)
        self.assertEqual(self.history(invoice), [(Action.ISSUED, "", "sent")])
        event = InvoiceEvent.objects.get()
        self.assertEqual(event.invoice_number, invoice.invoice_number)
        self.assertEqual(event.client, invoice.client)
        self.assertLess(abs((timezone.now() - event.at).total_seconds()), 60)

    def test_created_as_issued(self):
        Invoice.objects.create(
            practice=self.practice,
            client=self.client_obj,
            invoice_number="XX-50",
            status=Status.PAID,
            paid_date=date(2026, 12, 1),
            invoice_date=date(2026, 11, 1),
        )
        self.assertEqual(
            self.history(), [(Action.ISSUED, "", "paid"), (Action.PAID_DATE, "", "2026-12-01")]
        )

    def test_paid_and_set_back(self):
        invoice = self.sent()
        invoice.mark_paid()
        invoice.transition_to(Status.SENT)
        self.assertEqual(
            self.history(),
            [
                (Action.STATUS, "sent", "paid"),
                (Action.PAID_DATE, "", TODAY()),
                (Action.STATUS, "paid", "sent"),
                (Action.PAID_DATE, TODAY(), ""),
            ],
        )

    def test_update_is_recorded_too(self):
        invoice = self.sent()
        Invoice.objects.filter(pk=invoice.pk).update(status=Status.WRITTEN_OFF)
        self.assertEqual(self.history(), [(Action.STATUS, "sent", "written_off")])

    def test_saving_without_a_change_records_nothing(self):
        self.sent().save()
        self.assertEqual(self.history(), [])

    def test_notes_are_recorded_without_their_text(self):
        invoice = self.sent()
        invoice.notes = "Called, pays next week"
        invoice.save()
        self.assertEqual(self.history(), [(Action.NOTES, "", "")])

    def test_work_on_a_draft_is_not_recorded(self):
        draft = self.make_invoice()
        draft.notes = "Ask about March"
        draft.save()
        self.add_item(draft, days_ago=3)
        self.assertEqual(self.history(), [])

    def test_sample_data_is_not_recorded(self):
        with allow_issued_invoice_writes():
            self.make_invoice(Status.PAID)
        self.assertEqual(self.history(), [])


class PaymentTest(HistoryBase):
    def setUp(self):
        super().setUp()
        self.invoice = self.sent()
        self.transfer = create_test_bank_transaction(self.practice, "90.00")

    def allocate(self, amount):
        allocate_payment(self.transfer, [(self.invoice, Decimal(amount))], confidence="manual")

    def test_applied_changed_and_removed(self):
        self.allocate("30.00")
        self.allocate("20.00")
        remove_allocation(self.invoice.allocations.get())
        self.assertEqual(
            self.history(),
            [
                (Action.PAYMENT, "", "30.00"),
                (Action.PAYMENT, "30.00", "50.00"),
                (Action.PAYMENT, "50.00", ""),
            ],
        )

    def test_deleting_the_transfer_is_recorded_on_the_invoice(self):
        self.allocate("30.00")
        self.forget()
        self.transfer.delete()
        self.assertEqual(self.history(self.invoice), [(Action.PAYMENT, "30.00", "")])


class DeletionTest(HistoryBase):
    def test_a_deleted_draft_leaves_its_number(self):
        draft = self.make_invoice()
        number = draft.invoice_number
        draft.delete()
        event = InvoiceEvent.objects.get()
        self.assertEqual((event.action, event.invoice_number), (Action.DRAFT_DELETED, number))
        self.assertIsNone(event.invoice)
        self.assertEqual(event.client, self.client_obj)

    def test_after_the_retention_the_history_goes_with_the_invoice_and_the_client(self):
        invoice = self.make_invoice(Status.SENT, with_item=False)
        with allow_issued_invoice_writes():
            Invoice.objects.filter(pk=invoice.pk).update(invoice_date=self.expired_date())
        self.make_invoice(with_item=False).delete()
        self.assertEqual(InvoiceEvent.objects.count(), 2)

        Invoice.objects.get(pk=invoice.pk).delete()
        connection.check_constraints()
        self.assertEqual(self.history(), [(Action.DRAFT_DELETED, "", "")])

        self.client_obj.delete()
        connection.check_constraints()
        self.assertEqual(self.history(), [])


class AppendOnlyTest(HistoryBase):
    def assertRefused(self, write):
        with (
            self.assertRaisesMessage(IntegrityError, "invoice_history_is_append_only"),
            transaction.atomic(),
        ):
            write()
            connection.check_constraints()  # as the commit would

    def test_entries_are_neither_changed_nor_deleted(self):
        self.make_invoice(Status.SENT)
        self.make_invoice().delete()
        for event in InvoiceEvent.objects.all():
            with self.subTest(action=event.action):
                row = InvoiceEvent.objects.filter(pk=event.pk)
                self.assertRefused(lambda r=row: r.update(new="paid"))
                self.assertRefused(lambda r=row: r.delete())

    def old_entry(self, years):
        with allow_issued_invoice_writes():
            return InvoiceEvent.objects.create(
                client=self.client_obj,
                invoice_number="XX-7",
                action=Action.DRAFT_DELETED,
                at=timezone.now().replace(year=timezone.now().year - years, month=6, day=1),
            )

    def tidy(self, **options):
        call_command("tidy_invoice_history", stdout=StringIO(), **options)
        connection.check_constraints()

    def test_deleted_drafts_are_forgotten_after_ten_years(self):
        self.old_entry(INVOICE_RETENTION_YEARS + 1)
        kept = self.old_entry(INVOICE_RETENTION_YEARS)
        self.make_invoice(Status.SENT)

        self.tidy(dry_run=True)
        self.assertEqual(InvoiceEvent.objects.count(), 3)

        self.tidy()
        self.assertEqual(InvoiceEvent.objects.count(), 2)
        self.assertTrue(InvoiceEvent.objects.filter(pk=kept.pk).exists())


class WhoTest(HistoryBase):
    """The signed-in user is recorded, whichever part of the app made the change."""

    def setUp(self):
        super().setUp()
        self.client.login(username="testuser", password="testpass123")

    def actors(self):
        return set(InvoiceEvent.objects.values_list("actor", flat=True))

    def test_a_view(self):
        invoice = self.sent()
        self.client.post(
            reverse("update_invoice_status", args=[invoice.pk]), {"status": Status.PAID}
        )
        self.assertEqual(self.history()[0], (Action.STATUS, "sent", "paid"))
        self.assertEqual(self.actors(), {"testuser"})

    def test_the_admin(self):
        invoice = self.sent()
        self.client.force_login(User.objects.create_superuser("admin", password="testpass123"))
        self.client.post(
            reverse("admin:my_practice_invoice_changelist"),
            {"action": "mark_as_paid", "_selected_action": [invoice.pk]},
        )
        self.assertEqual(self.actors(), {"admin"})

    def test_a_command_or_job(self):
        self.sent().mark_paid()
        self.assertEqual(self.actors(), {"system"})

    def test_the_name_does_not_stay_on_the_connection(self):
        invoice = self.sent()
        self.client.post(reverse("update_invoice_status", args=[invoice.pk]), {"status": "paid"})
        self.forget()
        Invoice.objects.get(pk=invoice.pk).transition_to(Status.SENT)
        self.assertEqual(self.actors(), {"system"})

    def test_nor_after_a_crash(self):
        invoice = self.sent()
        with (
            patch.object(Invoice, "transition_to", side_effect=RuntimeError("boom")),
            self.assertRaises(RuntimeError),
        ):
            self.client.post(
                reverse("update_invoice_status", args=[invoice.pk]), {"status": "paid"}
            )
        invoice.mark_paid()
        self.assertEqual(self.actors(), {"system"})

    def email(self, invoice):
        return self.client.post(
            reverse("send_invoice_email", args=[invoice.pk]), {"quick_send": "1"}
        )

    def test_an_email_is_recorded_without_the_address(self):
        draft = self.make_invoice()
        self.email(draft)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(
            self.history(draft), [(Action.ISSUED, "", "sent"), (Action.EMAILED, "", "")]
        )
        self.assertEqual(self.actors(), {"testuser"})

    def test_a_paid_invoice_sent_by_email(self):
        invoice = self.sent()
        invoice.mark_paid()
        self.forget()
        self.email(invoice)
        self.assertEqual(self.history(), [(Action.EMAILED, "", "")])

    def test_a_failed_email_leaves_nothing(self):
        draft = self.make_invoice()
        with patch(
            "django.core.mail.backends.locmem.EmailBackend.send_messages", side_effect=OSError
        ):
            self.email(draft)
        self.assertEqual(self.history(), [])


class HistorySectionTest(HistoryBase):
    """The collapsed "History" on the invoice page."""

    def setUp(self):
        super().setUp()
        self.client.login(username="testuser", password="testpass123")

    def page(self, invoice):
        return self.client.get(reverse("invoice_detail", args=[invoice.pk]))

    def rows(self, invoice):
        """(action, change) as shown, newest first."""
        history = self.page(invoice).context["history"]
        with override("en"):
            return [(str(event.get_action_display()), event.change) for event in history]

    def test_entries_are_readable_and_newest_first(self):
        invoice = self.make_invoice(Status.SENT)
        transfer = create_test_bank_transaction(self.practice, "90.00", day=date(2027, 1, 15))
        allocate_payment(transfer, [(invoice, Decimal("90.00"))], confidence="manual")

        self.assertEqual(
            self.rows(invoice),
            [
                ("Payment date changed", "– → 15.01.2027"),
                ("Status changed", "Sent → Paid"),
                ("Payment applied or removed", "– → 90,00\u00a0€"),
                ("Issued", "Sent"),
            ],
        )

    def test_notes_and_emails_have_no_change_to_show(self):
        invoice = self.sent()
        invoice.notes = "Called, pays next week"
        invoice.save()
        ((_action, change),) = self.rows(invoice)
        self.assertEqual(change, "")

    def test_the_page_names_the_user(self):
        invoice = self.sent()
        self.client.post(reverse("update_invoice_status", args=[invoice.pk]), {"status": "paid"})
        page = self.page(invoice)
        self.assertContains(page, 'id="invoice-history"')
        self.assertContains(page, "testuser")

    def test_an_invoice_issued_earlier_says_since_when_changes_are_recorded(self):
        complete = self.make_invoice(Status.SENT)
        self.assertNotContains(self.page(complete), 'id="history-starts-later"')
        self.assertContains(self.page(self.sent()), 'id="history-starts-later"')

    def test_a_draft_has_no_history(self):
        self.assertNotContains(self.page(self.make_invoice()), 'id="invoice-history"')

    def test_another_practice_sees_nothing(self):
        other = create_test_practice(name="Other Practice", slug="other-practice")
        client = create_test_client(other, "YY", "Anna Schmidt")
        invoice = create_test_invoice(client, "YY-1", status=Status.SENT)
        self.assertEqual(self.page(invoice).status_code, 404)


class CommittedTest(InvoiceLockFixtureMixin, RaceTestCase):
    """The same outside a test transaction, where the deferred check runs at the commit."""

    def setUp(self):
        self.practice = create_test_practice(name="History", slug="history-commit")
        super().setUp()

    def test_an_entry_cannot_be_deleted_but_its_invoice_can_after_the_retention(self):
        invoice = self.make_invoice(Status.SENT, with_item=False)
        with self.assertRaises(IntegrityError):
            InvoiceEvent.objects.filter(invoice=invoice).delete()
        self.assertEqual(InvoiceEvent.objects.filter(invoice=invoice).count(), 1)

        with allow_issued_invoice_writes():
            Invoice.objects.filter(pk=invoice.pk).update(invoice_date=self.expired_date())
        Invoice.objects.get(pk=invoice.pk).delete()
        self.assertFalse(InvoiceEvent.objects.filter(client=self.client_obj).exists())
