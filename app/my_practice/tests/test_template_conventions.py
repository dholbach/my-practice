"""Guardrails for what every template is expected to do.

Each check reads the templates as text, so it cannot see markup added by an included
template or built in a view. All of them guard something the Django test client does
not exercise: it skips CSRF, never renders a browser tab title and does not look at
how a page reads.

- the header is set the same way everywhere (icon, title and subtitle, the icon not
  inside the title) and not repeated by an ``<h1>`` in the content,
- every POST form carries ``{% csrf_token %}`` (the client skips CSRF, so a missing
  token only fails in a browser),
- every full page sets a tab title,
- every form with a textarea opts into the draft guard (M-PAT-06), unless listed,
- ``|safe`` appears only where listed, with the reason.
"""

import re
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

TEMPLATES_DIR = Path(settings.BASE_DIR) / "templates"

PAGE_TITLE_BLOCK = re.compile(r"{%\s*block page_title\s*%}")
PAGE_ICON_BLOCK = re.compile(r"{%\s*block page_icon\s*%}")
PAGE_SUBTITLE_BLOCK = re.compile(r"{%\s*block page_subtitle\s*%}")
PAGE_TITLE_TEXT = re.compile(r"{%\s*block page_title\s*%}(.*?){%\s*endblock\s*%}", re.DOTALL)
TITLE_BLOCK = re.compile(r"{%\s*block title\s*%}")
H1 = re.compile(r"<h1\b", re.IGNORECASE)
FORM = re.compile(r"<form\b([^>]*)>(.*?)</form>", re.IGNORECASE | re.DOTALL)
POST_METHOD = re.compile(r"""method=["']?post""", re.IGNORECASE)
EXTENDS_BASE = re.compile(r"{%\s*extends\s+['\"]base\.html['\"]\s*%}")
SAFE_FILTER = re.compile(r"\|\s*safe\b")

# base.html defines these blocks and draws the header's own <h1>.
BASE_TEMPLATE = "base.html"

# Forms with a textarea that do not opt into the draft guard (M-PAT-06), as
# "template::form", where the form is its action's URL name, else its first class. Short
# or inline fields only: a long-text form must carry ``data-draft-guard``. Shrink this
# list, never grow it.
DRAFT_GUARD_EXEMPT = {
    # One-line inline edits of the case sheet; many forms on a page, each a few words.
    "includes/case_sheet_cell.html::case_fact_update",
    "includes/case_sheet_cell.html::case_fact_add",
    "includes/review_line.html::case_fact_add",
    # The one-line "anything for the case sheet?" prompt.
    "my_practice/client_detail_tab_protocol.html::case_fact_add",
    # A short reason for pausing a checklist item.
    "my_practice/checklist.html::checklist_pause",
    # A short note per bank row in a bulk form.
    "my_practice/bank_financial_review.html::mb-4",
}

# Where ``|safe`` is allowed, and why. Shrink it, never grow it: every entry is a spot
# where a value reaches the page unescaped.
SAFE_FILTER_ALLOWED = {
    # The QR code is an SVG the server draws from the TOTP secret, not user input.
    "registration/two_factor_settings.html": 1,
}


def _templates():
    for path in sorted(TEMPLATES_DIR.rglob("*.html")):
        name = path.relative_to(TEMPLATES_DIR).as_posix()
        yield name, path.read_text(encoding="utf-8")


class PageTitleNotRepeatedTests(SimpleTestCase):
    """``base.html`` draws the header from ``page_title``, so an own ``<h1>`` doubles it.

    The inquiry list did that, and a README screenshot carried it. Either use the
    header and drop the heading, or leave the header at the practice name and keep the
    heading.
    """

    def test_no_template_sets_the_header_title_and_a_content_h1(self):
        offenders = [
            name
            for name, text in _templates()
            if name != BASE_TEMPLATE and PAGE_TITLE_BLOCK.search(text) and H1.search(text)
        ]
        self.assertEqual(
            offenders,
            [],
            "These templates set the header title and also render an <h1>, so the "
            "title shows twice. Drop the <h1> or leave the header block alone.",
        )

    def test_the_check_sees_a_duplicate(self):
        broken = '{% block page_title %}{% trans "Inquiries" %}{% endblock %}\n<h1>x</h1>'
        self.assertTrue(PAGE_TITLE_BLOCK.search(broken) and H1.search(broken))


