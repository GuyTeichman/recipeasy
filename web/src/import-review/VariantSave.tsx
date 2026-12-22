import { keepPreviousData, useQueries, useQuery, useQueryClient } from '@tanstack/react-query';
import { useId, useState } from 'react';
import { Link } from 'react-router';
import {
  getGetImportQueryKey,
  getGetImportQueryOptions,
  proposeImportVariant,
  saveImportAsVariant,
  saveImportWithBase,
  saveImportWithVariations,
} from '../api/generated/recipeasy';
import type {
  Draft,
  ImportJobOut,
  RecipeSummaryOut,
  VariantProposalIn,
  VariantProposalOut,
} from '../api/generated/recipeasy.schemas';
import { sentence } from '../recipe-form/draft';
import { notKeptText } from './stepPhotos';
import {
  AS_PROPOSED,
  type BatchItem,
  batchBody,
  batchCheck,
  NO_PAIRS,
  notExpressedText,
  PAIR_NONE,
  type Pairs,
  pairChoices,
  pairsBody,
  problemText,
  type ProposalRow,
  proposalRows,
  singleSave,
  type Variation,
  withPair,
} from './variantProposal';

/**
 * Saving an import as a variant (#290), on its review page: one variation on a base the cook picks,
 * or a base with the variations read beside it, all at once. The server proposes each patch (#275);
 * this shows it, takes the cook's fixes to its pairings, and saves what was shown.
 */

const proposalKey = (jobId: string, version: string, body: VariantProposalIn) => [
  'variant-proposal',
  jobId,
  version,
  body,
];

/** Why a save or a proposal was refused, in a sentence; `place` names a variation by its index. */
function failureText(error: unknown, place: (index: number) => string = () => ''): string {
  const detail = (error as { info?: { detail?: unknown } }).info?.detail;
  if (typeof detail === 'string') return sentence(detail);
  if (Array.isArray(detail)) {
    const first = detail[0] as { msg?: unknown; loc?: unknown } | undefined;
    const loc = Array.isArray(first?.loc) ? (first.loc as unknown[]) : [];
    const at = loc.indexOf('variations');
    const where =
      at >= 0 && typeof loc[at + 1] === 'number'
        ? place(loc[at + 1] as number)
        : loc.includes('base_import')
          ? 'The base: '
          : '';
    if (typeof first?.msg === 'string') return `${where}${sentence(first.msg)}`;
  }
  return 'Not saved. Check that the server is running, then try again.';
}

/** The proposal: each ingredient and step with what it was, what it becomes, and a way to re-pair it. */
export function ProposalView({
  proposal,
  draft,
  names,
  recipeTitles,
  pairs,
  onPair,
}: {
  proposal: VariantProposalOut;
  draft: Draft;
  names: ReadonlyMap<string, string>;
  recipeTitles: ReadonlyMap<string, string>;
  pairs: Pairs;
  onPair: (kind: 'line' | 'step', draftIndex: number, choice: string) => void;
}) {
  const rows = proposalRows(proposal, draft, names, recipeTitles);
  const guesses = [...rows.lines, ...rows.steps].filter((row) => row.guess).length;
  return (
    <div className="proposal">
      <p className="muted small">
        Against {proposal.base.title}
        {proposal.base.kind === 'import' ? ' (still in review)' : ''}.{' '}
        {proposal.draft_holds === 'changes_only'
          ? 'The page lists only what changes: anything it leaves out is kept from the base.'
          : 'The page lists the whole recipe: anything it leaves out is removed.'}
        {guesses > 0 &&
          ` ${guesses === 1 ? 'One pairing is a guess' : `${guesses} pairings are guesses`}: check ${guesses === 1 ? 'it' : 'them'}.`}
      </p>
      <h4>Ingredients</h4>
      <ProposalList
        rows={rows.lines}
        kind="line"
        proposal={proposal}
        pairs={pairs}
        onPair={onPair}
      />
      <h4>Method</h4>
      <ProposalList
        rows={rows.steps}
        kind="step"
        proposal={proposal}
        pairs={pairs}
        onPair={onPair}
      />
    </div>
  );
}

