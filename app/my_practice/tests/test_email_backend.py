"""
Tests for the custom Proton Bridge email backend.
"""

import ssl
from unittest.mock import MagicMock, patch

from django.core.mail import mailers
from django.test import SimpleTestCase, TestCase, override_settings

from my_practice.email_backend import ProtonBridgeEmailBackend


@override_settings(
    MAILERS={
        "default": {
            "BACKEND": "my_practice.email_backend.ProtonBridgeEmailBackend",
            "OPTIONS": {"host": "127.0.0.1", "port": 1025, "use_tls": True},
        }
    }
)
class ProtonBridgeEmailBackendTest(TestCase):
    def test_open_creates_permissive_ssl_context(self):
        backend = mailers.default
        with patch(
            "django.core.mail.backends.smtp.EmailBackend.open", return_value=True
        ) as mock_super_open:
            result = backend.open()

        self.assertTrue(result)
        mock_super_open.assert_called_once()
        self.assertFalse(backend.ssl_context.check_hostname)
        self.assertEqual(backend.ssl_context.verify_mode, ssl.CERT_NONE)

    def test_open_returns_false_when_already_connected(self):
        backend = mailers.default
        backend.connection = MagicMock()
        result = backend.open()
        self.assertFalse(result)


class CertificateCheckByHostTest(SimpleTestCase):
    """Only a Bridge on this machine may skip the certificate check."""

    def context_for(self, host):
        backend = ProtonBridgeEmailBackend(alias="default", host=host, port=1025, use_tls=True)
        with patch("django.core.mail.backends.smtp.EmailBackend.open", return_value=True):
            backend.open()
        return backend.ssl_context

    def test_this_machine_skips_the_check(self):
        for host in ("127.0.0.1", "127.0.0.2", "::1", "localhost", "host.docker.internal"):
            with self.subTest(host=host):
                context = self.context_for(host)
                self.assertFalse(context.check_hostname)
                self.assertEqual(context.verify_mode, ssl.CERT_NONE)

    def test_any_other_host_is_verified(self):
        for host in (
            "smtp.example.com",
            "192.168.1.20",
            "localhost.example.com",
            "127.0.0.1.example.com",
        ):
            with self.subTest(host=host):
                context = self.context_for(host)
                self.assertTrue(context.check_hostname)
                self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
