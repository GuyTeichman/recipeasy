import { describe, expect, it } from 'vitest';
import type { LineOut, RecipeOut, StepOut } from '../api/generated/recipeasy.schemas';
import { changedFields, droppedPhotos, overwriteRequest, revisionConflict } from './conflict';
import { draftFromRecipe, emptyLine, type RecipeDraft } from './draft';

function line(id: string, name: string, overrides: Partial<LineOut> = {}): LineOut {
  return {
    id,
    group_label: null,
    quantity_text: '100 g',
    quantity: 100,
    unit: 'g',
    item_size: null,
    ingredient_id: `i-${id}`,
    ingredient_name: name,
    sub_recipe_id: null,
    sub_recipe_variant_id: null,
    optional: false,
    prep_note: null,
    normalised_quantity: 100,
    normalised_unit: 'g',
    sub_recipe_factor: null,
    scaled_by: 1,
    ...overrides,
  };
}

function step(id: string, text: string, overrides: Partial<StepOut> = {}): StepOut {
  return {
    id,
    text,
    duration_s: null,
    temperature: null,
    temperature_unit: null,
    input_line_ids: [],
    input_step_ids: [],
    portions: {},
    photos: [],
    ...overrides,
  };
}

/** An invented lemon drizzle at revision 1: two lines, two steps. */
function drizzle(overrides: Partial<RecipeOut> = {}): RecipeOut {
  return {
    id: 'r-drizzle',
    title: 'Lemon drizzle',
    description: null,
    yield_quantity: 1,
    yield_unit: 'loaf',
    yield_label: null,
    extra_yields: [],
    aliases: [],
    work_time_s: 900,
    total_time_s: 3600,
    complexity: 2,
    tin_size: null,
    servings_low: null,
    servings_high: null,
    measured_weight_g: null,
    region: 'eu',
    region_inferred: false,
    photo_url: null,
    tags: [{ id: 't-cake', name: 'Cake', kind: 'type' }],
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
    revision: 1,
    source: null,
    warnings: [],
    notes: null,
    lines: [line('l-flour', 'flour', { quantity_text: '200 g' }), line('l-sugar', 'sugar')],
    steps: [step('s-mix', 'Mix.'), step('s-bake', 'Bake.', { duration_s: 2700 })],
    ...overrides,
  };
}

const draftOf = (recipe: RecipeOut): RecipeDraft => draftFromRecipe(recipe);

describe('changedFields', () => {
  it('lists each field changed on either side, with the three values', () => {
    const base = draftOf(drizzle());
    // The phone retitled it and doubled the sugar; the PC wrote notes and changed the sugar too.
    const mine: RecipeDraft = {
      ...base,
      title: 'Lemon drizzle loaf',
      lines: base.lines.map((l) => (l.id === 'l-sugar' ? { ...l, quantityText: '200 g' } : l)),
    };
    const current = draftOf(
      drizzle({
        revision: 3,
        notes: 'Glaze while warm.',
        lines: [
          line('l-flour', 'flour', { quantity_text: '200 g' }),
          line('l-sugar', 'sugar', { quantity_text: '150 g' }),
        ],
      }),
    );

    expect(changedFields(base, mine, current)).toEqual([
      {
        key: 'title',
        label: 'Title',
        base: 'Lemon drizzle',
        mine: 'Lemon drizzle loaf',
        current: 'Lemon drizzle',
      },
      { key: 'notes', label: 'Notes', base: '', mine: '', current: 'Glaze while warm.' },
      {
        key: 'lines.l-sugar',
        label: 'Ingredient: sugar',
        base: '100 g sugar',
        mine: '200 g sugar',
        current: '150 g sugar',
      },
    ]);
  });

  it('matches lines and steps by stored id, so a reordered one is no change', () => {
    const base = draftOf(drizzle());
    const mine: RecipeDraft = {
      ...base,
      lines: [...base.lines].reverse(),
      steps: [...base.steps].reverse(),
    };
    expect(changedFields(base, mine, base)).toEqual([]);
  });

  it('shows a line added or removed on either side as missing from the others', () => {
    const base = draftOf(drizzle());
    const zest = { ...emptyLine(), quantityText: '1', item: null, prepNote: 'zest of a lemon' };
    const mine: RecipeDraft = {
      ...base,
      // The phone removed the flour line and added a line it has not picked an ingredient for yet.
      lines: [...base.lines.filter((l) => l.id !== 'l-flour'), zest],
    };
    const current = draftOf(
      drizzle({
        lines: [
          ...drizzle().lines,
          line('l-salt', 'salt', { quantity_text: 'a pinch', unit: null }),
        ],
        steps: [step('s-mix', 'Mix.')],
      }),
    );

    expect(changedFields(base, mine, current)).toEqual([
      {
        key: 'lines.l-flour',
        label: 'Ingredient: flour',
        base: '200 g flour',
        mine: null,
        current: '200 g flour',
      },
      {
        key: `lines.${zest.key}`,
        label: 'Ingredient: (none picked)',
        base: null,
        mine: '1 (none picked), zest of a lemon',
        current: null,
      },
      {
        key: 'lines.l-salt',
        label: 'Ingredient: salt',
        base: null,
        mine: null,
        current: 'a pinch salt',
      },
      {
        key: 'steps.s-bake',
        label: 'Step: Bake.',
        base: 'Bake. (45 min)',
        mine: 'Bake. (45 min)',
        current: null,
      },
    ]);
  });

  it('compares tags as a set and times in minutes', () => {
    const base = draftOf(drizzle());
    const mine: RecipeDraft = {
      ...base,
      workTime: '20',
      tags: [...base.tags, { key: 'new-tag', name: 'Teatime', kind: 'occasion' }],
    };
    const current = draftOf(
      drizzle({
        tags: [
          { id: 't-tea', name: 'Teatime', kind: 'occasion' },
          { id: 't-cake', name: 'Cake', kind: 'type' },
        ],
      }),
    );
    expect(changedFields(base, mine, current)).toEqual([
      { key: 'workTime', label: 'Work time (min)', base: '15', mine: '20', current: '15' },
      { key: 'tags', label: 'Tags', base: 'Cake', mine: 'Cake, Teatime', current: 'Cake, Teatime' },
    ]);
  });
});

