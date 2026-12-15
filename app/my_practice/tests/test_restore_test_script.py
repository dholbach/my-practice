"""Tests for scripts/restore_test.py (`./dev.py restore-test`).

The full run needs Docker; these cover what it decides on its own: which
backup it picks, what counts as a failure, and that the stack holding a copy of
the data is removed when a step fails.
"""

import contextlib
import importlib.util
import io
import os
import subprocess
import tarfile
import tempfile
from pathlib import Path
from unittest import mock

from django.test import SimpleTestCase

from .test_release_guardrails import REPO_ROOT


def _load_script():
    spec = importlib.util.spec_from_file_location(
        "restore_test_under_test", REPO_ROOT / "scripts" / "restore_test.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ScriptFixture(SimpleTestCase):
    def setUp(self):
        self.script = _load_script()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def _touch(self, name, content=b"x"):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return str(path)


class FindBackupTests(ScriptFixture):
    def test_newest_database_backup_with_its_own_media(self):
        self._touch("db_backup_20260101_000000.sql.gz")
        self._touch("media_backup_20260101_000000.tar.gz")
        newest = self._touch("db_backup_20260102_000000.sql.gz.gpg")
        media = self._touch("media_backup_20260102_000000.tar.gz.gpg")
        # A newer media archive without a dump must not be paired with it.
        self._touch("media_backup_20260103_000000.tar.gz")

        self.assertEqual(self.script.find_backup(self.root), (newest, media))

    def test_empty_marker_means_no_media(self):
        db = self._touch("db_backup_20260101_000000.sql.gz")
        self._touch("media_backup_20260101_000000.empty")

        self.assertEqual(self.script.find_backup(self.root), (db, None))

    def test_incomplete_or_missing_backups_fail(self):
        error = self.script.prod.BackupError
        with self.assertRaisesMessage(error, "No database backup"):
            self.script.find_backup(self.root)
        self._touch("db_backup_20260101_000000.sql.gz")
        with self.assertRaisesMessage(error, "No media backup belongs to"):
            self.script.find_backup(self.root)
        with self.assertRaisesMessage(error, "Not a database backup"):
            self.script.find_backup(self.root, self._touch("notes.txt"))


class VerdictTests(ScriptFixture):
    def test_media_is_compared_by_checksum(self):
        self._touch("src/media/same.pdf", b"same")
        self._touch("src/media/changed.pdf", b"old")
        self._touch("src/media/deleted.pdf", b"gone")
        archive = self.root / "media.tar.gz"
        with tarfile.open(archive, "w:gz") as tar:
            tar.add(self.root / "src" / "media", arcname="media")
        self._touch("live/same.pdf", b"same")
        self._touch("live/changed.pdf", b"new")
        self._touch("live/added.pdf", b"added")

        self.assertEqual(
            self.script.compare_media(archive, self.root / "live"),
            {"identical": 1, "different": 1, "gone_live": 1, "new_live": 1},
        )

    def test_a_file_is_lost_only_if_it_is_still_live(self):
        self._touch("live/kept.pdf")

        self.assertEqual(
            self.script.split_missing(["kept.pdf", "never.pdf"], self.root / "live"),
            (["kept.pdf"], ["never.pdf"]),
        )
        # Nothing to compare with: do not excuse anything.
        self.assertEqual(self.script.split_missing(["a.pdf"], None), (["a.pdf"], []))

    def test_only_a_table_emptied_by_the_restore_fails(self):
        restored = {"clients": 0, "invoices": 3, "session logs": 0}
        live = {"clients": 5, "invoices": 4, "session logs": 0}

        self.assertEqual(self.script.empty_tables(restored, live), ["clients"])

    def test_live_database_is_asked_read_only(self):
        done = subprocess.CompletedProcess([], 0, stdout="clients|2\ninvoices|3\n")
        with mock.patch.object(self.script.subprocess, "run", return_value=done) as run:
            counts = self.script.count_rows(["docker", "compose"], "u", "d")

        self.assertEqual(counts, {"clients": 2, "invoices": 3})
        self.assertIn("PGOPTIONS=-c default_transaction_read_only=on", run.call_args.args[0])


class RunTests(ScriptFixture):
    def _run(self, restore_error):
        """run() with Docker faked out; returns every command it would have run."""
        commands = []

        def fake_run(cmd, **_kwargs):
            commands.append(cmd)
            return subprocess.CompletedProcess(cmd, 0)

        script = self.script
        with (
            mock.patch.object(script.subprocess, "run", side_effect=fake_run),
            mock.patch.object(script.prod, "_setting", return_value="value"),
            mock.patch.object(script.prod, "_verify_restorable_dump"),
            mock.patch.object(script.prod, "_restore_database", side_effect=restore_error),
            mock.patch.object(script, "_decrypt", side_effect=lambda path, *_: path),
            mock.patch.dict(os.environ),
            contextlib.redirect_stdout(io.StringIO()),
            self.assertRaises(type(restore_error)),
        ):
            script.run(self._touch("db.sql.gz"), None, offline=False)
        return commands

    def test_stack_is_removed_when_a_step_fails_or_is_interrupted(self):
        for error in (self.script.prod.BackupError("boom"), KeyboardInterrupt()):
            with self.subTest(error=type(error).__name__):
                commands = self._run(error)

                self.assertEqual(commands[-1][-3:], ["down", "-v", "--remove-orphans"])
                # Every command names the throwaway project and its file.
                for command in commands:
                    self.assertEqual(command[2:4], ["-p", "my-practice-restore-test"])
                    self.assertEqual(command[5], str(self.script.COMPOSE_FILE))

    def test_throwaway_stack_keeps_the_data_off_disk_and_the_network(self):
        compose = self.script.COMPOSE_FILE.read_text()

        self.assertIn("internal: true", compose)
        self.assertIn("- /var/lib/postgresql\n", compose)
        self.assertIn("- /app/media:mode=1777", compose)
        self.assertIn("- ./app:/app:ro", compose)
        self.assertNotIn("ports:", compose)
        self.assertNotIn("\nvolumes:", compose)
