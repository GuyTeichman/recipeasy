"""The starter taxonomy (#272, #497): type tags for what a cook makes, already arranged in the type tag hierarchy.

Reviewed as data. Each entry is a type tag with a fixed id, so it is the same tag on every install, and the keys of
the tags it sits under. A tag may sit under several (Ganache is a frosting, a filling and a glaze), within the
hierarchy's caps (`domain.tag_hierarchy`: at most 3 parents, at most 4 levels along any path; a test checks).

The tags come in batches, each seeded by a migration of its own: 0029 the first (#272), 0033 the second (#497, more
desserts and the savory side). The import's seed catch-up re-applies each batch to an export from before its migration
(`repositories.tags.seed_starter_tags`), by one rule: the cook's tags come first. A starter tag whose name the cook
already uses (compared by name key, as tag names are) is skipped, never merged, renamed or retyped, and no link is made
to or from a tag of the cook's. A link to a starter tag of an earlier batch is made only while that tag is still as
seeded (its id, name and kind; the cook may have renamed, retyped or deleted it) and the link keeps the hierarchy's
caps; a tag that cannot have a parent is simply left without it, at the top if it has no other. Changing a batch that
has shipped needs a new migration, never an edit of the old one.

The tree, top tags first (a tag under two parents is listed under each):

    Cakes: Layer cakes, Sponge cakes, Butter cakes, Chiffon cakes, Cheesecakes, Cupcakes, Mousse cakes,
      Small cakes (canelés, madeleines, financiers)
    Frostings
      Buttercreams: American buttercream, French buttercream,
        Meringue buttercreams: Swiss meringue buttercream, Italian meringue buttercream
      Cream cheese frostings, Whipped creams, Ganache
    Fillings: Curds, Custards & pastry creams, Mousses (Mousse cakes), Fruit fillings (Jams), Caramel, Ganache
    Glazes & syrups: Glazes, Simple syrups, Ganache
    Meringues: Pavlova, Macarons, Meringue cookies, Meringue buttercreams
    Pastries
      Laminated doughs: Croissants, Puff pastry, Danish
      Enriched doughs: Brioche, Babka
      Choux: Éclairs, Profiteroles, Cream puffs
      Shortcrust & sablé: Shortbread, Tart shells
      Fried doughs (doughnuts, churros, beignets), Savory pastries
    Cookies: Macarons, Meringue cookies, Shortbread
    Brownies & bars
    Pies & tarts: Tart shells
    Breads
      Yeast breads: Enriched doughs, Pizza & flatbreads
      Quick breads (muffins too)
    Sauces
    Confections: Fudge & milk sweets (milk peda, burfi), Chocolates & truffles, Candies & brittles (toffee, nougat),
      Marshmallows
    Fruit desserts: Crumbles & cobblers (crisps too), Baked & poached fruit
    Puddings & spoon desserts: Puddings (rice, bread, sticky toffee), Panna cotta & jellies, Soufflés,
      Custards & pastry creams (crème brûlée, flan)
    Frozen desserts: Ice cream, Sorbets, Semifreddo
    Plated desserts (assembled to serve, such as crêpes Suzette)
    Savory bakes: Savory pies & quiches (pot pies, galettes), Savory pastries (burekas, sausage rolls, empanadas,
      samosas), Pizza & flatbreads (focaccia, pita, lahmacun), Crackers & savory biscuits
    Mains: Pasta & noodles, Rice & grains, Stews & curries, Roasts
    Soups
    Salads
    Starters & snacks (dips, spreads, fritters)
    Sides (vegetables, potatoes)
    Condiments & preserves (pickles, chutneys): Jams
    Crêpes & pancakes (waffles, blintzes)
    Breakfast (eggs, granola, porridge)
"""

# ruff: noqa: E501

from dataclasses import dataclass

__all__ = ['BATCHES', 'STARTER_LINKS', 'STARTER_TAGS', 'StarterBatch', 'StarterTag']


@dataclass(frozen=True)
class StarterTag:
    """A type tag of the starter taxonomy; `parents` are other entries' keys."""

    key: str
    id: str
    name: str
    parents: tuple[str, ...] = ()


@dataclass(frozen=True)
class StarterBatch:
    """The starter tags one migration seeded; `links` put a tag of an earlier batch under one of this batch's."""

    migration: int
    tags: tuple[StarterTag, ...]
    links: tuple[tuple[str, str], ...] = ()
    """(child key, parent key), beyond the parents the tags list themselves."""


def _tag(key: str, id: str, name: str, *parents: str) -> StarterTag:
    return StarterTag(key, id, name, parents)


