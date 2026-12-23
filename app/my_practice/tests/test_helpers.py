"""
Test helper utilities and mixins for multi-practice testing.
"""

import io
import re
from collections import Counter
from contextlib import contextmanager
from datetime import date
from decimal import Decimal
from unittest.mock import patch

import pypdf
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import connection
from django.test import Client as TestClient
from django.test import RequestFactory, TestCase
from django.test.utils import CaptureQueriesContext

from ..models import BankTransaction, Client, Invoice, Practice, UserPractice
from ..utils.heatmap_utils import get_heatmap_data

User = get_user_model()

# Templates rendered to PDF (utils/pdf_generation.py). They lay out a document,
# not the app's UI, so the UI guardrails (i18n wrapping, privacy blur, no <style>
# block) exempt them. test_numbered_patterns checks this matches every *_pdf.html.
PDF_TEMPLATES = frozenset(
    {
        "my_practice/intake_form_pdf.html",
        "my_practice/invoice_pdf.html",
        "my_practice/questionnaire_pdf.html",
        "my_practice/treatment_contract_pdf.html",
    }
)


@contextmanager
def mark_paid_fails_for(*invoice_numbers):
    """Make ``Invoice.mark_paid`` raise ValidationError for the given invoice numbers.

    Stands in for any validation failure while marking an invoice paid, to test
    that a bank payment is recorded all-or-nothing.
    """
    original = Invoice.mark_paid

    def mark_paid(self, *args, **kwargs):
        if self.invoice_number in invoice_numbers:
            raise ValidationError("This invoice cannot be saved.")
        return original(self, *args, **kwargs)

    with patch.object(Invoice, "mark_paid", mark_paid):
        yield


def make_pdf_bytes(num_pages: int = 1, rotate: int = 0) -> bytes:
    """Return bytes for a real, parseable PDF.

    Upload tests used to hand-roll a stub — b"%PDF-1.0\n1 0 obj<</Type /Catalog>>endobj\n"
    — which has a PDF header but no xref table or EOF marker, so pypdf cannot
    read it. That was invisible until process_upload() started rejecting
    unparseable PDFs, at which point eight tests began failing on uploads that
    had never contained a PDF in the first place. Anything exercising the upload
    path needs bytes that actually parse.
    """
    writer = pypdf.PdfWriter()
    for _ in range(num_pages):
        page = writer.add_blank_page(width=200, height=200)
        if rotate:
            page.rotate(rotate)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


VISUAL_PDF_WIDTH = 400
VISUAL_PDF_HEIGHT = 800


def make_visual_pdf_bytes(rotations: tuple[int, ...] = (0,), bulk: int = 0) -> bytes:
    """Return a PDF whose page orientation is actually observable when rendered.

    make_pdf_bytes() produces square, blank pages, which is fine for the upload
    path but useless for anything about rotation: a blank square looks identical
    at 0°, 90°, 180° and 270°, and its MediaBox does not change shape when a
    viewer rotates it. A rotation bug is invisible against that fixture.

    These pages are portrait (so a quarter turn changes the page shape) and
    carry a black bar across the top (so a half turn changes the pixels).

    `rotations` gives the /Rotate value for each page. `bulk` appends that many
    filler drawing operations, to make a file large enough that Ghostscript
    actually shrinks it — compression is skipped, and the original bytes
    returned, when the output would not be smaller.

    Built as raw PDF rather than through pypdf because attaching a content
    stream to a page needs pypdf's private object API.
    """
    content = [b"0 0 0 rg 20 700 360 80 re f"]
    content.extend(
        b"0.5 0.5 0.5 rg %d %d 3 3 re f" % (20 + (i % 100), 20 + (i % 500)) for i in range(bulk)
    )
    stream = b"\n".join(content)

    objects: list[bytes] = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [{}] /Count {} >>".format(
            " ".join(f"{3 + 2 * i} 0 R" for i in range(len(rotations))), len(rotations)
        ).encode(),
    ]
    for i, rotate in enumerate(rotations):
        objects.append(
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {} {}] /Contents {} 0 R{} >>".format(
                VISUAL_PDF_WIDTH,
                VISUAL_PDF_HEIGHT,
                3 + 2 * i + 1,
                f" /Rotate {rotate}" if rotate else "",
            ).encode()
        )
        objects.append(b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream))

    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"

    xref_offset = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    for offset in offsets:
        out += b"%010d 00000 n \n" % offset
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1,
        xref_offset,
    )
    return bytes(out)


