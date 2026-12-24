import { fireEvent, screen } from '@testing-library/react';

/** Opens what is behind an ingredient line's "⋯" (its size, group, moving, removing), unless it is open. */
export function openMore(n: number) {
  const more = screen.getByRole('button', { name: `More for line ${n}` });
  if (more.getAttribute('aria-expanded') !== 'true') fireEvent.click(more);
}
