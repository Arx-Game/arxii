import { test, expect, type Page } from '@playwright/test';
import {
  mockRestRoutes,
  reachReadySession,
  pushForeignPose,
  CHARACTER,
  NYX,
} from './support/gameHarness';

/**
 * #4030 demo-fidelity review, Severe finding: the Look dialog
 * (`frontend/src/game/persona-menu/LookDialog.tsx`, a non-modal Radix
 * `Dialog`) closed itself ~150-200ms after opening, from both the right-click
 * `ContextMenu` and the left-click `DropdownMenu`, independent of network
 * timing. Cause: the closing menu's default behavior returns focus to its
 * trigger, which lands outside the just-opened Dialog; the Dialog's
 * `DismissableLayer` reads that as an outside interaction and dismisses
 * itself right back. jsdom never reproduces this (no async focus timing for
 * the two layers to race on), so `PersonaMenu.test.tsx`/`LookDialog.test.tsx`
 * stayed green through the whole bug — this spec, against a real Chromium in
 * the production build, is the regression guard those suites cannot be.
 *
 * FIXTURE-BACKED: REST is mocked via `page.route()` (both the game-entry
 * surface, via `mockRestRoutes`, and the two persona-menu-specific endpoints
 * this spec adds) and the game WebSocket via `gameHarness`'s
 * `reachReadySession`/`pushForeignPose`, the same pattern every other spec
 * in this directory uses.
 */

const CHARACTER_ID = CHARACTER.character_id;
const NYX_PERSONA_ID = 99; // The persona id gameHarness's pushForeignPose sends Nyx's poses as.

const PERSONA_MENU_FIXTURE = {
  persona_id: NYX_PERSONA_ID,
  is_self: false,
  scene_id: 1,
  viewer_persona_id: 7,
  notice: '',
  items: [{ key: 'look', label: 'Look', group: 'perception', available: true, reason: '' }],
  groups: [{ key: 'perception', empty_state: '' }],
  scene_actions: [],
};

// The real no-scene, look-available, non-self menu shape
// (src/actions/persona_menu.py:73-131, `scene is None` branch) — the demo's
// own Screen-1 (quiet room) -> Screen-2 (Look) walkthrough condition. Copied
// verbatim from that function's item/group order and the exact
// SCENE_EMPTY_STATE text, not guessed.
const QUIET_ROOM_MENU_FIXTURE = {
  persona_id: NYX_PERSONA_ID,
  is_self: false,
  scene_id: null,
  viewer_persona_id: 7,
  notice: '',
  items: [
    { key: 'look', label: 'Look', group: 'perception', available: true, reason: '' },
    {
      key: 'challenge',
      label: 'Challenge to a duel',
      group: 'conflict',
      available: true,
      reason: '',
    },
    { key: 'identify', label: 'Identify', group: 'conflict', available: true, reason: '' },
    { key: 'mute', label: 'Mute', group: 'social', available: true, reason: '' },
    { key: 'block', label: 'Block…', group: 'social', available: true, reason: '' },
  ],
  groups: [
    { key: 'perception', empty_state: '' },
    { key: 'conflict', empty_state: '' },
    {
      key: 'scene',
      empty_state:
        'Scene actions (Treat, Succor, Interpose, techniques) show here once a scene is running.',
    },
    { key: 'social', empty_state: '' },
  ],
  scene_actions: [],
};

const LOOK_RESULT = {
  backend: 'registry',
  deferred: false,
  success: true,
  message: 'A weary traveler, cloak still damp from the rain.',
};

async function mockPersonaMenuRoutes(
  page: Page,
  fixture: typeof PERSONA_MENU_FIXTURE = PERSONA_MENU_FIXTURE
): Promise<void> {
  // Registered AFTER mockRestRoutes's catch-all `**/api/**`, so these two
  // more specific routes take priority (Playwright runs the most recently
  // registered matching route first).
  await page.route(
    `**/api/actions/characters/${CHARACTER_ID}/personas/${NYX_PERSONA_ID}/menu/`,
    async (route) => {
      await route.fulfill({ json: fixture });
    }
  );
  await page.route(`**/api/actions/characters/${CHARACTER_ID}/dispatch/`, async (route) => {
    await route.fulfill({ json: LOOK_RESULT });
  });
}

