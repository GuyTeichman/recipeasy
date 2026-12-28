"""The order rules (#484): which line of two of a name, and which earlier steps, a step seems to use.

Eight invented recipes (none is anyone's; they were written for the #484 bench), each step's inputs worked out by
hand from the author's rules: duplicates are taken in list order; a line is used once unless the text splits it;
every step but the last is used once; a set-up step (the oven, the tin) feeds the step that puts something in that
oven or tin; a step that starts something new ("Meanwhile", "In another bowl") takes no earlier step; a named part
links to that part's latest step; else a step carries on from the latest result not used yet, and the last step
takes every result still unused.

Lines are read with no catalogue, as a page's draft is before matching: a line is named by its parsed name, or its
last word ("caster sugar" as "sugar"; in Hebrew its first). So "garlic" does not name "garlic cloves" (its last word
is "cloves"), nor "vanilla" the "vanilla extract": those misses are the text rules' (#46), marked below.
"""

import pytest

from recipeasy.domain.draft import validate_draft
from recipeasy.domain.schema_org_draft import draft_line
from recipeasy.domain.step_inputs import suggest_step_inputs

# Each recipe: groups of (key, line); and each step's text with what it uses by hand: line keys, and earlier steps
# by number (from 1).
SPONGE = {
    'groups': [
        (
            None,
            [
                ('butter', '200 g butter, softened'),
                ('sugar1', '150 g sugar'),
                ('eggs', '4 eggs, separated'),
                ('flour', '220 g self-raising flour'),
                ('milk', '100 ml milk'),
                ('sugar2', '50 g sugar'),
                ('salt', 'a pinch of salt'),
            ],
        )
    ],
    'steps': [
        ('Preheat the oven to 180°C and line a 23 cm tin.', [], []),
        ('Cream the butter and sugar until pale.', ['butter', 'sugar1'], []),  # the first sugar
        ('Beat in the egg yolks one at a time.', ['eggs'], [2]),
        ('Fold in the flour, alternating with the milk.', ['flour', 'milk'], [3]),
        (
            # Starts something new; the eggs again (their whites: split), the sugar no earlier step used.
            'In a clean bowl, whisk the egg whites with the salt to soft peaks, then add the sugar a spoonful at '
            'a time and whisk to stiff peaks.',
            ['eggs', 'salt', 'sugar2'],
            [],
        ),
        ('Fold the meringue into the batter in three additions.', [], [4, 5]),  # both parts unused
        ('Pour into the tin and bake for 35 minutes.', [], [1, 6]),  # the tin and oven step 1 set up
    ],
}
BROWNIES = {
    'groups': [
        (
            None,
            [
                ('butter', '250 g unsalted butter'),
                ('choc', '200 g dark chocolate, chopped'),
                ('sugar', '300 g caster sugar'),
                ('eggs', '4 eggs'),
                ('flour', '100 g plain flour'),
                ('cocoa', '40 g cocoa powder'),
                ('walnuts', '100 g walnuts, chopped'),
            ],
        )
    ],
    'steps': [
        ('Heat the oven to 170°C. Grease a 20 cm square tin with a little of the butter.', ['butter'], []),
        ('Melt half the butter with the chocolate over a pan of simmering water.', ['butter', 'choc'], []),
        ('Whisk the sugar and eggs until thick, then pour in the chocolate mixture.', ['sugar', 'eggs'], [2]),
        ('Brown the rest of the butter in a small pan and stir it in.', ['butter'], [3]),
        # "cocoa" does not name "cocoa powder" (text rules)
        ('Sift over the flour and cocoa, and fold in with the walnuts.', ['flour', 'walnuts'], [4]),
        ('Spread in the tin and bake for 25 minutes.', [], [1, 5]),
    ],
}
SPAGHETTI = {
    'groups': [
        (
            None,
            [
                ('oil', '3 tbsp olive oil'),
                ('onion', '1 onion, finely chopped'),
                ('garlic', '2 garlic cloves, crushed'),
                ('tomatoes', '800 g tinned tomatoes'),
                ('salt', '1 tsp salt'),
                ('pasta', '400 g spaghetti'),
                ('basil', 'a handful of basil leaves'),
                ('parmesan', '50 g parmesan, grated'),
            ],
        )
    ],
    'steps': [
        ('Heat the oil in a saucepan and soften the onion for 8 minutes.', ['oil', 'onion'], []),
        (
            # "garlic" does not name "garlic cloves" (text rules)
            'Add the garlic, cook for a minute, then add the tomatoes and half the salt. Simmer for 20 minutes.',
            ['tomatoes', 'salt'],
            [1],
        ),
        (
            'Meanwhile, bring a large pot of water to the boil with the rest of the salt and cook the spaghetti '
            'until al dente.',
            ['salt', 'pasta'],
            [],
        ),
        # "the sauce" names no part: the latest result unused, and the other one; "basil" is not "basil leaves"
        ('Drain the pasta and toss it with the sauce and the basil.', [], [2, 3]),
        ('Serve with the parmesan.', ['parmesan'], [4]),
    ],
}
CHOCOLATE_CAKE_HE = {
    'groups': [
        (
            None,
            [
                ('butter', '200 גרם חמאה'),
                ('sugar1', '1 כוס סוכר'),
                ('eggs', '3 ביצים'),
                ('flour', '1.5 כוסות קמח'),
                ('cocoa', '1/2 כוס קקאו'),
                ('milk', '1 כוס חלב'),
            ],
        ),
        ('ציפוי', [('choc', '100 גרם שוקולד מריר'), ('cream', '1/2 כוס שמנת מתוקה'), ('sugar2', '2 כפות סוכר')]),
    ],
    'steps': [
        ('מחממים תנור ל-180 מעלות.', [], []),
        ('מערבבים את החמאה עם הסוכר עד לקבלת תערובת אחידה.', ['butter', 'sugar1'], []),
        ('מוסיפים את הביצים אחת אחת.', ['eggs'], [2]),
        ('מוסיפים את הקמח והקקאו לסירוגין עם החלב.', ['flour', 'cocoa', 'milk'], [3]),
        ('יוצקים לתבנית ואופים 35 דקות.', [], [1, 4]),  # into the tin, and baked: the oven step 1 heated
        ('בינתיים מכינים ציפוי: ממיסים את השוקולד עם השמנת והסוכר.', ['choc', 'cream', 'sugar2'], []),  # the topping's
        ('יוצקים את הציפוי על העוגה המצוננת.', [], [5, 6]),  # "the topping" names step 6; the cake is left
    ],
}
LAYER_CAKE = {
    'groups': [
        (
            'Sponge',
            [
                ('eggs', '6 eggs'),
                ('sugar1', '180 g caster sugar'),
                ('flour', '180 g plain flour'),
                ('butter1', '50 g butter, melted'),
                ('vanilla1', '1 tsp vanilla extract'),
            ],
        ),
        ('Syrup', [('sugar2', '100 g sugar'), ('water', '100 ml water'), ('lemon', '1 tbsp lemon juice')]),
        (
            'Buttercream',
            [
                ('whites', '4 egg whites'),
                ('sugar3', '200 g sugar'),
                ('butter2', '300 g butter, softened'),
                ('vanilla2', '1 tsp vanilla extract'),
                ('salt', 'a pinch of salt'),
            ],
        ),
        (
            'Ganache',
            [
                ('choc', '150 g dark chocolate'),
                ('cream', '150 ml double cream'),
                ('glucose', '1 tbsp golden syrup'),
                ('raspberries', '200 g raspberries'),
            ],
        ),
    ],
    'steps': [
        ('Heat the oven to 180°C and line two 20 cm tins.', [], []),
        (
            # The sugar of the group its eggs are in; "simmering water" reads as the syrup's water line (text rules).
            'Whisk the eggs and sugar over a pan of simmering water until warm, then whisk off the heat until '
            'tripled in volume.',
            ['eggs', 'sugar1', 'water'],
            [],
        ),
        ('Sift in the flour and fold gently.', ['flour'], [2]),
        (
            # "vanilla" does not name "vanilla extract" (text rules)
            'Mix the melted butter and vanilla with a spoonful of the batter, then fold it back in.',
            ['butter1'],
            [3],
        ),
        ('Divide between the tins and bake for 25 minutes. Cool completely.', [], [1, 4]),
        (
            'For the syrup, boil the sugar and water for 2 minutes, then add the lemon juice and cool.',
            ['sugar2', 'water', 'lemon'],
            [],
        ),
        (
            # The water again (text rules), already used: offered, at low.
            'For the buttercream, whisk the egg whites and sugar over simmering water until the sugar dissolves.',
            ['whites', 'sugar3', 'water'],
            [],
        ),
        ('Whip to stiff peaks, then beat in the butter a piece at a time.', ['butter2'], [7]),  # the unused butter
        ('Beat in the vanilla and salt.', ['salt'], [8]),
        (
            'For the ganache, heat the cream with the golden syrup and pour over the chocolate. Stir until smooth.',
            ['choc', 'cream', 'glucose'],
            [],
        ),
        ('Split each sponge in half and brush with the syrup.', [], [5, 6]),  # two parts named
        ('Layer the sponges with the buttercream and raspberries.', ['raspberries'], [9, 11]),
        ('Cover the cake with the ganache and chill for an hour.', [], [10, 12]),
    ],
}
LOAF = {
    'groups': [
        (
            None,
            [
                ('flour', '500 g strong white flour'),
                ('yeast', '7 g dried yeast'),
                ('salt', '10 g salt'),
                ('water', '320 ml warm water'),
                ('oil', '2 tbsp olive oil'),
            ],
        )
    ],
    'steps': [
        ('Mix the flour, yeast and salt in a large bowl.', ['flour', 'yeast', 'salt'], []),
        # "water" alone never names "warm water": "the water" may be a pan's (text rules)
        ('Add the water and oil and mix to a shaggy dough.', ['oil'], [1]),
        ('Knead for 10 minutes until smooth.', [], [2]),  # carries on, saying nothing
        ('Cover and leave to rise for 1 hour.', [], [3]),
        ('Shape into a loaf, put in a greased tin and prove for 45 minutes.', [], [4]),
        ('Bake at 220°C for 30 minutes.', [], [5]),
    ],
}
SALAD = {
    'groups': [
        (
            None,
            [
                ('lettuce', '1 head of romaine lettuce'),
                ('cucumber', '1 cucumber, sliced'),
                ('parsley', 'a bunch of parsley'),
                ('feta', '100 g feta, crumbled'),
                ('oil', '4 tbsp olive oil'),
                ('lemon', '2 tbsp lemon juice'),
                ('honey', '1 tsp honey'),
                ('saltpep', 'salt and pepper'),
            ],
        )
    ],
    'steps': [
        (
            'Whisk the lemon juice, honey and oil with salt and pepper to taste.',
            ['lemon', 'honey', 'oil', 'saltpep'],
            [],
        ),
        # Where the rules mislead: a cook reads a new part here, but nothing in the words says so, so the step is
        # read as carrying on from step 1; then the dressing is taken to be in step 2's bowl already.
        ('Tear the lettuce into a bowl and add the cucumber and parsley.', ['lettuce', 'cucumber', 'parsley'], [1]),
        ('Toss with the dressing and scatter over the feta.', ['feta'], [2]),
    ],
}
COOKIES = {
    'groups': [
        (
            None,
            [
                ('butter', '125 g butter, softened'),
                ('brown', '100 g brown sugar'),
                ('sugar', '50 g sugar'),
                ('egg1', '1 egg'),
                ('vanilla', '1 tsp vanilla extract'),
                ('flour', '225 g plain flour'),
                ('soda', '1/2 tsp bicarbonate of soda'),
                ('salt', '1/2 tsp salt'),
                ('chips', '150 g chocolate chips'),
                ('demerara', '2 tbsp demerara sugar'),
                ('egg2', '1 egg, beaten, for brushing'),
            ],
        )
    ],
    'steps': [
        ('Beat the butter with both sugars until fluffy.', ['butter', 'brown', 'sugar'], []),  # both: the first two
        ('Beat in the egg and vanilla.', ['egg1'], [1]),  # the first egg; "vanilla" is not "vanilla extract"
        ('In another bowl, whisk the flour, bicarbonate of soda and salt.', ['flour', 'soda', 'salt'], []),
        ('Stir the flour mixture into the butter mixture, then fold in the chocolate chips.', ['chips'], [2, 3]),
        ('Chill the dough for 30 minutes. Heat the oven to 180°C.', [], [4]),  # not only set-up: it carries on
        ('Roll into balls, brush with the egg and sprinkle with the sugar.', ['egg2', 'demerara'], [5]),  # unused
        ('Bake for 12 minutes.', [], [6]),
    ],
}
RECIPES = {
    'sponge': SPONGE,
    'brownies': BROWNIES,
    'spaghetti': SPAGHETTI,
    'chocolate cake (Hebrew)': CHOCOLATE_CAKE_HE,
    'layer cake': LAYER_CAKE,
    'loaf': LOAF,
    'salad': SALAD,
    'cookies': COOKIES,
}


