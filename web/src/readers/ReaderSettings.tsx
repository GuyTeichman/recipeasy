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
import { SettingsRow } from '../pages/SettingsParts';
import { useQueuedSave } from '../pages/useQueuedSave';
import { ReaderChoice } from './ReaderChoice';
import { useReaders } from './readers';

/**
 * The default reader, the two models on this PC, and what Claude cost this month (#45, #442). How
 * the server sets them up is in `ReaderServerDetails`, folded away (#389).
 */
export function ReaderSettings() {
  const readers = useReaders();
  const usage = useGetModelUsage();
  const month = usage.data ? monthText(usage.data) : '';
  const off = readers.data?.readers.length === 0;
  return (
    <SettingsRow
      headingId="model-heading"
      name="Reading imports with a model"
      line={
        <>
          {readers.isPending && <p role="status">Loading…</p>}
          {off && (
            <p>
              Off: imports are drafted by rules only. Whoever runs the server can have a model read
              them.
            </p>
          )}
          {month !== '' && <p>Claude {month}</p>}
        </>
      }
    >
      {readers.isError && <LoadError what="it" inline />}
      {readers.data && !off && <Choices found={readers.data} />}
    </SettingsRow>
  );
}

/** For the server's fold: where the model readers are set up, and Claude's credentials. */
export function ReaderServerDetails() {
  const readers = useReaders();
  const claude = readers.data?.readers.some((reader) => !reader.local) ?? false;
  const local = readers.data?.readers.find((reader) => reader.local);
  return (
    <>
      <p>
        <strong>Reading imports with a model.</strong> A model reads imports once{' '}
        <code>RECIPEASY_EXTRACT_PROVIDER</code> is set on the server. Claude&rsquo;s model, its caps
        and time limits are set there too; see <code>docs/model-extraction.md</code>.
      </p>
      {claude && (
        <p>
          <strong>Claude&rsquo;s credentials.</strong> Sign in on the server with{' '}
          <code>ant auth login</code> (it lasts about 8 hours), or set{' '}
          <code>RECIPEASY_ANTHROPIC_API_KEY</code> in its <code>.env</code> file.
        </p>
      )}
      {local && (
        <p>
          <strong>Models on this PC.</strong> One that is not there is installed with{' '}
          <code>ollama pull</code> and its name, for example <code>ollama pull {local.model}</code>.
        </p>
      )}
    </>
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
  const mutation = usePutReaders({ mutation: { onSuccess: show } });
  // Only what the cook changed: the rest may have been changed elsewhere since this page read it.
  // A change made while one saves is merged into the next one sent (#477).
  const save = useQueuedSave(
    'Reading imports with a model',
    (change: ReadersIn) => mutation.mutateAsync({ data: change }),
    (earlier, later) => ({ ...earlier, ...later }),
  );
  const wanted = save.wanted?.value ?? {};
  const [first] = found.readers;
  const local = found.readers.find((reader) => reader.local);
  if (first === undefined || local === undefined) return null;
  // Shown at once while it saves, as the server will have it.
  const now = {
    image_model: wanted.image_model ?? local.model,
    text_model: wanted.text_model ?? local.text_model ?? local.model,
  };
  // One model for both stays so when it is changed: Ollama then loads it once.
  const same = now.text_model === now.image_model;
  const put = save.choose;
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
  const reason = save.failed ? apiError(save.error).reason : null;
  return (
    <>
      <p className="muted">
        Imports are read by rules, with no model, until you ask for one on the import. The model
        chosen here is offered first then, and suggests tags. Claude: sent to Anthropic, costs
        money. This PC: free and private, slower, misreads more; check amounts.
      </p>
      <ReaderChoice
        legend="When you ask for a model, use"
        readers={ordered}
        chosen={wanted.reader ?? first.provider}
        onChoose={(reader) => put({ reader })}
      />
      <ModelSelect
        label="On this PC, pictures and scans are read by"
        model={now.image_model}
        installed={found.installed}
        onChange={(image_model) =>
          put(same ? { image_model, text_model: image_model } : { image_model })
        }
      />
      <ModelSelect
        label="On this PC, text is read and translated by"
        model={now.text_model}
        sameAs={now.image_model}
        installed={found.installed}
        onChange={(text_model) => put({ text_model })}
      />
      <p className="muted">
        The first must see pictures; one model for both loads once.
        {found.installed?.some((each) => each.size_gb !== null) &&
          ' Its size is the least memory it needs; past the graphics card’s, it runs slower.'}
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
      {/* Always mounted: a live region added together with its text is often not announced. */}
      <p role="status" className="live-status">
        {save.saving ? 'Saving…' : ''}
      </p>
      {save.failed && (
        <p role="alert" className="notice notice-error">
          {reason !== null ? sentence(reason) : checkServer('Could not save the choice')}
        </p>
      )}
      {checkFailed && (
        <p role="alert" className="notice notice-error">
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
  onChange,
}: {
  label: string;
  model: string;
  /** The model chosen for the other work, offered first as the same one for both. */
  sameAs?: string;
  installed: readonly InstalledModelOut[] | null;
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
        disabled={installed === null}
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
