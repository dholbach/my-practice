"""
Tests for file_processing.py — image/PDF compression for uploads and in-place files.
"""

import hashlib
import io
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from unittest import skipIf
from unittest.mock import patch

import pypdf
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from PIL import Image

from ..utils.file_processing import (
    IMAGE_SKIP_BYTES,
    MAX_UPLOAD_BYTES,
    PDF_SKIP_BYTES,
    _compress_pdf_bytes,
    _pdf_is_parseable,
    compress_image_inplace,
    compress_image_upload,
    compress_pdf_inplace,
    process_upload,
    replace_file_atomically,
)
from ..validators import ImageTooLargeError
from .test_helpers import make_pdf_bytes, make_visual_pdf_bytes


def _make_jpeg_bytes(size=(800, 600), color=(200, 50, 50)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="JPEG", quality=95)
    return buf.getvalue()


class CompressImageUploadTest(TestCase):
    def test_resizes_and_converts_to_jpeg(self):
        buf = io.BytesIO()
        Image.new("RGBA", (4000, 100), (0, 0, 0, 0)).save(buf, format="PNG")
        upload = SimpleUploadedFile("scan.png", buf.getvalue(), content_type="image/png")

        result = compress_image_upload(upload)

        self.assertTrue(result.name.endswith(".jpg"))
        img = Image.open(io.BytesIO(result.read()))
        self.assertEqual(img.format, "JPEG")
        self.assertLessEqual(max(img.size), 2400)


# A harmless PostScript image. Pillow's EPS plugin hands this to Ghostscript.
EPS_BYTES = (
    b"%!PS-Adobe-3.0 EPSF-3.0\n%%BoundingBox: 0 0 20 20\n"
    b"1 0 0 setrgbcolor 0 0 20 20 rectfill\nshowpage\n"
)


class ImageFormatAllowListTest(TestCase):
    """Pillow chooses a decoder from the content, so a renamed EPS file must
    be refused before it reaches Ghostscript."""

    def test_eps_named_jpg_upload_is_rejected_without_ghostscript(self):
        upload = SimpleUploadedFile("photo.jpg", EPS_BYTES, content_type="image/jpeg")
        with (
            patch("PIL.EpsImagePlugin.Ghostscript", side_effect=OSError) as gs,
            self.assertRaises(ValueError),
        ):
            process_upload(upload)
        gs.assert_not_called()

    def test_eps_named_jpg_on_disk_is_not_decoded(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "logo.jpg")
            Path(path).write_bytes(EPS_BYTES)
            with (
                patch("PIL.EpsImagePlugin.Ghostscript", side_effect=OSError) as gs,
                self.assertRaises(OSError),
            ):
                compress_image_inplace(path, force=True)
            gs.assert_not_called()

    def test_validator_rejects_eps_and_accepts_jpeg(self):
        from django.core.exceptions import ValidationError

        from ..validators import validate_image_content

        with self.assertRaises(ValidationError):
            validate_image_content(SimpleUploadedFile("logo.jpg", EPS_BYTES))
        validate_image_content(SimpleUploadedFile("logo.jpg", _make_jpeg_bytes()))

    def test_validator_reports_a_decompression_bomb_as_a_form_error(self):
        from django.core.exceptions import ValidationError

        from ..validators import validate_image_content

        # Pillow raises this past twice MAX_IMAGE_PIXELS, and it is not an OSError.
        with (
            patch.object(Image, "MAX_IMAGE_PIXELS", 1),
            self.assertRaises(ValidationError),
        ):
            validate_image_content(SimpleUploadedFile("logo.jpg", _make_jpeg_bytes()))


class ImagePixelLimitTest(TestCase):
    """Pillow only warns between ~89 and ~178 megapixels, so a small, highly
    compressible upload could decode to half a gigabyte. Both upload paths
    refuse an image past MAX_UPLOAD_PIXELS, read from the header, before decoding."""

    def _png(self, size=(20, 20)) -> bytes:
        buf = io.BytesIO()
        Image.new("1", size).save(buf, format="PNG")
        return buf.getvalue()

    def test_upload_past_the_limit_is_refused_before_decoding(self):
        upload = SimpleUploadedFile("scan.png", self._png(), content_type="image/png")
        with (
            patch("my_practice.validators.MAX_UPLOAD_PIXELS", 399),
            patch.object(Image.Image, "load", side_effect=AssertionError("decoded")),
            self.assertRaises(ImageTooLargeError),
        ):
            process_upload(upload)

    def test_validator_refuses_past_the_limit(self):
        from django.core.exceptions import ValidationError

        from ..validators import validate_image_content

        with (
            patch("my_practice.validators.MAX_UPLOAD_PIXELS", 399),
            self.assertRaises(ValidationError),
        ):
            validate_image_content(SimpleUploadedFile("logo.png", self._png()))

    def test_image_at_the_limit_is_accepted(self):
        upload = SimpleUploadedFile("scan.png", self._png(), content_type="image/png")
        with patch("my_practice.validators.MAX_UPLOAD_PIXELS", 400):
            self.assertTrue(process_upload(upload).name.endswith(".jpg"))

    def test_the_limit_fits_a_600_dpi_a4_scan(self):
        from ..validators import MAX_UPLOAD_PIXELS

        self.assertGreaterEqual(MAX_UPLOAD_PIXELS, 4960 * 7016)


