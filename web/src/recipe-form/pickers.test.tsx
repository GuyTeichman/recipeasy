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
    fireEvent.change(screen.getByLabelText('Unit, typed'), { target: { value: 'handful' } });

    expect(onChange).toHaveBeenLastCalledWith('handful');
  });

  it('shows a stored free-text unit in the typed box', () => {
    render(<ControlledUnit initial="sprig" onChange={() => {}} />);
    expect(screen.getByLabelText('Unit, typed')).toHaveValue('sprig');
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
      <label htmlFor="item">Ingredient</label>
      <IngredientPicker
        id="item"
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
    fireEvent.click(await screen.findByRole('button', { name: 'oat flakes' }));

    // Only the settled query was searched.
    expect(search.mock.calls).toEqual([['oat']]);
    expect(onChange).toHaveBeenCalledWith({ kind: 'ingredient', id: 'i-oat', name: 'oat flakes' });
    expect(screen.getByText('oat flakes')).toBeInTheDocument();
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
      await screen.findByRole('button', { name: 'Create “yuzu kosho” as a new ingredient' }),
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
      screen.getByRole('button', { name: 'Change the ingredient of line 1' }),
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
    await screen.findByRole('button', { name: 'Salt' });
    expect(screen.queryByRole('button', { name: /Create/ })).not.toBeInTheDocument();

    fireEvent.change(input, { target: { value: 'sea salt' } });
    fireEvent.click(await screen.findByRole('button', { name: /Create “sea salt”/ }));
    expect(await screen.findByRole('alert')).toHaveTextContent(
      "Could not create it: name 'sea salt' is taken",
    );
  });
});
