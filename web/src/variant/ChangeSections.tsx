import { type ReactNode, useLayoutEffect, useRef, useState } from 'react';
import type { RecipeOut, UnitOut } from '../api/generated/recipeasy.schemas';
import {
  emptyLine,
  emptyTag,
  insertLine,
  type LineDraft,
  type RecipeDraft,
  removeLine,
  removeStep,
  type StepDraft,
  wantsMeasuredWeight,
} from '../recipe-form/draft';
import { RECIPE_FIELDS, type RecipePath } from '../recipe-form/fields';
import { type FormTools, inputId } from '../recipe-form/formTools';
import { ItemActions } from '../recipe-form/ItemActions';
import { AddLineNear, type LineParts, LineFields } from '../recipe-form/LinesSection';
import { lineLabel } from '../recipe-form/lineLabel';
import { InsertStep, StepFields } from '../recipe-form/StepsSection';
import { TagRow } from '../recipe-form/TagsSection';
import { TextField } from '../recipe-form/TextField';
import type { KnownTags } from '../recipe-form/useKnownTags';
import { ChangeCard, LeftOutRow, ReadRow, RowBadge, type RowMark, WasLine } from './ChangeRows';
import { changeButtonId, removeButtonId, restoreButtonId } from './rowIds';
import {
  bringBack,
  type Follow,
  refollow,
  undoChange,
  lineWords,
  rowOrder,
  type RowSection,
  stepWords,
} from './rows';

/** What the variant's sections work with: its form, its base, and what its patch changes now. */
export interface VariantForm {
  form: FormTools;
  /** The base, and what still follows it. */
  follow: Follow;
  /** The base's and the added lines and steps the patch changes, by id. */
  touched: ReadonlySet<string>;
  /** Of those, steps changed only because they used something left out. */
  dependents: ReadonlySet<string>;
  /** Lines and steps a change under "Needs review" was pointed at, and what it does to them. */
  pointed: ReadonlyMap<string, RowMark>;
  /** Say that this line, step (by id) or detail (by name) follows the base again. */
  forget: (target: string) => void;
}

const FIRST_FIELD = { lines: 'quantity_text', steps: 'text' } as const;
const rowId = (section: RowSection, key: string) => `row-${section}-${key}`;

/**
 * The rows of a section and what their buttons do. Open rows stay open while typed in, even when what
 * is typed makes them the base's again; one with an error opens, so the error is seen.
 */
