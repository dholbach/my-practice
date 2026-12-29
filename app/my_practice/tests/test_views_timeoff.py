"""
Tests for time-off views (CRUD + heads-up email notice).
"""

import logging
from datetime import date, timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core import mail
from django.test import Client as TestClient
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from ..models import Client, Session, TimeOff
from ..utils.email_utils import render_with_marked_salutation
from .test_helpers import (
    create_test_practice,
    create_test_user,
    link_user_to_practice,
    select_practice,
)


class TimeOffCrudViewTest(TestCase):
    """Tests for time-off list/create/update/delete views."""

    def setUp(self):
        self.user = User.objects.create_user(username="timeoffuser", password="12345")
        self.client_instance = TestClient()

        self.practice = create_test_practice(name="Test Practice", slug="views_timeoff-1")
        link_user_to_practice(self.user, self.practice)
        self.client_instance.login(username="timeoffuser", password="12345")

        select_practice(self.client_instance, self.practice)

        today = date.today()
        self.upcoming = TimeOff.objects.create(
            title="Sommerurlaub",
            type="vacation",
            start_date=today + timedelta(days=10),
            end_date=today + timedelta(days=20),
        )
        self.past = TimeOff.objects.create(
            title="Weihnachten",
            type="holiday",
            start_date=today - timedelta(days=20),
            end_date=today - timedelta(days=10),
        )

    def test_list_loads(self):
        response = self.client_instance.get(reverse("timeoff_list"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "my_practice/time_off_list.html")

    def test_list_splits_upcoming_and_past(self):
        response = self.client_instance.get(reverse("timeoff_list"))
        self.assertIn(self.upcoming, response.context["upcoming"])
        self.assertIn(self.past, response.context["past"])
        self.assertNotIn(self.past, response.context["upcoming"])
        self.assertNotIn(self.upcoming, response.context["past"])

    def test_create_get(self):
        response = self.client_instance.get(reverse("timeoff_create"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "my_practice/time_off_form.html")

    def test_create_post_valid(self):
        today = date.today()
        response = self.client_instance.post(
            reverse("timeoff_create"),
            {
                "title": "Fortbildung",
                "type": "training",
                "start_date": (today + timedelta(days=5)).isoformat(),
                "end_date": (today + timedelta(days=6)).isoformat(),
                "notes": "",
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(TimeOff.objects.filter(title="Fortbildung").exists())

    def test_create_post_invalid_end_before_start(self):
        today = date.today()
        response = self.client_instance.post(
            reverse("timeoff_create"),
            {
                "title": "Invalid",
                "type": "other",
                "start_date": (today + timedelta(days=5)).isoformat(),
                "end_date": (today + timedelta(days=1)).isoformat(),
                "notes": "",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].errors)
        self.assertFalse(TimeOff.objects.filter(title="Invalid").exists())

    def test_update_post(self):
        response = self.client_instance.post(
            reverse("timeoff_update", kwargs={"pk": self.upcoming.pk}),
            {
                "title": "Sommerurlaub (verlängert)",
                "type": "vacation",
                "start_date": self.upcoming.start_date.isoformat(),
                "end_date": self.upcoming.end_date.isoformat(),
                "notes": "",
            },
        )
        self.assertEqual(response.status_code, 302)
        self.upcoming.refresh_from_db()
        self.assertEqual(self.upcoming.title, "Sommerurlaub (verlängert)")

    def test_delete_get_shows_confirmation(self):
        response = self.client_instance.get(reverse("timeoff_delete", kwargs={"pk": self.past.pk}))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "my_practice/time_off_confirm_delete.html")

    def test_delete_post_removes_entry(self):
        response = self.client_instance.post(reverse("timeoff_delete", kwargs={"pk": self.past.pk}))
        self.assertEqual(response.status_code, 302)
        self.assertFalse(TimeOff.objects.filter(pk=self.past.pk).exists())

    def test_update_404_for_nonexistent(self):
        response = self.client_instance.get(reverse("timeoff_update", kwargs={"pk": 99999}))
        self.assertEqual(response.status_code, 404)


class SendTimeOffNoticeViewTest(TestCase):
    """Tests for the heads-up email notice view."""

    def setUp(self):
        logging.getLogger("my_practice.email").setLevel(logging.ERROR)

        self.client_instance = TestClient()

        self.practice = create_test_practice(
            name="Test Practice", slug="views_timeoff-notice-1", email="practice@test.com"
        )
        self.user = create_test_user(self.practice, username="noticeuser", password="12345")
        self.client_instance.login(username="noticeuser", password="12345")

        select_practice(self.client_instance, self.practice)

        today = date.today()
        self.time_off = TimeOff.objects.create(
            title="Sommerurlaub",
            type="vacation",
            start_date=today + timedelta(days=10),
            end_date=today + timedelta(days=20),
        )
        self.time_off_2 = TimeOff.objects.create(
            title="Weihnachten",
            type="holiday",
            start_date=today + timedelta(days=100),
            end_date=today + timedelta(days=105),
        )

        self.client_de = Client.objects.create(
            client_code="DE",
            full_name="Anna Schmidt",
            email="anna@example.com",
            language="de",
            active=True,
            practice=self.practice,
        )
        self.client_en = Client.objects.create(
            client_code="EN",
            full_name="Max Mustermann",
            email="max@example.com",
            language="en",
            active=True,
            practice=self.practice,
        )
        self.client_inactive = Client.objects.create(
            client_code="IN",
            full_name="Inactive Client",
            email="inactive@example.com",
            active=False,
            practice=self.practice,
        )
        self.client_no_email = Client.objects.create(
            client_code="NE",
            full_name="No Email Client",
            email="",
            active=True,
            practice=self.practice,
        )

        self.today = today
        self.last_session_date = today - timedelta(days=14)
        self.next_session_date = today + timedelta(days=7)
        Session.objects.create(
            client=self.client_de, session_date=self.last_session_date, cancelled=False
        )
        Session.objects.create(
            client=self.client_de, session_date=self.next_session_date, cancelled=False
        )

    def test_get_form_shows_recipient_table_with_code_language_and_sessions(self):
        response = self.client_instance.get(reverse("timeoff_notify"), {"ids": [self.time_off.pk]})
        self.assertEqual(response.status_code, 200)

        # All active/emailed recipients pre-checked by default.
        self.assertEqual(
            response.context["checked_ids"], {str(self.client_de.pk), str(self.client_en.pk)}
        )

        content = response.content.decode()
        # Privacy: client codes, not full names, appear in the recipient table.
        self.assertIn(self.client_de.client_code, content)
        self.assertIn(self.client_en.client_code, content)
        self.assertNotIn(self.client_de.full_name, content)
        self.assertNotIn(self.client_en.full_name, content)
        self.assertIn("DE</span>", content)
        self.assertIn("EN</span>", content)
        self.assertIn(self.last_session_date.isoformat(), content)
        self.assertIn(self.next_session_date.isoformat(), content)

    def test_get_form_loads_with_recipients_prechecked(self):
        response = self.client_instance.get(reverse("timeoff_notify"), {"ids": [self.time_off.pk]})
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "my_practice/time_off_notice_form.html")
        self.assertEqual(list(response.context["time_offs"]), [self.time_off])

        form = response.context["form"]
        recipient_pks = set(form.fields["recipients"].queryset.values_list("pk", flat=True))
        self.assertEqual(recipient_pks, {self.client_de.pk, self.client_en.pk})
        self.assertIn("{salutation}", form.initial["body_de"])
        self.assertIn("{salutation}", form.initial["body_en"])

    def test_get_form_loads_with_multiple_periods_selected(self):
        response = self.client_instance.get(
            reverse("timeoff_notify"), {"ids": [self.time_off.pk, self.time_off_2.pk]}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(list(response.context["time_offs"]), [self.time_off, self.time_off_2])
        form = response.context["form"]

        # Subject/body are date-based, not title-based — clients don't need to know
        # what the time off is for, just which dates/weekdays are affected.
        self.assertTrue(form.initial["subject_de"].startswith("Praxis geschlossen: "))
        periods = form.initial["subject_de"].removeprefix("Praxis geschlossen: ").split(", ")
        self.assertEqual(len(periods), 2)
        self.assertNotIn(self.time_off.title, form.initial["subject_de"])
        self.assertNotIn(self.time_off.title, form.initial["body_de"])

        body_lines = form.initial["body_de"].split("\n\n")[2].splitlines()
        self.assertEqual(len(body_lines), 2)
        self.assertTrue(all(line.startswith("- ") for line in body_lines))

    def test_get_redirects_to_list_when_no_ids_selected(self):
        response = self.client_instance.get(reverse("timeoff_notify"))
        self.assertRedirects(response, reverse("timeoff_list"))

    def test_post_sends_to_selected_recipients_only(self):
        response = self.client_instance.post(
            reverse("timeoff_notify"),
            {
                "ids": [self.time_off.pk],
                "recipients": [self.client_de.pk],
                "subject_de": "Praxis geschlossen",
                "body_de": "{salutation},\n\nWir sind geschlossen.",
                "subject_en": "Practice closed",
                "body_en": "{salutation},\n\nWe are closed.",
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual([m.to for m in mail.outbox], [["anna@example.com"]])

    def test_post_sends_language_specific_content_and_salutation(self):
        self.client_instance.post(
            reverse("timeoff_notify"),
            {
                "ids": [self.time_off.pk],
                "recipients": [self.client_de.pk, self.client_en.pk],
                "subject_de": "Praxis geschlossen",
                "body_de": "{salutation},\n\nWir sind geschlossen.",
                "subject_en": "Practice closed",
                "body_en": "{salutation},\n\nWe are closed.",
            },
        )
        self.assertEqual(len(mail.outbox), 2)
        calls_by_recipient = {m.to[0]: {"subject": m.subject, "body": m.body} for m in mail.outbox}

        de_call = calls_by_recipient["anna@example.com"]
        self.assertEqual(de_call["subject"], "Praxis geschlossen")
        self.assertNotIn("{salutation}", de_call["body"])

        en_call = calls_by_recipient["max@example.com"]
        self.assertEqual(en_call["subject"], "Practice closed")
        self.assertNotIn("{salutation}", en_call["body"])

    @patch("django.core.mail.backends.locmem.EmailBackend.send_messages", return_value=0)
    def test_post_reports_clients_not_attempted_after_repeated_failures(self, mock_send):
        with self.settings(EMAIL_BULK_MAX_CONSECUTIVE_FAILURES=1):
            response = self.client_instance.post(
                reverse("timeoff_notify"),
                {
                    "ids": [self.time_off.pk],
                    "recipients": [self.client_de.pk, self.client_en.pk],
                    "subject_de": "Praxis geschlossen",
                    "body_de": "{salutation},\n\nWir sind geschlossen.",
                    "subject_en": "Practice closed",
                    "body_en": "{salutation},\n\nWe are closed.",
                },
                follow=True,
            )
        self.assertEqual(mock_send.call_count, 1)
        texts = [str(m) for m in response.context["messages"]]
        self.assertTrue(
            any(self.client_en.client_code in t and "Nicht gesendet" in t for t in texts), texts
        )

    def test_post_invalid_recipient_rejected(self):
        """A client outside the pre-scoped queryset (inactive/no email) can't be submitted."""
        response = self.client_instance.post(
            reverse("timeoff_notify"),
            {
                "ids": [self.time_off.pk],
                "recipients": [self.client_inactive.pk],
                "subject_de": "Praxis geschlossen",
                "body_de": "{salutation},\n\nWir sind geschlossen.",
                "subject_en": "Practice closed",
                "body_en": "{salutation},\n\nWe are closed.",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].errors)

    def _preview(self, **fields):
        data = {
            "language": "de",
            "subject": "Praxis geschlossen",
            "body": "{salutation},\n\nWir sind geschlossen.",
        }
        data.update(fields)
        return self.client_instance.post(reverse("timeoff_notice_preview"), data)

    def test_preview_renders_the_ticked_recipients_salutation(self):
        client = Client.objects.get(pk=self.client_de.pk)
        client.salutation = "Liebe Anna"
        client.save()

        payload = self._preview(recipients=[self.client_de.pk]).json()

        self.assertTrue(payload["success"])
        self.assertIn("DE", payload["heading"])
        self.assertEqual(payload["subject"], "Praxis geschlossen")
        self.assertEqual(
            payload["parts"],
            [
                {"text": "Liebe Anna", "sensitive": True},
                {"text": ",\n\nWir sind geschlossen.", "sensitive": False},
            ],
        )

    def test_preview_prefers_a_ticked_recipient_of_the_language(self):
        payload = self._preview(
            language="en",
            body="{salutation}, hello",
            recipients=[self.client_de.pk, self.client_en.pk],
        ).json()
        self.assertIn("EN", payload["heading"])

    def test_preview_without_recipients_takes_an_active_client_of_the_language(self):
        payload = self._preview(language="en").json()
        self.assertIn("EN", payload["heading"])

    def test_preview_never_takes_inactive_or_emailless_clients(self):
        payload = self._preview(
            recipients=[self.client_inactive.pk, self.client_no_email.pk]
        ).json()
        self.assertIn("DE", payload["heading"])

    def test_preview_falls_back_to_an_example_when_nobody_qualifies(self):
        Client.objects.filter(practice=self.practice).update(active=False)
        payload = self._preview().json()
        self.assertTrue(payload["success"])
        self.assertNotIn("Anna", str(payload["parts"]))
        self.assertTrue(any(part["sensitive"] for part in payload["parts"]))

    def test_preview_keeps_unknown_placeholders_instead_of_failing(self):
        payload = self._preview(body="{Betrag} and { stray").json()
        self.assertEqual("".join(part["text"] for part in payload["parts"]), "{Betrag} and { stray")

    def test_preview_rejects_unknown_language(self):
        self.assertEqual(self._preview(language="fr").status_code, 400)

    def test_preview_is_post_only(self):
        self.assertEqual(
            self.client_instance.get(reverse("timeoff_notice_preview")).status_code, 405
        )

    def test_notice_form_contains_a_preview_box_per_language(self):
        response = self.client_instance.get(reverse("timeoff_notify"), {"ids": [self.time_off.pk]})
        self.assertContains(response, "data-notice-preview", count=2)

    def test_preview_warns_when_the_client_has_no_personal_salutation(self):
        payload = self._preview(recipients=[self.client_de.pk]).json()
        self.assertTrue(payload["warning"])

    def test_preview_has_no_warning_with_a_personal_salutation(self):
        Client.objects.filter(pk=self.client_de.pk).update(salutation="Liebe Anna")
        payload = self._preview(recipients=[self.client_de.pk]).json()
        self.assertEqual(payload["warning"], "")

    def test_preview_has_no_warning_for_the_made_up_example(self):
        Client.objects.filter(practice=self.practice).update(active=False)
        self.assertEqual(self._preview().json()["warning"], "")

    def test_form_flags_recipients_with_the_generic_salutation(self):
        Client.objects.filter(pk=self.client_en.pk).update(salutation="Dear Max")
        response = self.client_instance.get(reverse("timeoff_notify"), {"ids": [self.time_off.pk]})
        self.assertEqual(response.context["form"].generic_salutation_count, 1)
        self.assertContains(response, "alert-warning")
        self.assertContains(response, reverse("client_edit", kwargs={"pk": self.client_de.pk}))

    def test_a_blank_salutation_is_generic_everywhere(self):
        """Form count, table, preview and the mail itself use one rule."""
        Client.objects.filter(pk=self.client_en.pk).update(salutation="Dear Max")
        Client.objects.filter(pk=self.client_de.pk).update(salutation="   ")
        response = self.client_instance.get(reverse("timeoff_notify"), {"ids": [self.time_off.pk]})
        self.assertEqual(response.context["form"].generic_salutation_count, 1)
        self.assertContains(response, reverse("client_edit", kwargs={"pk": self.client_de.pk}))
        payload = self._preview(recipients=[self.client_de.pk]).json()
        self.assertTrue(payload["warning"])
        greeting = next(p["text"] for p in payload["parts"] if p["sensitive"])
        self.assertTrue(greeting.strip(), "a blank salutation falls back to the generic one")

    def test_form_renders_one_compose_block_per_language(self):
        response = self.client_instance.get(reverse("timeoff_notify"), {"ids": [self.time_off.pk]})
        for name in ("subject_de", "body_de", "subject_en", "body_en"):
            self.assertContains(response, f'name="{name}"', count=1)

    def test_form_shows_no_salutation_warning_when_all_are_personal(self):
        # Consent too: a missing one has a warning of its own.
        Client.objects.filter(practice=self.practice).update(
            salutation="Hallo", email_consent_date=self.today
        )
        response = self.client_instance.get(reverse("timeoff_notify"), {"ids": [self.time_off.pk]})
        self.assertEqual(response.context["form"].generic_salutation_count, 0)
        self.assertNotContains(response, "alert-warning")


class MarkedSalutationTests(SimpleTestCase):
    """render_with_marked_salutation splits the body for the preview's privacy blur."""

    def test_the_salutation_is_its_own_sensitive_part(self):
        parts = render_with_marked_salutation("{salutation},\n\nsee you.", "Liebe Anna")
        self.assertEqual(
            parts,
            [
                {"text": "Liebe Anna", "sensitive": True},
                {"text": ",\n\nsee you.", "sensitive": False},
            ],
        )

    def test_each_occurrence_is_marked(self):
        parts = render_with_marked_salutation("Hi {salutation} and {salutation}", "Max")
        self.assertEqual([p["sensitive"] for p in parts], [False, True, False, True])

    def test_a_body_without_the_token_is_one_plain_part(self):
        self.assertEqual(
            render_with_marked_salutation("Hello", "Max"),
            [{"text": "Hello", "sensitive": False}],
        )