def suggested(recipe: dict) -> tuple[list[str], dict]:
    """The recipe as an import's draft, with its steps' inputs suggested; and each line's key, by index."""
    keys, lines = [], []
    for label, group in recipe['groups']:
        for key, text in group:
            keys.append(key)
            lines.append(draft_line(text, label))
    draft = validate_draft({'lines': lines, 'steps': [{'text': text} for text, _, _ in recipe['steps']]})
    return keys, suggest_step_inputs(draft, [])


def summary(keys: list[str], draft: dict) -> list[tuple[set[str], set[int]]]:
    """Each step's suggestions as (line keys, step numbers from 1); a choice left between lines fails the test."""
    out = []
    for step in draft['steps']:
        lines, steps = set(), set()
        for suggestion in step['suggested_inputs']:
            assert len(suggestion['lines']) <= 1 and len(suggestion['steps']) <= 1, suggestion
            lines |= {keys[i] for i in suggestion['lines']}
            steps |= {i + 1 for i in suggestion['steps']}
        out.append((lines, steps))
    return out


@pytest.mark.parametrize('name', RECIPES)
def test_each_step_is_offered_what_it_uses_by_the_recipes_order(name):
    recipe = RECIPES[name]
    keys, draft = suggested(recipe)
    assert summary(keys, draft) == [(set(lines), set(steps)) for _, lines, steps in recipe['steps']]
    assert validate_draft(draft) == draft
    # Only offered (rule 7): no step uses anything until the cook confirms it.
    assert all(step['input_lines'] == [] and step['input_steps'] == [] for step in draft['steps'])


