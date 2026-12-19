"""Matching import names against the seeded catalogue (migrations 0003 and 0004), read through the repository (#43).

Expected ingredients are the seed's own names; scores are worked out by hand from the trigram rule described in
tests/domain/test_ingredient_matching.py.
"""

import uuid

import pytest

from recipeasy import db
from recipeasy.domain.catalogue import Ingredient
from recipeasy.domain.ingredient_matching import IngredientIndex
from recipeasy.domain.ingredient_parser import Confidence
from recipeasy.repositories import catalogue as repo


@pytest.fixture(scope='module')
def seeded(tmp_path_factory):
    conn = db.connect(tmp_path_factory.mktemp('seed') / 'seed.db')
    db.migrate(conn)
    yield conn
    conn.close()


@pytest.fixture(scope='module')
def index(seeded):
    return IngredientIndex(repo.catalogue_entries(seeded))


def name_of(conn, ingredient_id):
    return repo.get_ingredient(conn, ingredient_id).name


def test_the_entries_hold_every_ingredient_with_its_aliases(seeded):
    entries = {entry.name: entry for entry in repo.catalogue_entries(seeded)}
    assert len(entries) == seeded.execute('SELECT count(*) FROM ingredient').fetchone()[0]
    # 0019 (#181) adds Hebrew names.
    assert entries['Baking soda'].aliases == ('bicarbonate of soda', 'sodium bicarbonate', 'סודה לשתייה', 'סודה לשתיה')
    assert entries['Honey'].aliases == ('דבש',)
    assert entries['Egg'].ingredient_id == repo.find_ingredient(seeded, 'Egg').id


@pytest.mark.parametrize(
    ('name', 'expected', 'confidence'),
    [
        ('eggs', 'Egg', Confidence.HIGH),
        ('Egg yolks', 'Egg yolk', Confidence.HIGH),
        ('egg whites', 'Egg white', Confidence.HIGH),
        ('icing sugar', 'Powdered sugar', Confidence.HIGH),
        ('confectioners sugar', 'Powdered sugar', Confidence.HIGH),  # the alias has an apostrophe
        ('all purpose flour', 'All-purpose flour', Confidence.HIGH),
        ('self raising flour', 'Self-rising flour', Confidence.HIGH),
        ('unsalted butter', 'Butter', Confidence.HIGH),
        ('salted butter', 'Salted butter', Confidence.HIGH),
        ('pecan', 'Pecans', Confidence.HIGH),
        ('hazelnuts', 'Hazelnuts', Confidence.HIGH),
        ('pandan leaf', 'Pandan leaves', Confidence.HIGH),
        ('softened butter', 'Butter', Confidence.MEDIUM),
        ('large eggs', 'Egg', Confidence.MEDIUM),
        ('chopped walnuts', 'Walnuts', Confidence.MEDIUM),
        ('sifted cocoa powder', 'Cocoa powder', Confidence.MEDIUM),
    ],
)
def test_seeded_names_match(seeded, index, name, expected, confidence):
    result = index.match(name)
    assert (name_of(seeded, result.ingredient_id), result.confidence) == (expected, confidence)
    assert result.candidates == () and result.new_ingredient_name is None


def test_flour_alone_is_never_guessed_but_the_closest_flours_are_offered(seeded, index):
    # "flour": 6 trigrams, all in each of these. "AP flour" (an alias): 3 + 6 = 9, 12 / 15 = 0.8; "rye flour"
    # 4 + 6 = 10, 12 / 16 = 0.75; "cake flour" 5 + 6, 12 / 17 = 0.71; "bread flour" 6 + 6, 12 / 18 = 0.67;
    # "almond flour" 7 + 6, 12 / 19 = 0.63. Next would be "plain flour" (All-purpose again) and the rest lower.
    result = index.match('flour')
    assert result.ingredient_id is None and result.confidence is Confidence.LOW
    assert [(name_of(seeded, c.ingredient_id), c.score) for c in result.candidates] == [
        ('All-purpose flour', 0.8),
        ('Rye flour', 0.75),
        ('Cake flour', 0.71),
        ('Bread flour', 0.67),
        ('Almond flour', 0.63),
    ]
    assert result.new_ingredient_name == 'Flour'


@pytest.mark.parametrize('name', ['ground ginger root', 'ground hazelnuts', 'dried thyme', 'whole wheat'])
def test_a_word_that_names_another_ingredient_keeps_the_name_unmatched(index, name):
    assert index.match(name).ingredient_id is None


def test_a_new_ingredient_is_matched_once_the_cook_adds_it(tmp_path):
    # Matching reads the catalogue as it is now: a fresh index sees what the cook added.
    conn = db.connect(tmp_path / 'fresh.db')
    try:
        db.migrate(conn)
        assert IngredientIndex(repo.catalogue_entries(conn)).match('dragon fruits').ingredient_id is None
        added = repo.create_ingredient(conn, Ingredient(id=str(uuid.uuid4()), name='Dragon fruit'))
        assert IngredientIndex(repo.catalogue_entries(conn)).match('dragon fruits').ingredient_id == added.id
    finally:
        conn.close()


def test_a_stored_plural_reaches_matching(tmp_path):
    # The plural the cook stored (#124) is read with the catalogue, so an import naming it finds the ingredient.
    conn = db.connect(tmp_path / 'plural.db')
    try:
        db.migrate(conn)
        added = repo.create_ingredient(
            conn, Ingredient(id=str(uuid.uuid4()), name='Loaf of bread', plural_name='Loaves of bread')
        )
        (entry,) = [e for e in repo.catalogue_entries(conn) if e.ingredient_id == added.id]
        assert entry.plural_name == 'Loaves of bread'
        match = IngredientIndex(repo.catalogue_entries(conn)).match('loaves of bread')
        assert (match.ingredient_id, match.confidence) == (added.id, Confidence.HIGH)
    finally:
        conn.close()
