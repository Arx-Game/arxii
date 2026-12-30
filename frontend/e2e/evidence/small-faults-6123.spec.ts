import { expect, test } from '@playwright/test';

import {
  makeCharacterResonance,
  makePullPreview,
  makeThread,
  makeThreadHubSummary,
} from '../../src/test/utils/threadFixtures';
import { mockRestRoutes, reachReadySession } from '../support/gameHarness';
import { makeTie, STREAM } from '../../src/relationships/components/__tests__/fixtures';
import { listOf, MINE, open, PERSONA_ID, SHEET_ID } from '../support/sheetHarness';

/** Pictures for #6123, against made-up rows. Regression for #6123. */

test.use({ timezoneId: 'America/New_York' });

test('01 the game hour, the open missions and the log of an ended scene', async ({
  page,
}, info) => {
  await mockRestRoutes(page);
  await page.route('**/api/weather/conditions/**', (route) =>
    route.fulfill({
      json: {
        ic_time: '0012-03-04T00:03:00+00:00',
        phase: 'night',
        season: 'winter',
        moon_phase: null,
        weather_type: null,
        emit_text: null,
      },
    })
  );
  const run = { instance_id: 7, template_name: 'Lorem Job', status: 'active' };
  await page.route('**/api/missions/journal/', (route) => route.fulfill({ json: listOf([run]) }));
  const [connection] = await reachReadySession(page);
  await expect(page.getByLabel('Local time and weather')).toContainText('12:03 AM');
  await expect(page.getByRole('button', { name: 'Stories 1' })).toBeVisible();

  connection.route.send(
    JSON.stringify(['scene', [], { action: 'end', scene: { id: 1, viewer_has_log: true } }])
  );
  const log = page.getByRole('link', { name: 'Scene log' });
  await expect(log).toHaveAttribute('href', '/scenes/1');
  await expect(log).toHaveAttribute('target', '_blank');
  await page.screenshot({ path: info.outputPath('01-play-page.png'), animations: 'disabled' });
});

test('02 what the next level of a thread costs', async ({ page }, info) => {
  await open(page, '/threads/1', {
    '/api/magic/threads/1/': makeThread({
      owner: SHEET_ID,
      name: 'Lorem',
      developed_points: 25,
      next_level_cost: 40,
    }),
    '/api/magic/character-resonances/': [makeCharacterResonance({ balance: 197 })],
    '/api/magic/thread-hub-summary/': makeThreadHubSummary(),
    '/api/magic/thread-pull-preview/': makePullPreview(),
    '/api/magic/thread-perks/': {
      points: { earned: 0, spent: 0, free: 0 },
      owned: [],
      available: [],
      refund_ap_cost: 0,
    },
  });
  await expect(page.getByTestId('imbue-next-level')).toHaveText(
    'Next level: 25 / 40 developed points'
  );
  await page.getByTestId('imbue-panel').scrollIntoViewIfNeeded();
  await page.screenshot({ path: info.outputPath('02-next-level.png') });
});

test('03 no tier to advance on a relationship with a companion', async ({ page }, info) => {
  const tie = makeTie();
  const answers = (over: object) => ({
    [`/api/relationships/relationships/${tie.id}/`]: { ...tie, ...over },
    [`/api/relationships/relationships/${tie.id}/stream/`]: STREAM,
  });
  const advance = page.getByText('Advance Relationship Tier');
  await open(page, `/characters/1/ties/${tie.id}`, answers({}));
  await expect(advance).toBeVisible();

  await page.unrouteAll();
  await open(
    page,
    `/characters/1/ties/${tie.id}`,
    answers({ target_persona: null, target_companion: 4 })
  );
  await expect(page.getByText('Depth').first()).toBeVisible();
  await expect(advance).toHaveCount(0);
  await page.screenshot({ path: info.outputPath('03-companion.png'), fullPage: true });
});

test('04 the header names a face only when it is another one', async ({ page }, info) => {
  const own = { id: PERSONA_ID, name: MINE.name, persona_type: 'primary' };
  const faces = (list: unknown[]) => ({
    '/api/personas/': listOf(list),
    '/api/forms/details-box/kit/worn/': { persona_id: null, persona_name: '' },
  });
  await open(page, '/how-to-start', faces([own]));
  const header = page.getByRole('banner');
  await expect(header.getByText(MINE.name)).toHaveCount(1);
  await header.screenshot({ path: info.outputPath('04-plain.png') });

  await page.unrouteAll();
  const mask = { id: PERSONA_ID, name: 'The Lorem Mask', persona_type: 'temporary' };
  await open(page, '/how-to-start', faces([{ ...own, id: 8 }, mask]));
  await expect(header.getByText('as The Lorem Mask Not in the world')).toBeVisible();
  await header.screenshot({ path: info.outputPath('04-mask.png') });
});

test('05 an application its player took back', async ({ page }, info) => {
  const answers: Record<string, unknown> = {
    '/api/user/': {
      id: 1,
      username: 'ilsavet',
      display_name: 'Ilsavet',
      email: '',
      email_verified: true,
      last_login: null,
      can_create_characters: true,
      is_staff: false,
      is_gm: false,
      available_characters: [],
      pending_applications: [],
      selected_entry_id: null,
      selected_entry: null,
    },
    '/api/roster/entries/mine/': [],
    '/api/character-creation/drafts/': [{ id: 3 }],
    '/api/character-creation/drafts/3/application/': {
      status: 'revisions_requested',
      draft_name: 'Lorem',
      reviewed_at: null,
    },
  };
  await page.route('**/api/**', (route) => {
    const json = answers[new URL(route.request().url()).pathname];
    return route.fulfill(json ? { json } : { status: 404, json: {} });
  });
  await page.goto('/');
  await expect(page.getByText('Lorem open for editing.')).toBeVisible();
  await page.screenshot({ path: info.outputPath('05-taken-back.png') });
});