/**
 * Samples `locator.isVisible()` every 20ms for `totalMs`, asserting it never
 * reads `false` in between. A single before/after check (visible now, wait
 * 1s, visible again) can miss a dialog that opens, closes mid-window, and
 * (for a real look-visibility bug) never comes back -- but for THIS bug, the
 * relevant risk is closing and NOT reopening, so a blind before/after check
 * genuinely can pass right through a real regression if it resamples too
 * coarsely to land inside the closed window. Fine sampling is what actually
 * proved the round-2 self-close (the Radix Presence exit-animation window is
 * ~150-200ms) and is what proves its absence here.
 */
async function assertStaysVisibleThroughout(
  dialog: import('@playwright/test').Locator,
  totalMs = 1000,
  stepMs = 20
): Promise<void> {
  for (let elapsed = 0; elapsed <= totalMs; elapsed += stepMs) {
    expect(await dialog.isVisible(), `dialog closed at t=${elapsed}ms`).toBe(true);
    await dialog.page().waitForTimeout(stepMs);
  }
}

/**
 * A pose from Nyx with the server's rendered sentence (#3858), so the line
 * opens with her name and the name carries the play menu (#4791). Since
 * #4128 a pose line's right button is the sorting menu, so every test here
 * opens the persona menu with a left click on the name.
 */
function pushNyxPose(connection: Parameters<typeof pushForeignPose>[0]): void {
  pushForeignPose(connection, {
    content: 'glances toward the noise, unhurried.',
    line: 'Nyx glances toward the noise, unhurried.',
  });
}

