import { type ReactNode, useEffect, useId, useRef, useState } from 'react';
import { Link, useLocation, useNavigate, useParams, useSearchParams } from 'react-router';
import { useViewRecipe } from '../api/generated/recipeasy';
import {
  DisplayPreference,
  type FlagReason,
  type LineView,
  type RecipeView,
  type ScalingFlagOut,
  type StepView,
  type SubRecipeView,
} from '../api/generated/recipeasy.schemas';
import { RecipePhoto } from '../recipe/RecipePhoto';
import { StepPhotos } from '../recipe/StepPhotos';
import { ScaleControl } from '../recipe/ScaleControl';
import {
  FLAG_LABELS,
  formatDuration,
  formatFactor,
  formatTemperature,
  groupLines,
  itemSizeLabel,
  NOTE_LABELS,
  sourceUrl,
  UNIT_LABELS,
} from '../recipe/format';
import { scaleFromParams, scaleToParams, scaleToQuery } from '../recipe/scale';
import { useUnitPreference } from '../recipe/useUnitPreference';
import { useWakeLock } from '../recipe/useWakeLock';

/** What a save hands the recipe view through the router: what the method uses more than all of. */
export interface SavedState {
  recipeId: string;
  overused: ScalingFlagOut[];
}

/** One recipe, to cook from: scaled, in the chosen units, with what needs checking flagged. */
export function RecipeViewPage() {
  const { recipeId = '' } = useParams();
  const [searchParams, setSearchParams] = useSearchParams();
  const scale = scaleFromParams(searchParams);
  const [units, setUnits] = useUnitPreference();
  const saved = useSaveNotice();
  useWakeLock();
  const view = useViewRecipe(
    recipeId,
    { ...scaleToQuery(scale), units },
    {
      query: {
        // Keep showing the recipe while a new scale or unit loads, instead of flashing "Loading";
        // but never another recipe's data: the first key part is the recipe's path.
        placeholderData: (previous, previousQuery) =>
          previousQuery?.queryKey[0] === `/api/recipes/${recipeId}/view` ? previous : undefined,
      },
    },
  );
  // The last recipe shown, so a refused scale (422) or a failed refetch keeps it on screen with
  // the error beside the controls; TanStack drops placeholder data once the new query fails.
  const [lastShown, setLastShown] = useState<RecipeView | null>(null);
  if (view.data !== undefined && !view.isPlaceholderData && view.data !== lastShown) {
    setLastShown(view.data);
  }
  const recipe = view.data ?? (lastShown?.id === recipeId ? lastShown : undefined);

  if (recipe === undefined) {
    if (!view.isError) return <p role="status">Loading recipe…</p>;
    if (view.error.status === 404) {
      return (
        <>
          <h1>Recipe not found</h1>
          <p>
            <Link to="/">All recipes</Link>
          </p>
        </>
      );
    }
    return (
      <div role="alert" className="error">
        <p>{failureText(view.error)}</p>
        {scale !== null && (
          <p>
            <Link to={`/recipes/${recipeId}`}>Show it unscaled</Link>
          </p>
        )}
        {view.error.status === 409 && (
          // Its sub-recipes can't be followed (nested too deep, too many): the fix is in the editor.
          <p>
            <Link to={`/recipes/${recipeId}/edit`}>Edit the recipe</Link>
          </p>
        )}
      </div>
    );
  }

  return (
    <article className="recipe">
      <p className="back recipe-nav">
        <Link to="/">All recipes</Link>
        <Link to={`/recipes/${recipe.id}/edit`} className="button-link">
          Edit
        </Link>
      </p>
      <h1>{recipe.title}</h1>
      {saved?.recipeId === recipe.id && saved.overused.length > 0 && (
        <SaveNotice names={saved.overused.map((flag) => overusedName(flag, recipe))} />
      )}
      {recipe.description && <p className="description">{recipe.description}</p>}
      <RecipePhoto url={recipe.photo_url} title={recipe.title} />
      <Metadata recipe={recipe} />
      <section className="controls" aria-label="Scale and units">
        <ScaleControl
          // A new recipe starts its own control state.
          key={recipe.id}
          factor={recipe.factor}
          yieldQuantity={recipe.yield_quantity}
          yieldUnit={recipe.yield_unit}
          initialKind={scale?.kind}
          onChange={(next) => setSearchParams(scaleToParams(next, searchParams), { replace: true })}
        />
        <fieldset className="units-control">
          <legend>Units</legend>
          <div className="segmented">
            {Object.values(DisplayPreference).map((preference) => (
              <label key={preference}>
                <input
                  type="radio"
                  name="units"
                  value={preference}
                  checked={units === preference}
                  onChange={() => setUnits(preference)}
                />
                {UNIT_LABELS[preference]}
              </label>
            ))}
          </div>
        </fieldset>
      </section>
      {view.isError && (
        <p role="alert" className="inline-error">
          {failureText(view.error)} Showing the recipe as last loaded.
        </p>
      )}
      {recipe.factor !== 1 && (
        <p className="scaled-banner" role="status">
          Scaled {formatFactor(recipe.factor)}. Check the flagged lines and steps.
        </p>
      )}
      <div className="recipe-body">
        <Ingredients lines={recipe.lines} />
        <Steps steps={recipe.steps} lines={recipe.lines} />
      </div>
      {recipe.notes && (
        <section>
          <h2>Notes</h2>
          <p className="notes">{recipe.notes}</p>
        </section>
      )}
    </article>
  );
}

