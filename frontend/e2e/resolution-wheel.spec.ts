import { test, expect } from '@playwright/test';
import { mockRestRoutes, reachReadySession, type Connection } from './support/gameHarness';

/**
 * #3807 evidence — live outcome delivery (the amber "This happened to you"
 * involvement mark on a resolved social check) and the resolution wheel (the
 * `roulette_result` modal, the two-level check wheel). Fixture-backed against the mocked `/game`
 * WebSocket, the same harness `narrative-play-delivery.spec.ts` and
 * `pushForeignPose`'s own callers already use — not a live-backend
 * integration test.
 */

/** Pushes a raw `interaction` frame with an explicit mode/target list — the
 * shape `pushForeignPose` already sends, but that helper only varies
 * id/content/sceneId, not `mode`/`target_persona_ids`, which this evidence
 * needs to vary directly. */
function pushActionRow(
  connection: Connection,
  overrides: { id: number; content: string; targetPersonaIds: number[]; sceneId?: number }
): void {
  connection.route.send(
    JSON.stringify([
      'interaction',
      [],
      {
        id: overrides.id,
        persona: { id: 99, name: 'Nyx', thumbnail_url: '' },
        content: overrides.content,
        mode: 'action',
        timestamp: new Date().toISOString(),
        scene_id: overrides.sceneId ?? 1,
        place_id: null,
        place_name: null,
        receiver_persona_ids: [],
        target_persona_ids: overrides.targetPersonaIds,
      },
    ])
  );
}

/**
 * The result card's entrance is its own fade-in animation, so a plain "is it visible" check
 * can pass while the wrapper is still mid-fade. This polls the wrapper's own computed
 * opacity instead of guessing a fixed sleep.
 */
async function waitForResultCardSettled(result: import('@playwright/test').Locator) {
  await expect
    .poll(
      () =>
        result.evaluate((el) => {
          const wrapper = el.parentElement;
          return wrapper ? Number(getComputedStyle(wrapper).opacity) : 0;
        }),
      { timeout: 3_000 }
    )
    .toBeGreaterThan(0.95);
}

/**
 * The dialog itself (overlay + content) runs its own Radix animate-in
 * (`data-[state=open]:fade-in-0 zoom-in-95`, 200ms). A screenshot taken the
 * instant `getByRole('dialog')` resolves visible can land mid-fade, showing
 * the page underneath through a still-transparent overlay/content — that
 * looks like a stacking defect but is really a timing race. Poll both
 * `data-state` and computed opacity before trusting any capture of it.
 */
async function waitForDialogFullyOpen(dialog: import('@playwright/test').Locator) {
  await expect(dialog).toHaveAttribute('data-state', 'open');
  await expect
    .poll(() => dialog.evaluate((el) => Number(getComputedStyle(el).opacity)), {
      timeout: 3_000,
    })
    .toBeGreaterThan(0.99);
}

interface WheelOutcome {
  label: string | null;
  hidden?: boolean;
  weight: number;
}

interface WheelLevel {
  success_level: number;
  name: string;
  weight: number;
  can_kill?: boolean;
  outcomes: WheelOutcome[];
}

interface WheelFrame {
  title: string;
  levels: WheelLevel[];
  landed_level: number;
  landed_outcome_index: number | null;
  revealed_label?: string | null;
  discovery?: { name: string; found_by: string } | null;
}

/** Whole percents of the weights; the fixtures below are chosen so they add to 100. */
function percentOf(weight: number, weights: number[]): number {
  return Math.round((weight / weights.reduce((sum, w) => sum + w, 0)) * 100);
}

function pushRoulette(connection: Connection, frame: WheelFrame): void {
  const levelWeights = frame.levels.map((level) => level.weight);
  connection.route.send(
    JSON.stringify([
      'roulette_result',
      [],
      {
        title: frame.title,
        roller_name: '<Mara>',
        roller_persona_id: 7,
        check_name: '<Control>',
        difficulty_word: 'Daunting',
        rank_gap: -3,
        levels: frame.levels.map((level) => ({
          ...level,
          percent: percentOf(level.weight, levelWeights),
          can_kill: Boolean(level.can_kill),
          outcomes: level.outcomes.map((o) => ({
            label: o.label,
            hidden: Boolean(o.hidden),
            can_kill: false,
            weight: o.weight,
            percent: percentOf(
              o.weight,
              level.outcomes.map((other) => other.weight)
            ),
          })),
        })),
        landed_level: frame.landed_level,
        landed_outcome_index: frame.landed_outcome_index,
        revealed_label: frame.revealed_label ?? null,
        discovery: frame.discovery ?? null,
      },
    ])
  );
}

