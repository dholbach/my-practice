"""Tests for `prod.py backup` / `restore` (also behind scripts/backup.sh).

A backup that silently fails is found out on the day it is needed. These run
the real command against a fake `docker` that plays pg_dump, find and tar, so
every verification step is exercised without containers.
"""

import ast
import contextlib
import gzip
import io
import os
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.test import SimpleTestCase, override_settings
from django.urls import reverse

from .test_helpers import BaseTestCase
from .test_prod_network import _load_prod
from .test_release_guardrails import REPO_ROOT

FAKE_DOCKER = """#!{python}
import os, subprocess, sys
args = sys.argv[sys.argv.index("-T") + 2:]
mode = os.environ.get("FAKE_MODE", "ok")
media = os.environ["FAKE_MEDIA_PARENT"]
if args[0] == "pg_dump":
    if mode == "dump_fails":
        sys.exit(1)
    sys.stdout.write("CREATE TABLE t (id int);\\n" * 1000)
    if mode != "dump_truncated":
        sys.stdout.write("--\\n-- PostgreSQL database dump complete\\n--\\n")
elif args[0] == "find":
    for root, _dirs, files in os.walk(os.path.join(media, "media")):
        for name in files:
            print(os.path.join(root, name))
elif args[0] == "tar":
    exclude = ["--exclude=media/b.pdf"] if mode == "tar_short" else []
    sys.exit(subprocess.call(["tar", "czf", "-", *exclude, "-C", media, "media"]))
elif args[0] == "psql":
    with open(os.environ["FAKE_PSQL_OUT"], "wb") as out:
        out.write(" ".join(args).encode() + b"\\n")
        out.write(sys.stdin.buffer.read())
    sys.exit(1 if mode == "psql_fails" else 0)
elif args[0] == "python":
    with open(os.environ["FAKE_PSQL_OUT"] + ".migrate", "w") as out:
        out.write(" ".join(args))
    sys.exit(1 if mode == "migrate_fails" else 0)
elif args[0] == "sh":
    if mode == "media_fails":
        sys.exit(1)
    # The real script, aimed at a fake media directory.
    script = args[2].replace("/app/media", os.path.join(os.environ["FAKE_RESTORE_DIR"], "media"))
    sys.exit(subprocess.call(["sh", "-c", script]))
"""


class BackupFixture(SimpleTestCase):
    """A temp backup directory, media tree and fake docker; no tests of its own."""

    def setUp(self):
        self.prod = _load_prod()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.backup_dir = self.root / "backups"
        media = self.root / "app" / "media"
        media.mkdir(parents=True)
        (media / "a.pdf").write_bytes(b"%PDF a")
        (media / "b.pdf").write_bytes(b"%PDF b")

        docker = self.root / "docker"
        docker.write_text(FAKE_DOCKER.format(python=sys.executable))
        docker.chmod(docker.stat().st_mode | stat.S_IEXEC)
        self.compose = [str(docker), "compose", "-f", "unused.yml"]

        self.env = {"FAKE_MEDIA_PARENT": str(self.root / "app"), "FAKE_MODE": "ok"}
        self.old_env = {
            k: os.environ.get(k) for k in [*self.env, "FAKE_PSQL_OUT", "FAKE_RESTORE_DIR"]
        }
        os.environ.update(self.env)
        self.addCleanup(self._restore_env)

    def _restore_env(self):
        for key, value in self.old_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def _backup(self, mode="ok", passphrase_file=None):
        os.environ["FAKE_MODE"] = mode
        return self.prod.run_backup(self.compose, str(self.backup_dir), passphrase_file)

    def _restore(self, *files, mode="ok"):
        """Run `prod.py restore --yes` against the fake docker; media lands in root/restored.

        Returns (returncode, stderr). The passphrase comes from the test's own
        environment only, never from the developer's .env.
        """
        os.environ["FAKE_MODE"] = mode
        os.environ["FAKE_PSQL_OUT"] = str(self.root / "restored.sql")
        os.environ["FAKE_RESTORE_DIR"] = str(self.root / "restored")
        (self.root / "restored" / "media").mkdir(parents=True, exist_ok=True)
        passphrase = os.environ.get("BACKUP_PASSPHRASE_FILE")
        with (
            mock.patch.object(self.prod, "_compose_cmd", return_value=self.compose),
            mock.patch.object(self.prod, "_ensure_app_db_role"),
            mock.patch.object(self.prod, "_passphrase_file", return_value=passphrase),
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()) as err,
        ):
            result = self.prod.cmd_restore([*files, "--yes"])
        return result.returncode, err.getvalue()

    def _restore_raw(self, args, answer=None):
        """Run cmd_restore with exactly ``args`` (no --yes added); returns (returncode, out, err)."""
        os.environ["FAKE_PSQL_OUT"] = str(self.root / "restored.sql")
        os.environ["FAKE_RESTORE_DIR"] = str(self.root / "restored")
        out, err = io.StringIO(), io.StringIO()
        with (
            mock.patch.object(self.prod, "_compose_cmd", return_value=self.compose),
            mock.patch.object(self.prod, "_ensure_app_db_role"),
            mock.patch.object(self.prod, "_passphrase_file", return_value=None),
            mock.patch("builtins.input", return_value=answer),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
        ):
            result = self.prod.cmd_restore(args)
        return result.returncode, out.getvalue(), err.getvalue()

    def _listing(self):
        return sorted(p.name for p in self.backup_dir.iterdir()) if self.backup_dir.exists() else []


