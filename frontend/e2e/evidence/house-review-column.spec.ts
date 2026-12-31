import { expect, test, type Page, type TestInfo } from '@playwright/test';

import {
  ALL_HOUSES,
  CHARTER,
  GENDERS,
  LAND_SHAPES,
  PIROPA_HOUSE_ID,
  REALM,
  REALM_ID,
  buildLadderRows,
  buildPiropaDocument,
} from './fixtures/inferna';
import { CLAIMABLE_TITLES, DRAFT_ID, buildDraft } from './fixtures/definer';

/**
 * The two review spreads (the definer's record step and the staff Publish leaf) hold a
 * contents rail and a chapter. On a narrow column the rail stacks above the chapter. The
 * record step sits in character creation's reading column, which is narrow at every width
 * here. Every `/api/**` call is answered here with made-up rows.
 */

const WIDTHS = [1280, 1000, 900, 390];
/** The contents rail on a wide screen: 13rem. */
const RAIL = 208;

const pageOf = <T>(results: T[]) => ({
  count: results.length,
  next: null,
  previous: null,
  results,
});

const user = (isStaff: boolean) => ({
  id: 1,
  username: 'made-up',
  display_name: 'Made Up',
  email: '',
  email_verified: true,
  last_login: null,
  can_create_characters: true,
  is_staff: isStaff,
  is_gm: false,
  available_characters: [],
  pending_applications: [],
  selected_entry_id: null,
  selected_entry: null,
});

async function answerApi(page: Page, isStaff: boolean) {
  const draft = buildDraft();
  const answers: Record<string, unknown> = {
    '/api/user/': user(isStaff),
    '/api/roster/entries/mine/': [],
    '/api/backgrounds/': [],
    '/api/character-creation/can-create/': { can_create: true, reason: '' },
    '/api/character-creation/explanations/': {},
    '/api/character-creation/drafts/': [draft],
    '/api/character-creation/origin-templates/': [draft.selected_origin_template],
    '/api/character-creation/families/': [],
    '/api/character-creation/vacancies/': [],
    '/api/character-creation/genders/': GENDERS,
    '/api/character-creation/house-titles/': CLAIMABLE_TITLES,
    '/api/almanach/realms/': pageOf([REALM]),
    [`/api/almanach/realms/${REALM_ID}/ladder/`]: {
      rows: buildLadderRows(false),
      unclaimed_by_tier: REALM.unclaimed_by_tier,
    },
    [`/api/almanach/realms/${REALM_ID}/charter/`]: CHARTER,
    '/api/almanach/land-shapes/': pageOf(LAND_SHAPES),
    '/api/almanach/houses/': pageOf(ALL_HOUSES),
    [`/api/almanach/houses/${PIROPA_HOUSE_ID}/document/`]: buildPiropaDocument(true),
  };
  await page.route('**/api/**', async (route) => {
    const { pathname } = new URL(route.request().url());
    if (pathname === `/api/character-creation/drafts/${DRAFT_ID}/`) {
      const body = (route.request().postDataJSON() ?? {}) as Record<string, unknown>;
      Object.assign(draft, body);
      // The server answers a saved land as the draft's ``claimed_title`` (#6162).
      if ('claimed_title_id' in body)
        Object.assign(draft, { claimed_title: body.claimed_title_id });
      await route.fulfill({ json: draft });
    } else if (pathname in answers) {
      await route.fulfill({ json: answers[pathname] });
    } else {
      await route.fulfill({ status: 404, json: { detail: 'Not provided.' } });
    }
  });
}

/** Pictures the spread at each width, then checks the columns. */
async function checkWidths(page: Page, info: TestInfo, name: string, sideBySide: number[]) {
  const spread = page.locator('.almanach .almanac');
  for (const width of WIDTHS) {
    await page.setViewportSize({ width, height: 900 });
    await page.evaluate(() => document.fonts.ready);
    await page.screenshot({
      path: info.outputPath(`${name}-${width}.png`),
      fullPage: true,
      animations: 'disabled',
    });
    const columns = await spread.evaluate((el) =>
      getComputedStyle(el).gridTemplateColumns.split(' ').map(parseFloat)
    );
    const chapter = (await spread.locator('main.chapter').boundingBox())!.width;
    const contents = (await spread.locator('aside.contents').boundingBox())!.width;
    console.log(`${name} at ${width}: columns ${columns.join(' ')}, chapter ${chapter}`);
    if (sideBySide.includes(width)) {
      expect.soft(columns, `${name} at ${width}`).toHaveLength(2);
      expect.soft(columns[0], `${name} at ${width}`).toBe(RAIL);
      expect.soft(chapter, `${name} at ${width}`).toBeCloseTo(columns[1], 0);
    } else {
      expect.soft(columns, `${name} at ${width}`).toHaveLength(1);
      expect.soft(chapter, `${name} at ${width}`).toBeCloseTo(contents, 0);
    }
  }
}

test.use({ viewport: { width: 1280, height: 900 } });

test("the definer's record step", async ({ page }, info) => {
  await answerApi(page, false);
  const next = () => page.getByRole('button', { name: 'Next', exact: true }).click();
  await page.goto('/characters/create');
  await page.getByRole('button', { name: 'Fervor', exact: true }).click();
  await page.getByRole('button', { name: 'Customize' }).click();
  await page.locator('#definer-house-name').fill('Candela');
  await page.locator('#definer-house-words').fill('Iron and Ash');
  await page.locator('#definer-house-colors').fill('Jet and gold');
  await page.locator('#definer-house-sigil').fill('A black tower wreathed in flame.');
  await page.locator('#definer-house-backstory').fill('A frontier duchy carved from ash.');
  await page.locator('ul.entries li', { hasText: 'The Veiled' }).getByRole('button').click();
  await next();
  await expect(page.getByRole('heading', { name: 'The Family' })).toBeVisible();
  await next();
  await page.locator('#definer-land-prose').fill('Hill country and blackened stone.');
  await next();
  await page.locator('#definer-estate-name').fill('Casa Candela');
  await page.locator('#definer-estate-prose').fill('A narrow house on a quiet street.');
  await next();
  await expect(page.getByText('Submit for review')).toBeVisible();
  await checkWidths(page, info, 'record', []);
});

test('the staff Publish leaf', async ({ page }, info) => {
  await answerApi(page, true);
  await page.goto(`/staff/almanach/houses/${PIROPA_HOUSE_ID}`);
  await page.getByRole('button', { name: 'published', exact: true }).click();
  await expect(page.getByRole('button', { name: 'Republish' })).toBeVisible();
  await checkWidths(page, info, 'publish', [1280]);
});
