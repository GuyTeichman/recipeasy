"""The Recipes page's shelf layout (#285): the cook's order of its shelves, and the shelves hidden from it.

Pure: no database. A shelf is named by its tag's id (a top type tag, as the page shows them), or by `UNTAGGED` for
the shelf of recipes with no type tag. The page works out the shelves and their default order itself; the layout
only records what the cook changed, so a shelf it does not name falls in where the page's default puts it.

Stored as one JSON value in the `setting` table and exported as `settings.shelves`, both left out while unset.
"""

import json
import re
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from typing import cast

from recipeasy.domain.catalogue import Tag
from recipeasy.domain.errors import InvalidFieldError

__all__ = ['MAX_SHELVES', 'SHELF_ID', 'UNTAGGED', 'ShelfLayout', 'check_layout', 'decode', 'encode', 'is_untagged']

UNTAGGED = 'untagged'
"""The shelf of recipes with no type tag, which no tag id names."""

SHELF_ID = r'^([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|untagged)$'
"""A tag's id, a lowercase uuid, or `UNTAGGED`."""

MAX_SHELVES = 1000
"""The most entries either list holds: far more than any library's top tags, so it only bounds a bad request."""

_SHELF_ID = re.compile(SHELF_ID)


def is_untagged(tags: Iterable[Tag]) -> bool:
    """Whether a recipe with these tags sits on the Untagged shelf: none is a type tag, whatever others it has.

    The rule the page shelves by (web/src/shelves/shelves.ts `buildShelves`), for the pass that suggests tags (#288).
    """
    return not any(tag.kind == 'type' for tag in tags)


@dataclass(frozen=True)
class ShelfLayout:
    """The shelves in the cook's order (those named first, the rest after them), and the ones hidden."""

    order: tuple[str, ...] = ()
    hidden: tuple[str, ...] = ()

    @property
    def is_empty(self) -> bool:
        """Nothing changed from the default: stored, it is unset."""
        return not self.order and not self.hidden

    def known(self, tag_ids: Collection[str]) -> 'ShelfLayout':
        """The layout without the shelves of tags that are gone (deleted or merged away)."""

        def keep(ids: Sequence[str]) -> tuple[str, ...]:
            return tuple(shelf for shelf in ids if shelf == UNTAGGED or shelf in tag_ids)

        return ShelfLayout(keep(self.order), keep(self.hidden))


def check_layout(layout: ShelfLayout) -> None:
    """InvalidFieldError at the first entry that is no shelf id or names a shelf already listed."""
    for field in ('order', 'hidden'):
        ids: tuple[str, ...] = getattr(layout, field)
        if len(ids) > MAX_SHELVES:
            raise InvalidFieldError((field,), f'lists more than {MAX_SHELVES} shelves')
        seen: set[str] = set()
        for index, shelf in enumerate(ids):
            if not _SHELF_ID.match(shelf):
                raise InvalidFieldError((field, index), f"{shelf!r} is no tag id (a lowercase uuid) nor 'untagged'")
            if shelf in seen:
                raise InvalidFieldError((field, index), 'names a shelf listed already')
            seen.add(shelf)


def encode(layout: ShelfLayout) -> str:
    """The layout as the `setting` table stores it."""
    return json.dumps({'order': list(layout.order), 'hidden': list(layout.hidden)}, separators=(',', ':'))


def decode(stored: str) -> ShelfLayout | None:
    """A stored layout, or None when it cannot be read (then the page shows its default, which hides nothing)."""
    try:
        value = json.loads(stored)
        order: tuple[object, ...] = tuple(value['order'])
        hidden: tuple[object, ...] = tuple(value['hidden'])
        if not all(isinstance(shelf, str) for shelf in (*order, *hidden)):
            return None
        layout = ShelfLayout(cast(tuple[str, ...], order), cast(tuple[str, ...], hidden))  # each checked just above
        check_layout(layout)
    except (ValueError, TypeError, KeyError):
        return None
    return layout
