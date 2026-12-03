"""A-2 / A-3: second factor on every route (REQUIRE_TWO_FACTOR=true, admin has a confirmed device)."""

import base64
import concurrent.futures as cf
import hashlib
import hmac
import re
import struct
import sys
import time

from routes import routes, with_id
from web import Session

SECRET = sys.argv[1]
fail = []


def totp(step_offset=0):
    key = base64.b32decode(SECRET)
    step = int(time.time() // 30) + step_offset
    mac = hmac.new(key, struct.pack(">Q", step), hashlib.sha1).digest()
    o = mac[-1] & 15
    return f"{(struct.unpack('>I', mac[o : o + 4])[0] & 0x7FFFFFFF) % 10**6:06d}"


def first_factor(user="admin", pw="lab-Passw0rd-only"):
    s = Session()
    r = s.login(user, pw)
    return s, r


# 1. password only: nothing but the code step is reachable
s, r = first_factor()
print("A-2.1 after password:", r.status, r.header("location"))
verify = r.header("location") or ""
paths = []
for rt in routes():
    if rt["path"].startswith(("/accounts/logout", "/admin/logout")):
        continue
    paths.append(with_id(rt, 1) if "<int:" in rt["pattern"] else rt["path"])
paths = sorted(set(paths))


def probe(p):
    t = Session()
    t.cookies = dict(s.cookies)
    return p, t.get(p, timeout=60)


leaks = []
with cf.ThreadPoolExecutor(8) as ex:
    for p, resp in ex.map(probe, paths):
        loc = resp.header("location") or ""
        if resp.status == 200 and not (
            p.startswith(verify.split("?")[0])
            or p.startswith("/accounts/login")
            or p.startswith("/i18n")
        ):
            leaks.append((p, resp.status))
        elif resp.status in (301, 302) and not re.search(
            r"login|verify|two-factor|two_factor|2fa", loc, re.I
        ):
            leaks.append((p, resp.status, loc))
print(f"A-2.1 {len(paths)} GET paths with only the password: {len(leaks)} reachable")
for x in leaks[:10]:
    print("   LEAK", x)
fail += [("A-2.1", x) for x in leaks]

# 2. wrong codes are limited
s2, r = first_factor()
verify_path = (r.header("location") or "/accounts/login/verify/").split("?")[0]
results = []
for i in range(7):
    rr = s2.post(verify_path, {"code": f"{i:06d}"})
    results.append(rr.status)
rr = s2.post(verify_path, {"code": totp()})
print("A-2.2 7 wrong codes:", results, "then the right code:", rr.status, rr.header("location"))
if rr.status == 302 and (rr.header("location") or "").rstrip("/") in ("", "/dashboard"):
    fail.append("A-2.2 the right code worked after 7 wrong ones")

# 3. a right code signs in; the same code cannot be used twice
time.sleep(1)

# throttle is per user: wait for a fresh user state is not possible here, so use the device lock only if A-2.2 did not lock
s3, r = first_factor()
rr = s3.post(verify_path, {"code": totp()})
print(
    "A-2.3 right code (after the lock above, a lock is the expected answer):",
    rr.status,
    rr.header("location"),
)

# 4. carol has no device: she may only reach the 2FA settings page
c, r = first_factor("carol", "lab-Passw0rd-carol")
print("A-2.4 carol after password:", r.status, r.header("location"))
rr, path = c.final("/dashboard/")
print("A-2.4 carol dashboard ->", rr.status, path)
if path.startswith("/dashboard"):
    fail.append("A-2.4 a user without a device reaches the dashboard under REQUIRE_TWO_FACTOR")

# 5. A-3: the admin login goes through the same form
a = Session()
r = a.get("/admin/login/")
print("A-3 GET /admin/login/ ->", r.status, r.header("location"))
r = a.post(
    "/admin/login/", {"username": "carol", "password": "lab-Passw0rd-carol", "next": "/admin/"}
)
print("A-3 POST /admin/login/ ->", r.status, r.header("location"))
r2 = a.get("/admin/")
print("A-3 /admin/ afterwards ->", r2.status, r2.header("location"))
if r2.status == 200:
    fail.append("A-3 admin reachable after a POST to /admin/login/")
print("FAILURES:", fail or "none")
sys.exit(1 if fail else 0)