function useRows(section: RowSection, variant: VariantForm) {
  const { form, follow, touched, pointed, forget } = variant;
  const { baseDraft } = follow;
  const { draft, errors, update, focusNext, removeItem } = form;
  const items: { key: string }[] = draft[section];
  const baseItems: { key: string }[] = baseDraft[section];
  const inBase = new Set(baseItems.map((item) => item.key));
  const inDraft = new Set(items.map((item) => item.key));
  const changed = (key: string) => inBase.has(key) && inDraft.has(key) && touched.has(key);

  const pointedMark = (key: string) => (inDraft.has(key) ? pointed.get(key) : undefined);

  const [open, setOpen] = useState<ReadonlySet<string>>(
    () => new Set(items.map((item) => item.key).filter(changed)),
  );
  const [seenErrors, setSeenErrors] = useState(errors);
  const withErrors = Object.keys(errors).flatMap((path) => {
    const [at, key] = path.split('.');
    return at === section && key !== undefined ? [key] : [];
  });
  if (errors !== seenErrors) {
    setSeenErrors(errors);
    if (withErrors.some((key) => !open.has(key))) setOpen(new Set([...open, ...withErrors]));
  }
  // The rows as shown when an item was last left out, and the draft as it was before each was.
  const [before, setBefore] = useState<readonly string[]>([]);
  const [leftFrom, setLeftFrom] = useState<ReadonlyMap<string, RecipeDraft>>(new Map());

  // Opening and closing a row changes only what is shown here, so the form does not render to focus it.
  // A layout effect, as the form's own is (useRecipeForm).
  const focusSoon = useRef<string | null>(null);
  useLayoutEffect(() => {
    if (focusSoon.current !== null) document.getElementById(focusSoon.current)?.focus();
    focusSoon.current = null;
  });

  const order = rowOrder([...inDraft], [...inBase], before);
  const isOpen = (key: string) => open.has(key) || changed(key) || withErrors.includes(key);
  const without = (key: string) =>
    section === 'lines' ? removeLine(draft, key) : removeStep(draft, key);
  const setRowOpen = (key: string, now: boolean) =>
    setOpen((current) => new Set(now ? [...current, key] : [...current].filter((k) => k !== key)));
  /** Where focus goes on a row: its first input, or its first button. */
  const focusRow = (key: string | undefined) =>
    focusNext(
      key === undefined
        ? `add-${section}`
        : !inDraft.has(key)
          ? restoreButtonId(rowId(section, key))
          : isOpen(key)
            ? inputId(`${section}.${key}.${FIRST_FIELD[section]}`)
            : changeButtonId(rowId(section, key)),
    );

  return {
    order,
    inBase,
    inDraft,
    changed,
    /** What a change under "Needs review" does to a row, and the words for it. */
    pointedMark,
    pointedNote: (key: string) => pointedMark(key) && 'By the change under “Needs review”.',
    isOpen,
    openRow: (key: string) => {
      setRowOpen(key, true);
      focusSoon.current = inputId(`${section}.${key}.${FIRST_FIELD[section]}`);
    },
    closeRow: (key: string) => {
      setRowOpen(key, false);
      focusSoon.current = changeButtonId(rowId(section, key));
    },
    /** Open a row just added, where the form focuses it. */
    opened: (key: string) => setRowOpen(key, true),
    leaveOut: (key: string) => {
      setBefore(order);
      setLeftFrom((current) => new Map(current).set(key, draft));
      setRowOpen(key, false);
      removeItem(
        section,
        items.findIndex((item) => item.key === key),
        without(key),
      );
      focusNext(restoreButtonId(rowId(section, key)));
    },
    /** Take an added row off for good. */
    removeAdded: (key: string) => {
      const at = order.indexOf(key);
      removeItem(
        section,
        items.findIndex((item) => item.key === key),
        without(key),
      );
      focusRow(order[at + 1] ?? order[at - 1]);
    },
    undo: (key: string) => {
      forget(key);
      setRowOpen(key, false);
      update(undoChange(section, key, draft, follow), `${section}.${key}`);
      focusNext(changeButtonId(rowId(section, key)));
    },
    restore: (key: string) => {
      forget(key);
      update(bringBack(section, key, { draft, follow, order, leftFrom: leftFrom.get(key) }));
      focusNext(changeButtonId(rowId(section, key)));
    },
  };
}

/** A line's words on its row: the amount first, in bold. */
function LineText({ words: { amount, name, note } }: { words: ReturnType<typeof lineWords> }) {
  return (
    <>
      {amount && (
        <>
          <strong>
            <bdi>{amount}</bdi>
          </strong>{' '}
        </>
      )}
      <bdi>{name}</bdi>
      {note && (
        <span className="muted">
          , <bdi>{note}</bdi>
        </span>
      )}
    </>
  );
}

const flat = ({ amount, name, note }: ReturnType<typeof lineWords>) =>
  [[amount, name].filter(Boolean).join(' '), note].filter(Boolean).join(', ');

