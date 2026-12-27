"""The changelog fragment assembler (tools/assemble_changelog.py), which the "Prepare release" workflow runs."""

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[2] / 'tools' / 'assemble_changelog.py'
_spec = importlib.util.spec_from_file_location('assemble_changelog', SCRIPT)
assemble_changelog = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(assemble_changelog)

CHANGELOG = """# Changelog

Intro text.

## [Unreleased]

### Added
- A lemon timer (#7).

### Fixed
- The timer no longer rings twice (#8).

## [0.3.2] - 2026-12-21

### Fixed
- An older fix (#5).
"""


def write_fragments(folder: Path, fragments: dict[str, str]) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / 'README.md').write_text('# How to write a fragment\n\n- Not an entry.\n', encoding='utf-8')
    for name, body in fragments.items():
        (folder / name).write_text(body, encoding='utf-8')
    return folder


def assembled(tmp_path: Path, fragments: dict[str, str], text: str = CHANGELOG) -> str:
    found = assemble_changelog.read_fragments(write_fragments(tmp_path / 'changelog.d', fragments))
    return assemble_changelog.assemble(text, found)


def test_fragments_go_after_the_entries_already_in_their_section(tmp_path):
    result = assembled(
        tmp_path,
        {
            '12-pear-timer.added.md': '- A pear timer (#12).\n',
            '9-quiet-bell.fixed.md': '- The bell is quieter (#9).\n',
        },
    )
    assert (
        result
        == """# Changelog

Intro text.

## [Unreleased]

### Added
- A lemon timer (#7).
- A pear timer (#12).

### Fixed
- The timer no longer rings twice (#8).
- The bell is quieter (#9).

## [0.3.2] - 2026-12-21

### Fixed
- An older fix (#5).
"""
    )


def test_a_missing_section_is_added_in_keep_a_changelog_order(tmp_path):
    # Added, Changed, Deprecated, Removed, Fixed, Security: Changed and Removed go between Added and Fixed,
    # Security after Fixed.
    result = assembled(
        tmp_path,
        {
            '20-old-bell.removed.md': '- The old bell sound (#20).\n',
            '21-timer-names.changed.md': '- Timers are named by their fruit (#21).\n',
            '22-locked-timer.security.md': '- A timer can no longer be set by another account (#22).\n',
        },
    )
    unreleased = result.split('## [Unreleased]\n\n')[1].split('## [0.3.2]')[0]
    assert unreleased == (
        '### Added\n- A lemon timer (#7).\n\n'
        '### Changed\n- Timers are named by their fruit (#21).\n\n'
        '### Removed\n- The old bell sound (#20).\n\n'
        '### Fixed\n- The timer no longer rings twice (#8).\n\n'
        '### Security\n- A timer can no longer be set by another account (#22).\n\n'
    )


def test_fragments_of_one_section_are_ordered_by_issue_number_then_name(tmp_path):
    # By number, not as text: #9 before #10. A fragment without a number goes after the numbered ones.
    result = assembled(
        tmp_path,
        {
            'tidy-icons.added.md': '- Tidier icons.\n',
            '10-plum-timer.added.md': '- A plum timer (#10).\n',
            '9-fig-timer-b.added.md': '- A second fig timer (#9).\n',
            '9-fig-timer-a.added.md': '- A fig timer (#9).\n',
        },
    )
    assert '### Added\n- A lemon timer (#7).\n- A fig timer (#9).\n- A second fig timer (#9).\n' in result
    assert '- A second fig timer (#9).\n- A plum timer (#10).\n- Tidier icons.\n\n### Fixed' in result


def test_a_fragment_may_hold_several_entries_and_wrapped_lines(tmp_path):
    body = '- A melon timer (#30): it rings\n  when the melon is ripe.\n- A melon icon (#30).\n'
    result = assembled(tmp_path, {'30-melon.added.md': body})
    assert (
        '- A lemon timer (#7).\n- A melon timer (#30): it rings\n  when the melon is ripe.\n- A melon icon (#30).\n\n'
        in result
    )


def test_blank_lines_and_windows_line_ends_in_a_fragment_are_dropped(tmp_path):
    result = assembled(tmp_path, {'31-kiwi.added.md': '\r\n- A kiwi timer (#31).\r\n\r\n- A kiwi icon (#31).\r\n\r\n'})
    assert '- A lemon timer (#7).\n- A kiwi timer (#31).\n- A kiwi icon (#31).\n\n### Fixed' in result
    assert '\r' not in result


def test_an_empty_unreleased_section_gets_its_sections(tmp_path):
    text = '# Changelog\n\n## [Unreleased]\n\n## [0.3.2] - 2026-12-21\n\n- An older fix.\n'
    result = assembled(
        tmp_path, {'40-fix.fixed.md': '- A fix (#40).\n', '41-new.added.md': '- A new thing (#41).\n'}, text
    )
    assert result == (
        '# Changelog\n\n## [Unreleased]\n\n'
        '### Added\n- A new thing (#41).\n\n'
        '### Fixed\n- A fix (#40).\n\n'
        '## [0.3.2] - 2026-12-21\n\n- An older fix.\n'
    )