# fmt: off
_FIRST: tuple[StarterTag, ...] = (
    # Cakes
    _tag('cakes', 'f13dce63-009e-44d5-a2bc-19d38d5bd0b1', 'Cakes'),
    _tag('layer_cakes', 'bf931166-4d60-417b-812a-3e4f3e55d684', 'Layer cakes', 'cakes'),
    _tag('sponge_cakes', '3c8b6965-1622-400c-be12-2bec621e52e6', 'Sponge cakes', 'cakes'),
    _tag('butter_cakes', 'e71ea4b2-eb1e-4bca-9de1-1750d09a7f1a', 'Butter cakes', 'cakes'),
    _tag('chiffon_cakes', '01c4d06d-d0ac-4b8c-b536-24ada1eafa15', 'Chiffon cakes', 'cakes'),
    _tag('cheesecakes', 'a636856a-6b6d-4dfc-92dd-3004114878a6', 'Cheesecakes', 'cakes'),
    _tag('cupcakes', '3419d0f8-b26d-4e88-b2a9-5d898120debd', 'Cupcakes', 'cakes'),
    # Frostings
    _tag('frostings', 'd7d8c369-985b-48f2-83f9-0b40275f9730', 'Frostings'),
    _tag('buttercreams', 'a6c163d0-feac-48c9-b4a8-f1f1f376403b', 'Buttercreams', 'frostings'),
    _tag('american_buttercream', '87006942-19bf-4d7c-b220-257da258c52a', 'American buttercream', 'buttercreams'),
    _tag('french_buttercream', 'fb8d4e49-0e73-460a-9ac3-05036758e91e', 'French buttercream', 'buttercreams'),
    _tag('cream_cheese_frostings', '93e2fc0d-203f-4fe1-a993-4d499076bb47', 'Cream cheese frostings', 'frostings'),
    _tag('whipped_creams', '93db6c8f-f6d9-4e4a-8e9c-df67b285608b', 'Whipped creams', 'frostings'),
    # Fillings
    _tag('fillings', 'b1512a0d-d2e2-4492-b13e-d9892575959e', 'Fillings'),
    _tag('curds', 'feedb3de-0e17-4f1d-93d3-a88cd862ebb7', 'Curds', 'fillings'),
    _tag('custards', 'd5b34c13-50af-4b98-bcd5-a549f3e89a3c', 'Custards & pastry creams', 'fillings'),
    _tag('mousses', '24ba7899-20f8-4b40-8a17-30aa7c760f42', 'Mousses', 'fillings'),
    _tag('fruit_fillings', '6f656c6a-e5bc-47e9-b784-5c1be963c244', 'Fruit fillings', 'fillings'),
    _tag('caramel', 'bca0d841-c685-4e84-96d6-ad47ec63cfbc', 'Caramel', 'fillings'),
    _tag('mousse_cakes', '3d3a0ae8-dce0-4d88-ab48-6273e1481607', 'Mousse cakes', 'cakes', 'mousses'),
    # Glazes & syrups
    _tag('glazes_syrups', 'f47f7f2a-48c7-46c2-84e2-f9bbe044fc8f', 'Glazes & syrups'),
    _tag('glazes', 'f70f6a9e-0262-4a57-ac1a-59b23c5cc141', 'Glazes', 'glazes_syrups'),
    _tag('simple_syrups', '85658d10-f493-4097-ab24-326af13cb792', 'Simple syrups', 'glazes_syrups'),
    _tag('ganache', '19c34f78-6e39-4e1a-b659-20b21380264e', 'Ganache', 'frostings', 'fillings', 'glazes_syrups'),
    # Cookies, before the meringues and pastries filed under them too
    _tag('cookies', 'cf6bb141-2a77-4bb4-a5d6-8a908b188897', 'Cookies'),
    # Meringues
    _tag('meringues', '9c09ef17-20b8-44b4-98ee-20f90a6042ec', 'Meringues'),
    _tag('pavlova', 'c9d69cab-e1d8-4b2c-8404-9604e6c0daa6', 'Pavlova', 'meringues'),
    _tag('macarons', '0c257d63-e22b-4221-b4f4-532bdb108fa7', 'Macarons', 'meringues', 'cookies'),
    _tag('meringue_cookies', '3181c6f1-56b2-40d3-b87d-ffd993fe516f', 'Meringue cookies', 'meringues', 'cookies'),
    _tag('meringue_buttercreams', '23ffff7d-5541-485b-a214-a9afa1cb9e1b', 'Meringue buttercreams', 'buttercreams', 'meringues'),
    _tag('swiss_meringue_buttercream', '22979678-91b9-4762-b546-be267c213760', 'Swiss meringue buttercream', 'meringue_buttercreams'),
    _tag('italian_meringue_buttercream', '65764953-03da-4fa5-8b01-3ab8ae3dc69c', 'Italian meringue buttercream', 'meringue_buttercreams'),
    # Breads, before Enriched doughs files under Yeast breads
    _tag('breads', '0367f5b8-d901-422e-8007-0bf81ce049a8', 'Breads'),
    _tag('yeast_breads', '8ba2e60f-c606-47ea-b007-8cfdf423a96c', 'Yeast breads', 'breads'),
    _tag('quick_breads', 'aa41d931-be47-43a4-aaf2-cb44f2cc4ef2', 'Quick breads', 'breads'),
    # Pies & tarts, before Tart shells files under it
    _tag('pies_tarts', '1b8dbcb4-5faf-4325-9711-2be2ca96288e', 'Pies & tarts'),
    # Pastries
    _tag('pastries', '72a99296-9ad6-4c0a-8d1f-7ea0fd39a21c', 'Pastries'),
    _tag('laminated_doughs', 'd39ceb4a-acf7-492a-bf07-22fa50841c8e', 'Laminated doughs', 'pastries'),
    _tag('croissants', '0c5eea91-8c05-4a8d-927f-9948d707f898', 'Croissants', 'laminated_doughs'),
    _tag('puff_pastry', '28e7d8fd-bc15-4981-be05-c618f72ceb75', 'Puff pastry', 'laminated_doughs'),
    _tag('danish', '4c7ce93c-e46e-4c33-8375-170d3675780f', 'Danish', 'laminated_doughs'),
    _tag('enriched_doughs', 'a579c6c8-311b-4a21-8eff-7fc37988b84c', 'Enriched doughs', 'pastries', 'yeast_breads'),
    _tag('brioche', '48a6300c-7153-4ef4-b616-fccd6a9aa6f9', 'Brioche', 'enriched_doughs'),
    _tag('babka', '215ad9d4-d64b-475f-904a-feeaf4ef8482', 'Babka', 'enriched_doughs'),
    _tag('choux', '67d08bdd-d16c-47e9-b8df-e3c1a8176990', 'Choux', 'pastries'),
    _tag('eclairs', '4eef9653-cca6-468e-81f4-b69dc26e666e', 'Éclairs', 'choux'),
    _tag('profiteroles', '500238e2-ed3b-4f7a-b011-b3aaed8e086f', 'Profiteroles', 'choux'),
    _tag('cream_puffs', '503807bc-8d86-4198-9e8f-0f84e19437ae', 'Cream puffs', 'choux'),
    _tag('shortcrust', '8496531b-1a14-4974-93a1-769aee390fa3', 'Shortcrust & sablé', 'pastries'),
    _tag('shortbread', '1d537420-d2ac-4bf9-867a-6b3e122323d7', 'Shortbread', 'shortcrust', 'cookies'),
    _tag('tart_shells', 'd759185a-6886-4c0d-916e-657c163f7377', 'Tart shells', 'shortcrust', 'pies_tarts'),
    # The rest, flat for now
    _tag('brownies_bars', 'fdcde881-f8bc-47a5-b178-bd98414dbba7', 'Brownies & bars'),
    _tag('sauces', 'e4a4a1d2-7b61-4c0e-9a51-6f1c2f5d8b37', 'Sauces'),
)
# fmt: on


