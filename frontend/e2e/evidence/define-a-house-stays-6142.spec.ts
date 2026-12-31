import { test, expect, type Route } from '@playwright/test';
import { TAKEN_IN, mockCg, type Family, type Seats } from './fixtures/cgLineage';
import { CLAIMABLE_TITLES, buildDraft } from './fixtures/definer';
import { CHARTER, REALM, REALM_ID, buildLadderRows } from './fixtures/inferna';

/**
 * Pictures for #6142, on the production bundle with every `/api/**` call answered by
 * fixtures shaped like the serializers.
 *
 * A noble beginning allows one family path, so the page has no path choice. A click on a
 * house card hid "Define a house" and nothing brought it back. The page now keeps a
 * "Define a house" button under the chosen house, and pressing it returns the panel.
 */
const BORN = {
  ...TAKEN_IN,
  id: 192,
  name: 'Born to a house',
  allows_name_family: false,
  parentage: 'known' as const,
  parentage_note: '',
};
const KATTA: Family = {
  id: 4,
  name: 'Katta',
  kind: { id: 2, name: 'Noble', styles_as_house: true },
  influence: 0,
  standing: null,
  description: 'The imperial house of Umbros, first in the shadow.',
  born_particle: 'mar',
  taken_in_particle: 'mal',
  inherited: { facets: [], features: [], liege_name: '' },
  has_open_seat: true,
};
const KATTA_SEATS: Seats = {
  head_name: 'Alarysa',
  slots: [
    {
      id: 11,
      name: 'Kathryn',
      name_locked: true,
      description: '',
      age_min: null,
      age_max: null,
      allowed_genders: [],
      family: KATTA.id,
      head_relation: 'child',
    },
  ],
  pools: [],
};

test('a house card picked to look at it leaves the way to define a house', async ({
  page,
}, testInfo) => {
  const shot = (name: string) => testInfo.outputPath(name);
  await page.setViewportSize({ width: 1280, height: 1500 });
  const draft = await mockCg(page, BORN as typeof TAKEN_IN, {
    families: [KATTA],
    seats: { [KATTA.id]: KATTA_SEATS },
  });
  Object.assign(draft, { selected_area: buildDraft().selected_area, family_path: 'claimed' });
  const answers: Record<string, unknown> = {
    '/api/character-creation/origin-templates/': [BORN],
    '/api/character-creation/house-titles/': CLAIMABLE_TITLES,
    '/api/almanach/realms/': { count: 1, next: null, previous: null, results: [REALM] },
    [`/api/almanach/realms/${REALM_ID}/ladder/`]: {
      rows: buildLadderRows(false),
      unclaimed_by_tier: REALM.unclaimed_by_tier,
    },
    [`/api/almanach/realms/${REALM_ID}/charter/`]: CHARTER,
  };
  await page.route('**/api/**', async (route: Route) => {
    const answer = answers[new URL(route.request().url()).pathname];
    if (answer && route.request().method() === 'GET') await route.fulfill({ json: answer });
    else await route.fallback();
  });
  const errors: string[] = [];
  page.on('pageerror', (error) => errors.push(error.message));
  await page.goto('/characters/create');

  // One family path: no choice between an established family and a new one.
  await expect(page.getByRole('radio', { name: 'An established family' })).toHaveCount(0);
  const claim = page.getByRole('button', { name: 'Claim Fervor' });
  const back = page.getByRole('button', { name: 'Define a house', exact: true });
  await expect(claim).toBeVisible();
  await expect(back).toHaveCount(0);
  await page.screenshot({ path: shot('1-before-a-card-is-picked.png'), fullPage: true });

  await page.getByText('Katta', { exact: true }).click();
  await expect(page.getByRole('button', { name: /^Kathryn/ })).toBeVisible();
  await expect(claim).toHaveCount(0);
  await expect(back).toBeVisible();
  await back.scrollIntoViewIfNeeded();
  await page.screenshot({ path: shot('2-katta-picked.png'), fullPage: true });

  await back.click();
  await expect(claim).toBeVisible();
  await expect(page.getByRole('button', { name: /^Kathryn/ })).toHaveCount(0);
  await expect(back).toHaveCount(0);
  await page.screenshot({ path: shot('3-define-a-house-is-back.png'), fullPage: true });

  expect(errors, errors.join('\n')).toEqual([]);
});
