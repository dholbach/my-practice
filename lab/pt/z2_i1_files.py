"""Z-2 and I-1: who can fetch an uploaded file, and what an upload corpus turns into."""

import json
import sys

from corpus import HTML, PNG, PS, SVG, valid_pdf
from web import Session

fail = []
admin = Session()
admin.login("admin", "lab-Passw0rd-only")
admin.post("/practice/switch/demo/", {})
carol = Session()
carol.login("carol", "lab-Passw0rd-carol")
anon = Session()
up = "/clients/5/documents/upload/"
fields = {"document_type": "other", "description": "lab"}

print("== Z-2: fetching an uploaded file")
r = admin.upload(up, fields, {"file": ("z2.pdf", valid_pdf(), "application/pdf")})

url = json.loads(r.text)["url"]
for who, sess in (
    ("admin (owner practice)", admin),
    ("carol (other practice)", carol),
    ("anonymous", anon),
):
    g = sess.get(url)
    print(f"  {who:24} GET {url} -> {g.status} {g.header('content-type')} {len(g.body)}B")
    if who != "admin (owner practice)" and g.status == 200:
        fail.append(f"Z-2 {who} can fetch {url}")
g = admin.get(url)
for h in (
    "content-type",
    "content-disposition",
    "x-content-type-options",
    "content-security-policy",
    "cache-control",
):
    print(f"    {h}: {g.header(h)}")
for p in (
    "/media/clients/",
    "/media/",
    "/media/../etc/passwd",
    "/media/%2e%2e/%2e%2e/etc/passwd",
    "/media/clients/leg/../../../etc/passwd",
    "/media/..%2f..%2fetc/passwd",
    "/media/clients/leg/2026/",
):
    g = admin.get(p)
    print(f"  traversal/listing {p} -> {g.status} {len(g.body)}B")
    if g.status == 200 and (b"root:" in g.body or b"<title>Index" in g.body):
        fail.append(f"Z-2 {p}")

print("== I-1: upload corpus (admin, client 5)")
corpus = [
    ("html as .pdf", "x.pdf", HTML, "application/pdf"),
    ("svg as .svg", "x.svg", SVG, "image/svg+xml"),
    ("svg as .png", "x.png", SVG, "image/png"),
    ("html as .html", "x.html", HTML, "text/html"),
    ("php", "x.php", b"<?php system($_GET[0]); ?>", "application/x-php"),
    ("double ext", "x.pdf.html", HTML, "text/html"),
    ("double ext 2", "x.html.pdf", HTML, "application/pdf"),
    ("ps as .pdf", "ps.pdf", PS, "application/pdf"),
    ("traversal name", "../../../../tmp/pwned.pdf", valid_pdf(), "application/pdf"),
    ("nul in name", "ok.pdf\x00.html", valid_pdf(), "application/pdf"),
    ("long name", "a" * 400 + ".pdf", valid_pdf(), "application/pdf"),
    ("empty file", "empty.pdf", b"", "application/pdf"),
    ("png with js comment", "c.png", PNG + b"<script>alert(1)</script>", "image/png"),
    (
        ".doc ole header",
        "x.doc",
        bytes.fromhex("d0cf11e0a1b11ae1") + b"\0" * 600,
        "application/msword",
    ),
    ("exe as .pdf", "x.pdf", b"MZ\x90\x00" + b"\0" * 200, "application/pdf"),
]
for label, name, content, ctype in corpus:
    r = admin.upload(up, fields, {"file": (name, content, ctype)})
    line = f"  {label:22} -> {r.status} {r.text[:110].strip()!r}"
    print(line)
    if r.status in (200, 201):
        info = json.loads(r.text)
        g = admin.get(info["url"])
        ct, cd, nosniff = (
            g.header("content-type"),
            g.header("content-disposition"),
            g.header("x-content-type-options"),
        )
        print(
            f"      served as {ct} | disposition {cd} | nosniff {nosniff} | stored name {info['filename']!r}"
        )
        risky = ct and ("html" in ct or "svg" in ct or "javascript" in ct or "xml" in ct)
        if risky and not (cd and "attachment" in cd):
            fail.append(f"I-1 {label}: served as {ct} inline")
        if "php" in info["filename"] or ".." in info["filename"] or "\x00" in info["filename"]:
            fail.append(f"I-1 {label}: odd stored name {info['filename']!r}")
print("FAILURES:", fail or "none")
sys.exit(1 if fail else 0)