# fmt: off
_SECOND: tuple[StarterTag, ...] = (
    # Under the first batch's tags
    _tag('small_cakes', '6859023c-b591-4579-a6ed-f10ba2d80827', 'Small cakes', 'cakes'),
    _tag('fried_doughs', 'ff460205-98fc-4e13-84b2-e1de359b6e5f', 'Fried doughs', 'pastries'),
    # Confections
    _tag('confections', 'a241adae-6ad8-4d65-ada5-647fb8df29ab', 'Confections'),
    _tag('fudge_milk_sweets', 'cf1faa1c-17c9-41e7-a4b2-74708bf18b81', 'Fudge & milk sweets', 'confections'),
    _tag('chocolates_truffles', '9e62db2d-befc-4973-8c58-3fd21a26dd79', 'Chocolates & truffles', 'confections'),
    _tag('candies_brittles', '7587131f-70f6-4374-b017-fca9f759836b', 'Candies & brittles', 'confections'),
    _tag('marshmallows', 'ac64ef02-59da-4ecf-8af7-4f0198ddb7dd', 'Marshmallows', 'confections'),
    # Fruit desserts
    _tag('fruit_desserts', 'eeff699c-7ca1-486f-89ce-ddd2f905c3da', 'Fruit desserts'),
    _tag('crumbles_cobblers', '6db0638a-72eb-489c-8789-591365a15312', 'Crumbles & cobblers', 'fruit_desserts'),
    _tag('baked_poached_fruit', 'c2343cd2-9871-44db-9186-88d3cb75082c', 'Baked & poached fruit', 'fruit_desserts'),
    # Puddings & spoon desserts (Custards & pastry creams joins it: `links`)
    _tag('spoon_desserts', '50e85a93-d033-4908-b97d-30f5b79bfa8a', 'Puddings & spoon desserts'),
    _tag('puddings', '2de22c87-a13c-4887-8a3b-df7aee8af39f', 'Puddings', 'spoon_desserts'),
    _tag('panna_cotta_jellies', 'd36f96e1-8146-4786-8563-d1f5a3e549a0', 'Panna cotta & jellies', 'spoon_desserts'),
    _tag('souffles', '666c7a6f-ffd3-4a24-81dc-87aae3c18296', 'Soufflés', 'spoon_desserts'),
    # Frozen desserts
    _tag('frozen_desserts', 'e444d93b-fb68-4e79-902a-606b2abc027b', 'Frozen desserts'),
    _tag('ice_cream', '1084cf3d-ccf2-4593-9eec-4f4cda62096a', 'Ice cream', 'frozen_desserts'),
    _tag('sorbets', 'a83f66cc-c62b-4b6b-a733-0f4dffacddbf', 'Sorbets', 'frozen_desserts'),
    _tag('semifreddo', '6a165cbf-3172-479d-94ed-35083f08df6b', 'Semifreddo', 'frozen_desserts'),
    _tag('plated_desserts', 'e4c1c8a1-ee8d-4334-b851-95392993c53e', 'Plated desserts'),
    # Savory bakes
    _tag('savory_bakes', '6827d2e9-89cd-436e-843c-1f1e625791e3', 'Savory bakes'),
    _tag('savory_pies', '1483ac6a-8aed-4bd0-9d18-c9bdea7693a9', 'Savory pies & quiches', 'savory_bakes'),
    _tag('savory_pastries', '8aa32ed9-630c-4247-8386-7bea32c12dfa', 'Savory pastries', 'savory_bakes', 'pastries'),
    _tag('pizza_flatbreads', '3ab7c212-c1f6-4617-b4de-8e0c8fa28e78', 'Pizza & flatbreads', 'savory_bakes', 'yeast_breads'),
    _tag('crackers', 'bdb68b5e-cd5c-4dc9-a9ae-3eade0925fd0', 'Crackers & savory biscuits', 'savory_bakes'),
    # Mains
    _tag('mains', '3e3e6ba7-4128-4957-8cd4-ee972dadf17e', 'Mains'),
    _tag('pasta_noodles', '569f0f12-a149-464e-8d9c-580d66a0cc76', 'Pasta & noodles', 'mains'),
    _tag('rice_grains', 'c309c252-46bb-4676-bc3c-0a22b11b4ef3', 'Rice & grains', 'mains'),
    _tag('stews_curries', '1e2518d5-fe77-4df5-8f11-d5001a552cca', 'Stews & curries', 'mains'),
    _tag('roasts', '37347d13-2386-45e7-af6e-12b0ed81659c', 'Roasts', 'mains'),
    # The rest of the savory side, flat but for Jams
    _tag('soups', '76212be8-5f8e-41a0-8418-90e092a4a933', 'Soups'),
    _tag('salads', 'ec7637ad-b499-432f-9b72-e7ab1f7dc1c0', 'Salads'),
    _tag('starters_snacks', '4bf34094-07c9-4ca0-9c09-242801998e0e', 'Starters & snacks'),
    _tag('sides', 'ab0d4448-329c-4d9a-a53f-6a983e7ee814', 'Sides'),
    _tag('condiments_preserves', 'fd07d9fa-404e-4d17-8237-579603b19281', 'Condiments & preserves'),
    _tag('jams', '96d1a49e-cf98-42eb-b35a-b68e97a326bd', 'Jams', 'condiments_preserves', 'fruit_fillings'),
    # Breakfast, and Crêpes & pancakes as a shelf of its own (under Breakfast it would be only a part of that shelf)
    _tag('breakfast', 'ef8af5e3-c6ae-4579-a398-0292c88ab1d9', 'Breakfast'),
    _tag('crepes_pancakes', 'e2775783-7d5e-4d42-9009-1a1832ebb9e5', 'Crêpes & pancakes'),
)
# fmt: on

BATCHES: tuple[StarterBatch, ...] = (
    StarterBatch(29, _FIRST),
    StarterBatch(33, _SECOND, (('custards', 'spoon_desserts'),)),
)
"""Each batch with the migration that seeded it, in order: an export from before one gets its catch-up on import."""

STARTER_TAGS: tuple[StarterTag, ...] = tuple(tag for batch in BATCHES for tag in batch.tags)
"""Every starter tag, batch by batch."""

STARTER_LINKS: tuple[tuple[str, str], ...] = tuple(
    (tag.key, parent) for tag in STARTER_TAGS for parent in tag.parents
) + tuple(link for batch in BATCHES for link in batch.links)
"""Every link of the starter tree, as (child key, parent key)."""
