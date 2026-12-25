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
        # Nor in English or Hebrew: the words for a time are not known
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


@pytest.mark.parametrize(
    'text',
    """
Beat in both eggs.
Grease both tins.
Pour in twice the water.
Use double the sugar.
Triple the syrup.
Add a pair of yolks.
Fold in a quarter the flour.
Add a fifth of the stock.
Add an eighth of the syrup.
Whisk in the first third of the milk.
Bake until three fifths of the liquid has gone.
Add a spoon of honey.
Add a heaped spoon of cocoa.
Finish with a drizzle of oil.
Add a squeeze of lemon.
Top with a dollop of yoghurt.
Add a sachet of yeast.
Beat in a very large egg.
Beat in an extra yolk.
Add a good slug of rum.
Add a small knob of ginger.
Add a mugful of rice.
Add a carton of cream.
Add slices of lemon.
Add a dessertspoon of vinegar.
Add a little milk.
Add some milk.
Add a bit of salt.
Add more flour if it sticks.
Add plenty of pepper.
Pour in just enough water to cover the beans.
Use the same amount of sugar.
Combine equal parts oil and vinegar.
Cook over low until soft.
Fry over medium, stirring.
Fry on medium-high until crisp.
Reduce the heat and stir.
Turn the heat down.
Lower heat and cover.
Keep it over a very low heat.
Cook it low and slow.
Bake at a high temp.
Toast in a very hot, dry pan.
Turn down the flame.
Microwave on full power until soft.
Leave until tomorrow.
Mature for a fortnight.
Leave for a while.
Rest it for a moment.
Blitz for a second.
Soak from the evening before.
Leave until noon.
Eat it by Sunday.
Cook on step 6.
Set the induction to step 4.
Turn the hob to step 3 and stir.
Roll out to a finger's width, about a centimetre.
אופים בחום נמוך.
מבשלים על חום נמוך.
אופים בתנור נמוך.
אופים בתנור חם מאוד.
מבשלים על אש הכי נמוכה.
מבשלים על אש מאוד נמוכה.
מבשלים על האש הגבוהה.
מבשלים על הלהבה הנמוכה.
מנמיכים את האש.
מגבירים את הלהבה.
מבשלים על נמוך.
צולים במחבת לוהטת.
מביאים לטמפ' החדר.
מביאים לטמפ׳ החדר.
צולים כל פרוסה דקה מכל צד.
מטגנים כל רצועה דקה מכל צד.
מקציפים אחרי כל שכבה דקה.
מבשלים דק' ומערבבים.
מניחים עד למחרת.
משרים עד מחר.
מניחים עד הבוקר.
משרים מהערב.
ממתינים רגע.
משאירים למשך שבועיים.
מיישנים שנה.
מוסיפים מחצית הקמח.
מוסיפים מחצית מהקמח.
מוסיפים שישית מהחלב.
מוסיפים עשירית מהחלב.
מוסיפים שתי חמישיות מהחלב.
מוסיפים את ששת הביצים.
מוסיפים את שבעת הביצים.
מוסיפים את שמונת הביצים.
מוסיפים את תשעת הביצים.
מוסיפים את עשרת הביצים.
מוסיפים שתים עשרה ביצים.
מוסיפים את שניהם.
מוסיפים פי שניים מים.
מקפלים פעמיים.
מוסיפים מעט חלב.
מוסיפים קצת חלב.
מוסיפים הרבה פלפל.
מוסיפים עוד קמח.
מוסיפים ביצה נוספת.
מוסיפים ק"ג קמח.
מוסיפים ק״ג קמח.
מוסיפים מ"ל מים.
מוסיפים מ״ל מים.
מרדדים לעובי ס"מ.
מרדדים לעובי ס״מ.
מרדדים לעובי מ"מ.
מרדדים לעובי מ״מ.
מוסיפים גר' מלח.
מוסיפים גר׳ מלח.
מוסיפים כ"ס סוכר.
מוסיפים כפ' סוכר.
מרדדים לעובי מילימטר.
מוסיפים טיפת חלב.
מוסיפים חופני אגוזים.
מוסיפים קמצוצי מלח.
מוסיפים כוסית רום.
מוסיפים ספל אורז.
מוסיפים חבילה של ביסקוויטים.
מוסיפים חבילת חמאה.
מוסיפים שקית אבקת אפייה.
מוסיפים צנצנת ריבה.
מוסיפים קופסת שימורים.
מוסיפים קופסה של תירס.
מוסיפים פחית קולה.
מוסיפים גביע יוגורט.
מוסיפים בקבוק יין.
מוסיפים ענף רוזמרין.
מוסיפים את אותה כמות מים.
מוסיפים מלח על קצה הסכין.
Den Teig ruhen lassen.
Laisser refroidir.
Hornear hasta que esté dorado.
Cuocere fino a doratura.
Assar até dourar.
Faire revenir pour colorer.
Laisser cuire pour réduire.
Mettre le sucre pour finir.
Zet het water op het vuur.
Het deeg laten rusten.
Laat het beslag rusten.
Den Teig rühren.
Mezclar la masa con el agua.
Rosolare la cipolla.
Deixar descansar a massa.
מוסיפים שלשה ביצים.
מוסיפים שמנה כפות.
מניחים על דרגה גבוהה.
מטגנים על להבה וחזקה.
Simmer on med-low.
Fry on hi.
Cook over a small fire.
מניחים בלילה במקרר.
ממתינים עד הלילה.
מניחים הלילה.
Add a can tomatoes.
Add two bay leaves.
Add a stick of butter.
מוסיפים כוס מים.
מוסיפים כפית מלח.
מוסיפים וכוס חלב.
מוסיפים עוד ביצה.
Remove from the heat after 5 minutes.
Return to the heat and simmer 10 min.
Faire cuire pour dorer.
Ajouter du sucre pour la pâte.
Laat het water koken.
Let op de oven.
Doe het in de oven.
Lass den Teig im Ofen.
Tender la masa sobre la mesa.
להוסיף שלש ביצים.
לחלק לשלש.
מוסיפים שמנה ביצים.
מבשלים שלשים דקות.
מוסיפים חמשים גרם.
להוסיף כפליים סוכר.
להכפיל את המתכון.
מכפילים את הכמות.
לבשל על דרגה נמוכה.
מבשלים על דרגה בינונית.
מכוונים לדרגת חום גבוהה.
לטגן בשמן עמוק וחם.
Cook on med.
Fry on med-hi.
Keep it on lo.
Cook on a small fire.
Boil on a big fire.
מניחים הלילה במקרר.
מבשלים בלילה.
מוסיפים עוד קמח.
מוסיפים כף שמן.
מוסיפים חצי כפית מלח.
Return to the heat for 5 minutes.
Return to a low heat.
Warm through over a low flame.
Cook till the thermometer says so, then a while longer.
Add tablespoons of sugar.
Set for an hour or two.
Add the first half.
Add a smidge salt.
Add a good handful spinach.
Add a small tub of cream cheese.
Put a tin of beans in.
Add fifteen olives.
Work in as many nuts as you like.
Reduce by half.
Reduce by a third.
Cook down to a quarter.
Cook on the hottest setting.
Turn up the gas.
Cook at full heat.
Bake in a preheated hot oven.
Wait till Monday.
Rest between ten and fifteen minutes.
Add double cream, twice as much.
Cook the mix on step 5.
Dust with a teaspoon sugar.
מוסיפים חצי מהקמח.
מוסיפים כשליש מהחלב.
על אש נמוכה מאוד מבשלים.
מאדים על אש בינונית.
מוסיפים שתי כפות גדושות.
אופים כשלושת רבעי שעה.
משרים מהלילה.
אופים בטמפרטורה גבוהה.
מוסיפים מעט מים אם צריך.
מוסיפים את חצי הכמות.
מוסיפים כחמישים גרם.
מוסיפים מיליליטר.
מוסיפים כמה טיפות לימון.
מוסיפים חמש-שש כפות.
מכוונים את הכיריים לשלב 4.
אופים בחום של מאתיים מעלות.
מניחים ליממה.
מניחים לילה במקרר.
מבשלים על להבה נמוכה.
מוסיפים שני גביעי שמנת.
מקפלים שלוש פעמים.
מוסיפים קופסאות שימורים.
Cook on a low simmer.
Keep on the lowest setting.
Add a further egg.
Stir in the last of the 2 eggs.
Add a third again as much water.
Leave it for ages.
Prove till doubled, an hour or so.
Refrigerate until the following day.
Refrigerate for up to a day.
Pour in a glass of wine.
Add a tin tomatoes.
Add a clove garlic.
Add a cinnamon stick.
Put three-quarters in the tin.
Cook a minute longer.
Cook slightly longer.
Add half as much again.
Fill the cases two-thirds full.
Fill the tins to the brim, about an inch.
Add a palmful of nuts.
Add a couple spoonfuls.
Add extra flour if sticky.
Add as much water as needed.
Season with a little salt.
Drizzle over a tbsp oil.
Bake in a moderate oven.
Bake at the highest temperature.
Grill under a hot grill.
Cook over gentle heat.
Cook gently on a medium flame.
Leave to stand for ten.
Simmer till tomorrow.
Rest for the night.
Freeze for a month.
Brown over a lively heat.
Bring up the heat.
Stir every so often for an hour.
Add a sprig thyme.
Add a bay leaf.
Mix a spoonful in.
Add all six eggs.
Leave for at least a couple hours.
Dilute with a drop water.
Cook at a simmer for five.
Set the oven on low.
Lower the temperature.
מוסיפים כוס וחצי מים.
מוסיפים רבע כוס שמן.
מוסיפים כוסותיים מים.
מוסיפים שלושת רבעי כוס.
מוסיפים כ-שליש.
מבשלים כשעתיים.
מבשלים כרבע שעה.
מבשלים עוד דקה.
אופים בחום בינוני-גבוה.
אופים בחום של התנור.
מבשלים באש קטנה.
מבשלים על להבה גבוהה מאוד.
מעבירים לאש נמוכה.
מחממים תנור לחום גבוה.
מחממים את התנור לחום בינוני.
מנמיכים את החום.
מגבירים את החום.
משרים לילה שלם.
משרים כל הלילה.
מניחים לשעות אחדות.
מניחים לדקות מספר.
נותנים לזה לעמוד יממה.
מוסיפים שלוש-ארבע כפות.
מוסיפים כפית גדושה.
מוסיפים 3 ביצים.
מוסיפים שן שום כתושה.
מוסיפים שתי שיני שום.
מוסיפים קילו תפוחי אדמה.
מוסיפים חצי ק"ג.
מוסיפים ביצה אחת.
מוסיפים ביצים נוספות.
מוסיפים את שני החלמונים.
מוסיפים כמות כפולה.
מחלקים לשניים.
מחלקים לשתי תבניות.
מחלקים לחצאים.
מרדדים לעלה בעובי חצי סנטימטר.
מוסיפים קורטוב מלח.
מוסיפים קומץ צנוברים.
מוסיפים שלוק מים.
מוסיפים נגיעה של מלח.
מוסיפים כוסותיים.
מצננים בין לילה.
משאירים עד הערב.
מוסיפים עשרים גרם.
מוסיפים את מחצית הבלילה.
מוסיפים חלק מהמים.
מוסיפים כף שמן.
מוסיפים מעט-מעט ולאחר מכן את שאר 2 הביצים.
מערבבים היטב כחמש דקות.
מבשלים כמחצית השעה.
מבשלים כעשר דקות.
מוסיפים כפיים אורז.
צולים על אש גלויה.
מוסיפים כשני שלישים.
אופים בתנור חם.
מטגנים בשמן חם.
מבשלים על אש בינונית־נמוכה.
מבשלים זמן קצר.
Den Backofen vorheizen.
Mezclar bien.
Servir frio.
Mescolare bene.
Mélanger.
Sal og peber.
Roer goed door.
Cook until the timer rings, about a quarter hour.
Rest it briefly for a sec.
Add a jar of olives.
Add an espresso cup of coffee.
Add the juice of half a lemon.
Use a third less salt.
Cook at a lower heat.
Finish on a higher flame.
Keep warm in a low oven.
Leave in a warm place overnight.
Add about a mug of stock.
Add a heaping teaspoon.
Do this a dozen times.
Stretch and fold twice.
Give it a further ten.
Leave to rest all day.
Chill it all afternoon.
Add ample salt, a good few pinches.
Fill each a third full.
Fill each cup.
Add the zest of an orange and a splash rum.
Steam for a quarter of an hour.
Place 5cm apart.
Scoop golf-ball-sized pieces, a spoonful each.
Bake on max.
Use a slow oven.
Preheat to very hot.
Cook on a moderately high heat.
Simmer on the lowest flame.
Add double quantity.
Add a tablespoonful.
Add an ounce.
Add a litre.
Cut into 2cm dice.
בחום הנמוך ביותר מבשלים.
מבשלים על אש ממש קטנה.
מבשלים על האש הנמוכה ביותר.
מניחים בתנור על חום נמוך מאוד.
מוסיפים שני-שליש מהכמות.
מוסיפים תשע ביצים.
מקפיאים לחודש.
מקררים ארבע שעות.
מקררים לפחות שעה.
מקררים לילה.
מבשלים עשר דק'.
אופים כחצי שעה.
אופים כ-40 דק׳.
מוסיפים חמישה תפוחים.
יוצרים שמונה כדורים.
מוסיפים כפות סוכר.
מוסיפים כוסות מים.
מוסיפים שקיק וניל.
מוסיפים אבקת סוכר, כמה כפות.
מוסיפים קצת מים.
מוסיפים עוד קצת.
מוסיפים את רוב החלב.
מוסיפים כמחצית מהתערובת.
פורסים לעובי מ"מ.
מוסיפים חמישים מ״ל.
מחלקים לארבעה.
מחלקים לשישה חלקים.
מחלקים לשלוש.
מחכים עוד יומיים.
מוסיפים שלושה-ארבעה עלים.
מוסיפים ליטר וחצי.
אופים במאה שמונים מעלות.
מנמיכים את הטמפרטורה.
מבשלים בעוצמה בינונית.
מבשלים על להבה קטנה.
מוסיפים את שתי הביצים.
מוסיפים שלושת הביצים.
מוסיפים כל הביצים, שש במספר.
מוסיפים שמינית כפית.
מוסיפים רבעי כוס.
מוסיפים ק'ג.
מוסיפים מ'ל.
Pour in most of the milk.
""".strip().splitlines(),
)
def test_other_wordings_of_a_time_a_heat_or_an_amount_are_to_check(text):
    assert said(text) is True


