import { type RefObject, useEffect, useMemo, useRef, useState } from 'react';
import { Link } from 'react-router';
import type {
  Draft,
  ImportJobOut,
  UnitOut,
  VariantProposalOut,
} from '../api/generated/recipeasy.schemas';
import {
  emptyLine,
  emptyStep,
  type LineDraft,
  newKey,
  type RecipeDraft,
  removeLine,
  removeStep,
  type StepDraft,
  titleProblem,
} from '../recipe-form/draft';
import { inputId } from '../recipe-form/formTools';
import { LineFields } from '../recipe-form/LinesSection';
import { readQuantity } from '../recipe-form/readQuantity';
import { StepFields } from '../recipe-form/StepsSection';
import { useCatalogue } from '../recipe-form/useCatalogue';
import { useKnownTags } from '../recipe-form/useKnownTags';
import { useRecipeForm } from '../recipe-form/useRecipeForm';
import { ChangeCard, LeftOutRow, ReadRow, type RowMark } from '../variant/ChangeRows';
import { changeButtonId } from '../variant/rowIds';
import { lineWords } from '../variant/rows';
import { updateChoices } from './choices';
import { LineReview } from './LineReview';
import { reviewFromImport } from './review';
import { reviewNotes } from './reviewNotes';
import { type KnownNames, useAliasOffers } from './useAliasOffers';
import { useQuantityChecks } from './useQuantityChecks';
import { useSaveProgress } from './useSaveProgress';
import {
  type Pairs,
  type ProposalRow,
  proposalRows,
  storedPairs,
  type RowStatus,
} from './variantProposal';
import { PairSelect } from './VariantSave';

/** Whether all that was typed is stored: being stored, or refused. */
export type EditorState = 'kept' | 'saving' | 'refused';

type Section = 'lines' | 'steps';
const FIRST_FIELD = { lines: 'quantity_text', steps: 'text' } as const;
const NO_NAMES: ReadonlyMap<string, string> = new Map();

const MARKS: Partial<Record<RowStatus, RowMark>> = {
  changed: 'changed',
  replaced: 'changed',
  added: 'added',
};

/** A row to show: the draft's line or step, by its key, or the base's alone. */
interface EditorRow {
  id: string;
  /** Null for one of the base's that the draft does not list. */
  key: string | null;
  from: ProposalRow | null;
}

/**
 * Editing a variant's draft in place (#378), on its base's lines and steps: what is changed here goes to
 * the draft of the variant's own import, as its review would store it, by itself; the server then works
 * out the changes from it again. So what is saved is what the server proposes, however it was edited.
 */