def reasons(draft: dict, step: int) -> list[tuple[list[int], list[int], str, str | None]]:
    """A step's (numbered from 1) suggestions as (lines, steps, confidence, reason)."""
    return [
        (s['lines'], s['steps'], s['confidence'], s['reason']) for s in draft['steps'][step - 1]['suggested_inputs']
    ]


def test_each_suggestion_says_why_it_was_made():
    _, draft = suggested(SPONGE)
    # Line indexes: butter 0, sugar 1, eggs 2, flour 3, milk 4, sugar 5, salt 6.
    assert reasons(draft, 2) == [([0], [], 'high', 'named'), ([1], [], 'medium', 'first unused sugar')]
    assert reasons(draft, 3) == [([2], [], 'high', 'named'), ([], [1], 'low', 'follows on from step 2')]
    assert reasons(draft, 4) == [
        ([3], [], 'medium', 'named loosely'),
        ([4], [], 'high', 'named'),
        ([], [2], 'low', 'follows on from step 3'),
    ]
    # The eggs again, but their whites: the line is split, not used twice.
    assert reasons(draft, 5) == [
        ([2], [], 'high', 'named'),
        ([6], [], 'high', 'named'),
        ([5], [], 'medium', 'first unused sugar'),
    ]
    # "The meringue" and "the batter" name nothing an earlier step says: the latest result unused, then the other.
    assert reasons(draft, 6) == [
        ([], [4], 'low', 'follows on from step 5'),
        ([], [3], 'low', 'the latest part not used yet'),
    ]
    assert reasons(draft, 7) == [
        ([], [5], 'low', 'follows on from step 6'),
        ([], [0], 'low', 'set up in step 1'),
    ]


