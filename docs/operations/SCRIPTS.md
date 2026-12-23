# Backup & Restore Scripts

Backing up and restoring the practice data, and the systemd units that do it automatically.

## 📁 Data Directory (IMPORTANT)

Backups and media files live **outside the Git repository** under `MY_PRACTICE_DATA_DIR`.
The path is read from `.env` (default: `../my-practice-data` — sibling directory of the repo clone).

```
$MY_PRACTICE_DATA_DIR/
  backups/    ← PostgreSQL dumps + media archives (bind-mounted → /app/backups in container)
  media/      ← Practice logo, signature, receipt files (bind-mounted → /app/media in container)
  documents/      ← Client documents (bind-mounted → /my-practice-data/documents)
  questionnaires/ ← Questionnaire files (bind-mounted → /my-practice-data/questionnaires)
```

This ensures a `rm -rf` or `git clean` of the repo never destroys data.

## 📦 Creating a Backup

```bash
./scripts/backup.sh     # in a git checkout (also: ./dev.py backup)
./prod.py backup        # on a prod.py-only installation
```

Both run the same code: `scripts/backup.sh` is a thin wrapper around
`prod.py backup` that points it at the compose file of this checkout. It creates:
- **PostgreSQL dump** (gzip-compressed): `$MY_PRACTICE_DATA_DIR/backups/db_backup_YYYYMMDD_HHMMSS.sql.gz`
- **Media files** (client documents, receipts, logo/signature): `$MY_PRACTICE_DATA_DIR/backups/media_backup_YYYYMMDD_HHMMSS.tar.gz`
- With `BACKUP_PASSPHRASE_FILE` set in `.env` (`./prod.py backup-key` sets it up), each archive is encrypted with gpg
  (AES-256) as `….gz.gpg`, after a decrypt round-trip proves it matches the verified original.
  Archives are created mode 0600 either way.

### Features:
- ✅ Timestamped backups (sortable)
- ✅ Compressed (saves storage)
- ✅ Verified before it counts: the dump must end with pg_dump's "dump complete" trailer and the media archive must list every file, otherwise the script exits non-zero and leaves no file behind
- ✅ Automatic cleanup (keeps last 30 days) — runs only after a verified backup, so repeated failures never rotate out the last good one
- ✅ The dashboard warns when the newest backup is older than `BACKUP_MAX_AGE_HOURS` (48 by
  default, production only) — that catches a timer that failed, stopped, or was never installed

`scripts/backup.sh` uses the compose file a plain `docker compose` would here: `COMPOSE_FILE`
from `.env` (set `COMPOSE_FILE=docker-compose.prod.yml` in a checkout that runs the
production stack), else `docker-compose.yml`.

### Example Output:
```
📦 Backing up to /path/to/your/my-practice-data/backups
✅ db_backup_20251215_103000.sql.gz.gpg (245 KB)
✅ media_backup_20251215_103000.tar.gz.gpg (87 KB)
✨ Backup complete; archives older than 30 days pruned.
```

## 🔄 Restoring from Backup

```bash
# Without arguments it prints usage and where the backups are:
./scripts/restore.sh            # or: ./prod.py restore

# With a specific file:
./scripts/restore.sh $MY_PRACTICE_DATA_DIR/backups/db_backup_20251215_103000.sql.gz
```

An encrypted archive (`….gpg`) is opened with `BACKUP_PASSPHRASE_FILE` from `.env`.

Or with media files:
```bash
./scripts/restore.sh \
  $MY_PRACTICE_DATA_DIR/backups/db_backup_20251215_103000.sql.gz \
  $MY_PRACTICE_DATA_DIR/backups/media_backup_20251215_103000.tar.gz
```

### Safety Features:
- ⚠️  Confirmation prompt (prevents accidental overwrites)
- 🔍 Both archives are checked before anything is touched: the database dump must be complete, and the media archive must be readable and hold nothing but files under `media/`
- 🔒 The database is restored in a single transaction, so a failed restore leaves it as it was
- 📁 Media is unpacked into a staging directory first; the current files are only replaced once that has succeeded
- 🚪 Every session is signed out, because the dump would otherwise bring back the sessions that were live when it was taken
- ↩️ Anything erased or anonymised since the backup was taken is back after the restore: repeat those GDPR erasures and anonymisations

