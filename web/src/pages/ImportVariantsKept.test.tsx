import { QueryClient } from '@tanstack/react-query';
import { act, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { Draft, ImportJobOut, LinePairIn } from '../api/generated/recipeasy.schemas';
import { CHOICES_KEY, storedChoices, updateChoices } from '../import-review/choices';
import { storedPairs } from '../import-review/variantProposal';
import { DISCARD_QUESTION } from '../recipe-form/useUnsavedChangesWarning';
import { fakeApi, type Routes } from '../test/fakeApi';
import {
  BASE_JOB,
  cocoaDraft,
  cocoaProposal,
  IMPORTS,
  job,
  routes,
  spongeDraft,
} from '../test/importVariants';
import { renderApp } from '../test/render';

/**
 * What the cook said and typed on the page of an import with variants (#378) is kept: through quick edits,
 * another device's, and an answer that never came. The server is faked, versions and all.
 */

afterEach(() => vi.restoreAllMocks());

const LEMON = 'Invented lemon sponge';
const COCOA = 'Invented cocoa sponge';
const PUT = 'PUT /api/imports/j-cocoa/draft';
const CHANGED = /^This draft was changed elsewhere/;
const pause = (ms: number) => act(() => new Promise((resolve) => setTimeout(resolve, ms)));

/** The server's cocoa sponge: each stored draft a new version, proposed anew after `delay` ms. */
function server(delay = 0) {
  let stored: ImportJobOut = job('j-cocoa', cocoaDraft());
  let version = 0;
  const puts: { body: Draft; updatedAt: string | null; readAt: string | null }[] = [];
  /** `readAt`: a model's reading left it, then. */
  const store = (draft: Draft, readAt = stored.model_read_at) => {
    version += 1;
    stored = {
      ...stored,
      draft,
      updated_at: `2026-12-02T10:00:0${version}Z`,
      model_read_at: readAt,
    };
    return stored;
  };
  const matched: Record<string, string> = { 'i-flour': 'b-flour', 'i-butter': 'b-butter' };
  const answers: Routes = routes({
    'GET /api/imports/j-cocoa': () => [200, stored],
    [PUT]: (body, query) => {
      const updatedAt = query.get('updated_at');
      puts.push({ body: body as Draft, updatedAt, readAt: query.get('model_read_at') });
      return updatedAt === null || updatedAt === stored.updated_at
        ? [200, store(body as Draft)]
        : [409, { detail: 'import j-cocoa was changed elsewhere', code: 'import_changed' }];
    },
    'POST /api/imports/j-cocoa/variant-proposal': async (body) => {
      const at = stored;
      const paired = new Map(
        (body as { line_pairs: LinePairIn[] }).line_pairs.map((p) => [
          p.draft_line,
          p.base_line_id,
        ]),
      );
      const lines = (at.draft?.lines ?? []).map((line, i) => {
        const base = paired.has(i)
          ? (paired.get(i) ?? null)
          : (matched[line.ingredient_id ?? ''] ?? null);
        return {
          base_line_id: base,
          draft_line: i,
          change: base === null ? ('add' as const) : ('replace' as const),
          certain: true,
          basis: paired.has(i) ? ('cook' as const) : ('ingredient' as const),
        };
      });
      const kept = ['b-flour', 'b-butter', 'b-sugar']
        .filter((id) => !lines.some((line) => line.base_line_id === id))
        .map((id) => ({
          base_line_id: id,
          draft_line: null,
          change: 'kept' as const,
          certain: true,
          basis: null,
        }));
      if (delay > 0) await new Promise((resolve) => setTimeout(resolve, delay));
      return [
        200,
        { ...cocoaProposal(), lines: [...lines, ...kept], draft_updated_at: at.updated_at },
      ];
    },
  });
  return { answers, puts, store, now: () => stored };
}

/** The page with only the cocoa sponge ticked; its card. */
async function open(client?: QueryClient) {
  renderApp('/imports/j-base', client);
  fireEvent.click(await screen.findByRole('checkbox', { name: LEMON }));
  return screen.findByRole('listitem', { name: COCOA });
}
async function edit(card: HTMLElement) {
  fireEvent.click(await within(card).findByRole('button', { name: /^Edit this variant/ }));
  return screen.findByLabelText('Variant name');
}
async function openButter(card: HTMLElement) {
  fireEvent.click(await within(card).findByRole('button', { name: 'Change 100 g Butter' }));
  return within(card).getByRole('textbox', { name: 'Amount' });
}
const save = () => screen.getByRole('button', { name: 'Save recipe and 1 variant' });

/** What the cook said of the cocoa: paired with nothing in the base. */
const cocoaIsNew = () =>
  storedPairs({ lines: new Map([[1, null]]), steps: new Map() }, cocoaDraft(), cocoaProposal());
/** And of the flour, with a line the base no longer has. */
const LOST = {
  kind: 'line' as const,
  draft: JSON.stringify(['250 g flour', 'i-flour']),
  base: JSON.stringify(['i-gone']),
};

describe('the cook’s pairings, while a variant is edited in place', () => {
  it.each([0, 150])('outlive two quick edits, its changes answered after %i ms', async (delay) => {
    const { answers, puts } = server(delay);
    const calls = fakeApi(answers);
    updateChoices('j-cocoa', { pairs: cocoaIsNew() });
    const card = await open();
    await edit(card);
    const amount = await openButter(card);
    fireEvent.change(amount, { target: { value: '90 g' } });
    await waitFor(() => expect(puts).toHaveLength(1), { timeout: 3000 });
    await pause(20);
    fireEvent.change(amount, { target: { value: '80 g' } });
    fireEvent.click(within(card).getByRole('button', { name: 'Done editing' }));
    await waitFor(() => expect(puts).toHaveLength(2), { timeout: 3000 });
    await waitFor(() => expect(save()).toBeEnabled());
    // The butter goes before nothing the draft lists after it: last.
    expect(puts[1]!.body.lines?.map((line) => line.quantity_text)).toEqual([
      '250 g',
      '30 g',
      '80 g',
    ]);
    expect(calls.filter((c) => c.path.endsWith('j-cocoa/variant-proposal')).at(-1)?.body).toEqual({
      base_import_id: 'j-base',
      line_pairs: [
        { draft_line: 1, base_line_id: null },
        { draft_line: 2, base_line_id: 'b-butter' },
      ],
      step_pairs: [],
    });
  });

  it('are forgotten with the line taken off', async () => {
    const { answers, puts } = server();
    fakeApi(answers);
    updateChoices('j-cocoa', { pairs: cocoaIsNew() });
    const card = await open();
    await edit(card);
    fireEvent.click(await within(card).findByRole('button', { name: /^Remove 30 g Cocoa powder/ }));
    await waitFor(() => expect(puts).toHaveLength(1), { timeout: 3000 });
    await waitFor(() => expect(storedChoices()['j-cocoa']!.pairs).toEqual([]));
  });

  it('that no longer apply are told of until the cook ticks, whatever else is edited or paired', async () => {
    const { answers, puts } = server();
    fakeApi(answers);
    updateChoices('j-cocoa', { pairs: [LOST] });
    const card = await open();
    const gone = /A pairing you chose no longer applies/;
    await within(card).findByText(gone);
    expect(save()).toBeDisabled();
    await edit(card);
    fireEvent.change(await openButter(card), { target: { value: '90 g' } });
    await waitFor(() => expect(puts).toHaveLength(1), { timeout: 3000 });
    // Another line paired by hand answers for that line alone.
    await screen.findByText('Your changes are kept.');
    fireEvent.click(await within(card).findByRole('button', { name: 'Change 30 g Cocoa powder' }));
    const row = (await within(card).findByDisplayValue('30 g')).closest('li')!;
    const base = () => within(row).getByLabelText('In the original recipe, this ingredient is');
    fireEvent.change(base(), { target: { value: 'none' } });
    expect(base()).toHaveValue('none');
    fireEvent.click(within(card).getByRole('button', { name: 'Done editing' }));
    expect(await within(card).findByText(gone)).toBeVisible();
    await pause(100);
    expect(save()).toBeDisabled();
    expect(storedChoices()['j-cocoa']!.pairs).toHaveLength(3);
    fireEvent.click(within(card).getByLabelText(/^I have checked this/));
    await waitFor(() => expect(save()).toBeEnabled());
    expect(storedChoices()['j-cocoa']!.pairs).toHaveLength(2);
  });

  it('is answered for by pairing that very line again', async () => {
    fakeApi(server().answers);
    updateChoices('j-cocoa', { pairs: [LOST] });
    const card = await open();
    await edit(card);
    fireEvent.click(await within(card).findByRole('button', { name: 'Change 250 g Plain flour' }));
    fireEvent.change(
      await within(card).findByLabelText('In the original recipe, this ingredient is'),
      {
        target: { value: 'b-flour' },
      },
    );
    fireEvent.click(within(card).getByRole('button', { name: 'Done editing' }));
    await waitFor(() => expect(save()).toBeEnabled());
  });
});

describe('a draft changed on another device', () => {
  /** As a cook does: the button pressed has focus, and goes with the notice. */
  const press = (notice: HTMLElement, name: string) => {
    const button = within(notice).getByRole('button', { name });
    button.focus();
    fireEvent.click(button);
  };

  const theirs = (): Draft => {
    const draft = cocoaDraft();
    return { ...draft, lines: [...draft.lines!, { ...draft.lines![1]!, text: '5 g salt' }] };
  };

  it('is not written over: what is typed stays, and can be kept or let go', async () => {
    const { answers, puts, store, now } = server();
    fakeApi(answers);
    const card = await open();
    const name = await edit(card);
    store(theirs());
    fireEvent.change(name, { target: { value: 'Mine' } });
    const notice = (await screen.findByText(CHANGED)).closest<HTMLElement>('[role="alert"]')!;
    expect(puts).toMatchObject([{ updatedAt: job('j-cocoa', cocoaDraft()).updated_at }]);
    expect(now().draft?.lines).toHaveLength(3);
    expect(name).toHaveValue('Mine');
    expect(save()).toBeDisabled();
    // Nothing more is sent by itself.
    fireEvent.change(name, { target: { value: 'Mine too' } });
    await pause(1000);
    expect(puts).toHaveLength(1);

    press(notice, 'Keep what is here');
    await waitFor(() => expect(now().draft).toMatchObject({ title: 'Mine too' }));
    expect(now().draft?.lines).toHaveLength(2);
    await waitFor(() => expect(screen.queryByText(CHANGED)).toBeNull());
    expect(name).toHaveFocus();
    expect(await screen.findByText('Your changes are kept.')).toBeInTheDocument();
  });

  it('is kept over as a draft of the reading it was, not of the newer one (#465)', async () => {
    const [ours, newer] = ['2026-12-02T09:00:00Z', '2026-12-02T09:30:00Z'];
    const { answers, puts, store, now } = server();
    store(cocoaDraft(), ours);
    let refuse = false;
    const refusedAt: (string | null)[] = [];
    fakeApi({
      ...answers,
      [PUT]: (body, query) => {
        if (!refuse) return answers[PUT]!(body, query);
        refusedAt.push(query.get('model_read_at'));
        return [500, { detail: 'the disk is full' }];
      },
    });
    const card = await open();
    const name = await edit(card);
    store(theirs(), newer);
    fireEvent.change(name, { target: { value: 'Mine' } });
    const notice = (await screen.findByText(CHANGED)).closest<HTMLElement>('[role="alert"]')!;
    refuse = true;
    press(notice, 'Keep what is here');
    await waitFor(() => expect(refusedAt).toEqual([ours]));
    refuse = false;
    // Tried again by itself at the next change: still of the reading it was opened with.
    fireEvent.change(name, { target: { value: 'Mine too' } });
    await waitFor(() => expect(now().draft?.title).toBe('Mine too'), { timeout: 3000 });
    expect(puts.map((put) => put.readAt)).toEqual([ours, ours]);
    // Stored, it is what the server has, which knows by now whose it is.
    fireEvent.change(name, { target: { value: 'Mine at last' } });
    await waitFor(() => expect(now().draft?.title).toBe('Mine at last'), { timeout: 3000 });
    expect(puts.at(-1)!.readAt).toBe(newer);
  });

  it('is said as soon as it is seen, and reloaded when asked', async () => {
    const { answers, puts, store } = server();
    fakeApi(answers);
    const client = new QueryClient();
    const card = await open(client);
    await edit(card);
    store({ ...theirs(), title: 'Theirs' });
    act(() => void client.invalidateQueries());
    const notice = (await screen.findByText(CHANGED)).closest<HTMLElement>('[role="alert"]')!;
    expect(within(notice).queryByRole('button', { name: 'Keep what is here' })).toBeNull();
    // Its lines are still the form's own: the cocoa alone is added.
    expect(within(card).getAllByText('Added')).toHaveLength(1);
    press(notice, 'Reload');
    await waitFor(() => expect(screen.getByLabelText('Variant name')).toHaveValue('Theirs'));
    expect(screen.getByLabelText('Variant name')).toHaveFocus();
    expect(screen.queryByText(CHANGED)).toBeNull();
    expect(puts).toHaveLength(0);
  });

  it('that only a photo or a reading touched is no change: the edit is stored on the new version', async () => {
    const { answers, puts, store } = server();
    fakeApi(answers);
    const card = await open();
    const name = await edit(card);
    // A reading that left nothing: the draft is still of the one before, whose name stays (#465).
    store(cocoaDraft(), '2026-12-02T09:30:00Z');
    fireEvent.change(name, { target: { value: 'Mine' } });
    await waitFor(() => expect(puts).toHaveLength(2), { timeout: 3000 });
    expect(puts[1]!.updatedAt).toBe('2026-12-02T10:00:01Z');
    expect(puts.map((put) => put.readAt)).toEqual(['', '2026-12-02T09:30:00Z']);
    expect(await screen.findByText('Your changes are kept.')).toBeInTheDocument();
    expect(screen.queryByText(CHANGED)).toBeNull();
  });

  it('asks before what is typed is left behind', async () => {
    const { answers, store } = server();
    fakeApi(answers);
    const ask = vi.spyOn(window, 'confirm').mockReturnValue(false);
    const name = await edit(await open());
    store(theirs());
    fireEvent.change(name, { target: { value: 'Mine' } });
    fireEvent.click(screen.getByRole('link', { name: 'Later' }));
    await waitFor(() => expect(ask).toHaveBeenCalledWith(DISCARD_QUESTION));
    expect(name).toHaveValue('Mine');
  });

  it('holds the recipe’s own review the same way', async () => {
    let stored: ImportJobOut = BASE_JOB;
    const sent: (string | null)[] = [];
    fakeApi(
      routes({
        'GET /api/imports/j-base': () => [200, stored],
        'PUT /api/imports/j-base/draft': (_body, query) => {
          sent.push(query.get('updated_at'));
          return [409, { detail: 'x', code: 'import_changed' }];
        },
      }),
    );
    renderApp('/imports/j-base/recipe');
    const title = await screen.findByLabelText('Title');
    stored = {
      ...BASE_JOB,
      draft: { ...spongeDraft(), title: 'Theirs' },
      updated_at: '2026-12-02T10:00:09Z',
    };
    fireEvent.change(title, { target: { value: 'Mine' } });
    const notice = (await screen.findByText(CHANGED)).closest<HTMLElement>('[role="alert"]')!;
    expect(sent).toEqual([BASE_JOB.updated_at]);
    expect(title).toHaveValue('Mine');
    press(notice, 'Reload');
    await waitFor(() => expect(screen.getByLabelText('Title')).toHaveValue('Theirs'));
    expect(screen.getByRole('heading', { name: 'Review the recipe' })).toHaveFocus();
  });

  it('keeps an ordinary review from being saved over it, too', async () => {
    const saves: unknown[] = [];
    let stored: ImportJobOut = BASE_JOB;
    fakeApi(
      routes({
        'GET /api/imports': () => [200, []],
        'GET /api/imports/j-base': () => [200, stored],
        'POST /api/imports/j-base/save': (body) => {
          saves.push(body);
          return [409, { detail: 'import j-base was changed', code: 'import_changed' }];
        },
      }),
    );
    renderApp('/imports/j-base');
    const button = await screen.findByRole('button', { name: 'Save recipe' });
    stored = {
      ...BASE_JOB,
      draft: { ...spongeDraft(), title: 'Theirs' },
      updated_at: '2026-12-02T10:00:09Z',
    };
    fireEvent.click(button);
    expect(await screen.findByText(CHANGED)).toBeVisible();
    expect(saves).toMatchObject([{ updated_at: BASE_JOB.updated_at }]);
  });

  it.each(['Reload', 'Keep what is here'])(
    'leaves focus on an ordinary review’s heading after “%s”',
    async (choice) => {
      let stored: ImportJobOut = BASE_JOB;
      fakeApi(
        routes({
          'GET /api/imports': () => [200, []],
          'GET /api/imports/j-base': () => [200, stored],
          'PUT /api/imports/j-base/draft': (body, query) => {
            if (query.get('updated_at') !== stored.updated_at)
              return [409, { detail: 'x', code: 'import_changed' }];
            stored = { ...stored, draft: body as Draft, updated_at: '2026-12-02T10:00:10Z' };
            return [200, stored];
          },
        }),
      );
      renderApp('/imports/j-base');
      fireEvent.change(await screen.findByLabelText('Title'), { target: { value: 'Mine' } });
      stored = {
        ...BASE_JOB,
        draft: { ...spongeDraft(), title: 'Theirs' },
        updated_at: '2026-12-02T10:00:09Z',
      };
      fireEvent.click(screen.getByRole('button', { name: 'Keep for later' }));
      press((await screen.findByText(CHANGED)).closest<HTMLElement>('[role="alert"]')!, choice);
      await waitFor(() => expect(screen.queryByText(CHANGED)).toBeNull());
      expect(screen.getByRole('heading', { name: 'Review the import' })).toHaveFocus();
      expect(screen.getByLabelText('Title')).toHaveValue(choice === 'Reload' ? 'Theirs' : 'Mine');
    },
  );

  it('is named to the server with the recipe saved alone', async () => {
    const calls = fakeApi({
      ...server().answers,
      'POST /api/imports/j-base/save': () => [201, { id: 'r-sponge', warnings: [] }],
    });
    const card = await open();
    fireEvent.click(within(card).getByRole('checkbox', { name: COCOA }));
    fireEvent.click(await screen.findByRole('button', { name: 'Save recipe' }));
    await waitFor(() =>
      expect(calls.find((c) => c.path.endsWith('/save'))?.body).toMatchObject({
        updated_at: BASE_JOB.updated_at,
      }),
    );
  });
});

describe('an autosave whose answer is lost', () => {
  /** Stores the first draft sent and loses the answer; a draft that is the stored one is no conflict. */
  function losing() {
    const made = server();
    const { puts, store, now } = made;
    const answers: Routes = {
      ...made.answers,
      [PUT]: (body, query) => {
        const updatedAt = query.get('updated_at');
        puts.push({ body: body as Draft, updatedAt, readAt: query.get('model_read_at') });
        const again = JSON.stringify(body) === JSON.stringify(now().draft);
        if (updatedAt !== now().updated_at)
          return again ? [200, now()] : [409, { detail: 'changed', code: 'import_changed' }];
        store(body as Draft);
        if (puts.length === 1) throw new TypeError('Failed to fetch');
        return [200, now()];
      },
    };
    return { ...made, answers };
  }

  it('is known for this page’s own: saving goes on, with the pairing of a line opened in it', async () => {
    const { answers, puts, now } = losing();
    fakeApi(answers);
    const card = await open();
    await edit(card);
    const amount = await openButter(card);
    fireEvent.change(amount, { target: { value: '90 g' } });
    await waitFor(() => expect(puts).toHaveLength(1), { timeout: 3000 });
    expect(await screen.findByText(/^Progress not saved/)).toBeVisible();
    fireEvent.change(amount, { target: { value: '80 g' } });
    await waitFor(() => expect(now().draft?.lines?.at(-1)?.quantity_text).toBe('80 g'), {
      timeout: 3000,
    });
    expect(await screen.findByText('Your changes are kept.')).toBeInTheDocument();
    expect(screen.queryByText(CHANGED)).toBeNull();
    expect(storedChoices()['j-cocoa']!.pairs).toMatchObject([
      { kind: 'line', base: JSON.stringify(['i-butter']) },
    ]);
  });

  it('is not taken for another’s when the import is fetched again, with nothing typed since', async () => {
    const { answers, puts } = losing();
    fakeApi(answers);
    const client = new QueryClient();
    const card = await open(client);
    fireEvent.change(await edit(card), { target: { value: 'Mine' } });
    await waitFor(() => expect(puts).toHaveLength(1), { timeout: 3000 });
    await screen.findByText(/^Progress not saved/);
    act(() => void client.invalidateQueries());
    expect(await screen.findByText('Your changes are kept.', {}, { timeout: 3000 })).toBeVisible();
    expect(screen.queryByText(CHANGED)).toBeNull();
  });

  it('is put right when the change is undone before the answer is known', async () => {
    const { answers, puts, now } = losing();
    fakeApi(answers);
    const card = await open();
    const name = await edit(card);
    const before = (name as HTMLInputElement).value;
    fireEvent.change(name, { target: { value: 'Mine' } });
    await waitFor(() => expect(puts).toHaveLength(1), { timeout: 3000 });
    await screen.findByText(/^Progress not saved/);
    expect(now().draft?.title).toBe('Mine');
    fireEvent.change(name, { target: { value: before } });
    await waitFor(() => expect(now().draft?.title).toBe(before), { timeout: 3000 });
    expect(await screen.findByText('Your changes are kept.')).toBeVisible();
    expect(screen.queryByText(CHANGED)).toBeNull();
  });

  it('is still told from another device’s change made after it', async () => {
    const { answers, puts, store } = losing();
    fakeApi(answers);
    const card = await open();
    const name = await edit(card);
    fireEvent.change(name, { target: { value: 'Mine' } });
    await waitFor(() => expect(puts).toHaveLength(1), { timeout: 3000 });
    await screen.findByText(/^Progress not saved/);
    store({ ...cocoaDraft(), title: 'Theirs' });
    fireEvent.change(name, { target: { value: 'Mine too' } });
    expect(await screen.findByText(CHANGED, {}, { timeout: 3000 })).toBeVisible();
    expect(name).toHaveValue('Mine too');
  });
});

it('offers to forget the pairings the server refuses, when a variant’s changes cannot be worked out', async () => {
  const { answers } = server();
  const POST = 'POST /api/imports/j-cocoa/variant-proposal';
  updateChoices('j-cocoa', { pairs: cocoaIsNew() });
  fakeApi({
    ...answers,
    [POST]: (body, query) =>
      (body as { line_pairs: unknown[] }).line_pairs.length > 0
        ? [422, { detail: [{ loc: ['body', 'line_pairs', 0], msg: 'paired twice', type: 'x' }] }]
        : answers[POST]!(body, query),
  });
  const card = await open();
  fireEvent.click(
    await within(card).findByRole('button', { name: 'Forget its pairings and try again' }),
  );
  await waitFor(() => expect(save()).toBeEnabled());
  expect(storedChoices()['j-cocoa']!.pairs).toEqual([]);
  expect(card).toHaveFocus();
});

describe('a save whose answer is lost', () => {
  const BATCH = 'POST /api/imports/j-base/save-with-variations';
  const butter = { id: 'i-butter', name: 'Butter', aliases: [] as string[] };
  /** A page with an alias ticked, whose save gets no answer; `after` is what the import is then. */
  const lost = async (after: () => [number, unknown]) => {
    const aliases: string[][] = [];
    let sent = false;
    updateChoices('j-base', { aliases: [{ id: 'i-butter', name: 'Butter', alias: 'beurre' }] });
    fakeApi({
      ...server().answers,
      'GET /api/ingredients/i-butter': () => [200, { ...butter, aliases: aliases.at(-1) ?? [] }],
      'PUT /api/ingredients/i-butter': (body) => {
        aliases.push((body as { aliases: string[] }).aliases);
        return [200, butter];
      },
      'GET /api/imports/j-base': () => (sent ? after() : [200, BASE_JOB]),
      [BATCH]: () => {
        sent = true;
        throw new TypeError('Failed to fetch');
      },
    });
    const { router } = renderApp('/imports/j-base');
    fireEvent.click(await screen.findByRole('checkbox', { name: LEMON }));
    await waitFor(() => expect(save()).toBeEnabled());
    fireEvent.click(save());
    return { router, aliases };
  };

  it('goes on to the recipe when it was saved', async () => {
    const { router, aliases } = await lost(() => [
      200,
      { ...BASE_JOB, status: 'saved', recipe_id: 'r-sponge', draft: null },
    ]);
    await waitFor(() => expect(router.state.location.pathname).toBe('/recipes/r-sponge'));
    expect(aliases).toEqual([['beurre']]);
  });

  it('says that nothing was saved when the import is still in review', async () => {
    const { aliases } = await lost(() => [200, BASE_JOB]);
    expect(await screen.findByRole('alert')).toHaveTextContent('Nothing was saved.');
    expect(aliases).toEqual([['beurre'], []]);
  });

  it('claims neither while it cannot tell, and looks again when asked', async () => {
    let back = false;
    const { router, aliases } = await lost(() =>
      back
        ? [200, { ...BASE_JOB, status: 'saved', recipe_id: 'r-sponge', draft: null }]
        : [500, { detail: 'down' }],
    );
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('it is not known whether this was saved');
    expect(alert).not.toHaveTextContent('Nothing was saved');
    expect(aliases).toEqual([['beurre']]);
    back = true;
    fireEvent.click(within(alert).getByRole('button', { name: 'Check again' }));
    await waitFor(() => expect(router.state.location.pathname).toBe('/recipes/r-sponge'));
  });
});

it('keeps no recipe text for a tick, nor anything for an import that is gone', async () => {
  updateChoices('j-gone', { ticked: false });
  fakeApi(routes());
  renderApp('/imports/j-base');
  const lemon = await screen.findByRole('listitem', { name: LEMON });
  fireEvent.click(await within(lemon).findByLabelText('The changes shown do all of this'));
  const { accepted } = storedChoices()['j-lemon']!;
  expect(accepted).toMatch(/^[0-9a-z]{8,40}$/);
  await waitFor(() => expect(localStorage.getItem(CHOICES_KEY)).not.toContain('j-gone'));
});

it('forgets the choices of imports the list no longer has', async () => {
  updateChoices('j-gone', { ticked: false });
  updateChoices('j-lemon', { ticked: false });
  fakeApi(routes({ 'GET /api/imports': () => [200, IMPORTS] }));
  renderApp('/imports');
  await screen.findByRole('link', { name: LEMON });
  await waitFor(() => expect(Object.keys(storedChoices())).toEqual(['j-lemon']));
});

it('says that a check waits for the edit to be finished', async () => {
  const { answers } = server();
  fakeApi({
    ...answers,
    'POST /api/imports/j-cocoa/variant-proposal': () => [
      200,
      {
        ...cocoaProposal(),
        problems: [
          { part: 'recipe', index: null, reason: 'changes_text', message: 'x', field: null },
        ],
      },
    ],
  });
  const card = await open();
  await screen.findByRole('button', { name: `${COCOA}: check 1 point` });
  await edit(card);
  expect(
    await screen.findByRole('button', { name: `${COCOA}: finish editing, then check 1 point` }),
  ).toBeVisible();
});

it('announces no save under way, only what is still to do', async () => {
  const { answers, puts } = server(50);
  fakeApi(answers);
  const card = await open();
  const name = await edit(card);
  await waitFor(() => expect(save()).toBeEnabled());
  const said = new Set<string>();
  const listen = () => {
    for (const region of document.querySelectorAll('[role="status"], [aria-live]'))
      said.add(region.textContent ?? '');
  };
  const watch = new MutationObserver(listen);
  listen();
  const before = new Set(said);
  watch.observe(document.body, { childList: true, subtree: true, characterData: true });
  fireEvent.change(name, { target: { value: 'Dark sponge' } });
  await waitFor(() => expect(puts).toHaveLength(1), { timeout: 3000 });
  await waitFor(() => expect(save()).toBeEnabled());
  watch.disconnect();
  expect([...said].filter((text) => !before.has(text))).toEqual([]);
});

it.each(['visibilitychange', 'pagehide'])('stores the last change on %s', async (event) => {
  const { answers, puts } = server();
  fakeApi(answers);
  const name = await edit(await open());
  fireEvent.change(name, { target: { value: 'Dark sponge' } });
  vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('hidden');
  act(() => {
    (event === 'pagehide' ? window : document).dispatchEvent(new Event(event));
  });
  // Well before the edit would have settled.
  await waitFor(() => expect(puts).toHaveLength(1), { timeout: 400 });
  expect(puts[0]!.body.title).toBe('Dark sponge');
});
