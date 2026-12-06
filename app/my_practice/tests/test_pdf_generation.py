"""Tests for utils/pdf_generation.py that apply to every PDF the practice renders."""

import io

from django.test import TestCase
from pypdf import PdfReader

from my_practice.models import Client
from my_practice.utils.pdf_generation import (
    generate_contract_pdf_bytes,
    generate_intake_form_pdf_bytes,
    generate_questionnaire_pdf_bytes,
    render_invoice_pdf_bytes,
)

from .test_helpers import create_test_client, create_test_invoice, create_test_practice


def _embedded_font_names(pdf_bytes: bytes) -> set[str]:
    """The /BaseFont names of every font used on any page."""
    names: set[str] = set()
    for page in PdfReader(io.BytesIO(pdf_bytes)).pages:
        fonts = page.get("/Resources", {}).get_object().get("/Font", {}).get_object()
        for ref in fonts.values():
            names.add(str(ref.get_object().get("/BaseFont", "")))
    return names


class PdfFontTest(TestCase):
    """Every PDF embeds the practice's Newsreader font.

    The templates share invoice_pdf_base.css, which loads the font by a URL
    relative to static/. A PDF rendered without that base URL loses the font
    silently and falls back to a default serif, so nothing but the embedded
    font names shows it.
    """

    def setUp(self):
        self.practice = create_test_practice(slug="pdf-font-test")
        self.client_obj = create_test_client(
            self.practice, code="XX-1", language=Client.Language.DE
        )

    def assertUsesNewsreader(self, pdf_bytes: bytes) -> None:
        fonts = _embedded_font_names(pdf_bytes)
        self.assertTrue(
            any("Newsreader" in name for name in fonts),
            f"Newsreader not embedded; fonts used: {sorted(fonts)}",
        )

    def test_invoice(self):
        invoice = create_test_invoice(self.client_obj)
        pdf_bytes, _ = render_invoice_pdf_bytes(invoice, self.practice, None, None)
        self.assertUsesNewsreader(pdf_bytes)

    def test_treatment_contract(self):
        pdf_bytes, _ = generate_contract_pdf_bytes(self.client_obj, self.practice, "de")
        self.assertUsesNewsreader(pdf_bytes)

    def test_intake_form(self):
        pdf_bytes, _ = generate_intake_form_pdf_bytes(self.client_obj, self.practice, "de")
        self.assertUsesNewsreader(pdf_bytes)

    def test_questionnaire(self):
        pdf_bytes, _ = generate_questionnaire_pdf_bytes("gad7", self.practice, "de")
        self.assertUsesNewsreader(pdf_bytes)
