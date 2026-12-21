"""The type tag hierarchy's rules (#272): its guards, and how a delete or a merge carries the links over.

Every graph here is invented and small enough to check by hand; each expected value is read off the drawing in its
test, not from the code.
"""

import pytest

from recipeasy.domain.catalogue import Tag
from recipeasy.domain.errors import InvalidFieldError, LimitReachedError
from recipeasy.domain.tag_hierarchy import (
    MAX_LEVELS,
    MAX_PARENTS,
    DroppedLink,
    ancestors,
    check_kind,
    check_parents,
    descendants,
    graph_problem,
    merge_links,
    reattach_children,
)


def tags(*names: str, kind: str = 'type') -> dict[str, Tag]:
    """Tags whose id is their name, so a graph reads as written."""
    return {name: Tag(name, name, kind) for name in names}


ALL = tags('a', 'b', 'c', 'd', 'e', 'f', 'g') | tags('italian', kind='cuisine') | tags('party', kind='occasion')


def test_the_caps_are_three_parents_and_four_levels():
    assert (MAX_PARENTS, MAX_LEVELS) == (3, 4)


# a
# └─ b
#    ├─ c
#    └─ d ── (also under e)
# e
def test_descendants_and_ancestors_follow_every_path():
    links = {'b': ('a',), 'c': ('b',), 'd': ('b', 'e')}
    assert descendants(links, 'a') == {'b', 'c', 'd'}
    assert descendants(links, 'e') == {'d'}
    assert descendants(links, 'c') == set()
    assert ancestors(links, 'd') == {'a', 'b', 'e'}
    assert ancestors(links, 'a') == set()


# ---- setting a tag's parents ----


def test_parents_that_keep_every_rule_are_accepted():
    links = {'b': ('a',)}
    check_parents(ALL['c'], ['b', 'e'], links, ALL)  # c under b (level 3) and e: no error


def test_a_tag_is_not_its_own_parent():
    with pytest.raises(InvalidFieldError) as caught:
        check_parents(ALL['a'], ['b', 'a'], {}, ALL)
    assert caught.value.loc == ('parents', 1)
    assert 'its own parent' in caught.value.message


def test_a_parent_listed_twice_is_refused():
    with pytest.raises(InvalidFieldError) as caught:
        check_parents(ALL['c'], ['a', 'b', 'a'], {}, ALL)
    assert caught.value.loc == ('parents', 2)
    assert 'twice' in caught.value.message


def test_a_parent_that_names_no_tag_is_refused():
    with pytest.raises(InvalidFieldError) as caught:
        check_parents(ALL['c'], ['nothing'], {}, ALL)
    assert caught.value.loc == ('parents', 0)
    assert 'no tag' in caught.value.message


def test_at_most_three_parents():
    check_parents(ALL['g'], ['a', 'b', 'c'], {}, ALL)
    with pytest.raises(InvalidFieldError) as caught:
        check_parents(ALL['g'], ['a', 'b', 'c', 'd'], {}, ALL)
    assert caught.value.loc == ('parents',)
    assert 'at most 3' in caught.value.message


def test_only_type_tags_have_parents():
    with pytest.raises(InvalidFieldError) as caught:
        check_parents(ALL['italian'], ['a'], {}, ALL)
    assert caught.value.loc == ('parents',)
    assert 'cuisine' in caught.value.message
    check_parents(ALL['italian'], [], {}, ALL)  # no parents: fine for any kind


def test_only_type_tags_are_parents():
    with pytest.raises(InvalidFieldError) as caught:
        check_parents(ALL['a'], ['party'], {}, ALL)
    assert caught.value.loc == ('parents', 0)
    assert 'occasion' in caught.value.message


# a ─ b ─ c: putting a under c closes a loop (a under c under b under a).
def test_a_cycle_is_refused():
    links = {'b': ('a',), 'c': ('b',)}
    with pytest.raises(InvalidFieldError) as caught:
        check_parents(ALL['a'], ['c'], links, ALL)
    assert caught.value.loc == ('parents', 0)
    assert 'cycle' in caught.value.message
    assert "'c' is already under 'a'" in caught.value.message


# a ─ b ─ c is three levels; d ─ e below it would make five (a, b, c, d, e).
def test_at_most_four_levels_along_any_path():
    links = {'b': ('a',), 'c': ('b',), 'e': ('d',)}
    check_parents(ALL['e'], ['c'], {'b': ('a',), 'c': ('b',)}, ALL)  # a b c e: four levels
    with pytest.raises(InvalidFieldError) as caught:
        check_parents(ALL['d'], ['c'], links, ALL)  # a b c d e: five
    assert caught.value.loc == ('parents', 0)
    assert '5 levels' in caught.value.message and 'at most 4' in caught.value.message


def test_replacing_parents_is_judged_without_the_old_ones():
    # d sits under c (a b c d: four levels); moving it under a alone is two levels, whatever it had before.
    links = {'b': ('a',), 'c': ('b',), 'd': ('c',)}
    check_parents(ALL['d'], ['a'], links, ALL)


# ---- changing a tag's kind ----


