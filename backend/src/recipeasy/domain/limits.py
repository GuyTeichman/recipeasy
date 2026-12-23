"""The bounds on what a recipe may hold that more than one layer enforces, each stated once.

The API's bodies, the patch format, the export format, the import readers and the domain's own checks import them
from here, so a value one of them accepts is never refused by another. A bound only one module uses stays there.
"""

MAX_TITLE = 50
"""The longest recipe title or variant name, the spaces around it aside: what a list, a heading and a phone show whole.
Checked on what is typed or changed; a longer one saved before still loads, imports and restores."""

MAX_DURATION_S = 366 * 24 * 60 * 60
"""The longest time of a recipe or a step: a year-long cure. Keeps a huge number out of SQLite's 64-bit INTEGER."""

MIN_COMPLEXITY = 1
MAX_COMPLEXITY = 10

MAX_SERVINGS = 10_000
"""Far past any kitchen."""

MAX_QUANTITY_TEXT = 200
"""The longest typed amount. It is read with regular expressions, so a bound keeps any slow input small, and this one
leaves room for "1 1/2 cups (about 350 g), sifted"."""

MIN_SCALE_FACTOR = 0.001
MAX_SCALE_FACTOR = 1000.0
"""How far a recipe or a line may be scaled: a thousandth to a thousandfold, which keeps scaled amounts finite."""

CONVERSION_TOLERANCE = 0.1
"""How far a printed conversion may be from the exact one: it is rounded (1 US cup is 236.6 ml, printed 240 or 250)."""

MAX_URL = 2048
"""The longest web address read, fetched or kept."""

MAX_REVISION = 2**53
"""The highest recipe revision: a client's number (a double) still counts it exactly."""

MAX_CAPTION = 300
"""The longest caption of a step photo."""

MAX_PLURAL = 200
"""The longest plural of an ingredient's name, as migration 0016's CHECK on `ingredient.plural_name`."""
