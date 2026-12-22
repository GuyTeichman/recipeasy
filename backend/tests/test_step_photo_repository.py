"""Step photos in the recipe repository (#95): add, caption, reorder, delete, and what a recipe edit does to them.

State is built through the repository's own operations (create a recipe, add photos, edit the recipe) on a
really migrated database, using invented recipes. The repository stores paths only; files are the API's.
"""

import uuid
from dataclasses import replace

import pytest

from recipeasy.domain.errors import ConflictError, InvalidFieldError, NotFoundError
from recipeasy.domain.recipe import Recipe, Step, StepPhoto
from recipeasy.repositories import recipe_photos as photos_repo
from recipeasy.repositories import recipes as repo


def new_id() -> str:
    return str(uuid.uuid4())


def path(n: int) -> str:
    """A stored photo path as `photos.save` would name it, distinct for each n."""
    return f'photos/{n:032x}.jpg'


def new_step(text) -> Step:
    return Step(id=new_id(), position=0, text=text)


def create(conn, *texts, title='Meringue') -> Recipe:
    steps = tuple(new_step(text) for text in texts)
    return repo.create_recipe(conn, Recipe(id=new_id(), title=title, steps=steps), minted_ids={s.id for s in steps})


def add(conn, recipe, step_index, n, caption=None) -> StepPhoto:
    photo = StepPhoto(new_id(), path(n), caption)
    photos_repo.add_step_photo(conn, recipe.id, recipe.steps[step_index].id, photo)
    return photo


def photos_of(conn, recipe, step_index=0) -> list[tuple[str, str | None]]:
    """The step's photos as (path, caption), in order, read back from the database."""
    step = repo.get_recipe(conn, recipe.id).steps[step_index]
    return [(p.path, p.caption) for p in step.photos]


# ---- add ----


def test_a_new_step_has_no_photos(conn):
    meringue = create(conn, 'Whisk the whites.')
    assert meringue.steps[0].photos == ()


def test_photos_are_added_in_order_with_their_captions(conn):
    meringue = create(conn, 'Whisk the whites.', 'Add the sugar.')
    first = add(conn, meringue, 0, 1, 'Soft peaks')
    second = add(conn, meringue, 0, 2)
    third = add(conn, meringue, 1, 3, 'Glossy')

    loaded = repo.get_recipe(conn, meringue.id)
    assert loaded.steps[0].photos == (first, second)
    assert loaded.steps[1].photos == (third,)
    assert first == StepPhoto(first.id, path(1), 'Soft peaks')


@pytest.mark.parametrize('caption', ['', '   ', '​'])
def test_a_blank_caption_is_stored_as_none(conn, caption):
    meringue = create(conn, 'Whisk the whites.')
    add(conn, meringue, 0, 1, caption)
    assert photos_of(conn, meringue) == [(path(1), None)]


def test_a_step_takes_at_most_six_photos(conn):
    meringue = create(conn, 'Whisk the whites.')
    for n in range(6):
        add(conn, meringue, 0, n)

    with pytest.raises(ConflictError, match='at most 6'):
        photos_repo.check_step_photo_room(conn, meringue.id, meringue.steps[0].id)
    with pytest.raises(ConflictError, match='at most 6'):
        add(conn, meringue, 0, 6)
    assert [p for p, _ in photos_of(conn, meringue)] == [path(n) for n in range(6)]
    assert not conn.in_transaction


def test_room_is_checked_per_step(conn):
    meringue = create(conn, 'Whisk the whites.', 'Add the sugar.')
    for n in range(6):
        add(conn, meringue, 0, n)
    photos_repo.check_step_photo_room(conn, meringue.id, meringue.steps[1].id)  # the other step is empty
    add(conn, meringue, 1, 6)
    assert len(photos_of(conn, meringue, 1)) == 1


def test_a_step_of_another_recipe_is_not_found(conn):
    meringue, tart = create(conn, 'Whisk the whites.'), create(conn, 'Bake.', title='Tart')
    with pytest.raises(NotFoundError):
        photos_repo.check_step_photo_room(conn, meringue.id, tart.steps[0].id)
    with pytest.raises(NotFoundError):
        photos_repo.add_step_photo(conn, meringue.id, tart.steps[0].id, StepPhoto(new_id(), path(1)))
    assert photos_of(conn, tart) == []


def test_an_unknown_recipe_or_step_is_not_found(conn):
    meringue = create(conn, 'Whisk the whites.')
    with pytest.raises(NotFoundError):
        photos_repo.check_step_photo_room(conn, new_id(), meringue.steps[0].id)
    with pytest.raises(NotFoundError):
        photos_repo.check_step_photo_room(conn, meringue.id, new_id())


