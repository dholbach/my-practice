"""
Sign-in with a brute-force limit and an optional second factor.

Django's LoginView accepts unlimited password guesses. For an app holding
Art. 9 health data behind a single password, that leaves an exposed instance
open to guessing at network speed. After LOGIN_FAILURE_LIMIT failed attempts
for one username from one address, further attempts — correct password
included — are refused for LOGIN_LOCKOUT_SECONDS.

Counters live in their own table (utils/login_throttle.py), so they are shared
by every gunicorn worker, survive restarts within the window, and cannot be
evicted by a flood of other attempts the way cache entries could.
Behind a reverse proxy every request arrives from the proxy's address, so the
limit then effectively applies per username; that still caps guessing, at the
cost that someone hammering your username can keep you locked out for the
window.

A user who has set up an authenticator app (TwoFactorSettingsView) is not
signed in by the password alone: the login view parks them in the session and
TwoFactorVerifyView signs them in only after a valid code. Code attempts are
limited per user, so the six digits cannot be guessed either.
"""

import hashlib
import logging
import time
import unicodedata

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model, login
from django.contrib.auth.decorators import login_not_required
from django.contrib.auth.views import LoginView, LogoutView
from django.db import transaction
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.utils.translation import gettext as _
from django.views import View

from ..models import TwoFactorDevice
from ..typed_request import SignedInRequest
from ..utils.login_throttle import clear_failures, failure_count, record_failure
from ..utils.two_factor import (
    end_other_sessions,
    generate_secret,
    new_recovery_codes,
    provisioning_uri,
    qr_svg,
    verify_second_factor,
    verify_totp,
)

logger = logging.getLogger(__name__)

LOGIN_FAILURE_LIMIT = 5
LOGIN_LOCKOUT_SECONDS = 15 * 60
# How long the password step stays valid while the code is being typed.
PENDING_SECONDS = 5 * 60
PENDING_SESSION_KEY = "two_factor_pending"


def _throttle_key(request: HttpRequest) -> str:
    # NFKC first: AuthenticationForm's UsernameField normalizes that way before the
    # account lookup, so without it a fullwidth or other compatibility spelling
    # reaches the same account under a fresh counter.
    username = unicodedata.normalize("NFKC", request.POST.get("username", "")).strip().lower()
    address = request.META.get("REMOTE_ADDR", "")
    # Hashed so the throttle table does not hold usernames in clear.
    return hashlib.sha256(f"login-failures:{username}|{address}".encode()).hexdigest()


def _lock_account(request: HttpRequest) -> None:
    """Row-lock the account the sign-in attempt names, until the transaction ends.

    Reading the count and attempting the password are separate steps, so
    concurrent requests could each read the count below the limit and each get
    a guess. Holding the account's row lock across the
    check, the attempt and the update serialises one account's attempts. An
    unknown username takes no lock; there is nothing behind it to guess.
    """
    username = unicodedata.normalize("NFKC", request.POST.get("username", "")).strip()
    list(get_user_model().objects.select_for_update().filter(username__iexact=username))


