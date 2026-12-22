import type { ReactNode } from 'react';
import { TagInKind } from '../api/generated/recipeasy.schemas';
import { emptyTag, type TagDraft } from './draft';
import type { FormTools } from './formTools';

const TAG_KIND_LABELS: Record<TagInKind, string> = {
  type: 'Type',
  cuisine: 'Cuisine',
  occasion: 'Occasion',
  other: 'Other',
};

/** The recipe's manual tags, and adding one. */
export function TagsSection({ form, note }: { form: FormTools; note: ReactNode }) {
  const { draft, update, removeItem, field, errorFor, itemErrors } = form;
  const updateTag = (key: string, patch: Partial<TagDraft>) =>
    update(
      { ...draft, tags: draft.tags.map((tag) => (tag.key === key ? { ...tag, ...patch } : tag)) },
      `tags.${key}`,
    );

  return (
    <section className="form-section" aria-labelledby="tags-heading">
      <h2 id="tags-heading">Tags</h2>
      {note}
      <ul className="tag-edit-list">
        {draft.tags.map((tag, index) => {
          const path = `tags.${tag.key}`;
          return (
            <li key={tag.key}>
              <span className="inline-inputs">
                <input
                  type="text"
                  aria-label={`Tag ${index + 1}`}
                  {...field(`${path}.name`)}
                  value={tag.name}
                  onChange={(event) => updateTag(tag.key, { name: event.target.value })}
                />
                <select
                  aria-label={`Kind of tag ${index + 1}`}
                  value={tag.kind}
                  onChange={(event) =>
                    updateTag(tag.key, { kind: event.target.value as TagInKind })
                  }
                >
                  {Object.values(TagInKind).map((kind) => (
                    <option key={kind} value={kind}>
                      {TAG_KIND_LABELS[kind]}
                    </option>
                  ))}
                </select>
                <button
                  type="button"
                  className="icon-button"
                  aria-label={`Remove tag ${index + 1}`}
                  onClick={() =>
                    removeItem('tags', index, {
                      ...draft,
                      tags: draft.tags.filter((t) => t.key !== tag.key),
                    })
                  }
                >
                  ✕
                </button>
              </span>
              {errorFor(`${path}.name`)}
              {itemErrors('tags', tag.key)}
            </li>
          );
        })}
      </ul>
      <button
        type="button"
        id="add-tags"
        className="add"
        onClick={() => update({ ...draft, tags: [...draft.tags, emptyTag()] })}
      >
        Add tag
      </button>
    </section>
  );
}
