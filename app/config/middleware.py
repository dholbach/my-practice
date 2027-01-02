"""
Middleware for development cache control, practice scoping and input the database refuses
"""

import logging
from contextlib import suppress

from django.db import DatabaseError, connection
from django.utils.deprecation import MiddlewareMixin

logger = logging.getLogger(__name__)


class NoCacheMiddleware(MiddlewareMixin):
    """Disable caching in development"""

    def process_response(self, request, response):
        response["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        response["Pragma"] = "no-cache"
        response["Expires"] = "0"
        return response


class PracticeScopeMiddleware:
    """
    Automatically sets current practice in request based on:
    1. Session cookie ('current_practice_slug')
    2. User's default practice (first practice with ownership)
    3. First available practice

    Sets request.current_practice for use in views and templates.

    A signed-in user without an active practice is sent to create one (or, when
    they have only inactive ones, to practice management to reactivate one),
    except on the pages that need no practice. Every other view can rely on
    request.current_practice being set (``AuthenticatedRequest`` says so), instead
    of each checking for None or failing on it.
    """

    # Pages a signed-in user without an active practice can still reach: managing
    # and creating practices, the account pages and switching language. The admin
    # and anything marked @login_not_required are let through as well.
    NO_PRACTICE_URL_NAMES = {
        "practice_management",
        "practice_create",
        "practice_edit",
        "practice_delete",
        "practice_switch",
        "practice_select",
        "login",
        "login_verify",
        "logout",
        "two_factor_settings",
        "set_language",
    }

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.user.is_authenticated:
            request.current_practice = self.get_practice(request)
        else:
            request.current_practice = None

        response = self.get_response(request)
        return response

    def process_view(self, request, view_func, view_args, view_kwargs):
        from django.contrib import messages
        from django.shortcuts import redirect
        from django.utils.translation import gettext as _

        if not request.user.is_authenticated or request.current_practice is not None:
            return None
        if getattr(view_func, "login_required", True) is False:
            return None
        match = request.resolver_match
        if match and (match.url_name in self.NO_PRACTICE_URL_NAMES or "admin" in match.namespaces):
            return None
        if request.user.practices.exists():
            messages.info(request, _("Activate one of your practices, or create one, to continue."))
            return redirect("practice_management")
        return redirect("practice_create")

    def get_practice(self, request):
        """
        Get current practice for authenticated user.

        Priority:
        1. Session-stored practice slug
        2. User's first practice (where is_owner=True, then any)
        3. None if user has no practices
        """
        from my_practice.models import Practice

        # Try session first
        practice_slug = request.session.get("current_practice_slug")
        if practice_slug:
            practice = Practice.objects.filter(
                slug=practice_slug, users=request.user, is_active=True
            ).first()
            if practice:
                return practice

        # Fall back to user's default practice
        # Prefer owned practices, then any practice
        # Note: memberships__user filter is required to scope the join to current user
        owned_practice = request.user.practices.filter(
            is_active=True,
            memberships__user=request.user,
            memberships__is_owner=True,
        ).first()
        if owned_practice:
            # Store in session for next request
            request.session["current_practice_slug"] = owned_practice.slug
            return owned_practice

        # Any active practice
        any_practice = request.user.practices.filter(is_active=True).first()
        if any_practice:
            request.session["current_practice_slug"] = any_practice.slug
            return any_practice

        return None


class DatabaseActorMiddleware:
    """
    Tell the database who is signed in, for the triggers that write the invoice history
    (ADR-0018). Without it, in a command or a job, they record "system".

    Only for requests that may write. Cleared afterwards, so that the name can't end up
    on someone else's change should connections ever be kept between requests.
    """

    SAFE_METHODS = {"GET", "HEAD", "OPTIONS", "TRACE"}

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.method in self.SAFE_METHODS or not request.user.is_authenticated:
            return self.get_response(request)
        self._set_actor(request.user.get_username())
        try:
            return self.get_response(request)
        finally:
            # Only a broken connection or transaction refuses this, and both lose the name.
            with suppress(DatabaseError):
                self._set_actor("")

    @staticmethod
    def _set_actor(name):
        with connection.cursor() as cursor:
            cursor.execute("SELECT set_config('my_practice.actor', %s, false)", [name])


class TwoFactorRequiredMiddleware:
    """
    With REQUIRE_TWO_FACTOR on, send a signed-in user who has no confirmed
    authenticator to the setup page until they add one.

    Opt-in because an instance on a home network behind its own login may not
    want it; a hosted instance reachable from the internet should turn it on.
    """

    # The pages the setup itself needs, plus signing out and switching language.
    ALLOWED_URL_NAMES = {"two_factor_settings", "logout", "set_language", "login", "login_verify"}

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        from django.conf import settings
        from django.shortcuts import redirect

        if not settings.REQUIRE_TWO_FACTOR or not request.user.is_authenticated:
            return None
        if request.resolver_match and request.resolver_match.url_name in self.ALLOWED_URL_NAMES:
            return None
        from my_practice.models import TwoFactorDevice

        if TwoFactorDevice.objects.filter(user=request.user, confirmed_at__isnull=False).exists():
            return None
        return redirect("two_factor_settings")


class BadInputMiddleware:
    """
    Answer 400 when a page's parameters hold a value PostgreSQL refuses, such as a NUL
    byte in ``?search=``. Forms check their fields, but filters and searches put the raw
    parameter into the query, and the DataError was a 500 with an error report.

    Only for requests that read. On a POST the forms have checked the input already, so a
    DataError there is more likely a mistake in the app and has to stay a 500.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_exception(self, request, exception):
        from django.db import DataError
        from django.views.defaults import bad_request

        if not isinstance(exception, DataError) or request.method not in ("GET", "HEAD"):
            return None
        # %a: the path is the caller's, so it is logged escaped. No parameters, they can
        # hold a client's name.
        logger.warning("Bad input to %a (%s)", request.path, type(exception).__name__)
        return bad_request(request, exception)
