"""Which steps a cook should check once a recipe is scaled (#381): those that say a time, a heat or an amount.

Every sentence is invented. What each should give is read off the sentence, not off the code.
"""

import time

import pytest

from recipeasy.domain.recipe import Step
from recipeasy.domain.step_checks import says_time_heat_or_amount


def said(text: str, **fields) -> bool:
    return says_time_heat_or_amount(Step(id='s', position=0, text=text, **fields))


@pytest.mark.parametrize(
    'text',
    [
        # Times
        'Bake for 30 minutes.',
        'Simmer 10-12 min.',
        'Rest for twenty minutes.',
        'Chill overnight.',
        'Leave to prove for an hour.',
        'Knead for a few minutes.',
        'Whisk for thirty seconds.',
        'Soak until the next morning.',
        'Mature in the fridge for a week.',
        'Rest half an hour.',
        'Leave in half an hour to cool.',
        # Temperatures
        'Heat the oven to 180°C.',
        'Heat the oven to gas mark four.',
        'Melt over medium-high heat.',
        'Cook on low until soft.',
        'Bake in a hot oven until golden.',
        'Bring the butter to room temperature.',
        # Amounts, sizes and counts
        'Reserve 120 g of the sugar.',
        'Stir in ½ cup of the milk.',
        'Stir in 1⁄2 the milk.',
        'Loosen with a tablespoon of water.',
        'Add a generous pinch of salt.',
        'Add a splash of milk.',
        'Add a handful of basil.',
        'Fold in a third of the whites.',
        'Fold in half the flour.',
        'Add another egg white.',
        'Beat in an egg.',
        'Divide between two tins.',
        'Add a few drops of vanilla.',
        'Add a couple of bay leaves.',
        'Stir in a tin of tomatoes.',
        'Add a pound of butter.',
        'Roll out an inch thick.',
        'Line a 23 cm tin.',
        'Use ٣ eggs.',  # an Arabic-Indic digit
        'Add the eggs one at a time, beating for a minute after each.',
        'Add the mix from step 1 and 200 ml of water.',
        'After step 1 1/2 cup of milk goes in.',
        'At step 1.5 cups of milk go in.',
        # Hebrew: words, with the letters that join on, and marks
        'אופים 30 דקות.',
        'מתפיחים חצי שעה.',
        'אופים כשעה.',
        'מניחים למשך הלילה.',
        'מצננים שעתיים.',
        'מקררים יומיים במקרר.',
        'לשים כמה דקות.',
        'מוסיפים שתי ביצים.',
        'מוסיפים שלושה חלמונים.',
        'מוסיפים כוס חלב.',
        'מוסיפים כפית וחצי סוכר.',
        'מוסיפים קורט מלח.',
        'מוסיפים ביצה.',
        'מוסיפים חופן אגוזים.',
        'מוסיפים שליש מהקמח.',
        'מבשלים על אש נמוכה.',
        'מבשלים על להבה בינונית.',
        'אופים בחום גבוה.',
        'מביאים לטמפרטורת החדר.',
        'מוֹסִיפִים כּוֹס חָלָב.',  # with vowel points
        'שמים 2 פרוסות דקות.',
        # Read in no language this knows: nothing says it is clear of them
        'Варить до готовности.',
        # The French and German words for the commonest times
        'Laisser reposer une nuit.',
        'Über Nacht ruhen lassen.',
    ],
)
def test_a_step_that_says_a_time_a_heat_or_an_amount_is_to_check(text):
    assert said(text) is True


@pytest.mark.parametrize(
    'text',
    [
        'Shape into balls.',
        'Cream the butter and sugar.',
        'Bake until golden.',
        'Beat in the eggs.',
        'Beat in the eggs, one at a time.',
        'Turn them over one by one.',
        'Stir with a wooden spoon.',
        'Cut in half, then stack.',
        'Slice the cake in half horizontally.',
        'Sandwich the pound cakes with jam.',
        'Pound the garlic to a paste.',
        'Pinch the edges to seal.',
        'Quarter the lemons.',
        'Pour the mixture from step 2 over the base.',
        'Rotate halfway through.',
        'Whisk on high speed until pale.',
        'Spread the second layer over the first.',
        'Mix in the bowl of a stand mixer.',
        'Use a stick blender to smooth the soup.',
        'Sauté the crème fraîche mix.',
        'Someone should weigh the tenderloin.',  # "one" and "ten" inside other words
        'מערבבים את הקמח והסוכר.',
        'אופים עד להזהבה.',
        'מוסיפים את הביצים אחת אחת.',
        'מאחדים את התערובות ולשים.',
        'יש לאחד את התערובות.',
        'הופכים לצד השני.',
        'חותכים לפרוסות דקות.',
        'מערבבים עם כף עץ.',
        'טורפים את הביצה.',
        'מפזרים סוכר חום.',
        'מחלקים לכל אחד מהאורחים.',
        'חוזרים על שלב 2.',
    ],
)
def test_a_step_that_says_none_of_them_is_not(text):
    assert said(text) is False


def test_a_time_or_a_temperature_in_the_steps_own_fields_counts():
    # It shows beside the step, unscaled, whether or not the text says it too.
    assert said('Bake until golden.', duration_s=1500) is True
    assert said('Heat the oven.', temperature=180, temperature_unit='C') is True


@pytest.mark.parametrize('piece', ['a ', 'one ', 'step ', 'half ', 'אחת ', 'מ', 'a' * 50 + ' ', 'medium-', 'in half '])
def test_a_hostile_text_is_read_in_bounded_time(piece):
    text = piece * (10_000 // len(piece))
    start = time.perf_counter()
    said(text)
    assert time.perf_counter() - start < 0.5