/** The base's ingredient lines with the variant's changes marked in place, and adding one. */
export function VariantLines({
  variant,
  variantNames,
  ...parts
}: {
  variant: VariantForm;
  /** Names of sub-recipes' variants, by id. */
  variantNames: ReadonlyMap<string, string>;
} & LineParts) {
  const { form } = variant;
  const { baseDraft } = variant.follow;
  const { draft, update, focusNext, move } = form;
  const rows = useRows('lines', variant);
  // Retyping a rescaled line's amount ends its rescale, and typing it back brings it back: the steps
  // that take an amount of the line read accordingly.
  const { follow } = variant;
  const lineForm: FormTools = {
    ...form,
    update: (next, ...paths) =>
      update(refollow({ draft: form.latest(), follow }, { draft: next, follow }), ...paths),
  };
  const words = (line: LineDraft) => lineWords(line, parts.units, variantNames);
  const baseLines = new Map(baseDraft.lines.map((line) => [line.key, line]));
  const draftLines = new Map(draft.lines.map((line, index) => [line.key, { line, index }]));

  /** An empty line just above or below another, in its group: the patch's `after_line_id` places it. */
  const insert = (key: string, where: 'above' | 'below') => {
    const next = insertLine(draft, key, where);
    rows.opened(next.key);
    focusNext(inputId(`lines.${next.key}.quantity_text`));
    update(next.draft);
  };
  const groups = rows.order.map((key) =>
    (draftLines.get(key)?.line ?? baseLines.get(key)!).groupLabel.trim(),
  );
  return (
    <section className="change-section" aria-labelledby="ingredients-heading">
      <h2 id="ingredients-heading">Ingredients</h2>
      {rows.order.length === 0 && <p className="muted">No ingredients yet.</p>}
      <ol className="change-rows">
        {rows.order.flatMap((key, place) => {
          const at = draftLines.get(key);
          const baseLine = baseLines.get(key);
          const line = at?.line ?? baseLine!;
          const said = flat(words(line)) || 'the new ingredient';
          const label = at ? `Ingredient ${at.index + 1}` : `Left out: ${said}`;
          const text = <LineText words={words(line)} />;
          const heading = groups[place] !== (groups[place - 1] ?? '') && (
            <li key={`group-${key}`} className="change-group">
              <bdi>{groups[place] || 'No group'}</bdi>
            </li>
          );
          return [heading, row()];

          function row() {
            const common = { id: rowId('lines', key), label, words: said };
            if (at === undefined) {
              return (
                <LeftOutRow key={key} {...common} onRestore={() => rows.restore(key)}>
                  {text}
                </LeftOutRow>
              );
            }
            const added = baseLine === undefined;
            if (!rows.isOpen(key)) {
              return (
                <ReadRow
                  key={key}
                  {...common}
                  added={added}
                  mark={added ? 'added' : rows.pointedMark(key)}
                  note={rows.pointedNote(key)}
                  onChange={() => rows.openRow(key)}
                  onRemove={() => (added ? rows.removeAdded(key) : rows.leaveOut(key))}
                >
                  {text}
                </ReadRow>
              );
            }
            const changed = rows.changed(key);
            const was = baseLine && [
              flat(words(baseLine)),
              baseLine.groupLabel !== line.groupLabel &&
                `(${baseLine.groupLabel ? `in ${baseLine.groupLabel}` : 'in no group'})`,
            ];
            return (
              <ChangeCard
                key={key}
                label={label}
                words={said}
                mark={added ? 'added' : changed ? 'changed' : rows.pointedMark(key)}
                was={changed && was ? was.filter(Boolean).join(' ') : undefined}
                note={rows.pointedNote(key)}
                onUndo={changed ? () => rows.undo(key) : undefined}
                onClose={!changed && line.item !== null ? () => rows.closeRow(key) : undefined}
                onRemove={added ? undefined : () => rows.leaveOut(key)}
              >
                <LineFields
                  form={lineForm}
                  line={line}
                  index={at.index}
                  {...parts}
                  group="shown"
                  baseAmount={baseLine?.quantityText}
                  actions={
                    <>
                      <AddLineNear
                        label={`line ${at.index + 1}`}
                        onAdd={(where) => insert(key, where)}
                      />
                      {/* Only an added line moves: the patch keeps the base's own lines in its order. */}
                      {added && (
                        <ItemActions
                          idBase={inputId(`lines.${key}`)}
                          label={`line ${at.index + 1}`}
                          index={at.index}
                          count={draft.lines.length}
                          onMove={(delta) => move('lines', at.index, delta, key)}
                          onRemove={() => rows.removeAdded(key)}
                        />
                      )}
                    </>
                  }
                />
              </ChangeCard>
            );
          }
        })}
      </ol>
      <button
        type="button"
        id="add-lines"
        className="add"
        onClick={() => {
          const line = emptyLine();
          rows.opened(line.key);
          focusNext(inputId(`lines.${line.key}.quantity_text`));
          update({ ...draft, lines: [...draft.lines, line] });
        }}
      >
        Add an ingredient
      </button>
    </section>
  );
}