def _repeated_queries(before, after, limit: int = 3) -> list[str]:
    """Name the SQL whose frequency grew, for an N+1 failure message.

    Slicing the tail of the query log (`captured_queries[baseline:]`) reads as
    "the extra queries" but is positional, so it reports whatever happened to
    run last — on the analytics page that meant three unrelated TimeOff selects
    while the actual culprit sat further up the log. Comparing frequencies finds
    the query that repeated instead, which is the one worth looking at.

    Literals are blanked so the N copies of a per-row lookup, which differ only
    by id, collapse into one entry with a count.
    """

    def shape(sql: str) -> str:
        return re.sub(r"\b\d+\b", "?", sql)

    before_counts = Counter(shape(q["sql"]) for q in before.captured_queries)
    after_counts = Counter(shape(q["sql"]) for q in after.captured_queries)
    grew = after_counts - before_counts
    if not grew:
        return ["(no query ran more often — the growth is in distinct queries)"]
    return [
        f"{count}x more: {sql[:200]}{'…' if len(sql) > 200 else ''}"
        for sql, count in grew.most_common(limit)
    ]


class QueryCountMixin:
    """Assert that a page's query count does not grow with the number of rows.

    The older query-count tests in this suite assert a fixed ceiling against a
    fixed amount of seed data, which is a weak guard: the dashboard test seeds
    five clients and allows eleven queries of headroom, so a freshly introduced
    N+1 adds about five queries and passes. Ceilings also drift — every one has
    a comment explaining why it was raised.

    Measuring the same page twice with different row counts tests the shape of
    the query behaviour instead of its size. O(1) stays O(1) whatever the
    baseline, so the assertion neither drifts with unrelated changes nor needs
    a magic number.
    """

    def assertQueryCountStable(self, fetch, add_rows, tolerance=0, label="page"):
        """Render twice — before and after adding rows — and compare counts.

        Args:
            fetch: callable returning the response (asserted 200 both times)
            add_rows: callable that creates more of whatever the page lists
            tolerance: extra queries allowed, for genuinely constant additions
                such as a pagination COUNT appearing once a page fills up
            label: name used in the failure message
        """
        with CaptureQueriesContext(connection) as before:
            self.assertEqual(fetch().status_code, 200, f"{label} did not render")
        baseline = len(before.captured_queries)

        add_rows()

        with CaptureQueriesContext(connection) as after:
            self.assertEqual(fetch().status_code, 200, f"{label} did not render after seeding")
        grown = len(after.captured_queries)

        growth = grown - baseline
        if growth > tolerance:
            self.fail(
                f"{label} query count grew with the row count "
                f"({baseline} -> {grown}, +{growth}, tolerance {tolerance}) — "
                f"this is what an N+1 looks like.\n"
                f"  Queries that ran more often after seeding:\n    "
                + "\n    ".join(_repeated_queries(before, after))
            )


def link_user_to_practice(user, practice, is_owner=True):
    """
    Link a user to a practice via UserPractice.

    Uses get_or_create to avoid duplicate key errors when running tests repeatedly.
    This is required for middleware to set request.current_practice.

    Args:
        user: User instance
        practice: Practice instance
        is_owner: Whether user is owner of the practice

    Returns:
        UserPractice instance
    """
    user_practice, created = UserPractice.objects.get_or_create(
        user=user,
        practice=practice,
        defaults={"is_owner": is_owner},
    )
    return user_practice


def select_practice(http_client, practice):
    """Make ``practice`` the current practice of a logged-in test client.

    The practice middleware reads the slug from the session, so a test client that
    has logged in still sees no data until this is called. The user also has to be
    linked to the practice (``link_user_to_practice``).
    """
    session = http_client.session
    session["current_practice_slug"] = practice.slug
    session.save()


def login_to_practice(user, practice=None, password="testpass123"):
    """A test client logged in as ``user``, with ``practice`` selected when given."""
    http_client = TestClient()
    http_client.login(username=user.username, password=password)
    if practice is not None:
        select_practice(http_client, practice)
    return http_client


class PracticeTestMixin:
    """
    Mixin to provide a default practice for tests.

    Usage:
        class MyTest(PracticeTestMixin, TestCase):
            def setUp(self):
                super().setUp()  # Creates self.practice
                # ... rest of setup
    """

    def setUp(self):
        """Create a default practice for testing."""
        super().setUp()

        # Create default practice
        self.practice = Practice.objects.create(
            name="Test Practice",
            slug="helpers-1",
            title="Test Practitioner",
            email="test@practice.com",
            city="Berlin",
        )

        # Link user to practice if user exists (after this setUp completes)
        # Subclasses should call link_user_to_practice() after creating their user


