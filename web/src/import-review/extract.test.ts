import { describe, expect, it } from 'vitest';
import type { ExtractionOut } from '../api/generated/recipeasy.schemas';
import { costText, extractFailure, extractLabel, usageText, whereText } from './extract';

const CLAUDE: ExtractionOut = {
  state: 'available',
  provider: 'anthropic',
  model: 'claude-opus-5-5',
  local: false,
  translate: true,
};
const LOCAL: ExtractionOut = {
  state: 'available',
  provider: 'ollama',
  model: 'llava',
  local: true,
  translate: true,
};

function failure(status: number, info: unknown) {
  return Object.assign(new Error(), { status, info });
}

describe('extractLabel', () => {
  it('names the model, and says when the import is read again', () => {
    expect(extractLabel(CLAUDE, false)).toBe('Read with Claude');
    expect(extractLabel(CLAUDE, true)).toBe('Read again with Claude');
    expect(extractLabel(LOCAL, false)).toBe('Read with the local model');
  });
});

describe('whereText', () => {
  it('says where the original goes', () => {
    expect(whereText(CLAUDE)).toBe('Sends the original to Anthropic for claude-opus-5-5 to read.');
    expect(whereText(LOCAL)).toBe(
      'Runs on this PC (llava): the original never leaves it, and it costs nothing.',
    );
  });
});

describe('costText', () => {
  it('gives the likely cost and the month so far, in cents', () => {
    const estimate = { likely_usd: 0.0186, month_spent_usd: 0.081, monthly_cap_usd: 20 };
    expect(costText(estimate)).toBe('About $0.02. This month: $0.09 of $20.00.');
  });

  it('says under a cent rather than $0.00', () => {
    const estimate = { likely_usd: 0.004, month_spent_usd: 0, monthly_cap_usd: 5 };
    expect(costText(estimate)).toBe('Under $0.01. This month: $0.00 of $5.00.');
  });

  it('says nothing for a local model or when the estimate is not known', () => {
    expect(costText({ likely_usd: null, month_spent_usd: null, monthly_cap_usd: null })).toBe('');
    expect(costText(undefined)).toBe('');
  });
});

describe('usageText', () => {
  it('names the model and the month’s spend for the cloud', () => {
    const usage = {
      provider: 'anthropic',
      model: 'claude-opus-5-5',
      local: false,
      month_spent_usd: 1.234,
      monthly_cap_usd: 20,
    } as const;
    expect(usageText(usage)).toBe(
      'Imports are read by Claude (claude-opus-5-5) at Anthropic. This month: $1.24 of $20.00.',
    );
  });

  it('says a local model runs on this PC, and when extraction is off', () => {
    const local = {
      provider: 'ollama',
      model: 'llava',
      local: true,
      month_spent_usd: null,
      monthly_cap_usd: null,
    } as const;
    expect(usageText(local)).toBe('Imports are read by llava, on this PC.');
    const off = {
      provider: null,
      model: null,
      local: null,
      month_spent_usd: null,
      monthly_cap_usd: null,
    };
    expect(usageText(off)).toBe(
      'Off: imports are drafted by rules only. Set RECIPEASY_EXTRACT_PROVIDER to have a model read them.',
    );
  });
});

describe('extractFailure', () => {
  it("gives the server's reason as a sentence", () => {
    const capped = failure(402, {
      code: 'over_budget',
      detail: 'this month $19.90 of $20.00 is spent or reserved',
    });
    expect(extractFailure(capped)).toBe('This month $19.90 of $20.00 is spent or reserved.');
  });

  it('says the server could not be reached when there is no reason', () => {
    expect(extractFailure(new Error('network'))).toBe(
      'Could not read it: check that the server is running, then try again.',
    );
    expect(extractFailure(failure(500, 'Internal Server Error'))).toBe(
      'Could not read it: check that the server is running, then try again.',
    );
  });
});

describe('extractFailure, by code', () => {
  it('words each refusal the server names for the cook, never with an id', () => {
    const answer = (code: string) => failure(409, { code, detail: 'import 3f2a: internal words' });
    expect(extractFailure(answer('has_draft'))).toBe(
      'This import already has a draft: press Read again to replace it.',
    );
    expect(extractFailure(answer('changed'))).toBe(
      'The import was changed while the model read it, so the reading was not kept. Try again.',
    );
    expect(extractFailure(answer('extraction_running'))).toBe(
      'Another reading is running. Try again when it is done.',
    );
    expect(extractFailure(answer('is_sibling'))).toBe(
      'This recipe was found in another import: read that one again.',
    );
  });
});