class MediaArchiveChecksTests(BackupFixture):
    """Both media checks read the archive through one helper, with one error."""

    def test_an_unreadable_archive_is_one_backup_error_for_both_checks(self):
        garbage = self.root / "garbage.tar.gz"
        garbage.write_bytes(b"not a tarball")
        for check in (
            lambda: self.prod._verify_media(str(garbage), 0),
            lambda: self.prod._verify_media_archive(str(garbage)),
        ):
            with self.assertRaisesMessage(self.prod.BackupError, "not a readable tar.gz"):
                check()

    def test_a_refused_entry_is_reported_as_itself(self):
        archive = self.root / "bad.tar.gz"
        with tarfile.open(archive, "w:gz") as tar:
            info = tarfile.TarInfo("other/x.pdf")
            tar.addfile(info, io.BytesIO(b""))
        with self.assertRaisesMessage(self.prod.BackupError, "unexpected entry: other/x.pdf"):
            self.prod._verify_media_archive(str(archive))

    def test_sha256_matches_hashlib_across_chunks(self):
        import hashlib

        data = os.urandom((1 << 20) + 17)  # more than one chunk
        path = self.root / "blob"
        path.write_bytes(data)
        self.assertEqual(self.prod._sha256(str(path)), hashlib.sha256(data).hexdigest())


class BackupRestoreArgumentsTests(BackupFixture):
    """restore and backup parse their arguments like any CLI: both --opt forms, no guessing."""

    def parse_error(self, parse, args):
        """The exit code argparse gives up with; stderr is swallowed."""
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
            parse(args)
        return caught.exception.code

    def test_compose_file_works_with_a_space_or_an_equals_sign(self):
        for parse in (self.prod._restore_args, self.prod._backup_args):
            for args in (["--compose-file", "/srv/a.yml"], ["--compose-file=/srv/a.yml"]):
                with self.subTest(parse=parse.__name__, args=args):
                    options = parse(
                        [*args, "db.sql.gz"] if parse is self.prod._restore_args else args
                    )
                    self.assertEqual(
                        self.prod._compose_cmd(options.compose_file)[-2:], ["-f", "/srv/a.yml"]
                    )

    def test_without_compose_file_the_default_stack_is_used(self):
        options = self.prod._restore_args(["db.sql.gz"])
        self.assertEqual(self.prod._compose_cmd(options.compose_file)[-1], self.prod.COMPOSE_FILE)

    def test_mistakes_stop_before_anything_runs(self):
        for args in (
            ["db.sql.gz", "--compose-file"],  # value missing
            ["--lates"],  # misspelled
            ["--comp", "/srv/a.yml", "db.sql.gz"],  # abbreviations are not guessed
            ["-y", "db.sql.gz"],  # a short flag that does not exist
            ["--latest", "db.sql.gz"],  # the newest backup, or this one?
            ["a.sql.gz", "b.tar.gz", "c"],  # one database and one media file at most
        ):
            with self.subTest(args=args):
                self.assertEqual(self.parse_error(self.prod._restore_args, args), 2)
        self.assertEqual(self.parse_error(self.prod._backup_args, ["--yes"]), 2)

    def test_a_file_that_starts_with_a_dash_goes_after_double_dash(self):
        options = self.prod._restore_args(["--yes", "--", "-odd.sql.gz"])
        self.assertEqual(self.prod._restore_files(options), ("-odd.sql.gz", None))

    def test_a_bad_restore_argument_touches_nothing(self):
        with (
            mock.patch.object(self.prod, "_restore_database") as restore_database,
            contextlib.redirect_stderr(io.StringIO()),
            self.assertRaises(SystemExit),
        ):
            self.prod.cmd_restore(["--compose-file=/srv/a.yml", "--lates", "--yes"])
        restore_database.assert_not_called()


