"""Z-1b: carol POSTs (valid CSRF token) to every route with an integer id, for ids of other
practices. Same oracle as z1_idor.py: her answer must match her answer for a missing id."""

import concurrent.futures as cf
import sys
from collections import defaultdict

from routes import routes, with_id
from web import Session

IDS = [1, 2, 3, 5, 10, 20, 60, 100]
carol = Session()
carol.login("carol", "lab-Passw0rd-carol")
token = carol.cookies["csrftoken"]
rs = [r for r in routes(skip_admin=True) if "<int:" in r["pattern"]]


def probe(item):
    r, value = item
    s = Session()
    s.cookies = dict(carol.cookies)
    resp = s.post(with_id(r, value), {"confirm": "yes"}, token=token, timeout=30)
    loc = resp.header("location")
    return r["pattern"], value, resp.status, (loc or "").replace(str(value), "<id>")


with cf.ThreadPoolExecutor(8) as ex:
    base = {p: (st, loc) for p, v, st, loc in ex.map(probe, [(r, 999999) for r in rs])}
    results = list(ex.map(probe, [(r, v) for r in rs for v in IDS]))
flagged = defaultdict(list)
for p, v, st, loc in results:
    b = base[p]
    if (st, loc.replace("999999", "<id>")) != (b[0], b[1].replace("999999", "<id>")):
        flagged[p].append((v, st, loc))
print(len(rs), "routes;", len(flagged), "differ from the missing-id answer")
for p, rows in sorted(flagged.items()):
    print(f"  {p} baseline={base[p]} differing={rows[:4]}")
sys.exit(1 if flagged else 0)
