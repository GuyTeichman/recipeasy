import type { ReactNode } from 'react';
import { AliasField } from './AliasField';
import {
  chooseRegion,
  emptyAlias,
  emptyExtraYield,
  MAX_TITLE,
  type ExtraYieldDraft,
  type RecipeDraft,
  wantsMeasuredWeight,
} from './draft';
import { ExtraYieldRows } from './ExtraYieldRows';
import { type FormTools, inputId } from './formTools';
import type { RecipeFormProps } from './RecipeForm';
import { RegionPicker } from './RegionPicker';
import { TextField } from './TextField';

/** The recipe itself: its names, what it makes, how long it takes, whom it serves and its region. */
export function DetailsSection({
  form,
  initial,
  units,
  note,
  readOnlyFields,
  takenNames,
  aliasSuggestions,
}: {
  form: FormTools;
  /** The draft the form started from, whose region picking it again brings back. */
  initial: RecipeDraft;
  note: ReactNode;
} & Pick<RecipeFormProps, 'units' | 'readOnlyFields' | 'takenNames' | 'aliasSuggestions'>) {
  const { draft, errors, update, focusNext, field, describedBy, noteFor, errorFor } = form;
  const weighNudge = wantsMeasuredWeight(draft, units);
  const updateExtraYield = (key: string, patch: Partial<ExtraYieldDraft>, field: string) =>
    update(
      {
        ...draft,
        extraYields: draft.extraYields?.map((extra) =>
          extra.key === key ? { ...extra, ...patch } : extra,
        ),
      },
      `extra_yields.${key}.${field}`,
    );

  return (
    <section className="form-section" aria-labelledby="details-heading">
      <h2 id="details-heading">Details</h2>
      {note}
      <TextField
        form={form}
        path="title"
        label="Title"
        required
        maxLength={MAX_TITLE}
        className="title-input"
      />
      {draft.aliases !== undefined && !readOnlyFields?.has('aliases') && (
        <AliasField
          aliases={draft.aliases}
          title={draft.title}
          taken={takenNames}
          errors={errors}
          suggestions={aliasSuggestions}
          onAdd={(name) =>
            update({ ...draft, aliases: [...(draft.aliases ?? []), emptyAlias(name)] }, 'aliases')
          }
          onRemove={(key) => {
            update(
              { ...draft, aliases: (draft.aliases ?? []).filter((alias) => alias.key !== key) },
              `aliases.${key}`,
              'aliases',
            );
            focusNext('f-aliases-new');
          }}
        />
      )}
      <div className="field">
        <label htmlFor={inputId('description')}>Description</label>
        <textarea
          {...field('description')}
          rows={2}
          value={draft.description}
          onChange={(event) => update({ ...draft, description: event.target.value }, 'description')}
        />
        {errorFor('description')}
      </div>
      <div className="field-row">
        <TextField
          form={form}
          path="yield_quantity"
          label="Makes"
          inputMode="decimal"
          className="narrow"
        />
        <TextField
          form={form}
          path="yield_unit"
          label="Yield unit"
          placeholder="cookies, g, slices"
        />
        <TextField
          form={form}
          path="yield_label"
          label="Or a yield label"
          placeholder="one 23 cm cake"
        />
      </div>
      {draft.extraYields !== undefined && (
        <ExtraYieldRows
          extraYields={draft.extraYields}
          readOnly={readOnlyFields?.has('extra_yields') ?? false}
          tools={form}
          onChange={updateExtraYield}
          onAdd={() =>
            update({ ...draft, extraYields: [...(draft.extraYields ?? []), emptyExtraYield()] })
          }
          onRemove={(key) => {
            const extras = draft.extraYields ?? [];
            const index = extras.findIndex((extra) => extra.key === key);
            const neighbour = extras[index + 1] ?? extras[index - 1];
            update(
              { ...draft, extraYields: extras.filter((extra) => extra.key !== key) },
              `extra_yields.${key}`,
            );
            focusNext(
              neighbour === undefined
                ? 'add-extra-yield'
                : inputId(`extra_yields.${neighbour.key}.quantity`),
            );
          }}
        />
      )}
      {'extra_yields' in errors && (
        // On the whole list ("at most 5", "needs a main yield"): focused after a failed save, as an item's.
        <span
          id={`${inputId('extra_yields')}-error`}
          className="field-error item-error"
          tabIndex={-1}
        >
          {errors.extra_yields}
        </span>
      )}
      <div className="field-row">
        <TextField
          form={form}
          path="work_time_s"
          label="Work time (min)"
          inputMode="decimal"
          className="narrow"
        />
        <TextField
          form={form}
          path="total_time_s"
          label="Total time (min)"
          inputMode="decimal"
          className="narrow"
        />
        <TextField
          form={form}
          path="complexity"
          label="Complexity (1–10)"
          inputMode="numeric"
          className="narrow"
        />
        <TextField form={form} path="tin_size" label="Tin size" placeholder="23 cm round" />
      </div>
      <div className="field-row">
        <TextField
          form={form}
          path="servings_low"
          label="Serves"
          inputMode="numeric"
          className="narrow"
        />
        <TextField
          form={form}
          path="servings_high"
          label="to (optional)"
          // Read alone (a screen reader jumping to it), "to" needs what it belongs to; the visible text stays in it.
          aria-label="Serves up to (optional)"
          inputMode="numeric"
          className="narrow"
        />
        <div className="field">
          <label htmlFor={inputId('measured_weight_g')}>Weighs (g)</label>
          <input
            type="text"
            {...field('measured_weight_g')}
            aria-describedby={
              [describedBy('measured_weight_g'), weighNudge && 'weigh-nudge']
                .filter(Boolean)
                .join(' ') || undefined
            }
            inputMode="decimal"
            className="narrow"
            value={draft.measuredWeight}
            onChange={(event) =>
              update({ ...draft, measuredWeight: event.target.value }, 'measured_weight_g')
            }
          />
          {errorFor('measured_weight_g')}
        </div>
      </div>
      <RegionPicker
        draft={draft}
        disabled={readOnlyFields?.has('region') ?? false}
        onChange={(choice) => update(chooseRegion(draft, initial, choice), 'region')}
        note={noteFor('region')}
        describedBy={describedBy('region')}
      />
      {weighNudge && (
        // A weight lets other recipes take this one by amount ("400 g"), which a counted yield cannot give.
        <p id="weigh-nudge" className="field-hint">
          Weigh what it makes, so it can be used by amount in other recipes.
        </p>
      )}
    </section>
  );
}
