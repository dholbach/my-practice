"""A-4: session cookie flags, fixation, and logout really ending the session."""

import re
import sys

from web import Session

fail = []
s = Session()
r = s.get("/accounts/login/")
pre = dict(s.cookies)
r = s.login("admin", "lab-Passw0rd-only")
post = dict(s.cookies)
raw = s.request("GET", "/dashboard/")
print("session cookie before login:", "sessionid" in pre, "after:", "sessionid" in post)
if "sessionid" in pre and pre["sessionid"] == post.get("sessionid"):
    fail.append("A-4 fixation: session id kept across login")
# cookie flags: look at the Set-Cookie of the login response itself
s2 = Session()
s2.get("/accounts/login/")


# re-do the login keeping the raw Set-Cookie lines
def raw_cookies():
    import urllib.parse

    from web import HOST, IP, _Conn

    s3 = Session()
    s3.get("/accounts/login/")
    body = urllib.parse.urlencode(
        {
            "username": "admin",
            "password": "lab-Passw0rd-only",
            "csrfmiddlewaretoken": s3.cookies["csrftoken"],
        }
    )
    c = _Conn(IP, 443, timeout=15)
    c.request(
        "POST",
        "/accounts/login/",
        body=body,
        headers={
            "Host": HOST,
            "Cookie": f"csrftoken={s3.cookies['csrftoken']}",
            "Content-Type": "application/x-www-form-urlencoded",
            "Referer": f"https://{HOST}/accounts/login/",
        },
    )
    r = c.getresponse()
    r.read()
    return [v for k, v in r.getheaders() if k.lower() == "set-cookie"]


for line in raw_cookies():
    print("Set-Cookie:", re.sub(r"=[^;]+", "=…", line, count=1))
    if line.startswith("sessionid"):
        fail.extend(
            f"A-4 sessionid lacks {flag}"
            for flag in ("Secure", "HttpOnly", "SameSite")
            if flag.lower() not in line.lower()
        )
# logout ends the session server-side
old = dict(s.cookies)
s.post("/accounts/logout/", {})
replay = Session()
replay.cookies = old
r, path = replay.final("/dashboard/")
print("old cookie after logout ->", r.status, path)
if path.startswith("/dashboard"):
    fail.append("A-4 session still valid after logout")
print("FAILURES:", fail or "none")
sys.exit(1 if fail else 0)
