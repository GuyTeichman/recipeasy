import type { DerivedTagGuideOut, DerivedTagsOut } from '../api/generated/recipeasy.schemas';
import { derivedBadges, KOSHER_LABELS, summarizeBadges, type DerivedBadge } from './results';

const SYMBOLS = { yes: '✓', no: '✗', unknown: '?' } as const;

/**
 * A result's derived diet and allergen tags: one line naming the tags that read yes and counting
 * the rest, opening to every tag with its value. Nothing at all when they are hidden.
 */
export function DerivedTags({
  derived,
  guide,
}: {
  derived: DerivedTagsOut | null;
  guide: DerivedTagGuideOut;
}) {
  const badges = derivedBadges(derived, guide);
  if (badges === null || derived === null) return null;
  const summary = summarizeBadges(badges);
  return (
    <details className="derived">
      <summary>
        <span className="derived-yes">
          {summary.yes.length > 0 ? `✓ ${summary.yes.join(', ')}` : 'No diet tag confirmed'}
        </span>
        <span className="muted">
          {' · '}
          {summary.no} no · {summary.unknown} unknown
        </span>
      </summary>
      <ul className="derived-badges" aria-label="Diet and allergen tags">
        {badges.map((badge) => (
          <Badge key={badge.key} badge={badge} />
        ))}
      </ul>
      <p className="derived-label">Meat, dairy or parve: {KOSHER_LABELS[derived.kosher_label]}</p>
      {badges.some((badge) => badge.assumesSourcing) && (
        <p className="muted derived-note">* {guide.sourcing_note}</p>
      )}
    </details>
  );
}

function Badge({ badge }: { badge: DerivedBadge }) {
  // The value is written out, never shown by colour or symbol alone.
  const value = badge.optionalOnly ? 'no, optional ingredients only' : badge.value;
  return (
    <li className={`derived-badge ${badge.value}`}>
      <span aria-hidden="true">{SYMBOLS[badge.value]} </span>
      {badge.label}
      {badge.assumesSourcing && '*'}: {value}
    </li>
  );
}