class ProcessUploadTest(TestCase):
    def test_rejects_disallowed_extension(self):
        upload = SimpleUploadedFile("evil.svg", b"<svg></svg>", content_type="image/svg+xml")
        with self.assertRaises(ValueError):
            process_upload(upload)

    def test_image_upload_is_compressed(self):
        upload = SimpleUploadedFile("photo.jpg", _make_jpeg_bytes(), content_type="image/jpeg")
        result = process_upload(upload)
        self.assertTrue(result.name.endswith(".jpg"))

    def test_unparseable_image_raises_value_error(self):
        upload = SimpleUploadedFile("photo.jpg", b"not-an-image", content_type="image/jpeg")
        with self.assertRaises(ValueError):
            process_upload(upload)

    def test_pdf_upload_is_passed_through_process_upload(self):
        upload = SimpleUploadedFile("doc.pdf", make_pdf_bytes(), content_type="application/pdf")
        result = process_upload(upload)
        self.assertEqual(result.name, "doc.pdf")

    def test_docx_passthrough_unchanged(self):
        upload = SimpleUploadedFile(
            "notes.docx",
            b"docx-bytes",
            content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )
        result = process_upload(upload)
        self.assertIs(result, upload)

    def test_unparseable_pdf_raises_value_error(self):
        # Mirrors test_unparseable_image_raises_value_error. A file claiming to
        # be a PDF but that pypdf cannot read is not stored: uploaded documents
        # are linked straight from MEDIA_URL and opened in a new tab, so the
        # browser gets handed the file with whatever content type the extension
        # implies, and nothing downstream re-checks it.
        upload = SimpleUploadedFile("doc.pdf", b"not a pdf", content_type="application/pdf")
        with self.assertRaises(ValueError):
            process_upload(upload)

    def test_unparseable_pdf_is_rejected_by_extension_alone(self):
        # Routing is `content_type == "application/pdf" or ext in _PDF_EXTENSIONS`,
        # so a misdeclared content type must not route around the check.
        upload = SimpleUploadedFile("doc.pdf", b"not a pdf", content_type="text/plain")
        with self.assertRaises(ValueError):
            process_upload(upload)

    def test_html_disguised_as_pdf_is_rejected(self):
        # The extension allowlist already blocks .html; this is the same content
        # arriving under a permitted extension.
        upload = SimpleUploadedFile(
            "invoice.pdf",
            b"<html><body><script>alert(1)</script></body></html>",
            content_type="application/pdf",
        )
        with self.assertRaises(ValueError):
            process_upload(upload)

    def test_rejection_message_names_the_file(self):
        upload = SimpleUploadedFile("beleg.pdf", b"garbage", content_type="application/pdf")
        with self.assertRaises(ValueError) as ctx:
            process_upload(upload)
        self.assertIn("beleg.pdf", str(ctx.exception))

    def test_valid_pdf_is_still_accepted(self):
        # The point of the check is to reject what cannot be parsed, not to
        # start refusing ordinary documents.
        upload = SimpleUploadedFile(
            "doc.pdf", make_pdf_bytes(num_pages=3), content_type="application/pdf"
        )
        self.assertEqual(process_upload(upload).name, "doc.pdf")

    def test_rejects_oversized_upload_before_processing(self):
        upload = SimpleUploadedFile("photo.jpg", b"x", content_type="image/jpeg")
        upload.size = MAX_UPLOAD_BYTES + 1
        with self.assertRaises(ValueError):
            process_upload(upload)

    def test_allows_upload_at_exactly_the_size_limit(self):
        upload = SimpleUploadedFile("doc.pdf", make_pdf_bytes(), content_type="application/pdf")
        upload.size = MAX_UPLOAD_BYTES
        result = process_upload(upload)
        self.assertEqual(result.name, "doc.pdf")


