import { fireEvent, render, screen, within } from '@testing-library/react';
import { useState } from 'react';
import { describe, expect, it } from 'vitest';
import { AliasField } from './AliasField';
import { type AliasDraft, emptyAlias } from './draft';
import type { TakenNames } from './names';

// An invented library: "Crazy cake" is another recipe's title, "SMBC" another recipe's other name.
const TAKEN: TakenNames = {
  titles: new Map([['crazy cake', 'Crazy cake']]),
  aliases: new Map([['smbc', 'Swiss meringue buttercream']]),
};

function Controlled({ initial = [], suggestions }: { initial?: string[]; suggestions: string[] }) {
  const [aliases, setAliases] = useState<AliasDraft[]>(initial.map((name) => emptyAlias(name)));
  return (
    <>
      <AliasField
        aliases={aliases}
        title="Invented eggless chocolate cake"
        taken={TAKEN}
        errors={{}}
        suggestions={suggestions}
        onAdd={(name) => setAliases([...aliases, emptyAlias(name)])}
        onRemove={(key) => setAliases(aliases.filter((alias) => alias.key !== key))}
      />
      <output data-testid="saved">{aliases.map((alias) => alias.name).join('|')}</output>
    </>
  );
}

const saved = () => screen.getByTestId('saved').textContent;

describe('suggested other names (#270)', () => {
  it('adds nothing on its own: each suggestion is a chip the cook taps to add', () => {
    render(<Controlled suggestions={['Wacky cake', 'Depression cake']} />);
    expect(saved()).toBe('');
    const suggested = screen.getByRole('list', { name: 'Suggested by the import' });
    expect(
      within(suggested)
        .getAllByRole('button')
        .map((b) => b.textContent),
    ).toEqual(['+ Wacky cake', '+ Depression cake']);

    fireEvent.click(screen.getByRole('button', { name: 'Add Wacky cake' }));
    expect(saved()).toBe('Wacky cake');
    // Once added it is no longer suggested; the other still is.
    expect(screen.queryByRole('button', { name: 'Add Wacky cake' })).toBeNull();
    expect(screen.getByRole('button', { name: 'Add Depression cake' })).toBeTruthy();
  });

  it('says why a suggestion that collides cannot be added, and offers no button for it', () => {
    render(<Controlled suggestions={['Crazy cake', 'smbc', 'Wacky cake']} />);
    expect(screen.queryByRole('button', { name: 'Add Crazy cake' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Add smbc' })).toBeNull();
    const suggested = screen.getByRole('list', { name: 'Suggested by the import' });
    expect(
      within(suggested).getByText('Crazy cake: Already the title of “Crazy cake”.'),
    ).toBeTruthy();
    expect(
      within(suggested).getByText('smbc: Already another name of “Swiss meringue buttercream”.'),
    ).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Add Wacky cake' }));
    expect(saved()).toBe('Wacky cake');
  });

  it('hides a suggestion the cook already typed, however it is written', () => {
    render(<Controlled initial={['WACKY-cake']} suggestions={['Wacky cake']} />);
    expect(screen.queryByRole('list', { name: 'Suggested by the import' })).toBeNull();
  });

  it('offers no suggestion once the recipe has ten other names', () => {
    const ten = Array.from({ length: 10 }, (_, n) => `Cake ${n + 1}`);
    render(<Controlled initial={ten} suggestions={['Wacky cake']} />);
    expect(screen.queryByRole('button', { name: 'Add Wacky cake' })).toBeNull();
  });

  it('shows nothing when there are no suggestions', () => {
    render(<Controlled suggestions={[]} />);
    expect(screen.queryByRole('list', { name: 'Suggested by the import' })).toBeNull();
  });
});
