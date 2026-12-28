/**
 * CSS lint (#370). The recommended set catches mistakes (unknown properties and units, a selector
 * written twice in one sheet as in #394 and #509, a property set twice in one block); the style
 * rules of stylelint-config-standard are left out, as Prettier and the sheets' own habits cover them.
 */
/** @type {import('stylelint').Config} */
export default {
  extends: ['stylelint-config-recommended'],
  reportNeedlessDisables: true,
  reportInvalidScopeDisables: true,
  reportDescriptionlessDisables: true,
  rules: {
    // A screen never brings its own shade: colours are named once, in base.css's tokens, and
    // used through var(). The tokens' block in base.css is the one place that turns this off.
    'color-no-hex': true,
    'color-named': 'never',
    // Off: it asks for rules in specificity order across a whole sheet, which would mean
    // reordering most sheets (54 places) for no bug it has found here.
    'no-descending-specificity': null,
  },
};
