"""The curated catalogue (#233): common baking and cooking ingredients with every diet/allergen flag recorded.

Reviewed as data: each entry names the flags it records *yes* and the ones it leaves *unknown*; every other flag
is *no*. Flags record the **best case** (AGENTS.md rule 7, the design doc's *Derived tags*): what a suitable
product of the ingredient is. Dark chocolate can be dairy free, so its `dairy` is no; checking the brand is the
cook's job. Two rules keep that from overclaiming:

- **A fact that holds whatever the product stays yes.** What *defines* the ingredient is such a fact: butter is
  dairy, wheat flour has gluten and is chametz, pasta is wheat, beer is malted grain, vanilla extract is made with
  alcohol, gelatin needs an animal killed, pork is not kosher. An additive only some brands use is not (milk in
  dark chocolate, soy lecithin, cornstarch in powdered sugar).
- **No clear best case leaves the flag unknown**, never a guess. The cases here: the kosher status of gelatin
  (`meat`, `fish`); whether a yeast is chametz or kitniyot; seeds and spices whose kitniyot status authorities
  dispute (quinoa, buckwheat, flax, chia, cardamom, allspice, cilantro); the oil an unnamed vegetable oil,
  shortening, margarine or mayonnaise is made of (`soy`, `kitniyot`), and canola and sunflower oil, whose kitniyot
  status is disputed; glucose syrup's grain; parmesan's rennet; the alcohol in soy sauce, tamari and Dijon mustard;
  whether an extract made with alcohol is forbidden as halal; shellfish under the halal schools; almond extract's
  kernels; gluten in a sourdough starter.

Some of those *no* values hold only with a suitable product, and recipes using the ingredient should say to check
the brand: they are *depends* (#234), which every tag reads as *no*. These are the additives and processing only some
brands use, where one product is free of all of an entry's depends flags at once: milk and soy lecithin in dark
chocolate and chocolate chips, cornstarch in powdered sugar and baking powder, whey in margarine, wheat in tamari,
animal rennet in cheddar, mozzarella and feta, fining agents in wine and beer, grain in white vinegar, and wheat, soy,
maltodextrin (and in vegetable stock, milk) in stock cubes. Bone-char sugar is left out on purpose: it would put a
check on nearly every vegan bake. Migration 0036 turned these into *depends*.

Kitniyot follows the Ashkenazi definition the design doc gives: rice, corn, legumes (soy and peanuts included) and
the seeds custom adds (sesame, poppy, sunflower, mustard, cumin, coriander seed, fennel). Oats keep the catalogue's
`gluten` yes (the design doc: oats unless certified gluten free, and "oats" names no certification).
`not_halal` is yes for pork and for alcoholic drinks; `not_kosher` for pork and shellfish. Meat, fish, dairy and
egg of kosher species read `not_kosher` no: suitably sourced, as the sourcing note says.

Entries already in the catalogue keep their seeded ids (migrations 0003, 0004, 0019), and their names; the rest have
fixed ids of their own, so an entry is the same on every install. This is what migration 0026 seeded, and the
import's seed catch-up re-applies it (`services/curated_seed.py`): changing it needs a new migration, never an edit
of 0026. `recipeasy-ingredients fill-flags` matches the cook's own ingredients against it by name or alias.
"""

# ruff: noqa: E501

from collections.abc import Iterable
from dataclasses import dataclass
from types import MappingProxyType

from recipeasy.domain.catalogue import FlagValue
from recipeasy.domain.derived_tags import FLAG_KEYS
from recipeasy.domain.names import name_key

__all__ = [
    'CATEGORIES',
    'CATEGORY_FLAGS',
    'INGREDIENTS',
    'SEEDED_EARLIER',
    'implied_flags',
    'CuratedCategory',
    'CuratedIngredient',
]


@dataclass(frozen=True)
class CuratedCategory:
    """An ingredient category of the curated catalogue; `parent` is another one's key."""

    key: str
    id: str
    name: str
    parent: str | None = None
    new: bool = False  # added by 0026; an earlier one the cook deleted is never added back


@dataclass(frozen=True)
class CuratedIngredient:
    """A curated ingredient: the flags it records yes and leaves unknown; every other flag is no.

    `depends` are some of its no flags: no only with a suitable product, for the cook to check (#234).
    """

    id: str
    name: str
    category: str
    aliases: tuple[str, ...]
    yes: frozenset[str]
    unknown: frozenset[str]
    depends: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        wrong = sorted(self.depends & (self.yes | self.unknown) | self.depends - set(FLAG_KEYS))
        if wrong:
            raise ValueError(f'{self.name}: only a no flag can depend on the product, not {", ".join(wrong)}')

    @property
    def flags(self) -> MappingProxyType[str, bool]:
        """Every recorded flag, yes (True) or no (False, depends included); an unknown flag has no entry."""
        return MappingProxyType({key: key in self.yes for key in FLAG_KEYS if key not in self.unknown})

    @property
    def values(self) -> MappingProxyType[str, FlagValue]:
        """Every recorded flag as stored: 'yes', 'no' or 'depends'; an unknown flag has no entry."""
        return MappingProxyType(
            {key: 'yes' if value else 'depends' if key in self.depends else 'no' for key, value in self.flags.items()}
        )


_CATEGORIES = (
    # Seeded by 0003 and 0004.
    CuratedCategory('flours', 'e27c0ba9-0783-4ebc-808e-95c27b036452', 'Flours and starches'),
    CuratedCategory('grains', 'dd82f771-0ecd-4d24-99e6-7f7f89ad32d0', 'Grains'),
    CuratedCategory('sugars', 'ffef0445-c881-4c02-87a3-36cfda93b6dc', 'Sugars and syrups'),
    CuratedCategory('dairy', '4d658411-b410-4b8d-996f-de84230f59af', 'Dairy'),
    CuratedCategory('butter', 'cd7fed4c-9fcb-4143-9cc9-d51a80d5cae3', 'Butter', 'dairy'),
    CuratedCategory('milk', 'cbb4a47b-1919-4f85-8aa4-2eaa06cef714', 'Milk', 'dairy'),
    CuratedCategory('cream', 'd86e868b-48c8-4ca0-a8b9-86ccd31929ef', 'Cream', 'dairy'),
    CuratedCategory('cheese', '6b9d87eb-465a-4954-8ff3-aa59bc5e2106', 'Cheese', 'dairy'),
    CuratedCategory('eggs', '4adbe0c3-8749-4ef1-97d1-bc84f8cde474', 'Eggs'),
    CuratedCategory('leavening', '20485708-f76b-4793-b829-289fe6972b76', 'Leavening agents'),
    CuratedCategory('oils', 'a4224b0d-006c-4ba0-bc43-f18a0e53d4ab', 'Oils'),
    CuratedCategory('seasonings', '27c9bcee-dbdb-4e24-9943-3cddb458e9bc', 'Seasonings'),
    CuratedCategory('spices', 'c6358dec-0468-4a64-bfaf-bd1ed37091ed', 'Spices', 'seasonings'),
    CuratedCategory('chocolate', '05c7f3de-0959-4f74-841e-37e01e2878e1', 'Chocolate and cocoa'),
    CuratedCategory('nuts', '4ed081f4-7f07-4633-aa9c-5ac10935cd89', 'Nuts'),
    CuratedCategory('flavourings', '9dfe9a50-d4f0-4d18-bf77-1e38889670ae', 'Flavourings'),
    CuratedCategory('fruit', '6700d5a9-d72e-424d-84a5-ec69f6f863c6', 'Fruit'),
    CuratedCategory('gelling', '1c58527f-4805-4184-ade3-0b8a00f530e2', 'Gelling agents'),
    # New in 0026.
    CuratedCategory('herbs', '67cc45fe-ddba-4a38-9cce-5af256e2af62', 'Herbs', 'seasonings', new=True),
    CuratedCategory('seeds', '8e8d9eb9-6dfd-4aaf-9a46-698bf973f337', 'Seeds', new=True),
    CuratedCategory('plant_milks', '2456eec4-88ce-40a0-87d4-65bfc8b04399', 'Plant milks', new=True),
    CuratedCategory('vegetables', 'f2a42ae9-fc60-40b8-bc9e-e24a8cd67c2b', 'Vegetables', new=True),
    CuratedCategory('legumes', '31291a66-aa48-4f3d-84bd-6140c0e19ae5', 'Legumes', new=True),
    CuratedCategory('meat', '7fb13378-b34f-41de-a641-03871c49313f', 'Meat', new=True),
    CuratedCategory('fish', 'a9e0539f-37a6-46a3-9e03-cb6370f0740f', 'Fish and seafood', new=True),
    CuratedCategory('condiments', '058bf523-9959-4973-a7f7-fee9eecb1701', 'Condiments', new=True),
    CuratedCategory('drinks', 'db96dd5f-0cc4-4ab9-8972-223cd991c09b', 'Wines and spirits', new=True),
)
CATEGORIES: MappingProxyType[str, CuratedCategory] = MappingProxyType({c.key: c for c in _CATEGORIES})
"""Every category a curated ingredient is filed under, by key, parents first."""