function Metadata({ recipe }: { recipe: RecipeView }) {
  const url = recipe.source ? sourceUrl(recipe.source) : null;
  return (
    <>
      <dl className="metadata">
        {recipe.yield_text && <Fact term="Makes">{recipe.yield_text}</Fact>}
        {recipe.servings_text && <Fact term="Serves">{recipe.servings_text}</Fact>}
        {recipe.measured_weight_text && <Fact term="Weighs">{recipe.measured_weight_text}</Fact>}
        {recipe.work_time_s !== null && (
          <Fact term="Work time">{formatDuration(recipe.work_time_s)}</Fact>
        )}
        {recipe.total_time_s !== null && (
          <Fact term="Total time">{formatDuration(recipe.total_time_s)}</Fact>
        )}
        {recipe.complexity !== null && <Fact term="Complexity">{recipe.complexity} / 10</Fact>}
        {recipe.tin_size && (
          <Fact term="Tin">
            {recipe.tin_size}
            <Flags flags={recipe.flags} />
          </Fact>
        )}
        {recipe.source && (
          <Fact term="Source">
            {url ? (
              <a href={url} rel="noopener noreferrer" target="_blank">
                {recipe.source}
              </a>
            ) : (
              recipe.source
            )}
          </Fact>
        )}
      </dl>
      {recipe.tags.length > 0 && (
        <ul className="tags" aria-label="Tags">
          {recipe.tags.map((tag) => (
            <li key={tag.id}>{tag.name}</li>
          ))}
        </ul>
      )}
    </>
  );
}

function Fact({ term, children }: { term: string; children: ReactNode }) {
  return (
    <div>
      <dt>{term}</dt>
      <dd>{children}</dd>
    </div>
  );
}

function Ingredients({ lines }: { lines: LineView[] }) {
  return (
    <section className="ingredients" aria-labelledby="ingredients-heading">
      <h2 id="ingredients-heading">Ingredients</h2>
      {lines.length === 0 ? <p className="muted">No ingredients.</p> : <LineGroups lines={lines} />}
    </section>
  );
}

/** Lines under their group labels; a sub-recipe's own groups use a lower heading level. */
function LineGroups({ lines, nested = false }: { lines: LineView[]; nested?: boolean }) {
  const Heading = nested ? 'h4' : 'h3';
  return groupLines(lines).map((group, index) => (
    <div key={group.label ?? `ungrouped-${index}`} className="line-group">
      {group.label && <Heading>{group.label}</Heading>}
      <ul>
        {group.lines.map((line) => (
          <Line key={line.id} line={line} />
        ))}
      </ul>
    </div>
  ));
}

