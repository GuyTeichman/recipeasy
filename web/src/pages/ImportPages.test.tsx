import { QueryClient } from '@tanstack/react-query';
import { act, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type {
  Draft,
  DraftLine,
  ImportJobOut,
  ReadingOut,
  RecipeOut,
} from '../api/generated/recipeasy.schemas';
import { NOT_READ_ERROR } from '../import-review/review';
import { type Call, fakeApi, type Routes } from '../test/fakeApi';
import { editLine, openMore } from '../test/lines';
import { renderApp, stubFetch } from '../test/render';
import { settled } from '../test/settled';
import { summary } from '../test/importVariants';
import { UNITS } from '../test/units';
import { REPLACE_QUESTION, REPLACE_TYPED_QUESTION } from '../import-review/extract';
import { REMOVE_IMPORT_PHOTO_QUESTION } from '../import-review/ImportPhoto';
import { DISCARD_IMPORT_QUESTION } from './ImportReviewPage';
import { DISCARD_CHANGES_QUESTION } from '../import-review/ImportReview';
import { DISCARD_QUESTION } from '../recipe-form/useUnsavedChangesWarning';
import { importJob, NO_READING, variantListEntry, variantSummary } from '../test/builders';

afterEach(() => vi.restoreAllMocks());

const INGREDIENTS = [
  { id: 'i-flour', name: 'Plain flour', aliases: [] },
  { id: 'i-pate', name: 'Pâte', aliases: [] },
  { id: 'i-pate2', name: 'Pâté', aliases: [] },
  { id: 'i-sugar', name: 'Caster sugar', aliases: [] },
];

/** An invented page's draft: one line matched, one tied, one only similar to the catalogue. */
function draft(): Draft {
  return {
    title: 'Test oat bars',
    work_time_s: 600,
    source: 'https://recipes.example.test/oat-bars',
    region: 'us',
    region_inferred: true,
    region_clues: ['cups'],
    image_url: 'https://img.example.test/oat-bars.jpg',
    confidence: { work_time_s: 'medium' },
    lines: [
      {
        text: '2 cups plain flour',
        quantity_text: '2 cups',
        quantity: 2,
        unit: 'us_cup',
        name: 'plain flour',
        ingredient_id: 'i-flour',
        confidence: { unit: 'medium' },
      },
      {
        text: '100 g pate',
        quantity_text: '100 g',
        quantity: 100,
        unit: 'g',
        name: 'pate',
        candidates: [
          { ingredient_id: 'i-pate', score: 1 },
          { ingredient_id: 'i-pate2', score: 1 },
        ],
        confidence: { ingredient: 'low' },
      },
      {
        text: '1 dragonfruit, chopped',
        quantity_text: '1',
        quantity: 1,
        name: 'dragonfruit',
        prep_note: 'chopped',
        candidates: [{ ingredient_id: 'i-sugar', score: 0.41 }],
        new_ingredient_name: 'Dragonfruit',
        confidence: { ingredient: 'low' },
      },
    ],
    steps: [{ text: 'Bake <b>until</b> golden.' }],
  };
}

function job(overrides: Partial<ImportJobOut> = {}): ImportJobOut {
  return importJob({
    id: 'j1',
    status: 'review',
    source_kind: 'url',
    source_url: 'https://recipes.example.test/oat-bars',
    final_url: 'https://recipes.example.test/oat-bars',
    original_url: '/api/imports/j1/original',
    media_type: 'text/html',
    charset: 'utf-8',
    draft_version: 1,
    draft: draft(),
    recipe_id: null,
    created_at: '2026-12-01T10:00:00Z',
    updated_at: '2026-12-01T10:00:00Z',
    ...overrides,
  });
}

function savedRecipe(): RecipeOut {
  return { id: 'r-new', warnings: [] } as unknown as RecipeOut;
}

const NOTHING_TO_CHECK = {
  flour_g: null,
  checked: [],
  not_checked_reason: null,
  hints: [],
  unweighed: [],
};

function reviewRoutes(extra: Routes = {}, answer: ImportJobOut = job()): Routes {
  return {
    'GET /api/units': () => [200, UNITS],
    'GET /api/ingredients': () => [200, INGREDIENTS],
    'GET /api/recipes': () => [200, []],
    'GET /api/imports/j1': () => [200, answer],
    'GET /api/imports/j1/text': () => [
      200,
      'Test oat bars\n<script>alert(1)</script> Bake until golden.',
    ],
    'GET /api/quantity-text': () => [200, { quantity: null, problem: null }],
    'POST /api/quantity-checks': () => [200, NOTHING_TO_CHECK],
    'GET /api/imports': () => [200, []],
    'GET /api/recipes/r-new/view': () => [404, { detail: 'not in this test' }],
    ...extra,
  };
}

/**
 * Every request that is not a read. The review also asks for a check of its amounts once its lines have been still for
 * 400 ms, by POST though it changes nothing: whether that has gone out yet depends on how fast the test runs.
 */
const changes = (calls: Call[]) =>
  calls.filter((c) => c.method !== 'GET' && c.path !== '/api/quantity-checks');

const ingredient = (n: number) => screen.getByRole('listitem', { name: `Ingredient ${n}` });

/** "Discard changes" in the review's "More actions" menu, opened for it (#485). */
function discardItem() {
  const more = screen.getByRole('button', { name: 'More actions' });
  if (more.getAttribute('aria-expanded') !== 'true') fireEvent.click(more);
  return screen.getByRole('menuitem', { name: /^Discard changes/ });
}
const discardChanges = () => fireEvent.click(discardItem());
/** Whether there is something to discard; the menu is closed again. */
function canDiscard() {
  const item = discardItem();
  const can = item.getAttribute('aria-disabled') !== 'true';
  fireEvent.keyDown(item, { key: 'Escape' });
  return can;
}

describe('a review whose lists or import fail to load again', () => {
  it('keeps what was typed when every background reload fails', async () => {
    fakeApi(reviewRoutes());
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    renderApp('/imports/j1', queryClient);
    fireEvent.change(await screen.findByLabelText('Title'), { target: { value: 'Half-typed' } });

    stubFetch(500, { detail: 'down' });
    await act(() => queryClient.refetchQueries());

    expect(queryClient.getQueryState(['/api/imports/j1'])?.status).toBe('error');
    expect(queryClient.getQueryState(['/api/ingredients'])?.status).toBe('error');
    expect(screen.getByLabelText('Title')).toHaveValue('Half-typed');
    expect(screen.queryByText(/Could not load the (import|ingredients)/)).toBeNull();
  });

  it('keeps what was typed while units and recipes that never loaded are asked for again', async () => {
    const down = vi
      .fn<() => [number, unknown] | Promise<[number, unknown]>>()
      .mockReturnValueOnce([500, {}])
      .mockReturnValueOnce([500, {}])
      .mockReturnValue(new Promise(() => {}));
    fakeApi(reviewRoutes({ 'GET /api/units': down, 'GET /api/recipes': down }));
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    renderApp('/imports/j1', queryClient);
    fireEvent.change(await screen.findByLabelText('Title'), { target: { value: 'Half-typed' } });

    // As coming back to the tab does.
    act(() => void queryClient.refetchQueries({ queryKey: ['/api/units'] }));
    await waitFor(() => expect(down).toHaveBeenCalledTimes(3));
    expect(screen.getByLabelText('Title')).toHaveValue('Half-typed');
  });

  it('says so when the import never loaded', async () => {
    fakeApi(reviewRoutes({ 'GET /api/imports/j1': () => [500, { detail: 'down' }] }));
    renderApp('/imports/j1');
    expect(await screen.findByText(/Could not load the import/)).toBeInTheDocument();
  });
});

describe('tags in the import review (#316)', () => {
  it('gives a tag the import read the kind it is stored with, and suggests the others', async () => {
    fakeApi(
      reviewRoutes(
        {
          'GET /api/tags': () => [
            200,
            [
              { id: 't-fr', name: 'French', kind: 'cuisine', parents: [] },
              { id: 't-tart', name: 'Tarts', kind: 'type', parents: [] },
            ],
          ],
        },
        job({ draft: { ...draft(), tags: [{ name: 'french', kind: 'type' }] } }),
      ),
    );
    const { router } = renderApp('/imports/j1');

    expect(await screen.findByText('Cuisine', { selector: '.tag-kind' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Add tag' }));
    fireEvent.focus(screen.getByRole('textbox', { name: 'Tag 2' }));
    expect(screen.getByRole('button', { name: 'Tarts Type' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Remove tag 2' }));

    // Shown so without being a change of the cook's: leaving asks nothing.
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
    fireEvent.click(screen.getByRole('link', { name: 'All imports' }));
    await waitFor(() => expect(router.state.location.pathname).toBe('/imports'));
    expect(confirm).not.toHaveBeenCalled();
  });

  it('text left in a tag box stops the save, and is no tag (#383)', async () => {
    const calls = fakeApi(reviewRoutes({ 'GET /api/tags': () => [200, []] }));
    renderApp('/imports/j1');
    fireEvent.click(await screen.findByRole('button', { name: 'Add tag' }));
    const tag = screen.getAllByRole('textbox', { name: /^Tag \d+$/ }).at(-1)!;
    fireEvent.change(tag, { target: { value: 'Cris' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save recipe' }));
    await waitFor(() => expect(tag).toHaveAttribute('aria-invalid', 'true'));
    expect(tag).toHaveValue('Cris');
    expect(changes(calls)).toEqual([]);
  });

  it('stores the tag with its own kind when progress is saved', async () => {
    const stored = job({ draft: { ...draft(), tags: [{ name: 'french', kind: 'type' }] } });
    const calls = fakeApi(
      reviewRoutes(
        {
          'GET /api/tags': () => [
            200,
            [{ id: 't-fr', name: 'French', kind: 'cuisine', parents: [] }],
          ],
          'PUT /api/imports/j1/draft': () => [200, stored],
        },
        stored,
      ),
    );
    renderApp('/imports/j1');
    await screen.findByText('Cuisine', { selector: '.tag-kind' });
    fireEvent.click(screen.getByRole('button', { name: 'Save draft' }));
    await waitFor(() =>
      expect(calls.find((c) => c.method === 'PUT')?.body).toMatchObject({
        tags: [{ name: 'french', kind: 'cuisine' }],
      }),
    );
  });
});

describe('import start page', () => {
  it('lists the imports waiting for review, flagging duplicates', async () => {
    fakeApi({
      'GET /api/imports': () => [
        200,
        [
          {
            id: 'j1',
            source_kind: 'url',
            title: 'Test oat bars',
            created_at: '2026-12-01T10:00:00Z',
            duplicates: 1,
          },
          {
            id: 'j2',
            source_kind: 'text',
            title: null,
            created_at: '2026-11-30T10:00:00Z',
            duplicates: 0,
          },
        ],
      ],
    });
    renderApp('/imports');

    const oatBars = await screen.findByRole('link', { name: 'Test oat bars' });
    expect(oatBars).toHaveAttribute('href', '/imports/j1');
    expect(oatBars.closest('li')).toHaveTextContent('Web page · 2026-12-01Also imported once more');
    const untitled = screen.getByRole('link', { name: 'Untitled import' });
    expect(untitled.closest('li')).not.toHaveTextContent('before');
  });

  it('imports a page by its address and opens its review', async () => {
    const calls = fakeApi(reviewRoutes({ 'POST /api/imports/url': () => [201, job()] }));
    const { router } = renderApp('/imports');

    fireEvent.change(await screen.findByLabelText('Address of the page'), {
      target: { value: ' https://recipes.example.test/oat-bars ' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Import' }));

    expect(await screen.findByRole('heading', { name: 'Review the import' })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe('/imports/j1');
    expect(calls.find((c) => c.method === 'POST')?.body).toEqual({
      url: 'https://recipes.example.test/oat-bars',
    });
  });

  it('says why a page was refused, on the address', async () => {
    fakeApi({
      'GET /api/imports': () => [200, []],
      'POST /api/imports/url': () => [
        422,
        {
          detail: [
            {
              loc: ['body', 'url'],
              msg: 'Value error, 10.0.0.1 is not a public address, so it is not fetched',
              type: 'value_error',
            },
          ],
        },
      ],
    });
    renderApp('/imports');

    const address = await screen.findByLabelText('Address of the page');
    fireEvent.change(address, { target: { value: 'http://10.0.0.1/' } });
    fireEvent.click(screen.getByRole('button', { name: 'Import' }));

    expect(await screen.findByRole('alert')).toHaveTextContent(
      '10.0.0.1 is not a public address, so it is not fetched.',
    );
    expect(address).toHaveAttribute('aria-invalid', 'true');
    expect(address).toHaveAccessibleDescription(
      '10.0.0.1 is not a public address, so it is not fetched. Only the page itself is fetched, never what it links to.',
    );
  });

  it('drops the message once the address or the text it was about is changed', async () => {
    fakeApi({ 'GET /api/imports': () => [200, []] });
    renderApp('/imports');

    const address = await screen.findByLabelText('Address of the page');
    fireEvent.click(screen.getByRole('button', { name: 'Import' }));
    expect(screen.getByRole('alert')).toHaveTextContent('Enter the address of the page.');
    fireEvent.change(address, { target: { value: 'https://example.com/' } });
    expect(screen.queryByRole('alert')).toBeNull();
    expect(address).not.toHaveAttribute('aria-invalid');

    fireEvent.click(screen.getByLabelText('Typed text'));
    fireEvent.click(screen.getByRole('button', { name: 'Import' }));
    expect(screen.getByRole('alert')).toHaveTextContent('Type or paste the recipe.');
    fireEvent.change(screen.getByLabelText('The recipe'), { target: { value: '100 g oats' } });
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('imports typed text, and asks for some first', async () => {
    const calls = fakeApi(
      reviewRoutes({
        'POST /api/imports/text': () => [201, job({ source_kind: 'text', draft: null })],
      }),
    );
    renderApp('/imports');

    fireEvent.click(await screen.findByLabelText('Typed text'));
    fireEvent.click(screen.getByRole('button', { name: 'Import' }));
    expect(screen.getByRole('alert')).toHaveTextContent('Type or paste the recipe.');
    expect(calls.some((c) => c.method === 'POST')).toBe(false);

    fireEvent.change(screen.getByLabelText('The recipe'), {
      target: { value: 'Test flapjack\n100 g oats' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Import' }));

    await screen.findByRole('heading', { name: 'Review the import' });
    expect(calls.find((c) => c.method === 'POST')).toMatchObject({
      path: '/api/imports/text',
      body: { text: 'Test flapjack\n100 g oats' },
    });
  });

  it('is linked from the main navigation', async () => {
    fakeApi({ 'GET /api/imports': () => [200, []], 'GET /api/recipes': () => [200, []] });
    renderApp('/');
    const nav = await screen.findByRole('navigation', { name: 'Main' });
    expect(within(nav).getByRole('link', { name: 'Import' })).toHaveAttribute('href', '/imports');
  });
});

describe('import review page', () => {
  it('fills the recipe form, asking only what is in doubt and marking the small guesses', async () => {
    fakeApi(reviewRoutes());
    renderApp('/imports/j1');

    expect(await screen.findByLabelText('Title')).toHaveValue('Test oat bars');
    const workTime = screen.getByLabelText('Work time (min)');
    expect(workTime).toHaveValue('10');
    expect(workTime).toHaveAccessibleDescription('Read with a small guess.');
    expect(screen.getByLabelText('Title')).not.toHaveAccessibleDescription();

    const flour = ingredient(1);
    // Read as written: one row, with nothing to answer.
    expect(within(flour).getByText('2 cups')).toBeInTheDocument();
    expect(within(flour).getByText('Plain flour')).toBeInTheDocument();
    expect(within(flour).getAllByRole('button')).toHaveLength(1);
    expect(within(flour).queryByLabelText('Amount')).toBeNull();

    expect(ingredient(3)).toHaveTextContent(
      '1 dragonfruit, chopped matches nothing in your ingredients.',
    );
    const summary = screen.getByRole('region', { name: 'What needs you' });
    expect(within(summary).getByRole('status')).toHaveTextContent('2 things need you');
    expect(summary).toHaveTextContent('2 ingredients to pick: patedragonfruit');
    // The inferred region says so, and what it was inferred from.
    expect(screen.getByRole('radio', { name: 'US' })).toBeChecked();
    expect(
      screen.getByRole('group', { name: 'Region (what egg sizes mean)' }),
    ).toHaveAccessibleDescription(/Inferred from the recipe.*Inferred by the import from: cups\./);
  });

  it('shows the original as plain text and the page’s picture only as a link', async () => {
    fakeApi(reviewRoutes());
    const { container } = renderApp('/imports/j1');

    const original = await screen.findByRole('region', { name: 'The original’s text' });
    expect(original).toHaveTextContent('<script>alert(1)</script> Bake until golden.');
    expect(container.querySelector('script')).toBeNull();
    expect(screen.getByDisplayValue('Bake <b>until</b> golden.')).toBeInTheDocument();
    expect(container.querySelector('b')).toBeNull();

    const page = screen.getByRole('link', { name: 'recipes.example.test' });
    expect(page).toHaveAttribute('href', 'https://recipes.example.test/oat-bars');
    expect(page).toHaveAttribute('rel', 'noopener noreferrer');
    const picture = screen.getByRole('link', { name: 'img.example.test' });
    expect(picture).toHaveAttribute('rel', 'noopener noreferrer');
    expect(container.querySelector('img')).toBeNull();
  });

  it('says a page with no readable text has none, never failing the review (#241)', async () => {
    // An empty answer, and an object where text belongs (what an older client made of an empty one).
    for (const answer of ['', {}]) {
      fakeApi(reviewRoutes({ 'GET /api/imports/j1/text': () => [200, answer] }));
      const { unmount } = renderApp('/imports/j1');

      expect(await screen.findByText('No readable text on this page.')).toBeInTheDocument();
      expect(screen.queryByLabelText('The original’s text')).toBeNull();
      // The rest of the review still renders.
      expect(screen.getByDisplayValue('Test oat bars')).toBeInTheDocument();
      unmount();
    }
  });

  it('shows a photo original as an image, and a PDF as a download', async () => {
    fakeApi(
      reviewRoutes(
        {},
        job({
          source_kind: 'file',
          media_type: 'image/jpeg',
          draft: null,
          final_url: null,
          source_url: null,
          original_name: 'card.jpg',
        }),
      ),
    );
    const first = renderApp('/imports/j1');
    expect(await screen.findByRole('img', { name: 'The original' })).toHaveAttribute(
      'src',
      '/api/imports/j1/original',
    );
    first.unmount();

    fakeApi(
      reviewRoutes(
        {},
        job({
          source_kind: 'file',
          media_type: 'application/pdf',
          draft: null,
          final_url: null,
          source_url: null,
          original_name: 'card.pdf',
        }),
      ),
    );
    renderApp('/imports/j1');
    const pdf = await screen.findByRole('link', { name: 'Download the PDF' });
    expect(pdf).toHaveAttribute('href', '/api/imports/j1/original');
    expect(pdf).toHaveAttribute('download');
  });

  it('explains a tie, and picks a candidate with one tap', async () => {
    const calls = fakeApi(
      reviewRoutes({ 'POST /api/imports/j1/save': () => [201, savedRecipe()] }),
    );
    renderApp('/imports/j1');

    await screen.findByLabelText('Title');
    const pate = ingredient(2);
    expect(
      within(pate).getByText(/matches each of these equally once spelling is set aside/),
    ).toBeInTheDocument();
    const choices = within(pate).getByRole('list', { name: 'Ingredients for “pate”' });
    fireEvent.click(within(choices).getByRole('button', { name: 'Pâté' }));

    expect(within(ingredient(2)).getByText('Pâté')).toBeInTheDocument();
    expect(within(ingredient(2)).queryByText(/matches each of these/)).toBeNull();
    // Answered: the list went with its button, and focus stays on the line.
    expect(within(ingredient(2)).getByRole('button', { name: 'Edit line 2: Pâté' })).toHaveFocus();

    // The similar one is offered with how alike it is; create the proposed one instead.
    const dragonfruit = ingredient(3);
    expect(within(dragonfruit).getByRole('button', { name: /^Caster sugar/ })).toHaveTextContent(
      'Caster sugar · 41% alike',
    );
    expect(calls.some((c) => c.path === '/api/ingredients' && c.method === 'POST')).toBe(false);
  });

  it('leaves an amount as typed: a variant’s card in the review says it by its words alone', async () => {
    fakeApi(reviewRoutes());
    renderApp('/imports/j1');
    await screen.findByRole('heading', { name: 'Ingredients' });
    const amount = within(editLine(1)).getByLabelText('Amount');
    fireEvent.change(within(ingredient(1)).getByLabelText('Unit'), { target: { value: 'g' } });
    fireEvent.change(amount, { target: { value: '80 g' } });
    fireEvent.blur(amount);
    expect(amount).toHaveValue('80 g');
  });

  it('shows an imported dual-unit amount as its precise measure, and sends an edit for the server to read in the line unit', async () => {
    // The line as the parser drafts "Salt 1/2 tsp (3g)": the bracketed 3 g kept in g, its leading number ½.
    const salt = {
      text: 'Salt 1/2 tsp (3g)',
      quantity_text: '1/2 tsp (3g)',
      quantity: 3,
      unit: 'g',
      name: 'Salt',
      ingredient_id: 'i-sugar',
      amount_in_brackets: true,
    };
    const reads: [string | null, string | null][] = [];
    const calls = fakeApi(
      reviewRoutes(
        {
          'GET /api/quantity-text': (_body, query) => {
            reads.push([query.get('text'), query.get('unit')]);
            // As the server reads it in grams: the lone bracketed 3 g.
            return [200, { quantity: 3, problem: null }];
          },
          'POST /api/imports/j1/save': () => [201, savedRecipe()],
        },
        job({ draft: { ...draft(), lines: [salt] } }),
      ),
    );
    const { router } = renderApp('/imports/j1');

    await screen.findByLabelText('Title');
    expect(within(ingredient(1)).getByText('3 g')).toBeInTheDocument();
    expect(within(ingredient(1)).getByText('From the original: 1/2 tsp (3g)')).toBeInTheDocument();
    const line = editLine(1);
    expect(within(line).getByLabelText('Amount')).toHaveValue('3');
    expect(within(line).getByText('From the original: 1/2 tsp (3g)')).toBeInTheDocument();
    // "3" in g is what is stored: the note has nothing to add.
    expect(within(line).getByLabelText('Unit')).toHaveValue('g');
    expect(within(line).getByRole('status')).toBeEmptyDOMElement();

    fireEvent.change(within(line).getByLabelText('Amount'), {
      target: { value: '1/2 tsp (3 g)' },
    });
    await waitFor(() => expect(reads).toContainEqual(['1/2 tsp (3 g)', 'g']));
    expect(within(line).getByRole('status')).toHaveTextContent('= 3 g');

    fireEvent.click(screen.getByRole('button', { name: 'Save recipe' }));
    await waitFor(() => expect(router.state.location.pathname).toBe('/recipes/r-new'));
    const body = calls.find((c) => c.path === '/api/imports/j1/save')?.body as RecipeOut;
    const sent = body.lines[0];
    // The edited text goes alone, with its unit, for the server to read: never the ½ before the bracket.
    expect(sent).toMatchObject({ quantity_text: '1/2 tsp (3 g)', unit: 'g' });
    expect(Object.keys(sent ?? {})).not.toContain('quantity');
  });

  it('offers to remember a corrected line as an alias, off by default, saved with the recipe (#177)', async () => {
    const stored = {
      id: 'i-sugar',
      name: 'Caster sugar',
      aliases: ['superfine sugar'],
      category_id: null,
      density_g_per_ml: null,
      density_source: null,
      default_item_size: null,
      item_weights: {},
      regional_item_weights: {},
      flags: {},
      leavening: false,
      measured_as: 'weigh',
      display_as_count: false,
      plural_name: null,
    };
    const calls = fakeApi(
      reviewRoutes({
        'GET /api/ingredients/i-sugar': () => [200, stored],
        'PUT /api/ingredients/i-sugar': (body) => [200, { ...stored, ...(body as object) }],
        'POST /api/imports/j1/save': () => [201, savedRecipe()],
      }),
    );
    const { router } = renderApp('/imports/j1');

    await screen.findByLabelText('Title');
    fireEvent.click(within(ingredient(2)).getByRole('button', { name: 'Pâte' }));
    // The import matched "dragonfruit" to nothing; the cook picks Caster sugar for it.
    fireEvent.click(within(ingredient(3)).getByRole('button', { name: /^Caster sugar/ }));
    const remember = within(ingredient(3)).getByRole('checkbox', {
      name: 'Remember “dragonfruit” as Caster sugar',
    });
    expect(remember).not.toBeChecked();
    // A line the import matched, kept as matched, offers nothing.
    expect(within(ingredient(1)).queryByRole('checkbox', { name: /^Remember/ })).toBeNull();
    fireEvent.click(remember);

    fireEvent.click(screen.getByRole('button', { name: 'Save recipe' }));
    await waitFor(() => expect(router.state.location.pathname).toBe('/recipes/r-new'));
    const put = calls.find((c) => c.method === 'PUT' && c.path === '/api/ingredients/i-sugar');
    const { id: _id, display_as_count: _count, ...body } = stored;
    expect(put?.body).toEqual({ ...body, aliases: ['superfine sugar', 'dragonfruit'] });
    // The alias is saved before the recipe.
    const order = calls.map((c) => `${c.method} ${c.path}`);
    expect(order.indexOf('PUT /api/ingredients/i-sugar')).toBeLessThan(
      order.indexOf('POST /api/imports/j1/save'),
    );
  });

  it('drops a tick when the cook picks another ingredient for the line (#177 review)', async () => {
    const calls = fakeApi(
      reviewRoutes({ 'POST /api/imports/j1/save': () => [201, savedRecipe()] }),
    );
    const { router } = renderApp('/imports/j1');
    await screen.findByLabelText('Title');
    fireEvent.click(within(ingredient(2)).getByRole('button', { name: 'Pâte' }));
    fireEvent.click(
      within(ingredient(2)).getByRole('checkbox', { name: 'Remember “pate” as Pâte' }),
    );
    // Picked again: Pâté. The tick was for Pâte, so Pâté's offer starts unticked.
    fireEvent.click(within(editLine(2)).getByRole('button', { name: /^Change the ingredient/ }));
    fireEvent.change(within(ingredient(2)).getByRole('combobox', { name: 'Ingredient' }), {
      target: { value: 'pâté' },
    });
    fireEvent.click(await within(ingredient(2)).findByRole('option', { name: 'Pâté' }));
    expect(
      within(ingredient(2)).getByRole('checkbox', { name: 'Remember “pate” as Pâté' }),
    ).not.toBeChecked();
    fireEvent.click(within(ingredient(3)).getByRole('button', { name: /^Caster sugar/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Save recipe' }));
    await waitFor(() => expect(router.state.location.pathname).toBe('/recipes/r-new'));
    expect(calls.some((c) => c.method === 'PUT')).toBe(false);
  });

  it('takes a saved alias back when the recipe itself is refused (#177 review)', async () => {
    const stored = {
      id: 'i-sugar',
      name: 'Caster sugar',
      aliases: [],
      category_id: null,
      density_g_per_ml: null,
      density_source: null,
      default_item_size: null,
      item_weights: {},
      regional_item_weights: {},
      flags: {},
      leavening: false,
      measured_as: 'weigh',
      display_as_count: false,
      plural_name: null,
    };
    const calls = fakeApi(
      reviewRoutes({
        'GET /api/ingredients/i-sugar': () => [200, stored],
        'PUT /api/ingredients/i-sugar': (body) => [200, { ...stored, ...(body as object) }],
        'POST /api/imports/j1/save': () => [409, { detail: 'This import has been saved already' }],
      }),
    );
    renderApp('/imports/j1');
    await screen.findByLabelText('Title');
    fireEvent.click(within(ingredient(2)).getByRole('button', { name: 'Pâte' }));
    fireEvent.click(within(ingredient(3)).getByRole('button', { name: /^Caster sugar/ }));
    fireEvent.click(
      within(ingredient(3)).getByRole('checkbox', {
        name: 'Remember “dragonfruit” as Caster sugar',
      }),
    );
    fireEvent.click(screen.getByRole('button', { name: 'Save recipe' }));

    await waitFor(() =>
      expect(
        calls.filter((c) => c.method === 'PUT' && c.path === '/api/ingredients/i-sugar'),
      ).toHaveLength(2),
    );
    const [added, restored] = calls.filter((c) => c.method === 'PUT');
    const { id: _id, display_as_count: _count, ...body } = stored;
    expect(added!.body).toEqual({ ...body, aliases: ['dragonfruit'] });
    expect(restored!.body).toEqual(body); // as it was: no alias
  });

  it('never saves an alias left unticked', async () => {
    const calls = fakeApi(
      reviewRoutes({ 'POST /api/imports/j1/save': () => [201, savedRecipe()] }),
    );
    const { router } = renderApp('/imports/j1');
    await screen.findByLabelText('Title');
    fireEvent.click(within(ingredient(2)).getByRole('button', { name: 'Pâte' }));
    fireEvent.click(within(ingredient(3)).getByRole('button', { name: /^Caster sugar/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Save recipe' }));
    await waitFor(() => expect(router.state.location.pathname).toBe('/recipes/r-new'));
    expect(calls.some((c) => c.method === 'PUT' || c.path === '/api/ingredients/i-sugar')).toBe(
      false,
    );
  });

  it("shows the server's reason for refusing an alias, and saves no recipe until it is unticked", async () => {
    const stored = { id: 'i-sugar', name: 'Caster sugar', aliases: [], measured_as: 'weigh' };
    const calls = fakeApi(
      reviewRoutes({
        'GET /api/ingredients/i-sugar': () => [200, stored],
        'PUT /api/ingredients/i-sugar': () => [
          409,
          { detail: "'dragonfruit' is already an alias of 'Pitaya'" },
        ],
        'POST /api/imports/j1/save': () => [201, savedRecipe()],
      }),
    );
    const { router } = renderApp('/imports/j1');
    await screen.findByLabelText('Title');
    fireEvent.click(within(ingredient(2)).getByRole('button', { name: 'Pâte' }));
    fireEvent.click(within(ingredient(3)).getByRole('button', { name: /^Caster sugar/ }));
    const remember = within(ingredient(3)).getByRole('checkbox', {
      name: 'Remember “dragonfruit” as Caster sugar',
    });
    fireEvent.click(remember);
    fireEvent.click(screen.getByRole('button', { name: 'Save recipe' }));

    expect(
      await within(ingredient(3)).findByText(
        "Not remembered: 'dragonfruit' is already an alias of 'Pitaya'.",
      ),
    ).toBeInTheDocument();
    expect(calls.some((c) => c.path === '/api/imports/j1/save')).toBe(false);

    fireEvent.click(remember);
    fireEvent.click(screen.getByRole('button', { name: 'Save recipe' }));
    await waitFor(() => expect(router.state.location.pathname).toBe('/recipes/r-new'));
  });

  it('creates the proposed ingredient only when asked, then saves the reviewed recipe', async () => {
    const calls = fakeApi(
      reviewRoutes({
        'POST /api/ingredients': (body) => [
          201,
          { id: 'i-dragon', name: (body as { name: string }).name, aliases: [] },
        ],
        'POST /api/imports/j1/save': () => [201, savedRecipe()],
      }),
    );
    const { router } = renderApp('/imports/j1');

    await screen.findByLabelText('Title');
    fireEvent.click(within(ingredient(2)).getByRole('button', { name: 'Pâte' }));
    // Its name is offered to create, or to change first; the cook may name it through the line's inputs too.
    expect(
      within(ingredient(3)).getByRole('button', { name: 'Create “Dragonfruit”…' }),
    ).toBeInTheDocument();
    const name = within(editLine(3)).getByRole('combobox', { name: 'Ingredient' });
    expect(name).toHaveFocus();
    fireEvent.change(name, { target: { value: 'Dragon fruit' } });
    fireEvent.click(
      await within(ingredient(3)).findByRole('option', {
        name: 'Create “Dragon fruit” as a new ingredient',
      }),
    );
    expect(await within(ingredient(3)).findByText('Dragon fruit')).toBeInTheDocument();
    expect(calls.find((c) => c.path === '/api/ingredients' && c.method === 'POST')?.body).toEqual({
      name: 'Dragon fruit',
    });

    fireEvent.click(screen.getByRole('button', { name: 'Save recipe' }));
    await waitFor(() => expect(router.state.location.pathname).toBe('/recipes/r-new'));
    const save = calls.find((c) => c.path === '/api/imports/j1/save');
    expect(save?.body).toMatchObject({
      title: 'Test oat bars',
      work_time_s: 600,
      source: 'https://recipes.example.test/oat-bars',
      region: 'us',
      region_inferred: true,
      lines: [
        { quantity_text: '2 cups', quantity: 2, unit: 'us_cup', ingredient_id: 'i-flour' },
        { quantity_text: '100 g', unit: 'g', ingredient_id: 'i-pate' },
        {
          quantity_text: '1',
          unit: null,
          ingredient_id: 'i-dragon',
          prep_note: 'chopped',
        },
      ],
      steps: [{ text: 'Bake <b>until</b> golden.' }],
    });
    // A line picked here was read with no ingredient; its text goes alone, for the server to read.
    const lines = (save as { body: { lines: object[] } }).body.lines;
    expect(lines[1]).not.toHaveProperty('quantity');
    expect(lines[2]).not.toHaveProperty('quantity');
  });

  it('shows a step over 5,000 characters whole, asking the cook to shorten it before it is saved', async () => {
    const long = 'Fold the invented batter gently. '.repeat(152).trim(); // 5,015
    const calls = fakeApi(
      reviewRoutes(
        { 'POST /api/imports/j1/save': () => [201, savedRecipe()] },
        job({ draft: { ...draft(), steps: [{ text: long }] } }),
      ),
    );
    renderApp('/imports/j1');

    const step = await screen.findByRole('textbox', { name: 'Step 1' });
    expect(step).toHaveValue(long);
    expect(step).toHaveAccessibleDescription(
      'At most 5,000 characters for a step, and this is 5,015: shorten it.',
    );
    fireEvent.click(screen.getByRole('button', { name: 'Save recipe' }));
    await screen.findByRole('button', { name: 'Save recipe' });
    expect(calls.some((c) => c.path === '/api/imports/j1/save')).toBe(false);
  });

  it('shows a title over 50 characters whole, asking the cook to shorten it before it is saved', async () => {
    const long = 'Invented three-layer caramelised hazelnut meringue cake'; // 55
    const calls = fakeApi(
      reviewRoutes(
        { 'POST /api/imports/j1/save': () => [201, savedRecipe()] },
        job({ draft: { title: long, lines: [] } }),
      ),
    );
    renderApp('/imports/j1');

    const title = await screen.findByLabelText('Title');
    const problem = 'At most 50 characters, and this is 55: shorten it.';
    expect(title).toHaveValue(long);
    expect(title).toHaveAccessibleDescription(problem);

    fireEvent.change(title, { target: { value: long.slice(0, 52) } });
    fireEvent.click(screen.getByRole('button', { name: 'Save recipe' }));
    await waitFor(() =>
      expect(title).toHaveAccessibleDescription(
        'At most 50 characters, and this is 52: shorten it.',
      ),
    );
    expect(calls.some((c) => c.path === '/api/imports/j1/save')).toBe(false);

    fireEvent.change(title, { target: { value: 'Invented hazelnut meringue cake' } });
    expect(title).not.toHaveAttribute('aria-invalid');
    fireEvent.click(screen.getByRole('button', { name: 'Save recipe' }));
    await waitFor(() =>
      expect(calls.find((c) => c.path === '/api/imports/j1/save')?.body).toMatchObject({
        title: 'Invented hazelnut meringue cake',
      }),
    );
  });

  it('refuses to save a field the import could not read until it is filled in or kept', async () => {
    const unread: Draft = {
      title: 'Test porridge',
      yield_unit: null,
      confidence: { yield_unit: 'low' },
      lines: [{ text: 'oats, as many as you like and more', status: 'unparsed' }],
    };
    const calls = fakeApi(
      reviewRoutes(
        { 'POST /api/imports/j1/save': () => [201, savedRecipe()] },
        job({ draft: unread }),
      ),
    );
    renderApp('/imports/j1');

    await screen.findByLabelText('Title');
    fireEvent.click(screen.getByRole('button', { name: 'Save recipe' }));

    const yieldUnit = screen.getByLabelText('Yield unit');
    await waitFor(() => expect(yieldUnit).toHaveAttribute('aria-invalid', 'true'));
    expect(yieldUnit).toHaveAccessibleDescription(
      `${NOT_READ_ERROR} This is in the original, but could not be read surely.`,
    );
    // An unread line says so, as the original writes it, and why nothing was saved.
    expect(ingredient(1)).toHaveTextContent(
      'oats, as many as you like and more could not be read.',
    );
    expect(ingredient(1)).toHaveTextContent('Choose an ingredient or recipe.');
    expect(calls.some((c) => c.path === '/api/imports/j1/save')).toBe(false);

    // Keeping a field answers its error at once, and keeps focus on that field.
    fireEvent.click(screen.getByRole('button', { name: 'Keep yield unit as it is' }));
    expect(yieldUnit).not.toHaveAttribute('aria-invalid');
    expect(yieldUnit).toHaveFocus();

    // Still refused for the line, its inputs closed: focus goes to why.
    fireEvent.click(screen.getByRole('button', { name: 'Save recipe' }));
    await waitFor(() =>
      expect(within(ingredient(1)).getByText(/^Not read from the original/)).toHaveFocus(),
    );
    fireEvent.click(within(ingredient(1)).getByRole('button', { name: 'Fill it in' }));
    expect(within(ingredient(1)).getByLabelText('Amount')).toHaveFocus();
    expect(within(ingredient(1)).getByLabelText('Amount')).toHaveAttribute('aria-invalid', 'true');
    fireEvent.change(within(ingredient(1)).getByLabelText('Amount'), { target: { value: '80 g' } });
    openMore(1);
    fireEvent.click(screen.getByRole('button', { name: 'Remove line 1' }));
    fireEvent.click(screen.getByRole('button', { name: 'Save recipe' }));
    await waitFor(() => expect(calls.some((c) => c.path === '/api/imports/j1/save')).toBe(true));
  });

  /** Typed text's draft of one line of flour, as the import read it. */
  const typedFlour = (line: Partial<NonNullable<Draft['lines']>[number]>) =>
    job({
      draft: {
        title: 'Test lemon bars',
        lines: [
          {
            text: '200 g plain flour',
            quantity_text: '200 g',
            quantity: 200,
            unit: 'g',
            name: 'plain flour',
            ingredient_id: 'i-flour',
            ...line,
          },
        ],
      },
    });

  it('marks nothing on a line that loose text only caps at medium', async () => {
    const confidence = { quantity: 'medium', unit: 'medium', name: 'medium', ingredient: 'medium' };
    fakeApi(reviewRoutes({}, typedFlour({ confidence } as object)));
    renderApp('/imports/j1');

    await screen.findByLabelText('Title');
    expect(screen.getByText('Nothing left to answer')).toBeInTheDocument();
    expect(
      screen.getByText(
        'Read from the text by rules: compare it with the original before you save.',
      ),
    ).toBeInTheDocument();
    const line = ingredient(1);
    expect(within(line).queryByRole('img')).toBeNull();
    expect(within(editLine(1)).getByLabelText('Amount')).not.toHaveAccessibleDescription();
  });

  it('adds a line above an imported one from its ⋯, with the cursor in it, saved in its place', async () => {
    const confidence = { quantity: 'medium', unit: 'medium', name: 'medium', ingredient: 'medium' };
    const calls = fakeApi(
      reviewRoutes(
        { 'POST /api/imports/j1/save': () => [201, savedRecipe()] },
        typedFlour({ confidence } as object),
      ),
    );
    renderApp('/imports/j1');

    await screen.findByLabelText('Title');
    editLine(1);
    openMore(1);
    fireEvent.click(screen.getByRole('button', { name: 'Add a line above line 1' }));
    const added = within(ingredient(1));
    expect(added.getByLabelText('Amount')).toHaveFocus();
    expect(within(ingredient(2)).getByLabelText('Amount')).toHaveDisplayValue('200 g');
    fireEvent.change(added.getByLabelText('Amount'), { target: { value: '1 pinch' } });
    fireEvent.change(added.getByRole('combobox', { name: 'Ingredient' }), {
      target: { value: 'Pâte' },
    });
    fireEvent.click(await added.findByRole('option', { name: 'Pâte' }));
    fireEvent.click(screen.getByRole('button', { name: 'Save recipe' }));
    await waitFor(() => expect(calls.some((c) => c.path === '/api/imports/j1/save')).toBe(true));
    const body = calls.find((c) => c.path === '/api/imports/j1/save')?.body as {
      lines: { quantity_text: string | null; ingredient_id: string | null }[];
    };
    expect(body.lines.map((l) => [l.quantity_text, l.ingredient_id])).toEqual([
      ['1 pinch', 'i-pate'],
      ['200 g', 'i-flour'],
    ]);
  });

  it('asks once of a line read whole but not surely, showing what was read', async () => {
    const calls = fakeApi(
      reviewRoutes(
        { 'POST /api/imports/j1/save': () => [201, savedRecipe()] },
        typedFlour({ confidence: { quantity: 'low', unit: 'low' } }),
      ),
    );
    renderApp('/imports/j1');

    await screen.findByLabelText('Title');
    expect(ingredient(1)).toHaveTextContent(
      'The import was not sure of 200 g plain flour. Read as 200 g Plain flour.',
    );
    // As before: what the import doubts is never saved on its word.
    fireEvent.click(screen.getByRole('button', { name: 'Save recipe' }));
    await waitFor(() => expect(within(ingredient(1)).getByText(NOT_READ_ERROR)).toHaveFocus());
    expect(calls.some((c) => c.path === '/api/imports/j1/save')).toBe(false);

    fireEvent.click(within(ingredient(1)).getByRole('button', { name: 'It is right' }));
    expect(within(ingredient(1)).queryByText(NOT_READ_ERROR)).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Save recipe' }));
    await waitFor(() => expect(calls.some((c) => c.path === '/api/imports/j1/save')).toBe(true));
  });

  it('keeps an unread amount and an unread unit to be answered one by one', async () => {
    // Low is "not read": each field is the cook's to fill in or vouch for, never both at one tap.
    fakeApi(
      reviewRoutes(
        {},
        typedFlour({
          text: 'some plain flour',
          quantity_text: 'some',
          quantity: null,
          unit: null,
          confidence: { quantity: 'low', unit: 'low' },
        }),
      ),
    );
    renderApp('/imports/j1');

    await screen.findByLabelText('Title');
    const line = ingredient(1);
    expect(screen.getByText('2 things need you')).toBeInTheDocument();
    fireEvent.click(within(line).getByRole('button', { name: 'Keep as written' }));
    expect(line).not.toHaveTextContent('The amount in');
    expect(line).toHaveTextContent('The unit in some plain flour could not be read.');
    // Focus is on what is left to answer.
    expect(within(line).getByRole('button', { name: 'Leave the unit as it is' })).toHaveFocus();
    fireEvent.click(within(line).getByRole('button', { name: 'Set the unit' }));
    expect(within(line).getByLabelText('Unit')).toHaveFocus();
  });

  it('places a refused save on the inputs it names', async () => {
    fakeApi(
      reviewRoutes({
        'POST /api/imports/j1/save': () => [
          422,
          {
            detail: [
              {
                loc: ['body', 'lines', 0, 'quantity_text'],
                msg: 'Value error, 2 cups does not agree',
                type: 'value_error',
              },
            ],
          },
        ],
      }),
    );
    renderApp('/imports/j1');

    await screen.findByLabelText('Title');
    fireEvent.click(within(ingredient(2)).getByRole('button', { name: 'Pâte' }));
    fireEvent.click(within(ingredient(3)).getByRole('button', { name: /^Caster sugar/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Save recipe' }));

    // On no question of the line's: its inputs open for it, and focus is on the one refused.
    const amount = await within(ingredient(1)).findByLabelText('Amount');
    expect(amount).toHaveAttribute('aria-invalid', 'true');
    expect(amount).toHaveFocus();
    expect(within(ingredient(1)).getByText('2 cups does not agree.')).toBeInTheDocument();
  });

  it('shows a saved import as saved when a save finds it saved already', async () => {
    let saved = false;
    fakeApi(
      reviewRoutes({
        'GET /api/imports/j1': () => [
          200,
          saved ? job({ status: 'saved', recipe_id: 'r-old', draft: null }) : job(),
        ],
        'POST /api/imports/j1/save': () => {
          saved = true;
          return [409, { detail: 'import j1 was saved already' }];
        },
      }),
    );
    renderApp('/imports/j1');

    await screen.findByLabelText('Title');
    fireEvent.click(within(ingredient(2)).getByRole('button', { name: 'Pâte' }));
    fireEvent.click(within(ingredient(3)).getByRole('button', { name: /^Caster sugar/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Save recipe' }));

    expect(await screen.findByRole('heading', { name: 'Import saved' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Open the recipe' })).toHaveAttribute(
      'href',
      '/recipes/r-old',
    );
  });

  it('flags another import of the same page', async () => {
    fakeApi(
      reviewRoutes(
        {},
        job({
          duplicates: [
            { id: 'j0', status: 'saved', recipe_id: 'r-old' },
            { id: 'j2', status: 'review', recipe_id: null },
          ],
        }),
      ),
    );
    renderApp('/imports/j1');

    expect(await screen.findByText('Also imported as:')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'the recipe it was saved as' })).toHaveAttribute(
      'href',
      '/recipes/r-old',
    );
    expect(screen.getByRole('link', { name: 'another import waiting for review' })).toHaveAttribute(
      'href',
      '/imports/j2',
    );
  });

  it('says why there is no draft, and starts an empty form', async () => {
    fakeApi(
      reviewRoutes(
        {},
        job({
          draft: null,
          draft_problem:
            'the page has no schema.org Recipe data to read; fill the recipe in by hand beside the original',
        }),
      ),
    );
    renderApp('/imports/j1');

    expect(await screen.findByLabelText('Title')).toHaveValue('');
    expect(
      screen.getByText(
        'The page has no schema.org Recipe data to read; fill the recipe in by hand beside the original.',
      ),
    ).toBeInTheDocument();
  });

  it('discards only once the cook confirms', async () => {
    const calls = fakeApi(reviewRoutes({ 'DELETE /api/imports/j1': () => [204, null] }));
    const confirm = vi
      .spyOn(window, 'confirm')
      .mockReturnValueOnce(false)
      .mockReturnValueOnce(true);
    const { router } = renderApp('/imports/j1');

    fireEvent.click(await screen.findByRole('button', { name: 'Discard import' }));
    expect(confirm).toHaveBeenCalledWith(DISCARD_IMPORT_QUESTION);
    expect(calls.some((c) => c.method === 'DELETE')).toBe(false);

    fireEvent.click(screen.getByRole('button', { name: 'Discard import' }));
    await waitFor(() => expect(router.state.location.pathname).toBe('/imports'));
    expect(calls.filter((c) => c.method === 'DELETE')).toHaveLength(1);
  });
});

describe('a photo added in the review (#220)', () => {
  const jpeg = () =>
    new File([new Uint8Array([0xff, 0xd8, 0xff])], 'bars.jpg', { type: 'image/jpeg' });
  const PHOTO = '/api/imports/j1/photo?v=0123456789abcdef0123456789abcdef';

  it('uploads at once, shows it, and keeps what the cook typed', async () => {
    const calls = fakeApi(
      reviewRoutes({ 'PUT /api/imports/j1/photo': () => [200, job({ photo_url: PHOTO })] }),
    );
    renderApp('/imports/j1');
    expect(await screen.findByText('No photo yet.')).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('Title'), { target: { value: 'Test oat bars, chewy' } });

    fireEvent.change(screen.getByLabelText('Add a photo'), { target: { files: [jpeg()] } });

    expect(await screen.findByRole('img', { name: 'Test oat bars, chewy' })).toHaveAttribute(
      'src',
      PHOTO,
    );
    expect(calls.filter((c) => c.method === 'PUT').map((c) => c.path)).toEqual([
      '/api/imports/j1/photo',
    ]);
    expect(screen.getByLabelText('Title')).toHaveValue('Test oat bars, chewy');
    expect(screen.getByLabelText('Replace photo')).toBeInTheDocument();
    // Nothing is saved as a recipe until the cook says so.
    expect(calls.some((c) => c.path === '/api/imports/j1/save')).toBe(false);
  });

  it('shows the photo an earlier visit added, and removes it when asked', async () => {
    const calls = fakeApi(
      reviewRoutes(
        { 'DELETE /api/imports/j1/photo': () => [204, null] },
        job({ photo_url: PHOTO }),
      ),
    );
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true);
    renderApp('/imports/j1');
    expect(await screen.findByRole('img', { name: 'Test oat bars' })).toHaveAttribute('src', PHOTO);

    fireEvent.click(screen.getByRole('button', { name: 'Remove photo' }));

    expect(await screen.findByText('No photo yet.')).toBeInTheDocument();
    expect(confirm).toHaveBeenCalledWith(REMOVE_IMPORT_PHOTO_QUESTION);
    expect(calls.some((c) => c.method === 'DELETE' && c.path === '/api/imports/j1/photo')).toBe(
      true,
    );
  });

  it('holds the form while a photo is on its way, so a save cannot leave it out', async () => {
    let finish: () => void = () => undefined;
    const uploaded = new Promise<void>((resolve) => (finish = resolve));
    fakeApi(
      reviewRoutes({
        'PUT /api/imports/j1/photo': async () => {
          await uploaded;
          return [200, job({ photo_url: PHOTO })];
        },
      }),
    );
    renderApp('/imports/j1');
    fireEvent.change(await screen.findByLabelText('Add a photo'), { target: { files: [jpeg()] } });

    await waitFor(() =>
      expect(screen.getByRole('button', { name: 'Save recipe' }).closest('[inert]')).not.toBeNull(),
    );
    finish();
    await screen.findByRole('img', { name: 'Test oat bars' });
    expect(screen.getByRole('button', { name: 'Save recipe' }).closest('[inert]')).toBeNull();
  });

  it('says why an upload was refused', async () => {
    fakeApi(
      reviewRoutes({
        'PUT /api/imports/j1/photo': () => [415, { detail: 'Not a JPEG, PNG or WebP image' }],
      }),
    );
    renderApp('/imports/j1');
    fireEvent.change(await screen.findByLabelText('Add a photo'), { target: { files: [jpeg()] } });
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Could not upload the photo: Not a JPEG, PNG or WebP image.',
    );
    expect(screen.getByText('No photo yet.')).toBeInTheDocument();
  });
});

describe('a photo the import suggests (#220)', () => {
  const SUGGESTED = '/api/imports/j1/suggested-photo?v=fedcba9876543210fedcba9876543210';
  const TAKEN = '/api/imports/j1/photo?v=fedcba9876543210fedcba9876543210';

  it('only offers it: nothing is used until the cook says so', async () => {
    const calls = fakeApi(reviewRoutes({}, job({ suggested_photo_url: SUGGESTED })));
    renderApp('/imports/j1');

    expect(await screen.findByText('Use this photo?')).toBeInTheDocument();
    expect(screen.getByRole('img', { name: 'Test oat bars' })).toHaveAttribute('src', SUGGESTED);
    expect(screen.getByText('No photo yet.')).toBeInTheDocument();
    expect(calls.some((c) => c.path.includes('suggested-photo'))).toBe(false);
    expect(changes(calls)).toEqual([]);
    // The original says where the picture came from, and that only the server fetched it.
    expect(
      screen.getByText(/Recipeasy fetched it once, when the page was imported/),
    ).toBeInTheDocument();
  });

  it('uses it when the cook says yes, as the import photo', async () => {
    const calls = fakeApi(
      reviewRoutes(
        { 'POST /api/imports/j1/suggested-photo/accept': () => [200, job({ photo_url: TAKEN })] },
        job({ suggested_photo_url: SUGGESTED }),
      ),
    );
    renderApp('/imports/j1');
    fireEvent.change(await screen.findByLabelText('Title'), {
      target: { value: 'Test oat bars, chewy' },
    });

    fireEvent.click(screen.getByRole('button', { name: 'Use this photo' }));

    await waitFor(() => expect(screen.queryByText('Use this photo?')).toBeNull());
    expect(screen.getByRole('img', { name: 'Test oat bars, chewy' })).toHaveAttribute('src', TAKEN);
    expect(screen.getByLabelText('Title')).toHaveValue('Test oat bars, chewy');
    expect(changes(calls).map((c) => `${c.method} ${c.path}`)).toEqual([
      'POST /api/imports/j1/suggested-photo/accept',
    ]);
  });

  it('turns it down when the cook says no thanks', async () => {
    const calls = fakeApi(
      reviewRoutes(
        { 'DELETE /api/imports/j1/suggested-photo': () => [204, null] },
        job({ suggested_photo_url: SUGGESTED }),
      ),
    );
    renderApp('/imports/j1');

    fireEvent.click(await screen.findByRole('button', { name: 'No thanks' }));

    await waitFor(() => expect(screen.queryByText('Use this photo?')).toBeNull());
    expect(screen.getByText('No photo yet.')).toBeInTheDocument();
    expect(
      calls.some((c) => c.method === 'DELETE' && c.path === '/api/imports/j1/suggested-photo'),
    ).toBe(true);
  });

  it("quietly says why a page's photo could not be offered", async () => {
    const note = "The page's own photo could not be offered: the address is not public.";
    fakeApi(reviewRoutes({}, job({ suggested_photo_note: note })));
    renderApp('/imports/j1');
    expect(await screen.findByText(note)).toBeInTheDocument();
    expect(screen.queryByText('Use this photo?')).toBeNull();
    expect(screen.queryByRole('alert')).toBeNull();
  });
});

describe('saving progress on the import review (#220)', () => {
  it('stores the edits and the checked marks, stays in review, and no longer asks before leaving', async () => {
    const calls = fakeApi(
      reviewRoutes({
        'PUT /api/imports/j1/draft': (body) => [200, job({ draft: body as Draft })],
      }),
    );
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
    const { router } = renderApp('/imports/j1');

    fireEvent.change(await screen.findByLabelText('Title'), {
      target: { value: 'Test oat bars, chewy' },
    });
    fireEvent.click(within(ingredient(2)).getByRole('button', { name: 'Pâte' }));
    // Unsaved: leaving asks, and staying keeps the form.
    await router.navigate('/imports');
    await waitFor(() => expect(confirm).toHaveBeenCalledWith(DISCARD_QUESTION));
    expect(screen.getByLabelText('Title')).toHaveValue('Test oat bars, chewy');

    fireEvent.click(screen.getByRole('button', { name: 'Save draft' }));
    expect(await screen.findByText('Draft saved. The import stays in review.')).toHaveAttribute(
      'role',
      'status',
    );
    const put = calls.find((c) => c.method === 'PUT');
    const sent = put?.body as Draft;
    expect(sent.title).toBe('Test oat bars, chewy');
    // What the import read is kept as it read it; the cook's word sits beside it.
    expect(sent.confidence).toEqual({ work_time_s: 'medium' });
    expect(sent.checked).toEqual(['title']);
    expect(sent.lines?.map((line) => line.checked)).toEqual([[], ['name', 'ingredient'], []]);
    expect(sent.lines?.[1]?.candidates).toHaveLength(2);
    // Nothing was saved as a recipe.
    expect(calls.some((c) => c.path === '/api/imports/j1/save')).toBe(false);

    confirm.mockClear();
    await router.navigate('/imports');
    await waitFor(() => expect(router.state.location.pathname).toBe('/imports'));
    expect(confirm).not.toHaveBeenCalled();
  });

  it('comes back with the edits and without the marks the cook checked', async () => {
    const saved: Draft = {
      ...draft(),
      title: 'Test oat bars, chewy',
      checked: ['work_time_s'],
      lines: draft().lines!.map((line, index) =>
        index === 1 ? { ...line, ingredient_id: 'i-pate', checked: ['name', 'ingredient'] } : line,
      ),
    };
    fakeApi(reviewRoutes({}, job({ draft: saved })));
    renderApp('/imports/j1');

    expect(await screen.findByLabelText('Title')).toHaveValue('Test oat bars, chewy');
    expect(screen.getByLabelText('Work time (min)')).not.toHaveAccessibleDescription();
    // The ingredient the cook picked is theirs: nothing asked, no dot.
    expect(within(ingredient(2)).getByText('Pâte')).toBeInTheDocument();
    expect(within(ingredient(2)).queryByText(/matches/)).toBeNull();
    expect(within(ingredient(2)).queryByRole('img')).toBeNull();
    // What the cook has not answered is still asked.
    expect(ingredient(3)).toHaveTextContent('matches nothing in your ingredients');
    expect(screen.getByRole('region', { name: 'What needs you' })).toHaveTextContent(
      '1 thing needs you',
    );
  });

  it('says why progress was not saved, and keeps asking before leaving', async () => {
    fakeApi(
      reviewRoutes({
        'PUT /api/imports/j1/draft': () => [
          422,
          {
            detail: [{ loc: ['body', 'title'], msg: 'must be at most 200 characters', type: 'x' }],
          },
        ],
      }),
    );
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
    const { router } = renderApp('/imports/j1');
    fireEvent.change(await screen.findByLabelText('Title'), { target: { value: 'Changed' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save draft' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Draft not saved: Must be at most 200 characters.',
    );
    await router.navigate('/imports');
    await waitFor(() => expect(confirm).toHaveBeenCalledWith(DISCARD_QUESTION));
  });
  it('names the line the server refused', async () => {
    fakeApi(
      reviewRoutes({
        'PUT /api/imports/j1/draft': () => [
          422,
          {
            detail: [
              {
                loc: ['body', 'lines', 1, 'prep_note'],
                msg: 'Must be at most 200 characters.',
                type: 'x',
              },
            ],
          },
        ],
      }),
    );
    renderApp('/imports/j1');
    fireEvent.change(await screen.findByLabelText('Title'), { target: { value: 'Changed' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save draft' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Draft not saved: ingredient 2, prep note: Must be at most 200 characters.',
    );
  });

  it('discards the changes since the draft was last saved, once the cook confirms (#485)', async () => {
    // The server holds what was last stored, as a reload would read it.
    let stored = job();
    const calls = fakeApi(
      reviewRoutes({
        'GET /api/imports/j1': () => [200, stored],
        'PUT /api/imports/j1/draft': (body) => {
          stored = job({ draft: body as Draft, updated_at: '2026-12-01T11:00:00Z' });
          return [200, stored];
        },
      }),
    );
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
    const { router } = renderApp('/imports/j1');

    // Nothing to discard on opening.
    const title = await screen.findByLabelText('Title');
    expect(canDiscard()).toBe(false);
    fireEvent.change(title, { target: { value: 'Test oat bars, chewy' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save draft' }));
    expect(await screen.findByText('Draft saved. The import stays in review.')).toBeVisible();
    expect(canDiscard()).toBe(false);

    // A mistake after the save: a new title and a pick for the tied line.
    fireEvent.change(screen.getByLabelText('Title'), { target: { value: 'Oops' } });
    fireEvent.click(within(ingredient(2)).getByRole('button', { name: 'Pâte' }));
    // Asked first: staying keeps the form as it is.
    discardChanges();
    expect(confirm).toHaveBeenCalledWith(DISCARD_CHANGES_QUESTION);
    expect(screen.getByLabelText('Title')).toHaveValue('Oops');

    confirm.mockReturnValue(true);
    discardChanges();
    // Back to the draft as saved: its title, and the tied line still asked.
    await waitFor(() => expect(screen.getByLabelText('Title')).toHaveValue('Test oat bars, chewy'));
    expect(within(ingredient(2)).getByRole('button', { name: 'Pâte' })).toBeInTheDocument();
    expect(within(ingredient(2)).getByRole('button', { name: 'Pâté' })).toBeInTheDocument();
    // The review started afresh: focus starts at the top.
    expect(screen.getByRole('heading', { name: 'Review the import' })).toHaveFocus();
    expect(canDiscard()).toBe(false);
    // The import is still there, and nothing was deleted or saved as a recipe.
    expect(screen.getByRole('button', { name: 'Discard import' })).toBeInTheDocument();
    expect(calls.some((c) => c.method === 'DELETE' || c.path === '/api/imports/j1/save')).toBe(
      false,
    );

    // Nothing unsaved: leaving does not ask. Settled first, as a click would be: the review that
    // starts afresh is drawn before its effects have run.
    await settled();
    confirm.mockClear();
    await router.navigate('/imports');
    expect(await screen.findByRole('heading', { name: 'Import a recipe' })).toBeVisible();
    expect(confirm).not.toHaveBeenCalled();
  });

  it('goes back to the draft as saved elsewhere since, not as last had here (#485)', async () => {
    let elsewhere = false;
    fakeApi(
      reviewRoutes({
        'GET /api/imports/j1': () => [
          200,
          elsewhere
            ? job({
                draft: { ...draft(), title: 'Test oat bars, from the other tab' },
                updated_at: '2026-12-01T12:00:00Z',
              })
            : job(),
        ],
      }),
    );
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    renderApp('/imports/j1');
    fireEvent.change(await screen.findByLabelText('Title'), { target: { value: 'Oops' } });
    elsewhere = true;
    discardChanges();
    await waitFor(() =>
      expect(screen.getByLabelText('Title')).toHaveValue('Test oat bars, from the other tab'),
    );
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('holds the review while it goes back to the saved draft, and is held itself while saving (#485)', async () => {
    let give: (answer: [number, unknown]) => void = () => undefined;
    let waiting = false;
    let putGive: (answer: [number, unknown]) => void = () => undefined;
    const calls = fakeApi(
      reviewRoutes({
        'GET /api/imports/j1': () =>
          waiting
            ? new Promise<[number, unknown]>((resolve) => {
                give = resolve;
              })
            : [200, job()],
        'PUT /api/imports/j1/draft': () =>
          new Promise<[number, unknown]>((resolve) => {
            putGive = resolve;
          }),
      }),
    );
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true);
    renderApp('/imports/j1');
    fireEvent.change(await screen.findByLabelText('Title'), { target: { value: 'Oops' } });

    // While the draft is being saved, it cannot be discarded.
    fireEvent.click(screen.getByRole('button', { name: 'Save draft' }));
    expect(canDiscard()).toBe(false);
    await waitFor(() => expect(calls.some((c) => c.method === 'PUT')).toBe(true));
    putGive([503, { detail: 'down' }]);
    await waitFor(() => expect(canDiscard()).toBe(true));

    // While the saved draft is fetched: said, and nothing can be typed, saved or discarded again.
    waiting = true;
    discardChanges();
    const pressed = await screen.findByRole('button', { name: 'Discarding changes…' });
    // Heard too, as the button is off.
    expect(
      screen.getByText('Discarding changes…', { selector: '[role="status"]' }),
    ).toBeInTheDocument();
    expect(pressed).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Save draft' })).toBeDisabled();
    expect(screen.getByLabelText('Title').closest('[inert]')).not.toBeNull();
    expect(confirm).toHaveBeenCalledTimes(1);

    give([200, job()]);
    await waitFor(() => expect(screen.getByLabelText('Title')).toHaveValue('Test oat bars'));
    expect(screen.getByLabelText('Title').closest('[inert]')).toBeNull();
    expect(screen.getByRole('button', { name: 'More actions' })).toBeEnabled();
    expect(canDiscard()).toBe(false);
  });

  it('goes back to the draft last had here without asking the server while offline (#485)', async () => {
    const calls = fakeApi(
      reviewRoutes({
        'PUT /api/imports/j1/draft': (body) => [200, job({ draft: body as Draft })],
      }),
    );
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    renderApp('/imports/j1');
    fireEvent.change(await screen.findByLabelText('Title'), { target: { value: 'Saved title' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save draft' }));
    expect(await screen.findByText('Draft saved. The import stays in review.')).toBeVisible();
    fireEvent.change(screen.getByLabelText('Title'), { target: { value: 'Oops' } });

    vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(false);
    const before = calls.filter((c) => c.path === '/api/imports/j1').length;
    discardChanges();
    await waitFor(() => expect(screen.getByLabelText('Title')).toHaveValue('Saved title'));
    expect(calls.filter((c) => c.path === '/api/imports/j1').length).toBe(before);
  });

  it('discards the changes to the draft last saved here when the server does not answer (#485)', async () => {
    let down = false;
    fakeApi(
      reviewRoutes({
        'GET /api/imports/j1': () => (down ? [503, { detail: 'down' }] : [200, job()]),
        'PUT /api/imports/j1/draft': (body) => [200, job({ draft: body as Draft })],
      }),
    );
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    renderApp('/imports/j1');
    fireEvent.change(await screen.findByLabelText('Title'), { target: { value: 'Saved title' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save draft' }));
    expect(await screen.findByText('Draft saved. The import stays in review.')).toBeVisible();

    down = true;
    fireEvent.change(screen.getByLabelText('Title'), { target: { value: 'Oops' } });
    discardChanges();
    await waitFor(() => expect(screen.getByLabelText('Title')).toHaveValue('Saved title'));
    expect(canDiscard()).toBe(false);
  });

  it('stops saying progress is saved once the form changes again', async () => {
    fakeApi(
      reviewRoutes({
        'PUT /api/imports/j1/draft': (body) => [200, job({ draft: body as Draft })],
      }),
    );
    renderApp('/imports/j1');
    fireEvent.change(await screen.findByLabelText('Title'), { target: { value: 'Changed' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save draft' }));
    expect(await screen.findByText('Draft saved. The import stays in review.')).toBeVisible();
    fireEvent.change(screen.getByLabelText('Title'), { target: { value: 'Changed again' } });
    expect(screen.queryByText('Draft saved. The import stays in review.')).toBeNull();
  });
});

/** An invented shortbread whose steps carry suggested inputs (#46); every line is matched. */
function shortbread(): Draft {
  const sugar = (quantity: number, group: string) => ({
    text: `${quantity} g caster sugar`,
    quantity_text: `${quantity} g`,
    quantity,
    unit: 'g',
    name: 'caster sugar',
    ingredient_id: 'i-sugar',
    group_label: group,
  });
  return {
    title: 'Test shortbread',
    lines: [
      {
        text: '200 g plain flour',
        quantity_text: '200 g',
        quantity: 200,
        unit: 'g',
        name: 'plain flour',
        ingredient_id: 'i-flour',
      },
      sugar(100, 'Biscuit'),
      sugar(30, 'Topping'),
    ],
    steps: [
      {
        text: 'Rub half the flour into the sugar.',
        suggested_inputs: [{ lines: [0], mention: 'flour', portion: '½', confidence: 'medium' }],
      },
      {
        text: 'Sprinkle with the sugar.',
        suggested_inputs: [{ lines: [1, 2], mention: 'sugar', confidence: 'low' }],
      },
      {
        text: 'Add the remaining flour.',
        suggested_inputs: [{ lines: [0], mention: 'flour', confidence: 'medium' }],
      },
    ],
  };
}

const step = (n: number) => screen.getByRole('listitem', { name: `Step ${n}` });

describe('suggested step inputs', () => {
  it('keeps a box ticked meanwhile where it is when a suggestion is unticked (#484)', async () => {
    const draft: Draft = {
      ...shortbread(),
      steps: [
        {
          text: 'Rub the flour into the sugar.',
          suggested_inputs: [
            { lines: [0], mention: 'flour', confidence: 'high', reason: 'named' },
            { lines: [1], mention: 'sugar', confidence: 'high', reason: 'named' },
          ],
        },
      ],
    };
    fakeApi(reviewRoutes({}, job({ draft })));
    renderApp('/imports/j1');
    await screen.findByLabelText('Title');

    const notYet = within(step(1)).getByRole('group', { name: 'Ingredients not used yet' });
    const topping = within(notYet).getByRole('checkbox', { name: '30 g Caster sugar' });
    topping.focus();
    fireEvent.click(topping);
    fireEvent.click(within(step(1)).getByRole('checkbox', { name: /^200 g Plain flour/ }));
    // The flour suggestion is dropped; the box ticked meanwhile has not moved.
    expect(topping.isConnected).toBe(true);
    expect(topping).toBeChecked();
    expect(within(notYet).getByRole('checkbox', { name: '30 g Caster sugar' })).toBe(topping);
    // And the flour is back in the list, to tick by hand.
    expect(within(notYet).getByRole('checkbox', { name: '200 g Plain flour' })).not.toBeChecked();
  });

  it('uses only the suggestions the cook accepts, sent as the form sends inputs (#484)', async () => {
    const calls = fakeApi(
      reviewRoutes(
        { 'POST /api/imports/j1/save': () => [201, savedRecipe()] },
        job({ draft: shortbread() }),
      ),
    );
    const { router } = renderApp('/imports/j1');
    await screen.findByLabelText('Title');

    // Nothing is an input yet: each suggestion waits first in its step's "Uses", ticked but dashed.
    const first = within(step(1)).getByRole('group', { name: /^Suggested/ });
    expect(first).toHaveAccessibleName('Suggested · not used until you accept');
    const flour = within(first).getByRole('checkbox', {
      name: '½ of 200 g Plain flour, as “flour”',
    });
    expect(flour).toBeChecked();
    // Listed once, as the suggestion: not again under the ingredients not used yet.
    expect(within(step(1)).queryByRole('checkbox', { name: '200 g Plain flour' })).toBeNull();
    expect(within(step(1)).getByText('Uses (1 suggested)')).toBeInTheDocument();
    fireEvent.click(within(first).getByRole('button', { name: 'Accept 1 suggestion for step 1' }));
    const own = within(step(1)).getByRole('group', { name: 'In this step' });
    expect(within(own).getByRole('checkbox', { name: '200 g Plain flour' })).toBeChecked();
    expect(within(step(1)).getByLabelText('How much of 200 g Plain flour')).toHaveValue('½');
    expect(within(step(1)).queryByRole('group', { name: /^Suggested/ })).toBeNull();
    // Focus moves to what the step now uses, not to the page.
    await waitFor(() =>
      expect(within(own).getByRole('checkbox', { name: '200 g Plain flour' })).toHaveFocus(),
    );

    // A name two lines answer to: the cook picks which.
    const second = within(step(2)).getByRole('list', { name: 'Choices for step 2' });
    expect(second).toHaveTextContent('“sugar”: which one?');
    expect(within(step(2)).queryByRole('button', { name: /^Accept/ })).toBeNull();
    fireEvent.click(
      within(second).getByRole('button', { name: 'Use 30 g Caster sugar for “sugar” in step 2' }),
    );
    expect(within(step(2)).getByRole('checkbox', { name: '30 g Caster sugar' })).toBeChecked();
    expect(within(step(2)).getByRole('checkbox', { name: '100 g Caster sugar' })).not.toBeChecked();

    // Cleared, a suggestion is never used.
    fireEvent.click(
      within(step(3)).getByRole('button', { name: 'Clear the suggestions for step 3' }),
    );
    expect(within(step(3)).queryByRole('group', { name: /^Suggested/ })).toBeNull();
    await waitFor(() => expect(within(step(3)).getByText('Uses')).toHaveFocus());
    expect(screen.queryByRole('button', { name: 'Skip all suggestions' })).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: 'Save recipe' }));
    await waitFor(() => expect(router.state.location.pathname).toBe('/recipes/r-new'));
    const save = calls.find((c) => c.path === '/api/imports/j1/save')!;
    expect((save.body as { steps: object[] }).steps).toEqual([
      expect.objectContaining({ input_lines: [0], portions: [{ line: 0, text: '½' }] }),
      expect.objectContaining({ input_lines: [2], portions: [] }),
      expect.objectContaining({ input_lines: [], portions: [] }),
    ]);
  });

  it('saves a suggestion left ticked but not accepted as nothing (rule 7)', async () => {
    const calls = fakeApi(
      reviewRoutes(
        { 'POST /api/imports/j1/save': () => [201, savedRecipe()] },
        job({ draft: shortbread() }),
      ),
    );
    const { router } = renderApp('/imports/j1');
    await screen.findByLabelText('Title');
    expect(
      within(step(1)).getByRole('checkbox', { name: /^½ of 200 g Plain flour/ }),
    ).toBeChecked();

    fireEvent.click(screen.getByRole('button', { name: 'Save recipe' }));
    await waitFor(() => expect(router.state.location.pathname).toBe('/recipes/r-new'));
    const save = calls.find((c) => c.path === '/api/imports/j1/save')!;
    for (const sent of (save.body as { steps: { input_lines: number[] }[] }).steps) {
      expect(sent.input_lines).toEqual([]);
    }
  });

  it('names what the steps leave unused, used only in part, or used twice, above the method (#484)', async () => {
    fakeApi(reviewRoutes({}, job({ draft: shortbread() })));
    renderApp('/imports/j1');
    await screen.findByLabelText('Title');
    const notes = () =>
      within(screen.getByRole('list', { name: 'How the steps use the ingredients' }))
        .getAllByRole('listitem')
        .map((item) => item.textContent);

    // Three lines, none used; steps 1 and 2 used by no later step (step 3 is the last).
    expect(notes()).toEqual([
      '3 ingredients no step uses yet: 200 g Plain flour, 100 g Caster sugar and 30 g Caster sugar.',
      'No later step uses steps 1 and 2.',
    ]);
    // Read where it stands, not announced at every tick.
    const list = screen.getByRole('list', { name: 'How the steps use the ingredients' });
    expect(list.closest('[role="status"], [aria-live]')).toBeNull();

    // Step 1 takes half the flour: the other half is used by no step.
    fireEvent.click(screen.getByRole('button', { name: 'Accept 1 suggestion for step 1' }));
    expect(notes()).toEqual([
      '2 ingredients no step uses yet: 100 g Caster sugar and 30 g Caster sugar.',
      'No later step uses steps 1 and 2.',
      'Only ½ of 200 g Plain flour is used.',
    ]);
    // Step 3 then takes "the remaining flour": what is left, so all of it is used, once.
    fireEvent.click(screen.getByRole('button', { name: 'Accept 1 suggestion for step 3' }));
    expect(notes()).toEqual([
      '2 ingredients no step uses yet: 100 g Caster sugar and 30 g Caster sugar.',
      'No later step uses steps 1 and 2.',
    ]);
  });

  it('skips every suggestion at once, leaving plain-text steps', async () => {
    const calls = fakeApi(
      reviewRoutes(
        { 'POST /api/imports/j1/save': () => [201, savedRecipe()] },
        job({ draft: shortbread() }),
      ),
    );
    const { router } = renderApp('/imports/j1');
    await screen.findByLabelText('Title');

    expect(screen.getAllByRole('group', { name: /^Suggested/ })).toHaveLength(3);
    fireEvent.click(screen.getByRole('button', { name: 'Skip all suggestions' }));
    expect(screen.queryAllByRole('group', { name: /^Suggested/ })).toHaveLength(0);
    const skipped = await screen.findByText(/^Suggestions skipped/);
    await waitFor(() => expect(skipped).toHaveFocus());
    expect(skipped).toHaveAttribute('role', 'status');

    fireEvent.click(screen.getByRole('button', { name: 'Save recipe' }));
    await waitFor(() => expect(router.state.location.pathname).toBe('/recipes/r-new'));
    const save = calls.find((c) => c.path === '/api/imports/j1/save')!;
    for (const sent of (save.body as { steps: { input_lines: number[] }[] }).steps) {
      expect(sent.input_lines).toEqual([]);
    }
  });

  it('uses an earlier step a model suggested only once the cook accepts it (#230)', async () => {
    const roll = {
      title: 'Test sponge roll',
      lines: [],
      steps: [
        { text: 'Whisk the eggs and sugar.' },
        { text: 'Whip the cream.' },
        {
          text: 'Fold the flour into the egg mixture.',
          suggested_inputs: [
            { steps: [0], mention: 'the egg mixture', confidence: 'medium' as const },
          ],
        },
        {
          text: 'Spread with half the whipped cream.',
          suggested_inputs: [
            {
              steps: [1],
              mention: 'half the whipped cream',
              portion: '½' as const,
              confidence: 'medium' as const,
            },
          ],
        },
      ],
    };
    const calls = fakeApi(
      reviewRoutes(
        { 'POST /api/imports/j1/save': () => [201, savedRecipe()] },
        job({ draft: roll }),
      ),
    );
    const { router } = renderApp('/imports/j1');
    await screen.findByLabelText('Title');

    // Offered first in the step's "Uses", never used by itself.
    const third = within(step(3)).getByRole('group', { name: /^Suggested/ });
    expect(
      within(third).getByRole('checkbox', { name: 'step 1, as “the egg mixture”' }),
    ).toBeChecked();
    expect(within(step(3)).queryByRole('checkbox', { name: /^Step 1/, checked: true })).toBeNull();
    fireEvent.click(within(third).getByRole('button', { name: 'Accept 1 suggestion for step 3' }));
    expect(within(step(3)).getByRole('checkbox', { name: /^Step 1/ })).toBeChecked();
    expect(within(step(3)).queryByRole('group', { name: /^Suggested/ })).toBeNull();

    // With the fraction the model read: half of step 2.
    expect(
      within(step(4)).getByRole('checkbox', { name: '½ of step 2, as “half the whipped cream”' }),
    ).toBeChecked();
    fireEvent.click(
      within(step(4)).getByRole('button', { name: 'Accept 1 suggestion for step 4' }),
    );
    expect(within(step(4)).getByRole('checkbox', { name: /^Step 2/ })).toBeChecked();
    expect(within(step(4)).getByLabelText('How much of step 2')).toHaveValue('½');

    fireEvent.click(screen.getByRole('button', { name: 'Save recipe' }));
    await waitFor(() => expect(router.state.location.pathname).toBe('/recipes/r-new'));
    const save = calls.find((c) => c.path === '/api/imports/j1/save')!;
    expect((save.body as { steps: object[] }).steps).toEqual([
      expect.objectContaining({ input_steps: [], portions: [] }),
      expect.objectContaining({ input_steps: [], portions: [] }),
      expect.objectContaining({ input_steps: [0], portions: [] }),
      expect.objectContaining({ input_steps: [1], portions: [{ step: 1, text: '½' }] }),
    ]);
  });

  it('opens "Uses" again when a suggestion comes back, as a step moves back above it (#576)', async () => {
    const draft = {
      title: 'Test sponge',
      lines: [],
      steps: [
        { text: 'Heat the oven.' },
        { text: 'Whisk the eggs.' },
        {
          text: 'Bake for 20 minutes.',
          suggested_inputs: [{ steps: [1], mention: 'the eggs', confidence: 'medium' as const }],
        },
      ],
    };
    fakeApi(reviewRoutes({}, job({ draft })));
    renderApp('/imports/j1');
    await screen.findByLabelText('Title');
    const bake = step(3);
    const uses = bake.querySelector('details')!;
    // Open for its suggestion; the cook closes it.
    expect(uses).toHaveAttribute('open');
    fireEvent.click(within(bake).getByText(/^Uses/));
    await waitFor(() => expect(uses).not.toHaveAttribute('open'));

    // Step 2 moved below the bake, its suggestion is gone; moved back, the suggestion is there again.
    fireEvent.click(within(step(2)).getByRole('button', { name: 'Move step 2 down' }));
    expect(within(step(2)).queryByRole('group', { name: /^Suggested/ })).toBeNull();
    fireEvent.click(within(step(3)).getByRole('button', { name: 'Move step 3 up' }));

    expect(step(3)).toBe(bake);
    expect(within(bake).getByText('Uses (1 suggested)')).toBeInTheDocument();
    await waitFor(() => expect(uses).toHaveAttribute('open'));
  });

  it('shows why each was suggested, drops one unticked, and accepts those left (#484)', async () => {
    const draft = {
      title: 'Test sponge',
      lines: [],
      steps: [
        { text: 'Heat the oven and line a tin.' },
        { text: 'Whisk the eggs.' },
        {
          text: 'Bake for 20 minutes.',
          suggested_inputs: [
            {
              steps: [1],
              mention: '',
              confidence: 'low' as const,
              reason: 'follows on from step 2',
            },
            { steps: [0], mention: '', confidence: 'medium' as const, reason: 'set up in step 1' },
          ],
        },
      ],
    };
    const calls = fakeApi(
      reviewRoutes(
        {
          'POST /api/imports/j1/save': () => [201, savedRecipe()],
          'PUT /api/imports/j1/draft': (body) => [200, job({ draft: body as Draft })],
        },
        job({ draft }),
      ),
    );
    const { router } = renderApp('/imports/j1');
    await screen.findByLabelText('Title');

    const third = within(step(3)).getByRole('group', { name: /^Suggested/ });
    // No words named them: each says only why.
    const follows = within(third).getByRole('checkbox', { name: 'step 2, follows on from step 2' });
    const setUp = within(third).getByRole('checkbox', { name: 'step 1, set up in step 1' });
    expect(
      within(third).getByRole('button', { name: 'Accept 2 suggestions for step 3' }),
    ).toHaveTextContent('Accept these 2');
    // Unticked, a suggestion is dropped at once, the focus going to the one left.
    setUp.focus();
    fireEvent.click(setUp);
    expect(setUp.isConnected).toBe(false);
    await waitFor(() => expect(follows).toHaveFocus());
    expect(follows).toBeChecked();
    // Saved as a draft, it is not among the suggestions stored, so it never comes back ticked.
    fireEvent.click(screen.getByRole('button', { name: 'Save draft' }));
    await waitFor(() => expect(calls.some((c) => c.method === 'PUT')).toBe(true));
    const kept = calls.find((c) => c.method === 'PUT')!.body as Draft;
    expect(kept.steps?.[2]?.suggested_inputs).toEqual([
      expect.objectContaining({ steps: [1], reason: 'follows on from step 2' }),
    ]);
    const accept = within(third).getByRole('button', { name: 'Accept 1 suggestion for step 3' });
    expect(accept).toHaveTextContent('Accept this one');
    fireEvent.click(accept);

    // Only the one left ticked is used.
    expect(within(step(3)).queryByRole('group', { name: /^Suggested/ })).toBeNull();
    const own = within(step(3)).getByRole('group', { name: 'In this step' });
    expect(within(own).getByRole('checkbox', { name: /^Step 2/ })).toBeChecked();
    expect(within(step(3)).queryByRole('checkbox', { name: /^Step 1/, checked: true })).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: 'Save recipe' }));
    await waitFor(() => expect(router.state.location.pathname).toBe('/recipes/r-new'));
    const save = calls.find((c) => c.path === '/api/imports/j1/save')!;
    expect(
      (save.body as { steps: { input_steps: number[] }[] }).steps.map((s) => s.input_steps),
    ).toEqual([[], [], [1]]);
  });
});

/** An invented soda bread: 2 cups of flour and a tablespoon of soda, where a teaspoon was likely meant. */
function sodaJob(): ImportJobOut {
  return job({
    draft: {
      title: 'Test soda bread',
      region: 'us',
      lines: [
        {
          text: '2 cups plain flour',
          quantity_text: '2 cups',
          quantity: 2,
          unit: 'us_cup',
          name: 'plain flour',
          ingredient_id: 'i-flour',
        },
        {
          text: '1 tbsp baking soda',
          quantity_text: '1',
          quantity: 1,
          unit: 'us_tbsp',
          name: 'baking soda',
          ingredient_id: 'i-soda',
        },
      ],
      steps: [{ text: 'Mix and bake.' }],
    },
  });
}

type CheckLine = {
  key: string;
  ingredient_id: string;
  quantity: number | null;
  quantity_text: string | null;
};

/**
 * The server's check, worked by hand for this recipe: 2 cups flour is 249.84 g; 1 tbsp soda (13.796 g) is
 * 5.52 % of it, and 1 tsp (4.5987 g) would be 1.84 %. Any other amount of soda here is no hint.
 */
function sodaCheck(body: unknown): [number, unknown] {
  const lines = (body as { lines: CheckLine[] }).lines;
  const soda = lines.find((line) => line.ingredient_id === 'i-soda');
  // Read as the server would: the import's number, or a retyped whole number ("1/3" reads as none here).
  const amount = soda ? (soda.quantity ?? Number(soda.quantity_text)) : NaN;
  const tablespoon = amount >= 1;
  return [
    200,
    {
      flour_g: 249.84,
      checked: soda ? [soda.key] : [],
      not_checked_reason: null,
      hints:
        soda && tablespoon
          ? [
              {
                keys: [soda.key],
                ingredient_id: 'i-soda',
                share: 0.05522,
                typical_low: 0.009,
                typical_high: 0.018,
                source: '¼–½ tsp per cup of flour (invented test source)',
                suggestion: { quantity: 1, unit: 'us_tsp', share: 0.01841 },
              },
            ]
          : [],
      unweighed: [],
    },
  ];
}

const SODA_INGREDIENTS = [...INGREDIENTS, { id: 'i-soda', name: 'Baking soda', aliases: [] }];

function sodaRoutes(extra: Routes = {}): Routes {
  return reviewRoutes(
    {
      'GET /api/ingredients': () => [200, SODA_INGREDIENTS],
      'POST /api/quantity-checks': sodaCheck,
      ...extra,
    },
    sodaJob(),
  );
}

describe('quantity checks on the import review (#143)', () => {
  it('shows a hint under the line, with the likely slip as a question, never as a fix', async () => {
    const calls = fakeApi(sodaRoutes());
    renderApp('/imports/j1');

    const note = await screen.findByRole('note', { name: 'Amount to check on line 2' });
    expect(note).toHaveTextContent(
      'Check this amount. Baking soda here is 5.5 % of the flour weight; recipes usually use 0.9–1.8 %. Did the source mean 1 tsp?',
    );
    expect(note).toHaveTextContent(
      'Typical range: ¼–½ tsp per cup of flour (invented test source).',
    );
    expect(within(ingredient(2)).getByRole('note')).toBe(note);
    // Words only: the one button hides the note; nothing offers to change the amount.
    expect(within(note).getAllByRole('button')).toHaveLength(1);
    expect(within(note).getByRole('button')).toHaveTextContent('Looks right');
    const summary = screen.getByRole('region', { name: 'What needs you' });
    expect(within(summary).getByRole('link')).toHaveTextContent('1 amount to check: Baking soda');
    expect(within(editLine(2)).getByLabelText('Amount')).toHaveValue('1');
    // The check was sent the lines as the import read them.
    const sent = calls.find((c) => c.path === '/api/quantity-checks')!.body as {
      region: string;
      lines: CheckLine[];
    };
    expect(sent.region).toBe('us');
    expect(
      sent.lines.map((line) => [line.ingredient_id, line.quantity, line.quantity_text]),
    ).toEqual([
      ['i-flour', 2, '2 cups'],
      ['i-soda', 1, '1'],
    ]);
  });

  it('clears the hint once the cook retypes the amount', async () => {
    const calls = fakeApi(sodaRoutes());
    renderApp('/imports/j1');

    await screen.findByRole('note', { name: 'Amount to check on line 2' });
    fireEvent.change(within(editLine(2)).getByLabelText('Amount'), { target: { value: '1/3' } });
    // Retyped text goes with no number, for the server to read as saving would; its answer: no hint.
    await waitFor(() =>
      expect(calls.filter((c) => c.path === '/api/quantity-checks')).toHaveLength(2),
    );
    expect(screen.queryByRole('note')).toBeNull();
    expect(screen.getByText('Nothing left to answer')).toBeInTheDocument();
    const last = calls.filter((c) => c.path === '/api/quantity-checks').at(-1)!.body as {
      lines: CheckLine[];
    };
    expect(last.lines[1]).toMatchObject({ quantity: null, quantity_text: '1/3' });
  });

  it('asks again of an amount that looked right once its line is put back as it was read', async () => {
    fakeApi(sodaRoutes());
    renderApp('/imports/j1');
    const note = await screen.findByRole('note', { name: 'Amount to check on line 2' });
    fireEvent.click(within(note).getByRole('button'));
    const summary = screen.getByRole('region', { name: 'What needs you' });
    expect(summary).toHaveTextContent(
      'Nothing left to answerEverything is as the page’s recipe data gives it, or as you answered.',
    );
    fireEvent.click(within(editLine(2)).getByRole('button', { name: 'Back to what was read' }));
    expect(screen.getByRole('note', { name: 'Amount to check on line 2' })).toBeInTheDocument();
    expect(summary).toHaveTextContent('1 thing needs you');
    expect(summary).toHaveTextContent('Everything else is as the page’s recipe data gives it.');
  });

  it('hides a hint the cook says looks right, and saves the amount as it stands', async () => {
    const calls = fakeApi(sodaRoutes({ 'POST /api/imports/j1/save': () => [201, savedRecipe()] }));
    const { router } = renderApp('/imports/j1');

    const note = await screen.findByRole('note', { name: 'Amount to check on line 2' });
    fireEvent.click(
      within(note).getByRole('button', {
        name: 'The amount on line 2 looks right: hide this note',
      }),
    );
    expect(screen.queryByRole('note')).toBeNull();
    expect(screen.getByText('Nothing left to answer')).toBeInTheDocument();
    // The button went with its note: focus stays on the line it was about.
    expect(
      within(ingredient(2)).getByRole('button', { name: 'Edit line 2: Baking soda' }),
    ).toHaveFocus();

    fireEvent.click(screen.getByRole('button', { name: 'Save recipe' }));
    await waitFor(() => expect(router.state.location.pathname).toBe('/recipes/r-new'));
    const save = calls.find((c) => c.path === '/api/imports/j1/save')!.body as {
      lines: { quantity_text: string; quantity: number; unit: string }[];
    };
    expect(save.lines[1]).toMatchObject({ quantity_text: '1', quantity: 1, unit: 'us_tbsp' });
  });

  it('a hint never stops a save', async () => {
    const calls = fakeApi(sodaRoutes({ 'POST /api/imports/j1/save': () => [201, savedRecipe()] }));
    const { router } = renderApp('/imports/j1');

    await screen.findByRole('note', { name: 'Amount to check on line 2' });
    fireEvent.click(screen.getByRole('button', { name: 'Save recipe' }));
    await waitFor(() => expect(router.state.location.pathname).toBe('/recipes/r-new'));
    const save = calls.find((c) => c.path === '/api/imports/j1/save')!.body as {
      lines: { quantity_text: string; quantity: number; unit: string }[];
    };
    expect(save.lines[1]).toMatchObject({ quantity_text: '1', quantity: 1, unit: 'us_tbsp' });
  });

  it('says the amounts were not checked when there is no flour weight', async () => {
    fakeApi(
      sodaRoutes({
        'POST /api/quantity-checks': () => [
          200,
          { flour_g: null, checked: [], not_checked_reason: 'no_flour', hints: [], unweighed: [] },
        ],
      }),
    );
    renderApp('/imports/j1');

    expect(await screen.findByText(/Amounts not checked: no flour weight\.$/)).toBeInTheDocument();
    expect(screen.queryByRole('note')).toBeNull();
  });

  it('says the amounts were not checked when the check fails', async () => {
    fakeApi(sodaRoutes({ 'POST /api/quantity-checks': () => [500, { detail: 'boom' }] }));
    renderApp('/imports/j1');

    expect(await screen.findByText(/Amounts not checked: the check failed\.$/)).toBeInTheDocument();
  });

  it('judges a retyped amount again, even after "Looks right"', async () => {
    fakeApi(sodaRoutes());
    renderApp('/imports/j1');

    const note = await screen.findByRole('note', { name: 'Amount to check on line 2' });
    fireEvent.click(within(note).getByRole('button', { name: /looks right/ }));
    expect(screen.queryByRole('note')).toBeNull();
    // "Looks right" vouched for 1 tbsp only: 2 tbsp is judged on its own.
    fireEvent.change(within(editLine(2)).getByLabelText('Amount'), { target: { value: '2' } });
    expect(
      await screen.findByRole('note', { name: 'Amount to check on line 2' }),
    ).toBeInTheDocument();
  });

  it('hides a hint while its line is being retyped, until the check answers again', async () => {
    let answer: (value: [number, unknown]) => void = () => {};
    let calls = 0;
    fakeApi(
      sodaRoutes({
        'POST /api/quantity-checks': (body) => {
          calls += 1;
          return calls === 1 ? sodaCheck(body) : new Promise((resolve) => (answer = resolve));
        },
      }),
    );
    renderApp('/imports/j1');

    await screen.findByRole('note', { name: 'Amount to check on line 2' });
    fireEvent.change(within(editLine(2)).getByLabelText('Amount'), { target: { value: '3' } });
    // The answer about "1" no longer describes the line: its hint goes at once.
    expect(screen.queryByRole('note')).toBeNull();
    await waitFor(() => expect(calls).toBe(2));
    answer([200, NOTHING_TO_CHECK]);
  });

  it('says on the line when its amount could not be weighed', async () => {
    fakeApi(
      sodaRoutes({
        'POST /api/quantity-checks': (body) => {
          const soda = (body as { lines: CheckLine[] }).lines[1]!;
          return [200, { ...NOTHING_TO_CHECK, flour_g: 249.84, unweighed: [soda.key] }];
        },
      }),
    );
    renderApp('/imports/j1');

    expect(
      await screen.findByText(/1 amount not checked: its weight is unknown\.$/),
    ).toBeInTheDocument();
    expect(
      within(editLine(2)).getByText(/^Amount not checked: its weight is unknown/),
    ).toBeInTheDocument();
  });
});

const CLAUDE = {
  state: 'available',
  provider: 'anthropic',
  model: 'claude-opus-5-5',
  local: false,
  translate: true,
} as const;
const ESTIMATE = { likely_usd: 0.0186, month_spent_usd: 0.081, monthly_cap_usd: 20 };

/** A photo import with nothing drafted yet, which Claude can read. */
function photoJob(overrides: Partial<ImportJobOut> = {}): ImportJobOut {
  return job({
    source_kind: 'file',
    source_url: null,
    final_url: null,
    original_name: 'card.jpg',
    media_type: 'image/jpeg',
    draft: null,
    draft_problem: null,
    extraction: CLAUDE,
    ...overrides,
  });
}

/** What Claude read: an invented honey cake. */
function honeyCake(): Draft {
  return {
    title: 'Invented honey cake',
    confidence: { title: 'medium' },
    lines: [],
  } as unknown as Draft;
}

const STARTED = '2026-12-27T18:00:00.000Z';
const AT_READ = '2026-12-27T18:01:00.000Z';
const RUNNING: ReadingOut = {
  ...NO_READING,
  state: 'running',
  provider: 'anthropic',
  started_at: STARTED,
};
const DONE: ReadingOut = { ...RUNNING, state: 'done', finished_at: '2026-12-27T18:01:00.000Z' };

/** The import as it is while the model reads it (#360): held, and said to be read. */
function whileRead(before: ImportJobOut, reading: ReadingOut = RUNNING): ImportJobOut {
  return { ...before, reading, extraction: { ...before.extraction, state: 'running' } };
}

/**
 * A model's reading on the fake server (#360): `POST .../extract` answers 202, `GET .../reading`
 * follows it, and the import is `before` until it ends, `after` then (its reading done, unless it
 * says another). `held`: it goes on until `end()`; else it ends at once.
 */
function reads(before: ImportJobOut, after: ImportJobOut, { held = false } = {}) {
  let state: 'idle' | 'running' | 'ended' = 'idle';
  const asked: [string | null, string | null][] = [];
  const ended = after.reading.state === null ? { ...after, reading: DONE } : after;
  const now = () => (state === 'ended' ? ended : state === 'running' ? whileRead(before) : before);
  const routes: Routes = {
    'POST /api/imports/j1/extract': (_body, query) => {
      asked.push([query.get('reader'), query.get('replace')]);
      state = held ? 'running' : 'ended';
      return [202, { ...RUNNING, state: 'queued' }];
    },
    'GET /api/imports/j1/reading': () => [200, now().reading],
    'GET /api/imports/j1': () => [200, now()],
  };
  return {
    asked,
    routes,
    end: () => {
      state = 'ended';
    },
  };
}

describe('reading the original with a model (#45)', () => {
  it('shows no button when no model is set up, or for a recipe found in another import', async () => {
    fakeApi(reviewRoutes());
    renderApp('/imports/j1');
    await screen.findByLabelText('Title');
    expect(screen.queryByRole('button', { name: /^Read/ })).toBeNull();
  });

  it('names the model, where the original goes and the likely cost, then reads it into the form', async () => {
    const calls = fakeApi(
      reviewRoutes(
        {
          'GET /api/imports/j1/extract/estimate': () => [200, ESTIMATE],
          ...reads(photoJob(), photoJob({ draft: honeyCake() })).routes,
        },
        photoJob(),
      ),
    );
    renderApp('/imports/j1');

    const button = await screen.findByRole('button', { name: 'Read with Claude' });
    expect(
      screen.getByText('Sends the original to Anthropic for claude-opus-5-5 to read.'),
    ).toBeInTheDocument();
    expect(
      await screen.findByText('About $0.02. This month: $0.09 of $20.00.'),
    ).toBeInTheDocument();
    expect(screen.getByLabelText('Title')).toHaveValue('');

    fireEvent.click(button);
    await waitFor(() => expect(screen.getByLabelText('Title')).toHaveValue('Invented honey cake'));
    const post = calls.find((c) => c.method === 'POST' && c.path === '/api/imports/j1/extract');
    expect(post).toBeDefined();
    expect(screen.getByRole('button', { name: 'Read again with Claude' })).toBeInTheDocument();
  });

  it('replaces a draft only once the cook confirms', async () => {
    const reading = reads(photoJob({ draft: draft() }), photoJob({ draft: honeyCake() }));
    const replaces = reading.asked;
    fakeApi(
      reviewRoutes(
        { 'GET /api/imports/j1/extract/estimate': () => [200, ESTIMATE], ...reading.routes },
        photoJob({ draft: draft() }),
      ),
    );
    const confirm = vi
      .spyOn(window, 'confirm')
      .mockReturnValueOnce(false)
      .mockReturnValueOnce(true);
    renderApp('/imports/j1');

    fireEvent.click(await screen.findByRole('button', { name: 'Read again with Claude' }));
    expect(confirm).toHaveBeenCalledWith(REPLACE_QUESTION);
    expect(replaces).toEqual([]);
    expect(screen.getByLabelText('Title')).toHaveValue('Test oat bars');

    fireEvent.click(screen.getByRole('button', { name: 'Read again with Claude' }));
    await waitFor(() => expect(screen.getByLabelText('Title')).toHaveValue('Invented honey cake'));
    expect(replaces).toEqual([['anthropic', 'true']]);
  });

  it('says it is reading, stops a second press, and follows the reading until it ends', async () => {
    const reading = reads(photoJob(), photoJob({ draft: honeyCake() }), { held: true });
    const calls = fakeApi(
      reviewRoutes(
        { 'GET /api/imports/j1/extract/estimate': () => [200, ESTIMATE], ...reading.routes },
        photoJob(),
      ),
    );
    renderApp('/imports/j1');

    fireEvent.click(await screen.findByRole('button', { name: 'Read with Claude' }));
    expect(
      await screen.findByText('Reading with the model… this can take a minute or two.'),
    ).toBeInTheDocument();
    expect(screen.getByText(/You can leave this page meanwhile/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Read with Claude' })).toBeDisabled();
    expect(changes(calls)).toHaveLength(1);
    // Polled for, a few columns at a time, while it goes on.
    await waitFor(() =>
      expect(calls.filter((c) => c.path === '/api/imports/j1/reading').length).toBeGreaterThan(0),
    );
    reading.end();
    await waitFor(() => expect(screen.getByLabelText('Title')).toHaveValue('Invented honey cake'), {
      timeout: 5000,
    });
    expect(changes(calls)).toHaveLength(1);
  }, 10_000);

  it('goes on to the variants a reading found, also when the import shows its end first', async () => {
    // The import's own reload, asked for as the reading starts, can come back after a quick reading has
    // ended, before the reading itself is polled: the review starts afresh from the new draft there.
    const reading = reads(
      photoJob(),
      photoJob({ draft: honeyCake(), model_read_at: AT_READ, reading: DONE }),
    );
    fakeApi(
      reviewRoutes(
        {
          'GET /api/imports/j1/extract/estimate': () => [200, ESTIMATE],
          ...reading.routes,
          // The reading found a variant beside it: listed from then on.
          'GET /api/imports': () => [
            200,
            reading.asked.length > 0
              ? [
                  summary('j1', 'Invented honey cake', null),
                  summary('j2', 'Invented spiced honey cake', 'j1'),
                ]
              : [],
          ],
        },
        photoJob(),
      ),
    );
    renderApp('/imports/j1');

    fireEvent.click(await screen.findByRole('button', { name: 'Read with Claude' }));
    expect(
      await screen.findByRole('heading', { name: 'Variants found with it (1)' }),
    ).toBeVisible();
  });

  it("says why a reading failed, in the server's words, and keeps the form", async () => {
    fakeApi(
      reviewRoutes(
        {
          'GET /api/imports/j1/extract/estimate': () => [200, ESTIMATE],
          'POST /api/imports/j1/extract': () => [
            402,
            {
              code: 'over_budget',
              detail: 'this month $19.99 of $20.00 is spent or reserved',
            },
          ],
        },
        photoJob(),
      ),
    );
    renderApp('/imports/j1');

    const confirm = vi.spyOn(window, 'confirm').mockReturnValueOnce(true);
    fireEvent.change(await screen.findByLabelText('Title'), { target: { value: 'Kept' } });
    fireEvent.click(screen.getByRole('button', { name: 'Read with Claude' }));
    expect(confirm).toHaveBeenCalledWith(REPLACE_TYPED_QUESTION);
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'This month $19.99 of $20.00 is spent or reserved.',
    );
    expect(screen.getByLabelText('Title')).toHaveValue('Kept');
  });

  it('says a local model runs on this PC, and asks for no estimate', async () => {
    const calls = fakeApi(
      reviewRoutes(
        {},
        photoJob({
          extraction: {
            state: 'available',
            provider: 'ollama',
            model: 'llava',
            local: true,
            translate: true,
          },
        }),
      ),
    );
    renderApp('/imports/j1');

    expect(
      await screen.findByRole('button', { name: 'Read with the local model' }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        /^Runs on this PC \(llava\): the original never leaves it, and it costs nothing\./,
      ),
    ).toBeInTheDocument();
    expect(calls.some((c) => c.path.endsWith('/estimate'))).toBe(false);
  });

  it('points a recipe found in another import back to that one', async () => {
    fakeApi(reviewRoutes({}, photoJob({ draft: honeyCake(), extracted_from: 'j0' })));
    renderApp('/imports/j1');

    await screen.findByLabelText('Title');
    expect(screen.queryByRole('button', { name: /^Read/ })).toBeNull();
    expect(screen.getByRole('link', { name: 'the import it was found in' })).toHaveAttribute(
      'href',
      '/imports/j0',
    );
  });
});

describe('reading the original with a model: review of #215', () => {
  it("never resets another import's form when a reading started elsewhere ends", async () => {
    const reading = reads(photoJob(), photoJob({ draft: honeyCake() }), { held: true });
    fakeApi(
      reviewRoutes(
        {
          'GET /api/imports/j1/extract/estimate': () => [200, ESTIMATE],
          ...reading.routes,
          'GET /api/imports/j2': () => [
            200,
            job({ id: 'j2', original_url: '/api/imports/j2/original' }),
          ],
          'GET /api/imports/j2/text': () => [200, 'Test oat bars'],
        },
        photoJob(),
      ),
    );
    const { router } = renderApp('/imports/j1');
    fireEvent.click(await screen.findByRole('button', { name: 'Read with Claude' }));
    await screen.findByText('Reading with the model… this can take a minute or two.');

    await router.navigate('/imports/j2');
    await waitFor(() => expect(screen.getByLabelText('Title')).toHaveValue('Test oat bars'));
    fireEvent.change(screen.getByLabelText('Title'), { target: { value: 'My j2 edit' } });
    reading.end();
    await act(() => new Promise((resolve) => setTimeout(resolve, 2500))); // a poll's time
    await settled();
    expect(screen.getByLabelText('Title')).toHaveValue('My j2 edit');
  });

  it('asks before replacing what the cook typed, even with no draft', async () => {
    const calls = fakeApi(
      reviewRoutes(
        {
          'GET /api/imports/j1/extract/estimate': () => [200, ESTIMATE],
          'POST /api/imports/j1/extract': () => [200, photoJob({ draft: honeyCake() })],
        },
        photoJob(),
      ),
    );
    const confirm = vi.spyOn(window, 'confirm').mockReturnValueOnce(false);
    renderApp('/imports/j1');

    fireEvent.change(await screen.findByLabelText('Title'), { target: { value: 'Typed' } });
    fireEvent.click(screen.getByRole('button', { name: 'Read with Claude' }));
    expect(confirm).toHaveBeenCalledWith(REPLACE_TYPED_QUESTION);
    expect(changes(calls)).toEqual([]);
    expect(screen.getByLabelText('Title')).toHaveValue('Typed');
  });

  it('keeps the form out of reach while the model reads', async () => {
    fakeApi(
      reviewRoutes(
        {
          'GET /api/imports/j1/extract/estimate': () => [200, ESTIMATE],
          ...reads(photoJob(), photoJob({ draft: honeyCake() }), { held: true }).routes,
        },
        photoJob(),
      ),
    );
    renderApp('/imports/j1');
    const title = await screen.findByLabelText('Title');
    expect(title.closest('[inert]')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Read with Claude' }));
    await screen.findByText('Reading with the model… this can take a minute or two.');
    expect(screen.getByLabelText('Title').closest('[inert]')).not.toBeNull();
  });

  it('says plainly why the server would not read it, and reloads the import', async () => {
    const calls = fakeApi(
      reviewRoutes(
        {
          'GET /api/imports/j1/extract/estimate': () => [200, ESTIMATE],
          'POST /api/imports/j1/extract': () => [
            409,
            {
              code: 'has_draft',
              detail: 'import 3f2a already has a draft; replace it to extract again',
            },
          ],
        },
        photoJob(),
      ),
    );
    renderApp('/imports/j1');
    fireEvent.click(await screen.findByRole('button', { name: 'Read with Claude' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'This import already has a draft: press Read again to replace it.',
    );
    await waitFor(() =>
      expect(calls.filter((c) => c.method === 'GET' && c.path === '/api/imports/j1')).toHaveLength(
        2,
      ),
    );
  });

  it('waits while the model is busy with the import some other way', async () => {
    fakeApi(
      reviewRoutes(
        { 'GET /api/imports/j1/extract/estimate': () => [200, ESTIMATE] },
        photoJob({ extraction: { ...CLAUDE, state: 'running' } }),
      ),
    );
    renderApp('/imports/j1');
    expect(
      await screen.findByText('Reading with the model… this can take a minute or two.'),
    ).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Read with Claude' })).toBeDisabled();
  });

  it('picks a reading up again after a reload, and shows its draft once it ends (#360)', async () => {
    let ended = false;
    const calls = fakeApi(
      reviewRoutes(
        {
          'GET /api/imports/j1/extract/estimate': () => [200, ESTIMATE],
          'GET /api/imports/j1/reading': () => [200, ended ? DONE : RUNNING],
          'GET /api/imports/j1': () => [
            200,
            ended
              ? photoJob({ draft: honeyCake(), model_read_at: AT_READ, reading: DONE })
              : whileRead(photoJob()),
          ],
        },
        photoJob(),
      ),
    );
    renderApp('/imports/j1');
    expect(
      await screen.findByText('Reading with the model… this can take a minute or two.'),
    ).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Read with Claude' })).toBeDisabled();
    expect(screen.getByLabelText('Title').closest('[inert]')).not.toBeNull();
    ended = true;
    await waitFor(() => expect(screen.getByLabelText('Title')).toHaveValue('Invented honey cake'), {
      timeout: 5000,
    });
    expect(screen.getByLabelText('Title').closest('[inert]')).toBeNull();
    expect(changes(calls)).toEqual([]); // followed, never asked for again
  }, 10_000);

  it('says why a reading failed, and tries it again from the reply kept, at no cost (#360)', async () => {
    const failed: ReadingOut = {
      ...RUNNING,
      state: 'failed',
      finished_at: '2026-12-27T18:01:00.000Z',
      error: 'The reading failed on the server; its log has the details. Try again.',
      error_code: 'failed',
      retry_sends: 'nothing',
    };
    let retried = false;
    const calls = fakeApi(
      reviewRoutes(
        {
          'GET /api/imports/j1/extract/estimate': () => [200, ESTIMATE],
          'POST /api/imports/j1/extract/retry': () => {
            retried = true;
            return [202, { ...RUNNING, state: 'queued' }];
          },
          'GET /api/imports/j1/reading': () => [200, retried ? DONE : failed],
          'GET /api/imports/j1': () => [
            200,
            retried
              ? photoJob({ draft: honeyCake(), model_read_at: AT_READ, reading: DONE })
              : photoJob({ reading: failed }),
          ],
        },
        photoJob(),
      ),
    );
    renderApp('/imports/j1');
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent(
      'The reading failed on the server; its log has the details. Try again.',
    );
    expect(alert).toHaveTextContent(
      "Reads the model's reply again, which had arrived: nothing is sent, and it costs nothing more.",
    );
    fireEvent.click(within(alert).getByRole('button', { name: 'Try again' }));
    await waitFor(() => expect(screen.getByLabelText('Title')).toHaveValue('Invented honey cake'));
    expect(changes(calls).map((c) => c.path)).toEqual(['/api/imports/j1/extract/retry']);
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('says a failed reading with no reply is sent again, at its likely cost (#360)', async () => {
    const failed: ReadingOut = {
      ...RUNNING,
      state: 'failed',
      finished_at: '2026-12-27T18:01:00.000Z',
      error: 'The model could not be reached; try again',
      error_code: 'model_unreachable',
      retry_sends: 'original',
    };
    fakeApi(
      reviewRoutes(
        { 'GET /api/imports/j1/extract/estimate': () => [200, ESTIMATE] },
        photoJob({ reading: failed }),
      ),
    );
    renderApp('/imports/j1');
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('The model could not be reached; try again.');
    expect(
      await within(alert).findByText(
        'Sends the original to Anthropic again. About $0.02. This month: $0.09 of $20.00.',
      ),
    ).toBeInTheDocument();
    expect(within(alert).getByRole('button', { name: 'Try again' })).toBeEnabled();
  });
});

describe('a local model and a PDF (#442)', () => {
  it('offers to read it on this PC, and says that takes minutes while it does', async () => {
    fakeApi(
      reviewRoutes(
        { 'POST /api/imports/j1/extract': () => new Promise(() => {}) },
        photoJob({
          media_type: 'application/pdf',
          original_name: 'card.pdf',
          extraction: {
            state: 'available',
            provider: 'ollama',
            model: 'llava',
            local: true,
            translate: true,
          },
        }),
      ),
    );
    renderApp('/imports/j1');
    fireEvent.click(await screen.findByRole('button', { name: 'Read with the local model' }));
    expect(
      await screen.findByText('Reading on this PC… this can take several minutes.'),
    ).toBeInTheDocument();
  });
});

describe('choosing the reader (#442)', () => {
  const READERS = {
    readers: [
      {
        provider: 'anthropic',
        model: 'claude-opus-5-5',
        text_model: null,
        local: false,
        default: true,
        problem: null,
        picture_problem: null as string | null,
        note: null,
      },
      {
        provider: 'ollama',
        model: 'llava',
        text_model: 'gemma',
        local: true,
        default: false,
        problem: null as string | null,
        picture_problem: null as string | null,
        note: null,
      },
    ],
    installed: [
      { name: 'gemma', size_gb: 8.1 },
      { name: 'llava', size_gb: null },
    ],
  };
  const NO_CREDITS = {
    code: 'model_auth',
    detail: 'Claude cannot be charged: the account is out of credits',
  };
  const LOCAL_DOWN = {
    ...READERS,
    readers: [
      READERS.readers[0],
      { ...READERS.readers[1], problem: 'Ollama is not running on this PC' },
    ],
  };
  const AT = '2026-12-24T18:00:00.000Z';
  const INSTEAD = /The model on this PC can do it instead, for free/;

  it('offers both, each with where the original goes, and reads with the one pressed', async () => {
    const reading = reads(photoJob(), photoJob({ draft: honeyCake() }));
    const { asked } = reading;
    fakeApi(
      reviewRoutes(
        {
          'GET /api/readers': () => [200, READERS],
          'GET /api/imports/j1/extract/estimate': (_body, query) => {
            expect(query.get('reader')).toBe('anthropic');
            return [200, ESTIMATE];
          },
          ...reading.routes,
        },
        photoJob(),
      ),
    );
    renderApp('/imports/j1');
    const local = await screen.findByRole('button', { name: 'Read with the local model' });
    expect(screen.getByRole('button', { name: 'Read with Claude' })).toBeEnabled();
    expect(screen.getByText(/^Sends the original to Anthropic/)).toBeInTheDocument();
    expect(
      screen.getByText(/^Runs on this PC \(llava for pictures and gemma for text\)/),
    ).toBeInTheDocument();
    fireEvent.click(local);
    await waitFor(() => expect(screen.getByLabelText('Title')).toHaveValue('Invented honey cake'));
    expect(asked).toEqual([['ollama', null]]);
  });

  it('says why one cannot be used, with no button for it', async () => {
    fakeApi(
      reviewRoutes(
        {
          'GET /api/readers': () => [200, LOCAL_DOWN],
          'GET /api/imports/j1/extract/estimate': () => [200, ESTIMATE],
        },
        photoJob(),
      ),
    );
    renderApp('/imports/j1');
    expect(
      await screen.findByText(
        'The model on this PC cannot be used now: Ollama is not running on this PC.',
      ),
    ).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Read with the local model' })).toBeNull();
    expect(screen.getByRole('button', { name: 'Read with Claude' })).toBeEnabled();
  });

  it.each([
    ['suggests the local model', READERS, true],
    ['does not when that cannot be used', LOCAL_DOWN, false],
  ])(
    'after Claude fails for want of credits, %s, and reads nothing itself',
    async (_, found, suggests) => {
      const calls = fakeApi(
        reviewRoutes(
          {
            'GET /api/readers': () => [200, found],
            'GET /api/imports/j1/extract/estimate': () => [200, ESTIMATE],
            'POST /api/imports/j1/extract': () => [502, NO_CREDITS],
          },
          photoJob(),
        ),
      );
      renderApp('/imports/j1');
      await screen.findByText(/^(Runs on this PC|The model on this PC cannot)/);
      fireEvent.click(screen.getByRole('button', { name: 'Read with Claude' }));
      const alert = await screen.findByRole('alert');
      expect(alert).toHaveTextContent('Claude cannot be charged: the account is out of credits.');
      expect(INSTEAD.test(alert.textContent)).toBe(suggests);
      await settled();
      expect(changes(calls)).toHaveLength(1);
    },
  );

  it('follows a reading whose answer was lost on the way, and never calls it a failure', async () => {
    let state: 'idle' | 'running' | 'read' = 'idle';
    fakeApi(
      reviewRoutes(
        {
          'GET /api/readers': () => [200, READERS],
          'GET /api/imports/j1/extract/estimate': () => [200, ESTIMATE],
          'POST /api/imports/j1/extract': () => {
            state = 'running';
            throw new TypeError('connection lost');
          },
          'GET /api/imports/j1/reading': () => [
            200,
            state === 'read' ? DONE : state === 'running' ? RUNNING : NO_READING,
          ],
          'GET /api/imports/j1': () => [
            200,
            state === 'read'
              ? photoJob({ draft: honeyCake(), model_read_at: AT, reading: DONE })
              : state === 'running'
                ? whileRead(photoJob())
                : photoJob(),
          ],
        },
        photoJob(),
      ),
    );
    renderApp('/imports/j1');
    fireEvent.click(await screen.findByRole('button', { name: 'Read with the local model' }));
    expect(await screen.findByText(/^Reading/)).toBeInTheDocument();
    expect(screen.queryByRole('alert')).toBeNull();
    state = 'read'; // found by the next look, some seconds later
    await waitFor(() => expect(screen.getByLabelText('Title')).toHaveValue('Invented honey cake'), {
      timeout: 7000,
    });
    expect(screen.queryByText(/^Could not read it/)).toBeNull();
    expect(screen.queryByRole('alert')).toBeNull();
  }, 12_000);

  /** The connection drops in a reading; the import is then as `after` says, once the server answers. */
  function dropped(after: () => ImportJobOut | null, before: ImportJobOut = photoJob()) {
    let sent = false;
    return fakeApi(
      reviewRoutes(
        {
          'GET /api/readers': () => [200, READERS],
          'GET /api/imports/j1/extract/estimate': () => [200, ESTIMATE],
          'POST /api/imports/j1/extract': () => {
            sent = true;
            throw new TypeError('connection lost');
          },
          'GET /api/imports/j1': () => {
            const job = sent ? after() : before;
            if (job === null) throw new TypeError('no answer');
            return [200, job];
          },
          'GET /api/imports/j1/reading': () => {
            const job = sent ? after() : before;
            if (job === null) throw new TypeError('no answer');
            return [200, job.reading];
          },
        },
        before,
      ),
    );
  }
  const readIt = () =>
    photoJob({
      draft: honeyCake(),
      model_outcome: 'ok',
      model_read_at: AT,
      read_by: { provider: 'ollama', model: 'llava', translated_by: ['gemma'] },
      updated_at: AT,
      reading: DONE,
    });
  const needs = () => screen.getByRole('region', { name: 'What needs you' });
  const title = () => screen.getByLabelText('Title');
  const pressRead = async () =>
    fireEvent.click(await screen.findByRole('button', { name: 'Read with the local model' }));

  it('shows the draft of a reading that ended before the page looked again', async () => {
    dropped(readIt);
    renderApp('/imports/j1');
    await pressRead();
    await waitFor(() => expect(title()).toHaveValue('Invented honey cake'));
    await settled();
    expect(needs()).toHaveTextContent('Read by llava and translated by gemma, both on this PC:');
    expect(screen.queryByRole('alert')).toBeNull();
    expect(screen.getByRole('button', { name: 'Read again with the local model' })).toBeEnabled();
  });

  it('replaces what the cook agreed to replace, though the connection dropped', async () => {
    dropped(readIt);
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    renderApp('/imports/j1');
    await screen.findByRole('button', { name: 'Read with the local model' });
    fireEvent.change(title(), { target: { value: 'Typed before' } });
    await pressRead();
    await waitFor(() => expect(title()).toHaveValue('Invented honey cake'));
  });

  it('never shows an older failure as the one of a request whose answer was lost', async () => {
    const older = photoJob({
      reading: {
        ...RUNNING,
        provider: 'ollama',
        state: 'failed',
        finished_at: '2026-12-27T18:01:00.000Z',
        error: 'An older invented failure',
        error_code: 'model_unreachable',
        retry_sends: 'original',
      },
    });
    dropped(() => older, older); // the request never reached the server: the reading is the one before
    renderApp('/imports/j1');
    expect(await screen.findByRole('alert')).toHaveTextContent('An older invented failure.');
    await pressRead();
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent(/^Could not read it/));
    expect(screen.getByRole('alert')).not.toHaveTextContent('An older invented failure');
    expect(screen.queryByRole('button', { name: 'Try again' })).toBeNull();
  });

  it('says it could not be read once the server shows that no reading went on', async () => {
    dropped(() => photoJob());
    renderApp('/imports/j1');
    await pressRead();
    expect(await screen.findByRole('alert')).toHaveTextContent(/^Could not read it/);
    expect(screen.queryByText(/^The connection was lost/)).toBeNull();
    expect(screen.getByRole('button', { name: 'Read with the local model' })).toBeEnabled();
  });

  it.each([
    ['a photo', { media_type: 'image/png' }, false, /cannot be used now: The model llava is not/],
    ['a PDF', { media_type: 'application/pdf' }, true, /^Only a PDF with text in it, no scan\./],
    ['a text', { media_type: 'text/plain' }, true, /^Runs on this PC \(gemma\)/],
  ])(
    'without the model for pictures, says what the local one can do with %s',
    async (_, job, offered, says) => {
      const gone = 'The model llava is not on this PC: choose another in Settings';
      const readers = [READERS.readers[0], { ...READERS.readers[1], picture_problem: gone }];
      fakeApi(
        reviewRoutes(
          {
            'GET /api/readers': () => [200, { ...READERS, readers }],
            'GET /api/imports/j1/extract/estimate': () => [200, ESTIMATE],
            'GET /api/imports/j1/original': () => [200, 'Invented text'],
          },
          photoJob(job),
        ),
      );
      renderApp('/imports/j1');
      expect(await screen.findByText(says)).toBeInTheDocument();
      const button = screen.queryByRole('button', { name: 'Read with the local model' });
      expect(button !== null).toBe(offered);
    },
  );

  it('shows how long a reading on this PC has gone on', async () => {
    fakeApi(
      reviewRoutes(
        {
          'GET /api/readers': () => [200, READERS],
          'GET /api/imports/j1/extract/estimate': () => [200, ESTIMATE],
          'POST /api/imports/j1/extract': () => new Promise(() => {}),
        },
        photoJob(),
      ),
    );
    renderApp('/imports/j1');
    fireEvent.click(await screen.findByRole('button', { name: 'Read with the local model' }));
    expect(await screen.findByText('0:01', undefined, { timeout: 3000 })).toBeInTheDocument();
    expect(screen.getByText(/You can leave this page meanwhile/)).toBeInTheDocument();
  });
});

describe('recipes offered for an assembly line', () => {
  /** An invented layer cake's assembly: its cake saved already, its filling still a draft. */
  function assembly(): ImportJobOut {
    return job({
      draft: {
        title: 'Invented layer cake',
        lines: [
          {
            text: '1 Recipe Chocolate Cake',
            quantity_text: '1',
            quantity: 1,
            unit: 'Recipe',
            name: 'Chocolate Cake',
            new_ingredient_name: 'Chocolate Cake',
            recipe_offers: [{ recipe_id: 'r-cake', import_id: null }],
            confidence: { unit: 'medium', ingredient: 'low' },
          },
          {
            text: '1 Recipe German Chocolate Filling/Icing',
            quantity_text: '1',
            quantity: 1,
            unit: 'Recipe',
            name: 'German Chocolate Filling/Icing',
            new_ingredient_name: 'German Chocolate Filling/Icing',
            recipe_offers: [{ recipe_id: null, import_id: 'j-filling' }],
            confidence: { unit: 'medium', ingredient: 'low' },
          },
        ],
      },
      offered_recipes: [
        { recipe_id: 'r-cake', import_id: null, title: 'Chocolate cake' },
        { recipe_id: null, import_id: 'j-filling', title: "German's Chocolate Filling/Icing" },
      ],
    });
  }

  it('links a saved recipe with one tap, and points a draft to its import to save first', async () => {
    const calls = fakeApi(
      reviewRoutes({ 'POST /api/imports/j1/save': () => [201, savedRecipe()] }, assembly()),
    );
    const { router } = renderApp('/imports/j1');

    await screen.findByLabelText('Title');
    // Offered, not picked: each line starts with nothing picked.
    expect(ingredient(1)).toHaveTextContent('matches nothing in your ingredients');
    const cake = within(ingredient(1)).getByRole('list', { name: 'Recipes for “Chocolate Cake”' });
    fireEvent.click(within(cake).getByRole('button', { name: 'Chocolate cake' }));
    expect(within(ingredient(1)).getByText('Chocolate cake')).toBeInTheDocument();
    expect(ingredient(1)).not.toHaveTextContent('matches nothing');

    // A draft cannot be linked yet: its import opens apart, with a word on saving it first.
    const filling = ingredient(2);
    const link = within(filling).getByRole('link', { name: "German's Chocolate Filling/Icing" });
    expect(link).toHaveAttribute('href', '/imports/j-filling');
    expect(link).toHaveAttribute('target', '_blank');
    expect(within(filling).getByText(/still a draft: save it first/)).toBeInTheDocument();
    expect(within(filling).getByText(/then reload this page/)).toBeInTheDocument();
    expect(within(filling).queryByRole('button', { name: /German's/ })).toBeNull();
    // The new ingredient the line proposes is still there, beside the offer, created only on request.
    expect(
      within(filling).getByRole('button', { name: 'Create “German Chocolate Filling/Icing”…' }),
    ).toBeInTheDocument();

    // Nothing is saved for the filling on the offer's word: the line must be settled first.
    fireEvent.click(screen.getByRole('button', { name: 'Save recipe' }));
    await waitFor(() =>
      expect(
        within(ingredient(2)).getByText('Choose an ingredient or recipe.'),
      ).toBeInTheDocument(),
    );
    expect(calls.some((c) => c.path === '/api/imports/j1/save')).toBe(false);

    editLine(2);
    openMore(2);
    fireEvent.click(screen.getByRole('button', { name: 'Remove line 2' }));
    fireEvent.click(screen.getByRole('button', { name: 'Save recipe' }));
    await waitFor(() => expect(router.state.location.pathname).toBe('/recipes/r-new'));
    const save = calls.find((c) => c.path === '/api/imports/j1/save');
    expect(save?.body).toMatchObject({
      lines: [{ quantity_text: '1', sub_recipe_id: 'r-cake', ingredient_id: null }],
    });
  });
});

describe('a line using a variant of a recipe (#425)', () => {
  const GANACHE = { id: 'r-ganache', title: 'Test ganache', aliases: [] };
  const vegan = variantListEntry({
    id: 'v-vegan',
    recipe_id: 'r-ganache',
    name: 'Vegan',
    base_title: 'Test ganache',
  });
  const open = (line: DraftLine) => {
    const calls = fakeApi(
      reviewRoutes(
        {
          'GET /api/recipes': () => [200, [GANACHE]],
          'GET /api/variants': () => [200, [vegan]],
          'GET /api/recipes/r-ganache/variants': () => [200, [variantSummary(vegan)]],
          'POST /api/imports/j1/save': () => [201, savedRecipe()],
        },
        job({ draft: { title: 'Test torte', lines: [line], steps: [] } }),
      ),
    );
    const { router } = renderApp('/imports/j1');
    const saved = async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Save recipe' }));
      await waitFor(() => expect(router.state.location.pathname).toBe('/recipes/r-new'));
      return calls.find((c) => c.path === '/api/imports/j1/save')?.body;
    };
    return { saved, calls };
  };
  const line = {
    text: '1 ganache',
    quantity_text: '1',
    quantity: 1,
    name: 'ganache',
    checked: ['ingredient' as const],
  };

  it('names the one kept, and the select changes it', async () => {
    const { saved } = open({
      ...line,
      sub_recipe_id: 'r-ganache',
      sub_recipe_variant_id: 'v-vegan',
    });
    expect(await screen.findByText('Test ganache (Vegan)')).toBeVisible();
    editLine(1);
    const select = await screen.findByLabelText('Variant of Test ganache on line 1');
    await waitFor(() => expect(select).toHaveDisplayValue('Vegan'));
    fireEvent.change(select, { target: { value: '' } });
    fireEvent.click(screen.getByRole('button', { name: 'Done with line 1' }));
    expect(ingredient(1)).toHaveTextContent('Test ganache (recipe)');
    expect(await saved()).toMatchObject({
      lines: [{ sub_recipe_id: 'r-ganache', sub_recipe_variant_id: null }],
    });
  });

  it('asks about a line whose variant was deleted, and holds the save until answered', async () => {
    // As the server reads such a draft: the recipe itself is left, unsure and unchecked.
    const { saved, calls } = open({
      ...line,
      sub_recipe_id: 'r-ganache',
      sub_recipe_variant_id: null,
      confidence: { ingredient: 'low' },
      checked: [],
    });
    await screen.findByLabelText('Title');
    expect(ingredient(1)).toHaveTextContent('The import was not sure of 1 ganache.');
    fireEvent.click(screen.getByRole('button', { name: 'Save recipe' }));
    await waitFor(() => expect(within(ingredient(1)).getByText(NOT_READ_ERROR)).toHaveFocus());
    expect(calls.some((c) => c.path === '/api/imports/j1/save')).toBe(false);

    fireEvent.click(within(ingredient(1)).getByRole('button', { name: 'It is right' }));
    expect(await saved()).toMatchObject({
      lines: [{ sub_recipe_id: 'r-ganache', sub_recipe_variant_id: null }],
    });
  });

  it('is found by the variant’s name, and saved with it', async () => {
    const { saved } = open({ ...line, sub_recipe_id: 'r-ganache' });
    await screen.findByLabelText('Title');
    editLine(1);
    fireEvent.click(screen.getByRole('button', { name: /^Change the ingredient of line 1/ }));
    fireEvent.change(screen.getByPlaceholderText('Search ingredients'), {
      target: { value: 'vegan' },
    });
    fireEvent.click(await screen.findByRole('option', { name: 'Test ganache (Vegan)' }));
    expect(await screen.findByLabelText('Variant of Test ganache on line 1')).toHaveValue(
      'v-vegan',
    );
    fireEvent.click(screen.getByRole('button', { name: 'Done with line 1' }));
    await waitFor(() => expect(ingredient(1)).toHaveTextContent('Test ganache (Vegan)'));
    expect(await saved()).toMatchObject({
      lines: [{ sub_recipe_id: 'r-ganache', sub_recipe_variant_id: 'v-vegan' }],
    });
  });
});

describe('other names the import read (#270)', () => {
  it('offers them under “Also known as”, adds only the one the cook taps, and saves that alone', async () => {
    // Invented: a card that says the oat bars are "also known as" flapjacks, or crunch bars; the
    // library already has a recipe titled "Crunch bars".
    const library = [{ id: 'r-crunch', title: 'Crunch bars', aliases: [] }];
    const calls = fakeApi(
      reviewRoutes(
        {
          'GET /api/recipes': () => [200, library],
          'POST /api/imports/j1/save': () => [201, savedRecipe()],
        },
        job({
          draft: {
            ...draft(),
            lines: [],
            steps: [],
            alias_suggestions: ['Flapjacks', 'Crunch bars'],
          },
        }),
      ),
    );
    const { router } = renderApp('/imports/j1');

    await screen.findByLabelText('Title');
    const suggested = await screen.findByRole('list', { name: 'Suggested by the import' });
    expect(screen.queryByRole('list', { name: 'Other names' })).toBeNull(); // nothing added yet
    expect(
      within(suggested).getByText('Crunch bars: Already the title of “Crunch bars”.'),
    ).toBeInTheDocument();
    expect(within(suggested).queryByRole('button', { name: 'Add Crunch bars' })).toBeNull();

    fireEvent.click(within(suggested).getByRole('button', { name: 'Add Flapjacks' }));
    const added = screen.getByRole('list', { name: 'Other names' });
    expect(within(added).getByText('Flapjacks')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Save recipe' }));
    await waitFor(() => expect(router.state.location.pathname).toBe('/recipes/r-new'));
    const save = calls.find((c) => c.path === '/api/imports/j1/save');
    expect((save?.body as RecipeOut | undefined)?.aliases).toEqual(['Flapjacks']);
  });
});

describe('who read the draft (#462)', () => {
  const local = (model: string, translated_by: string[] = []) => ({
    provider: 'ollama' as const,
    model,
    translated_by,
  });
  it.each<[string, Partial<ImportJobOut>, string]>([
    [
      'Claude',
      { read_by: { provider: 'anthropic', model: 'claude-opus-5-5', translated_by: [] } },
      'Read by Claude (claude-opus-5-5): compare it with the original before you save.',
    ],
    [
      'one model on this PC',
      { read_by: local('qwen3.6:35b') },
      'Read by qwen3.6:35b on this PC: compare it with the original before you save.',
    ],
    [
      'one for the picture and one for the translation',
      { read_by: local('llava', ['gemma']) },
      'Read by llava and translated by gemma, both on this PC: compare it with the original before you save.',
    ],
    [
      'one that did both, named once',
      { read_by: local('llava', ['llava']) },
      'Read by llava on this PC: compare it with the original before you save.',
    ],
    [
      'one it is not known of: from before it was recorded, or a draft kept over a newer reading',
      { read_by: null },
      'Nothing left to answerCompare it with the original before you save.',
    ],
    [
      'a draft a failed reading left as it was',
      { model_outcome: 'no_recipe', read_by: local('llava') },
      'The last reading by a model failed, so this is what was there before it. Read by llava on this PC: compare it with the original before you save.',
    ],
    [
      'one from before it was recorded, after a failed reading',
      { model_outcome: 'no_recipe', read_by: null },
      'The last reading by a model failed, so this is what was there before it: compare it with the original before you save.',
    ],
  ])('is said of %s', async (_, fields, says) => {
    fakeApi(reviewRoutes({}, photoJob({ draft: honeyCake(), model_outcome: 'ok', ...fields })));
    renderApp('/imports/j1');
    const summary = await screen.findByRole('region', { name: 'What needs you' });
    expect(summary).toHaveTextContent(says);
  });

  it('shows a model name as text, whatever is in it', async () => {
    const name = '<img src=x onerror=alert(1)>:7b';
    fakeApi(
      reviewRoutes({}, photoJob({ draft: honeyCake(), model_outcome: 'ok', read_by: local(name) })),
    );
    renderApp('/imports/j1');
    const summary = await screen.findByRole('region', { name: 'What needs you' });
    expect(within(summary).getByText(name).tagName).toBe('BDI');
    expect(summary.querySelector('img')).toBeNull();
  });
});

describe('a recipe translated into English (#294)', () => {
  it('says what it was translated from, linking to the original, after a reading', async () => {
    const translated = { ...honeyCake(), source_language: 'Hebrew' } as Draft;
    fakeApi(
      reviewRoutes(
        {
          'GET /api/imports/j1/extract/estimate': () => [200, ESTIMATE],
          ...reads(photoJob(), photoJob({ draft: translated, model_outcome: 'ok' })).routes,
        },
        photoJob(),
      ),
    );
    renderApp('/imports/j1');
    expect(screen.queryByText(/Translated from/)).toBeNull();

    fireEvent.click(await screen.findByRole('button', { name: 'Read with Claude' }));

    const note = await screen.findByText(/Translated from Hebrew/);
    expect(note).toHaveTextContent(
      'Translated from Hebrew — check names and amounts against the original.',
    );
    const link = within(note).getByRole('link', { name: 'the original' });
    expect(link).toHaveAttribute('href', '/api/imports/j1/original');
    expect(link).toHaveAttribute('target', '_blank');
    expect(link).toHaveAttribute('rel', 'noopener noreferrer');
    // A note beside the form: none of the recipe's own fields holds it.
    expect(screen.getByLabelText('Title')).toHaveValue('Invented honey cake');
    expect(screen.queryByDisplayValue(/Hebrew/)).toBeNull();
  });

  it('shows no note for a draft that was not translated', async () => {
    fakeApi(reviewRoutes({}, photoJob({ draft: honeyCake(), model_outcome: 'ok' })));
    renderApp('/imports/j1');
    await screen.findByLabelText('Title');
    expect(screen.queryByText(/Translated from/)).toBeNull();
    expect(screen.queryByText(/not translated/)).toBeNull();
  });

  it('says a draft read without the model is not translated, while translation is on', async () => {
    fakeApi(
      reviewRoutes(
        { 'GET /api/imports/j1/extract/estimate': () => [200, ESTIMATE] },
        job({ extraction: CLAUDE }),
      ),
    );
    renderApp('/imports/j1');
    expect(
      await screen.findByText(
        'Drafted without the model, so it is not translated into English. Reading it with the model translates it.',
      ),
    ).toBeInTheDocument();
  });

  it('says nothing of translation for such a draft while translation is off', async () => {
    fakeApi(
      reviewRoutes(
        { 'GET /api/imports/j1/extract/estimate': () => [200, ESTIMATE] },
        job({ extraction: { ...CLAUDE, translate: false } }),
      ),
    );
    renderApp('/imports/j1');
    await screen.findByRole('button', { name: /Read again with Claude/ });
    expect(screen.queryByText(/not translated/)).toBeNull();
  });
});
