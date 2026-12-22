import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import type { RecipeReplace, TagNodeOut } from '../api/generated/recipeasy.schemas';
import { UNITS } from '../test/units';
import { emptyDraft, type TagDraft } from './draft';
import { RecipeForm } from './RecipeForm';
import type { KnownTags } from './useKnownTags';

const TAGS: TagNodeOut[] = [
  { id: 'cakes', name: 'Cakes', kind: 'type', parents: [] },
  { id: 'french', name: 'French', kind: 'cuisine', parents: [] },
  { id: 'frost', name: 'Frostings', kind: 'type', parents: [] },
  { id: 'ganache', name: 'Ganache', kind: 'type', parents: ['frost'] },
];
const KNOWN: KnownTags = { tags: TAGS, complete: true };
const draftTag = (name: string, kind: TagDraft['kind'] = 'type'): TagDraft => ({
  key: `t-${name}`,
  name,
  kind,
});

function renderTags(tags: TagDraft[] = [], knownTags: KnownTags | undefined = KNOWN) {
  const onSubmit = vi.fn<(body: RecipeReplace) => Promise<void>>(async () => {});
  const form = (known: KnownTags | undefined) => (
    <RecipeForm
      initial={{ ...emptyDraft(), title: 'Test cake', tags }}
      units={UNITS}
      catalogue={{ search: async () => [], createIngredient: async () => Promise.reject() }}
      onSubmit={onSubmit}
      submitLabel="Save"
      knownTags={known}
    />
  );
  const { rerender } = render(form(knownTags));
  return {
    load: (known: KnownTags) => rerender(form(known)),
    savedTags: async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Save' }));
      await waitFor(() => expect(onSubmit).toHaveBeenCalled());
      return onSubmit.mock.lastCall?.[0].tags;
    },
  };
}

const box = (n = 1) => screen.getByRole('textbox', { name: `Tag ${n}` });
const type = (text: string, n = 1) => fireEvent.change(box(n), { target: { value: text } });
const add = () => fireEvent.click(screen.getByRole('button', { name: 'Add tag' }));
const list = () => screen.queryByRole('list', { name: /^Existing tags/ });
const offered = () =>
  within(list()!)
    .getAllByRole('button')
    .map((button) => button.textContent);