/** What a base step uses, in words, for "Was": only said when that is what the variant changed. */
function usedWords(step: StepDraft, baseDraft: RecipeDraft, units: readonly UnitOut[]): string {
  const portion = (key: string, name: string) =>
    step.portions[key]?.trim() ? `${step.portions[key].trim()} of ${name}` : name;
  const used = [
    ...step.inputLineKeys.flatMap((key) => {
      const index = baseDraft.lines.findIndex((line) => line.key === key);
      return index === -1 ? [] : [portion(key, lineLabel(baseDraft.lines[index]!, index, units))];
    }),
    ...step.inputStepKeys.flatMap((key) => {
      const index = baseDraft.steps.findIndex((other) => other.key === key);
      return index === -1 ? [] : [portion(key, `the original’s step ${index + 1}`)];
    }),
  ];
  return used.length > 0 ? `uses ${used.join(', ')}` : 'uses nothing listed';
}

/** The base's steps with the variant's changes marked in place, and adding one, at the end or between. */
export function VariantSteps({
  variant,
  units,
  onInsert,
}: {
  variant: VariantForm;
  units: readonly UnitOut[];
  /** Insert an empty step at this place among the variant's steps and focus it; returns its key. */
  onInsert: (index: number) => string;
}) {
  const { form, dependents } = variant;
  const { baseDraft } = variant.follow;
  const { draft, move } = form;
  const rows = useRows('steps', variant);
  const baseSteps = new Map(baseDraft.steps.map((step) => [step.key, step]));
  const draftSteps = new Map(draft.steps.map((step, index) => [step.key, { step, index }]));
  const insert = (index: number) => rows.opened(onInsert(index));
  const short = (text: string) => (text.length > 40 ? `${text.slice(0, 40).trimEnd()}…` : text);
  const shown = (step: StepDraft) => {
    const { text, facts } = stepWords(step);
    return (
      <>
        <bdi>{text}</bdi>
        {facts && <span className="muted"> {facts}</span>}
      </>
    );
  };

  return (
    <section className="change-section" aria-labelledby="method-heading">
      <h2 id="method-heading">Method</h2>
      {rows.order.length === 0 && <p className="muted">No steps yet.</p>}
      <ol className="change-rows change-steps">
        {rows.order.flatMap((key) => {
          const at = draftSteps.get(key);
          const baseStep = baseSteps.get(key);
          if (at === undefined) {
            const step = baseStep!;
            const said = `the step “${short(step.text)}”`;
            return [
              <LeftOutRow
                key={key}
                id={rowId('steps', key)}
                label={`Left out: ${short(step.text)}`}
                words={said}
                onRestore={() => rows.restore(key)}
              >
                {shown(step)}
              </LeftOutRow>,
            ];
          }
          const { step, index } = at;
          const label = `Step ${index + 1}`;
          const said = `step ${index + 1}`;
          const place = (
            <li key={`before-${key}`} className="change-insert">
              <InsertStep index={index} onInsert={insert} />
            </li>
          );
          const added = baseStep === undefined;
          if (!rows.isOpen(key)) {
            return [
              place,
              <ReadRow
                key={key}
                id={rowId('steps', key)}
                label={label}
                words={said}
                added={added}
                mark={added ? 'added' : rows.pointedMark(key)}
                note={rows.pointedNote(key)}
                onChange={() => rows.openRow(key)}
                onRemove={() => (added ? rows.removeAdded(key) : rows.leaveOut(key))}
              >
                {index + 1}. {shown(step)}
              </ReadRow>,
            ];
          }
          const changed = rows.changed(key);
          return [
            place,
            <ChangeCard
              key={key}
              label={label}
              words={said}
              mark={added ? 'added' : changed ? 'changed' : rows.pointedMark(key)}
              was={changed && baseStep ? wasStep(baseStep, step) : undefined}
              note={
                rows.pointedNote(key) ??
                (changed &&
                  dependents.has(key) &&
                  'Marked because it used what you left out: the variant keeps its own version of this step. Undo makes it follow the original.')
              }
              onUndo={changed ? () => rows.undo(key) : undefined}
              onClose={!changed && step.text.trim() ? () => rows.closeRow(key) : undefined}
              onRemove={added ? undefined : () => rows.leaveOut(key)}
            >
              <StepFields form={form} step={step} index={index} units={units} />
              {added && (
                <ItemActions
                  idBase={inputId(`steps.${key}`)}
                  label={said}
                  index={index}
                  count={draft.steps.length}
                  onMove={(delta) => move('steps', index, delta, key)}
                  onRemove={() => rows.removeAdded(key)}
                />
              )}
            </ChangeCard>,
          ];
        })}
      </ol>
      <button
        type="button"
        id="add-steps"
        className="add"
        onClick={() => insert(draft.steps.length)}
      >
        Add a step
      </button>
    </section>
  );

  /** The base's step in words; what it used only where its words alone would read the same. */
  function wasStep(baseStep: StepDraft, step: StepDraft): ReactNode {
    const { text, facts } = stepWords(baseStep);
    const now = stepWords(step);
    const same = text === now.text && facts === now.facts;
    return [text, facts, same && usedWords(baseStep, baseDraft, units)].filter(Boolean).join(' · ');
  }
}

