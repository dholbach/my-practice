"""The database itself keeps what a client was sent as it is (ADR-0017).

The signals refuse the same when an object is saved or deleted (test_invoice_lock.py).
``update()``, ``bulk_update()`` and ``bulk_create()`` skip signals, so these tests use them.
"""

from datetime import date, time, timedelta
from decimal import Decimal

from django.db import DatabaseError, IntegrityError, connection, transaction
from django.utils import timezone

from ..models import (
    INVOICE_RETENTION_YEARS,
    Invoice,
    InvoiceItem,
    IssuedInvoicePdf,
    Session,
    allow_issued_invoice_writes,
)
from ..models.gebueh import GebuhZiffer, Leistungserfassung
from ..models.invoice import LOCKED_INVOICE_FIELDS, LOCKED_SESSION_FIELDS
from .race_helpers import RaceTestCase
from .test_helpers import BaseTestCase, create_test_client, create_test_practice
from .test_invoice_lock import InvoiceLockFixtureMixin

ISSUED = (
    Invoice.Status.SENT,
    Invoice.Status.PAID,
    Invoice.Status.CANCELLED,
    Invoice.Status.WRITTEN_OFF,
)


class FrozenBase(InvoiceLockFixtureMixin, BaseTestCase):
    def assertRefused(self, rule, write):
        with self.assertRaisesMessage(IntegrityError, rule), transaction.atomic():
            write()

    def rows(self, obj):
        return type(obj)._default_manager.filter(pk=obj.pk)

    def store_pdf(self, invoice):
        return IssuedInvoicePdf.objects.create(invoice=invoice, file="invoices/x.pdf")


class InvoiceRowTest(FrozenBase):
    def new_values(self, invoice):
        other_practice = create_test_practice(name="Other Practice", slug="other-practice")
        return {
            "invoice_number": "XX-99",
            "client_id": create_test_client(self.practice, "YY", "Anna Schmidt").pk,
            "practice_id": other_practice.pk,
            "invoice_date": invoice.invoice_date - timedelta(days=1),
            "tax_rate": Decimal("19.00"),
            "subtotal": Decimal("1.00"),
            "tax_amount": Decimal("1.00"),
            "total": Decimal("1.00"),
        }

    def test_every_locked_field_is_frozen(self):
        """Also the guard that the trigger and LOCKED_INVOICE_FIELDS name the same fields."""
        invoice = self.make_invoice(Invoice.Status.SENT)
        values = self.new_values(invoice)
        self.assertEqual(set(values), set(LOCKED_INVOICE_FIELDS))
        for field, value in values.items():
            with self.subTest(field=field):
                self.assertRefused(
                    "invoice_issued_is_frozen",
                    lambda f=field, v=value: self.rows(invoice).update(**{f: v}),
                )

    def test_in_every_issued_status(self):
        for status in ISSUED:
            with self.subTest(status=status):
                invoice = self.make_invoice(Invoice.Status.SENT)
                if status != Invoice.Status.SENT:
                    self.rows(invoice).update(status=status)
                self.assertRefused(
                    "invoice_issued_is_frozen",
                    lambda i=invoice: self.rows(i).update(total=Decimal("1.00")),
                )

    def test_bulk_update_is_refused(self):
        invoice = self.make_invoice(Invoice.Status.SENT)
        invoice.total = Decimal("1.00")
        self.assertRefused(
            "invoice_issued_is_frozen", lambda: Invoice.objects.bulk_update([invoice], ["total"])
        )

    def test_status_payment_date_and_notes_stay_open(self):
        invoice = self.make_invoice(Invoice.Status.SENT)
        changed = self.rows(invoice).update(
            status=Invoice.Status.PAID, paid_date=invoice.invoice_date, notes="Paid in cash"
        )
        self.assertEqual(changed, 1)

    def test_a_draft_stays_open(self):
        draft = self.make_invoice()
        self.assertEqual(
            self.rows(draft).update(total=Decimal("1.00"), status=Invoice.Status.SENT), 1
        )

    def test_never_back_to_draft(self):
        invoice = self.make_invoice(Invoice.Status.SENT)
        self.assertRefused(
            "invoice_issued_is_frozen",
            lambda: self.rows(invoice).update(status=Invoice.Status.DRAFT),
        )

    def test_cancelled_is_final(self):
        """ADR-0015 relies on it: a cancelled invoice's sessions may be billed again."""
        invoice = self.make_invoice(Invoice.Status.CANCELLED)
        self.assertRefused(
            "invoice_cancelled_is_final",
            lambda: self.rows(invoice).update(status=Invoice.Status.SENT),
        )

    def test_deleting_is_refused(self):
        invoice = self.make_invoice(Invoice.Status.SENT, with_item=False)
        self.assertRefused(
            "invoice_issued_is_frozen", lambda: self.rows(invoice)._raw_delete("default")
        )


