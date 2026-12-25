import { useQueryClient } from '@tanstack/react-query';
import { useId, useState } from 'react';
import { apiError, checkServer } from '../api/errors';
import {
  getListReadersQueryKey,
  listReaders,
  useGetModelUsage,
  usePutReaders,
} from '../api/generated/recipeasy';
import type { InstalledModelOut, ReadersIn, ReadersOut } from '../api/generated/recipeasy.schemas';
import { LoadError } from '../api/LoadError';
import { monthText } from '../import-review/extract';
import { sentence } from '../recipe-form/draft';
import { ReaderChoice } from './ReaderChoice';
import { useReaders } from './readers';

/** The default reader, the two models on this PC, and what Claude cost this month (#45, #442). */
export function ReaderSettings() {
  const readers = useReaders();
  const usage = useGetModelUsage();
  const month = usage.data ? monthText(usage.data) : '';
  return (
    <section aria-labelledby="model-heading" className="settings-section">
      <h2 id="model-heading">Reading imports with a model</h2>
      {readers.isPending && <p role="status">Loading…</p>}
      {readers.isError && <LoadError what="it" inline />}
      {readers.data &&
        (readers.data.readers.length === 0 ? (
          <p>
            Off: imports are drafted by rules only. Set RECIPEASY_EXTRACT_PROVIDER on the server to
            have a model read them.
          </p>
        ) : (
          <Choices found={readers.data} />
        ))}
      {month !== '' && <p>Claude {month}</p>}
      <p className="muted">
        Claude&rsquo;s model, its caps and time limits are set on the server; see
        docs/model-extraction.md.
      </p>
    </section>
  );
}

function Choices({ found }: { found: ReadersOut }) {
  const queryClient = useQueryClient();
  const [checking, setChecking] = useState(false);
  const [checkFailed, setCheckFailed] = useState(false);
  const show = (out: ReadersOut) => {
    queryClient.setQueryData(getListReadersQueryKey(), out);
    // An import and the month's figures name the default reader too.
    void queryClient.invalidateQueries({
      predicate: (query) => query.queryKey[0] !== getListReadersQueryKey()[0],
    });
  };
  const save = usePutReaders({ mutation: { onSuccess: show } });
  const [first] = found.readers;
  const local = found.readers.find((reader) => reader.local);
  if (first === undefined || local === undefined) return null;
  const now = {
    image_model: local.model,
    text_model: local.text_model ?? local.model,
  };
  // One model for both stays so when it is changed: Ollama then loads it once.
  const same = now.text_model === now.image_model;
  // Only what the cook changed: the rest may have been changed elsewhere since this page read it.
  const put = (change: ReadersIn) => save.mutate({ data: change });
  const check = async () => {
    setChecking(true);
    setCheckFailed(false);
    try {
      show(await listReaders({ fresh: true }));
    } catch {
      setCheckFailed(true);
    }
    setChecking(false);
  };
  // In a fixed order: the server lists the default first, and a choice must not make them jump.
  const ordered = found.readers.toSorted((a, b) => Number(a.local) - Number(b.local));
  const reason = save.isError ? apiError(save.error).reason : null;
  return (
    <>
      <p className="muted">
        The default for imports and for suggesting tags; you can pick the other one each time.
        Claude is Anthropic&rsquo;s: originals are sent there, and each reading costs money. A model
        on this PC is free and sends nothing, but takes minutes and misreads more, so check every
        amount.
      </p>
      <ReaderChoice
        legend="Read with"
        readers={ordered}
        chosen={first.provider}
        disabled={save.isPending}
        onChoose={(reader) => put({ reader })}
      />
      <ModelSelect
        label="On this PC, pictures and scans are read by"
        model={now.image_model}
        installed={found.installed}
        busy={save.isPending}
        onChange={(image_model) =>
          put(same ? { image_model, text_model: image_model } : { image_model })
        }
      />
      <ModelSelect
        label="On this PC, text is read and translated by"
        model={now.text_model}
        sameAs={now.image_model}
        installed={found.installed}
        busy={save.isPending}
        onChange={(text_model) => put({ text_model })}
      />
      <p className="muted">
        The first must be able to see pictures. One model for both is loaded only once.
        {found.installed?.some((each) => each.size_gb !== null) &&
          ' The size beside each, as Ollama gives it, is the least memory it needs: what does not fit on the graphics card goes to ordinary memory, and is slower.'}
      </p>
      <p>
        <button
          type="button"
          className="button-link"
          disabled={checking}
          onClick={() => void check()}
        >
          {checking ? 'Checking…' : 'Check again'}
        </button>
      </p>
      {save.isError && (
        <p role="alert" className="inline-error">
          {reason !== null ? sentence(reason) : checkServer('Could not save the choice')}
        </p>
      )}
      {checkFailed && (
        <p role="alert" className="inline-error">
          {checkServer('Could not check')}
        </p>
      )}
    </>
  );
}

/** One of the models Ollama has on this PC. The one in use stays listed, installed or not. */
function ModelSelect({
  label,
  model,
  sameAs,
  installed,
  busy,
  onChange,
}: {
  label: string;
  model: string;
  /** The model chosen for the other work, offered first as the same one for both. */
  sameAs?: string;
  installed: readonly InstalledModelOut[] | null;
  busy: boolean;
  onChange: (model: string) => void;
}) {
  const id = useId();
  const all = installed ?? [];
  const options = all.map((each) => each.name);
  const here = options.includes(model) || options.includes(`${model}:latest`);
  return (
    <p className="reader-model">
      <label htmlFor={id}>{label}</label>
      <select
        id={id}
        value={model}
        disabled={busy || installed === null}
        onChange={(event) => onChange(event.target.value)}
      >
        {sameAs !== undefined && <option value={sameAs}>The same model</option>}
        {!options.includes(model) && model !== sameAs && (
          <option value={model}>
            {model}
            {installed !== null && !here && ' (not on this PC)'}
          </option>
        )}
        {all
          .filter((each) => each.name !== sameAs)
          .map(({ name, size_gb }) => (
            <option key={name} value={name}>
              {name}
              {size_gb !== null && ` (${size_gb} GB)`}
            </option>
          ))}
      </select>
    </p>
  );
}
