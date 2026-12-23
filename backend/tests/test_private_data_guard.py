"""The forbid-private-data hook refuses exports, scanned PDFs and photos wherever they sit (#353).

The hook's `files` pattern lives in the repo's .pre-commit-config.yaml. The test reads it from there, so it checks
the pattern the hook really runs, and a path the hook would let through fails here before it reaches a commit.
"""

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
CONFIG = REPO / '.pre-commit-config.yaml'


def _hook_files_pattern() -> re.Pattern[str]:
    """The `files` regex of the forbid-private-data hook, as pre-commit applies it (re.search on the path)."""
    text = CONFIG.read_text(encoding='utf-8')
    hook = text.split('id: forbid-private-data', 1)[1]
    match = re.search(r"^\s+files: '(.*)'$", hook, re.MULTILINE)
    assert match, 'forbid-private-data has no files pattern'
    return re.compile(match.group(1))


def test_forbid_private_data_refuses_exports_pdfs_and_photos():
    """An export zip, a scanned PDF or a photo is refused anywhere outside the fixture and asset folders."""
    pattern = _hook_files_pattern()
    refused = [
        'backend/my-library.zip',  # the export the README tells the reader to write into backend/
        'grandma-card.pdf',  # a scanned card at the repo root
        'backend/photo.jpg',
        'web/data/photos/x.jpg',  # data/ matches at any depth
        'data/recipes.json',
        'notes/IMG_0001.JPG',  # upper-case extensions, as cameras write them
        'backend/Export.ZIP',
        'scans/card.tar.gz',
        'backend/recipeasy.db.bak',
        'backend/server.pid',
        'photos/cake.heic',
        'docs/scan.tiff',
    ]
    allowed = [
        'backend/tests/fixtures/export/v1.zip',  # the frozen export fixture
        'backend/tests/fixtures/markdown/layer-cake.md',
        'web/public/pwa-192x192.png',  # app assets
        'e2e/pages/gateau-card.html',  # invented recipe pages for e2e
        'web/src/app.tsx',
        'docs/export-format.md',
    ]

    assert [path for path in refused if not pattern.search(path)] == []
    assert [path for path in allowed if pattern.search(path)] == []
