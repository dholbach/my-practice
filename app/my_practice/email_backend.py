"""
Email backend for Proton Bridge, which uses a self-signed certificate.

Bridge offers STARTTLS on this machine (port 1025) with a certificate no
authority has signed, so Django's SMTP backend rejects it. The check is skipped
for a Bridge on this machine only, where the connection never reaches a network.
Any other EMAIL_HOST is verified: without the check, whoever sits between the
app and the server could read the SMTP password and the mail.
"""

import ipaddress
import ssl

from django.core.mail.backends.smtp import EmailBackend as SMTPBackend

# The second name is how a container reaches the machine it runs on
# (extra_hosts in docker-compose.prod.yml).
_THIS_MACHINE = {"localhost", "host.docker.internal"}


def _is_this_machine(host: str) -> bool:
    """True for a loopback address or a name that always means this machine."""
    if host.lower() in _THIS_MACHINE:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class ProtonBridgeEmailBackend(SMTPBackend):
    """SMTP backend that accepts a self-signed certificate from this machine only."""

    def open(self):
        if self.connection:
            return False

        if _is_this_machine(self.host):
            self.ssl_context = ssl.create_default_context()
            self.ssl_context.check_hostname = False
            self.ssl_context.verify_mode = ssl.CERT_NONE

        return super().open()
