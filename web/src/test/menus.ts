import { fireEvent, screen, within } from '@testing-library/react';

/** Opens a menu of the recipe page by its button's name ("More actions", /^Scale: /); its queries. */
export async function openMenu(name: string | RegExp) {
  fireEvent.click(await screen.findByRole('button', { name }));
  return within(screen.getByRole('menu', { name }));
}

/** Chooses a line of the Scale or Units menu. */
export async function pick(menu: 'Scale' | 'Units', choice: string) {
  const items = await openMenu(new RegExp(`^${menu}: `));
  fireEvent.click(items.getByRole('menuitemradio', { name: choice }));
}
