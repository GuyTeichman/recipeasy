"""Step temperatures in the chosen units (#455).

Expected values are worked out by hand: C = (F - 32) / 1.8, F = C x 1.8 + 32. They are rounded to the nearest 5 from
120 °C (248 °F) up where the sentence speaks of an oven, and to the nearest whole degree otherwise. A step is
converted whole or not at all, so a sentence with one number in doubt stays as written.
"""

import time

import pytest

from recipeasy.domain.display import DisplayPreference
from recipeasy.domain.temperatures import show_step, temperature_scale

C_TO_F = [
    # "over", "under" and "from" with no target after them: 82 -> 179.6; 118 -> 244.4; 74 -> 165.2
    ('Heat the custard to 82°C over a low heat.', 'Heat the custard to 180°F over a low heat.'),
    ('Bring the syrup to 118°C over medium heat.', 'Bring the syrup to 244°F over medium heat.'),
    ('Let the core come to 74°C over 2 hours.', 'Let the core come to 165°F over 2 hours.'),
    ('Keep the core at 74°C under foil.', 'Keep the core at 165°F under foil.'),
    # Oven: 180 -> 356 -> 355; 160 -> 320; 200 -> 392 -> 390; 170 -> 338 -> 340
    ('Bake at 180°C.', 'Bake at 355°F.'),
    ('Bake at 180 °C.', 'Bake at 355 °F.'),
    ('Bake at 180C', 'Bake at 355°F'),
    ('bake at 180c for 20 minutes', 'bake at 355°F for 20 minutes'),
    ('Bake at 180 C.', 'Bake at 355 °F.'),
    ('Bake at 180℃.', 'Bake at 355℉.'),
    ('Bake at 180ºC.', 'Bake at 355ºF.'),
    ('Bake at 180 degrees Celsius.', 'Bake at 355 degrees Fahrenheit.'),
    ('Bake at 180 degrees centigrade.', 'Bake at 355 degrees Fahrenheit.'),
    ('Cuire au four à 180 degrés C.', 'Cuire au four à 355 degrés F.'),
    ('180C (160C fan)', '355°F (320°F fan)'),
    ('180°C/160°C fan/gas 4', '355°F/320°F fan/gas 4'),
    ('gas mark 4/180°C', 'gas mark 4/355°F'),
    ('Bake between 170 and 180°C.', 'Bake between 340 and 355°F.'),
    ('Bake at 170-180°C.', 'Bake at 340-355°F.'),
    ('Bake at 170° to 180° C.', 'Bake at 340° to 355° F.'),
    ('אופים ב-180°C כ-20 דקות', 'אופים ב-355°F כ-20 דקות'),
    ('אופים ב־180°C', 'אופים ב־355°F'),
    ('אופים ב180°C', 'אופים ב355°F'),
    ('אופים ב-170 עד 180°C', 'אופים ב-340 עד 355°F'),
    ('Bake 30 min at 180°C, 20 minutes covered.', 'Bake 30 min at 355°F, 20 minutes covered.'),
    ('Rotate the tin 180° and bake at 180°C.', 'Rotate the tin 180° and bake at 355°F.'),
    ('Fold in 2 c flour and bake at 180°C.', 'Fold in 2 c flour and bake at 355°F.'),
    # No oven named, so to the degree: 170 -> 338; 180 -> 356; 200 -> 392
    ('Cuire à 180 °C.', 'Cuire à 356 °F.'),
    ('Cuire entre 170 et 180 °C', 'Cuire entre 338 et 356 °F'),
    ('Cuire de 170 à 180 °C', 'Cuire de 338 à 356 °F'),
    ('Reduce from 200 to 180°C.', 'Reduce from 392 to 356°F.'),
    ('Step 1. 180°C for 45 min.', 'Step 1. 356°F for 45 min.'),
    # 38 -> 100.4; 4 -> 39.2; -18 -> -0.4 -> 0; -20 -> -4; 37.5 -> 99.5 -> 100; 100 -> 212; 118 -> 244.4
    ('Warm the milk to 38°C.', 'Warm the milk to 100°F.'),
    ('Chill to 0-4°C.', 'Chill to 32-39°F.'),
    ('Freeze at -18°C.', 'Freeze at 0°F.'),
    ('Freeze at −20 °C.', 'Freeze at −4 °F.'),
    ('Freeze at minus 20 °C.', 'Freeze at minus 4 °F.'),
    ('Freeze at -20 to -18°C.', 'Freeze at -4 to 0°F.'),
    ('Keep it in the freezer (-18°C).', 'Keep it in the freezer (0°F).'),
    ('Prove at 37,5 °C.', 'Prove at 100 °F.'),
    ('Boil at 100°C.', 'Boil at 212°F.'),
    ('Boil the syrup to 118°C.', 'Boil the syrup to 244°F.'),
    ('Cook to 60C, then rest.', 'Cook to 140°F, then rest.'),
    ('Freeze to -18C.', 'Freeze to 0°F.'),
    ('Simmer between 60C and 100C.', 'Simmer between 140°F and 212°F.'),
    ('Simmer at 95-100C.', 'Simmer at 203-212°F.'),
    # 149 -> 300.2; 154 -> 309.2; 115 -> 239; 121 -> 249.8
    ('Boil the syrup to 149-154°C.', 'Boil the syrup to 300-309°F.'),
    ('Heat to 115–121°C.', 'Heat to 239–250°F.'),
    # 176 -> 348.8, 177 -> 350.6: both 350 to the nearest 5, so whole degrees keep it a range.
    ('Bake at 176-177°C.', 'Bake at 349-351°F.'),
    # Written for the review. 230 -> 446; 95 -> 203; 150 -> 302; 240 -> 464; 27 -> 80.6; 31 -> 87.8; 220 -> 428
    ('Preheat the oven to 230°C.', 'Preheat the oven to 445°F.'),
    ('Rinse the rice, then simmer at 95°C.', 'Rinse the rice, then simmer at 203°F.'),
    ('Freeze at -18°C for 120 minutes.', 'Freeze at 0°F for 120 minutes.'),
    ('Chill to 4°C.', 'Chill to 39°F.'),
    ('Bake at 150°C for 90 to 100 minutes.', 'Bake at 300°F for 90 to 100 minutes.'),
    ('Grill at 240°C.', 'Grill at 465°F.'),
    ('Temper: cool to 27°C, then warm to 31°C.', 'Temper: cool to 81°F, then warm to 88°F.'),
    ('Caramelise the sugar to 170°C.', 'Caramelise the sugar to 338°F.'),
    ('מחממים תנור ל-200°C', 'מחממים תנור ל-390°F'),
    ('Im Ofen bei 180 °C backen.', 'Im Ofen bei 355 °F backen.'),
    ('Bake at 160c for 1 hour.', 'Bake at 320°F for 1 hour.'),
    ('Put it in a 220°C oven.', 'Put it in a 430°F oven.'),
    # 80 -> 176
    ('Simmer between 60°C and 80°C.', 'Simmer between 140°F and 176°F.'),
    # From the second review. 220 -> 428 -> 430; 95 -> 203
    ('Bake the cake 180°C.', 'Bake the cake 355°F.'),
    ('Bake for 20 min @ 180°C.', 'Bake for 20 min @ 355°F.'),
    ('Oven temp = 180°C', 'Oven temp = 355°F'),
    ('Turn the oven up to 220C.', 'Turn the oven up to 430°F.'),
    ('180°C (fan-forced 160°C)', '355°F (fan-forced 320°F)'),
    ('Bake until the centre is 95°C.', 'Bake until the centre is 203°F.'),
    # A sentence with both scales, of two temperatures: only the other one changes. 70 -> 158
    ('Hold at 70°C, cook to 165°F.', 'Hold at 158°F, cook to 165°F.'),
]

