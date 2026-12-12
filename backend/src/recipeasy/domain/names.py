"""Name keys: the one way names of ingredients, categories, tags and aliases are compared."""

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
