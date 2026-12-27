import type { ReactNode } from 'react';
import type { SizeSource } from './amountSwitch';
import type { LineDraft } from './draft';
import { SubRecipeSizeFetch } from './SubRecipeSizeFetch';

/** The edit pages' `subRecipeSize`: each sub-recipe line's size, fetched. */
export const showSubRecipeSize = (line: LineDraft, show: (size: SizeSource) => ReactNode) => (
  <SubRecipeSizeFetch line={line} show={show} />
);
