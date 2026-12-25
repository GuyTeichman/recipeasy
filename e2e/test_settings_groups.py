"""An owner changes a setting in each group of Settings that has one, and finds them kept after a reload (#389).

Kitchen: the eggs (by keyboard, which keeps its focus while each choice saves, #477) and the kitniyot custom. Imports
and backups: translating imports. You: the password, which the next sign-in then takes. The account is made the way
the first owner always is, with `recipeasy-user` on the server's own data dir; its password is invented.
"""

import io
import re

from playwright.sync_api import Page, expect
from recipeasy import users_cli

OLD_PASSWORD = 'dana kitchen password'
NEW_PASSWORD = 'dana new kitchen words'


def make_owner(monkeypatch, server) -> None:
    monkeypatch.setattr('sys.stdin', io.StringIO(f'{OLD_PASSWORD}\n'))
    assert users_cli.main(['add', 'Dana', '--owner', '--data-dir', str(server.data_dir)]) == 0


def sign_in(page: Page, password: str) -> None:
    page.get_by_label('Username').fill('Dana')
    page.get_by_label('Password', exact=True).fill(password)
    page.get_by_role('button', name='Sign in').click()
    expect(page.get_by_role('heading', name='Settings', level=1)).to_be_visible()


def test_a_setting_changed_in_each_group_is_kept_after_a_reload(page: Page, server, monkeypatch):
    make_owner(monkeypatch, server)
    page.goto(f'{server.url}/settings')
    sign_in(page, OLD_PASSWORD)

    kitchen = page.get_by_role('region', name='Kitchen', exact=True)
    eggs = kitchen.get_by_role('region', name='Eggs you buy')
    unset = eggs.get_by_role('radio', name=re.compile('^Not set'))
    us = eggs.get_by_role('radio', name=re.compile('^US'))
    eu = eggs.get_by_role('radio', name=re.compile(r'^EU\/UK'))
    expect(unset).to_be_checked()
    unset.focus()
    page.keyboard.press('ArrowDown')
    expect(us).to_be_checked()
    # Still on the radios once saved, so the next arrow moves on from here (#477).
    expect(eggs.locator('fieldset')).to_have_attribute('aria-busy', 'false')
    expect(us).to_be_focused()
    expect(eggs.get_by_role('alert')).to_have_count(0)
    page.keyboard.press('ArrowDown')
    expect(eu).to_be_checked()
    expect(eu).to_be_focused()

    allow = kitchen.get_by_role('radio', name=re.compile('^Allow kitniyot'))
    allow.click()
    expect(allow).to_be_checked()
    expect(kitchen.get_by_role('region', name='Kitniyot at Passover').get_by_role('status')).to_be_empty()
    expect(allow).to_be_focused()

    imports = page.get_by_role('region', name='Imports and backups')
    translate = imports.get_by_role('checkbox', name='Translate imported recipes into English')
    expect(translate).to_be_checked()
    translate.click()
    expect(translate).not_to_be_checked()
    expect(translate).to_be_focused()

    you = page.get_by_role('region', name='You', exact=True)
    expect(you.get_by_role('region', name='Account', exact=True)).to_contain_text('Signed in as Dana (owner).')
    you.get_by_label('Current password').fill(OLD_PASSWORD)
    you.get_by_label('New password (at least 12 characters)').fill(NEW_PASSWORD)
    you.get_by_label('New password again').fill(NEW_PASSWORD)
    you.get_by_role('button', name='Change password').click()
    expect(you).to_contain_text('Password changed. Your other devices are signed out.')

    page.reload()
    expect(eu).to_be_checked()
    expect(allow).to_be_checked()
    expect(translate).not_to_be_checked()
    session = page.context.request
    assert session.get(f'{server.url}/api/settings/kitchen-region').json() == {'region': 'eu'}
    assert session.get(f'{server.url}/api/settings/kitniyot').json() == {'on': False}
    assert session.get(f'{server.url}/api/settings/translate-imports').json() == {'on': False}

    # The new password is the one that signs in now.
    you.get_by_role('button', name='Sign out').click()
    expect(page.get_by_role('heading', name='Sign in')).to_be_visible()
    sign_in(page, NEW_PASSWORD)
    expect(page.get_by_role('region', name='Account', exact=True)).to_contain_text('Signed in as Dana (owner).')
