# Security Configuration

## Environment Variables

The project uses `python-dotenv` for environment variables. A `.env` file in the root directory
is loaded automatically.

### Development Setup

1. Copy `.env.example` to `.env`:
   ```bash
   cp .env.example .env
   ```

2. Adjust the values in `.env` (especially the database password)

### Required Environment Variables

#### Django Core
- `DJANGO_SECRET_KEY`: Secret key for Django (at least 50 characters, random)
- `DJANGO_DEBUG`: `True` for development, `False` for production
- `DJANGO_ALLOWED_HOSTS`: Comma-separated list of allowed hosts (e.g. `example.com,www.example.com`)
- `SECURE_SSL_REDIRECT`: `true` if this instance is reachable over HTTPS (public deployment, or behind a TLS-terminating reverse proxy) — enables HTTPS redirect, secure cookies, and HSTS. Leave `false` (default) for a plain-HTTP LAN deployment. Only takes effect when `DJANGO_DEBUG=False`.
- `MY_PRACTICE_BIND_ADDRESS`: the host address `docker-compose.prod.yml` publishes port 8000 on — `127.0.0.1` (default) or `0.0.0.0`. See [Network exposure](#network-exposure).

#### Database
- `POSTGRES_DB`: Database name (default: `my_practice`)
- `POSTGRES_USER`: Database user (default: `my_practice`)
- `POSTGRES_PASSWORD`: Database password (CHANGE THIS!)
- `POSTGRES_HOST`: Database host (default: `localhost`)
- `POSTGRES_PORT`: Database port (default: `5432`)

#### Email (Optional - Proton Bridge)
- `USE_PROTON_BRIDGE`: `true` to enable SMTP
- `EMAIL_HOST`: SMTP host (default: `127.0.0.1`, or `host.docker.internal` in production). Proton Bridge's self-signed certificate is accepted only from this machine (`localhost`, a loopback address, `host.docker.internal`); any other host needs a valid certificate
- `EMAIL_PORT`: SMTP port (default: `1025`)
- `EMAIL_HOST_USER`: Proton email address
- `EMAIL_HOST_PASSWORD`: Proton Bridge password
- `DEFAULT_FROM_EMAIL`: Sender email address
- `EMAIL_BULK_PAUSE_SECONDS`: pause between messages of a bulk send such as the time-off notice (default: `1.5`)
- `EMAIL_BULK_MAX_CONSECUTIVE_FAILURES`: a bulk send stops after this many failures in a row (default: `3`)

#### Google Calendar (Optional)
- `GOOGLE_CALENDAR_CLIENT_ID`: OAuth2 client ID
- `GOOGLE_CALENDAR_CLIENT_SECRET`: OAuth2 client secret

## Production Security Checklist

### Before Deployment

1. **Generate secret key**:
   ```python
   from django.core.management.utils import get_random_secret_key
   print(get_random_secret_key())
   ```

2. **Set environment variables**:
   ```bash
   DJANGO_SECRET_KEY=<generated-secret-key>
   DJANGO_DEBUG=False
   DJANGO_ALLOWED_HOSTS=yourdomain.com,www.yourdomain.com
   SECURE_SSL_REDIRECT=true  # only if this instance is reachable over HTTPS
   POSTGRES_PASSWORD=<secure-random-password>
   REQUIRE_TWO_FACTOR=true   # if the instance is reachable from the internet
   ```

3. **Run security check**:
   ```bash
   ./dev.py manage check --deploy
   ```
   Should show no errors (warnings in development are normal).

### Automatic Production Security Settings

When `DEBUG=False`, the following are always enabled:

- ✅ **Security Headers**: `SECURE_CONTENT_TYPE_NOSNIFF = True`, `X_FRAME_OPTIONS = "DENY"`

HTTPS-dependent settings are gated behind `SECURE_SSL_REDIRECT` (env var, default `false`) instead
of being tied to `DEBUG=False` directly — the app is commonly run on a plain-HTTP LAN or behind a
reverse proxy that terminates TLS itself, where redirecting to HTTPS or marking cookies `Secure`
would break the app. **If this instance is reachable over HTTPS** (public deployment, or a
TLS-terminating reverse proxy in front of it), set `SECURE_SSL_REDIRECT=true` in `.env` to enable:

- **HTTPS Redirect**: `SECURE_SSL_REDIRECT = True`
- **Secure Cookies**: `SESSION_COOKIE_SECURE = True`, `CSRF_COOKIE_SECURE = True`
- **HSTS**: `SECURE_HSTS_SECONDS = 31536000` (1 year), `SECURE_HSTS_INCLUDE_SUBDOMAINS = True`, `SECURE_HSTS_PRELOAD = True`

Left unset (the default), the app assumes plain HTTP and none of the above apply.

### Database Constraints

- ✅ **Invoice Number Uniqueness**: DB-level constraint prevents duplicates

### Additional Security Measures

#### Sign-in
- 5 failed password attempts for a username (per address) lock it for 15 minutes;
  sessions end after `DJANGO_SESSION_IDLE_HOURS` (8) without activity
- **Two-factor sign-in** (TOTP authenticator app): each user can turn it on under
  practice menu → *Two-factor sign-in*; `REQUIRE_TWO_FACTOR=true` makes it mandatory.
  After the password, the session is not signed in until a valid 6-digit code (or a
  single-use recovery code) is entered; code attempts are limited the same way, a
  code cannot be used twice, and the secret is stored Fernet-encrypted
- `/admin/login/` redirects to the same sign-in, so the admin is not a way around
  the attempt limit or the second factor
- Lost phone *and* recovery codes: `./prod.py manage two_factor_reset <username>`
  (needs shell access to the server)
- Forgotten password: `./prod.py manage changepassword <username>` (`./dev.py manage
  changepassword <username>` on a development stack). There is no reset by email: the
  flow Django offers would be an anonymous, unthrottled page whose mailed link is built
  from the request's Host header, for an installation with one owner who has shell access

#### PII Commit Guard (pre-commit)
- `scripts/check_pii.py` runs in the pre-commit hook and blocks commits whose
  staged changes contain terms from a **local, untracked denylist**
- Denylist location: `.git/pii-denylist` (one term per line, `#` comments,
  case-insensitive substring match) — it holds the sensitive strings themselves,
  so it must never be committed; keeping it inside `.git/` makes that impossible
- No denylist present → the check passes silently (contributors are unaffected)
- Install the hooks with `./dev.py install-hooks`; until that is run, none of
  them fire. `.pre-commit-config.yaml` is the only hook mechanism — a second
  one via `core.hooksPath` silently disables it (see CODEBASE_STANDARDS.md)
- Secret scanning does not rely on the hook alone: CI runs `gitleaks detect`
  over the full git history on every PR and every push to `main`
- Full-tree audit: `python3 scripts/check_pii.py --all`
- Populate it with real client names, payer names, addresses, and distinctive
  client codes for your own installation

#### Static Files
- Production uses WhiteNoise with `CompressedManifestStaticFilesStorage`
- Development uses simple storage (no caching)

#### Middleware
- CSRF Protection enabled (`CsrfViewMiddleware`)
- Clickjacking Protection (`XFrameOptionsMiddleware`)
- Security Middleware for HTTPS/headers (`SecurityMiddleware`)

#### Logging
- Email backend logs to console (DEBUG level)
- Configurable in `settings.py` → `LOGGING`

## Dev Container Privileges

`docker-compose.yml` runs `django`, `tools`, `tailwind` and the one-shot
`compile-messages` as `MY_PRACTICE_UID:MY_PRACTICE_GID` (default 1000:1000), with every
capability dropped and `no-new-privileges` set. Before they start, the one-shot
`fix-ownership` service hands them anything under `./app`, the media directory and their
volumes that belongs to another user. It runs as root with only the capabilities it needs
and no network. `postgres` keeps only the five capabilities its entrypoint needs to hand
the data directory to the postgres user and drop to it.

`django` is the only container that serves requests and parses uploads, so it mounts
`./app` read-only: code running there can't edit the source gunicorn reloads from or slip
a change into a commit. Everything that writes to `./app` (`./dev.py test`, `lint`,
`makemigrations`, `i18n`, `shell`) runs in `tools`, which serves nothing. `tailwind` and
`compile-messages` have no network. The repo root is mounted read-only at `/repo` for the
release guardrails, with `.env`, `.git`, `docs/`, `memory/` and `.claude/` masked.

This limits a compromised upload parser; it doesn't contain it. `django` can still write
the data directories (media, documents, questionnaires) and it can read `FERNET_KEY`.
`network_mode: host` stays because Proton Bridge listens on the host's loopback, so the
host's loopback services remain reachable too.

## Database Roles

The database container is set up with `POSTGRES_USER`, a superuser. The application does not
use it: `./prod.py start` and `update` create `POSTGRES_APP_USER` (default `my_practice_app`,
password `POSTGRES_APP_PASSWORD`, generated into `.env`) as an unprivileged role that owns the
database, and the `django` container connects as that. `restore` loads a dump as the same role.
So a compromised application, or a hostile dump handed to `restore`, cannot run programs in the
database container (`COPY ... PROGRAM`) or read its files. psql would also run its own backslash
commands from a dump (`\!` runs a shell, `\c` reconnects, as the superuser too, because the image
trusts local connections), so `restore` refuses any dump that holds one besides pg_dump's own
`\restrict`/`\unrestrict` lines. The superuser stays for the database
container itself and for the one-off role set-up. `backup` still dumps as the superuser (a read).

## Known Limits

Found in the 2026 penetration test (#784) and accepted for an installation run by one practitioner:

- **The sign-in lockout can be triggered by anyone.** Five failed passwords lock a username for
  15 minutes for everyone coming from the same address. Behind a reverse proxy that is
  every visitor, so anyone who can reach the sign-in page can keep an account locked (they
  cannot get in). If it happens, wait, or clear the table: `./prod.py manage shell`, then
  `from my_practice.models import LoginThrottle; LoginThrottle.objects.all().delete()`.
  Keep the app off the public internet, or behind a VPN, if that matters to you.
- **The app container may connect anywhere.** It needs Google (calendar) and your mail server,
  so Docker's default network is left as is. A compromised app process could also reach other
  services on the host's addresses. A host firewall rule on the Docker bridge, or an egress
  proxy, narrows it if you want that.
- **Image scans** (trivy) of the release image and of `postgres:18-alpine` show only operating
  system packages without a fix upstream or fixed in a newer base-image build; they are
  picked up when the base images are rebuilt and the pinned digests are bumped. The release
  image runs as root unless `docker-compose.prod.yml` sets `user:` (it does, 1000:1000).

## Verifying a Release Image

From the first release after v0.19.0, the image workflow stores a signed build-provenance attestation next to each
image in GitHub's registry. With the `gh` CLI you can check that the image you pulled was built
by this repository's workflow from the tag you expect:

```bash
gh attestation verify oci://ghcr.io/dholbach/my-practice:vX.Y.Z --repo dholbach/my-practice
```

`./prod.py update` pulls by tag and does not check this itself (it would need `gh` on every
host); older images have no attestation. Pinning the digest in `docker-compose.prod.yml` is the
stricter option.

## Verifying Security Headers

Source review cannot confirm that a reverse proxy preserves the headers Django sets, or that the
HTTPS-only behaviours take effect end to end. Run these against a **real HTTPS instance** (the
reverse-proxy setup, i.e. `SECURE_SSL_REDIRECT=true`). On a plain-HTTP LAN install several are
no-ops by design. Repeat after any reverse-proxy or TLS change; one run per deployment is enough.

```bash
HOST=https://your-instance.example
curl -sS -D- -o /dev/null "$HOST/accounts/login/" | grep -iE \
  'content-security-policy|set-cookie|strict-transport-security|x-content-type-options|x-frame-options|referrer-policy'
```

Expect, on that login response:

- **Content-Security-Policy** with `default-src 'self'`, `script-src 'self' 'nonce-…'` (a fresh
  nonce on every request — fetch twice and compare — and **no** `'unsafe-inline'`/`'unsafe-eval'`
  on `script-src`), and `frame-ancestors 'none'`. `style-src 'unsafe-inline'` is intentional.
- **Set-Cookie** for `csrftoken` with `Secure`; after sign-in, `sessionid` with `Secure`,
  `HttpOnly` and `SameSite=Lax`.
- **Strict-Transport-Security**: `max-age=31536000; includeSubDomains; preload`.
- **X-Content-Type-Options**: `nosniff`; **X-Frame-Options**: `DENY`; **Referrer-Policy**:
  `same-origin`.

Then confirm the runtime behaviours the headers above do not cover:

- **Sign-out clears stored data** (from v0.27.0): in browser devtools, the `POST /accounts/logout/`
  response carries `Clear-Site-Data: "storage"` — and it reaches the browser, not only gunicorn
  (some proxies strip unknown headers). This drops autosaved session-note drafts, which can hold
  clinical text; it needs a secure context, so it is a no-op over plain HTTP.
- **HTTP is redirected**: `curl -sS -D- -o /dev/null http://your-instance.example/accounts/login/`
  returns a permanent redirect (301, or 308 from proxies like Caddy) to the `https://` URL (the
  proxy must send `X-Forwarded-Proto: https`, overwriting any client value — see
  [Network Exposure](#network-exposure)).
- **Media needs auth**: an unauthenticated request to a `/media/…` URL redirects to login or is
  forbidden, never 200 with the file.
- **Removed routes stay gone**: `/accounts/password_reset/` returns 404 (no anonymous reset);
  `/accounts/password_change/` is not a live route.
- **Login lockout holds under load**: several concurrent bad logins for one test account lock it
  after 5 failures (~15 min) without letting a later attempt through.

## Shared Data

Tags and time-off entries are shared across practices on purpose (the practitioner's
absences, a tag vocabulary): any signed-in user of any practice can edit or delete them.
That fits an installation run by one practitioner. If one installation ever serves several
unrelated users, scope those two models to a practice first.

## Production Container Privileges

`docker-compose.prod.yml` runs `django` as `MY_PRACTICE_UID:MY_PRACTICE_GID` (default
1000:1000) with every capability dropped and `no-new-privileges`, for the same reason as the
dev stack: it parses uploads next to real data. A one-shot `fix-ownership` service (root,
only `CHOWN` and `DAC_READ_SEARCH`, no network) hands it the `staticfiles` volume and the
media, documents and questionnaires directories before it starts, which also covers
installations upgraded from a root-running version. `backups` stays read-only.

## Network Exposure

`docker-compose.prod.yml` publishes port 8000 on `MY_PRACTICE_BIND_ADDRESS`,
`127.0.0.1` unless `.env` says otherwise. `./prod.py setup` asks which of these
three setups you want and writes the values:

| Setup | `MY_PRACTICE_BIND_ADDRESS` | `SECURE_SSL_REDIRECT` | `DJANGO_ALLOWED_HOSTS` |
| --- | --- | --- | --- |
| Only this machine | `127.0.0.1` | `false` | `localhost,127.0.0.1` |
| HTTPS reverse proxy on this machine | `127.0.0.1` | `true` | the proxy's domain, plus `localhost,127.0.0.1` |
| Other devices on the network, plain HTTP | `0.0.0.0` | `false` | this machine's IP or hostname, plus `localhost,127.0.0.1` |

**The plain-HTTP network setup sends passwords, session cookies and client data
unencrypted** — anyone on the same network (a shared office, a café's Wi-Fi) can
read them. Use it only on a home network you trust; anywhere else, put a TLS
proxy in front, for example Caddy with its internal CA (`tls internal`) on the
same machine, and switch to the reverse-proxy row.

Docker's port publishing bypasses host firewalls such as ufw, so `0.0.0.0` is
reachable even when the firewall says otherwise. With `SECURE_SSL_REDIRECT=true`
Django trusts the `X-Forwarded-Proto` header; if port 8000 is also open on the
network, a client can skip the proxy and set that header itself. `./prod.py
start`/`update` warn about that combination. (A proxy on a *different* machine
needs a non-loopback address; restrict port 8000 to that machine in that case,
e.g. by binding to an interface only it can reach.)

**Upgrading from before v0.8.0**, when the port was published on every
interface: `./prod.py start` and `./prod.py update` add
`MY_PRACTICE_BIND_ADDRESS=0.0.0.0` to an `.env` that lacks it, so nothing that
worked stops working. Change it to `127.0.0.1` if only this machine or a proxy on
it needs the app.

## HTTPS Setup

### Local Development
No HTTPS needed (DEBUG=True disables HTTPS enforcing).

### Production
1. **SSL certificate**: Use Let's Encrypt (free, automatic)
2. **Reverse proxy**: Nginx/Caddy terminates HTTPS
3. **Django**: set `SECURE_SSL_REDIRECT=true`, which also turns on HSTS and secure cookies

### Reverse Proxy Example (Nginx)
```nginx
server {
    listen 443 ssl http2;
    server_name yourdomain.com;

    ssl_certificate /etc/letsencrypt/live/yourdomain.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/yourdomain.com/privkey.pem;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }

    location /static/ {
        alias /path/to/my-practice/app/staticfiles/;
    }
}
```

In `.env`, set `SECURE_SSL_REDIRECT=true` and add the proxy's domain to
`DJANGO_ALLOWED_HOSTS`. With `SECURE_SSL_REDIRECT=true` Django trusts the
`X-Forwarded-Proto` header to tell HTTPS from HTTP, so the proxy must always set
it (as `proxy_set_header ... $scheme` above does, overwriting anything the client
sent), and port 8000 must not be reachable except through the proxy — keep
`MY_PRACTICE_BIND_ADDRESS=127.0.0.1` (see [Network exposure](#network-exposure)).

**Do not add a `location /media/` alias.** Uploaded files — signed treatment
contracts, intake forms, doctors' letters, receipts — are Art. 9 health data
stored at predictable paths. Django serves them itself, only to a logged-in
member of the practice that owns each file; a web-server alias would hand them
to anyone who guesses a URL, without a login.

## Backup & Disaster Recovery

See [BACKUP_SETUP.md](../guides/BACKUP_SETUP.md) for:
- Automatic backups (DB + media)
- Retention policy (30 days rolling)
- Restore process

Only restore archives you made yourself. A database dump is SQL that replaces every record, so
a dump from someone else decides what your practice data is, even though `restore` runs it as the
unprivileged application role and refuses psql commands in it (see Database Roles). Keep the
backup directory owner-only (`backup` sets it to 0700).

## Security Audit

Run periodically:

```bash
# Django security check
./dev.py manage check --deploy

# Python dependency check
pip list --outdated

# Database integrity (dry run — reports without deleting)
./dev.py manage remove_financial_duplicates --dry-run
```

## Further Resources

- [Django Security Checklist](https://docs.djangoproject.com/en/stable/howto/deployment/checklist/)
- [OWASP Top 10](https://owasp.org/www-project-top-ten/)
- [Let's Encrypt](https://letsencrypt.org/)
