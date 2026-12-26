import { expect, test, type Page, type TestInfo } from '@playwright/test';

import { mockRestRoutes, reachReadySession } from '../support/gameHarness';
import { GROWTH_ANSWERS, openSection } from '../support/sheetHarness';
import { CRADLE, mockCg } from './fixtures/cgLineage';
import { REALM, REALM_ID } from './fixtures/inferna';

/**
 * Review evidence for #5820: the dark theme after the wording and font changes, the three
 * headings the cleanup started with, and two faults on the sheet's Growth section. The
 * production build, with prepared data. Each test reads the words, then takes the picture.
 */

test.beforeEach(async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 900 });
});

const dark = (page: Page) => page.emulateMedia({ colorScheme: 'dark' });
const light = (page: Page) => page.emulateMedia({ colorScheme: 'light' });

/** Checks the theme and that nothing runs off sideways, then takes the picture. */
async function picture(
  page: Page,
  testInfo: TestInfo,
  name: string,
  { theme = 'dark', fullPage = false } = {}
) {
  const root = page.locator('html');
  if (theme === 'dark') await expect(root).toHaveClass(/(^|\s)dark(\s|$)/);
  else await expect(root).not.toHaveClass(/(^|\s)dark(\s|$)/);
  const overflow = await root.evaluate((el) => el.scrollWidth - el.clientWidth);
  expect(overflow, 'nothing is cut off sideways').toBeLessThanOrEqual(0);
  await page.screenshot({
    path: testInfo.outputPath(`${name}.png`),
    fullPage,
    animations: 'disabled',
  });
}

/** The closed skill menu is wide enough for the words it shows. */
async function expectSkillMenuReadable(page: Page) {
  const menu = page.getByTestId('training-skill-select');
  await expect(menu.locator('option:checked')).toHaveText('Select a skill…');
  const short = await menu.evaluate((select: HTMLSelectElement) => {
    const copy = select.cloneNode(false) as HTMLSelectElement;
    copy.append(select.selectedOptions[0].cloneNode(true));
    copy.style.width = 'auto';
    select.after(copy);
    const missing = copy.offsetWidth - select.offsetWidth;
    copy.remove();
    return missing;
  });
  expect(short, 'pixels the skill menu is short of its words').toBeLessThanOrEqual(0);
}

