"""Step temperatures in the chosen units (#455).

Expected values are worked out by hand: C = (F - 32) / 1.8, F = C x 1.8 + 32, then to the nearest 5 from 120 °C
(248 °F) up and to the nearest whole degree below, or where the step cooks sugar or tempers chocolate.
"""

import time

import pytest

from recipeasy.domain.display import DisplayPreference
from recipeasy.domain.temperatures import convert_text, shown_temperature, temperature_scale

C_TO_F = [
    # Oven: 180 -> 356 -> 355; 160 -> 320; 200 -> 392 -> 390; 220 -> 428 -> 430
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
    ('Cuire à 180 °C.', 'Cuire à 355 °F.'),
    ('180C (160C fan)', '355°F (320°F fan)'),
    ('180°C/160°C fan/gas 4', '355°F/320°F fan/gas 4'),
    ('gas mark 4/180°C', 'gas mark 4/355°F'),
    # 170 -> 338 -> 340
    ('Bake between 170 and 180°C.', 'Bake between 340 and 355°F.'),
    ('Bake at 170-180°C.', 'Bake at 340-355°F.'),
    ('Bake at 170° to 180° C.', 'Bake at 340° to 355° F.'),
    ('Cuire entre 170 et 180 °C', 'Cuire entre 340 et 355 °F'),
    ('Cuire de 170 à 180 °C', 'Cuire de 340 à 355 °F'),
    ('Reduce from 200 to 180°C.', 'Reduce from 390 to 355°F.'),
    # Precise: 38 -> 100.4; 4 -> 39.2; -18 -> -0.4 -> 0; -20 -> -4; 37.5 -> 99.5 -> 100; 100 -> 212; 118 -> 244.4
    ('Warm the milk to 38°C.', 'Warm the milk to 100°F.'),
    ('Chill to 0-4°C.', 'Chill to 32-39°F.'),
    ('Freeze at -18°C.', 'Freeze at 0°F.'),
    ('Freeze at −20 °C.', 'Freeze at −4 °F.'),
    ('Freeze at minus 20 °C.', 'Freeze at minus 4 °F.'),
    ('Freeze at -20 to -18°C.', 'Freeze at -4 to 0°F.'),
    ('Prove at 37,5 °C.', 'Prove at 100 °F.'),
    ('Boil at 100°C.', 'Boil at 212°F.'),
    ('Boil the syrup to 118°C.', 'Boil the syrup to 244°F.'),
    # Two digits and a letter, where only a temperature fits: 60 -> 140; 95 -> 203
    ('Cook to 60C, then rest.', 'Cook to 140°F, then rest.'),
    ('Freeze to -18C.', 'Freeze to 0°F.'),
    ('Simmer between 60C and 100C.', 'Simmer between 140°F and 212°F.'),
    ('Simmer at 95-100C.', 'Simmer at 203-212°F.'),
    # Sugar above 120 °C stays precise: 149 -> 300.2; 154 -> 309.2
    ('Boil the syrup to 149-154°C.', 'Boil the syrup to 300-309°F.'),
    # 115 -> 239, 121 -> 249.8: one step for both ends, the finer.
    ('Heat to 115–121°C.', 'Heat to 239–250°F.'),
    # 176 -> 348.8, 177 -> 350.6: both 350 to the nearest 5, so whole degrees keep it a range.
    ('Bake at 176-177°C.', 'Bake at 349-351°F.'),
    # Hebrew: the hyphen joins the prefix, and is no minus.
    ('אופים ב-180°C כ-20 דקות', 'אופים ב-355°F כ-20 דקות'),
    ('אופים ב180°C', 'אופים ב355°F'),
    ('אופים ב-170 עד 180°C', 'אופים ב-340 עד 355°F'),
    ('Step 1. 180°C for 45 min.', 'Step 1. 355°F for 45 min.'),
    ('Bake 30 min at 180°C, 20 minutes covered.', 'Bake 30 min at 355°F, 20 minutes covered.'),
    ('Rotate the tin 180° and bake at 180°C.', 'Rotate the tin 180° and bake at 355°F.'),
    ('Fold in 2 c flour and bake at 180°C.', 'Fold in 2 c flour and bake at 355°F.'),
    # An earlier temperature converts; the difference after it does not.
    ('Bake at 180°C (20°C lower for fan).', 'Bake at 355°F (20°C lower for fan).'),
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
    ('Start at 425°F, then lower to 375°F.', 'Start at 220°C, then lower to 190°C.'),
    # 90 -> 32.2
    ('Prove at 90F.', 'Prove at 32°C.'),
    # 110 -> 43.3; 165 -> 73.9; 240 -> 115.6; 0 -> -17.8; 10 -> -12.2
    ('Dissolve the yeast in water at 105-110°F.', 'Dissolve the yeast in water at 41-43°C.'),
    ('Cook to 165°F inside.', 'Cook to 74°C inside.'),
    ('Cook the sugar to 240°F.', 'Cook the sugar to 116°C.'),
    ('Freeze at 0°F.', 'Freeze at −18°C.'),
    # The oven's 350 is no sugar temperature: 175, though the step names sugar.
    ('Dust with sugar and bake at 350°F.', 'Dust with sugar and bake at 175°C.'),
]


