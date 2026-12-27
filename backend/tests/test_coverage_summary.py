"""The coverage summary (tools/coverage_summary.py), which CI writes to each job's summary (#371)."""

import importlib.util
import json
from pathlib import Path

SCRIPT = Path(__file__).parents[2] / 'tools' / 'coverage_summary.py'
_spec = importlib.util.spec_from_file_location('coverage_summary', SCRIPT)
coverage_summary = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(coverage_summary)


def _coverage_py_report() -> dict:
    """A coverage.py JSON report (`coverage json`), its paths relative to the current folder as pytest-cov writes."""
    files = {
        'src/recipeasy/main.py': (10, 8),
        'src/recipeasy/config.py': (30, 15),
        'src/recipeasy/domain/units.py': (100, 90),
        'src/recipeasy/domain/scale.py': (50, 50),
        'src/recipeasy/api/__init__.py': (0, 0),
        'src/recipeasy/api/recipes.py': (40, 10),
    }
    return {
        'files': {
            name: {'summary': {'num_statements': total, 'covered_lines': covered, 'missing_lines': total - covered}}
            for name, (total, covered) in files.items()
        },
        'totals': {'num_statements': 230, 'covered_lines': 173},
    }


def test_groups_coverage_py_files_by_package(tmp_path, monkeypatch):
    root = tmp_path / 'src' / 'recipeasy'
    monkeypatch.chdir(tmp_path)

    rows = coverage_summary.summarise(_coverage_py_report(), root)

    # By hand: api 0+40 lines, 0+10 covered; domain 150, 140; the two top-level modules 40, 23.
    assert rows == [
        ('api', 40, 10),
        ('domain', 150, 140),
        ('(top-level files)', 40, 23),
    ]


def test_groups_vitest_json_summary_by_folder(tmp_path):
    root = tmp_path / 'src'
    report = {
        'total': {'lines': {'total': 60, 'covered': 45, 'skipped': 0, 'pct': 75}},
        str(root / 'text.ts'): {'lines': {'total': 20, 'covered': 20, 'skipped': 0, 'pct': 100}},
        str(root / 'recipe' / 'RecipePage.tsx'): {'lines': {'total': 30, 'covered': 21, 'skipped': 0, 'pct': 70}},
        str(root / 'recipe' / 'scale.ts'): {'lines': {'total': 10, 'covered': 4, 'skipped': 0, 'pct': 40}},
    }

    rows = coverage_summary.summarise(report, root)

    assert rows == [('recipe', 40, 25), ('(top-level files)', 20, 20)]


def test_markdown_has_the_total_and_a_row_per_package():
    rows = [('api', 40, 10), ('domain', 150, 140), ('(top-level files)', 40, 23), ('empty', 0, 0)]

    text = coverage_summary.markdown('Backend coverage', rows)

    # Total 230 lines, 173 covered: 75.2%. api 25.0%, domain 93.3%, top level 57.5%; no lines counts as all covered,
    # as coverage.py reports an empty file.
    assert text.splitlines() == [
        '### Backend coverage: 75.2% of lines',
        '',
        '| Package | Lines | Covered | % |',
        '| --- | ---: | ---: | ---: |',
        '| api | 40 | 10 | 25.0% |',
        '| domain | 150 | 140 | 93.3% |',
        '| (top-level files) | 40 | 23 | 57.5% |',
        '| empty | 0 | 0 | 100.0% |',
        '| **Total** | **230** | **173** | **75.2%** |',
    ]


def test_main_prints_the_summary(tmp_path, monkeypatch, capsys):
    root = tmp_path / 'src' / 'recipeasy'
    monkeypatch.chdir(tmp_path)
    report_file = tmp_path / 'coverage.json'
    report_file.write_text(json.dumps(_coverage_py_report()), encoding='utf-8')

    coverage_summary.main([str(report_file), '--root', str(root), '--title', 'Backend coverage'])

    assert capsys.readouterr().out.splitlines()[0] == '### Backend coverage: 75.2% of lines'


def test_a_file_outside_the_root_is_counted_on_its_own_row(tmp_path):
    root = tmp_path / 'src'
    report = {
        'total': {'lines': {'total': 15, 'covered': 12, 'skipped': 0, 'pct': 80}},
        str(root / 'text.ts'): {'lines': {'total': 10, 'covered': 10, 'skipped': 0, 'pct': 100}},
        str(tmp_path / 'vite.config.ts'): {'lines': {'total': 5, 'covered': 2, 'skipped': 0, 'pct': 40}},
    }

    rows = coverage_summary.summarise(report, root)

    assert rows == [('(outside src)', 5, 2), ('(top-level files)', 10, 10)]


def test_a_report_with_no_lines_has_no_total_percentage():
    text = coverage_summary.markdown('Web coverage', [])

    assert text.splitlines()[0] == '### Web coverage: n/a of lines'
    assert text.splitlines()[-1] == '| **Total** | **0** | **0** | **n/a** |'
