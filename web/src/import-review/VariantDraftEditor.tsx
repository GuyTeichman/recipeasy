import { type RefObject, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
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
  textLengthProblems,
  titleProblem,
} from '../recipe-form/draft';
import { fieldTools, type FormTools, inputId } from '../recipe-form/formTools';
import { recipeWithVariant } from '../recipe-form/lineLabel';
import { LineFields } from '../recipe-form/LinesSection';
import { readQuantity } from '../recipe-form/readQuantity';
import { StepFields } from '../recipe-form/StepsSection';
import { useCatalogue } from '../recipe-form/useCatalogue';
import { useKnownTags } from '../recipe-form/useKnownTags';
import { useRecipeForm } from '../recipe-form/useRecipeForm';
import { ChangeCard, LeftOutRow, ReadRow, type RowMark } from '../variant/ChangeRows';
import { changeButtonId } from '../variant/rowIds';
import { lineWords } from '../variant/rows';
import { SubRecipeVariantSelect } from '../variant/SubRecipeVariantSelect';
import { showSubRecipeSize } from '../recipe-form/showSubRecipeSize';
import { useVariantNames } from '../variant/useVariantNames';
import { ChangedElsewhere } from './ChangedElsewhere';
import { useFocusAfter } from './focusInput';
import { FRESH, storedChoices, updateChoices } from './choices';
import { LineReview } from './LineReview';
import { reviewFromImport } from './review';
import { reviewNotes } from './reviewNotes';
import { type KnownNames, useAliasOffers } from './useAliasOffers';
import { useQuantityChecks } from './useQuantityChecks';
import { useSaveProgress } from './useSaveProgress';
import {
  baseIdentity,
  type KeyedDraft,
  movedPairs,
  pairedWith,
  type ProposalRow,
  proposalRows,
  rePaired,
  type RowStatus,
  type StoredPair,
  usesVariants,
} from './variantProposal';
import { PairSelect } from './VariantSave';

/** Whether all that was typed is stored: being stored, refused, or held as the draft changed elsewhere. */
export type EditorState = 'kept' | 'saving' | 'refused' | 'changed';

/** Pairs one of a proposal's draft lines or steps, by its place, as `PairSelect` words the choice. */
export type PairChoice = (kind: 'line' | 'step', draftIndex: number, choice: string) => void;

