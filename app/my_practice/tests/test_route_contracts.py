"""Every route is behind sign-in, and every page renders without writing (P-007).

``LoginRequiredMiddleware`` closes every view unless it is marked ``login_not_required``,
so a view is public by one decorator that is easy to add and invisible in review. Four
hand-written tests in ``test_practice_isolation`` covered four of the routes.

* The public views are a short list that says why each is public.
* Every other route sends an anonymous visitor to the sign-in page, whatever the id.
* A signed-in GET of every route that needs no id answers without a server error and
  changes no row of the app: a GET that writes is a link a prefetcher or a crawler
  can follow.

What they cannot see: a view that checks its own login and answers 200 to nobody in
particular, a write that only happens with a query string, and routes that need an id
(``test_cross_practice_ids`` takes those).
"""

from django.apps import apps
from django.contrib.auth.models import User
from django.test import Client as TestClient
from django.test import TestCase

from .route_walk import Route, all_routes, plain_routes
from .test_helpers import create_test_client, create_test_practice, link_user_to_practice

# route -> why it needs no sign-in. Shrink, never grow.
PUBLIC_ROUTES = {
    "accounts/login/": "the sign-in page",
    "accounts/login/verify/": "second step of sign-in, holds only a half-signed-in session",
    "admin/login/": "redirects to our sign-in page, see config/urls.py",
    "favicon.ico": "browsers ask for it before signing in",
}

# route -> why a signed-in GET may not be asked for. Shrink, never grow.
SMOKE_SKIPPED: dict[str, str] = {}

# route -> why a signed-in GET may change rows. Shrink, never grow.
GET_MAY_WRITE: dict[str, str] = {
    "accounts/two-factor/": "shows the QR code, so it files the unconfirmed device holding the secret",
}


def _row_counts() -> dict[str, int]:
    return {
        model._meta.label: model._default_manager.count()
        for model in apps.get_app_config("my_practice").get_models()
    }


class PublicRoutesTests(TestCase):
    def test_public_routes_are_the_listed_ones(self):
        public = {route.route for route in all_routes() if route.public}
        self.assertEqual(
            sorted(public - set(PUBLIC_ROUTES)),
            [],
            "a view is reachable without signing in: add the reason to PUBLIC_ROUTES "
            "or remove login_not_required",
        )
        self.assertEqual(sorted(set(PUBLIC_ROUTES) - public), [], "stale entry, remove it")

    def test_anonymous_visitors_are_sent_to_sign_in(self):
        http = TestClient()
        wrong = []
        for route in plain_routes():
            if route.public:
                continue
            response = http.get(route.path(), HTTP_HOST="localhost")
            # The admin sends its own anonymous visitors to admin/login/, which sends them on.
            location = response["Location"] if response.status_code == 302 else ""
            if not location.startswith(("/accounts/login/", "/admin/login/")):
                wrong.append(f"{route.path()} -> {response.status_code}")
        self.assertEqual(wrong, [])


class NoPasswordResetTests(TestCase):
    """The app has one owner per installation and no reset pages of its own. Django's
    reset flow (from auth.urls) was anonymous, unthrottled and built its mailed link
    from the request's Host header, so it is not offered; a locked-out owner runs
    `manage changepassword` instead (SECURITY.md)."""

    def test_reset_urls_do_not_exist(self):
        http = TestClient()
        for path in (
            "/accounts/password_reset/",
            "/accounts/password_reset/done/",
            "/accounts/reset/MQ/set-password/",
            "/accounts/reset/done/",
            "/accounts/password_change/",
        ):
            with self.subTest(path=path):
                self.assertEqual(http.get(path, HTTP_HOST="localhost").status_code, 404)

    def test_signing_out_still_works(self):
        User.objects.create_user("owner", password="pw-for-tests-only")
        http = TestClient()
        http.login(username="owner", password="pw-for-tests-only")
        response = http.post("/accounts/logout/", HTTP_HOST="localhost")
        self.assertRedirects(response, "/accounts/login/", fetch_redirect_response=False)
        self.assertNotIn("_auth_user_id", http.session)


class SignedInRoutesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.practice = create_test_practice(name="Test GmbH", slug="test-gmbh")
        cls.user = User.objects.create_superuser("admin", "admin@example.com", "testpass123")
        link_user_to_practice(cls.user, cls.practice)
        create_test_client(cls.practice, code="XX-1")

    def setUp(self):
        self.http = TestClient()
        self.http.login(username="admin", password="testpass123")
        session = self.http.session
        session["current_practice_slug"] = self.practice.slug
        session.save()

    def _argument_free(self) -> list[Route]:
        return [r for r in plain_routes() if not r.parameters and not r.public]

    def test_every_page_answers_without_a_server_error(self):
        failures = []
        for route in self._argument_free():
            if route.route in SMOKE_SKIPPED:
                continue
            response = self.http.get(route.path(), HTTP_HOST="localhost")
            if response.status_code >= 500:
                failures.append(f"{route.path()} -> {response.status_code}")
        self.assertEqual(failures, [])

    def test_a_get_changes_no_rows(self):
        changed = []
        for route in self._argument_free():
            if route.route in SMOKE_SKIPPED or route.route in GET_MAY_WRITE:
                continue
            before = _row_counts()
            self.http.get(route.path(), HTTP_HOST="localhost")
            after = _row_counts()
            if before != after:
                diff = sorted(k for k in after if after[k] != before[k])
                changed.append(f"{route.path()} changed {diff}")
        self.assertEqual(changed, [])

    def test_skip_lists_name_real_routes(self):
        routes = {route.route for route in all_routes()}
        self.assertEqual(sorted((set(SMOKE_SKIPPED) | set(GET_MAY_WRITE)) - routes), [])
