import { useId, useState } from 'react';
import { useGetDerivedTagGuide } from '../api/generated/recipeasy';
import type {
  DerivedTagGuideOut,
  DerivedTagsOut,
  RecipeView,
} from '../api/generated/recipeasy.schemas';
import { useCanWrite } from '../auth/session';
import { EditLink } from '../offline/OfflineParts';
import { DerivedTagList } from '../search/DerivedTags';
import { derivedBadges } from '../search/results';
import { dietSummary, fewOf, labelChecks, unrecordedFacts, type LabelCheck } from './diet';

/**
 * A recipe's (or variant's) diet and allergen tags in a few lines, every tag with its state behind
 * "Details" (#338). It says plainly when nothing is known, and when the tags are hidden.
 */
export function DietCard({
  recipe,
  needsReview,
}: {
  recipe: Pick<RecipeView, 'derived_tags' | 'unrecorded_flags'>;
  /** The variant shown needs review itself, which is why its tags are hidden. */
  needsReview: boolean;
}) {
  const derived = recipe.derived_tags;
  const guide = useGetDerivedTagGuide({
    // Read afresh for each recipe shown: what Kosher for Passover reads follows the kitniyot setting,
    // which another device may have changed (#477).
    query: { enabled: derived !== null },
  });
  return (
    <section className="diet-card" aria-label="Diet and allergens">
      {derived === null ? (
        <p>
          <strong>Diet and allergens:</strong> not shown until{' '}
          {needsReview ? 'this variant' : 'a variant this recipe uses'} is reviewed.
        </p>
      ) : Array.isArray(guide.data?.tags) ? (
        // A copy kept offline before this field has none.
        <Known derived={derived} unrecorded={recipe.unrecorded_flags ?? []} guide={guide.data} />
      ) : (
        <p>
          <strong>Diet and allergens:</strong>{' '}
          {guide.isError ? 'could not be loaded.' : <span className="muted">loading…</span>}
        </p>
      )}
    </section>
  );
}

function Known({
  derived,
  unrecorded,
  guide,
}: {
  derived: DerivedTagsOut;
  unrecorded: RecipeView['unrecorded_flags'];
  guide: DerivedTagGuideOut;
}) {
  const [open, setOpen] = useState(false);
  const detailsId = useId();
  const summary = dietSummary(derived, guide);
  const gaps = unrecordedFacts(derived, guide, unrecorded);
  const checks = labelChecks(derived, guide);
  return (
    <>
      <div className="diet-summary">
        <div className="diet-lines">
          {summary === null ? (
            <p>
              <strong>Diet and allergens:</strong> unknown.{' '}
              {gaps.length > 0
                ? 'Not all its ingredients are classified yet.'
                : 'Its ingredients are not all listed.'}
            </p>
          ) : (
            <>
              {(summary.contains.length > 0 || summary.not.length > 0) && (
                <p>
                  {summary.contains.length > 0 && (
                    <>
                      <strong>Contains:</strong> {summary.contains.join(', ')}
                      {summary.not.length > 0 && ' · '}
                    </>
                  )}
                  {summary.not.join(' · ')}
                </p>
              )}
              {summary.unknown.length > 0 && (
                // All of them: a reader with an allergy must not have to look for one.
                <p className="muted">Not known: {summary.unknown.join(', ')}</p>
              )}
              {summary.canBe.length > 0 && (
                <p className="muted">{fewOf(summary.canBe, 4, ' · ')} with suitable products</p>
              )}
              {checks.length > 0 && <CheckLine checks={checks} />}
              {summary.sourced.length > 0 && (
                <p className="muted">
                  {summary.sourced.join(' · ')}: {uncapitalised(guide.sourcing_note)}
                </p>
              )}
            </>
          )}
        </div>
        <button
          type="button"
          className="text-button"
          aria-expanded={open}
          aria-controls={open ? detailsId : undefined}
          onClick={() => setOpen(!open)}
        >
          {open ? 'Close' : 'Details'}
          <span className="sr-only"> of diet and allergens</span>
        </button>
      </div>
      {open && (
        <div id={detailsId} className="diet-details">
          <DerivedTagList
            derived={derived}
            badges={derivedBadges(derived, guide, true) ?? []}
            guide={guide}
          />
          {checks.length > 0 && <ToCheck checks={checks} />}
          {gaps.length > 0 && <Gaps gaps={gaps} />}
          {/* As a sub-recipe with no lines leaves it: no ingredient to name. */}
          {gaps.length === 0 && derived.tags.some((tag) => tag.value === 'unknown') && (
            <p>Unknown because its ingredients are not all listed.</p>
          )}
          <p className="muted derived-note">{guide.disclaimer}</p>
        </div>
      )}
    </>
  );
}

/**
 * The one line naming what to check on the label (#234): each ingredient once, with the flags a
 * yes rests on. It says what to check, never that the recipe is not what its tags say (rule 7).
 */
function CheckLine({ checks }: { checks: LabelCheck[] }) {
  return (
    <p className="check-line">
      <strong>Check the label:</strong>{' '}
      {checks.map((check, i) => (
        <span key={check.ingredientId}>
          {i > 0 && ', '}
          {check.optional && 'optional '}
          <bdi>{check.name}</bdi> ({check.flags.join(', ')})
        </span>
      ))}
    </p>
  );
}

/** In the details: each ingredient to check, a link to its page, and what rests on it. */
function ToCheck({ checks }: { checks: LabelCheck[] }) {
  const writable = useCanWrite();
  return (
    <>
      <p>To check on the label:</p>
      <ul className="diet-gaps" aria-label="To check on the label">
        {checks.map((check) => (
          <li key={check.ingredientId}>
            {writable ? (
              <EditLink to={`/ingredients/${check.ingredientId}`}>
                <bdi>{check.name}</bdi>
              </EditLink>
            ) : (
              <bdi>{check.name}</bdi>
            )}
            : {check.flags.join(', ')} — for {check.for.join(', ')}
            {check.optional && ' (optional)'}
          </li>
        ))}
      </ul>
    </>
  );
}

/** What to record for the unknown tags to be known, each ingredient a link to where it is recorded. */
function Gaps({ gaps }: { gaps: ReturnType<typeof unrecordedFacts> }) {
  const writable = useCanWrite();
  return (
    <>
      <p>Unknown because of what is not recorded:</p>
      <ul className="diet-gaps">
        {gaps.map((gap) => (
          <li key={gap.ingredientId}>
            {writable ? (
              <EditLink to={`/ingredients/${gap.ingredientId}`}>
                <bdi>{gap.name}</bdi>
              </EditLink>
            ) : (
              <bdi>{gap.name}</bdi>
            )}
            : {gap.missing === null ? 'nothing recorded' : gap.missing.join(', ')}
          </li>
        ))}
      </ul>
    </>
  );
}

const uncapitalised = (sentence: string) => sentence.charAt(0).toLowerCase() + sentence.slice(1);
