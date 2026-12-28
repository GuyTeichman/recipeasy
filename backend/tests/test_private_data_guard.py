"""The guards of the "no private data in the repo" rule: the `forbid-private-data` pre-commit hook, which the `secrets`
CI job re-runs over every tracked file, and `.gitignore`, which keeps a careless `git add` from picking a file up."""

import re
import subprocess

import pytest
import yaml  # comes with uvicorn[standard]

from recipeasy.config import REPO_ROOT

# Where a careless command, or a file dropped into the checkout, would put one.
PRIVATE = [
    # Exports and backups, as archives.
    'backend/my-library.zip',
    'my-library.zip',
    'web/my-library.zip',
    'backend/library.tar',
    'backend/library.tar.gz',
    'library.tgz',
    'library.7z',
    # Databases, their side files, and copies of them.
    'backend/recipeasy.db',
    'recipeasy.db-wal',
    'recipeasy.db-shm',
    'recipeasy.db-journal',
    'copy.sqlite',
    'copy.sqlite3-wal',
    'backend/recipeasy.db.bak',
    'server.pid',
    'backend/server.pid',
    # Copies of a database, and a dump of one.
    'recipeasy.db.old',
    'recipeasy.db~',
    'backend/recipeasy.db.1',
    'recipeasy.db.bak2',
    'copy.sqlite3.old',
    'backend/dump.sql',
    'backend/src/recipeasy/db/dump.sql',
    # What a killed export or restore leaves behind.
    'backend/.tmp-ab12_cd3.part',
    '.data.restoring-x1y2z3/imports/page.html',
    '.data.restoring-x1y2z3/notes.txt',
    # A backup folder: finished snapshots, one being made or checked, and the pointer to the newest.
    '2026-12-18T030000Z/MANIFEST.json',
    'backend/2026-12-18T030000Z-2/notes.txt',
    '.tmp-2026-12-18T030000Z/MANIFEST.json',
    '.tmp-2026-12-18T030000Z.verify/notes.txt',
    'latest.txt',
    # An unpacked export.
    'recipeasy.json',
    'backend/library/recipeasy.json',
    'recipeasy-export-2026-12-18/markdown/index.md',
    # Logs name recipes and files.
    'backend/server.log',
    # Import originals and photos.
    'imports/page.html',
    'web/imports/page.txt',
    'card.doc',
    'card.docx',
    'photo.jxl',
    'photo.cr2',
    'photo.cr3',
    'photo.nef',
    'photo.arw',
    'photo.orf',
    'photo.rw2',
    'photo.raf',
    'photo.dng',
    'grandma-card.pdf',
    'docs/grandma-card.pdf',
    'backend/photo.jpg',
    'photo.jpeg',
    'photo.png',
    'photo.webp',
    'photo.heic',
    'photo.heif',
    'photo.gif',
    'photo.tif',
    'photo.tiff',
    'docs/design/photo.avif',
    # A data dir, whatever is in it and however deep, and what a restore moves aside beside it.
    'data/imports/page.html',
    'backend/data/imports/page.html',
    'web/data/photos/x.jpg',
    'web/data/notes.txt',
    'backend/src/recipeasy/data/recipes.json',
    'data.before-restore-20261218T030000Z/imports/page.html',
    'backups/latest.txt',
    'backend/exports/recipeasy.json',
    'web/uploads/card.txt',
    'media/card.txt',
    '.ui_shots/phone.txt',
    # Secrets.
    '.env',
    'backend/.env.local',
    'host-key.pem',
    'host.key',
    'host.p12',
    'host.pfx',
    'prod.env',
    # Beside the allowed places, or of another kind in them.
    'web/public/card.jpg',
    'web/public/card.png',
    'web/public/photos/card.png',
    'web/src/card.png',
    'backend/tests/fixtures/export/library.zip',
    'backend/tests/fixtures/export/v1-mine.zip',
    'backend/tests/fixtures/export/v1-patch-mine.zip',
    'backend/tests/fixtures/export/v1-patch-v2-mine.zip',
    'backend/tests/fixtures/export/v1-patch-v2-yields-mine.zip',
    'backend/tests/fixtures/export/v2-patch-v3-yields.zip',
    'backend/tests/fixtures/export/v1.pdf',
    'backend/tests/fixtures/v1.zip',
    'backend/tests/fixtures/photo.png',
]

# A camera's names. `.gitignore` matches case by the machine's git setting, so only the hook promises these.
PRIVATE_IN_CAPITALS = ['IMG_0042.JPG', 'backend/Card.PDF', 'Library.ZIP', 'web/Data/photos/list.txt']

ALLOWED = [
    '.env.example',
    'web/public/pwa-192x192.png',
    'web/public/favicon.ico',
    'web/public/favicon.svg',
    'backend/tests/fixtures/export/v1.zip',
    'backend/tests/fixtures/export/v2.zip',
    'backend/tests/fixtures/export/v10.zip',
    'backend/tests/fixtures/export/v1-patch-v2.zip',
    'backend/tests/fixtures/export/v1-patch-v2-yields.zip',
    'backend/tests/fixtures/export/v10-patch-v11.zip',
    'backend/src/recipeasy/db/migrations/0099_invented.sql',
    # Names that only look alike.
    'backend/src/recipeasy/backup.py',
    'backend/src/recipeasy/seed_data.py',
    'web/src/backup/banner.ts',
    'backend/src/recipeasy/imports.py',
    'web/public/manifest.json',
    'backend/src/recipeasy/exports/writer.py',
    'docs/data.md',
]


def _git(*args: str, stdin: str = '') -> list[str]:
    done = subprocess.run(['git', *args], cwd=REPO_ROOT, input=stdin.encode(), capture_output=True)
    # `check-ignore` exits with 1 when it finds nothing.
    assert done.returncode in (0, 1), done.stderr.decode()
    return [name for name in done.stdout.decode().split('\0') if name]


def _refused(paths: list[str]) -> list[str]:
    """The paths the hook fails on, picked as pre-commit picks them: `files` found and `exclude` not."""
    config = yaml.safe_load((REPO_ROOT / '.pre-commit-config.yaml').read_text(encoding='utf-8'))
    [hook] = [hook for repo in config['repos'] for hook in repo['hooks'] if hook['id'] == 'forbid-private-data']
    assert hook['language'] == 'fail'
    return [path for path in paths if re.search(hook['files'], path) and not re.search(hook['exclude'], path)]


@pytest.mark.parametrize('path', PRIVATE + PRIVATE_IN_CAPITALS)
def test_the_hook_refuses(path):
    assert _refused([path]) == [path]


def test_the_hook_lets_the_repos_own_files_through():
    assert _refused(ALLOWED) == []


def test_the_hook_passes_on_every_tracked_file():
    tracked = _git('ls-files', '-z')
    assert 'backend/tests/fixtures/export/v1.zip' in tracked
    assert _refused(tracked) == []


def test_git_ignores_private_files():
    ignored = _git('check-ignore', '--no-index', '-z', '--stdin', stdin='\0'.join(PRIVATE))
    assert [path for path in PRIVATE if path not in ignored] == []


def test_git_ignores_none_of_the_repos_own_files():
    assert _git('check-ignore', '--no-index', '-z', '--stdin', stdin='\0'.join(ALLOWED)) == []
    assert _git('ls-files', '-z', '--cached', '--ignored', '--exclude-standard') == []