class ModelFieldExtensionValidatorTest(TestCase):
    """The admin inlines save straight to the model field without going
    through process_upload, so the field itself has to hold the allowlist."""

    def _field(self, model_name, field_name):
        from django.apps import apps

        return apps.get_model("my_practice", model_name)._meta.get_field(field_name)

    def test_active_content_is_rejected_on_every_upload_field(self):
        from django.core.exceptions import ValidationError

        for model_name, field_name in [
            ("ClientDocument", "file"),
            ("ExpenseReceipt", "file"),
            ("Practice", "logo"),
            ("Practice", "signature"),
        ]:
            for name in ["note.html", "logo.svg", "scan.eps"]:
                with (
                    self.subTest(field=f"{model_name}.{field_name}", name=name),
                    self.assertRaises(ValidationError),
                ):
                    self._field(model_name, field_name).run_validators(
                        SimpleUploadedFile(name, b"x")
                    )

    def test_documents_still_accept_pdf_and_docx(self):
        for name in ["letter.pdf", "intake.docx", "scan.JPG"]:
            with self.subTest(name=name):
                self._field("ClientDocument", "file").run_validators(SimpleUploadedFile(name, b"x"))


class PdfParseabilityTest(TestCase):
    def test_pdf_is_parseable_accepts_a_real_pdf(self):
        self.assertTrue(_pdf_is_parseable(make_pdf_bytes()))

    def test_pdf_is_parseable_rejects_garbage_and_empty_input(self):
        self.assertFalse(_pdf_is_parseable(b"not a pdf"))
        self.assertFalse(_pdf_is_parseable(b""))


def _render_pages(data: bytes) -> list[str]:
    """Rasterise every page and return a hash per page.

    Appearance is the only sound assertion about rotation. Checking the
    /Rotate value cannot distinguish "rotation preserved" from "rotation
    applied twice": Ghostscript consumes an input /Rotate by rotating the
    content and swapping the MediaBox, so an output page that looks right
    carries no /Rotate at all, and one that has been turned a second time
    carries exactly the value the original had. This module used to restore
    /Rotate onto gs output on that misreading, and every rotation test passed
    while scanned documents came back on their side or upside down.
    """
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "in.pdf"
        src.write_bytes(data)
        subprocess.run(
            [
                "gs",
                "-sDEVICE=png16m",
                "-r18",
                "-dNOPAUSE",
                "-dQUIET",
                "-dBATCH",
                f"-sOutputFile={Path(tmp) / 'page-%03d.png'}",
                str(src),
            ],
            check=True,
            capture_output=True,
        )
        return [
            hashlib.md5(png.read_bytes()).hexdigest()
            for png in sorted(Path(tmp).glob("page-*.png"))
        ]


@skipIf(shutil.which("gs") is None, "ghostscript not installed")
class PdfCompressionRotationTest(TestCase):
    """Compression must not change how a rotated page looks."""

    def test_compression_preserves_appearance_for_every_rotation(self):
        for rotate in (0, 90, 180, 270):
            with self.subTest(rotate=rotate):
                original = make_visual_pdf_bytes((rotate,), bulk=500)
                compressed = _compress_pdf_bytes(original)
                self.assertLess(
                    len(compressed),
                    len(original),
                    "fixture must be large enough that gs actually compresses it, "
                    "otherwise the original bytes are returned and nothing is tested",
                )
                self.assertEqual(_render_pages(original), _render_pages(compressed))

    def test_compression_preserves_appearance_of_mixed_rotations(self):
        original = make_visual_pdf_bytes((0, 90, 180, 270), bulk=500)
        compressed = _compress_pdf_bytes(original)
        self.assertLess(len(compressed), len(original))
        self.assertEqual(_render_pages(original), _render_pages(compressed))

    def test_inplace_compression_preserves_appearance(self):
        # bulk large enough to clear PDF_SKIP_BYTES, or the file is skipped.
        original = make_visual_pdf_bytes((90, 180), bulk=20_000)
        self.assertGreater(len(original), PDF_SKIP_BYTES)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "scan.pdf"
            path.write_bytes(original)
            saved = compress_pdf_inplace(str(path))
            self.assertGreater(saved, 0)
            self.assertEqual(_render_pages(original), _render_pages(path.read_bytes()))


