import { useQueryClient } from '@tanstack/react-query';
import { type RefObject, useId, useLayoutEffect, useRef, useState } from 'react';
import { getGetImportQueryOptions } from '../api/generated/recipeasy';
import type { ImportJobOut, UnitOut, VariantProposalOut } from '../api/generated/recipeasy.schemas';
import { type RecipeDraft, sentence, titleProblem } from '../recipe-form/draft';
import { isolated } from '../text';
import { RowBadge, type RowMark, WasLine } from '../variant/ChangeRows';
import { useVariantNames } from '../variant/useVariantNames';
import { updateChoices } from './choices';
import { variantCardId } from './paths';
import { notKeptText } from './stepPhotos';
import type { KnownNames } from './useAliasOffers';
import { checkedChoice } from './useProposals';
import { type EditorState, type PairChoice, VariantDraftEditor } from './VariantDraftEditor';
import {
  type BatchItem,
  counted,
  detailRows,
  droppedText,
  notExpressedText,
  PAIR_NONE,
  type PairQuestion,
  type Pairs,
  problemText,
  type ProposalRow,
  proposalRows,
  rePaired,
  type StoredPair,
  usesVariants,
} from './variantProposal';

/** What each kind of change is marked as; the base's own lines and steps are not. */
const markOf = (row: ProposalRow): RowMark | undefined =>
  row.status === 'added'
    ? 'added'
    : row.status === 'removed'
      ? 'left-out'
      : row.status === 'changed' || row.status === 'replaced'
        ? 'changed'
        : undefined;

/**
 * One variant found with a recipe (#378): whether it is saved, what it changes, what only the cook can
 * say, and editing it in place.
 */
