import { afterEach, describe, expect, it } from 'vitest';
import { emptyDraft } from '../recipe-form/draft';
import { deleteVisibleDrafts, freshDraft, getDraft, listDrafts, putDraft } from '../drafts/store';
import { resetSession, setSession } from './session';

const DANA = { id: 'u-dana', username: 'Dana', role: 'owner' as const };
const NOA = { id: 'u-noa', username: 'Noa', role: 'owner' as const };
const EZRA = { id: 'u-ezra', username: 'Ezra', role: 'reader' as const };
const signIn = (user: typeof DANA | typeof EZRA) =>
  setSession({ auth_required: true, user, csrf_token: 't' });

function draft(id: string) {
  return freshDraft({
    id,
    kind: 'new',
    recipeId: null,
    baseRevision: null,
    base: null,
    form: emptyDraft(),
  });
}

afterEach(() => resetSession());

describe('whose drafts are whose (#47)', () => {
  it('tags a new draft with whoever is signed in, and nobody while there are no accounts', () => {
    expect(draft('a').userId).toBeNull();
    signIn(DANA);
    expect(draft('b').userId).toBe('u-dana');
  });

  it('shows each account only its own drafts, and those from before accounts to owners', async () => {
    await putDraft(draft('before-accounts'));
    signIn(DANA);
    await putDraft(draft('danas'));
    signIn(NOA);
    await putDraft(draft('noas'));

    expect((await listDrafts()).map((d) => d.id).sort()).toEqual(['before-accounts', 'noas']);
    expect(await getDraft('danas')).toBeUndefined();
    signIn(EZRA);
    expect(await listDrafts()).toEqual([]);
    setSession({ auth_required: true, user: null, csrf_token: null });
    expect(await listDrafts()).toEqual([]);
  });

  it('signing out deletes only the drafts the account could see', async () => {
    signIn(DANA);
    await putDraft(draft('danas'));
    signIn(NOA);
    await putDraft(draft('noas'));
    await deleteVisibleDrafts();
    expect(await listDrafts()).toEqual([]);
    signIn(DANA);
    expect((await listDrafts()).map((d) => d.id)).toEqual(['danas']);
  });
});
