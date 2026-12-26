"""The sample data `recipeasy-seed` writes: invented recipes and ingredients, and a drawn photo.

Everything here is made up for development and screenshots; none of it is a real published recipe,
and no real photo is used (the picture is drawn with Pillow). Sources point only at example.com.

A recipe spec is the JSON body of `POST /api/recipes` (`RecipeIn`), except that a line names its
ingredient by name or alias (`'ingredient': 'Egg'`) instead of by id, a sub-recipe line names a
recipe listed earlier by title (`'recipe': 'Lemon curd'`), and a spec may carry a `photo` callable
returning image bytes. Step inputs are indexes into the spec's own `lines` and `steps`, as in the
API. Later phases extend this module: variants, imports.
"""

import io
from typing import Any

from PIL import Image, ImageDraw

RecipeSpec = dict[str, Any]

# Ingredients the seed adds to the catalogue, as `IngredientIn` bodies (one the catalogue already holds, as
# the curated Lemon since #233, is left as it is). No weight per item, density or diet/allergen flag is
# given: an invented number would be a guess, and unknown must stay unknown.
INGREDIENTS: list[dict[str, Any]] = [
    {'name': 'Lemon', 'aliases': ['lemons'], 'default_item_size': 'each'},
    {'name': 'Lemon thyme', 'aliases': ['lemon thyme sprigs']},
]


def loaf_photo() -> bytes:
    """A flat illustration of an iced loaf on a board, 1200 × 800, as JPEG bytes."""
    width, height = 1200, 800
    image = Image.new('RGB', (width, height))
    draw = ImageDraw.Draw(image)
    # A soft vertical gradient for the wall behind, then a table top.
    for y in range(height):
        shade = int(236 - 30 * y / height)
        draw.line([(0, y), (width, y)], fill=(shade, shade - 12, shade - 30))
    draw.rectangle([0, 560, width, height], fill=(150, 104, 70))
    # Board, loaf, and a drizzle of icing over its top.
    draw.rounded_rectangle([180, 470, 1020, 600], radius=24, fill=(196, 150, 98), outline=(120, 82, 50), width=4)
    draw.rounded_rectangle([290, 290, 910, 520], radius=60, fill=(214, 160, 72), outline=(150, 98, 40), width=5)
    draw.rounded_rectangle([300, 285, 900, 345], radius=30, fill=(250, 246, 228))
    for x in range(330, 880, 55):
        drip = 40 + (x * 7) % 45
        draw.rounded_rectangle([x, 320, x + 22, 320 + drip], radius=11, fill=(250, 246, 228))
    # Lemon slices and a thyme sprig beside the loaf.
    for cx, cy in ((1010, 470), (1080, 520)):
        draw.ellipse([cx - 55, cy - 55, cx + 55, cy + 55], fill=(250, 214, 60), outline=(222, 176, 30), width=6)
        draw.ellipse([cx - 40, cy - 40, cx + 40, cy + 40], fill=(255, 236, 140))
        for k in range(6):
            draw.pieslice([cx - 38, cy - 38, cx + 38, cy + 38], k * 60 + 4, k * 60 + 56, fill=(252, 224, 96))
    draw.line([(90, 640), (330, 560)], fill=(78, 104, 52), width=5)
    for k in range(9):
        x, y = 110 + k * 25, 633 - k * 8
        draw.ellipse([x - 9, y - 22, x + 9, y - 4], fill=(104, 140, 70))
        draw.ellipse([x - 9, y + 4, x + 9, y + 22], fill=(104, 140, 70))
    buffer = io.BytesIO()
    image.save(buffer, 'JPEG', quality=90)
    return buffer.getvalue()


