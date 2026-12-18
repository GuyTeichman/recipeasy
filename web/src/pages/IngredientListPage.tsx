import { useState } from 'react';
import { Link } from 'react-router';
import { EditLink } from '../offline/OfflineParts';
import { useListIngredients } from '../api/generated/recipeasy';
import { useCanWrite } from '../auth/session';
import { searchKey } from '../recipe-form/useCatalogue';

const count = (n: number) => (n === 1 ? '1 ingredient' : `${n} ingredients`);

/** /ingredients: the catalogue, by name, with a search over names and other names. */
export function IngredientListPage() {
  const ingredients = useListIngredients();
  // An ingredient's page is its editor: a reader (#47) sees the names only.
  const writable = useCanWrite();
  const [query, setQuery] = useState('');
  const key = searchKey(query);
  const shown = (ingredients.data ?? []).filter(
    (ingredient) =>
      key === '' ||
      [ingredient.name, ...ingredient.aliases].some((n) => searchKey(n).includes(key)),
  );

  return (
    <>
      <div className="page-heading">
        <h1>Ingredients</h1>
        <span className="page-heading-actions">
          <EditLink to="/categories-and-tags" className="button-link">
            Categories and tags
          </EditLink>
          <EditLink to="/ingredients/new" className="button-link primary">
            New ingredient
          </EditLink>
        </span>
      </div>
      <div className="field ingredient-search">
        <label htmlFor="ingredient-search">Search ingredients</label>
        <input
          id="ingredient-search"
          type="search"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
        />
      </div>
      {ingredients.isPending ? (
        <p role="status">Loading ingredients…</p>
      ) : ingredients.isError ? (
        <p role="alert" className="error">
          Could not load ingredients. Check that the server is running, then reload.
        </p>
      ) : (
        <>
          <p role="status" className="muted">
            {key === ''
              ? count(ingredients.data.length)
              : shown.length === 0
                ? `No ingredient matches “${query.trim()}”.`
                : `${shown.length} of ${count(ingredients.data.length)}`}
          </p>
          <ul className="ingredient-list">
            {shown.map((ingredient) => (
              <li key={ingredient.id}>
                {writable ? (
                  <Link to={`/ingredients/${ingredient.id}`}>{ingredient.name}</Link>
                ) : (
                  ingredient.name
                )}
                {ingredient.aliases.length > 0 && (
                  <span className="muted"> · {ingredient.aliases.join(', ')}</span>
                )}
              </li>
            ))}
          </ul>
        </>
      )}
    </>
  );
}
