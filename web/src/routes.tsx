import type { RouteObject } from 'react-router';
import { Layout } from './Layout';
import { NotFoundPage } from './pages/NotFoundPage';
import { EditRecipePage, NewRecipePage } from './pages/RecipeEditPages';
import { RecipeListPage } from './pages/RecipeListPage';
import { RecipeViewPage } from './pages/RecipeViewPage';

/** Every page of the app. Shared by the browser router (main.tsx) and the tests' memory router. */
export const routes: RouteObject[] = [
  {
    path: '/',
    element: <Layout />,
    children: [
      { index: true, element: <RecipeListPage /> },
      { path: 'recipes/new', element: <NewRecipePage /> },
      { path: 'recipes/:recipeId', element: <RecipeViewPage /> },
      { path: 'recipes/:recipeId/edit', element: <EditRecipePage /> },
      { path: '*', element: <NotFoundPage /> },
    ],
  },
];
