import type { ReactNode } from 'react';
import type { RouteObject } from 'react-router';
import { AuthGate, OwnerOnly } from './auth/AuthParts';
import { DraftConflictPage } from './drafts/DraftConflictPage';
import { DraftEditPage } from './drafts/DraftEditPage';
import { DraftsPage } from './drafts/DraftsPage';
import { ErrorPage } from './ErrorPage';
import { Layout } from './Layout';
import { OfflineLock } from './offline/OfflineParts';
import { CategoryPage } from './catalogue/CategoryPage';
import { TagPage } from './catalogue/TagPage';
import { CategoriesTagsPage, ChooseOne } from './pages/CategoriesTagsPage';
import { CombinedShoppingListPage } from './pages/CombinedShoppingListPage';
import { ImportNewIngredientsPage } from './pages/ImportNewIngredientsPage';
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
import { ShelfPage } from './pages/ShelfPage';
import { SettingsPage } from './pages/SettingsPage';
import { SuggestTagsPage } from './pages/SuggestTagsPage';
import { UsersPage } from './pages/UsersPage';
import { ShoppingListPage } from './pages/ShoppingListPage';
import { EditVariantPage, NewVariantPage } from './pages/VariantEditPages';

/** A page that saves to the server: owners only (#47), and read-only while offline. */
const editor = (page: ReactNode) => (
  <OwnerOnly>
    <OfflineLock>{page}</OfflineLock>
  </OwnerOnly>
);
/** A page that changes the library but works offline too, as a local draft: owners only. */
const owners = (page: ReactNode) => <OwnerOnly>{page}</OwnerOnly>;

/** Every page of the app. Shared by the browser router (main.tsx) and the tests' memory router. */
export const routes: RouteObject[] = [
  {
    path: '/',
    // Signed out where sign-in is needed (#47): the sign-in page, whatever the address.
    element: (
      <AuthGate>
        <Layout />
      </AuthGate>
    ),
    // The frame itself failed: the message stands alone.
    errorElement: (
      <main className="page">
        <ErrorPage />
      </main>
    ),
    children: [
      {
        // A page that fails to draw leaves the header and its links standing.
        errorElement: <ErrorPage />,
        children: [
          { index: true, element: <RecipeListPage /> },
          { path: 'matrix', element: <RecipeMatrixPage /> },
          { path: 'shelves/:tagId', element: <ShelfPage /> },
          { path: 'search', element: <SearchPage /> },
          {
            path: 'settings',
            element: (
              <OfflineLock>
                <SettingsPage />
              </OfflineLock>
            ),
          },
          { path: 'shopping-list', element: <CombinedShoppingListPage /> },
          // Offline, these two start a draft on the device instead of locking (#106).
          { path: 'recipes/new', element: owners(<NewRecipePage />) },
          { path: 'recipes/:recipeId', element: <RecipeViewPage /> },
          { path: 'recipes/:recipeId/edit', element: owners(<EditRecipePage />) },
          { path: 'recipes/:recipeId/shopping-list', element: <ShoppingListPage /> },
          { path: 'recipes/:recipeId/variants/new', element: editor(<NewVariantPage />) },
          { path: 'recipes/:recipeId/variants/:variantId', element: <RecipeViewPage /> },
          {
            path: 'recipes/:recipeId/variants/:variantId/edit',
            element: editor(<EditVariantPage />),
          },
          {
            path: 'recipes/:recipeId/variants/:variantId/shopping-list',
            element: <ShoppingListPage />,
          },
          { path: 'ingredients', element: <IngredientListPage /> },
          { path: 'ingredients/new', element: editor(<NewIngredientPage />) },
          { path: 'ingredients/:ingredientId', element: editor(<EditIngredientPage />) },
          {
            // The outline stays put while the tag or category page beside it changes (#499).
            path: 'categories-and-tags',
            element: editor(<CategoriesTagsPage />),
            children: [
              { index: true, element: <ChooseOne what="tag" /> },
              { path: 'tags/:tagId', element: <TagPage /> },
              { path: 'categories', element: <ChooseOne what="category" /> },
              { path: 'categories/:categoryId', element: <CategoryPage /> },
            ],
          },
          { path: 'suggest-tags', element: editor(<SuggestTagsPage />) },
          { path: 'imports', element: editor(<ImportStartPage />) },
          { path: 'imports/:importId', element: editor(<ImportReviewPage />) },
          { path: 'imports/:importId/recipe', element: editor(<ImportReviewPage recipeOnly />) },
          {
            path: 'imports/:importId/new-ingredients',
            element: editor(<ImportNewIngredientsPage />),
          },
          { path: 'users', element: editor(<UsersPage />) },
          { path: 'drafts', element: owners(<DraftsPage />) },
          { path: 'drafts/:draftId', element: owners(<DraftEditPage />) },
          { path: 'drafts/:draftId/conflict', element: owners(<DraftConflictPage />) },
          { path: '*', element: <NotFoundPage /> },
        ],
      },
    ],
  },
];