def test_the_first_release_has_unreleased_as_the_last_section(tmp_path):
    result = assembled(tmp_path, {'1-start.added.md': '- Everything (#1).\n'}, '# Changelog\n\n## [Unreleased]\n')
    assert result == '# Changelog\n\n## [Unreleased]\n\n### Added\n- Everything (#1).\n'


def test_no_fragments_leaves_the_changelog_as_it_is(tmp_path):
    assert assembled(tmp_path, {}) == CHANGELOG


def test_the_readme_is_not_a_fragment(tmp_path):
    folder = write_fragments(tmp_path / 'changelog.d', {'5-a.added.md': '- A (#5).\n'})
    assert [fragment.path.name for fragment in assemble_changelog.read_fragments(folder)] == ['5-a.added.md']


def test_a_missing_folder_has_no_fragments(tmp_path):
    assert assemble_changelog.read_fragments(tmp_path / 'changelog.d') == []


def test_dotfiles_and_desktop_ini_are_not_fragments(tmp_path):
    folder = write_fragments(
        tmp_path / 'changelog.d',
        {'5-a.added.md': '- A (#5).\n', '.DS_Store': 'junk', '.6-b.added.md.swp': 'junk', 'desktop.ini': '[x]\n'},
    )
    assert [fragment.path.name for fragment in assemble_changelog.read_fragments(folder)] == ['5-a.added.md']


def test_a_byte_order_mark_is_not_part_of_the_entry(tmp_path):
    # Windows PowerShell 5.1 writes one at the start of a UTF-8 file.
    folder = write_fragments(tmp_path / 'changelog.d', {})
    (folder / '5-a.added.md').write_bytes('\ufeff- A pear timer (#5).\r\n'.encode())
    assert assemble_changelog.read_fragments(folder)[0].lines == ['- A pear timer (#5).']


def test_a_line_separator_character_does_not_split_an_entry(tmp_path):
    folder = write_fragments(tmp_path / 'changelog.d', {'5-a.added.md': '- A pear\u2028timer (#5).\n'})
    assert assemble_changelog.read_fragments(folder)[0].lines == ['- A pear\u2028timer (#5).']


def test_a_folder_named_like_a_fragment_is_refused(tmp_path):
    folder = write_fragments(tmp_path / 'changelog.d', {})
    (folder / '5-a.added.md').mkdir()
    with pytest.raises(assemble_changelog.ChangelogError, match='5-a.added.md'):
        assemble_changelog.read_fragments(folder)


def test_blank_lines_inside_an_existing_section_are_kept(tmp_path):
    text = (
        '# Changelog\n\n## [Unreleased]\n\n### Added\n- A lemon timer (#7).\n\n- A lime timer (#8).\n\n'
        '## [0.3.2] - 2026-12-21\n'
    )
    result = assembled(tmp_path, {'12-pear.added.md': '- A pear timer (#12).\n'}, text)
    assert '### Added\n- A lemon timer (#7).\n\n- A lime timer (#8).\n- A pear timer (#12).\n\n## [0.3.2]' in result


def test_a_fragment_already_merged_is_not_added_again(tmp_path):
    # A run cut short after writing CHANGELOG.md but before deleting every fragment is run again.
    fragments = {'12-pear.added.md': '- A pear timer (#12).\n', '13-new.changed.md': '- Timers are round (#13).\n'}
    once = assembled(tmp_path / 'one', fragments)
    assert assembled(tmp_path / 'two', fragments, once) == once


def test_main_run_again_after_a_partial_delete_adds_nothing_twice(tmp_path, monkeypatch):
    (tmp_path / 'CHANGELOG.md').write_text(CHANGELOG, encoding='utf-8', newline='\n')
    folder = write_fragments(
        tmp_path / 'changelog.d',
        {'12-pear.added.md': '- A pear timer (#12).\n', '13-plum.added.md': '- A plum timer (#13).\n'},
    )
    unlink = Path.unlink

    def fail_on_the_second(path, *args, **kwargs):
        if path.name == '13-plum.added.md':
            raise PermissionError('in use')
        unlink(path, *args, **kwargs)

    monkeypatch.setattr(Path, 'unlink', fail_on_the_second)
    with pytest.raises(PermissionError):
        assemble_changelog.main(['--root', str(tmp_path)])
    monkeypatch.setattr(Path, 'unlink', unlink)

    assemble_changelog.main(['--root', str(tmp_path)])

    text = (tmp_path / 'CHANGELOG.md').read_text(encoding='utf-8')
    assert '### Added\n- A lemon timer (#7).\n- A pear timer (#12).\n- A plum timer (#13).\n\n### Fixed' in text
    assert sorted(path.name for path in folder.iterdir()) == ['README.md']