const THREE_OUTCOME_FRAME: WheelFrame = {
  title: '<A cast gone wrong>',
  levels: [
    {
      success_level: 1,
      name: 'Success',
      weight: 220,
      outcomes: [{ label: '<The cast holds>', weight: 1000 }],
    },
    {
      success_level: 0,
      name: 'Partial Success',
      weight: 330,
      outcomes: [{ label: '<The cast lands weak>', weight: 1000 }],
    },
    {
      success_level: -1,
      name: 'Failure',
      weight: 430,
      outcomes: [
        { label: '<Knocked down>', weight: 500 },
        { label: '<Burned>', weight: 350 },
        { label: null, hidden: true, weight: 150 },
      ],
    },
    {
      success_level: -2,
      name: 'Critical Failure',
      weight: 20,
      can_kill: true,
      outcomes: [{ label: '<Unmade>', weight: 1000 }],
    },
  ],
  landed_level: -1,
  landed_outcome_index: 2,
  revealed_label: '<Glass in the blood>',
  discovery: { name: '<Glass in the blood>', found_by: '<Mara>' },
};

test.describe('#3807 outcome delivery + resolution wheel — fixture-backed evidence', () => {
  test('a resolved outcome arrives live and marks the involved viewer', async ({ page }) => {
    await mockRestRoutes(page);
    const connections = await reachReadySession(page);

    pushActionRow(connections[0], {
      id: 910,
      content: 'Nyx attempts to persuade Tehom: Partial Success',
      targetPersonaIds: [7],
    });

    const markedRow = page.getByTestId('involvement-mark-910');
    await expect(markedRow).toBeVisible();
    await expect(markedRow).toContainText('This happened to you');
    await expect(markedRow).toContainText('Nyx attempts to persuade Tehom: Partial Success');
    // The flag is the one element this screen exists to show — assert it
    // reads, not just that the row contains its text.
    await expect(markedRow.getByText('This happened to you')).toBeVisible();

    pushActionRow(connections[0], {
      id: 911,
      content: 'Nyx attempts to persuade the guard: Success',
      targetPersonaIds: [],
    });

    const unmarkedRow = page.getByText('Nyx attempts to persuade the guard: Success');
    await expect(unmarkedRow).toBeVisible();
    await expect(page.getByTestId('involvement-mark-911')).toHaveCount(0);

    // A plain full-page capture can land scrolled so the marked row's own
    // top edge (and the amber flag on it) sits above the fold — scroll it
    // into view first so both rows, and the flag, are actually in frame.
    await markedRow.scrollIntoViewIfNeeded();
    await expect(markedRow.getByText('This happened to you')).toBeInViewport();

    await page.screenshot({
      path: '../docs/reviews/3807-shots/build-screen1-reader.png',
      fullPage: true,
    });
  });

  test('the wheel names every outcome, spins twice and turns the hidden one over', async ({
    page,
  }) => {
    test.setTimeout(60_000);
    await mockRestRoutes(page);
    const connections = await reachReadySession(page);

    pushRoulette(connections[0], THREE_OUTCOME_FRAME);

    const dialog = page.getByRole('dialog');
    await expect(dialog).toBeVisible();
    await expect(dialog.getByRole('heading', { name: '<Mara> <A cast gone wrong>' })).toBeVisible();
    await expect(dialog.getByTestId('difficulty-word')).toContainText('Daunting');

    const rows = dialog.getByTestId('wheel-level-row');
    await expect(rows).toHaveCount(4);
    const rowText = await rows.allTextContents();
    expect(rowText[0]).toContain('Success');
    expect(rowText[0]).toContain('22%');
    expect(rowText[1]).toContain('Partial Success');
    expect(rowText[1]).toContain('33%');
    expect(rowText[2]).toContain('Failure');
    expect(rowText[2]).toContain('43%');
    expect(rowText[2]).toContain('<Knocked down>');
    expect(rowText[2]).toContain('?');
    expect(rowText[3]).toContain('Critical Failure');
    expect(rowText[3]).toContain('Can kill');
    expect(rowText[3]).toContain('2%');
    await expect(dialog.getByText('<Glass in the blood>')).toHaveCount(0);

    // Mid-spin capture, before the upper wheel has landed.
    await expect(dialog.getByTestId('check-wheel-level-disc')).toBeVisible();
    await page.screenshot({
      path: '../docs/reviews/3807-shots/build-screen2-spinning.png',
      fullPage: true,
    });

    // Failure has three outcomes, so the lower wheel follows the upper one.
    await expect(dialog.getByTestId('check-wheel-outcome-disc')).toBeVisible({ timeout: 9_000 });
    await expect(dialog.getByTestId('wheel-outcome-row')).toHaveCount(3);

    const result = dialog.getByTestId('check-wheel-result');
    await expect(result).toBeVisible({ timeout: 9_000 });
    await expect(result).toContainText('Failure');
    await expect(result).toContainText('<Glass in the blood>');
    await expect(dialog.getByTestId('check-wheel-discovery')).toContainText(
      'Discovery <Glass in the blood>'
    );
    await expect(dialog.getByText('First found by <Mara>')).toBeVisible();
    await waitForResultCardSettled(result);

    await page.screenshot({
      path: '../docs/reviews/3807-shots/build-screen2-landed.png',
      fullPage: true,
    });
  });

  test('the wheel ends after one spin when the landed level has one outcome', async ({ page }) => {
    test.setTimeout(60_000);
    await mockRestRoutes(page);
    const connections = await reachReadySession(page);

    pushRoulette(connections[0], {
      ...THREE_OUTCOME_FRAME,
      title: '<Bleeding out>',
      landed_level: 1,
      landed_outcome_index: 0,
      revealed_label: null,
      discovery: null,
    });

    const dialog = page.getByRole('dialog');
    await expect(dialog).toBeVisible();

    const result = dialog.getByTestId('check-wheel-result');
    await expect(result).toBeVisible({ timeout: 9_000 });
    await expect(result).toContainText('Success');
    await expect(result).toContainText('<The cast holds>');
    await expect(dialog.getByTestId('check-wheel-outcome-disc')).toHaveCount(0);
    await waitForResultCardSettled(result);

    await page.screenshot({
      path: '../docs/reviews/3807-shots/build-screen3-two-outcomes.png',
      fullPage: true,
    });
  });

  test('the wheel modal fits a 400px-wide phone viewport with no horizontal scroll', async ({
    page,
  }) => {
    test.setTimeout(60_000);
    // Reach the ready session at the harness's normal viewport first — the
    // top bar's "Entering world"/"In world" status text `reachReadySession`
    // asserts on is `hidden sm:inline` (GameTopBar), i.e. genuinely hidden by
    // responsive CSS below the `sm` breakpoint, not a defect this evidence is
    // about. Shrink to the phone width only afterward, for the wheel itself.
    await mockRestRoutes(page);
    const connections = await reachReadySession(page);
    await page.setViewportSize({ width: 400, height: 800 });

    pushRoulette(connections[0], THREE_OUTCOME_FRAME);

    const dialog = page.getByRole('dialog');
    await expect(dialog).toBeVisible();
    // #3807 review finding: a capture taken the instant the dialog becomes
    // visible can land mid Radix animate-in, with the composer and reader
    // showing through a still-transparent overlay/content — wait for the
    // dialog's own entrance to finish before trusting anything about what's
    // drawn on top of it.
    await waitForDialogFullyOpen(dialog);

    // And wait for the wheel to actually land, same as the desktop captures,
    // so the mobile shot shows the settled result card, not a mid-spin disc.
    const result = dialog.getByTestId('check-wheel-result');
    await expect(result).toBeVisible({ timeout: 20_000 });
    await expect(result).toContainText('Failure');
    await waitForResultCardSettled(result);

    const hasNoHorizontalScroll = await page.evaluate(
      () => document.documentElement.scrollWidth <= document.documentElement.clientWidth
    );
    expect(hasNoHorizontalScroll).toBe(true);

    // Permanent stacking assertion (#3807 finding 2): with the dialog open,
    // the point at the composer's Send button must resolve to something
    // inside the dialog, never the composer itself — the dialog's overlay
    // (or content) has to be genuinely on top, not just drawn to look that
    // way. This is the direct check for a real z-index defect, as opposed to
    // the animate-in timing race `waitForDialogFullyOpen` guards against.
    // A plain attribute selector, not `getByRole('button', { name: 'Send' })`
    // — the role query intermittently resolved to zero elements here even
    // though the button was present and unambiguous in the DOM.
    const sendButton = page.locator('button[aria-label="Send"]');
    await expect(sendButton).toHaveCount(1);
    const sendBox = await sendButton.evaluate((el) => el.getBoundingClientRect());
    const topElementIsInDialog = await page.evaluate(
      ({ x, y }) => {
        const el = document.elementFromPoint(x, y);
        const dialogEl = document.querySelector('[role="dialog"]');
        return Boolean(el && dialogEl && dialogEl.contains(el));
      },
      { x: sendBox.x + sendBox.width / 2, y: sendBox.y + sendBox.height / 2 }
    );
    expect(topElementIsInDialog).toBe(true);

    await page.screenshot({
      path: '../docs/reviews/3807-shots/build-mobile-400.png',
      fullPage: true,
    });
  });

  test('the landed wheel renders in dark theme (system color-scheme)', async ({ page }) => {
    test.setTimeout(60_000);
    // Dark mode is next-themes with attribute="class", defaultTheme="system",
    // enableSystem (frontend/src/main.tsx) — it reads matchMedia at mount, so
    // emulating the OS color scheme before navigation is the real mechanism,
    // not a hand-added `dark` class.
    await page.emulateMedia({ colorScheme: 'dark' });
    await mockRestRoutes(page);
    const connections = await reachReadySession(page);
    await expect(page.locator('html')).toHaveClass(/dark/);

    pushRoulette(connections[0], THREE_OUTCOME_FRAME);

    const dialog = page.getByRole('dialog');
    await expect(dialog).toBeVisible();
    const result = dialog.getByTestId('check-wheel-result');
    await expect(result).toBeVisible({ timeout: 20_000 });
    await expect(result).toContainText('Failure');
    await waitForResultCardSettled(result);

    await page.screenshot({
      path: '../docs/reviews/3807-shots/build-screen2-landed-dark.png',
      fullPage: true,
    });
  });
});
