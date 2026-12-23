import { keepPreviousData, useQueries, useQueryClient } from '@tanstack/react-query';
import { useId, useState } from 'react';
import { Link } from 'react-router';
import { apiError, checkServer } from '../api/errors';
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
  ProposalProblemOut,
  RecipeSummaryOut,
  VariantProposalIn,
  VariantProposalOut,
} from '../api/generated/recipeasy.schemas';
import { MAX_TITLE, sentence, titleProblem } from '../recipe-form/draft';
import { type Choices, FRESH, forgetChoices, updateChoices, useChoices } from './choices';
import { notKeptText } from './stepPhotos';
import {
  AS_PROPOSED,
  type BatchItem,
  batchBody,
  batchCheck,
  droppedText,
  guessesIn,
  NO_PAIRS,
  notExpressedText,
  PAIR_NONE,
  type Pairs,
  pairChoices,
  pairsBody,
  problemText,
  type ProposalRow,
  proposalRows,
  proposalSignature,
  readyText,
  restoredPairs,
  singleSave,
  type StoredPair,
  storedPairs,
  toDoText,
  type Variation,
  withPair,
} from './variantProposal';
import { isolated } from '../text';

/** The part of the page that saves the variants, for a link from the end of the form. */
export const VARIANT_SAVE_ID = 'variant-save';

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

/** A variation to propose: its draft, the base it is held against, and the cook's kept pairings. */
interface Asked {
  id: string;
  /** The version its draft or its base is at, so an edit asks again. */
  version: string;
  job: ImportJobOut | undefined;
  /** The base; null while none is picked. */
  against: Pick<VariantProposalIn, 'base_recipe_id' | 'base_import_id'> | null;
  stored: readonly StoredPair[];
}

const NOT_ASKED = {
  data: undefined,
  error: null,
  pairs: NO_PAIRS,
  working: false,
  /** The cook's pairings could not be looked up: the draft is missing, or not the one compared. */
  unread: false,
  /** How many of them no longer apply. */
  dropped: 0,
};

/**
 * Each variation's proposal with the cook's pairings. They are kept by what the lines are (#323), so
 * the proposal without them comes first, for the lines as they are now; with none kept, it is all.
 */
function useProposals(asked: readonly Asked[]) {
  const query = ({ id, version, against }: Asked, pairs: Pairs) => {
    const body: VariantProposalIn = { ...against, ...pairsBody(pairs) };
    return {
      queryKey: proposalKey(id, version, body),
      queryFn: ({ signal }: { signal: AbortSignal }) => proposeImportVariant(id, body, { signal }),
      enabled: against !== null,
      retry: false,
      staleTime: 0,
      // A re-pairing keeps the proposal on screen while the new one comes.
      placeholderData: keepPreviousData,
    };
  };
  const plain = useQueries({ queries: asked.map((item) => query(item, NO_PAIRS)) });
  const pairs = asked.map(({ job, stored }, i) => {
    const proposal = plain[i]?.isPlaceholderData ? undefined : plain[i]?.data;
    return stored.length > 0 && job?.draft && proposal?.draft_updated_at === job.updated_at
      ? restoredPairs(stored, job.draft, proposal)
      : NO_PAIRS;
  });
  const paired = useQueries({ queries: asked.map((item, i) => query(item, pairs[i]!)) });
  return asked.map((item, i) => {
    if (item.against === null) {
      return NOT_ASKED;
    }
    const [first, last] = [plain[i]!, paired[i]!];
    // Kept pairings are looked up in the draft the proposal was made from.
    const lookedUp =
      item.job?.draft != null && first.data?.draft_updated_at === item.job.updated_at;
    const applied = pairs[i]!.lines.size + pairs[i]!.steps.size;
    return {
      unread: item.stored.length > 0 && first.data !== undefined && !lookedUp,
      dropped: lookedUp ? item.stored.length - applied : 0,
      data: last.data,
      error: first.error ?? last.error,
      pairs: pairs[i]!,
      working:
        first.isFetching ||
        last.isFetching ||
        last.isPlaceholderData ||
        (last.data === undefined && !last.isError),
    };
  });
}

/** The cook's choices for a variation with one more pairing, the rest kept as they now apply. */
const pairedChoice = (
  pairs: Pairs,
  proposal: VariantProposalOut,
  draft: Draft,
  ...choice: ['line' | 'step', number, string]
): Partial<Choices> => ({ pairs: storedPairs(withPair(pairs, ...choice), draft, proposal) });

/**
 * The cook's tick on a proposal. It is for the pairings shown: any that no longer apply are let go,
 * so they are told of once.
 */