class HeaderIsSetTheSameWayTests(SimpleTestCase):
    """``base.html`` falls back to the practice's own icon, name and subtitle. A page that
    sets only some of the three block shows a mix: its title under the default
    hospital icon, or under "Practice management". So a page sets all three, and keeps
    the icon in ``page_icon`` (shown beside the logo, or instead of it) rather than as
    an emoji at the start of the title."""

    def test_a_page_with_a_header_title_sets_icon_and_subtitle(self):
        missing = []
        for name, text in _templates():
            if name == BASE_TEMPLATE or not PAGE_TITLE_BLOCK.search(text):
                continue
            for block, pattern in (
                ("page_icon", PAGE_ICON_BLOCK),
                ("page_subtitle", PAGE_SUBTITLE_BLOCK),
            ):
                if not pattern.search(text):
                    missing.append(f"{name}: no {block}")
        self.assertEqual(missing, [], "Set page_icon, page_title and page_subtitle together.")

    def test_the_icon_is_not_part_of_the_title(self):
        offenders = []
        for name, text in _templates():
            match = PAGE_TITLE_TEXT.search(text) if name != BASE_TEMPLATE else None
            if match and re.match(r"\s*[^\x00-\x7f]", match.group(1)):
                offenders.append(name)
        self.assertEqual(offenders, [], "Move the emoji from the page_title block into page_icon.")

    def test_an_icon_always_comes_with_a_title(self):
        orphans = [
            name
            for name, text in _templates()
            if name != BASE_TEMPLATE
            and PAGE_ICON_BLOCK.search(text)
            and not PAGE_TITLE_BLOCK.search(text)
        ]
        self.assertEqual(orphans, [], "These set page_icon but no page_title.")


class PostFormsCarryCsrfTokenTests(SimpleTestCase):
    """The test client does not enforce CSRF, so a form without a token passes the suite
    and answers 403 in a browser."""

    def test_every_post_form_has_a_csrf_token(self):
        offenders = []
        for name, text in _templates():
            for attrs, body in FORM.findall(text):
                if POST_METHOD.search(attrs) and "csrf_token" not in body:
                    offenders.append(f"{name}: <form {' '.join(attrs.split())[:60]}>")
        self.assertEqual(
            offenders, [], "These POST forms carry no {% csrf_token %}; the browser gets a 403."
        )

    def test_the_check_sees_a_form_without_a_token(self):
        text = '<form method="post" action="/x/"><button>Go</button></form>'
        ((attrs, body),) = FORM.findall(text)
        self.assertTrue(POST_METHOD.search(attrs) and "csrf_token" not in body)


class FullPagesSetATabTitleTests(SimpleTestCase):
    """A page that extends ``base.html`` without ``{% block title %}`` gets the generic
    tab title, so several open tabs of the app look the same.

    Templates starting with an underscore are shared bases whose children set the title.
    """

    def test_every_full_page_has_a_title_block(self):
        offenders = [
            name
            for name, text in _templates()
            if EXTENDS_BASE.search(text)
            and not Path(name).name.startswith("_")
            and not TITLE_BLOCK.search(text)
        ]
        self.assertEqual(offenders, [], "These pages set no {% block title %}.")


URL_NAME = re.compile(r"""{%\s*url\s+['"]([^'"]+)['"]""")
FORM_CLASS = re.compile(r"""class=["']([^"']+)["']""")


def _form_key(attrs):
    """A short name for a form: the URL name of its action, else its first class."""
    url = URL_NAME.search(attrs)
    if url:
        return url.group(1)
    cls = FORM_CLASS.search(attrs)
    return cls.group(1).split()[0] if cls else "form"


class LongTextFormsKeepDraftsTests(SimpleTestCase):
    """A form with a textarea loses what was typed on an accidental back or reload
    (M-PAT-06) unless it carries ``data-draft-guard``. Short inline fields are listed in
    ``DRAFT_GUARD_EXEMPT``."""

    def test_forms_with_a_textarea_opt_in_or_are_listed(self):
        unguarded = set()
        for name, text in _templates():
            for attrs, body in FORM.findall(text):
                if "<textarea" in body and "data-draft-guard" not in attrs:
                    unguarded.add(f"{name}::{_form_key(attrs)}")
        self.assertEqual(
            sorted(unguarded - DRAFT_GUARD_EXEMPT),
            [],
            "These forms have a textarea but no data-draft-guard (see M-PAT-06: the guard "
            "attributes and the three data-draft-* labels, plus a unique form id).",
        )
        self.assertEqual(
            sorted(DRAFT_GUARD_EXEMPT - unguarded),
            [],
            "These entries are stale: the form now carries the guard or is gone. "
            "Remove them from DRAFT_GUARD_EXEMPT.",
        )


class SafeFilterAllowlistTests(SimpleTestCase):
    """``|safe`` switches escaping off. Keep every use on the list, with its reason."""

    def test_safe_filter_only_where_listed(self):
        found = {}
        for name, text in _templates():
            count = len(SAFE_FILTER.findall(text))
            if count:
                found[name] = count
        self.assertEqual(
            found,
            SAFE_FILTER_ALLOWED,
            "|safe is allowed only where SAFE_FILTER_ALLOWED lists it. Escape the value "
            "or build the markup with format_html in Python; shrink the list, never grow it.",
        )
