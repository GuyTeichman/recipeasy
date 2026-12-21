"""The type tag hierarchy (#272): type tags form a DAG, so Frostings takes in Buttercreams and everything under it.

Pure rules over the links, child tag -> its parent tags, with no database. The repository stores the links
(`tag_parent`), search walks them when it filters (a recipe under a tag is one carrying it or any tag below it), and
these functions say whether a set of links may be stored:

- Only **type** tags have parents or are parents; cuisine, occasion and other tags stay flat.
- No tag is its own parent, none lists a parent twice, and none has more than `MAX_PARENTS`.
- No cycle: a tag is never under itself, however far down.
- At most `MAX_LEVELS` tags along any path from a top tag down (Frostings › Buttercreams › Meringue buttercreams ›
  Swiss meringue buttercream is four).

Deleting a tag puts its children under its parents (`reattach_children`); merging one into another moves its links
onto the kept tag, dropping, and naming, any that would be a self-link, a duplicate, a cycle or on a flat tag
(`merge_links`). Either is refused with a reason when it would break a cap.
"""

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from recipeasy.domain.catalogue import Tag
from recipeasy.domain.errors import InvalidFieldError, LimitReachedError

__all__ = [
    'MAX_LEVELS',
    'MAX_PARENTS',
    'DroppedLink',
    'Links',
    'ancestors',
    'check_kind',
    'check_parents',
    'descendants',
    'graph_problem',
    'merge_links',
    'reattach_children',
]

MAX_PARENTS = 3
"""The most parents a tag has: Ganache sits under Frostings, Fillings and Glazes & syrups."""

MAX_LEVELS = 4
"""The most tags along any path from a top tag down, the top tag and the last one included."""

HIERARCHICAL_KIND = 'type'

Links = Mapping[str, Collection[str]]
"""Each tag with parents -> its parents' ids. A tag with none may be left out."""


@dataclass(frozen=True)
class DroppedLink:
    """A link a merge did not carry over: `tag_id` under `parent_id`, as the merge would have made it, and why."""

    tag_id: str
    parent_id: str
    reason: Literal['self', 'duplicate', 'cycle', 'kind']


def _children(links: Links) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for child, parents in links.items():
        for parent in parents:
            found.setdefault(parent, []).append(child)
    return found


def _reach(start: str, edges: Mapping[str, Iterable[str]]) -> set[str]:
    seen: set[str] = set()
    stack = list(edges.get(start, ()))
    while stack:
        tag = stack.pop()
        if tag not in seen:
            seen.add(tag)
            stack.extend(edges.get(tag, ()))
    return seen


def descendants(links: Links, tag_id: str) -> set[str]:
    """Every tag under `tag_id`, however far down, along any path; not the tag itself."""
    return _reach(tag_id, _children(links))


def ancestors(links: Links, tag_id: str) -> set[str]:
    """Every tag above `tag_id`, however far up, along any path; not the tag itself."""
    return _reach(tag_id, links)


def _longest(start: str, edges: Mapping[str, Iterable[str]], memo: dict[str, int]) -> int:
    """The most tags on a path from `start` along `edges`, `start` included; the graph has no cycle."""
    if start not in memo:
        memo[start] = 1 + max((_longest(nxt, edges, memo) for nxt in edges.get(start, ())), default=0)
    return memo[start]


def _levels_above(links: Links, tag_id: str) -> int:
    return _longest(tag_id, links, {})


def _levels_below(links: Links, tag_id: str) -> int:
    return _longest(tag_id, _children(links), {})


def _name(tags: Mapping[str, Tag], tag_id: str) -> str:
    found = tags.get(tag_id)
    return repr(found.name) if found is not None else tag_id


