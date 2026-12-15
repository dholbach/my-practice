"""
Shared field validators.

Deliberately dependency-free (no models, no utils): ``models/practice.py``
imports from here, and anything that reaches ``my_practice.utils`` from a model
module triggers ``utils/__init__.py``, which imports builders that import
``..models`` — a circular import during model loading.
"""

import re

from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator
from django.utils.formats import number_format
from django.utils.translation import gettext
from PIL import Image

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".tiff", ".tif"}
# The Pillow decoders for those extensions. Pillow picks a decoder from the
# file's content, not its name, so every Image.open() on an uploaded file
# passes formats=PIL_IMAGE_FORMATS: a PostScript file named photo.jpg would
# otherwise go to the EPS plugin, which runs Ghostscript on it.
PIL_IMAGE_FORMATS = ("JPEG", "PNG", "GIF", "WEBP", "BMP", "TIFF")
# Pillow only warns between ~89 and ~178 megapixels, so a small, highly compressible
# upload could decode to half a gigabyte. 40 MP still takes an A4 page scanned at 600 dpi.
MAX_UPLOAD_PIXELS = 40_000_000


class ImageTooLargeError(ValueError):
    """An uploaded image has more pixels than MAX_UPLOAD_PIXELS."""


def check_image_pixels(img: Image.Image, name: str) -> None:
    """Refuse an image past MAX_UPLOAD_PIXELS; the header is enough, nothing is decoded."""
    pixels = img.width * img.height
    if pixels > MAX_UPLOAD_PIXELS:
        raise ImageTooLargeError(
            gettext("Image '%(name)s' is too large: %(size)s megapixels, the limit is %(limit)s.")
            % {
                "name": name,
                "size": number_format(pixels / 1_000_000, 1),
                "limit": MAX_UPLOAD_PIXELS // 1_000_000,
            }
        )


PDF_EXTENSIONS = {".pdf"}
# Explicit allowlist — anything outside this is rejected by process_upload.
# Active-content types (.svg, .html, .xml, .js, …) are intentionally excluded.
UPLOAD_EXTENSIONS = IMAGE_EXTENSIONS | PDF_EXTENSIONS | {".doc", ".docx"}

# The same allowlists on the model fields, so an upload that bypasses
# process_upload (the admin inlines) is held to them too. For the ImageFields
# this is narrower than Django's default, which accepts anything Pillow can
# open — including .eps/.ps, which Pillow hands to Ghostscript.
validate_upload_extension = FileExtensionValidator(sorted(e[1:] for e in UPLOAD_EXTENSIONS))
validate_image_extension = FileExtensionValidator(sorted(e[1:] for e in IMAGE_EXTENSIONS))


def validate_image_content(value) -> None:
    """Reject an image whose content isn't one of PIL_IMAGE_FORMATS.

    Django's ImageField opens the file with every Pillow format, so an EPS
    file renamed to .jpg passes both its check and the extension check.
    """
    try:
        value.seek(0)
        with Image.open(value, formats=PIL_IMAGE_FORMATS) as img:
            check_image_pixels(img, getattr(value, "name", ""))
    except ImageTooLargeError as exc:
        raise ValidationError(str(exc), code="image_too_large") from None
    except OSError, ValueError, Image.DecompressionBombError:
        raise ValidationError(
            gettext("Image file '%(name)s' could not be processed."),
            code="invalid_image",
            params={"name": getattr(value, "name", "")},
        ) from None
    finally:
        value.seek(0)


# A placeholder is exactly ``{word}``. Deliberately narrow: it is also what
# render_email_template() substitutes, so validation and rendering agree on
# what counts as a placeholder, and attribute/index traversal such as
# ``{client.__class__}`` is not a placeholder at all.
PLACEHOLDER_RE = re.compile(r"\{(\w+)\}")

# Every key get_invoice_email_content() puts in the render context. Both the
# subject and the body templates are rendered against the same dict.
INVOICE_EMAIL_PLACEHOLDERS = frozenset(
    {"salutation", "sessions_intro", "invoice_number", "amount", "date", "client_name"}
)


def validate_email_template_placeholders(value: str) -> None:
    """Reject invoice email templates containing unknown ``{placeholders}``.

    Rendering leaves an unknown placeholder standing rather than raising (see
    render_email_template), so without this a typo'd ``{Betrag}`` would reach
    the client verbatim in an otherwise normal-looking email. Catching it at
    save time puts the error in front of the one person who can fix it.
    """
    unknown = sorted(set(PLACEHOLDER_RE.findall(value or "")) - INVOICE_EMAIL_PLACEHOLDERS)
    if unknown:
        raise ValidationError(
            gettext("Unknown placeholder(s): %(unknown)s. Available: %(available)s"),
            params={
                "unknown": ", ".join("{%s}" % u for u in unknown),
                "available": ", ".join("{%s}" % p for p in sorted(INVOICE_EMAIL_PLACEHOLDERS)),
            },
        )