/** One detail the variant may set for itself: its input, and once it differs, the base's and a way back. */
function DetailField({
  path,
  changed,
  was,
  onUndo,
  children,
}: {
  path: RecipePath;
  changed: boolean;
  was: string;
  onUndo: () => void;
  children: ReactNode;
}) {
  return (
    <div className="change-detail" role="group" aria-label={RECIPE_FIELDS[path].name}>
      {children}
      {changed && (
        <div className="change-detail-mark">
          <RowBadge mark="changed" />
          <WasLine>{was}</WasLine>
          <button
            type="button"
            className="link-button"
            aria-label={`Undo the change to the ${RECIPE_FIELDS[path].name}`}
            onClick={onUndo}
          >
            Undo
          </button>
        </div>
      )}
    </div>
  );
}

const number = { inputMode: 'numeric', className: 'narrow' } as const;
const decimal = { inputMode: 'decimal', className: 'narrow' } as const;

/** The base's times, complexity, servings and weight, each the variant's to change; and its yield, which is not. */
export function VariantDetails({
  variant,
  base,
  changed,
  units,
  children,
}: {
  variant: VariantForm;
  base: RecipeOut;
  /** The details the patch sets (`metaChanges`). */
  changed: ReadonlySet<RecipePath>;
  units: readonly UnitOut[];
  /** The variant's own fields, last. */
  children?: ReactNode;
}) {
  const { form, forget } = variant;
  const { baseDraft } = variant.follow;
  const { draft, update, focusNext, describedBy } = form;
  const weighNudge = wantsMeasuredWeight(draft, units);
  const detail = (paths: RecipePath[], unit: string, input: ReactNode) => {
    const path = paths[0]!;
    const was = paths.map((p) => baseDraft[RECIPE_FIELDS[p].prop].trim()).filter(Boolean);
    return (
      <DetailField
        path={path}
        changed={changed.has(path)}
        was={was.length > 0 ? `${was.join('–')}${unit}` : 'not set'}
        onUndo={() => {
          paths.forEach(forget);
          const fields = paths.map((p) => RECIPE_FIELDS[p].prop);
          update(
            { ...draft, ...Object.fromEntries(fields.map((prop) => [prop, baseDraft[prop]])) },
            ...paths,
          );
          focusNext(inputId(path));
        }}
      >
        {input}
      </DetailField>
    );
  };
  const makes =
    base.yield_quantity !== null
      ? [base.yield_quantity, base.yield_unit].filter(Boolean).join(' ')
      : base.yield_label;

  return (
    <section className="change-section" aria-labelledby="details-heading">
      <h2 id="details-heading">Details</h2>
      <div className="change-details">
        {detail(
          ['work_time_s'],
          ' min',
          <TextField form={form} path="work_time_s" label="Work time (min)" {...decimal} />,
        )}
        {detail(
          ['total_time_s'],
          ' min',
          <TextField form={form} path="total_time_s" label="Total time (min)" {...decimal} />,
        )}
        {detail(
          ['complexity'],
          '',
          <TextField form={form} path="complexity" label="Complexity (1–10)" {...number} />,
        )}
        {detail(
          ['servings_low', 'servings_high'],
          '',
          <div className="field-row">
            <TextField form={form} path="servings_low" label="Serves" {...number} />
            <TextField
              form={form}
              path="servings_high"
              label="to (optional)"
              aria-label="Serves up to (optional)"
              {...number}
            />
          </div>,
        )}
        {detail(
          ['measured_weight_g'],
          ' g',
          <TextField
            form={form}
            path="measured_weight_g"
            label="Weighs (g)"
            aria-describedby={
              [describedBy('measured_weight_g'), weighNudge && 'weigh-nudge']
                .filter(Boolean)
                .join(' ') || undefined
            }
            {...decimal}
          />,
        )}
      </div>
      {weighNudge && (
        <p id="weigh-nudge" className="field-hint">
          Weigh what it makes, so it can be used by amount in other recipes.
        </p>
      )}
      <p className="field-hint">
        Makes: <strong>{makes ? <bdi>{makes}</bdi> : 'not set'}</strong>, as the original recipe
        says. A variant cannot have a yield of its own yet.
      </p>
      {children}
    </section>
  );
}

