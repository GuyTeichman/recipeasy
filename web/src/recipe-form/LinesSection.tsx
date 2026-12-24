import { Fragment, type ReactNode, useRef, useState } from 'react';
import { ItemSize } from '../api/generated/recipeasy.schemas';
import { SIZE_LABELS } from './lineLabel';
import { AmountNote } from './AmountNote';
import { amountAsTyped, tidyAmount, unitAfterTyping } from './amountText';
import {
  emptyLine,
  type LineDraft,
  type LineItem,
  pickedItem,
  removeLine,
  textUnchanged,
  typedAmount,
} from './draft';
import { type FormTools, inputId } from './formTools';
import { headedLines, moveLine, nameGroup, passHeading, removeHeading } from './groups';
import { IngredientPicker } from './IngredientPicker';
import { ItemActions } from './ItemActions';
import type { RecipeFormProps } from './RecipeForm';
import { UnitPicker } from './UnitPicker';
import { findUnit, isMultiple } from './units';

export type LineParts = Pick<
  RecipeFormProps,
  'units' | 'catalogue' | 'readQuantity' | 'subRecipeVariant' | 'lineHint' | 'amountsAsTyped'
>;

/**
 * The ingredient lines, each a card, under the headings of their groups; adding a line or a heading.
 * A group is only its lines' labels (groups.ts), so a new heading comes with a line under it.
 */
export function LinesSection({
  form,
  note,
  ...parts
}: { form: FormTools; note: ReactNode } & LineParts) {
  const { draft, update, focusNext, removeItem, move } = form;
  const { lines } = draft;
  const [added, setAdded] = useState<ReadonlySet<string>>(new Set());
  // Moving past a heading leaves a line where it was: what changed is said to who cannot see it.
  const [moved, setMoved] = useState('');
  const headed = headedLines(lines, added);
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
    if (withHeading) setAdded(new Set([...added, line.key]));
    focusNext(withHeading ? headingId(line.key) : amountId(line));
    update({ ...draft, lines: [...lines, line] });
  };
  const moveBy = (index: number, delta: -1 | 1) => {
    const { key } = lines[index]!;
    const next = moveLine(lines, index, delta, added);
    setAdded(next.added);
    if (next.joined === null) {
      setMoved('');
      move('lines', index, delta, key);
    } else {
      setMoved(`Line ${index + 1} is now in ${next.joined || 'no group'}.`);
      relabel(next.lines);
      focusNext(`${inputId(`lines.${key}`)}-${delta < 0 ? 'up' : 'down'}`);
    }
  };

  return (
    <section className="form-section" aria-labelledby="ingredients-heading">
      <h2 id="ingredients-heading">Ingredients</h2>
      {note}
      {lines.length === 0 && <p className="muted">No ingredients yet.</p>}
      <ol className="edit-list line-list">
        {lines.map((line, index) => (
          <Fragment key={line.key}>
            {headed.has(line.key) && (
              <GroupHeading
                line={line}
                index={index}
                onName={(name) => {
                  // Each stays a heading of its own whatever is typed: blank, or the name of its neighbour.
                  setAdded(headed);
                  relabel(nameGroup(lines, line.key, name, headed));
                }}
                onDone={() => document.getElementById(amountId(line))?.focus()}
                onRemove={() => {
                  setAdded(new Set([...added].filter((key) => key !== line.key)));
                  relabel(removeHeading(lines, line.key, headed));
                  focusNext(amountId(line));
                }}
              />
            )}
            <li className="edit-item line-card" aria-label={`Ingredient ${index + 1}`}>
              <LineFields
                form={form}
                line={line}
                index={index}
                {...parts}
                groupShown
                actions={
                  <ItemActions
                    idBase={inputId(`lines.${line.key}`)}
                    label={`line ${index + 1}`}
                    index={index}
                    count={lines.length}
                    onMove={(delta) => moveBy(index, delta < 0 ? -1 : 1)}
                    onRemove={() => {
                      setAdded(passHeading(lines, line.key, added));
                      removeItem('lines', index, removeLine(draft, line.key));
                    }}
                  />
                }
              />
            </li>
          </Fragment>
        ))}
      </ol>
      <span role="status" className="sr-only">
        {moved}
      </span>
      <div className="add-buttons">
        <button type="button" id="add-lines" className="add" onClick={() => add(false)}>
          Add ingredient
        </button>
        <button type="button" onClick={() => add(true)}>
          Add group heading
        </button>
      </div>
    </section>
  );
}

const headingId = (key: string) => `${inputId(`lines.${key}`)}-heading`;