class ItemTest(FrozenBase):
    def setUp(self):
        super().setUp()
        self.invoice = self.make_invoice(Invoice.Status.SENT)
        self.item = self.invoice.items.get()

    def test_changing_a_line(self):
        self.assertRefused(
            "invoice_issued_is_frozen", lambda: self.rows(self.item).update(rate=Decimal("1.00"))
        )

    def test_adding_a_line(self):
        session = Session.objects.create(client=self.client_obj, session_date=date(2026, 1, 5))
        row = InvoiceItem(
            invoice=self.invoice,
            session=session,
            service_type=self.service_type,
            rate=Decimal("90.00"),
            total=Decimal("90.00"),
        )
        self.assertRefused(
            "invoice_issued_is_frozen", lambda: InvoiceItem.objects.bulk_create([row])
        )

    def test_moving_a_line_off_or_onto_it(self):
        draft = self.make_invoice()
        self.assertRefused(
            "invoice_issued_is_frozen", lambda: self.rows(self.item).update(invoice=draft)
        )
        self.assertRefused(
            "invoice_issued_is_frozen", lambda: draft.items.update(invoice=self.invoice)
        )

    def test_removing_a_line(self):
        self.assertRefused(
            "invoice_issued_is_frozen", lambda: self.rows(self.item)._raw_delete("default")
        )


class SessionTest(FrozenBase):
    def setUp(self):
        super().setUp()
        self.invoice = self.make_invoice(Invoice.Status.SENT)
        self.session = self.invoice.items.get().session

    def new_values(self):
        return {
            "session_date": self.session.session_date - timedelta(days=1),
            "duration": 90,
            "client_id": create_test_client(self.practice, "YY", "Anna Schmidt").pk,
        }

    def test_every_locked_field_is_frozen(self):
        values = self.new_values()
        self.assertEqual(set(values), set(LOCKED_SESSION_FIELDS))
        for field, value in values.items():
            with self.subTest(field=field):
                self.assertRefused(
                    "session_on_issued_invoice_is_frozen",
                    lambda f=field, v=value: self.rows(self.session).update(**{f: v}),
                )

    def test_what_the_invoice_does_not_show_stays_open(self):
        """Documenting a session, or a no-show, after the invoice has gone out."""
        changed = self.rows(self.session).update(
            session_time=time(15),
            cancelled=True,
            cancellation_fee_due=True,
            billable=False,
            group_size=2,
            calendar_event_id="event-1",
            session_date=self.session.session_date,
        )
        self.assertEqual(changed, 1)

    def test_a_session_on_a_draft_stays_open(self):
        session = self.make_invoice().items.get().session
        self.assertEqual(self.rows(session).update(duration=90), 1)

    def test_a_cancelled_invoice_releases_it_once_its_pdf_is_stored(self):
        """ADR-0014."""
        invoice = self.make_invoice(Invoice.Status.CANCELLED)
        session = invoice.items.get().session
        self.assertRefused(
            "session_on_issued_invoice_is_frozen", lambda: self.rows(session).update(duration=90)
        )
        self.store_pdf(invoice)
        self.assertEqual(self.rows(session).update(duration=90), 1)

    def test_gebueh_lines(self):
        ziffer = GebuhZiffer.objects.first()
        with allow_issued_invoice_writes():
            line = Leistungserfassung.objects.create(
                session=self.session, ziffer=ziffer, betrag=40, vereinbarter_betrag=90
            )
        other = Leistungserfassung(
            session=self.session, ziffer=ziffer, betrag=40, vereinbarter_betrag=90
        )
        for write in (
            lambda: self.rows(line).update(betrag=1),
            lambda: Leistungserfassung.objects.bulk_create([other]),
            lambda: self.rows(line)._raw_delete("default"),
        ):
            self.assertRefused("session_on_issued_invoice_is_frozen", write)


