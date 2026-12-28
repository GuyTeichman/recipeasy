import { Fragment, type ReactNode, useEffect, useRef, useState } from 'react';
import { ItemSize, type UnitOut } from '../api/generated/recipeasy.schemas';
import { SIZE_LABELS } from './lineLabel';
import { AmountNote, type ReadQuantity } from './AmountNote';
import { amountAsTyped, tidyAmount, unitAfterTyping } from './amountText';
import {
  emptyLine,
  insertLine,
  type LineDraft,
  type LineItem,
  pickedItem,
  removeLine,
  textUnchanged,
  typedAmount,
} from './draft';
import { type FormTools, inputId } from './formTools';
import {
  headedLines,
  lineGroups,
  moveLine,
  nameGroup,
  type Naming,
  removeHeading,
  type Settled,
  settleHeading,
} from './groups';
import { type Catalogue, IngredientPicker } from './IngredientPicker';
import { ItemActions } from './ItemActions';
import type { RecipeFormProps } from './RecipeForm';
import { SubRecipeAmount } from './SubRecipeAmount';
import { amountMode, batchesOf, batchWord, type SizeSource, sizeState } from './amountSwitch';
import { UnitPicker } from './UnitPicker';
import { findUnit, isMultiple } from './units';
import { isolated } from '../text';

export type LineParts = Pick<
  RecipeFormProps,
  | 'units'
  | 'catalogue'
  | 'readQuantity'
  | 'subRecipeVariant'
  | 'subRecipeSize'
  | 'lineHint'
  | 'amountsAsTyped'
>;

/** What is said of a heading that went as the cook left it, until the next change to the groups. */
interface Gone {
  /** The lines it stood above, still a list of their own: none is drawn anew under a click. */
  keys: readonly string[];
  text: string;
}

function goneText({ why, name }: Settled): string {
  if (why === 'same') return `Two headings in a row were ${isolated(name)}: they are one now.`;
  const where = name === '' ? 'in no group' : `in ${isolated(name)}`;
  return `A heading needs a name. The lines under it are ${where} now.`;
}

const NONE: ReadonlySet<string> = new Set();

/**
 * The ingredient lines, each a card, in a list for each group under its heading; adding a line or a
 * heading. A group is only its lines' labels (groups.ts), so a new heading comes with a line under it.
 */
