"""PracticeScopeMiddleware sends a signed-in user without an active practice to
create or reactivate one, so the views behind it can rely on a current practice
(#822)."""

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import get_resolver, reverse

from config.middleware import PracticeScopeMiddleware

from .test_helpers import create_test_practice, link_user_to_practice


class NoPracticeRedirectTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="nopractice", password="testpass123")
        self.client.login(username="nopractice", password="testpass123")

    def test_a_practice_view_sends_a_new_user_to_create_one(self):
        for name in ("client_list", "invoice_list", "inquiry_list"):
            response = self.client.get(reverse(name))
            self.assertRedirects(response, reverse("practice_create"), msg_prefix=name)

    def test_only_inactive_practices_lead_to_practice_management(self):
        practice = create_test_practice(slug="dormant", is_active=False)
        link_user_to_practice(self.user, practice)

        response = self.client.get(reverse("client_list"), follow=True)

        self.assertRedirects(response, reverse("practice_management"))
        self.assertContains(response, "dormant")

    def test_the_pages_that_need_no_practice_stay_reachable(self):
        for name in ("practice_management", "practice_create", "two_factor_settings"):
            response = self.client.get(reverse(name))
            self.assertEqual(response.status_code, 200, name)
        response = self.client.post(reverse("logout"))
        self.assertRedirects(response, reverse("login"), fetch_redirect_response=False)

    def test_the_admin_stays_reachable(self):
        self.user.is_staff = self.user.is_superuser = True
        self.user.save()
        self.assertEqual(self.client.get(reverse("admin:index")).status_code, 200)

    def test_a_user_with_a_practice_is_not_redirected(self):
        link_user_to_practice(self.user, create_test_practice(slug="open"))
        self.assertEqual(self.client.get(reverse("client_list")).status_code, 200)

    def test_anonymous_users_still_go_to_the_login(self):
        self.client.logout()
        response = self.client.get(reverse("client_list"))
        self.assertTrue(response.url.startswith(reverse("login")))

    def test_every_no_practice_url_name_is_a_live_route(self):
        # A name listed here that no longer resolves is dead config: it exempts
        # nothing and only misleads. Keep the set in step with the URLconf.
        registered = get_resolver().reverse_dict
        dead = sorted(
            name for name in PracticeScopeMiddleware.NO_PRACTICE_URL_NAMES if name not in registered
        )
        self.assertEqual(dead, [], f"NO_PRACTICE_URL_NAMES lists routes that do not exist: {dead}")
