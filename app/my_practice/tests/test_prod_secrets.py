"""prod.py must not take a .env.example placeholder for a real secret.

A self-hoster who copies .env.example to .env instead of running `./prod.py setup`
has `DJANGO_SECRET_KEY=GENERATE_A_KEY_AND_PUT_IT_HERE  # CHANGE ME`. `_read_env`
keeps inline comments (so `_write_env` can round-trip a file), which made that
value look set to setup and to the pre-flight check.
"""

import contextlib
import io
import os
from unittest import mock

from django.test import SimpleTestCase

from .test_prod_network import ProdNetworkTestBase


class SecretUnsetTests(SimpleTestCase):
    def setUp(self):
        from .test_prod_network import _load_prod

        self.prod = _load_prod()

    def test_missing_and_empty_are_unset(self):
        self.assertTrue(self.prod._secret_unset({}, "FERNET_KEY"))
        self.assertTrue(self.prod._secret_unset({"FERNET_KEY": ""}, "FERNET_KEY"))

    def test_placeholder_from_the_example_is_unset(self):
        env = {"DJANGO_SECRET_KEY": "GENERATE_A_KEY_AND_PUT_IT_HERE  # CHANGE ME"}
        self.assertTrue(self.prod._secret_unset(env, "DJANGO_SECRET_KEY"))

    def test_real_value_is_set(self):
        self.assertFalse(self.prod._secret_unset({"FERNET_KEY": "abc123="}, "FERNET_KEY"))


class RequireSecretsTests(ProdNetworkTestBase):
    def test_placeholders_are_reported_as_missing(self):
        self.env_file.write_text(
            "DJANGO_SECRET_KEY=GENERATE_A_KEY_AND_PUT_IT_HERE  # CHANGE ME\n"
            "POSTGRES_PASSWORD=CHANGE_THIS_TO_A_STRONG_PASSWORD  # CHANGE ME\n"
            "FERNET_KEY=GENERATE_A_KEY_AND_PUT_IT_HERE  # CHANGE ME\n"
        )
        err = io.StringIO()
        with (
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(err),
            self.assertRaises(SystemExit),
        ):
            self.prod._require_secrets()
        for key in ("DJANGO_SECRET_KEY", "POSTGRES_PASSWORD", "FERNET_KEY"):
            self.assertIn(key, err.getvalue())

    def test_real_secrets_pass(self):
        self.env_file.write_text("DJANGO_SECRET_KEY=a\nPOSTGRES_PASSWORD=b\nFERNET_KEY=c\n")
        self.run_quietly(self.prod._require_secrets)


