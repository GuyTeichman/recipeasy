import { fireEvent, screen, within } from '@testing-library/react';

/** Opens what is behind an ingredient line's "⋯" (its size, group, moving, removing), unless it is open. */
export function openMore(n: number) {
  const more = screen.getByRole('button', { name: `More for line ${n}` });
  if (more.getAttribute('aria-expanded') !== 'true') fireEvent.click(more);
}

/** Opens the inputs of a line the import review shows read (#376), unless they are open; the line itself. */
export function editLine(n: number): HTMLElement {
  const line = screen.getByRole('listitem', { name: `Ingredient ${n}` });
  const edit = within(line).queryByRole('button', { name: new RegExp(`^Edit line ${n}:`) });
  if (edit !== null) fireEvent.click(edit);
  return line;
}