export function LinesSection({
  form,
  note,
  lineRow,
  proposedName,
  ...parts
}: {
  form: FormTools;
  note: ReactNode;
  /** What a line's ingredient box starts with, by line key: a pasted line's proposed name (#426). */
  proposedName?: (key: string) => string | undefined;
} & Pick<RecipeFormProps, 'lineRow'> &
  LineParts) {
  const { draft, errors, update, focusNext, removeItem, move } = form;
  const { lines } = draft;
  const [naming, setNaming] = useState<Naming | null>(null);
  const [gone, setGone] = useState<Gone | null>(null);
  // The lines whose "⋯" is open: kept here, as a line moved to another group is drawn anew there.
  const [open, setOpen] = useState<ReadonlySet<string>>(NONE);
  // Moving past a heading leaves a line where it was: what changed is said to who cannot see it.
  const [said, setSaid] = useState('');
  const headed = headedLines(lines, naming?.headed ?? NONE);
  const groups = lineGroups(lines, new Set([...headed, ...(gone?.keys ?? [])]));
  const amountId = (line: LineDraft) => inputId(`lines.${line.key}.quantity_text`);

  const relabel = (next: LineDraft[]) =>
    update(
      { ...draft, lines: next },
      ...next
        .filter((line, index) => line.groupLabel !== lines[index]?.groupLabel)
        .map((line) => `lines.${line.key}.group_label`),
    );
  const add = (withHeading: boolean) => {
    // Under the last heading, as it is shown; a new one has no name yet.
    const line = {
      ...emptyLine(),
      groupLabel: withHeading ? '' : (lines.at(-1)?.groupLabel ?? ''),
    };
    setGone(null);
    if (withHeading)
      setNaming({ key: line.key, from: null, headed: new Set([...headed, line.key]) });
    focusNext(withHeading ? headingId(line.key) : amountId(line));
    update({ ...draft, lines: [...lines, line] });
  };
  const insert = (key: string, where: 'above' | 'below') => {
    const next = insertLine(draft, key, where);
    setGone(null);
    focusNext(inputId(`lines.${next.key}.quantity_text`));
    update(next.draft);
  };
  const moveBy = (index: number, delta: -1 | 1) => {
    const { key } = lines[index]!;
    const next = moveLine(lines, index, delta);
    setGone(null);
    if (next.joined === null) {
      setSaid('');
      move('lines', index, delta, key);
    } else {
      setSaid(`Line ${index + 1} is now in ${next.joined || 'no group'}.`);
      relabel(next.lines);
      focusNext(`${inputId(`lines.${key}`)}-${delta < 0 ? 'up' : 'down'}`);
    }
  };
  const nameHeading = (line: LineDraft, name: string) => {
    // Every heading stays one of its own while it is typed, whatever it reads on the way.
    if (naming?.key !== line.key) setNaming({ key: line.key, from: line.groupLabel, headed });
    setGone(null);
    relabel(nameGroup(lines, line.key, name, headed));
  };
  const leaveHeading = (line: LineDraft) => {
    if (naming?.key !== line.key) return;
    setNaming(null);
    const settled = settleHeading(lines, naming);
    if (settled.why === null) return;
    const text = goneText(settled);
    setGone({ keys: settled.gone, text });
    setSaid(text);
    relabel(settled.lines);
  };

  return (
    <section className="form-section" aria-labelledby="ingredients-heading">
      <h2 id="ingredients-heading">Ingredients</h2>
      {note}
      {lines.length === 0 && <p className="muted">No ingredients yet.</p>}
      <div className="line-groups">
        {groups.map((group, groupIndex) => {
          const first = group[0]!;
          const start = lines.indexOf(first);
          const name = first.groupLabel.trim();
          const hasHeading = headed.has(first.key);
          return (
            // By place, not by its first line: a line put or moved above that one would draw the whole
            // group anew, losing what its lines hold unsaved (text typed in an ingredient box, unpicked).
            // The heading holds no state of its own, and each line is keyed by its own key in the list.
            <Fragment key={groupIndex}>
              {hasHeading && (
                <GroupHeading
                  form={form}
                  line={first}
                  index={start}
                  isNew={naming?.key === first.key && naming.from === null}
                  errorPath={group
                    .map((line) => `lines.${line.key}.group_label`)
                    .find((path) => path in errors)}
                  onName={(typed) => nameHeading(first, typed)}
                  onLeave={() => leaveHeading(first)}
                  onDone={() => document.getElementById(amountId(first))?.focus()}
                  onRemove={() => {
                    setNaming(null);
                    setGone(null);
                    relabel(removeHeading(lines, first.key, headed));
                    focusNext(amountId(first));
                  }}
                />
              )}
              {gone?.keys[0] === first.key && (
                <p className="group-heading group-gone" aria-hidden="true">
                  {gone.text}
                </p>
              )}
              <ol
                className="edit-list line-list"
                start={start + 1}
                aria-label={name || (hasHeading ? 'No group' : 'Ingredients')}
              >
                {group.map((line, place) => {
                  const index = start + place;
                  const editor = (
                    <LineFields
                      form={form}
                      line={line}
                      index={index}
                      {...parts}
                      initialQuery={proposedName?.(line.key)}
                      group="heading"
                      open={open.has(line.key)}
                      onOpen={(now) =>
                        setOpen((current) => {
                          const next = new Set(current);
                          if (now) next.add(line.key);
                          else next.delete(line.key);
                          return next;
                        })
                      }
                      actions={
                        <>
                          <AddLineNear
                            label={`line ${index + 1}`}
                            onAdd={(where) => insert(line.key, where)}
                          />
                          <ItemActions
                            idBase={inputId(`lines.${line.key}`)}
                            label={`line ${index + 1}`}
                            index={index}
                            count={lines.length}
                            onMove={(delta) => moveBy(index, delta < 0 ? -1 : 1)}
                            onRemove={() => {
                              setGone(null);
                              removeItem('lines', index, removeLine(draft, line.key));
                            }}
                          />
                        </>
                      }
                    />
                  );
                  const tools = lineTools(form, line, parts.catalogue);
                  return lineRow === undefined ? (
                    <li
                      key={line.key}
                      className="edit-item line-card"
                      aria-label={`Ingredient ${index + 1}`}
                    >
                      {editor}
                    </li>
                  ) : (
                    <li
                      key={line.key}
                      id={inputId(`lines.${line.key}`)}
                      tabIndex={-1}
                      className="line-item"
                      aria-label={`Ingredient ${index + 1}`}
                    >
                      {lineRow({
                        line,
                        index,
                        errors: lineErrors(errors, line.key),
                        editor,
                        amountNote: parts.readQuantity && (
                          <LineAmountNote
                            brief
                            line={line}
                            units={parts.units}
                            readQuantity={parts.readQuantity}
                            change={tools.change}
                            chooseUnit={(unit) => tools.change({ unit }, 'unit', 'quantity_text')}
                          />
                        ),
                        ...tools,
                      })}
                    </li>
                  );
                })}
              </ol>
            </Fragment>
          );
        })}
      </div>
      <span role="status" className="sr-only">
        {said}
      </span>
      <div className="add-buttons">
        <button type="button" id="add-lines" className="button" onClick={() => add(false)}>
          Add ingredient
        </button>
        <button className="button" type="button" onClick={() => add(true)}>
          Add group heading
        </button>
      </div>
    </section>
  );
}