class AddMissingKeysTests(SimpleTestCase):
    def setUp(self):
        from .test_prod_network import _load_prod

        self.prod = _load_prod()

    def generate(self, env):
        with (
            mock.patch.object(self.prod, "_generate_fernet_key", return_value="fernet-from-image"),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            added = self.prod._add_missing_keys(env)
        return env, added

    def test_an_empty_env_gets_every_secret(self):
        env, added = self.generate({})
        self.assertEqual(
            added,
            ["DJANGO_SECRET_KEY", "POSTGRES_PASSWORD", "POSTGRES_APP_PASSWORD", "FERNET_KEY"],
        )
        self.assertEqual(env["FERNET_KEY"], "fernet-from-image")
        self.assertGreaterEqual(len(env["DJANGO_SECRET_KEY"]), 50)

    def test_existing_secrets_are_never_replaced(self):
        existing = {
            "DJANGO_SECRET_KEY": "a",
            "POSTGRES_PASSWORD": "b",
            "POSTGRES_APP_PASSWORD": "d",
            "FERNET_KEY": "c",
        }
        env, added = self.generate(dict(existing))
        self.assertEqual(added, [])
        self.assertEqual(env, existing)

    def test_a_placeholder_is_replaced_and_a_real_value_kept(self):
        env, added = self.generate(
            {
                "DJANGO_SECRET_KEY": "GENERATE_A_KEY_AND_PUT_IT_HERE  # CHANGE ME",
                "POSTGRES_PASSWORD": "kept",
                "POSTGRES_APP_PASSWORD": "kept-app",
                "FERNET_KEY": "kept-too",
            }
        )
        self.assertEqual(added, ["DJANGO_SECRET_KEY"])
        self.assertEqual(env["POSTGRES_PASSWORD"], "kept")
        self.assertEqual(env["FERNET_KEY"], "kept-too")


class ManageInteractivelyTests(SimpleTestCase):
    def setUp(self):
        from .test_prod_network import _load_prod

        self.prod = _load_prod()

    def run_step(self, returncode):
        out = io.StringIO()
        with (
            mock.patch.object(
                self.prod, "manage", return_value=mock.Mock(returncode=returncode)
            ) as manage,
            contextlib.redirect_stdout(out),
        ):
            self.prod._manage_interactively(
                "Creating your login", "Prompts follow.", "createsuperuser"
            )
        return manage, out.getvalue()

    def test_success_prints_only_the_intro(self):
        manage, out = self.run_step(0)
        manage.assert_called_once_with("createsuperuser")
        self.assertIn("Prompts follow.", out)
        self.assertNotIn("did not complete", out)

    def test_failure_says_how_to_run_it_later_and_carries_on(self):
        _manage, out = self.run_step(1)
        self.assertIn("createsuperuser did not complete", out)
        self.assertIn("./prod.py manage createsuperuser", out)


class EnvFileModeTests(ProdNetworkTestBase):
    """.env holds FERNET_KEY and the database password: owner-only, whatever the umask."""

    def _mode(self):
        return self.env_file.stat().st_mode & 0o777

    def test_a_new_env_file_is_owner_only_even_with_an_open_umask(self):
        old = os.umask(0o000)
        try:
            self.prod._write_env({"FERNET_KEY": "abc="})
        finally:
            os.umask(old)
        self.assertEqual(self._mode(), 0o600)

    def test_rewriting_a_loose_env_file_tightens_it(self):
        self.env_file.write_text("FERNET_KEY=abc=\n")
        self.env_file.chmod(0o664)
        self.prod._write_env({"FERNET_KEY": "abc=", "POSTGRES_PASSWORD": "x"})
        self.assertEqual(self._mode(), 0o600)

    def test_a_failed_rewrite_leaves_the_old_env_file_whole(self):
        """The file used to be truncated before it was rewritten, so a crash or a
        full disk halfway lost FERNET_KEY, and with it every encrypted record."""

        class DiskFull:
            def __str__(self):
                raise OSError("No space left on device")

        self.env_file.write_text("FERNET_KEY=old=\nOTHER=1\n")
        with self.assertRaises(OSError):
            self.prod._write_env({"FERNET_KEY": "new=", "OTHER": DiskFull()})
        self.assertEqual(self.env_file.read_text(), "FERNET_KEY=old=\nOTHER=1\n")
        self.assertEqual(sorted(p.name for p in self.env_file.parent.iterdir()), [".env"])

    def test_start_tightens_an_env_file_that_earlier_releases_left_loose(self):
        self.env_file.write_text("DJANGO_SECRET_KEY=a\nPOSTGRES_PASSWORD=b\nFERNET_KEY=c\n")
        self.env_file.chmod(0o644)
        out = self.run_quietly(self.prod._require_secrets)[1]
        self.assertEqual(self._mode(), 0o600)
        self.assertIn("0644", out)

    def test_an_owner_only_env_file_is_left_alone_silently(self):
        self.env_file.write_text(
            "DJANGO_SECRET_KEY=a\nPOSTGRES_PASSWORD=b\nPOSTGRES_APP_PASSWORD=d\nFERNET_KEY=c\n"
        )
        self.env_file.chmod(0o600)
        out = self.run_quietly(self.prod._require_secrets)[1]
        self.assertEqual(out, "")
        self.assertEqual(self._mode(), 0o600)