def test_a_named_part_links_to_its_latest_step_and_the_last_step_takes_what_is_left():
    _, draft = suggested(LAYER_CAKE)
    # "the syrup" and "each sponge" name the Syrup and Sponge groups' parts: their latest steps, 6 and 5.
    assert reasons(draft, 11) == [([], [4], 'medium', 'named'), ([], [5], 'medium', 'named')]
    # "the ganache" names step 10; "the cake" names nothing, so it is the latest other part not used yet.
    assert reasons(draft, 13) == [([], [9], 'medium', 'named'), ([], [11], 'low', 'the latest part not used yet')]
    _, draft = suggested(CHOCOLATE_CAKE_HE)
    # The last step: "the topping" (הציפוי, step 6) named, and the cake of step 5, which no step has used.
    assert reasons(draft, 7) == [([], [5], 'medium', 'named'), ([], [4], 'low', 'the last step takes what is left')]


def test_the_mixture_named_by_an_ingredient_links_to_the_step_that_used_it():
    _, draft = suggested(COOKIES)
    # "the flour mixture" is step 3's (the flour); "the butter mixture" step 1's, carried on by step 2.
    assert [s for s in reasons(draft, 4) if s[1]] == [([], [2], 'medium', 'named'), ([], [1], 'medium', 'named')]
    assert [s['mention'] for s in draft['steps'][3]['suggested_inputs'] if s['steps']] == [
        'flour mixture',
        'butter mixture',
    ]