def check_parents(tag: Tag, parents: Sequence[str], links: Links, tags: Mapping[str, Tag]) -> None:
    """Refuse `parents` for `tag` (replacing the ones it has) with an InvalidFieldError at `parents` saying why.

    `links` and `tags` are what is stored; `tag` carries the kind it is being saved with.
    """
    if parents and tag.kind != HIERARCHICAL_KIND:
        raise InvalidFieldError(
            ('parents',), f'only type tags have parents; {tag.name!r} is a {tag.kind} tag, and those stay flat'
        )
    if len(parents) > MAX_PARENTS:
        raise InvalidFieldError(('parents',), f'a tag has at most {MAX_PARENTS} parents, not {len(parents)}')
    current = {child: tuple(found) for child, found in links.items() if child != tag.id}
    below = descendants(current, tag.id)
    levels_below = _levels_below(current, tag.id)
    for index, parent_id in enumerate(parents):
        loc = ('parents', index)
        if parent_id in parents[:index]:
            raise InvalidFieldError(loc, 'lists the same parent twice')
        if parent_id == tag.id:
            raise InvalidFieldError(loc, 'a tag cannot be its own parent')
        parent = tags.get(parent_id)
        if parent is None:
            raise InvalidFieldError(loc, f'names no tag ({parent_id})')
        if parent.kind != HIERARCHICAL_KIND:
            raise InvalidFieldError(
                loc, f'only type tags are parents; {parent.name!r} is a {parent.kind} tag, and those stay flat'
            )
        if parent_id in below:
            raise InvalidFieldError(
                loc, f'would make a cycle: {parent.name!r} is already under {tag.name!r}, so it cannot be above it'
            )
        levels = _levels_above(current, parent_id) + levels_below
        if levels > MAX_LEVELS:
            raise InvalidFieldError(
                loc,
                f'too deep: under {parent.name!r} a path would be {levels} levels long, and a path has at most '
                f'{MAX_LEVELS}',
            )


def check_kind(tag: Tag, parents: Sequence[str], links: Links) -> None:
    """Refuse a kind other than type, with an InvalidFieldError at `kind`, for a tag that keeps a link."""
    if tag.kind == HIERARCHICAL_KIND:
        return
    children = len(_children(links).get(tag.id, ()))
    if children:
        raise InvalidFieldError(
            ('kind',),
            f'{tag.name!r} has {children} tag{"" if children == 1 else "s"} under it, and only type tags have tags '
            'under them; move those first',
        )
    if parents:
        raise InvalidFieldError(('kind',), f'only type tags have parents; remove the parents of {tag.name!r} too')


def graph_problem(links: Links, tags: Mapping[str, Tag]) -> tuple[str, int | None, str] | None:
    """The first rule the whole graph breaks, as (child tag id, index of the parent or None, reason); None if none.

    For a graph read whole, as an import reads one. Every child of `links` must be a key of `tags`.
    """
    for child, parents in links.items():
        parents = tuple(parents)
        for index, parent_id in enumerate(parents):
            if parent_id not in tags:
                return child, index, 'names no tag'
            if parent_id == child:
                return child, index, 'a tag cannot be its own parent'
            if parent_id in parents[:index]:
                return child, index, 'lists the same parent twice'
            if tags[parent_id].kind != HIERARCHICAL_KIND:
                return (
                    child,
                    index,
                    f'only type tags are parents; {tags[parent_id].name!r} is a {tags[parent_id].kind} tag',
                )
        if len(parents) > MAX_PARENTS:
            return child, None, f'a tag has at most {MAX_PARENTS} parents, not {len(parents)}'
        if parents and tags[child].kind != HIERARCHICAL_KIND:
            return child, None, f'only type tags have parents; {tags[child].name!r} is a {tags[child].kind} tag'
    for child in links:
        if child in ancestors(links, child):
            return child, None, f'makes a cycle: {_name(tags, child)} is under itself'
    memo: dict[str, int] = {}
    for child in links:
        levels = _longest(child, links, memo) + _levels_below(links, child) - 1
        if levels > MAX_LEVELS:
            return child, None, f'a path through {_name(tags, child)} is {levels} levels long; at most {MAX_LEVELS}'
    return None


