import { test, expect, type Page, type Route } from '@playwright/test';
import { TAKEN_IN, mockCg, type Family, type Seats } from './fixtures/cgLineage';
import { CLAIMABLE_TITLES, buildDraft } from './fixtures/definer';
import { CHARTER, REALM, REALM_ID, buildLadderRows } from './fixtures/inferna';

/**
 * Pictures for #6162, on the production bundle with every `/api/**` call answered by
 * fixtures shaped like the serializers.
 *
 * A pick in the Lineage stage is held for the application that made it. Two moments of
 * that rule reach the page as words. A player who comes back after a week away and finds
 * the place taken reads the server's line under the family cards. A player who presses
 * Customize on a land another application took a moment ago reads the server's line on
 * the houses overview (#6163), and stays on it.
 */
const BORN = {
  ...TAKEN_IN,
  id: 192,
  name: 'Born to a house',
  allows_name_family: false,
  parentage: 'known' as const,
  parentage_note: '',
};
const ASHGROVE: Family = {
  id: 4,
  name: 'Ashgrove',
  kind: { id: 2, name: 'Noble', styles_as_house: true },
  influence: 0,
  standing: null,
  description: 'An old house of the river counties.',
  born_particle: 'mar',
  taken_in_particle: 'mal',
  inherited: { facets: [], features: [], liege_name: '' },
  has_open_seat: true,
  available_characters: 1,
  house_description: '',
};
const TAKEN_SEAT_ID = 41;
/** What the seats read answers once another application holds "Maren": one seat left. */
const SEATS: Seats = {
  head_name: 'Orsolya',
  slots: [
    {
      id: 42,
      name: 'Brask',
      name_locked: false,
      description: '',
      age_min: null,
      age_max: null,
      allowed_genders: [],
      family: ASHGROVE.id,
      head_relation: 'nibling',
    },
  ],
  pools: [],
};
const POSITION_CLAIMED = 'That position was already claimed.';
const HOUSE_BEING_DEFINED = 'Another application is defining that house.';

interface Opening {
  /** The draft already sits in the house, on a seat another application now holds. */
  lostSeat?: boolean;
  /** The server refuses the land with this line. */
  landRefusal?: string;
}

async function openLineage(page: Page, opening: Opening): Promise<string[]> {
  await page.setViewportSize({ width: 1280, height: 1500 });
  const draft = await mockCg(page, BORN as typeof TAKEN_IN, {
    families: [ASHGROVE],
    family: opening.lostSeat ? ASHGROVE : undefined,
    seats: { [ASHGROVE.id]: SEATS },
  });
  Object.assign(draft, { selected_area: buildDraft().selected_area, family_path: 'claimed' });
  if (opening.lostSeat) {
    // The pick stays on the draft: the game never clears it, it reports it as lost.
    Object.assign(draft, {
      claimed_kin_slot: TAKEN_SEAT_ID,
      stage_errors: { 3: [POSITION_CLAIMED] },
    });
  }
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
    const request = route.request();
    const path = new URL(request.url()).pathname;
    const body = request.method() === 'PATCH' ? request.postDataJSON() : null;
    if (opening.landRefusal && body && 'claimed_title_id' in body) {
      await route.fulfill({ status: 400, json: { claimed_title_id: [opening.landRefusal] } });
    } else if (answers[path] && request.method() === 'GET') {
      await route.fulfill({ json: answers[path] });
    } else {
      await route.fallback();
    }
  });
  const errors: string[] = [];
  page.on('pageerror', (error) => errors.push(error.message));
  await page.goto('/characters/create');
  return errors;
}

test('a player back from a week away reads that the place was taken', async ({
  page,
}, testInfo) => {
  const errors = await openLineage(page, { lostSeat: true });

  // The seat left to take is offered; the one another application holds is not.
  await expect(page.getByRole('button', { name: /^Brask/ })).toBeVisible();
  await expect(page.getByRole('button', { name: /^Maren/ })).toHaveCount(0);
  await expect(page.getByText(POSITION_CLAIMED).first()).toBeVisible();
  await page.screenshot({
    path: testInfo.outputPath('1-the-place-was-taken.png'),
    fullPage: true,
  });

  expect(errors, errors.join('\n')).toEqual([]);
});

test('a land another application just took is refused on the page', async ({ page }, testInfo) => {
  const errors = await openLineage(page, { landRefusal: HOUSE_BEING_DEFINED });

  await page.getByRole('button', { name: 'Fervor', exact: true }).click();
  const claim = page.getByRole('button', { name: 'Customize' });
  await expect(claim).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('2-before-the-claim.png'), fullPage: true });

  await claim.click();
  await expect(page.getByRole('alert').filter({ hasText: HOUSE_BEING_DEFINED })).toBeVisible();
  // The player stays on the overview: the builder did not open on a land it lost.
  await expect(page.getByRole('button', { name: 'Customize' })).toBeVisible();
  await expect(page.getByLabel('name', { exact: true })).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath('3-the-land-is-refused.png'), fullPage: true });

  expect(errors, errors.join('\n')).toEqual([]);
});
