"""Z-1: carol (practice Beta only) requests object ids that belong to other practices.

Oracle: for every GET route with an integer id, carol's response to an id must look like her
response to an id that does not exist (999999). A status that differs is a candidate; the
ids she owns (her client) are excluded. Ground truth ids come from the demo practice's 45
clients and everything hanging off them.
"""

import concurrent.futures as cf
import sys
from collections import defaultdict

from routes import routes, with_id
from web import Session

IDS = [1, 2, 3, 4, 5, 7, 10, 20, 46 + 1, 60, 100, 250]
OWN_CLIENT = 46  # carol's BB-1 (checked in the fixture output); routes taking a client id skip it
carol = Session()
carol.login("carol", "lab-Passw0rd-carol")
admin = Session()
admin.login("admin", "lab-Passw0rd-only")

rs = [r for r in routes(skip_admin=True) if "<int:" in r["pattern"]]
print(len(rs), "GET routes with an integer id")


def fetch(sess, path):
    s = Session()
    s.cookies = dict(sess.cookies)
    return s.get(path, timeout=30)


def probe(item):
    r, value = item
    path = with_id(r, value)
    c = fetch(carol, path)
    return r, value, path, c.status, len(c.body), c.header("location")


baseline = {}
with cf.ThreadPoolExecutor(8) as ex:
    for r, _value, _path, status, _size, loc in ex.map(probe, [(r, 999999) for r in rs]):
        baseline[r["pattern"]] = (status, loc)
    results = list(ex.map(probe, [(r, v) for r in rs for v in IDS]))

flagged = defaultdict(list)
for r, value, _path, status, size, loc in results:
    b_status, b_loc = baseline[r["pattern"]]
    if (status, loc) != (b_status, b_loc):
        flagged[r["pattern"]].append((value, status, size))
print(
    "routes where carol's response to some id differs from her response to a missing id:",
    len(flagged),
)
for pattern, rows in sorted(flagged.items()):
    print(
        f"  {pattern}  baseline={baseline[pattern]}  differing: {rows[:6]}{' ...' if len(rows) > 6 else ''}"
    )
sys.exit(1 if flagged else 0)