/** The heading of a group of lines, named in place. */
function GroupHeading({
  line,
  index,
  onName,
  onDone,
  onRemove,
}: {
  /** The first line under it. */
  line: LineDraft;
  index: number;
  onName: (name: string) => void;
  onDone: () => void;
  onRemove: () => void;
}) {
  return (
    <li className="group-heading">
      <input
        type="text"
        id={headingId(line.key)}
        dir="auto"
        aria-label={`Group heading above line ${index + 1}`}
        placeholder="Heading, e.g. Icing"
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
        className="icon-button remove"
        aria-label={`Remove the group heading above line ${index + 1}`}
        onClick={onRemove}
      >
        ✕
      </button>
    </li>
  );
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
  lineHint,
  amountsAsTyped = false,
  groupShown = false,
  baseAmount,
  actions,
}: {
  form: FormTools;
  line: LineDraft;
  index: number;
  /** The page shows the line's group itself, as a heading. */
  groupShown?: boolean;
  /** The base's amount for a variant's line, as typed: typed back, it is no change, so it stays so. */
  baseAmount?: string;
  /** Moving or removing the line, where the page does not do it elsewhere. */
  actions?: ReactNode;
} & LineParts) {
  const { draft, errors, noted, update, field, describedBy, errorFor, itemErrors } = form;
  const path = `lines.${line.key}`;
  const label = `line ${index + 1}`;

  const change = (patch: Partial<LineDraft>, ...fields: string[]) =>
    update(
      {
        ...draft,
        lines: draft.lines.map((other) =>
          other.key === line.key ? { ...other, ...patch } : other,
        ),
      },
      ...fields.map((f) => `${path}.${f}`),
    );

  const [open, setOpen] = useState(false);
  const panelId = `${inputId(path)}-more`;
  const more =
    open || [`${path}.item_size`, `${path}.group_label`].some((p) => p in errors || noted(p));
  // What is set behind "⋯", in words while it is closed.
  const set = [
    line.itemSize !== null && line.item?.kind !== 'recipe' && `Size: ${SIZE_LABELS[line.itemSize]}`,
    !groupShown && line.groupLabel.trim() !== '' && `Group: ${line.groupLabel.trim()}`,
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

  /** Pick what a line uses, from its picker or from the page (`lineHint`). */
  const choose = (item: LineItem) =>
    change(
      {
        item: pickedItem(line.item, item, catalogue.offersVariants),
        itemSize: item.kind === 'ingredient' ? line.itemSize : null,
        // A known quantity was read for the other kind of line (a sub-recipe line refuses ranges),
        // so the server reads the text afresh.
        known: item.kind === line.item?.kind ? line.known : undefined,
        // "× the recipe" means nothing for an ingredient. A recipe picked with no unit keeps none:
        // the server stores a bare number as a multiple, and refuses text naming a unit ("400 g")
        // rather than guess, which a "×" set here would hide.
        unit:
          item.kind === 'ingredient' && line.unit !== null && isMultiple(line.unit)
            ? null
            : line.unit,
      },
      'item',
      'item_size',
      'unit',
      'quantity_text', // a range may be fine on an ingredient line, not on a recipe one
    );

  /** How the amount note names a line's unit: its label ("cup (US)"), a multiple, or as typed. */
  const amountUnitLabel = (unit: string | null) =>
    unit === null || !unit.trim()
      ? null
      : isMultiple(unit)
        ? '× the recipe'
        : (findUnit(units, unit)?.label ?? unit.trim());

  return (
    <>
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
        <div className="field unit">
          <label htmlFor={inputId(`${path}.unit`)} className="sr-only">
            Unit
          </label>
          <UnitPicker
            id={inputId(`${path}.unit`)}
            lineLabel={label}
            units={units}
            value={line.unit}
            allowMultiple={line.item?.kind === 'recipe'}
            invalid={`${path}.unit` in errors}
            describedBy={describedBy(`${path}.unit`)}
            onChange={(unit) => chooseUnit(unit)}
          />
        </div>
        <div className="field item">
          <span className="sr-only" id={`${inputId(`${path}.item`)}-label`}>
            Ingredient
          </span>
          <IngredientPicker
            id={inputId(`${path}.item`)}
            labelledBy={`${inputId(`${path}.item`)}-label`}
            lineLabel={label}
            value={line.item}
            catalogue={catalogue}
            invalid={`${path}.item` in errors}
            describedBy={describedBy(`${path}.item`)}
            onChange={choose}
          />
        </div>
      </div>
      {errorFor(`${path}.quantity_text`)}
      {readQuantity && (
        <AmountNote
          // The amount's own error says it already; the note keeps only its unit fix.
          quiet={`${path}.quantity_text` in errors}
          text={line.quantityText}
          subRecipe={line.item?.kind === 'recipe'}
          unit={line.unit}
          labelFor={amountUnitLabel}
          asTyped={(quantity) => amountAsTyped(line.quantityText, quantity, line.unit, units)}
          known={textUnchanged(line) ? line.known?.quantity : undefined}
          readQuantity={readQuantity}
          chooseUnit={(unit) => chooseUnit(unit, 'quantity_text')}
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
        />
      )}
      {errorFor(`${path}.unit`)}
      {errorFor(`${path}.item`)}
      {/* Said for a new line; for one already saved, behind "⋯". */}
      {line.item?.kind === 'recipe' && (more || line.id === undefined) && (
        <p className="field-hint">
          How much: a number alone, or with “× the recipe”, makes it that many times (2, ½); a unit
          takes an amount of what it makes (400 g). Leave the amount empty for “as needed”.
        </p>
      )}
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
          className="icon-button"
          aria-label={`More for ${label}`}
          aria-expanded={more}
          aria-controls={more ? panelId : undefined}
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
          {actions}
        </div>
      )}
      {lineHint?.(line, choose)}
      {itemErrors('lines', line.key)}
    </>
  );
}
