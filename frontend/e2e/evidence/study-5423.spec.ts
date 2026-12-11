import { test, expect } from '@playwright/test';
import {
  mockRestRoutes,
  reachReadySession,
  pushForeignPose,
  CHARACTER,
  NYX,
} from '../support/gameHarness';

/**
 * #5423 evidence: the look window's Study menu, its numbered finding lines and the Study link
 * on a line, and the persona menu's Study submenu, in a real Chromium on the production build.
 *
 * FIXTURE-BACKED: REST is mocked via `page.route()` and the game WebSocket via `gameHarness`,
 * as in `e2e/persona-menu.spec.ts`. The dispatch replies copy the server's shapes: `look`
 * sends `character_look`, `sights` and `findings` (`flows/object_states/character_look.py`,
 * `world/forms/services/study.py`), and `study` sends the numbered reading as its message.
 */

const CHARACTER_ID = CHARACTER.character_id;
const NYX_PERSONA_ID = 99;
const LINE = 'An enchantment on something she wears.';
const READING = `1. ${LINE}\nWard Charm: ${NYX.name} is warded against harm.`;

const MENU = {
  persona_id: NYX_PERSONA_ID,
  is_self: false,
  scene_id: 1,
  viewer_persona_id: 7,
  notice: '',
  items: [
    { key: 'look', label: 'Look', group: 'perception', available: true, reason: '' },
    { key: 'study', label: 'Study', group: 'perception', available: true, reason: '' },
  ],
  groups: [{ key: 'perception', empty_state: '' }],
  scene_actions: [],
};

const LOOK = {
  backend: 'registry',
  deferred: false,
  success: true,
  message: `${NYX.name}\nA weary traveler, cloak still damp from the rain.\n1. ${LINE}`,
  data: {
    character_look: {
      box: [{ label: 'Species', value: 'Human', real: '' }],
      oddities: [],
      description: 'A weary traveler, cloak still damp from the rain.',
      description_written: true,
      health: 'Unhurt',
      status: '',
      allegiance: '',
      wearing: 'a Ward Charm',
      markings: [],
      extras: [],
      aura: 'Her aura burns with a steady, banked defiance.',
      scars: [],
      perks: [],
      findings: [LINE],
    },
    sights: [{ technique_id: 5, name: 'Witchsight', chips: ['Witchsight'] }],
    findings: [{ kind: 'enchantment', handle: '0f3a9c2e81b47d65', text: LINE }],
  },
};

const STUDY = { backend: 'registry', deferred: false, success: true, message: READING, data: {} };

test('the look window studies a finding, and the persona menu offers the Study questions', async ({
  page,
}, testInfo) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await mockRestRoutes(page);
  await page.route(
    `**/api/actions/characters/${CHARACTER_ID}/personas/${NYX_PERSONA_ID}/menu/`,
    async (route) => route.fulfill({ json: MENU })
  );
  const sent: Record<string, unknown>[] = [];
  await page.route(`**/api/actions/characters/${CHARACTER_ID}/dispatch/`, async (route) => {
    const body = route.request().postDataJSON() as Record<string, unknown>;
    sent.push(body);
    const key = (body.ref as { registry_key: string }).registry_key;
    await route.fulfill({ json: key === 'study' ? STUDY : LOOK });
  });
  const [connection] = await reachReadySession(page);
  pushForeignPose(connection, {
    content: 'glances toward the noise, unhurried.',
    line: `${NYX.name} glances toward the noise, unhurried.`,
  });

  const pose = page.locator('[data-testid="pose-unit"]').filter({ hasText: NYX.name });
  const nameButton = pose.getByTestId('pose-actor').getByRole('button', { name: NYX.name });

  await nameButton.click();
  const menu = page.getByRole('menu');
  await menu.getByRole('menuitem', { name: 'Study' }).hover();
  await expect(page.getByRole('menuitem', { name: 'Who this is' })).toBeVisible();
  await expect(page.getByRole('menuitem', { name: 'Hidden things' })).toBeVisible();
  await expect(page.getByRole('menuitem', { name: 'Mood' })).toBeVisible();
  await page.waitForTimeout(300); // let the submenu finish fading in
  await page.screenshot({ path: testInfo.outputPath('1-persona-menu-study.png') });
  await page.keyboard.press('Escape');
  await page.keyboard.press('Escape');

  await nameButton.click();
  await page.getByRole('menu').getByRole('menuitem', { name: 'Look', exact: true }).click();
  const dialog = page.getByRole('dialog', { name: NYX.name });
  const findings = dialog.getByRole('list', { name: 'Findings' });
  await expect(findings).toContainText(LINE);
  await page.screenshot({ path: testInfo.outputPath('2-look-with-finding.png') });

  await dialog.getByRole('button', { name: 'Study', exact: true }).last().click();
  await expect(page.getByRole('menuitem', { name: 'Study with Witchsight' })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('3-study-menu.png') });
  await page.keyboard.press('Escape');

  await findings.getByRole('button', { name: 'Study' }).click();
  await expect(dialog).toContainText('is warded against harm.');
  await page.screenshot({ path: testInfo.outputPath('4-finding-studied.png') });

  const study = sent.find((b) => (b.ref as { registry_key: string }).registry_key === 'study');
  expect(study?.kwargs).toEqual({ target_persona_id: NYX_PERSONA_ID, purpose: '0f3a9c2e81b47d65' });
});