class StoredPdfTest(FrozenBase):
    def test_it_is_never_replaced_or_removed(self):
        pdf = self.store_pdf(self.make_invoice(Invoice.Status.SENT))
        self.assertRefused(
            "issued_pdf_is_frozen", lambda: self.rows(pdf).update(file="invoices/other.pdf")
        )
        self.assertRefused("issued_pdf_is_frozen", lambda: self.rows(pdf)._raw_delete("default"))


class ExceptionsTest(FrozenBase):
    def expired_invoice(self, years=INVOICE_RETENTION_YEARS + 1):
        day = date(timezone.localdate().year - years, 12, 31)
        with allow_issued_invoice_writes():
            invoice = self.make_invoice(Invoice.Status.SENT)
            self.rows(invoice).update(invoice_date=day)
            self.store_pdf(invoice)
        return Invoice.objects.get(pk=invoice.pk)

    def test_after_the_retention_it_can_be_changed_and_deleted(self):
        invoice = self.expired_invoice()
        self.assertEqual(self.rows(invoice).update(total=Decimal("1.00")), 1)
        invoice.delete()
        self.assertFalse(Invoice.objects.exists())

    def test_in_the_last_year_it_is_still_frozen(self):
        """Also the guard that the trigger counts INVOICE_RETENTION_YEARS."""
        invoice = self.expired_invoice(INVOICE_RETENTION_YEARS)
        self.assertRefused(
            "invoice_issued_is_frozen", lambda: self.rows(invoice).update(total=Decimal("1.00"))
        )

    def test_the_switch_allows_it_and_is_off_again_afterwards(self):
        invoice = self.make_invoice(Invoice.Status.SENT)

        def write(total):
            self.rows(invoice).update(total=Decimal(total))

        with allow_issued_invoice_writes():
            with allow_issued_invoice_writes():
                write("1.00")
            write("2.00")
        self.assertRefused("invoice_issued_is_frozen", lambda: write("3.00"))

    def test_the_switch_is_off_after_an_error(self):
        invoice = self.make_invoice(Invoice.Status.SENT)

        def fail():
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1/0")

        # The error leaves the transaction unusable, so the switch can't be set back by a query.
        with self.assertRaises(DatabaseError), transaction.atomic(), allow_issued_invoice_writes():
            fail()
        with self.assertRaises(DatabaseError), allow_issued_invoice_writes(), transaction.atomic():
            fail()
        self.assertRefused(
            "invoice_issued_is_frozen", lambda: self.rows(invoice).update(total=Decimal("1.00"))
        )


class IssuedWhileBeingEditedTest(InvoiceLockFixtureMixin, RaceTestCase):
    """A change that began on a draft must not land on the invoice another request just sent."""

    def setUp(self):
        self.practice = create_test_practice(name="Frozen Race", slug="frozen-race")
        super().setUp()
        self.invoice = self.make_invoice()

    def issue(self):
        Invoice.objects.filter(pk=self.invoice.pk).update(status=Invoice.Status.SENT)

    def test_a_line(self):
        rate = lambda: self.invoice.items.update(rate=Decimal("1.00"))  # noqa: E731
        self.assertIsInstance(self.race(self.invoice, self.issue, rate), IntegrityError)

    def test_a_session(self):
        session = self.invoice.items.get().session
        longer = lambda: Session.objects.filter(pk=session.pk).update(duration=90)  # noqa: E731
        self.assertIsInstance(self.race(self.invoice, self.issue, longer), IntegrityError)
