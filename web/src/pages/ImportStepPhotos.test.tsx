import { act, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { ImportJobOut } from '../api/generated/recipeasy.schemas';
import { REPLACE_QUESTION, replaceQuestion } from '../import-review/extract';
import { importJob } from '../test/builders';
import { fakeApi, type Routes } from '../test/fakeApi';
import { renderApp } from '../test/render';
import { UNITS } from '../test/units';

afterEach(() => vi.restoreAllMocks());

const photo = (id: string, fields = {}) => ({
  id,
  url: `/api/imports/j1/step-photos/${id}?v=${id}`,
  best_guess: false,
  accepted: false,
  ...fields,
});

const WHISK = photo('p-whisk');
const BAKE = photo('p-bake', { best_guess: true });

function job(step_photos = [WHISK, BAKE], fields: Partial<ImportJobOut> = {}): ImportJobOut {
  return importJob({
    draft: {
      title: 'Test honey cake',
      steps: [
        { text: 'Whisk the eggs.', photos: ['p-whisk'] },
        { text: 'Bake until golden.', photos: ['p-bake'] },
      ],
    },
    step_photos,
    ...fields,
  });
}

const dish = job([WHISK, BAKE], {
  suggested_photo_url: '/api/imports/j1/suggested-photo?v=dish',
});

function open(extra: Routes = {}, answer = job()) {
  const calls = fakeApi({
    'GET /api/units': () => [200, UNITS],
    'GET /api/ingredients': () => [200, []],
    'GET /api/recipes': () => [200, []],
    'GET /api/imports': () => [200, []],
    'GET /api/imports/j1': () => [200, answer],
    'POST /api/imports/j1/save': () => [201, { id: 'r-new', warnings: [] }],
    ...extra,
  });
  renderApp('/imports/j1');
  return calls;
}

const step = (n: number) => within(screen.getByRole('listitem', { name: `Step ${n}` }));
const click = (name: string | RegExp) => fireEvent.click(screen.getByRole('button', { name }));
const choose = (which: string, to: string) => {
  const select = screen.getByRole('combobox', { name: `Where to move ${which}` });
  const option = within(select).getByRole<HTMLOptionElement>('option', { name: to });
  fireEvent.change(select, { target: { value: option.value } });
};
const move = (which: string, to: string) => {
  choose(which, to);
  click(`Move ${which}`);
};
/** An answer given later, by hand. */
function later() {
  let give: (answer: [number, unknown]) => void = () => undefined;
  const answer = new Promise<[number, unknown]>((resolve) => {
    give = resolve;
  });
  return { answer, give };
}
/** The photos of each step in the body last sent to this path. */
const sentPhotos = (calls: { path: string; body: unknown }[], path: string) =>
  (calls.findLast((c) => c.path === path)!.body as { steps: { photos: string[] }[] }).steps.map(
    (s) => s.photos,
  );

describe('step photos an import suggests (#310)', () => {
  it('only offers them: saved as they are, none is used', async () => {
    const calls = open();
    expect(await screen.findByRole('img', { name: 'Suggested photo 1 of step 1' })).toBeVisible();
    expect(step(1).getByText('Use this photo?')).toBeInTheDocument();
    expect(step(1).queryByText(/^Best guess/)).toBeNull();
    expect(step(2).getByText(/^Best guess/)).toBeInTheDocument();
    click('Save recipe');
    await waitFor(() => expect(calls.some((c) => c.path === '/api/imports/j1/save')).toBe(true));
    expect(calls.some((c) => c.path.includes('step-photos'))).toBe(false);
  });

  it('uses one and dismisses one without losing what is typed, taking only the photos of the answer', async () => {
    const calls = open({
      // The stored draft in the answer is behind the form.
      'POST /api/imports/j1/step-photos/p-whisk/accept': () => [
        200,
        { ...job([{ ...WHISK, accepted: true }, BAKE]), photo_url: '/not/taken' },
      ],
      'DELETE /api/imports/j1/step-photos/p-bake': () => [204, null],
    });
    fireEvent.change(await screen.findByLabelText('Step 1', { selector: 'textarea' }), {
      target: { value: 'Whisk the eggs well.' },
    });

    click('Use photo 1 of step 1');
    expect(await step(1).findByText('Used: saved with this step.')).toBeInTheDocument();
    click('No thanks to photo 1 of step 2');
    await waitFor(() => expect(step(2).queryByRole('img')).toBeNull());

    expect(screen.getByLabelText('Step 1', { selector: 'textarea' })).toHaveValue(
      'Whisk the eggs well.',
    );
    expect(screen.getByText('No photo yet.')).toBeInTheDocument();
    click('Save recipe');
    await waitFor(() => expect(calls.some((c) => c.path === '/api/imports/j1/save')).toBe(true));
    expect(sentPhotos(calls, '/api/imports/j1/save')).toEqual([['p-whisk'], []]);
  });

  it('uses them all at once, while there are at least two to use', async () => {
    const used = [WHISK, BAKE].map((p) => ({ ...p, accepted: true }));
    const calls = open({ 'POST /api/imports/j1/step-photos/accept': () => [200, job(used)] });
    await screen.findByRole('button', { name: 'Use all step photos' });
    click('Use all step photos');
    expect(await screen.findAllByText('Used: saved with this step.')).toHaveLength(2);
    expect(screen.queryByRole('button', { name: 'Use all step photos' })).toBeNull();
    expect(calls.find((c) => c.path.endsWith('/step-photos/accept'))?.body).toEqual({
      photo_ids: ['p-whisk', 'p-bake'],
    });
    expect(screen.getByRole('group', { name: 'Step photos' })).toHaveFocus();
    expect(screen.getByText('2 step photos used.')).toHaveRole('status');
  });

  it('leaves the photos on no step as they are when it uses all', async () => {
    const calls = open({}, job([WHISK, BAKE, photo('p-extra')]));
    expect(await screen.findByText(/^2 photos were found for the steps/)).toBeInTheDocument();
    click('Remove step 1');
    // Two are left on no step: one to use is no "all".
    expect(screen.queryByRole('button', { name: 'Use all step photos' })).toBeNull();
    move('photo 1 of those on no step', 'Step 1');
    click('Use all step photos');
    await waitFor(() =>
      expect(calls.find((c) => c.path.endsWith('/step-photos/accept'))?.body).toEqual({
        photo_ids: ['p-whisk', 'p-bake'],
      }),
    );
  });

  it('puts focus on the named photos of the step, and says what was done', async () => {
    open({
      'POST /api/imports/j1/step-photos/p-whisk/accept': () => [
        200,
        job([{ ...WHISK, accepted: true }, BAKE]),
      ],
      'DELETE /api/imports/j1/step-photos/p-bake': () => [204, null],
    });
    await screen.findByRole('button', { name: 'Use photo 1 of step 1' });
    click('Use photo 1 of step 1');
    expect(await screen.findByText('Photo 1 of step 1 used.')).toHaveRole('status');
    expect(screen.getByRole('group', { name: 'Photos for step 1' })).toHaveFocus();
    click('No thanks to photo 1 of step 2');
    expect(await screen.findByText('Photo 1 of step 2 removed.')).toHaveRole('status');
    expect(screen.getByRole('group', { name: 'Photos for step 2' })).toHaveFocus();
    move('photo 1 of step 1', 'Step 2');
    expect(screen.getByText('Photo 1 of step 1 moved to step 2.')).toHaveRole('status');
    expect(screen.getByRole('group', { name: 'Photos for step 2' })).toHaveFocus();
  });

  it('moves one to another step, an edit "Save draft" stores', async () => {
    const calls = open({ 'PUT /api/imports/j1/draft': () => [200, job()] });
    await screen.findByRole('button', { name: 'Use photo 1 of step 2' });
    expect(screen.getByRole('button', { name: 'Move photo 1 of step 2' })).toBeDisabled();
    choose('photo 1 of step 2', 'Step 1');
    expect(step(2).getByRole('img')).toBeInTheDocument(); // arrowing through the steps moves nothing
    click('Move photo 1 of step 2');

    expect(step(1).getAllByRole('img')).toHaveLength(2);
    expect(step(2).queryByRole('img')).toBeNull();
    expect(screen.queryByText(/^Best guess/)).toBeNull(); // the cook says where it goes
    click('Save draft');
    expect(await screen.findByText(/^Draft saved/)).toBeInTheDocument();
    expect(sentPhotos(calls, '/api/imports/j1/draft')).toEqual([['p-whisk', 'p-bake'], []]);
  });

  it('stops a save while a used photo is on no step, and says so where it can be moved', async () => {
    const calls = open({}, job([{ ...WHISK, accepted: true }, BAKE]));
    await screen.findByText('Used: saved with this step.');
    click('Remove step 1');

    const method = within(screen.getByRole('region', { name: 'Method' }));
    expect(method.getByText('A photo you chose to use is on no step.')).toBeInTheDocument();
    click('Save recipe');
    const refusal = method.getByText(
      'Put it on a step, use it as the recipe’s photo, or remove it, before saving.',
    );
    expect(refusal).toHaveFocus();
    expect(calls.some((c) => c.path === '/api/imports/j1/save')).toBe(false);

    move('photo 1 of those on no step', 'Step 1');
    await waitFor(() => expect(refusal).not.toBeInTheDocument());
    click('Save recipe');
    await waitFor(() => expect(calls.some((c) => c.path === '/api/imports/j1/save')).toBe(true));
    expect(sentPhotos(calls, '/api/imports/j1/save')).toEqual([['p-bake', 'p-whisk']]);
  });

  it("shows the server's refusal over a photo by the steps, with the photos as they are now", async () => {
    let answer = job();
    const extra = photo('p-extra', { accepted: true }); // found by a reading in another window
    open({
      'GET /api/imports/j1': () => [200, answer],
      'POST /api/imports/j1/save': () => {
        answer = job([WHISK, BAKE, extra]);
        const msg = 'a photo you chose to use is on no step: move it to a step or remove it';
        return [422, { detail: [{ loc: ['body', 'step_photos'], msg, type: 'value_error' }] }];
      },
    });
    await screen.findByRole('button', { name: 'Use all step photos' });
    click('Save recipe');
    const method = within(screen.getByRole('region', { name: 'Method' }));
    expect(await method.findByText(/on no step: move it to a step/)).toHaveFocus();
    expect(await method.findByText('Photos on no step')).toBeInTheDocument();
  });

  it('says why a photo could not be used, on its step, and keeps it offered', async () => {
    open({
      'POST /api/imports/j1/step-photos/p-bake/accept': () => [404, { detail: 'no such photo' }],
    });
    await screen.findByRole('button', { name: 'Use photo 1 of step 2' });
    click('Use photo 1 of step 2');
    expect(await step(2).findByRole('alert')).toHaveTextContent(
      'Could not change the photo: no such photo.',
    );
    expect(screen.getByRole('button', { name: 'Use photo 1 of step 2' })).toBeEnabled();
  });

  it('asks before removing one that is used', async () => {
    const calls = open({}, job([{ ...WHISK, accepted: true }, BAKE]));
    vi.spyOn(window, 'confirm').mockReturnValue(false);
    await screen.findByText('Used: saved with this step.');
    click('Remove photo 1 of step 1');
    expect(calls.some((c) => c.method === 'DELETE')).toBe(false);
  });

  it('cannot be changed while the recipe is being saved, and can again if that fails', async () => {
    const save = later();
    open({ 'POST /api/imports/j1/save': () => save.answer }, dish);
    const use = await screen.findByRole('button', { name: 'Use photo 1 of step 1' });
    choose('photo 1 of step 1', 'Step 2');
    click('Save recipe');
    await waitFor(() => expect(use).toBeDisabled());
    expect(screen.getByRole('button', { name: 'Move photo 1 of step 1' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Use this photo' })).toBeDisabled();
    save.give([500, { detail: 'broken' }]);
    await waitFor(() => expect(use).toBeEnabled());
  });

  it.each(['step', 'dish'])(
    'a change to a %s photo is not undone by a reload that began before it',
    async (which) => {
      const reload = later();
      let gets = 0;
      open({
        'GET /api/imports/j1': () => (gets++ === 0 ? [200, dish] : reload.answer),
        // A failure starts the reload.
        'POST /api/imports/j1/step-photos/p-bake/accept': () => [404, { detail: 'no such photo' }],
        'POST /api/imports/j1/step-photos/p-whisk/accept': () => [
          200,
          { ...dish, step_photos: [{ ...WHISK, accepted: true }, BAKE] },
        ],
        'DELETE /api/imports/j1/suggested-photo': () => [204, null],
      });
      await screen.findByRole('button', { name: 'Use photo 1 of step 2' });
      click('Use photo 1 of step 2');
      await waitFor(() => expect(gets).toBe(2));
      const changed = () =>
        which === 'step'
          ? screen.queryByText('Used: saved with this step.') !== null
          : screen.queryByRole('group', { name: 'Suggested photo' }) === null;
      expect(changed()).toBe(false);
      if (which === 'step') click('Use photo 1 of step 1');
      else {
        const suggestion = within(screen.getByRole('group', { name: 'Suggested photo' }));
        fireEvent.click(suggestion.getByRole('button', { name: 'No thanks' }));
      }
      await waitFor(() => expect(changed()).toBe(true));
      await act(async () => {
        reload.give([200, dish]);
        await new Promise((done) => setTimeout(done, 20)); // long enough for it to arrive
      });
      expect(changed()).toBe(true);
    },
  );

  it('cannot discard the changes while a photo is changed (#485)', async () => {
    const accept = later();
    open({ 'POST /api/imports/j1/step-photos/p-whisk/accept': () => accept.answer });
    fireEvent.change(await screen.findByLabelText('Title'), { target: { value: 'Typed' } });
    click('Use photo 1 of step 1');
    click('More actions');
    const discard = screen.getByRole('menuitem', { name: /^Discard changes/ });
    await waitFor(() => expect(discard).toHaveAttribute('aria-disabled', 'true'));
    expect(discard).toHaveTextContent('Wait until this is done');
    accept.give([200, job([{ ...WHISK, accepted: true }, BAKE])]);
    // Focus goes to the photo's step once it is done, which closes the menu.
    await waitFor(() => expect(screen.queryByRole('menu')).toBeNull());
    click('More actions');
    expect(screen.getByRole('menuitem', { name: 'Discard changes' })).toHaveAttribute(
      'aria-disabled',
      'false',
    );
  });

  it('holds the dish photo while a step photo is changed', async () => {
    const accept = later();
    open({ 'POST /api/imports/j1/step-photos/p-whisk/accept': () => accept.answer }, dish);
    await screen.findByRole('button', { name: 'Use photo 1 of step 1' });
    click('Use photo 1 of step 1');
    const useDish = screen.getByRole('button', { name: 'Use this photo' });
    await waitFor(() => expect(useDish).toBeDisabled());
    accept.give([200, dish]);
    await waitFor(() => expect(useDish).toBeEnabled());
  });

  describe('as the recipe’s photo (#437)', () => {
    const MAKE = 'POST /api/imports/j1/step-photos/p-bake/make-import-photo';
    const AS_MAIN = 'Use as the recipe’s photo';
    const PHOTO = '/api/imports/j1/photo?v=bake';
    const made = (fields: Partial<ImportJobOut> = {}) =>
      job([WHISK], { photo_url: PHOTO, ...fields });
    const mainPhoto = () => within(screen.getByRole('region', { name: 'Photo' }));

    it('takes one off its step, keeping what is typed, and is said, without asking', async () => {
      const confirm = vi.spyOn(window, 'confirm');
      const calls = open({
        // The stored draft in the answer is behind the form.
        [MAKE]: () => [200, made()],
      });
      fireEvent.change(await screen.findByLabelText('Step 2', { selector: 'textarea' }), {
        target: { value: 'Bake until dark.' },
      });
      choose('photo 1 of step 2', AS_MAIN);
      expect(calls.some((c) => c.method === 'POST')).toBe(false); // choosing it does nothing yet
      click('Move photo 1 of step 2');

      expect(await screen.findByText('Photo 1 of step 2 is now the recipe’s photo.')).toHaveRole(
        'status',
      );
      expect(mainPhoto().getByRole('img')).toHaveAttribute('src', PHOTO);
      expect(step(2).queryByRole('img')).toBeNull();
      expect(screen.queryByText('Photos on no step')).toBeNull();
      expect(step(1).getByRole('img')).toBeInTheDocument();
      expect(screen.getByRole('group', { name: 'Photos for step 2' })).toHaveFocus();
      expect(confirm).not.toHaveBeenCalled();
      expect(screen.getByLabelText('Step 2', { selector: 'textarea' })).toHaveValue(
        'Bake until dark.',
      );
      click('Save recipe');
      await waitFor(() => expect(calls.some((c) => c.path === '/api/imports/j1/save')).toBe(true));
      expect(sentPhotos(calls, '/api/imports/j1/save')).toEqual([['p-whisk'], []]);
    });

    it('takes only the photos of the answer', async () => {
      open({ [MAKE]: () => [200, made({ duplicates: [], draft_problem: 'not to be taken' })] });
      await screen.findByRole('button', { name: 'Move photo 1 of step 2' });
      move('photo 1 of step 2', AS_MAIN);
      await waitFor(() => expect(mainPhoto().getByRole('img')).toBeInTheDocument());
      expect(screen.queryByText(/not to be taken/i)).toBeNull();
    });

    const suggested = '/api/imports/j1/suggested-photo?v=dish';
    it.each([
      [
        'its photo',
        { photo_url: '/api/imports/j1/photo?v=old' },
        'Replace the recipe’s photo? The one it has is deleted, not kept anywhere.',
      ],
      [
        'one suggested',
        { suggested_photo_url: suggested },
        'Use this as the recipe’s photo? The one suggested for it is deleted, not kept anywhere.',
      ],
      [
        'both',
        { photo_url: '/api/imports/j1/photo?v=old', suggested_photo_url: suggested },
        'Replace the recipe’s photo? The one it has and the one suggested for it are deleted, not kept anywhere.',
      ],
    ])('asks before %s is deleted', async (_, fields, question) => {
      const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
      const calls = open({ [MAKE]: () => [200, made()] }, job([WHISK, BAKE], fields));
      await screen.findByRole('button', { name: 'Move photo 1 of step 2' });
      move('photo 1 of step 2', AS_MAIN);
      expect(confirm).toHaveBeenCalledExactlyOnceWith(question);
      expect(calls.some((c) => c.method === 'POST')).toBe(false);
      expect(step(2).getByRole('img')).toBeInTheDocument();

      confirm.mockReturnValue(true);
      click('Move photo 1 of step 2');
      await waitFor(() => expect(step(2).queryByRole('img')).toBeNull());
      expect(mainPhoto().getByRole('img')).toHaveAttribute('src', PHOTO);
      expect(screen.queryByRole('group', { name: 'Suggested photo' })).toBeNull();
    });

    it('says why it could not be, on its step, and keeps it there', async () => {
      open({ [MAKE]: () => [404, { detail: 'no such photo' }] });
      await screen.findByRole('button', { name: 'Move photo 1 of step 2' });
      move('photo 1 of step 2', AS_MAIN);
      expect(await step(2).findByRole('alert')).toHaveTextContent(
        'Could not change the photo: no such photo.',
      );
      expect(step(2).getByRole('img')).toBeInTheDocument();
      expect(screen.getByText('No photo yet.')).toBeInTheDocument();
    });

    it('is a way out for photos when there is no step at all', async () => {
      const calls = open(
        { [MAKE]: () => [200, job([], { photo_url: PHOTO })] },
        job([{ ...BAKE, accepted: true }], { draft: { title: 'Test honey cake', steps: [] } }),
      );
      expect(
        await screen.findByText(/Add a step to put them on, or use one as the recipe’s photo\.$/),
      ).toBeInTheDocument();
      move('photo 1 of those on no step', AS_MAIN);
      await waitFor(() => expect(mainPhoto().getByRole('img')).toBeInTheDocument());
      click('Save recipe');
      await waitFor(() => expect(calls.some((c) => c.path === '/api/imports/j1/save')).toBe(true));
    });

    it('takes away what an earlier upload failed with, once there is a photo', async () => {
      open({
        [MAKE]: () => [200, made()],
        'PUT /api/imports/j1/photo': () => [415, { detail: 'not a photo' }],
      });
      const file = new File(['x'], 'dish.jpg', { type: 'image/jpeg' });
      fireEvent.change(await screen.findByLabelText('Add a photo'), { target: { files: [file] } });
      expect(await mainPhoto().findByRole('alert')).toHaveTextContent('not a photo');
      move('photo 1 of step 2', AS_MAIN);
      await waitFor(() => expect(mainPhoto().getByRole('img')).toBeInTheDocument());
      expect(mainPhoto().queryByRole('alert')).toBeNull();
    });

    it('is offered in a recipe of one step, and for a photo on no step', async () => {
      const [first] = job().draft!.steps!;
      open(
        { [MAKE]: () => [200, made()] },
        job([WHISK, { ...BAKE, accepted: true }], {
          draft: { title: 'Test honey cake', steps: [first!] },
        }),
      );
      const lone = await screen.findByRole('combobox', { name: 'Where to move photo 1 of step 1' });
      expect(within(lone).getAllByRole('option')).toHaveLength(2); // "Move to…" and this
      expect(
        screen.getByText(/Move each to the step it shows, or use it as the recipe’s photo\.$/),
      ).toBeInTheDocument();
      move('photo 1 of those on no step', AS_MAIN);
      await waitFor(() => expect(screen.queryByText('Photos on no step')).toBeNull());
      expect(screen.queryByText('A photo you chose to use is on no step.')).toBeNull();
      expect(screen.getByRole('group', { name: 'Step photos' })).toHaveFocus();
    });
  });

  it('are spoken of before the original is read again, once one is used', () => {
    const used = [{ ...WHISK, accepted: true }, BAKE];
    const of = (media_type: string, photos = used) =>
      replaceQuestion(job(photos, { media_type } as Partial<ImportJobOut>));
    expect(of('application/pdf', [WHISK])).toBe(REPLACE_QUESTION);
    for (const type of ['application/pdf', 'image/png']) {
      expect(of(type)).toContain(REPLACE_QUESTION);
      expect(of(type)).toContain('step photo you chose to use is deleted');
    }
    expect(of('text/html')).toContain('step photo you chose to use is kept');
    expect(of('text/html')).toContain('no step');
  });

  it('cannot be used while a model reads the import', async () => {
    const running = job();
    open({}, { ...running, extraction: { ...running.extraction, state: 'running' } });
    expect(await screen.findByRole('button', { name: 'Use all step photos' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Use photo 1 of step 1' })).toBeDisabled();
  });
});
