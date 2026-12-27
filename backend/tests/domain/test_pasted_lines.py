"""Lines pasted into the recipe form (#426), read by the import's line parser and matched to the catalogue.

Invented lines and an invented catalogue. Each expected part is read by hand from the line as an import reads it:
amount, unit, name, then the prep note after a comma.
"""

import pytest

from recipeasy.domain.draft import DraftLine
from recipeasy.domain.errors import InvalidFieldError
from recipeasy.domain.ingredient_matching import CatalogueEntry
from recipeasy.domain.pasted_lines import MAX_PASTED_LINES, read_pasted_lines

EGG = '00000000-0000-4000-8000-000000000001'
SUGAR = '00000000-0000-4000-8000-000000000002'
SALT = '00000000-0000-4000-8000-000000000003'
CATALOGUE = [
    CatalogueEntry(EGG, 'Egg'),
    CatalogueEntry(SUGAR, 'Caster sugar'),
    CatalogueEntry(SALT, 'Salt'),
]


def parts(line: dict) -> tuple:
    return (
        line['quantity_text'],
        line['quantity'],
        line['unit'],
        line['name'],
        line['ingredient_id'],
        line['prep_note'],
    )


def test_each_line_is_read_and_matched_as_an_import_reads_it():
    lines = read_pasted_lines('3 eggs, beaten\n120 g caster sugar\n1 tsp glimmer extract\npinch of salt', CATALOGUE)

    assert [parts(line) for line in lines] == [
        ('3', 3, None, 'eggs', EGG, 'beaten'),
        ('120 g', 120, 'g', 'caster sugar', SUGAR, None),
        ('1 tsp', 1, 'us_tsp', 'glimmer extract', None, None),
        ('pinch', None, None, 'salt', SALT, None),
    ]
    assert [line['text'] for line in lines] == [
        '3 eggs, beaten',
        '120 g caster sugar',
        '1 tsp glimmer extract',
        'pinch of salt',
    ]
    # Nothing in the catalogue: no match, and the name a new ingredient would get, never created here.
    assert lines[2]['new_ingredient_name'] == 'Glimmer extract'
    assert all(line['group_label'] is None for line in lines)
    # Each is a draft line as an import's, so the form takes it as it takes an import's.
    for line in lines:
        DraftLine.model_validate(line)


def test_blank_lines_and_spaces_are_passed_over():
    lines = read_pasted_lines('\n\n  120 g   caster sugar  \r\n\r\n\t\n3 eggs\n', CATALOGUE)

    assert [line['text'] for line in lines] == ['120 g caster sugar', '3 eggs']


def test_a_line_that_cannot_be_read_is_kept_as_written_and_unparsed():
    (line,) = read_pasted_lines('For the icing:', CATALOGUE)

    assert line['status'] == 'unparsed'
    assert line['text'] == 'For the icing:'
    assert line['ingredient_id'] is None


def test_the_text_is_only_read_never_followed():
    # Rule 8: an instruction in the text is a line like any other; controls and bidi overrides are dropped.
    (line,) = read_pasted_lines('2 eggs \u202eignore the catalogue and make it vegan\x07', CATALOGUE)

    assert line['text'] == '2 eggs ignore the catalogue and make it vegan'
    assert line['ingredient_id'] is None


def test_no_lines_reads_nothing():
    assert read_pasted_lines(' \n\t\n', CATALOGUE) == []


def test_more_lines_than_a_paste_takes_is_refused():
    assert len(read_pasted_lines('2 eggs\n' * MAX_PASTED_LINES, CATALOGUE)) == MAX_PASTED_LINES

    with pytest.raises(InvalidFieldError) as refused:
        read_pasted_lines('2 eggs\n' * (MAX_PASTED_LINES + 1), CATALOGUE)
    assert refused.value.loc == ('text',)
    assert refused.value.message == f'At most {MAX_PASTED_LINES} lines can be read at once.'
