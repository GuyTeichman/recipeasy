import type { TagNodeOut } from '../api/generated/recipeasy.schemas';
import { type Tagged, tagsInUse } from './matrix';

/**
 * Checkboxes for the manual tags the items are under, ticked ones narrowing the page to the items
 * under every one; shared by the recipe matrix and the Recipes page, whose filter it is (#285).
 */
export function TagFilter({
  items,
  allTags,
  chosen,
  onToggle,
  onClear,
}: {
  items: readonly Tagged[];
  allTags: TagNodeOut[];
  chosen: string[];
  onToggle: (id: string, on: boolean) => void;
  onClear: () => void;
}) {
  const tags = tagsInUse(items, allTags);
  return (
    <fieldset>
      <legend>Tags</legend>
      {tags.length === 0 ? (
        <p className="muted">No recipe has a tag yet.</p>
      ) : (
        <>
          <p className="muted tag-filter-hint">
            Show recipes with every chosen tag, or a tag under it.
          </p>
          <div className="tag-filter">
            {tags.map((tag) => (
              <label key={tag.id}>
                <input
                  type="checkbox"
                  checked={chosen.includes(tag.id)}
                  onChange={(event) => onToggle(tag.id, event.target.checked)}
                />
                <bdi>{tag.name}</bdi>
              </label>
            ))}
          </div>
        </>
      )}
      {chosen.length > 0 && (
        <button type="button" className="button-link" onClick={onClear}>
          Clear tags
        </button>
      )}
    </fieldset>
  );
}
