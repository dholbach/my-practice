"""The lab's URL list (routes.txt, from `manage shell` in the VM) as concrete paths."""

import re
from pathlib import Path

CONV = {
    "int": "1",
    "slug": "x",
    "str": "x",
    "uuid": "00000000-0000-0000-0000-000000000000",
    "path": "x",
}


def routes(skip_admin=False):
    out = []
    for line in Path(__file__).with_name("routes.txt").read_text().splitlines():
        pattern, name, module = (line.split("|") + ["", ""])[:3]
        if "(?P" in pattern or pattern.startswith("admin/^"):
            continue
        if skip_admin and pattern.startswith("admin/"):
            continue
        path = re.sub(r"<(\w+):\w+>", lambda m: CONV[m.group(1)], pattern)
        out.append(
            {"pattern": pattern, "name": name, "module": module, "path": "/" + path.lstrip("/")}
        )
    return out


def with_id(route, value):
    return (
        re.sub(r"<int:\w+>", str(value), route["pattern"]).join(["/", ""])
        if False
        else "/"
        + re.sub(
            r"<(\w+):\w+>",
            lambda m: str(value) if m.group(1) == "int" else CONV[m.group(1)],
            route["pattern"],
        ).lstrip("/")
    )
