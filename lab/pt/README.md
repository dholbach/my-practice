# Pen-test harness

Scripts from the 2026 penetration test of the production configuration (#784), run against the
lab VM (`../README.md`) from the laptop. Stdlib only. Every connection goes through
`rail.check()`, which refuses any target outside `192.168.122.0/24` (and the laptop itself).
Demo data only.

## Setups (one snapshot each, `../tools/snap.sh NAME`)

`A-lan` (setup option 3), `B-proxy` (`../tools/lab-mode-proxy.sh`: Caddy `tls internal`, loopback
bind), `two-practices` (`fixture_two_practices.py`), `B-2fa` (`fixture_2fa.py`, then
`REQUIRE_TWO_FACTOR=true`). Fixtures run in the VM: `./prod.py manage shell < fixture_x.py`
(put the file there with `../tools/lab-put.py`). Set `PT_TOTP_SECRET` (`fixture_2fa.py` writes it to `/tmp/pt-totp-secret` in the app
container: `docker exec my-practice-django cat /tmp/pt-totp-secret`) so `web.Session.login` completes the second factor.

## Tests

| Script | ID | Needs |
| --- | --- | --- |
| `a1_throttle.py` | A-1 login throttle and bypass spellings | `fixture_throttle_users.py` |
| `a2_twofactor.py SECRET` | A-2, A-3 second factor on every route | `B-2fa` |
| `a4_sessions.py`, `a4b_sessions.py` | A-4 cookie flags, logout, password change; recovery codes | `B-2fa` |
| `a5_csrf.py` | A-5 every route refuses a POST without a token | |
| `z1_idor.py`, `z1b_post.py` | Z-1 another practice's ids, GET and POST | `two-practices` |
| `z2_i1_files.py` | Z-2 file access, I-1 upload corpus (`corpus.py`) | |
| `i2_xss.py` | I-2 marker payload crawl | `fixture_xss.py` |
| `i4_csv.py`, `i5_redirect.py`, `i6_fuzz.py` | I-4 bank CSV, I-5 redirects, I-6 hostile values | |
| `c_recon.sh`, `c3.sh` | C-1..C-4 read-only recon inside the VM | |

`routes.txt` is the URL list of the release under test; regenerate it with a `manage shell` script
that walks `get_resolver().url_patterns` (see `routes.py` for the format) when routes change.

A tool that cannot fail proves nothing: run each against a build from before the fix it checks
before trusting a pass. Unfixed findings do not go in the public repository.
