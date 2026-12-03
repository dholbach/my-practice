"""I-2: crawl every GET route as admin and look for the marker payload unescaped."""

import concurrent.futures as cf
import re
import sys

from routes import routes, with_id
from web import Session

admin = Session()
admin.login("admin", "lab-Passw0rd-only")
admin.post("/practice/switch/demo/", {})
SKIP = ("/accounts/logout/", "/admin/logout/", "/practice/switch/")
paths = []
for r in routes():
    if r["path"].startswith(SKIP) or r["pattern"].startswith(("media/", "admin/")):
        continue
    if "<int:" in r["pattern"]:
        paths += [with_id(r, v) for v in (1, 2, 3, 5)]
    elif "<" not in r["pattern"]:
        paths.append("/" + r["pattern"])
    else:
        paths.append(r["path"])
paths = sorted(set(paths))
print(len(paths), "paths")


def fetch(p):
    s = Session()
    s.cookies = dict(admin.cookies)
    try:
        r = s.get(p, timeout=60)
    except Exception as exc:  # a slow PDF or export
        return p, None, repr(exc)
    return p, r, None


raw, escaped, errors, statuses = [], [], [], {}
with cf.ThreadPoolExecutor(8) as ex:
    for p, r, err in ex.map(fetch, paths):
        if err:
            errors.append((p, err))
            continue
        statuses[r.status] = statuses.get(r.status, 0) + 1
        ct = r.header("content-type") or ""
        if "html" in ct or "json" in ct or "javascript" in ct:
            t = r.text
            if re.search(r"<ptxss", t):
                raw.append((p, r.status, ct))
            elif (
                "&lt;ptxss" in t
                or "\\u003Cptxss" in t
                or "\\u003cptxss" in t
                or "&#x27;&gt;&lt;ptxss" in t
            ):
                escaped.append(p)
print("statuses:", statuses)
print("pages showing the payload escaped:", len(escaped))
print("transport errors:", errors[:5])
for x in raw:
    print("RAW PAYLOAD:", x)
print("FAILURES:", len(raw))
sys.exit(1 if raw else 0)
