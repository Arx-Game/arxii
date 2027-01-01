import { expect, test } from '@playwright/test';

import { mockRestRoutes, pushForeignPose, reachReadySession } from './support/gameHarness';

// Regression for #6211. Sending a pose took the focus from the writing box, so the next
// one was typed into nothing, and a single pose gave the feed a sideways scrollbar.
test(
  'two poses can be written without touching the mouse',
  { tag: '@regression' },
  async ({ page }) => {
    await mockRestRoutes(page);
    await page.addInitScript(() =>
      localStorage.setItem(
        'arx:play-preferences:v2:account:1',
        JSON.stringify({ readerMode: 'chronological' })
      )
    );
    const posed: string[] = [];
    await page.route('**/api/interactions/submit-pose/', async (route) => {
      posed.push((route.request().postDataJSON() as { content: string }).content);
      await new Promise((resolve) => setTimeout(resolve, 200));
      await route.fulfill({ status: 201, contentType: 'application/json', body: '{"id": 501}' });
    });
    const [connection] = await reachReadySession(page);
    pushForeignPose(connection, { id: 901, content: 'Lorem ipsum.' });

    await page.getByRole('textbox').click();
    for (const line of ['Lorem one.', 'Lorem two.']) {
      await page.keyboard.type(line);
      await page.keyboard.press('Enter');
      await expect(page.getByRole('textbox')).toHaveValue('');
    }
    expect(posed).toEqual(['Lorem one.', 'Lorem two.']);

    const feed = page.getByTestId('chrono-scroll-container');
    await expect(feed.getByTestId('pose-unit').first()).toBeVisible();
    expect(await feed.evaluate((box) => box.scrollWidth - box.clientWidth)).toBe(0);
  }
);

// Regression for #6211. The notice stood above every line of the session, out of sight.
test(
  'the end of a scene is told where the player is reading',
  { tag: '@regression' },
  async ({ page }) => {
    await mockRestRoutes(page);
    const [connection] = await reachReadySession(page);
    for (let i = 0; i < 30; i += 1) {
      connection.route.send(JSON.stringify(['text', [`Lorem line ${i}.`], {}]));
    }
    await expect(page.getByText('Lorem line 29.')).toBeVisible();
    const scene = { id: 1, viewer_has_log: true };
    connection.route.send(JSON.stringify(['scene', [], { action: 'end', scene }]));
    await expect(page.getByRole('link', { name: 'Scene log' })).toBeInViewport();
  }
);

// Regression for #6211. With Stories open, the way back kept the name of the room left behind.
test('the way back to the room names the room', { tag: '@regression' }, async ({ page }) => {
  await mockRestRoutes(page);
  const [connection] = await reachReadySession(page, { scene: false });
  await page.getByRole('button', { name: 'Stories', exact: true }).click();
  const room = { dbref: '#3', name: 'Old mill', description: '' };
  const here = { room, characters: [], npc_givers: [], objects: [], exits: [], scene: null };
  connection.route.send(JSON.stringify(['room_state', [], here]));
  await expect(page.getByTitle('Old mill')).toBeVisible();
  await expect(page.getByTitle('Quiet courtyard')).toHaveCount(0);
});
