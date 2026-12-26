"""A parameter PostgreSQL refuses is the caller's mistake: 400, not 500."""

from django.db import DataError
from django.http import HttpResponse
from django.test import RequestFactory, SimpleTestCase, TestCase
from django.urls import reverse

from config.middleware import BadInputMiddleware

from .test_helpers import create_test_practice, create_test_user, login_to_practice


class BadInputTests(TestCase):
    def setUp(self):
        practice = create_test_practice(slug="bad-input")
        self.http = login_to_practice(create_test_user(practice), practice)

    def test_a_nul_byte_in_a_search_is_a_400(self):
        for name, parameter in (
            ("client_list", "search"),
            ("client_list", "tag"),
            ("invoice_list", "search"),
            ("global_search", "q"),
        ):
            with self.subTest(view=name, parameter=parameter):
                with self.assertLogs("config.middleware", "WARNING") as logs:
                    response = self.http.get(reverse(name), {parameter: "Muster\x00mann"})
                self.assertEqual(response.status_code, 400)
                self.assertNotIn("Muster", "".join(logs.output))


class BadInputMiddlewareTests(SimpleTestCase):
    def handle(self, method, exception):
        middleware = BadInputMiddleware(lambda request: HttpResponse())
        return middleware.process_exception(RequestFactory().generic(method, "/"), exception)

    def test_a_failing_write_stays_a_server_error(self):
        self.assertIsNone(self.handle("POST", DataError("value too long")))

    def test_other_errors_stay_server_errors(self):
        self.assertIsNone(self.handle("GET", ValueError("a bug")))
