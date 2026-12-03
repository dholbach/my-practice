"""I-6: hostile values on every route (GET query and POST form, valid CSRF): no 5xx, no traceback."""

import concurrent.futures as cf
import sys
from collections import Counter

from routes import routes, with_id
from web import Session

admin = Session()
admin.login("admin", "lab-Passw0rd-only")
admin.post("/practice/switch/demo/", {})
token = admin.cookies["csrftoken"]
SKIP = ("/accounts/logout/", "/admin/logout/", "/practice/switch/", "/bank/import/", "/i18n/")
GARBAGE = {
    "q": "A" * 3000,
    "search": "' OR 1=1 --",
    "page": "-1",
    "page_size": "99999999999",
    "sort": "-;DROP",
    "order": "\x00",
    "year": "abc",
    "month": "13",
    "date": "9999-99-99",
    "start": "0000-00-00",
    "end": "x",
    "status": "<x>",
    "client": "-1",
    "amount": "1e999",
    "next": "//evil",
    "from": "9" * 40,
    "to": "%",
    "tag": "\ud800".encode("utf-8", "surrogatepass").decode("latin-1"),
    "id": "0",
    "pk": "-5",
    "format": "../../etc/passwd",
    "type": "{{7*7}}",
    "code": "${7*7}",
}
paths = []
for r in routes(skip_admin=True):
    if r["path"].startswith(SKIP):
        continue
    if "<int:" in r["pattern"]:
        paths += [with_id(r, v) for v in (0, 99999999999999999999, 2147483648, 3)]
    else:
        paths.append(r["path"])
paths = sorted(set(paths))
print(len(paths), "paths ×", "GET + POST")


def hit(item):
    method, p = item
    s = Session()
    s.cookies = dict(admin.cookies)
    try:
        if method == "GET":
            from urllib.parse import urlencode

            resp = s.get(p + "?" + urlencode(GARBAGE), timeout=60)
        else:
            resp = s.post(p, dict(GARBAGE), token=token, timeout=60)
    except Exception as exc:
        return method, p, None, repr(exc)[:80]
    return (
        method,
        p,
        resp,
        ("traceback" if b"Traceback" in resp.body or b'File "/' in resp.body else ""),
    )


work = [(m, p) for p in paths for m in ("GET", "POST")]
counts, bad = Counter(), []
with cf.ThreadPoolExecutor(8) as ex:
    for m, p, resp, note in ex.map(hit, work):
        if resp is None:
            bad.append((m, p, "transport", note))
            continue
        counts[(m, resp.status // 100)] += 1
        if resp.status >= 500 or note:
            bad.append((m, p, resp.status, note))
print({f"{m} {c}xx": n for (m, c), n in sorted(counts.items())})
for b in bad:
    print("  5xx/leak:", b)
print("FAILURES:", len(bad))
sys.exit(1 if bad else 0)