## 🧪 Testing a Backup

```bash
./dev.py restore-test                          # the newest backup
./dev.py restore-test --dir /path/on/usb       # the newest backup on an external copy
./dev.py restore-test <db_backup_file>         # a particular one
./dev.py restore-test --offline --dir <dir>    # type the passphrase and FERNET_KEY yourself
```

Unlike `restore`, this never touches the real data. It restores into a throwaway stack
(`docker-compose.restore-test.yml`: database and media in memory, no network access) with
the same code `restore` uses, migrates it to this checkout's schema, and then:

- runs `manage.py encryption check`: the key must open every encrypted value and file
- fails if a file the database names is not in the backup (one that is also gone from the
  live media is only reported)
- compares media checksums and record counts with the live data, which is only read.
  Differences are normal for anything changed since the backup; a table that has rows live
  and none after the restore fails

It then removes the stack and the decrypted archives, also after a failure or Ctrl-C, and
prints a line for your log. `--offline` reads the passphrase and `FERNET_KEY` from you
instead of `.env`, which tests the copies you would have after losing the machine. It
needs a git checkout and the image `./dev.py build` makes.

**Not covered:** `documents/` and `questionnaires/` under `MY_PRACTICE_DATA_DIR` are not
part of the backup archives, so back them up separately.

## 🤖 Automatic Timers and Auto-Start (systemd)

The unit files live in `scripts/` (source of truth) and are installed as **system** units
in `/etc/systemd/system/` by one script:

```bash
sudo bash scripts/install-system-jobs.sh
```

It fills in the checkout path and your username (the `User=` line, so everything still runs
as you, not as root), enables both timers, enables and starts the auto-start service (a
no-op if the app is already running), and prints their status.
Re-run it after moving the checkout or pulling changed unit files — it overwrites the
installed copies.

| Unit | Schedule | What it does |
| --- | --- | --- |
| `my-practice-backup.timer` | Daily, random offset within 12 h | Runs `scripts/backup.sh`: PostgreSQL dump + media archive |
| `my-practice-scheduled-jobs.timer` | Hourly, random offset within 5 min | Runs `run_scheduled_jobs`: calendar sync, client tag recalculation, Focus Queue materialize/auto-close, `tidy_inquiries --apply` (lapse after 60 days, anonymise after 180), in sequence |
| `my-practice-app.service` | At boot | `dev.py start` once network and Docker are up |

Both timers use `Persistent=true`, so a run missed while the laptop was off or asleep is
caught up at the next start. Each scheduled job is idempotent and a failure in one is
logged without blocking the others (`my_practice/management/commands/run_scheduled_jobs.py`);
any of them can still be run on its own, e.g. `./dev.py manage update_client_tags`.

Why system units rather than user units under `~/.config/systemd/user/`: the app has to
start at boot without anyone logging in, and the unit files set `User=`/`Group=`, which a
user unit cannot use — copied there unedited, they fail to start.

### Moving from user units

Earlier versions of this page installed the timers as user units (and before that as three
separate timers: `update-client-tags`, `fetch-calendar-events`, `sync-focus-queue`). Remove
them before running the installer, or every backup and job runs twice. Name the units rather
than globbing `my-practice-*`, which would also take out any private units of your own that
share the prefix:

```bash
systemctl --user disable --now my-practice-backup.timer my-practice-scheduled-jobs.timer my-practice-app.service
cd ~/.config/systemd/user && rm -f my-practice-backup.{timer,service} \
    my-practice-scheduled-jobs.{timer,service} my-practice-app.service
systemctl --user daemon-reload
```

Units from the older three-timer layout (`my-practice-update-client-tags.*` and friends)
go the same way if they are still there.

The installer warns if it finds any left over.