const checkedChoice = (
  checked: boolean,
  pairs: Pairs,
  proposal: VariantProposalOut,
  draft: Draft,
): Partial<Choices> =>
  checked
    ? { accepted: proposalSignature(proposal), pairs: storedPairs(pairs, draft, proposal) }
    : { accepted: null };

/** What is left on the base before the server would save it: the save is held until then (#323). */
function BaseLeft({
  problems,
  draft,
  title,
  how,
}: {
  problems: readonly ProposalProblemOut[];
  draft: Draft | null;
  title: string;
  how: string;
}) {
  if (problems.length === 0) return null;
  // An ingredient to pick is marked in the form; the rest is said here.
  const others = problems.filter((problem) => problem.reason !== 'no_ingredient');
  return (
    <div className="base-left">
      <p className="review-note">
        {isolated(title)}: {toDoText(problems)}. {how}
      </p>
      {others.length > 0 && (
        <ul className="small">
          {others.map((problem, i) => (
            <li key={i}>{problemText(problem, draft)}</li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** Why a save or a proposal was refused, in a sentence; `place` names a variation by its index. */
function failureText(error: unknown, place: (index: number) => string = () => ''): string {
  const { reason, problems } = apiError(error);
  if (reason === null) return checkServer('Not saved');
  const loc = problems?.[0]?.loc ?? [];
  const at = loc.indexOf('variations');
  const index = loc[at + 1];
  const where =
    at >= 0 && typeof index === 'number'
      ? place(index)
      : loc.includes('base_import')
        ? 'The base: '
        : '';
  return `${where}${sentence(reason)}`;
}

/** Says that some of the base's ingredients are not compared yet, and where to fix them (#318). */
function UnreadNote({
  base,
  onBasePage,
}: {
  base: VariantProposalOut['base'];
  onBasePage: boolean;
}) {
  const count = base.unread_lines.length;
  if (count === 0) return null;
  const one = count === 1;
  return (
    <div className="review-note">
      <p>
        {one ? '1 ingredient' : `${count} ingredients`} of{' '}
        {onBasePage ? 'this recipe' : isolated(base.title)} can’t be compared yet, marked below. If
        the variation replaces {one ? 'it' : 'one of them'}, that may show as “Added” until you fix{' '}
        {one ? 'it' : 'them'}{' '}
        {onBasePage ? (
          'in the ingredients of this page and save progress.'
        ) : (
          <>
            in <Link to={`/imports/${base.import_id}`}>the review of {isolated(base.title)}</Link>.
          </>
        )}
      </p>
    </div>
  );
}

/** The proposal: each ingredient and step with what it was, what it becomes, and a way to re-pair it. */
export function ProposalView({
  proposal,
  draft,
  names,
  recipeTitles,
  pairs,
  onBasePage = false,
  onPair,
}: {
  proposal: VariantProposalOut;
  draft: Draft;
  names: ReadonlyMap<string, string>;
  recipeTitles: ReadonlyMap<string, string>;
  pairs: Pairs;
  /** Shown on the base's own review page. */
  onBasePage?: boolean;
  onPair: (kind: 'line' | 'step', draftIndex: number, choice: string) => void;
}) {
  const rows = proposalRows(proposal, draft, names, recipeTitles);
  const guesses = [...rows.lines, ...rows.steps].filter((row) => row.guess).length;
  return (
    <div className="proposal">
      <p className="muted small">
        Against {isolated(proposal.base.title)}
        {proposal.base.kind === 'import' ? ' (still in review)' : ''}.{' '}
        {proposal.draft_holds === 'changes_only'
          ? 'The page lists only what changes: anything it leaves out is kept from the base.'
          : 'The page lists the whole recipe: anything it leaves out is removed.'}
        {guesses > 0 &&
          ` ${guesses === 1 ? 'One pairing is a guess' : `${guesses} pairings are guesses`}: check ${guesses === 1 ? 'it' : 'them'}.`}
      </p>
      <h4>Ingredients</h4>
      <UnreadNote base={proposal.base} onBasePage={onBasePage} />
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
                  <bdi>{row.before}</bdi>
                </span>
                <span className="now">
                  <span className="sr-only">Now: </span>
                  <bdi>{row.after}</bdi>
                </span>
              </>
            ) : (
              <span className={row.status === 'removed' ? 'was' : 'now'}>
                <bdi>{row.after ?? row.before}</bdi>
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
                    <option key={choice.value} value={choice.value} disabled={choice.disabled}>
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
 * fields a variant cannot store. With problems, the cook ticks that they have read them to save; with
 * guesses alone, the tick only says that they were checked.
 */
export function LeftOut({
  proposal,
  draft,
  dropped,
  acknowledged,
  onAcknowledge,
}: {
  proposal: VariantProposalOut;
  draft: Draft;
  /** The cook's pairings that no longer apply. */
  dropped: number;
  acknowledged: boolean;
  onAcknowledge: (acknowledged: boolean) => void;
}) {
  const notExpressed = notExpressedText(proposal.not_expressed);
  const problems = proposal.problems.length > 0;
  const guesses = guessesIn(proposal) > 0;
  if (!problems && !guesses && dropped === 0 && notExpressed === null) return null;
  return (
    <div className="left-out" role="note">
      {dropped > 0 && (
        <p>{droppedText(dropped)}: check the changes above, and pair it again if need be.</p>
      )}
      {problems ? (
        <>
          <p>
            <strong>Check these before saving.</strong> Fix what is wrong in the review and save
            progress to have the changes proposed again, or save the variant as proposed:
          </p>
          <ul>
            {proposal.problems.map((problem, i) => (
              <li key={i}>{problemText(problem, draft)}</li>
            ))}
          </ul>
        </>
      ) : (
        guesses && <p>Check the guesses above, and pair by hand any that is wrong.</p>
      )}
      {(problems || guesses || dropped > 0) && (
        <label className="acknowledge">
          <input
            type="checkbox"
            checked={acknowledged}
            onChange={(event) => onAcknowledge(event.target.checked)}
          />
          I have checked these: save the variant as proposed
        </label>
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
  others,
  onSaved,
  onSavingChange,
}: {
  job: ImportJobOut;
  unsaved: boolean;
  names: ReadonlyMap<string, string>;
  recipeTitles: ReadonlyMap<string, string>;
  recipes: readonly RecipeSummaryOut[];
  /** How many more variations of its base are in review. */
  others: number;
  onSaved: (recipeId: string) => void;
  /** Told when a save starts and when it fails, so the page can hold the photos meanwhile (#310). */
  onSavingChange: (saving: boolean) => void;
}) {
  const draft = job.draft;
  const linked = draft?.variant_of_import ?? null;
  const id = useId();
  const choices = useChoices()[job.id] ?? FRESH;
  const update = (change: Partial<Choices>) => updateChoices(job.id, change);
  // 'linked' for the base it was read beside; else a saved recipe's id; '' for none picked yet.
  const base = choices.base ?? (linked !== null ? 'linked' : '');
  // Pairings are against one base, and so is the tick.
  const setBase = (next: string | null) => update({ base: next, pairs: [], accepted: null });
  const [saving, setSavingState] = useState(false);
  const setSaving = (next: boolean) => {
    setSavingState(next);
    onSavingChange(next);
  };
  const [failure, setFailure] = useState<string | null>(null);
  const queryClient = useQueryClient();
  const [proposal] = useProposals([
    {
      id: job.id,
      version: job.updated_at,
      job,
      against:
        draft === null || base === '' ? null : base === 'linked' ? {} : { base_recipe_id: base },
      stored: choices.pairs,
    },
  ]);
  if (draft === null || proposal === undefined) return null;
  const shown = proposal.data;
  const sorted = [...recipes].sort((a, b) => a.title.localeCompare(b.title));
  const shownName = choices.name ?? shown?.name ?? '';
  const notKept = notKeptText(job.step_photos);
  const acknowledged =
    shown !== undefined && proposal.dropped === 0 && choices.accepted === proposalSignature(shown);
  const baseProblems = shown?.base.problems ?? [];
  const nameTooLong = titleProblem(shownName);
  const save = async () => {
    if (shown === undefined) return;
    setSaving(true);
    setFailure(null);
    try {
      const plan = singleSave(shown, shownName);
      const recipeId =
        plan.kind === 'with-base'
          ? (await saveImportWithBase(job.id, plan.body)).recipe.id
          : (await saveImportAsVariant(job.id, plan.body), plan.body.base_recipe_id);
      onSaved(recipeId);
      forgetChoices([job.id]);
    } catch (error) {
      setFailure(failureText(error));
      setSaving(false);
      // Saved meanwhile elsewhere: the page shows that.
      if (apiError(error).status === 409) {
        void queryClient.invalidateQueries({ queryKey: getGetImportQueryKey(job.id) });
      }
    }
  };
  const blocked =
    unsaved ||
    shown === undefined ||
    proposal.working ||
    proposal.error !== null ||
    baseProblems.length > 0 ||
    shownName.trim() === '' ||
    nameTooLong !== null ||
    proposal.unread ||
    ((shown.problems.length > 0 || proposal.dropped > 0) && !acknowledged);
  return (
    <details id={VARIANT_SAVE_ID} className="variant-save" open={linked !== null || undefined}>
      <summary>Save as a variant</summary>
      <fieldset className="variant-base">
        <legend>Its base recipe</legend>
        {linked !== null && (
          <label className="radio">
            <input
              type="radio"
              name={`${id}-base`}
              checked={base === 'linked'}
              onChange={() => setBase(null)}
            />
            The recipe it was read beside
          </label>
        )}
        <label className="radio">
          <input
            type="radio"
            name={`${id}-base`}
            checked={base !== 'linked'}
            onChange={() => setBase('')}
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
              onChange={(event) => setBase(event.target.value)}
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
      {proposal.error !== null && (
        <p role="alert" className="inline-error">
          Could not work out its changes: {failureText(proposal.error)}
        </p>
      )}
      {proposal.unread && !proposal.working && (
        <p role="alert" className="inline-error">
          This draft was changed elsewhere: reload to go on from it.
        </p>
      )}
      {proposal.working && <p role="status">Working out its changes…</p>}
      {shown !== undefined && (
        <>
          <ProposalView
            proposal={shown}
            draft={draft}
            names={names}
            recipeTitles={recipeTitles}
            pairs={proposal.pairs}
            onPair={(...choice) => update(pairedChoice(proposal.pairs, shown, draft, ...choice))}
          />
          <LeftOut
            proposal={shown}
            draft={draft}
            acknowledged={acknowledged}
            dropped={proposal.dropped}
            onAcknowledge={(checked) =>
              update(checkedChoice(checked, proposal.pairs, shown, draft))
            }
          />
          <div className="field">
            <label htmlFor={`${id}-name`}>Variant name</label>
            <input
              id={`${id}-name`}
              dir="auto"
              type="text"
              maxLength={MAX_TITLE}
              value={shownName}
              aria-invalid={nameTooLong !== null || undefined}
              aria-describedby={nameTooLong !== null ? `${id}-name-error` : undefined}
              onChange={(event) => update({ name: event.target.value })}
            />
            {nameTooLong !== null && (
              <span id={`${id}-name-error`} className="field-error">
                {nameTooLong}
              </span>
            )}
          </div>
          {shown.base.kind === 'import' && (
            <p className="field-hint">
              Saves {isolated(shown.base.title)} as a recipe too, from its draft as last saved
              there, with this as its variant.{' '}
              {others > 0 &&
                `The other ${others === 1 ? 'variation stays' : `${others} variations stay`} in review. `}
              <Link to={`/imports/${shown.base.import_id}`}>Open its review</Link>
            </p>
          )}
          <BaseLeft
            problems={baseProblems}
            draft={null}
            title={shown.base.title}
            how="Fix this in its own review first."
          />
          {notKept && <p className="field-hint">{notKept}</p>}
          {unsaved && (
            <p className="field-hint">
              Save progress first: the variant is made from this draft as last saved.
            </p>
          )}
          <button type="button" disabled={blocked || saving} onClick={() => void save()}>
            {saving
              ? 'Saving…'
              : shown.base.kind === 'import'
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

/** Whether the cook gave it a name that is not its draft's title. */
const ownName = (item: BatchItem, chosen: string | null | undefined): boolean =>
  Boolean(chosen?.trim()) && chosen!.trim() !== (item.proposal?.name ?? item.title);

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
  onSavingChange,
}: {
  job: ImportJobOut;
  variations: readonly Variation[];
  unsaved: boolean;
  names: ReadonlyMap<string, string>;
  recipeTitles: ReadonlyMap<string, string>;
  onSaved: (recipeId: string) => void;
  /** Told when a save starts and when it fails, so the page can hold the photos meanwhile (#310). */
  onSavingChange: (saving: boolean) => void;
}) {
  const choices = useChoices();
  const [saving, setSavingState] = useState(false);
  const setSaving = (next: boolean) => {
    setSavingState(next);
    onSavingChange(next);
  };
  const [failure, setFailure] = useState<string | null>(null);
  // Each variation's draft, to show its lines by.
  const drafts = useQueries({
    queries: variations.map((variation) => getGetImportQueryOptions(variation.id)),
  });
  const proposals = useProposals(
    variations.map(({ id }, i) => ({
      id,
      version: job.updated_at,
      job: drafts[i]?.data,
      against: { base_import_id: job.id },
      // Pairings made against a saved recipe picked on its own page are not for this base.
      stored: choices[id]?.base == null ? (choices[id]?.pairs ?? []) : [],
    })),
  );
  const items: BatchItem[] = variations.map((variation, i) => {
    const s = choices[variation.id] ?? FRESH;
    const { data, working, error, unread, dropped } = proposals[i]!;
    const noDraft = unread || (drafts[i]?.isError === true && drafts[i]?.data === undefined);
    // The kept pairings wait for the draft they are looked up in.
    const waiting = working || (s.pairs.length > 0 && (drafts[i]?.isFetching ?? false));
    return {
      id: variation.id,
      title: variation.title,
      ticked: s.ticked,
      name: s.name ?? data?.name ?? variation.title,
      proposal: waiting ? null : (data ?? null),
      failed: error !== null ? 'changes' : noDraft && !waiting ? 'draft' : null,
      dropped,
      acknowledged: data !== undefined && dropped === 0 && s.accepted === proposalSignature(data),
    };
  });
  // The same base in each: what the server would refuse it for, as last saved.
  const baseProblems = proposals.find((p) => p.data !== undefined)?.data?.base.problems ?? [];
  const check = batchCheck(items);
  const all = check.count === variations.length;
  const save = async () => {
    setSaving(true);
    setFailure(null);
    const body = batchBody(items);
    try {
      const saved = await saveImportWithVariations(job.id, body);
      onSaved(saved.recipe.id);
      forgetChoices(body.variations.map((v) => v.import_id));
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
    <section
      id={VARIANT_SAVE_ID}
      className="variant-save variations"
      tabIndex={-1}
      aria-labelledby={`variations-${job.id}`}
    >
      <h2 id={`variations-${job.id}`}>Its variations</h2>
      <p>
        Check this recipe and save progress, then open each variation, fix it and save progress
        there. Back here, check what each one changes and save them all together.
      </p>
      <BaseLeft
        problems={baseProblems}
        draft={job.draft}
        title="This recipe"
        how="Fix this below and save progress."
      />
      <ul className="variation-checklist">
        {items.map((item, i) => {
          const { data: proposal, pairs } = proposals[i]!;
          const draft = drafts[i]?.data?.draft ?? null;
          const note = check.notes[item.id];
          const notKept = item.ticked ? notKeptText(drafts[i]?.data?.step_photos) : null;
          return (
            <li key={item.id} className={note ? 'needs-cook' : undefined}>
              <label className="variation-tick">
                <input
                  type="checkbox"
                  checked={item.ticked}
                  onChange={(event) => updateChoices(item.id, { ticked: event.target.checked })}
                />
                <bdi>{item.title}</bdi>
              </label>
              <p className={note ? 'review-note' : 'muted small'}>
                {note ??
                  (!item.ticked
                    ? 'Not saved now: it stays in review.'
                    : proposal
                      ? readyText(proposal, item.acknowledged)
                      : '')}
              </p>
              {item.ticked && ownName(item, choices[item.id]?.name) && (
                <p className="muted small">To be saved as “{isolated(item.name.trim())}”.</p>
              )}
              <Link to={`/imports/${item.id}`} className="button-link">
                Open its review <span className="sr-only">({item.title})</span>
              </Link>
              {notKept && <p className="field-hint">{notKept}</p>}
              {proposal && draft && (
                <details>
                  <summary>Its changes</summary>
                  <div className="field">
                    <label htmlFor={`name-${item.id}`}>Variant name</label>
                    <input
                      id={`name-${item.id}`}
                      dir="auto"
                      type="text"
                      maxLength={MAX_TITLE}
                      value={item.name}
                      onChange={(event) => updateChoices(item.id, { name: event.target.value })}
                    />
                  </div>
                  <ProposalView
                    proposal={proposal}
                    draft={draft}
                    names={names}
                    recipeTitles={recipeTitles}
                    pairs={pairs}
                    onBasePage
                    onPair={(...choice) =>
                      updateChoices(item.id, {
                        base: null,
                        ...pairedChoice(pairs, proposal, draft, ...choice),
                      })
                    }
                  />
                  <LeftOut
                    proposal={proposal}
                    draft={draft}
                    acknowledged={item.acknowledged}
                    dropped={proposals[i]!.dropped}
                    onAcknowledge={(checked) =>
                      updateChoices(item.id, checkedChoice(checked, pairs, proposal, draft))
                    }
                  />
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
        disabled={!check.ready || baseProblems.length > 0 || unsaved || saving}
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
