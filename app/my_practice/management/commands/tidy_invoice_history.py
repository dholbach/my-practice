"""
Delete the history entries of deleted drafts once their ten years are over (ADR-0018).

An issued invoice's entries are deleted with the invoice. A deleted draft has none to go
with, so the hourly job does it. The database refuses deleting anything younger.
"""

import logging

from django.core.management.base import BaseCommand

from ...models import InvoiceEvent

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Delete the history entries of deleted draft invoices after the retention period."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run", action="store_true", help="Only show how many entries would be deleted"
        )

    def handle(self, *args, **options):
        expired = InvoiceEvent.objects.expired()
        if options["dry_run"]:
            self.stdout.write(f"[dry-run] {expired.count()} entries would be deleted.")
            return
        deleted, _per_model = expired.delete()
        if deleted:
            logger.info("tidy_invoice_history: deleted %d", deleted)
        self.stdout.write(self.style.SUCCESS(f"{deleted} entries deleted."))
