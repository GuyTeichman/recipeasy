import type { ReactNode } from 'react';
import type { RouteObject } from 'react-router';
import { Layout } from './Layout';
import { OfflineLock } from './offline/OfflineParts';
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

/** A page that saves to the server: read-only while offline. */
const editor = (page: ReactNode) => <OfflineLock>{page}</OfflineLock>;

/** Every page of the app. Shared by the browser router (main.tsx) and the tests' memory router. */
export const routes: RouteObject[] = [
  {
    path: '/',
    element: <Layout />,
    children: [
      { index: true, element: <RecipeListPage /> },
      { path: 'matrix', element: <RecipeMatrixPage /> },
      { path: 'search', element: <SearchPage /> },
      { path: 'settings', element: editor(<SettingsPage />) },
      { path: 'shopping-list', element: <CombinedShoppingListPage /> },
      { path: 'recipes/new', element: editor(<NewRecipePage />) },
      { path: 'recipes/:recipeId', element: <RecipeViewPage /> },
      { path: 'recipes/:recipeId/edit', element: editor(<EditRecipePage />) },
      { path: 'recipes/:recipeId/shopping-list', element: <ShoppingListPage /> },
      { path: 'recipes/:recipeId/variants/new', element: editor(<NewVariantPage />) },
      { path: 'recipes/:recipeId/variants/:variantId', element: <RecipeViewPage /> },
      { path: 'recipes/:recipeId/variants/:variantId/edit', element: editor(<EditVariantPage />) },
      {
        path: 'recipes/:recipeId/variants/:variantId/shopping-list',
        element: <ShoppingListPage />,
      },
      { path: 'ingredients', element: <IngredientListPage /> },
      { path: 'ingredients/new', element: editor(<NewIngredientPage />) },
      { path: 'ingredients/:ingredientId', element: editor(<EditIngredientPage />) },
      { path: 'imports', element: editor(<ImportStartPage />) },
      { path: 'imports/:importId', element: editor(<ImportReviewPage />) },
      { path: '*', element: <NotFoundPage /> },
    ],
  },
];
