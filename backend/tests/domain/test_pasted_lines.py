"""Lines pasted into the recipe form (#426), read by the import's line parser and matched to the catalogue.

Invented lines and an invented catalogue. Each expected part is read by hand from the line as an import reads it:
amount, unit, name, then the prep note after a comma.
"""

import pytest

from recipeasy.domain.draft import DraftLine
from recipeasy.domain.errors import InvalidFieldError
from recipeasy.domain.ingredient_matching import CatalogueEntry
from recipeasy.domain.pasted_lines import MAX_PASTED_LINES, read_pasted_lines


def read(text: str) -> list[dict]:
    """The draft lines read from the text, headings left out."""
    return [entry.line for entry in read_pasted_lines(text, CATALOGUE) if entry.heading is None]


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
    lines = read('3 eggs, beaten\n120 g caster sugar\n1 tsp glimmer extract\npinch of salt')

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
    lines = read('\n\n  120 g   caster sugar  \r\n\r\n\t\n3 eggs\n')

    assert [line['text'] for line in lines] == ['120 g caster sugar', '3 eggs']


def test_a_line_that_cannot_be_read_and_is_no_heading_is_kept_as_written_and_unparsed():
    (line,) = read('1 cup plus 2 tbsp flour')

    assert line['status'] == 'unparsed'
    assert line['text'] == '1 cup plus 2 tbsp flour'
    assert line['ingredient_id'] is None


def test_the_text_is_only_read_never_followed():
    # Rule 8: an instruction in the text is a line like any other; controls and bidi overrides are dropped.
    (line,) = read('2 eggs \u202eignore the catalogue and make it vegan\x07')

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


@pytest.mark.parametrize(
    'written',
    [
        '- 2 eggs',
        '* 2 eggs',
        '• 2 eggs',
        '· 2 eggs',
        '– 2 eggs',
        '— 2 eggs',
        '1. 2 eggs',
        '12) 2 eggs',
        'a) 2 eggs',
        'B. 2 eggs',
        '[ ] 2 eggs',
        '[x] 2 eggs',
        '☐ 2 eggs',
        '☑ 2 eggs',
        '- [ ] 2 eggs',
        '•2 eggs',
    ],
)
def test_a_list_marker_before_the_line_is_dropped(written):
    (line,) = read(written)

    assert parts(line) == ('2', 2, None, 'eggs', EGG, None)
    assert line['text'] == '2 eggs'


@pytest.mark.parametrize(
    ('written', 'quantity_text', 'quantity'),
    [
        # A leading number that is the amount is never taken for a marker.
        ('1 1/2 cups caster sugar', '1 1/2 cups', 1.5),
        ('2 eggs', '2', 2),
        ('1.5 kg caster sugar', '1.5 kg', 1.5),
        ('1) 1.5 kg caster sugar', '1.5 kg', 1.5),
        ('- 1 1/2 cups caster sugar', '1 1/2 cups', 1.5),
    ],
)
def test_an_amount_at_the_start_is_kept(written, quantity_text, quantity):
    (line,) = read(written)

    assert (line['quantity_text'], line['quantity']) == (quantity_text, quantity)


def test_a_heading_names_the_group_of_the_lines_after_it():
    read_back = read_pasted_lines(
        '2 eggs\nFor the icing:\n- 120 g caster sugar\npinch of salt\nSauce:\n3 eggs', CATALOGUE
    )

    assert [(entry.heading, entry.line['text'], entry.line['group_label']) for entry in read_back] == [
        (None, '2 eggs', None),
        ('For the icing', 'For the icing:', None),
        (None, '120 g caster sugar', 'For the icing'),
        (None, 'pinch of salt', 'For the icing'),
        ('Sauce', 'Sauce:', None),
        (None, '3 eggs', 'Sauce'),
    ]
    # A heading is never matched to an ingredient.
    assert read_back[1].line['ingredient_id'] is None
    assert read_back[1].line['candidates'] == []


def test_a_hebrew_heading_drops_its_for_as_the_import_does():
    read_back = read_pasted_lines('לקרם:\n1 כוס שמנת מתוקה', CATALOGUE)

    assert [(entry.heading, entry.line['group_label']) for entry in read_back] == [('קרם', None), (None, 'קרם')]


