# /// script
# requires-python = ">=3.13"
# dependencies = ["playwright==1.58.0"]  # pinned: browser builds match the version
# ///
"""Capture PNG screenshots of running Recipeasy pages for PR review.

Usage (from the repo root):
    uv run tools/capture_ui.py --install          # once per machine: download the matching Chromium
    uv run tools/capture_ui.py URL [URL ...] [--out DIR] [--viewport phone|desktop|both] [--full-page]

Point it at a dev server loaded with SAMPLE data only — never the author's real recipes.
"""

import argparse
import re
import subprocess
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

VIEWPORTS = {
    "phone": {
        "width": 390,
        "height": 844,
        "device_scale_factor": 3,
        "is_mobile": True,
        "has_touch": True,
    },
    "desktop": {
        "width": 1440,
        "height": 900,
        "device_scale_factor": 1,
        "is_mobile": False,
        "has_touch": False,
    },
}


def slug(url: str) -> str:
    """Turn a URL into a filesystem-safe file stem."""
    path = re.sub(r"^https?://[^/]+", "", url).strip("/") or "home"
    return re.sub(r"[^A-Za-z0-9]+", "-", path).strip("-")


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("urls", nargs="*")
    parser.add_argument(
        "--install",
        action="store_true",
        help="download the Chromium build matching this Playwright version, then exit",
    )
    parser.add_argument("--out", type=Path, default=Path(".ui_shots"))
    parser.add_argument(
        "--viewport", choices=["phone", "desktop", "both"], default="phone"
    )
    parser.add_argument("--full-page", action="store_true")
    args = parser.parse_args()
    if args.install:
        subprocess.run(
            [sys.executable, "-m", "playwright", "install", "chromium"], check=True
        )
        return
    if not args.urls:
        parser.error("give at least one URL (or --install)")

    names = ["phone", "desktop"] if args.viewport == "both" else [args.viewport]
    args.out.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for name in names:
            vp = VIEWPORTS[name]
            context = browser.new_context(
                viewport={"width": vp["width"], "height": vp["height"]},
                device_scale_factor=vp["device_scale_factor"],
                is_mobile=vp["is_mobile"],
                has_touch=vp["has_touch"],
            )
            page = context.new_page()
            for url in args.urls:
                page.goto(url, wait_until="networkidle")
                target = args.out / f"{slug(url)}-{name}.png"
                page.screenshot(path=target, full_page=args.full_page)
                print(target)
            context.close()
        browser.close()


if __name__ == "__main__":
    main()
