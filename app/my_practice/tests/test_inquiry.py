"""
Tests for ClientInquiry model and views (P-031).
"""

from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from my_practice.models import (
    Client,
    ClientInquiry,
    InquirySource,
    InquiryStatus,
    MarketingPeriod,
    Practice,
)
from my_practice.utils.inquiry_analytics import monthly_chart, open_inquiry_ageing

from .test_helpers import (
    create_test_client,
    create_test_practice,
    create_test_user,
    link_user_to_practice,
    select_practice,
)


def _make_user_and_practice(username="testuser"):
    user = User.objects.create_user(username=username, password="testpass")
    practice = Practice.objects.create(
        name="Test Praxis",
        slug=f"test-praxis-{username}",
        email=f"{username}@example.com",
    )
    link_user_to_practice(user, practice)
    return user, practice


def _make_inquiry(practice, **kwargs):
    defaults = {
        "full_name": "Max Mustermann",
        "email": "max@example.com",
        "source": InquirySource.WEBSITE,
        "status": InquiryStatus.NEW,
        "inquiry_date": date(2026, 3, 1),
    }
    defaults.update(kwargs)
    return ClientInquiry.objects.create(practice=practice, **defaults)


class InquiryModelTestCase(TestCase):
    """Unit tests for ClientInquiry model."""

    def setUp(self):
        _, self.practice = _make_user_and_practice()

    def test_str(self):
        inquiry = _make_inquiry(self.practice, full_name="Anna Schmidt")
        self.assertIn("Anna Schmidt", str(inquiry))
        self.assertIn("Neu", str(inquiry))

    def test_is_closed_converted(self):
        inquiry = _make_inquiry(self.practice, status=InquiryStatus.CONVERTED)
        self.assertTrue(inquiry.is_closed())

    def test_is_closed_declined(self):
        inquiry = _make_inquiry(self.practice, status=InquiryStatus.DECLINED)
        self.assertTrue(inquiry.is_closed())

    def test_is_closed_unreachable(self):
        inquiry = _make_inquiry(self.practice, status=InquiryStatus.UNREACHABLE)
        self.assertTrue(inquiry.is_closed())

    def test_not_closed_when_open(self):
        for status in (
            InquiryStatus.NEW,
            InquiryStatus.CONTACTED,
            InquiryStatus.INTRO_MEETING,
            InquiryStatus.WAITLIST,
            InquiryStatus.IN_INTAKE,
        ):
            inquiry = _make_inquiry(self.practice, status=status)
            self.assertFalse(inquiry.is_closed(), msg=f"Expected open for status={status}")

    def test_open_queryset(self):
        _make_inquiry(self.practice, status=InquiryStatus.NEW)
        _make_inquiry(self.practice, status=InquiryStatus.CONVERTED)
        _make_inquiry(self.practice, status=InquiryStatus.DECLINED)
        open_qs = ClientInquiry.objects.for_practice(self.practice).open()
        self.assertEqual(open_qs.count(), 1)

    def test_practice_scoping(self):
        _, other_practice = _make_user_and_practice(username="other")
        _make_inquiry(self.practice)
        _make_inquiry(other_practice)
        qs = ClientInquiry.objects.for_practice(self.practice)
        self.assertEqual(qs.count(), 1)

    def test_timestamps(self):
        inquiry = _make_inquiry(self.practice)
        self.assertIsNotNone(inquiry.created_at)
        self.assertIsNotNone(inquiry.updated_at)


class InquiryListViewTestCase(TestCase):
    """Tests for InquiryListView."""

    def setUp(self):
        self.user, self.practice = _make_user_and_practice()
        self.client_obj = self.client  # test client (HTTP)
        self.client_obj.login(username="testuser", password="testpass")
        # Set the practice via session
        select_practice(self.client_obj, self.practice)

    def test_list_requires_login(self):
        self.client_obj.logout()
        resp = self.client_obj.get(reverse("inquiry_list"))
        self.assertNotEqual(resp.status_code, 200)

    def test_list_shows_own_inquiries(self):
        _make_inquiry(self.practice, full_name="Max Mustermann")
        resp = self.client_obj.get(reverse("inquiry_list"))
        self.assertEqual(resp.status_code, 200)
        # privacy_name filter splits names into initials + blurred spans; check context
        names = [i.full_name for i in resp.context["inquiries"]]
        self.assertIn("Max Mustermann", names)

    def test_list_isolates_other_practice(self):
        _, other_practice = _make_user_and_practice(username="other")
        _make_inquiry(other_practice, full_name="Anna Schmidt")
        resp = self.client_obj.get(reverse("inquiry_list"))
        self.assertEqual(resp.status_code, 200)
        names = [i.full_name for i in resp.context["inquiries"]]
        self.assertNotIn("Anna Schmidt", names)

    def test_status_filter(self):
        _make_inquiry(self.practice, status=InquiryStatus.NEW, full_name="Neu Person")
        _make_inquiry(self.practice, status=InquiryStatus.WAITLIST, full_name="Warte Person")
        resp = self.client_obj.get(reverse("inquiry_list") + "?status=waitlist")
        self.assertEqual(resp.status_code, 200)
        names = [i.full_name for i in resp.context["inquiries"]]
        self.assertIn("Warte Person", names)
        self.assertNotIn("Neu Person", names)

    def test_source_filter(self):
        _make_inquiry(self.practice, source=InquirySource.GOOGLE_ADS, full_name="Ads Person")
        _make_inquiry(self.practice, source=InquirySource.REFERRAL, full_name="Empfehlung Person")
        resp = self.client_obj.get(reverse("inquiry_list") + "?source=referral")
        self.assertEqual(resp.status_code, 200)
        names = [i.full_name for i in resp.context["inquiries"]]
        self.assertIn("Empfehlung Person", names)
        self.assertNotIn("Ads Person", names)


