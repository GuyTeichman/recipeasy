import { Link } from 'react-router';
import { useListRecipes } from '../api/generated/recipeasy';
import type { RecipeSummaryOut } from '../api/generated/recipeasy.schemas';
import { PhotoPlaceholder } from '../recipe/PhotoPlaceholder';
import { formatDuration } from '../recipe/format';

/** Every recipe, by title: the start page. */
export function RecipeListPage() {
  const recipes = useListRecipes();
  return (
    <>
      <div className="page-heading">
        <h1>Recipes</h1>
        <Link to="/matrix">Recipe matrix</Link>
        <Link to="/recipes/new" className="button-link primary">
          New recipe
        </Link>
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
        <ul className="recipe-list">
          {recipes.data.map((recipe) => (
            <li key={recipe.id}>
              <RecipeCard recipe={recipe} />
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

function RecipeCard({ recipe }: { recipe: RecipeSummaryOut }) {
  const times = [
    recipe.work_time_s !== null ? `Work ${formatDuration(recipe.work_time_s)}` : null,
    recipe.total_time_s !== null ? `Total ${formatDuration(recipe.total_time_s)}` : null,
  ].filter((time) => time !== null);
  return (
    <Link to={`/recipes/${recipe.id}`} className="recipe-card">
      {/* The list does not show photos yet; every card gets the same neutral placeholder. */}
      <PhotoPlaceholder />
      <span className="recipe-card-body">
        <span className="recipe-card-title">{recipe.title}</span>
        {times.length > 0 && <span className="muted">{times.join(' · ')}</span>}
      </span>
    </Link>
  );
}
