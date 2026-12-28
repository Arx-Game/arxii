import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';

const read = (relative: string) => readFileSync(resolve(__dirname, relative), 'utf8');

// jsdom has no layout, so the geometry cannot be measured here: these check that the rule
// that lifts the button reaches the page. A live pass at a phone width confirms the pixels.
describe('Regression for #5363. the floating actions button on a phone', () => {
  it('is drawn by the class that the layout stylesheet lifts above the pane switcher', () => {
    expect(read('../../scenes/components/ActionPanel.tsx')).toContain('play-action-fab');
    const css = read('../../index.css');
    // Below 960px the pane switcher is on screen, and the button clears it.
    expect(css).toMatch(/\.play-action-fab\s*\{[^}]*position:\s*fixed[^}]*bottom:\s*calc\(4\.5rem/);
    // Where the switcher is hidden the button returns to the corner.
    expect(css).toMatch(
      /@media \(min-width: 960px\)\s*\{\s*\.play-action-fab\s*\{\s*bottom:\s*1\.5rem;/
    );
  });

  it("leaves the composer Context's chevron and last row clear of the button (#5381)", () => {
    // The Context's header and body carry the classes the layout stylesheet pads on a phone.
    const context = read('../../quirks/components/CheckContext.tsx');
    expect(context).toContain("'check-context-toggle'");
    expect(context).toContain('check-context-body');
    const css = read('../../index.css');
    expect(css).toMatch(
      /@media \(max-width: 959px\)\s*\{\s*body:has\(:not\(\.play-story-pane\) > \.play-action-fab\) \.play-composer-safe \.check-context-toggle,\s*body:has\(:not\(\.play-story-pane\) > \.play-action-fab\) \.play-composer-safe \.check-context-body\s*\{\s*padding-right:\s*5rem;/
    );
  });

  // Regression for #5997: the floating button covered Send and the fight panel on /game.
  it("takes a row of its own in the game page's story column", () => {
    const css = read('../../index.css');
    expect(css).toMatch(/\.play-story-pane > \.play-action-fab\s*\{[^}]*position:\s*static/);
  });
});