class BackupCommandTests(BackupFixture):
    def test_successful_backup_writes_verified_private_archives(self):
        finals = self._backup()

        names = [Path(p).name for p in finals]
        self.assertTrue(names[0].startswith("db_backup_") and names[0].endswith(".sql.gz"))
        self.assertTrue(names[1].startswith("media_backup_") and names[1].endswith(".tar.gz"))
        with tarfile.open(finals[1]) as tar:
            self.assertEqual(
                sorted(m.name for m in tar if m.isfile()), ["media/a.pdf", "media/b.pdf"]
            )
        self.assertEqual(stat.S_IMODE(os.stat(finals[0]).st_mode), 0o600)
        self.assertEqual(self._listing(), sorted(names))  # no temp files left

    def test_backup_directory_is_owner_only(self):
        # A plaintext archive is protected only by its directory.
        self.backup_dir.mkdir(mode=0o755)
        os.chmod(self.backup_dir, 0o755)
        self._backup()
        self.assertEqual(stat.S_IMODE(os.stat(self.backup_dir).st_mode), 0o700)

    def test_failures_leave_nothing_that_looks_like_a_backup(self):
        for mode, message in [
            ("dump_fails", "pg_dump"),
            ("dump_truncated", "trailer missing"),
            ("tar_short", "holds 1 files, expected 2"),
        ]:
            with self.subTest(mode=mode):
                shutil.rmtree(self.backup_dir, ignore_errors=True)
                with self.assertRaisesMessage(self.prod.BackupError, message):
                    self._backup(mode)
                self.assertFalse([n for n in self._listing() if n.startswith("media_backup_")])
                if mode != "tar_short":
                    self.assertEqual(self._listing(), [])

    def test_failed_run_does_not_prune_old_backups(self):
        self.backup_dir.mkdir()
        old = self.backup_dir / "db_backup_20200101_000000.sql.gz"
        old.write_bytes(b"old")
        ancient = time.time() - 60 * 86400
        os.utime(old, (ancient, ancient))

        with self.assertRaises(self.prod.BackupError):
            self._backup("dump_fails")
        self.assertTrue(old.exists())

        self._backup()
        self.assertFalse(old.exists())

    @unittest.skipUnless(shutil.which("gpg"), "gpg not installed")
    def test_encrypted_backup_restores(self):
        gnupg_home = tempfile.TemporaryDirectory()
        self.addCleanup(gnupg_home.cleanup)
        os.environ["GNUPGHOME"] = gnupg_home.name
        self.addCleanup(os.environ.pop, "GNUPGHOME", None)
        passphrase = self.root / "passphrase"
        passphrase.write_text("correct horse battery staple\n")

        finals = self._backup(passphrase_file=str(passphrase))

        self.assertTrue(all(p.endswith(".gpg") for p in finals))
        self.assertFalse(Path(finals[0]).read_bytes().startswith(b"\x1f\x8b"))  # not plain gzip

        os.environ["BACKUP_PASSPHRASE_FILE"] = str(passphrase)
        self.addCleanup(os.environ.pop, "BACKUP_PASSPHRASE_FILE", None)
        self.assertEqual(self._restore(*finals), (0, ""))
        self.assertIn(b"database dump complete", (self.root / "restored.sql").read_bytes())
        self.assertEqual((self.root / "restored" / "media" / "a.pdf").read_bytes(), b"%PDF a")


