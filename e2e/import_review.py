"""The import review, as a cook works it (#376): each line is shown read, and its inputs open when asked."""

from playwright.sync_api import Locator, Page


def line(page: Page, number: int) -> Locator:
    return page.get_by_role('listitem', name=f'Ingredient {number}', exact=True)


def edit_line(page: Page, number: int) -> Locator:
    """Open a line's inputs; the line."""
    line(page, number).get_by_role('button', name=f'Edit line {number}: ').click()
    return line(page, number)