F_TO_C = [
    # 350 -> 176.7 -> 175; 325 -> 162.8 -> 165; 375 -> 190.6 -> 190; 400 -> 204.4 -> 205; 425 -> 218.3 -> 220
    ('Bake at 350°F.', 'Bake at 175°C.'),
    ('Bake at 350F.', 'Bake at 175°C.'),
    ('Bake at 350 degrees Fahrenheit.', 'Bake at 175 degrees Celsius.'),
    ('Bake at 350 degrees F.', 'Bake at 175 degrees C.'),
    ('Bake at 350 deg. F', 'Bake at 175 deg. C'),
    ('Bake at 350℉.', 'Bake at 175℃.'),
    ('Bake at 325-350°F.', 'Bake at 165-175°C.'),
    ('Bake at 325 to 350°F.', 'Bake at 165 to 175°C.'),
    ('Bake at 325°F to 350°F.', 'Bake at 165°C to 175°C.'),
    ('Dust with sugar and bake at 350°F.', 'Dust with sugar and bake at 175°C.'),
    # No oven named: 425 -> 218; 375 -> 191
    ('Start at 425°F, then lower to 375°F.', 'Start at 218°C, then lower to 191°C.'),
    # 90 -> 32.2; 110 -> 43.3; 105 -> 40.6; 165 -> 73.9; 240 -> 115.6; 0 -> -17.8
    ('Prove at 90F.', 'Prove at 32°C.'),
    ('Dissolve the yeast in water at 105-110°F.', 'Dissolve the yeast in water at 41-43°C.'),
    ('Dissolve the yeast in warm water (110°F).', 'Dissolve the yeast in warm water (43°C).'),
    ('Cook to 165°F inside.', 'Cook to 74°C inside.'),
    ('Cook the sugar to 240°F.', 'Cook the sugar to 116°C.'),
    ('Freeze at 0°F.', 'Freeze at −18°C.'),
    # From the review: 290 -> 143.3; 255 -> 123.9; 245 -> 118.3; 305 -> 151.7; 260 -> 126.7; 295 -> 146.1
    (
        'Boil the sugar to 290°F, then pour onto a baking sheet.',
        'Boil the sugar to 143°C, then pour onto a baking sheet.',
    ),
    (
        'Take it to the hard ball stage, 255°F, on a baking tray.',
        'Take it to the hard ball stage, 124°C, on a baking tray.',
    ),
    ('Heat to firm ball (245°F), then add the baking soda.', 'Heat to firm ball (118°C), then add the baking soda.'),
    ('Cook to hard crack, 305°F.', 'Cook to hard crack, 152°C.'),
    ('Heat the honey to 260°F.', 'Heat the honey to 127°C.'),
    ('Heat the syrup to 295°F.', 'Heat the syrup to 146°C.'),
    ('Heat the caramel to 290°F.', 'Heat the caramel to 143°C.'),
    ('Heat the brittle to 295°F.', 'Heat the brittle to 146°C.'),
    ('Heat it to 290°F, stirring.', 'Heat it to 143°C, stirring.'),
    # Written for the review. 360 -> 182.2; 70 -> 21.1; 40 -> 4.4; 160 -> 71.1; 300 -> 148.9; 250 -> 121.1;
    # 265 -> 129.4; 180 -> 82.2; 205 -> 96.1
    ('Preheat the oven to 400°F.', 'Preheat the oven to 205°C.'),
    (
        'Roast at 425°F for 25 minutes, then at 350°F for 1 hour.',
        'Roast at 220°C for 25 minutes, then at 175°C for 1 hour.',
    ),
    ('Fry the fritters at 360°F.', 'Fry the fritters at 182°C.'),
    ('Cool to 70°F before glazing.', 'Cool to 21°C before glazing.'),
    ('Keep the butter at 40°F until you need it.', 'Keep the butter at 4°C until you need it.'),
    ('Heat the honey to 160°F.', 'Heat the honey to 71°C.'),
    (
        'Cook the toffee to 300°F, then pour it on a baking tray.',
        'Cook the toffee to 149°C, then pour it on a baking tray.',
    ),
    ('Boil to the hard ball stage, 250 to 265°F.', 'Boil to the hard ball stage, 121 to 129°C.'),
    ('Cook the brittle to 295°F.', 'Cook the brittle to 146°C.'),
    ('Hold the custard below 180°F.', 'Hold the custard below 82°C.'),
    ('Bake at 375°F until the centre reads 205°F.', 'Bake at 190°C until the centre reads 96°C.'),
    ('Melt in a Dutch oven and heat the oil to 350°F.', 'Melt in a Dutch oven and heat the oil to 177°C.'),
    ('Dust with 120 g sugar and bake at 325°F.', 'Dust with 120 g sugar and bake at 165°C.'),
    ('Hold at 70°C, cook to 165°F.', 'Hold at 70°C, cook to 74°C.'),
    # From the second review. 165 -> 73.9; 356 -> 180; 350 -> 176.7; 325 -> 162.8; 300 -> 148.9; 290 -> 143.3
    ('Cook until the internal temperature is 165°F.', 'Cook until the internal temperature is 74°C.'),
    ('Cook until the chicken is 165°F.', 'Cook until the chicken is 74°C.'),
    ('The meat should be 165°F.', 'The meat should be 74°C.'),
    ('Set 356°F.', 'Set 180°C.'),
    ('Bake in a 9x13 pan at 350°F.', 'Bake in a 9x13 pan at 175°C.'),
    ('Reduce heat 350°F.', 'Reduce heat 177°C.'),
    ('Drizzle with honey and bake at 350°F.', 'Drizzle with honey and bake at 175°C.'),
    ('Bake at 325°F, then brush with syrup.', 'Bake at 165°C, then brush with syrup.'),
    ('Preheat the oven and boil the syrup to 300°F.', 'Preheat the oven and boil the syrup to 149°C.'),
    ('Preheat the oven, then cook the sugar to 290°F.', 'Preheat the oven, then cook the sugar to 143°C.'),
]

