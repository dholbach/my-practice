"""Prove that a backup can be restored, without touching the real data.

Run as `./dev.py restore-test`. It restores a backup into a throwaway stack
(docker-compose.restore-test.yml) with prod.py's own restore code, then checks
that the keys open every encrypted value and file, that every file the database
names is there, and how record counts compare with the live database (which is
only ever read). The stack and the decrypted archives are removed afterwards.

Usage:
    ./dev.py restore-test [db_backup_file] [--dir DIR] [--offline]

    db_backup_file  The backup to test (default: the newest in the backup directory)
    --dir DIR       Take the newest backup in DIR instead, e.g. on an external drive
    --offline       Type the backup passphrase and FERNET_KEY yourself instead of
                    reading them from this machine, as after losing the laptop
"""

import contextlib
import getpass
import hashlib
import importlib.util
import json
import os
import re
import secrets
import signal
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PROJECT = "my-practice-restore-test"
COMPOSE_FILE = REPO_ROOT / "docker-compose.restore-test.yml"
BACKUP_NAME = re.compile(r"^db_backup_(\d{8}_\d{6})\.sql\.gz(\.gpg)?$")

COUNTED_TABLES = (
    ("clients", "my_practice_client"),
    ("invoices", "my_practice_invoice"),
    ("session logs", "my_practice_sessionlog"),
    ("client documents", "my_practice_clientdocument"),
)

# Runs inside the restored stack; the last line of its output is the answer.
MISSING_FILES_SNIPPET = """
import json
from pathlib import Path
from django.conf import settings
from my_practice.management.commands.check_media import _db_media_paths, _disk_media_paths
named = {p for paths in _db_media_paths().values() for p in paths}
missing = sorted(named - _disk_media_paths(Path(settings.MEDIA_ROOT)))
print(json.dumps({"named": len(named), "missing": missing}))
"""


