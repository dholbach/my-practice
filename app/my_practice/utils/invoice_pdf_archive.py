"""
The PDF of an issued invoice, stored once and handed out unchanged (ADR-0013).

A draft is rendered from current data every time. An issued invoice is not: its PDF
prints the practice's name, address, bank details and signature, the client's address
and the diagnosis, and any of those may change later.
"""

import logging

from django.core.files.base import ContentFile
from django.db import IntegrityError, transaction
from django.utils.translation import gettext as _
from weasyprint.text.fonts import FontConfiguration

from ..models import Invoice, IssuedInvoicePdf
from .pdf_generation import prepare_practice_images, render_invoice_pdf_bytes

logger = logging.getLogger(__name__)


class StoredInvoicePdfMissingError(Exception):
    """An invoice's PDF was stored but its file is gone, e.g. after a database-only restore.

    Not papered over with a fresh rendering: that could differ from what was sent.
    """


def missing_pdf_text(invoice: Invoice) -> str:
    """What to tell the user when get_invoice_pdf raises StoredInvoicePdfMissingError."""
    return _(
        "The stored PDF of invoice %(number)s is missing. Restore the media files from a backup."
    ) % {"number": invoice.invoice_number}


def _render(invoice: Invoice, font_config: FontConfiguration | None = None) -> tuple[bytes, str]:
    logo_data, signature_data = prepare_practice_images(invoice.practice)
    return render_invoice_pdf_bytes(
        invoice, invoice.practice, logo_data, signature_data, font_config
    )


def store_invoice_pdf(
    invoice: Invoice, pdf_bytes: bytes, filename: str, *, rebuilt: bool
) -> IssuedInvoicePdf:
    """Keep ``pdf_bytes`` as the invoice's PDF, unless it already has one; return the kept one."""
    existing = IssuedInvoicePdf.objects.filter(invoice_id=invoice.pk).first()
    if existing is not None:
        return existing

    stored = IssuedInvoicePdf(invoice=invoice, rebuilt=rebuilt)
    stored.file.save(filename, ContentFile(pdf_bytes), save=False)
    try:
        with transaction.atomic():
            stored.save()
    except IntegrityError:
        # Another request stored it in the meantime; the first one counts.
        stored.file.delete(save=False)
        return IssuedInvoicePdf.objects.get(invoice_id=invoice.pk)
    except Exception:
        stored.file.delete(save=False)
        raise
    return stored


def store_newly_issued_pdf(invoice_id: int) -> None:
    """Store the PDF of an invoice that has just left draft (called by signals.py on commit)."""
    invoice = Invoice.objects.filter(pk=invoice_id, issued_pdf__isnull=True).first()
    if invoice is not None and invoice.is_locked:
        store_invoice_pdf(invoice, *_render(invoice), rebuilt=False)


def get_invoice_pdf(
    invoice: Invoice, font_config: FontConfiguration | None = None
) -> tuple[bytes, str]:
    """The invoice's PDF and its download name: stored once issued, rendered while a draft.

    An issued invoice without a stored PDF (issued before they were kept, or storing it
    failed) is rendered and stored now, marked as rebuilt.

    Raises:
        StoredInvoicePdfMissingError: the stored file is not on disk.
    """
    if not invoice.is_locked:
        return _render(invoice, font_config)

    stored = IssuedInvoicePdf.objects.filter(invoice_id=invoice.pk).first()
    if stored is None:
        stored = store_invoice_pdf(invoice, *_render(invoice, font_config), rebuilt=True)
    try:
        with stored.file.open("rb") as handle:
            return handle.read(), stored.filename
    except FileNotFoundError as exc:
        logger.error("Stored PDF of invoice %s is missing: %s", invoice.pk, stored.file.name)
        raise StoredInvoicePdfMissingError(stored.file.name) from exc