/** Adding an empty line just above or below a line, behind its "⋯": seldom wanted, so out of the way. */
export function AddLineNear({
  label,
  onAdd,
}: {
  /** The line's name in the buttons' labels, "line 3". */
  label: string;
  onAdd: (where: 'above' | 'below') => void;
}) {
  return (
    <div className="add-line-near">
      {(['above', 'below'] as const).map((where) => (
        <button
          className="button"
          key={where}
          type="button"
          aria-label={`Add a line ${where} ${label}`}
          onClick={() => onAdd(where)}
        >
          <span aria-hidden="true">+</span> Add a line {where}
        </button>
      ))}
    </div>
  );
}

/** The errors on a line, by its field; one on the line itself is by ''. */
const lineErrors = (errors: FormTools['errors'], key: string) =>
  Object.fromEntries(
    Object.entries(errors).flatMap(([path, message]) => {
      const [section, item, field = ''] = path.split('.');
      return section === 'lines' && item === key ? [[field, message]] : [];
    }),
  );

const headingId = (key: string) => `${inputId(`lines.${key}`)}-heading`;

/** The heading of a group of lines, named in place. */
function GroupHeading({
  form,
  line,
  index,
  isNew,
  errorPath,
  onName,
  onLeave,
  onDone,
  onRemove,
}: {
  form: FormTools;
  /** The first line under it. */
  line: LineDraft;
  index: number;
  /** Just added: it is to be named. A blank one that is not ends the group above. */
  isNew: boolean;
  /** The path of the error on the group's name, as one of its lines has it. */
  errorPath: string | undefined;
  onName: (name: string) => void;
  /** Focus went on, past the heading's own button. */
  onLeave: () => void;
  onDone: () => void;
  onRemove: () => void;
}) {
  return (
    <>
      <div
        className="group-heading"
        onBlur={({ currentTarget, relatedTarget }) => {
          // Still in it when only the window was left, for the name to copy.
          const within = [relatedTarget, document.activeElement];
          if (!within.some((element) => currentTarget.contains(element))) onLeave();
        }}
      >
        <input
          type="text"
          id={headingId(line.key)}
          dir="auto"
          aria-label={`Group heading above line ${index + 1}`}
          aria-invalid={errorPath !== undefined || undefined}
          aria-describedby={errorPath && form.describedBy(errorPath)}
          placeholder={isNew ? 'Heading, e.g. Icing' : 'No group'}
          value={line.groupLabel}
          onChange={(event) => onName(event.target.value)}
          onKeyDown={(event) => {
            // Enter goes on to the line under it; it must not submit the whole recipe.
            if (event.key !== 'Enter' || event.nativeEvent.isComposing) return;
            event.preventDefault();
            onDone();
          }}
        />
        <button
          type="button"
          className="button icon-button remove"
          aria-label={`Remove the group heading above line ${index + 1}`}
          onClick={onRemove}
        >
          ✕
        </button>
      </div>
      {errorPath && form.errorFor(errorPath)}
    </>
  );
}

/** Changing one line of the form: its fields, naming those an error may be on, and what it uses. */
export interface LineTools {
  change: (patch: Partial<LineDraft>, ...fields: string[]) => void;
  /** Pick what the line uses, from its picker or from the page. */
  choose: (item: LineItem) => void;
}

