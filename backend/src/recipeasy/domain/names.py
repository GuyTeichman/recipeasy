"""Name keys: the one way names of ingredients, categories, tags and aliases are compared; and `fold`, the looser
form spelling-insensitive matching compares (ingredient matching, recipe offers, recipe aliases)."""

import unicodedata


def name_key(name: str) -> str:
    """Return the lookup key for a name: NFKC, drop format characters, casefold, trim and collapse whitespace."""
    # NFKC first so composed/decomposed accents and compatibility forms (ligatures, full-width
    # letters, no-break spaces) agree. Format characters (Unicode category Cf: zero-width space,
    # soft hyphen, ZWJ/ZWNJ, BOM) are invisible and come along with text pasted from the web, so
    # they must not make 'butter' and 'butter​' two ingredients. casefold rather than lower()
    # so 'ß' matches 'SS'. Done in Python, not with COLLATE NOCASE, which folds ASCII letters only.
    normalised = unicodedata.normalize('NFKC', name)
    visible = ''.join(ch for ch in normalised if unicodedata.category(ch) != 'Cf')
    return ' '.join(visible.casefold().split())


# Removed rather than read as a space, so "confectioners' sugar" is "confectioners sugar". Hebrew's geresh and
# gershayim are its apostrophe and quotation mark.
_APOSTROPHES = frozenset('\'’ʼ׳״"')


def fold(name: str, *, marks: bool = False) -> str:
    """A name as spelling-insensitive matching compares it: name key, punctuation as spaces, marks dropped.

    With `marks`, accents and other marks are kept (composed again), so only case, spacing and punctuation fold.
    """
    out: list[str] = []
    for ch in unicodedata.normalize('NFKD', name_key(name)):
        kind = unicodedata.category(ch)[0]
        if kind in 'LN' or (kind == 'M' and marks):
            out.append(ch)
        elif kind != 'M' and ch not in _APOSTROPHES:
            out.append(' ')
    return unicodedata.normalize('NFC', ' '.join(''.join(out).split()))
