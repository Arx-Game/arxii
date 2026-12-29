import { expect, test } from '@playwright/test';

import { CHARACTER, mockRestRoutes, NYX, reachReadySession } from '../support/gameHarness';

/** Regression for #6065. Pictures against made-up rows: a duel challenge over the game, and a performed ritual's tag. */
test('a duel challenge is readable, and a performed ritual loses its tag', async ({
  page,
}, info) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await mockRestRoutes(page);
  let performed = false;
  await page.route('**/api/magic/rituals/sessions/?scene=*', (route) =>
    route.fulfill({ json: performed ? [] : [{ id: 2, ritual_name: 'Covenant Formation' }] })
  );
  await page.route('**/api/combat/duel-challenges/**', (route) =>
    route.fulfill({
      json: {
        count: 1,
        next: null,
        previous: null,
        results: route.request().url().includes('role=outgoing')
          ? []
          : [
              {
                id: 4,
                challenger: { id: NYX.persona_id, name: NYX.name },
                challenged: { id: CHARACTER.character_id, name: CHARACTER.name },
                opponent_name: '',
                is_lethal: false,
                status: 'pending',
              },
            ],
      },
    })
  );
  await reachReadySession(page);
  const popup = page.locator('[data-sonner-toast]', {
    has: page.getByTestId('duel-challenge-toast'),
  });
  await expect(popup).toBeVisible();
  await expect(page.getByTestId('ritual-proposed-chip')).toBeVisible();
  await expect(popup).toHaveCSS('opacity', '1');
  await page.screenshot({ path: info.outputPath('01-challenge-and-tag.png') });
  await expect(popup).toHaveCSS('background-color', /^rgb\(/);
  await page.emulateMedia({ colorScheme: 'dark' });
  await expect(page.locator('html')).toHaveClass(/dark/);
  await page.screenshot({ path: info.outputPath('01-challenge-dark.png') });

  performed = true;
  await expect(page.getByTestId('ritual-proposed-chip')).toHaveCount(0, { timeout: 8_000 });
  await page.screenshot({ path: info.outputPath('02-ritual-performed.png') });
});

test('a summons is readable too', async ({ page }, info) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await mockRestRoutes(page);
  await page.route('**/api/gm/summon-offers/', (route) =>
    route.fulfill({
      json: [
        {
          id: 6,
          target_character_id: CHARACTER.character_id,
          gm_display_name: 'Nyx',
          scene_title: '[PLACEHOLDER] The Weir',
        },
      ],
    })
  );
  await reachReadySession(page);
  const popup = page.locator('[data-sonner-toast]', {
    has: page.getByTestId('summon-prompt-toast'),
  });
  await expect(popup).toHaveCSS('opacity', '1');
  await page.screenshot({ path: info.outputPath('03-summons.png') });
  await expect(popup).toHaveCSS('background-color', /^rgb\(/);
});