function ProposalList({
  rows,
  kind,
  proposal,
  pairs,
  onPair,
}: {
  rows: ProposalRow[];
  kind: 'line' | 'step';
  proposal: VariantProposalOut;
  pairs: Pairs;
  onPair: (kind: 'line' | 'step', draftIndex: number, choice: string) => void;
}) {
  const id = useId();
  if (rows.length === 0) return <p className="muted small">None.</p>;
  const chosen = kind === 'line' ? pairs.lines : pairs.steps;
  const choices = pairChoices(proposal, kind);
  const what = kind === 'line' ? 'ingredient' : 'step';
  return (
    <ul className="proposal-rows">
      {rows.map((row) => {
        const picked = row.draftIndex !== null ? chosen.get(row.draftIndex) : undefined;
        const value = picked === undefined ? AS_PROPOSED : picked === null ? PAIR_NONE : picked;
        const selectId = `${id}-${row.key}`;
        return (
          <li key={row.key} className={`proposal-row change-${row.status}`}>
            <span className="row-head">
              <span className="change-label">{row.label}</span>
              {row.guess && (
                <span className="guess">
                  {row.status === 'added' ? ' · where it goes is a guess' : ' · a guess: check it'}
                </span>
              )}
              {row.byCook && <span className="muted"> · paired by you</span>}
            </span>
            {row.before !== null && row.after !== null && row.before !== row.after ? (
              <>
                <span className="was">
                  <span className="sr-only">Was: </span>
                  {row.before}
                </span>
                <span className="now">
                  <span className="sr-only">Now: </span>
                  {row.after}
                </span>
              </>
            ) : (
              <span className={row.status === 'removed' ? 'was' : 'now'}>
                {row.after ?? row.before}
              </span>
            )}
            {row.draftIndex !== null && (
              <details className="fix-pairing" open={row.guess || undefined}>
                <summary>{row.guess ? 'Pair it yourself' : 'Wrong pairing?'}</summary>
                <label htmlFor={selectId}>In the base, this {what} is</label>
                <select
                  id={selectId}
                  value={value}
                  onChange={(event) => onPair(kind, row.draftIndex!, event.target.value)}
                >
                  {choices.map((choice) => (
                    <option key={choice.value} value={choice.value}>
                      {choice.label}
                    </option>
                  ))}
                </select>
              </details>
            )}
          </li>
        );
      })}
    </ul>
  );
}

/**
 * What the variant will not hold, said plainly: the problems the proposal leaves out, and the
 * fields a variant cannot store. With problems, the cook ticks that they have read them to save.
 */
export function LeftOut({
  proposal,
  draft,
  acknowledged,
  onAcknowledge,
}: {
  proposal: VariantProposalOut;
  draft: Draft;
  acknowledged: boolean;
  onAcknowledge: (acknowledged: boolean) => void;
}) {
  const notExpressed = notExpressedText(proposal.not_expressed);
  if (proposal.problems.length === 0 && notExpressed === null) return null;
  return (
    <div className="left-out" role="note">
      {proposal.problems.length > 0 && (
        <>
          <p>
            <strong>Not in the variant as proposed.</strong> Fix these in the review and save
            progress to have them proposed again, or save without them:
          </p>
          <ul>
            {proposal.problems.map((problem, i) => (
              <li key={i}>{problemText(problem, draft)}</li>
            ))}
          </ul>
          <label className="acknowledge">
            <input
              type="checkbox"
              checked={acknowledged}
              onChange={(event) => onAcknowledge(event.target.checked)}
            />
            I have checked these: save the variant without them
          </label>
        </>
      )}
      {notExpressed !== null && <p>{notExpressed}</p>}
    </div>
  );
}

/**
 * "Save as a variant", for one draft: open at once for a draft read beside its base, folded away
 * for any other. The base is the one it was read beside (or the recipe that was saved as), or a
 * saved recipe the cook picks.
 */