class InquiryListStaleTestCase(TestCase):
    """The list folds an inquiry away by its latest milestone, not by when it was saved."""

    def setUp(self):
        self.practice = create_test_practice(slug="inquiry-stale")
        self.client.force_login(create_test_user(self.practice, username="staleuser"))

    def groups(self):
        return self.client.get(reverse("inquiry_list")).context["inquiry_groups"]

    def test_an_old_inquiry_just_edited_stays_folded(self):
        old = _make_inquiry(self.practice, inquiry_date=timezone.localdate() - timedelta(days=60))

        group = self.groups()[0]

        self.assertEqual((group["fresh"], group["stale"]), ([], [old]))

    def test_a_recent_milestone_keeps_it_in_view(self):
        inquiry = _make_inquiry(
            self.practice,
            inquiry_date=timezone.localdate() - timedelta(days=60),
            contacted_date=timezone.localdate() - timedelta(days=30),
        )

        group = self.groups()[0]

        self.assertEqual((group["fresh"], group["stale"]), ([inquiry], []))


class InquiryCRUDViewTestCase(TestCase):
    """Tests for create, update, delete views."""

    def setUp(self):
        self.user, self.practice = _make_user_and_practice()
        self.http = self.client
        self.http.login(username="testuser", password="testpass")
        select_practice(self.http, self.practice)

    def test_create_inquiry(self):
        self.http.post(
            reverse("inquiry_create"),
            {
                "full_name": "Test Person",
                "email": "test@example.com",
                "phone": "",
                "source": "website",
                "language": "de",
                "status": "new",
                "inquiry_date": "2026-03-01",
                "notes": "",
            },
        )
        self.assertEqual(ClientInquiry.objects.filter(practice=self.practice).count(), 1)
        inquiry = ClientInquiry.objects.get(practice=self.practice)
        self.assertEqual(inquiry.full_name, "Test Person")
        self.assertEqual(inquiry.source, InquirySource.WEBSITE)

    def test_update_inquiry(self):
        inquiry = _make_inquiry(self.practice)
        self.http.post(
            reverse("inquiry_edit", kwargs={"pk": inquiry.pk}),
            {
                "full_name": inquiry.full_name,
                "email": inquiry.email,
                "phone": "",
                "source": "referral",
                "language": "de",
                "status": "contacted",
                "inquiry_date": "2026-03-01",
                "notes": "Updated",
            },
        )
        inquiry.refresh_from_db()
        self.assertEqual(inquiry.status, InquiryStatus.CONTACTED)
        self.assertEqual(inquiry.source, InquirySource.REFERRAL)

    def test_delete_inquiry(self):
        inquiry = _make_inquiry(self.practice)
        self.http.post(reverse("inquiry_delete", kwargs={"pk": inquiry.pk}))
        self.assertFalse(ClientInquiry.objects.filter(pk=inquiry.pk).exists())

    def test_delete_scoped_to_practice(self):
        """Cannot delete another practice's inquiry."""
        _, other_practice = _make_user_and_practice(username="other2")
        other_inquiry = _make_inquiry(other_practice)
        resp = self.http.post(reverse("inquiry_delete", kwargs={"pk": other_inquiry.pk}))
        self.assertEqual(resp.status_code, 404)
        self.assertTrue(ClientInquiry.objects.filter(pk=other_inquiry.pk).exists())


