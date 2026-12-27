"""Each shared bound has one value and one home (#365)."""

import re
from pathlib import Path

import pytest

import recipeasy
from recipeasy.domain import limits

SOURCE = Path(recipeasy.__file__).parent


@pytest.mark.parametrize(
    ('name', 'value'),
    [
        ('MAX_TITLE', 50),
        ('MAX_DURATION_S', 31_622_400),  # 366 days of 86 400 s
        ('MIN_COMPLEXITY', 1),
        ('MAX_COMPLEXITY', 10),
        ('MAX_SERVINGS', 10_000),
        ('MAX_QUANTITY_TEXT', 200),
        ('MIN_SCALE_FACTOR', 0.001),
        ('MAX_SCALE_FACTOR', 1000),
        ('CONVERSION_TOLERANCE', 0.1),
        ('MAX_URL', 2048),
        ('MAX_REVISION', 9_007_199_254_740_992),
        ('MAX_CAPTION', 300),
        ('MAX_PLURAL', 200),
        ('MAX_DESCRIPTION', 5000),
        ('MAX_STEP_TEXT', 5000),
        ('MAX_NOTES', 10_000),
        ('MAX_PREP_NOTE', 500),
        ('MAX_SHORT_TEXT', 200),
        ('MAX_SOURCE', 2048),
    ],
)
def test_a_limit_keeps_its_value(name, value):
    assert getattr(limits, name) == value


def test_no_other_module_states_a_shared_limit_again():
    names = '|'.join(name for name in vars(limits) if name.isupper())
    stated = re.compile(rf'^_?(?:{names})\b[^=\n]*=', re.MULTILINE)
    again = [
        f'{path.relative_to(SOURCE)}: {found}'
        for path in sorted(SOURCE.rglob('*.py'))
        if path != Path(limits.__file__)
        for found in stated.findall(path.read_text(encoding='utf-8'))
    ]
    assert again == []
