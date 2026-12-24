/**
 * Recipe drafts kept on this device (#106): a new recipe or an edit, written while the server could
 * not be reached (or kept on purpose), and uploaded to it later, only when the cook says so. They
 * live in IndexedDB, so a reload, an app restart or a lost connection loses nothing.
 */
import { type DBSchema, type IDBPDatabase, openDB } from 'idb';
import { useSyncExternalStore } from 'react';
import type { RecipeOut } from '../api/generated/recipeasy.schemas';
import { draftOwner, draftVisible } from '../auth/drafts';
import type { FieldChange } from '../recipe-form/conflict';
import type { RecipeDraft } from '../recipe-form/draft';

export const DRAFTS_DB = 'recipeasy-drafts';
/**
 * The version of the stored shape (`LocalDraft` and the form in it), kept in every draft. Raise it
 * when a change would make this code misread a draft already on a device, with a step in
 * `upgradeDraft`; a new field that may be missing needs neither. A draft of a newer version is shown
 * as that, and never opened or written over.
 */
export const DRAFT_FORMAT = 1;

/**
 * - `unsent`: not uploaded yet (or an upload that never reached the server).
 * - `uploading`: an upload is on its way; a second one is refused.
 * - `photos_pending`: the recipe is saved, some of its photos are not.
 * - `conflict`: the recipe was saved elsewhere since the edit began; the cook chooses.
 * - `refused`: the server refused it, or the form's own checks held it back (`problem` says which);
 *   fixed in the form, or discarded.
 */
export type DraftState = 'unsent' | 'uploading' | 'photos_pending' | 'conflict' | 'refused';

/** The server's last refusal, as it answered; `status` 0 when it was not sent (drafts/upload.ts). */
export interface DraftProblem {
  status: number;
  detail: unknown;
}

export interface LocalDraft {
  /** A uuid4 minted here; a new recipe is created under it, so a retried upload cannot store it twice. */
  id: string;
  format: number;
  /** The account it belongs to (#47); null while there are none. */
  userId: string | null;
  kind: 'new' | 'edit';
  /** The recipe it edits; for a new one, its id once created. */
  recipeId: string | null;
  /** An edit: the revision it started from, which the upload expects. */
  baseRevision: number | null;
  /** An edit: the recipe as it was then, to show what changed on each side. */
  base: RecipeOut | null;
  /** The recipe form's working copy, as is. */
  form: RecipeDraft;
  state: DraftState;
  problem: DraftProblem | null;
  /** After "Edit on top" of a conflict: the cook's own changes, to copy in by hand. */
  yours?: FieldChange[];
  /**
   * Once the recipe is saved and photos are still to go (state `photos_pending`): where they go.
   * The last revision at which the recipe's photo was one the cook knows of (none, the draft's own
   * start, or `toldPhoto`), so its photo sent for that one is refused if another was set since; and
   * each form step's stored id.
   */
  saved?: {
    recipeId: string;
    title: string;
    revision: number;
    stepIds: Record<string, string>;
    /** The `photo_url` of a photo set elsewhere that the cook was told of (#404). Absent: none. */
    toldPhoto?: string;
  };
  createdAt: string;
  updatedAt: string;
}

/** The most a photo may weigh: the server refuses more (MAX_PHOTO_BYTES on the backend). */
export const MAX_PHOTO_BYTES = 10 * 1024 * 1024;

/** A photo waiting in a draft, uploaded after the recipe is saved. */
export interface DraftPhoto {
  id: string;
  draftId: string;
  target: { kind: 'recipe' } | { kind: 'step'; stepKey: string };
  position: number;
  caption: string | null;
  /**
   * The photo as taken, as bytes rather than a Blob: every browser's IndexedDB stores an ArrayBuffer
   * (Blobs have failed in some, and in tests), and the server checks the bytes on upload anyway.
   */
  bytes: ArrayBuffer;
  /** Its media type, as the picker gave it. */
  type: string;
  /** Why the server refused it, once it has; a refused photo is not sent again. */
  problem?: string | null;
  /** Its upload has started and no answer is kept yet. */
  sending?: boolean;
}

interface DraftsSchema extends DBSchema {
  drafts: { key: string; value: LocalDraft };
  draft_photos: { key: string; value: DraftPhoto; indexes: { draftId: string } };
}

let opened: Promise<IDBPDatabase<DraftsSchema>> | null = null;

function database(): Promise<IDBPDatabase<DraftsSchema>> {
  opened ??= openDB<DraftsSchema>(DRAFTS_DB, 1, {
    upgrade(db) {
      db.createObjectStore('drafts', { keyPath: 'id' });
      db.createObjectStore('draft_photos', { keyPath: 'id' }).createIndex('draftId', 'draftId');
    },
    // Another tab opened a newer version: let it, and open again when next asked.
    blocking() {
      void opened?.then((db) => db.close());
      opened = null;
    },
  });
  return opened;
}

// ---- change notifications, for the pages that list or show drafts ----

let version = 0;
/** Bumped by photo writes alone: typing in a draft must not re-read its photos' bytes. */
let photoVersion = 0;
const listeners = new Set<() => void>();

