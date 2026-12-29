import { useQueryClient } from '@tanstack/react-query';
import { type ChangeEvent, type MouseEvent, useId, useRef, useState } from 'react';
import { Link } from 'react-router';
import { checkServer, describeError, describeUpload } from '../api/errors';
import { LoadError } from '../api/LoadError';
import {
  checkExport,
  getExportLibraryUrl,
  getGetKitchenRegionSettingQueryKey,
  getGetTranslateImportsSettingQueryKey,
  importLibrary,
  useGetKitchenRegionSetting,
  useGetTranslateImportsSetting,
  useListRecipes,
  usePutKitchenRegionSetting,
  usePutTranslateImportsSetting,
} from '../api/generated/recipeasy';
import type {
  ImportCountsOut,
  MissingPhotosOut,
  KitchenRegionSettingRegion,
} from '../api/generated/recipeasy.schemas';
import { AccountSettings } from '../auth/AccountSettings';
import { useCanWrite, useSession } from '../auth/session';
import { download } from '../download';
import { BackupServerDetails, BackupSettings } from '../backup/BackupSettings';
import { KitniyotSettings } from '../diet/KitniyotSettings';
import { ThisDevice } from '../offline/DeviceSettings';
import { EditLink } from '../offline/OfflineParts';
import { ReaderServerDetails, ReaderSettings } from '../readers/ReaderSettings';
import { REGION_LABELS } from '../recipe/format';
import { plural } from '../text';
import { ServerDetails, SettingsGroup, SettingsRow } from './SettingsParts';
import { useQueuedSave } from './useQueuedSave';

type Choice = NonNullable<KitchenRegionSettingRegion> | 'unset';

const CHOICES: { value: Choice; label: string; hint: string }[] = [
  { value: 'unset', label: 'Not set', hint: 'Eggs are shown as each recipe gives them.' },
  { value: 'us', label: REGION_LABELS.us, hint: 'A large egg is about 50 g out of the shell.' },
  { value: 'eu', label: REGION_LABELS.eu, hint: 'A large egg is about 60 g, a medium one 51 g.' },
];

/**
 * App-wide settings in five groups (#389): Kitchen (the eggs the cook buys, the kitniyot custom),
 * Library (ingredients, categories and tags, export and import), Imports and backups, This device
 * (what it keeps for offline, #412), and You (the account, and for an owner the other accounts). Names only whoever runs the server needs are
 * folded away in each group's "Details for whoever runs the server".
 */
export function SettingsPage() {
  // A reader (#47) sees their account and the ingredients only: the rest changes the library, or exports it.
  const owner = useCanWrite();
  return (
    <>
      <h1>Settings</h1>
      {owner && (
        <SettingsGroup id="kitchen" title="Kitchen">
          <KitchenRegion />
          <KitniyotSettings />
        </SettingsGroup>
      )}
      <SettingsGroup id="library" title="Library">
        <SettingsRow
          headingId="ingredients-heading"
          name="Ingredients"
          line={<p className="muted">Their weights, diet and allergen facts, and other names.</p>}
          control={
            <Link to="/ingredients" className="button">
              Open the ingredients
            </Link>
          }
        />
        {owner && (
          <>
            <SettingsRow
              headingId="catalogue-heading"
              name="Categories and tags"
              line={
                <p className="muted">
                  Rename, move, merge or delete ingredient categories and recipe tags.
                </p>
              }
              control={
                <EditLink to="/categories-and-tags" className="button">
                  Manage categories and tags
                </EditLink>
              }
            />
            <ExportImport />
          </>
        )}
      </SettingsGroup>
      {owner && (
        <SettingsGroup id="imports" title="Imports and backups">
          <BackupSettings />
          <ReaderSettings />
          <TranslateImports />
          <ServerDetails>
            <BackupServerDetails />
            <ReaderServerDetails />
          </ServerDetails>
        </SettingsGroup>
      )}
      <ThisDevice />
      <You owner={owner} />
    </>
  );
}

/** The account's own rows, and for an owner, the other accounts. None before accounts exist. */
function You({ owner }: { owner: boolean }) {
  // With no accounts yet, the first owner is made on the server's terminal (deploy.md), never here.
  const { authRequired, user } = useSession();
  const accounts = owner && authRequired;
  if (user === null && !accounts) return null;
  return (
    <SettingsGroup id="you" title="You" className="account-form">
      <AccountSettings />
      {accounts && (
        <SettingsRow
          headingId="accounts-heading"
          name="Accounts"
          line={<p className="muted">Add accounts, reset passwords, sign people out.</p>}
          control={
            <EditLink to="/users" className="button">
              Manage accounts
            </EditLink>
          }
        />
      )}
    </SettingsGroup>
  );
}

