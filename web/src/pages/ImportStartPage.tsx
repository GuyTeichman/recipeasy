import { useQueryClient } from '@tanstack/react-query';
import { type FormEvent, useState } from 'react';
import { Link, useNavigate } from 'react-router';
import { LoadError } from '../api/LoadError';
import {
  createImportFromFile,
  createImportFromText,
  createImportFromUrl,
  getListImportsQueryKey,
} from '../api/generated/recipeasy';
import type {
  ImportJobOut,
  ImportSummaryOut,
  ImportSummaryOutSourceKind,
} from '../api/generated/recipeasy.schemas';
import { captureError } from '../import-review/capture';
import { withVariantsPath } from '../import-review/paths';
import { useWaitingImports } from '../import-review/useWaitingImports';

type Source = 'url' | 'file' | 'text';

const SOURCES: [Source, string][] = [
  ['url', 'Web page'],
  ['file', 'PDF or photo'],
  ['text', 'Typed text'],
];

const KIND_LABELS: Record<ImportSummaryOutSourceKind, string> = {
  url: 'Web page',
  file: 'File',
  text: 'Typed text',
};

/** /imports: start an import from a web page, a file or typed text, and list those waiting for review. */
export function ImportStartPage() {
  const imports = useWaitingImports();
  return (
    <>
      <h1>Import a recipe</h1>
      <p className="muted">Nothing is saved until you have reviewed it beside the original.</p>
      <StartImport />
      <section className="import-list" aria-labelledby="waiting-heading">
        <h2 id="waiting-heading">Waiting for review</h2>
        {imports.isPending ? (
          <p role="status">Loading imports…</p>
        ) : imports.isError ? (
          <LoadError what="the imports" />
        ) : imports.data.length === 0 ? (
          <p className="muted">None: every import has been saved or discarded.</p>
        ) : (
          <ul>
            {nested(imports.data).map(({ job, variants }) => (
              <li key={job.id}>
                <WaitingImport job={job} to={`/imports/${job.id}`} />
                {variants.length > 0 && (
                  <>
                    <p className="muted small">
                      {variants.length === 1
                        ? 'With 1 variant, saved together:'
                        : `With ${variants.length} variants, saved together:`}
                    </p>
                    <ul>
                      {variants.map((variant) => (
                        <li key={variant.id}>
                          <WaitingImport job={variant} to={withVariantsPath(job.id, variant.id)} />
                        </li>
                      ))}
                    </ul>
                  </>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>
    </>
  );
}

/** Each import with the variants found with it under it (#378); one whose base is not listed stands alone. */
function nested(imports: readonly ImportSummaryOut[]) {
  const ids = new Set(imports.map((job) => job.id));
  const alone = (job: ImportSummaryOut) =>
    job.variant_of_import === null || !ids.has(job.variant_of_import);
  const bases = new Set(imports.filter(alone).map((job) => job.id));
  return imports
    .filter((job) => alone(job) || !bases.has(job.variant_of_import!))
    .map((job) => ({
      job,
      variants: bases.has(job.id)
        ? imports.filter((other) => other.variant_of_import === job.id && other.id !== job.id)
        : [],
    }));
}

function WaitingImport({ job, to }: { job: ImportSummaryOut; to: string }) {
  return (
    <>
      <Link to={to} dir="auto">
        {job.title ?? 'Untitled import'}
      </Link>
      <span className="muted">
        {' '}
        · {KIND_LABELS[job.source_kind]} · {job.created_at.slice(0, 10)}
      </span>
      {job.duplicates > 0 && (
        <span className="flag">
          {job.duplicates === 1
            ? 'Also imported once more'
            : `Also imported ${job.duplicates} more times`}
        </span>
      )}
    </>
  );
}

/** The capture form: one source at a time; a refused capture says why on its input. */
function StartImport() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [source, setSource] = useState<Source>('url');
  const [url, setUrl] = useState('');
  const [file, setFile] = useState<File | null>(null);
  const [text, setText] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const missing =
    source === 'url' && url.trim() === ''
      ? 'Enter the address of the page.'
      : source === 'file' && file === null
        ? 'Choose a PDF or a photo.'
        : source === 'text' && text.trim() === ''
          ? 'Type or paste the recipe.'
          : null;

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (missing !== null) {
      setError(missing);
      return;
    }
    setBusy(true);
    setError(null);
    try {
      let job: ImportJobOut;
      if (source === 'url') job = await createImportFromUrl({ url: url.trim() });
      else if (source === 'file' && file !== null) job = await createImportFromFile({ file });
      else job = await createImportFromText({ text });
      await queryClient.invalidateQueries({ queryKey: getListImportsQueryKey() });
      navigate(`/imports/${job.id}`);
    } catch (failure) {
      setError(captureError(failure));
      setBusy(false);
    }
  };

  const invalid = error !== null || undefined;
  const describedBy = error !== null ? 'capture-error' : undefined;
  return (
    <form className="recipe-form import-start" noValidate onSubmit={submit}>
      <section className="form-section" aria-labelledby="start-heading">
        <h2 id="start-heading">Import from</h2>
        <fieldset className="region-picker">
          <legend className="sr-only">Import from</legend>
          <div className="segmented">
            {SOURCES.map(([value, label]) => (
              <label key={value}>
                <input
                  type="radio"
                  name="source"
                  value={value}
                  checked={source === value}
                  onChange={() => {
                    setSource(value);
                    setError(null);
                  }}
                />
                {label}
              </label>
            ))}
          </div>
        </fieldset>
        {source === 'url' && (
          <div className="field">
            <label htmlFor="import-url">Address of the page</label>
            <input
              id="import-url"
              type="text"
              inputMode="url"
              autoComplete="off"
              placeholder="https://"
              value={url}
              aria-invalid={invalid}
              aria-describedby={[describedBy, 'import-url-hint'].filter(Boolean).join(' ')}
              onChange={(event) => {
                setUrl(event.target.value);
                setError(null);
              }}
            />
            <p id="import-url-hint" className="muted small">
              Only the page itself is fetched, never what it links to.
            </p>
          </div>
        )}
        {source === 'file' && (
          <div className="field">
            <label htmlFor="import-file">PDF or photo</label>
            <input
              id="import-file"
              type="file"
              accept="application/pdf,image/jpeg,image/png,image/webp"
              aria-invalid={invalid}
              aria-describedby={describedBy}
              onChange={(event) => {
                setFile(event.target.files?.[0] ?? null);
                setError(null);
              }}
            />
          </div>
        )}
        {source === 'text' && (
          <div className="field">
            <label htmlFor="import-text">The recipe</label>
            <textarea
              id="import-text"
              dir="auto"
              rows={10}
              value={text}
              aria-invalid={invalid}
              aria-describedby={describedBy}
              onChange={(event) => {
                setText(event.target.value);
                setError(null);
              }}
            />
          </div>
        )}
        {error !== null && (
          <p id="capture-error" role="alert" className="field-error">
            {error}
          </p>
        )}
        <div className="form-actions">
          <button type="submit" className="button primary" disabled={busy}>
            {busy ? 'Importing…' : 'Import'}
          </button>
        </div>
      </section>
    </form>
  );
}
