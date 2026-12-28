import { useGetDerivedTagGuide, useListCategories } from '../api/generated/recipeasy';

/** The flag list and categories the ingredient form offers; both rarely change. */
export function useFormLists() {
  const guide = useGetDerivedTagGuide({ query: { staleTime: Infinity } });
  const categories = useListCategories({ query: { staleTime: 60_000 } });
  return {
    flags: guide.data?.flags,
    flagsFailed: guide.isError,
    categories: categories.data,
  };
}