class CompressPdfBytesTest(TestCase):
    def test_compresses_real_pdf_or_returns_original(self):
        pdf_bytes = make_pdf_bytes(num_pages=1)
        result = _compress_pdf_bytes(pdf_bytes)
        # gs may not shrink a trivial blank page below its own overhead;
        # either way the result must still be a valid, readable PDF.
        pypdf.PdfReader(io.BytesIO(result))

    def test_gs_not_found_returns_original(self):
        from unittest.mock import patch

        pdf_bytes = make_pdf_bytes(num_pages=1)
        with patch(
            "my_practice.utils.file_processing.subprocess.run",
            side_effect=FileNotFoundError,
        ):
            result = _compress_pdf_bytes(pdf_bytes)
        self.assertEqual(result, pdf_bytes)

    def test_gs_runs_in_safer_mode(self):
        """Uploads are untrusted PostScript; -dSAFER blocks file and device
        access from inside it. Recent gs defaults to it, but an older distro
        package or a GS_OPTIONS override would not."""
        from unittest.mock import MagicMock, patch

        failed = MagicMock(returncode=1, stderr="")
        with patch("my_practice.utils.file_processing.subprocess.run", return_value=failed) as run:
            _compress_pdf_bytes(make_pdf_bytes(num_pages=1))
        self.assertIn("-dSAFER", run.call_args.args[0])

    def test_gs_failure_returns_original(self):
        from unittest.mock import MagicMock, patch

        pdf_bytes = make_pdf_bytes(num_pages=1)
        failed = MagicMock(returncode=1, stderr="boom")
        with patch("my_practice.utils.file_processing.subprocess.run", return_value=failed):
            result = _compress_pdf_bytes(pdf_bytes)
        self.assertEqual(result, pdf_bytes)


class CompressImageInplaceTest(TestCase):
    def _write_temp_jpeg(self, size=(4000, 100)) -> str:
        fd, path = tempfile.mkstemp(suffix=".jpg")
        os.close(fd)
        Image.new("RGB", size, (10, 20, 30)).save(path, format="JPEG", quality=95)
        return path

    def test_resizes_large_image_in_place(self):
        path = self._write_temp_jpeg()
        try:
            saved = compress_image_inplace(path)
            self.assertGreater(saved, 0)
            img = Image.open(path)
            self.assertLessEqual(max(img.size), 2400)
        finally:
            os.unlink(path)

    def test_skips_small_image_without_force(self):
        fd, path = tempfile.mkstemp(suffix=".jpg")
        os.close(fd)
        Image.new("RGB", (50, 50), (1, 2, 3)).save(path, format="JPEG")
        try:
            self.assertLess(os.path.getsize(path), IMAGE_SKIP_BYTES)
            saved = compress_image_inplace(path)
            self.assertEqual(saved, 0)
        finally:
            os.unlink(path)

    def test_recompresses_small_image_with_orientation_tag(self):
        """A small image with a non-normal EXIF orientation must NOT be skipped."""
        fd, path = tempfile.mkstemp(suffix=".jpg")
        os.close(fd)
        img = Image.new("RGB", (50, 50), (1, 2, 3))
        exif = img.getexif()
        exif[0x0112] = 6  # rotated 90° CW
        img.save(path, format="JPEG", exif=exif)
        try:
            saved = compress_image_inplace(path)
            self.assertGreater(saved, 0)
            self.assertEqual(Image.open(path).getexif().get(0x0112, 1), 1)
        finally:
            os.unlink(path)

    def test_force_recompresses_small_image(self):
        fd, path = tempfile.mkstemp(suffix=".jpg")
        os.close(fd)
        Image.new("RGB", (50, 50), (1, 2, 3)).save(path, format="JPEG", quality=100)
        try:
            saved = compress_image_inplace(path, force=True)
            self.assertGreaterEqual(saved, 0)
        finally:
            os.unlink(path)

    def test_png_is_reencoded_in_place(self):
        fd, path = tempfile.mkstemp(suffix=".png")
        os.close(fd)
        Image.new("RGB", (4000, 100), (5, 5, 5)).save(path, format="PNG")
        try:
            compress_image_inplace(path)
            img = Image.open(path)
            self.assertEqual(img.format, "PNG")
            self.assertLessEqual(max(img.size), 2400)
        finally:
            os.unlink(path)

    def test_unknown_extension_is_skipped(self):
        fd, path = tempfile.mkstemp(suffix=".bmp")
        os.close(fd)
        Image.new("RGB", (4000, 100), (5, 5, 5)).save(path, format="BMP")
        try:
            saved = compress_image_inplace(path)
            self.assertEqual(saved, 0)
        finally:
            os.unlink(path)


