"""The recipe page's menus, variants line and "Add to list", as a cook works them."""

from playwright.sync_api import Page, expect


def choose(page: Page, item: str) -> None:
    """Choose a line of the page's ⋯ menu ("Edit", "New variant")."""
    page.get_by_role('button', name='More actions').click()
    page.get_by_role('menuitem', name=item, exact=True).click()


def set_scale(page: Page, choice: str) -> None:
    """Choose from the Scale picker; "Other…", "To a yield…" and "To a weight…" open its panel."""
    page.get_by_role('button', name='Scale: ').click()
    page.get_by_role('menuitemradio', name=choice, exact=True).click()


def set_units(page: Page, choice: str) -> None:
    """Choose from the Units picker."""
    page.get_by_role('button', name='Units: ').click()
    page.get_by_role('menuitemradio', name=choice, exact=True).click()


def open_version(page: Page, name: str) -> None:
    """Open the list of variants and go to one of them, or to "Original"."""
    nav = page.get_by_role('navigation', name='Original and variants')
    nav.get_by_role('button', name='variant').click()
    nav.get_by_role('link', name=name, exact=True).click()


def add_to_list(page: Page) -> None:
    """Put the recipe on the shopping list across recipes; the page stays."""
    page.get_by_role('button', name='Add to list').click()
    expect(page.get_by_role('button', name='Added', exact=True)).to_be_visible()


def open_list(page: Page) -> None:
    """Open the shopping list across recipes from the header."""
    page.get_by_role('navigation', name='Main').get_by_role('link', name='Shopping').click()