AS_WRITTEN = [
    # How far from a target, not a level.
    'Take the roast out when the internal temperature is 5°C under your target, then rest.',
    'Take the beef out when the internal temperature is 5°C from your target.',
    'Roast at 200°C until the internal temperature is 5°C under the target.',
    'Remove from the oven when the core is 5-8°C away from the target temperature.',
    'Pull the meat when it is 5°C from done and let it rest.',
    'Stop when the internal temperature is 3°C over the final temperature.',
    'Stop when the internal temperature is 5°C under the temperature you want.',
    'Stop when the internal temperature is 5°C under 63°C.',
    'Chill to 5°C under room temperature.',
    # Both scales given: the source's own numbers.
    'Bake at 350°F (175°C).',
    'Bake at 180 C/350 F.',
    '180C (160C fan)/350F/gas 4',
    '180°C, 160°C fan, 350°F',
    'Heat the oven to 350°F. That is 180°C.',
    '350°F (175-180°C)',
    '180/350°F, 175°C',
    'Warm to 40C, or 104F.',
    # No scale, or one that cannot be told from the numbers beside it.
    'Bake at 175 degrees.',
    'Bake at 175°.',
    'אופים ב-180 מעלות',
    'Bake at gas mark 4.',
    'Bake at 180/350°F.',
    'Bake at 160/350°F.',
    'Bake at 180 or 350°F.',
    '180 degrees (350°F)',
    '180 מעלות (350°F)',
    '180°C (fan 160)',
    '180°C (160 fan)',
    '160 fan, 180°C',
    '350°F to 375',
    '350°F or 180',
    'Bake at 170, 175 or 180°C.',
    'Von 170 auf 180 °C',
    'Heat for 20 to 180°C.',
    'Bake at 180°C, then lower to 160 for 20 minutes.',
    'Bake at 180°C, then lower the oven to 160 degrees.',
    # From the review: a number left over that may be a temperature.
    'Bake at 180°C (or 160 in a fan oven).',
    'Bake at 180°C (use 160 if fan).',
    'Bake at 180°C (in a fan oven: 160).',
    'Bake at 180°C, with 160 for fan ovens.',
    'Bei 200 °C backen (Umluft 180).',
    'Cuire au four à 180 °C (chaleur tournante 160).',
    'אופים ב-180°C (טורבו 160)',
    'Bake at 200°C top, 180 bottom.',
    'Bake at 350°F for metal pans, 325 for glass.',
    'Roast at 400°F for 15 min and 350 for 30 min.',
    'Bake at 350°F—do not exceed 375.',
    'Roast at 350°F until it reads 200.',
    # Cups, and other numbers that are no temperature.
    'Add 2 c flour.',
    'Add 2 C milk and 40 f.',
    'Add 10C flour.',
    'Add up to 12C water.',
    'Add 10C flour and bake at 180C.',
    'Add 100 g sugar.',
    'Mix 100 c rice, 120 c water.',
    '100 c rice, 120 c water',
    'Use 120 C oil.',
    'Rotate 180 degrees.',
    'Heat to 1,000°F.',
    'Heat to 1.350°F.',
    'Heat to 37½°C.',
    'Heat to 9000°C.',
    'Model X180C',
    # Differences.
    'Lower the oven by 10 °C.',
    'Lower the oven by about 10 to 20°C.',
    'Turn the oven down 25°F.',
    'Reduce the temperature 20°C.',
    'Set the oven 20°C lower for fan.',
    'Take it out 5°F below the target.',
    'Set it 10 degrees lower.',
    'Keep within 5 °F of it.',
    'It varies ±5°C.',
    'It varies +5°C.',
    'It rises 1°C per minute.',
    'Every 10°C counts.',
    'Baisser le four de 20 °C.',
    'להנמיך ב-10°C',
    'Bake at 180°C (20°C lower for fan).',
    # From the review: more of them.
    'Cook to 155°F; it will rise 10°F as it rests.',
    'Bake at 350°F, minus 25°F for convection.',
    'Resting adds 5-10°F.',
    'It will gain 5°F.',
    'Ovens vary up to 25°F.',
    'Take it out 10°F early.',
    'Expect a difference of 10°F.',
    'Let it cool 20°F.',
    'Subtract 20°C for a fan oven.',
    'Add 20°C without a fan.',
    'Take off 20°C for a fan oven.',
    'Deduct 20°C for a fan oven.',
    'Bake at 180°C minus 20°C for a fan.',
    'It cools down 10°C.',
    'Ajouter 20 °C.',
    'Mit Umluft 20 °C weniger.',
    'Der Ofen sollte 10°C kühler sein.',
    'להוסיף 20°C',
    'פחות 20°C',
    'להנמיך ב־20°C',
    'Reduce the temperature by 75°F.',
    'Reduce the oven temperature up to 75°F.',
    # Written for the review.
    'Bake at 350°F; the crust gains 15°F after that.',
    'Bake at 350°F. Glass dishes want 325.',
    'Fan ovens run 20°C hot.',
    'The centre climbs another 8°C off the heat.',
    'Bake at 180°C, or 25 degrees less with a fan.',
    'Convection: minus 25°F.',
    'Knock 75°F off the oven setting.',
    'Reduce the heat by up to 75°F.',
    'Roast at 220°C and finish on 160.',
    'The oven swings 30°F.',
    'Preheat to 200°C (convection 180).',
    'Ramp it 50 °F every hour.',
    'Bake at 180°C, 170 if the tin is dark.',
    'Add to 100 c rice.',
    'Stir 150 c stock in.',
    'Cook to 160°F; it coasts to 165.',
    'Backen bei 180 °C, Umluft 160.',
    'Four à 200 °C, puis 180 pendant 20 min.',
    'Set the oven to 180°C−20°C.',
    'Bake at 180°C -20°C for a fan.',
    'It comes to 10°F more.',
    'That amounts to 20°F.',
    'Bake at 180°C for 20 min. Reduce by 20.',
    'The oven must be at 350°F, +/- 10.',
    'Bake at 180°C; with a fan, 20 less.',
    'Kneading warms the dough at about 10°F.',
    'Let the meat rest; heat can rise to 10°F.',
    'Let the dough rest; its heat can rise to 10°C.',
    'Hot spots differ from 60°F to 70°F.',
    'An oven can be off by up to 75°F.',
    'Some ovens miss it by a good 75°F.',
    'מורידים את החום ב-60°C',
    'מעלים ב-60°C',
    'Bake at 350°F (177).',
    # From the second review: beside a temperature below 100 °C, a small number may be one too.
    'Melt the chocolate to 45°C, then cool to 27.',
    'Melt it to 115°F, then 82, then 88.',
    'Heat to 82°C, cool to 25.',
    'Warm the milk to 38°C (no more than 43).',
    'Cook to 63°C (60 for pink).',
    'Bake at 180°C until the core is 75.',
    'Bake at 180°C to an internal temp of 70.',
    'Heat the water to 40°C, or 35 for sourdough.',
    'Chill to 10, 12°C.',
    'The difference is 75°F.',
    'Use 100 C, sifted.',
    'Vitamin 500 C.',
    'The swing can be 75°F.',
    'A drop in temperature of 75°F is normal.',
    'Reduce the temperature 75°F.',
    'Some ovens run from 25 to 75°F cooler.',
    'Bake at 350°F less 20.',
    '',
]


