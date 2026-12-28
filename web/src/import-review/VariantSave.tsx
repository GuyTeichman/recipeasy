import { useQueryClient } from '@tanstack/react-query';
import { useId, useState } from 'react';
import { apiError } from '../api/errors';
import { getGetImportQueryKey, saveImportAsVariant } from '../api/generated/recipeasy';
import type {
  Draft,
  ImportJobOut,
  RecipeSummaryOut,
  VariantProposalOut,
} from '../api/generated/recipeasy.schemas';
import { titleProblem } from '../recipe-form/draft';
import { type Choices, FRESH, forgetChoices, updateChoices, useChoices } from './choices';
import { notKeptText } from './stepPhotos';
import { checkedChoice, useProposals } from './useProposals';
import {
  AS_PROPOSED,
  droppedText,
  failureText,
  guessesIn,
  notExpressedText,
  PAIR_NONE,
  type Pairs,
  pairChoices,
  problemText,
  type ProposalRow,
  proposalRows,
  proposalSignature,
  rePaired,
  saveAsVariantBody,
  usesVariants,
} from './variantProposal';
import { isolated } from '../text';
import { useVariantNames } from '../variant/useVariantNames';

/** The part of the page that saves the variant, for a link from the end of the form. */
export const VARIANT_SAVE_ID = 'variant-save';

/**
 * Saving one import as a variant of a recipe already saved (#290), on its review page. The server
 * proposes the patch (#275); this shows it, takes the cook's fixes to its pairings, and saves what was
 * shown. Variants whose base is still in review are saved with it, on its page (ImportWithVariants).
 */

/** The proposal: each ingredient and step with what it was, what it becomes, and a way to re-pair it. */
function ProposalView({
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
  const variantNames = useVariantNames(usesVariants(draft));
  const rows = proposalRows(proposal, draft, names, recipeTitles, variantNames);
  const guesses = [...rows.lines, ...rows.steps].filter((row) => row.guess).length;
  return (
    <div className="proposal">
      <p className="muted small">
        Against {isolated(proposal.base.title)}.{' '}
        {proposal.draft_holds === 'changes_only'
          ? 'The page lists only what changes: anything it leaves out is kept from the original recipe.'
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
  if (rows.length === 0) return <p className="muted small">None.</p>;
  const chosen = kind === 'line' ? pairs.lines : pairs.steps;
  return (
    <ul className="proposal-rows">
      {rows.map((row) => {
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
                <span>
                  <span className="sr-only">Now: </span>
                  <bdi>{row.after}</bdi>
                </span>
              </>
            ) : (
              <span className={row.status === 'removed' ? 'was' : undefined}>
                <bdi>{row.after ?? row.before}</bdi>
              </span>
            )}
            {row.draftIndex !== null && (
              <details className="fix-pairing" open={row.guess || undefined}>
                <summary>{row.guess ? 'Pair it yourself' : 'Wrong pairing?'}</summary>
                <PairSelect
                  kind={kind}
                  proposal={proposal}
                  picked={chosen.get(row.draftIndex)}
                  onPick={(choice) => onPair(kind, row.draftIndex!, choice)}
                />
              </details>
            )}
          </li>
        );
      })}
    </ul>
  );
}

/** Which of the base's lines or steps a draft's one is, picked by hand. */
export function PairSelect({
  kind,
  proposal,
  picked,
  onPick,
}: {
  kind: 'line' | 'step';
  proposal: VariantProposalOut;
  /** The cook's choice: a base id, null for none of them, undefined to leave it to the proposal. */
  picked: string | null | undefined;
  onPick: (choice: string) => void;
}) {
  const id = useId();
  return (
    <>
      <label htmlFor={id}>
        In the original recipe, this {kind === 'line' ? 'ingredient' : 'step'} is
      </label>
      <select
        id={id}
        value={picked === undefined ? AS_PROPOSED : (picked ?? PAIR_NONE)}
        onChange={(event) => onPick(event.target.value)}
      >
        {pairChoices(proposal, kind).map((choice) => (
          <option key={choice.value} value={choice.value} disabled={choice.disabled}>
            {choice.label}
          </option>
        ))}
      </select>
    </>
  );
}

