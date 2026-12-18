"""Retake the README screenshots from a throwaway stack built from this checkout.

Builds the production image from ./app, boots it beside the dev stack under its own
compose project (docker-compose.smoke.yml, nothing shared, nothing bind-mounted), seeds
the demo data, materialises the Focus Queue as the hourly job would, and photographs
each page in docs/screenshots/ the way the README shows it. The stack, its volumes and
the image are removed afterwards. The dev database is never touched.

Needs Playwright and Pillow on the host, plus a headless Chromium (about 130 MB):

    pip install --user playwright pillow
    python3 -m playwright install chromium

Usage:
    python3 scripts/readme_screenshots.py [--only NAME ...] [--keep]

    --only NAME  Retake only these shots (file names without .png)
    --keep       Leave the stack running afterwards, to look around
"""

import argparse
import base64
import json
import os
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
OUT = REPO / "docs" / "screenshots"
PROJECT = "my-practice-readme-shots"
TAG = "readme-shots"  # docker-compose.smoke.yml runs ghcr.io/dholbach/my-practice:${SMOKE_VERSION}
IMAGE = f"ghcr.io/dholbach/my-practice:{TAG}"
USER = "demo"

# A fresh stack has never been backed up, so the dashboard would warn about it.
OVERRIDE = "services:\n  django:\n    environment:\n      - BACKUP_MAX_AGE_HOURS=0\n"

# Open every section of the four newest session logs.
TIMELINE_JS = """() => {
  const rows = [...document.querySelectorAll('.cn-timeline-entry')]
    .filter(r => r.querySelector('.cn-note-fold'));
  rows.slice(0, 4).forEach(r => r.querySelectorAll('details').forEach(d => d.open = true));
}"""
# Open the own reflection of the intake and the crisis session; crop below the crisis.
REVIEW_JS = """() => {
  const blocks = [...document.querySelectorAll('.rv-session')];
  const crisis = blocks.findIndex(b => b.querySelector('.cn-tag-krise'));
  [0, crisis].forEach(i => blocks[i].querySelector('details.cn-reflection').open = true);
  return blocks[crisis].getBoundingClientRect().bottom + window.scrollY + 10;
}"""

# name, theme, path ({history} etc.: README_SHOT_CLIENTS / _INVOICE in the seed), script,
# maximum height
SHOTS: list[tuple[str, str, str, str | None, int | None]] = [
    ("dashboard", "light", "/dashboard/", None, None),
    ("focus-queue", "dark", "/focus/", None, 1950),
    ("invoice-detail", "dark", "/invoices/{invoice}/", None, None),
    ("analytics", "light", "/analytics/?tab=capacity", None, None),
    ("inquiries", "light", "/inquiries/", None, None),
    ("client-detail", "light", "/clients/{probation}/detail/", None, None),
    ("client-detail-escalated", "dark", "/clients/{escalated}/detail/", None, None),
    ("batch-invoicing", "light", "/billing/", None, None),
    ("session-timeline", "dark", "/clients/{history}/detail/", TIMELINE_JS, None),
    ("case-review", "light", "/clients/{history}/review/", REVIEW_JS, None),
]

LOOKUP = """
import json
from my_practice.management.commands._seed_data import README_SHOT_CLIENTS, README_SHOT_INVOICE
from my_practice.models import Client, Invoice
demo = Client.objects.filter(practice__slug="demo")
ids = {role: demo.get(client_code=code).pk for role, code in README_SHOT_CLIENTS.items()}
ids["invoice"] = Invoice.objects.get(client__in=demo, invoice_number=README_SHOT_INVOICE).pk
print(json.dumps(ids))
"""


def run(*cmd: str, **kwargs) -> subprocess.CompletedProcess:
    """Run a command, failing loudly; capture output only when asked."""
    return subprocess.run(cmd, check=True, text=True, **kwargs)


