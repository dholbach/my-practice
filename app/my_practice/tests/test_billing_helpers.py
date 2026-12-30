"""Tests for billing_helpers: session-to-InvoiceItem creation utilities."""

import importlib
from datetime import date
from decimal import Decimal

from django.apps import apps
from django.test import TestCase

from ..models import (
    Invoice,
    InvoiceItem,
    ServiceType,
    Session,
    allow_issued_invoice_writes,
)
from ..utils.billing_helpers import (
    bill_sessions_on_invoice,
    build_service_type_map,
    build_service_type_maps,
    create_invoice_item_for_session,
    follow_session_on_drafts,
    is_session_already_billed,
    price_basis,
    resolve_session_rate,
    service_type_for_minutes,
    session_fee,
)
from .test_helpers import create_test_client, create_test_invoice, create_test_practice


def _make_service_types(practice):
    st60 = ServiceType.objects.create(
        code="therapy_60",
        name="60-Min Therapy",
        default_duration=60,
        practice=practice,
    )
    st90 = ServiceType.objects.create(
        code="therapy_90",
        name="90-Min Therapy",
        default_duration=90,
        practice=practice,
    )
    st_free = ServiceType.objects.create(
        code="initial_consultation",
        name="Free Consultation",
        default_duration=20,
        practice=practice,
    )
    st15 = ServiceType.objects.create(
        code="checkin_15",
        name="15-Min Check-In",
        default_duration=15,
        practice=practice,
    )
    return st60, st90, st_free, st15


def _make_client(practice):
    return create_test_client(
        practice,
        "BH",
        hourly_rate_60=Decimal("100.00"),
        hourly_rate_90=Decimal("150.00"),
    )


def _make_invoice(client, status=Invoice.Status.DRAFT):
    return create_test_invoice(client, "BH-1", status)


def _make_session(client, duration=60):
    return Session.objects.create(
        client=client,
        session_date=date.today(),
        duration=duration,
    )


class BuildServiceTypeMapTests(TestCase):
    def setUp(self):
        self.practice = create_test_practice(
            name="Billing Test Practice", slug="billing-helpers-test"
        )
        self.st60, self.st90, self.st_free, self.st15 = _make_service_types(self.practice)

    def test_maps_duration_to_service_type(self):
        m = build_service_type_map(self.practice)
        self.assertEqual(m[60], self.st60)
        self.assertEqual(m[90], self.st90)
        self.assertEqual(m[20], self.st_free)

    def test_deterministic_on_duplicate_duration(self):
        # Dict is built in ascending code order; the last entry (higher code) wins.
        ServiceType.objects.create(
            code="aaa_therapy_60",
            name="Earlier code",
            default_duration=60,
            practice=self.practice,
        )
        m = build_service_type_map(self.practice)
        # "therapy_60" > "aaa_therapy_60" alphabetically → it wins.
        self.assertEqual(m[60].code, "therapy_60")

    def test_own_type_beats_a_global_one_of_the_same_length(self):
        ServiceType.objects.create(
            code="zzz_global_60", name="Global 60", default_duration=60, practice=None
        )
        m = build_service_type_map(self.practice)
        self.assertEqual(m[60], self.st60)

    def test_includes_global_service_types(self):
        global_st = ServiceType.objects.create(
            code="zzz_global",
            name="Global Type",
            default_duration=45,
            practice=None,
        )
        m = build_service_type_map(self.practice)
        self.assertEqual(m[45], global_st)


