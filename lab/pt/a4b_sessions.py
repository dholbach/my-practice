"""A-2 recovery codes are single-use; A-4 a password change ends the user's other sessions."""

import re
import subprocess
import sys
from pathlib import Path

from web import Session

L = str(Path(__file__).resolve().parents[1] / "tools" / "lab-exec.py")


def shell(code):
    """Run Django shell code in the lab VM (written to a file first: the guest agent has no stdin)."""
    import os
    import tempfile

    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as fh:
        fh.write(code)
    P = L.replace("lab-exec.py", "lab-put.py")
    subprocess.run(["python3", P, fh.name, "/home/lab/_pt_shell.py"], capture_output=True)
    subprocess.run(["python3", L, "chown lab:lab /home/lab/_pt_shell.py"], capture_output=True)
    out = subprocess.run(
        [
            "python3",
            L,
            "--timeout",
            "120",
            "--user",
            "lab",
            "cd ~/my-practice && ./prod.py manage shell < ~/_pt_shell.py 2>&1 | tail -12",
        ],
        capture_output=True,
        text=True,
    )
    os.unlink(fh.name)
    return out.stdout


fail = []
# clear throttles and get fresh recovery codes for admin
out = shell("""
from my_practice.models import LoginThrottle
from my_practice.models.two_factor import TwoFactorDevice
from my_practice.utils.two_factor import new_recovery_codes
LoginThrottle.objects.all().delete()
d = TwoFactorDevice.objects.get(user__username="admin")
print("CODES", " ".join(new_recovery_codes(d)))
""")
codes = re.search(r"CODES (.+)", out).group(1).split()
print(len(codes), "recovery codes")

s = Session()
r = s.login("admin", "lab-Passw0rd-only")
v = r.header("location")
r = s.post(v, {"code": codes[0]})
print("recovery code 1, first use:", r.status, r.header("location"))
if r.status != 302 or "verify" in (r.header("location") or ""):
    fail.append("recovery code did not sign in")
s2 = Session()
r = s2.login("admin", "lab-Passw0rd-only")
v = r.header("location")
r = s2.post(v, {"code": codes[0]})
d, p = s2.final("/dashboard/")
print("recovery code 1, second use:", r.status, "->", p)
if p.startswith("/dashboard"):
    fail.append("recovery code usable twice")
s3 = Session()
r = s3.login("admin", "lab-Passw0rd-only")
v = r.header("location")
r = s3.post(v, {"code": codes[1]})
d, p = s3.final("/dashboard/")
print("recovery code 2 in a new session:", p)
if not p.startswith("/dashboard"):
    fail.append("a second, unused recovery code did not work")

# A-4: password change ends other sessions
a = Session()
a.login("thr7", "lab-Passw0rd-thr")
d, p = a.final("/dashboard/")
print("thr7 session before password change ->", p)
shell("""
from django.contrib.auth import get_user_model
u = get_user_model().objects.get(username="thr7"); u.set_password("lab-Passw0rd-new"); u.save(); print("changed")
""")
d, p = a.final("/dashboard/")
print("thr7 old session after the password change ->", p)
if not p.startswith("/accounts/login"):
    fail.append("old session survives a password change")
print("FAILURES:", fail or "none")
sys.exit(1 if fail else 0)