# Flags that go together. Every animal flag comes with animal_derived, as saving an ingredient requires.
GRAIN = ('gluten', 'chametz')  # wheat, rye, barley, spelt, oats and their products
MILK = ('dairy', 'animal_derived')
EGG = ('egg', 'animal_derived')
MEAT = ('meat', 'animal_derived')
PORK = ('meat', 'animal_derived', 'not_kosher', 'not_halal')
FISH = ('fish', 'animal_derived')
SHELLFISH = ('shellfish', 'animal_derived', 'not_kosher')
DRINK = ('alcohol', 'not_halal')
KITNIYOT = ('kitniyot',)
TREE_NUT = ('tree_nut',)
SESAME = ('sesame', 'kitniyot')
SOY = ('soy', 'kitniyot')
# Depends that recur (#234): see the module docstring.
CHOCOLATE_ADDITIVES = ('dairy', 'animal_derived', 'soy', 'kitniyot')  # milk solids, soy lecithin
FINING = ('slaughter_byproduct', 'egg', 'dairy', 'animal_derived')  # isinglass, gelatin, egg white, casein
RENNET = ('slaughter_byproduct',)
STOCK_CUBE = ('gluten', 'chametz', 'soy', 'kitniyot')  # wheat, soy, maltodextrin
# Unknowns that recur: see the module docstring.
UNNAMED_OIL = ('soy', 'kitniyot')
YEAST = ('chametz', 'kitniyot')
GELATIN = ('meat', 'fish')


def _i(
    ingredient_id: str,
    name: str,
    category: str,
    aliases: Iterable[str] = (),
    *,
    yes: Iterable[str] = (),
    unknown: Iterable[str] = (),
    depends: Iterable[str] = (),
) -> CuratedIngredient:
    return CuratedIngredient(
        ingredient_id, name, category, tuple(aliases), frozenset(yes), frozenset(unknown), frozenset(depends)
    )