RECIPES: list[RecipeSpec] = [
    {
        # A plain recipe: lines and steps, no step inputs, groups, ranges or photo.
        'title': 'Plain oat biscuits',
        'description': 'Crisp, honey-sweet oat biscuits for the tin.',
        'yield_quantity': 16,
        'yield_unit': 'biscuits',
        'work_time_s': 15 * 60,
        'total_time_s': 35 * 60,
        'complexity': 2,
        'lines': [
            {'quantity_text': '150 g', 'quantity': 150, 'unit': 'g', 'ingredient': 'Rolled oats'},
            {'quantity_text': '100 g', 'quantity': 100, 'unit': 'g', 'ingredient': 'All-purpose flour'},
            {'quantity_text': '110 g', 'quantity': 110, 'unit': 'g', 'ingredient': 'Butter', 'prep_note': 'melted'},
            {'quantity_text': '80 g', 'quantity': 80, 'unit': 'g', 'ingredient': 'Brown sugar'},
            {'quantity_text': '2 tbsp', 'quantity': 2, 'unit': 'tbsp', 'ingredient': 'Honey'},
            {'quantity_text': '1/2 tsp', 'quantity': 0.5, 'unit': 'tsp', 'ingredient': 'Baking soda'},
            {'quantity_text': 'a pinch', 'ingredient': 'Salt'},
        ],
        'steps': [
            {'text': 'Heat the oven and line two trays with baking paper.'},
            {'text': 'Mix the oats, flour, sugar, soda and salt in a bowl.'},
            {'text': 'Stir the honey into the melted butter, pour it over the dry mix and stir to a crumbly dough.'},
            {
                'text': 'Roll into 16 balls, flatten on the trays and bake until golden at the edges.',
                'duration_s': 14 * 60,
                'temperature': 170,
                'temperature_unit': 'C',
            },
        ],
        'tags': [{'name': 'Biscuits', 'kind': 'type'}],
    },
    {
        # Step inputs (lines and earlier steps), group labels, counted items, an optional line,
        # a free-text unit, a photo, and every metadata field.
        'title': 'Lemon thyme drizzle loaf',
        'aliases': ['Lemon drizzle cake'],
        'description': 'A tender lemon loaf soaked in a thyme-scented sugar drizzle.',
        # Written with EU eggs: its 3 medium eggs weigh 3 x 51 g.
        'region': 'eu',
        'yield_quantity': 10,
        'yield_unit': 'slices',
        'work_time_s': 25 * 60,
        'total_time_s': 90 * 60,
        'complexity': 4,
        'tin_size': '900 g loaf tin',
        'servings_low': 8,
        'servings_high': 10,
        'measured_weight_g': 950,
        'source': 'https://example.com/recipes/lemon-thyme-drizzle-loaf',
        'notes': 'Strip the thyme leaves from their stalks; whole sprigs make the drizzle woody. '
        'Keeps for three days wrapped.',
        'lines': [
            {
                'group_label': 'Cake',
                'quantity_text': '175 g',
                'quantity': 175,
                'unit': 'g',
                'ingredient': 'Butter',
                'prep_note': 'softened',
            },
            {
                'group_label': 'Cake',
                'quantity_text': '175 g',
                'quantity': 175,
                'unit': 'g',
                'ingredient': 'Granulated sugar',
            },
            {
                'group_label': 'Cake',
                'quantity_text': '3',
                'quantity': 3,
                'ingredient': 'Lemon',
                'prep_note': 'zested, then juiced',
            },
            {'group_label': 'Cake', 'quantity_text': '3 medium', 'quantity': 3, 'item_size': 'm', 'ingredient': 'Egg'},
            {
                'group_label': 'Cake',
                'quantity_text': '175 g',
                'quantity': 175,
                'unit': 'g',
                'ingredient': 'Self-rising flour',
            },
            {
                'group_label': 'Cake',
                'quantity_text': '1 tsp',
                'quantity': 1,
                'unit': 'tsp',
                'ingredient': 'Vanilla extract',
                'optional': True,
            },
            {
                'group_label': 'Drizzle',
                'quantity_text': '120 g',
                'quantity': 120,
                'unit': 'g',
                'ingredient': 'Powdered sugar',
            },
            {
                'group_label': 'Drizzle',
                'quantity_text': '2',
                'quantity': 2,
                'unit': 'sprigs',
                'ingredient': 'Lemon thyme',
                'prep_note': 'leaves only',
            },
        ],
        'steps': [
            {'text': 'Rub the lemon zest into the sugar with your fingertips until fragrant.', 'input_lines': [1, 2]},
            {
                'text': 'Beat the butter with the lemon sugar until pale and fluffy.',
                'input_lines': [0],
                'input_steps': [0],
            },
            {
                'text': 'Beat in the eggs one at a time, then the vanilla if using.',
                'input_lines': [3, 5],
                'input_steps': [1],
            },
            {'text': 'Fold in the flour and scrape into the lined tin.', 'input_lines': [4], 'input_steps': [2]},
            {
                'text': 'Bake until a skewer comes out clean.',
                'duration_s': 50 * 60,
                'temperature': 180,
                'temperature_unit': 'C',
                'input_steps': [3],
            },
            {
                'text': 'Stir the lemon juice, powdered sugar and thyme leaves into a thin drizzle.',
                'input_lines': [2, 6, 7],
            },
            {
                'text': 'Prick the warm loaf all over and spoon the drizzle over it; cool in the tin.',
                'input_steps': [4, 5],
            },
        ],
        'tags': [{'name': 'Cake', 'kind': 'type'}, {'name': 'Afternoon tea', 'kind': 'occasion'}],
        'photo': loaf_photo,
    },
    {
        # Ranges, sized counted items, a yield label instead of a quantity.
        'title': 'Cocoa breakfast pancakes',
        # Written with US eggs: its 2 large eggs weigh 2 x 50 g. (Lemon curd has no region: its eggs have no grams.)
        'region': 'us',
        'description': 'Thick cocoa pancakes, not too sweet.',
        'yield_label': 'about 10 pancakes',
        'servings_low': 4,
        'work_time_s': 20 * 60,
        'total_time_s': 30 * 60,
        'complexity': 2,
        'source': 'https://example.com/recipes/cocoa-breakfast-pancakes',
        'lines': [
            {'quantity_text': '200 g', 'quantity': 200, 'unit': 'g', 'ingredient': 'All-purpose flour'},
            {'quantity_text': '25 g', 'quantity': 25, 'unit': 'g', 'ingredient': 'Cocoa powder'},
            {'quantity_text': '2 tsp', 'quantity': 2, 'unit': 'tsp', 'ingredient': 'Baking powder'},
            {'quantity_text': '2 large', 'quantity': 2, 'item_size': 'l', 'ingredient': 'Egg'},
            {
                'quantity_text': '250-300 ml',
                'quantity': 300,
                'unit': 'ml',
                'ingredient': 'Whole milk',
                'prep_note': 'enough for a thick, pourable batter',
            },
            {'quantity_text': '2-3 tbsp', 'quantity': 3, 'unit': 'tbsp', 'ingredient': 'Maple syrup'},
            {
                'quantity_text': '1 tbsp',
                'quantity': 1,
                'unit': 'tbsp',
                'ingredient': 'Sunflower oil',
                'prep_note': 'for the pan',
            },
        ],
        'steps': [
            {'text': 'Whisk the flour, cocoa and baking powder together.', 'input_lines': [0, 1, 2]},
            {
                'text': 'Whisk the eggs, milk and syrup, then whisk into the dry mix until just smooth.',
                'input_lines': [3, 4, 5],
                'input_steps': [0],
            },
            {
                'text': 'Fry ladlefuls in a lightly oiled pan until bubbles break the surface, then flip.',
                'duration_s': 3 * 60,
                'input_lines': [6],
                'input_steps': [1],
            },
        ],
        'notes': 'Start with the smaller amount of milk; cocoa brands absorb differently.',
        'tags': [{'name': 'Crêpes & pancakes', 'kind': 'type'}],  # a starter tag, under Breakfast (#497)
    },
    {
        # No complexity and no times: the recipe matrix lists it apart rather than dropping it.
        'title': 'Lemon thyme syrup',
        'description': 'For drizzling or for topping up with sparkling water.',
        'yield_quantity': 300,
        'yield_unit': 'ml',
        'lines': [
            {'quantity_text': '150 g', 'quantity': 150, 'unit': 'g', 'ingredient': 'Granulated sugar'},
            {'quantity_text': '2', 'quantity': 2, 'ingredient': 'Lemon', 'prep_note': 'juice and zest'},
            {'quantity_text': '4', 'quantity': 4, 'unit': 'sprigs', 'ingredient': 'Lemon thyme'},
        ],
        'steps': [
            {
                'text': 'Warm the sugar with the lemon juice and zest until it dissolves.',
                'input_lines': [0, 1],
            },
            {'text': 'Add the thyme, take off the heat and leave to steep, then strain.', 'input_lines': [2]},
        ],
        'tags': [{'name': 'Drinks', 'kind': 'type'}],
    },
    {
        # A recipe with a weighed yield, so another can take an amount of it.
        'title': 'Lemon curd',
        'description': 'A sharp, set lemon curd for filling and spreading.',
        'yield_quantity': 400,
        'yield_unit': 'g',
        'work_time_s': 20 * 60,
        'total_time_s': 20 * 60,
        'complexity': 2,
        'lines': [
            {'quantity_text': '3', 'quantity': 3, 'ingredient': 'Lemon', 'prep_note': 'zested and juiced'},
            {'quantity_text': '150 g', 'quantity': 150, 'unit': 'g', 'ingredient': 'Granulated sugar'},
            {'quantity_text': '75 g', 'quantity': 75, 'unit': 'g', 'ingredient': 'Butter', 'prep_note': 'diced'},
            {'quantity_text': '3 medium', 'quantity': 3, 'item_size': 'm', 'ingredient': 'Egg'},
        ],
        'steps': [
            {
                'text': 'Stir everything in a bowl over simmering water until thick enough to coat a spoon.',
                'duration_s': 12 * 60,
                'input_lines': [0, 1, 2, 3],
            },
            {'text': 'Sieve into a jar and cool.', 'input_steps': [0]},
        ],
        'tags': [{'name': 'Curds', 'kind': 'type'}],  # a starter tag, under Fillings (#272)
    },
    {
        # Sub-recipes: a whole batch of one recipe (a multiple) and an amount of another.
        'title': 'Oat and lemon curd sandwiches',
        'description': 'Oat biscuits sandwiched in pairs with lemon curd.',
        'yield_quantity': 8,
        'yield_unit': 'sandwiches',
        'work_time_s': 10 * 60,
        'total_time_s': 10 * 60,
        'complexity': 1,
        'lines': [
            {'quantity_text': '1', 'quantity': 1, 'unit': 'x', 'recipe': 'Plain oat biscuits'},
            {'quantity_text': '200 g', 'quantity': 200, 'unit': 'g', 'recipe': 'Lemon curd'},
            {
                'quantity_text': '1 tbsp',
                'quantity': 1,
                'unit': 'tbsp',
                'ingredient': 'Powdered sugar',
                'optional': True,
            },
        ],
        'steps': [
            {
                'text': 'Spread half the biscuits with curd and top with the rest.',
                'input_lines': [0, 1],
                'portions': [{'line': 0, 'text': '½'}],  # a step's portion of a line (#76)
            },
            {'text': 'Dust with powdered sugar just before serving.', 'input_lines': [2], 'input_steps': [0]},
        ],
        'tags': [{'name': 'Biscuits', 'kind': 'type'}, {'name': 'Afternoon tea', 'kind': 'occasion'}],
    },
]
