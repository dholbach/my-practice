"""Guardrails for the two things that are only wrong once it is too late.

Both failure modes here are invisible in review — the diff looks complete, the
suite is green, and the damage lands at deploy time or in a published release.

1. A model field edited without its migration. Nothing in the test suite needs
   the migration to exist: tests build their schema from the models, so they
   pass. The mismatch only surfaces as a failed `migrate` against the real
   database, after the image has shipped.

2. The three version strings drifting apart. docs/operations/RELEASE.md says
   they must match and the release checklist says to bump all three, but the
   only thing enforcing it was remembering to. A `prod.py` that reports one
   version while docker-compose.prod.yml pulls another is exactly the state in
   which `./prod.py update` does something surprising.

3. Static files that only the production storage rejects. The suite and the
   dev stack run with DEBUG=True and plain StaticFilesStorage; the image runs
   `collectstatic` through WhiteNoise's manifest storage, which follows every
   url()/sourceMappingURL reference and aborts on a missing target. v0.8.0
   shipped a vendored chart.umd.min.js pointing at a .map that was never
   vendored, and the container could not start.
"""

import os
import re
import tempfile
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase, override_settings

from my_practice.version import VERSION

# CI runs from the checkout, where the repo root is BASE_DIR's parent. The dev
# container mounts only ./app there, so docker-compose.yml mounts the whole
# repo read-only at $MY_PRACTICE_REPO_ROOT instead.
REPO_ROOT = Path(os.environ.get("MY_PRACTICE_REPO_ROOT") or Path(settings.BASE_DIR).parent)


class MigrationDriftTests(TestCase):
    """`makemigrations --check` must have nothing left to generate."""

    def test_no_missing_migrations(self):
        try:
            call_command("makemigrations", "--check", "--dry-run", verbosity=0)
        except SystemExit:
            self.fail(
                "Model changes have no matching migration.\n"
                "  Generate it with: ./dev.py makemigrations\n"
                "  The suite builds its schema from the models, so it stays green "
                "either way — this only breaks when `migrate` runs for real."
            )


class ProductionCollectstaticTests(SimpleTestCase):
    """`collectstatic` as the image runs it must succeed."""

    def test_collectstatic_with_production_storage(self):
        with tempfile.TemporaryDirectory() as static_root:
            storages = {
                **settings.STORAGES,
                "staticfiles": {
                    "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"
                },
            }
            with override_settings(STATIC_ROOT=static_root, STORAGES=storages):
                # Same flags as the command in docker-compose.prod.yml.
                call_command(
                    "collectstatic",
                    "--noinput",
                    "--ignore",
                    "tailwind.css",
                    "--ignore",
                    "*.test.js",
                    "--ignore",
                    "test_*.js",
                    verbosity=0,
                )
            self.assertEqual(
                [
                    p.name
                    for pattern in ("*.test.js", "test_*.js")
                    for p in Path(static_root).rglob(pattern)
                ],
                [],
                "Jest files must not be served from /static/.",
            )

    def test_every_compose_file_skips_the_test_files(self):
        for name in ("docker-compose.yml", "docker-compose.prod.yml", "docker-compose.smoke.yml"):
            text = (REPO_ROOT / name).read_text(encoding="utf-8")
            self.assertIn(
                '--ignore "*.test.js" --ignore "test_*.js"', text, f"{name} would ship test files"
            )


class VersionConsistencyTests(SimpleTestCase):
    """app/my_practice/version.py, prod.py and docker-compose.prod.yml agree."""

    def _read(self, relative_path, pattern, description):
        path = REPO_ROOT / relative_path
        self.assertTrue(path.is_file(), f"{relative_path} is missing")
        match = re.search(pattern, path.read_text(encoding="utf-8"), re.MULTILINE)
        self.assertIsNotNone(
            match,
            f"Could not find {description} in {relative_path}. If the file moved or "
            f"the line was reworded, update the pattern in this test — do not delete it.",
        )
        return match.group(1)

    def test_version_strings_match(self):
        prod_version = self._read(
            "prod.py",
            r'^VERSION = "([^"]+)"',
            "the VERSION assignment",
        )
        # Every service running the app image, not just the first one in the file.
        image_versions = re.findall(
            r"^\s*image:\s*ghcr\.io/dholbach/my-practice:(\S+)",
            (REPO_ROOT / "docker-compose.prod.yml").read_text(),
            re.MULTILINE,
        )
        self.assertTrue(image_versions, "no app image tag in docker-compose.prod.yml")

        self.assertEqual(
            VERSION,
            prod_version,
            "app/my_practice/version.py and prod.py disagree about the version. "
            "The release checklist bumps all three together — see "
            "docs/operations/RELEASE.md.",
        )
        self.assertEqual(
            {VERSION},
            set(image_versions),
            "app/my_practice/version.py and docker-compose.prod.yml disagree about "
            "the version. The release checklist bumps all three together — see "
            "docs/operations/RELEASE.md.",
        )

    def test_version_is_tag_shaped(self):
        """`./prod.py update` matches this against GitHub release tags."""
        self.assertRegex(
            VERSION,
            r"^v\d+\.\d+\.\d+$",
            "VERSION must look like a release tag (vX.Y.Z) — it is compared "
            "directly against tag_name from the GitHub releases API.",
        )


# getenv("X") / environ.get("X") / environ["X"] in app code.
ENV_READ = re.compile(r"""(?:getenv|environ\.get|environ\[)\(?\s*["']([A-Z][A-Z0-9_]+)["']""")
# Read by the app but set by the dev/test harness, not by an operator.
NOT_OPERATOR_SETTINGS = {"MY_PRACTICE_REPO_ROOT"}


def _env_vars_read_by_app() -> set[str]:
    app = REPO_ROOT / "app"
    names = set()
    for path in [*(app / "config").glob("*.py"), *(app / "my_practice").rglob("*.py")]:
        if "tests" in path.parts:
            continue
        names.update(ENV_READ.findall(path.read_text()))
    return names - NOT_OPERATOR_SETTINGS


def _compose_django_environment(name: str) -> set[str]:
    source = (REPO_ROOT / name).read_text()
    # The django service: from its key to the next two-space-indented key.
    block = re.search(r"^  django:\n(.*?)(?=^  \S|\Z)", source, re.M | re.S).group(1)
    return set(re.findall(r"^\s+- ([A-Z][A-Z0-9_]+)=", block, re.M))


class EnvironmentSettingsTests(SimpleTestCase):
    """Every setting the app reads from the environment is documented and reaches it.

    A variable missing from .env.example is undocumented (prod.py setup points
    self-hosters there); one missing from docker-compose.prod.yml's environment
    list never reaches the container, so setting it in .env silently does nothing.
    UPDATE_CHECK_DISABLED shipped that way.
    """

    def test_documented_in_env_example(self):
        example = (REPO_ROOT / ".env.example").read_text()
        documented = set(re.findall(r"^#?\s*([A-Z][A-Z0-9_]+)=", example, re.M))
        self.assertEqual(sorted(_env_vars_read_by_app() - documented), [])

    def test_passed_to_the_production_container(self):
        passed = _compose_django_environment("docker-compose.prod.yml")
        self.assertEqual(sorted(_env_vars_read_by_app() - passed), [])
