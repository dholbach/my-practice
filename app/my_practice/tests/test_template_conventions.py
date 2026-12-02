"""Guardrails for what every template is expected to do.

Each check reads the templates as text, so it cannot see markup added by an included
template or built in a view. All of them guard something the Django test client does
not exercise: it skips CSRF, never renders a browser tab title and does not look at
how a page reads.

- the header title is not repeated by an ``<h1>`` in the content,
- every POST form carries ``{% csrf_token %}`` (the client skips CSRF, so a missing
  token only fails in a browser),
- every full page sets a tab title,
- ``|safe`` appears only where listed, with the reason.
"""

import re
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

TEMPLATES_DIR = Path(settings.BASE_DIR) / "templates"

PAGE_TITLE_BLOCK = re.compile(r"{%\s*block page_title\s*%}")
TITLE_BLOCK = re.compile(r"{%\s*block title\s*%}")
H1 = re.compile(r"<h1\b", re.IGNORECASE)
FORM = re.compile(r"<form\b([^>]*)>(.*?)</form>", re.IGNORECASE | re.DOTALL)
POST_METHOD = re.compile(r"""method=["']?post""", re.IGNORECASE)
EXTENDS_BASE = re.compile(r"{%\s*extends\s+['\"]base\.html['\"]\s*%}")
SAFE_FILTER = re.compile(r"\|\s*safe\b")

# base.html defines these blocks and draws the header's own <h1>.
BASE_TEMPLATE = "base.html"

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
