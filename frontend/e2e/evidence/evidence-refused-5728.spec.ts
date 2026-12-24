import { expect, test } from '@playwright/test';
import { mockRestRoutes, NYX, reachReadySession } from '../support/gameHarness';

/**
 * #5728 evidence: what the wanted board shows a player whose second real submission in a case
 * is refused, in a real Chromium on the production build.
 *
 * FIXTURE-BACKED: REST and the game WebSocket are answered here with prepared data. The refusal
 * is the server's own answer (a 400 with this `detail`), which
 * `src/integration_tests/test_trial_evidence_journeys.py` reads from the real API. This spec
 * shows only what the page does with it.
 */

const AREA_ID = 12;
const CASE_ID = 41;
const HELD = 'Ysmay';
const ACCEPTED = 'Your submission reaches the magistrates.';
const REFUSED = 'You have already submitted evidence in this case.';

test('a refused second submission is explained on the wanted board', async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await mockRestRoutes(page);
  await page.route('**/api/justice/wanted/**', (route) =>
    route.fulfill({
      json: {
        wanted: [],
        held: [{ case_id: CASE_ID, persona_name: HELD }],
        viewer_can_pardon: false,
        records: [],
      },
    })
  );
  const submissions: unknown[] = [];
  await page.route('**/api/justice/cases/evidence/', (route) => {
    submissions.push(route.request().postDataJSON());
    return submissions.length === 1
      ? route.fulfill({ status: 201, json: { status: 'awaiting_trial', evidence_total: 10 } })
      : route.fulfill({ status: 400, json: { detail: REFUSED } });
  });

  const [connection] = await reachReadySession(page);
  connection.route.send(
    JSON.stringify([
      'room_state',
      [],
      {
        room: { dbref: '#2', name: 'The Assize Steps', description: 'Broad steps, worn hollow.' },
        characters: [NYX],
        objects: [],
        exits: [],
        scene: null,
        hub: { kind: 'NOTICE_BOARD', name: 'Notice Board', area_id: AREA_ID, items: [] },
      },
    ])
  );

  const board = page.getByTestId('wanted-board');
  const submitEvidence = async () => {
    await board.getByRole('button', { name: 'Help them' }).click();
    await board.getByRole('button', { name: 'Submit evidence' }).click();
  };

  await submitEvidence();
  await expect(board.getByText(ACCEPTED)).toBeVisible();
  await submitEvidence();
  await expect(board.getByText(REFUSED)).toBeVisible();
  await expect(page.getByText(REFUSED)).toHaveCount(1);
  await expect(board.getByText(ACCEPTED)).toHaveCount(0);
  expect(submissions).toEqual([
    { case: CASE_ID, manufactured: false },
    { case: CASE_ID, manufactured: false },
  ]);

  await board.scrollIntoViewIfNeeded();
  await page.screenshot({ path: testInfo.outputPath('1-game-page-after-refusal.png') });
  await board.screenshot({ path: testInfo.outputPath('2-wanted-board-after-refusal.png') });
});