function changed(photos = false) {
  version += 1;
  if (photos) photoVersion += 1;
  for (const listener of listeners) listener();
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** A number that changes whenever a draft is written or deleted here. */
export function useDraftsVersion(): number {
  return useSyncExternalStore(
    subscribe,
    () => version,
    () => version,
  );
}

/** A number that changes whenever a draft's photo is written or deleted here. */
export function usePhotosVersion(): number {
  return useSyncExternalStore(
    subscribe,
    () => photoVersion,
    () => photoVersion,
  );
}

// ---- reading and writing ----

/**
 * A stored draft in the shape this code reads: the one place an older one is brought up to date. One
 * with no version is version 1. A newer version's is given as it is, to be shown and not used. What
 * is stored changes only when the draft is next kept.
 */
export function upgradeDraft(stored: Omit<LocalDraft, 'format'> & { format?: number }): LocalDraft {
  return { ...stored, format: stored.format ?? 1 };
}

/** A new draft id: a lowercase uuid4, as the server takes for a new recipe. */
export function newDraftId(): string {
  return crypto.randomUUID();
}

/** A draft on this device, if the account signed in may see it (#47). */
export async function getDraft(id: string): Promise<LocalDraft | undefined> {
  const draft = await getOpenedDraft(id);
  return draft !== undefined && draftVisible(draft) ? draft : undefined;
}

/**
 * A draft by id whoever is signed in: only for a page that opened it through `getDraft` already, to
 * write its last typing after a session ended meanwhile (it stays the account's, hidden).
 */
export async function getOpenedDraft(id: string): Promise<LocalDraft | undefined> {
  const stored = await (await database()).get('drafts', id);
  return stored && upgradeDraft(stored);
}

/** Every draft on this device the account signed in may see, the most recently changed first. */
export async function listDrafts(): Promise<LocalDraft[]> {
  const all = await (await database()).getAll('drafts');
  // A newer version's draft may lack the date; it is listed last.
  const changedAt = (draft: LocalDraft) => draft.updatedAt ?? '';
  return all
    .map(upgradeDraft)
    .filter((draft) => draftVisible(draft))
    .sort((a, b) => changedAt(b).localeCompare(changedAt(a)));
}

/** Delete every draft the account signed in may see, with their photos: signing out (#47). */
export async function deleteVisibleDrafts(): Promise<void> {
  for (const draft of await listDrafts()) await deleteDraft(draft.id);
}

let persistAsked = false;

/** Store a draft (replacing the one with its id). The first save asks the browser to keep the data. */
export async function putDraft(draft: LocalDraft): Promise<void> {
  if (draft.format !== DRAFT_FORMAT) throw new Error('a draft of another format is never written');
  await (await database()).put('drafts', draft);
  if (!persistAsked) {
    persistAsked = true;
    void navigator.storage?.persist?.().catch(() => false);
  }
  changed();
}

/** Delete a draft with its photos, in one transaction. */
export async function deleteDraft(id: string): Promise<void> {
  const db = await database();
  const tx = db.transaction(['drafts', 'draft_photos'], 'readwrite');
  const photos = tx.objectStore('draft_photos');
  const keys = await photos.index('draftId').getAllKeys(id);
  await Promise.all([
    ...keys.map((key) => photos.delete(key)),
    tx.objectStore('drafts').delete(id),
    tx.done,
  ]);
  changed(true);
}

/** A draft's photos: the recipe's first, then each step's, in the order they were added. */
export async function listDraftPhotos(draftId: string): Promise<DraftPhoto[]> {
  const all = await (await database()).getAllFromIndex('draft_photos', 'draftId', draftId);
  const rank = (photo: DraftPhoto) => (photo.target.kind === 'recipe' ? 0 : 1);
  return all.sort((a, b) => rank(a) - rank(b) || a.position - b.position);
}

/** Store a photo of a draft (replacing the one with its id). */
export async function putDraftPhoto(photo: DraftPhoto): Promise<void> {
  await (await database()).put('draft_photos', photo);
  changed(true);
}

/** Make `photo` the draft's only recipe photo, in one transaction: two quick picks leave one. */
export async function replaceRecipePhoto(photo: DraftPhoto): Promise<void> {
  const db = await database();
  const tx = db.transaction('draft_photos', 'readwrite');
  const others = await tx.store.index('draftId').getAll(photo.draftId);
  await Promise.all([
    ...others
      .filter((other) => other.target.kind === 'recipe')
      .map((other) => tx.store.delete(other.id)),
    tx.store.put(photo),
    tx.done,
  ]);
  changed(true);
}

export async function deleteDraftPhoto(id: string): Promise<void> {
  await (await database()).delete('draft_photos', id);
  changed(true);
}

/** Close the database and forget it, for tests that start from an empty one. */
export async function closeDrafts(): Promise<void> {
  const db = await opened;
  db?.close();
  opened = null;
  persistAsked = false;
}

/** The unsent draft of an edit of this recipe, if the device has one. */
export async function draftOfRecipe(recipeId: string): Promise<LocalDraft | undefined> {
  // Not one already saved with photos to go: the recipe is edited afresh.
  return (await listDrafts()).find(
    (d) => d.kind === 'edit' && d.recipeId === recipeId && d.state !== 'photos_pending',
  );
}

/** A draft as first stored, now. */
export function freshDraft(
  fields: Pick<LocalDraft, 'id' | 'kind' | 'recipeId' | 'baseRevision' | 'base' | 'form'>,
  now = new Date().toISOString(),
): LocalDraft {
  return {
    ...fields,
    format: DRAFT_FORMAT,
    userId: draftOwner(),
    state: 'unsent',
    problem: null,
    createdAt: now,
    updatedAt: now,
  };
}
