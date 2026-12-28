import { type ReactNode, useState } from 'react';
import { AliasField } from './AliasField';
import {
  chooseRegion,
  emptyAlias,
  emptyExtraYield,
  type ExtraYieldDraft,
  type RecipeDraft,
  wantsMeasuredWeight,
} from './draft';
import { ExtraYieldRows } from './ExtraYieldRows';
import { type FormTools, inputId } from './formTools';
import type { DescriptionOffer, RecipeFormProps } from './RecipeForm';
import { RECIPE_FIELDS, type RecipePath } from './fields';
import { RegionPicker } from './RegionPicker';
import { TextField } from './TextField';

/** The details few recipes need (#388), folded under "More details"; complexity is not one of them. */
const FOLDED: readonly RecipePath[] = ['yield_label', 'tin_size', 'measured_weight_g'];

/**
 * The "More details" fold. It opens by itself when a recipe has one of its fields filled, on the
 * first render or when a draft arrives with one (a conflict's other version); when a new error or note
 * lands on one of them, even if the cook had closed it; and when something in it takes focus.
 * Otherwise it stays as the cook left it: clearing a field does not snap it shut.
 */
function MoreDetails({
  filled,
  marks,
  children,
}: {
  filled: boolean;
  /** The errors and notes on its fields, as one key: a new one opens it. Empty for none. */
  marks: string;
  children: ReactNode;
}) {
  const [open, setOpen] = useState(filled || marks !== '');
  const [seen, setSeen] = useState({ filled, marks });
  // Set while rendering, as React allows for state derived from props: no frame shows it shut.
  if (filled !== seen.filled || marks !== seen.marks) {
    setSeen({ filled, marks });
    if ((filled && !seen.filled) || (marks !== '' && marks !== seen.marks)) setOpen(true);
  }
  return (
    <details
      className="more-details"
      open={open}
      onToggle={(event) => setOpen(event.currentTarget.open)}
      onFocus={(event) => {
        if (!(event.target instanceof HTMLElement && event.target.tagName === 'SUMMARY'))
          setOpen(true);
      }}
    >
      <summary>
        More details <span className="summary-hint">· yield label, tin size, weight</span>
      </summary>
      {children}
    </details>
  );
}

/**
 * The article's introduction an import read (#311), offered beside the description, never put in by
 * itself. While it is the description, the recipe data's own is offered back, and so is what the
 * description was just before, if that was something else (the cook's own words).
 */
function DescriptionChoices({
  description,
  offer,
  onUse,
}: {
  description: string;
  offer: DescriptionOffer | null | undefined;
  onUse: (description: string) => void;
}) {
  // What the description was when the introduction replaced it; null until then.
  const [before, setBefore] = useState<string | null>(null);
  const introduction = offer?.introduction?.trim() ?? '';
  if (introduction === '') return null;
  if (description.trim() !== introduction) {
    return (
      <div className="description-offer">
        <button
          type="button"
          className="button"
          onClick={() => {
            setBefore(description);
            onUse(introduction);
          }}
        >
          Use the article’s introduction
        </button>
      </div>
    );
  }
  const data = offer?.description?.trim() ?? '';
  const had = before?.trim() ?? '';
  const choices: [string, string][] = [];
  if (data !== '' && data !== introduction)
    choices.push(['Use the recipe data’s description', data]);
  if (had !== '' && had !== introduction && had !== data)
    choices.push(['Use the description you had', before ?? '']);
  if (choices.length === 0) return null;
  return (
    <div className="description-offer">
      {choices.map(([label, text]) => (
        <button key={label} type="button" className="button" onClick={() => onUse(text)}>
          {label}
        </button>
      ))}
    </div>
  );
}

/** The recipe itself: its names, what it makes, how long it takes, whom it serves and its region. */
export function DetailsSection({
  form,
  initial,
  units,
  note,
  takenNames,
  aliasSuggestions,
  descriptionOffer,
}: {
  form: FormTools;
  /** The draft the form started from, whose region picking it again brings back. */
  initial: RecipeDraft;
  note: ReactNode;
} & Pick<RecipeFormProps, 'units' | 'takenNames' | 'aliasSuggestions' | 'descriptionOffer'>) {
  const { draft, errors, update, focusNext, field, describedBy, noteFor, noted, errorFor } = form;
  const filled = FOLDED.some((path) => draft[RECIPE_FIELDS[path].prop].trim() !== '');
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
      <TextField form={form} path="title" label="Title" required className="title-input" />
      {draft.aliases !== undefined && (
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
        <DescriptionChoices
          description={draft.description}
          offer={descriptionOffer}
          onUse={(description) => update({ ...draft, description }, 'description')}
        />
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
      </div>
      {draft.extraYields !== undefined && (
        <ExtraYieldRows
          extraYields={draft.extraYields}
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
      </div>
      <RegionPicker
        draft={draft}
        onChange={(choice) => update(chooseRegion(draft, initial, choice), 'region')}
        note={noteFor('region')}
        describedBy={describedBy('region')}
      />
      <MoreDetails
        marks={FOLDED.flatMap((path) => [
          ...(path in errors ? [`${path}: ${errors[path]}`] : []),
          ...(noted(path) ? [`${path}: noted`] : []),
        ]).join('\n')}
        filled={filled}
      >
        <div className="field-row">
          <TextField
            form={form}
            path="yield_label"
            label="Or a yield label"
            placeholder="one 23 cm cake"
          />
          <TextField form={form} path="tin_size" label="Tin size" placeholder="23 cm round" />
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
      </MoreDetails>
      {weighNudge && (
        // Outside the fold, seen whenever it applies (#388). A weight lets other recipes take this
        // one by amount ("400 g"), which a counted yield cannot give.
        <p id="weigh-nudge" className="field-hint">
          Weigh what it makes, so it can be used by amount in other recipes.
        </p>
      )}
    </section>
  );
}
