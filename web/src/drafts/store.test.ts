import { openDB } from 'idb';
import { describe, expect, it } from 'vitest';
import { closeDrafts, getDraft, listDrafts, putDraft, upgradeDraft } from './store';

const ID = '3d1f0a52-7c84-4e0b-8f6e-2b9a5c7d1e40';

/**
 * An edit draft as version 1 of the app stores it, written out by hand and never edited: a draft on
 * a device today must still open after any change of shape. A new shape gets a fixture of its own.
 */
const STORED_V1 = {
  id: ID,
  format: 1,
  userId: null,
  kind: 'edit',
  recipeId: 'r-scone',
  baseRevision: 4,
  base: {
    id: 'r-scone',
    title: 'Test scones',
    description: null,
    yield_quantity: 8,
    yield_unit: 'scones',
    yield_label: null,
    extra_yields: [],
    aliases: [],
    work_time_s: 1200,
    total_time_s: null,
    complexity: null,
    tin_size: null,
    servings_low: null,
    servings_high: null,
    measured_weight_g: null,
    region: null,
    region_inferred: false,
    photo_url: null,
    tags: [],
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
    revision: 4,
    source: null,
    notes: null,
    lines: [
      {
        id: 'l-flour',
        group_label: null,
        quantity_text: '225 g',
        quantity: 225,
        unit: 'g',
        item_size: null,
        ingredient_id: 'i-flour',
        ingredient_name: 'test flour',
        sub_recipe_id: null,
        sub_recipe_variant_id: null,
        optional: false,
        prep_note: null,
        normalised_quantity: 225,
        normalised_unit: 'g',
        sub_recipe_factor: null,
        scaled_by: 1,
      },
    ],
    steps: [
      {
        id: 's-mix',
        text: 'Mix.',
        duration_s: 300,
        temperature: null,
        temperature_unit: null,
        input_line_ids: ['l-flour'],
        input_step_ids: [],
        portions: {},
        photos: [],
      },
    ],
    warnings: [],
  },
  form: {
    title: 'Test scones',
    description: '',
    yieldQuantity: '8',
    yieldUnit: 'scones',
    yieldLabel: '',
    workTime: 'abt 20',
    totalTime: '',
    complexity: '',
    tinSize: '',
    servingsLow: '',
    servingsHigh: '',
    measuredWeight: '',
    source: '',
    notes: 'Eat warm.',
    extraYields: [],
    aliases: [],
    region: null,
    regionInferred: false,
    lines: [
      {
        key: 'l-flour',
        id: 'l-flour',
        groupLabel: '',
        quantityText: '250 g',
        known: { quantityText: '225 g', quantity: 225, unit: 'g' },
        unit: 'g',
        itemSize: null,
        item: { kind: 'ingredient', id: 'i-flour', name: 'test flour' },
        optional: false,
        prepNote: 'sifted',
      },
    ],
    steps: [
      {
        key: 's-mix',
        id: 's-mix',
        text: 'Mix.',
        duration: '5',
        temperature: '',
        temperatureUnit: 'C',
        inputLineKeys: ['l-flour'],
        inputStepKeys: [],
        portions: {},
      },
    ],
    tags: [],
  },
  state: 'unsent',
  problem: null,
  createdAt: '2026-12-01T10:00:00.000Z',
  updatedAt: '2026-12-01T10:05:00.000Z',
};

/** Put a record in the device's drafts as it is, as another version of the app would have. */
async function putRaw(record: object) {
  await listDrafts(); // creates the database
  const db = await openDB('recipeasy-drafts', 1);
  await db.put('drafts', record);
  db.close();
  await closeDrafts();
}

async function readRaw(id = ID): Promise<unknown> {
  const db = await openDB('recipeasy-drafts', 1);
  const record: unknown = await db.get('drafts', id);
  db.close();
  return record;
}

describe('a draft stored by another version of the app', () => {
  it('opens a draft stored today exactly as it is', async () => {
    await putRaw(STORED_V1);
    expect(await getDraft(ID)).toEqual(STORED_V1);
    expect(await listDrafts()).toEqual([STORED_V1]);
    // Reading writes nothing.
    expect(await readRaw()).toEqual(STORED_V1);
  });

  it('takes a draft with no version for version 1, with nothing else changed', async () => {
    const { format: _format, ...unversioned } = STORED_V1;
    await putRaw(unversioned);
    const draft = (await getDraft(ID))!;
    expect(draft).toEqual(STORED_V1);
    expect(await listDrafts()).toEqual([STORED_V1]);
    expect(await readRaw()).toEqual(unversioned);
    // Once kept again it carries the version.
    await putDraft(draft);
    expect(await readRaw()).toEqual(STORED_V1);
  });

  it('gives a newer version’s draft as it is, whatever it holds, and never writes over it', async () => {
    const newer = { id: ID, format: 2, userId: null, recipe: { name: 'Test scones' } };
    await putRaw(newer);
    const draft = (await getDraft(ID))!;
    expect(draft).toEqual(newer);
    expect(await listDrafts()).toEqual([newer]);
    await expect(putDraft(draft)).rejects.toThrow('format');
    expect(await readRaw()).toEqual(newer);
  });

  it('lists a newer version’s draft beside those it can read', async () => {
    await putRaw({ id: 'newer', format: 2, userId: null });
    await putRaw(STORED_V1);
    expect((await listDrafts()).map((draft) => draft.id)).toEqual([ID, 'newer']);
  });
});

it('upgradeDraft leaves the stored record itself alone', () => {
  const { format: _format, ...unversioned } = STORED_V1;
  const before = structuredClone(unversioned);
  expect(upgradeDraft(unversioned as never)).toEqual(STORED_V1);
  expect(unversioned).toEqual(before);
});