class InquiryConvertViewTestCase(TestCase):
    """Tests for InquiryConvertView — converting an inquiry to a Client."""

    def setUp(self):
        self.user, self.practice = _make_user_and_practice()
        self.http = self.client
        self.http.login(username="testuser", password="testpass")
        select_practice(self.http, self.practice)

    def test_convert_creates_client(self):
        inquiry = _make_inquiry(
            self.practice,
            full_name="Maria Musterfrau",
            email="maria@example.com",
            phone="+49 30 12345",
        )
        self.http.post(
            reverse("inquiry_convert", kwargs={"pk": inquiry.pk}),
            {
                "client_code": "MM-1",
                "first_seen_date": "2026-03-15",
                "default_hourly_rate": "90.00",
            },
        )
        # Client was created
        self.assertTrue(Client.objects.filter(client_code="MM-1").exists())
        client = Client.objects.get(client_code="MM-1")
        self.assertEqual(client.full_name, "Maria Musterfrau")
        self.assertEqual(client.email, "maria@example.com")
        self.assertEqual(client.practice, self.practice)

    def test_the_90_minute_fee_is_not_the_60_minute_one(self):
        for code, posted, expected in (("AB-1", "", "135.00"), ("AB-2", "120.00", "120.00")):
            with self.subTest(posted=posted):
                inquiry = _make_inquiry(self.practice)
                self.http.post(
                    reverse("inquiry_convert", kwargs={"pk": inquiry.pk}),
                    {
                        "client_code": code,
                        "default_hourly_rate": "90.00",
                        "hourly_rate_90": posted,
                    },
                )
                client = Client.objects.get(client_code=code)
                self.assertEqual(client.hourly_rate_60, Decimal("90.00"))
                self.assertEqual(client.hourly_rate_90, Decimal(expected))

    def test_convert_links_inquiry_to_client(self):
        inquiry = _make_inquiry(self.practice, full_name="Test Convert")
        self.http.post(
            reverse("inquiry_convert", kwargs={"pk": inquiry.pk}),
            {
                "client_code": "TC-1",
                "first_seen_date": "",
                "default_hourly_rate": "90.00",
            },
        )
        inquiry.refresh_from_db()
        self.assertIsNotNone(inquiry.converted_client)
        self.assertEqual(inquiry.status, InquiryStatus.CONVERTED)

    def test_convert_redirects_to_client_detail(self):
        inquiry = _make_inquiry(self.practice)
        resp = self.http.post(
            reverse("inquiry_convert", kwargs={"pk": inquiry.pk}),
            {
                "client_code": "MX-9",
                "first_seen_date": "",
                "default_hourly_rate": "90.00",
            },
        )
        client = Client.objects.get(client_code="MX-9")
        self.assertRedirects(resp, reverse("client_detail", kwargs={"pk": client.pk}))

    def test_convert_duplicate_client_code_shows_error(self):
        inquiry = _make_inquiry(self.practice)
        create_test_client(self.practice, "DUP-1", "Existing Client")
        resp = self.http.post(
            reverse("inquiry_convert", kwargs={"pk": inquiry.pk}),
            {
                "client_code": "DUP-1",
                "first_seen_date": "",
                "default_hourly_rate": "90.00",
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(
            Client.objects.filter(client_code="DUP-1", full_name="Max Mustermann").exists()
        )

    def test_convert_replay_does_not_create_second_client(self):
        """A second submit (double click, back button) must not duplicate the client."""
        inquiry = _make_inquiry(self.practice)
        url = reverse("inquiry_convert", kwargs={"pk": inquiry.pk})
        data = {"first_seen_date": "", "default_hourly_rate": "90.00"}
        self.http.post(url, {**data, "client_code": "RP-1"})
        first = Client.objects.get(client_code="RP-1")

        resp = self.http.post(url, {**data, "client_code": "RP-2"})

        self.assertRedirects(resp, reverse("client_detail", kwargs={"pk": first.pk}))
        self.assertFalse(Client.objects.filter(client_code="RP-2").exists())
        inquiry.refresh_from_db()
        self.assertEqual(inquiry.converted_client, first)

    def test_convert_get_on_converted_inquiry_redirects(self):
        inquiry = _make_inquiry(self.practice)
        self.http.post(
            reverse("inquiry_convert", kwargs={"pk": inquiry.pk}),
            {"client_code": "RP-3", "first_seen_date": "", "default_hourly_rate": "90.00"},
        )
        client = Client.objects.get(client_code="RP-3")

        resp = self.http.get(reverse("inquiry_convert", kwargs={"pk": inquiry.pk}))

        self.assertRedirects(resp, reverse("client_detail", kwargs={"pk": client.pk}))

    def test_convert_refuses_anonymised_inquiry(self):
        """An anonymised inquiry has no name left; converting it would create a blank client."""
        inquiry = _make_inquiry(self.practice, status=InquiryStatus.DECLINED)
        inquiry.anonymise()
        url = reverse("inquiry_convert", kwargs={"pk": inquiry.pk})

        self.assertRedirects(self.http.get(url), reverse("inquiry_list"))
        resp = self.http.post(
            url, {"client_code": "AN-1", "first_seen_date": "", "default_hourly_rate": "90.00"}
        )

        self.assertRedirects(resp, reverse("inquiry_list"))
        self.assertFalse(Client.objects.filter(client_code="AN-1").exists())

    def test_convert_scoped_to_practice(self):
        """Cannot convert another practice's inquiry."""
        _, other_practice = _make_user_and_practice(username="other3")
        other_inquiry = _make_inquiry(other_practice)
        resp = self.http.post(
            reverse("inquiry_convert", kwargs={"pk": other_inquiry.pk}),
            {
                "client_code": "XX-1",
                "first_seen_date": "",
                "default_hourly_rate": "90.00",
            },
        )
        self.assertEqual(resp.status_code, 404)


class InquiryChartTestCase(TestCase):
    """The monthly chart data and the open-inquiry ageing list on the inquiry page."""

    def setUp(self):
        _, self.practice = _make_user_and_practice()
        self.today = date(2026, 10, 21)

    def _qs(self):
        return ClientInquiry.objects.filter(practice=self.practice)

    def test_monthly_chart_lists_every_month_including_empty_ones(self):
        _make_inquiry(self.practice, inquiry_date=date(2026, 4, 2))
        _make_inquiry(self.practice, inquiry_date=date(2026, 4, 20))
        _make_inquiry(self.practice, inquiry_date=date(2025, 10, 31))  # before the window
        chart = monthly_chart(self._qs(), practice=self.practice, today=self.today)
        self.assertEqual(len(chart["labels"]), 12)
        self.assertEqual(chart["labels"][0], "11/25")
        self.assertEqual(chart["labels"][-1], "10/26")
        self.assertEqual(chart["counts"][chart["labels"].index("04/26")], 2)
        self.assertEqual(sum(chart["counts"]), 2)

    def test_monthly_chart_places_marketing_periods_in_bar_slots(self):
        MarketingPeriod.objects.create(
            practice=self.practice,
            start_date=date(2026, 3, 1),
            end_date=date(2026, 6, 30),
            description="Ads",
        )
        MarketingPeriod.objects.create(
            practice=self.practice, start_date=date(2025, 9, 8), description="Directory"
        )
        MarketingPeriod.objects.create(
            practice=self.practice,
            start_date=date(2024, 1, 1),
            end_date=date(2024, 12, 31),
            description="Long gone",
        )
        lanes = monthly_chart(self._qs(), practice=self.practice, today=self.today)["lanes"]
        self.assertEqual([lane["label"] for lane in lanes], ["Directory", "Ads"])
        # Started before the window and still running: spans the whole axis.
        self.assertEqual((lanes[0]["from"], lanes[0]["to"]), (-0.5, 11.5))
        # March is slot 4; a whole-month period fills March through June exactly.
        self.assertEqual((lanes[1]["from"], lanes[1]["to"]), (3.5, 7.5))

    def test_monthly_chart_scoped_to_practice(self):
        _, other = _make_user_and_practice(username="other")
        _make_inquiry(other, inquiry_date=date(2026, 5, 1))
        MarketingPeriod.objects.create(practice=other, start_date=date(2026, 1, 1), description="X")
        chart = monthly_chart(self._qs(), practice=self.practice, today=self.today)
        self.assertEqual(sum(chart["counts"]), 0)
        self.assertEqual(chart["lanes"], [])

    def test_ageing_uses_latest_step_and_sorts_longest_first(self):
        waiting = _make_inquiry(
            self.practice,
            status=InquiryStatus.CONTACTED,
            inquiry_date=date(2026, 8, 1),
            contacted_date=date(2026, 8, 3),
        )
        booked = _make_inquiry(
            self.practice,
            status=InquiryStatus.INTRO_MEETING,
            inquiry_date=date(2026, 10, 1),
            intro_date=date(2026, 10, 28),  # still ahead
        )
        _make_inquiry(self.practice, status=InquiryStatus.CONVERTED)
        rows = open_inquiry_ageing(self._qs(), self.today)
        self.assertEqual([row["inquiry"] for row in rows], [waiting, booked])
        self.assertEqual(rows[0]["days"], 79)
        self.assertEqual(rows[0]["step_date"], date(2026, 8, 3))
        self.assertTrue(rows[0]["stale"])
        self.assertEqual(rows[0]["pct"], 100)
        self.assertEqual(rows[1]["days"], 0)
        self.assertFalse(rows[1]["stale"])

    def test_list_page_renders_charts(self):
        user = User.objects.get(username="testuser")
        self.client.force_login(user)
        _make_inquiry(self.practice, inquiry_date=date(2026, 9, 1))
        resp = self.client.get(reverse("inquiry_list"))
        self.assertContains(resp, 'id="inquiryMonthlyChart"')
        self.assertContains(resp, "ageing-row")