describe('the tag box (#316)', () => {
  it('lists every tag not yet added when opened empty, with where each sits', () => {
    renderTags([draftTag('Cakes'), draftTag('', 'type')]);
    expect(list()).toBeNull();

    fireEvent.focus(box(2));
    expect(offered()).toEqual(['Frostings Type', 'Ganache under Frostings', 'French Cuisine']);
  });

  it('filters as you type, and a pick fills the name and the kind and closes the list', async () => {
    const { savedTags } = renderTags();
    add();
    type('fre');
    expect(offered()).toEqual(['French Cuisine']);
    fireEvent.click(screen.getByRole('button', { name: 'French Cuisine' }));

    expect(box()).toHaveValue('French');
    expect(box()).toHaveFocus();
    expect(list()).toBeNull();
    expect(await savedTags()).toEqual([{ name: 'French', kind: 'cuisine' }]);
  });

  it('takes the kind of an existing name typed in full, fixed; typing on gives the chosen one back', async () => {
    const { savedTags } = renderTags();
    add();
    fireEvent.change(screen.getByLabelText('Kind of tag 1'), { target: { value: 'occasion' } });
    type(' FRENCH ');
    expect(screen.queryByLabelText('Kind of tag 1')).toBeNull();
    expect(screen.getByText('Cuisine', { selector: '.tag-kind' })).toBeInTheDocument();
    expect(screen.queryByText(/New tag/)).toBeNull();
    expect(await savedTags()).toEqual([{ name: 'FRENCH', kind: 'cuisine' }]);

    type('French toast day');
    expect(screen.getByLabelText('Kind of tag 1')).toHaveValue('occasion');
  });

  it('says a name matching no tag is new, with the near-identical one still in sight', async () => {
    const { savedTags } = renderTags();
    add();
    type('Ganaches');
    // A new type tag has nothing above it (#317); the other kinds make no shelf.
    expect(box()).toHaveAccessibleDescription(
      'New tag: a shelf of its own until you place it in Settings › Categories and tags.',
    );
    expect(offered()).toEqual(['Ganache under Frostings']);
    fireEvent.change(screen.getByLabelText('Kind of tag 1'), { target: { value: 'other' } });
    expect(box()).toHaveAccessibleDescription('New tag: none has this name yet.');
    expect(await savedTags()).toEqual([{ name: 'Ganaches', kind: 'other' }]);
  });

  it('offers what an incomplete list has, but never calls a tag new', async () => {
    const { savedTags } = renderTags([], { tags: TAGS, complete: false });
    add();
    type('Fr');
    expect(offered()).toHaveLength(2);
    expect(screen.queryByText(/New tag/)).toBeNull();
    expect(await savedTags()).toEqual([{ name: 'Fr', kind: 'type' }]);
  });

  it('is a plain box without a list, and takes the kind once the list arrives', async () => {
    const { load, savedTags } = renderTags([], { tags: [], complete: false });
    add();
    fireEvent.focus(box());
    type('French');
    expect(list()).toBeNull();
    expect(screen.getByLabelText('Kind of tag 1')).toHaveValue('type');

    load(KNOWN);
    expect(await savedTags()).toEqual([{ name: 'French', kind: 'cuisine' }]);
  });

  it('works by keyboard: arrows move through the list, Escape closes it', () => {
    renderTags([draftTag('')]);
    act(() => box().focus());
    fireEvent.keyDown(box(), { key: 'ArrowDown' });
    expect(screen.getByRole('button', { name: 'Cakes Type' })).toHaveFocus();
    fireEvent.keyDown(document.activeElement!, { key: 'ArrowDown' });
    expect(screen.getByRole('button', { name: 'Frostings Type' })).toHaveFocus();
    fireEvent.keyDown(document.activeElement!, { key: 'ArrowUp' });
    fireEvent.keyDown(document.activeElement!, { key: 'ArrowUp' });
    expect(box()).toHaveFocus();
    fireEvent.keyDown(document.activeElement!, { key: 'ArrowDown' });
    fireEvent.keyDown(document.activeElement!, { key: 'Escape' });
    expect(box()).toHaveFocus();
    expect(list()).toBeNull();
    // Down opens it again.
    fireEvent.keyDown(box(), { key: 'ArrowDown' });
    expect(list()).not.toBeNull();
  });

  it('a pick from the keyboard returns to the box with the list closed', () => {
    renderTags([draftTag('')]);
    act(() => box().focus());
    fireEvent.keyDown(box(), { key: 'ArrowDown' });
    fireEvent.click(document.activeElement!);
    expect(box()).toHaveValue('Cakes');
    expect(box()).toHaveFocus();
    expect(list()).toBeNull();
  });

  it('closes when the cook goes elsewhere, by tap or by Tab', () => {
    renderTags([draftTag('')]);
    fireEvent.focus(box());
    fireEvent.click(screen.getByLabelText('Title'));
    expect(list()).toBeNull();

    fireEvent.click(box());
    expect(list()).not.toBeNull();
    fireEvent.keyUp(screen.getByRole('button', { name: 'Add tag' }), { key: 'Tab' });
    expect(list()).toBeNull();
  });

  it('removing a tag moves focus to the next one without opening its list', () => {
    renderTags([draftTag('Cakes'), draftTag('French', 'cuisine')]);
    fireEvent.click(screen.getByRole('button', { name: 'Remove tag 1' }));
    expect(box()).toHaveValue('French');
    expect(box()).toHaveFocus();
    expect(list()).toBeNull();
  });
});