# One line per entry, so the list reads as a table.
# fmt: off
_INGREDIENTS = (
    # ---- Flours and starches ----
    _i('6739b077-67da-449a-8c97-5a0254029b13', 'All-purpose flour', 'flours', ('plain flour', 'AP flour', 'קמח', 'קמח לבן'), yes=GRAIN),
    _i('e3710840-4774-4b9f-adc0-640d6e334df5', 'Bread flour', 'flours', ('strong white flour', 'קמח לחם'), yes=GRAIN),
    _i('71ebd429-28c7-464e-b8bc-46356e0dfd41', 'Cake flour', 'flours', yes=GRAIN),
    _i('58a973c5-610b-4b4d-af6f-98bb585ab0a8', 'Whole wheat flour', 'flours', ('wholemeal flour', 'קמח מלא'), yes=GRAIN),
    _i('32711eeb-2e01-4e51-ada1-df6347d73dd2', 'Self-rising flour', 'flours', ('self-raising flour', 'קמח תופח'), yes=GRAIN),
    _i('5dc57c83-4634-488d-a54e-8c8124b04bd3', 'Rye flour', 'flours', ('medium rye flour', 'קמח שיפון'), yes=GRAIN),
    _i('85352e4a-6c44-4f6b-8e28-74c072b03bf0', 'Spelt flour', 'flours', ('קמח כוסמין',), yes=GRAIN),
    _i('4747faae-345d-4f07-a2e9-93f29ed0eff3', 'Semolina', 'flours', ('סולת',), yes=GRAIN),
    _i('6506edec-7428-41e6-b2fa-baf5d769ae09', 'Oat flour', 'flours', ('קמח שיבולת שועל',), yes=GRAIN),
    _i('221f1882-7c79-4b47-af6e-02276a451981', 'Matzah meal', 'flours', ('matzo meal', 'קמח מצה'), yes=('gluten',)),  # wheat, but not chametz
    _i('61c01f8c-0ffd-4441-8cbe-351817d7884d', 'Breadcrumbs', 'flours', ('bread crumbs', 'panko', 'פירורי לחם'), yes=GRAIN),
    _i('08e968c5-93b0-4c68-8539-71d98cc2f6ca', 'Rice flour', 'flours', ('קמח אורז',), yes=KITNIYOT),
    _i('98b890cc-7a5b-47d3-a3a4-76647a0bd5a0', 'Cornmeal', 'flours', ('polenta', 'קמח תירס'), yes=KITNIYOT),
    _i('f530a322-7bd0-4051-a45b-de8dcb1c78e8', 'Cornstarch', 'flours', ('cornflour', 'corn starch', 'קורנפלור', 'עמילן תירס'), yes=KITNIYOT),
    _i('4bb5f5a1-d775-4fea-80c6-2e3c04e87b0e', 'Chickpea flour', 'flours', ('gram flour', 'besan', 'קמח חומוס'), yes=KITNIYOT),
    _i('7922708a-a637-499c-b42c-8daa0fafbe94', 'Buckwheat flour', 'flours', ('קמח כוסמת',), unknown=KITNIYOT),
    _i('208a5a30-8da2-43f4-a4e2-57d2f011eb01', 'Coconut flour', 'flours', ('קמח קוקוס',)),
    _i('b65a39a8-04ba-4032-a3ad-125499046655', 'Tapioca starch', 'flours', ('tapioca flour', 'עמילן טפיוקה')),
    _i('28628765-bcab-4414-aad0-59ab7c007279', 'Potato starch', 'flours', ('קמח תפו"א', 'קמח תפו״א', 'קמח תפוחי אדמה', 'עמילן תפוחי אדמה')),
    _i('bdcf2432-1546-42d9-997d-67d8d28d32be', 'Almond flour', 'nuts', ('קמח שקדים',), yes=TREE_NUT),
    # ---- Grains, pasta and doughs ----
    _i('f3124828-0cbb-42d1-984a-34770143a4c8', 'Rolled oats', 'grains', ('oats', 'old-fashioned oats', 'שיבולת שועל'), yes=GRAIN),
    _i('204758c8-d50f-48a2-bd91-aac6637d50ba', 'White rice', 'grains', ('rice', 'long-grain rice', 'אורז', 'אורז לבן'), yes=KITNIYOT),
    _i('491a48ee-4759-4e69-8d6a-2c5b1c259a61', 'Brown rice', 'grains', ('אורז מלא',), yes=KITNIYOT),
    _i('8db8b389-dfd6-4f68-976d-039b7de85599', 'Quinoa', 'grains', ('קינואה',), unknown=KITNIYOT),
    _i('ce02c65e-739f-447d-9ba9-a636620fb8a4', 'Couscous', 'grains', ('קוסקוס',), yes=GRAIN),
    _i('5d5c9a4b-f24d-401f-ba0d-18f0915dff57', 'Bulgur', 'grains', ('bulgur wheat', 'בורגול'), yes=GRAIN),
    _i('dd19e6da-ca91-49c0-b4c6-9cf30e576614', 'Pasta', 'grains', ('dried pasta', 'פסטה'), yes=GRAIN),
    _i('c0fc0c61-fb81-4a26-bfc1-875c4df14c04', 'Egg noodles', 'grains', ('אטריות ביצים',), yes=(*GRAIN, *EGG)),
    _i('7da9ff80-c169-4afe-ae39-b14e313028f3', 'Matzah', 'grains', ('matzo', 'matza', 'מצה', 'מצות'), yes=('gluten',)),  # not chametz
    _i('692a19dd-2c17-459c-a7ec-e15a6e9ddea1', 'Phyllo dough', 'grains', ('filo pastry', 'filo', 'phyllo', 'בצק פילו'), yes=GRAIN),
    # ---- Leavening ----
    _i('5050b32b-81b3-4a50-bb3b-e4fae162369b', 'Active dry yeast', 'leavening', ('dry yeast',), unknown=YEAST),
    _i('98c27193-e780-4932-825d-f2cd7c7d56df', 'Instant yeast', 'leavening', ('instant dry yeast', 'שמרים יבשים'), unknown=YEAST),
    _i('bb56486b-ac6a-4885-b99e-be6a16079093', 'Fresh yeast', 'leavening', ('cake yeast', 'compressed yeast', 'שמרים טריים'), unknown=YEAST),
    _i('ae179bbe-59fb-4d71-91be-dfb6819c4775', 'Sourdough starter', 'leavening', ('levain', 'מחמצת'), unknown=('gluten', 'chametz', 'kitniyot')),  # wheat or rye; or rice: gluten free
    _i('7d0b4883-eb0e-46f9-b29c-65b6dd10fd4b', 'Baking powder', 'leavening', ('אבקת אפייה', 'אבקת אפיה'), depends=KITNIYOT),
    _i('33b406e9-619c-4cfd-8344-1da1fdb8a231', 'Baking soda', 'leavening', ('bicarbonate of soda', 'sodium bicarbonate', 'סודה לשתייה', 'סודה לשתיה')),
    _i('841275e6-54a1-47a4-aa2f-06e3a00307f6', 'Cream of tartar', 'leavening', ('קרם טרטר',)),
    # ---- Sugars and syrups ----
    _i('62172916-e38a-4e56-a9a8-ed8184544131', 'Granulated sugar', 'sugars', ('sugar', 'white sugar', 'סוכר', 'סוכר לבן')),
    _i('a1961c29-d2e3-449d-958f-fdf1efe089ed', 'Caster sugar', 'sugars', ('superfine sugar',)),
    _i('ee789098-6866-4292-893e-840cdfbfca93', 'Brown sugar', 'sugars', ('light brown sugar', 'סוכר חום')),
    _i('0309bc7b-cf10-4f6a-8958-d58742caba63', 'Dark brown sugar', 'sugars', ('סוכר חום כהה',)),
    _i('95d2f158-ed4b-4a73-83b3-ff8732aee3b7', 'Powdered sugar', 'sugars', ('icing sugar', "confectioners' sugar", 'אבקת סוכר'), depends=KITNIYOT),
    _i('95f6315f-46df-43e3-a5cc-3ec667fc2c4e', 'Honey', 'sugars', ('דבש',), yes=('animal_derived',)),
    _i('505a1122-cc2d-4073-9ae8-532eee2a8dbe', 'Maple syrup', 'sugars', ('סירופ מייפל',)),
    _i('4e9b180c-570f-4b0c-9567-e67c30bbeac9', 'Molasses', 'sugars', ('black treacle', 'מולסה')),
    _i('46def44b-18a5-45ed-8142-bed44745782a', 'Golden syrup', 'sugars'),
    _i('d8b5d631-0503-4720-a24e-6d85882eda86', 'Agave syrup', 'sugars', ('agave nectar', 'סירופ אגבה')),
    _i('0249589e-f34f-43be-a88f-b5c52bfeeca7', 'Corn syrup', 'sugars', ('light corn syrup', 'סירופ תירס'), yes=KITNIYOT),
    _i('e872c271-1c43-449e-bc7b-0c1247b6e82b', 'Glucose syrup', 'sugars', ('liquid glucose', 'סירופ גלוקוזה'), unknown=('chametz', 'kitniyot')),
    _i('5137d2df-0924-4e03-b812-c40ec5708ecb', 'Date syrup', 'sugars', ('סילאן', 'סילן', 'silan')),
    _i('f09c9374-475c-43bf-8dc8-f54e0ade7bb7', 'Apricot jam', 'sugars', ('apricot preserves', 'ריבת משמש')),
    # ---- Dairy ----
    _i('0a74503f-86fa-47f7-8a36-a621bb45d106', 'Butter', 'butter', ('unsalted butter', 'חמאה'), yes=MILK),
    _i('1e322354-efc1-43c6-aff9-a8c6cbcea0fc', 'Salted butter', 'butter', ('חמאה מלוחה',), yes=MILK),
    _i('049bca55-1273-4330-8c8c-9fb68ab1a21f', 'Ghee', 'butter', ('clarified butter',), yes=MILK),
    _i('738b5f52-cffe-457c-8516-976dec433eac', 'Whole milk', 'milk', ('milk', 'full-fat milk', 'חלב'), yes=MILK),
    _i('f3cd5fbc-8e2d-4986-a847-a132981ff2a6', 'Skim milk', 'milk', ('skimmed milk', 'nonfat milk'), yes=MILK),
    _i('8ec30b54-e786-4adb-bbdd-de98ec41b826', 'Buttermilk', 'milk', ('רויון',), yes=MILK),
    _i('0839446a-967a-4056-aa32-272f17716630', 'Evaporated milk', 'milk', yes=MILK),
    _i('0a014351-c5e7-4e8a-b862-ed9a7b24ec86', 'Sweetened condensed milk', 'milk', ('condensed milk', 'חלב מרוכז'), yes=MILK),
    _i('a74b8f50-d8d3-4f72-9cf4-ceb22f9b1f65', 'Milk powder', 'milk', ('powdered milk', 'dry milk', 'אבקת חלב'), yes=MILK),
    _i('b8073b7c-4616-45a6-8bf3-09c19f21a706', 'Plain yogurt', 'milk', ('yogurt', 'natural yogurt', 'יוגורט'), yes=MILK),
    _i('81f5ed8b-e3f8-4a7a-bb52-6eb66ce3020d', 'Greek yogurt', 'milk', ('יוגורט יווני',), yes=MILK),
    _i('e8e075d9-b207-4a01-82bf-67bdd0edde4e', 'Heavy cream', 'cream', ('heavy whipping cream', 'whipping cream', 'שמנת מתוקה', 'שמנת להקצפה'), yes=MILK),
    _i('5e37f7b9-42d1-4e02-8476-78ce1957e289', 'Sour cream', 'cream', ('שמנת חמוצה',), yes=MILK),
    _i('a785487f-dc86-4740-a12f-2a79a03b5737', 'Crème fraîche', 'cream', ('creme fraiche',), yes=MILK),
    _i('0c5a3c41-f678-4307-abc6-422b00cad81b', 'Cream cheese', 'cheese', ('גבינת שמנת',), yes=MILK),
    _i('14808dcd-a0f6-43e0-9349-41ae08e73c86', 'Mascarpone', 'cheese', ('מסקרפונה',), yes=MILK),
    _i('4270112c-6b6f-4e71-9418-ab0fcf5834dc', 'Quark', 'cheese', ('white cheese', 'גבינה לבנה'), yes=MILK),
    _i('2fc20db9-4121-4096-834a-b75871140090', 'Labneh', 'cheese', ('labne', 'לבנה'), yes=MILK),
    _i('e995025e-e078-485b-b4be-98e1c26e3965', 'Cottage cheese', 'cheese', ("קוטג'",), yes=MILK),
    _i('4005b596-c40a-41fd-a0d7-d0c0bd977f92', 'Ricotta', 'cheese', ('ricotta cheese', 'ריקוטה'), yes=MILK),
    _i('4bf08ae6-2455-4403-8a85-74c222f66a47', 'Cheddar', 'cheese', ('cheddar cheese', "צ'דר"), yes=MILK, depends=RENNET),
    _i('7951492b-f873-472a-853c-3271a91b6090', 'Mozzarella', 'cheese', ('mozzarella cheese', 'מוצרלה'), yes=MILK, depends=RENNET),
    _i('be2e6629-e457-45b5-98e3-4c86625206e7', 'Feta', 'cheese', ('feta cheese', 'פטה'), yes=MILK, depends=RENNET),
    # Parmigiano Reggiano is made with animal rennet, a parmesan-style cheese need not be: no clear best case.
    _i('ef373305-c30a-407b-9440-444fdcae0c83', 'Parmesan', 'cheese', ('parmesan cheese', 'פרמזן'), yes=MILK, unknown=('slaughter_byproduct',)),
    # ---- Plant milks ----
    _i('977378c8-afad-4296-8aae-a445737b2558', 'Almond milk', 'plant_milks', ('חלב שקדים',), yes=TREE_NUT),
    _i('ed05928b-1c76-4113-8968-30f9b9c2412c', 'Oat milk', 'plant_milks', ('חלב שיבולת שועל',), yes=GRAIN),
    _i('8f616bf6-a5f7-4519-9890-87b2df4a9e7e', 'Soy milk', 'plant_milks', ('soya milk', 'חלב סויה'), yes=SOY),
    _i('d374dee9-3a28-4a8c-832c-1dacc616521e', 'Coconut milk', 'nuts', ('חלב קוקוס',)),
    _i('ad8b62f7-f486-423f-8658-04d9ae118992', 'Coconut cream', 'plant_milks', ('קרם קוקוס',)),
    # ---- Eggs ----
    _i('a3a6b963-6907-4629-95a0-320bde2fd067', 'Egg', 'eggs', ('whole egg', 'ביצה', 'ביצים'), yes=EGG),
    _i('e8683088-8ea9-43c2-8126-c70777236012', 'Egg white', 'eggs', ('חלבון', 'חלבונים'), yes=EGG),
    _i('2a3ae74a-bfd0-4927-b3a9-64ab6458da4b', 'Egg yolk', 'eggs', ('חלמון', 'חלמונים'), yes=EGG),
    # ---- Oils and fats ----
    _i('9eb7e969-5f59-48f6-a2cb-204a37176f39', 'Olive oil', 'oils', ('extra virgin olive oil', 'שמן זית')),
    _i('7720a34c-6e11-4a3f-8b4e-c21d387ac7aa', 'Vegetable oil', 'oils', ('שמן צמחי',), unknown=UNNAMED_OIL),
    _i('82e92aad-5d03-4282-938e-8d913626d743', 'Canola oil', 'oils', ('rapeseed oil', 'שמן קנולה'), unknown=KITNIYOT),
    _i('8fd7c384-8f5c-4aef-939c-f0816e0c8739', 'Sunflower oil', 'oils', ('שמן חמניות',), unknown=KITNIYOT),
    _i('7760578b-1386-4423-aacb-d4cf6c6d049c', 'Coconut oil', 'oils', ('שמן קוקוס',)),
    _i('e8b2b2b0-cd47-4f71-8f4e-d1d711e380a8', 'Peanut oil', 'oils', ('groundnut oil', 'שמן בוטנים'), yes=('peanut', 'kitniyot')),
    _i('0d6979de-a6f4-41f8-8686-8322af2ff7ef', 'Sesame oil', 'oils', ('toasted sesame oil', 'שמן שומשום'), yes=SESAME),
    _i('e6181c96-5769-491e-a1aa-226421c18c14', 'Shortening', 'oils', ('vegetable shortening',), unknown=UNNAMED_OIL),
    _i('62dce32f-d1c4-47a5-9833-e0881990015b', 'Margarine', 'oils', ('מרגרינה',), unknown=UNNAMED_OIL, depends=MILK),  # parve margarine is the best case
    _i('aa1c0466-5cdd-4197-b8e3-9e087a78f2e2', 'Lard', 'oils', ('שומן חזיר',), yes=PORK),
    # ---- Chocolate and cocoa ----
    _i('3658df1c-294a-4954-a574-a00dcc23c717', 'Cocoa powder', 'chocolate', ('cocoa', 'unsweetened cocoa', 'אבקת קקאו', 'קקאו')),
    _i('8cc60d06-7b86-49c3-a76c-fb9ab1f95107', 'Dark chocolate', 'chocolate', ('שוקולד מריר',), depends=CHOCOLATE_ADDITIVES),
    _i('bc825a88-da56-498d-918d-c05a0d42087c', 'Milk chocolate', 'chocolate', ('שוקולד חלב',), yes=MILK),
    _i('842ad9de-23c4-4817-bc9f-87ba41063ce2', 'White chocolate', 'chocolate', ('שוקולד לבן',), yes=MILK),
    _i('ac6bb96c-0eb5-4c6c-b0ad-1a209e77e0e5', 'Chocolate chips', 'chocolate', ('chocolate chunks', 'שבבי שוקולד'), depends=CHOCOLATE_ADDITIVES),
    # ---- Nuts ----
    _i('08dec10c-aeba-40b6-9f13-3231e7ecd1fa', 'Almonds', 'nuts', ('almond', 'whole almonds', 'שקדים'), yes=TREE_NUT),
    _i('e2635be4-4ee4-4927-93ce-8a77a678fbb3', 'Ground almonds', 'nuts', ('almond meal', 'שקדים טחונים'), yes=TREE_NUT),
    _i('fd25fab1-6671-481d-b14c-6d033075afe1', 'Walnuts', 'nuts', ('walnut', 'אגוזי מלך'), yes=TREE_NUT),
    _i('0d8ac26c-e7b8-4f9b-8b24-21f4ebdb2e61', 'Pecans', 'nuts', ('pecan', 'פקאן', 'אגוזי פקאן'), yes=TREE_NUT),
    _i('f5a5a2ff-41c5-49af-8776-1cbc6937abc7', 'Hazelnuts', 'nuts', ('hazelnut', 'filberts', 'אגוזי לוז'), yes=TREE_NUT),
    _i('d5f44926-d329-46de-93a5-23954cef8721', 'Cashews', 'nuts', ('cashew', 'cashew nuts', 'קשיו'), yes=TREE_NUT),
    _i('f3b3755d-a1d0-4d26-b259-9650f005864d', 'Pistachios', 'nuts', ('pistachio', 'פיסטוקים'), yes=TREE_NUT),
    _i('9427b93f-d996-4d3f-a140-953bf4996147', 'Macadamia nuts', 'nuts', ('macadamias', 'מקדמיה'), yes=TREE_NUT),
    _i('d90ecfc2-4081-4f7b-892d-478f1c1c969d', 'Pine nuts', 'nuts', ('pignoli', 'צנוברים'), yes=TREE_NUT),
    _i('aba80632-7d82-477c-9da6-dbeff898fca2', 'Almond butter', 'nuts', ('חמאת שקדים',), yes=TREE_NUT),
    _i('777c3268-0b1e-49fc-ae73-7c537c41daa7', 'Peanuts', 'nuts', ('peanut', 'בוטנים'), yes=('peanut', 'kitniyot')),
    _i('ae03ab8a-339a-4376-bb02-5be0acbd0821', 'Peanut butter', 'nuts', ('חמאת בוטנים',), yes=('peanut', 'kitniyot')),
    _i('c9ca73c4-fdd0-49a6-8947-786afb988fc3', 'Desiccated coconut', 'nuts', ('unsweetened coconut', 'unsweetened desiccated coconut', 'קוקוס טחון')),
    _i('90a4320a-6d2e-4e52-8043-06c318322373', 'Sweetened shredded coconut', 'nuts', ('sweetened coconut',)),
    # ---- Seeds ----
    _i('9fb1d6ea-6237-4cc2-a798-9acd83fc646e', 'Sesame seeds', 'seeds', ('sesame', 'שומשום'), yes=SESAME),
    _i('7ae0d163-58cb-4c6d-b414-54b1fcd77e1f', 'Tahini', 'seeds', ('tahina', 'sesame paste', 'טחינה', 'טחינה גולמית'), yes=SESAME),
    _i('ffbfbbc6-e0b2-4d50-8f2a-f63f3e8d4b61', 'Halva', 'seeds', ('halvah', 'חלווה'), yes=SESAME),
    _i('c25f8aba-17c2-434b-b06c-e60d5f7904b6', 'Poppy seeds', 'seeds', ('poppy seed', 'פרג'), yes=KITNIYOT),
    _i('042f5e07-8324-4358-8664-ecd53361b0f9', 'Sunflower seeds', 'seeds', ('גרעיני חמניות',), yes=KITNIYOT),
    _i('995f79bd-b9ae-41d6-a34c-957fe5327b44', 'Flaxseed', 'seeds', ('flax seeds', 'linseed', 'זרעי פשתן'), unknown=KITNIYOT),
    _i('694177df-0c6b-4e31-9d13-f796c603836f', 'Chia seeds', 'seeds', ('chia', "זרעי צ'יה"), unknown=KITNIYOT),
    # ---- Seasonings, spices and herbs ----
    _i('be21422c-776d-4669-9c6b-7eebef36f62b', 'Salt', 'seasonings', ('table salt', 'מלח')),
    _i('a07810b8-84b0-47c4-8a3b-421673155e69', 'Kosher salt', 'seasonings', ('coarse salt', 'מלח גס')),
    _i('a6856c42-9786-4b93-9976-9ed6c75fcb2b', 'Sea salt', 'seasonings', ('flaky sea salt', 'sea salt flakes', 'מלח ים')),
    _i('a28a2f59-f20b-4705-a1b2-3de2adb7f417', 'Black pepper', 'spices', ('pepper', 'ground black pepper', 'פלפל שחור')),
    _i('97d26b29-0f93-4191-a161-47cbb8c78e65', 'Ground cinnamon', 'spices', ('cinnamon', 'קינמון')),
    _i('f6385767-c07b-44a7-8b2c-ed89aff88586', 'Ground ginger', 'spices', ('ginger powder', "ג'ינג'ר טחון")),
    _i('a34594c4-91eb-40e9-8b28-2bf857650d20', 'Ground nutmeg', 'spices', ('nutmeg', 'אגוז מוסקט')),  # not a tree nut
    _i('42498512-ab71-481d-8dc9-27a60f5d71ab', 'Ground cloves', 'spices', ('ציפורן',)),
    _i('535fa461-de8a-4d3d-b7cb-3bd7dd4502ba', 'Allspice', 'spices', ('פלפל אנגלי',), unknown=KITNIYOT),
    _i('af7f2cd0-0e1a-470a-a32a-7d18d930fa70', 'Ground cardamom', 'spices', ('cardamom', 'הל'), unknown=KITNIYOT),
    _i('a870201c-e183-421f-998d-694ca2a1b1dd', 'Paprika', 'spices', ('sweet paprika', 'פפריקה')),
    _i('32d38d17-c300-40b2-8ada-71765d6fffe2', 'Ground cumin', 'spices', ('cumin', 'כמון'), yes=KITNIYOT),
    _i('23beb6d5-93f7-487d-b148-3222d157709f', 'Ground coriander', 'spices', ('coriander seed', 'כוסברה טחונה'), yes=KITNIYOT),
    _i('2637977e-c59d-4763-8ca2-a2b4e8ca9231', 'Turmeric', 'spices', ('ground turmeric', 'כורכום')),
    _i('a03ab6d2-9929-4b43-9095-0af81f3b4d8a', 'Chili flakes', 'spices', ('red pepper flakes', 'crushed red pepper', "צ'ילי גרוס")),
    _i('ff2cda1b-2093-4b1b-9482-89fcc650ff2a', 'Garlic powder', 'spices', ('אבקת שום',)),
    _i('faaab0f4-6cef-4689-b881-943bbb1b206b', 'Onion powder', 'spices', ('אבקת בצל',)),
    _i('1096d9ce-884e-4948-ac20-f9bffbbc0168', 'Dried oregano', 'spices', ('oregano', 'אורגנו')),
    _i('c1dca4c8-2090-4f5f-865c-5fed81e2e3fc', 'Bay leaves', 'spices', ('bay leaf', 'עלי דפנה')),
    _i('1d866c93-10b2-4d23-9bba-cf786dd4ccbe', 'Parsley', 'herbs', ('fresh parsley', 'פטרוזיליה')),
    _i('7b736fef-3ad6-46b2-b0d7-21181861e7a6', 'Cilantro', 'herbs', ('fresh coriander', 'coriander leaves', 'כוסברה'), unknown=KITNIYOT),
    _i('fbfc634e-ecc7-4751-b701-f049c3af6f53', 'Basil', 'herbs', ('fresh basil', 'בזיליקום')),
    _i('4922dc69-a25c-4c1a-a2ec-512c2767308e', 'Mint', 'herbs', ('fresh mint', 'mint leaves', 'נענע')),
    _i('1aea61cf-c734-4b0d-813a-eff98f241530', 'Dill', 'herbs', ('fresh dill', 'שמיר')),
    _i('81ed4b43-81d1-40fb-9d7f-6e34dcff1abe', 'Thyme', 'herbs', ('fresh thyme', 'טימין')),
    _i('cb846fd6-a3d1-42b7-aa5c-fc30235e0eed', 'Rosemary', 'herbs', ('fresh rosemary', 'רוזמרין')),
    # ---- Flavourings ----
    _i('e7c582ff-bdd2-4e28-b76b-f4d0416701b6', 'Vanilla extract', 'flavourings', ('vanilla', 'תמצית וניל'), yes=('alcohol',), unknown=('not_halal',)),
    _i('3abac0ca-2680-42db-b845-62965af39548', 'Vanilla bean', 'flavourings', ('vanilla pod', 'מקל וניל')),
    # Almond extract is made from bitter almond oil, often from apricot or peach kernels: no clear best case for tree_nut.
    _i('70f99781-f451-4a05-9707-337cdc8a4b13', 'Almond extract', 'flavourings', ('תמצית שקדים',), yes=('alcohol',), unknown=('tree_nut', 'not_halal')),
    _i('75faf705-8690-4b0a-80db-f9e63ece518f', 'Mint extract', 'flavourings', yes=('alcohol',), unknown=('not_halal',)),
    _i('2bf6ebd8-c728-4563-9531-6a93064585e9', 'Lemon extract', 'flavourings', yes=('alcohol',), unknown=('not_halal',)),
    _i('8ee5805a-b04b-4f12-b4c3-9bb2ac209f4a', 'Orange blossom water', 'flavourings', ('orange flower water', 'מי זהר')),
    _i('0c0451fc-1570-43e6-b98e-1d8352ac79af', 'Instant coffee', 'flavourings', ('instant coffee powder', 'instant coffee granules', 'קפה נמס')),
    _i('98f61d66-3a6f-4719-8ef6-708c47be75d8', 'Instant espresso powder', 'flavourings', ('espresso powder',)),
    _i('cba45dfb-afab-4a79-9c1b-c8643846b148', 'Pandan leaves', 'flavourings', ('pandan', 'screwpine leaves')),
    # ---- Gelling agents ----
    _i('e3c330f1-3b13-4155-9d71-6cf8d48ec4f1', 'Gelatin powder', 'gelling', ('unflavored gelatin', 'unflavoured gelatin', 'powdered gelatin', 'gelatin', "ג'לטין"), yes=('slaughter_byproduct', 'animal_derived'), unknown=GELATIN),
    _i('e5e65c82-5400-4edd-88da-d882c70f1464', 'Gelatin sheets', 'gelling', ('leaf gelatin', 'gelatin leaves', "דפי ג'לטין"), yes=('slaughter_byproduct', 'animal_derived'), unknown=GELATIN),
    _i('6a1cb34f-efa0-4c2f-920c-8f195df0e3d0', 'Agar agar', 'gelling', ('agar', 'אגר אגר')),
    # ---- Fruit ----
    _i('fcf3be71-c8e8-4f9b-a9f4-7c29b1569ffe', 'Lemon', 'fruit', ('lemons', 'לימון', 'לימונים')),
    _i('287dc08e-c0e5-42c6-959b-03d2092b38b9', 'Lemon juice', 'fruit', ('מיץ לימון',)),
    _i('05dfc2ad-05bd-4857-8308-a16d310828f8', 'Lemon zest', 'fruit', ('lemon peel', 'גרידת לימון')),
    _i('6aaad8fb-5812-4eff-8466-2b0c46073afc', 'Lime', 'fruit', ('limes', 'ליים')),
    _i('140dbb34-548b-474c-916d-a2ea285567ff', 'Lime juice', 'fruit', ('מיץ ליים',)),
    _i('cb225480-f97a-4767-ade9-d845dbb9179f', 'Orange', 'fruit', ('oranges', 'תפוז', 'תפוזים')),
    _i('2a842a73-fb41-420a-b40a-e77ee575c6d6', 'Orange juice', 'fruit', ('מיץ תפוזים',)),
    _i('8eed518c-c8f3-40e6-bc22-d51cdd96a5f4', 'Orange zest', 'fruit', ('orange peel', 'גרידת תפוז')),
    _i('13c871ca-92df-4669-9e3d-3ceb20e13506', 'Apple', 'fruit', ('apples', 'תפוח', 'תפוחים')),
    _i('dde539e4-f78a-4787-b126-7cfc87fb3949', 'Banana', 'fruit', ('bananas', 'בננה', 'בננות')),
    _i('9db54d4e-85d2-4800-9cb0-becf1de6ca23', 'Strawberries', 'fruit', ('strawberry', 'תותים')),
    _i('9a5d99d6-38ea-4e58-91f8-f480d9b5ef55', 'Blueberries', 'fruit', ('blueberry', 'אוכמניות')),
    _i('aff5cc65-4239-4470-b3c1-5b2b264f3b25', 'Raisins', 'fruit', ('raisin', 'צימוקים')),
    _i('fcd71d62-05f4-4fe0-847e-a07877c629b6', 'Dates', 'fruit', ('medjool dates', 'תמרים')),
    # ---- Vegetables ----
    _i('b7e6fc1b-9a11-4ad0-bcf1-fa1230079141', 'Onion', 'vegetables', ('onions', 'yellow onion', 'בצל')),
    _i('190b8bc9-61aa-4481-81ee-45785c4449d1', 'Garlic', 'vegetables', ('שום',)),
    _i('a6151ada-41ce-4b17-b7dc-87f1582203bc', 'Scallions', 'vegetables', ('green onions', 'spring onions', 'בצל ירוק')),
    _i('2122ae02-c553-4db7-ae1d-dbbd13a58632', 'Carrot', 'vegetables', ('carrots', 'גזר')),
    _i('68f9b001-a12e-47eb-b977-5307ef0db730', 'Celery', 'vegetables', ('celery stalks', 'סלרי')),
    _i('855e7849-37a7-4746-b8ea-bc5d69bb9e62', 'Potato', 'vegetables', ('potatoes', 'תפוח אדמה', 'תפוחי אדמה')),
    _i('10506a9a-0d27-4ecb-b4fe-7b7d5d07b82a', 'Sweet potato', 'vegetables', ('sweet potatoes', 'בטטה')),
    _i('57187376-3475-41b0-af26-53d21f3e33c8', 'Tomato', 'vegetables', ('tomatoes', 'עגבנייה', 'עגבניות')),
    _i('dc8d38f1-1f86-4dfc-ad81-2b1451c8d04a', 'Canned tomatoes', 'vegetables', ('chopped tomatoes', 'crushed tomatoes', 'עגבניות מרוסקות')),
    _i('9975f0ed-5ad6-4f0a-85f8-3052cffd3488', 'Tomato paste', 'vegetables', ('tomato purée', 'רסק עגבניות')),
    _i('4590a9fc-445c-4298-8d71-19b610914c6b', 'Bell pepper', 'vegetables', ('sweet pepper', 'capsicum', 'פלפל אדום')),
    _i('e7bae8af-f489-45d4-be85-d04a5eabf32e', 'Zucchini', 'vegetables', ('courgette', 'קישוא', 'קישואים')),
    _i('472f4bea-3d36-462d-b40f-10f827609758', 'Eggplant', 'vegetables', ('aubergine', 'חציל')),
    _i('1d9e6a3c-3f6c-42d1-a96f-73a01bac55d6', 'Spinach', 'vegetables', ('תרד',)),
    _i('9c9600c8-b4ad-4e43-aff7-41c428be49fb', 'Mushrooms', 'vegetables', ('mushroom', 'פטריות')),
    _i('54d2f861-ddf6-4717-bde7-a8435acb0ecb', 'Fresh ginger', 'vegetables', ('ginger root', 'ginger', "ג'ינג'ר")),
    _i('edbaea2c-8636-4450-a9c7-3929bdfe886a', 'Corn kernels', 'vegetables', ('sweetcorn', 'corn', 'תירס'), yes=KITNIYOT),
    _i('85fad865-fad8-4aa7-a08e-5d2f40e3c83f', 'Peas', 'vegetables', ('green peas', 'אפונה'), yes=KITNIYOT),
    # ---- Legumes ----
    _i('46d06488-86fd-43fb-8853-4aafd6c34916', 'Chickpeas', 'legumes', ('garbanzo beans', 'גרגרי חומוס'), yes=KITNIYOT),
    _i('493ade51-b970-46ad-8d52-ec9c8c5e34c2', 'Lentils', 'legumes', ('עדשים',), yes=KITNIYOT),
    _i('685363e3-cc9e-4f82-ac03-b65718c44262', 'Black beans', 'legumes', ('שעועית שחורה',), yes=KITNIYOT),
    _i('af394c59-fa7f-432b-ac58-169427820b5d', 'White beans', 'legumes', ('cannellini beans', 'navy beans', 'שעועית לבנה'), yes=KITNIYOT),
    _i('42f670f0-4195-489a-9b79-9b84908e01bf', 'Tofu', 'legumes', ('טופו',), yes=SOY),
    # ---- Meat ----
    _i('ec18df9e-dc5b-4838-af55-5fb5307b2bdc', 'Chicken breast', 'meat', ('chicken breasts', 'חזה עוף'), yes=MEAT),
    _i('17cea004-b255-4376-94e9-fca72fc0b2a5', 'Whole chicken', 'meat', ('chicken', 'עוף שלם'), yes=MEAT),
    _i('1336b1db-3a91-490c-ad07-3a41db4ae6f9', 'Ground beef', 'meat', ('minced beef', 'beef mince', 'בשר טחון'), yes=MEAT),
    _i('55b3c7f4-8363-44aa-89ea-e657361f3880', 'Beef', 'meat', ('stewing beef', 'בשר בקר'), yes=MEAT),
    _i('249e8996-949b-4417-a8ae-d9bdb8e8957e', 'Chicken stock', 'meat', ('chicken broth', 'ציר עוף'), yes=MEAT, depends=STOCK_CUBE),
    _i('92afbe01-6bf3-4971-8de1-121d582959aa', 'Pork', 'meat', ('pork shoulder', 'בשר חזיר'), yes=PORK),
    _i('bee91e9c-b575-4231-95ce-1723a1283b42', 'Bacon', 'meat', ('בייקון',), yes=PORK),
    # ---- Fish and seafood ----
    _i('2039ac62-4e58-4987-a1e1-7924ac97b2b4', 'Salmon', 'fish', ('salmon fillet', 'סלמון'), yes=FISH),
    _i('83ea4087-cbaa-4a08-b347-563f498c977d', 'Tuna', 'fish', ('canned tuna', 'טונה'), yes=FISH),
    _i('2cf0e703-ace9-4e08-a208-7ee5dbf44b47', 'Anchovies', 'fish', ('anchovy', 'anchovy fillets', 'אנשובי'), yes=FISH),
    _i('057c3f34-ff4d-4d93-a50d-7dee250cc5d3', 'Fish sauce', 'fish', ('רוטב דגים',), yes=FISH),
    # Shellfish: the halal schools differ (the Hanafi school forbids most), so not_halal has no clear best case.
    _i('481eb719-3b0c-4ede-8500-9200810bdd2f', 'Shrimp', 'fish', ('prawns', 'שרימפס'), yes=SHELLFISH, unknown=('not_halal',)),
    # ---- Condiments ----
    # Soy sauce is brewed with wheat (tamari, often without, is its own ingredient); both may hold a little alcohol.
    _i('55d6373a-fd18-4593-826d-2fb5d1ce2c81', 'Soy sauce', 'condiments', ('shoyu', 'רוטב סויה'), yes=(*SOY, *GRAIN), unknown=('alcohol',)),
    _i('caf83f7f-4732-4f68-8637-4f2236e4585a', 'Tamari', 'condiments', yes=SOY, unknown=('alcohol',), depends=GRAIN),
    _i('b83a41b7-8395-4a1d-93e0-3fe503b92f33', 'Mayonnaise', 'condiments', ('mayo', 'מיונז'), yes=EGG, unknown=UNNAMED_OIL),
    _i('ab8ecec3-4424-41f6-9e04-3620d39b1477', 'Ketchup', 'condiments', ('tomato ketchup', 'קטשופ')),
    _i('0e5cafb6-3405-41af-af23-63c02862c7b2', 'Dijon mustard', 'condiments', ("חרדל דיז'ון",), yes=KITNIYOT, unknown=('alcohol',)),
    _i('0f0faac7-9060-481f-819b-e9a8f0c982b1', 'White vinegar', 'condiments', ('distilled vinegar', 'vinegar', 'חומץ'), depends=('chametz',)),
    _i('6a62a3ad-1621-489a-9409-94ecfb20ba73', 'Apple cider vinegar', 'condiments', ('cider vinegar', 'חומץ תפוחים')),
    _i('fbcd5d2c-94ba-4774-a9f7-baf170b7d813', 'Balsamic vinegar', 'condiments', ('balsamic', 'חומץ בלסמי')),
    _i('55d79bea-6470-43b7-ac90-cd664826adc1', 'Vegetable stock', 'condiments', ('vegetable broth', 'ציר ירקות'), depends=(*STOCK_CUBE, *MILK)),
    # ---- Wines and spirits ----
    _i('88b13c9d-f747-4f10-b2af-096dccad4898', 'Red wine', 'drinks', ('dry red wine', 'יין אדום'), yes=DRINK, depends=FINING),
    _i('dd61c41d-31a2-4f50-b0c2-a97605b848ec', 'White wine', 'drinks', ('dry white wine', 'יין לבן'), yes=DRINK, depends=FINING),
    _i('937cb447-435a-48e2-a38c-90743c201606', 'Beer', 'drinks', ('בירה',), yes=(*DRINK, *GRAIN), depends=('slaughter_byproduct', 'animal_derived')),
    _i('8fa4a4c3-b5c7-493a-85a4-06aee5e93708', 'Rum', 'drinks', ('dark rum', 'רום'), yes=DRINK),
    _i('5bb9e802-b241-437a-b589-46224778e5ba', 'Brandy', 'drinks', ('cognac', 'ברנדי'), yes=DRINK),
    # ---- Water ----
    _i('68240a52-bc2b-42e9-83c8-fc5e202c614a', 'Water', '', ('מים',)),
)
# fmt: on
INGREDIENTS: tuple[CuratedIngredient, ...] = _INGREDIENTS
"""Every curated ingredient. A category of '' is none (water)."""

