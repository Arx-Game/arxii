import { expect, test } from '@playwright/test';

import {
  CHARACTER,
  NYX,
  mockRestRoutes,
  pushForeignPose,
  reachReadySession,
} from '../support/gameHarness';

/**
 * Review evidence for #5703: `@` and a full name of two words addresses that person. The room
 * list holds Ser Aldric and a mask; the server is the shared fixture harness.
 */
const ALDRIC = { ...NYX, persona_id: 98, name: 'Ser Aldric' };
const MASK = { ...NYX, persona_id: 97, name: 'a man wearing a Stag Mask' };

test('a pose opening with a full name is sent to that person, and an unknown one is held', async ({
  page,
}, testInfo) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await mockRestRoutes(page);
  const [connection] = await reachReadySession(page, { characters: [NYX, ALDRIC, MASK] });
  const posed: Array<Record<string, unknown>> = [];
  await page.route('**/api/interactions/submit-pose/', async (route) => {
    posed.push(route.request().postDataJSON() as Record<string, unknown>);
    await route.fulfill({ status: 201, json: { id: 500 + posed.length } });
  });
  expect(connection).toBeDefined();
  const composer = page.getByRole('textbox');

  for (const [line, targets] of [
    ['@Ser Aldric nods.', ['Ser Aldric']],
    ['@Ser Aldric, @Nyx raise a glass.', ['Ser Aldric', 'Nyx']],
    ['@Stag Mask stares back.', ['Stag Mask']],
  ] as const) {
    await composer.fill(line);
    await expect(page.getByTestId('line-held')).toHaveCount(0);
    if (posed.length === 0) {
      await page.screenshot({ path: testInfo.outputPath('full-name-typed.png') });
    }
    await composer.press('Enter');
    await expect(composer).toHaveValue('');
    expect(posed.at(-1)).toMatchObject({ content: line, target_names: targets });
  }

  // Someone the room list does not show reads as nobody.
  await composer.fill('@Old Marrow nods.');
  await expect(page.getByTestId('line-held')).toContainText('called Old is here');
  await page.screenshot({ path: testInfo.outputPath('unknown-name-held.png') });
});

test('the person a pose is addressed to sees it marked, and a pose to a mask is not', async ({
  page,
}, testInfo) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await mockRestRoutes(page);
  const [connection] = await reachReadySession(page, { characters: [NYX, MASK] });

  pushForeignPose(connection, {
    id: 910,
    content: 'Nyx raises a glass.',
    targetPersonaIds: [CHARACTER.active_persona_id],
  });
  pushForeignPose(connection, {
    id: 911,
    content: 'Nyx studies the mask.',
    targetPersonaIds: [MASK.persona_id],
  });

  const marked = page.getByTestId('involvement-mark-910');
  await expect(marked).toContainText('This happened to you');
  await expect(marked).toContainText('Nyx raises a glass.');
  await expect(marked.getByRole('button', { name: 'Answer this' })).toBeVisible();
  await expect(page.getByText('Nyx studies the mask.')).toBeVisible();
  await expect(page.getByTestId('involvement-mark-911')).toHaveCount(0);
  await expect(page.getByText('This happened to you')).toHaveCount(1);
  await page.screenshot({ path: testInfo.outputPath('window-of-the-person-addressed.png') });
});
