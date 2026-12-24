"""A stored amount in a few words, as "Was:" says it: the table the web's "Now:" is held to as well (#429)."""

import json
from pathlib import Path

import pytest

from recipeasy.domain.display import entered_amount
from recipeasy.domain.ranges import amount_in_brackets
from recipeasy.domain.recipe import IngredientLine

CASES = json.loads((Path(__file__).parents[1] / 'fixtures' / 'amounts' / 'worded.json').read_text(encoding='utf-8'))


@pytest.mark.parametrize('case', CASES, ids=lambda case: f'{case["text"]} in {case["unit"]}')
def test_an_amount_is_said_as_typed_with_its_unit_never_rounded(case):
    text, quantity, unit = case['text'], case['quantity'], case['unit']
    assert amount_in_brackets(text, quantity, unit) == case['in_brackets']
    line = IngredientLine(id='line', position=0, quantity_text=text, quantity=quantity, unit=unit)
    assert (entered_amount(line) or '') == case['words']