### Check status

```bash
systemctl list-timers 'my-practice-*'
journalctl -u my-practice-backup.service -n 50
journalctl -u my-practice-scheduled-jobs.service -n 50
systemctl status my-practice-app.service --no-pager
```

The dashboard also warns when the newest backup is older than `BACKUP_MAX_AGE_HOURS`, which
catches a timer that stopped or was never installed.

### Stop, disable, re-enable

Enable or disable the **timers**, never the oneshot `.service` units they trigger.

```bash
sudo systemctl disable --now my-practice-backup.timer   # stop automatic backups
sudo systemctl enable --now my-practice-backup.timer    # turn them back on
sudo systemctl disable my-practice-app.service          # no auto-start at boot
sudo systemctl start my-practice-app.service            # start the app now
```

### Troubleshooting

- **Backups not running:** check `systemctl is-active my-practice-backup.timer`, then the
  journal above. Run `./scripts/backup.sh` by hand — it exits non-zero (and the unit shows
  as failed) whenever the dump or media archive fails verification, and a `❌` line names the
  step. Check Docker is up: `docker ps`.
- **`status=203/EXEC` or `Permission denied`** (SELinux, or a checkout on a filesystem
  mounted `noexec`): the units already call their scripts through an interpreter
  (`/usr/bin/env bash …`, `/usr/bin/env python3 …`). If you edited them, keep it that way, then
  `sudo systemctl daemon-reload`.
- **Immutable hosts (Bluefin, Silverblue):** `/etc/systemd/system/` is writable and
  survives `rpm-ostree` updates, so the installer works unchanged.

## 🧰 Other Scripts in `scripts/`

Everything that is not backup or systemd. Most of these are run for you by a hook, CI or `dev.py`.

| Script | Run by | What it does |
| --- | --- | --- |
| `_compose_file.sh` | `backup.sh`, `restore.sh` | Sourced, not run: sets `COMPOSE_FILE` to what a plain `docker compose` uses here (environment, then `.env`, else `docker-compose.yml`) |
| `check_python_pins.py` | CI | Fails when the Python version in the Dockerfile, the CI workflows, `mypy.ini` and `pyproject.toml` differ |
| `check_image_digests.py` | CI | Fails when a third-party image in a compose file is not pinned by digest, or when the copies of one image disagree |
| `check_env.py` | pre-commit | Fails on duplicate keys in `.env` and on `.env.example` placeholders marked `# CHANGE ME` that `.env` still holds |
| `check_pii.py` | pre-commit | Blocks commits containing terms from the local denylist `.git/pii-denylist`; `python3 scripts/check_pii.py --all` scans the whole tree (see [SECURITY.md](SECURITY.md)) |
| `check_requirements_sync.py` | pre-commit, CI, `dev.py lint` | Fails when a pin in `requirements.txt` is missing from `requirements-dev.txt` or differs in version |
| `check_shared_helpers.py` | pre-commit, CI, `dev.py lint` | Fails when the helpers deliberately duplicated in `dev.py` and `prod.py` drift apart |
| `ci_docs_only.sh` | CI | Writes `code=true\|false` to `$GITHUB_OUTPUT` so jobs can skip expensive steps on docs-only changes ([ADR-0005](../decisions/ADR-0005-ci-docs-only-short-circuit.md)) |
| `codebase_metrics.py` | by hand, `dev.py review` | Month-by-month code and commit history from git, written to `docs/development/`; `--largest` lists files of 500+ lines |
| `create_default_tags.py` | by hand | Creates the standard client tags: `./dev.py run scripts/create_default_tags.py` ([CLIENT_TAGGING.md](../guides/CLIENT_TAGGING.md)) |
| `readme_screenshots.py` | by hand | Retakes the README screenshots in `docs/screenshots/` from a throwaway stack built from the checkout and seeded with the demo data; `--only NAME` for single shots. Needs Playwright and Pillow on the host (see its docstring). Which clients and invoice it photographs is set in the seed (`README_SHOT_CLIENTS`, `README_SHOT_INVOICE` in `_seed_data.py`), and the seed test checks they still exist |
| `report_monthly_sessions.py` | by hand | Prints a table of therapist hours, billing hours, paid revenue and capacity hours per month: `./dev.py run scripts/report_monthly_sessions.py` |
| `browser_contrast_tester.js` | by hand | Paste into the browser console to flag low-contrast text in the dark theme |