describe('revisionConflict', () => {
  it('reads the recipe as it is now from a 409 revision_changed', () => {
    const current = drizzle({ revision: 3 });
    const error = {
      status: 409,
      info: { detail: 'changed', code: 'revision_changed', current },
    };
    expect(revisionConflict(error)).toBe(current);
  });

  it('is null for any other failure', () => {
    expect(revisionConflict({ status: 409, info: { detail: 'a cycle' } })).toBeNull();
    expect(revisionConflict({ status: 422, info: { detail: [] } })).toBeNull();
    expect(revisionConflict(new TypeError('Failed to fetch'))).toBeNull();
    expect(revisionConflict(undefined)).toBeNull();
  });
});

describe('overwriteRequest', () => {
  it('sends my edit expecting the revision now on the server', () => {
    const base = draftOf(drizzle());
    const mine: RecipeDraft = { ...base, title: 'Lemon drizzle loaf' };
    const body = overwriteRequest(mine, drizzle({ revision: 3 }));
    expect(body.title).toBe('Lemon drizzle loaf');
    expect(body.expected_revision).toBe(3);
    expect(body.lines.map((l) => l.id)).toEqual(['l-flour', 'l-sugar']);
  });

  it('sends a line or step the server has since removed as a new one', () => {
    const base = draftOf(drizzle());
    // The PC removed the sugar line and the bake step; the phone kept both.
    const current = drizzle({
      revision: 2,
      lines: [line('l-flour', 'flour', { quantity_text: '200 g' })],
      steps: [step('s-mix', 'Mix.')],
    });
    const body = overwriteRequest(base, current);
    expect(body.lines.map((l) => [l.id, l.quantity_text])).toEqual([
      ['l-flour', '200 g'],
      [undefined, '100 g'],
    ]);
    expect(body.steps.map((s) => [s.id, s.text])).toEqual([
      ['s-mix', 'Mix.'],
      [undefined, 'Bake.'],
    ]);
  });
});

describe('droppedPhotos', () => {
  const photo = (id: string) => ({ id, url: `/p/${id}`, caption: null });
  it('counts the photos of the server’s steps the edit leaves out', () => {
    const mine = draftOf(drizzle()); // steps s-mix and s-bake
    // The PC gave s-bake a photo and added s-glaze with two: only s-glaze's two are dropped.
    const current = drizzle({
      steps: [
        step('s-mix', 'Mix.'),
        step('s-bake', 'Bake.', { photos: [photo('p1')] }),
        step('s-glaze', 'Glaze.', { photos: [photo('p2'), photo('p3')] }),
      ],
    });
    expect(droppedPhotos(mine, current)).toBe(2);
    expect(droppedPhotos(mine, drizzle())).toBe(0);
  });
});

describe('a draft from before extra yields (#258)', () => {
  it('lists no change to extra yields, which saving it leaves alone', () => {
    const base = draftOf(drizzle());
    const { extraYields: _, ...mine } = base;
    const current = draftOf(
      drizzle({
        revision: 3,
        extra_yields: [{ quantity: 12, unit: 'slices', note: null, tin: null }],
      }),
    );
    expect(changedFields(base, mine as RecipeDraft, current).map((c) => c.key)).not.toContain(
      'extraYields',
    );
    // A draft that has them does list the server's change.
    expect(changedFields(base, base, current).map((c) => c.key)).toContain('extraYields');
  });
});
