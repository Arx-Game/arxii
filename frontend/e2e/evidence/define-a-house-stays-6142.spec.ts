import { test, expect, type Page, type Route } from '@playwright/test';
import { TAKEN_IN, mockCg, type Family, type Seats } from './fixtures/cgLineage';
import { CLAIMABLE_TITLES, buildDraft } from './fixtures/definer';
import { CHARTER, REALM, REALM_ID, buildLadderRows } from './fixtures/inferna';

/**
 * Pictures for #6142, on the production bundle with every `/api/**` call answered by
 * fixtures shaped like the serializers.
 *
 * A noble beginning allows one family path, so the page has no path choice. A click on a
 * house card hid "Define a house" and nothing brought it back. The page now keeps a
 * way back under the chosen house: since #6163 it reads "Pick a Family" and returns the
 * houses overview, where a land can be customized. A beginning that cannot define a house
 * gets no button, and a player who has filed a house reads that house's name on it.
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
  available_characters: 1,
  house_description: '',
};
/** A family that is no house: a beginning that claims only its kind cannot define one. */
const MARLOW: Family = {
  ...KATTA,
  id: 6,
  name: 'Marlow',
  kind: { id: 3, name: 'Commoner', styles_as_house: false },
  description: 'Chandlers of the lower docks.',
  born_particle: '',
  taken_in_particle: '',
};
const seats = (family: Family, name: string): Seats => ({
  head_name: 'Alarysa',
  slots: [
    {
      id: family.id * 10 + 1,
      name,
      name_locked: true,
      description: '',
      age_min: null,
      age_max: null,
      allowed_genders: [],
      family: family.id,
      head_relation: 'child',
    },
  ],
  pools: [],
});

interface Opening {
  upbringing: typeof BORN;
  families: Family[];
  /** The family the draft has already picked. */
  family?: Family;
  /** The house the player has filed, as the house-claim endpoint answers. */
  claim?: { house_name: string; status: string; review_note: string };
}

/** Lineage on a draft whose beginning allows an established family only. */
async function openLineage(page: Page, opening: Opening): Promise<string[]> {
  await page.setViewportSize({ width: 1280, height: 1500 });
  const draft = await mockCg(page, opening.upbringing as typeof TAKEN_IN, {
    families: opening.families,
    family: opening.family,
    seats: { [KATTA.id]: seats(KATTA, 'Kathryn'), [MARLOW.id]: seats(MARLOW, 'Tobren') },
  });
  Object.assign(draft, { selected_area: buildDraft().selected_area, family_path: 'claimed' });
  const answers: Record<string, unknown> = {
    '/api/character-creation/origin-templates/': [opening.upbringing],
    '/api/character-creation/house-titles/': CLAIMABLE_TITLES,
    '/api/almanach/realms/': { count: 1, next: null, previous: null, results: [REALM] },
    [`/api/almanach/realms/${REALM_ID}/ladder/`]: {
      rows: buildLadderRows(false),
      unclaimed_by_tier: REALM.unclaimed_by_tier,
    },
    [`/api/almanach/realms/${REALM_ID}/charter/`]: CHARTER,
  };
  if (opening.claim) {
    answers[`/api/character-creation/drafts/${draft.id}/house-claim/`] = opening.claim;
  }
  await page.route('**/api/**', async (route: Route) => {
    const answer = answers[new URL(route.request().url()).pathname];
    if (answer && route.request().method() === 'GET') await route.fulfill({ json: answer });
    else await route.fallback();
  });
  const errors: string[] = [];
  page.on('pageerror', (error) => errors.push(error.message));
  await page.goto('/characters/create');
  return errors;
}

const defineButton = (page: Page) =>
  page.getByRole('button', { name: 'Pick a Family', exact: true });

test('a house joined to look at it leaves the way back to the houses', async ({
  page,
}, testInfo) => {
  const errors = await openLineage(page, { upbringing: BORN, families: [KATTA] });

  // One family path: no choice between an established family and a new one.
  await expect(page.getByRole('radio', { name: 'An established family' })).toHaveCount(0);
  // Fervor's card on the overview, where Customize takes a land (#6163).
  const land = page.getByRole('button', { name: 'Fervor', exact: true });
  const join = page.getByRole('button', { name: 'Join House Katta' });
  await expect(land).toBeVisible();
  await expect(defineButton(page)).toHaveCount(0);
  await page.screenshot({
    path: testInfo.outputPath('1-before-a-card-is-picked.png'),
    fullPage: true,
  });

  await join.click();
  await expect(page.getByRole('button', { name: /^Kathryn/ })).toBeVisible();
  await expect(land).toHaveCount(0);
  await expect(defineButton(page)).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('2-katta-picked.png'), fullPage: true });

  await defineButton(page).click();
  await expect(land).toBeVisible();
  await expect(page.getByRole('button', { name: /^Kathryn/ })).toHaveCount(0);
  await expect(defineButton(page)).toHaveCount(0);
  await page.screenshot({
    path: testInfo.outputPath('3-define-a-house-is-back.png'),
    fullPage: true,
  });

  expect(errors, errors.join('\n')).toEqual([]);
});

test('a beginning that cannot define a house gets no button', async ({ page }, testInfo) => {
  const errors = await openLineage(page, {
    upbringing: { ...BORN, id: 193, claimable_kind_ids: [MARLOW.kind.id] },
    families: [MARLOW],
  });

  // No house to claim and none to define: the family list alone.
  await expect(page.getByRole('combobox')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Fervor', exact: true })).toHaveCount(0);
  await page.getByRole('combobox').click();
  await page.getByRole('option', { name: 'Marlow' }).click();
  await expect(page.getByRole('button', { name: /^Tobren/ })).toBeVisible();
  await expect(defineButton(page)).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath('4-no-house-to-define.png'), fullPage: true });

  expect(errors, errors.join('\n')).toEqual([]);
});

test('a player who filed a house reads its name on the button', async ({ page }, testInfo) => {
  const errors = await openLineage(page, {
    upbringing: BORN,
    families: [KATTA],
    family: KATTA,
    claim: { house_name: 'Thornwood', status: 'pending', review_note: '' },
  });

  const thornwood = page.getByRole('button', { name: 'House Thornwood', exact: true });
  await expect(page.getByRole('button', { name: /^Kathryn/ })).toBeVisible();
  await expect(thornwood).toBeVisible();
  await expect(defineButton(page)).toHaveCount(0);
  await page.screenshot({
    path: testInfo.outputPath('5-a-filed-house-by-name.png'),
    fullPage: true,
  });

  await thornwood.click();
  await expect(page.getByRole('button', { name: /^Kathryn/ })).toHaveCount(0);
  await expect(thornwood).toHaveCount(0);
  await expect(page.getByText('Thornwood').first()).toBeVisible();
  await page.screenshot({
    path: testInfo.outputPath('6-back-at-the-filed-house.png'),
    fullPage: true,
  });

  expect(errors, errors.join('\n')).toEqual([]);
});
