import { useEffect, useMemo, useState } from 'react';
import { ApiError } from '../api/errors';
import { getIngredient, updateIngredient } from '../api/generated/recipeasy';
import type { IngredientReplace, UnitOut } from '../api/generated/recipeasy.schemas';
import type { LineDraft, RecipeDraft } from '../recipe-form/draft';
import { aliasOffer, aliasRefusal, asReplace, unitWords, withAlias } from './alias';
import { type KeptAlias, storedChoices, updateChoices } from './choices';
import type { Review } from './review';
import { isolated } from '../text';

/** An ingredient as it was before an alias was added to it, to put back if the recipe is not saved. */
interface AliasUndo {
  id: string;
  body: IngredientReplace;
  alias: string;
  lineKey: string;
}

/** An alias the cook asked to remember, on the line it was ticked on. */
interface Remembered extends KeptAlias {
  lineKey: string;
}

/** One the server refused: `lineKey` says which, `why` the reason. */
class AliasRefused extends ApiError {
  readonly lineKey: string;
  readonly why: string;
  constructor({ lineKey, alias, name }: Remembered, why: string) {
    super({
      status: 409,
      info: {
        detail: `“${isolated(alias)}” could not be remembered as ${isolated(name)}. Untick it to save the recipe without it.`,
      },
    });
    this.lineKey = lineKey;
    this.why = why;
  }
}

/**
 * Add each alias to its ingredient, before the recipe is saved: one the server refuses takes back
 * those before it, and throws. One the ingredient already has is not sent again. Resolves to how to
 * put back each ingredient changed, for a recipe save that then fails: an alias is kept only with the
 * recipe it was ticked in. `kept` is told of one that could not be put back.
 */
export async function rememberAliases(
  aliases: readonly Remembered[],
  kept: (lineKey: string, text: string) => void,
): Promise<() => Promise<void>> {
  const undo: AliasUndo[] = [];
  const putBack = async () => {
    for (const { id, body, alias, lineKey } of [...undo].reverse()) {
      try {
        await updateIngredient(id, body);
      } catch {
        // Never silent: the cook sees it was kept, and can remove it from the ingredient.
        kept(
          lineKey,
          `“${isolated(alias)}” was saved as an alias, but the recipe was not, and it could not be taken back: remove it from the ingredient if it is wrong.`,
        );
      }
    }
  };
  for (const remembered of aliases) {
    const { id, alias, lineKey } = remembered;
    try {
      const stored = await getIngredient(id);
      const replaced = withAlias(stored, alias);
      if (replaced !== null) {
        await updateIngredient(id, replaced);
        undo.push({ id, body: asReplace(stored), alias, lineKey });
      }
    } catch (error) {
      await putBack();
      throw new AliasRefused(remembered, aliasRefusal(error).replace(/\.$/, ''));
    }
  }
  return putBack;
}

/** What each ingredient already answers to, by id. */
export type KnownNames = ReadonlyMap<string, { name: string; aliases: readonly string[] }>;

export interface AliasOffers {
  /** The line's name to offer as an alias of the ingredient picked for it, if any. */
  offerFor: (line: LineDraft) => string | null;
  /** Whether the cook asked to remember it. */
  ticked: (line: LineDraft) => boolean;
  toggle: (line: LineDraft) => void;
  /** Why an alias was not saved, by line key. */
  errors: Readonly<Record<string, string>>;
  /** Save the ticked aliases; resolves to what puts them back if the recipe's save then fails. */
  save: (draft: RecipeDraft) => Promise<() => Promise<void>>;
}

/**
 * Remembering corrected lines' names as aliases of the ingredients picked for them (#177). With
 * `keep`, what is ticked is also kept with the import's choices, as another page saves it (#378).
 * A name with one of `units`' words in it is not offered (#384).
 */
export function useAliasOffers(
  review: Review,
  known: KnownNames,
  keep: { importId: string; draft: RecipeDraft; kept: boolean },
  units: readonly UnitOut[],
): AliasOffers {
  const words = useMemo(() => unitWords(units), [units]);
  // Lines whose correction the cook asked to remember as an alias, each with the ingredient it was
  // ticked for: picking another ingredient leaves the new one unticked. And why the server refused any.
  const [remember, setRemember] = useState<ReadonlyMap<string, string>>(() => {
    const before = (keep.kept && storedChoices()[keep.importId]?.aliases) || [];
    return new Map(
      keep.draft.lines.flatMap((line) =>
        line.item !== null &&
        before.some((a) => a.id === line.item?.id && a.alias === offerFor(line))
          ? [[line.key, line.item.id] as const]
          : [],
      ),
    );
  });
  const ticked = (line: LineDraft) => line.item !== null && remember.get(line.key) === line.item.id;
  const [aliasErrors, setAliasErrors] = useState<Readonly<Record<string, string>>>({});
  function offerFor(line: LineDraft) {
    const imported = review.lines[line.key];
    if (!imported || line.item === null) return null;
    return aliasOffer(imported, line.item, known.get(line.item.id), words);
  }
  const toggle = (line: LineDraft) => {
    const id = line.item?.id;
    if (id === undefined) return;
    setRemember((was) => {
      const next = new Map(was);
      if (next.get(line.key) === id) next.delete(line.key);
      else next.set(line.key, id);
      return next;
    });
    setAliasErrors(({ [line.key]: _dropped, ...rest }) => rest);
  };

  const wanted = (draft: RecipeDraft): Remembered[] =>
    draft.lines.flatMap((line) => {
      const alias = ticked(line) ? offerFor(line) : null;
      return alias === null || line.item === null
        ? []
        : [{ id: line.item.id, name: line.item.name, alias, lineKey: line.key }];
    });

  const { importId, kept } = keep;
  const toKeep = JSON.stringify(
    wanted(keep.draft).map(({ id, name, alias }): KeptAlias => ({ id, name, alias })),
  );
  useEffect(() => {
    if (kept && toKeep !== JSON.stringify(storedChoices()[importId]?.aliases ?? [])) {
      updateChoices(importId, { aliases: JSON.parse(toKeep) as KeptAlias[] });
    }
  }, [importId, kept, toKeep]);

  /** Save each alias the cook ticked, before the recipe (`rememberAliases`), a refusal beside its line. */
  const save = async (draft: RecipeDraft) => {
    const say = (lineKey: string, text: string) =>
      setAliasErrors((was) => ({ ...was, [lineKey]: text }));
    try {
      const putBack = await rememberAliases(wanted(draft), say);
      setAliasErrors({});
      return putBack;
    } catch (error) {
      if (error instanceof AliasRefused) say(error.lineKey, `Not remembered: ${error.why}.`);
      throw error;
    }
  };

  return { offerFor, ticked, toggle, errors: aliasErrors, save };
}
