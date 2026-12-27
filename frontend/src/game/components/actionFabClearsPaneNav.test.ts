import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';

const read = (relative: string) => readFileSync(resolve(__dirname, relative), 'utf8');

// jsdom has no layout, so the geometry cannot be measured here: these check that the rule
// that keeps the button in the page's flow reaches the page. The browser spec
// e2e/evidence/fight-page-first-evening.spec.ts confirms the pixels.
describe('Regression for #5997. the actions button covers nothing', () => {
  it('has a row of its own and is never fixed over the page', () => {
    expect(read('../../scenes/components/ActionPanel.tsx')).toContain('play-action-fab');
    const rules = read('../../index.css').match(/\.play-action-fab\b[^{]*\{[^}]*\}/g) ?? [];
    expect(rules).toHaveLength(1);
    expect(rules[0]).not.toMatch(/position:/);
  });
});
