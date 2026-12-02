"""Guardrail: a page that names itself in the header does not name itself again.

``base.html`` draws the header from the ``page_icon`` / ``page_title`` /
``page_subtitle`` blocks. A template that sets ``page_title`` and then opens its
content with an ``<h1>`` shows the title twice (the inquiry list did, and the README
screenshot carried it). Either use the header and drop the heading, or leave the
header at the practice name and keep the heading.

The test reads the templates as text, so it cannot see a heading added by an
included template or built in a view.
"""

import re
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

TEMPLATES_DIR = Path(settings.BASE_DIR) / "templates"

PAGE_TITLE_BLOCK = re.compile(r"{%\s*block page_title\s*%}")
H1 = re.compile(r"<h1\b", re.IGNORECASE)

# base.html defines the block and draws the header's own <h1>.
EXEMPT = {"base.html"}


class PageTitleNotRepeatedTests(SimpleTestCase):
    def test_no_template_sets_the_header_title_and_a_content_h1(self):
        offenders = []
        for path in sorted(TEMPLATES_DIR.rglob("*.html")):
            name = path.relative_to(TEMPLATES_DIR).as_posix()
            if name in EXEMPT:
                continue
            text = path.read_text(encoding="utf-8")
            if PAGE_TITLE_BLOCK.search(text) and H1.search(text):
                offenders.append(name)
        self.assertEqual(
            offenders,
            [],
            "These templates set the header title and also render an <h1>, so the "
            "title shows twice. Drop the <h1> or leave the header block alone.",
        )

    def test_the_check_sees_a_duplicate(self):
        """The patterns match the markup the inquiry list used to have."""
        broken = '{% block page_title %}{% trans "Inquiries" %}{% endblock %}\n<h1>📬 x</h1>'
        self.assertTrue(PAGE_TITLE_BLOCK.search(broken) and H1.search(broken))