## 🧩 Management commands

Run as `./dev.py manage <command>` (or `./prod.py manage <command>` on a self-hosted install). The scheduled ones run from `run_scheduled_jobs` (see above), and `--dry-run` is accepted by every command that changes data.

| Command | What it does |
| --- | --- |
| `setup_practice` | First-run wizard: creates a practice and links it to every superuser |
| `seed_sample_data` | Fills a demo practice with fictional clients, sessions and invoices (`--clear` drops it first) |
| `run_scheduled_jobs` | The hourly timer's entry point: calendar sync, tag recalculation, Focus Queue sync, `tidy_inquiries` |
| `fetch_calendar_events` | Fetches Google Calendar events into the pending queue and marks vanished ones cancelled |
| `update_client_tags` | Recalculates the system tags (no next session, incomplete intake) |
| `sync_focus_queue_tasks` | Materialises the derived Focus Queue tasks and closes resolved ones |
| `tidy_inquiries` | Lapses inquiries after 60 days and anonymises them after 180 (`--apply`) |
| `encryption` | Checks or rotates the field-encryption keys: `check` (do the keys open every value?) and `rotate` |
| `two_factor_reset <username>` | Turns two-factor sign-in off for a user who lost phone and recovery codes |
| `check_media` | Lists media files with no database record and records whose file is gone |
| `compress_media` | Compresses existing images and PDFs under `MEDIA_ROOT` (`--path`, `--force`, `--rotate-pages`) |
| `remove_financial_duplicates` | Removes duplicate expense and withdrawal records, keeping linked ones |
| `clearbanktransactions` | Clears one practice's bank transactions so a statement can be imported again: `--practice <slug>` (required), then unprocessed by default or one of `--all`, `--since`, `--imported-on`, `--today`; `--dry-run` previews |

## 📤 External Backups

The system creates backups in `$MY_PRACTICE_DATA_DIR/backups/` (outside the repository).
From there they are manually copied to external media (external disk, NAS).

**Note**: For data protection reasons, backups containing client data are not uploaded to
external cloud services.

## 📋 Checklist

- [x] Make `backup.sh` and `restore.sh` executable: `chmod +x scripts/*.sh`
- [x] Create first test backup: `./scripts/backup.sh`
- [x] Perform test restore (on test data!)
- [x] Set up automatic backups via systemd
- [x] External backup configured (manual sync to external disk/NAS)
- [ ] Calendar reminder: perform restore test monthly

## 🚨 Disaster Recovery

In an emergency (e.g. data loss):

On a new machine, first copy `.env` (its `FERNET_KEY` opens the clinical notes) and the
backup passphrase file into place. On an installation without a git checkout, use
`./prod.py start`, `./prod.py restore` and `./prod.py manage` for the same steps.

1. **Start the stack**: `./dev.py start` (it creates the database and the app's own database user)
2. **Restore the newest database backup**: `./scripts/restore.sh --latest`, or name the database
   and media backups to bring the files back too:
   `./scripts/restore.sh <db_backup_file> <media_backup_file>`
3. **Verify**: `./dev.py manage encryption check` confirms `FERNET_KEY` opens the restored data, then open http://localhost:8000 and check it

## 💡 Tips

- **Before major changes**: Always run `./scripts/backup.sh` manually
- **Before Django migrations**: Create a backup
- **Test regularly**: `./dev.py restore-test` monthly (see Testing a Backup)
- **Monitoring**: `journalctl -u my-practice-backup.service` for the timer's runs; the dashboard warns when the newest backup is too old
- **Retention**: 30 days, `BACKUP_RETENTION_DAYS` in `prod.py`