def test_a_line_used_whole_and_named_again_is_offered_at_low():
    lines = [draft_line('100 g sugar', None), draft_line('2 eggs', None)]
    draft = validate_draft(
        {
            'lines': lines,
            'steps': [
                {'text': 'Whisk the eggs with the sugar.'},
                {'text': 'Fold in the sugar.'},  # one sugar only, used whole in step 1
                {'text': 'Beat the rest of the eggs.'},  # "the rest": a split, as the cook wrote it
            ],
        }
    )
    draft = suggest_step_inputs(draft, [])
    assert reasons(draft, 2)[0] == ([0], [], 'low', 'already used in step 1')
    assert reasons(draft, 3)[0] == ([1], [], 'high', 'named')


def test_a_choice_whose_lines_are_all_used_already_is_left_to_the_cook():
    lines = [draft_line('100 g brown sugar', None), draft_line('50 g caster sugar', None)]
    draft = validate_draft(
        {
            'lines': lines,
            'steps': [
                {'text': 'Mix the brown sugar and caster sugar.'},
                {'text': 'Sprinkle with the sugar.'},
            ],
        }
    )
    draft = suggest_step_inputs(draft, [])
    assert reasons(draft, 2)[0] == ([0, 1], [], 'low', 'each one is used already')


def test_a_set_up_step_feeds_the_step_that_fills_or_bakes_and_never_one_over_a_pan_of_water():
    _, draft = suggested(LAYER_CAKE)
    # Step 2 whisks "over a pan of simmering water": not the tins step 1 lined. Step 5 fills them and bakes.
    assert all(s['steps'] != [0] for s in draft['steps'][1]['suggested_inputs'])
    assert ([], [0], 'low', 'set up in step 1') in reasons(draft, 5)


def test_a_step_that_starts_something_new_takes_no_earlier_step():
    _, draft = suggested(SPAGHETTI)
    assert [s for s in draft['steps'][2]['suggested_inputs'] if s['steps']] == []  # "Meanwhile, …"
    _, draft = suggested(COOKIES)
    assert [s for s in draft['steps'][2]['suggested_inputs'] if s['steps']] == []  # "In another bowl, …"


def test_every_step_but_the_last_is_offered_to_exactly_one_later_step():
    for name, recipe in RECIPES.items():
        _, draft = suggested(recipe)
        used = [i for step in draft['steps'] for s in step['suggested_inputs'] for i in s['steps']]
        assert sorted(used) == list(range(len(draft['steps']) - 1)), name


def test_a_choice_settles_on_a_line_the_step_does_not_take_already():
    lines = [draft_line('100 g brown sugar', None), draft_line('50 g sugar', None)]
    draft = validate_draft({'lines': lines, 'steps': [{'text': 'Add the brown sugar, then the other sugar.'}]})
    draft = suggest_step_inputs(draft, [])
    # "brown sugar" names line 0; "sugar" beside it is the one the step has not taken: line 1.
    assert [s['lines'] for s in draft['steps'][0]['suggested_inputs']] == [[0], [1]]


