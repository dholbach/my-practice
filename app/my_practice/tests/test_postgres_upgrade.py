"""The PostgreSQL 17 -> 18 move must not start an empty database beside the old data (#768).

Postgres 18 cannot open a 17 data directory and keeps its data below
``/var/lib/postgresql``, so the compose files use a new volume. A stack started over
an install that still has the old volume would come up healthy with no data in it.

What it cannot see: whether Docker really labels the volumes the way the check asks.
``./dev.py smoke`` and the migration steps in docs/operations/RELEASE.md cover that.
"""

import contextlib
import io
import re
from unittest import mock

from django.test import SimpleTestCase

from .test_prod_network import _load_prod
from .test_release_guardrails import REPO_ROOT as REPO

IMAGE = re.compile(r"image:\s*(postgres:\S+)")
FILES = (
    "docker-compose.yml",
    "docker-compose.prod.yml",
    "docker-compose.smoke.yml",
    ".github/workflows/ci.yml",
)


class PostgresPinTests(SimpleTestCase):
    def test_every_file_runs_the_same_postgres_image(self):
        images = {name: IMAGE.findall((REPO / name).read_text()) for name in FILES}
        self.assertTrue(all(len(found) == 1 for found in images.values()), images)
        self.assertEqual(len({found[0] for found in images.values()}), 1, images)
        self.assertTrue(images[FILES[0]][0].startswith("postgres:18-"), images)

    def test_data_volume_is_mounted_where_postgres_18_expects_it(self):
        for name in ("docker-compose.yml", "docker-compose.prod.yml"):
            text = (REPO / name).read_text()
            self.assertIn("postgres18_data:/var/lib/postgresql\n", text, name)
            self.assertNotIn("/var/lib/postgresql/data", text, name)


class MigrationGuardTests(SimpleTestCase):
    def setUp(self):
        self.prod = _load_prod()

    def _guard(self, existing, args=()):
        err = io.StringIO()
        with (
            mock.patch.object(
                self.prod, "_compose_volume_exists", side_effect=existing.__contains__
            ),
            contextlib.redirect_stderr(err),
        ):
            return self.prod._require_postgres_migration_done(
                "./prod.py", list(args)
            ), err.getvalue()

    def test_old_volume_alone_blocks_the_start(self):
        blocked, message = self._guard({"postgres_data"})
        self.assertEqual(blocked.returncode, 1)
        self.assertIn("EMPTY database", message)
        self.assertIn("--migrate-postgres", message)

    def test_flag_lets_the_empty_database_start(self):
        self.assertIsNone(self._guard({"postgres_data"}, ["--migrate-postgres"])[0])

    def test_new_volume_means_it_was_done(self):
        self.assertIsNone(self._guard({"postgres_data", "postgres18_data"})[0])

    def test_first_install_is_not_blocked(self):
        self.assertIsNone(self._guard(set())[0])