type Section = 'lines' | 'steps';
const NO_NAMES: ReadonlyMap<string, string> = new Map();
const FIRST_FIELD = { lines: 'quantity_text', steps: 'text' } as const;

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
  shown: latest,
  stored,
  base,
  names,
  recipeTitles,
  known,
  units,
  pairRef,
  onState,
  flushRef,
  onDone,
  onReload,
  onOpenReview,
}: {
  job: ImportJobOut;
  /** The last proposal, the draft it was made from, and that draft's version. */
  shown: { proposal: VariantProposalOut; draft: Draft; version: string };
  /** The cook's pairings, as kept (choices.ts). */
  stored: readonly StoredPair[];
  base: RecipeDraft;
  names: ReadonlyMap<string, string>;
  recipeTitles: ReadonlyMap<string, string>;
  known: KnownNames;
  units: readonly UnitOut[];
  /** Set to what pairs one of the lines or steps of the proposal shown, as its draft is by now. */
  pairRef: RefObject<PairChoice | null>;
  onState: (state: EditorState) => void;
  /** Set to what stores the last change, for a page that is left. */
  flushRef: RefObject<() => Promise<boolean>>;
  onDone: () => Promise<void>;
  /** Start afresh from the draft as it is now; false if it could not be fetched. */
  onReload: () => Promise<boolean>;
  onOpenReview: () => void;
}) {
  const catalogue = useCatalogue(undefined, { variants: true });
  const knownTags = useKnownTags();
  const [{ draft: initial, review }] = useState(() => {
    const read = reviewFromImport(job.draft, names, job.offered_recipes, recipeTitles);
    // Only what could not be read is marked here: a model is never sure, so "medium" tells nothing.
    const marks = Object.entries(read.review.marks).filter(([, level]) => level === 'low');
    return { ...read, review: { ...read.review, marks: Object.fromEntries(marks) } };
  });
  const [current, setCurrent] = useState(initial);
  const variantNames = useVariantNames(
    usesVariants(latest.draft) || current.lines.some((line) => line.item?.variantId !== undefined),
  );
  const [checked, setChecked] = useState<ReadonlySet<string>>(new Set());
  const notes = reviewNotes(review, initial, current, checked, (paths) =>
    setChecked((was) => new Set([...was, ...paths])),
  );
  const { form: tools } = useRecipeForm({
    initial,
    onSubmit: async () => undefined,
    onDraftChange: setCurrent,
    fieldNotes: notes,
    knownTags,
  });
  // An imported text over its cap is never cut (#365): it is shown beside its field, as the review shows
  // it, not only once the variant's save is refused. Nothing here is stored yet, so nothing is kept.
  const form: FormTools = {
    ...tools,
    ...fieldTools({ ...tools.errors, ...textLengthProblems(tools.draft) }, notes),
  };
  const { draft, update, focusNext } = form;
  const tooLong = titleProblem(draft.title);
  const nameErrorId = `${inputId('title')}-error`;
  const aliases = useAliasOffers(
    review,
    known,
    { importId: job.id, draft: current, kept: true },
    units,
  );
  const amounts = useQuantityChecks(current);

  // The form's keys of each version of the draft, as proposals name its lines and steps by place.
  const [places, setPlaces] = useState<ReadonlyMap<string, Record<Section, string[]>>>(
    () => new Map([[job.updated_at, keysOf(initial)]]),
  );
  // The draft as last stored, by key. The cook's pairings are kept by what their lines are, which an edit
  // changes: each time it is stored they follow their keys (`movedPairs`), whatever proposal is on its way.
  const [kept, setKept] = useState<KeyedDraft>(() => ({
    draft: job.draft!,
    keys: keysOf(initial),
  }));
  const keptRef = useRef(kept); // for saves that follow one another between two renders
  // Base lines opened here, by key: `opened` for as long as the editor is, `added` until they are stored.
  const [opened, setOpened] = useState<ReadonlyMap<string, string>>(new Map());
  const addedRef = useRef<Map<string, Pick<StoredPair, 'kind' | 'base'>>>(new Map());
  const keepPairs = (out: ImportJobOut, sent: RecipeDraft) => {
    const now: KeyedDraft = { draft: out.draft!, keys: keysOf(sent) };
    setPlaces((was) => new Map(was).set(out.updated_at, now.keys));
    const choices = storedChoices()[job.id] ?? FRESH;
    // Pairings against a saved recipe picked on its own page are not for this base.
    const had = choices.base === null ? choices.pairs : [];
    if (had.length > 0 || addedRef.current.size > 0)
      updateChoices(job.id, {
        base: null,
        pairs: movedPairs(had, keptRef.current, now, addedRef.current),
      });
    const sentKeys = new Set([...now.keys.lines, ...now.keys.steps]);
    addedRef.current = new Map([...addedRef.current].filter(([key]) => !sentKeys.has(key)));
    keptRef.current = now;
    setKept(now);
  };

  const progress = useSaveProgress(
    job,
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
  // The proposal's lines are the form's only for a draft this form stored or opened on; while another is
  // on its way, or the draft was changed elsewhere, the last such one stays.
  const keysAt = (version: string) =>
    places.get(version) ?? (version === progress.sameAs ? kept.keys : undefined);
  const [last, setLast] = useState(latest);
  const isOurs = keysAt(latest.version) !== undefined;
  if (isOurs && (last.version !== latest.version || last.proposal !== latest.proposal))
    setLast(latest);
  const shown = isOurs ? latest : last;
  const at = keysAt(shown.version);

  const pair: PairChoice = (kind, draftIndex, choice) => {
    const section = kind === 'line' ? 'lines' : 'steps';
    const key = at?.[section][draftIndex];
    const now = keptRef.current;
    const index = key === undefined ? -1 : now.keys[section].indexOf(key);
    if (index < 0) return;
    const choices = storedChoices()[job.id] ?? FRESH;
    updateChoices(job.id, {
      base: null,
      pairs: rePaired(
        choices.base === null ? choices.pairs : [],
        now.draft,
        shown.proposal,
        kind,
        index,
        choice,
      ),
    });
  };
  useEffect(() => {
    pairRef.current = pair;
  });
  useEffect(() => {
    const ref = pairRef;
    return () => {
      ref.current = null;
    };
  }, [pairRef]);

  const failed = (progress.note?.failed ?? false) && !progress.changed;
  const state: EditorState = progress.changed
    ? 'changed'
    : !progress.unsaved
      ? 'kept'
      : failed
        ? 'refused'
        : 'saving';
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
  // In the same commit: after a paint, focus would first drop to the page as the button goes.
  useLayoutEffect(() => document.getElementById(inputId('title'))?.focus(), []);
  useFocusAfter(progress.changed, () => document.getElementById(inputId('title')));

  const [open, setOpen] = useState<ReadonlySet<string>>(new Set());
  const setRowOpen = (key: string, now: boolean) =>
    setOpen((was) => new Set(now ? [...was, key] : [...was].filter((other) => other !== key)));

  const whole = shown.proposal.draft_holds !== 'changes_only';
  const rows = proposalRows(shown.proposal, shown.draft, names, recipeTitles, variantNames);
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
    const kind = section === 'lines' ? 'line' : 'step';
    const from = baseIdentity(shown.proposal, kind, baseId);
    if (from !== undefined) addedRef.current.set(key, { kind, base: from });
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
    addedRef.current.delete(key);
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
            section === 'lines'
              ? lineText(item as LineDraft, units, variantNames)
              : (item as StepDraft).text;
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
                  subRecipeVariant={(line, label, onChange) => (
                    <SubRecipeVariantSelect line={line} label={label} onChange={onChange} />
                  )}
                  subRecipeSize={showSubRecipeSize}
                  amountsAsTyped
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
                    picked={pairedWith(
                      stored,
                      kept.draft,
                      shown.proposal,
                      kind,
                      kept.keys[section].indexOf(key),
                    )}
                    onPick={(choice) => pair(kind, placed, choice)}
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
      {progress.changed && (
        <ChangedElsewhere typed={progress.unsaved} onReload={onReload} onKeep={progress.keep} />
      )}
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
      <button type="button" id={addId('lines')} className="button" onClick={() => add('lines')}>
        Add an ingredient
      </button>
      <h3>Method</h3>
      {list('steps')}
      <button type="button" id={addId('steps')} className="button" onClick={() => add('steps')}>
        Add a step
      </button>
      {failed ? (
        <p role="alert" className="notice notice-error">
          {progress.note?.text}{' '}
          <button type="button" className="button quiet" onClick={() => void progress.save()}>
            Try again
          </button>
        </p>
      ) : progress.changed ? null : (
        // Not announced: there is one after every change.
        <p className="muted small">
          {progress.unsaved ? 'Keeping your changes…' : 'Your changes are kept.'}
        </p>
      )}
      <div className="bundle-buttons">
        <button type="button" className="button primary" onClick={() => void onDone()}>
          Done editing
        </button>
        <Link to={`/imports/${job.id}`} className="button" onClick={onOpenReview}>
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
function lineText(
  line: LineDraft,
  units: readonly UnitOut[],
  variantNames: ReadonlyMap<string, string>,
): string {
  // Named as the proposal's own lines beside it are: "Ganache (Vegan ganache)".
  const item = line.item && {
    kind: line.item.kind,
    id: line.item.id,
    name: recipeWithVariant(line.item.name, line.item.variantId, variantNames),
  };
  const { amount, name, note } = lineWords({ ...line, item }, units, NO_NAMES);
  return [[amount, name].filter(Boolean).join(' '), note].filter(Boolean).join(', ');
}