class RestoreTests(BackupFixture):
    """Restore checks before it deletes, and fails as a whole."""

    def setUp(self):
        super().setUp()
        self.db, self.media = self._backup()
        self.current = self.root / "restored" / "media"
        self.current.mkdir(parents=True)
        (self.current / "current.pdf").write_bytes(b"%PDF current")

    def _bad_archive(self, name):
        path = self.root / "bad.tar.gz"
        with tarfile.open(path, "w:gz") as tar:
            info = tarfile.TarInfo(name)
            info.size = 1
            tar.addfile(info, io.BytesIO(b"x"))
        return str(path)

    def test_restore_is_one_transaction_and_signs_everyone_out(self):
        self.assertEqual(self._restore(self.db, self.media), (0, ""))
        psql = (self.root / "restored.sql").read_bytes()
        self.assertIn(b"--single-transaction", psql.splitlines()[0])
        self.assertTrue(psql.rstrip().endswith(b"TRUNCATE public.django_session;"))
        self.assertEqual(sorted(p.name for p in self.current.iterdir()), ["a.pdf", "b.pdf"])

    def test_restore_applies_the_migrations_an_older_backup_lacks(self):
        self.assertEqual(self._restore(self.db, self.media), (0, ""))
        migrate = (self.root / "restored.sql.migrate").read_text()
        self.assertEqual(migrate, "python manage.py migrate --noinput")

    def test_failed_migration_after_a_restore_is_a_warning_not_a_failure(self):
        code, err = self._restore(self.db, self.media, mode="migrate_fails")
        self.assertEqual(code, 0)
        self.assertIn("./prod.py manage migrate", err)

    def test_unreadable_media_archive_aborts_before_the_database(self):
        garbage = self.root / "garbage.tar.gz"
        garbage.write_bytes(b"not a tarball")
        code, err = self._restore(self.db, str(garbage))
        self.assertEqual(code, 1)
        self.assertIn("not a readable tar.gz", err)
        self.assertFalse((self.root / "restored.sql").exists())
        self.assertTrue((self.current / "current.pdf").exists())

    def test_entries_outside_media_are_refused(self):
        for name in [
            "../escape.pdf",
            "/etc/escape",
            "other/x.pdf",
            "media/../../x",
            "media/.restore/x",
        ]:
            with self.subTest(name=name):
                code, err = self._restore(self.db, self._bad_archive(name))
                self.assertEqual(code, 1)
                self.assertIn("unexpected entry", err)
                self.assertFalse((self.root / "restored.sql").exists())

    def test_failed_database_restore_leaves_media_alone(self):
        code, err = self._restore(self.db, self.media, mode="psql_fails")
        self.assertEqual(code, 1)
        self.assertIn("the database is unchanged", err)
        self.assertEqual([p.name for p in self.current.iterdir()], ["current.pdf"])

    def test_an_archive_with_no_media_directory_does_not_wipe_the_current_media(self):
        # A malformed archive whose only entry is a file called "media" passes
        # the member check but holds no media/ directory to restore. The script
        # must abort before deleting anything, not wipe the current media and
        # report success.
        code, err = self._restore(self.db, self._bad_archive("media"))
        self.assertEqual(code, 1)
        self.assertIn("unchanged", err)
        self.assertTrue((self.current / "current.pdf").exists())

    def test_a_valid_archive_with_an_empty_media_directory_restores_to_empty(self):
        # The guard against the above must still accept a genuine backup of an
        # empty media directory (a practice with no uploads).
        path = self.root / "empty.tar.gz"
        with tarfile.open(path, "w:gz") as tar:
            info = tarfile.TarInfo("media")
            info.type = tarfile.DIRTYPE
            info.mode = 0o755  # as a real `tar czf` of the media directory records it
            tar.addfile(info)
        code, err = self._restore(self.db, str(path))
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(list(self.current.iterdir()), [])


