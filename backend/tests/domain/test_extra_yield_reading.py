"""Reading extra yields from a stated yield when importing (#259): "Yield 6 cups, or enough for 30 cupcakes".

Invented yields. Each "or" after the main yield is the same batch in other terms. The text is split only when every
piece after the main one reads as an amount with a unit, or as a range of one. A range is never made a number: its
text goes to the extra yield's note at low confidence, for the cook to set. At most medium (rule 7): an "or" says
the same batch, which the page does not promise.
"""

import json

import pytest
from cpu_time import cpu_time_under

from recipeasy.domain import draft as draft_schema
from recipeasy.domain.model_draft import drafts_from_reply, parse_reply
from recipeasy.domain.schema_org import page_draft
from recipeasy.domain.schema_org_draft import split_yields

MEDIUM = {'quantity': 'medium', 'unit': 'medium'}


def extra(quantity, unit, note=None, tin=None, confidence=None, checked=()):
    """An extra yield as the draft holds it, every field stated."""
    if confidence is None:
        confidence = MEDIUM | ({'note': 'medium'} if note else {}) | ({'tin': 'medium'} if tin else {})
    return {
        'quantity': quantity,
        'unit': unit,
        'note': note,
        'tin': tin,
        'confidence': confidence,
        'checked': list(checked),
    }


# An invented model reply: one recipe, everything but its yield fixed.
RECIPE = {
    'kind': 'recipe',
    'variant_of': None,
    'title': 'Invented vanilla buttercream',
    'description': None,
    'servings_text': None,
    'work_time_min': None,
    'total_time_min': None,
    'tin_size': None,
    'ingredient_groups': [{'label': None, 'lines': ['250 g butter', '500 g icing sugar']}],
    'steps': ['Beat the butter, then the sugar.'],
    'notes': None,
    'changes': [],
    'starts_before_document': False,
    'continues_after_document': False,
    'unsure': [],
}


def model_draft(yield_text, **changes):
    text = json.dumps({'recipes': [RECIPE | {'yield_text': yield_text} | changes]})
    [d] = drafts_from_reply(parse_reply(text))
    draft_schema.validate_draft(d)
    return d


def page_yield(value):
    data = json.dumps({'@context': 'https://schema.org', '@type': 'Recipe', 'name': 'Invented', 'recipeYield': value})
    html = f'<html><head><script type="application/ld+json">{data}</script></head></html>'
    d = page_draft(html.encode(), 'utf-8', 'https://example.com/invented')
    draft_schema.validate_draft(d)
    return d


# ---- the model's reading ----


def test_a_yield_and_what_it_is_enough_for_are_two_yields():
    d = model_draft('Yield 6 cups, or enough for 30 cupcakes')
    assert (d['yield_quantity'], d['yield_unit'], d['yield_label']) == (6, 'cups', None)
    assert d['extra_yields'] == [extra(30, 'cupcakes', note='enough for')]
    assert d['notes'] is None  # every word was read


def test_a_bracketed_tin_after_an_extra_yield_is_its_tin():
    d = model_draft('Makes 2 layers or 18 cupcakes (muffin tin)')
    assert (d['yield_quantity'], d['yield_unit']) == (2, 'layers')
    assert d['extra_yields'] == [extra(18, 'cupcakes', tin='muffin tin')]


def test_several_ors_are_several_yields_in_order():
    d = model_draft('Makes 1 batch, or 6 cups, or enough to frost 30 cupcakes')
    assert (d['yield_quantity'], d['yield_unit']) == (1, 'batch')
    assert d['extra_yields'] == [extra(6, 'cups'), extra(30, 'cupcakes', note='enough to frost')]


def test_a_range_is_never_made_a_number_its_text_is_the_note_at_low():
    d = model_draft('Makes 1 batch, or 18 to 24 cupcakes')
    assert d['extra_yields'] == [
        extra(None, None, note='18 to 24 cupcakes', confidence={'quantity': 'low', 'unit': 'low'})
    ]


def test_an_extra_yield_the_model_was_unsure_of_is_low():
    d = model_draft('Yield 6 cups, or enough for 30 cupcakes', unsure=['yield_text'])
    assert d['extra_yields'] == [
        extra(30, 'cupcakes', note='enough for', confidence={'quantity': 'low', 'unit': 'low', 'note': 'low'})
    ]


@pytest.mark.parametrize(
    'yield_text',
    [
        'Makes 12 muffins or so',  # "so" is no amount: no split
        'Makes 2 loaves, or 2 batches',  # a multiple is no extra yield
        'Makes 1 cake or 2 cakes or 3 cakes or 4 cakes or 5 cakes or 6 cakes or 7 cakes',  # more than five
    ],
)
def test_text_that_does_not_read_as_extra_yields_is_left_as_before(yield_text):
    assert model_draft(yield_text)['extra_yields'] == []


