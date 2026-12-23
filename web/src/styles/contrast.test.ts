import { expect, it } from 'vitest';
import base from './base.css?raw';

const token = (name: string) => new RegExp(`--${name}: (#[0-9a-f]{6});`).exec(base)?.[1] ?? '';

/** WCAG relative luminance. */
function luminance(hex: string): number {
  const [r = 0, g = 0, b = 0] = [1, 3, 5].map((at) => {
    const channel = parseInt(hex.slice(at, at + 2), 16) / 255;
    return channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function contrast(a: string, b: string): number {
  const [light = 0, dark = 0] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (light + 0.05) / (dark + 0.05);
}

// Everywhere the accent is a link's or button's text, and white on the accent itself (#391).
it.each([
  ['an error', '#f7dcd6'],
  ['the offline note', '#dde7ee'],
  ['a chip', '#f3e3d1'],
  ['the page', token('paper')],
  ['a card', token('card')],
  ['a flag', token('flag-bg')],
  ['white text', '#ffffff'],
])('the accent reads against %s', (_name, other) => {
  expect(contrast(token('accent'), other)).toBeGreaterThanOrEqual(4.5);
});

// Notes, and the struck-through names of ticked shopping rows (#380).
it.each([
  ['the page', token('paper')],
  ['a card', token('card')],
  ['an aisle heading', '#f3e3d1'],
])('muted text reads against %s', (_name, other) => {
  expect(contrast(token('muted'), other)).toBeGreaterThanOrEqual(4.5);
});