class RestoreGuardTests(BackupFixture):
    """What cmd_restore refuses or skips before it touches any data."""

    def setUp(self):
        super().setUp()
        self.db, self.media = self._backup()
        self.current = self.root / "restored" / "media"
        self.current.mkdir(parents=True)
        (self.current / "current.pdf").write_bytes(b"%PDF current")

    def _nothing_touched(self):
        self.assertFalse((self.root / "restored.sql").exists())
        self.assertEqual([p.name for p in self.current.iterdir()], ["current.pdf"])

    def test_without_files_it_prints_usage_and_fails(self):
        with mock.patch.object(self.prod, "_backup_dir", return_value="/data/backups"):
            code, out, _err = self._restore_raw([])
        self.assertEqual(code, 1)
        self.assertIn("Usage: ./prod.py restore", out)
        self.assertIn("/data/backups", out)

    def test_a_compose_file_value_is_not_taken_for_a_backup(self):
        code, out, _err = self._restore_raw(["--compose-file", "other.yml"])
        self.assertEqual(code, 1)
        self.assertIn("Usage", out)

    def test_missing_file_is_named_and_nothing_runs(self):
        code, _out, err = self._restore_raw([self.db, str(self.root / "nope.tar.gz"), "--yes"])
        self.assertEqual(code, 1)
        self.assertIn("nope.tar.gz", err)
        self._nothing_touched()

    def test_anything_but_yes_cancels_with_exit_zero(self):
        for answer in ["", "y", "no", "YES please"]:
            with self.subTest(answer=answer):
                code, out, _err = self._restore_raw([self.db, self.media], answer=answer)
                self.assertEqual(code, 0)
                self.assertIn("Restore cancelled", out)
                self._nothing_touched()

    def test_typing_yes_goes_ahead(self):
        code, _out, err = self._restore_raw([self.db, self.media], answer=" yes ")
        self.assertEqual((code, err), (0, ""))
        self.assertTrue((self.root / "restored.sql").exists())

    def test_truncated_dump_is_refused_before_psql_runs(self):
        truncated = self.root / "db_backup_truncated.sql.gz"
        with gzip.open(truncated, "wb") as dump:
            dump.write(b"CREATE TABLE t (id int);\n" * 1000)
        code, _out, err = self._restore_raw([str(truncated), "--yes"])
        self.assertEqual(code, 1)
        self.assertIn("pg_dump trailer missing", err)
        self._nothing_touched()

    def _dump(self, body: str) -> str:
        path = self.root / "db_backup_crafted.sql.gz"
        with gzip.open(path, "wb") as dump:
            dump.write(body.encode())
            dump.write(b"--\n-- PostgreSQL database dump complete\n--\n")
        return str(path)

    def test_psql_commands_in_a_dump_are_refused_before_psql_runs(self):
        """psql runs backslash commands from its input, and the database container
        trusts local connections, so `\\!` or `\\c - <superuser>` in a dump would get
        around the unprivileged restore role. Only SQL may reach psql."""
        for body in [
            "\\! id > /tmp/x\n",
            "\\c - my_practice\nCOPY (SELECT 1) TO PROGRAM 'id';\n",
            "SELECT 1; \\! id\n",
            "  \\connect my_practice my_practice\n",
            # COPY inside a string literal starts no COPY data block in psql
            "SELECT '\nCOPY public.t (id) FROM stdin;\n';\n\\! id\n",
            # A COPY that does not end its line is not one pg_dump writes
            "COPY public.t (id) FROM stdin; \\! id\n1\n\\.\n",
            # An unbalanced paren means the ; is inside the statement, so psql
            # never runs the COPY and the backslash command still executes.
            "SELECT (1;\nCOPY public.t (id) FROM stdin;\n\\! id\n\\.\n);\n",
            # A BEGIN ATOMIC body swallows its semicolons, so the COPY is part
            # of the function and the backslash command runs after it.
            "CREATE FUNCTION f() RETURNS int LANGUAGE sql BEGIN ATOMIC\n"
            "SELECT 1;\nCOPY public.t (id) FROM stdin;\n\\! id\n\\.\nEND;\n",
            # standard_conforming_strings = off makes \\ an escape in a plain
            # string, so the string closes early and the backslash command runs.
            "SET standard_conforming_strings = off;\nSELECT '\\'' ;\n\\! id\n';\n",
            # A non-ASCII identifier byte before $a$ is part of the identifier,
            # not a dollar-quote, so the backslash command is not quoted away.
            "SELECT 1 AS \u00e9$a$;\n\\! id\n$a$;\n",
        ]:
            with self.subTest(body=body):
                code, _out, err = self._restore_raw([self._dump(body), "--yes"])
                self.assertEqual(code, 1)
                self.assertIn("psql command", err)
                self._nothing_touched()

    def test_what_pg_dump_writes_is_accepted(self):
        body = (
            "\\restrict 4ZqF2pdY0bQm\n"
            "SET standard_conforming_strings = on;\n"
            "CREATE FUNCTION f() RETURNS text AS $body$\n\\ inside a function body\n$body$;\n"
            "CREATE FUNCTION g() RETURNS int LANGUAGE sql BEGIN ATOMIC\n"
            "  SELECT 1;\n  SELECT 2;\nEND;\n"
            "SELECT E'it\\'s \\\\ fine', 'plain \\ backslash', \"col\\name\";\n"
            "/* a comment \\ with a backslash */ SELECT 1; -- and \\ here\n"
            "COPY public.t (id, note) FROM stdin;\n"
            "1\t\\N\n"
            "2\tline with \\\\ backslash\n"
            "\\.\n"
            "\\unrestrict 4ZqF2pdY0bQm\n"
        )
        code, _out, err = self._restore_raw([self._dump(body), "--yes"])
        self.assertEqual((code, err), (0, ""))

    def test_database_only_restore_leaves_media_alone(self):
        code, out, _err = self._restore_raw([self.db, "--yes"])
        self.assertEqual(code, 0)
        self.assertNotIn("Media restored", out)
        self.assertEqual([p.name for p in self.current.iterdir()], ["current.pdf"])

    def test_failed_media_step_is_reported_after_the_database_is_back(self):
        os.environ["FAKE_MODE"] = "media_fails"
        code, out, err = self._restore_raw([self.db, self.media, "--yes"])
        self.assertEqual(code, 1)
        self.assertIn("Database restored", out)
        self.assertIn("existing media files are unchanged", err)
        self.assertEqual([p.name for p in self.current.iterdir()], ["current.pdf"])


