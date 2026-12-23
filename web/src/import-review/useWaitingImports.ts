import { useEffect } from 'react';
import { useListImports } from '../api/generated/recipeasy';
import { pruneChoices } from './choices';

/** The imports in review; what this device kept for any other is dropped once the server has listed them. */
export function useWaitingImports() {
  const imports = useListImports();
  // Only from a list fetched while the page is open, not one the cache held before.
  const listed = imports.isFetchedAfterMount && imports.isSuccess && !imports.isFetching;
  const { data } = imports;
  useEffect(() => {
    if (listed && data) pruneChoices(data.map((item) => item.id));
  }, [listed, data]);
  return imports;
}
