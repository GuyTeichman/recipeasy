import type { RecipeDeletionOut } from '../api/generated/recipeasy.schemas';
import { isolated, plural } from '../text';

/** The question before a recipe is deleted: everything the server deletes with it, and what stays. */
export function deletionQuestion(
  title: string,
  { photo, step_photos, imports, originals, originals_kept }: RecipeDeletionOut,
  draftKept: boolean,
): string {
  const goes: string[] = [];
  if (photo) goes.push('its photo');
  if (step_photos > 0) goes.push(plural(step_photos, 'step photo'));
  if (imports.length > 0) {
    // More than one: a variant it had was imported too, and that import is kept with the recipe.
    const names = imports.map((one) =>
      one.name !== null ? isolated(one.name) : one.source_kind === 'text' ? 'typed text' : 'a file',
    );
    const what = imports.length === 1 ? 'its import' : `its ${imports.length} imports`;
    goes.push(`${what} (${names.join(', ')})`);
  }
  // Imports read from one document share its original, so there may be fewer originals than imports.
  const theirs = imports.length === 1 ? 'import’s' : 'imports’';
  if (originals > 0) {
    if (originals_kept > 0) goes.push(`${originals} of the ${theirs} stored originals`);
    else
      goes.push(
        originals === 1 ? `the ${theirs} stored original` : `${originals} stored originals`,
      );
  }
  const paragraphs = [`Delete “${isolated(title)}”? This cannot be undone.`];
  if (goes.length > 0) {
    paragraphs.push(['Deleted with it:', ...goes.map((one) => `• ${one}`)].join('\n'));
  }
  if (originals_kept > 0) {
    const one = originals_kept === 1;
    const kept =
      originals > 0
        ? `The other ${one ? 'stays' : `${originals_kept} stay`}`
        : one
          ? `The ${theirs} stored original stays`
          : `Their ${originals_kept} stored originals stay`;
    paragraphs.push(`${kept}: ${one ? 'another import uses it' : 'other imports use them'} too.`);
  }
  if (draftKept) paragraphs.push('The draft of it on this device stays.');
  return paragraphs.join('\n\n');
}
