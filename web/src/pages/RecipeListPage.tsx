import { Link } from 'react-router';
import { EditLink } from '../offline/OfflineParts';
import { useListAllVariants, useListRecipes } from '../api/generated/recipeasy';
import type { RecipeSummaryOut, VariantListEntryOut } from '../api/generated/recipeasy.schemas';
import { RecipeThumbnail } from '../recipe/RecipePhoto';
import { formatDuration } from '../recipe/format';
import { nameKey } from '../recipe-form/names';

/** One entry of the list: a recipe, or a variant shown as the resolved recipe it is (#283). */
type Entry =
  | { kind: 'recipe'; key: string; name: string; recipe: RecipeSummaryOut }
  | { kind: 'variant'; key: string; name: string; variant: VariantListEntryOut };

/**
 * Recipes and variants in one list, by name as the server orders each (the name key, then the id),
 * so a variant sits where its own name falls, not under its base.
 */
function listEntries(
  recipes: readonly RecipeSummaryOut[],
  variants: readonly VariantListEntryOut[],
): Entry[] {
  const entries: Entry[] = [
    ...recipes.map((recipe): Entry => ({
      kind: 'recipe',
      key: recipe.id,
      name: recipe.title,
      recipe,
    })),
    ...variants.map((variant): Entry => ({
      kind: 'variant',
      key: variant.id,
      name: variant.name,
      variant,
    })),
  ];
  const sortKey = new Map(entries.map((entry) => [entry, nameKey(entry.name)]));
  // Code-point order, as the server's Python sort compares its keys.
  const compare = (a: string, b: string) => (a < b ? -1 : a > b ? 1 : 0);
  return entries.sort((a, b) => compare(sortKey.get(a)!, sortKey.get(b)!) || compare(a.key, b.key));
}

/** Every recipe and every variant, by name: the start page. */
export function RecipeListPage() {
  const recipes = useListRecipes();
  const variants = useListAllVariants();
  return (
    <>
      <div className="page-heading">
        <h1>Recipes</h1>
        <Link to="/matrix">Recipe matrix</Link>
        <EditLink to="/recipes/new" className="button-link primary" draftable>
          New recipe
        </EditLink>
      </div>
      {recipes.isPending ? (
        <p role="status">Loading recipes…</p>
      ) : recipes.isError ? (
        <p role="alert" className="error">
          Could not load recipes. Check that the server is running, then reload.
        </p>
      ) : recipes.data.length === 0 ? (
        <p>No recipes yet.</p>
      ) : (
        <>
          {variants.isError && (
            <p role="alert" className="error">
              Could not load the variants: only recipes are listed. Reload to try again.
            </p>
          )}
          <ul className="recipe-list">
            {listEntries(recipes.data, variants.data ?? []).map((entry) => (
              <li key={entry.key}>
                {entry.kind === 'recipe' ? (
                  <RecipeCard recipe={entry.recipe} />
                ) : (
                  <VariantCard variant={entry.variant} />
                )}
              </li>
            ))}
          </ul>
        </>
      )}
    </>
  );
}

function timesText(item: { work_time_s: number | null; total_time_s: number | null }) {
  return [
    item.work_time_s !== null ? `Work ${formatDuration(item.work_time_s)}` : null,
    item.total_time_s !== null ? `Total ${formatDuration(item.total_time_s)}` : null,
  ]
    .filter((time) => time !== null)
    .join(' · ');
}

function RecipeCard({ recipe }: { recipe: RecipeSummaryOut }) {
  const times = timesText(recipe);
  return (
    <Link to={`/recipes/${recipe.id}`} className="recipe-card">
      <RecipeThumbnail url={recipe.photo_url} />
      <span className="recipe-card-body">
        <span className="recipe-card-title">{recipe.title}</span>
        {recipe.aliases.length > 0 && (
          <span className="muted">Also known as {recipe.aliases.join(', ')}</span>
        )}
        {times && <span className="muted">{times}</span>}
      </span>
    </Link>
  );
}

/** A variant under its own name, its own photo or its base's, and the base it varies. */
function VariantCard({ variant }: { variant: VariantListEntryOut }) {
  const times = timesText(variant);
  return (
    <Link to={`/recipes/${variant.recipe_id}/variants/${variant.id}`} className="recipe-card">
      <RecipeThumbnail url={variant.photo_url} />
      <span className="recipe-card-body">
        <span className="recipe-card-title">{variant.name}</span>
        <span className="muted">Variant of {variant.base_title}</span>
        {times && <span className="muted">{times}</span>}
      </span>
    </Link>
  );
}
