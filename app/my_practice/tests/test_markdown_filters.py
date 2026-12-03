"""The markdown filter keeps links that are plainly safe and nothing else."""

from django.test import SimpleTestCase

from ..templatetags.markdown_filters import render_markdown


class SafeLinkTests(SimpleTestCase):
    def test_ordinary_links_survive(self):
        for target in (
            "https://example.org/x",
            "http://example.org",
            "mailto:a@example.org",
            "/clients/1/",
            "#top",
        ):
            with self.subTest(target=target):
                self.assertIn(f'href="{target}"', str(render_markdown(f"[x]({target})")))

    def test_script_schemes_are_dropped_whatever_the_spelling(self):
        for target in (
            "javascript:alert(1)",
            "JaVaScRiPt:alert(1)",
            "java\tscript:alert(1)",
            "java\nscript:alert(1)",
            "\x01javascript:alert(1)",
            "data:text/html;base64,PHNjcmlwdD4=",
            "vbscript:msgbox(1)",
            "//evil.example",
        ):
            with self.subTest(target=target):
                html = str(render_markdown(f'<a href="{target}">x</a>'))
                self.assertNotIn("href", html)

    def test_markup_other_than_the_allowed_tags_is_still_removed(self):
        html = str(render_markdown("<img src=x onerror=alert(1)><script>alert(1)</script>**ok**"))
        self.assertNotIn("<img", html)
        self.assertNotIn("<script", html)
        self.assertIn("<strong>ok</strong>", html)
