import { expect, test } from '@playwright/test';

import { mockRestRoutes, reachReadySession } from '../support/gameHarness';

/** A picture for #6088: a muted pose folds into its divider, and one click still shows it. */

const row = (id: number, persona: string, content: string, over: object = {}) => ({
  id,
  persona: { id, name: persona, thumbnail_url: '' },
  content,
  line: content && `${persona} ${content}`,
  mode: 'pose',
  timestamp: `2026-12-29T22:0${id}:00Z`,
  scene: 1,
  visibility: 'default',
  reactions: [],
  is_favorited: false,
  is_muted: false,
  pose_kind: 'standard',
  endorsee_sheet_id: 70 + id,
  endorsable_resonances: [{ id: 4, name: 'Candor' }],
  pose_endorsers: [],
  my_pose_endorsement: null,
  entry_endorsers: [],
  entry_endorsed_by_me: false,
  check_lines: [],
  receiver_persona_ids: [],
  target_persona_ids: [],
  action_links: [],
  ...over,
});

const MUTED = row(2, 'Hobb', 'taps the table until somebody looks.');

test('a muted pose leaves only the divider', async ({ page }, info) => {
  await mockRestRoutes(page);
  await page.route('**/api/interactions/?scene=1**', (route) =>
    route.fulfill({
      json: {
        next: null,
        previous: null,
        results: [
          row(3, 'Bram', 'pours a second cup.'),
          { ...MUTED, content: '', line: '', is_muted: true },
          row(1, 'Wat', 'sits by the fire.'),
        ],
      },
    })
  );
  await page.route('**/api/interactions/2/', (route) => route.fulfill({ json: MUTED }));
  await reachReadySession(page);

  await expect(page.getByText('Show 1 hidden')).toBeVisible();
  await expect(page.getByTestId('pose-unit')).toHaveCount(2);
  await page.screenshot({ path: info.outputPath('folded.png'), animations: 'disabled' });

  await page.getByText('Show 1 hidden').click();
  await expect(page.getByText(/taps the table/)).toBeVisible();
  await page.screenshot({ path: info.outputPath('shown.png'), animations: 'disabled' });
});
