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
    "docker-compose.restore-test.yml",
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


class PostgresPrivilegeTests(SimpleTestCase):
    """The database container keeps only what its entrypoint needs to hand over PGDATA."""

    def test_every_compose_file_drops_all_capabilities_and_blocks_escalation(self):
        for name in ("docker-compose.yml", "docker-compose.prod.yml", "docker-compose.smoke.yml"):
            text = (REPO / name).read_text()
            start = text.index("\n  postgres:\n")
            block = text[start : text.index("\n\n", start + 1)]
            with self.subTest(file=name):
                self.assertIn("cap_drop:\n      - ALL", block)
                self.assertIn("no-new-privileges:true", block)
                for cap in ("CHOWN", "DAC_READ_SEARCH", "FOWNER", "SETGID", "SETUID"):
                    self.assertIn(f"- {cap}", block)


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

    def test_setup_is_blocked_before_it_pulls_or_starts(self):
        with (
            mock.patch.object(self.prod, "_check_docker"),
            mock.patch.object(self.prod, "_require_no_foreign_containers"),
            mock.patch.object(self.prod, "_ensure_compose_file"),
            mock.patch.object(
                self.prod, "_compose_volume_exists", side_effect={"postgres_data"}.__contains__
            ),
            mock.patch.object(self.prod.subprocess, "run", side_effect=AssertionError("ran")),
            mock.patch.object(self.prod, "_start_stack", side_effect=AssertionError("started")),
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            result = self.prod.cmd_setup(["--yes"])

        self.assertEqual(result.returncode, 1)

    def test_first_install_is_not_blocked(self):
        self.assertIsNone(self._guard(set())[0])


class RestoreLatestTests(SimpleTestCase):
    def test_latest_picks_the_newest_database_backup_only(self):
        import tempfile
        from pathlib import Path

        prod = _load_prod()
        with tempfile.TemporaryDirectory() as tmp:
            for name in (
                "db_backup_20261202_053315.sql.gz.gpg",
                "db_backup_20261203_100244.sql.gz.gpg",
                "media_backup_20261203_100244.tar.gz.gpg",
            ):
                (Path(tmp) / name).touch()
            with mock.patch.object(prod, "_backup_dir", return_value=tmp):
                db_file, media_file = prod._restore_files(prod._restore_args(["--latest"]))
                self.assertEqual(Path(db_file).name, "db_backup_20261203_100244.sql.gz.gpg")
                self.assertIsNone(media_file)

    def test_latest_with_no_backups_is_no_files(self):
        import tempfile

        prod = _load_prod()
        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch.object(prod, "_backup_dir", return_value=tmp),
        ):
            self.assertIsNone(prod._restore_files(prod._restore_args(["--latest"])))
