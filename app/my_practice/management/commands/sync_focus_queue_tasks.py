"""
Management command to materialize derived Task rows for the P-050 Focus Queue.

Creates a PracticeTodo (task_type != manual) for each currently-outstanding
derived signal (missing session log, unpaid/unsent invoices, pending
operational checklists, unmatched bank transactions, open supervision
topics) and auto-closes ones whose
underlying signal has since resolved. Reuses the same detection logic as the
dashboard's "Braucht Aktion" widget builders (or, for supervision, the
existing SupervisionItem model) rather than re-deriving it.

Titles for materialized tasks are intentionally language-neutral (client
codes, invoice numbers, raw checklist-type keys) rather than translated
prose — this command runs outside any request/session, so there is no
admin UI language to render into. Translated display formatting belongs in
the Focus Queue UI (P-050 phase 3), not in stored data here.

Runs hourly as part of run_scheduled_jobs (scripts/my-practice-scheduled-jobs.timer,
see docs/operations/SCRIPTS.md) — can still be run manually any time.
"""

from django.contrib.contenttypes.models import ContentType
from django.core.management.base import BaseCommand
from django.db.models import Model, Q
from django.utils import timezone

from ...models import BankTransaction, Invoice, Practice, PracticeTodo
from ...models.clinical import SupervisionItem
from ...models.session import Session
from ...utils.dashboard_widgets import ChecklistWidgetBuilder, InvoiceActionsWidgetBuilder
from ...utils.tag_helpers import get_sessions_missing_log