LONG_AGO = '2000-01-01T00:00:00.000Z'


def set_long_ago(conn, recipe):
    """Backdate the recipe's updated_at, so a change within the same millisecond still shows."""
    conn.execute('UPDATE recipe SET updated_at = ? WHERE id = ?', (LONG_AGO, recipe.id))


def test_every_step_photo_change_marks_the_recipe_updated(conn):
    meringue = create(conn, 'Whisk the whites.')
    step_id = meringue.steps[0].id
    changes = [
        lambda: add(conn, meringue, 0, 1),
        lambda: photos_repo.update_step_photo(conn, meringue.id, step_id, photo_id(), caption='Soft peaks'),
        lambda: photos_repo.update_step_photo(conn, meringue.id, step_id, photo_id(), position=0),
        lambda: photos_repo.delete_step_photo(conn, meringue.id, step_id, photo_id()),
    ]

    def photo_id():
        return repo.get_recipe(conn, meringue.id).steps[0].photos[0].id

    for change in changes:
        set_long_ago(conn, meringue)
        change()
        assert repo.get_recipe(conn, meringue.id).updated_at > LONG_AGO


# ---- get ----


def test_get_step_photo_finds_it_only_under_its_own_recipe_and_step(conn):
    meringue = create(conn, 'Whisk the whites.', 'Add the sugar.')
    photo = add(conn, meringue, 0, 1, 'Soft peaks')
    whisk, sugar = (step.id for step in meringue.steps)

    assert photos_repo.get_step_photo(conn, meringue.id, whisk, photo.id) == photo
    for recipe_id, step_id, photo_id in [
        (meringue.id, sugar, photo.id),  # another step of the same recipe
        (new_id(), whisk, photo.id),
        (meringue.id, whisk, new_id()),
    ]:
        with pytest.raises(NotFoundError):
            photos_repo.get_step_photo(conn, recipe_id, step_id, photo_id)


# ---- caption and position ----


def test_update_sets_and_clears_the_caption(conn):
    meringue = create(conn, 'Whisk the whites.')
    photo = add(conn, meringue, 0, 1)
    step_id = meringue.steps[0].id

    photos_repo.update_step_photo(conn, meringue.id, step_id, photo.id, caption='Stiff peaks')
    assert photos_of(conn, meringue) == [(path(1), 'Stiff peaks')]
    photos_repo.update_step_photo(conn, meringue.id, step_id, photo.id, caption='  ')
    assert photos_of(conn, meringue) == [(path(1), None)]
    photos_repo.update_step_photo(conn, meringue.id, step_id, photo.id, caption='Again')
    photos_repo.update_step_photo(conn, meringue.id, step_id, photo.id, caption=None)
    assert photos_of(conn, meringue) == [(path(1), None)]


def test_update_without_a_caption_keeps_it(conn):
    meringue = create(conn, 'Whisk the whites.')
    first, _ = add(conn, meringue, 0, 1, 'Soft peaks'), add(conn, meringue, 0, 2)
    photos_repo.update_step_photo(conn, meringue.id, meringue.steps[0].id, first.id, position=1)
    assert photos_of(conn, meringue) == [(path(2), None), (path(1), 'Soft peaks')]


@pytest.mark.parametrize(
    ('moved', 'to', 'expected'),
    [
        # Photos 0 1 2 3; moving one takes it out and puts it back in at index `to`.
        (0, 3, [1, 2, 3, 0]),
        (3, 0, [3, 0, 1, 2]),
        (1, 2, [0, 2, 1, 3]),
        (2, 1, [0, 2, 1, 3]),
        (2, 2, [0, 1, 2, 3]),
    ],
)
def test_moving_a_photo_shifts_the_others(conn, moved, to, expected):
    meringue = create(conn, 'Whisk the whites.')
    added = [add(conn, meringue, 0, n) for n in range(4)]

    photos_repo.update_step_photo(conn, meringue.id, meringue.steps[0].id, added[moved].id, position=to)

    assert [p for p, _ in photos_of(conn, meringue)] == [path(n) for n in expected]
    positions = [row[0] for row in conn.execute('SELECT position FROM step_photo ORDER BY position')]
    assert positions == [0, 1, 2, 3]


@pytest.mark.parametrize('to', [-1, 2])
def test_a_position_past_the_ends_is_refused(conn, to):
    meringue = create(conn, 'Whisk the whites.')
    first, _ = add(conn, meringue, 0, 1), add(conn, meringue, 0, 2)
    with pytest.raises(InvalidFieldError, match='0 to 1') as error:
        photos_repo.update_step_photo(conn, meringue.id, meringue.steps[0].id, first.id, position=to)
    assert error.value.loc == ('position',)
    assert [p for p, _ in photos_of(conn, meringue)] == [path(1), path(2)]