class UpdateBackupTests(SimpleTestCase):
    """`prod.py update` migrates on restart with no way back, so it backs up first."""

    def setUp(self):
        self.prod = _load_prod()
        self.calls = []
        for patcher in [
            mock.patch.object(self.prod, "_require_secrets"),
            mock.patch.object(self.prod, "_require_no_foreign_containers"),
            mock.patch.object(self.prod, "_require_postgres_migration_done", return_value=None),
            mock.patch.object(self.prod, "_ensure_bind_address"),
            mock.patch.object(self.prod, "_warn_if_proxy_bypassable"),
            # Would otherwise create the real data directories on the machine
            # running the tests (and fail where that path is not writable).
            mock.patch.object(self.prod, "_ensure_data_dirs"),
            mock.patch.object(self.prod, "_passphrase_file", return_value=None),
            # Would otherwise write a passphrase file and .env next to the real prod.py.
            mock.patch.object(self.prod, "ensure_backup_key"),
            mock.patch.object(self.prod, "compose", side_effect=self._compose),
            mock.patch.object(self.prod, "_start_stack", side_effect=self._start_stack),
            mock.patch("urllib.request.urlopen", side_effect=OSError("offline")),
        ]:
            patcher.start()
            self.addCleanup(patcher.stop)

    def _compose(self, *args):
        self.calls.append(args[0])
        return subprocess.CompletedProcess(args=[], returncode=0)

    def _start_stack(self, *_args):
        self.calls.append("up")
        return subprocess.CompletedProcess(args=[], returncode=0)

    def _update(self, *args, backup_error=None):
        def backup(*_args):
            self.calls.append("backup")
            if backup_error:
                raise self.prod.BackupError(backup_error)

        with (
            mock.patch.object(self.prod, "run_backup", side_effect=backup),
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()) as err,
        ):
            result = self.prod.cmd_update(["--yes", *args])
        return result, err.getvalue()

    def test_backs_up_after_pull_and_before_restart(self):
        result, _ = self._update()
        self.assertEqual(result.returncode, 0)
        self.assertEqual(self.calls, ["pull", "backup", "up"])

    def test_failed_backup_aborts_before_restart(self):
        result, err = self._update(backup_error="Database backup failed")
        self.assertEqual(result.returncode, 1)
        self.assertNotIn("up", self.calls)
        self.assertIn("--skip-backup", err)

    def test_skip_backup(self):
        result, _ = self._update("--skip-backup")
        self.assertEqual(result.returncode, 0)
        self.assertEqual(self.calls, ["pull", "up"])

    def test_creates_data_dirs_before_restart(self):
        with mock.patch.object(self.prod, "_ensure_data_dirs") as ensure:
            self._update()
        ensure.assert_called_once_with()


