"""Tests for the sync_focus_queue_tasks management command (P-050 phase 2)."""

from datetime import date, timedelta
from decimal import Decimal
from io import StringIO

from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone

from ..models import (
    BankTransaction,
    Invoice,
    InvoiceItem,
    OperationalChecklistCompletion,
    PracticeTodo,
    ServiceType,
    Session,
    SupervisionItem,
    allow_issued_invoice_writes,
)
from .bases import TEST_FERNET_KEY
from .test_helpers import create_test_client, create_test_practice


def _period_start(checklist_type: str) -> date:
    """Return the current period start for a checklist type (mirrors ChecklistWidgetBuilder)."""
    today = date.today()
    if checklist_type == "weekly":
        return today - timedelta(days=today.weekday())
    elif checklist_type == "monthly":
        return date(today.year, today.month, 1)
    elif checklist_type == "quarterly":
        q = ((today.month - 1) // 3) * 3 + 1
        return date(today.year, q, 1)
    else:  # annual
        return date(today.year, 1, 1)


def _make_client(practice, code="XX-1"):
    return create_test_client(
        practice, code, full_name="Test Klient", hourly_rate_60=Decimal("100.00")
    )


def _make_session_missing_log(client, days_ago=5, duration=60):
    """A session that matches get_sessions_missing_log()'s criteria."""
    return Session.objects.create(
        client=client,
        session_date=date.today() - timedelta(days=days_ago),
        duration=duration,
        cancelled=False,
    )


@allow_issued_invoice_writes()
def _make_invoice(practice, client, status, days_ago, number):
    inv_date = date.today() - timedelta(days=days_ago)
    invoice = Invoice.objects.create(
        practice=practice,
        client=client,
        invoice_number=number,
        invoice_date=inv_date,
        status=status,
    )
    service, _ = ServiceType.objects.get_or_create(
        code="test-session", defaults={"name": "Session"}
    )
    session = Session.objects.create(
        client=client, session_date=inv_date - timedelta(days=1), duration=60
    )
    InvoiceItem.objects.create(
        invoice=invoice, session=session, service_type=service, quantity=1, rate=Decimal("100.00")
    )
    return invoice


class SyncMissingSessionLogTests(TestCase):
    def setUp(self):
        self.practice = create_test_practice(title="Testtherapeutin")
        self.client_obj = _make_client(self.practice)

    def test_creates_task_for_session_missing_log(self):
        session = _make_session_missing_log(self.client_obj)
        call_command("sync_focus_queue_tasks", stdout=StringIO())

        task = PracticeTodo.objects.get(task_type=PracticeTodo.TaskType.MISSING_SESSION_LOG)
        self.assertEqual(task.title, "XX-1")
        self.assertEqual(task.related_object, session)
        self.assertFalse(task.is_completed)

    def test_no_task_when_no_session_missing_log(self):
        call_command("sync_focus_queue_tasks", stdout=StringIO())
        self.assertFalse(
            PracticeTodo.objects.filter(
                task_type=PracticeTodo.TaskType.MISSING_SESSION_LOG
            ).exists()
        )

    def test_closes_orphaned_task_from_a_previous_related_model(self):
        """
        Regression test: a task_type's related model can change over time
        (missing_session_log used to link Client, now links Session) —
        older rows pointing at the old model must still get closed by the
        next sync, not linger forever untouched because their content_type
        no longer matches what this sync looks for.
        """
        stale = PracticeTodo.objects.create(
            practice=self.practice,
            title="XX-1",
            task_type=PracticeTodo.TaskType.MISSING_SESSION_LOG,
            related_object=self.client_obj,
        )
        call_command("sync_focus_queue_tasks", stdout=StringIO())

        stale.refresh_from_db()
        self.assertTrue(stale.is_completed)

    def test_no_task_for_short_session(self):
        """Sessions at/under SESSION_LOG_MIN_DURATION (intro calls) don't need a log."""
        _make_session_missing_log(self.client_obj, duration=20)
        call_command("sync_focus_queue_tasks", stdout=StringIO())
        self.assertFalse(
            PracticeTodo.objects.filter(
                task_type=PracticeTodo.TaskType.MISSING_SESSION_LOG
            ).exists()
        )

    # SessionLog.content is an EncryptedTextField, so writing a non-empty value
    # needs a key (the sibling tests here only ever create empty logs).
    @override_settings(FERNET_KEY=TEST_FERNET_KEY)
    def test_auto_closes_when_log_added(self):
        from ..models import SessionLog

        session = _make_session_missing_log(self.client_obj)
        call_command("sync_focus_queue_tasks", stdout=StringIO())
        task = PracticeTodo.objects.get(task_type=PracticeTodo.TaskType.MISSING_SESSION_LOG)

        SessionLog.objects.create(session=session, content="Notes")
        call_command("sync_focus_queue_tasks", stdout=StringIO())

        task.refresh_from_db()
        self.assertTrue(task.is_completed)

    def test_two_missing_sessions_create_two_tasks(self):
        """Each missing session gets its own task, not one per client."""
        _make_session_missing_log(self.client_obj, days_ago=3)
        _make_session_missing_log(self.client_obj, days_ago=6)
        call_command("sync_focus_queue_tasks", stdout=StringIO())
        self.assertEqual(
            PracticeTodo.objects.filter(
                task_type=PracticeTodo.TaskType.MISSING_SESSION_LOG
            ).count(),
            2,
        )

    def test_idempotent_no_duplicate_task(self):
        _make_session_missing_log(self.client_obj)
        call_command("sync_focus_queue_tasks", stdout=StringIO())
        call_command("sync_focus_queue_tasks", stdout=StringIO())
        self.assertEqual(
            PracticeTodo.objects.filter(
                task_type=PracticeTodo.TaskType.MISSING_SESSION_LOG
            ).count(),
            1,
        )

    def test_practice_isolation(self):
        other_practice = create_test_practice("Other Practice", title="Testtherapeutin")
        other_client = _make_client(other_practice, "YY-2")
        _make_session_missing_log(other_client)
        call_command("sync_focus_queue_tasks", stdout=StringIO())

        self.assertFalse(
            PracticeTodo.objects.filter(
                practice=self.practice, task_type=PracticeTodo.TaskType.MISSING_SESSION_LOG
            ).exists()
        )
        self.assertTrue(
            PracticeTodo.objects.filter(
                practice=other_practice, task_type=PracticeTodo.TaskType.MISSING_SESSION_LOG
            ).exists()
        )


class SyncInvoiceUnpaidTests(TestCase):
    def setUp(self):
        self.practice = create_test_practice(title="Testtherapeutin")
        self.client_obj = _make_client(self.practice)

    def test_creates_task_for_overdue_invoice(self):
        invoice = _make_invoice(self.practice, self.client_obj, "sent", 40, "INV-040")
        call_command("sync_focus_queue_tasks", stdout=StringIO())

        task = PracticeTodo.objects.get(task_type=PracticeTodo.TaskType.INVOICE_UNPAID)
        self.assertEqual(task.title, "INV-040")
        self.assertEqual(task.related_object, invoice)

    def test_no_task_for_recently_sent_invoice(self):
        _make_invoice(self.practice, self.client_obj, "sent", 10, "INV-010")
        call_command("sync_focus_queue_tasks", stdout=StringIO())
        self.assertFalse(
            PracticeTodo.objects.filter(task_type=PracticeTodo.TaskType.INVOICE_UNPAID).exists()
        )

    def test_auto_closes_when_paid(self):
        invoice = _make_invoice(self.practice, self.client_obj, "sent", 40, "INV-041")
        call_command("sync_focus_queue_tasks", stdout=StringIO())
        task = PracticeTodo.objects.get(task_type=PracticeTodo.TaskType.INVOICE_UNPAID)

        invoice.status = "paid"
        invoice.save(update_fields=["status"])
        call_command("sync_focus_queue_tasks", stdout=StringIO())

        task.refresh_from_db()
        self.assertTrue(task.is_completed)


class SyncInvoiceUnsentTests(TestCase):
    def setUp(self):
        self.practice = create_test_practice(title="Testtherapeutin")
        self.client_obj = _make_client(self.practice)

    def test_creates_task_for_draft_invoice(self):
        invoice = _make_invoice(self.practice, self.client_obj, "draft", 5, "INV-DRF")
        call_command("sync_focus_queue_tasks", stdout=StringIO())

        task = PracticeTodo.objects.get(task_type=PracticeTodo.TaskType.INVOICE_UNSENT)
        self.assertEqual(task.title, "INV-DRF")
        self.assertEqual(task.related_object, invoice)

    def test_auto_closes_when_sent(self):
        invoice = _make_invoice(self.practice, self.client_obj, "draft", 5, "INV-DR2")
        call_command("sync_focus_queue_tasks", stdout=StringIO())
        task = PracticeTodo.objects.get(task_type=PracticeTodo.TaskType.INVOICE_UNSENT)

        invoice.status = "sent"
        invoice.save(update_fields=["status"])
        call_command("sync_focus_queue_tasks", stdout=StringIO())

        task.refresh_from_db()
        self.assertTrue(task.is_completed)


@override_settings(FERNET_KEY=TEST_FERNET_KEY)
class SyncSupervisionTests(TestCase):
    def setUp(self):
        self.practice = create_test_practice(title="Testtherapeutin")
        self.client_obj = _make_client(self.practice)

    def test_creates_task_for_open_supervision_item(self):
        item = SupervisionItem.objects.create(client=self.client_obj, content="Question")
        call_command("sync_focus_queue_tasks", stdout=StringIO())

        task = PracticeTodo.objects.get(task_type=PracticeTodo.TaskType.SUPERVISION)
        self.assertEqual(task.title, "XX-1")
        self.assertEqual(task.related_object, item)

    def test_no_task_for_already_discussed_item(self):
        SupervisionItem.objects.create(
            client=self.client_obj, content="Question", status=SupervisionItem.Status.BESPROCHEN
        )
        call_command("sync_focus_queue_tasks", stdout=StringIO())
        self.assertFalse(
            PracticeTodo.objects.filter(task_type=PracticeTodo.TaskType.SUPERVISION).exists()
        )

    def test_auto_closes_when_marked_discussed(self):
        item = SupervisionItem.objects.create(client=self.client_obj, content="Question")
        call_command("sync_focus_queue_tasks", stdout=StringIO())
        task = PracticeTodo.objects.get(task_type=PracticeTodo.TaskType.SUPERVISION)

        item.status = SupervisionItem.Status.BESPROCHEN
        item.save(update_fields=["status"])
        call_command("sync_focus_queue_tasks", stdout=StringIO())

        task.refresh_from_db()
        self.assertTrue(task.is_completed)

    def test_idempotent_no_duplicate_task(self):
        SupervisionItem.objects.create(client=self.client_obj, content="Question")
        call_command("sync_focus_queue_tasks", stdout=StringIO())
        call_command("sync_focus_queue_tasks", stdout=StringIO())
        self.assertEqual(
            PracticeTodo.objects.filter(task_type=PracticeTodo.TaskType.SUPERVISION).count(),
            1,
        )

    def test_practice_isolation(self):
        other_practice = create_test_practice("Other Practice", title="Testtherapeutin")
        other_client = _make_client(other_practice, "YY-2")
        SupervisionItem.objects.create(client=other_client, content="Question")
        call_command("sync_focus_queue_tasks", stdout=StringIO())

        self.assertFalse(
            PracticeTodo.objects.filter(
                practice=self.practice, task_type=PracticeTodo.TaskType.SUPERVISION
            ).exists()
        )
        self.assertTrue(
            PracticeTodo.objects.filter(
                practice=other_practice, task_type=PracticeTodo.TaskType.SUPERVISION
            ).exists()
        )


class SyncOperationalChecklistTests(TestCase):
    def setUp(self):
        self.practice = create_test_practice(title="Testtherapeutin")

    def test_creates_single_aggregate_task_when_pending(self):
        call_command("sync_focus_queue_tasks", stdout=StringIO())
        task = PracticeTodo.objects.get(task_type=PracticeTodo.TaskType.OPERATIONAL_CHECKLIST)
        self.assertIn("monthly", task.title)

    def test_idempotent_single_task(self):
        call_command("sync_focus_queue_tasks", stdout=StringIO())
        call_command("sync_focus_queue_tasks", stdout=StringIO())
        self.assertEqual(
            PracticeTodo.objects.filter(
                task_type=PracticeTodo.TaskType.OPERATIONAL_CHECKLIST
            ).count(),
            1,
        )

    def test_auto_closes_when_all_cadences_completed(self):
        call_command("sync_focus_queue_tasks", stdout=StringIO())
        task = PracticeTodo.objects.get(task_type=PracticeTodo.TaskType.OPERATIONAL_CHECKLIST)

        for checklist_type in ("monthly", "weekly", "quarterly", "annual"):
            OperationalChecklistCompletion.objects.create(
                checklist_type=checklist_type,
                year_month=_period_start(checklist_type),
                completed_at=timezone.now(),
            )
        call_command("sync_focus_queue_tasks", stdout=StringIO())

        task.refresh_from_db()
        self.assertTrue(task.is_completed)


class SyncBankUnmatchedTests(TestCase):
    """Aggregate bank task (#422, option B) — one row per practice, not per transaction."""

    def setUp(self):
        self.practice = create_test_practice(title="Testtherapeutin")

    def _transaction(self, *, amount="90.00", reference="Test", **overrides):
        fields = {
            "practice": self.practice,
            "transaction_date": date(2026, 1, 15),
            "value_date": date(2026, 1, 15),
            "payer_name": "Max Mustermann",
            "payer_iban": "",
            "reference": reference,
            "amount": Decimal(amount),
            "balance_after": Decimal("1000.00"),
            "match_confidence": "unmatched",
            "processed": False,
        }
        fields.update(overrides)
        return BankTransaction.objects.create(**fields)

    def _task(self):
        return PracticeTodo.objects.filter(
            task_type=PracticeTodo.TaskType.BANK_UNMATCHED,
            completed_at__isnull=True,
        ).first()

    def test_no_task_when_nothing_unmatched(self):
        call_command("sync_focus_queue_tasks", stdout=StringIO())
        self.assertIsNone(self._task())

    def test_creates_one_task_for_many_transactions(self):
        for i in range(4):
            self._transaction(reference=f"Ref {i}")
        call_command("sync_focus_queue_tasks", stdout=StringIO())

        self.assertEqual(
            PracticeTodo.objects.filter(task_type=PracticeTodo.TaskType.BANK_UNMATCHED).count(),
            1,
        )
        self.assertIn("4", self._task().title)

    def test_title_updated_in_place_as_count_changes(self):
        first = self._transaction(reference="Ref 1")
        self._transaction(reference="Ref 2")
        call_command("sync_focus_queue_tasks", stdout=StringIO())
        task_pk = self._task().pk
        self.assertIn("2", self._task().title)

        first.processed = True
        first.save(update_fields=["processed"])
        call_command("sync_focus_queue_tasks", stdout=StringIO())

        # Same row, retitled — not closed and recreated, so any snooze or
        # due-date the user set on it survives.
        self.assertEqual(self._task().pk, task_pk)
        self.assertIn("1", self._task().title)

    def test_auto_closes_when_last_transaction_resolved(self):
        transaction = self._transaction()
        call_command("sync_focus_queue_tasks", stdout=StringIO())
        self.assertIsNotNone(self._task())

        transaction.processed = True
        transaction.save(update_fields=["processed"])
        call_command("sync_focus_queue_tasks", stdout=StringIO())

        self.assertIsNone(self._task())
        self.assertEqual(
            PracticeTodo.objects.filter(
                task_type=PracticeTodo.TaskType.BANK_UNMATCHED,
                completed_at__isnull=False,
            ).count(),
            1,
        )

    def test_ignored_and_matched_transactions_do_not_count(self):
        self._transaction(reference="Ignored", match_confidence="ignored")
        call_command("sync_focus_queue_tasks", stdout=StringIO())
        self.assertIsNone(self._task())

    def test_idempotent(self):
        self._transaction()
        call_command("sync_focus_queue_tasks", stdout=StringIO())
        call_command("sync_focus_queue_tasks", stdout=StringIO())
        self.assertEqual(
            PracticeTodo.objects.filter(task_type=PracticeTodo.TaskType.BANK_UNMATCHED).count(),
            1,
        )

    def test_row_links_to_bank_import_despite_no_related_object(self):
        """Aggregate tasks have no related_object, so the link comes from task_type."""
        self._transaction()
        call_command("sync_focus_queue_tasks", stdout=StringIO())
        task = self._task()

        self.assertIsNone(task.related_object)
        self.assertEqual(task.related_object_url, "/bank/import/")

    def test_title_carries_no_counterparty_name(self):
        """A per-transaction title would leak a client name; the aggregate cannot."""
        self._transaction(payer_name="Anna Schmidt")
        call_command("sync_focus_queue_tasks", stdout=StringIO())
        self.assertNotIn("Anna", self._task().title)
