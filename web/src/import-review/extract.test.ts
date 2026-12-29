import { describe, expect, it } from 'vitest';
import type { Reader } from '../readers/readers';
import {
  costText,
  extractFailure,
  extractLabel,
  goingOn,
  monthText,
  readingText,
  retryText,
  whereText,
} from './extract';

const CLAUDE: Reader = {
  provider: 'anthropic',
  model: 'claude-opus-5-5',
  text_model: null,
  local: false,
  problem: null,
  picture_problem: null,
  note: null,
};
const LOCAL: Reader = { ...CLAUDE, provider: 'ollama', model: 'llava', local: true };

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
      'Runs on this PC (llava): the original never leaves it, and it costs nothing. ' +
        'It takes minutes and misreads more, so check every amount.',
    );
    expect(whereText({ ...LOCAL, text_model: 'gemma' })).toContain(
      '(llava for pictures and gemma for text)',
    );
    expect(whereText({ ...LOCAL, text_model: 'llava' })).toContain('(llava)');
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

describe('monthText', () => {
  it('gives the month’s spend, and nothing when there is none to give', () => {
    const usage = { provider: 'ollama', model: 'llava', local: true } as const;
    expect(monthText({ ...usage, month_spent_usd: 1.234, monthly_cap_usd: 20 })).toBe(
      'this month: $1.24 of $20.00.',
    );
    expect(monthText({ ...usage, month_spent_usd: null, monthly_cap_usd: null })).toBe('');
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

describe('extractFailure while the model is busy (#583)', () => {
  const refused = (busy: unknown) =>
    failure(409, { code: 'extraction_running', detail: 'another extraction is running', busy });

  it('says what holds the model and since when', () => {
    const tags = { kind: 'tag_suggestions', import_id: null, title: null, elapsed_s: 4 * 60 + 1 };
    expect(extractFailure(refused(tags))).toBe(
      'The model is suggesting tags, started 4 minutes ago. Try again when it is done.',
    );
    const other = {
      kind: 'import_reading',
      import_id: 'imp-2',
      title: 'Invented scones',
      elapsed_s: 61,
    };
    expect(extractFailure(refused(other), 'imp-1')).toBe(
      'The model is reading “Invented scones”, started 1 minute ago. Try again when it is done.',
    );
  });

  it('says what it always did when the server does not say', () => {
    expect(extractFailure(refused(null))).toBe(
      'Another reading is running. Try again when it is done.',
    );
  });
});

describe('a reading run on the server (#360)', () => {
  it('goes on while queued or running, and not once it ended or never ran', () => {
    expect(
      ([null, 'queued', 'running', 'done', 'failed'] as const).map((state) => goingOn({ state })),
    ).toEqual([false, true, true, false, false]);
    expect(goingOn(undefined)).toBe(false);
  });

  it('says how long it may take, on this PC or not', () => {
    expect(readingText(false)).toBe('Reading with the model… this can take a minute or two.');
    expect(readingText(true)).toBe('Reading on this PC… this can take several minutes.');
  });

  it('says what trying again sends, and what it may cost', () => {
    const kept = { retry_sends: 'nothing' } as const;
    expect(retryText(kept, CLAUDE, 'About $0.02.')).toBe(
      "Reads the model's reply again, which had arrived: nothing is sent, and it costs nothing more.",
    );
    // Only the step-inputs question left: never promised free.
    const steps = { retry_sends: 'steps' } as const;
    expect(retryText(steps, CLAUDE, 'About $0.02.')).toBe(
      "Reads the model's reply again, which had arrived, and asks Anthropic one short question about the steps, at a small cost.",
    );
    expect(retryText(steps, LOCAL, '')).toBe(
      "Reads the model's reply again, which had arrived, and asks it what each step uses.",
    );
    const none = { retry_sends: 'original' } as const;
    expect(retryText(none, CLAUDE, 'About $0.02.')).toBe(
      'Sends the original to Anthropic again. About $0.02.',
    );
    expect(retryText(none, CLAUDE, '')).toBe('Sends the original to Anthropic again.');
    expect(retryText(none, LOCAL, '')).toBe('Reads it again on this PC.');
  });

  it("says in the cook's words that an import being read can't be changed", () => {
    const answer = failure(409, { code: 'import_reading', detail: 'import 3f2a is being read' });
    expect(extractFailure(answer)).toBe(
      'The model is reading this import. It can be changed once the reading ends.',
    );
  });
});
