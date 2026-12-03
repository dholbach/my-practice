"""I-5: open-redirect corpus on every route that takes next-style parameters (login, language, practice switch)."""

import sys
from urllib.parse import quote, urlparse

from web import HOST, Session

PAYLOADS = [
    "//evil.example",
    "///evil.example",
    "\\\\evil.example",
    "/\\evil.example",
    "https://evil.example",
    "http://evil.example",
    "javascript:alert(1)",
    "//evil.example/%2f..",
    "/%09/evil.example",
    "/ /evil.example",
    "https:evil.example",
    f"https://{HOST}.evil.example",
    f"https://evil.example@{HOST}",
    f"//{HOST}@evil.example",
    "/\t/evil.example",
    "%2f%2fevil.example",
    "/%5cevil.example",
    "data:text/html,x",
    "\x00//evil.example",
    "https://evil.example\\@" + HOST,
]
fail = []


def offsite(loc):
    if not loc:
        return False
    u = urlparse(loc.replace("\\", "/"))
    return bool(u.netloc and u.netloc != HOST) or u.scheme in ("javascript", "data")


for p in PAYLOADS:
    s = Session()
    r = s.get("/accounts/login/?next=" + quote(p, safe=""))
    r = s.post(
        "/accounts/login/?next=" + quote(p, safe=""),
        {"username": "thr6", "password": "lab-Passw0rd-thr"},
    )
    loc = r.header("location")
    marker = "OFFSITE" if offsite(loc) else "ok"
    print(f"  login next={p!r:48} -> {r.status} {loc!r} {marker}")
    if offsite(loc):
        fail.append(("login", p, loc))
    # language switch and others that take next
    for path, form in (("/i18n/setlang/", {"language": "en", "next": p}),):
        r = s.post(path, form)
        loc = r.header("location")
        if offsite(loc):
            fail.append((path, p, loc))
        print(f"    {path} next -> {r.status} {loc!r}")
print("FAILURES:", fail or "none")
sys.exit(1 if fail else 0)
