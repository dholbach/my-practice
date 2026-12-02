"""The URL conf as a list of routes, for the guardrails that walk every one (P-007).

Not a test module. ``test_route_contracts`` reads it; so do the model-registry and
cross-practice guardrails after it.
"""

import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from django.urls import URLPattern, URLResolver, get_resolver

_CONVERTER = re.compile(r"<(?:(?P<kind>\w+):)?(?P<name>\w+)>")
_SAMPLES = {"int": "1", "uuid": "00000000-0000-0000-0000-000000000001"}


@dataclass(frozen=True)
class Route:
    route: str  # the whole path pattern, e.g. "clients/<int:pk>/edit/"
    callback: Any
    name: str | None

    @property
    def public(self) -> bool:
        """What ``LoginRequiredMiddleware`` reads: ``login_not_required`` sets it False."""
        return getattr(self.callback, "login_required", True) is False

    @property
    def parameters(self) -> list[tuple[str, str]]:
        """``(kind, name)`` of each ``<kind:name>`` in the path; kind is "str" when bare."""
        return [(m["kind"] or "str", m["name"]) for m in _CONVERTER.finditer(self.route)]

    @property
    def is_regex(self) -> bool:
        return "(" in self.route or self.route.startswith("^")

    def path(self, **values: Any) -> str:
        """A concrete path: ``values`` for named parameters, sample values for the rest."""

        def fill(match: re.Match) -> str:
            kind, name = match["kind"] or "str", match["name"]
            return str(values.get(name, _SAMPLES.get(kind, "x")))

        return "/" + _CONVERTER.sub(fill, self.route)


def _walk(patterns, prefix: str = "") -> Iterator[Route]:
    for pattern in patterns:
        if isinstance(pattern, URLResolver):
            yield from _walk(pattern.url_patterns, prefix + str(pattern.pattern))
        elif isinstance(pattern, URLPattern):
            yield Route(prefix + str(pattern.pattern), pattern.callback, pattern.name)


def all_routes() -> list[Route]:
    """Every route, regex ones (the admin's catch-alls) included."""
    return list(_walk(get_resolver().url_patterns))


def plain_routes() -> list[Route]:
    """The routes a concrete path can be built for: no regex groups."""
    return [route for route in all_routes() if not route.is_regex]