class BaseTestCase(PracticeTestMixin, TestCase):
    """
    Base test case with practice support and user linking.

    Automatically creates:
    - A default practice (self.practice)
    - A default user (self.user)
    - UserPractice link between them

    Usage:
        class MyTest(BaseTestCase):
            def setUp(self):
                super().setUp()  # Creates practice, user, and links them
                # ... rest of setup
    """

    def setUp(self):
        """Create practice and user with proper linking."""
        super().setUp()

        # Create default user
        self.user = User.objects.create_user(
            username="testuser",
            password="testpass123",
            email="testuser@example.com",
        )

        # Link user to practice for middleware
        link_user_to_practice(self.user, self.practice, is_owner=True)

    pass


def create_test_practice(name="Test Practice", slug=None, **overrides):
    """
    Create a test practice with default values.

    Args:
        name: Practice name
        slug: URL slug (auto-generated from name if not provided)
        **overrides: Any other Practice field, replacing the default

    Returns:
        Practice instance
    """
    fields = {
        "name": name,
        "slug": slug or name.lower().replace(" ", "-"),
        "title": "Test Practitioner",
        "email": f"{slug or 'test'}@practice.com",
        "city": "Berlin",
        "is_active": True,
    }
    fields.update(overrides)
    return Practice.objects.create(**fields)


def create_test_user(practice, username="testuser", password="testpass123", **user_fields):
    """
    Create a user who owns ``practice``.

    Args:
        practice: The Practice the user belongs to (as its owner)
        username: Login name
        password: Login password
        **user_fields: Any other User field, passed to ``create_user``

    Returns:
        User instance
    """
    user = User.objects.create_user(username=username, password=password, **user_fields)
    link_user_to_practice(user, practice)
    return user


def practice_request(practice, path="/"):
    """A GET request whose current practice is ``practice`` (what the scoped forms read)."""
    request = RequestFactory().get(path)
    request.current_practice = practice
    return request


def create_test_client(practice, code="TC", full_name="Max Mustermann", **overrides):
    """
    Create a client of ``practice`` with default values.

    Args:
        practice: The Practice the client belongs to
        code: client_code; also the local part of the default email
        full_name: Client name (dummy names only)
        **overrides: Any other Client field, replacing the default

    Returns:
        Client instance
    """
    fields = {
        "practice": practice,
        "client_code": code,
        "full_name": full_name,
        "email": f"{code.lower()}@example.com",
        "hourly_rate_60": Decimal("90.00"),
    }
    fields.update(overrides)
    return Client.objects.create(**fields)


def create_test_invoice(
    client, number="INV-001", status=Invoice.Status.DRAFT, invoice_date=None, **overrides
):
    """
    Create an invoice for ``client`` (in the client's practice) without items.

    Args:
        client: The Client being billed; its practice becomes the invoice's practice
        number: invoice_number
        status: An ``Invoice.Status`` value
        invoice_date: Defaults to today. A draft's date is reset to today on creation
            by ``Invoice.save()``, so pin it afterwards if a test needs another one.
        **overrides: Any other Invoice field, replacing the default

    Returns:
        Invoice instance
    """
    fields = {
        "practice": client.practice,
        "client": client,
        "invoice_number": number,
        "status": status,
        "invoice_date": invoice_date or date.today(),
    }
    fields.update(overrides)
    return Invoice.objects.create(**fields)


def create_test_bank_transaction(
    practice, amount="90.00", day=date(2026, 1, 15), reference="Test", **overrides
):
    """
    Create an unmatched line of ``practice``'s bank statement.

    Args:
        practice: The Practice whose account it is
        amount: Positive for money received, negative for money spent
        day: Booking and value date
        reference: Payment reference. Practice, day, amount, reference and payer_iban
            together must be unique, so vary it for otherwise equal lines.
        **overrides: Any other BankTransaction field, replacing the default

    Returns:
        BankTransaction instance
    """
    fields = {
        "practice": practice,
        "transaction_date": day,
        "value_date": day,
        "payer_name": "Max Mustermann",
        "reference": reference,
        "amount": Decimal(amount),
        "balance_after": Decimal("1000.00"),
    }
    fields.update(overrides)
    return BankTransaction.objects.create(**fields)


def heatmap_month_clients(month_date, *, practice) -> dict[str, float]:
    """Hours per client code for one month, as the production heatmap computes them."""
    result = get_heatmap_data(
        month_date.year, month_date.month, months_to_show=1, practice=practice
    )
    return result["heatmap_data"][0]["clients"]
