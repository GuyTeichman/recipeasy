"""Comparing the measures of a text and its translation (#442). Every text is invented; each verdict is a cook's."""

import pytest

from recipeasy.domain.translated_measures import same_measures, same_sizes

GOOD = [
    # As a careful translator writes them.
    ('לאפות 40 דקות ב-180 מעלות', 'Bake for 40 minutes at 180 degrees'),
    ('לאפות 40 דקות ב-180 מעלות', 'Bake at 180°C for 40 minutes'),
    ('מחממים תנור ל-180', 'Preheat the oven to 180°C'),
    ('מחממים תנור ל-180 מעלות צלזיוס', 'Preheat the oven to 180 degrees Celsius'),
    ('אופים 10-15 דקות', 'Bake for 10 to 15 minutes'),
    ('אופים בין 10 ל-15 דקות', 'Bake for between 10 and 15 minutes'),
    ('אופים שעה', 'Bake for an hour'),
    ('אופים כשעה', 'Bake for about 1 hour'),
    ('אופים שעה וחצי', 'Bake for an hour and a half'),
    ('אופים שעה וחצי', 'Bake for 1.5 hours'),
    ('מקררים חצי שעה', 'Chill for half an hour'),
    ('מקררים רבע שעה', 'Chill for a quarter of an hour'),
    ('מקררים שלושת רבעי שעה', 'Chill for three quarters of an hour'),
    ('מקררים כשעתיים', 'Chill for about two hours'),
    ('מקררים שעתיים וחצי', 'Chill for 2½ hours'),
    ('מערבבים שלוש דקות', 'Mix for three minutes'),
    ('אופים עשרים וחמש דקות', 'Bake for twenty-five minutes'),
    ('אופים חמש עשרה דקות', 'Bake for 15 minutes'),
    ('מוסיפים חצי כפית מלח', 'Add half a teaspoon of salt'),
    ('מוסיפים 1/2 כפית מלח', 'Add ½ teaspoon of salt'),
    ('מוסיפים 2 כפות גדושות סוכר', 'Add 2 heaping tablespoons of sugar'),
    ('מוסיפים כוס סוכר', 'Add a cup of sugar'),
    ('מערבבים בכף עץ', 'Mix with a wooden spoon'),
    ('מוסיפים 200 גרם סוכר ו-100 גרם קמח', 'Add 200 g sugar and 100 g flour'),
    ('מוסיפים 250 מ"ל חלב', 'Add 250 ml milk'),
    ('מוסיפים 250 מ״ל חלב', 'Add 250 ml of milk'),
    ('תבנית 24 ס"מ', 'a 24 cm tin'),
    ('תבנית 20 על 30 ס"מ', 'a 20 by 30 cm tin'),
    ('מוסיפים שתי ביצים', 'Add two eggs'),
    ('מוסיפים את הביצים אחת אחת', 'Add the eggs one by one'),
    ('בשלב השני מוסיפים סוכר', 'In the second stage add sugar'),
    ('מקפלים פעמיים', 'Fold twice'),
    ('שוקולד 70%', '70% chocolate'),
    ('שוקולד 70 אחוז', '70% chocolate'),
    ('מערבבים היטב', 'Mix well'),
    ('להוסיף שני חלמונים', 'Add two egg yolks'),
    ('להוסיף שני חלמונים', 'Add 2 egg yolks'),
    ('מוסיפים את שתי הביצים', 'Add both eggs'),
    ('מוסיפים כוס וחצי מים', 'Add a cup and a half of water'),
    ('מוסיפים כפית וחצי מלח', 'Add 1½ teaspoons of salt'),
    ('ממלאים עד שלושת רבעי הגובה', 'Fill three-quarters full'),
    ('ממלאים שלושה רבעים מהתבנית', 'Fill the tin three-quarters full'),
    ('מוסיפים 2 עד 3 ביצים', 'Add 2 to 3 eggs'),
    ('מוסיפים שליש כוס מים', 'Add a third of a cup of water'),
    ('מצננים 20 דק', 'Cool for 20 minutes'),
    ('Mettre au four pendant une demi-heure', 'Bake for half an hour'),
    ('Cuire 40 minutes à 180 degrés', 'Bake for 40 minutes at 180 degrees'),
    ('Laisser reposer une heure', 'Leave to rest for an hour'),
    ('Ajouter deux cuillères à soupe de miel', 'Add two tablespoons of honey'),
    ('Ajouter une tasse de lait', 'Add a cup of milk'),
    ('1 Stunde bei 180 Grad backen', 'Bake for 1 hour at 180 degrees'),
]
BAD = [
    ('מקררים חצי שעה', 'Chill for an hour'),
    ('מקררים שעה', 'Chill for half an hour'),
    ('מקררים שעה', 'Chill'),
    ('מערבבים שלוש דקות', 'Mix for five minutes'),
    ('מערבבים 3 דקות', 'Mix for five minutes'),
    ('לאפות 40 דקות ב-180 מעלות', 'Bake for 40 hours at 180°F'),
    ('לאפות 40 דקות ב-180 מעלות', 'Bake for 40 minutes at 180°F'),
    ('לאפות 40 דקות ב-180 מעלות', 'Bake for 180 minutes at 40 degrees'),
    ('מחממים תנור ל-180', 'Preheat the oven to 180°F'),
    ('מחממים תנור ל-180', 'Preheat the oven to 180°C (350°F)'),
    ('מוסיפים 200 גרם סוכר ו-100 גרם קמח', 'Add 100 g sugar and 200 g flour'),
    ('מוסיפים 200 גרם סוכר', 'Add 200 ml sugar'),
    ('מוסיפים 200 גרם סוכר', 'Add 200 sugar'),
    ('תבנית 24 ס"מ', 'a 24 inch tin'),
    ('תבנית 24 ס"מ', 'a 24" tin'),
    ('מוסיפים שתי ביצים', 'Add three eggs'),
    ('מוסיפים שתי ביצים', 'Add eggs'),
    ('מוסיפים כף סוכר', 'Add a teaspoon of sugar'),
    ('מוסיפים סוכר', 'Add a cup of sugar'),
    ('אופים 10-15 דקות', 'Bake for 10 to 50 minutes'),
    ('אופים 10-15 דקות', 'Bake for 15 minutes'),
    ('מקררים שעתיים וחצי', 'Chill for two hours'),
    ('בשלב השלישי מוסיפים סוכר', 'Add a third of the sugar'),
    ('להוסיף שני חלמונים', 'Add one egg yolk'),
    ('להוסיף שני חלמונים', 'Add an egg yolk'),
    ('להוסיף שני חלמונים', 'Add egg yolks'),
    ('להוסיף את החלמונים', 'Add both egg yolks'),
    ('מוסיפים את שלוש הביצים', 'Add both eggs'),
    ('מוסיפים כוס וחצי מים', 'Add water'),
    ('מוסיפים כוס וחצי מים', 'Add a cup of water'),
    ('מוסיפים כוס סוכר וחצי מהקמח', 'Add a cup and a half of the sugar'),
    ('מיץ מחצי לימון', 'juice of one lemon'),
    ('אופים חמש עשרה דקות', 'Bake for five minutes'),
    ('Laisser reposer une heure', 'Leave to rest for two hours'),
    ('Печь сорок минут', 'Bake for forty minutes'),  # right, but not understood here: not taken
]


@pytest.mark.parametrize(('before', 'after'), GOOD)
def test_a_correct_translation_holds(before, after):
    assert same_measures(before, after)


@pytest.mark.parametrize(('before', 'after'), BAD)
def test_a_changed_measure_does_not(before, after):
    assert not same_measures(before, after)


@pytest.mark.parametrize(
    ('before', 'after', 'same'),
    [
        ('ביצים', 'eggs', True),
        ('ביצים', 'large eggs', False),
        ('ביצים גדולות', 'large eggs', True),
        ('ביצים גדולות', 'medium eggs', False),
        ('ביצים גדולות', 'eggs', False),
        ('gros œufs', 'large eggs', True),
        ('ביצים גדולות', 'extra large eggs', False),
        ('ביצים', 'XL eggs', False),
        ('חמאה חתוכה לקוביות קטנות', 'butter, cut into small cubes', True),
    ],
)
def test_the_sizes_named_must_be_the_original_s(before, after, same):
    assert same_sizes(before, after) is same
