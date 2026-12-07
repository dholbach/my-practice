"""Request types that describe what the middleware adds to ``HttpRequest``.

Annotation only: Django never builds these classes. ``PracticeScopeMiddleware``
(``config/middleware.py``) sets ``current_practice`` on every request, and
``LoginRequiredMiddleware`` turns away anonymous users from every view not
marked ``@login_not_required``, so a view can annotate its request as
``AuthenticatedRequest`` and use ``request.user`` as a ``User``.

Without them mypy reports ``request.current_practice`` as an unknown
attribute, which is why ``attr-defined`` used to be switched off for the whole
project and hid real typos with it.
"""

from typing import TYPE_CHECKING

from django.contrib.auth.models import User
from django.http import HttpRequest

if TYPE_CHECKING:
    from .models import Practice


class PracticeRequest(HttpRequest):
    """A request after ``PracticeScopeMiddleware``: ``None`` for anonymous users or no practice."""

    current_practice: "Practice | None"


class SignedInRequest(PracticeRequest):
    """A signed-in user on a page that needs no practice (practice management, the
    account pages: ``PracticeScopeMiddleware.NO_PRACTICE_URL_NAMES``), so
    ``current_practice`` may still be ``None``."""

    user: User


class AuthenticatedRequest(SignedInRequest):
    """A request to a view behind ``LoginRequiredMiddleware`` (the default for every view).

    ``PracticeScopeMiddleware`` sends a user without an active practice to create
    or reactivate one before any such view runs, so ``current_practice`` is set.
    """

    current_practice: "Practice"
