"""The PDF of an issued invoice is stored once and handed out unchanged (ADR-0013)."""

import io
import tempfile
import zipfile
from datetime import date
from decimal import Decimal
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from django.core import mail
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from ..models import Invoice, IssuedInvoicePdf, allow_issued_invoice_writes
from ..storage import is_encrypted
from ..utils.invoice_pdf_archive import get_invoice_pdf, store_invoice_pdf
from .test_helpers import BaseTestCase, create_test_client

RENDER = "my_practice.utils.invoice_pdf_archive.render_invoice_pdf_bytes"


def fake_render(invoice, practice, *_args):
    """The practice's name stands in for everything an invoice prints from live data."""
    return f"%PDF {practice.name}".encode(), f"Rechnung_{invoice.invoice_number}.pdf"


class InvoicePdfArchiveTestBase(BaseTestCase):
    def setUp(self):
        super().setUp()
        tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(tmpdir.cleanup)
        self.media_root = Path(tmpdir.name)
        override = override_settings(MEDIA_ROOT=self.media_root)
        override.enable()
        self.addCleanup(override.disable)
        patcher = patch(RENDER, side_effect=fake_render)
        self.render = patcher.start()
        self.addCleanup(patcher.stop)

        self.practice.name = "Old Name"
        self.practice.save()
        self.client_obj = create_test_client(self.practice, "XX-1", email="mail@example.com")
        self.client.login(username="testuser", password="testpass123")

    def make_invoice(self, number="INV-001", status=Invoice.Status.DRAFT) -> Invoice:
        with allow_issued_invoice_writes():
            return Invoice.objects.create(
                practice=self.practice,
                client=self.client_obj,
                invoice_number=number,
                status=status,
                paid_date=timezone.localdate() if status == Invoice.Status.PAID else None,
                total=Decimal("100.00"),
            )

    def issue(self, invoice, status=Invoice.Status.SENT):
        with self.captureOnCommitCallbacks(execute=True):
            invoice.transition_to(status)

    def rename_practice(self):
        self.practice.name = "New Name"
        self.practice.save()

    def download(self, invoice):
        return self.client.get(reverse("invoice_pdf", args=[invoice.pk]))


class StoredOnIssueTests(InvoicePdfArchiveTestBase):
    def test_an_issued_invoice_keeps_its_pdf_when_the_practice_changes(self):
        for status in (Invoice.Status.SENT, Invoice.Status.PAID):
            with self.subTest(status=status):
                self.practice.name = "Old Name"
                self.practice.save()
                invoice = self.make_invoice(f"INV-{status}")
                self.issue(invoice, status)
                self.rename_practice()

                response = self.download(invoice)

                self.assertEqual(response.content, b"%PDF Old Name")
                self.assertIn(f"Rechnung_INV-{status}.pdf", response["Content-Disposition"])
                self.assertFalse(invoice.issued_pdf.rebuilt)

    def test_a_draft_follows_the_current_data_and_stores_nothing(self):
        invoice = self.make_invoice()
        self.rename_practice()

        self.assertEqual(self.download(invoice).content, b"%PDF New Name")
        self.assertFalse(IssuedInvoicePdf.objects.exists())

    def test_later_status_changes_keep_the_first_pdf(self):
        invoice = self.make_invoice()
        self.issue(invoice)
        self.rename_practice()
        self.issue(invoice, Invoice.Status.PAID)
        self.issue(invoice, Invoice.Status.SENT)
        self.issue(invoice, Invoice.Status.CANCELLED)

        self.assertEqual(get_invoice_pdf(invoice)[0], b"%PDF Old Name")
        self.assertEqual(self.render.call_count, 1)

    def test_a_failing_rendering_does_not_undo_the_status_change(self):
        invoice = self.make_invoice()
        self.render.side_effect = RuntimeError("boom")
        self.issue(invoice)

        invoice.refresh_from_db()
        self.assertEqual(invoice.status, Invoice.Status.SENT)
        self.assertFalse(IssuedInvoicePdf.objects.exists())

    def test_the_file_is_encrypted_on_disk(self):
        invoice = self.make_invoice()
        self.issue(invoice)

        self.assertTrue(is_encrypted((self.media_root / invoice.issued_pdf.file.name).read_bytes()))

    def test_a_slash_in_the_number_stays_out_of_the_path(self):
        invoice = self.make_invoice("INV/../1")
        self.issue(invoice)

        folder = self.media_root / "invoices" / str(date.today().year)
        self.assertEqual(len(list(folder.iterdir())), 1)

    def test_storing_twice_keeps_the_first_and_leaves_no_extra_file(self):
        invoice = self.make_invoice()
        self.issue(invoice)
        with patch.object(IssuedInvoicePdf.objects, "filter") as lookup:
            # The other request has not committed yet when this one looks.
            lookup.return_value.first.return_value = None
            store_invoice_pdf(invoice, b"%PDF second", "Rechnung_INV-001.pdf", rebuilt=True)

        self.assertEqual(get_invoice_pdf(invoice)[0], b"%PDF Old Name")
        self.assertEqual(len([p for p in self.media_root.rglob("*") if p.is_file()]), 1)