export function VariantCard({
  item,
  need,
  questions,
  job,
  proposal,
  pairs,
  pairsRefused,
  stored,
  base,
  names,
  recipeTitles,
  known,
  units,
  editing,
  onEdit,
  onEditorState,
  flushRef,
  onOpenReview,
}: {
  item: BatchItem;
  /** What it still needs before it can be saved. */
  need: string | undefined;
  questions: readonly PairQuestion[];
  job: ImportJobOut | undefined;
  /** Its proposal, of its draft as it is now; undefined while that is worked out. */
  proposal: VariantProposalOut | undefined;
  pairs: Pairs;
  /** The server refuses them: letting them go is the way out. */
  pairsRefused: boolean;
  /** The cook's pairings, as kept. */
  stored: readonly StoredPair[];
  /** The base in its form, to start a change of one of its lines from. */
  base: RecipeDraft;
  names: ReadonlyMap<string, string>;
  recipeTitles: ReadonlyMap<string, string>;
  known: KnownNames;
  units: readonly UnitOut[];
  editing: boolean;
  onEdit: (editing: boolean) => Promise<void>;
  onEditorState: (state: EditorState) => void;
  flushRef: RefObject<() => Promise<boolean>>;
  onOpenReview: () => void;
}) {
  const id = useId();
  const queryClient = useQueryClient();
  // One more each time its editing starts afresh from a draft changed elsewhere.
  const [edition, setEdition] = useState(0);
  const [opened, setOpen] = useState<boolean | null>(null);
  // While an edit just stored is compared, what was shown stays: no jump, and focus keeps its place.
  const now =
    job?.draft && proposal
      ? { draft: job.draft, version: job.updated_at, proposal, questions }
      : null;
  const [last, setLast] = useState(now);
  if (
    now !== null &&
    (last?.proposal !== now.proposal ||
      last.version !== now.version ||
      JSON.stringify(last.questions) !== JSON.stringify(questions))
  )
    setLast(now);
  const shown = now ?? last;
  const asked = shown?.questions ?? [];
  // What the cook has to judge is in sight from the start.
  const open = opened ?? (asked.length > 0 || (shown?.proposal.problems.length ?? 0) > 0);

  // Done editing, focus is back on the button that opened it.
  const editButton = useRef<HTMLButtonElement>(null);
  const wasEditing = useRef(editing);
  useLayoutEffect(() => {
    if (wasEditing.current && !editing) editButton.current?.focus();
    wasEditing.current = editing;
  }, [editing]);

  const name = item.name || item.title;
  const tooLong = titleProblem(item.name);
  const variantNames = useVariantNames(usesVariants(shown?.draft));
  const rows =
    shown && proposalRows(shown.proposal, shown.draft, names, recipeTitles, variantNames);
  const changes = rows
    ? [...rows.lines, ...rows.steps].flatMap((row) => {
        const mark = markOf(row);
        return mark ? [{ row, mark }] : [];
      })
    : [];
  const details = shown ? detailRows(shown.proposal, shown.draft) : [];
  const count = changes.length + details.length;
  const notExpressed = shown && notExpressedText(shown.proposal.not_expressed);
  const notKept = item.ticked ? notKeptText(job?.step_photos) : null;
  const unread = shown?.proposal.base.unread_lines.length ?? 0;
  // Edited in place, the draft may be ahead of the proposal shown: the editor knows its lines.
  const pairRef = useRef<PairChoice | null>(null);
  const onPair = (kind: 'line' | 'step', index: number, choice: string) => {
    if (pairRef.current !== null) pairRef.current(kind, index, choice);
    else if (shown !== null)
      updateChoices(item.id, {
        base: null,
        pairs: rePaired(stored, shown.draft, shown.proposal, kind, index, choice),
      });
  };

  return (
    <li
      id={variantCardId(item.id)}
      className="bundle-card"
      tabIndex={-1}
      aria-labelledby={`${id}-name`}
    >
      <div className="bundle-card-head">
        <label className="bundle-tick">
          <input
            type="checkbox"
            checked={item.ticked}
            onChange={(event) => updateChoices(item.id, { ticked: event.target.checked })}
          />
          <bdi id={`${id}-name`}>{name}</bdi>
        </label>
        {!editing && count > 0 && (
          <button
            type="button"
            className="button quiet"
            aria-expanded={open}
            aria-controls={`${id}-changes`}
            onClick={() => setOpen(!open)}
          >
            {open ? 'Hide' : 'Show'} {counted(count, 'change')}
            <span className="sr-only"> of {name}</span>
          </button>
        )}
      </div>
      {!item.ticked && <p className="muted small">Not saved now: it stays in review.</p>}
      {/* What the reading says of this draft (pages of a scan left out, #585), as its review would show it. */}
      {job?.draft_problem && <p className="notice notice-warning">{sentence(job.draft_problem)}</p>}
      {item.failed !== null && need && (
        <p role="alert" className="notice notice-error">
          {need[0]!.toUpperCase() + need.slice(1)}.
          {pairsRefused && (
            <>
              {' '}
              <button
                type="button"
                className="button quiet"
                onClick={() => {
                  updateChoices(item.id, { base: null, pairs: [], accepted: null });
                  document.getElementById(variantCardId(item.id))?.focus();
                }}
              >
                Forget its pairings and try again
              </button>
            </>
          )}
        </p>
      )}
      {!editing && tooLong !== null && <p className="notice notice-error">Its name: {tooLong}</p>}
      {shown === null && item.failed === null && <p role="status">Working out its changes…</p>}
      {shown !== null && !editing && count === 0 && (
        <p className="muted">It changes nothing in the recipe yet.</p>
      )}
      {unread > 0 && (
        <p className="review-note notice notice-warning">
          {counted(unread, 'ingredient')} of the recipe can’t be compared yet: review the recipe
          first, as this variant may replace {unread === 1 ? 'it' : 'one of them'}.
        </p>
      )}

      {!editing && open && (
        <div id={`${id}-changes`}>
          <ul className="change-rows">
            {changes.map(({ row, mark }) => (
              <li key={row.key} className="change-row">
                <div className="change-row-text">
                  {row.before !== null && <WasLine>{row.before}</WasLine>}
                  {row.after !== null && (
                    <p className="now-line">
                      Now: <bdi>{row.after}</bdi>
                    </p>
                  )}
                  {row.guess && row.status === 'added' && (
                    <p className="was-line">The document does not say where it goes.</p>
                  )}
                </div>
                <RowBadge mark={mark} />
              </li>
            ))}
            {details.map((detail) => (
              <li key={detail.key} className="change-row">
                <bdi className="change-row-text">{detail.text}</bdi>
                <RowBadge mark="changed" />
              </li>
            ))}
          </ul>
          <p className="muted small">Everything else as the recipe.</p>
          {notExpressed && <p className="muted small">{notExpressed}</p>}
        </div>
      )}

      {asked.map((question) => (
        <Question
          key={`${question.kind}-${question.draftIndex}`}
          question={question}
          onAnswer={(instead) =>
            onPair(question.kind, question.draftIndex, instead ? question.baseId : PAIR_NONE)
          }
        />
      ))}
      {/* Once it is as the cook wants it: a tick on what is still being edited would not last. */}
      {!editing &&
        now !== null &&
        item.open === 0 &&
        (item.dropped > 0 || now.proposal.problems.length > 0) && (
          <ToCheck
            proposal={now.proposal}
            job={job!}
            dropped={item.dropped}
            checked={item.acknowledged}
            onCheck={(checked) =>
              updateChoices(item.id, checkedChoice(checked, pairs, now.proposal, now.draft))
            }
          />
        )}
      {notKept && <p className="field-hint">{notKept}</p>}

      {editing && shown !== null ? (
        <VariantDraftEditor
          key={edition}
          job={job!}
          shown={shown}
          stored={stored}
          base={base}
          names={names}
          recipeTitles={recipeTitles}
          known={known}
          units={units}
          pairRef={pairRef}
          onState={onEditorState}
          flushRef={flushRef}
          onDone={() => onEdit(false)}
          onReload={async () => {
            try {
              await queryClient.fetchQuery({ ...getGetImportQueryOptions(item.id), staleTime: 0 });
            } catch {
              return false;
            }
            setEdition((n) => n + 1);
            return true;
          }}
          onOpenReview={onOpenReview}
        />
      ) : (
        shown !== null && (
          <button
            type="button"
            className="button quiet"
            ref={editButton}
            onClick={() => void onEdit(true)}
          >
            Edit this variant<span className="sr-only">: {name}</span>
          </button>
        )
      )}
    </li>
  );
}

