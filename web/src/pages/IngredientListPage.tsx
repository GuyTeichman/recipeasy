import { useState } from 'react';
import { Link } from 'react-router';
import { EditLink } from '../offline/OfflineParts';
import { useGetDerivedTagGuide, useListIngredients } from '../api/generated/recipeasy';
import type { IngredientOut } from '../api/generated/recipeasy.schemas';
import { useCanWrite } from '../auth/session';
import { searchKey } from '../recipe-form/useCatalogue';
import { isolated } from '../text';

const count = (n: number) => (n === 1 ? '1 ingredient' : `${n} ingredients`);
const unknownFlags = (n: number) => (n === 1 ? '1 flag unknown' : `${n} flags unknown`);

/**
 * /ingredients: the catalogue, by name, with a search over names and other names, how many diet and
 * allergen flags each leaves unknown, and a filter to just those (#233).
 */
export function IngredientListPage() {
  const ingredients = useListIngredients();
  // An ingredient's page is its editor: a reader (#47) sees the names only.
  const writable = useCanWrite();
  // The flag list, to count what each ingredient leaves unknown. Without it the list still shows.
  const guide = useGetDerivedTagGuide({ query: { staleTime: Infinity } });
  const flagKeys = guide.data?.flags.map((flag) => flag.key);
  const unknownCount = (ingredient: IngredientOut) =>
    flagKeys ? flagKeys.filter((flag) => !(flag in ingredient.flags)).length : 0;
  const [query, setQuery] = useState('');
  const [onlyUnknown, setOnlyUnknown] = useState(false);
  const key = searchKey(query);
  const filtering = key !== '' || (onlyUnknown && flagKeys !== undefined);
  const shown = (ingredients.data ?? []).filter(
    (ingredient) =>
      (key === '' ||
        [ingredient.name, ...ingredient.aliases].some((n) => searchKey(n).includes(key))) &&
      (!onlyUnknown || flagKeys === undefined || unknownCount(ingredient) > 0),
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
          dir="auto"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
        />
      </div>
      {flagKeys && (
        <label className="check unknown-filter">
          <input
            type="checkbox"
            checked={onlyUnknown}
            onChange={(event) => setOnlyUnknown(event.target.checked)}
          />
          Only ingredients with unknown flags
        </label>
      )}
      {ingredients.isPending ? (
        <p role="status">Loading ingredients…</p>
      ) : ingredients.isError ? (
        <p role="alert" className="error">
          Could not load ingredients. Check that the server is running, then reload.
        </p>
      ) : (
        <>
          <p role="status" className="muted">
            {!filtering
              ? count(ingredients.data.length)
              : shown.length === 0
                ? key === ''
                  ? 'Every ingredient has all its flags recorded.'
                  : `No ingredient matches “${isolated(query.trim())}”.`
                : `${shown.length} of ${count(ingredients.data.length)}`}
          </p>
          <ul className="ingredient-list">
            {shown.map((ingredient) => (
              <li key={ingredient.id}>
                {writable ? (
                  <Link to={`/ingredients/${ingredient.id}`} dir="auto">
                    {ingredient.name}
                  </Link>
                ) : (
                  <bdi>{ingredient.name}</bdi>
                )}
                {ingredient.aliases.length > 0 && (
                  <span className="muted"> · {ingredient.aliases.map(isolated).join(', ')}</span>
                )}
                {unknownCount(ingredient) > 0 && (
                  <span className="unknown-flags">{unknownFlags(unknownCount(ingredient))}</span>
                )}
              </li>
            ))}
          </ul>
        </>
      )}
    </>
  );
}
