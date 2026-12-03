# Getting Started

Two paths depending on how you want to run the app:

| | Image-based | Source-based |
|---|---|---|
| **Best for** | Self-hosters who want stable releases | Developers, contributors, or anyone who wants to run from main |
| **Requirements** | Docker + Compose plugin | Docker + Compose plugin + Git + Python 3 |
| **Upgrades** | `docker compose pull` | `git pull` + `./dev.py restart --force` |

---

## Image-based setup (recommended for self-hosters)

### The fast path — `prod.py setup`

Download one file and run one command:

```bash
curl -O https://raw.githubusercontent.com/dholbach/my-practice/main/prod.py
chmod +x prod.py
./prod.py setup
```

`setup` will:
1. Check Docker is available
2. Pull the image
3. Generate the three required secrets and save them to `.env`
4. Ask how you will open the app — only on this machine, through an HTTPS reverse proxy, or from other devices on the network — and write the matching `.env` values ([Network exposure](../operations/SECURITY.md#network-exposure))
5. Start the stack and wait for it to be healthy
6. Walk you through `createsuperuser` and `setup_practice`

Open the address `setup` prints when it finishes (**http://localhost:8000** for "only on this machine").

> **`.env` does much more than three keys** — email, Google Calendar, backup location, HTTPS, and more are all configured there. Review the full reference once you're up and running:
> [`/.env.example`](https://github.com/dholbach/my-practice/blob/main/.env.example)

---

### Manual setup (step by step)

If you prefer to do it yourself, or `prod.py setup` hit an error partway through:

#### 1 — Create your `.env`

```bash
# DJANGO_SECRET_KEY
python3 -c "import secrets; print('DJANGO_SECRET_KEY=' + secrets.token_urlsafe(50))" >> .env

# POSTGRES_PASSWORD
python3 -c "import secrets; print('POSTGRES_PASSWORD=' + secrets.token_urlsafe(32))" >> .env

# FERNET_KEY — generates inside the Docker image (no extra host deps needed)
echo "FERNET_KEY=$(docker run --rm ghcr.io/dholbach/my-practice:latest \
  python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())')" >> .env
```

> `FERNET_KEY` encrypts clinical records, client and inquiry notes at rest (Art. 9 GDPR data). Keep a copy somewhere safe — losing it means losing access to that encrypted content.

#### 2 — Pull and start

```bash
docker compose -f docker-compose.prod.yml pull
docker compose -f docker-compose.prod.yml up -d --remove-orphans
```

Migrations run automatically on first start. Wait a few seconds for Django to come up.

#### 3 — Create a login

```bash
docker compose -f docker-compose.prod.yml exec -it django python manage.py createsuperuser
```

#### 4 — Set up your practice

```bash
docker compose -f docker-compose.prod.yml exec -it django python manage.py setup_practice
```

#### 5 — Open the app

Go to **http://localhost:8000** and log in.

### Day-to-day commands

```bash
./prod.py update          # pull latest image + restart
./prod.py logs            # follow Django logs
./prod.py logs --tail 50  # last 50 lines
./prod.py status          # container health
./prod.py manage migrate  # run migrations manually
./prod.py shell           # Django shell
./prod.py --help          # full command list
```

---

## Source-based setup (for developers and contributors)

This guide walks you through running the system for the first time — from zero to a
fully-populated demo practice you can click through and explore.

**Requirements**: Docker with the Compose plugin, Git, Python 3 (for `dev.py`).

---

## 1 — Get the code

```bash
git clone https://github.com/dholbach/my-practice.git
cd my-practice
```

---

## 2 — Start the containers

```bash
./dev.py start --build
```

This builds the Django image, starts PostgreSQL, runs all migrations, and serves
the app at **http://localhost:8000**. The `--build` flag ensures a fresh image with
all current dependencies. The command waits until Django is ready before returning,
so the next steps will work immediately.

> No `.env` needed for a demo run — `docker-compose.yml` has safe defaults
> (insecure dev secret key, `changeme123` DB password). Set up a real `.env`
> before using this with actual client data; see `.env.example` for every option.

---

## 3 — Create a login

```bash
./dev.py manage createsuperuser
```

Pick any username, email, and password. This will be your login for the web UI
and the Django admin.

---

## 4 — Load demo data

```bash
./dev.py manage seed_sample_data
```

This creates a fictional practice called **"Anna Schmidt — Heilpraktikerin für Psychotherapie"**
and populates it with 45 clients drawn from Tolkien, Ursula K. Le Guin, and Greek mythology,
plus ~900 sessions, ~340 invoices, recurring expenses, open inquiries, and a todo list.

Your superuser account is automatically assigned to the demo practice — no admin step needed.

Sample output:

```
🌱 Seeding demo data...
  ✓ Created practice: Anna Schmidt
  ✓ Assigned 1 superuser(s) to demo practice
  ✓ Created 45 clients
  ✓ Created 922 sessions across 45 clients
  ✓ Created capacity periods (10 h/week, later 18 h/week)
  ✓ Created 108 clinical notes
  ✓ Created 627 session logs
  ✓ Created 45 client profiles
  ✓ Created 70 GebüH service entries
  ✓ Created 419 invoices
  ✓ Created 6 pending calendar events
  ✓ Created 8 inquiries
  ✓ Created 6 todos
  ✓ Created 95 expenses (0 already existed)
  ✓ Created 8 time-off entries
✅ Seeded: 45 clients, 922 sessions, 419 invoices, 6 pending events, 8 inquiries, 6 todos, expenses
```

---

## 5 — Open the app

Go to **http://localhost:8000** and log in with the credentials you just created.

You'll land on the **dashboard** showing the demo practice — this year's revenue and
profit, the week's sessions, and a status overview of every invoice.

---

## What to explore

### Dashboard

The dashboard is the daily starting point. It shows:

- **Stats strip** — this year's revenue and profit, outstanding invoice total, and time off used
- **This Week** — this week's sessions (Mon–Sun) plus any tasks due today or overdue
- **Capacity Monitoring** — session utilisation vs. target hours (only shown once a monthly target is set in Practice settings)
- **All-time status overview** — invoice counts by Draft/Sent/Paid/Cancelled, plus the 10 most recent invoices

Revenue charts and trend breakdowns live on the **Analytics** page, not the dashboard —
see below. Switch to **Privacy mode** (toggle in the top bar) to blur client names — useful
when working in a shared space.

### Focus Queue (`/focus/`)

The working surface for everything that needs doing. Manual tasks sit alongside
signals the app raises for itself — a session without a log, an invoice that was
never sent or never paid, a pending backup checklist, an open supervision topic —
as real rows you can tick off. Filter by type along the top, and snooze anything
that isn't for today (`+1d` / `+3d` / `+1w`).

The system rows are created by the hourly `run_scheduled_jobs` timer in production.
A freshly seeded dev instance only has the six manual demo tasks until you run the
sync once yourself:

```bash
./dev.py manage sync_focus_queue_tasks
```

### Client list (`/clients/`)

Clients are grouped into three buckets:

- **⚠️ Needs Attention** — clients with system tags like `missing-session-log`,
  `incomplete-intake`, or `no-next-session`
- **✅ Active** — regular clients with recent sessions
- **💤 Inactive** — archived or paused clients

Click any client to see their full record: session history, revenue, clinical
protocol tab, tags, and document uploads.

### Invoices (`/invoices/`)

The invoice list shows all drafts, sent, and paid invoices. Open one to see the
line items (session date, duration, rate). From the detail view you can:

- **Download PDF** — bilingual DE/EN invoice, ready to send
- **Send by email** — if email is configured (see `.env.example`)
- **Mark as paid** — records the payment date

The demo has invoices in all four states (Draft / Sent / Paid / Cancelled),
so you can see what each looks like.

### Batch invoicing (`/billing/`)

At the end of a billing period, use batch invoicing to create drafts for all
clients with unbilled sessions in one go. `/billing/` opens the current month;
**Open billing** (`/billing/open/`) lists every month that still has unresolved
items, one row per client, so nothing gets left behind.

### Analytics (`/analytics/`)

The analytics dashboard has four tabs:

- **Revenue** — revenue vs. expenses vs. withdrawals, profit trend, year-over-year
  comparison
- **Clients** — top clients by revenue, session heatmap
- **Capacity** — session capacity utilisation, cancellation rate trend, target
  hours vs. actual (holiday-aware, Berlin public holidays)
- **Expenses** — expense breakdown by category

Use the time-period filter at the top to zoom into a quarter or custom date range.

### Inquiry pipeline (`/inquiries/`)

Tracks potential new clients from first contact through to accepted or declined.
The demo has 8 fictional inquiries at various stages, so the funnel view is
populated.

---

## Reset and re-seed

If you want a fresh start:

```bash
./dev.py manage seed_sample_data --clear
./dev.py manage seed_sample_data
```

`--clear` removes all seeded data (identified by the fictional names — real client
data in other practices is never touched). Re-running without `--clear` is
idempotent: it does nothing if demo data already exists.

---

## Moving to real use

When you're ready to use this for an actual practice:

1. **Copy `.env.example` to `.env`** and fill in:
   - `DJANGO_SECRET_KEY` — generate with the one-liner in the file
   - `FERNET_KEY` — required for encrypted clinical notes (Art. 9 DSGVO data)
   - `POSTGRES_PASSWORD` — use a strong password
   - `MY_PRACTICE_DATA_DIR` — an absolute path outside the repo for backups and media

2. **Restart** to load the new environment:

   ```bash
   ./dev.py restart --force
   ```

3. **Create your practice** with the setup wizard:

   ```bash
   ./dev.py manage setup_practice
   ```

   This prompts for your name, address, bank details, and tax status, then
   creates the practice and links it to your account. Logo, signature, and
   email templates can be added afterwards in the admin.

4. **Clear demo data** once you no longer need it:

   ```bash
   ./dev.py manage seed_sample_data --clear
   ```

5. Set up **backups** before adding real data — see [BACKUP_SETUP.md](BACKUP_SETUP.md).

---

## Stopping and restarting

```bash
./dev.py start          # start containers
./dev.py restart        # restart Django (picks up code changes)
./dev.py restart --force  # full down/up (reloads .env)
./dev.py logs -f        # tail logs
```

Data lives in Docker volumes (`postgres18_data`) and the `MY_PRACTICE_DATA_DIR`
directory, so it survives restarts.

---

## Troubleshooting

**`ModuleNotFoundError: No module named 'nh3'` (or any missing package)**

The running container was built from a cached image that predates a dependency
update. Force a rebuild:

```bash
./dev.py start --build
```

**Container starts but app is unreachable at localhost:8000**

Check the logs for startup errors:

```bash
./dev.py logs -f
```

**`WARN: "FOO_VAR" variable is not set`**

Warnings about `EMAIL_HOST_USER`, `FERNET_KEY`, etc. are expected on a demo run
— those features are disabled when the vars are absent. Set them in `.env` only
when you need email sending or encrypted clinical notes.
