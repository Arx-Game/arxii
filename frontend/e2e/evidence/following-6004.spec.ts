import { test, expect } from '@playwright/test';
import {
  mockRestRoutes,
  reachReadySession,
  pushForeignPose,
  CHARACTER,
  NYX,
} from '../support/gameHarness';

/**
 * #6004 evidence: Follow, Stop following and Ditch on the menu of a person's name.
 *
 * FIXTURE-BACKED: REST and the game socket are mocked, as in `study-5423.spec.ts`. The menu
 * rows are the ones `actions/persona_menu.py` `_follow_items` sends before and after each click.
 */
const ID = CHARACTER.character_id;
const PERSONA = 99;

const row = (key: string, label: string, group = 'social') => ({
  key,
  label,
  group,
  available: true,
  reason: '',
});

const menu = (...following: ReturnType<typeof row>[]) => ({
  persona_id: PERSONA,
  is_self: false,
  scene_id: null,
  viewer_persona_id: 7,
  notice: '',
  items: [
    row('look', 'Look', 'perception'),
    row('propose_trade', 'Trade'),
    ...following,
    row('mute', 'Mute'),
    row('block', 'Block'),
  ],
  groups: [
    { key: 'perception', empty_state: '' },
    { key: 'social', empty_state: '' },
  ],
  scene_actions: [],
});

test('follow, stop following and ditch from the menu on a name', async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await mockRestRoutes(page);
  const follow = row('follow', 'Follow');
  let shown = menu(follow);
  await page.route(`**/api/actions/characters/${ID}/personas/${PERSONA}/menu/`, (route) =>
    route.fulfill({ json: shown })
  );
  const sent: string[] = [];
  await page.route(`**/api/actions/characters/${ID}/dispatch/`, async (route) => {
    const key = (route.request().postDataJSON() as { ref: { registry_key: string } }).ref
      .registry_key;
    sent.push(key);
    // Somebody who follows you can be ditched, whether or not you follow them.
    shown =
      key === 'follow'
        ? menu(row('unfollow', 'Stop following'), row('ditch', 'Ditch'))
        : menu(follow, row('ditch', 'Ditch'));
    const message =
      key === 'follow'
        ? `You are now following ${NYX.name}.`
        : `You are no longer following ${NYX.name}.`;
    await route.fulfill({
      json: { backend: 'registry', deferred: false, success: true, message, data: {} },
    });
  });
  const [connection] = await reachReadySession(page);
  pushForeignPose(connection, {
    content: 'nods toward the door.',
    line: `${NYX.name} nods toward the door.`,
  });
  const name = page
    .locator('[data-testid="pose-unit"]')
    .filter({ hasText: NYX.name })
    .getByTestId('pose-actor')
    .getByRole('button', { name: NYX.name });
  const item = (label: string) => page.getByRole('menu').getByRole('menuitem', { name: label });

  await name.click();
  await expect(item('Follow')).toBeVisible();
  await page.waitForTimeout(300); // let the menu finish fading in
  await page.screenshot({ path: testInfo.outputPath('1-follow.png') });
  await item('Follow').click();
  await expect(page.getByText(`You are now following ${NYX.name}.`)).toBeVisible();

  await name.click();
  await expect(item('Stop following')).toBeVisible();
  await expect(item('Ditch')).toBeVisible();
  await page.waitForTimeout(300);
  await page.screenshot({ path: testInfo.outputPath('2-stop-following-and-ditch.png') });
  await item('Stop following').click();
  await expect(page.getByText(`You are no longer following ${NYX.name}.`)).toBeVisible();
  expect(sent).toEqual(['follow', 'unfollow']);
});