def test_yields_in_one_measure_are_read_as_one_yield_as_before():
    # "1.5 l" and "6 cups" are both volumes: saved, they would be refused, so the text is not split.
    d = model_draft('Makes 1.5 l, or 6 cups')
    assert d['extra_yields'] == []
    assert (d['yield_quantity'], d['yield_unit']) == (1.5, 'l')
    assert d['notes'] == 'Makes 1.5 l, or 6 cups'  # what the reading left out, kept
    assert page_yield(['1 l', '4 cups'])['extra_yields'] == []
    assert page_yield('2 layers, or 3 layers')['extra_yields'] == []


def test_a_draft_stored_before_extra_yields_reads_as_having_none():
    stored = json.loads(draft_schema.dump_draft(model_draft('Yield 6 cups')))
    del stored['extra_yields']
    assert draft_schema.validate_draft(stored)['extra_yields'] == []


def test_a_draft_extra_yield_with_an_unknown_part_is_refused():
    d = model_draft('Yield 6 cups, or 30 cupcakes')
    d['extra_yields'][0]['confidence'] = {'size': 'low'}
    with pytest.raises(draft_schema.DraftError, match=r'extra_yields\.0\.confidence\.size'):
        draft_schema.validate_draft(d)


# ---- schema.org recipeYield ----


def test_recipe_yield_with_an_or_is_read_into_two_yields():
    d = page_yield('6 cups, or enough for 30 cupcakes')
    assert (d['yield_quantity'], d['yield_unit'], d['yield_label']) == (6, 'cups', None)
    assert d['extra_yields'] == [extra(30, 'cupcakes', note='enough for')]


def test_each_further_amount_in_recipe_yield_is_an_extra_yield():
    d = page_yield(['1 loaf', '12 slices', '1 loaf'])
    assert (d['yield_quantity'], d['yield_unit']) == (1, 'loaf')
    assert d['extra_yields'] == [extra(12, 'slices')]  # the repeat is not a yield twice


def test_servings_in_recipe_yield_are_no_extra_yield():
    d = page_yield(['8', '8 servings', '24 cookies'])
    assert (d['servings_low'], d['yield_quantity'], d['yield_unit']) == (8, 24, 'cookies')
    assert d['extra_yields'] == []


# ---- after review: nothing dropped, nothing split it should not be ----


@pytest.mark.parametrize('text', ['Serves 8 or 2 loaves', '8 servings, or 2 loaves'])
def test_servings_with_an_or_keep_every_word_as_before(text):
    # Servings take no extra yield: the text is read whole, as before, its "or 2 loaves" never dropped.
    d = page_yield(text)
    assert d['extra_yields'] == []
    assert d['yield_label'] == text
    m = model_draft(text)
    assert m['extra_yields'] == []
    assert text in (m['yield_label'] or '') + (m['notes'] or '')


def test_an_or_inside_brackets_is_never_split():
    d = model_draft('Makes 6 cups (about 1.5 l, or 30 cupcakes)')
    assert d['extra_yields'] == []
    assert page_yield('6 cups (about 1.5 l, or 30 cupcakes)')['extra_yields'] == []
    assert model_draft('Makes 6 cups, or 18 cupcakes (muffin tin')['extra_yields'] == []  # unbalanced


def test_a_main_part_with_no_unit_is_not_split():
    # "Makes 12 or 24 mini muffins": the 12 has no noun of its own.
    assert model_draft('Makes 12 or 24 mini muffins')['extra_yields'] == []


def test_two_spellings_of_one_count_are_one_measure():
    assert model_draft('Makes 2 loaves or 1 loaf')['extra_yields'] == []


def test_a_dash_after_an_extra_yield_is_not_kept_in_its_note():
    [extra] = model_draft('Yield 6 cups, or enough for 30 cupcakes - frosted generously')['extra_yields']
    assert extra['note'] == 'enough for; frosted generously'


def test_a_long_run_of_spaces_is_read_at_once():
    # A regex that backtracks over whitespace would take seconds here; the text is collapsed and capped first.
    with cpu_time_under(1):
        split_yields('Makes 1 cup' + ' ' * 20_000 + 'x')
        split_yields('6 cups,' + ' ' * 20_000 + 'or' + ' ' * 20_000 + 'x')
        page_yield('6 cups' + ' ' * 20_000 + 'or 30 cupcakes')