test('the play page names Conditions and Resonances', async ({ page }, testInfo) => {
  await dark(page);
  await mockRestRoutes(page);
  const rested = { current: 0, capacity: 20, percentage: 0, zone: 'fresh' };
  const answers: Record<string, unknown> = {
    '/api/conditions/character/': [
      {
        id: 1,
        name: 'Chilled',
        condition_name: 'Chilled',
        stage_name: 'Shivering',
        is_negative: true,
        is_feeling: false,
        feeling_reason: '',
        can_break_free: true,
        can_calm: false,
      },
    ],
    '/api/magic/kindled-resonances/': {
      results: [
        {
          id: 1,
          name: 'Sereni',
          affinity_name: 'Primal',
          kindled: true,
          strength_name: 'Strong',
          waiting_trickle: 0,
          reasons: ['Rain on the stones.'],
        },
      ],
      impulses: [],
    },
    '/api/magic/character-resonances/': [{ id: 1, resonance_name: 'Sereni' }],
    '/api/vitals/18/': {
      health: 80,
      max_health: 100,
      health_percentage: 0.8,
      wound_description: 'Bruised',
      status: 'alive',
      fatigue: { physical: rested, social: rested, mental: rested },
      rest_ap_cost: 5,
      held_breath: [],
    },
  };
  await page.route('**/api/**', (route) => {
    const { pathname, searchParams } = new URL(route.request().url());
    // The same path with this flag asks for nudges waiting for an answer: there are none.
    if (searchParams.has('awaiting_consent')) return route.fulfill({ json: [] });
    return pathname in answers ? route.fulfill({ json: answers[pathname] }) : route.fallback();
  });
  await reachReadySession(page);
  await expect(page.getByText('A nudge is waiting')).toHaveCount(0);

  const body = page.locator('body');
  const expectNewNames = async () => {
    await expect(body).not.toContainText('Your conditions');
    await expect(body).not.toContainText('Your resonances');
  };
  await expect(page.getByRole('heading', { name: 'Conditions', exact: true })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Resonances', exact: true })).toBeVisible();
  await expectNewNames();
  await picture(page, testInfo, 'play-room-dark');

  await page.getByRole('button', { name: 'Status', exact: true }).click();
  const status = page.getByTestId('status-panel');
  await expect(status.getByText('Resonances', { exact: true })).toBeVisible();
  await expectNewNames();
  await picture(page, testInfo, 'play-status-dark');
});

test('the section row has no "Yours only"; Growth in the dark', async ({ page }, testInfo) => {
  await dark(page);
  await openSection(page, 'Sheet', GROWTH_ANSWERS);
  const row = page.getByRole('navigation', { name: 'Character sheet sections' });
  await expect(row.getByRole('button', { name: 'Growth', exact: true })).toBeVisible();
  await expect(page.locator('body')).not.toContainText('Yours only');
  await row.scrollIntoViewIfNeeded();
  await picture(page, testInfo, 'section-row-dark');

  await row.getByRole('button', { name: 'Growth', exact: true }).click();
  await expectGrowth(page);
  await picture(page, testInfo, 'growth-dark', { fullPage: true });
});

async function expectGrowth(page: Page) {
  await expect(page.getByText('No training allocated this week.')).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Messages', exact: true })).toHaveCount(1);
  await expect(page.getByText('No messages yet.')).toBeVisible();
  await expectSkillMenuReadable(page);
}

test('Growth in the light', async ({ page }, testInfo) => {
  await light(page);
  await openSection(page, 'Growth', GROWTH_ANSWERS);
  await expectGrowth(page);
  await picture(page, testInfo, 'growth-light', { theme: 'light', fullPage: true });
});

test('a stage of character creation', async ({ page }, testInfo) => {
  await dark(page);
  await mockCg(page, CRADLE);
  await page.goto('/characters/create');
  await expect(page.getByRole('heading', { name: 'Lineage' }).first()).toBeVisible();
  await picture(page, testInfo, 'creation-dark', { fullPage: true });
  await light(page);
  await picture(page, testInfo, 'creation-light', { theme: 'light', fullPage: true });
});

test('the front page of the almanach', async ({ page }, testInfo) => {
  await dark(page);
  const answers: Record<string, unknown> = {
    '/api/user/': {
      id: 1,
      username: 'staffer-e2e',
      display_name: 'Staffer',
      email: '',
      email_verified: true,
      last_login: null,
      can_create_characters: false,
      is_staff: true,
      is_gm: false,
      available_characters: [],
      pending_applications: [],
      selected_entry_id: null,
      selected_entry: null,
    },
    '/api/almanach/front/': {
      noble: [{ kind: 'realm', id: REALM_ID, name: 'Inferna', titles: 6, held: 3, unclaimed: 2 }],
      crime: [{ kind: 'city', id: 7, name: 'Arx', families: 1, gangs: 2, crew_slots: 3 }],
      commoner: [
        { kind: 'family', id: 4, name: 'Teale', sub: 'commoner', on_record: 9, appable: 2 },
      ],
    },
    '/api/almanach/realms/': { count: 1, next: null, previous: null, results: [REALM] },
  };
  await page.route('**/api/**', (route) => {
    const { pathname } = new URL(route.request().url());
    return route.fulfill({ json: answers[pathname] ?? [] });
  });
  await page.goto('/staff/almanach');
  await expect(page.getByRole('heading', { name: 'Noble' })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Commoner' })).toBeVisible();
  await picture(page, testInfo, 'almanach-dark');
  await light(page);
  await picture(page, testInfo, 'almanach-light', { theme: 'light' });
});