def steps_of(lines: list[tuple[str | None, str]], texts: list[str]) -> dict:
    """An invented draft of these (group, line)s and steps, its inputs suggested."""
    draft = validate_draft(
        {'lines': [draft_line(text, label) for label, text in lines], 'steps': [{'text': t} for t in texts]}
    )
    return suggest_step_inputs(draft, [])


def test_a_first_step_that_makes_something_is_no_set_up_step():
    # "Prepare the dough" names lines: it makes the dough, it does not get an oven or a tin ready.
    draft = steps_of(
        [(None, '300 g flour'), (None, '200 ml water')],
        [
            'Prepare the dough: mix the flour with the water.',
            'Knead for 10 minutes.',
            'Shape into a loaf and bake for 30 minutes.',
        ],
    )
    assert [s for s in reasons(draft, 2) if s[1]] == [([], [0], 'low', 'follows on from step 1')]
    assert [s for s in reasons(draft, 3) if s[1]] == [([], [1], 'low', 'follows on from step 2')]


@pytest.mark.parametrize(
    'first',
    [
        'Oil a baking tray.',  # a tin word: it gets the tray ready
        'Line a 20 cm tin with baking paper.',
        'Preheat the oven to 200°C.',
    ],
)
def test_a_step_that_only_gets_the_oven_or_a_tin_ready_is_set_up(first):
    draft = steps_of(
        [(None, '300 g flour'), (None, '200 ml water')],
        [first, 'Mix the flour with the water.', 'Spread on the tray and bake for 20 minutes.'],
    )
    assert [s for s in reasons(draft, 2) if s[1]] == []  # nothing to carry on from: step 1 is set-up
    assert [s for s in reasons(draft, 3) if s[1]] == [
        ([], [1], 'low', 'follows on from step 2'),
        ([], [0], 'low', 'set up in step 1'),
    ]


def test_for_the_best_results_starts_nothing_new():
    # "For the best results" names no group and nothing made: the step carries on, and as the last takes what is left.
    draft = steps_of(
        [(None, '200 g flour'), (None, '100 g butter')],
        ['Rub the butter into the flour.', 'Bake for 20 minutes.', 'For the best results, cool completely.'],
    )
    assert [s for s in reasons(draft, 3) if s[1]] == [([], [1], 'low', 'follows on from step 2')]


def test_for_a_group_or_a_made_thing_starts_something_new():
    draft = steps_of(
        [(None, '200 g flour'), (None, '100 g butter'), ('For the glaze', '100 g icing sugar')],
        [
            'Rub the butter into the flour and bake for 20 minutes.',
            'For the glaze, mix the icing sugar with a little water.',
            'For the sauce, warm the cream.',  # a made thing, though no group says so
            'Drizzle the glaze and the sauce over the cake.',
        ],
    )
    assert [s for s in reasons(draft, 2) if s[1]] == []
    assert [s for s in reasons(draft, 3) if s[1]] == []


def test_a_step_using_only_another_groups_lines_starts_a_new_part():
    # The cake step follows the syrup step in the list, but uses none of its group's lines and names no part of it:
    # it starts the cake, and "brush with the syrup" links the syrup by name.
    draft = steps_of(
        [('Syrup', '100 g sugar'), ('Syrup', '100 ml water'), (None, '200 g flour'), (None, '3 eggs')],
        [
            'Boil the sugar and water for 2 minutes.',
            'Whisk the eggs and fold in the flour.',
            'Bake for 25 minutes.',
            'Brush the cake with the syrup.',
        ],
    )
    assert [s for s in reasons(draft, 2) if s[1]] == []
    assert [s for s in reasons(draft, 3) if s[1]] == [([], [1], 'low', 'follows on from step 2')]
    assert [s for s in reasons(draft, 4) if s[1]] == [
        ([], [0], 'medium', 'named'),
        ([], [2], 'low', 'the latest part not used yet'),  # "the cake": no group names it
    ]
