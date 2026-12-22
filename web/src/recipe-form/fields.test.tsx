import { render } from '@testing-library/react';
import { expect, it } from 'vitest';
import { emptyDraft } from './draft';
import { RECIPE_FIELDS, RECIPE_PATHS } from './fields';
import { RecipeForm } from './RecipeForm';

// The table cannot make the form draw an input: a field declared without one would only be kept.
it('gives every field in the table an input showing its value', () => {
  const props = RECIPE_PATHS.map((path) => [RECIPE_FIELDS[path].prop, `typed ${path}`]);
  const { container } = render(
    <RecipeForm
      initial={{ ...emptyDraft(), ...Object.fromEntries(props) }}
      units={[]}
      catalogue={{
        search: () => Promise.resolve([]),
        createIngredient: () => Promise.reject(new Error('not used')),
      }}
      onSubmit={() => Promise.resolve()}
      submitLabel="Save"
    />,
  );
  const shown = RECIPE_PATHS.map(
    (path) => container.querySelector<HTMLInputElement>(`#f-${path}`)?.value,
  );
  expect(shown).toEqual(RECIPE_PATHS.map((path) => `typed ${path}`));
});