class ThrottledLoginView(LoginView):
    """LoginView that locks a username/address pair after repeated failures."""

    def post(self, request: HttpRequest, *args, **kwargs) -> HttpResponse:
        with transaction.atomic():
            _lock_account(request)
            if failure_count(_throttle_key(request)) >= LOGIN_FAILURE_LIMIT:
                logger.warning("Sign-in refused: too many failed attempts (locked out)")
                context = self.get_context_data(form=self.get_form(), login_locked=True)
                return self.render_to_response(context, status=429)
            return super().post(request, *args, **kwargs)

    def form_invalid(self, form):
        failures = record_failure(_throttle_key(self.request), LOGIN_LOCKOUT_SECONDS)
        if failures >= LOGIN_FAILURE_LIMIT:
            logger.warning("Sign-in locked for %s minutes", LOGIN_LOCKOUT_SECONDS // 60)
        return super().form_invalid(form)

    def form_valid(self, form):
        clear_failures(_throttle_key(self.request))
        user = form.get_user()
        if TwoFactorDevice.objects.filter(user=user, confirmed_at__isnull=False).exists():
            # Password checked; the session is not authenticated until the code is.
            self.request.session[PENDING_SESSION_KEY] = {
                "user_id": user.pk,
                "backend": user.backend,
                "next": self.get_success_url(),
                "started": time.time(),
            }
            return redirect("login_verify")
        return super().form_valid(form)


def _code_throttle_key(user_id: int) -> str:
    return hashlib.sha256(f"two-factor-failures:{user_id}".encode()).hexdigest()


@method_decorator(login_not_required, name="dispatch")
class TwoFactorVerifyView(View):
    """Second sign-in step: an authenticator or recovery code after the password."""

    template_name = "registration/login_verify.html"

    def _pending(self, request: HttpRequest) -> dict | None:
        pending: dict | None = request.session.get(PENDING_SESSION_KEY)
        if not pending or time.time() - pending["started"] > PENDING_SECONDS:
            request.session.pop(PENDING_SESSION_KEY, None)
            return None
        return pending

    def get(self, request: HttpRequest) -> HttpResponse:
        if self._pending(request) is None:
            return redirect("login")
        return render(request, self.template_name)

    def post(self, request: HttpRequest) -> HttpResponse:
        pending = self._pending(request)
        if pending is None:
            return redirect("login")
        user = get_user_model().objects.filter(pk=pending["user_id"]).first()
        key = _code_throttle_key(pending["user_id"])
        # The device row lock serialises this user's code attempts, for the same
        # reason as _lock_account on the password step.
        with transaction.atomic():
            device = TwoFactorDevice.objects.select_for_update().filter(user=user).first()
            if user is None or device is None:
                # Turned off (or the user removed) in another session since the
                # password step: start over rather than fail.
                request.session.pop(PENDING_SESSION_KEY, None)
                return redirect("login")
            if failure_count(key) >= LOGIN_FAILURE_LIMIT:
                # Back to the password step: a locked-out attempt should not keep
                # a half-signed-in session around.
                request.session.pop(PENDING_SESSION_KEY, None)
                logger.warning("Second-factor step refused: too many failed codes (locked out)")
                return render(request, self.template_name, {"locked": True}, status=429)

            if verify_second_factor(device, request.POST.get("code", "")):
                clear_failures(key)
                request.session.pop(PENDING_SESSION_KEY, None)
                login(request, user, backend=pending["backend"])
                return redirect(pending["next"])

            failures = record_failure(key, LOGIN_LOCKOUT_SECONDS)
            if failures >= LOGIN_FAILURE_LIMIT:
                logger.warning(
                    "Second-factor step locked for %s minutes", LOGIN_LOCKOUT_SECONDS // 60
                )
            return render(request, self.template_name, {"invalid": True})


class TwoFactorSettingsView(View):
    """Set up, regenerate recovery codes for, or turn off the second factor."""

    template_name = "registration/two_factor_settings.html"

    def _context(self, request: SignedInRequest, device: TwoFactorDevice | None, **extra) -> dict:
        context = {"device": device, "require_two_factor": settings.REQUIRE_TWO_FACTOR, **extra}
        if device is not None and not device.is_confirmed:
            uri = provisioning_uri(device.secret, request.user.get_username(), "My Practice")
            context["qr_svg"] = qr_svg(uri)
            context["secret_groups"] = [
                device.secret[i : i + 4] for i in range(0, len(device.secret), 4)
            ]
        if device is not None and device.is_confirmed:
            context["recovery_left"] = device.recovery_codes.filter(used_at__isnull=True).count()
        return context

    def _page(
        self, request: SignedInRequest, device: TwoFactorDevice, *, status: int = 200, **extra
    ) -> HttpResponse:
        return render(
            request, self.template_name, self._context(request, device, **extra), status=status
        )

    def get(self, request: SignedInRequest) -> HttpResponse:
        device = TwoFactorDevice.objects.filter(user=request.user).first()
        if device is None:
            device = TwoFactorDevice.objects.create(user=request.user, secret=generate_secret())
        return self._page(request, device)

    def post(self, request: SignedInRequest) -> HttpResponse:
        if not TwoFactorDevice.objects.filter(user=request.user).exists():
            return redirect("two_factor_settings")
        action = request.POST.get("action")
        if action not in ("confirm", "regenerate", "disable"):
            return redirect("two_factor_settings")

        # Hold the device row lock across the throttle check and the attempt, the
        # way TwoFactorVerifyView does on the sign-in step. Without it, parallel
        # POSTs all read the counter below the limit before any of them records
        # its failure, overshooting the limit by the number of workers.
        with transaction.atomic():
            device = TwoFactorDevice.objects.select_for_update().filter(user=request.user).first()
            if device is None:
                return redirect("two_factor_settings")
            # Every code checked on this page counts against the same limit as the
            # sign-in step, so a signed-in session cannot guess codes here instead.
            if failure_count(_code_throttle_key(request.user.pk)) >= LOGIN_FAILURE_LIMIT:
                return self._page(request, device, code_locked=True, status=429)

            if action == "confirm" and not device.is_confirmed:
                return self._confirm(request, device)
            if action == "regenerate" and device.is_confirmed:
                return self._regenerate(request, device)
            if action == "disable" and device.is_confirmed:
                return self._disable(request, device)

        return redirect("two_factor_settings")

    # The three actions run under the row lock post() takes. Each counts its attempt:
    # a wrong code adds a failure, a right one clears them.

    @staticmethod
    def _count_attempt(request: SignedInRequest, *, passed: bool) -> bool:
        """Record the outcome of a code attempt, and return it."""
        key = _code_throttle_key(request.user.pk)
        if passed:
            clear_failures(key)
        else:
            record_failure(key, LOGIN_LOCKOUT_SECONDS)
        return passed

    def _confirm(self, request: SignedInRequest, device: TwoFactorDevice) -> HttpResponse:
        passed = verify_totp(device, request.POST.get("code", ""))
        if not self._count_attempt(request, passed=passed):
            return self._page(request, device, code_error=True)
        device.confirmed_at = timezone.now()
        device.save(update_fields=["confirmed_at", "updated_at"])
        codes = new_recovery_codes(device)
        # Other sessions only ever passed the password.
        end_other_sessions(request.user, request.session.session_key)
        messages.success(request, _("Two-factor sign-in is now on."))
        return self._page(request, device, recovery_codes=codes)

    def _regenerate(self, request: SignedInRequest, device: TwoFactorDevice) -> HttpResponse:
        passed = verify_totp(device, request.POST.get("code", ""))
        if not self._count_attempt(request, passed=passed):
            return self._page(request, device, code_error=True)
        return self._page(request, device, recovery_codes=new_recovery_codes(device))

    def _disable(self, request: SignedInRequest, device: TwoFactorDevice) -> HttpResponse:
        # The password first: a recovery code is used up by checking it.
        passed = request.user.check_password(
            request.POST.get("password", "")
        ) and verify_second_factor(device, request.POST.get("code", ""))
        if not self._count_attempt(request, passed=passed):
            return self._page(request, device, disable_error=True)
        device.delete()
        end_other_sessions(request.user, request.session.session_key)
        messages.success(request, _("Two-factor sign-in is now off."))
        return redirect("two_factor_settings")


class SignOutView(LogoutView):
    """Sign out, and ask the browser to drop this origin's stored data.

    Session-note drafts (M-PAT-06) are autosaved to localStorage and can hold
    clinical text. Clear-Site-Data makes the browser drop that storage on an
    explicit sign-out, without relying on the draft-guard script running again.
    The directive needs a secure context, so it is a no-op over plain HTTP in
    local development but takes effect on a deployed HTTPS instance.
    """

    def dispatch(self, request: HttpRequest, *args, **kwargs) -> HttpResponse:
        response = super().dispatch(request, *args, **kwargs)
        response.headers["Clear-Site-Data"] = '"storage"'
        return response
