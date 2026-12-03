"""I-4: bank CSV import corpus. Never a 500, never a traceback; hostile cells stay text."""

import sys

from web import Session

HDR = "Buchungstag;Valutadatum;Name Zahlungsbeteiligter;IBAN Zahlungsbeteiligter;Verwendungszweck;Betrag;Saldo nach Buchung;IBAN Auftragskonto"
ACCT = ""


def row(
    date="01.12.2026",
    name="Max Mustermann",
    iban="DE02120300000000202051",
    ref="Rechnung LEG-1",
    amount="50,00",
    bal="100,00",
):
    return f"{date};{date};{name};{iban};{ref};{amount};{bal};{ACCT}"


def csv(*rows, header=HDR):
    return (header + "\n" + "\n".join(rows) + "\n").encode()


corpus = {
    "baseline": csv(row()),
    "formula cells": csv(row(name="=cmd|' /C calc'!A0", ref='=HYPERLINK("http://evil","x")')),
    "plus/at/minus lead": csv(row(name="+1+1", ref="@SUM(1+1)"), row(name="-2+3")),
    "xss in cells": csv(row(name="\"'><ptxss>", ref="<script>alert(1)</script>")),
    "very long reference": csv(row(ref="9" * 100000)),
    "very long name": csv(row(name="N" * 100000)),
    "reference with 40 digits": csv(row(ref="Rechnung " + "1" * 40)),
    "bad dates": csv(row(date="99.99.9999"), row(date="")),
    "bad amounts": csv(
        row(amount="abc"), row(amount="1e999"), row(amount="9" * 60), row(amount="-")
    ),
    "missing columns": csv("a;b;c"),
    "no header": b"just text\n",
    "empty file": b"",
    "binary": bytes(range(256)) * 20,
    "latin-1 bytes": csv(row(name="M\xfcller")).replace(b"M\xc3\xbcller", b"M\xfcller")
    if False
    else (HDR + "\n" + row(name="Müller") + "\n").encode("latin-1"),
    "utf-8 bom": b"\xef\xbb\xbf" + csv(row()),
    "nul bytes": csv(row(name="A\x00B")),
    "10000 rows": csv(*[row(ref=f"Rechnung {i}") for i in range(10000)]),
    "quote bomb": (HDR + "\n" + '"' * 50000 + "\n").encode(),
}
a = Session()
a.login("admin", "lab-Passw0rd-only")
a.post("/practice/switch/demo/", {})
fail = []
for label, content in corpus.items():
    try:
        r = a.upload(
            "/bank/import/", {"skip_expenses": ""}, {"csv_file": ("x.csv", content, "text/csv")}
        )
    except Exception as exc:
        print(f"  {label:26} -> transport error {exc!r}")
        fail.append((label, repr(exc)))
        continue
    leak = "Traceback" in r.text or 'File "/' in r.text
    print(f"  {label:26} -> {r.status} {len(r.body)}B{'  TRACEBACK' if leak else ''}")
    if r.status >= 500 or leak:
        fail.append((label, r.status))
print("FAILURES:", fail or "none")
sys.exit(1 if fail else 0)
