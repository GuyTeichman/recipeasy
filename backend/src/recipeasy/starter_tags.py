"""The starter taxonomy (#272): type tags for what a baker makes, already arranged in the type tag hierarchy.

Reviewed as data. Each entry is a type tag with a fixed id, so it is the same tag on every install, and the keys of
the tags it sits under. A tag may sit under several (Ganache is a frosting, a filling and a glaze), within the
hierarchy's caps (`domain.tag_hierarchy`: at most 3 parents, at most 4 levels along any path; a test checks).

Migration 0029 seeded this list, and the import's seed catch-up re-applies it to an export from before it
(`repositories.tags.seed_starter_tags`), by one rule: the cook's tags come first. A starter tag whose name the cook already
uses (compared by name key, as tag names are) is skipped, never merged, renamed or retyped, and no link is made to or
from a tag of the cook's; a starter tag under a skipped one is simply left without that parent. Changing this list
needs a new migration, never an edit of 0029.

The tree, top tags first (a tag under two parents is listed under each):

    Cakes: Layer cakes, Sponge cakes, Butter cakes, Chiffon cakes, Cheesecakes, Cupcakes, Mousse cakes
    Frostings
      Buttercreams: American buttercream, French buttercream,
        Meringue buttercreams: Swiss meringue buttercream, Italian meringue buttercream
      Cream cheese frostings, Whipped creams, Ganache
    Fillings: Curds, Custards & pastry creams, Mousses (Mousse cakes), Fruit fillings, Caramel, Ganache
    Glazes & syrups: Glazes, Simple syrups, Ganache
    Meringues: Pavlova, Macarons, Meringue cookies, Meringue buttercreams
    Pastries
      Laminated doughs: Croissants, Puff pastry, Danish
      Enriched doughs: Brioche, Babka
      Choux: Éclairs, Profiteroles, Cream puffs
      Shortcrust & sablé: Shortbread, Tart shells
    Cookies: Macarons, Meringue cookies, Shortbread
    Brownies & bars
    Pies & tarts: Tart shells
    Breads
      Yeast breads: Enriched doughs
      Quick breads
    Sauces
"""

# ruff: noqa: E501

from dataclasses import dataclass

__all__ = ['MIGRATION', 'STARTER_TAGS', 'StarterTag']

MIGRATION = 29
"""The migration that seeded the starter taxonomy: an export from before it gets the catch-up on import."""


@dataclass(frozen=True)
class StarterTag:
    """A type tag of the starter taxonomy; `parents` are other entries' keys."""

    key: str
    id: str
    name: str
    parents: tuple[str, ...] = ()


def _tag(key: str, id: str, name: str, *parents: str) -> StarterTag:
    return StarterTag(key, id, name, parents)


# fmt: off
STARTER_TAGS: tuple[StarterTag, ...] = (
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