class EmailedPdfTests(InvoicePdfArchiveTestBase):
    def send(self, invoice):
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(
                reverse("send_invoice_email", args=[invoice.pk]), {"quick_send": "true"}
            )

    def test_the_attached_bytes_are_the_stored_ones(self):
        invoice = self.make_invoice()
        # Every rendering differs, as real ones do by their creation time.
        self.render.side_effect = [(b"%PDF 1", "Rechnung_1.pdf"), (b"%PDF 2", "Rechnung_1.pdf")]
        self.send(invoice)

        invoice.refresh_from_db()
        self.assertEqual(mail.outbox[0].attachments[0][1], b"%PDF 1")
        self.assertEqual(get_invoice_pdf(invoice)[0], b"%PDF 1")
        self.assertFalse(invoice.issued_pdf.rebuilt)

    def test_a_failed_send_stores_nothing(self):
        invoice = self.make_invoice()
        with patch("django.core.mail.EmailMessage.send", side_effect=OSError("down")):
            self.send(invoice)

        invoice.refresh_from_db()
        self.assertEqual(invoice.status, Invoice.Status.DRAFT)
        self.assertFalse(IssuedInvoicePdf.objects.exists())

    def test_an_invoice_paid_on_the_spot_is_sent_as_it_was_issued(self):
        invoice = self.make_invoice()
        self.issue(invoice, Invoice.Status.PAID)
        self.rename_practice()
        self.send(invoice)

        self.assertEqual(mail.outbox[0].attachments[0][1], b"%PDF Old Name")


class OlderInvoiceTests(InvoicePdfArchiveTestBase):
    """Invoices issued before their PDFs were stored."""

    def test_the_first_download_stores_it_and_the_page_says_so(self):
        invoice = self.make_invoice(status=Invoice.Status.SENT)
        self.download(invoice)
        self.rename_practice()

        self.assertEqual(self.download(invoice).content, b"%PDF Old Name")
        self.assertTrue(invoice.issued_pdf.rebuilt)
        page = self.client.get(reverse("invoice_detail", args=[invoice.pk]))
        self.assertEqual(page.context["rebuilt_pdf"], invoice.issued_pdf)
        self.assertContains(page, timezone.localdate().strftime("%d.%m.%Y"))

    def test_the_command_stores_every_issued_invoice_once(self):
        paid = self.make_invoice("INV-001", Invoice.Status.PAID)
        self.make_invoice("INV-002")
        call_command("store_invoice_pdfs", stdout=StringIO())
        call_command("store_invoice_pdfs", stdout=StringIO())

        self.assertEqual([p.invoice for p in IssuedInvoicePdf.objects.all()], [paid])
        self.assertEqual(self.render.call_count, 1)

    def test_one_failing_invoice_does_not_stop_the_command(self):
        self.make_invoice("INV-001", Invoice.Status.SENT)
        good = self.make_invoice("INV-002", Invoice.Status.SENT)
        self.render.side_effect = [RuntimeError("boom"), (b"%PDF", "Rechnung_INV-002.pdf")]

        with self.assertRaisesMessage(CommandError, "INV-001"):
            call_command("store_invoice_pdfs", stdout=StringIO())
        self.assertEqual([p.invoice for p in IssuedInvoicePdf.objects.all()], [good])


class MissingFileTests(InvoicePdfArchiveTestBase):
    """A database restored without its media: say so, never render a substitute."""

    def setUp(self):
        super().setUp()
        self.invoice = self.make_invoice()
        self.issue(self.invoice, Invoice.Status.PAID)
        (self.media_root / self.invoice.issued_pdf.file.name).unlink()
        self.render.reset_mock()

    def test_download_archive_and_email_refuse(self):
        batch = {"year": timezone.localdate().year, "status": "paid"}
        send = reverse("send_invoice_email", args=[self.invoice.pk])
        for name, respond in (
            ("download", lambda: self.download(self.invoice)),
            ("archive", lambda: self.client.post(reverse("invoice_batch_download"), batch)),
            ("email", lambda: self.client.post(send, {"quick_send": "true"})),
        ):
            with self.subTest(name):
                response = respond()
                self.assertEqual(response.status_code, 302)
                page = self.client.get(response.url)
                self.assertTrue(any("INV-001" in str(m) for m in page.context["messages"]))
        self.assertEqual(mail.outbox, [])
        self.render.assert_not_called()


class ArchiveAndDeletionTests(InvoicePdfArchiveTestBase):
    def test_the_year_archive_holds_the_stored_pdfs(self):
        invoice = self.make_invoice()
        self.issue(invoice, Invoice.Status.PAID)
        self.rename_practice()
        response = self.client.post(
            reverse("invoice_batch_download"),
            {"year": timezone.localdate().year, "status": "paid"},
        )

        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            self.assertEqual(archive.read("XX-1_Rechnung_INV-001.pdf"), b"%PDF Old Name")

    def test_deleting_an_invoice_after_retention_removes_the_file(self):
        invoice = self.make_invoice()
        self.issue(invoice)
        path = self.media_root / invoice.issued_pdf.file.name
        self.assertTrue(path.exists())
        with allow_issued_invoice_writes():
            Invoice.objects.filter(pk=invoice.pk).update(invoice_date=date(2010, 1, 1))
        with self.captureOnCommitCallbacks(execute=True):
            Invoice.objects.get(pk=invoice.pk).delete()

        self.assertFalse(path.exists())
