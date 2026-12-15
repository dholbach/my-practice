"""Backups are encrypted by default: `prod.py backup-key` (also run by setup and update)
creates the passphrase file and points BACKUP_PASSPHRASE_FILE at it.

The database dump holds client names, contacts and invoices in plain text, so an
unencrypted archive on a NAS or a cloud drive was the practice's data in the clear.
"""

import os
import stat
from pathlib import Path
from unittest import mock

from .test_prod_network import ProdNetworkTestBase


class BackupKeyTests(ProdNetworkTestBase):
    def setUp(self):
        super().setUp()
        self.key_file = self.env_file.parent / "backup-passphrase"
        self.env_file.write_text("FERNET_KEY=abc=\n")
        gpg = mock.patch.object(self.prod.shutil, "which", return_value="/usr/bin/gpg")
        gpg.start()
        self.addCleanup(gpg.stop)

    def ensure(self):
        return self.run_quietly(self.prod.ensure_backup_key)

    def test_creates_an_owner_only_random_key_and_sets_it_in_env(self):
        created, out = self.ensure()
        self.assertTrue(created)
        self.assertEqual(stat.S_IMODE(self.key_file.stat().st_mode), 0o600)
        self.assertGreaterEqual(len(self.key_file.read_text().strip()), 40)
        self.assertEqual(self.prod._setting("BACKUP_PASSPHRASE_FILE"), str(self.key_file))
        self.assertIn("FERNET_KEY=abc=", self.env_file.read_text())
        # Losing the key loses every backup made with it, so it is said loudly.
        self.assertIn(str(self.key_file), out)
        self.assertIn("lose", out.lower())

    def test_the_key_file_is_added_to_gitignore(self):
        gitignore = self.env_file.parent / ".gitignore"
        gitignore.write_text(".env\n")
        with mock.patch.object(self.prod, "_gitignore_path", return_value=str(gitignore)):
            self.ensure()
        self.assertIn("backup-passphrase", gitignore.read_text().splitlines())

    def test_running_it_again_changes_nothing(self):
        self.ensure()
        key = self.key_file.read_text()
        created, _out = self.ensure()
        self.assertFalse(created)
        self.assertEqual(self.key_file.read_text(), key)

    def test_an_existing_key_file_is_reused_never_overwritten(self):
        self.key_file.write_text("my own passphrase\n")
        self.key_file.chmod(0o600)
        self.ensure()
        self.assertEqual(self.key_file.read_text(), "my own passphrase\n")
        self.assertEqual(self.prod._setting("BACKUP_PASSPHRASE_FILE"), str(self.key_file))

    def test_a_configured_key_is_left_alone(self):
        own = Path(self.env_file.parent) / "elsewhere"
        own.write_text("x\n")
        self.env_file.write_text(f"FERNET_KEY=abc=\nBACKUP_PASSPHRASE_FILE={own}\n")
        created, _out = self.ensure()
        self.assertFalse(created)
        self.assertFalse(self.key_file.exists())

    def test_without_gpg_nothing_is_set_and_it_says_why(self):
        # Setting the key without gpg would make every backup fail.
        with mock.patch.object(self.prod.shutil, "which", return_value=None):
            created, out = self.ensure()
        self.assertFalse(created)
        self.assertFalse(self.key_file.exists())
        self.assertEqual(self.prod._setting("BACKUP_PASSPHRASE_FILE"), "")
        self.assertIn("gpg", out)


class PassphraseFileCheckTests(ProdNetworkTestBase):
    def setUp(self):
        super().setUp()
        gpg = mock.patch.object(self.prod.shutil, "which", return_value="/usr/bin/gpg")
        gpg.start()
        self.addCleanup(gpg.stop)
        self.key_file = self.env_file.parent / "backup-passphrase"
        self.key_file.write_text("secret\n")
        self.env_file.write_text(f"BACKUP_PASSPHRASE_FILE={self.key_file}\n")

    def test_a_loose_key_file_is_tightened(self):
        self.key_file.chmod(0o644)
        _path, out = self.run_quietly(self.prod._passphrase_file)
        self.assertEqual(stat.S_IMODE(self.key_file.stat().st_mode), 0o600)
        self.assertIn("0644", out)

    def test_a_key_inside_the_backup_directory_is_warned_about(self):
        backups = self.env_file.parent / "backups"
        backups.mkdir()
        inside = backups / "passphrase"
        inside.write_text("secret\n")
        os.chmod(inside, 0o600)
        self.env_file.write_text(f"BACKUP_PASSPHRASE_FILE={inside}\n")
        with mock.patch.object(self.prod, "_backup_dir", return_value=str(backups)):
            _path, out = self.run_quietly(self.prod._passphrase_file)
        self.assertIn("same place as the backups", out)
