import type { ReactNode } from 'react';
import { ItemSize } from '../api/generated/recipeasy.schemas';
import { SIZE_LABELS } from './lineLabel';
import { AmountNote } from './AmountNote';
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
import { IngredientPicker } from './IngredientPicker';
import { ItemActions } from './ItemActions';
import type { RecipeFormProps } from './RecipeForm';
import { UnitPicker } from './UnitPicker';
import { findUnit, isMultiple } from './units';

export type LineParts = Pick<
  RecipeFormProps,
  'units' | 'catalogue' | 'readQuantity' | 'subRecipeVariant' | 'lineHint'
>;

/** The ingredient lines, and adding one. */
export function LinesSection({
  form,
  note,
  ...parts
}: { form: FormTools; note: ReactNode } & LineParts) {
  const { draft, update } = form;
  return (
    <section className="form-section" aria-labelledby="ingredients-heading">
      <h2 id="ingredients-heading">Ingredients</h2>
      {note}
      {draft.lines.length === 0 && <p className="muted">No ingredients yet.</p>}
      <ol className="edit-list">
        {draft.lines.map((line, index) => (
          <LineEditor key={line.key} form={form} line={line} index={index} {...parts} />
        ))}
      </ol>
      <button
        type="button"
        id="add-lines"
        className="add"
        onClick={() => update({ ...draft, lines: [...draft.lines, emptyLine()] })}
      >
        Add ingredient
      </button>
    </section>
  );
}

/** One ingredient line in the list: its inputs, and moving or removing it. */
function LineEditor(fields: { form: FormTools; line: LineDraft; index: number } & LineParts) {
  const { form, line, index } = fields;
  const { draft, removeItem, move } = form;
  return (
    <li className="edit-item" aria-label={`Ingredient ${index + 1}`}>
      <LineFields {...fields} />
      <ItemActions
        idBase={inputId(`lines.${line.key}`)}
        label={`line ${index + 1}`}
        index={index}
        count={draft.lines.length}
        onMove={(delta) => move('lines', index, delta, line.key)}
        onRemove={() => removeItem('lines', index, removeLine(draft, line.key))}
      />
    </li>
  );
}

/** A line's inputs: its amount, unit and ingredient, then what is less often filled in. */
export function LineFields({
  form,
  line,
  index,
  units,
  catalogue,
  readQuantity,
  subRecipeVariant,
  lineHint,
}: { form: FormTools; line: LineDraft; index: number } & LineParts) {
  const { draft, errors, update, field, describedBy, errorFor, itemErrors } = form;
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
      <div className="line-fields">
        <div className="field qty">
          <label htmlFor={inputId(`${path}.quantity_text`)}>Amount</label>
          <input
            type="text"
            {...field(`${path}.quantity_text`)}
            placeholder="e.g. 1 1/2"
            value={line.quantityText}
            onChange={(event) => change(typedAmount(line, event.target.value), 'quantity_text')}
          />
        </div>
        <div className="field unit">
          <label htmlFor={inputId(`${path}.unit`)}>Unit</label>
          <UnitPicker
            id={inputId(`${path}.unit`)}
            lineLabel={label}
            units={units}
            value={line.unit}
            allowMultiple={line.item?.kind === 'recipe'}
            invalid={`${path}.unit` in errors}
            describedBy={describedBy(`${path}.unit`)}
            onChange={(unit) => change({ unit }, 'unit')}
          />
        </div>
        <div className="field item">
          <span className="field-label" id={`${inputId(`${path}.item`)}-label`}>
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
          known={textUnchanged(line) ? line.known?.quantity : undefined}
          readQuantity={readQuantity}
          chooseUnit={(unit) => change({ unit }, 'unit', 'quantity_text')}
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
      {line.item?.kind === 'recipe' && (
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
      {lineHint?.(line, choose)}
      <div className="line-extras">
        <div className="field">
          <label htmlFor={inputId(`${path}.prep_note`)}>Prep note</label>
          <input
            type="text"
            {...field(`${path}.prep_note`)}
            placeholder="e.g. chopped"
            value={line.prepNote}
            onChange={(event) => change({ prepNote: event.target.value }, 'prep_note')}
          />
        </div>
        {line.item?.kind !== 'recipe' && (
          <div className="field">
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
        </div>
        <label className="check">
          <input
            type="checkbox"
            checked={line.optional}
            onChange={(event) => change({ optional: event.target.checked }, 'optional')}
          />
          Optional
        </label>
      </div>
      {errorFor(`${path}.item_size`)}
      {errorFor(`${path}.group_label`)}
      {errorFor(`${path}.prep_note`)}
      {itemErrors('lines', line.key)}
    </>
  );
}
