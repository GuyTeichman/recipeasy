import { afterEach, describe, expect, it, vi } from 'vitest';
import { fakeApi } from '../test/fakeApi';
import { apiFetch } from './fetcher';
import { ApiError, apiError, checkServer, describeError, describeUpload } from './errors';

/** What `apiFetch` throws for an answer, or for none (`null`: the connection is lost). */
async function thrown(answer: [number, unknown] | null): Promise<unknown> {
  if (answer === null) {
    vi.stubGlobal('fetch', () => Promise.reject(new TypeError('Failed to fetch')));
  } else {
    fakeApi({ 'POST /api/recipes': () => answer });
  }
  return apiFetch('/api/recipes', { method: 'POST' }).then(
    () => expect.fail('it was not refused'),
    (error: unknown) => error,
  );
}

/** What the backend answers (backend/src/recipeasy/api/errors.py), and what the module reads from it. */
const NAME_TAKEN = { detail: "name 'Test loaf' is already taken" };
const BUSY = { detail: 'Recipeasy is busy saving something else. Try again in a moment.' };
const UNEXPECTED = { detail: 'Something went wrong on the server. Its log has the details.' };
const TOO_LARGE = { detail: 'the file is larger than 10 MiB' };
const NOT_FOUND = { detail: "no recipe 'r-gone'" };
const MODEL_BUSY = { detail: 'another reading is running', code: 'extraction_running' };
const ID_TAKEN = { detail: 'a recipe with id r1 already exists', code: 'id_taken' };
const CHANGED = { detail: 'saved since', code: 'revision_changed', current: { id: 'r1' } };
const FIELDS = {
  detail: [
    { type: 'value_error', loc: ['body', 'lines', 1, 'prep_note'], msg: 'must be shorter' },
    { type: 'missing', loc: ['body', 'title'], msg: 'Field required' },
  ],
};

describe('ApiError', () => {
  it.each([
    [404, NOT_FOUND, null, "no recipe 'r-gone'"],
    [409, NAME_TAKEN, null, "name 'Test loaf' is already taken"],
    [409, ID_TAKEN, 'id_taken', 'a recipe with id r1 already exists'],
    [409, CHANGED, 'revision_changed', 'saved since'],
    [413, TOO_LARGE, null, 'the file is larger than 10 MiB'],
    [415, { detail: 'not an image' }, null, 'not an image'],
    [429, MODEL_BUSY, 'extraction_running', 'another reading is running'],
    [500, UNEXPECTED, null, 'Something went wrong on the server. Its log has the details.'],
    [503, BUSY, null, 'Recipeasy is busy saving something else. Try again in a moment.'],
  ])('reads a %i with a message', async (status, body, code, detail) => {
    const error = (await thrown([status, body])) as ApiError;
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toBeInstanceOf(Error);
    expect(error.status).toBe(status);
    expect(error.info).toEqual(body);
    expect(error.code).toBe(code);
    expect(error.detail).toBe(detail);
    expect(error.reason).toBe(detail);
    expect(error.problems).toBeNull();
  });

  it('reads a 422 by field: its reason is the first message, and each keeps its place', async () => {
    const error = (await thrown([422, FIELDS])) as ApiError;
    expect(error.status).toBe(422);
    expect(error.detail).toBeNull();
    expect(error.reason).toBe('must be shorter');
    expect(error.problems?.map((problem) => problem.loc)).toEqual([
      ['body', 'lines', 1, 'prep_note'],
      ['body', 'title'],
    ]);
  });

  it.each([
    ['plain text', 'Request Entity Too Large'],
    ['nothing', ''],
    ['JSON null', null],
    ['no detail', {}],
    ['a blank detail', { detail: '  ' }],
    ['no field at all', { detail: [] }],
    ['a problem without a message', { detail: [{ loc: ['body'] }] }],
    ['a detail of another shape', { detail: { msg: 'x' } }],
  ])('has no reason for a refusal that gives %s', async (_what, body) => {
    const error = (await thrown([413, body])) as ApiError;
    expect(error.status).toBe(413);
    expect(error.reason).toBeNull();
    expect(error.code).toBeNull();
  });
});

