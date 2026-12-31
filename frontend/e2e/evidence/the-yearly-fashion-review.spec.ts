import { expect, test } from '@playwright/test';

import type { FashionReview } from '../../src/fashion/types';
import { open } from '../support/sheetHarness';

/**
 * Pictures for #6166: the Fashion Review while outfits are nominated, while votes are written, and
 * after New Year's Day. Made-up rows; what the real server answers is shown in
 * `test_the_fashion_review_journeys.py`.
 */

const row = (id: number, outfit_name: string, nominated_by: string, acclaim_gained = 0) => ({
  id,
  outfit_name,
  nominated_by,
  acclaim_gained,
});

const NOMINATING: FashionReview = {
  year: 1000,
  summary: 'Nominations are open. Voting opens on the First Day of Ending (12/1/1000).',
  nominations_open: true,
  voting_open: false,
  fee: 100,
  is_here: true,
  nominations: [row(1, 'Court Attire', 'Orrin Vael')],
  outfits_to_nominate: [
    { id: 4, name: 'Funeral Best' },
    { id: 5, name: 'Riding Clothes' },
  ],
  own_vote: null,
  last_year: null,
  acclaimed: [],
};

const VOTING: FashionReview = {
  ...NOMINATING,
  summary:
    'Voting is open. The acclaimed outfits are listed on the First Day of Dreaming (1/1/1001).',
  voting_open: true,
  nominations: [row(1, 'Court Attire', 'Orrin Vael'), row(2, 'Funeral Best', 'The Grey Widow')],
  outfits_to_nominate: [],
};

const COUNTED: FashionReview = {
  ...NOMINATING,
  year: 1001,
  summary: 'Nominations open on the First Day of Keeping (11/1/1001).',
  nominations_open: false,
  is_here: false,
  nominations: [],
  outfits_to_nominate: [],
  last_year: 1000,
  acclaimed: [
    row(1, 'Court Attire', 'Orrin Vael', 14),
    row(2, 'Funeral Best', 'The Grey Widow', 3),
  ],
};

test('a year of the Fashion Review', async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1100, height: 760 });
  let review = NOMINATING;
  const sent: { ref: { registry_key: string }; kwargs: object }[] = [];
  await open(page, '/realms', { '/api/items/fashion-review/': NOMINATING });
  await page.route('**/api/items/fashion-review/', (route) => route.fulfill({ json: review }));
  await page.route('**/api/actions/characters/*/dispatch/', (route) => {
    sent.push(route.request().postDataJSON());
    return route.fulfill({ json: { success: true, message: 'Done.' } });
  });
  const picture = (name: string) =>
    page.screenshot({ path: testInfo.outputPath(name), animations: 'disabled' });

  await page.getByRole('button', { name: 'World', exact: true }).click();
  await expect(page.getByRole('link', { name: 'Fashion Review' })).toBeVisible();
  await picture('menu.png');
  await page.getByRole('link', { name: 'Fashion Review' }).click();
  await expect(page).toHaveURL(/\/fashion-review$/);
  await page.mouse.move(5, 500); // The menu closes once the mouse leaves it.
  await expect(page.getByRole('link', { name: 'Fashion Review' })).toHaveCount(0);
  await expect(page.getByText(NOMINATING.summary)).toBeVisible();
  await picture('nominating.png');
  review = VOTING;
  await page.getByRole('button', { name: 'Nominate Funeral Best for 100g' }).click();

  await page.getByRole('radio', { name: 'Funeral Best' }).click();
  await page.getByLabel('Donation in gold').fill('1000');
  await expect(page.getByRole('button', { name: 'Vote for 1,100g' })).toBeEnabled();
  await picture('voting.png');
  review = { ...VOTING, own_vote: { nomination: 2, acclaim: 4 } };
  await page.getByRole('button', { name: 'Vote for 1,100g' }).click();
  await expect(page.getByText('Your vote gives 4 acclaim')).toBeVisible();
  await picture('voted.png');
  expect(sent.map((each) => [each.ref.registry_key, each.kwargs])).toEqual([
    ['nominate_outfit', { outfit_id: 4 }],
    ['vote_fashion_review', { nomination_id: 2, donation: 100000 }],
  ]);

  review = COUNTED;
  await page.reload();
  await expect(page.getByText('+14 acclaim')).toBeVisible();
  await picture('acclaimed.png');
});