class ResolveSessionRateTests(TestCase):
    def setUp(self):
        self.practice = create_test_practice(
            name="Billing Test Practice", slug="billing-helpers-test"
        )
        self.st60, self.st90, self.st_free, self.st15 = _make_service_types(self.practice)
        self.client = _make_client(self.practice)

    def test_initial_consultation_returns_zero(self):
        self.assertEqual(resolve_session_rate(self.client, self.st_free), Decimal("0"))

    def test_60min_uses_hourly_rate_60(self):
        self.assertEqual(resolve_session_rate(self.client, self.st60), Decimal("100.00"))

    def test_90min_uses_hourly_rate_90(self):
        self.assertEqual(resolve_session_rate(self.client, self.st90), Decimal("150.00"))

    def test_90min_falls_back_to_60_when_90_is_zero(self):
        # hourly_rate_90 = 0 is falsy → falls back to hourly_rate_60.
        self.client.hourly_rate_90 = Decimal("0")
        self.client.save()
        self.assertEqual(resolve_session_rate(self.client, self.st90), Decimal("100.00"))

    def test_15min_is_prorated_to_a_quarter_of_60min_rate(self):
        self.assertEqual(resolve_session_rate(self.client, self.st15), Decimal("25.00"))

    def test_30min_is_prorated_to_half_of_60min_rate(self):
        st30 = ServiceType.objects.create(
            code="therapy_30",
            name="30-Min Therapy",
            default_duration=30,
            practice=self.practice,
        )
        self.assertEqual(resolve_session_rate(self.client, st30), Decimal("50.00"))


class ProratedSessionRateTests(TestCase):
    """A length no service type has is prorated (ADR-0009); a matching one keeps its price."""

    def setUp(self):
        self.practice = create_test_practice(name="Prorate Practice", slug="prorate-test")
        self.st60, self.st90, self.st_free, self.st15 = _make_service_types(self.practice)
        self.st120 = ServiceType.objects.create(
            code="group_120",
            name="120-Min Group",
            default_duration=120,
            practice=self.practice,
            is_group=True,
        )
        self.client = _make_client(self.practice)

    def rate(self, service_type, minutes, group_size=1):
        return resolve_session_rate(
            self.client, service_type, minutes=minutes, group_size=group_size
        )

    def test_half_a_session_suggests_half_the_60min_fee(self):
        self.assertEqual(self.rate(self.st60, 30), Decimal("50.00"))

    def test_under_90_minutes_prorates_from_the_60min_rate(self):
        self.assertEqual(self.rate(self.st60, 45), Decimal("75.00"))
        self.assertEqual(self.rate(self.st60, 75), Decimal("125.00"))

    def test_from_90_minutes_prorates_from_the_90min_rate(self):
        self.assertEqual(self.rate(self.st90, 100), Decimal("166.67"))

    def test_matching_lengths_keep_the_type_price(self):
        self.assertEqual(self.rate(self.st60, 60), Decimal("100.00"))
        self.assertEqual(self.rate(self.st90, 90), Decimal("150.00"))
        self.assertEqual(self.rate(self.st120, 120), Decimal("150.00"))

    def test_group_sessions_keep_the_type_price(self):
        self.assertEqual(self.rate(self.st120, 110, group_size=8), Decimal("150.00"))

    def test_initial_consultation_stays_free(self):
        self.assertEqual(self.rate(self.st_free, 20), Decimal("0"))

    def test_scales_from_any_charged_type(self):
        # A 15-min type costs a quarter of the 60-min fee, so 25 min from it is 25/60.
        self.assertEqual(self.rate(self.st15, 25), Decimal("41.67"))

    def test_existing_session_item_uses_its_own_length(self):
        session = _make_session(self.client, duration=45)
        item = create_invoice_item_for_session(
            _make_invoice(self.client), session, build_service_type_map(self.practice)
        )
        self.assertEqual(item.rate, Decimal("75.00"))