def _load_prod():
    spec = importlib.util.spec_from_file_location("prod_for_restore_test", REPO_ROOT / "prod.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


prod = _load_prod()


def find_backup(directory, db_file=None):
    """(db_file, media_file or None) for the named or newest backup in ``directory``.

    None as the media file means the backup recorded that there was no media.
    A database dump with neither archive nor marker is half a backup: an error.
    """
    if db_file is None:
        names = sorted(
            (p.name for p in Path(directory).glob("db_backup_*") if BACKUP_NAME.match(p.name)),
            reverse=True,
        )
        if not names:
            raise prod.BackupError(f"No database backup in {directory}")
        db_file = Path(directory) / names[0]
    db_file = Path(db_file)
    match = BACKUP_NAME.match(db_file.name)
    if not db_file.is_file() or not match:
        raise prod.BackupError(f"Not a database backup: {db_file}")
    stamp = match.group(1)
    for suffix in (".tar.gz.gpg", ".tar.gz"):
        media = db_file.parent / f"media_backup_{stamp}{suffix}"
        if media.is_file():
            return str(db_file), str(media)
    if (db_file.parent / f"media_backup_{stamp}.empty").is_file():
        return str(db_file), None
    raise prod.BackupError(f"No media backup belongs to {db_file.name}")


def compare_media(archive, live_media):
    """Compare the archive's files with the live media directory by checksum.

    Returns counts. A difference is not damage by itself (files get deleted
    after a backup), so these are reported rather than failed.
    """
    counts = {"identical": 0, "different": 0, "gone_live": 0, "new_live": 0}
    archived = set()
    with tarfile.open(archive, "r:gz") as tar:
        for member in tar:
            if not member.isfile():
                continue
            name = member.name.removeprefix("media/")
            archived.add(name)
            live = Path(live_media) / name
            if not live.is_file():
                counts["gone_live"] += 1
                continue
            digest = hashlib.file_digest(tar.extractfile(member), "sha256").hexdigest()
            key = "identical" if digest == prod._sha256(live) else "different"
            counts[key] += 1
    counts["new_live"] = sum(
        1
        for path in Path(live_media).rglob("*")
        if path.is_file() and path.relative_to(live_media).as_posix() not in archived
    )
    return counts


def split_missing(missing, live_media):
    """Split files missing after the restore into (lost by the backup, missing live too).

    Without a live media directory to compare with, every one counts as lost.
    """
    if not live_media:
        return list(missing), []
    lost = [name for name in missing if (Path(live_media) / name).is_file()]
    return lost, [name for name in missing if name not in lost]


def empty_tables(restored, live):
    """Labels of tables that hold rows live but none after the restore."""
    return [label for label, count in restored.items() if count == 0 and live.get(label, 0) > 0]


def count_rows(compose_cmd, user, db):
    """{label: rows} through a read-only session, or None if that database can't be asked."""
    query = " UNION ALL ".join(
        f"SELECT '{label}', count(*) FROM {table}" for label, table in COUNTED_TABLES
    )
    result = subprocess.run(
        [
            *compose_cmd,
            "exec",
            "-T",
            "-e",
            "PGOPTIONS=-c default_transaction_read_only=on",
            "postgres",
            "psql",
            "-U",
            user,
            "-d",
            db,
            "-At",
            "-F",
            "|",
            "-c",
            query,
        ],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
    )
    if result.returncode != 0:
        return None
    return {
        label: int(n)
        for label, n in (line.split("|") for line in result.stdout.split("\n") if line)
    }


def _decrypt(path, workdir, offline):
    if not offline:
        return prod._decrypted(path, prod._passphrase_file(), workdir)
    if not path.endswith(".gpg"):
        return path
    plain = os.path.join(workdir, os.path.basename(path)[: -len(".gpg")])
    # --no-symkey-cache: gpg-agent must not answer for the person being tested.
    cmd = ["gpg", "--no-symkey-cache", "--quiet", "--decrypt", "-o", plain, path]
    if subprocess.run(cmd).returncode != 0:
        raise prod.BackupError(f"Could not decrypt {path}")
    return plain


def _fernet_key(offline):
    key = getpass.getpass("FERNET_KEY (from your separate copy): ").strip() if offline else ""
    key = key if offline else prod._setting("FERNET_KEY")
    if not key:
        raise prod.BackupError("No FERNET_KEY: the encrypted data could not be checked")
    return key


def _manage(stack, *args, capture=False):
    result = subprocess.run(
        [*stack, "exec", "-T", "django", "python", "manage.py", *args],
        capture_output=capture,
        text=True,
    )
    if result.returncode != 0:
        if capture:
            print(result.stderr, file=sys.stderr)
        raise prod.BackupError(f"`manage.py {args[0]}` failed on the restored data")
    return result


def _verify(stack, plain_media, user, db):
    """Check the restored stack; returns the restored row counts."""
    print("── bringing the restored database up to this checkout's schema ──")
    _manage(stack, "migrate", "--noinput", "-v", "0")

    print("── can the keys open the encrypted data? ──")
    _manage(stack, "encryption", "check")

    print("── are the files the database names all there? ──")
    output = _manage(stack, "shell", "--no-imports", "-c", MISSING_FILES_SNIPPET, capture=True)
    answer = json.loads(output.stdout.strip().splitlines()[-1])
    live_media = os.path.join(prod._data_dir(), "media")
    live_media = live_media if os.path.isdir(live_media) else None
    lost, missing_live = split_missing(answer["missing"], live_media)
    if missing_live:
        print(f"⚠️  {len(missing_live)} files are missing from the live media too (check_media)")
    if lost:
        # Counted, not named: file names can carry client codes.
        raise prod.BackupError(f"{len(lost)} of {answer['named']} files are not in the backup")
    print(f"  ✓ {answer['named'] - len(missing_live)} of {answer['named']} files restored")

    if plain_media and live_media:
        counts = compare_media(plain_media, live_media)
        print(
            f"  checksums against live media: {counts['identical']} identical, "
            f"{counts['different']} different, {counts['gone_live']} no longer live, "
            f"{counts['new_live']} added since"
        )

    print("── record counts (restored / live now) ──")
    restored = count_rows(stack, user, db)
    if restored is None:
        raise prod.BackupError("Could not count rows in the restored database")
    live = count_rows(["docker", "compose"], user, db)
    for label, count in restored.items():
        print(f"  {label:<18} {count:>6} / {live[label] if live else '?'}")
    if live is None:
        print("  (live database not reachable, so nothing to compare with)")
    elif empty := empty_tables(restored, live):
        raise prod.BackupError(f"Restored empty although live has rows: {', '.join(empty)}")
    return restored


def run(db_file, media_file, offline):
    """Restore into the throwaway stack and verify it; the stack never outlives this."""
    user = prod._setting("POSTGRES_USER", "my_practice")
    db = prod._setting("POSTGRES_DB", "my_practice")
    # XDG_RUNTIME_DIR is in memory and private to this user.
    with tempfile.TemporaryDirectory(dir=os.environ.get("XDG_RUNTIME_DIR")) as workdir:
        print("── decrypting and verifying the archives ──")
        plain_db = _decrypt(db_file, workdir, offline)
        prod._verify_dump(plain_db)
        plain_media = _decrypt(media_file, workdir, offline) if media_file else None
        if plain_media:
            prod._verify_media_archive(plain_media)

        os.environ.update(
            RESTORE_TEST_DB_NAME=db,
            RESTORE_TEST_DB_USER=user,
            RESTORE_TEST_DB_PASSWORD=secrets.token_urlsafe(32),
            RESTORE_TEST_SECRET_KEY=secrets.token_urlsafe(50),
            RESTORE_TEST_FERNET_KEY=_fernet_key(offline),
        )
        # -p and -f pin every command to the throwaway stack, whatever
        # COMPOSE_FILE or COMPOSE_PROJECT_NAME say.
        stack = [
            "docker",
            "compose",
            "-p",
            PROJECT,
            "-f",
            str(COMPOSE_FILE),
            "--env-file",
            os.devnull,
        ]
        down = [*stack, "down", "-v", "--remove-orphans"]
        try:
            print("── starting a throwaway stack ──")
            subprocess.run(down, capture_output=True)
            if subprocess.run([*stack, "up", "-d", "--wait"]).returncode != 0:
                raise prod.BackupError(
                    "The throwaway stack did not start (is the image built? ./dev.py build)"
                )
            print("── restoring ──")
            # As in production: the dump is loaded by the unprivileged application role.
            app_user, app_password = "restore_test_app", secrets.token_urlsafe(32)
            server, inside = prod._app_role_sql(user, db, app_user, app_password)
            prod._psql_admin(stack, user, "postgres", server)
            prod._psql_admin(stack, user, db, inside)
            prod._restore_database(stack, plain_db, user=app_user)
            if plain_media:
                prod._restore_media(stack, plain_media)
            return _verify(stack, plain_media, user, db)
        finally:
            print("── removing the throwaway stack ──")
            if subprocess.run(down).returncode != 0:
                print(
                    f"❌ Could not remove it, and it holds client data: {' '.join(down)}",
                    file=sys.stderr,
                )


def _interrupt(signum, _frame):
    raise KeyboardInterrupt


def main(args):
    args = list(args)
    if "-h" in args or "--help" in args:
        print(__doc__)
        return 0
    offline = "--offline" in args
    if offline:
        args.remove("--offline")
    directory = None
    if "--dir" in args:
        at = args.index("--dir")
        if at + 1 >= len(args):
            print("--dir needs a directory", file=sys.stderr)
            return 2
        directory = args[at + 1]
        del args[at : at + 2]
    if len(args) > 1 or any(a.startswith("-") for a in args) or (args and directory):
        print(__doc__, file=sys.stderr)
        return 2

    # So that a closed terminal or `kill` still runs the clean-up.
    for signum in (signal.SIGTERM, signal.SIGHUP):
        with contextlib.suppress(ValueError):
            signal.signal(signum, _interrupt)

    # Keeps these lines in order with docker's output when piped to a file.
    sys.stdout.reconfigure(line_buffering=True)

    source = directory or prod._backup_dir()
    try:
        db_file, media_file = find_backup(source, args[0] if args else None)
        print(f"🧪 Restore test of {db_file}")
        restored = run(db_file, media_file, offline)
    except prod.BackupError as exc:
        print(f"\n❌ Restore test failed: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr)
        return 130

    records = ", ".join(f"{count} {label}" for label, count in restored.items())
    print("\nFor your log:")
    print(
        f"Restore test {time.strftime('%Y-%m-%d')} [{os.path.dirname(os.path.abspath(db_file))}] "
        f"{os.path.basename(db_file)}{' (offline secrets)' if offline else ''}: {records} ✅"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
