import { expect, test, type Page } from '@playwright/test';
import {
  CHARACTER,
  type Connection,
  executeActionFrames,
  mockRestRoutes,
  NYX,
  reachReadySession,
} from '../support/gameHarness';

/**
 * Review evidence for #5778. Tehom is the character being played and Nyx is in the room.
 * Who else reads an answer is the server's to decide: see
 * `src/integration_tests/test_replies_and_scene_controls_journeys.py`.
 */

const SENT_AT = '2026-12-24T11:00:00Z';
const NARRATOR = { id: 500, name: 'Narrator', thumbnail_url: '' };

/** A line of the running scene, as the server sends it to Tehom. */
function pushLine(connection: Connection, line: Record<string, unknown>): void {
  connection.route.send(
    JSON.stringify([
      'interaction',
      [],
      {
        persona: { id: NYX.persona_id, name: NYX.name, thumbnail_url: '' },
        timestamp: SENT_AT,
        scene_id: 1,
        place_id: null,
        place_name: null,
        receiver_persona_ids: [],
        target_persona_ids: [],
        ...line,
      },
    ])
  );
}

function pushWhisper(connection: Connection): void {
  pushLine(connection, {
    id: 903,
    content: 'The key is under the stone.',
    line: 'Nyx whispers, "The key is under the stone."',
    mode: 'whisper',
    receiver_persona_ids: [CHARACTER.active_persona_id],
    target_persona_ids: [CHARACTER.active_persona_id],
    // The whisper answers an earlier one, so it belongs to a thread.
    thread_id: '7f0c9d52-6f5b-4b52-9a57-0c1f7a3f5778',
  });
}

const composer = (page: Page) => page.locator('.play-composer-safe');

test('an answer to a whisper is whispered back, and the banner goes with it', async ({
  page,
}, testInfo) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await mockRestRoutes(page);
  const [connection] = await reachReadySession(page);
  pushWhisper(connection);

  await page.getByRole('button', { name: 'Answer this' }).click();
  await expect(page.getByText(`Whisper \u2192 ${NYX.name}`, { exact: true })).toBeVisible();
  await composer(page).locator('textarea').fill('Which stone.');
  await page.screenshot({ path: testInfo.outputPath('answer-a-whisper.png') });
  await composer(page).locator('textarea').press('Enter');

  await expect
    .poll(() => executeActionFrames(connection, 'whisper'))
    .toEqual([
      expect.objectContaining({
        text: 'Which stone.',
        target_persona_id: NYX.persona_id,
        reply_to: { id: 903, timestamp: SENT_AT },
      }),
    ]);
  const [sent] = executeActionFrames(connection, 'whisper');
  await expect(page.getByTestId('reply-context')).toBeVisible();
  connection.route.send(
    JSON.stringify([
      'action_result',
      [],
      { success: true, message: null, data: null, client_request_id: sent.client_request_id },
    ])
  );
  await expect(page.getByTestId('reply-context')).toHaveCount(0);
  await expect(page.getByText(`Whisper \u2192 ${NYX.name}`, { exact: true })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('after-the-answer.png') });
});

test('a line of a fight is answered to the room', async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await mockRestRoutes(page);
  const [connection] = await reachReadySession(page);
  pushLine(connection, {
    id: 904,
    persona: NARRATOR,
    content: "The blow splits Tehom's shield.",
    line: "The blow splits Tehom's shield.",
    mode: 'outcome',
    target_persona_ids: [CHARACTER.active_persona_id],
  });

  await page.getByRole('button', { name: 'Answer this' }).click();
  await expect(
    page.getByText('Pose \u2192 Evening in the courtyard', { exact: true })
  ).toBeVisible();
  await composer(page).locator('textarea').fill('throws the halves aside.');
  await expect(composer(page).getByRole('button', { name: 'Send' })).toBeEnabled();
  await page.screenshot({ path: testInfo.outputPath('answer-a-fight.png') });
});

test('a GM who does not own the scene can end it from the room panel', async ({
  page,
}, testInfo) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await mockRestRoutes(page);
  const [connection] = await reachReadySession(page);
  await expect(page.getByRole('button', { name: 'End', exact: true })).toHaveCount(0);
  connection.route.send(
    JSON.stringify([
      'scene',
      [],
      {
        action: 'update',
        scene: {
          id: 1,
          name: 'Evening in the courtyard',
          description: '',
          is_owner: false,
          viewer_can_gm: true,
        },
      },
    ])
  );
  await expect(page.getByRole('button', { name: 'End', exact: true })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('end-the-scene.png') });
});
