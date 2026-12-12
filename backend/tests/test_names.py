import pytest

from recipeasy.domain.names import name_key


@pytest.mark.parametrize(
    ('a', 'b'),
    [
        ('Crème', '  CRÈME '),
        ('Crème', 'Crème'),  # decomposed e + combining grave composes under NFKC
        ('brown  sugar', 'Brown\tSugar'),
        ('brown sugar', 'brown sugar'),  # no-break space folds to a plain space
        ('Straße', 'STRASSE'),  # casefold, not lower(): ß -> ss
    ],
)
def test_spellings_of_the_same_name_share_a_key(a, b):
    assert name_key(a) == name_key(b)


def test_key_is_trimmed_casefolded_and_single_spaced():
    assert name_key('  Dark   Brown\n Sugar ') == 'dark brown sugar'


def test_ligature_folds_under_nfkc():
    assert name_key('ﬁlo pastry') == 'filo pastry'


def test_fullwidth_letters_fold_to_ascii():
    assert name_key('ＭＩＳＯ') == 'miso'


def test_different_names_keep_different_keys():
    assert name_key('crème') != name_key('creme')  # accents are significant
    assert name_key('flour') != name_key('flours')


def test_blank_name_has_empty_key():
    assert name_key(' \t ') == ''


@pytest.mark.parametrize(
    'pasted',
    [
        'butter\u200b',  # zero-width space
        'but\u00adter',  # soft hyphen
        '\ufeffbutter',  # byte-order mark
        'but\u200cter',  # zero-width non-joiner
        'but\u200dter',  # zero-width joiner
    ],
)
def test_invisible_format_characters_are_dropped(pasted):
    assert name_key(pasted) == name_key('butter') == 'butter'


def test_format_character_between_words_does_not_hide_a_space():
    assert name_key('brown \u200bsugar') == 'brown sugar'
