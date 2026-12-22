import { useQueryClient } from '@tanstack/react-query';
import { type ChangeEvent, useId, useRef, useState } from 'react';
import {
  getExportLibraryUrl,
  getGetKitchenRegionSettingQueryKey,
  getGetTranslateImportsSettingQueryKey,
  importLibrary,
  useGetKitchenRegionSetting,
  useGetModelUsage,
  useGetTranslateImportsSetting,
  useListRecipes,
  usePutKitchenRegionSetting,
  usePutTranslateImportsSetting,
} from '../api/generated/recipeasy';
import type {
  ImportCountsOut,
  KitchenRegionSettingRegion,
} from '../api/generated/recipeasy.schemas';
import { AccountSettings } from '../auth/AccountSettings';
import { useCanWrite, useSession } from '../auth/session';
import { BackupSettings } from '../backup/BackupSettings';
import { usageText } from '../import-review/extract';
import { EditLink } from '../offline/OfflineParts';
import { REGION_LABELS } from '../recipe/format';

type Choice = NonNullable<KitchenRegionSettingRegion> | 'unset';

const CHOICES: { value: Choice; label: string; hint: string }[] = [
  { value: 'unset', label: 'Not set', hint: 'Eggs are shown as each recipe gives them.' },
  { value: 'us', label: REGION_LABELS.us, hint: 'A large egg is about 50 g out of the shell.' },
  { value: 'eu', label: REGION_LABELS.eu, hint: 'A large egg is about 60 g, a medium one 51 g.' },
];

/** App-wide settings: the kitchen region (the eggs the cook buys), export and import, and backups. */
export function SettingsPage() {
  // A reader (#47) sees their account only: the rest changes the library, or exports it.
  const owner = useCanWrite();
  return (
    <>
      <h1>Settings</h1>
      <AccountSettings />
      {owner && <OwnerSettings />}
    </>
  );
}

function OwnerSettings() {
  // With no accounts yet, the first owner is made on the server's terminal (deploy.md), never here.
  const { authRequired } = useSession();
  return (
    <>
      {authRequired && (
        <section aria-labelledby="accounts-heading" className="settings-section">
          <h2 id="accounts-heading">Accounts</h2>
          <p className="muted">
            Who can sign in, and whether they can change things: add accounts, reset a forgotten
            password, sign someone out everywhere.
          </p>
          <p>
            <EditLink to="/users" className="button-link">
              Manage accounts
            </EditLink>
          </p>
        </section>
      )}
      <KitchenRegion />
      <section aria-labelledby="catalogue-heading" className="settings-section">
        <h2 id="catalogue-heading">Categories and tags</h2>
        <p className="muted">
          Rename, move, merge or delete ingredient categories and recipe tags.
        </p>
        <p>
          <EditLink to="/categories-and-tags" className="button-link">
            Manage categories and tags
          </EditLink>
        </p>
      </section>
      <ModelUsage />
      <TranslateImports />
      <ExportImport />
      <BackupSettings />
    </>
  );
}

/** Which model reads imports, and the cloud's spend this month against its cap (#45). */
function ModelUsage() {
  const usage = useGetModelUsage();
  return (
    <section aria-labelledby="model-heading" className="settings-section">
      <h2 id="model-heading">Reading imports with a model</h2>
      {usage.isPending && <p role="status">Loading…</p>}
      {usage.isError && (
        <p role="alert" className="inline-error">
          Could not load it. Check that the server is running, then reload.
        </p>
      )}
      {usage.data && <p>{usageText(usage.data)}</p>}
      <p className="muted">
        The model and its caps are set on the server; see docs/model-extraction.md.
      </p>
    </section>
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
      setError(importErrorText(failure));
    } finally {
      setBusy(false);
    }
  };

  const empty = recipes.data !== undefined && recipes.data.length === 0;
  return (
    <section aria-labelledby="export-heading" className="settings-section">
      <h2 id="export-heading" ref={headingRef} tabIndex={-1}>
        Export and import
      </h2>
      <p className="muted">
        Everything in one zip: recipes, variants, ingredients, tags, settings and photos, with a
        page per recipe you can read without the app. It holds your own recipes, so keep it private.
      </p>
      <p>
        <a href={getExportLibraryUrl()} download className="button-link">
          Export everything
        </a>
      </p>
      {empty && done === null && (
        <>
          <p className="muted">
            To move your recipes here from another Recipeasy, import its export. This works only
            while this app has no recipes; its ingredients and settings are replaced by the
            export's.
          </p>
          <input
            id={inputId}
            type="file"
            className="sr-only file-input"
            accept=".zip,application/zip"
            disabled={busy}
            onChange={pick}
          />
          <label htmlFor={inputId} className="button-link">
            Import an export…
          </label>
        </>
      )}
      {/* Always mounted: a live region added together with its text is often not announced. */}
      <p role="status" className="live-status">
        {busy
          ? 'Importing… a large library takes a while.'
          : done !== null
            ? `Imported ${plural(done.recipes, 'recipe')}, ${plural(done.variants, 'variant')}, ` +
              `${plural(done.ingredients, 'ingredient')}, ${plural(done.tags, 'tag')} and ` +
              `${plural(done.photos, 'photo')}.`
            : ''}
      </p>
      {error !== null && (
        <p role="alert" className="inline-error">
          {error}
        </p>
      )}
    </section>
  );
}

