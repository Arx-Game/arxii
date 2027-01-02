import { expect, test } from '@playwright/test';

import { SHEET, SHEET_ID, open, ENTRY_ID } from '../support/sheetHarness';

/**
 * A player picks a fighting style on the character sheet, and changes it (#6214). Every
 * `/api/**` call is answered here with made-up rows.
 */

const DANCE = {
  id: 1,
  name: 'A made-up dance',
  description: 'A made-up description.',
  defense_style: 'evasion',
  defense_style_display: 'Evasion',
  armor_share_tenths: 3,
  hit_stat_name: 'agility',
  weapon_kinds: [{ value: 'melee_one_hand', label: 'One-Handed Melee' }],
  armor_kinds: [{ value: 'light_armor', label: 'Light Armor' }],
  // A style lists about thirty vows on the live game.
  vows: Array.from({ length: 28 }, (_, i) => ({ id: 100 + i, name: `Made-up vow ${i + 1}` })),
};
const WALL = {
  ...DANCE,
  id: 2,
  name: 'A made-up wall',
  defense_style: 'gear_soak',
  defense_style_display: 'Mitigation',
  armor_share_tenths: 10,
  hit_stat_name: 'strength',
  weapon_kinds: [{ value: 'shield', label: 'Shield' }],
  armor_kinds: [{ value: 'heavy_armor', label: 'Heavy Armor' }],
  vows: [
    { id: 12, name: 'Bulwark' },
    { id: 13, name: 'Warden' },
  ],
};
const WARDEN = {
  id: 13,
  name: 'Warden',
  covenant_type_display: 'Covenant of the Durance',
  description: 'A made-up vow description.',
  technique_specialties: [{ function: 'barrier', function_display: 'Barrier' }],
};
const DISPATCH = `/api/actions/characters/${SHEET_ID}/dispatch/`;

test('a new character picks a fighting style on the sheet', async ({ page }, info) => {
  const sheet = {
    ...SHEET,
    combat_style: null as null | (typeof DANCE & Record<string, unknown>),
  };
  await open(page, `/characters/${ENTRY_ID}`, {
    '/api/covenants/combat-styles/': [DANCE, WALL],
    '/api/covenants/roles/': [WARDEN],
    [`/api/character-sheets/${SHEET_ID}/`]: sheet,
  });
  const sent: unknown[] = [];
  await page.route(
    (url) => url.pathname === DISPATCH,
    (route) => {
      sent.push(route.request().postDataJSON());
      sheet.combat_style = { ...WALL, skill_name: WALL.name, skill_value: 0, tradition_name: null };
      return route.fulfill({
        json: { success: true, message: `Fighting style set to ${WALL.name}.` },
      });
    }
  );

  const choose = page.getByRole('button', { name: 'Choose a fighting style' });
  await choose.scrollIntoViewIfNeeded();
  await page.screenshot({
    path: info.outputPath('1-sheet-with-no-style.png'),
    animations: 'disabled',
  });
  await choose.click();

  const list = page.getByRole('dialog', { name: 'Fighting styles' });
  await expect(list.getByText('Bulwark, Warden')).toBeVisible();
  await page.screenshot({ path: info.outputPath('2-the-list.png'), animations: 'disabled' });

  const warden = list.getByRole('button', { name: 'Warden' });
  await warden.click();
  await expect(list.getByText(WARDEN.description)).toBeVisible();
  await expect(list.getByText('Covenant of the Durance')).toBeInViewport();
  await expect(list.getByRole('region', { name: 'Warden' }).getByText('Warden')).toBeVisible();
  await page.screenshot({ path: info.outputPath('3-a-vow-open.png'), animations: 'disabled' });
  await warden.click();
  await expect(list.getByText(WARDEN.description)).toHaveCount(0);

  await list.getByRole('button', { name: `Choose ${WALL.name}` }).click();

  await expect(list).toHaveCount(0);
  expect(sent).toEqual([
    {
      ref: { backend: 'registry', registry_key: 'choose_fighting_style' },
      kwargs: { style_id: WALL.id },
    },
  ]);
  await expect(page.getByRole('button', { name: 'Change fighting style' })).toBeVisible();
  await expect(page.getByText('Bulwark, Warden')).toBeVisible();
  await page.screenshot({
    path: info.outputPath('4-sheet-with-the-style.png'),
    animations: 'disabled',
  });
});