class DashboardBackupWarningTests(BaseTestCase):
    def setUp(self):
        super().setUp()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.backup_dir = Path(tmp.name)
        override = override_settings(BACKUP_DIR=str(self.backup_dir), BACKUP_MAX_AGE_HOURS=48)
        override.enable()
        self.addCleanup(override.disable)
        self.client.login(username="testuser", password="testpass123")

    def _backup_aged(self, days, suffix=".sql.gz"):
        path = self.backup_dir / f"db_backup_20260101_000000{suffix}"
        path.write_bytes(b"x")
        then = time.time() - days * 86400
        os.utime(path, (then, then))

    def _dashboard(self, language="en"):
        self.client.cookies[settings.LANGUAGE_COOKIE_NAME] = language
        return self.client.get(reverse("dashboard"))

    def _warning(self):
        return self._dashboard().context["backup_warning"]

    def test_no_backup_at_all_warns(self):
        self.assertEqual(self._warning(), {"latest": None})
        self.assertContains(self._dashboard(), "No backup has been made yet.")

    def test_recent_backup_is_quiet(self):
        self._backup_aged(0.5)
        self.assertIsNone(self._warning())

    def test_old_backup_warns_with_its_age(self):
        self._backup_aged(3, suffix=".sql.gz.gpg")
        self.assertEqual(self._warning()["days"], 3)
        self.assertContains(self._dashboard("de"), "vor 3 Tagen")

    def test_temp_files_do_not_count(self):
        (self.backup_dir / ".db_backup_20260101_000000.abc").write_bytes(b"x")
        self.assertEqual(self._warning(), {"latest": None})

    @override_settings(BACKUP_MAX_AGE_HOURS=0)
    def test_check_can_be_turned_off(self):
        self.assertIsNone(self._warning())


class WrapperComposeFileTests(SimpleTestCase):
    """scripts/backup.sh and restore.sh point prod.py at the compose file `docker compose` would use."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "scripts").mkdir()
        for name in ("backup.sh", "restore.sh", "_compose_file.sh"):
            shutil.copy(REPO_ROOT / "scripts" / name, self.root / "scripts" / name)
        # prod.py stand-in: report the arguments the wrapper passed on.
        (self.root / "prod.py").write_text("import sys\nprint(sys.argv[1:])\n")

    def run_wrapper(self, name, *args, env=None):
        environ = {k: v for k, v in os.environ.items() if k != "COMPOSE_FILE"}
        environ.update(env or {})
        result = subprocess.run(
            ["bash", str(self.root / "scripts" / name), *args],
            capture_output=True,
            text=True,
            env=environ,
            cwd=self.root,  # relative arguments resolve against where the caller stands
            check=True,
        )
        return ast.literal_eval(result.stdout)  # the list of strings our stand-in prints

    def test_defaults_to_docker_compose_yml(self):
        self.assertEqual(
            self.run_wrapper("backup.sh"), ["backup", "--compose-file", "docker-compose.yml"]
        )

    def test_last_assignment_in_env_wins_and_comments_are_stripped(self):
        (self.root / ".env").write_text(
            "COMPOSE_FILE=old.yml\n  COMPOSE_FILE=docker-compose.prod.yml  # prod\n"
        )
        self.assertEqual(
            self.run_wrapper("backup.sh"),
            ["backup", "--compose-file", "docker-compose.prod.yml"],
        )

    def test_the_environment_beats_env(self):
        (self.root / ".env").write_text("COMPOSE_FILE=from-env-file.yml\n")
        self.assertEqual(
            self.run_wrapper("backup.sh", env={"COMPOSE_FILE": "from-environment.yml"}),
            ["backup", "--compose-file", "from-environment.yml"],
        )

    def test_restore_resolves_paths_before_changing_directory(self):
        (self.root / "dump.sql.gz").write_bytes(b"")
        args = self.run_wrapper("restore.sh", "dump.sql.gz", "missing.tar.gz")
        self.assertEqual(args[:3], ["restore", "--compose-file", "docker-compose.yml"])
        self.assertEqual(args[3], str(self.root.resolve() / "dump.sql.gz"))
        self.assertEqual(
            args[4], "missing.tar.gz"
        )  # not a file: passed through for prod.py to name
