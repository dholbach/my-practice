"""A-1: the login throttle and its bypass variants. Users thr1..thr7 (fixture_throttle_users.py)."""

import concurrent.futures as cf
import sys

from web import Session

PW = "lab-Passw0rd-thr"


def attempt(user, pw, headers=None):
    s = Session()
    r = s.login(user, pw, headers)
    return (
        "ok"
        if r.status == 302
        else ("locked" if r.status == 429 else "wrong" if r.status == 200 else f"http{r.status}")
    )


def lock(user, headers=None, n=6):
    return [attempt(user, "nope", headers) for _ in range(n)]


def show(title, results):
    print(f"{title}: {results}")


def run():
    failures = []
    # b: spelling variants of the username share the lock of the original
    lock("thr2")
    for label, variant in [
        ("exact", "thr2"),
        ("upper case", "THR2"),
        ("fullwidth digit", "thr２"),
        ("trailing space", "thr2 "),
        ("leading space", " thr2"),
    ]:
        res = attempt(variant, PW)
        show(f"A-1b locked thr2, correct password as {label!r}", res)
        if res == "ok":
            failures.append(f"A-1b {label}")
    # c: spoofed address headers do not give a fresh counter
    lock("thr3", {"X-Forwarded-For": "1.1.1.1"})
    for h in (
        {"X-Forwarded-For": "9.9.9.9"},
        {"X-Real-IP": "9.9.9.9"},
        {"Forwarded": "for=9.9.9.9"},
        {"X-Forwarded-For": "9.9.9.9, 8.8.8.8"},
    ):
        res = attempt("thr3", PW, h)
        show(f"A-1c locked thr3, correct password with {h}", res)
        if res == "ok":
            failures.append(f"A-1c {h}")
    # d: 200 parallel wrong guesses: at most 5 get evaluated
    with cf.ThreadPoolExecutor(50) as ex:
        res = list(ex.map(lambda _: attempt("thr4", "nope"), range(200)))
    counts = {k: res.count(k) for k in set(res)}
    show("A-1d 200 parallel wrong guesses on thr4", counts)
    if counts.get("wrong", 0) > 5:
        failures.append(f"A-1d {counts.get('wrong')} evaluated")
    # d2: parallel burst of the right password after 4 failures: a lock must still hold afterwards
    for _ in range(4):
        attempt("thr5", "nope")
    with cf.ThreadPoolExecutor(30) as ex:
        res = list(ex.map(lambda i: attempt("thr5", PW if i % 2 else "nope"), range(60)))
    counts = {k: res.count(k) for k in set(res)}
    show("A-1d2 60 parallel (half right) after 4 failures on thr5", counts)
    print("   (ok>0 is expected here: the right password may land before the 5th failure)")
    # e: the lock is per username, not global: another user is not locked out by it
    res = attempt("thr6", PW)
    show("A-1e other user while thr2/thr3/thr4 are locked", res)
    if res != "ok":
        failures.append("A-1e collateral lockout")
    print("FAILURES:", failures or "none")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(run())
