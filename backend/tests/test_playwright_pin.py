"""One Playwright version: the screenshot tool, which can't read the backend's lock, pins the same as the e2e tests."""

import re
import tomllib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_the_screenshot_tool_and_the_e2e_tests_pin_the_locked_playwright():
    lock = tomllib.loads((REPO_ROOT / 'backend' / 'uv.lock').read_text(encoding='utf-8'))
    [locked] = [package['version'] for package in lock['package'] if package['name'] == 'playwright']
    groups = tomllib.loads((REPO_ROOT / 'backend' / 'pyproject.toml').read_text(encoding='utf-8'))['dependency-groups']
    assert groups['e2e'] == [f'playwright=={locked}']
    tool = (REPO_ROOT / 'tools' / 'capture_ui.py').read_text(encoding='utf-8')
    assert re.findall(r'playwright==[\d.]+', tool) == [f'playwright=={locked}']