class ServiceTypeForMinutesTests(TestCase):
    def setUp(self):
        self.practice = create_test_practice(name="Nearest Practice", slug="nearest-type")
        self.st60, self.st90, _st_free, _st15 = _make_service_types(self.practice)
        self.cancellation = ServiceType.objects.create(
            code="cancellation", name="Cancellation", default_duration=0, practice=self.practice
        )
        self.map = build_service_type_map(self.practice)

    def test_exact_match_wins(self):
        self.assertEqual(service_type_for_minutes(self.map, 90), self.st90)

    def test_nearest_length_otherwise(self):
        self.assertEqual(service_type_for_minutes(self.map, 50), self.st60)
        self.assertEqual(service_type_for_minutes(self.map, 100), self.st90)

    def test_tie_goes_to_the_shorter_type(self):
        self.assertEqual(service_type_for_minutes(self.map, 75), self.st60)

    def test_never_falls_back_to_the_free_consultation(self):
        # 22 min is nearest the free 20-min intro call; the 15-min check-in, the
        # nearest charged type, prices it instead of 0.
        st15 = self.map[15]
        self.assertEqual(service_type_for_minutes(self.map, 22), st15)
        self.assertEqual(service_type_for_minutes(self.map, 20).code, "initial_consultation")

    def test_never_falls_back_to_a_zero_length_type(self):
        only_cancellation = {0: self.cancellation}
        self.assertIsNone(service_type_for_minutes(only_cancellation, 50))
        self.assertNotEqual(service_type_for_minutes(self.map, 5), self.cancellation)


class IsSessionAlreadyBilledTests(TestCase):
    def setUp(self):
        self.practice = create_test_practice(
            name="Billing Test Practice", slug="billing-helpers-test"
        )
        self.st60, _, _, _ = _make_service_types(self.practice)
        self.client = _make_client(self.practice)

    def test_unbilled_session_returns_false(self):
        session = _make_session(self.client)
        self.assertFalse(is_session_already_billed(session))

    def test_session_on_active_invoice_returns_true(self):
        session = _make_session(self.client)
        invoice = _make_invoice(self.client)
        InvoiceItem.objects.create(
            invoice=invoice,
            session=session,
            service_type=self.st60,
            rate=Decimal("100.00"),
            quantity=Decimal("1.00"),
            total=Decimal("100.00"),
        )
        self.assertTrue(is_session_already_billed(session))

    @allow_issued_invoice_writes()
    def test_session_on_cancelled_invoice_returns_false(self):
        session = _make_session(self.client)
        invoice = _make_invoice(self.client, status=Invoice.Status.CANCELLED)
        InvoiceItem.objects.create(
            invoice=invoice,
            session=session,
            service_type=self.st60,
            rate=Decimal("100.00"),
            quantity=Decimal("1.00"),
            total=Decimal("100.00"),
        )
        # Cancelled invoice does not count as billed.
        self.assertFalse(is_session_already_billed(session))