/** A pairing the server guessed, in its two readings; the answer stays, to be changed. */
function Question({
  question: { kind, before, after, where, stepNumber, answer },
  onAnswer,
}: {
  question: PairQuestion;
  onAnswer: (instead: boolean) => void;
}) {
  const id = useId();
  return (
    <div
      role="group"
      aria-labelledby={id}
      className={answer === null ? 'bundle-question open' : 'bundle-question'}
    >
      <p id={id}>
        {answer === null && (
          <>
            <strong>One change is a guess:</strong>{' '}
          </>
        )}
        {kind === 'line' ? (
          <>
            is the {isolated(after)} <strong>instead of</strong> the {isolated(before)}
            {where !== null && <> {where}</>}, or as well?
          </>
        ) : (
          <>
            is the step “{isolated(after)}” <strong>instead of</strong> step {stepNumber}, “
            {isolated(before)}”, or as well?
          </>
        )}
      </p>
      <div className="bundle-buttons">
        <button
          type="button"
          className="button"
          aria-pressed={answer === 'instead'}
          onClick={() => onAnswer(true)}
        >
          Instead of
        </button>
        <button
          type="button"
          className="button"
          aria-pressed={answer === 'as-well'}
          onClick={() => onAnswer(false)}
        >
          As well
        </button>
      </div>
    </div>
  );
}

/**
 * What the changes shown may lack: words of the original no line shows are done, and parts of the draft
 * a variant cannot be saved with. The cook says they were checked; nothing is dropped in silence (rule 7).
 */
function ToCheck({
  proposal,
  job,
  dropped,
  checked,
  onCheck,
}: {
  proposal: VariantProposalOut;
  job: ImportJobOut;
  dropped: number;
  checked: boolean;
  onCheck: (checked: boolean) => void;
}) {
  const wordsOnly = proposal.problems.every((problem) => problem.reason === 'changes_text');
  const said = job.draft?.variant_changes ?? [];
  return (
    <div
      role="group"
      aria-label="To check"
      className={checked ? 'bundle-question' : 'bundle-question open'}
    >
      {dropped > 0 && <p>{droppedText(dropped)}: check the changes above.</p>}
      {said.length > 0 && (
        <p>
          The document says:{' '}
          {said.map((change, i) => (
            <span key={i}>“{isolated(change)}” </span>
          ))}
        </p>
      )}
      {!wordsOnly && (
        <ul>
          {proposal.problems
            .filter((problem) => problem.reason !== 'changes_text')
            .map((problem, i) => (
              <li key={i}>{problemText(problem, job.draft)}</li>
            ))}
        </ul>
      )}
      <label className="bundle-tick">
        <input
          type="checkbox"
          checked={checked}
          onChange={(event) => onCheck(event.target.checked)}
        />
        {wordsOnly && dropped === 0
          ? 'The changes shown do all of this'
          : 'I have checked this: save the variant as shown'}
      </label>
    </div>
  );
}
