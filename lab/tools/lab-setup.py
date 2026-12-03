#!/usr/bin/env python3
"""Drive `./prod.py setup` the way a self-hoster would, answering its prompts.

Runs inside the VM, as the lab user, in the directory holding prod.py:
    python3 lab-setup.py VM_IP
Creates the login admin / lab-Passw0rd-only and a practice called "Max Mustermann".
Everything it types is throwaway lab data. pexpect gives the prompts the terminal they
need (the password prompt reads from a tty), which the guest agent alone does not.
Two phases, because the practice wizard's prompts all take an empty line and a catch-all
for them would also swallow the login prompts.
"""

import sys

import pexpect

ip = sys.argv[1]
child = pexpect.spawn("./prod.py", ["setup", "--yes"], encoding="utf-8", timeout=900)
child.logfile_read = sys.stdout

# Phase 1: the access question (normally already answered in .env, see lab-up-release.sh)
# and createsuperuser, which follows the container's language, so both spellings count.
login = [
    (r"Choice \[1\]: ", "3"),
    (r"IP address or hostname[^:]*: ", ip),
    (r"(Username|Benutzername)[^:\n]*: ", "admin"),
    (r"(Email address|E-Mail-Adresse)[^:\n]*: ", "admin@example.com"),
    (r"(Password|Passwort) \((again|nochmal)\)[^:\n]*: ", "lab-Passw0rd-only"),
    (r"(Password|Passwort): ", "lab-Passw0rd-only"),
    (r"(Bypass password validation|Passwort-Validierung)[^:?\n]*[?:] ", "y"),
]
patterns = [p for p, _ in login] + [r"Your name \(appears on invoices\)[^:\n]*: "]
while True:
    index = child.expect(patterns)
    if index == len(login):
        break
    child.sendline(login[index][1])
child.sendline("Max Mustermann")

# Phase 2: setup_practice; every remaining prompt has a default.
blank = 0
while True:
    index = child.expect([r"(\]|\)|[A-Za-z]): $", pexpect.EOF])
    if index == 1:
        break
    blank += 1
    if blank > 30:  # the wizard asks about 15 things; more means a loop
        child.close(force=True)
        sys.exit("lab-setup: too many unanswered prompts, giving up")
    child.sendline("")
child.close()
sys.exit(child.exitstatus or 0)