export function SaveAsVariant({
  job,
  unsaved,
  names,
  recipeTitles,
  recipes,
  onSaved,
}: {
  job: ImportJobOut;
  unsaved: boolean;
  names: ReadonlyMap<string, string>;
  recipeTitles: ReadonlyMap<string, string>;
  recipes: readonly RecipeSummaryOut[];
  onSaved: (recipeId: string) => void;
}) {
  const draft = job.draft;
  const linked = draft?.variant_of_import ?? null;
  const id = useId();
  // 'linked' for the base it was read beside; else a saved recipe's id; '' for none picked yet.
  const [base, setBase] = useState(linked !== null ? 'linked' : '');
  const [pairs, setPairs] = useState<Pairs>(NO_PAIRS);
  const [name, setName] = useState<string | null>(null);
  const [acknowledged, setAcknowledged] = useState(false);
  const [saving, setSaving] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);
  const queryClient = useQueryClient();
  const body: VariantProposalIn = {
    ...(base === 'linked' ? {} : { base_recipe_id: base }),
    ...pairsBody(pairs),
  };
  const proposal = useQuery({
    queryKey: proposalKey(job.id, job.updated_at, body),
    queryFn: ({ signal }) => proposeImportVariant(job.id, body, { signal }),
    enabled: draft !== null && base !== '',
    retry: false,
    staleTime: 0,
    // A re-pairing keeps the proposal on screen while the new one comes.
    placeholderData: keepPreviousData,
  });
  if (draft === null) return null;
  const sorted = [...recipes].sort((a, b) => a.title.localeCompare(b.title));
  const shownName = name ?? proposal.data?.name ?? '';
  const notKept = notKeptText(job.step_photos);
  const problems = proposal.data !== undefined && proposal.data.problems.length > 0;
  const save = async () => {
    if (proposal.data === undefined) return;
    setSaving(true);
    setFailure(null);
    try {
      const plan = singleSave(proposal.data, shownName);
      const recipeId =
        plan.kind === 'with-base'
          ? (await saveImportWithBase(job.id, plan.body)).recipe.id
          : (await saveImportAsVariant(job.id, plan.body), plan.body.base_recipe_id);
      onSaved(recipeId);
    } catch (error) {
      setFailure(failureText(error));
      setSaving(false);
      // Saved meanwhile elsewhere: the page shows that.
      if ((error as { status?: number }).status === 409) {
        void queryClient.invalidateQueries({ queryKey: getGetImportQueryKey(job.id) });
      }
    }
  };
  const blocked =
    unsaved ||
    proposal.data === undefined ||
    proposal.isFetching ||
    proposal.isPlaceholderData ||
    shownName.trim() === '' ||
    (problems && !acknowledged);
  return (
    <details className="variant-save" open={linked !== null || undefined}>
      <summary>Save as a variant</summary>
      <fieldset className="variant-base">
        <legend>Its base recipe</legend>
        {linked !== null && (
          <label className="radio">
            <input
              type="radio"
              name={`${id}-base`}
              checked={base === 'linked'}
              onChange={() => {
                setBase('linked');
                setPairs(NO_PAIRS);
              }}
            />
            The recipe it was read beside
          </label>
        )}
        <label className="radio">
          <input
            type="radio"
            name={`${id}-base`}
            checked={base !== 'linked'}
            onChange={() => {
              setBase('');
              setPairs(NO_PAIRS);
            }}
          />
          A saved recipe
        </label>
        {base !== 'linked' && (
          <>
            <label htmlFor={`${id}-recipe`} className="sr-only">
              Saved recipe to be its base
            </label>
            <select
              id={`${id}-recipe`}
              value={base}
              onChange={(event) => {
                setBase(event.target.value);
                setPairs(NO_PAIRS);
              }}
            >
              <option value="">Pick a recipe…</option>
              {sorted.map((recipe) => (
                <option key={recipe.id} value={recipe.id}>
                  {recipe.title}
                </option>
              ))}
            </select>
          </>
        )}
      </fieldset>
      {proposal.isError && (
        <p role="alert" className="inline-error">
          Could not work out its changes: {failureText(proposal.error)}
        </p>
      )}
      {proposal.isFetching && base !== '' && <p role="status">Working out its changes…</p>}
      {proposal.data !== undefined && (
        <>
          <ProposalView
            proposal={proposal.data}
            draft={draft}
            names={names}
            recipeTitles={recipeTitles}
            pairs={pairs}
            onPair={(kind, index, choice) => setPairs((was) => withPair(was, kind, index, choice))}
          />
          <LeftOut
            proposal={proposal.data}
            draft={draft}
            acknowledged={acknowledged}
            onAcknowledge={setAcknowledged}
          />
          <div className="field">
            <label htmlFor={`${id}-name`}>Variant name</label>
            <input
              id={`${id}-name`}
              type="text"
              value={shownName}
              onChange={(event) => setName(event.target.value)}
            />
          </div>
          {proposal.data.base.kind === 'import' && (
            <p className="field-hint">
              Saves {proposal.data.base.title} as a recipe too, from its draft as last saved there,
              with this as its variant.{' '}
              <Link to={`/imports/${proposal.data.base.import_id}`}>Open its review</Link>
            </p>
          )}
          {notKept && <p className="field-hint">{notKept}</p>}
          {unsaved && (
            <p className="field-hint">
              Save progress first: the variant is made from this draft as last saved.
            </p>
          )}
          <button type="button" disabled={blocked || saving} onClick={() => void save()}>
            {saving
              ? 'Saving…'
              : proposal.data.base.kind === 'import'
                ? 'Save base and this variant'
                : 'Save as a variant'}
          </button>
          {failure && (
            <p role="alert" className="inline-error">
              {failure}
            </p>
          )}
        </>
      )}
    </details>
  );
}

