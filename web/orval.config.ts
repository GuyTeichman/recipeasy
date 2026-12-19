import { defineConfig } from 'orval';

// Generates the typed API client and TanStack Query hooks from the backend's OpenAPI schema.
// Regenerate with `npm run api` (dumps the schema from the backend, then runs this); never edit the output.
export default defineConfig({
  recipeasy: {
    input: './openapi.json',
    output: {
      mode: 'split',
      target: './src/api/generated/recipeasy.ts',
      client: 'react-query',
      httpClient: 'fetch',
      // Operation paths already start with /api, so requests stay same-origin: the Vite proxy in dev,
      // FastAPI itself once it serves the built app.
      baseUrl: '',
      clean: true,
      formatter: 'prettier',
      override: {
        mutator: { path: './src/api/fetcher.ts', name: 'apiFetch' },
        fetch: {
          // Throw on a non-2xx response, so TanStack Query sees an error instead of a "successful" 404 or 502.
          forceSuccessResponse: true,
          // Resolve to the response body itself; callers rarely need the status or headers of a success.
          includeHttpResponseReturnType: false,
        },
        operations: {
          // A read sent as a POST (its body is a list of recipes, each with its own scale): a query, cached by its body,
          // not a mutation.
          get_combined_shopping_list: { query: { useQuery: true, useMutation: false } },
        },
      },
    },
  },
});