function lineTools(
  { latest, update }: FormTools,
  line: LineDraft,
  catalogue: Catalogue,
): LineTools {
  const change: LineTools['change'] = (patch, ...fields) => {
    // As it is now: what was typed while an ingredient was being created stays.
    const draft = latest();
    update(
      {
        ...draft,
        lines: draft.lines.map((other) =>
          other.key === line.key ? { ...other, ...patch } : other,
        ),
      },
      ...fields.map((f) => `lines.${line.key}.${f}`),
    );
  };
  const choose: LineTools['choose'] = (item) => {
    const now = latest().lines.find((other) => other.key === line.key) ?? line;
    change(
      {
        item: pickedItem(now.item, item, catalogue.offersVariants),
        itemSize: item.kind === 'ingredient' ? now.itemSize : null,
        // A known quantity was read for the other kind of line (a sub-recipe line refuses ranges),
        // so the server reads the text afresh.
        known: item.kind === now.item?.kind ? now.known : undefined,
        // "× the recipe" means nothing for an ingredient. A recipe picked with no unit keeps none:
        // the server stores a bare number as a multiple, and refuses text naming a unit ("400 g")
        // rather than guess, which a "×" set here would hide.
        unit:
          item.kind === 'ingredient' && now.unit !== null && isMultiple(now.unit) ? null : now.unit,
      },
      'item',
      'item_size',
      'unit',
      'quantity_text', // a range may be fine on an ingredient line, not on a recipe one
    );
  };
  return { change, choose };
}

/** Where the page gives no sub-recipe sizes: the switch can only say it cannot convert. */
const unsized = (_line: LineDraft, show: (size: SizeSource) => ReactNode) => show('unavailable');

/** What a line's amount will store, where its text does not say just that (`AmountNote`). */
function LineAmountNote({
  line,
  units,
  readQuantity,
  change,
  chooseUnit,
  ...rest
}: {
  line: LineDraft;
  units: readonly UnitOut[];
  readQuantity: ReadQuantity;
  change: LineTools['change'];
  chooseUnit: (unit: string) => void;
  quiet?: boolean;
  brief?: boolean;
}) {
  /** How the note names a line's unit: its label ("cup (US)"), a multiple, or as typed. */
  const labelFor = (unit: string | null) =>
    unit === null || !unit.trim()
      ? null
      : isMultiple(unit)
        ? '× the recipe'
        : (findUnit(units, unit)?.label ?? unit.trim());
  return (
    <AmountNote
      text={line.quantityText}
      subRecipe={line.item?.kind === 'recipe'}
      unit={line.unit}
      labelFor={labelFor}
      asTyped={(quantity) => amountAsTyped(line.quantityText, quantity, line.unit, units)}
      known={textUnchanged(line) ? line.known?.quantity : undefined}
      readQuantity={readQuantity}
      chooseUnit={chooseUnit}
      readAgain={() => change({ known: undefined }, 'quantity_text')}
      onRead={(quantity) => {
        const { quantityText, unit, reading } = line;
        if (
          reading?.quantityText !== quantityText ||
          reading.unit !== unit ||
          reading.quantity !== quantity
        )
          change({ reading: { quantityText, quantity, unit } });
      }}
      {...rest}
    />
  );
}

/** What a page that shows the lines its own way (`lineRow`) is given for each. */
export interface LineRowProps extends LineTools {
  line: LineDraft;
  index: number;
  /** The errors on it, by field ("unit"); one on the line itself is by ''. */
  errors: Readonly<Record<string, string>>;
  /** The line's inputs, as the form shows them; nothing of them is on the page until this is. */
  editor: ReactNode;
  /** What its amount will store, where the text does not say just that. */
  amountNote: ReactNode;
}

/**
 * A line's inputs in two rows: its amount, unit and ingredient, then its prep note and Optional. What
 * is seldom set, and `actions`, are behind "⋯", which opens by itself on an error in there.
 */