def test_updating_an_unknown_photo_is_not_found(conn):
    meringue = create(conn, 'Whisk the whites.')
    with pytest.raises(NotFoundError):
        photos_repo.update_step_photo(conn, meringue.id, meringue.steps[0].id, new_id(), caption='x')


# ---- delete ----


def test_delete_returns_the_path_and_closes_the_gap(conn):
    meringue = create(conn, 'Whisk the whites.')
    added = [add(conn, meringue, 0, n) for n in range(3)]

    assert photos_repo.delete_step_photo(conn, meringue.id, meringue.steps[0].id, added[1].id) == path(1)

    assert [p for p, _ in photos_of(conn, meringue)] == [path(0), path(2)]
    positions = [row[0] for row in conn.execute('SELECT position FROM step_photo ORDER BY position')]
    assert positions == [0, 1]
    add(conn, meringue, 0, 9)  # appended after the gap is closed: position 2
    assert [p for p, _ in photos_of(conn, meringue)] == [path(0), path(2), path(9)]


def test_deleting_an_unknown_photo_is_not_found(conn):
    meringue = create(conn, 'Whisk the whites.')
    with pytest.raises(NotFoundError):
        photos_repo.delete_step_photo(conn, meringue.id, meringue.steps[0].id, new_id())


# ---- recipe edits and deletes ----


def test_editing_and_reordering_steps_keeps_their_photos(conn):
    meringue = create(conn, 'Whisk the whites.', 'Add the sugar.')
    whisk_photo = add(conn, meringue, 0, 1, 'Soft peaks')
    sugar_photo = add(conn, meringue, 1, 2)
    whisk, sugar = meringue.steps
    stored = repo.get_recipe(conn, meringue.id)
    # The edit body never carries photos (the API builds steps without them).
    edited = replace(
        stored,
        steps=(replace(sugar, text='Add the sugar slowly.', photos=()), replace(whisk, photos=())),
    )

    saved, removed = repo.update_recipe(conn, edited, minted_ids=set())

    assert removed == []
    assert [(s.id, s.text, s.photos) for s in saved.steps] == [
        (sugar.id, 'Add the sugar slowly.', (sugar_photo,)),
        (whisk.id, 'Whisk the whites.', (whisk_photo,)),
    ]


def test_removing_a_step_removes_its_photos_and_returns_their_paths(conn):
    meringue = create(conn, 'Whisk the whites.', 'Add the sugar.')
    add(conn, meringue, 0, 1)
    add(conn, meringue, 0, 2)
    kept = add(conn, meringue, 1, 3)
    stored = repo.get_recipe(conn, meringue.id)

    saved, removed = repo.update_recipe(conn, replace(stored, steps=(stored.steps[1],)), minted_ids=set())

    assert sorted(removed) == [path(1), path(2)]
    assert [s.photos for s in saved.steps] == [(kept,)]
    assert conn.execute('SELECT count(*) FROM step_photo').fetchone()[0] == 1


def test_a_refused_edit_keeps_the_photos_and_returns_nothing(conn):
    meringue = create(conn, 'Whisk the whites.')
    add(conn, meringue, 0, 1)
    stored = repo.get_recipe(conn, meringue.id)
    with pytest.raises(InvalidFieldError):
        repo.update_recipe(conn, replace(stored, title=' ', steps=()), minted_ids=set())
    assert photos_of(conn, meringue) == [(path(1), None)]


def test_delete_recipe_returns_its_photo_and_every_step_photo(conn):
    meringue = create(conn, 'Whisk the whites.', 'Add the sugar.')
    other = create(conn, 'Bake.', title='Tart')
    photos_repo.set_photo(conn, meringue.id, path(10))
    add(conn, meringue, 0, 1)
    add(conn, meringue, 1, 2)
    add(conn, other, 0, 3)

    assert sorted(repo.delete_recipe(conn, meringue.id)) == [path(1), path(2), path(10)]

    assert photos_repo.photo_paths(conn) == {path(3)}


def test_delete_recipe_without_photos_returns_no_paths(conn):
    assert repo.delete_recipe(conn, create(conn, 'Whisk.').id) == []


def test_photo_paths_include_step_photos(conn):
    meringue = create(conn, 'Whisk the whites.')
    photos_repo.set_photo(conn, meringue.id, path(10))
    add(conn, meringue, 0, 1)
    assert photos_repo.photo_paths(conn) == {path(10), path(1)}
