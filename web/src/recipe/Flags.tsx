import type { FlagReason } from '../api/generated/recipeasy.schemas';
import { FLAG_LABELS } from './format';

/** What needs checking on a line or step, in words; the warning sign is decoration. */
export function Flags({ flags }: { flags: FlagReason[] }) {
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