/** The base's tags and the variant's own: the base's can be left out, others added. */
export function VariantTags({
  form,
  base,
  tagIds,
  knownTags,
}: {
  form: FormTools;
  base: RecipeOut;
  /** The stored id of each draft tag known to have one, by form key. */
  tagIds: ReadonlyMap<string, string>;
  knownTags: KnownTags;
}) {
  const { draft, update, focusNext } = form;
  // Tags the variant had when it opened are read; one added now is typed.
  const [typed, setTyped] = useState<ReadonlySet<string>>(new Set());
  const inBase = new Set(base.tags.map((tag) => tag.id));
  const inDraft = new Set(draft.tags.map((tag) => tag.key));
  // The base's tag left out and typed again is not left out; its input stays while it is open.
  const typedAgain = new Set(draft.tags.map((tag) => tagIds.get(tag.key)));
  const drop = (key: string) => ({ ...draft, tags: draft.tags.filter((tag) => tag.key !== key) });
  const added = draft.tags.filter((tag) => !inBase.has(tag.key));
  const id = (key: string) => `row-tags-${key}`;
  return (
    <section className="change-section" aria-labelledby="tags-heading">
      <h2 id="tags-heading">Tags</h2>
      {knownTags.failed && <p className="error">Could not load the tags.</p>}
      <ul className="change-rows">
        {base.tags.map((tag) =>
          inDraft.has(tag.id) ? (
            <ReadRow
              key={tag.id}
              id={id(tag.id)}
              label={tag.name}
              words={`the tag ${tag.name}`}
              onRemove={() => {
                update(drop(tag.id), `tags.${tag.id}`);
                focusNext(restoreButtonId(id(tag.id)));
              }}
            >
              <bdi>{tag.name}</bdi>
            </ReadRow>
          ) : typedAgain.has(tag.id) ? null : (
            <LeftOutRow
              key={tag.id}
              id={id(tag.id)}
              label={`Left out: ${tag.name}`}
              words={`the tag ${tag.name}`}
              onRestore={() => {
                update({
                  ...draft,
                  tags: [...draft.tags, { key: tag.id, name: tag.name, kind: tag.kind }],
                });
                focusNext(removeButtonId(id(tag.id)));
              }}
            >
              <bdi>{tag.name}</bdi>
            </LeftOutRow>
          ),
        )}
        {added
          .filter((tag) => !typed.has(tag.key))
          .map((tag) => (
            <ReadRow
              key={tag.key}
              id={id(tag.key)}
              label={tag.name}
              words={`the tag ${tag.name}`}
              added
              onRemove={() => {
                update(drop(tag.key), `tags.${tag.key}`);
                focusNext('add-tags');
              }}
            >
              <bdi>{tag.name}</bdi>
            </ReadRow>
          ))}
      </ul>
      <ul className="tag-edit-list">
        {draft.tags.map(
          (tag, index) =>
            typed.has(tag.key) && (
              <TagRow key={tag.key} form={form} tag={tag} index={index} knownTags={knownTags} />
            ),
        )}
      </ul>
      <button
        type="button"
        id="add-tags"
        className="add"
        onClick={() => {
          const tag = emptyTag();
          setTyped(new Set([...typed, tag.key]));
          update({ ...draft, tags: [...draft.tags, tag] });
          focusNext(inputId(`tags.${tag.key}.name`));
        }}
      >
        Add a tag
      </button>
    </section>
  );
}