@pytest.mark.parametrize(('written', 'shown'), C_TO_F)
def test_celsius_is_shown_in_fahrenheit(written, shown):
    assert convert_text(written, 'F') == shown
    assert convert_text(written, 'C') == written


@pytest.mark.parametrize(('written', 'shown'), F_TO_C)
def test_fahrenheit_is_shown_in_celsius(written, shown):
    assert convert_text(written, 'C') == shown
    assert convert_text(written, 'F') == written


@pytest.mark.parametrize(
    'text',
    [
        # Both scales given: the source's own numbers.
        'Bake at 350°F (175°C).',
        'Bake at 180 C/350 F.',
        '180C (160C fan)/350F/gas 4',
        '180°C, 160°C fan, 350°F',
        'Heat the oven to 350°F. That is 180°C.',
        '350°F (175-180°C)',
        '180/350°F, 175°C',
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
        # Cups, and other numbers that are no temperature.
        'Add 2 c flour.',
        'Add 2 C milk and 40 f.',
        'Add 10C flour.',
        'Add up to 12C water.',
        'Add 10C flour and bake at 180C.',
        'Warm to 40C, or 104F.',
        'Add 100 g sugar.',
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
        '',
    ],
)
def test_what_is_not_surely_a_temperature_stays_as_written(text):
    assert convert_text(text, 'F') == text
    assert convert_text(text, 'C') == text


def test_markup_in_a_step_stays_text():
    assert convert_text('<b>Bake</b> at 350°F<script>', 'C') == '<b>Bake</b> at 175°C<script>'


@pytest.mark.parametrize(
    'text',
    [
        '1' * 200_000,
        '1.' * 100_000,
        '180 ' * 50_000,
        '180°C ' * 40_000,
        '180°C/350°F ' * 20_000,
        '180°' + ' ' * 200_000 + 'C',
        '180 degrees ' * 20_000,
        'lower the ' * 20_000 + '180°C',
        '- ' * 100_000 + '180°C',
        'gas 4 ' * 40_000 + '180°C',
    ],
)
def test_a_long_text_is_read_quickly(text):
    started = time.perf_counter()
    convert_text(text, 'F')
    assert time.perf_counter() - started < 5  # well under a second here; a quadratic scan takes minutes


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
    ('value', 'unit', 'text', 'scale', 'shown'),
    [
        (350, 'F', 'Bake.', 'C', (175, 'C')),
        (350, 'F', 'Bake.', 'F', (350, 'F')),
        (350, 'F', 'Bake.', None, (350, 'F')),
        (176.5, 'C', 'Bake.', 'C', (176.5, 'C')),
        (38, 'C', 'Warm the milk.', 'F', (100, 'F')),
        (-18, 'C', 'Freeze.', 'F', (0, 'F')),
        # 154 -> 309.2, precise as in the text
        (154, 'C', 'Boil the syrup.', 'F', (309, 'F')),
        # The step's own number in the other scale: 180 °C, not 175 °C beside it.
        (350, 'F', 'Bake at 350°F (180°C).', 'C', (180, 'C')),
        # 20 °C lower is no temperature of the step's.
        (68, 'F', 'Set it 20°C lower.', 'C', (20, 'C')),
        # 325 -> 162.8 -> 165; the text's 190 is another temperature.
        (325, 'F', 'Bake; the oil next to it is at 190°C.', 'C', (165, 'C')),
        (None, None, 'Mix.', 'C', (None, None)),
        (180, None, 'Bake.', 'F', (180, None)),
    ],
)
def test_the_temperature_field(value, unit, text, scale, shown):
    assert shown_temperature(value, unit, text, scale) == shown
