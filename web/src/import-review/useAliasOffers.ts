import { useState } from 'react';
import { ApiError } from '../api/errors';
import { getIngredient, updateIngredient } from '../api/generated/recipeasy';
import type { IngredientReplace } from '../api/generated/recipeasy.schemas';
import type { LineDraft, RecipeDraft } from '../recipe-form/draft';
import { aliasOffer, aliasRefusal, asReplace, withAlias } from './alias';
import type { Review } from './review';

/** An ingredient as it was before an alias was added to it, to put back if the recipe is not saved. */
interface AliasUndo {
  id: string;
  body: IngredientReplace;
  alias: string;
  lineKey: string;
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

/** Remembering corrected lines' names as aliases of the ingredients picked for them (#177). */
export function useAliasOffers(review: Review, known: KnownNames): AliasOffers {
  // Lines whose correction the cook asked to remember as an alias, each with the ingredient it was
  // ticked for: picking another ingredient leaves the new one unticked. And why the server refused any.
  const [remember, setRemember] = useState<ReadonlyMap<string, string>>(new Map());
  const ticked = (line: LineDraft) => line.item !== null && remember.get(line.key) === line.item.id;
  const [aliasErrors, setAliasErrors] = useState<Readonly<Record<string, string>>>({});
  const offerFor = (line: LineDraft) => {
    const imported = review.lines[line.key];
    if (!imported || line.item === null) return null;
    return aliasOffer(imported, line.item, known.get(line.item.id));
  };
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

  /**
   * Save each alias the cook ticked, before the recipe: one the server refuses stops the save, with
   * its reason beside the line, so the cook can untick it or pick another ingredient. One the
   * ingredient already has is not sent again. Returns how to put back each ingredient changed, for
   * a recipe save that then fails: an alias is kept only with the recipe it was ticked in.
   */
  const save = async (draft: RecipeDraft) => {
    const undo: AliasUndo[] = [];
    const putBack = () => restoreAliases(undo);
    for (const line of draft.lines) {
      const alias = ticked(line) ? offerFor(line) : null;
      if (alias === null || line.item === null) continue;
      try {
        const stored = await getIngredient(line.item.id);
        const replaced = withAlias(stored, alias);
        if (replaced !== null) {
          await updateIngredient(line.item.id, replaced);
          undo.push({ id: line.item.id, body: asReplace(stored), alias, lineKey: line.key });
        }
      } catch (error) {
        await putBack();
        const reason = aliasRefusal(error).replace(/\.$/, '');
        setAliasErrors((was) => ({ ...was, [line.key]: `Not remembered: ${reason}.` }));
        throw new ApiError({
          status: 409,
          info: {
            detail: `“${alias}” could not be remembered as ${line.item.name}. Untick it to save the recipe without it.`,
          },
        });
      }
      setAliasErrors(({ [line.key]: _done, ...rest }) => rest);
    }
    return putBack;
  };

  /** Put ingredients back as they were before their aliases were added, latest first. */
  const restoreAliases = async (undo: readonly AliasUndo[]) => {
    for (const { id, body, alias, lineKey } of [...undo].reverse()) {
      try {
        await updateIngredient(id, body);
      } catch {
        // Never silent: the cook sees it was kept, and can remove it from the ingredient.
        setAliasErrors((was) => ({
          ...was,
          [lineKey]: `“${alias}” was saved as an alias, but the recipe was not, and it could not be taken back: remove it from the ingredient if it is wrong.`,
        }));
      }
    }
  };

  return { offerFor, ticked, toggle, errors: aliasErrors, save };
}
