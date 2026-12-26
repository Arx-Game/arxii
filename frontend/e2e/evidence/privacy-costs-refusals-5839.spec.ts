import { expect, test, type Page } from '@playwright/test';

import { CHARACTER, mockRestRoutes } from '../support/gameHarness';

/**
 * Pictures for #5839: the Privacy page of a player with no saved settings, the cost of a
 * tie's next tier, a stranger at an organization's page, and a crafting quote whose skill cap
 * is below the item's minimum. Made-up rows; what the real server answers is shown in
 * `test_privacy_costs_and_refusals_journeys.py`.
 */

const pageOf = (results: object[]) => ({
  count: results.length,
  next: null,
  previous: null,
  results,
});

const category = (id: number, name: string, default_mode: string, parent: number | null) => ({
  id,
  key: name.toLowerCase(),
  name,
  description: '',
  display_order: id,
  parent,
  default_mode,
  asks_before_acting: false,
  refusable_from_npcs: false,
});

const TIE = {
  id: 77,
  source: CHARACTER.character_id,
  target: 12,
  target_persona: 91,
  target_companion: null,
  target_name: 'Hobb',
  other_sheet_id: 12,
  other_entry_id: 34,
  audience: 'owner',
  is_own_side: true,
  labels: [],
  depth: 340,
  next_tier_threshold: 300,
  next_tier_cost: 21,
  breakdown: {
    tier: 2,
    scenes: 40,
    invested: 300,
    their_added_depth: 0,
    affection: 0,
    conflict: 0,
  },
  summary: '',
  ap_this_week: 0,
  ap_pool: { remaining: 10, total: 10 },
  thread: null,
  is_soul_tether: false,
};

const GRADE = (id: number, name: string) => ({
  id,
  name,
  color_hex: '#888888',
  numeric_min: 0,
  numeric_max: 99,
  stat_multiplier: '1.00',
  sort_order: id,
});

async function open(page: Page, path: string) {
  await mockRestRoutes(page);
  await page.goto(path);
}

async function answer(page: Page, path: string, json: unknown) {
  await page.route(
    (url) => url.pathname === path,
    (route) => route.fulfill({ json })
  );
}

test('a player with no saved settings sees the defaults and the barred person', async ({
  page,
}, info) => {
  await mockRestRoutes(page);
  await answer(page, '/api/roster/tenures/mine/', [{ id: 3, display_name: 'Ysmay' }]);
  await answer(page, '/api/consent/preferences/for-tenure/3/', {
    tenure: 3,
    allow_social_actions: true,
  });
  await answer(
    page,
    '/api/consent/categories/',
    pageOf([
      category(1, 'Romantic', 'everyone', null),
      category(2, 'Antagonism', 'everyone', null),
      category(3, 'Theft', 'allowlist', 2),
    ])
  );
  await answer(page, '/api/consent/categories/modes/', []);
  await answer(page, '/api/consent/whitelist/', pageOf([]));
  await page.route(
    (url) => url.pathname === '/api/consent/blacklist/',
    (route) => {
      const hostile = new URL(route.request().url()).searchParams.get('category') === '2';
      return route.fulfill({
        json: pageOf(
          hostile ? [{ id: 9, owner_tenure: 3, blocked_tenure_name: 'Hobb', category: 2 }] : []
        ),
      });
    }
  );
  const writes: string[] = [];
  page.on('request', (request) => {
    if (request.url().includes('/api/consent/') && request.method() !== 'GET') {
      writes.push(request.url());
    }
  });

  await page.goto('/profile/privacy');
  const picker = page.getByRole('combobox').first();
  await expect(picker).toHaveText('Select character');
  await picker.click();
  await page.getByRole('option', { name: 'Ysmay' }).click();

  await expect(page.getByTestId('category-row')).toHaveCount(3);
  await expect(page.getByRole('button', { name: 'Remove Hobb from blacklist' })).toBeVisible();
  await expect(page.getByPlaceholder('Search character to blacklist...').first()).toBeVisible();
  expect(writes).toEqual([]);
  await page.screenshot({ path: info.outputPath('privacy-no-settings.png'), fullPage: true });
});

test("the tie page prints the server's cost", async ({ page }, info) => {
  await mockRestRoutes(page);
  await answer(page, '/api/roster/entries/1/', {
    id: 1,
    character: { id: CHARACTER.character_id, name: 'Ysmay' },
  });
  await answer(page, '/api/relationships/relationships/77/', TIE);
  await answer(page, '/api/relationships/relationships/77/stream/', []);
  await answer(page, '/api/relationships/types/', pageOf([]));
  await answer(page, '/api/journals/entries/', pageOf([]));

  await page.goto('/characters/1/ties/77');

  const cost = page.getByText('Cost: 21 XP');
  await expect(cost).toBeVisible();
  await cost.scrollIntoViewIfNeeded();
  await page.screenshot({ path: info.outputPath('tie-cost.png'), fullPage: true });
});

test("a stranger is told who can open an organization's page", async ({ page }, info) => {
  await open(page, '/orgs/7');

  await expect(page.getByText("Only members can open an organization's page.")).toBeVisible();
  await page.screenshot({ path: info.outputPath('organization-stranger.png') });
});

test("the quote names a minimum above the crafter's skill cap", async ({ page }, info) => {
  await page.setViewportSize({ width: 1280, height: 960 });
  await mockRestRoutes(page);
  await page.route(
    (url) => url.pathname.startsWith('/api/items/'),
    (route) => route.fulfill({ json: pageOf([]) })
  );
  await answer(page, '/api/items/quality-tiers/', []);
  await answer(page, '/api/items/makeover-requests/', []);
  await answer(page, '/api/forms/details-box/kit/worn/', []);
  await answer(page, '/api/items/crafting/create/recipes/', [{ id: 5, name: 'Lantern Dagger' }]);
  await answer(page, '/api/items/crafting/create/quote/', {
    costs: {
      action_points: 1,
      action_points_have: 10,
      anima: 0,
      anima_have: 10,
      materials: [],
    },
    affordable: true,
    max_quality_tier: GRADE(1, 'Common'),
    minimum_quality_tier: GRADE(2, 'Fine'),
    failure_risk: [],
    station_status: null,
    check_name: 'Smithing',
  });

  await page.goto('/wardrobe');
  await page.getByRole('button', { name: 'Craft item' }).click();
  const dialog = page.getByRole('dialog');
  await dialog.getByRole('combobox').first().click();
  await page.getByRole('option', { name: 'Lantern Dagger' }).click();

  const quote = dialog.getByTestId('crafting-quote-panel');
  await expect(quote).toContainText('Minimum quality: Fine');
  await expect(page.getByRole('option')).toHaveCount(0);
  await page.screenshot({
    path: info.outputPath('quote-minimum.png'),
    animations: 'disabled',
  });
});