export function LineFields({
  form,
  line,
  index,
  units,
  catalogue,
  readQuantity,
  subRecipeVariant,
  subRecipeSize,
  lineHint,
  amountsAsTyped = false,
  group = 'field',
  open: openNow,
  onOpen,
  baseAmount,
  actions,
  initialQuery,
}: {
  form: FormTools;
  line: LineDraft;
  index: number;
  /** What the ingredient box starts with, when the line has none. */
  initialQuery?: string;
  /**
   * Where the line's group is: a field behind "⋯" ('field'); that, and shown by the page above the
   * line ('shown'); or only the page's heading, which names it ('heading').
   */
  group?: 'field' | 'shown' | 'heading';
  /** Whether "⋯" is open, where the page keeps it; else the line does. */
  open?: boolean;
  onOpen?: (open: boolean) => void;
  /** The base's amount for a variant's line, as typed: typed back, it is no change, so it stays so. */
  baseAmount?: string;
  /** Moving or removing the line, where the page does not do it elsewhere. */
  actions?: ReactNode;
} & LineParts) {
  const { errors, noted, field, describedBy, errorFor, itemErrors } = form;
  const path = `lines.${line.key}`;
  const label = `line ${index + 1}`;

  const { change, choose } = lineTools(form, line, catalogue);

  const [ownOpen, setOwnOpen] = useState(false);
  const open = openNow ?? ownOpen;
  const setOpen = onOpen ?? setOwnOpen;
  const panelId = `${inputId(path)}-more`;
  // An error or a note behind "⋯" holds it open. Once answered it stays so, under the cook's hands.
  const behind = [`${path}.item_size`, ...(group === 'heading' ? [] : [`${path}.group_label`])];
  const held = behind.some((p) => p in errors || noted(p));
  useEffect(() => {
    if (held && !open) setOpen(true);
  }, [held, open, setOpen]);
  const more = open || held;
  const subRecipe = line.item?.kind === 'recipe' ? line.item : null;
  const sizeSource = subRecipeSize ?? unsized;
  // What is set behind "⋯", in words while it is closed.
  const set = [
    line.itemSize !== null && line.item?.kind !== 'recipe' && `Size: ${SIZE_LABELS[line.itemSize]}`,
    group === 'field' && line.groupLabel.trim() !== '' && `Group: ${line.groupLabel.trim()}`,
  ].filter(Boolean);

  // The unit the amount's text gave the line, so that it follows the text until the cook picks one.
  const typedUnit = useRef<string | null>(null);
  // Whether the cook changed the amount here: one only looked at stays as it was loaded.
  const amountEdited = useRef(false);
  const typeAmount = (text: string) => {
    amountEdited.current = true;
    const { unit, typed } = unitAfterTyping(line, text, units, typedUnit.current);
    typedUnit.current = typed;
    if (unit === line.unit) change(typedAmount(line, text), 'quantity_text');
    else change({ ...typedAmount(line, text), unit }, 'quantity_text', 'unit');
  };

  /** Leaves the number alone in an amount typed with its unit, but for one typed back as it was. */
  const leaveAmount = () => {
    if (!amountEdited.current || amountsAsTyped) return;
    amountEdited.current = false;
    const text = line.quantityText.trim();
    if (text === line.known?.quantityText.trim() || text === baseAmount?.trim()) return;
    const tidied = tidyAmount(text, line.unit, units);
    if (tidied !== text) change(typedAmount(line, tidied), 'quantity_text');
  };

  /** A unit the cook chose: the amount's text no longer changes it. */
  const chooseUnit = (unit: string | null, ...fields: string[]) => {
    typedUnit.current = null;
    change({ unit }, 'unit', ...fields);
  };

  const unitPicker = (
    <div className="field unit">
      <label htmlFor={inputId(`${path}.unit`)} className="sr-only">
        Unit
      </label>
      <UnitPicker
        id={inputId(`${path}.unit`)}
        lineLabel={label}
        units={units}
        value={line.unit}
        allowMultiple={subRecipe !== null}
        invalid={`${path}.unit` in errors}
        describedBy={describedBy(`${path}.unit`)}
        onChange={(unit) => chooseUnit(unit)}
      />
    </div>
  );

  return (
    <div className="line-fields">
      <div className="line-main">
        <div className="field qty">
          <label htmlFor={inputId(`${path}.quantity_text`)} className="sr-only">
            Amount
          </label>
          <input
            type="text"
            {...field(`${path}.quantity_text`)}
            placeholder="Amount"
            value={line.quantityText}
            onChange={(event) => typeAmount(event.target.value)}
            onBlur={leaveAmount}
          />
        </div>
        {subRecipe === null || `${path}.unit` in errors
          ? unitPicker
          : // Counted in batches or in the yield's word, the unit is the switch's to set (#388); any
            // other unit, or an error on it, has the picker.
            sizeSource(line, (source) => {
              const size = sizeState(source, units);
              const mode = amountMode(line.unit, size, units);
              if (mode === 'other' || mode === 'weight') return unitPicker;
              return (
                <span className="field unit unit-fixed">
                  {mode === 'counted'
                    ? line.unit
                    : batchWord(batchesOf(line.quantityText, line.unit, size, units))}
                </span>
              );
            })}
        <div className="field item">
          <span className="sr-only" id={`${inputId(`${path}.item`)}-label`}>
            Ingredient
          </span>
          <IngredientPicker
            id={inputId(`${path}.item`)}
            labelledBy={`${inputId(`${path}.item`)}-label`}
            lineLabel={label}
            value={line.item}
            initialQuery={initialQuery}
            catalogue={catalogue}
            invalid={`${path}.item` in errors}
            describedBy={describedBy(`${path}.item`)}
            onChange={choose}
          />
        </div>
      </div>
      {errorFor(`${path}.quantity_text`)}
      {readQuantity && (
        <LineAmountNote
          line={line}
          units={units}
          readQuantity={readQuantity}
          change={change}
          chooseUnit={(unit) => chooseUnit(unit, 'quantity_text')}
          // The amount's own error says it already; the note keeps only its unit fix.
          quiet={`${path}.quantity_text` in errors}
        />
      )}
      {errorFor(`${path}.unit`)}
      {errorFor(`${path}.item`)}
      {subRecipe !== null &&
        sizeSource(line, (size) => (
          <SubRecipeAmount
            quantityText={line.quantityText}
            unit={line.unit}
            name={subRecipe.name}
            label={label}
            size={sizeState(size, units)}
            units={units}
            onSwitch={({ quantityText, unit }) => {
              typedUnit.current = null;
              change({ ...typedAmount(line, quantityText), unit }, 'quantity_text', 'unit');
            }}
          />
        ))}
      {line.item?.kind === 'recipe' &&
        subRecipeVariant?.(line, label, (variantId) => {
          const { variantId: _dropped, ...item } = line.item as LineItem;
          change({ item: variantId === undefined ? item : { ...item, variantId } }, 'item');
        })}
      <div className="line-second">
        <input
          type="text"
          {...field(`${path}.prep_note`)}
          aria-label="Prep note"
          placeholder="Prep note…"
          value={line.prepNote}
          onChange={(event) => change({ prepNote: event.target.value }, 'prep_note')}
        />
        <label className="check">
          <input
            type="checkbox"
            checked={line.optional}
            onChange={(event) => change({ optional: event.target.checked }, 'optional')}
          />
          Optional
        </label>
        <button
          type="button"
          className="button icon-button"
          aria-label={`More for ${label}`}
          aria-expanded={more}
          aria-controls={more ? panelId : undefined}
          disabled={held}
          onClick={() => setOpen(!more)}
        >
          <span aria-hidden="true">⋯</span>
        </button>
      </div>
      {errorFor(`${path}.prep_note`)}
      {!more && set.length > 0 && (
        <p className="line-set">
          <bdi>{set.join(' · ')}</bdi>
        </p>
      )}
      {more && (
        <div id={panelId} className="line-more" role="group" aria-label={`More for ${label}`}>
          {line.item?.kind !== 'recipe' && (
            <div className="field size">
              <label htmlFor={inputId(`${path}.item_size`)}>Size</label>
              <select
                {...field(`${path}.item_size`)}
                value={line.itemSize ?? ''}
                onChange={(event) =>
                  change(
                    {
                      itemSize: event.target.value === '' ? null : (event.target.value as ItemSize),
                    },
                    'item_size',
                  )
                }
              >
                <option value="">Usual</option>
                {Object.values(ItemSize).map((size) => (
                  <option key={size} value={size}>
                    {SIZE_LABELS[size]}
                  </option>
                ))}
              </select>
              {errorFor(`${path}.item_size`)}
            </div>
          )}
          {group !== 'heading' && (
            <div className="field">
              <label htmlFor={inputId(`${path}.group_label`)}>Group</label>
              <input
                type="text"
                {...field(`${path}.group_label`)}
                placeholder="e.g. Icing"
                value={line.groupLabel}
                onChange={(event) => change({ groupLabel: event.target.value }, 'group_label')}
              />
              {errorFor(`${path}.group_label`)}
            </div>
          )}
          {actions}
        </div>
      )}
      {lineHint?.(line, choose)}
      {itemErrors('lines', line.key)}
    </div>
  );
}