class CreateInvoiceItemForSessionTests(TestCase):
    def setUp(self):
        self.practice = create_test_practice(
            name="Billing Test Practice", slug="billing-helpers-test"
        )
        self.st60, self.st90, self.st_free, self.st15 = _make_service_types(self.practice)
        self.client = _make_client(self.practice)
        self.invoice = _make_invoice(self.client)
        self.service_type_map = {60: self.st60, 90: self.st90, 20: self.st_free}

    def test_creates_item_for_unbilled_session(self):
        session = _make_session(self.client, duration=60)
        item = create_invoice_item_for_session(self.invoice, session, self.service_type_map)
        self.assertIsNotNone(item)
        self.assertEqual(item.rate, Decimal("100.00"))
        self.assertEqual(item.service_type, self.st60)

    def test_returns_none_for_already_billed_session(self):
        session = _make_session(self.client, duration=60)
        InvoiceItem.objects.create(
            invoice=self.invoice,
            session=session,
            service_type=self.st60,
            rate=Decimal("100.00"),
            quantity=Decimal("1.00"),
            total=Decimal("100.00"),
        )
        item = create_invoice_item_for_session(self.invoice, session, self.service_type_map)
        self.assertIsNone(item)

    def test_session_on_cancelled_invoice_can_be_rebilled(self):
        session = _make_session(self.client, duration=60)
        cancelled_invoice = Invoice.objects.create(
            practice=self.client.practice,
            client=self.client,
            invoice_number="BH-99",
            invoice_date=date.today(),
            status=Invoice.Status.CANCELLED,
        )
        with allow_issued_invoice_writes():  # fixture only — not the code under test
            InvoiceItem.objects.create(
                invoice=cancelled_invoice,
                session=session,
                service_type=self.st60,
                rate=Decimal("100.00"),
                quantity=Decimal("1.00"),
                total=Decimal("100.00"),
            )
        item = create_invoice_item_for_session(self.invoice, session, self.service_type_map)
        self.assertIsNotNone(item)

    def test_a_length_without_a_type_takes_the_nearest_charged_one(self):
        session = _make_session(self.client, duration=75)
        item = create_invoice_item_for_session(self.invoice, session, self.service_type_map)
        self.assertEqual(item.service_type, self.st60)

    def test_without_any_type_nothing_is_billed(self):
        session = _make_session(self.client, duration=75)
        self.assertIsNone(create_invoice_item_for_session(self.invoice, session, {}))

    def test_initial_consultation_creates_zero_rate_item(self):
        session = _make_session(self.client, duration=20)
        item = create_invoice_item_for_session(self.invoice, session, self.service_type_map)
        self.assertIsNotNone(item)
        self.assertEqual(item.rate, Decimal("0"))

    def test_90min_session_uses_90min_rate(self):
        session = _make_session(self.client, duration=90)
        item = create_invoice_item_for_session(self.invoice, session, self.service_type_map)
        self.assertIsNotNone(item)
        self.assertEqual(item.rate, Decimal("150.00"))

    def test_item_quantity_is_one(self):
        session = _make_session(self.client, duration=60)
        item = create_invoice_item_for_session(self.invoice, session, self.service_type_map)
        self.assertEqual(item.quantity, Decimal("1.00"))

    def test_item_total_equals_rate(self):
        session = _make_session(self.client, duration=60)
        item = create_invoice_item_for_session(self.invoice, session, self.service_type_map)
        self.assertEqual(item.total, item.rate)


class ServiceTypeDurationMigrationTests(TestCase):
    """0026 gives types whose code names a length that length, if still at the default."""

    def test_only_rows_left_at_the_model_default_change(self):
        migration = importlib.import_module(
            "my_practice.migrations.0026_service_type_durations_from_codes"
        )
        practice = create_test_practice(name="Migration Practice", slug="st-durations")
        untouched = ServiceType.objects.create(
            code="checkin_15", name="Check-in", default_duration=25, practice=practice
        )
        free = ServiceType.objects.create(
            code="initial_consultation", name="Intro", default_duration=60, practice=practice
        )
        plain = ServiceType.objects.create(
            code="therapy_60", name="Session", default_duration=60, practice=practice
        )

        migration.set_lengths(apps, None)

        for st in (untouched, free, plain):
            st.refresh_from_db()
        self.assertEqual(untouched.default_duration, 25)
        self.assertEqual(free.default_duration, 20)
        self.assertEqual(plain.default_duration, 60)


