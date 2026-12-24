import { useMemo } from 'react';
import { useListAllVariants } from '../api/generated/recipeasy';

/** The names of all recipes' variants, by id, for lines that use one: asked for only when `used`. */
export function useVariantNames(used: boolean): ReadonlyMap<string, string> {
  const variants = useListAllVariants({ query: { enabled: used, staleTime: 30_000 } });
  return useMemo(
    () => new Map((variants.data ?? []).map((variant) => [variant.id, variant.name])),
    [variants.data],
  );
}