def test_a_linked_tag_keeps_the_type_kind():
    links = {'b': ('a',)}
    with pytest.raises(InvalidFieldError) as caught:
        check_kind(Tag('a', 'a', 'cuisine'), [], links)
    assert caught.value.loc == ('kind',)
    assert '1 tag under it' in caught.value.message
    with pytest.raises(InvalidFieldError):
        check_kind(Tag('b', 'b', 'other'), ['a'], links)  # still given a parent
    check_kind(Tag('b', 'b', 'other'), [], links)  # its parent dropped in the same save: fine
    check_kind(Tag('c', 'c', 'cuisine'), [], links)


# ---- the whole graph, as an import reads it ----


def test_graph_problem_finds_each_rule_broken():
    assert graph_problem({'b': ('a',), 'c': ('b', 'a')}, ALL) is None
    assert graph_problem({'b': ('nothing',)}, ALL) == ('b', 0, 'names no tag')
    assert graph_problem({'b': ('b',)}, ALL) == ('b', 0, 'a tag cannot be its own parent')
    assert graph_problem({'b': ('a', 'a')}, ALL)[:2] == ('b', 1)
    assert graph_problem({'g': ('a', 'b', 'c', 'd')}, ALL)[:2] == ('g', None)
    assert graph_problem({'italian': ('a',)}, ALL)[:2] == ('italian', None)
    assert graph_problem({'a': ('party',)}, ALL)[:2] == ('a', 0)
    found = graph_problem({'a': ('c',), 'b': ('a',), 'c': ('b',)}, ALL)
    assert found is not None and 'cycle' in found[2]
    found = graph_problem({'b': ('a',), 'c': ('b',), 'd': ('c',), 'e': ('d',)}, ALL)
    assert found is not None and 'levels' in found[2]


# ---- deleting a tag ----


# a ─ b ─ c, and c also under d. Deleting b puts c under a (and keeps d).
def test_deleting_a_tag_puts_its_children_under_its_parents():
    links = {'b': ('a',), 'c': ('b', 'd')}
    assert reattach_children(links, 'b', ALL) == {'c': ('d', 'a')}


def test_deleting_a_root_leaves_its_children_as_roots():
    assert reattach_children({'b': ('a',)}, 'a', ALL) == {}


def test_a_child_already_under_a_parent_keeps_it_once():
    links = {'b': ('a',), 'c': ('b', 'a')}
    assert reattach_children(links, 'b', ALL) == {'c': ('a',)}


def test_a_delete_that_would_give_a_child_four_parents_is_refused():
    # b is under e and f; c is under b, a and d. Without b, c would be under a, d, e and f.
    links = {'b': ('e', 'f'), 'c': ('b', 'a', 'd')}
    with pytest.raises(LimitReachedError) as caught:
        reattach_children(links, 'b', ALL)
    assert "'c' would have 4 parents" in str(caught.value)


# ---- merging one tag into another ----


# Merge b into e.  Before: a ─ b ─ c, and d ─ e.  After: e under a and d, c under e.
def test_a_merge_moves_the_merged_tags_links_onto_the_kept_one():
    links = {'b': ('a',), 'c': ('b',), 'e': ('d',)}
    result, dropped = merge_links(links, 'b', 'e', ALL)
    assert result == {'c': ('e',), 'e': ('d', 'a')}
    assert dropped == ()


def test_a_merge_drops_the_link_between_the_two_tags():
    # b under e: once merged, it would be e under itself.
    result, dropped = merge_links({'b': ('e',), 'c': ('b',)}, 'b', 'e', ALL)
    assert result == {'c': ('e',)}
    assert dropped == (DroppedLink('e', 'e', 'self'),)


def test_a_merge_drops_a_duplicate_link():
    # c is under both b and e; after the merge it is under e once.
    result, dropped = merge_links({'c': ('b', 'e')}, 'b', 'e', ALL)
    assert result == {'c': ('e',)}
    assert dropped == (DroppedLink('c', 'e', 'duplicate'),)


def test_a_merge_drops_a_link_that_would_make_a_cycle():
    # b is under c, and c is under e. Moving b's parent onto e would put e under c under e.
    result, dropped = merge_links({'b': ('c',), 'c': ('e',)}, 'b', 'e', ALL)
    assert result == {'c': ('e',)}
    assert dropped == (DroppedLink('e', 'c', 'cycle'),)


def test_a_merge_into_a_tag_of_another_kind_drops_every_link():
    result, dropped = merge_links({'b': ('a',), 'c': ('b',)}, 'b', 'italian', ALL)
    assert result == {}
    assert dropped == (DroppedLink('italian', 'a', 'kind'), DroppedLink('c', 'italian', 'kind'))


def test_a_merge_that_would_give_four_parents_is_refused():
    links = {'b': ('a', 'c'), 'e': ('d', 'f')}
    with pytest.raises(LimitReachedError) as caught:
        merge_links(links, 'b', 'e', ALL)
    assert "'e' would have 4 parents" in str(caught.value)


def test_a_merge_that_would_make_five_levels_is_refused():
    # a ─ b ─ c and e ─ f ─ g. Merging c into e puts e under b: a, b, e, f, g is five levels.
    links = {'b': ('a',), 'c': ('b',), 'f': ('e',), 'g': ('f',)}
    with pytest.raises(LimitReachedError) as caught:
        merge_links(links, 'c', 'e', ALL)
    assert '5 levels' in str(caught.value)