def take(base: str, password: str, ids: dict[str, int], only: set[str], workdir: Path) -> None:
    """Log in once per shot (each in its own context) and save the pages as quantized PNGs."""
    from PIL import Image
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch()
        for name, theme, path, script, max_height in SHOTS:
            if only and name not in only:
                continue
            ctx = browser.new_context(
                viewport={"width": 1920, "height": 1080}, color_scheme=theme, locale="en-US"
            )
            page = ctx.new_page()
            page.goto(base + "/accounts/login/")
            page.fill("input[name=username]", USER)
            page.fill("input[name=password]", password)
            page.click("button[type=submit], input[type=submit]")
            page.wait_for_load_state("networkidle")
            # Privacy mode off: the names are fictional, and the README shows them.
            page.evaluate(
                f"localStorage.setItem('theme', '{theme}');"
                "localStorage.setItem('privacyMode', 'false')"
            )
            page.goto(base + path.format(**ids))
            page.wait_for_load_state("networkidle")
            page.wait_for_timeout(1500)  # charts animate in
            bottom = page.evaluate(script) if script else None
            page.wait_for_timeout(300)
            raw = workdir / f"{name}.png"
            clip = {"x": 0, "y": 0, "width": 1920, "height": bottom} if bottom else None
            page.screenshot(path=str(raw), full_page=True, clip=clip)
            ctx.close()

            image = Image.open(raw).convert("RGB")
            if max_height and image.height > max_height:
                image = image.crop((0, 0, image.width, max_height))
            image.quantize(256, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE).save(
                OUT / f"{name}.png", optimize=True
            )
            print(f"  ✓ {name}.png ({image.width}×{image.height})")
        browser.close()


def main() -> int:
    sys.stdout.reconfigure(line_buffering=True)  # headings before the docker output they introduce
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--only", nargs="+", default=[], metavar="NAME")
    parser.add_argument("--keep", action="store_true")
    args = parser.parse_args()
    unknown = set(args.only) - {shot[0] for shot in SHOTS}
    if unknown:
        parser.error(f"unknown shot(s): {', '.join(sorted(unknown))}")

    with tempfile.TemporaryDirectory(prefix="readme-shots-") as tmp:
        workdir = Path(tmp)
        env_file, override = workdir / "stack.env", workdir / "override.yml"
        env_file.write_text(
            f"SMOKE_VERSION={TAG}\n"
            f"POSTGRES_PASSWORD={secrets.token_urlsafe(32)}\n"
            f"DJANGO_SECRET_KEY={secrets.token_urlsafe(50)}\n"
            f"FERNET_KEY={base64.urlsafe_b64encode(os.urandom(32)).decode()}\n"
        )
        env_file.chmod(0o600)
        override.write_text(OVERRIDE)
        compose = [
            "docker", "compose", "-p", PROJECT,
            "-f", str(REPO / "docker-compose.smoke.yml"), "-f", str(override),
            "--env-file", str(env_file),
        ]  # fmt: skip
        password = secrets.token_urlsafe(18)

        def manage(*cmd: str, **kwargs) -> subprocess.CompletedProcess:
            return run(*compose, "exec", "-T", *kwargs.pop("env", []), "django",
                       "python", "manage.py", *cmd, **kwargs)  # fmt: skip

        try:
            print("── building the image from this checkout ──")
            run("docker", "build", "-q", "--target", "production", "-t", IMAGE, str(REPO / "app"))
            print("── booting a throwaway stack ──")
            run(*compose, "up", "-d", "--wait", "--pull", "never")
            print("── seeding the demo data ──")
            manage(
                "createsuperuser", "--noinput", "--username", USER, "--email", "mail@example.com",
                env=["-e", f"DJANGO_SUPERUSER_PASSWORD={password}"],
            )  # fmt: skip
            manage("seed_sample_data", "--yes")
            manage("sync_focus_queue_tasks")
            ids = json.loads(
                manage("shell", "-c", LOOKUP, capture_output=True).stdout.strip().splitlines()[-1]
            )
            port = run(*compose, "port", "django", "8000", capture_output=True).stdout.strip()
            print("── taking the screenshots ──")
            take(f"http://{port}", password, ids, set(args.only), workdir)
            if args.keep:
                print(f"\nStack left running at http://{port} (user {USER})")
                print(
                    f"Set a password to sign in: docker compose -p {PROJECT} exec django "
                    f"python manage.py changepassword {USER}"
                )
                print(
                    f"Tear down with: docker compose -p {PROJECT} down -v && docker image rm {IMAGE}"
                )
        finally:
            if not args.keep:
                subprocess.run([*compose, "down", "-v", "--remove-orphans"], capture_output=True)
                subprocess.run(["docker", "image", "rm", "-f", IMAGE], capture_output=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
