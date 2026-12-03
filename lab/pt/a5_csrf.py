"""A-5: every route refuses a POST without a CSRF token, and one with another session's token."""

import concurrent.futures as cf
import sys
from collections import Counter

from routes import routes
from web import Session

admin = Session()
admin.login("admin", "lab-Passw0rd-only")
other = Session()
other.get("/accounts/login/")
foreign_token = other.cookies["csrftoken"]
rs = [r for r in routes() if r["path"] not in ("/accounts/login/",)]
print(len(rs), "routes")


def post_without(r):
    s = Session()
    s.cookies = dict(admin.cookies)
    return r, s.request(
        "POST", r["path"], form={"x": "1"}, headers={"Referer": "https://practice.lab.test/"}
    )


def post_foreign_token(r):
    s = Session()
    s.cookies = dict(admin.cookies)
    return r, s.request(
        "POST",
        r["path"],
        form={"x": "1", "csrfmiddlewaretoken": foreign_token},
        headers={"Referer": "https://practice.lab.test/"},
    )


bad = []
for label, fn in (("no token", post_without), ("another session's token", post_foreign_token)):
    with cf.ThreadPoolExecutor(8) as ex:
        results = list(ex.map(fn, rs))
    print(label, dict(Counter(resp.status for _, resp in results)))
    for r, resp in results:
        if resp.status != 403:
            bad.append((label, resp.status, r["path"], r["name"]))
for b in bad:
    print("NOT 403:", b)
print("FAILURES:", len(bad))
sys.exit(1 if bad else 0)
