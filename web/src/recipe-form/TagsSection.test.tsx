import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import type { RecipeReplace, TagNodeOut } from '../api/generated/recipeasy.schemas';
import { UNITS } from '../test/units';
import { emptyDraft, type TagDraft } from './draft';
import { RecipeForm } from './RecipeForm';
import type { NewTags } from './TagsSection';
import type { KnownTags } from './useKnownTags';

const TAGS: TagNodeOut[] = [
  { id: 'cakes', name: 'Cakes', kind: 'type', parents: [] },
  { id: 'french', name: 'French', kind: 'cuisine', parents: [] },
  { id: 'frost', name: 'Frostings', kind: 'type', parents: [] },
  { id: 'ganache', name: 'Ganache', kind: 'type', parents: ['frost'] },
];
const KNOWN: KnownTags = { tags: TAGS, complete: true, failed: false, refresh: () => {} };
const draftTag = (name: string, kind: TagDraft['kind'] = 'type'): TagDraft => ({
  key: `t-${name}`,
  name,
  kind,
});

function renderTags(
  tags: TagDraft[] = [],
  knownTags: KnownTags | undefined = KNOWN,
  newTags?: NewTags,
) {
  const onSubmit = vi.fn<(body: RecipeReplace) => Promise<void>>(async () => {});
  const form = (known: KnownTags | undefined) => (
    <RecipeForm
      initial={{ ...emptyDraft(), title: 'Test cake', tags }}
      units={UNITS}
      catalogue={{ search: async () => [], createIngredient: async () => Promise.reject() }}
      onSubmit={onSubmit}
      submitLabel="Save"
      knownTags={known}
      newTags={newTags}
    />
  );
  const { rerender } = render(form(knownTags));
  return {
    onSubmit,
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
const create = (name: string) =>
  fireEvent.click(screen.getByRole('button', { name: `Create tag “${name}”` }));
const add = () => fireEvent.click(screen.getByRole('button', { name: 'Add tag' }));
const list = () => screen.queryByRole('list', { name: /^Tags offered/ });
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
    expect(offered()).toEqual(['French Cuisine', 'Create tag “fre”']);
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
    expect(offered()).toEqual(['Ganache under Frostings', 'Create tag “Ganaches”']);
    expect(screen.queryByText(/New tag/)).toBeNull(); // not one yet
    create('Ganaches');
    expect(box()).toHaveValue('Ganaches');
    expect(box()).toHaveFocus();
    expect(list()).toBeNull();
    // A new type tag has nothing above it (#317); the other kinds make no shelf.
    expect(box()).toHaveAccessibleDescription(
      'New tag: a shelf of its own until you place it in Settings › Categories and tags.',
    );
    fireEvent.change(screen.getByLabelText('Kind of tag 1'), { target: { value: 'other' } });
    expect(box()).toHaveAccessibleDescription('New tag: none has this name yet.');
    expect(await savedTags()).toEqual([{ name: 'Ganaches', kind: 'other' }]);
  });

  it('offers what an incomplete list has, but never calls a tag new', async () => {
    const { savedTags } = renderTags([], { ...KNOWN, complete: false });
    add();
    type('Fr');
    expect(offered()).toEqual(['Frostings Type', 'French Cuisine', 'Use tag “Fr”']);
    fireEvent.click(screen.getByRole('button', { name: 'Use tag “Fr”' }));
    expect(screen.queryByText(/New tag/)).toBeNull();
    expect(await savedTags()).toEqual([{ name: 'Fr', kind: 'type' }]);
  });

  it('is a plain box without a list, and takes the kind once the list arrives', async () => {
    const { load, savedTags } = renderTags([], { ...KNOWN, tags: [], complete: false });
    add();
    fireEvent.focus(box());
    type('French');
    expect(offered()).toEqual(['Use tag “French”']);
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

  it('Enter takes the exact match, else the only one completing what is typed, and never submits', () => {
    const { onSubmit } = renderTags([draftTag('')]);
    // False when the key's own action (submitting the form) was prevented.
    const enter = () => fireEvent.keyDown(box(), { key: 'Enter' });

    type('gan');
    expect(enter()).toBe(false);
    expect(box()).toHaveValue('Ganache');
    expect(list()).toBeNull();
    // "French" and "Frostings" both fit: the text and the list stay.
    type('fr');
    expect(enter()).toBe(false);
    expect(box()).toHaveValue('fr');
    expect(offered()).toEqual(['Frostings Type', 'French Cuisine', 'Create tag “fr”']);
    // Typed on past an existing name, it is the cook's own: never cut back to "Ganache".
    type('Ganache tart');
    expect(offered()).toEqual(['Ganache under Frostings', 'Create tag “Ganache tart”']);
    expect(enter()).toBe(false);
    expect(box()).toHaveValue('Ganache tart');
    // An empty box asks for nothing.
    type('');
    expect(enter()).toBe(false);
    expect(box()).toHaveValue('');
    type(' FRENCH ');
    expect(enter()).toBe(false);
    expect(box()).toHaveValue('French');
    expect(onSubmit).not.toHaveBeenCalled();
  });

  it('Enter takes the exact match among several', () => {
    const tags: TagNodeOut[] = [
      ...TAGS,
      { id: 'layer', name: 'Layer cakes', kind: 'type', parents: ['cakes'] },
    ];
    renderTags([draftTag('')], { ...KNOWN, tags });
    type('cakes');
    expect(offered()).toHaveLength(2);
    fireEvent.keyDown(box(), { key: 'Enter' });
    expect(box()).toHaveValue('Cakes');
    expect(list()).toBeNull();
  });

  it('reads the tags again after a refused save, so a kind changed elsewhere is put right', async () => {
    const refresh = vi.fn<() => void>();
    const { onSubmit, load, savedTags } = renderTags([draftTag('Ganache')], { ...KNOWN, refresh });
    onSubmit.mockRejectedValueOnce(
      Object.assign(new Error(), {
        status: 422,
        info: {
          detail: [
            {
              type: 'value_error',
              loc: ['body', 'tags', 0, 'kind'],
              msg: "tag 'Ganache' already exists with kind 'other'",
            },
          ],
        },
      }),
    );
    expect(await savedTags()).toEqual([{ name: 'Ganache', kind: 'type' }]);
    expect(await screen.findByText(/already exists with kind/)).toBeInTheDocument();
    expect(refresh).toHaveBeenCalledOnce();

    load({ ...KNOWN, tags: [{ id: 'ganache', name: 'Ganache', kind: 'other', parents: [] }] });
    expect(screen.getByText('Other', { selector: '.tag-kind' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(2));
    expect(onSubmit.mock.lastCall?.[0].tags).toEqual([{ name: 'Ganache', kind: 'other' }]);
  });

  it('text left in the box is an error on it, never a tag, until it is created (#383)', async () => {
    const { onSubmit, savedTags } = renderTags();
    add();
    type('cak');
    fireEvent.keyDown(box(), { key: 'Enter' }); // "Cakes" is the only match: taken, as before
    expect(box()).toHaveValue('Cakes');
    type('Plaited');
    fireEvent.keyDown(box(), { key: 'Enter' }); // nothing matches: Enter creates nothing
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(box()).toHaveAttribute('aria-invalid', 'true'));
    expect(box()).toHaveAccessibleDescription(
      'Pick a tag from the list or create it, or remove this one.',
    );
    expect(box()).toHaveFocus();
    expect(box()).toHaveValue('Plaited');
    expect(onSubmit).not.toHaveBeenCalled();

    create('Plaited');
    expect(box()).not.toHaveAttribute('aria-invalid');
    expect(await savedTags()).toEqual([{ name: 'Plaited', kind: 'type' }]);
  });

  it('offers to create no tag of invisible characters alone', () => {
    renderTags([draftTag('')]);
    fireEvent.click(box());
    type('\u200f');
    expect(screen.queryByRole('button', { name: /^Create tag/ })).toBeNull();
  });

  it('a created tag typed on is text again, and no tag', async () => {
    const { onSubmit } = renderTags();
    add();
    type('Plaited');
    create('Plaited');
    type('Plaited bre');
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(box()).toHaveAttribute('aria-invalid', 'true'));
    expect(onSubmit).not.toHaveBeenCalled();
  });

  it('says when the tags could not be loaded', () => {
    renderTags([], { ...KNOWN, tags: [], complete: false, failed: true });
    expect(screen.getByText('Could not load the tags.')).toBeInTheDocument();
  });

  it('removing a tag moves focus to the next one without opening its list', () => {
    renderTags([draftTag('Cakes'), draftTag('French', 'cuisine')]);
    fireEvent.click(screen.getByRole('button', { name: 'Remove tag 1' }));
    expect(box()).toHaveValue('French');
    expect(box()).toHaveFocus();
    expect(list()).toBeNull();
  });
});

