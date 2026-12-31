"""
Store the PDF of every issued invoice that has none yet (ADR-0013).

Invoices issued since PDFs are kept get theirs on issue. This covers the ones from
before, and any whose storing failed. It only adds files, so it is safe to run hourly
(run_scheduled_jobs does); the first run renders the whole back catalogue.
"""

import logging

from django.core.management.base import BaseCommand, CommandError
from weasyprint.text.fonts import FontConfiguration

from ...models import Invoice
from ...utils.invoice_pdf_archive import get_invoice_pdf

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Store the PDF of every issued invoice that has none yet"

    def handle(self, *args, **options):
        invoices = (
            Invoice.objects.exclude(status=Invoice.Status.DRAFT)
            .filter(issued_pdf__isnull=True)
            .select_related("client", "practice")
            .order_by("pk")
        )
        font_config = FontConfiguration()
        stored = 0
        failed = []
        # Not .iterator(): rendering takes a while, and rows are few.
        for invoice in invoices:
            try:
                get_invoice_pdf(invoice, font_config)
            except Exception:
                logger.exception("Storing the PDF of invoice %s failed", invoice.pk)
                failed.append(invoice.invoice_number)
            else:
                stored += 1
        self.stdout.write(self.style.SUCCESS(f"Stored {stored} invoice PDF(s)."))
        if failed:
            raise CommandError(f"No PDF stored for: {', '.join(failed)}")
