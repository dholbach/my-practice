"""Coloured labels and pills for the admin's list columns, from one palette.

The admin loads no stylesheet of ours (app CSS lives in tailwind.css, M-PAT-04,
which the admin doesn't use), so these stay inline styles. They come from the
palette here instead of hex values spread over the admin modules.
"""

from django.utils.html import format_html
from django.utils.safestring import SafeString

from ..type_aliases import StrOrPromise

# tone -> (light background, dark text) for a pill.
PILL_TONES = {
    "green": ("#bbf7d0", "#14532d"),
    "blue": ("#bfdbfe", "#1e3a8a"),
    "violet": ("#ddd6fe", "#4c1d95"),
    "yellow": ("#fef3c7", "#713f12"),
    "orange": ("#fed7aa", "#7c2d12"),
    "red": ("#fecaca", "#7f1d1d"),
    "pink": ("#fbcfe8", "#831843"),
    "gray": ("#e5e7eb", "#374151"),
}

# tone -> text colour for a label on the list's white background.
LABEL_TONES = {
    "green": "#16a34a",
    "blue": "#4f46e5",
    "red": "#dc2626",
    "gray": "#9ca3af",
}


def pill(text: StrOrPromise, tone: str, *, strong: bool = False, upper: bool = False) -> SafeString:
    """``text`` on a small rounded background of ``tone`` (a PILL_TONES key)."""
    background, color = PILL_TONES[tone]
    style = (
        f"background: {background}; color: {color}; padding: 3px 8px; border-radius: 4px; "
        f"font-size: 11px; font-weight: {700 if strong else 600};"
    )
    if upper:
        style += " text-transform: uppercase;"
    return format_html('<span style="{}">{}</span>', style, text)


def label(text: StrOrPromise, tone: str, *, bold: bool = False, strike: bool = False) -> SafeString:
    """``text`` in the colour of ``tone`` (a LABEL_TONES key)."""
    style = f"color: {LABEL_TONES[tone]};"
    if bold:
        style += " font-weight: 600;"
    if strike:
        style += " text-decoration: line-through;"
    return format_html('<span style="{}">{}</span>', style, text)