function Line({ line }: { line: LineView }) {
  const [open, setOpen] = useState(false);
  const panelId = useId();
  // An unmeasured line shows its typed text ("a pinch"); `text` is the backend's display string.
  const amount = line.text ?? line.quantity_text;
  const size = itemSizeLabel(line.item_size);
  const name = line.name ?? 'Unnamed';
  const sub = line.sub_recipe;
  return (
    <li className={line.flags.length > 0 ? 'line flagged' : 'line'}>
      <span className="line-main">
        {amount && <span className="amount">{amount}</span>} {size && <span>{size} </span>}
        {line.sub_recipe_id ? <Link to={`/recipes/${line.sub_recipe_id}`}>{name}</Link> : name}
        {line.prep_note && <span className="muted">, {line.prep_note}</span>}
        {line.optional && <span className="optional"> (optional)</span>}
      </span>
      {line.note && <span className="line-note">{NOTE_LABELS[line.note]}</span>}
      <Flags flags={line.flags} />
      {sub && (
        <button
          type="button"
          className="sub-recipe-toggle"
          aria-expanded={open}
          aria-controls={open ? panelId : undefined}
          onClick={() => setOpen(!open)}
        >
          <span aria-hidden="true">{open ? '▾ ' : '▸ '}</span>
          {open ? 'Hide' : 'Show'} <span className="sr-only">{name}</span>
        </button>
      )}
      {sub && sub.has_flags && !open && (
        // Flags inside a closed sub-recipe would otherwise go unseen.
        <ul className="flags">
          <li className="flag">
            <span aria-hidden="true">⚠ </span>
            Something inside needs checking
          </li>
        </ul>
      )}
      {sub && open && <SubRecipe id={panelId} sub={sub} />}
    </li>
  );
}

/**
 * A sub-recipe opened in place under its line, at the share the line asks for: the backend has
 * already scaled it and put it in the chosen units, so this only lays it out.
 */
function SubRecipe({ id, sub }: { id: string; sub: SubRecipeView }) {
  const made =
    sub.factor_text === null
      ? `Shown as written${sub.yield_text ? `: makes ${sub.yield_text}` : ''}`
      : [sub.yield_text && `Makes ${sub.yield_text}`, `${sub.factor_text} the recipe`]
          .filter(Boolean)
          .join(' · ');
  return (
    <div id={id} className="sub-recipe">
      <p className="muted">{made}</p>
      {sub.tin_size && <p className="muted">Tin: {sub.tin_size}</p>}
      <Flags flags={sub.flags} />
      {sub.lines.length === 0 ? (
        <p className="muted">No ingredients.</p>
      ) : (
        <LineGroups lines={sub.lines} nested />
      )}
      {sub.steps.length > 0 && (
        <>
          <h4>Method</h4>
          <StepList steps={sub.steps} lines={sub.lines} />
        </>
      )}
    </div>
  );
}

function Steps({ steps, lines }: { steps: StepView[]; lines: LineView[] }) {
  return (
    <section className="steps" aria-labelledby="method-heading">
      <h2 id="method-heading">Method</h2>
      {steps.length === 0 ? (
        <p className="muted">No steps.</p>
      ) : (
        <StepList steps={steps} lines={lines} />
      )}
    </section>
  );
}

function StepList({ steps, lines }: { steps: StepView[]; lines: LineView[] }) {
  return (
    <ol>
      {steps.map((step, index) => {
        const details = [
          step.duration_s !== null ? formatDuration(step.duration_s) : null,
          step.temperature !== null
            ? formatTemperature(step.temperature, step.temperature_unit)
            : null,
        ].filter((detail) => detail !== null);
        return (
          <li key={step.id} className={step.flags.length > 0 ? 'step flagged' : 'step'}>
            <p>{step.text}</p>
            {details.length > 0 && <p className="muted">{details.join(' · ')}</p>}
            <Portions step={step} steps={steps} lines={lines} />
            <StepPhotos photos={step.photos} stepNumber={index + 1} />
            <Flags flags={step.flags} />
          </li>
        );
      })}
    </ol>
  );
}

/**
 * How much of its inputs a step uses, for the inputs that take less than all: "½ of Spelt flour
 * (≈ 125 g)", "1 tbsp Lemon juice", "⅓ of step 1". The backend gives the amounts, scaled and in the
 * chosen units; an input with no portion uses all of it and is not listed.
 */
