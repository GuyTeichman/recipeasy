import { act, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type {
  RecipeSummaryOut,
  ShelfLayoutSetting,
  TagNodeOut,
  VariantListEntryOut,
} from '../api/generated/recipeasy.schemas';
import { reportReachable, resetConnection } from '../offline/connection';
import { RECENT_PICKS_KEY, VIEW_KEY } from '../shelves/storage';
import { fakeApi } from '../test/fakeApi';
import { renderApp } from '../test/render';
import { recipeSummary, tagOut, variantListEntry } from '../test/builders';

// The Recipes page's shelves (#285), with invented recipes on a small hierarchy shaped like the
// starter tags: Ganache sits under Frostings and Fillings; Layer cakes and Cheesecakes under Cakes.

const tag = (id: string, name: string, parents: string[] = [], kind = 'type'): TagNodeOut => ({
  id,
  name,
  kind: kind as TagNodeOut['kind'],
  parents,
});
const TAGS = [
  tag('cakes', 'Cakes'),
  tag('layer', 'Layer cakes', ['cakes']),
  tag('cheese', 'Cheesecakes', ['cakes']),
  tag('frostings', 'Frostings'),
  tag('fillings', 'Fillings'),
  tag('ganache', 'Ganache', ['frostings', 'fillings']),
  tag('sauces', 'Sauces'),
  tag('french', 'French', [], 'cuisine'),
];
const tagFor = (id: string) => {
  const { name, kind } = TAGS.find((t) => t.id === id)!;
  return tagOut({ id, name, kind });
};

function recipe(id: string, title: string, tags: string[], updated: string): RecipeSummaryOut {
  return recipeSummary({
    id,
    title,
    tags: tags.map(tagFor),
    updated_at: updated,
  });
}

const RECIPES = [
  recipe('sponge', 'Invented sponge', ['layer'], '2026-03-01T00:00:00Z'),
  recipe('basque', 'Invented basque cheesecake', ['cheese', 'french'], '2026-05-01T00:00:00Z'),
  recipe('ganache', 'Invented ganache', ['ganache'], '2026-04-01T00:00:00Z'),
  recipe('caramel', 'Invented caramel sauce', ['sauces'], '2026-02-01T00:00:00Z'),
  recipe('toast', 'Invented toast', [], '2026-01-01T00:00:00Z'),
];
// A variant of the sponge whose patch adds Ganache: its own card, filed by its own tags.
const VARIANTS: VariantListEntryOut[] = [
  variantListEntry({
    id: 'mocha',
    recipe_id: 'sponge',
    name: 'Invented mocha sponge',
    base_title: 'Invented sponge',
    tags: ['ganache', 'layer'].map(tagFor),
    created_at: '2026-06-01T00:00:00Z',
    updated_at: '2026-06-01T00:00:00Z',
  }),
];

function serve(layout: ShelfLayoutSetting = { order: [], hidden: [] }, tags = TAGS) {
  let stored = layout;
  return fakeApi({
    'GET /api/recipes': () => [200, RECIPES],
    'GET /api/variants': () => [200, VARIANTS],
    'GET /api/tags': () => [200, tags],
    'GET /api/settings/shelves': () => [200, stored],
    'PUT /api/settings/shelves': (body) => {
      stored = body as ShelfLayoutSetting;
      return [200, stored];
    },
  });
}

/** Each shelf on screen: its heading's text and its cards' titles. */
function shelvesShown() {
  return screen.queryAllByRole('region').flatMap((section) => {
    const heading = section.querySelector('h2');
    if (heading === null) return [];
    const titles = [...section.querySelectorAll('.shelf-card-title')].map((t) => t.textContent);
    return [[heading.textContent, titles]];
  });
}

afterEach(() => {
  vi.restoreAllMocks();
  resetConnection();
});

describe('recipe shelves', () => {
  it('shelves every recipe and variant on each top tag it reaches, newest first', async () => {
    serve();
    renderApp('/');
    await screen.findByRole('heading', { name: /Cakes/ });
    // The default order (Cakes … Frostings, Fillings, Sauces), Untagged last. The mocha sponge
    // reaches Cakes through Layer cakes and both component shelves through Ganache. Newer than its
    // original, it still follows it on Cakes (#385); where the original is not, it sorts by itself.
    expect(shelvesShown()).toEqual([
      ['Cakes 3', ['Invented basque cheesecake', 'Invented sponge', 'Invented mocha sponge']],
      ['Frostings 2', ['Invented mocha sponge', 'Invented ganache']],
      ['Fillings 2', ['Invented mocha sponge', 'Invented ganache']],
      ['Sauces 1', ['Invented caramel sauce']],
      ['Not sorted yet 1', ['Invented toast']],
    ]);
    // A shelf's title opens its tag's page; Untagged has none.
    expect(screen.getByRole('link', { name: 'Cakes' })).toHaveAttribute('href', '/shelves/cakes');
    expect(screen.queryByRole('link', { name: 'Not sorted yet' })).toBeNull();
    // A variant's card opens its page and names its base.
    const mocha = screen.getAllByRole('link', { name: /Invented mocha sponge/ })[0]!;
    expect(mocha).toHaveAttribute('href', '/recipes/sponge/variants/mocha');
    expect(mocha).toHaveTextContent('Variant of Invented sponge');
  });

  it("follows the cook's order and leaves hidden shelves out", async () => {
    serve({ order: ['sauces', 'fillings'], hidden: ['frostings', 'untagged'] });
    renderApp('/');
    await screen.findByRole('heading', { name: /Sauces/ });
    expect(shelvesShown().map(([name]) => name)).toEqual(['Sauces 1', 'Fillings 2', 'Cakes 3']);
  });

  it('arranges the shelves in place with up and down buttons and a Show box, saved on the server (#388)', async () => {
    const calls = serve();
    renderApp('/');
    const arrange = await screen.findByRole('button', { name: 'Arrange' });
    // In the toolbar, beside the views and the filter, not in a fold under the last shelf.
    expect(arrange.closest('.recipes-toolbar')).not.toBeNull();
    expect(screen.queryByRole('checkbox', { name: 'Show Cakes' })).toBeNull();
    // Focused first, as a tap or a click does in a browser (not in jsdom).
    arrange.focus();
    fireEvent.click(arrange);
    // The same button leaves the mode, so the keyboard stays where it was.
    const done = screen.getByRole('button', { name: 'Done arranging' });
    expect(done).toBe(arrange);
    expect(done).toHaveFocus();
    // The shelves themselves take the controls; their 🎲 and Suggest tags wait meanwhile.
    expect(screen.queryByRole('button', { name: /Lucky pick from/ })).toBeNull();
    const cakes = screen.getByRole('region', { name: 'Cakes 3' });
    expect(within(cakes).getByRole('checkbox', { name: 'Show Cakes' })).toBeChecked();
    expect(
      within(cakes)
        .getAllByRole('link')
        .map((link) => link.textContent),
    ).toHaveLength(3);

    const up = screen.getByRole('button', { name: 'Move Sauces up' });
    fireEvent.click(up);
    await waitFor(() => expect(shelvesShown()[2]?.[0]).toBe('Sauces 1'));
    // The button that moved keeps the focus, so another press moves it on.
    expect(screen.getByRole('button', { name: 'Move Sauces up' })).toHaveFocus();
    expect(calls.filter((c) => c.method === 'PUT').map((c) => c.body)).toEqual([
      // Every shelf, Sauces swapped with Fillings; none hidden. Untagged, not moved, stays last.
      { order: ['cakes', 'frostings', 'sauces', 'fillings'], hidden: [] },
    ]);

    // Hidden, a shelf stays in sight while arranging, dimmed and marked, without its cards.
    fireEvent.click(screen.getByRole('checkbox', { name: 'Show Cakes' }));
    await waitFor(() => expect(shelvesShown()[0]).toEqual(['Cakes 3 hidden', []]));
    expect(screen.getByRole('region', { name: 'Cakes 3 hidden' })).toHaveClass('shelf-hidden');
    expect(screen.getByRole('checkbox', { name: 'Show Cakes' })).not.toBeChecked();
    await waitFor(() =>
      expect(calls.filter((c) => c.method === 'PUT').at(-1)?.body).toEqual({
        order: ['cakes', 'frostings', 'sauces', 'fillings'],
        hidden: ['cakes'],
      }),
    );
    const leave = screen.getByRole('button', { name: 'Done arranging' });
    leave.focus();
    fireEvent.click(leave);
    expect(shelvesShown().map(([name]) => name)).toEqual([
      'Frostings 2',
      'Sauces 1',
      'Fillings 2',
      'Not sorted yet 1',
    ]);
    expect(screen.getByRole('button', { name: 'Arrange' })).toHaveFocus();
    expect(screen.queryByRole('checkbox', { name: 'Show Frostings' })).toBeNull();

    // Back to the default: the layout is unset.
    fireEvent.click(screen.getByRole('button', { name: 'Arrange' }));
    fireEvent.click(screen.getByRole('button', { name: /Back to the default order/ }));
    await waitFor(() => expect(shelvesShown()[0]?.[0]).toBe('Cakes 3'));
    expect(calls.filter((c) => c.method === 'PUT').at(-1)?.body).toEqual({ order: [], hidden: [] });
  });

  it('folds the shelves with nothing on them into one group while arranging, counting every recipe', async () => {
    // Two top tags no recipe is under yet: Breads (in the default order, after Cakes) and Soups.
    const calls = serve({ order: [], hidden: [] }, [
      ...TAGS,
      tag('breads', 'Breads'),
      tag('soups', 'Soups'),
    ]);
    renderApp('/?tag=french');
    fireEvent.click(await screen.findByRole('button', { name: 'Arrange' }));
    // Arranging places the shelves themselves, so the counts are every recipe's, whatever the filter.
    expect(shelvesShown().map(([name]) => name)).toEqual([
      'Cakes 3',
      'Frostings 2',
      'Fillings 2',
      'Sauces 1',
      'Not sorted yet 1',
    ]);
    const group = screen.getByRole('button', { name: '2 empty shelves' });
    expect(group).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(group);
    expect(group).toHaveAttribute('aria-expanded', 'true');
    expect(shelvesShown().slice(-2)).toEqual([
      ['Breads 0 empty', []],
      ['Soups 0 empty', []],
    ]);
    // Still one place in the whole order: Breads goes above Cakes, the top, and the focus to its down.
    const up = screen.getByRole('button', { name: 'Move Breads up' });
    up.focus();
    fireEvent.click(up);
    await waitFor(() =>
      expect(calls.filter((c) => c.method === 'PUT').map((c) => c.body)).toEqual([
        { order: ['breads', 'cakes', 'frostings', 'fillings', 'sauces', 'soups'], hidden: [] },
      ]),
    );
    expect(screen.getByRole('button', { name: 'Move Breads up' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Move Breads down' })).toHaveFocus();
  });

  it('leaves arranging when the view changes', async () => {
    serve();
    renderApp('/');
    fireEvent.click(await screen.findByRole('button', { name: 'Arrange' }));
    expect(screen.getByRole('button', { name: 'Done arranging' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('link', { name: 'List' }));
    await waitFor(() => expect(document.querySelector('.recipe-list')).not.toBeNull());
    fireEvent.click(screen.getByRole('link', { name: 'Shelves' }));
    expect(await screen.findByRole('button', { name: 'Arrange' })).toBeInTheDocument();
    expect(screen.queryByRole('checkbox', { name: 'Show Cakes' })).toBeNull();
  });

  it('needs a connection to arrange, as before', async () => {
    serve();
    renderApp('/');
    fireEvent.click(await screen.findByRole('button', { name: 'Arrange' }));
    expect(screen.getByRole('checkbox', { name: 'Show Cakes' })).toBeInTheDocument();
    act(() => reportReachable(false));
    expect(screen.getByText('Arranging the shelves needs a connection.')).toBeInTheDocument();
    expect(screen.queryByRole('checkbox', { name: 'Show Cakes' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Move Sauces up' })).toBeNull();
  });

  it('has no Arrange in the list view, only the filter', async () => {
    serve();
    renderApp('/?view=list');
    await waitFor(() => expect(document.querySelector('.recipe-list')).not.toBeNull());
    expect(screen.queryByRole('button', { name: 'Arrange' })).toBeNull();
    expect(screen.getByRole('button', { name: 'Filter' })).toBeInTheDocument();
  });

  it('sends taps one save at a time, the server ending on the last', async () => {
    let release: () => void = () => {};
    let stored: ShelfLayoutSetting = { order: [], hidden: [] };
    const calls = fakeApi({
      'GET /api/recipes': () => [200, RECIPES],
      'GET /api/variants': () => [200, VARIANTS],
      'GET /api/tags': () => [200, TAGS],
      'GET /api/settings/shelves': () => [200, stored],
      // The first save is held until released, while two more taps come.
      'PUT /api/settings/shelves': (body) =>
        new Promise((resolve) => {
          release = () => {
            stored = body as ShelfLayoutSetting;
            resolve([200, stored]);
          };
        }),
    });
    renderApp('/');
    fireEvent.click(await screen.findByRole('button', { name: 'Arrange' }));
    const puts = () => calls.filter((c) => c.method === 'PUT').map((c) => c.body);
    fireEvent.click(screen.getByRole('checkbox', { name: 'Show Sauces' }));
    await waitFor(() => expect(puts()).toEqual([{ order: [], hidden: ['sauces'] }]));
    // Two more taps while that save is on its way: each shows at once, nothing more is sent yet.
    fireEvent.click(screen.getByRole('checkbox', { name: 'Show Cakes' }));
    // That one shelf's name is quoted, so the label reads as a name (#388).
    expect(screen.getByRole('button', { name: 'Move “Not sorted yet” up' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Move “Not sorted yet” down' })).toBeDisabled();
    fireEvent.click(screen.getByRole('checkbox', { name: 'Show “Not sorted yet”' }));
    await waitFor(() =>
      expect(shelvesShown().map(([name]) => name)).toEqual([
        'Cakes 3 hidden',
        'Frostings 2',
        'Fillings 2',
        'Sauces 1 hidden',
        'Not sorted yet 1 hidden',
      ]),
    );
    expect(puts()).toHaveLength(1);
    release();
    // The middle tap is skipped for the last, which goes once the first is back.
    await waitFor(() => expect(puts()).toHaveLength(2));
    expect(puts()[1]).toEqual({ order: [], hidden: ['sauces', 'cakes', 'untagged'] });
    release();
    await waitFor(() => expect(stored.hidden).toEqual(['sauces', 'cakes', 'untagged']));
    fireEvent.click(screen.getByRole('button', { name: 'Done arranging' }));
    expect(shelvesShown().map(([name]) => name)).toEqual(['Frostings 2', 'Fillings 2']);
  });

  it('says so when a change cannot be saved, and shows the stored layout again', async () => {
    fakeApi({
      'GET /api/recipes': () => [200, RECIPES],
      'GET /api/variants': () => [200, VARIANTS],
      'GET /api/tags': () => [200, TAGS],
      'GET /api/settings/shelves': () => [200, { order: [], hidden: [] }],
      'PUT /api/settings/shelves': () => [500, { detail: 'boom' }],
    });
    renderApp('/');
    fireEvent.click(await screen.findByRole('button', { name: 'Arrange' }));
    fireEvent.click(screen.getByRole('checkbox', { name: 'Show Cakes' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not save the shelves');
    await waitFor(() => expect(shelvesShown()[0]?.[0]).toBe('Cakes 3'));
    expect(screen.getByRole('checkbox', { name: 'Show Cakes' })).toBeChecked();
  });

  it('offers no arranging when the stored layout could not be read', async () => {
    // Arranged from the default, a tap would save over the cook's layout.
    fakeApi({
      'GET /api/recipes': () => [200, RECIPES],
      'GET /api/variants': () => [200, VARIANTS],
      'GET /api/tags': () => [200, TAGS],
      'GET /api/settings/shelves': () => [502, { detail: 'Bad Gateway' }],
    });
    renderApp('/');
    await screen.findByRole('heading', { name: /Cakes/ });
    expect(screen.queryByRole('button', { name: 'Arrange' })).toBeNull();
    expect(screen.getByRole('alert')).toHaveTextContent('Could not load the shelf layout');
  });

  it('reads a variant list saved offline before shelves, without tags', async () => {
    const { tags: _tags, updated_at: _updated, ...old } = VARIANTS[0]!;
    fakeApi({
      'GET /api/recipes': () => [200, RECIPES],
      'GET /api/variants': () => [200, [old]],
      'GET /api/tags': () => [200, TAGS],
      'GET /api/settings/shelves': () => [200, { order: [], hidden: [] }],
    });
    renderApp('/');
    await screen.findByRole('heading', { name: /Not sorted yet/ });
    expect(shelvesShown().at(-1)).toEqual([
      'Not sorted yet 2',
      // As old as it was made (June), so before the toast.
      ['Invented mocha sponge', 'Invented toast'],
    ]);
  });

  it('narrows the shelves to the chosen tags, and carries them to the other views', async () => {
    serve();
    renderApp('/?tag=french');
    await screen.findByRole('heading', { name: /Cakes/ });
    expect(shelvesShown()).toEqual([['Cakes 1', ['Invented basque cheesecake']]]);
    // With the sheet closed, the button counts them and each chosen tag shows, to take off.
    expect(screen.getByRole('button', { name: 'Filter, 1 tag chosen' })).toHaveTextContent(
      'Filter1',
    );
    const chosen = screen.getByRole('list', { name: 'Chosen tags' });
    expect(within(chosen).getByRole('listitem')).toHaveTextContent('French');
    const views = screen.getByRole('navigation', { name: 'View' });
    expect(within(views).getByRole('link', { name: 'List' })).toHaveAttribute(
      'href',
      '/?view=list&tag=french',
    );
    expect(within(views).getByRole('link', { name: 'Matrix' })).toHaveAttribute(
      'href',
      '/matrix?tag=french',
    );
    // And onto a shelf's page.
    expect(screen.getByRole('link', { name: 'Cakes' })).toHaveAttribute(
      'href',
      '/shelves/cakes?tag=french',
    );
    fireEvent.click(screen.getByRole('button', { name: 'Remove French from the filter' }));
    await waitFor(() => expect(shelvesShown()).toHaveLength(5));
    expect(screen.queryByRole('list', { name: 'Chosen tags' })).toBeNull();
    expect(screen.getByRole('button', { name: 'Filter' })).toHaveFocus();
  });

  it('chooses the tags in a sheet opened from the toolbar (#388)', async () => {
    serve();
    renderApp('/');
    const filter = await screen.findByRole('button', { name: 'Filter' });
    expect(filter.closest('.recipes-toolbar')).not.toBeNull();
    expect(filter).toHaveAttribute('aria-haspopup', 'dialog');
    expect(filter).toHaveAttribute('aria-expanded', 'false');
    // No fold of checkboxes on the page itself any more.
    expect(screen.queryByRole('checkbox', { name: 'French' })).toBeNull();
    // Focused first, as a tap or a click does in a browser (not in jsdom).
    filter.focus();
    fireEvent.click(filter);
    const sheet = screen.getByRole('dialog', { name: 'Filter by tag' });
    expect(filter).toHaveAttribute('aria-expanded', 'true');
    fireEvent.click(within(sheet).getByRole('checkbox', { name: 'French' }));
    // Applied at once, behind the sheet.
    await waitFor(() =>
      expect(shelvesShown()).toEqual([['Cakes 1', ['Invented basque cheesecake']]]),
    );
    expect(within(sheet).getByRole('checkbox', { name: 'French' })).toBeChecked();
    fireEvent.click(within(sheet).getByRole('button', { name: 'Done' }));
    expect(screen.queryByRole('dialog')).toBeNull();
    const counted = screen.getByRole('button', { name: 'Filter, 1 tag chosen' });
    expect(counted).toHaveFocus();
    // Escape closes it too; Clear tags inside empties the filter.
    fireEvent.click(counted);
    fireEvent.click(
      within(screen.getByRole('dialog', { name: 'Filter by tag' })).getByRole('button', {
        name: 'Clear tags',
      }),
    );
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(screen.queryByRole('dialog')).toBeNull();
    await waitFor(() => expect(shelvesShown()).toHaveLength(5));
    expect(screen.getByRole('button', { name: 'Filter' })).toHaveFocus();
  });

  it('remembers the view last used on this device', async () => {
    serve();
    const first = renderApp('/');
    await screen.findByRole('heading', { name: /Cakes/ });
    fireEvent.click(screen.getByRole('link', { name: 'List' }));
    await waitFor(() => expect(document.querySelector('.recipe-list')).not.toBeNull());
    expect(localStorage.getItem(VIEW_KEY)).toBe('list');
    first.unmount();

    renderApp('/');
    await waitFor(() => expect(document.querySelector('.recipe-list')).not.toBeNull());
    expect(screen.queryByRole('heading', { name: /Cakes/ })).toBeNull();
    const views = screen.getByRole('navigation', { name: 'View' });
    expect(within(views).getByRole('link', { name: 'List' })).toHaveAttribute(
      'aria-current',
      'page',
    );
  });
});

describe("I'm feeling lucky", () => {
  it('picks from the visible shelves only, and offers another', async () => {
    // Cakes, Frostings and Untagged hidden: left are Fillings (mocha sponge, ganache) and Sauces
    // (caramel). The mocha sponge is on a visible shelf, so it may be picked though Cakes is hidden.
    serve({ order: [], hidden: ['cakes', 'frostings', 'untagged'] });
    renderApp('/');
    await screen.findByRole('heading', { name: /Fillings/ });
    const seen = new Set<string>();
    for (const r of [0, 0.4, 0.99]) {
      vi.spyOn(Math, 'random').mockReturnValue(r);
      localStorage.removeItem(RECENT_PICKS_KEY);
      fireEvent.click(screen.getByRole('button', { name: "I'm feeling lucky" }));
      seen.add(pick()!);
    }
    // In the order the shelves list them, each once: Fillings', then Sauces'.
    expect([...seen]).toEqual([
      'Invented mocha sponge',
      'Invented ganache',
      'Invented caramel sauce',
    ]);

    // Try another avoids the last pick: from three, with the first just shown, the next is drawn
    // from the other two.
    vi.spyOn(Math, 'random').mockReturnValue(0);
    localStorage.removeItem(RECENT_PICKS_KEY);
    fireEvent.click(screen.getByRole('button', { name: "I'm feeling lucky" }));
    expect(pick()).toBe('Invented mocha sponge');
    fireEvent.click(screen.getByRole('button', { name: 'Try another' }));
    expect(pick()).toBe('Invented ganache');
    expect(JSON.parse(localStorage.getItem(RECENT_PICKS_KEY)!)).toEqual([
      '/recipes/ganache',
      '/recipes/sponge/variants/mocha',
    ]);
  });

  it("draws from one shelf with that shelf's 🎲, within the chosen tags", async () => {
    serve();
    localStorage.removeItem(RECENT_PICKS_KEY);
    renderApp('/?tag=layer');
    await screen.findByRole('heading', { name: /Cakes/ });
    // Only the sponge and its mocha variant are layer cakes, the Basque cheesecake not: the first
    // draw takes the first of the two, the second the other, as it avoids the last pick.
    const picks = [0, 0].map((r) => {
      vi.spyOn(Math, 'random').mockReturnValue(r);
      fireEvent.click(screen.getByRole('button', { name: 'Lucky pick from Cakes' }));
      return pick();
    });
    expect(picks).toEqual(['Invented sponge', 'Invented mocha sponge']);
    expect(screen.getByRole('region', { name: 'Lucky pick' })).toHaveTextContent('From Cakes');
    fireEvent.click(screen.getByRole('button', { name: 'Close' }));
    expect(screen.queryByRole('region', { name: 'Lucky pick' })).toBeNull();
  });
});

describe('a shelf of one recipe', () => {
  it('has no 🎲: there is nothing to pick between (#388)', async () => {
    serve();
    renderApp('/');
    await screen.findByRole('heading', { name: /Cakes/ });
    const dice = screen.getAllByRole('button', { name: /^Lucky pick from / });
    expect(dice.map((button) => button.getAttribute('aria-label'))).toEqual([
      'Lucky pick from Cakes',
      'Lucky pick from Frostings',
      'Lucky pick from Fillings',
    ]);
  });

  it('has none either once the chosen tags leave it one', async () => {
    serve();
    renderApp('/?tag=french');
    await screen.findByRole('heading', { name: /Cakes/ });
    // Only the Basque cheesecake is French.
    expect(shelvesShown()).toEqual([['Cakes 1', ['Invented basque cheesecake']]]);
    expect(screen.queryByRole('button', { name: /^Lucky pick from / })).toBeNull();
    // Nor is the page's own 🎲 offered for one recipe in all.
    expect(screen.queryByRole('button', { name: "I'm feeling lucky" })).toBeNull();
  });

  it("has no I'm feeling lucky on a tag's page with one recipe, as on one with more", async () => {
    serve();
    renderApp('/shelves/cheese');
    expect(await screen.findByRole('heading', { level: 1 })).toHaveTextContent('Cheesecakes');
    expect(shelvesShown()).toEqual([['All 1', ['Invented basque cheesecake']]]);
    expect(screen.queryByRole('button', { name: "I'm feeling lucky" })).toBeNull();
  });
});

describe('a shelf page', () => {
  it('shows a sub-shelf per tag under it, then the rest', async () => {
    serve();
    renderApp('/shelves/cakes');
    expect(await screen.findByRole('heading', { level: 1 })).toHaveTextContent('Cakes');
    expect(shelvesShown()).toEqual([
      ['Cheesecakes 1', ['Invented basque cheesecake']],
      ['Layer cakes 2', ['Invented sponge', 'Invented mocha sponge']],
    ]);
    expect(screen.getByRole('link', { name: 'Layer cakes' })).toHaveAttribute(
      'href',
      '/shelves/layer',
    );
    expect(screen.getByRole('link', { name: 'All recipes' })).toHaveAttribute('href', '/');
  });

  it('draws from everything under the tag', async () => {
    serve();
    renderApp('/shelves/frostings');
    await screen.findByRole('heading', { name: /Ganache/ });
    vi.spyOn(Math, 'random').mockReturnValue(0.99);
    fireEvent.click(screen.getByRole('button', { name: "I'm feeling lucky" }));
    expect(screen.getByRole('region', { name: 'Lucky pick' })).toHaveTextContent('From Frostings');
    expect(pick()).toBe('Invented ganache');
  });

  it('filters by tag from the same Filter button and sheet (#388)', async () => {
    serve();
    renderApp('/shelves/cakes');
    await screen.findByRole('heading', { name: /Layer cakes/ });
    // No view switch or Arrange here: the filter alone.
    expect(screen.queryByRole('navigation', { name: 'View' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Arrange' })).toBeNull();
    const filter = screen.getByRole('button', { name: 'Filter' });
    filter.focus();
    fireEvent.click(filter);
    const sheet = screen.getByRole('dialog', { name: 'Filter by tag' });
    fireEvent.click(within(sheet).getByRole('checkbox', { name: 'French' }));
    fireEvent.click(within(sheet).getByRole('button', { name: 'Done' }));
    await waitFor(() =>
      expect(shelvesShown()).toEqual([['Cheesecakes 1', ['Invented basque cheesecake']]]),
    );
    expect(screen.getByRole('button', { name: 'Filter, 1 tag chosen' })).toHaveFocus();
    expect(screen.getByRole('list', { name: 'Chosen tags' })).toHaveTextContent('French');
    // The way back keeps the filter, and says so (#391): it no longer leads to all the recipes.
    expect(screen.queryByRole('link', { name: 'All recipes' })).toBeNull();
    expect(screen.getByRole('link', { name: 'Recipes tagged French' })).toHaveAttribute(
      'href',
      '/?tag=french',
    );
  });

  it('names up to three chosen tags in its way back, then how many more (#391)', async () => {
    serve();
    renderApp('/shelves/frostings?tag=layer&tag=cheese&tag=french&tag=ganache&tag=sauces');
    await screen.findByRole('heading', { level: 1, name: 'Frostings' });
    expect(
      screen.getByRole('link', {
        name: 'Recipes tagged Layer cakes, Cheesecakes, French and 2 more',
      }),
    ).toHaveAttribute('href', '/?tag=layer&tag=cheese&tag=french&tag=ganache&tag=sauces');
  });

  it('names two chosen tags as a list', async () => {
    serve();
    renderApp('/shelves/cakes?tag=french&tag=layer');
    await screen.findByRole('heading', { level: 1, name: 'Cakes' });
    expect(
      screen.getByRole('link', { name: 'Recipes tagged French and Layer cakes' }),
    ).toHaveAttribute('href', '/?tag=french&tag=layer');
  });

  it('leads to all the recipes when the only chosen tag is unknown', async () => {
    serve();
    renderApp('/shelves/cakes?tag=gone');
    await screen.findByRole('heading', { level: 1, name: 'Cakes' });
    // The Recipes page ignores a tag nothing is under, as this page does.
    expect(screen.getByRole('link', { name: 'All recipes' })).toHaveAttribute('href', '/?tag=gone');
  });

  it('says so for a tag that is gone', async () => {
    serve();
    renderApp('/shelves/gone');
    expect(await screen.findByRole('heading', { name: 'No such shelf' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'All recipes' })).toHaveAttribute('href', '/');
  });
});

function pick() {
  return within(screen.getByRole('region', { name: 'Lucky pick' }))
    .getByRole('link')
    .querySelector('.shelf-card-title')?.textContent;
}