export function VariantDraftEditor({
  job,
  shown,
  pairs,
  base,
  names,
  recipeTitles,
  known,
  units,
  onPair,
  onState,
  flushRef,
  onDone,
  onOpenReview,
}: {
  job: ImportJobOut;
  /** The last proposal, the draft it was made from, and that draft's version. */
  shown: { proposal: VariantProposalOut; draft: Draft; version: string };
  pairs: Pairs;
  base: RecipeDraft;
  names: ReadonlyMap<string, string>;
  recipeTitles: ReadonlyMap<string, string>;
  known: KnownNames;
  units: readonly UnitOut[];
  onPair: (kind: 'line' | 'step', draftIndex: number, choice: string) => void;
  onState: (state: EditorState) => void;
  /** Set to what stores the last change, for a page that is left. */
  flushRef: RefObject<() => Promise<boolean>>;
  onDone: () => Promise<void>;
  onOpenReview: () => void;
}) {
  const catalogue = useCatalogue();
  const knownTags = useKnownTags();
  const [{ draft: initial, review }] = useState(() => {
    const read = reviewFromImport(job.draft, names, job.offered_recipes, recipeTitles);
    // Only what could not be read is marked here: a model is never sure, so "medium" tells nothing.
    const marks = Object.entries(read.review.marks).filter(([, level]) => level === 'low');
    return { ...read, review: { ...read.review, marks: Object.fromEntries(marks) } };
  });
  const [current, setCurrent] = useState(initial);
  const [checked, setChecked] = useState<ReadonlySet<string>>(new Set());
  const { form } = useRecipeForm({
    initial,
    onSubmit: async () => undefined,
    onDraftChange: setCurrent,
    fieldNotes: reviewNotes(review, initial, current, checked, (paths) =>
      setChecked((was) => new Set([...was, ...paths])),
    ),
    knownTags,
  });
  const { draft, update, focusNext } = form;
  const tooLong = titleProblem(draft.title);
  const nameErrorId = `${inputId('title')}-error`;
  const aliases = useAliasOffers(review, known, { importId: job.id, draft: current, kept: true });
  const amounts = useQuantityChecks(current);

  // The form's keys of each version of the draft, as proposals name its lines and steps by place.
  const [places, setPlaces] = useState<ReadonlyMap<string, Record<Section, string[]>>>(
    () => new Map([[job.updated_at, keysOf(initial)]]),
  );
  const at = places.get(shown.version);
  // The cook's pairings by key, with those of base lines opened here: an edit moves or rewords what they
  // are kept by, so they are kept anew with each version stored.
  const [opened, setOpened] = useState<ReadonlyMap<string, string>>(new Map());
  const paired = useRef<Map<string, string | null>>(new Map());
  useEffect(() => {
    paired.current = new Map([
      ...opened,
      ...[...pairs.lines].flatMap(([i, id]) => (at?.lines[i] ? [[at.lines[i], id] as const] : [])),
      ...[...pairs.steps].flatMap(([i, id]) => (at?.steps[i] ? [[at.steps[i], id] as const] : [])),
    ]);
  });
  const keepPairs = (out: ImportJobOut, sent: RecipeDraft) => {
    const byIndex = (section: Section) =>
      new Map(
        sent[section].flatMap(({ key }, i) => {
          const id = paired.current.get(key);
          return id === undefined ? [] : [[i, id] as const];
        }),
      );
    setPlaces((was) => new Map(was).set(out.updated_at, keysOf(sent)));
    if (paired.current.size > 0 && out.draft)
      updateChoices(job.id, {
        base: null,
        pairs: storedPairs(
          { lines: byIndex('lines'), steps: byIndex('steps') },
          out.draft,
          shown.proposal,
        ),
      });
  };

  const progress = useSaveProgress(
    job.id,
    {
      review,
      initial,
      current,
      checked,
      suggestions: review.suggestions,
      photos: review.photos,
    },
    knownTags,
    { auto: true, onStored: keepPairs },
  );
  const failed = progress.note?.failed ?? false;
  const state: EditorState = !progress.unsaved ? 'kept' : failed ? 'refused' : 'saving';
  useEffect(() => onState(state), [state, onState]);
  useEffect(() => {
    flushRef.current = progress.flush;
  });
  useEffect(() => {
    const ref = flushRef;
    return () => {
      ref.current = async () => true;
      onState('kept');
    };
  }, [flushRef, onState]);

  // Opened, the name takes focus; closed, "Edit this variant" does.
  useEffect(() => document.getElementById(inputId('title'))?.focus(), []);

  const [open, setOpen] = useState<ReadonlySet<string>>(new Set());
  const setRowOpen = (key: string, now: boolean) =>
    setOpen((was) => new Set(now ? [...was, key] : [...was].filter((other) => other !== key)));

  const whole = shown.proposal.draft_holds !== 'changes_only';
  const rows = proposalRows(shown.proposal, shown.draft, names, recipeTitles);
  const baseLines = useMemo(() => {
    const unread = new Set(shown.proposal.base.unread_lines.map((line) => line.index));
    const read = base.lines.filter((_, i) => !unread.has(i));
    return new Map(shown.proposal.base_lines.map((line, i) => [line.id, read[i]]));
  }, [base, shown.proposal]);

  const baseOrder = (section: Section) =>
    (section === 'lines' ? shown.proposal.base_lines : shown.proposal.base_steps).map(
      (item) => item.id,
    );

  /** The proposal's rows with what was added since at the end, and without what was taken off. */
  const rowsOf = (section: Section): EditorRow[] => {
    const here = new Set(draft[section].map((item) => item.key));
    const order = baseOrder(section);
    // The base's own order, whether or not the draft lists them.
    const inBase: { row: EditorRow; at: number }[] = [];
    const added: EditorRow[] = [];
    const listed = new Set<string>();
    for (const from of rows[section]) {
      if (from.status === 'unread') continue;
      const key =
        from.draftIndex !== null
          ? at?.[section][from.draftIndex]
          : // Opened just now, it is in the draft already: shown once, there.
            ([...opened].find(([, id]) => id === from.baseId)?.[0] ?? null);
      if (key === undefined || (key !== null && !here.has(key))) continue;
      if (key !== null) listed.add(key);
      const row = { id: key ?? from.key, key, from };
      if (from.baseId === null) added.push(row);
      else inBase.push({ row, at: order.indexOf(from.baseId) });
    }
    const shownRows = inBase.sort((a, b) => a.at - b.at).map(({ row }) => row);
    // What is added stands after what the draft has before it, as it will in the variant.
    for (const row of added) {
      const index = draft[section].findIndex((item) => item.key === row.key);
      const before = draft[section][index - 1]?.key;
      const place = shownRows.findIndex((other) => other.key === before);
      if (before !== undefined && place !== -1) shownRows.splice(place + 1, 0, row);
      else if (whole) shownRows.unshift(row);
      else shownRows.push(row);
    }
    const latest = draft[section].filter((item) => !listed.has(item.key));
    return [...shownRows, ...latest.map(({ key }): EditorRow => ({ id: key, key, from: null }))];
  };

  /**
   * Put one of the base's lines or steps in the draft, to change it, paired with the one it is from. It
   * goes before the next one of the base's the draft lists: what is added goes after what is before it.
   */
  const take = (section: Section, baseId: string, focus: boolean) => {
    const order = baseOrder(section);
    const baseOf = new Map(
      rows[section].flatMap(({ draftIndex, baseId: id }) => {
        const key = draftIndex === null ? undefined : at?.[section][draftIndex];
        return key !== undefined && id !== null ? [[key, id] as const] : [];
      }),
    );
    for (const [key, id] of opened) baseOf.set(key, id);
    const after = draft[section].findIndex(({ key }) => {
      const id = baseOf.get(key);
      return id !== undefined && order.indexOf(id) > order.indexOf(baseId);
    });
    const place = after === -1 ? draft[section].length : after;
    const key = newKey();
    if (section === 'lines') {
      const line = baseLines.get(baseId);
      if (line === undefined) return;
      update({ ...draft, lines: draft.lines.toSpliced(place, 0, { ...line, key }) });
    } else {
      const text = shown.proposal.base_steps.find((step) => step.id === baseId)?.text ?? '';
      const from = base.steps.find((step) => step.text.trim() === text);
      const { duration, temperature, temperatureUnit } = from ?? emptyStep();
      const step = { ...emptyStep(), key, text, duration, temperature, temperatureUnit };
      update({ ...draft, steps: draft.steps.toSpliced(place, 0, step) });
    }
    setOpened((was) => new Map(was).set(key, baseId));
    if (focus) {
      setRowOpen(key, true);
      focusNext(inputId(`${section}.${key}.${FIRST_FIELD[section]}`));
    }
  };
  const remove = (section: Section, key: string) => {
    form.removeItem(
      section,
      draft[section].findIndex((item) => item.key === key),
      section === 'lines' ? removeLine(draft, key) : removeStep(draft, key),
    );
    setOpened((was) => new Map([...was].filter(([other]) => other !== key)));
    focusNext(addId(section));
  };
  const add = (section: Section) => {
    const item = section === 'lines' ? emptyLine() : emptyStep();
    setRowOpen(item.key, true);
    focusNext(inputId(`${section}.${item.key}.${FIRST_FIELD[section]}`));
    update({ ...draft, [section]: [...draft[section], item] });
  };

  const list = (section: Section) => {
    const noun = section === 'lines' ? 'Ingredient' : 'Step';
    const kind = section === 'lines' ? 'line' : 'step';
    return (
      <ol className="change-rows">
        {rowsOf(section).map(({ id, key, from }, place) => {
          const label = `${noun} ${place + 1}`;
          if (key === null) {
            const text = from?.before ?? '';
            const common = { id, label, words: text };
            return from?.status === 'removed' ? (
              <LeftOutRow key={id} {...common} onRestore={() => take(section, from.baseId!, true)}>
                <bdi>{text}</bdi>
              </LeftOutRow>
            ) : (
              <ReadRow key={id} {...common} onChange={() => take(section, from!.baseId!, true)}>
                <bdi>{text}</bdi>
              </ReadRow>
            );
          }
          const index = draft[section].findIndex((item) => item.key === key);
          const item = draft[section][index]!;
          const words =
            section === 'lines' ? lineText(item as LineDraft, units) : (item as StepDraft).text;
          const isAdded = from === null || from.status === 'added';
          const mark = from === null ? 'added' : MARKS[from.status];
          const empty =
            section === 'lines' ? (item as LineDraft).item === null : words.trim() === '';
          const said = words.trim() || `the new ${section === 'lines' ? 'ingredient' : 'step'}`;
          const close = () => {
            setRowOpen(key, false);
            focusNext(changeButtonId(id));
          };
          if (!open.has(key) && !empty)
            return (
              <ReadRow
                key={id}
                id={id}
                label={label}
                words={said}
                added={isAdded}
                mark={mark}
                note={from?.before && mark === 'changed' ? <>Was: {from.before}</> : undefined}
                onChange={() => {
                  setRowOpen(key, true);
                  focusNext(inputId(`${section}.${key}.${FIRST_FIELD[section]}`));
                }}
                onRemove={isAdded || whole ? () => remove(section, key) : undefined}
              >
                <bdi>{words}</bdi>
              </ReadRow>
            );
          const placed = from?.draftIndex ?? null;
          return (
            <ChangeCard
              key={id}
              label={label}
              words={said}
              mark={mark}
              was={mark === 'changed' ? (from?.before ?? undefined) : undefined}
              // Without its line in a list of changes, the base's stands; a whole recipe would lack it.
              onUndo={!isAdded && !whole ? () => remove(section, key) : undefined}
              onClose={empty ? undefined : close}
              onRemove={isAdded || whole ? () => remove(section, key) : undefined}
            >
              {section === 'lines' ? (
                <LineFields
                  form={form}
                  line={item as LineDraft}
                  index={index}
                  units={units}
                  catalogue={catalogue}
                  readQuantity={readQuantity}
                  lineHint={(line, choose) => (
                    <LineReview
                      line={line}
                      choose={choose}
                      current={current}
                      review={review}
                      amounts={amounts}
                      aliases={aliases}
                      names={names}
                      units={units}
                      catalogue={catalogue}
                    />
                  )}
                />
              ) : (
                <StepFields form={form} step={item as StepDraft} index={index} units={units} />
              )}
              {placed !== null && at?.[section][placed] === key && (
                <details className="fix-pairing">
                  <summary>
                    {isAdded ? `Instead of one of the recipe’s?` : 'Wrong pairing?'}
                  </summary>
                  <PairSelect
                    kind={kind}
                    proposal={shown.proposal}
                    picked={(section === 'lines' ? pairs.lines : pairs.steps).get(placed)}
                    onPick={(choice) => onPair(kind, placed, choice)}
                  />
                </details>
              )}
            </ChangeCard>
          );
        })}
      </ol>
    );
  };

  return (
    <div className="recipe-form bundle-editor" role="group" aria-label="Edit this variant">
      <div className="field">
        <label htmlFor={inputId('title')}>Variant name</label>
        <input
          type="text"
          id={inputId('title')}
          dir="auto"
          value={draft.title}
          aria-invalid={tooLong !== null || undefined}
          aria-describedby={tooLong !== null ? nameErrorId : undefined}
          onChange={(event) => update({ ...draft, title: event.target.value })}
        />
        {tooLong !== null && (
          <span id={nameErrorId} className="field-error">
            {tooLong}
          </span>
        )}
      </div>
      <h3>Ingredients</h3>
      {list('lines')}
      <button type="button" id={addId('lines')} className="add" onClick={() => add('lines')}>
        Add an ingredient
      </button>
      <h3>Method</h3>
      {list('steps')}
      <button type="button" id={addId('steps')} className="add" onClick={() => add('steps')}>
        Add a step
      </button>
      {failed ? (
        <p role="alert" className="inline-error">
          {progress.note?.text}{' '}
          <button type="button" className="link-button" onClick={() => void progress.save()}>
            Try again
          </button>
        </p>
      ) : (
        <p role="status" className="muted small">
          {progress.unsaved ? 'Keeping your changes…' : 'Your changes are kept.'}
        </p>
      )}
      <div className="bundle-buttons">
        <button type="button" className="primary" onClick={() => void onDone()}>
          Done editing
        </button>
        <Link to={`/imports/${job.id}`} className="button-link" onClick={onOpenReview}>
          Open its full review
        </Link>
      </div>
      <p className="muted small">
        Its times, servings, tags and photo are in its full review, and saving it as a recipe of its
        own.
      </p>
    </div>
  );
}

const addId = (section: Section) => `add-variant-${section}`;

const keysOf = (draft: RecipeDraft): Record<Section, string[]> => ({
  lines: draft.lines.map((line) => line.key),
  steps: draft.steps.map((step) => step.key),
});

/** A line in a few words: its amount, what it uses, and the rest. */
function lineText(line: LineDraft, units: readonly UnitOut[]): string {
  const { amount, name, note } = lineWords(line, units, NO_NAMES);
  return [[amount, name].filter(Boolean).join(' '), note].filter(Boolean).join(', ');
}
