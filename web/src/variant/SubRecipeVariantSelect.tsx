import { useListVariants } from '../api/generated/recipeasy';
import type { LineDraft } from '../recipe-form/draft';

const STALE_MS = 30_000;

/**
 * Which variant of its sub-recipe a sub-recipe line uses ("2× sponge (chocolate)"), or the
 * sub-recipe itself. Shown only when the sub-recipe has variants, or the line already names one.
 * An unreadable variant is listed but cannot be chosen.
 */
export function SubRecipeVariantSelect({
  line,
  label,
  onChange,
}: {
  line: LineDraft;
  label: string;
  onChange: (variantId: string | undefined) => void;
}) {
  const item = line.item;
  const variants = useListVariants(item?.id ?? '', {
    query: { enabled: item?.kind === 'recipe', staleTime: STALE_MS },
  });
  if (item?.kind !== 'recipe') return null;
  const listed = variants.data ?? [];
  if (listed.length === 0 && item.variantId === undefined) return null;
  const id = `f-lines-${line.key}-variant`;
  const known = listed.some((variant) => variant.id === item.variantId);
  return (
    <div className="field line-variant">
      <label htmlFor={id}>Variant</label>
      <select
        id={id}
        aria-label={`Variant of ${item.name} on ${label}`}
        value={item.variantId ?? ''}
        onChange={(event) => onChange(event.target.value === '' ? undefined : event.target.value)}
      >
        <option value="">{item.name} itself</option>
        {item.variantId !== undefined && !known && (
          // Still loading, or gone: keep the stored choice selectable rather than switching it silently.
          <option value={item.variantId}>The variant chosen before</option>
        )}
        {listed.map((variant) => (
          <option key={variant.id} value={variant.id} disabled={variant.status === 'unreadable'}>
            {variant.name}
            {variant.status === 'needs_review' && ' (needs review)'}
            {variant.status === 'unreadable' && ' (cannot be read)'}
          </option>
        ))}
      </select>
    </div>
  );
}
