import { type ReactNode, useState } from 'react';
import type { RecipeReplace, UnitOut } from '../api/generated/recipeasy.schemas';
import type { ReadQuantity } from './AmountNote';
import { Link } from 'react-router';
import { DetailsSection } from './DetailsSection';
import type { FieldErrors, LineDraft, LineItem, RecipeDraft, StepDraft } from './draft';
import { type FieldNote, inputId } from './formTools';
import type { Catalogue } from './IngredientPicker';
import { type LineRowProps, LinesSection } from './LinesSection';
import type { TakenNames } from './names';
import type { SizeSource } from './amountSwitch';
import { PasteLines, type ReadLines } from './PasteLines';
import { StepsSection } from './StepsSection';
import type { UsesHint } from './StepUses';
import { type NewTags, TagsSection } from './TagsSection';
import { TextField } from './TextField';
import type { KnownTags } from './useKnownTags';
import { useRecipeForm } from './useRecipeForm';

export interface RecipeFormProps {
  /** The draft to start from: blank, a stored recipe, or an import to review. */
  initial: RecipeDraft;
  units: readonly UnitOut[];
  catalogue: Catalogue;
  /** Asks the server what typed amount text will store, to warn about text it can't read. */
  readQuantity?: ReadQuantity;
  /** Reads pasted ingredient lines as an import does (#426); omitted, there is no "Paste lines". */
  readLines?: ReadLines;
  /**
   * Save the request body. Reject with the API's error (`status`, `info`) to have a 422 placed on
   * the inputs it names; any other failure is shown at the top of the form.
   */
  onSubmit: (body: RecipeReplace, draft: RecipeDraft) => Promise<void>;
  submitLabel: string;
  /** The page's main action is another button (an import to save as a variant): style this as lesser. */
  submitSecondary?: boolean;
  /** Shown above the buttons, at the end of the form. */
  beforeActions?: ReactNode;
  /** Shown with the buttons, which stay in view as the form scrolls: one line. */
  actionsNote?: ReactNode;
  /**
   * Where "Done" goes, for a form kept as it is typed and saved elsewhere; omitted, there is none. It
   * stops at a tag box holding no tag, whose text is not kept (#383).
   */
  doneTo?: string;
  /** Told whenever the form starts or stops differing from `initial`. */
  onDirtyChange?: (dirty: boolean) => void;
  /** Told the draft after every change, for a page that shows something derived from it. */
  onDraftChange?: (draft: RecipeDraft) => void;
  /** A button before the one that saves. */
  beforeSubmit?: ReactNode;
  /** Where "Cancel" goes; omitted, there is no Cancel. */
  cancel?: ReactNode;
  /**
   * What to show under each step for its photos, which are kept apart from the form's draft: a stored
   * recipe's own, or those an import suggests; omitted, nothing.
   */
  stepPhotos?: (step: StepDraft, stepNumber: number) => ReactNode;
  /** Asked before a step is removed; false keeps it. Omitted, steps are removed without asking. */
  confirmRemoveStep?: (step: StepDraft, stepNumber: number) => boolean;
  /** A note under a section's heading, saying what can and cannot change there. */
  sectionNotes?: Partial<Record<'details' | 'lines' | 'steps' | 'tags' | 'source', ReactNode>>;
  /**
   * A control to choose which variant of its sub-recipe a sub-recipe line uses; omitted, none is
   * shown and a stored line's variant is kept as it is.
   */
  subRecipeVariant?: (
    line: LineDraft,
    label: string,
    onChange: (variantId: string | undefined) => void,
  ) => ReactNode;
  /**
   * What a sub-recipe line's sub-recipe makes and weighs, for its "Batches | Weight" switch (#388):
   * the page fetches it and hands it to `show`. Omitted, the switch converts nothing and says why.
   */
  subRecipeSize?: (line: LineDraft, show: (size: SizeSource) => ReactNode) => ReactNode;
  /**
   * Extra words under a line, such as "scaled ×1.5 in this variant"; `choose` picks what the line
   * uses, as its ingredient picker would (an import's review offers its candidates this way).
   */
  lineHint?: (line: LineDraft, choose: (item: LineItem) => void) => ReactNode;
  /**
   * Shows each line the page's own way, around or instead of its inputs (an import's review shows a
   * line read, and its inputs when asked); omitted, every line is its inputs.
   */
  lineRow?: (props: LineRowProps) => ReactNode;
  /**
   * Keep amounts as typed, never tidied to their number ("175 g" → "175"): an import's review says its
   * lines by their amount's text alone, beside the variants that change them.
   */
  amountsAsTyped?: boolean;
  /**
   * What a step's "Uses" list shows first (an import's review shows its suggested inputs this way,
   * #484), and how many wait. `change` replaces the step's own fields, as its controls would;
   * `lineLabel` names a line by its key as the step's "Uses" list does.
   */
  /**
   * An import's line as the original names it, by form key, for a line with no ingredient picked
   * (#484): what a step's "Uses" list calls it in place of a bare number. Null for none.
   */
  writtenName?: (lineKey: string) => string | null;
  stepHint?: (
    step: StepDraft,
    stepNumber: number,
    tools: {
      change: (patch: Partial<StepDraft>) => void;
      lineLabel: (lineKey: string) => string;
    },
  ) => UsesHint;
  /**
   * A note on an input, by error path ("title", "lines.<key>.unit", "lines.<key>" for the whole
   * line, "region"): shown under it and read with it, such as how sure an import is of the value.
   */
  fieldNotes?: Readonly<Record<string, FieldNote>>;
  /** Checks of the page's own, run with the form's on submit; their errors also stop the save. */
  validate?: (draft: RecipeDraft) => FieldErrors;
  /**
   * Submit without the form's checks, but for a tag box holding no tag (#383): a draft kept on the
   * device may be unfinished (#106). The server checks it when it is uploaded.
   */
  unchecked?: boolean;
  /** Errors to show from the start: the server's refusal of an uploaded draft. */
  initialErrors?: FieldErrors;
  /**
   * The names other recipes have (#268), so an other name or a title one of them has is refused
   * as it is typed, not only when the server refuses the save. Omitted, only the server checks.
   */
  takenNames?: TakenNames;
  /** Other names an import read, offered under "Also known as" for the cook to add (#270). */
  aliasSuggestions?: readonly string[];
  /** What an imported page offers as the description (#311), and the recipe data's to go back to. */
  descriptionOffer?: DescriptionOffer | null;
  /** The stored tags, suggested as one is typed (#316); omitted, tags are plainly typed. */
  knownTags?: KnownTags;
  /** Told which new tags the cook asks to create, where the save needs to know (#448). */
  newTags?: NewTags;
}

