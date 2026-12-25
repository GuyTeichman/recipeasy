import { Link } from 'react-router';
import type { LineView } from '../api/generated/recipeasy.schemas';
import { useOffline } from '../offline/connection';
import { subRecipeIssues } from './issues';

/**
 * What needs checking inside a closed sub-recipe, named and linked: "Vanilla sponge: check the tin
 * size". Its flags would otherwise go unseen; with none, it says nothing.
 */
export function SubRecipeIssues({ line }: { line: LineView }) {
  // Offline, a page opens unscaled: a scale it was not saved at could not be shown.
  const issues = subRecipeIssues(line, !useOffline());
  if (issues.length === 0) return null;
  return (
    <ul className="flags">
      {issues.map(({ id, name, to, check }) => (
        <li key={id} className="flag">
          <span aria-hidden="true">⚠ </span>
          <Link to={to}>
            <bdi>{name}</bdi>
          </Link>
          : check {check}
        </li>
      ))}
    </ul>
  );
}
