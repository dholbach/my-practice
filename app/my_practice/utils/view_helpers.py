"""
Reusable view helper functions.
"""

from typing import Any, Callable, overload
from urllib.parse import urlparse

from django.http import Http404, HttpRequest, JsonResponse
from django.shortcuts import get_object_or_404
from django.utils.http import url_has_allowed_host_and_scheme

from ..models import Client
from ..typed_request import PracticeRequest


@overload
def get_year_from_request(request: HttpRequest, param: str, default: int) -> int: ...
@overload
def get_year_from_request(
    request: HttpRequest, param: str = "year", default: None = None
) -> int | None: ...
def get_year_from_request(
    request: HttpRequest, param: str = "year", default: int | None = None
) -> int | None:
    """
    Extract year from request GET parameters.

    Args:
        request: Django request object
        param: Name of the year parameter (default: 'year')
        default: Default year if not provided

    Returns:
        int: Year or None
    """
    year_str = request.GET.get(param)

    if year_str:
        try:
            year = int(year_str)
            if 2000 <= year <= 2100:
                return year
        except ValueError:
            pass

    return default


def safe_next(request: HttpRequest, fallback: str = "/") -> str:
    """
    Return a safe redirect URL from POST['next'] or GET['next'].

    Only accepts same-host paths to prevent open-redirect attacks (rejects
    protocol-relative URLs like '//evil.com' as well as absolute URLs to
    other hosts). Falls back to `fallback` when absent or invalid.
    """
    url = request.POST.get("next") or request.GET.get("next", "")
    if url and url_has_allowed_host_and_scheme(
        url, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return url
    return fallback


def safe_referer_path(request: HttpRequest, fallback: str) -> str:
    """
    Return the path of the Referer header if it is safe to redirect to.

    Taking `urlparse(referer).path` alone is not enough: a referer of
    `https://evil.example//evil.example/x` has the path `//evil.example/x`,
    which a browser follows as a protocol-relative URL to another host.
    """
    referer: str = request.META.get("HTTP_REFERER", "")
    path = urlparse(referer).path
    if path and url_has_allowed_host_and_scheme(path, allowed_hosts={request.get_host()}):
        return path
    return fallback


def get_scoped_client(request: PracticeRequest, pk: int) -> Client:
    """The client ``pk`` of the current practice, or 404 (also for another practice's)."""
    return get_object_or_404(Client.objects.for_current_practice(request), pk=pk)


def get_practice_object_or_404(
    model: Any,
    request: PracticeRequest,
    practice_getter: Callable[[Any], Any] | None = None,
    **lookup: Any,
) -> Any:
    """
    Fetch an object by `lookup`, then enforce it belongs to the current practice.

    Raises Http404 if no object matches `lookup`, and the same Http404 if it exists but
    belongs to a different practice: a 403 there would tell a caller which ids exist
    elsewhere (pen test #784, F-3). `practice_getter` extracts the
    practice from the object; defaults to `obj.practice` — pass e.g.
    `lambda doc: doc.client.practice` when the model has no direct FK.

    Example:
        doc = get_practice_object_or_404(ClientDocument, request, pk=pk, practice_getter=lambda d: d.client.practice)
        expense = get_practice_object_or_404(CompanyExpense, request, pk=pk)
    """
    obj = get_object_or_404(model, **lookup)
    practice = practice_getter(obj) if practice_getter else obj.practice
    if practice != request.current_practice:
        raise Http404
    return obj


def is_partial_request(request: HttpRequest) -> bool:
    """True for a request from static/js/partial_post.js, which swaps in an HTML fragment."""
    return request.headers.get("X-Partial") == "1"


def json_error(message: object, status: int = 400) -> JsonResponse:
    """The one error shape of the AJAX endpoints: ``{"success": False, "error": message}``.

    The page scripts test ``success`` first and show ``error``; a response that
    leaves ``success`` out only works while every caller checks it the same way.
    ``message`` may be a lazy string or an exception text.
    """
    return JsonResponse({"success": False, "error": str(message)}, status=status)