/** The server's upload limit (`POST /api/export/import`); a larger file is refused before it is sent. */
const MAX_IMPORT_BYTES = 2 * 1024 ** 3;

const IMPORT_QUESTION =
  "Import this export? Its ingredients, categories and settings replace this app's, " +
  'and its recipes, variants and tags are added. This cannot be undone.';

/**
 * Download the whole library as one zip, and restore one into an empty library. Import is offered
 * only while there are no recipes: the server restores into an empty library only, never merges.
 */
function ExportImport() {
  const queryClient = useQueryClient();
  const recipes = useListRecipes();
  const inputId = useId();
  const headingRef = useRef<HTMLHeadingElement>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<ImportCountsOut | null>(null);
  const [checking, setChecking] = useState(false);
  const [missing, setMissing] = useState<MissingPhotosOut[]>([]);

  // The server refuses an export with a photo file missing (#358), so ask first and show why here: a
  // plain link would leave the reason on a raw error page, or in the downloads list. Asking, rather
  // than fetching the zip itself, keeps a library of photos out of the page's memory.
  const startExport = async (event: MouseEvent<HTMLAnchorElement>) => {
    event.preventDefault();
    if (checking) return;
    setChecking(true);
    setError(null);
    setMissing([]);
    try {
      const check = await checkExport();
      if (check.missing.length === 0) download(getExportLibraryUrl());
      else setMissing(check.missing);
    } catch (failure) {
      setError(describeError(failure, { action: 'export' }));
    } finally {
      setChecking(false);
    }
  };

  const pick = async (event: ChangeEvent<HTMLInputElement>) => {
    const input = event.currentTarget;
    const file = input.files?.[0];
    input.value = ''; // picking the same file again after a failure tries again
    if (file === undefined) return;
    setError(null);
    if (file.size > MAX_IMPORT_BYTES) {
      // Past it the server may drop the connection mid-upload, which reads as the server being down.
      setError('Could not import: the file is too large.');
      return;
    }
    if (!window.confirm(IMPORT_QUESTION)) return;
    setBusy(true);
    try {
      const counts = await importLibrary({ file });
      setDone(counts);
      // The picker that had focus is gone; keep focus here, not at the top of the page.
      headingRef.current?.focus();
      // Every list, recipe and setting changed.
      await queryClient.invalidateQueries();
    } catch (failure) {
      setError(describeUpload(failure, { action: 'import' }));
    } finally {
      setBusy(false);
    }
  };

  const empty = recipes.data !== undefined && recipes.data.length === 0;
  return (
    <SettingsRow
      headingId="export-heading"
      headingRef={headingRef}
      name="Export and import"
      line={<p className="muted">Recipes, photos and settings in one zip. Keep it private.</p>}
      control={
        <a href={getExportLibraryUrl()} download className="button" onClick={startExport}>
          Export everything
        </a>
      }
    >
      {empty && done === null && (
        <>
          <p className="muted">
            Moving from another Recipeasy? Import its export while this app has no recipes; its
            ingredients and settings replace these.
          </p>
          <input
            id={inputId}
            type="file"
            className="sr-only file-input"
            accept=".zip,application/zip"
            disabled={busy}
            onChange={pick}
          />
          <label htmlFor={inputId} className="button">
            Import an export…
          </label>
        </>
      )}
      {missing.length > 0 && <MissingPhotos missing={missing} />}
      {/* Always mounted: a live region added together with its text is often not announced. */}
      <p role="status" className="live-status">
        {checking
          ? 'Checking the photos…'
          : busy
            ? 'Importing… a large library takes a while.'
            : done !== null
              ? `Imported ${plural(done.recipes, 'recipe')}, ${plural(done.variants, 'variant')}, ` +
                `${plural(done.ingredients, 'ingredient')}, ${plural(done.tags, 'tag')} and ` +
                `${plural(done.photos, 'photo')}.`
              : ''}
      </p>
      {error !== null && (
        <p role="alert" className="notice notice-error">
          {error}
        </p>
      )}
    </SettingsRow>
  );
}

/** Why an export was refused: each recipe and variant whose photo files are gone, linked, and how to fix it. */
function MissingPhotos({ missing }: { missing: MissingPhotosOut[] }) {
  const photos = missing.reduce((sum, owner) => sum + Number(owner.photo) + owner.step_photos, 0);
  const one = photos === 1;
  const them = one ? 'it' : 'them';
  return (
    <div role="alert" className="notice notice-error">
      <p>
        Could not export: {one ? 'a photo is' : `${photos} photos are`} missing from the data
        folder, and an export without {them} could not be imported.
      </p>
      <ul>
        {missing.map((owner) => (
          <li key={`${owner.recipe_id}/${owner.variant_id ?? ''}`}>
            <Link
              to={
                owner.variant_id === null
                  ? `/recipes/${owner.recipe_id}`
                  : `/recipes/${owner.recipe_id}/variants/${owner.variant_id}`
              }
            >
              {owner.text}
            </Link>
          </li>
        ))}
      </ul>
      <p>
        Copy {them} back from a backup,{' '}
        {one ? 'upload the photo again, or remove it' : 'upload each photo again or remove it'},
        then export again.
      </p>
    </div>
  );
}

