"""The app connects as its own unprivileged database role, and restore runs as that role.

What it cannot see: whether a real PostgreSQL accepts the SQL. The lab VM does
(lab/README.md, upgrade rehearsal), and ``./dev.py restore-test`` restores a real backup as
the role.
"""

import contextlib
import io
import subprocess
from unittest import mock

from django.test import SimpleTestCase

from .test_prod_network import ProdNetworkTestBase, _load_prod


class RoleSqlTests(SimpleTestCase):
    def setUp(self):
        self.prod = _load_prod()

    def test_the_role_is_unprivileged_and_owns_the_database(self):
        server, inside = self.prod._app_role_sql("admin_u", "mydb", "app_u", "pw")
        self.assertIn("NOSUPERUSER", server)
        self.assertIn("NOCREATEROLE", server)
        self.assertIn('ALTER DATABASE "mydb" OWNER TO "app_u"', server)
        self.assertNotIn("REASSIGN OWNED", inside)
        self.assertIn("pg_tables", inside)
        self.assertIn("pg_sequences", inside)
        self.assertIn("OWNER TO %I", inside)
        self.assertIn("owner = 'admin_u'", inside)
        self.assertIn('ALTER SCHEMA public OWNER TO "app_u"', inside)

    def test_a_password_with_a_quote_cannot_break_out(self):
        server, _ = self.prod._app_role_sql("admin_u", "mydb", "app_u", "it's'; DROP DATABASE x;--")
        self.assertIn("'it''s''; DROP DATABASE x;--'", server)
        # Only ever inside quotes: once in the CREATE format() call, once in ALTER ROLE.
        self.assertEqual(server.count("'it''s''; DROP DATABASE x;--'"), 2)

    def test_odd_role_names_are_refused(self):
        for bad in ('x"; DROP ROLE y;--', "Upper", "has space", "", "a" * 64):
            with self.subTest(name=bad), self.assertRaises(self.prod.BackupError):
                self.prod._app_role_sql("admin_u", "mydb", bad, "pw")

    def test_the_app_role_cannot_be_the_superuser(self):
        with self.assertRaises(self.prod.BackupError):
            self.prod._app_role_sql("same", "mydb", "same", "pw")


class EnsureRoleTests(ProdNetworkTestBase):
    def _run(self, returncodes=(0, 0)):
        calls = []

        def fake_run(cmd, **kwargs):
            calls.append((cmd, kwargs.get("input", b"").decode()))
            return subprocess.CompletedProcess(args=cmd, returncode=returncodes[len(calls) - 1])

        with mock.patch.object(self.prod.subprocess, "run", side_effect=fake_run):
            self.prod._ensure_app_db_role(["docker", "compose"])
        return calls

    def test_two_scripts_run_as_the_superuser_one_per_database(self):
        self.env_file.write_text(
            "POSTGRES_USER=admin_u\nPOSTGRES_DB=mydb\nPOSTGRES_APP_PASSWORD=secret\n"
        )
        with mock.patch.dict("os.environ", {"POSTGRES_USER": "admin_u", "POSTGRES_DB": "mydb"}):
            calls = self._run()
        self.assertEqual(len(calls), 2)
        (first, sql1), (second, sql2) = calls
        self.assertEqual(first[first.index("-d") + 1], "postgres")
        self.assertEqual(second[second.index("-d") + 1], "mydb")
        self.assertEqual(first[first.index("-U") + 1], "admin_u")
        self.assertIn("CREATE ROLE", sql1)
        self.assertIn("pg_tables", sql2)
        self.assertIn("ON_ERROR_STOP=1", first)

    def test_without_an_app_password_nothing_runs(self):
        self.env_file.write_text("POSTGRES_USER=admin_u\n")
        with self.assertRaises(self.prod.BackupError):
            self._run()

    def test_a_failed_script_is_an_error(self):
        self.env_file.write_text("POSTGRES_APP_PASSWORD=secret\n")
        with self.assertRaises(self.prod.BackupError):
            self._run(returncodes=(1, 0))


class StartStackTests(ProdNetworkTestBase):
    def _start(self, role_error=None):
        order = []

        def fake_run(cmd, **kwargs):
            order.append(" ".join(cmd[2:]))
            return subprocess.CompletedProcess(args=cmd, returncode=0)

        def fake_role(_compose):
            order.append("role")
            if role_error:
                raise self.prod.BackupError(role_error)

        with (
            mock.patch.object(self.prod.subprocess, "run", side_effect=fake_run),
            mock.patch.object(self.prod, "_ensure_app_db_role", side_effect=fake_role),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            result = self.prod._start_stack(["docker", "compose"])
        return result, order

    def test_database_first_then_the_role_then_everything(self):
        result, order = self._start()
        self.assertEqual(result.returncode, 0)
        self.assertEqual(order, ["up -d --wait postgres", "role", "up -d --remove-orphans"])

    def test_the_app_does_not_start_when_the_role_could_not_be_made(self):
        result, order = self._start(role_error="no role")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(order, ["up -d --wait postgres", "role"])


class RestoreRunsAsTheAppRoleTests(ProdNetworkTestBase):
    def test_restore_uses_the_unprivileged_role_not_the_superuser(self):
        self.env_file.write_text("POSTGRES_USER=admin_u\nPOSTGRES_APP_USER=app_u\n")
        popen = mock.MagicMock()
        popen.return_value.wait.return_value = 0
        dump = self.env_file.parent / "d.sql.gz"
        import gzip

        dump.write_bytes(gzip.compress(b"-- PostgreSQL database dump complete\n"))
        with (
            mock.patch.object(self.prod.subprocess, "Popen", popen),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.prod._restore_database(["docker", "compose"], str(dump))
        argv = popen.call_args.args[0]
        self.assertEqual(argv[argv.index("-U") + 1], "app_u")


class ExistingInstallGetsAPasswordTests(ProdNetworkTestBase):
    def test_start_adds_the_app_password_once(self):
        self.env_file.write_text("DJANGO_SECRET_KEY=a\nPOSTGRES_PASSWORD=b\nFERNET_KEY=c\n")
        self.run_quietly(self.prod._require_secrets)
        first = self.prod._read_env()["POSTGRES_APP_PASSWORD"]
        self.assertGreaterEqual(len(first), 32)
        self.run_quietly(self.prod._require_secrets)
        self.assertEqual(self.prod._read_env()["POSTGRES_APP_PASSWORD"], first)

    def test_nothing_is_added_when_a_required_secret_is_missing(self):
        self.env_file.write_text("DJANGO_SECRET_KEY=a\n")
        with (
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()),
            self.assertRaises(SystemExit),
        ):
            self.prod._require_secrets()
        self.assertNotIn("POSTGRES_APP_PASSWORD", self.prod._read_env())