function plural(count: number, noun: string): string {
  return `${count} ${noun}${count === 1 ? '' : 's'}`;
}

/** Why an import was refused, in the server's words: they name the place in the file that is wrong. */
function importErrorText(error: unknown): string {
  const { status, info } = (error ?? {}) as { status?: number; info?: { detail?: unknown } };
  const detail = info?.detail;
  const message =
    typeof detail === 'string'
      ? detail
      : Array.isArray(detail) && typeof detail[0]?.msg === 'string'
        ? (detail[0].msg as string)
        : null;
  if (message !== null && message.trim() !== '') {
    return `Could not import: ${message.trim().replace(/\.$/, '')}.`;
  }
  if (status === 413) return 'Could not import: the file is too large.';
  if (status === undefined)
    return 'Could not import. Check that the server is running, then try again.';
  return 'Could not import. Try again.';
}

function KitchenRegion() {
  const queryClient = useQueryClient();
  const query = useGetKitchenRegionSetting();
  const mutation = usePutKitchenRegionSetting({
    mutation: {
      onSuccess: (saved) => {
        queryClient.setQueryData(getGetKitchenRegionSettingQueryKey(), saved);
        // Every recipe view reads the setting, so none of them is current any more.
        return queryClient.invalidateQueries();
      },
    },
  });
  const current: Choice | undefined = query.data && (query.data.region ?? 'unset');
  return (
    <section aria-labelledby="kitchen-region-heading" className="settings-section">
      <h2 id="kitchen-region-heading">Kitchen region</h2>
      <p className="muted">
        The eggs you buy. In Metric or Imperial, a recipe's eggs are then shown as your own when a
        whole number of them is within 5 % of what it needs: “≈ 3 medium Egg (150 g)”. Tap the
        amount to see what the recipe says. Nothing stored changes.
      </p>
      {query.isError && (
        <p role="alert" className="inline-error">
          Could not load the setting. Check that the server is running, then reload.
        </p>
      )}
      {current !== undefined && (
        <fieldset disabled={mutation.isPending}>
          <legend className="sr-only">Kitchen region</legend>
          {CHOICES.map((choice) => (
            <label key={choice.value} className="settings-choice">
              <input
                type="radio"
                name="kitchen-region"
                value={choice.value}
                checked={current === choice.value}
                onChange={() =>
                  mutation.mutate({
                    data: { region: choice.value === 'unset' ? null : choice.value },
                  })
                }
              />{' '}
              {choice.label} <span className="muted">{choice.hint}</span>
            </label>
          ))}
        </fieldset>
      )}
      {mutation.isError && (
        <p role="alert" className="inline-error">
          Could not save the kitchen region. Check that the server is running, then try again.
        </p>
      )}
    </section>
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
  return (
    <section aria-labelledby="translate-heading" className="settings-section">
      <h2 id="translate-heading">Translating imports</h2>
      <p className="muted">
        A model reading a photo, PDF or page writes the recipe in English, keeping its amounts and
        units, and the review says what language it came from. A page read from its recipe data,
        pasted text and an export you import are never translated.
      </p>
      {query.isError && (
        <p role="alert" className="inline-error">
          Could not load the setting. Check that the server is running, then reload.
        </p>
      )}
      {query.data && (
        <label className="settings-choice">
          <input
            type="checkbox"
            checked={query.data.on}
            disabled={mutation.isPending}
            onChange={(event) => mutation.mutate({ data: { on: event.currentTarget.checked } })}
          />{' '}
          Translate imported recipes into English
        </label>
      )}
      {mutation.isError && (
        <p role="alert" className="inline-error">
          Could not save the setting. Check that the server is running, then try again.
        </p>
      )}
    </section>
  );
}
