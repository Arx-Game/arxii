import { expect, test, type Page, type TestInfo } from '@playwright/test';

import type { components } from '../../src/generated/api';
import { mockRestRoutes } from '../support/gameHarness';

/**
 * Pages of #5743: the middle dot between facts is gone, and so is the small label over a
 * realm heading. Every `/api/**` call is answered here with made-up rows.
 */

type Schemas = components['schemas'];

const pageOf = <T>(results: T[]) => ({
  count: results.length,
  next: null,
  previous: null,
  results,
});

async function picture(page: Page, info: TestInfo, name: string) {
  await page.evaluate(() => document.fonts.ready);
  await page.screenshot({
    path: info.outputPath(`${name}.png`),
    fullPage: true,
    animations: 'disabled',
  });
}

/** Answers the listed paths; anything else is a 404. */
async function answers(page: Page, byPath: Record<string, unknown>) {
  await page.route('**/api/**', (route) => {
    const { pathname } = new URL(route.request().url());
    if (pathname in byPath) return route.fulfill({ json: byPath[pathname] });
    return route.fulfill({ status: 404, json: { detail: 'Not provided by this fixture.' } });
  });
}

test("01 a realm's page", async ({ page }, info) => {
  const realm: Schemas['RealmDetail'] = {
    id: 1,
    name: 'Umbros',
    slug: 'umbros',
    formal_name: 'The Umbral Empire',
    theme: 'umbros',
    first_motto: 'Dare Greatly.',
    threshold_line: 'Speak thy name and testament.',
    sections: [{ sort_order: 1, body: 'A made-up testament.', motto: 'Dare Greatly.' }],
    societies: [],
    starting_area: null,
  };
  const orgs: Schemas['OrganizationShopWindow'][] = [
    {
      id: 2,
      name: 'House Example',
      description: '',
      words: 'Still here',
      colors: '',
      sigil_description: 'a lamp',
      org_type_name: 'Noble house',
      society_name: 'The Peerage',
      family_id: null,
    },
  ];
  await answers(page, {
    '/api/realms/umbros/': realm,
    '/api/realms/umbros/organizations/': orgs,
    '/api/realms/umbros/notables/': { renown: [], legend: [] },
    '/api/roster/entries/': pageOf([]),
  });
  await page.goto('/realms/umbros');
  await expect(page.getByText('a lamp')).toBeVisible();
  await expect(page.getByText('Realm', { exact: true })).toHaveCount(0);
  await picture(page, info, '01-realm');
});

test("02 a house's dossier", async ({ page }, info) => {
  const dossier: Schemas['OrgDossier'] = {
    name: 'House Example',
    org_type_name: 'Noble house',
    family_name: 'Example',
    band_name: 'Rising',
    headline: 'A made-up house.',
    trend: 'rising',
    perceived_total: 140,
    prestige_rank: 12,
    realm_rank: 3,
    realm_cohort_size: 9,
    pacts: [],
    betrothals: [],
    open_crises: [],
    recent_shifts: [],
    consorts: [],
  };
  await mockRestRoutes(page);
  await page.route('**/api/societies/organizations/7/dossier/', (route) =>
    route.fulfill({ json: dossier })
  );
  await page.goto('/orgs/7/dossier');
  await expect(page.getByText('prestige rank 12')).toBeVisible();
  await picture(page, info, '02-dossier');
});

test("03 the Almanach's front page", async ({ page }, info) => {
  await mockRestRoutes(page, { staff: true });
  const front = {
    noble: [{ kind: 'realm', id: 1, name: 'Inferna', titles: 6, held: 3, unclaimed: 2 }],
    crime: [{ kind: 'city', id: 7, name: 'Arx', families: 1, gangs: 2, crew_slots: 3 }],
    commoner: [{ kind: 'family', id: 4, name: 'Teale', sub: 'commoner', on_record: 9, appable: 2 }],
  };
  await page.route('**/api/almanach/front/**', (route) => route.fulfill({ json: front }));
  await page.route('**/api/almanach/realms/**', (route) => route.fulfill({ json: pageOf([]) }));
  await page.goto('/staff/almanach');
  await expect(page.getByText('6 titles', { exact: true })).toBeVisible();
  await expect(page.getByText('9 on record', { exact: true })).toBeVisible();
  await picture(page, info, '03-almanach-front');
});