function Portions({
  step,
  steps,
  lines,
}: {
  step: StepView;
  steps: StepView[];
  lines: LineView[];
}) {
  const inputs = [...step.input_line_ids, ...step.input_step_ids].flatMap((id) => {
    const portion = step.portions[id];
    if (portion === undefined) return [];
    const line = lines.find((l) => l.id === id);
    const name = line
      ? (line.name ?? 'Unnamed')
      : `step ${steps.findIndex((s) => s.id === id) + 1}`;
    const text =
      portion.kind === 'amount'
        ? `${portion.text} ${name}`
        : `${portion.text} of ${name}${portion.amount_text ? ` (≈ ${portion.amount_text})` : ''}`;
    return [{ id, text }];
  });
  if (inputs.length === 0) return null;
  return (
    <ul className="portions" aria-label="How much it uses">
      {inputs.map(({ id, text }) => (
        <li key={id}>{text}</li>
      ))}
    </ul>
  );
}

function Flags({ flags }: { flags: FlagReason[] }) {
  if (flags.length === 0) return null;
  return (
    <ul className="flags">
      {flags.map((flag) => (
        <li key={flag} className="flag">
          <span aria-hidden="true">⚠ </span>
          {FLAG_LABELS[flag]}
        </li>
      ))}
    </ul>
  );
}

/** What went wrong, in words: the backend's reason for a refused scale, else a generic failure. */
function failureText(error: { status?: number; info?: unknown }): string {
  if (error.status === 409) {
    // Sub-recipes nested too deep or too many to follow, or an amount out of range.
    const detail = (error.info as { detail?: unknown } | undefined)?.detail;
    return typeof detail === 'string'
      ? `Could not work out this recipe: ${detail.replace(/\.$/, '')}.`
      : 'Could not work out this recipe.';
  }
  if (error.status === 422) {
    const detail = (error.info as { detail?: unknown } | undefined)?.detail;
    const reason = Array.isArray(detail) ? (detail[0] as { msg?: unknown } | undefined)?.msg : null;
    return typeof reason === 'string'
      ? `This recipe cannot be scaled that way: ${reason.replace(/\.$/, '')}.`
      : 'This recipe cannot be scaled that way.';
  }
  return 'Could not load the recipe. Check that the server is running, then reload.';
}

/** "a", "a and b", "a, b and c". */
function listed(names: string[]): string {
  return names.length < 2 ? names.join('') : `${names.slice(0, -1).join(', ')} and ${names.at(-1)}`;
}

/**
 * What the save that opened this page handed it, kept for as long as the page is open; the history
 * entry is cleared at once, so a reload or coming back to it does not say it again.
 */
function useSaveNotice(): SavedState | null {
  const location = useLocation();
  const navigate = useNavigate();
  const [saved] = useState(() => location.state as SavedState | null);
  const carriesState = location.state !== null;
  useEffect(() => {
    if (carriesState) {
      void navigate(location.pathname + location.search, { replace: true, state: null });
    }
  }, [carriesState, navigate, location.pathname, location.search]);
  return saved;
}

/** The notice a save with over-use warnings opens the recipe with, focused so a screen reader reads it. */
function SaveNotice({ names }: { names: string[] }) {
  const notice = useRef<HTMLParagraphElement>(null);
  useEffect(() => notice.current?.focus(), []);
  return (
    <p className="save-notice" role="status" tabIndex={-1} ref={notice}>
      Saved, but the method uses more than all of {listed(names)}. Check the portions of its steps.
    </p>
  );
}

/** A flagged line or step as the view names it: "the wholemeal flour", "the Pound cake", "step 2". */
function overusedName(flag: ScalingFlagOut, recipe: RecipeView): string {
  if (flag.target === 'step') {
    return `step ${recipe.steps.findIndex((step) => step.id === flag.target_id) + 1}`;
  }
  const line = recipe.lines.find((l) => l.id === flag.target_id);
  return line?.name ? `the ${line.name}` : 'a line';
}