/** Each variation's state on the base's page, by import id. */
interface ItemState {
  ticked: boolean;
  name: string | null;
  acknowledged: boolean;
  pairs: Pairs;
}

const FRESH: ItemState = { ticked: true, name: null, acknowledged: false, pairs: NO_PAIRS };

/**
 * "Save base + all variations", on the page of a base with variations read beside it: a checklist,
 * all ticked, each with its proposal against this draft. One request saves them all, or none.
 */
export function SaveWithVariations({
  job,
  variations,
  unsaved,
  names,
  recipeTitles,
  onSaved,
}: {
  job: ImportJobOut;
  variations: readonly Variation[];
  unsaved: boolean;
  names: ReadonlyMap<string, string>;
  recipeTitles: ReadonlyMap<string, string>;
  onSaved: (recipeId: string) => void;
}) {
  const [states, setStates] = useState<Readonly<Record<string, ItemState>>>({});
  const [saving, setSaving] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);
  const state = (id: string) => states[id] ?? FRESH;
  const update = (id: string, change: Partial<ItemState>) =>
    setStates((was) => ({ ...was, [id]: { ...(was[id] ?? FRESH), ...change } }));
  const proposals = useQueries({
    queries: variations.map((variation) => {
      const body: VariantProposalIn = {
        base_import_id: job.id,
        ...pairsBody(state(variation.id).pairs),
      };
      return {
        queryKey: proposalKey(variation.id, job.updated_at, body),
        queryFn: ({ signal }: { signal: AbortSignal }) =>
          proposeImportVariant(variation.id, body, { signal }),
        retry: false,
        staleTime: 0,
        placeholderData: keepPreviousData,
      };
    }),
  });
  // Each variation's draft, to show its lines by.
  const drafts = useQueries({
    queries: variations.map((variation) => getGetImportQueryOptions(variation.id)),
  });
  const items: BatchItem[] = variations.map((variation, i) => {
    const s = state(variation.id);
    const proposal = proposals[i]?.data ?? null;
    return {
      id: variation.id,
      title: variation.title,
      ticked: s.ticked,
      name: s.name ?? proposal?.name ?? variation.title,
      proposal: proposals[i]?.isFetching || proposals[i]?.isPlaceholderData ? null : proposal,
      failed: proposals[i]?.isError ?? false,
      acknowledged: s.acknowledged,
    };
  });
  const check = batchCheck(items);
  const all = check.count === variations.length;
  const save = async () => {
    setSaving(true);
    setFailure(null);
    const body = batchBody(items);
    try {
      const saved = await saveImportWithVariations(job.id, body);
      onSaved(saved.recipe.id);
    } catch (error) {
      const titles = body.variations.map(
        (v) => items.find((item) => item.id === v.import_id)?.title ?? '',
      );
      setFailure(
        `Nothing was saved. ${failureText(error, (index) => (titles[index] ? `${titles[index]}: ` : ''))}`,
      );
      setSaving(false);
    }
  };
  return (
    <section className="variant-save variations" aria-labelledby={`variations-${job.id}`}>
      <h2 id={`variations-${job.id}`}>Its variations</h2>
      <p>
        The page holds {variations.length === 1 ? 'a variation' : `${variations.length} variations`}{' '}
        of this recipe. Save this recipe with each one ticked as its variant, in one go:
      </p>
      <ul className="variation-checklist">
        {items.map((item, i) => {
          const s = state(item.id);
          const proposal = proposals[i]?.data;
          const draft = drafts[i]?.data?.draft ?? null;
          const note = check.notes[item.id];
          const notKept = item.ticked ? notKeptText(drafts[i]?.data?.step_photos) : null;
          return (
            <li key={item.id} className={note ? 'needs-cook' : undefined}>
              <label className="variation-tick">
                <input
                  type="checkbox"
                  checked={s.ticked}
                  onChange={(event) => update(item.id, { ticked: event.target.checked })}
                />
                {item.title}
              </label>
              <p className={note ? 'review-note' : 'muted small'}>
                {note ??
                  (proposal
                    ? summary(proposal)
                    : item.ticked
                      ? ''
                      : 'Not saved now: it stays in review.')}
              </p>
              {notKept && <p className="field-hint">{notKept}</p>}
              {proposal && draft && (
                <details open={(note !== undefined && proposal.problems.length > 0) || undefined}>
                  <summary>Its changes</summary>
                  <div className="field">
                    <label htmlFor={`name-${item.id}`}>Variant name</label>
                    <input
                      id={`name-${item.id}`}
                      type="text"
                      value={item.name}
                      onChange={(event) => update(item.id, { name: event.target.value })}
                    />
                  </div>
                  <ProposalView
                    proposal={proposal}
                    draft={draft}
                    names={names}
                    recipeTitles={recipeTitles}
                    pairs={s.pairs}
                    onPair={(kind, index, choice) =>
                      update(item.id, { pairs: withPair(s.pairs, kind, index, choice) })
                    }
                  />
                  <LeftOut
                    proposal={proposal}
                    draft={draft}
                    acknowledged={s.acknowledged}
                    onAcknowledge={(acknowledged) => update(item.id, { acknowledged })}
                  />
                  <p className="muted small">
                    <Link to={`/imports/${item.id}`}>Open its review</Link> to fix its draft.
                  </p>
                </details>
              )}
            </li>
          );
        })}
      </ul>
      {unsaved && (
        <p className="field-hint">
          Save progress first: this recipe is saved as its draft was last saved.
        </p>
      )}
      <button
        type="button"
        disabled={!check.ready || unsaved || saving}
        onClick={() => void save()}
      >
        {saving
          ? 'Saving…'
          : all
            ? 'Save base + all variations'
            : `Save base + ${check.count} ${check.count === 1 ? 'variation' : 'variations'}`}
      </button>
      {failure && (
        <p role="alert" className="inline-error">
          {failure}
        </p>
      )}
    </section>
  );
}

/** A proposal in a line: how many ingredients and steps it changes. */
function summary(proposal: VariantProposalOut): string {
  const changed = (rows: { change: string }[]) =>
    rows.filter((row) => row.change !== 'same' && row.change !== 'kept').length;
  const lines = changed(proposal.lines);
  const steps = changed(proposal.steps);
  const parts = [
    lines > 0 ? `${lines} ${lines === 1 ? 'ingredient' : 'ingredients'}` : null,
    steps > 0 ? `${steps} ${steps === 1 ? 'step' : 'steps'}` : null,
  ].filter(Boolean);
  const guesses = [...proposal.lines, ...proposal.steps].filter((row) => !row.certain).length;
  const what =
    parts.length === 0 ? 'Changes nothing it can save' : `Changes ${parts.join(' and ')}`;
  return guesses > 0
    ? `${what}; ${guesses} ${guesses === 1 ? 'guess' : 'guesses'} to check.`
    : `${what}.`;
}
