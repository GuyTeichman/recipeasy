import { useState } from 'react';
import type { DerivedTagGuideOut, DerivedTagsOut } from '../api/generated/recipeasy.schemas';
import {
  derivedBadges,
  KOSHER_LABELS,
  summarizeBadges,
  valueWords,
  type DerivedBadge,
} from './results';

const SYMBOLS = { yes: '✓', no: '✗', unknown: '?' } as const;

/**
 * A result's derived diet and allergen tags. Closed, one line names the tags that read yes and
 * counts the rest; open, each tag shows once, as a chip, and the line keeps only the counts.
 * Nothing at all when they are hidden.
 */
export function DerivedTags({
  derived,
  guide,
}: {
  derived: DerivedTagsOut | null;
  guide: DerivedTagGuideOut;
}) {
  const [open, setOpen] = useState(false);
  const badges = derivedBadges(derived, guide);
  if (badges === null || derived === null) return null;
  const summary = summarizeBadges(badges);
  const counts = `${summary.no} no · ${summary.unknown} unknown`;
  return (
    <details className="derived" onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary>
        {open ? (
          <span>
            Diet and allergens{' '}
            <span className="muted">
              · {summary.yes.length} yes · {counts}
            </span>
          </span>
        ) : (
          <>
            <span className="derived-yes">
              {summary.yes.length > 0 ? `✓ ${summary.yes.join(', ')}` : 'No diet tag confirmed'}
            </span>
            <span className="muted"> · {counts}</span>
          </>
        )}
      </summary>
      <DerivedTagList derived={derived} badges={badges} guide={guide} />
    </details>
  );
}

/** The tags as chips, the kosher label and the sourcing note: Search's and the recipe page's list. */
export function DerivedTagList({
  derived,
  badges,
  guide,
}: {
  derived: DerivedTagsOut;
  badges: DerivedBadge[];
  guide: DerivedTagGuideOut;
}) {
  return (
    <>
      <ul className="derived-badges" aria-label="Diet and allergen tags">
        {badges.map((badge) => (
          <Badge key={badge.key} badge={badge} />
        ))}
      </ul>
      {/* The chips' symbols in words; a screen reader hears each chip's value instead. */}
      <p className="muted derived-legend" aria-hidden="true">
        ✓ yes · ✗ no · ? unknown
      </p>
      <p className="derived-label">
        Meat, dairy or parve: {KOSHER_LABELS[derived.kosher_label] ?? 'unknown'}
      </p>
      {badges.some((badge) => badge.assumesSourcing) && (
        <p className="muted derived-note">* {guide.sourcing_note}</p>
      )}
    </>
  );
}

function Badge({ badge }: { badge: DerivedBadge }) {
  // Seen: symbol, colour and name (an optional-only no says so). Heard: the name and the value in
  // words. Never colour alone, and the legend gives the symbols in words.
  return (
    <li className={`derived-badge ${badge.value}`}>
      <span aria-hidden="true">{SYMBOLS[badge.value]} </span>
      {badge.label}
      {badge.assumesSourcing && '*'}
      <span className="sr-only">: {valueWords(badge)}</span>
      {badge.optionalOnly && <span aria-hidden="true"> (optional only)</span>}
    </li>
  );
}