describe('apiError', () => {
  it('gives back an ApiError as it is', async () => {
    const error = await thrown([409, NAME_TAKEN]);
    expect(apiError(error)).toBe(error);
  });

  it('reads a refusal kept as plain data, such as a draft’s', () => {
    const error = apiError({ status: 409, info: NAME_TAKEN });
    expect(error.status).toBe(409);
    expect(error.detail).toBe("name 'Test loaf' is already taken");
  });

  it.each([
    ['a lost connection', new TypeError('Failed to fetch')],
    ['null', null],
    ['undefined', undefined],
    ['a string', 'no'],
  ])('has no status and no reason for %s', (_what, value) => {
    const error = apiError(value);
    expect(error.status).toBeUndefined();
    expect(error.reason).toBeNull();
    expect(error.problems).toBeNull();
  });
});

describe('describeError', () => {
  const words = async (answer: [number, unknown] | null) =>
    describeError(await thrown(answer), { action: 'save the recipe', refused: 'save' });

  it('says to check the server when it cannot be reached, whoever says so', async () => {
    const check = 'Could not save the recipe. Check that the server is running, then try again.';
    expect(await words(null)).toBe(check);
    expect(await words([502, 'Bad Gateway'])).toBe(check);
  });

  it('gives the server’s reason, ending in one full stop', async () => {
    expect(await words([409, NAME_TAKEN])).toBe(
      "Could not save: name 'Test loaf' is already taken.",
    );
    expect(await words([422, FIELDS])).toBe('Could not save: must be shorter.');
    expect(await words([503, BUSY])).toBe(
      'Could not save: Recipeasy is busy saving something else. Try again in a moment.',
    );
    expect(await words([500, UNEXPECTED])).toBe(
      'Could not save: Something went wrong on the server. Its log has the details.',
    );
  });

  it('says to check the server when it answers without saying why', async () => {
    expect(await words([500, 'Internal Server Error'])).toBe(
      'Could not save the recipe. Check that the server is running, then try again.',
    );
  });

  it('uses the action for both, and words the reason as asked', async () => {
    const error = await thrown([409, NAME_TAKEN]);
    expect(describeError(error, { action: 'add it' })).toBe(
      "Could not add it: name 'Test loaf' is already taken.",
    );
    expect(describeError(error, { action: 'add it', say: (r) => r.toUpperCase() })).toBe(
      "Could not add it: NAME 'TEST LOAF' IS ALREADY TAKEN",
    );
  });
});

describe('describeUpload', () => {
  const words = async (answer: [number, unknown] | null) =>
    describeUpload(await thrown(answer), { action: 'upload the photo' });

  it('gives the server’s reason, or that it is unreachable, as any other failure', async () => {
    expect(await words([413, TOO_LARGE])).toBe(
      'Could not upload the photo: the file is larger than 10 MiB.',
    );
    expect(await words(null)).toBe(
      'Could not upload the photo. Check that the server is running, then try again.',
    );
  });

  it('says a file refused before it was read is too large, and any other refusal to try again', async () => {
    expect(await words([413, 'Content Too Large'])).toBe(
      'Could not upload the photo: the file is too large.',
    );
    expect(await words([500, 'Internal Server Error'])).toBe(
      'Could not upload the photo. Try again.',
    );
  });
});

it('checkServer says what to do next', () => {
  expect(checkServer('Not saved')).toBe(
    'Not saved. Check that the server is running, then try again.',
  );
  expect(checkServer('Could not load the tags', 'reload')).toBe(
    'Could not load the tags. Check that the server is running, then reload.',
  );
});

describe('with the device offline (#392)', () => {
  const offline = () => vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(false);
  afterEach(() => vi.restoreAllMocks());

  it('checkServer says the device is offline and what still works, not to check the server', () => {
    offline();
    expect(checkServer('Not saved')).toBe(
      "Not saved. You're offline: recipes saved on this device still open, and new recipes and edits are kept as drafts on it. Try again once you're connected.",
    );
    expect(checkServer('Could not load the tags', 'reload')).toBe(
      "Could not load the tags. You're offline: recipes saved on this device still open, and new recipes and edits are kept as drafts on it. Reload once you're connected.",
    );
  });

  it('describeError says so for a request that found no connection', async () => {
    const error = await thrown(null);
    offline();
    expect(describeError(error, { action: 'save the recipe' })).toBe(
      "Could not save the recipe. You're offline: recipes saved on this device still open, and new recipes and edits are kept as drafts on it. Try again once you're connected.",
    );
  });

  it('still gives the server’s own reason when it had one', async () => {
    const error = await thrown([409, NAME_TAKEN]);
    offline();
    expect(describeError(error, { action: 'add it' })).toBe(
      "Could not add it: name 'Test loaf' is already taken.",
    );
  });
});