/** An imported page's article introduction, and its recipe data's own description; null where none. */
export interface DescriptionOffer {
  introduction: string | null;
  description: string | null;
}

/**
 * The recipe editor: every field, ingredient lines and steps that can be added, removed and moved,
 * and errors shown on the inputs they concern. It fetches nothing; the page passes in the starting
 * draft, the units, the catalogue and what saving does, so the import review screen can reuse it.
 */
export function RecipeForm({
  initial,
  units,
  catalogue,
  readQuantity,
  readLines,
  onSubmit,
  submitLabel,
  submitSecondary = false,
  beforeActions,
  actionsNote,
  doneTo,
  onDirtyChange,
  onDraftChange,
  beforeSubmit,
  cancel,
  stepPhotos,
  confirmRemoveStep,
  sectionNotes = {},
  subRecipeVariant,
  subRecipeSize,
  lineHint,
  lineRow,
  amountsAsTyped,
  stepHint,
  writtenName,
  fieldNotes,
  validate,
  unchecked,
  initialErrors,
  takenNames,
  aliasSuggestions,
  descriptionOffer,
  knownTags,
  newTags,
}: RecipeFormProps) {
  const { form, formRef, submit, saving, unplaced, insertStepAt, stopAtTags } = useRecipeForm({
    initial,
    onSubmit,
    onDirtyChange,
    onDraftChange,
    fieldNotes,
    validate,
    unchecked,
    initialErrors,
    takenNames,
    knownTags,
  });

  // Names proposed for pasted lines matched to no ingredient, by line key (#426).
  const [proposed, setProposed] = useState<ReadonlyMap<string, string>>(new Map());

  return (
    <form ref={formRef} className="recipe-form" noValidate onSubmit={submit}>
      <FormErrors unplaced={unplaced} />

      <DetailsSection
        form={form}
        initial={initial}
        units={units}
        note={sectionNotes.details}
        takenNames={takenNames}
        aliasSuggestions={aliasSuggestions}
        descriptionOffer={descriptionOffer}
      />
      <LinesSection
        form={form}
        note={sectionNotes.lines}
        units={units}
        catalogue={catalogue}
        readQuantity={readQuantity}
        subRecipeVariant={subRecipeVariant}
        subRecipeSize={subRecipeSize}
        lineHint={lineHint}
        lineRow={lineRow}
        amountsAsTyped={amountsAsTyped}
        proposedName={(key) => proposed.get(key)}
      />
      {readLines && (
        <PasteLines form={form} units={units} readLines={readLines} onProposed={setProposed} />
      )}
      <StepsSection
        form={form}
        note={sectionNotes.steps}
        units={units}
        stepPhotos={stepPhotos}
        confirmRemoveStep={confirmRemoveStep}
        stepHint={stepHint}
        writtenName={writtenName}
        onInsert={insertStepAt}
      />
      <TagsSection form={form} note={sectionNotes.tags} knownTags={knownTags} newTags={newTags} />

      <section className="form-section" aria-labelledby="source-heading">
        <h2 id="source-heading">Source and notes</h2>
        {sectionNotes.source}
        <TextField
          form={form}
          path="source"
          label="Source"
          placeholder="A book, a person or a web address"
        />
        <div className="field">
          <label htmlFor={inputId('notes')}>Notes</label>
          <textarea
            {...form.field('notes')}
            rows={4}
            value={form.draft.notes}
            onChange={(event) => form.update({ ...form.draft, notes: event.target.value }, 'notes')}
          />
          {form.errorFor('notes')}
        </div>
      </section>

      {beforeActions && <div className="field-hint">{beforeActions}</div>}
      <div className="form-actions">
        {(actionsNote || doneTo !== undefined) && (
          <div className="actions-note">
            {actionsNote}
            {doneTo !== undefined && (
              <Link
                to={doneTo}
                className="button primary"
                onClick={(event) => {
                  if (stopAtTags()) event.preventDefault();
                }}
              >
                Done
              </Link>
            )}
          </div>
        )}
        {beforeSubmit}
        <button
          type="submit"
          className={submitSecondary ? 'button' : 'button primary'}
          disabled={saving}
        >
          {saving ? 'Saving…' : submitLabel}
        </button>
        {cancel}
      </div>
    </form>
  );
}

/** The errors that belong to no input on the page, above the form. */
export function FormErrors({ unplaced }: { unplaced: readonly [string, string][] }) {
  if (unplaced.length === 0) return null;
  return (
    <div className="form-errors notice notice-error" role="alert" tabIndex={-1}>
      {unplaced.map(([path, message]) => (
        <p key={path}>{message}</p>
      ))}
    </div>
  );
}
