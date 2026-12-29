/**
 * What the ingredient form's category and flag inputs (FlagFields.tsx) remember, shared by the
 * ingredient page and the import review's "New ingredients" step (#532).
 */
import { useState } from 'react';
import type { CategoryOut, FlagOut } from '../api/generated/recipeasy.schemas';
import {
  prefillFromCategory,
  withDepends,
  withFlag,
  type FlagValue,
  type IngredientDraft,
} from './draft';

/**
 * What one form remembers between picks: the flags the last category pick filled in that the cook
 * has not touched since, and those the cook set by hand (unknown included), which a pick never fills.
 */
export function useFlagPicks(categories: CategoryOut[] | undefined) {
  const [prefilled, setPrefilled] = useState<string[]>([]);
  const [chosen, setChosen] = useState<string[]>([]);
  /** The draft with this category picked, and the flags it implies (their errors no longer hold). */
  const pickCategory = (draft: IngredientDraft, categoryId: string | null) => {
    // Fill in what the category implies where still unknown: form help only, for the cook to
    // check; the server infers nothing on save (rule 7).
    const implied = categories?.find((c) => c.id === categoryId)?.implied_flags ?? {};
    const picked = prefillFromCategory(draft.flags, prefilled, implied, chosen);
    setPrefilled(picked.prefilled);
    return { draft: { ...draft, categoryId, flags: picked.flags }, implied: Object.keys(implied) };
  };
  /** The draft with one flag set by the cook: a later category pick leaves it alone. */
  const chooseFlag = (draft: IngredientDraft, key: string, value: FlagValue): IngredientDraft => {
    setPrefilled((keys) => keys.filter((k) => k !== key));
    setChosen((keys) => [...keys, key]);
    return {
      ...draft,
      flags: withFlag(draft.flags, key, value),
      depends: withDepends(draft.depends, key, value),
    };
  };
  return { prefilled, pickCategory, chooseFlag };
}

/** The flags to show: the guide's, then any stored one it doesn't list, so nothing is out of sight. */
export function flagRowsOf(
  guide: FlagOut[] | undefined,
  flags: Record<string, boolean>,
): FlagOut[] {
  return [
    ...(guide ?? []),
    ...Object.keys(flags)
      .filter((key) => !guide?.some((flag) => flag.key === key))
      .map((key) => ({ key, label: key })),
  ];
}
