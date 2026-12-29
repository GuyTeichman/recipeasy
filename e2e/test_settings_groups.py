"""An owner changes a setting in each group of Settings that has one, and finds them kept after a reload (#389).

Kitchen: the eggs (by keyboard, which keeps its focus while each choice saves, and two quick arrows both count, #477)
and the kitniyot custom. Imports and backups: translating imports. You: the password, which the next sign-in then
takes, and Sign out in the Account row, then from the header's gear menu (#388). The account is made the way the first
owner always is, with `recipeasy-user` on the server's own data dir; its password is invented.
"""

import io
import re

from playwright.sync_api import Locator, Page, expect
from recipeasy import users_cli

OLD_PASSWORD = 'dana kitchen password'
NEW_PASSWORD = 'dana new kitchen words'


def make_owner(monkeypatch, server) -> None:
    monkeypatch.setattr('sys.stdin', io.StringIO(f'{OLD_PASSWORD}\n'))
    assert users_cli.main(['add', 'Dana', '--owner', '--data-dir', str(server.data_dir)]) == 0


def row(page: Page, name: str) -> Locator:
    """A setting's row: a heading and its text, not a landmark of its own (#477)."""
    return page.locator('.settings-row').filter(has=page.get_by_role('heading', name=name, level=3, exact=True))


def sign_in(page: Page, password: str) -> None:
    page.get_by_label('Username').fill('Dana')
    page.get_by_label('Password', exact=True).fill(password)
    page.get_by_role('button', name='Sign in').click()
    expect(page.get_by_role('heading', name='Settings', level=1)).to_be_visible()


def test_a_setting_changed_in_each_group_is_kept_after_a_reload(page: Page, server, monkeypatch):
    make_owner(monkeypatch, server)
    page.goto(f'{server.url}/settings')
    sign_in(page, OLD_PASSWORD)

    # The five groups are the page's only landmarks (This device: #412).
    expect(page.locator('main').get_by_role('region')).to_have_count(5)
    kitchen = page.get_by_role('region', name='Kitchen', exact=True)
    eggs = row(page, 'Eggs you buy')
    unset = eggs.get_by_role('radio', name=re.compile('^Not set'))
    us = eggs.get_by_role('radio', name=re.compile('^US'))
    eu = eggs.get_by_role('radio', name=re.compile(r'^EU\/UK'))
    expect(unset).to_be_checked()
    unset.focus()
    page.keyboard.press('ArrowDown')
    expect(us).to_be_checked()
    # Saved, and still on the radios, so the next arrow moves on from here (#477).
    expect(eggs.get_by_role('status')).to_be_empty()
    expect(us).to_be_focused()
    expect(eggs.get_by_role('alert')).to_have_count(0)
    # Two arrows at once: the second, made while the first saves, is saved after it, never dropped.
    page.keyboard.press('ArrowUp')
    page.keyboard.press('ArrowDown')
    page.keyboard.press('ArrowDown')
    expect(eu).to_be_checked()
    expect(eu).to_be_focused()
    expect(eggs.get_by_role('status')).to_be_empty()
    assert page.context.request.get(f'{server.url}/api/settings/kitchen-region').json() == {'region': 'eu'}

    allow = kitchen.get_by_role('radio', name=re.compile('^Allow kitniyot'))
    allow.click()
    expect(allow).to_be_checked()
    expect(row(page, 'Kitniyot at Passover').get_by_role('status')).to_be_empty()
    expect(allow).to_be_focused()

    imports = page.get_by_role('region', name='Imports and backups')
    translate = imports.get_by_role('checkbox', name='Translate imported recipes into English')
    expect(translate).to_be_checked()
    translate.click()
    expect(translate).not_to_be_checked()
    expect(translate).to_be_focused()
    expect(row(page, 'Translating imports').get_by_role('status')).to_be_empty()

    you = page.get_by_role('region', name='You', exact=True)
    expect(row(page, 'Account')).to_contain_text('Signed in as Dana (owner).')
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
    row(page, 'Account').get_by_role('button', name='Sign out').click()
    expect(page.get_by_role('heading', name='Sign in')).to_be_visible()
    sign_in(page, NEW_PASSWORD)
    expect(row(page, 'Account')).to_contain_text('Signed in as Dana (owner).')

    # Sign out is in the header's gear menu too, on any page (#388).
    page.get_by_role('link', name='Recipes', exact=True).click()
    expect(page.get_by_role('heading', name='Recipes', level=1)).to_be_visible()
    gear = page.get_by_role('button', name='Settings', exact=True)
    gear.click()
    menu = page.get_by_role('menu', name='Settings')
    expect(menu.get_by_role('menuitem', name='Settings')).to_be_focused()
    # Arrow keys move in it; Escape closes it, back on the gear.
    page.keyboard.press('End')
    expect(menu.get_by_role('menuitem', name='Sign out')).to_be_focused()
    page.keyboard.press('Escape')
    expect(menu).to_have_count(0)
    expect(gear).to_be_focused()
    page.keyboard.press('ArrowDown')
    page.keyboard.press('End')
    page.keyboard.press('Enter')
    expect(page.get_by_role('heading', name='Sign in')).to_be_visible()
    assert page.context.request.get(f'{server.url}/api/session').json()['user'] is None