@pytest.mark.parametrize(
    'text',
    """
Slice and serve.
Warm the jam until it runs.
Serve.
Serve warm.
Serve immediately.
Mix well.
Stir.
Knead dough.
Heat the oil.
Gently heat the milk, then stir.
Remove from the heat.
Take the pan off the heat and stir.
Sear on both sides.
Add the milk a little at a time.
Add the flour bit by bit.
Whisk the double cream.
Melt the chocolate in a double boiler.
Leave to rise until double in size.
Arrange in a single layer.
Mix in a medium bowl.
Tip into a high-sided pan.
Whisk on medium-high speed.
Spread a thin layer of jam over the base.
Return to step 2.
Smooth it with the back of a spoon.
מורידים מהאש ומערבבים.
מכבים את האש.
מוסיפים את הסוכר החום.
אופים עד שחום וזהוב.
מוסיפים את החלב מעט מעט.
פורסים לרצועות דקות.
מוציאים מהתנור ומצננים.
כמעט כל הנוזלים מתאדים.
מגישים.
Blanch.
Poach.
Deglaze.
Knead well.
Garnish.
Rest.
Return everything to the pan.
Bring back to the heat.
Arrange the slices.
Leave to stand.
Line a baking tray.
Line a loaf tin with paper.
Put in a lined tin.
Use a stick blender.
Simmer gently.
Halve and stone the plums.
Do not stir.
Cover and simmer.
Whip the cream.
Fold gently.
Spoon into a tin.
מעבירים את הבלילה לתבנית.
יוצקים מהבלילה לכל שקע.
מוזגים את הרוטב.
מערבבים בכף עץ.
בוחשים בכפית.
מערבבים כל עוד הרוטב חם.
ברגע שמבעבע, מנמיכים.
מוסיפים את הכל בבת אחת.
חוצים לחצי.
מזהיבים משני הצדדים.
מכניסים את הביצים אחת-אחת.
מערבים את החומרים היבשים.
Mix the batter.
Cut in half.
Simmer.
Line a tin.
Do not overmix.
Halve the plums.
Grease and line a tin.
Dice.
Whip.
Serve chilled.
Repeat with the rest.
Return the pan to the heat.
Return to heat.
Remove from the fire.
יוצקים את הבלילה לתבנית.
מערבבים את הבלילה.
מוסיפים לבלילה את הקמח.
מערבבים כל עוד הבצק דביק.
מקציפים בעוד התנור מתחמם.
ברגע שהבצק תופח, מקפלים.
למזוג לכוסות.
מוזגים לתבנית.
לערב את החומרים.
מערבים היטב.
מערבבים בכף.
מערבבים בכפית.
מוסיפים הכל בבת אחת.
מקפלים פעם אחת.
לחתוך לשניים.
חותכים לחצי.
לחצות לשניים.
צולים משני הצדדים.
מזהיבים משני צדי הבצק.
מוסיפים את הביצים אחת-אחת.
מכניסים את הקישואים אחד-אחד.
Whisk the eggs with the sugar.
Remove the pan from the heat and leave to cool.
Slice thinly.
Fold the dough over itself.
Cut the butter into the flour.
Stir until dissolved.
Mash the bananas.
Spoon into the cases.
Pipe the cream onto the cakes.
Heat the butter until foaming.
Decorate with berries.
Strain through a sieve.
Reserve the liquid.
Add salt.
Discard the skin.
מוסיפים מלח.
מערבלים עד לקבלת תערובת חלקה.
ממיסים את החמאה.
מקפלים את הבצק.
מניחים את התבשיל בצד.
מפזרים פרג.
משטחים את הבצק.
מוסיפים את המים בהדרגה.
מקררים במקרר.
מניחים להתקרר.
Mix the dough until smooth.
Strain into a jug.
Drain well.
Season to taste.
Serve with ice cream.
Dust with sugar.
Brush with the egg wash.
Fold in the flour.
Turn out onto a rack.
Peel and chop the onions.
Whisk the egg whites to stiff peaks.
Line the tin with parchment.
Toss to coat.
Bring to the boil.
Simmer until thick.
Cover with a lid.
Drain, then rinse.
Set aside.
Transfer to a plate.
Grease the tin.
Repeat.
Place in tin.
Garnish and enjoy!
Preheat the oven.
Heat oven.
Melt butter.
Cook, stirring.
Combine dry ingredients.
Add vanilla.
Fry onions.
Assemble the cake.
Decorate.
Cream butter, sugar.
Add cheese.
Let cool.
Combine everything.
Prepare the filling.
Sift flour.
Blend until smooth.
Season.
Taste and adjust the seasoning.
Put everything in a large bowl.
Pour the batter into the prepared tin.
Cut into pieces.
Wrap.
Knead.
Mix.
Rinse rice.
Add oil.
Toast nuts.
מקציפים את החלבונים.
מסננים.
מוסיפים מים ומלח לפי הטעם.
לשים לבצק חלק.
מכסים במגבת.
מורחים את הקרם.
מגלגלים לכדורים.
מוציאים מן התנור.
מקשטים ומגישים.
מביאים לרתיחה.
יוצקים לתבנית.
מחממים את התנור.
מפזרים פירורים.
מניחים בצד.
משמנים את התבנית.
מוסיפים את שאר החומרים.
לאחר מכן מוסיפים קמח.
ממשיכים ללוש.
קוצצים את הבצל.
מעבירים לקערה.
מוסיפים את התבלינים.
טועמים ומתקנים תיבול.
מעבירים לצנצנת.
Beat the butter and sugar until fluffy.
Drain the pasta.
Loosen the edges with a knife.
Invert onto a plate.
Dip each biscuit in the glaze.
Roll the dough into a ball.
Flip and cook the other side.
Keep covered.
Scrape down the sides of the bowl.
Bring everything together.
Rub in the butter.
Crimp the edges.
Glaze the buns.
Make a well in the flour.
Press into the base of the tin.
Stir in the chocolate.
Bake until set.
Allow to cool completely.
Trim the beans.
Strain the stock.
Serve at once.
Toss with the dressing.
Sprinkle with parsley.
Leave to cool.
Pat dry.
מערבבים היטב.
טורפים ביצים וסוכר.
מוסיפים קמח בהדרגה.
מגררים את הגבינה.
מקררים היטב.
מצפים בשוקולד.
מניחים על רשת.
אופים עד שקיסם יוצא נקי.
לשים עד לקבלת בצק אחיד.
מרתיחים.
קולפים וחותכים לקוביות.
מתבלים.
מניחים לבצק לתפוח.
מכינים את המילוי.
מורחים חמאה על הנייר.
סוגרים וצובטים.
מסדרים בתבנית.
מגישים חם.
יוצרים גומה בקמח.
מוסיפים וניל ומערבבים.
""".strip().splitlines(),
)
def test_other_wordings_of_none_of_them_are_not(text):
    assert said(text) is False


def test_a_time_or_a_temperature_in_the_steps_own_fields_counts():
    # It shows beside the step, unscaled, whether or not the text says it too.
    assert said('Bake until golden.', duration_s=1500) is True
    assert said('Heat the oven.', temperature=180, temperature_unit='C') is True


@pytest.mark.parametrize(
    'piece',
    [
        'a ',
        'one ',
        'step ',
        'half ',
        'אחת ',
        'מ',
        'a' * 50 + ' ',
        'medium-',
        'in half ',
        'heat ',
        'a b ',
        'a-',
        'the heat ',
    ]
    + ['תנור ', 'על ', 'medium heavy ', "ק'"],
)
def test_a_hostile_text_is_read_in_bounded_time(piece):
    text = piece * (10_000 // len(piece))
    start = time.perf_counter()
    said(text)
    assert time.perf_counter() - start < 0.5
