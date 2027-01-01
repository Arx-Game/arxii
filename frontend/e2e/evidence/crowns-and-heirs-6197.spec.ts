import { expect, test } from '@playwright/test';

import type { components } from '../../src/generated/api';
import { mockRestRoutes } from '../support/gameHarness';

/**
 * Pictures for #6197: the crowns on a realm page, line by line, and the heir and the open
 * seat on the staff title page. The production build with made-up answers.
 */

type Schemas = components['schemas'];

const bare = {
  dormant: false,
  ruler: '',
  ruling_body: '',
  government: '',
  government_description: '',
  heir: '',
  charter: [],
  chartered_by: [],
  claims: [],
};

const REALM: Schemas['RealmDetail'] = {
  id: 1,
  name: 'Example',
  slug: 'example',
  formal_name: 'The Example Realm',
  theme: 'default',
  first_motto: '',
  threshold_line: '',
  sections: [],
  societies: [],
  starting_area: null,
};

const CROWNS: Schemas['RealmCrown'][] = [
  {
    ...bare,
    id: 1,
    name: 'The Example Empire',
    ruler: 'Empress Ada',
    ruling_body: 'House Example',
    government: 'Example Succession',
    government_description: 'The strongest child inherits.',
    heir: 'Bea',
    charter: [{ name: 'The Example Republic', note: 'In revolt, at war' }],
  },
  {
    ...bare,
    id: 2,
    name: 'The Example Republic',
    ruler: 'Speaker Hobb',
    government: 'Council',
    government_description: 'The council names the next speaker.',
    chartered_by: [{ name: 'The Example Empire', note: 'In revolt, at war' }],
    claims: [
      { name: 'Cora', note: 'By her marriage' },
      { name: 'Dov', note: 'By blood' },
    ],
  },
  { ...bare, id: 3, name: 'The Old Crown', dormant: true },
];

for (const theme of ['light', 'dark'] as const) {
  for (const width of [1280, 390]) {
    test(`the crowns of a realm, ${theme}, ${width} wide`, async ({ page }, testInfo) => {
      await page.setViewportSize({ width, height: 900 });
      await page.emulateMedia({ colorScheme: theme });
      await page.addInitScript((value) => localStorage.setItem('theme', value), theme);
      await mockRestRoutes(page);
      const answers: Record<string, unknown> = {
        '/api/realms/example/': REALM,
        '/api/realms/example/organizations/': [],
        '/api/realms/example/notables/': { renown: [], legend: [] },
        '/api/realms/example/crowns/': CROWNS,
      };
      await page.route('**/api/**', (route) => {
        const { pathname } = new URL(route.request().url());
        return pathname in answers ? route.fulfill({ json: answers[pathname] }) : route.fallback();
      });
      await page.goto('/realms/example');
      const crowns = page.locator('#crowns');
      await expect(crowns.getByRole('heading', { name: 'Crowns' })).toBeVisible();
      for (const label of ['Ruler:', 'Government:', 'Heir:', 'Claims:', 'Historical Charter:']) {
        await expect(crowns.getByText(label, { exact: true }).first()).toBeVisible();
      }
      await crowns.screenshot({ path: testInfo.outputPath('crowns.png') });
    });
  }
}

test('staff read the heir and the open seat', async ({ page }, testInfo) => {
  await mockRestRoutes(page, { staff: true });
  const title = {
    title_id: 3,
    name: 'Example County',
    tier: 'county',
    realm_id: 1,
    realm: 'Example',
    house_id: 9,
    held_by: 'House Example',
    holder_id: 11,
    holder: 'Ada',
    sworn_to: 'The Example Crown',
    succession: 'Example Succession',
    passes: 'By blood',
    heirs: [
      { id: 31, name: 'Bea' },
      { id: 32, name: 'Cal' },
    ],
    seat_open: true,
    seat: '',
    is_claimable: false,
    chain_top_id: 3,
    station: 'seated',
    pledged_liege: null,
    area_id: null,
  };
  await page.route('**/api/almanach/titles/3/document/', (route) =>
    route.fulfill({
      json: {
        title,
        demesne: null,
        holdings: [],
        books: { income_week: 0, uncollected: 0, treasury: 0, streams: 0 },
        forces: [],
        vassals: [],
        chartered_fiefs: [],
        chartered_by: [],
        claims: [],
        chain: [{ title_id: null, name: 'Example', tier: 'realm' }],
        events: [],
      },
    })
  );
  await page.goto('/staff/almanach/titles/3');
  await expect(page.getByText('Bea, Cal')).toBeVisible();
  await expect(page.getByText('seat open')).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('title.png') });
});
