import { expect, test, type Page, type TestInfo } from '@playwright/test';

import { CHARACTER, mockRestRoutes, reachReadySession } from '../support/gameHarness';
import { BEGINNING, CRADLE, DRAFT_ID, mockCg } from './fixtures/cgLineage';

/**
 * A new player's first evening, on the built site: the button that enters the world, the line
 * a page says when the player is not in it, an item from a GM in an open Items panel, and the
 * note on a character that was sent back. Each on a desktop and on a phone.
 */
const SIZES = [
  { name: 'desktop', width: 1280, height: 800 },
  { name: 'phone', width: 390, height: 844 },
];

async function shot(page: Page, info: TestInfo, name: string) {
  await page.screenshot({ path: info.outputPath(`${name}.png`), animations: 'disabled' });
}

const empty = { count: 0, next: null, previous: null, results: [] };

for (const size of SIZES) {
  test.describe(size.name, () => {
    test.use({ viewport: { width: size.width, height: size.height } });

    test('a button enters the world as the only character', async ({ page }, info) => {
      await mockRestRoutes(page);
      // Nothing chosen yet: the page a player reaches with no character in the world.
      await page.route('**/api/user/', (route) =>
        route.fulfill({
          json: {
            id: 1,
            username: 'test-player',
            display_name: 'Test player',
            email: '',
            email_verified: true,
            last_login: null,
            can_create_characters: false,
            is_staff: false,
            is_gm: false,
            available_characters: [],
            pending_applications: [],
            selected_entry_id: null,
            selected_entry: null,
          },
        })
      );
      let connections = 0;
      await page.routeWebSocket('**', () => {
        connections += 1;
      });
      await page.goto('/game');
      const enter = page.getByRole('button', { name: `Enter the world as ${CHARACTER.name}` });
      await expect(enter).toBeVisible();
      await shot(page, info, `enter-${size.name}`);
      await enter.click();
      await expect.poll(() => connections).toBe(1);
      await expect(enter).toBeHidden();
    });

    test('Wear after a reload says to enter the world first', async ({ page }, info) => {
      await mockRestRoutes(page);
      await page.route('**/api/items/outfits/**', (route) =>
        route.fulfill({
          json: {
            ...empty,
            count: 1,
            results: [
              {
                id: 1,
                name: 'Travel clothes',
                description: '',
                character_sheet: CHARACTER.character_id,
                wardrobe: 2,
                slots: [],
              },
            ],
          },
        })
      );
      await page.route('**/api/items/inventory/**', (route) => route.fulfill({ json: empty }));
      await page.route('**/api/items/equipped-items/**', (route) => route.fulfill({ json: empty }));
      await page.goto('/wardrobe');
      await page.getByRole('button', { name: 'Wear', exact: true }).click();
      await expect(page.getByText('You must enter the world first.')).toBeVisible();
      await shot(page, info, `wear-${size.name}`);
    });

    test('an open Items panel shows what a GM gave', async ({ page }, info) => {
      let items: object[] = [];
      await mockRestRoutes(page);
      await page.route('**/api/items/inventory/**', (route) =>
        route.fulfill({ json: { ...empty, count: items.length, results: items } })
      );
      await page.route('**/api/items/equipped-items/**', (route) => route.fulfill({ json: empty }));
      // The harness signs in on a wide window.
      await page.setViewportSize({ width: 1280, height: 800 });
      const [connection] = await reachReadySession(page, { scene: false });
      await page.setViewportSize({ width: size.width, height: size.height });
      // On a phone the sidebar is a pane of its own.
      if (size.name === 'phone')
        await page.getByRole('button', { name: 'Sidebar', exact: true }).click();
      await page.getByRole('button', { name: 'Items', exact: true }).click();
      await expect(page.getByText("You aren't carrying anything.")).toBeVisible();

      items = [
        {
          id: 5,
          display_name: 'Silver Ring',
          display_image_url: null,
          game_object_id: 50,
          quality_tier: null,
          quantity: 1,
          charges: 0,
          is_open: false,
          template: { id: 1, name: 'Silver Ring', is_container: false },
        },
      ];
      connection.route.send(
        JSON.stringify(['text', ['You have a new item: Silver Ring.'], { type: 'item' }])
      );
      await expect(
        page.getByText('Silver Ring', { exact: true }).filter({ visible: true })
      ).toBeVisible();
      await expect(page.getByText("You aren't carrying anything.")).toBeHidden();
      await shot(page, info, `items-${size.name}`);
      if (size.name === 'phone') {
        await page.getByRole('button', { name: 'Story', exact: true }).click();
        await expect(page.getByText('You have a new item: Silver Ring.')).toBeVisible();
        await shot(page, info, 'item-line-phone');
      }
    });

    test('the staff note comes first on a character that was sent back', async ({ page }, info) => {
      await mockCg(page, CRADLE);
      await page.route(`**/api/character-creation/drafts/${DRAFT_ID}/application/`, (route) =>
        route.fulfill({
          json: {
            id: 1,
            status: 'revisions_requested',
            submission_notes: '',
            expires_at: null,
            comments: [
              {
                id: 1,
                author: 99,
                author_name: 'Keeper',
                text: `Please say more about your ${BEGINNING.name} childhood.`,
                comment_type: 'message',
                created_at: '2026-12-27T17:00:00Z',
              },
            ],
          },
        })
      );
      await page.goto('/characters/create');
      const note = page.getByRole('region', { name: 'Staff note' });
      await expect(note).toBeInViewport();
      const heading = page.locator('.interview h1').first();
      await expect(heading).toBeVisible();
      expect((await note.boundingBox())!.y).toBeLessThan((await heading.boundingBox())!.y);
      await shot(page, info, `sent-back-${size.name}`);
    });
  });
}