/**
 * What the variant will not hold, said plainly: the problems the proposal leaves out, and the
 * fields a variant cannot store. With problems, the cook ticks that they have read them to save; with
 * guesses alone, the tick only says that they were checked.
 */
function LeftOut({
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
    <div className="left-out notice notice-warning" role="note">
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
 * "Save as a variant", for one draft: open at once for a draft read beside a base saved since, folded
 * away for any other. The base is the recipe that was saved as, or a saved recipe the cook picks.
 */
export function SaveAsVariant({
  job,
  unsaved,
  names,
  recipeTitles,
  recipes,
  baseInReview,
  onSaved,
  onSavingChange,
}: {
  job: ImportJobOut;
  unsaved: boolean;
  names: ReadonlyMap<string, string>;
  recipeTitles: ReadonlyMap<string, string>;
  recipes: readonly RecipeSummaryOut[];
  /** The base it was read beside is still in review: it is saved with that one, on its page. */
  baseInReview: boolean;
  onSaved: (recipeId: string) => void;
  /** Told when a save starts and when it fails, so the page can hold the photos meanwhile (#310). */
  onSavingChange: (saving: boolean) => void;
}) {
  const draft = job.draft;
  const linked = baseInReview ? null : (draft?.variant_of_import ?? null);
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
      tags: choices.tags,
    },
  ]);
  if (draft === null || proposal === undefined) return null;
  const shown = proposal.data;
  const sorted = [...recipes].sort((a, b) => a.title.localeCompare(b.title));
  const shownName = choices.name ?? shown?.name ?? '';
  const notKept = notKeptText(job.step_photos);
  const acknowledged =
    shown !== undefined && proposal.dropped === 0 && choices.accepted === proposalSignature(shown);
  const nameTooLong = titleProblem(shownName);
  const save = async () => {
    if (shown === undefined) return;
    setSaving(true);
    setFailure(null);
    try {
      const body = saveAsVariantBody(shown, shownName);
      await saveImportAsVariant(job.id, body);
      onSaved(body.base_recipe_id);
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
    shownName.trim() === '' ||
    nameTooLong !== null ||
    proposal.unread ||
    ((shown.problems.length > 0 || proposal.dropped > 0) && !acknowledged);
  return (
    <details id={VARIANT_SAVE_ID} className="variant-save" open={linked !== null || undefined}>
      <summary>
        {baseInReview ? 'Save as a variant of another recipe instead' : 'Save as a variant'}
      </summary>
      <fieldset className="variant-base">
        <legend>The original recipe</legend>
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
              Saved recipe to be the original recipe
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
        <p role="alert" className="notice notice-error">
          Could not work out its changes: {failureText(proposal.error)}
          {proposal.pairsRefused && (
            <>
              {' '}
              <button
                type="button"
                className="button quiet"
                onClick={() => {
                  update({ pairs: [], accepted: null });
                  document.getElementById(VARIANT_SAVE_ID)?.querySelector('summary')?.focus();
                }}
              >
                Forget its pairings and try again
              </button>
            </>
          )}
        </p>
      )}
      {proposal.unread && !proposal.working && (
        <p role="alert" className="notice notice-error">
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
            onPair={(...choice) =>
              update({ pairs: rePaired(choices.pairs, draft, shown, ...choice) })
            }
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
          {notKept && <p className="field-hint">{notKept}</p>}
          {unsaved && (
            <p className="field-hint">
              Press “Save draft” first: the variant is made from this draft as last saved.
            </p>
          )}
          <button
            className="button primary"
            type="button"
            disabled={blocked || saving}
            onClick={() => void save()}
          >
            {saving ? 'Saving…' : 'Save as a variant'}
          </button>
          {failure && (
            <p role="alert" className="notice notice-error">
              {failure}
            </p>
          )}
        </>
      )}
    </details>
  );
}
