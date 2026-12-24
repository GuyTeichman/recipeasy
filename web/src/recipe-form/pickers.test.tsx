import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { useState } from 'react';
import { describe, expect, it, vi } from 'vitest';
import { UNITS } from '../test/units';
import type { LineItem } from './draft';
import { type Catalogue, IngredientPicker } from './IngredientPicker';
import { UnitPicker } from './UnitPicker';

function ControlledUnit({
  initial,
  onChange,
}: {
  initial: string | null;
  onChange: (u: string | null) => void;
}) {
  const [value, setValue] = useState(initial);
  return (
    <>
      <label htmlFor="unit">Unit</label>
      <UnitPicker
        id="unit"
        lineLabel="line 1"
        units={UNITS}
        value={value}
        onChange={(next) => {
          setValue(next);
          onChange(next);
        }}
      />
    </>
  );
}

describe('UnitPicker', () => {
  it('lists the US and UK cups and pints as separate, labelled options in their own groups', () => {
    render(<ControlledUnit initial={null} onChange={() => {}} />);
    const select = screen.getByLabelText('Unit');

    const us = within(select).getByRole('group', { name: 'US measures' });
    const uk = within(select).getByRole('group', { name: 'UK (imperial) measures' });
    expect(
      within(us)
        .getAllByRole('option')
        .map((o) => [o.textContent, (o as HTMLOptionElement).value]),
    ).toEqual([
      ['cup (US)', 'us_cup'],
      ['pint (US)', 'us_pint'],
    ]);
    expect(
      within(uk)
        .getAllByRole('option')
        .map((o) => [o.textContent, (o as HTMLOptionElement).value]),
    ).toEqual([
      ['cup (UK)', 'uk_cup'],
      ['pint (UK)', 'uk_pint'],
    ]);
  });

  it('stores the UK cup as uk_cup, never as an unqualified cup', () => {
    const onChange = vi.fn<(unit: string | null) => void>();
    render(<ControlledUnit initial={null} onChange={onChange} />);

    fireEvent.change(screen.getByLabelText('Unit'), { target: { value: 'uk_cup' } });

    expect(onChange).toHaveBeenLastCalledWith('uk_cup');
    expect(screen.getByRole('option', { name: 'cup (UK)', selected: true })).toBeInTheDocument();
  });

  it('shows a stored unqualified "cup" as the US cup, as the backend reads it, without changing it', () => {
    const onChange = vi.fn<(unit: string | null) => void>();
    render(<ControlledUnit initial="cup" onChange={onChange} />);

    expect(screen.getByRole('option', { name: 'cup (US)', selected: true })).toBeInTheDocument();
    expect(onChange).not.toHaveBeenCalled();
  });

  it('takes a typed unit the table does not know', () => {
    const onChange = vi.fn<(unit: string | null) => void>();
    render(<ControlledUnit initial={null} onChange={onChange} />);

    fireEvent.change(screen.getByLabelText('Unit'), { target: { value: '__other__' } });
    fireEvent.change(screen.getByLabelText('Unit of line 1, typed'), {
      target: { value: 'handful' },
    });

    expect(onChange).toHaveBeenLastCalledWith('handful');
  });

  it('puts the cook in the typed box when “Other” is chosen', () => {
    render(<ControlledUnit initial={null} onChange={() => {}} />);
    fireEvent.change(screen.getByLabelText('Unit'), { target: { value: '__other__' } });
    expect(screen.getByLabelText('Unit of line 1, typed')).toHaveFocus();
  });

  it('shows a stored free-text unit in the typed box', () => {
    render(<ControlledUnit initial="sprig" onChange={() => {}} />);
    expect(screen.getByLabelText('Unit of line 1, typed')).toHaveValue('sprig');
  });

  it('follows a unit set from outside while "Other" was left empty', () => {
    const picker = (value: string | null) => (
      <>
        <label htmlFor="u">Unit</label>
        <UnitPicker id="u" lineLabel="line 1" units={UNITS} value={value} onChange={() => {}} />
      </>
    );
    const { rerender } = render(picker(null));
    fireEvent.change(screen.getByLabelText('Unit'), { target: { value: '__other__' } });
    expect(screen.getByLabelText('Unit of line 1, typed')).toHaveValue('');

    rerender(picker('g'));
    expect(screen.getByLabelText('Unit')).toHaveValue('g');
    expect(screen.queryByLabelText('Unit of line 1, typed')).not.toBeInTheDocument();
    rerender(picker(null));
    expect(screen.getByLabelText('Unit')).toHaveValue('');
  });

  it('keeps the typed box while a unit typed in it is one of the menu’s on the way ("g", "glass")', () => {
    render(<ControlledUnit initial={null} onChange={() => {}} />);
    fireEvent.change(screen.getByLabelText('Unit'), { target: { value: '__other__' } });
    const typed = screen.getByLabelText('Unit of line 1, typed');
    fireEvent.change(typed, { target: { value: 'g' } });
    expect(typed).toBeInTheDocument();
    fireEvent.change(typed, { target: { value: '' } });
    fireEvent.change(typed, { target: { value: 'glass' } });
    expect(typed).toHaveValue('glass');
  });

  it('puts the typed box after the menu, so Tab goes forwards', () => {
    render(<ControlledUnit initial="jar" onChange={() => {}} />);
    const typed = screen.getByLabelText('Unit of line 1, typed');
    expect(
      screen.getByLabelText('Unit').compareDocumentPosition(typed) &
        Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
  });

  it('offers "× the recipe" only on a sub-recipe line', () => {
    const { rerender } = render(
      <UnitPicker id="u" lineLabel="line 1" units={UNITS} value={null} onChange={() => {}} />,
    );
    expect(screen.queryByRole('option', { name: '× the recipe' })).not.toBeInTheDocument();

    rerender(
      <UnitPicker
        id="u"
        lineLabel="line 1"
        units={UNITS}
        value="x"
        allowMultiple
        onChange={() => {}}
      />,
    );
    expect(
      screen.getByRole('option', { name: '× the recipe', selected: true }),
    ).toBeInTheDocument();
  });
});

function ControlledPicker({
  catalogue,
  onChange,
}: {
  catalogue: Catalogue;
  onChange: (item: LineItem) => void;
}) {
  const [value, setValue] = useState<LineItem | null>(null);
  return (
    <>
      <span id="item-label">Ingredient</span>
      <IngredientPicker
        id="item"
        labelledBy="item-label"
        lineLabel="line 1"
        value={value}
        catalogue={catalogue}
        onChange={(item) => {
          setValue(item);
          onChange(item);
        }}
      />
    </>
  );
}

describe('IngredientPicker', () => {
  it('searches after typing pauses and picks a match', async () => {
    const search = vi.fn<Catalogue['search']>(async () => [
      { kind: 'ingredient', id: 'i-oat', name: 'oat flakes' },
    ]);
    const onChange = vi.fn<(item: LineItem) => void>();
    render(
      <ControlledPicker
        catalogue={{ search, createIngredient: vi.fn<Catalogue['createIngredient']>() }}
        onChange={onChange}
      />,
    );

    const input = screen.getByLabelText('Ingredient');
    fireEvent.change(input, { target: { value: 'o' } });
    fireEvent.change(input, { target: { value: 'oat' } });
    fireEvent.click(await screen.findByRole('option', { name: 'oat flakes' }));

    // Only the settled query was searched.
    expect(search.mock.calls).toEqual([['oat']]);
    expect(onChange).toHaveBeenCalledWith({ kind: 'ingredient', id: 'i-oat', name: 'oat flakes' });
    expect(screen.getByText('oat flakes')).toBeInTheDocument();
  });

  it('offers a recipe’s variant beside the recipe, and picks the recipe with that variant', async () => {
    const ganache = { kind: 'recipe' as const, id: 'r-ganache', name: 'Ganache' };
    const search = vi.fn<Catalogue['search']>(async () => [
      ganache,
      { ...ganache, variantId: 'v-vegan', variantName: 'Vegan ganache' },
      { ...ganache, variantId: 'v-rum', variantName: 'With rum' },
    ]);
    const onChange = vi.fn<(item: LineItem) => void>();
    render(
      <ControlledPicker
        catalogue={{ search, createIngredient: vi.fn<Catalogue['createIngredient']>() }}
        onChange={onChange}
      />,
    );

    fireEvent.change(screen.getByLabelText('Ingredient'), { target: { value: 'ganache' } });
    const matches = await screen.findByRole('listbox', { name: 'Matches for line 1' });
    expect(
      within(matches)
        .getAllByRole('option')
        .map((option) => option.textContent),
    ).toEqual([
      'Ganache (recipe)',
      'Ganache (Vegan ganache)',
      'Ganache (With rum)',
      'Create “ganache” as a new ingredient',
    ]);
    fireEvent.click(screen.getByRole('option', { name: 'Ganache (Vegan ganache)' }));

    // The line item only: what the match said of itself is the search's, not the draft's.
    expect(onChange).toHaveBeenCalledWith({ ...ganache, variantId: 'v-vegan' });
  });

  it('creates the typed name as a new ingredient and picks it', async () => {
    const createIngredient = vi.fn<Catalogue['createIngredient']>(async (name) => ({
      kind: 'ingredient',
      id: 'i-new',
      name,
    }));
    const onChange = vi.fn<(item: LineItem) => void>();
    render(
      <ControlledPicker
        catalogue={{ search: async () => [], createIngredient }}
        onChange={onChange}
      />,
    );

    fireEvent.change(screen.getByLabelText('Ingredient'), { target: { value: '  yuzu kosho ' } });
    fireEvent.click(
      await screen.findByRole('option', { name: 'Create “yuzu kosho” as a new ingredient' }),
    );

    await waitFor(() =>
      expect(onChange).toHaveBeenCalledWith({
        kind: 'ingredient',
        id: 'i-new',
        name: 'yuzu kosho',
      }),
    );
    expect(createIngredient).toHaveBeenCalledWith('yuzu kosho');
    expect(
      screen.getByRole('button', { name: /^Change the ingredient of line 1: / }),
    ).toBeInTheDocument();
  });

  it('offers no "create" for a name the catalogue already has, and says why a create failed', async () => {
    const search = vi.fn<Catalogue['search']>(async (q) =>
      q === 'salt' ? [{ kind: 'ingredient', id: 'i-salt', name: 'Salt' }] : [],
    );
    const createIngredient = vi.fn<Catalogue['createIngredient']>(async () => {
      throw Object.assign(new Error(), {
        status: 409,
        info: { detail: "name 'sea salt' is taken" },
      });
    });
    render(<ControlledPicker catalogue={{ search, createIngredient }} onChange={() => {}} />);
    const input = screen.getByLabelText('Ingredient');

    fireEvent.change(input, { target: { value: 'salt' } });
    await screen.findByRole('option', { name: 'Salt' });
    expect(screen.queryByRole('option', { name: /Create/ })).not.toBeInTheDocument();

    fireEvent.change(input, { target: { value: 'sea salt' } });
    fireEvent.click(await screen.findByRole('option', { name: /Create “sea salt”/ }));
    expect(await screen.findByRole('alert')).toHaveTextContent(
      "Could not create it: name 'sea salt' is taken",
    );
  });

  it('offers nothing, not even "create", until the search for what was typed is back', async () => {
    let answer: (items: Awaited<ReturnType<Catalogue['search']>>) => void = () => {};
    const search = vi.fn<Catalogue['search']>(() => new Promise((resolve) => (answer = resolve)));
    render(
      <ControlledPicker
        catalogue={{ search, createIngredient: vi.fn<Catalogue['createIngredient']>() }}
        onChange={() => {}}
      />,
    );
    const input = screen.getByLabelText('Ingredient');

    fireEvent.change(input, { target: { value: 'ap flour' } });
    expect(input).not.toHaveAttribute('aria-controls');
    await waitFor(() => expect(search).toHaveBeenCalledWith('ap flour'));
    expect(screen.queryByRole('option', { name: /Create/ })).not.toBeInTheDocument();

    // The name is taken as an alias, in another case: still no "create".
    answer([{ kind: 'ingredient', id: 'i-ap', name: 'Plain flour', aliases: ['AP Flour'] }]);
    expect(await screen.findByRole('option', { name: 'Plain flour' })).toBeInTheDocument();
    expect(screen.queryByRole('option', { name: /Create/ })).not.toBeInTheDocument();
    expect(input).toHaveAttribute('aria-controls', 'item-results');
  });

  it('clears a refused create on the next keystroke', async () => {
    const createIngredient = vi.fn<Catalogue['createIngredient']>(async () => {
      throw Object.assign(new Error(), { status: 409, info: { detail: 'taken' } });
    });
    render(
      <ControlledPicker
        catalogue={{ search: async () => [], createIngredient }}
        onChange={() => {}}
      />,
    );
    const input = screen.getByLabelText('Ingredient');
    fireEvent.change(input, { target: { value: 'dukkah' } });
    fireEvent.click(await screen.findByRole('option', { name: /Create “dukkah”/ }));
    await screen.findByRole('alert');

    fireEvent.change(input, { target: { value: 'dukka' } });

    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('moves focus: to Change after a pick, to the search after Change, to Change after Keep', async () => {
    const search = vi.fn<Catalogue['search']>(async () => [
      { kind: 'ingredient', id: 'i-rye', name: 'rye flour' },
    ]);
    render(
      <ControlledPicker
        catalogue={{ search, createIngredient: vi.fn<Catalogue['createIngredient']>() }}
        onChange={() => {}}
      />,
    );

    fireEvent.change(screen.getByLabelText('Ingredient'), { target: { value: 'rye' } });
    fireEvent.click(await screen.findByRole('option', { name: 'rye flour' }));
    const change = screen.getByRole('button', { name: /^Change the ingredient of line 1: / });
    expect(change).toHaveFocus();

    fireEvent.click(change);
    expect(screen.getByLabelText('Ingredient')).toHaveFocus();

    fireEvent.click(screen.getByRole('button', { name: 'Keep rye flour' }));
    expect(
      screen.getByRole('button', { name: /^Change the ingredient of line 1: / }),
    ).toHaveFocus();
  });

  it('moves focus to Change when a match is picked the moment it appears', async () => {
    const search = vi.fn<Catalogue['search']>(async () => [
      { kind: 'ingredient', id: 'i-rye', name: 'rye flour' },
    ]);
    render(
      <ControlledPicker
        catalogue={{ search, createIngredient: vi.fn<Catalogue['createIngredient']>() }}
        onChange={() => {}}
      />,
    );
    // Click from a mutation observer: right after the matches are in the page, before React has run the effects of
    // that render. Those must not use up the move of focus that the pick asks for.
    const picked = new Promise<void>((resolve) => {
      const observer = new MutationObserver(() => {
        const match = screen.queryByRole('option', { name: 'rye flour' });
        if (match === null) return;
        observer.disconnect();
        match.click();
        resolve();
      });
      observer.observe(document.body, { childList: true, subtree: true });
    });

    fireEvent.change(screen.getByLabelText('Ingredient'), { target: { value: 'rye' } });
    await picked;

    expect(
      await screen.findByRole('button', { name: /^Change the ingredient of line 1: / }),
    ).toHaveFocus();
  });

  /** The matches shown, and which of them Enter would pick. */
  const options = () =>
    screen.getAllByRole('option').map((option) => ({
      text: option.textContent,
      active:
        option.id === screen.getByRole('combobox').getAttribute('aria-activedescendant') &&
        option.getAttribute('aria-selected') === 'true',
    }));
  const press = (key: string) => fireEvent.keyDown(document.activeElement!, { key });

  /** The picker with "oat" typed and its matches shown. */
  async function oats(
    items = ['oat flakes', 'oat bran'],
    onChange = vi.fn<(i: LineItem) => void>(),
  ) {
    const createIngredient = vi.fn<Catalogue['createIngredient']>(async (name) => ({
      kind: 'ingredient',
      id: 'i-new',
      name,
    }));
    const search = async () =>
      items.map((name) => ({ kind: 'ingredient' as const, id: `i-${name}`, name }));
    const onSubmit = vi.fn<(event: { preventDefault: () => void }) => void>((e) =>
      e.preventDefault(),
    );
    render(
      <form onSubmit={onSubmit}>
        <ControlledPicker catalogue={{ search, createIngredient }} onChange={onChange} />
      </form>,
    );
    const input = screen.getByRole('combobox', { name: 'Ingredient' });
    input.focus();
    fireEvent.change(input, { target: { value: 'oat' } });
    await screen.findByRole('listbox', { name: 'Matches for line 1' });
    return { input, onChange, createIngredient };
  }

  it('is a combobox: the arrow keys go through the matches, and Enter picks one', async () => {
    const { input, onChange } = await oats();
    expect(input).toHaveAttribute('aria-expanded', 'true');
    expect(input).toHaveFocus();
    expect(options()).toEqual([
      { text: 'oat flakes', active: true },
      { text: 'oat bran', active: false },
      { text: 'Create “oat” as a new ingredient', active: false },
    ]);
    press('ArrowDown');
    expect(options().map((o) => o.active)).toEqual([false, true, false]);
    press('ArrowUp');
    press('ArrowUp'); // round to the last
    expect(options().map((o) => o.active)).toEqual([false, false, true]);
    press('ArrowUp');
    // Focus never left the box, so typing goes on.
    expect(input).toHaveFocus();
    press('Enter');
    expect(onChange).toHaveBeenCalledWith({
      kind: 'ingredient',
      id: 'i-oat bran',
      name: 'oat bran',
    });
    expect(screen.getByRole('button', { name: /^Change the ingredient/ })).toHaveFocus();
  });

  it('never creates an ingredient on Enter alone: only once the arrows are on it', async () => {
    const { onChange, createIngredient } = await oats([]);
    expect(options()).toEqual([{ text: 'Create “oat” as a new ingredient', active: false }]);
    press('Enter');
    expect(createIngredient).not.toHaveBeenCalled();
    press('ArrowDown');
    press('Enter');
    await waitFor(() =>
      expect(onChange).toHaveBeenCalledWith({ kind: 'ingredient', id: 'i-new', name: 'oat' }),
    );
  });

  it('keeps Enter from saving the form, with no matches too', async () => {
    await oats();
    const input = screen.getByRole('combobox');
    // fireEvent says whether the key's own action, sending the form, still happens.
    expect(fireEvent.keyDown(input, { key: 'Enter' })).toBe(false);
    fireEvent.click(screen.getByRole('button', { name: /^Change the ingredient/ }));
    expect(fireEvent.keyDown(screen.getByRole('combobox'), { key: 'Enter' })).toBe(false);
  });

  it('closes the matches on Escape and on Tab, and Escape brings the picked one back', async () => {
    const { input } = await oats();
    press('Escape');
    expect(screen.queryByRole('listbox')).not.toBeInTheDocument();
    expect(input).toHaveAttribute('aria-expanded', 'false');
    press('ArrowDown');
    expect(screen.getByRole('listbox')).toBeInTheDocument();
    expect(fireEvent.keyDown(input, { key: 'Tab' })).toBe(true); // it moves on
    expect(screen.queryByRole('listbox')).not.toBeInTheDocument();
    press('ArrowDown');
    press('Enter');

    fireEvent.click(screen.getByRole('button', { name: /^Change the ingredient/ }));
    press('Escape');
    expect(
      screen.getByRole('button', { name: 'Change the ingredient of line 1: oat flakes' }),
    ).toHaveFocus();
  });

  it('closes the matches once something else is clicked, not before: they would move it away', async () => {
    const { input } = await oats();
    fireEvent.click(input);
    expect(screen.getByRole('listbox')).toBeInTheDocument();
    fireEvent.mouseDown(document.body);
    fireEvent.blur(input);
    expect(screen.getByRole('listbox')).toBeInTheDocument();
    fireEvent.click(document.body);
    expect(screen.queryByRole('listbox')).not.toBeInTheDocument();
    fireEvent.click(input);
    expect(screen.getByRole('listbox')).toBeInTheDocument();
  });

  it('says which other name matched', async () => {
    const search = async () => [
      { kind: 'ingredient' as const, id: 'i-milk', name: 'Whole milk', matchedAlias: 'milk' },
      { kind: 'recipe' as const, id: 'r-smbc', name: 'Buttercream', matchedAlias: 'Milk icing' },
    ];
    const onChange = vi.fn<(item: LineItem) => void>();
    render(
      <ControlledPicker
        catalogue={{ search, createIngredient: vi.fn<Catalogue['createIngredient']>() }}
        onChange={onChange}
      />,
    );
    fireEvent.change(screen.getByLabelText('Ingredient'), { target: { value: 'milk' } });
    fireEvent.click(await screen.findByRole('option', { name: 'Whole milk · also milk' }));
    expect(onChange).toHaveBeenCalledWith({ kind: 'ingredient', id: 'i-milk', name: 'Whole milk' });
  });
});
