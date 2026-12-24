import { expect, test } from '@playwright/test';

import { CHARACTER, mockRestRoutes, reachReadySession } from '../support/gameHarness';

/**
 * #5729 evidence: the champion duel form on the battle map, and the request it sends, in a real
 * Chromium on the production build.
 *
 * FIXTURE-BACKED: REST and the game WebSocket are answered here with prepared data. The form
 * and the request body are the page's own. The spec prints the body and takes the picture
 * before it checks the body, so the same file run on the code before #5729 shows what that
 * form looked like and sent.
 */

const SCENE_ID = 1;
const BATTLE_ID = 7;
const FRONT = { id: 900, name: 'The Ford' };
const POOL = { id: 31, name: 'Warband' };
const BOSS = "Warlord's Champion";

const BATTLE = {
  id: BATTLE_ID,
  name: 'The Crossing',
  scene: SCENE_ID,
  risk_level: 'high',
  round: null,
  sides: [],
  units: [],
  places: [
    {
      ...FRONT,
      terrain_type: 'open',
      movement_cost: 1,
      x: 0,
      y: 0,
      footprint_radius: 1,
      controlled_by_id: null,
      encounter_scene_id: null,
      encounter_roster: null,
      vehicle: null,
      fortifications: [],
    },
  ],
  participants: [
    {
      id: 1,
      status: 'active',
      side_id: null,
      place_id: FRONT.id,
      persona: {
        id: CHARACTER.primary_persona_id,
        name: CHARACTER.name,
        thumbnail_url: null,
        thumbnail_media_url: null,
      },
      is_mine: true,
      is_champion: true,
      declared_this_round: false,
    },
  ],
};

test('the champion duel form sends the front, the enemy and the threat pool', async ({
  page,
}, testInfo) => {
  await page.setViewportSize({ width: 1280, height: 900 });
  await mockRestRoutes(page);
  const list = (results: unknown[]) => ({
    json: { count: results.length, next: null, previous: null, results },
  });
  await page.route(`**/api/battles/?scene=${SCENE_ID}`, (route) => route.fulfill(list([BATTLE])));
  await page.route(`**/api/battles/${BATTLE_ID}/`, (route) => route.fulfill({ json: BATTLE }));
  await page.route('**/api/combat/threat-pools/', (route) => route.fulfill(list([POOL])));
  let sent: unknown = null;
  await page.route(`**/api/actions/characters/${CHARACTER.character_id}/dispatch/`, (route) => {
    sent = route.request().postDataJSON();
    return route.fulfill({
      json: { result: { success: true, message: 'The duel is joined!', data: {} } },
    });
  });

  // The form acts as the character in play, so enter the world first and move inside the page.
  await reachReadySession(page);
  await page.evaluate((path) => {
    window.history.pushState({}, '', path);
    window.dispatchEvent(new PopStateEvent('popstate'));
  }, `/scenes/${SCENE_ID}/battle`);
  await page.getByTestId('battle-map-canvas-column').getByText(FRONT.name).first().click();

  const form = page.getByTestId('champion-duel-section');
  await expect(form).toBeVisible();
  await form.screenshot({ path: testInfo.outputPath('1-form-empty.png') });
  await page.getByLabel('Boss name').fill(BOSS);
  await page.getByLabel('Threat pool (optional)').selectOption({ label: POOL.name });
  await form.screenshot({ path: testInfo.outputPath('2-form-filled.png') });
  await page.screenshot({ path: testInfo.outputPath('3-battle-map-page.png') });
  console.log(`FORM HTML ${await form.evaluate((el) => el.outerHTML)}`);

  await form.getByRole('button', { name: 'Challenge to Single Combat' }).click();
  await expect.poll(() => sent).not.toBeNull();
  console.log(`REQUEST BODY ${JSON.stringify(sent, null, 2)}`);
  expect(sent).toEqual({
    ref: { backend: 'registry', registry_key: 'challenge_champion_duel' },
    kwargs: { battle_place_id: FRONT.id, boss: BOSS, threat_pool_id: POOL.id },
  });
});
