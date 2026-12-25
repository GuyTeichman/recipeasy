import { screen } from '@testing-library/react';

/** A setting's row on the Settings page, found by its heading (rows are not landmarks, #389). */
export async function settingsRow(name: string): Promise<HTMLElement> {
  const heading = await screen.findByRole('heading', { level: 3, name });
  const row = heading.closest<HTMLElement>('.settings-row');
  if (row === null) throw new Error(`the heading ${name} is not in a settings row`);
  return row;
}