test.describe('PersonaMenu -> Look dialog (#4030)', () => {
  test.beforeEach(async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
  });

  test('the name opens Look; the dialog survives past the old auto-dismiss window, Esc closes it, and dragging moves it', async ({
    page,
  }) => {
    await mockRestRoutes(page);
    await mockPersonaMenuRoutes(page);
    const [connection] = await reachReadySession(page);
    pushNyxPose(connection);

    const pose = page.locator('[data-testid="pose-unit"]').filter({ hasText: NYX.name });
    await expect(pose).toBeVisible();
    const nameButton = pose.getByTestId('pose-actor').getByRole('button', { name: NYX.name });

    await nameButton.click();
    const menu = page.getByRole('menu');
    await expect(menu).toBeVisible();
    await menu.getByRole('menuitem', { name: 'Look', exact: true }).click();

    const dialog = page.getByRole('dialog', { name: NYX.name });
    await expect(dialog).toBeVisible();
    await expect(dialog).toContainText(LOOK_RESULT.message);

    // The bug's own window was ~150-200ms; 1s is the regression guard, not a
    // flaky pad -- proving the dialog is still there well past it.
    await page.waitForTimeout(1000);
    await expect(dialog).toBeVisible();

    // Dragging by the title bar still works with the fix in place.
    const before = await dialog.boundingBox();
    if (!before) throw new Error('Look dialog has no bounding box');
    const handle = page.getByTestId('look-dialog-handle');
    const handleBox = await handle.boundingBox();
    if (!handleBox) throw new Error('Look dialog handle has no bounding box');
    await page.mouse.move(handleBox.x + handleBox.width / 2, handleBox.y + handleBox.height / 2);
    await page.mouse.down();
    await page.mouse.move(handleBox.x + 80, handleBox.y + 40, { steps: 5 });
    await page.mouse.up();
    const after = await dialog.boundingBox();
    if (!after) throw new Error('Look dialog lost its bounding box after dragging');
    expect(after.x).not.toBe(before.x);
    expect(after.y).not.toBe(before.y);

    await page.keyboard.press('Escape');
    await expect(dialog).not.toBeVisible();
  });

  test('the avatar opens the same Look, and the dialog stays open past the old auto-dismiss window', async ({
    page,
  }) => {
    await mockRestRoutes(page);
    await mockPersonaMenuRoutes(page);
    const [connection] = await reachReadySession(page);
    pushNyxPose(connection);

    const pose = page.locator('[data-testid="pose-unit"]').filter({ hasText: NYX.name });
    await expect(pose).toBeVisible();
    const avatarButton = pose.getByTestId('pose-avatar').getByRole('button');

    await avatarButton.click();
    const menu = page.getByRole('menu');
    await expect(menu).toBeVisible();
    await menu.getByRole('menuitem', { name: 'Look', exact: true }).click();

    const dialog = page.getByRole('dialog', { name: NYX.name });
    await expect(dialog).toBeVisible();
    await expect(dialog).toContainText(LOOK_RESULT.message);

    await page.waitForTimeout(1000);
    await expect(dialog).toBeVisible();
  });

  // #4030 demo-fidelity review, round 2: the first fix's regression spec
  // (the two tests above) used a single-group, footer-less menu, which never
  // reproduced the self-close. The demo's own Screen-1 -> Screen-2 walkthrough
  // opens Look from a QUIET-ROOM menu -- no shared scene, so the server's
  // `scene` group carries a non-empty `empty_state` footer line
  // (src/actions/persona_menu.py:126-130) -- and that shape self-closes the
  // dialog 10/10 in the second review pass. These two tests use that exact
  // shape (`QUIET_ROOM_MENU_FIXTURE`, copied verbatim from the server).
  test('the name opens Look from a quiet-room (footer) menu; the dialog stays open', async ({
    page,
  }) => {
    await mockRestRoutes(page);
    await mockPersonaMenuRoutes(page, QUIET_ROOM_MENU_FIXTURE);
    const [connection] = await reachReadySession(page);
    pushNyxPose(connection);

    const pose = page.locator('[data-testid="pose-unit"]').filter({ hasText: NYX.name });
    await expect(pose).toBeVisible();
    const nameButton = pose.getByTestId('pose-actor').getByRole('button', { name: NYX.name });

    await nameButton.click();
    const menu = page.getByRole('menu');
    await expect(menu).toBeVisible();
    await expect(menu.getByText(QUIET_ROOM_MENU_FIXTURE.groups[2].empty_state)).toBeVisible();
    await menu.getByRole('menuitem', { name: 'Look', exact: true }).click();

    const dialog = page.getByRole('dialog', { name: NYX.name });
    await expect(dialog).toBeVisible();
    await assertStaysVisibleThroughout(dialog);
  });

  test('the avatar opens Look from a quiet-room (footer) menu; the dialog stays open', async ({
    page,
  }) => {
    await mockRestRoutes(page);
    await mockPersonaMenuRoutes(page, QUIET_ROOM_MENU_FIXTURE);
    const [connection] = await reachReadySession(page);
    pushNyxPose(connection);

    const pose = page.locator('[data-testid="pose-unit"]').filter({ hasText: NYX.name });
    await expect(pose).toBeVisible();
    const avatarButton = pose.getByTestId('pose-avatar').getByRole('button');

    await avatarButton.click();
    const menu = page.getByRole('menu');
    await expect(menu).toBeVisible();
    await menu.getByRole('menuitem', { name: 'Look', exact: true }).click();

    const dialog = page.getByRole('dialog', { name: NYX.name });
    await expect(dialog).toBeVisible();
    await assertStaysVisibleThroughout(dialog);
  });

  test('Block still opens from a quiet-room (footer) menu and stays open', async ({ page }) => {
    await mockRestRoutes(page);
    await mockPersonaMenuRoutes(page, QUIET_ROOM_MENU_FIXTURE);
    const [connection] = await reachReadySession(page);
    pushNyxPose(connection);

    const pose = page.locator('[data-testid="pose-unit"]').filter({ hasText: NYX.name });
    await expect(pose).toBeVisible();
    const nameButton = pose.getByTestId('pose-actor').getByRole('button', { name: NYX.name });

    await nameButton.click();
    const menu = page.getByRole('menu');
    await expect(menu).toBeVisible();
    await menu.getByRole('menuitem', { name: 'Block…', exact: true }).click();

    const dialog = page.getByRole('dialog', { name: `Block ${NYX.name}?` });
    await expect(dialog).toBeVisible();
    await page.waitForTimeout(1000);
    await expect(dialog).toBeVisible();
  });

  // Regression for #6004. The menu slid in sideways from under the pointer, so letting go of a
  // quick right click chose whichever row lay there. Each window height puts another row there.
  test('a quick right click near the bottom of the window opens the menu and chooses nothing', async ({
    page,
  }) => {
    await mockRestRoutes(page);
    await mockPersonaMenuRoutes(page, QUIET_ROOM_MENU_FIXTURE);
    const chosen: string[] = [];
    page.on('request', (request) => {
      if (request.url().includes('/dispatch/')) chosen.push(request.postData() ?? '');
    });
    await reachReadySession(page, { scene: false });
    const name = page.locator('.play-sidebar-pane').getByRole('button', { name: NYX.name }).first();
    const closed: number[] = [];
    for (let height = 800; height >= 480; height -= 20) {
      await page.setViewportSize({ width: 1280, height });
      await name.click({ button: 'right' });
      await page.waitForTimeout(100);
      if ((await page.getByRole('menuitem', { name: 'Mute' }).count()) === 0) closed.push(height);
      await page.keyboard.press('Escape');
      await expect(page.getByRole('menu')).toHaveCount(0);
    }
    expect({ chosen, closed }).toEqual({ chosen: [], closed: [] });
  });
});