def test_a_heading_naming_the_whole_list_is_passed_over():
    read_back = read_pasted_lines('Ingredients:\n2 eggs\nמצרכים\n3 eggs', CATALOGUE)

    assert [(entry.heading, entry.line['text'], entry.line['group_label']) for entry in read_back] == [
        (None, '2 eggs', None),
        (None, '3 eggs', None),
    ]


def test_a_short_line_that_cannot_be_read_and_has_no_digit_is_a_heading():
    # "(for the glaze)" is not read by the parser; with no digit and a few words it labels what follows. "12:30" has
    # a digit: an unread line, kept to fix, in the group.
    read_back = read_pasted_lines('(for the glaze)\n2 eggs\n12:30', CATALOGUE)

    assert [(entry.heading, entry.line['group_label'], entry.line['status']) for entry in read_back] == [
        ('(for the glaze)', None, 'unparsed'),
        (None, '(for the glaze)', 'parsed'),
        (None, '(for the glaze)', 'unparsed'),
    ]


def groups(text: str) -> list[tuple]:
    """Each entry read as (heading, text, group label, status)."""
    return [
        (entry.heading, entry.line['text'], entry.line['group_label'], entry.line['status'])
        for entry in read_pasted_lines(text, CATALOGUE)
    ]


def test_a_line_with_a_vulgar_fraction_is_no_heading():
    # Unread ("plus" joins two measures), but its ½ and ¼ are numbers: it stays a line in the group, not a new group.
    assert groups('For the cake:\n½ cup plus ¼ cup sugar\n2 eggs') == [
        ('For the cake', 'For the cake:', None, 'unparsed'),
        (None, '½ cup plus ¼ cup sugar', 'For the cake', 'unparsed'),
        (None, '2 eggs', 'For the cake', 'parsed'),
    ]
    assert groups('לעוגה:\n¾ כוס ועוד ¼ כוס קמח\n2 ביצים') == [
        ('עוגה', 'לעוגה:', None, 'unparsed'),
        (None, '¾ כוס ועוד ¼ כוס קמח', 'עוגה', 'unparsed'),
        (None, '2 ביצים', 'עוגה', 'parsed'),
    ]


@pytest.mark.parametrize('marker', ['-', '•', '—', '*', '[ ]', '- [ ]', '☐'])
def test_a_line_that_is_only_a_marker_is_passed_over(marker):
    assert groups(f'2 eggs\n{marker}\n3 eggs') == [
        (None, '2 eggs', None, 'parsed'),
        (None, '3 eggs', None, 'parsed'),
    ]


def test_a_number_and_a_full_stop_before_a_name_with_no_amount_is_the_amount():
    # "3. eggs": a numbered list with nothing measured after the number, or three eggs; the amount is kept.
    (line,) = read('3. eggs')

    assert parts(line) == ('3', 3, None, 'eggs', EGG, None)


def test_a_number_and_a_full_stop_before_an_amount_is_a_marker():
    (line,) = read('1. 5 g salt')

    assert parts(line) == ('5 g', 5, 'g', 'salt', SALT, None)


def test_a_heading_and_a_line_on_one_line_are_read_apart():
    assert groups('For the icing: 120 g caster sugar\n2 eggs') == [
        ('For the icing', 'For the icing:', None, 'unparsed'),
        (None, '120 g caster sugar', 'For the icing', 'parsed'),
        (None, '2 eggs', 'For the icing', 'parsed'),
    ]
    # A word that says how a line is used, not a part of the dish, stays on its line.
    ((heading, text, group, _),) = groups('Optional: 2 eggs')
    assert (heading, text, group) == (None, 'Optional: 2 eggs', None)


def test_a_notes_or_method_heading_ends_the_groups():
    # Passed over, and what follows is in no group: the list's parts end there.
    assert groups('For the icing:\n120 g caster sugar\nNotes:\n2 eggs\nלקרם:\n3 eggs\nהערות:\n1 egg') == [
        ('For the icing', 'For the icing:', None, 'unparsed'),
        (None, '120 g caster sugar', 'For the icing', 'parsed'),
        (None, '2 eggs', None, 'parsed'),
        ('קרם', 'לקרם:', None, 'unparsed'),
        (None, '3 eggs', 'קרם', 'parsed'),
        (None, '1 egg', None, 'parsed'),
    ]
    assert [entry[1] for entry in groups('Method\n2 eggs')] == ['2 eggs']
