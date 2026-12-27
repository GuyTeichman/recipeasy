import type { ReactNode } from 'react';
import { useViewRecipe, useViewVariant } from '../api/generated/recipeasy';
import type { SizeSource } from './amountSwitch';
import type { LineDraft } from './draft';

const STALE_MS = 30_000;

/**
 * What a sub-recipe line's sub-recipe (or the variant of it the line takes) makes and weighs, read
 * from its view, unscaled, for the line's "Batches | Weight" switch (#388). A variant's view has its
 * own measured weight where its patch sets one, so the switch converts as the server will.
 */
export function SubRecipeSizeFetch({
  line,
  show,
}: {
  line: LineDraft;
  show: (size: SizeSource) => ReactNode;
}) {
  const item = line.item?.kind === 'recipe' ? line.item : null;
  const variantId = item?.variantId;
  const recipe = useViewRecipe(item?.id ?? '', undefined, {
    query: { enabled: item !== null && variantId === undefined, staleTime: STALE_MS },
  });
  const variant = useViewVariant(item?.id ?? '', variantId ?? '', undefined, {
    query: { enabled: item !== null && variantId !== undefined, staleTime: STALE_MS },
  });
  const view = variantId === undefined ? recipe : variant;
  return show(view.data ?? (view.isError ? 'unavailable' : 'loading'));
}