SEEDED_EARLIER: frozenset[str] = frozenset(
    {
        '0249589e-f34f-43be-a88f-b5c52bfeeca7',
        '05dfc2ad-05bd-4857-8308-a16d310828f8',
        '0839446a-967a-4056-aa32-272f17716630',
        '08dec10c-aeba-40b6-9f13-3231e7ecd1fa',
        '0a014351-c5e7-4e8a-b862-ed9a7b24ec86',
        '0a74503f-86fa-47f7-8a36-a621bb45d106',
        '0c0451fc-1570-43e6-b98e-1d8352ac79af',
        '0c5a3c41-f678-4307-abc6-422b00cad81b',
        '0d8ac26c-e7b8-4f9b-8b24-21f4ebdb2e61',
        '14808dcd-a0f6-43e0-9349-41ae08e73c86',
        '1e322354-efc1-43c6-aff9-a8c6cbcea0fc',
        '28628765-bcab-4414-aad0-59ab7c007279',
        '287dc08e-c0e5-42c6-959b-03d2092b38b9',
        '2a3ae74a-bfd0-4927-b3a9-64ab6458da4b',
        '2a842a73-fb41-420a-b40a-e77ee575c6d6',
        '32711eeb-2e01-4e51-ada1-df6347d73dd2',
        '33b406e9-619c-4cfd-8344-1da1fdb8a231',
        '3658df1c-294a-4954-a574-a00dcc23c717',
        '4e9b180c-570f-4b0c-9567-e67c30bbeac9',
        '5050b32b-81b3-4a50-bb3b-e4fae162369b',
        '505a1122-cc2d-4073-9ae8-532eee2a8dbe',
        '5137d2df-0924-4e03-b812-c40ec5708ecb',
        '58a973c5-610b-4b4d-af6f-98bb585ab0a8',
        '5dc57c83-4634-488d-a54e-8c8124b04bd3',
        '5e37f7b9-42d1-4e02-8476-78ce1957e289',
        '62172916-e38a-4e56-a9a8-ed8184544131',
        '6739b077-67da-449a-8c97-5a0254029b13',
        '68240a52-bc2b-42e9-83c8-fc5e202c614a',
        '70f99781-f451-4a05-9707-337cdc8a4b13',
        '71ebd429-28c7-464e-b8bc-46356e0dfd41',
        '738b5f52-cffe-457c-8516-976dec433eac',
        '75faf705-8690-4b0a-80db-f9e63ece518f',
        '7720a34c-6e11-4a3f-8b4e-c21d387ac7aa',
        '7d0b4883-eb0e-46f9-b29c-65b6dd10fd4b',
        '82e92aad-5d03-4282-938e-8d913626d743',
        '841275e6-54a1-47a4-aa2f-06e3a00307f6',
        '842ad9de-23c4-4817-bc9f-87ba41063ce2',
        '8cc60d06-7b86-49c3-a76c-fb9ab1f95107',
        '8ec30b54-e786-4adb-bbdd-de98ec41b826',
        '8eed518c-c8f3-40e6-bc22-d51cdd96a5f4',
        '8fd7c384-8f5c-4aef-939c-f0816e0c8739',
        '90a4320a-6d2e-4e52-8043-06c318322373',
        '95d2f158-ed4b-4a73-83b3-ff8732aee3b7',
        '95f6315f-46df-43e3-a5cc-3ec667fc2c4e',
        '97d26b29-0f93-4191-a161-47cbb8c78e65',
        '98f61d66-3a6f-4719-8ef6-708c47be75d8',
        '9eb7e969-5f59-48f6-a2cb-204a37176f39',
        'a34594c4-91eb-40e9-8b28-2bf857650d20',
        'a3a6b963-6907-4629-95a0-320bde2fd067',
        'ae03ab8a-339a-4376-bb02-5be0acbd0821',
        'b8073b7c-4616-45a6-8bf3-09c19f21a706',
        'bdcf2432-1546-42d9-997d-67d8d28d32be',
        'be21422c-776d-4669-9c6b-7eebef36f62b',
        'c9ca73c4-fdd0-49a6-8947-786afb988fc3',
        'cba45dfb-afab-4a79-9c1b-c8643846b148',
        'd374dee9-3a28-4a8c-832c-1dacc616521e',
        'e2635be4-4ee4-4927-93ce-8a77a678fbb3',
        'e3710840-4774-4b9f-adc0-640d6e334df5',
        'e3c330f1-3b13-4155-9d71-6cf8d48ec4f1',
        'e6181c96-5769-491e-a1aa-226421c18c14',
        'e7c582ff-bdd2-4e28-b76b-f4d0416701b6',
        'e8683088-8ea9-43c2-8126-c70777236012',
        'e8e075d9-b207-4a01-82bf-67bdd0edde4e',
        'ee789098-6866-4292-893e-840cdfbfca93',
        'f3124828-0cbb-42d1-984a-34770143a4c8',
        'f530a322-7bd0-4051-a45b-de8dcb1c78e8',
        'f5a5a2ff-41c5-49af-8776-1cbc6937abc7',
        'f6385767-c07b-44a7-8b2c-ed89aff88586',
        'fd25fab1-6671-481d-b14c-6d033075afe1',
    }
)
"""The ids of the entries migrations 0003, 0004 and 0019 seeded. 0026 fills their unknown flags but never adds one
back: an earlier seed the cook deleted stays deleted."""