def text_in(text, scale):
    return show_step(text, None, None, scale).text


@pytest.mark.parametrize(('written', 'shown'), C_TO_F)
def test_celsius_is_shown_in_fahrenheit(written, shown):
    assert text_in(written, 'F') == shown
    if '°F' not in written:
        assert text_in(written, 'C') == written


@pytest.mark.parametrize(('written', 'shown'), F_TO_C)
def test_fahrenheit_is_shown_in_celsius(written, shown):
    assert text_in(written, 'C') == shown
    if '°C' not in written:
        assert text_in(written, 'F') == written


@pytest.mark.parametrize('text', AS_WRITTEN)
def test_what_is_not_surely_a_temperature_stays_as_written(text):
    assert text_in(text, 'F') == text
    assert text_in(text, 'C') == text


def test_markup_in_a_step_stays_text():
    assert text_in('<b>Bake</b> at 350°F<script>', 'C') == '<b>Bake</b> at 175°C<script>'


@pytest.mark.parametrize(
    'text',
    [
        '1' * 100_000,
        '1.' * 50_000,
        '180 ' * 25_000,
        '180°C ' * 20_000,
        'at 180°C. ' * 10_000,
        'bake at 180°C ' * 10_000,
        '180°C/350°F ' * 10_000,
        '180°' + ' ' * 100_000 + 'C',
        '180 degrees ' * 10_000,
        'lower the ' * 10_000 + '180°C',
        'about ' * 20_000 + '180°C',
        '- ' * 50_000 + '180°C',
        'gas 4 ' * 20_000 + '180°C',
        '5 to ' * 20_000 + '180°C',
    ],
)
def test_a_long_text_is_read_quickly(text):
    started = time.process_time()
    show_step(text, 180, 'C', 'F')
    show_step(text, 350, 'F', 'C')
    assert time.process_time() - started < 5  # its own time, under a second and a half here; quadratic takes far longer


