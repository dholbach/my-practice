"""Markdown rendering template filter for clinical notes (P-009)."""

import re

import markdown as md
import nh3
from django import template
from django.utils.safestring import mark_safe

register = template.Library()

_ALLOWED_TAGS = {
    "p",
    "br",
    "strong",
    "em",
    "ul",
    "ol",
    "li",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "blockquote",
    "code",
    "pre",
    "hr",
    "a",
    "table",
    "thead",
    "tbody",
    "tr",
    "th",
    "td",
}

_ALLOWED_ATTRIBUTES = {
    "a": {"href", "title"},
}


_SAFE_HREF = re.compile(r"^(https?:|mailto:|tel:|/(?!/)|#)", re.IGNORECASE)


def _keep_safe_href(tag: str, attr: str, value: str) -> str | None:
    """Drop a link target that is not plainly http(s), mailto, tel, a path or an anchor.

    The sanitiser keeps a literal TAB or newline inside the scheme (``java<TAB>script:``),
    and browsers strip those before reading the scheme, so it has to be refused here.
    """
    if tag != "a" or attr != "href":
        return value
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in value):
        return None
    return value if _SAFE_HREF.match(value.strip()) else None


@register.filter(name="render_markdown", is_safe=True)
def render_markdown(value: str) -> str:
    """Render a markdown string to sanitized HTML."""
    if not value:
        return ""
    html = md.markdown(
        value,
        extensions=["nl2br", "sane_lists", "fenced_code"],
    )
    return mark_safe(
        nh3.clean(
            html,
            tags=_ALLOWED_TAGS,
            attributes=_ALLOWED_ATTRIBUTES,
            attribute_filter=_keep_safe_href,
        )
    )
