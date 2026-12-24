"""Read a step's temperatures in each units setting, then find them as written in the edit form, in the browser (#455).

By hand: 350 °F = 176.7 → 175 °C; 325 °F = 162.8 → 165 °C.
"""

from playwright.sync_api import Page, expect

from recipe_page import choose, set_units

WRITTEN = 'Bake at 325 to 350°F.'


def test_step_temperatures_follow_the_units_and_the_form_keeps_them(page: Page, server):
    response = server.api.post(
        '/api/recipes',
        json={
            'title': 'Invented oat bars',
            'steps': [{'text': WRITTEN, 'temperature': 350, 'temperature_unit': 'F', 'duration_s': 1500}],
        },
    )
    assert response.status_code == 201, response.text

    page.goto(f'{server.url}/recipes/{response.json()["id"]}')
    step = page.locator('section.steps li.step')
    expect(step).to_contain_text('Bake at 165 to 175°C.')  # Metric, the default
    expect(step).to_contain_text('25 min · 175 °C')

    set_units(page, 'Imperial')
    expect(step).to_contain_text(WRITTEN)
    expect(step).to_contain_text('25 min · 350 °F')
    set_units(page, 'Metric volume')
    expect(step).to_contain_text('Bake at 165 to 175°C.')
    set_units(page, 'As entered')
    expect(step).to_contain_text(WRITTEN)
    set_units(page, 'Metric')

    # Edited while °C is shown: the form has the recipe as written, and saves it so.
    choose(page, 'Edit')
    text = page.get_by_role('textbox', name='Step 1')
    expect(text).to_have_value(WRITTEN)
    text.fill(f'{WRITTEN} Cool.')
    page.get_by_role('button', name='Save changes').click()
    expect(step).to_contain_text('Bake at 165 to 175°C. Cool.')
    stored = server.api.get(f'/api/recipes/{response.json()["id"]}').json()['steps'][0]
    assert (stored['text'], stored['temperature'], stored['temperature_unit']) == (f'{WRITTEN} Cool.', 350, 'F')