def _no(*keys: str) -> dict[str, bool]:
    return dict.fromkeys(keys, False)


_ANIMAL_FREE = _no('meat', 'fish', 'shellfish', 'slaughter_byproduct', 'animal_derived', 'dairy', 'egg')
_PLANT = {**_ANIMAL_FREE, **_no('not_kosher', 'not_halal', 'alcohol')}
_PRODUCE = {**_PLANT, **_no('gluten', 'peanut', 'tree_nut', 'sesame', 'chametz')}  # kitniyot: corn, peas; soy: edamame
_MILK = {
    'dairy': True,
    'animal_derived': True,
    **_no('meat', 'fish', 'shellfish', 'egg', 'alcohol', 'not_kosher', 'not_halal'),
}

# fmt: off
CATEGORY_FLAGS: MappingProxyType[str, MappingProxyType[str, bool]] = MappingProxyType({
    key: MappingProxyType(flags)
    for key, flags in {
        'flours': _PLANT,
        'grains': _no('meat', 'fish', 'shellfish', 'slaughter_byproduct', 'dairy', 'alcohol', 'not_kosher', 'not_halal'),
        'sugars': _no('meat', 'fish', 'shellfish', 'slaughter_byproduct', 'alcohol', 'not_kosher', 'not_halal'),  # dulce de leche, curd
        'dairy': _MILK,
        'butter': _MILK,
        'milk': _MILK,
        'cream': _MILK,
        'cheese': _MILK,
        'eggs': {'egg': True, 'animal_derived': True, **_no('meat', 'fish', 'shellfish', 'slaughter_byproduct', 'dairy', 'alcohol', 'not_kosher', 'not_halal')},
        'leavening': _PLANT,
        'oils': _no('fish', 'shellfish', 'dairy', 'egg', 'alcohol'),
        'seasonings': {},  # stock powder, Worcestershire, anchovy paste: too broad to imply anything
        'spices': _PLANT,
        'herbs': _PLANT,
        'chocolate': _no('meat', 'fish', 'shellfish', 'slaughter_byproduct', 'egg', 'alcohol', 'not_kosher', 'not_halal'),
        'nuts': _PLANT,
        'flavourings': {**_ANIMAL_FREE, **_no('not_kosher')},
        'fruit': _PRODUCE,
        'vegetables': _PRODUCE,
        'legumes': {**_PLANT, **_no('gluten', 'chametz'), 'kitniyot': True},
        'seeds': {**_PLANT, **_no('gluten', 'chametz')},
        'plant_milks': _PLANT,
        'meat': {'meat': True, 'animal_derived': True, **_no('fish', 'shellfish', 'dairy', 'egg', 'alcohol')},
        'fish': {'animal_derived': True, **_no('meat', 'dairy', 'egg', 'alcohol')},
        'condiments': {},  # oyster sauce, tzatziki, fish sauce: too broad to imply anything
        'drinks': {'alcohol': True, 'not_halal': True, **_no('meat', 'fish', 'shellfish', 'egg')},
        'gelling': _no('shellfish', 'dairy', 'egg', 'alcohol'),
    }.items()
})
# fmt: on
"""The flags each curated category implies, for every ingredient in it, under best-case semantics: the ingredient
form fills them in when the cook picks the category, where still unknown, for the cook to check (#233). Nothing
here is applied on save. It also fills the cook's own ingredients, so a flag a plausible member could break is left
out, curated or not (kitniyot and soy for vegetables: corn, edamame; dairy and egg for sugars: lemon curd), and a
category too broad to say anything of every member implies nothing (seasonings, condiments)."""


def implied_flags(category_id: str, name: str) -> MappingProxyType[str, bool]:
    """The flags a stored category implies: its curated one's, found by id (if not renamed) or else by name."""
    key = name_key(name)
    for category_key, category in CATEGORIES.items():
        if category.id == category_id and name_key(category.name) == key:
            return CATEGORY_FLAGS[category_key]
    for category_key, category in CATEGORIES.items():
        if name_key(category.name) == key:
            return CATEGORY_FLAGS[category_key]
    return MappingProxyType({})