class CompressPdfInplaceTest(TestCase):
    def test_skips_small_pdf(self):
        fd, path = tempfile.mkstemp(suffix=".pdf")
        os.close(fd)
        Path(path).write_bytes(make_pdf_bytes())
        try:
            self.assertLess(os.path.getsize(path), PDF_SKIP_BYTES)
            saved = compress_pdf_inplace(path)
            self.assertEqual(saved, 0)
        finally:
            os.unlink(path)

    def test_compresses_large_pdf(self):
        writer = pypdf.PdfWriter()
        writer.add_blank_page(width=200, height=200)
        # Pad the PDF past the skip threshold via a custom metadata field —
        # simplest way to guarantee size without fighting image-embedding APIs.
        writer.add_metadata({"/Padding": "X" * (PDF_SKIP_BYTES + 1000)})
        out = io.BytesIO()
        writer.write(out)

        fd, path = tempfile.mkstemp(suffix=".pdf")
        os.close(fd)
        Path(path).write_bytes(out.getvalue())
        try:
            self.assertGreater(os.path.getsize(path), PDF_SKIP_BYTES)
            compress_pdf_inplace(path)
            # Whatever happened (compressed or left alone on no-improvement),
            # the file must still be a valid, readable PDF.
            pypdf.PdfReader(path)
        finally:
            os.unlink(path)

    def test_gs_not_found_returns_zero(self):
        from unittest.mock import patch

        fd, path = tempfile.mkstemp(suffix=".pdf")
        os.close(fd)
        Path(path).write_bytes(make_pdf_bytes())
        # Force past the skip threshold.
        with open(path, "ab") as f:
            f.write(b"0" * (PDF_SKIP_BYTES + 1000))
        try:
            with patch(
                "my_practice.utils.file_processing.subprocess.run",
                side_effect=FileNotFoundError,
            ):
                saved = compress_pdf_inplace(path)
            self.assertEqual(saved, 0)
        finally:
            os.unlink(path)


class ReplaceFileAtomicallyTest(TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.path = Path(self.dir) / "scan.jpg"
        self.path.write_bytes(b"original")
        self.path.chmod(0o644)

    def test_replaces_content_and_keeps_mode(self):
        replace_file_atomically(self.path, lambda f: f.write(b"new"))
        self.assertEqual(self.path.read_bytes(), b"new")
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o644)
        self.assertEqual(os.listdir(self.dir), ["scan.jpg"])

    def test_failed_write_leaves_original_and_no_temp_file(self):
        def write(handle):
            handle.write(b"half")
            raise OSError("disk full")

        with self.assertRaises(OSError):
            replace_file_atomically(self.path, write)
        self.assertEqual(self.path.read_bytes(), b"original")
        self.assertEqual(os.listdir(self.dir), ["scan.jpg"])

    def test_image_inplace_keeps_mode(self):
        Image.new("RGB", (4000, 100), (10, 20, 30)).save(self.path, format="JPEG", quality=95)
        self.path.chmod(0o644)
        self.assertGreater(compress_image_inplace(str(self.path)), 0)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o644)

    def test_pdf_inplace_keeps_mode(self):
        pdf = Path(self.dir) / "scan.pdf"
        pdf.write_bytes(make_pdf_bytes() + b"0" * (PDF_SKIP_BYTES + 1000))
        pdf.chmod(0o644)

        def fake_gs(args, **kwargs):
            out = next(a for a in args if a.startswith("-sOutputFile="))
            Path(out.removeprefix("-sOutputFile=")).write_bytes(make_pdf_bytes())
            return subprocess.CompletedProcess(args, 0, "", "")

        with patch("my_practice.utils.file_processing.subprocess.run", side_effect=fake_gs):
            self.assertGreater(compress_pdf_inplace(str(pdf)), 0)
        self.assertEqual(pdf.stat().st_mode & 0o777, 0o644)

    def test_upload_compression_uses_a_private_directory(self):
        seen = {}

        def fake_gs(args, **kwargs):
            out = Path(next(a for a in args if a.startswith("-sOutputFile=")).split("=", 1)[1])
            seen["dir_mode"] = out.parent.stat().st_mode & 0o777
            seen["dir"] = out.parent
            return subprocess.CompletedProcess(args, 1, "", "failed")

        with patch("my_practice.utils.file_processing.subprocess.run", side_effect=fake_gs):
            _compress_pdf_bytes(make_pdf_bytes())
        self.assertEqual(seen["dir_mode"], 0o700)
        self.assertFalse(seen["dir"].exists())