@pytest.mark.parametrize(
    ('units', 'scale'),
    [
        (DisplayPreference.AS_ENTERED, None),
        (DisplayPreference.METRIC_WEIGHT, 'C'),
        (DisplayPreference.METRIC_VOLUME, 'C'),
        (DisplayPreference.IMPERIAL, 'F'),
    ],
)
def test_each_units_choice_has_its_scale(units, scale):
    assert temperature_scale(units) == scale


@pytest.mark.parametrize(
    ('text', 'field', 'celsius', 'fahrenheit'),
    [
        # The field alone.
        ('Bake.', (350, 'F'), ('Bake.', 175, 'C'), ('Bake.', 350, 'F')),
        ('Bake.', (176.5, 'C'), ('Bake.', 176.5, 'C'), ('Bake.', 350, 'F')),  # 349.7
        ('Wait.', (350, 'F'), ('Wait.', 177, 'C'), ('Wait.', 350, 'F')),  # no oven named
        ('Freeze.', (-18, 'C'), ('Freeze.', -18, 'C'), ('Freeze.', 0, 'F')),
        ('Mix.', (None, None), ('Mix.', None, None), ('Mix.', None, None)),
        ('Bake.', (180, None), ('Bake.', 180, None), ('Bake.', 180, None)),
        # The same in both, rounded alike.
        ('Bake at 350°F.', (350, 'F'), ('Bake at 175°C.', 175, 'C'), ('Bake at 350°F.', 350, 'F')),
        (
            'Boil the sugar to 290°F. Heat the oven.',
            (290, 'F'),
            ('Boil the sugar to 143°C. Heat the oven.', 143, 'C'),
            ('Boil the sugar to 290°F. Heat the oven.', 290, 'F'),
        ),
        # The text gives both: the field shows the source's own number, 180 and not 175.
        (
            'Bake at 350°F (180°C).',
            (350, 'F'),
            ('Bake at 350°F (180°C).', 180, 'C'),
            ('Bake at 350°F (180°C).', 350, 'F'),
        ),
        ('Bake at 180C/350F.', (180, 'C'), ('Bake at 180C/350F.', 180, 'C'), ('Bake at 180C/350F.', 350, 'F')),
        # Two temperatures, not one in both scales: poultry is done at 74 °C, not 70.
        (
            'Hold at 70°C, cook to 165°F.',
            (165, 'F'),
            ('Hold at 70°C, cook to 74°C.', 74, 'C'),
            ('Hold at 158°F, cook to 165°F.', 165, 'F'),
        ),
        # In brackets, but 165 °F is 73.9 °C: the 70 is no restatement, so nothing is changed.
        ('Hold at 70°C (165°F).', (165, 'F'), ('Hold at 70°C (165°F).', 165, 'F'), ('Hold at 70°C (165°F).', 165, 'F')),
        # 325 -> 162.8, no 190
        (
            'Bake; the oil is at 190°C.',
            (325, 'F'),
            ('Bake; the oil is at 190°C.', 165, 'C'),
            ('Bake; the oil is at 374°F.', 325, 'F'),
        ),
        # Text and field in different scales, for one temperature: each is the other's number in its own scale.
        ('Bake at 350°F.', (180, 'C'), ('Bake at 180°C.', 180, 'C'), ('Bake at 350°F.', 350, 'F')),
        ('Bake at 180°C.', (350, 'F'), ('Bake at 180°C.', 180, 'C'), ('Bake at 350°F.', 350, 'F')),
        ('Cook to 165°F.', (74, 'C'), ('Cook to 74°C.', 74, 'C'), ('Cook to 165°F.', 165, 'F')),
        # Close, but not plainly one temperature: as written, both.
        (
            'Bake at 325 to 350°F.',
            (180, 'C'),
            ('Bake at 325 to 350°F.', 180, 'C'),
            ('Bake at 325 to 350°F.', 180, 'C'),
        ),
        ('Cook to 165°F.', (70, 'C'), ('Cook to 165°F.', 70, 'C'), ('Cook to 165°F.', 70, 'C')),
        # Far apart, two temperatures. 110 -> 43.3; 180 -> 356
        (
            'Warm the milk to 110°F.',
            (180, 'C'),
            ('Warm the milk to 43°C.', 180, 'C'),
            ('Warm the milk to 110°F.', 356, 'F'),
        ),
        # The fan's number is another temperature, not the field's.
        (
            'Bake at 350°F (170°C fan).',
            (350, 'F'),
            ('Bake at 350°F (170°C fan).', 350, 'F'),
            ('Bake at 350°F (170°C fan).', 350, 'F'),
        ),
        (
            'Bake at 350°F (fan 170°C).',
            (350, 'F'),
            ('Bake at 350°F (fan 170°C).', 350, 'F'),
            ('Bake at 350°F (fan 170°C).', 350, 'F'),
        ),
        (
            'Bake at 350°F (180°C, 160°C fan).',
            (350, 'F'),
            ('Bake at 350°F (180°C, 160°C fan).', 180, 'C'),
            ('Bake at 350°F (180°C, 160°C fan).', 350, 'F'),
        ),
        (
            'Warm it, then cool to 27.',
            (45, 'C'),
            ('Warm it, then cool to 27.', 45, 'C'),
            ('Warm it, then cool to 27.', 45, 'C'),
        ),
        # A text left as written for a number in doubt keeps the field so too.
        (
            'Bake at 350°F, then lower to 325.',
            (350, 'F'),
            ('Bake at 350°F, then lower to 325.', 350, 'F'),
            ('Bake at 350°F, then lower to 325.', 350, 'F'),
        ),
        ('Bake at 350 degrees.', (350, 'F'), ('Bake at 350 degrees.', 350, 'F'), ('Bake at 350 degrees.', 350, 'F')),
        ('Set it 20°C lower.', (68, 'F'), ('Set it 20°C lower.', 68, 'F'), ('Set it 20°C lower.', 68, 'F')),
    ],
)
def test_a_text_and_its_field_agree(text, field, celsius, fahrenheit):
    def shown(scale):
        found = show_step(text, *field, scale)
        return found.text, found.temperature, found.unit

    assert shown(None) == (text, *field)
    assert shown('C') == celsius
    assert shown('F') == fahrenheit
