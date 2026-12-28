import { expect, it } from 'vitest';

// Every sheet as text, keyed by its file name.
const sheets = import.meta.glob<string>('./*.css', {
  query: '?raw',
  import: 'default',
  eager: true,
});

/** A sheet's rules, comments left out (they name issues as "#382", which is no colour). */
const rules = (path: string) => (sheets[path] ?? '').replace(/\/\*[\s\S]*?\*\//g, '');

// A screen never brings its own shade (#370): colours are named once, in base.css's tokens.
it.each(Object.keys(sheets).filter((path) => path !== './base.css'))(
  '%s writes its colours through the tokens',
  (path) => {
    expect(rules(path).match(/#[0-9a-f]{3,8}\b/gi) ?? []).toEqual([]);
  },
);

it('base.css names its colours only in the tokens', () => {
  const afterTokens = rules('./base.css').replace(/^:root \{[\s\S]*?\n\}/, '');
  expect(afterTokens.match(/#[0-9a-f]{3,8}\b/gi) ?? []).toEqual([]);
});