/** The eggs the cook buys (the kitchen region): radios, so each size's weight stays in view. */
function KitchenRegion() {
  const queryClient = useQueryClient();
  const query = useGetKitchenRegionSetting();
  const mutation = usePutKitchenRegionSetting({
    mutation: {
      onSuccess: (saved) => {
        queryClient.setQueryData(getGetKitchenRegionSettingQueryKey(), saved);
        // Every recipe view reads the setting, so none of them is current any more. Not waited for:
        // the choice is saved, and the next one should not wait for every page to refetch (#477).
        void queryClient.invalidateQueries();
      },
      // A save whose answer was lost may have reached the server all the same (#477).
      onError: () => void queryClient.invalidateQueries(),
    },
  });
  const stored: Choice | undefined = query.data && (query.data.region ?? 'unset');
  const save = useQueuedSave(
    'Eggs you buy',
    (choice: Choice) =>
      mutation.mutateAsync({ data: { region: choice === 'unset' ? null : choice } }),
    undefined,
    { stored, updatedAt: query.dataUpdatedAt, refetch: query.refetch },
  );
  const current = save.wanted !== null ? save.wanted.value : stored;
  return (
    <SettingsRow
      headingId="kitchen-region-heading"
      name="Eggs you buy"
      choices
      line={
        <p className="muted">
          Shows a recipe&rsquo;s eggs as the size you buy, in Metric or Imperial, when a whole
          number is within 5 %. Display only.
        </p>
      }
      control={
        <>
          {query.isError && <LoadError what="the setting" inline />}
          {current !== undefined && (
            <fieldset>
              <legend className="sr-only">Eggs you buy</legend>
              {CHOICES.map((choice) => (
                <label key={choice.value} className="settings-choice">
                  <input
                    type="radio"
                    name="kitchen-region"
                    value={choice.value}
                    checked={current === choice.value}
                    onChange={() => save.choose(choice.value)}
                  />{' '}
                  {choice.label} <span className="muted">{choice.hint}</span>
                </label>
              ))}
            </fieldset>
          )}
          {/* Always mounted: a live region added together with its text is often not announced. */}
          <p role="status" className="live-status">
            {save.saving ? 'Saving…' : ''}
          </p>
          {save.failed && (
            <p role="alert" className="notice notice-error">
              {checkServer('Could not save the kitchen region')}
            </p>
          )}
        </>
      }
    />
  );
}

/** Whether a model reading an import translates it into English (#294); on by default. */
function TranslateImports() {
  const queryClient = useQueryClient();
  const query = useGetTranslateImportsSetting();
  const mutation = usePutTranslateImportsSetting({
    mutation: {
      // An import's review reads the setting afresh when it opens: nothing else to refresh.
      onSuccess: (saved) =>
        queryClient.setQueryData(getGetTranslateImportsSettingQueryKey(), saved),
    },
  });
  const save = useQueuedSave(
    'Translating imports',
    (on: boolean) => mutation.mutateAsync({ data: { on } }),
    undefined,
    { stored: query.data?.on, updatedAt: query.dataUpdatedAt, refetch: query.refetch },
  );
  const on = save.wanted !== null ? save.wanted.value : query.data?.on;
  return (
    <SettingsRow
      headingId="translate-heading"
      name="Translating imports"
      choices
      line={
        <p className="muted">
          A model writes imported recipes in English, keeping amounts and units. Recipe data on a
          page, pasted text and exports are never translated.
        </p>
      }
      control={
        <>
          {query.isError && <LoadError what="the setting" inline />}
          {on !== undefined && (
            <label className="settings-choice">
              <input
                type="checkbox"
                checked={on}
                onChange={(event) => save.choose(event.currentTarget.checked)}
              />{' '}
              Translate imported recipes into English
            </label>
          )}
          {/* Always mounted: a live region added together with its text is often not announced. */}
          <p role="status" className="live-status">
            {save.saving ? 'Saving…' : ''}
          </p>
          {save.failed && (
            <p role="alert" className="notice notice-error">
              {checkServer('Could not save the setting')}
            </p>
          )}
        </>
      }
    />
  );
}
