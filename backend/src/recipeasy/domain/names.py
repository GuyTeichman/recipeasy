"""Name keys: the one way names of ingredients, categories, tags and aliases are compared."""

import unicodedata


def name_key(name: str) -> str:
    """Return the lookup key for a name: NFKC, then casefold, then trim and collapse whitespace."""
    # NFKC first so composed/decomposed accents and compatibility forms (ligatures, full-width
    # letters, no-break spaces) agree; casefold rather than lower() so 'ß' matches 'SS'. This is
    # done in Python, not with COLLATE NOCASE, which folds ASCII letters only.
    return ' '.join(unicodedata.normalize('NFKC', name).casefold().split())
