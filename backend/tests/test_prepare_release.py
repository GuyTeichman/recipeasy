"""The release script (tools/prepare_release.py), which the "Prepare release" workflow runs."""

import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[2] / 'tools' / 'prepare_release.py'
_spec = importlib.util.spec_from_file_location('prepare_release', SCRIPT)
prepare_release = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(prepare_release)

CHANGELOG = """# Changelog

Intro text.

## [Unreleased]

### Added
- A lemon timer (#7).

## [0.3.2] - 2026-12-21

### Fixed
- An older fix (#5).
"""


@pytest.mark.parametrize(
    ('bump', 'expected'),
    [('patch', '0.3.3'), ('minor', '0.4.0'), ('major', '1.0.0')],
)
def test_next_version(bump, expected):
    assert prepare_release.next_version('0.3.2', bump) == expected


@pytest.mark.parametrize('current', ['0.3', '0.3.2rc1', 'v0.3.2', ''])
def test_next_version_refuses_a_version_that_is_not_three_numbers(current):
    with pytest.raises(prepare_release.ReleaseError, match='X.Y.Z'):
        prepare_release.next_version(current, 'patch')


def test_release_changelog_dates_the_unreleased_section_and_opens_an_empty_one():
    assert (
        prepare_release.release_changelog(CHANGELOG, '0.4.0', '2026-12-22')
        == """# Changelog

Intro text.

## [Unreleased]

## [0.4.0] - 2026-12-22

### Added
- A lemon timer (#7).

## [0.3.2] - 2026-12-21

### Fixed
- An older fix (#5).
"""
    )


def test_release_changelog_works_for_the_first_release():
    text = '# Changelog\n\n## [Unreleased]\n\n### Added\n- Everything.\n'
    assert prepare_release.release_changelog(text, '0.1.0', '2026-01-02') == (
        '# Changelog\n\n## [Unreleased]\n\n## [0.1.0] - 2026-01-02\n\n### Added\n- Everything.\n'
    )


@pytest.mark.parametrize('unreleased', ['', '### Added\n\n### Fixed\n'])
def test_release_changelog_refuses_when_nothing_is_unreleased(unreleased):
    text = f'# Changelog\n\n## [Unreleased]\n\n{unreleased}\n## [0.3.2] - 2026-12-21\n\n- An older fix.\n'
    with pytest.raises(prepare_release.ReleaseError, match='nothing to release'):
        prepare_release.release_changelog(text, '0.4.0', '2026-12-22')


def test_release_changelog_refuses_a_missing_unreleased_section():
    with pytest.raises(prepare_release.ReleaseError, match='Unreleased'):
        prepare_release.release_changelog('# Changelog\n', '0.4.0', '2026-12-22')


def test_release_changelog_refuses_a_version_already_in_it():
    with pytest.raises(prepare_release.ReleaseError, match='0.3.2'):
        prepare_release.release_changelog(CHANGELOG, '0.3.2', '2026-12-22')


def test_the_real_changelog_and_version_can_be_read():
    root = SCRIPT.parents[1]
    current = prepare_release.current_version(root)
    assert prepare_release.next_version(current, 'patch').count('.') == 2
    text = (root / 'CHANGELOG.md').read_text(encoding='utf-8')
    assert text.count('\n## [Unreleased]\n') == 1
    # What the script writes is dated the same way as the releases already there.
    assert f'\n## [{current}] - ' in text


def test_main_updates_the_changelog_and_sets_the_version(tmp_path, monkeypatch, capsys):
    (tmp_path / 'backend').mkdir()
    (tmp_path / 'backend' / 'pyproject.toml').write_text('[project]\nname = "x"\nversion = "0.3.2"\n')
    (tmp_path / 'CHANGELOG.md').write_text(CHANGELOG, encoding='utf-8', newline='\n')
    calls = []
    monkeypatch.setattr(prepare_release, 'set_version', lambda root, version: calls.append((root, version)))

    prepare_release.main(['minor', '--root', str(tmp_path), '--date', '2026-12-22'])

    assert calls == [(tmp_path, '0.4.0')]
    written = (tmp_path / 'CHANGELOG.md').read_bytes()
    assert b'## [Unreleased]\n\n## [0.4.0] - 2026-12-22\n' in written
    assert b'\r' not in written
    # The workflow reads the version from the output, so it is the only thing printed.
    assert capsys.readouterr().out == '0.4.0\n'


def test_main_changes_nothing_when_it_refuses(tmp_path, monkeypatch):
    (tmp_path / 'backend').mkdir()
    (tmp_path / 'backend' / 'pyproject.toml').write_text('[project]\nname = "x"\nversion = "0.3.2"\n')
    text = '# Changelog\n\n## [Unreleased]\n\n## [0.3.2] - 2026-12-21\n\n- An older fix.\n'
    (tmp_path / 'CHANGELOG.md').write_text(text, encoding='utf-8', newline='\n')
    monkeypatch.setattr(prepare_release, 'set_version', lambda root, version: pytest.fail('version was set'))

    with pytest.raises(SystemExit) as error:
        prepare_release.main(['patch', '--root', str(tmp_path)])

    assert 'nothing to release' in str(error.value)
    assert (tmp_path / 'CHANGELOG.md').read_text(encoding='utf-8') == text