@pytest.mark.parametrize(
    ('name', 'message'),
    [
        ('50-typo.addded.md', 'addded'),
        ('50-shouty.Added.md', 'Added'),
        ('50-no-section.md', 'section'),
        ('50-wrong-kind.added.txt', 'section'),
    ],
)
def test_a_file_without_a_known_section_is_refused(tmp_path, name, message):
    folder = write_fragments(tmp_path / 'changelog.d', {name: '- Something (#50).\n'})
    with pytest.raises(assemble_changelog.ChangelogError, match=message) as error:
        assemble_changelog.read_fragments(folder)
    assert name in str(error.value)


@pytest.mark.parametrize(
    'body',
    [
        '',
        '\n\n',
        'A line that is not a list entry (#51).\n',
        '- An entry (#51).\n### Fixed\n- Another (#51).\n',
    ],
)
def test_a_fragment_that_is_not_list_entries_is_refused(tmp_path, body):
    folder = write_fragments(tmp_path / 'changelog.d', {'51-bad.added.md': body})
    with pytest.raises(assemble_changelog.ChangelogError, match='51-bad.added.md'):
        assemble_changelog.read_fragments(folder)


def test_a_changelog_without_unreleased_is_refused(tmp_path):
    with pytest.raises(assemble_changelog.ChangelogError, match='Unreleased'):
        assembled(tmp_path, {'5-a.added.md': '- A (#5).\n'}, '# Changelog\n\n## [0.3.2] - 2026-12-21\n')


def test_main_merges_the_fragments_and_deletes_them(tmp_path, capsys):
    (tmp_path / 'CHANGELOG.md').write_text(CHANGELOG, encoding='utf-8', newline='\n')
    folder = write_fragments(tmp_path / 'changelog.d', {'12-pear-timer.added.md': '- A pear timer (#12).\n'})

    assemble_changelog.main(['--root', str(tmp_path)])

    written = (tmp_path / 'CHANGELOG.md').read_bytes()
    assert b'### Added\n- A lemon timer (#7).\n- A pear timer (#12).\n\n### Fixed\n' in written
    assert b'\r' not in written
    assert sorted(path.name for path in folder.iterdir()) == ['README.md']
    assert capsys.readouterr().out == 'Merged 1 fragment into [Unreleased].\n'


def test_main_dry_run_prints_the_section_and_changes_nothing(tmp_path, capsys):
    (tmp_path / 'CHANGELOG.md').write_text(CHANGELOG, encoding='utf-8', newline='\n')
    folder = write_fragments(tmp_path / 'changelog.d', {'12-pear-timer.added.md': '- A pear timer (#12).\n'})

    assemble_changelog.main(['--root', str(tmp_path), '--dry-run'])

    assert (tmp_path / 'CHANGELOG.md').read_text(encoding='utf-8') == CHANGELOG
    assert (folder / '12-pear-timer.added.md').exists()
    assert capsys.readouterr().out == (
        '## [Unreleased]\n\n'
        '### Added\n- A lemon timer (#7).\n- A pear timer (#12).\n\n'
        '### Fixed\n- The timer no longer rings twice (#8).\n\n'
    )


def test_dry_run_prints_characters_a_windows_console_code_page_lacks(tmp_path):
    (tmp_path / 'CHANGELOG.md').write_text(CHANGELOG, encoding='utf-8', newline='\n')
    write_fragments(tmp_path / 'changelog.d', {'12-menu.added.md': '- The “⋯” menu has a pear timer (#12).\n'})
    env = {**os.environ, 'PYTHONIOENCODING': 'cp1252'}

    run = subprocess.run(
        [sys.executable, str(SCRIPT), '--root', str(tmp_path), '--dry-run'], capture_output=True, env=env, check=False
    )

    assert run.returncode == 0, run.stderr.decode(errors='replace')
    assert '- The “⋯” menu has a pear timer (#12).\n' in run.stdout.decode('utf-8').replace('\r\n', '\n')


def test_main_changes_nothing_when_a_fragment_is_refused(tmp_path):
    (tmp_path / 'CHANGELOG.md').write_text(CHANGELOG, encoding='utf-8', newline='\n')
    folder = write_fragments(
        tmp_path / 'changelog.d',
        {'12-pear-timer.added.md': '- A pear timer (#12).\n', '13-typo.fixd.md': '- A fix (#13).\n'},
    )

    with pytest.raises(SystemExit) as error:
        assemble_changelog.main(['--root', str(tmp_path)])

    assert 'fixd' in str(error.value)
    assert (tmp_path / 'CHANGELOG.md').read_text(encoding='utf-8') == CHANGELOG
    assert (folder / '12-pear-timer.added.md').exists()


def test_the_real_fragments_can_be_read():
    # A fragment that would be refused at release time fails here first, on its own PR.
    root = SCRIPT.parents[1]
    assemble_changelog.read_fragments(root / 'changelog.d')
    text = (root / 'CHANGELOG.md').read_text(encoding='utf-8')
    assemble_changelog.unreleased_section(text)
