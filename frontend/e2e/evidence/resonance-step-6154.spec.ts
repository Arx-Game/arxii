import { expect, test, type Page } from '@playwright/test';

import {
  createMockDraft,
  mockCGGiftOptions,
  mockCGTechniqueOptions,
  mockPath,
  mockTradition,
} from '../../src/character-creation/__tests__/fixtures';
import { CRADLE, DRAFT_ID, mockCg } from './fixtures/cgLineage';

/**
 * Review evidence for #6154: the resonance step asks one question at a time, each right above
 * its own cards, and the staff-written opening text keeps its paragraphs. The production build
 * with prepared data. The draft keeps what the page saves.
 */

const API = '/api/character-creation';
const WRITE_UP = 'PLACEHOLDER write-up of the affinity, as long as a real one. '.repeat(8);
const PARAGRAPH = 'PLACEHOLDER opening text, as long as a real paragraph might be. '
  .repeat(4)
  .trim();
const INTRO = `${PARAGRAPH}\n\n${PARAGRAPH}`;
const QUESTIONS = [
  'Which feeling gives you strength',
  'Does what you do to other people give you strength',
  'Which of these gives you strength',
  'Which gives you more strength',
];

const resonance = (id: number, name: string, affinity: string, hex: string) => ({
  id,
  name,
  affinity: 1,
  affinity_name: affinity,
  description: 'PLACEHOLDER what it is. PLACEHOLDER when it makes the character strong.',
  codex_entry_id: null,
  color_hex: hex,
});

const RESONANCES = [
  resonance(1, 'Arderi', 'Primal', '#E0642A'),
  resonance(2, 'Audax', 'Primal', '#E94444'),
  resonance(3, 'Bene', 'Celestial', '#F6EFA0'),
  resonance(4, 'Fidelis', 'Celestial', '#CFE4F7'),
];

async function openStep(page: Page) {
  await mockCg(page, CRADLE);
  let draft = createMockDraft({
    id: DRAFT_ID,
    current_stage: 6,
    selected_path: mockPath,
    selected_tradition: mockTradition,
    draft_data: { selected_gift_id: 2, selected_technique_ids: [10] },
  });
  const answers: Record<string, unknown> = {
    [`${API}/explanations/`]: { gift_strength_intro: INTRO },
    [`${API}/traditions/`]: [mockTradition],
    [`${API}/gifts/`]: mockCGGiftOptions,
    [`${API}/technique-options/`]: mockCGTechniqueOptions,
    [`${API}/combat-styles/`]: [],
    [`${API}/drafts/${DRAFT_ID}/offers/`]: { offers: [], terms: [], glimpse_cards: [] },
    '/api/magic/resonances/': RESONANCES,
    '/api/magic/affinities/': ['Primal', 'Celestial', 'Abyssal'].map((name, index) => ({
      id: index + 1,
      name,
      description: WRITE_UP,
    })),
  };
  await page.route('**/api/**', (route) => {
    const { pathname } = new URL(route.request().url());
    if (pathname === `${API}/drafts/`) return route.fulfill({ json: [draft] });
    if (pathname === `${API}/drafts/${DRAFT_ID}/`) {
      if (route.request().method() === 'PATCH') {
        const saved = route.request().postDataJSON().draft_data;
        draft = { ...draft, draft_data: { ...draft.draft_data, ...saved } };
      }
      return route.fulfill({ json: draft });
    }
    return pathname in answers ? route.fulfill({ json: answers[pathname] }) : route.fallback();
  });
  await page.goto('/characters/create');
}

for (const [size, width] of [
  ['desktop', 1280],
  ['phone', 390],
] as const) {
  test(`one question at a time on a ${size}`, async ({ page }, info) => {
    await page.setViewportSize({ width, height: 900 });
    await openStep(page);
    const step = page.locator('.strength-step');
    const asked = step.locator('.strength-ask');
    const slider = step.getByRole('slider');
    const picture = (name: string) =>
      page.screenshot({ path: info.outputPath(`${name}-${size}.png`), fullPage: true });

    await expect(asked).toHaveText(QUESTIONS.slice(0, 1));
    await expect(slider).toHaveCount(0);
    expect(await step.locator('.strength-intro').innerText()).toBe(INTRO);
    await picture('1-on-arrival');

    await step.getByRole('button', { name: /^Audax/ }).click();
    await expect(asked).toHaveText(QUESTIONS.slice(0, 2));
    await expect(step.locator('.strength-named')).toHaveText('Primal');
    await picture('2-a-feeling');

    await step.getByRole('button', { name: 'Helping them' }).click();
    await expect(asked).toHaveText(QUESTIONS.slice(0, 3));
    await picture('3-a-side');

    await step.getByRole('button', { name: /^Fidelis/ }).click();
    await expect(asked).toHaveText(QUESTIONS);
    await expect(slider).toBeEnabled();
    await expect(step.locator('.strength-pts')).toHaveText('Audax 7 Fidelis 3');
    await picture('4-both-picks');

    await step.getByRole('button', { name: 'Neither' }).click();
    await expect(asked).toHaveText(QUESTIONS.slice(0, 2));
    await expect(step.getByRole('button', { name: /^Fidelis/ })).toHaveCount(0);
    await expect(slider).toHaveCount(0);
    await expect(step.locator('.strength-named')).toHaveText('Primal');
    await expect(step).not.toContainText('nothing to balance');
    await picture('5-neither');
  });
}