class GroupServiceTypeTests(TestCase):
    """A session with one person never gets a group type; an individual 2-hour
    session is priced as two 60-minute sessions."""

    def setUp(self):
        self.practice = create_test_practice(name="Group Practice", slug="group-types")
        self.st60, self.st90, self.st_free, self.st15 = _make_service_types(self.practice)
        self.group_120 = ServiceType.objects.create(
            code="group_120",
            name="120-Min Group",
            default_duration=120,
            practice=self.practice,
            is_group=True,
        )
        self.client = create_test_client(
            self.practice,
            "GR",
            hourly_rate_60=Decimal("90.00"),
            hourly_rate_90=Decimal("130.00"),
        )

    def add_individual_120(self):
        return ServiceType.objects.create(
            code="therapy_120", name="120-Min Therapy", default_duration=120, practice=self.practice
        )

    def maps(self):
        return build_service_type_maps(self.practice)

    def test_one_person_never_gets_a_group_type(self):
        individual, _ = self.maps()
        self.assertNotIn(self.group_120, individual.values())
        self.assertEqual(service_type_for_minutes(individual, 120), self.st90)

    def test_an_individual_2_hour_session_is_two_60_minute_sessions(self):
        self.add_individual_120()
        session = _make_session(self.client, duration=120)
        self.assertEqual(session_fee(self.client, session, self.maps()), Decimal("180.00"))

    def test_a_group_session_gets_the_group_type_and_keeps_its_price(self):
        therapy_120 = self.add_individual_120()
        maps = self.maps()
        individual, group = maps
        self.assertEqual(individual[120], therapy_120)
        self.assertEqual(group[120], self.group_120)
        session = _make_session(self.client, duration=120)
        session.group_size = 7
        self.assertEqual(session_fee(self.client, session, maps), Decimal("130.00"))

    def test_billing_picks_the_type_by_group_size(self):
        therapy_120 = self.add_individual_120()
        alone = _make_session(self.client, duration=120)
        in_a_group = Session.objects.create(
            client=self.client, session_date=date(2026, 1, 5), duration=120, group_size=7
        )
        invoice = _make_invoice(self.client)

        self.assertEqual(bill_sessions_on_invoice(invoice, [alone, in_a_group], self.practice), 2)

        items = {item.session_id: item for item in InvoiceItem.objects.filter(invoice=invoice)}
        self.assertEqual(items[alone.pk].service_type, therapy_120)
        self.assertEqual(items[alone.pk].rate, Decimal("180.00"))
        self.assertEqual(items[in_a_group.pk].service_type, self.group_120)

    def test_price_basis(self):
        therapy_120 = self.add_individual_120()
        for service_type, basis in (
            (self.st_free, "free"),
            (self.st15, "rate_60"),
            (self.st60, "rate_60"),
            (self.st90, "rate_90"),
            (therapy_120, "rate_60"),
            (self.group_120, "rate_90"),
        ):
            self.assertEqual(price_basis(service_type), basis, service_type.code)


class ServiceTypeIsGroupMigrationTests(TestCase):
    """0027 marks the existing group types by their code."""

    def test_group_codes_are_marked(self):
        migration = importlib.import_module("my_practice.migrations.0027_service_type_is_group")
        practice = create_test_practice(name="Group Migration", slug="st-is-group")
        group = ServiceType.objects.create(
            code="group_120", name="Group", default_duration=120, practice=practice
        )
        individual = ServiceType.objects.create(
            code="therapy_60", name="Session", default_duration=60, practice=practice
        )

        migration.mark_group_types(apps, None)

        group.refresh_from_db()
        individual.refresh_from_db()
        self.assertTrue(group.is_group)
        self.assertFalse(individual.is_group)


class FollowSessionOnDraftsTests(TestCase):
    def test_a_cancellation_fee_stays_one_when_the_length_changes(self):
        practice = create_test_practice(name="Fee Practice", slug="fee-follow")
        _make_service_types(practice)
        cancellation = ServiceType.objects.create(
            code="cancellation", name="Cancellation", default_duration=0, practice=practice
        )
        client = _make_client(practice)
        session = _make_session(client, duration=60)
        Session.objects.update(cancelled=True, cancellation_fee_due=True)
        session.refresh_from_db()
        invoice = _make_invoice(client)
        bill_sessions_on_invoice(invoice, [session], practice)
        Session.objects.update(duration=45)
        session.refresh_from_db()

        self.assertEqual(follow_session_on_drafts(session, 60), [])

        item = invoice.items.get()
        self.assertEqual(item.service_type, cancellation)
        self.assertEqual(item.rate, Decimal("75.00"))
        session.refresh_from_db()
        self.assertTrue(session.cancelled)