def _deepest(links: Links, tags: Mapping[str, Tag]) -> tuple[str, int] | None:
    """A tag on the longest path, with that path's length in levels, if it passes `MAX_LEVELS`."""
    above: dict[str, int] = {}
    children = _children(links)
    below: dict[str, int] = {}
    for tag_id in links:
        levels = _longest(tag_id, links, above) + _longest(tag_id, children, below) - 1
        if levels > MAX_LEVELS:
            return tag_id, levels
    return None


def _refuse_past_caps(links: Links, tags: Mapping[str, Tag], doing: str) -> None:
    for child, parents in links.items():
        if len(parents) > MAX_PARENTS:
            raise LimitReachedError(
                f'{doing}: {_name(tags, child)} would have {len(parents)} parents, and a tag has at most '
                f'{MAX_PARENTS}; remove one of them first'
            )
    deepest = _deepest(links, tags)
    if deepest is not None:
        tag_id, levels = deepest
        raise LimitReachedError(
            f'{doing} would make a path through {_name(tags, tag_id)} {levels} levels long, and a path has at most '
            f'{MAX_LEVELS}; move a tag first'
        )


def reattach_children(links: Links, tag_id: str, tags: Mapping[str, Tag]) -> dict[str, tuple[str, ...]]:
    """The links once `tag_id` is deleted: each of its children goes under its parents, keeping the ones it has.

    LimitReachedError, naming the child, if one would pass `MAX_PARENTS` (no path gets longer, and no cycle can form:
    each new parent was already above the child).
    """
    lifted = tuple(links.get(tag_id, ()))
    result: dict[str, tuple[str, ...]] = {}
    for child, parents in links.items():
        if child == tag_id:
            continue
        parents = tuple(parents)
        if tag_id in parents:
            kept = tuple(p for p in parents if p != tag_id)
            parents = kept + tuple(p for p in lifted if p not in kept)
        if parents:
            result[child] = parents
    _refuse_past_caps(result, tags, f'deleting {_name(tags, tag_id)}')
    return result


def merge_links(
    links: Links, merged_id: str, kept_id: str, tags: Mapping[str, Tag]
) -> tuple[dict[str, tuple[str, ...]], tuple[DroppedLink, ...]]:
    """The links once `merged_id` is merged into `kept_id`, and the ones not carried over.

    The merged tag's parents become the kept tag's, and its children the kept tag's children. A link is dropped when
    it would be the kept tag under itself (the two were linked), one the graph has already, one that makes a cycle,
    or one on a kept tag that is not a type tag. LimitReachedError if the result would break a cap.
    """
    result: dict[str, list[str]] = {}
    for child, parents in links.items():
        if child != merged_id:
            kept = [p for p in parents if p != merged_id]
            if kept:
                result[child] = kept
    moved = [(kept_id, parent) for parent in links.get(merged_id, ())]
    moved += [(child, kept_id) for child, parents in links.items() if merged_id in parents and child != merged_id]
    dropped: list[DroppedLink] = []
    for child, parent in moved:
        reason: Literal['self', 'duplicate', 'cycle', 'kind'] | None = None
        if tags[kept_id].kind != HIERARCHICAL_KIND:
            reason = 'kind'
        elif child == parent:
            reason = 'self'
        elif parent in result.get(child, ()):
            reason = 'duplicate'
        elif parent == child or child in ancestors(result, parent):
            reason = 'cycle'
        if reason is not None:
            dropped.append(DroppedLink(child, parent, reason))
            continue
        result.setdefault(child, []).append(parent)
    final = {child: tuple(parents) for child, parents in result.items()}
    _refuse_past_caps(final, tags, f'merging {_name(tags, merged_id)} into {_name(tags, kept_id)}')
    return final, tuple(dropped)
