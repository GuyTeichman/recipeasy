import type { RouteObject } from 'react-router';
import { Layout } from './Layout';
import { CombinedShoppingListPage } from './pages/CombinedShoppingListPage';
import { ImportReviewPage } from './pages/ImportReviewPage';
import { ImportStartPage } from './pages/ImportStartPage';
import { EditIngredientPage, NewIngredientPage } from './pages/IngredientEditPages';
import { IngredientListPage } from './pages/IngredientListPage';
import { NotFoundPage } from './pages/NotFoundPage';
import { EditRecipePage, NewRecipePage } from './pages/RecipeEditPages';
import { RecipeListPage } from './pages/RecipeListPage';
import { RecipeMatrixPage } from './pages/RecipeMatrixPage';
import { RecipeViewPage } from './pages/RecipeViewPage';
import { SearchPage } from './pages/SearchPage';
import { SettingsPage } from './pages/SettingsPage';
import { ShoppingListPage } from './pages/ShoppingListPage';
import { EditVariantPage, NewVariantPage } from './pages/VariantEditPages';

/** Every page of the app. Shared by the browser router (main.tsx) and the tests' memory router. */
export const routes: RouteObject[] = [
  {
    path: '/',
    element: <Layout />,
    children: [
      { index: true, element: <RecipeListPage /> },
      { path: 'matrix', element: <RecipeMatrixPage /> },
      { path: 'search', element: <SearchPage /> },
      { path: 'settings', element: <SettingsPage /> },
      { path: 'shopping-list', element: <CombinedShoppingListPage /> },
      { path: 'recipes/new', element: <NewRecipePage /> },
      { path: 'recipes/:recipeId', element: <RecipeViewPage /> },
      { path: 'recipes/:recipeId/edit', element: <EditRecipePage /> },
      { path: 'recipes/:recipeId/shopping-list', element: <ShoppingListPage /> },
      { path: 'recipes/:recipeId/variants/new', element: <NewVariantPage /> },
      { path: 'recipes/:recipeId/variants/:variantId', element: <RecipeViewPage /> },
      { path: 'recipes/:recipeId/variants/:variantId/edit', element: <EditVariantPage /> },
      {
        path: 'recipes/:recipeId/variants/:variantId/shopping-list',
        element: <ShoppingListPage />,
      },
      { path: 'ingredients', element: <IngredientListPage /> },
      { path: 'ingredients/new', element: <NewIngredientPage /> },
      { path: 'ingredients/:ingredientId', element: <EditIngredientPage /> },
      { path: 'imports', element: <ImportStartPage /> },
      { path: 'imports/:importId', element: <ImportReviewPage /> },
      { path: '*', element: <NotFoundPage /> },
    ],
  },
];