describe('a form told which new tags the cook asks to create (#448)', () => {
  const asks = (onlyAsked: boolean, asked: string[] = []) => ({
    onlyAsked,
    has: (name: string) => asked.includes(name),
    ask: vi.fn<(name: string) => void>(),
    forget: vi.fn<(name: string) => void>(),
  });

  it('is told of one typed and created, and not of one there is', () => {
    const newTags = asks(true);
    renderTags([draftTag('')], KNOWN, newTags);
    type('Citrus thing');
    create('Citrus thing');
    expect(newTags.ask.mock.calls).toEqual([['Citrus thing']]);
    type('French');
    expect(newTags.forget).toHaveBeenLastCalledWith('Citrus thing');
    expect(newTags.ask).toHaveBeenCalledTimes(1);
  });

  it('is not told while whether the tag is new is not known', () => {
    const newTags = asks(true);
    renderTags([draftTag('')], { ...KNOWN, complete: false }, newTags);
    type('Citrus thing');
    fireEvent.click(screen.getByRole('button', { name: 'Use tag “Citrus thing”' }));
    expect(box()).toHaveValue('Citrus thing');
    expect(newTags.ask).not.toHaveBeenCalled();
  });

  it('offers to create one already on the form, until asked for', () => {
    const newTags = asks(true, ['Picnic']);
    renderTags([draftTag('Citrus thing'), draftTag('Picnic'), draftTag('Cakes')], KNOWN, newTags);
    expect(screen.getAllByRole('button', { name: /^Create tag/ })).toHaveLength(1);
    create('Citrus thing');
    expect(newTags.ask.mock.calls).toEqual([['Citrus thing']]);
    expect(box()).toHaveFocus();
    fireEvent.click(screen.getByRole('button', { name: 'Remove tag 2' }));
    expect(newTags.forget.mock.calls).toEqual([['Picnic']]);
  });

  it('offers nothing where every new tag is created anyway', () => {
    renderTags([draftTag('Citrus thing')], KNOWN, asks(false));
    expect(screen.queryByRole('button', { name: /^Create tag/ })).toBeNull();
  });
});