class Command(BaseCommand):
    help = (
        "Materialize derived Focus Queue Task rows (missing session log, "
        "unpaid/unsent invoices, operational checklists, unmatched bank "
        "transactions, open supervision topics) and auto-close resolved ones."
    )

    def handle(self, *args, **options):
        totals = {"created": 0, "closed": 0}

        for practice in Practice.objects.filter(is_active=True):
            self._sync_missing_session_log(practice, totals)
            self._sync_invoice_unpaid(practice, totals)
            self._sync_invoice_unsent(practice, totals)
            self._sync_operational_checklist(practice, totals)
            self._sync_bank_unmatched(practice, totals)
            self._sync_supervision(practice, totals)

        self.stdout.write(
            self.style.SUCCESS(
                f"Focus queue sync: {totals['created']} created, {totals['closed']} closed"
            )
        )

    def _sync_object_tasks(
        self,
        practice: Practice,
        task_type: str,
        model: type[Model],
        objects: list,
        title_fn,
        totals: dict,
    ) -> None:
        """
        Ensure one open Task per object in `objects` (matched via the generic
        related_object FK), and auto-close open Tasks of this task_type whose
        object is no longer in `objects` — including ones left over from a
        previous version of this sync pointing at a different model (e.g.
        missing_session_log used to link Client, now links Session); those
        never match content_type+object_id for the current model, so they're
        stale by definition and get closed regardless of what they point at.
        """
        content_type = ContentType.objects.get_for_model(model)
        current_ids = {obj.pk for obj in objects}

        all_open = PracticeTodo.objects.filter(
            practice=practice,
            task_type=task_type,
            completed_at__isnull=True,
        )
        existing_ids = set(
            all_open.filter(content_type=content_type).values_list("object_id", flat=True)
        )

        totals["closed"] += all_open.exclude(
            Q(content_type=content_type) & Q(object_id__in=current_ids)
        ).update(completed_at=timezone.now())

        for obj in objects:
            if obj.pk in existing_ids:
                continue
            PracticeTodo.objects.create(
                practice=practice,
                title=title_fn(obj),
                task_type=task_type,
                related_object=obj,
            )
            totals["created"] += 1

    def _sync_missing_session_log(self, practice: Practice, totals: dict) -> None:
        sessions = list(get_sessions_missing_log(practice=practice))
        self._sync_object_tasks(
            practice,
            PracticeTodo.TaskType.MISSING_SESSION_LOG,
            Session,
            sessions,
            lambda session: session.client.client_code,
            totals,
        )

    def _sync_invoice_unpaid(self, practice: Practice, totals: dict) -> None:
        invoices = InvoiceActionsWidgetBuilder(practice).get_overdue_invoices()
        self._sync_object_tasks(
            practice,
            PracticeTodo.TaskType.INVOICE_UNPAID,
            Invoice,
            invoices,
            lambda invoice: invoice.invoice_number,
            totals,
        )

    def _sync_invoice_unsent(self, practice: Practice, totals: dict) -> None:
        invoices = list(InvoiceActionsWidgetBuilder(practice).get_draft_invoices())
        self._sync_object_tasks(
            practice,
            PracticeTodo.TaskType.INVOICE_UNSENT,
            Invoice,
            invoices,
            lambda invoice: invoice.invoice_number,
            totals,
        )

    def _sync_bank_unmatched(self, practice: Practice, totals: dict) -> None:
        """
        Unmatched bank transactions, aggregated into a single Task per practice.

        Aggregated rather than one Task per transaction, for the same reason
        _sync_operational_checklist aggregates: these are worked through in one
        sitting on /bank/import, not picked off individually from the queue, and
        a CSV import of forty unmatched rows would bury everything else in a
        queue whose whole value is being scannable.

        Aggregating also sidesteps a privacy trap. A per-transaction title would
        have to name the counterparty to be useful, and a counterparty is often
        a client — putting a real name in a Focus Queue row, which is exactly
        the kind of render that the .sensitive-data contract exists to catch
        (M-PAT-08). A count has nobody's name in it.

        The predicate is the one the conditional nav badge used to compute in
        PracticeScopeMiddleware (removed along with the badge in this change):
        unprocessed, unmatched, and not deliberately ignored. MANUAL without an
        invoice is a transaction linked to an expense by hand; no review page lists it.
        """
        count = (
            BankTransaction.objects.filter(
                practice=practice,
                processed=False,
                matched_invoice__isnull=True,
            )
            .exclude(
                match_confidence__in=[
                    BankTransaction.Confidence.IGNORED,
                    BankTransaction.Confidence.MANUAL,
                ]
            )
            .count()
        )

        existing = (
            PracticeTodo.objects.filter(
                practice=practice,
                task_type=PracticeTodo.TaskType.BANK_UNMATCHED,
                completed_at__isnull=True,
            )
            .order_by("created_at")
            .first()
        )

        if not count:
            if existing:
                existing.mark_completed()
                totals["closed"] += 1
            return

        # Untranslated on purpose: this command runs outside any request, so
        # there is no admin UI language to render into (see module docstring).
        # The row's task-type badge is translated by the UI; the title only has
        # to carry the number.
        title = f"{count} unmatched bank transactions"
        if existing:
            if existing.title != title:
                existing.title = title
                existing.save(update_fields=["title"])
        else:
            PracticeTodo.objects.create(
                practice=practice,
                title=title,
                task_type=PracticeTodo.TaskType.BANK_UNMATCHED,
            )
            totals["created"] += 1

    def _sync_supervision(self, practice: Practice, totals: dict) -> None:
        """
        One Task per open SupervisionItem (client__practice=practice,
        status=OFFEN), auto-closed once the item is marked besprochen via
        the existing supervision queue / client detail page. Title is the
        client code only — content is Fernet-encrypted precisely because it
        can hold sensitive clinical material, so it must never end up in a
        plaintext title field.
        """
        items = list(
            SupervisionItem.objects.filter(
                client__practice=practice, status=SupervisionItem.Status.OFFEN
            ).select_related("client")
        )
        self._sync_object_tasks(
            practice,
            PracticeTodo.TaskType.SUPERVISION,
            SupervisionItem,
            items,
            lambda item: item.client.client_code,
            totals,
        )

    def _sync_operational_checklist(self, practice: Practice, totals: dict) -> None:
        """
        Operational checklists (backups, security review) aren't tied to a
        Client/Invoice and aren't practice-specific by nature — but Task rows
        require a practice FK, so one Task is materialized per active
        practice, mirroring how the dashboard widget itself is practice-
        agnostic. A single open Task represents all currently-pending
        cadences at once (same aggregation the widget already does), rather
        than one row per cadence.
        """
        pending = ChecklistWidgetBuilder().pending_checklists()

        existing = (
            PracticeTodo.objects.filter(
                practice=practice,
                task_type=PracticeTodo.TaskType.OPERATIONAL_CHECKLIST,
                completed_at__isnull=True,
            )
            .order_by("created_at")
            .first()
        )

        if not pending:
            if existing:
                existing.mark_completed()
                totals["closed"] += 1
            return

        title = ", ".join(entry["type"] for entry in pending)
        if existing:
            if existing.title != title:
                existing.title = title
                existing.save(update_fields=["title"])
        else:
            PracticeTodo.objects.create(
                practice=practice,
                title=title,
                task_type=PracticeTodo.TaskType.OPERATIONAL_CHECKLIST,
            )
            totals["created"] += 1
