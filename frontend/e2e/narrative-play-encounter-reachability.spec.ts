import { test, expect, type Page } from '@playwright/test';

import {
  mockRestRoutes,
  NYX,
  reachReadySession,
  pushForeignPose,
  type Connection,
} from './support/gameHarness';

/**
 * #3761 Task 7 — Playwright journey proving cross-mode encounter
 * reachability end-to-end, in a real running app (Tasks 1-6 built the
 * pieces; this proves them wired together and proves the thing the human
 * explicitly raised during design: ordinary conversation keeps flowing in
 * the center reading pane while the combat rail is open in the sidebar —
 * already true at the code level (composer/reader have zero
 * encounter-awareness), never proven against a real running app before now.
 *
 * A note on how "an encounter starts" is simulated: the plan's draft
 * expected a fake-WS push, but `GamePage`'s `useEncounterForScene`
 * (`src/combat/queries.ts`) learns of an active encounter purely by polling
 * `GET /api/combat/?scene=<id>` — there is no WS-pushed "encounter start"
 * event anywhere in this codebase to reuse or extend. So these journeys
 * boot straight into a scene with an already-active encounter (mocked via
 * `mockRestRoutes`'s `activeEncounterId` option) rather than faking a live
 * mid-session transition — this still exercises the exact same reachability
 * wiring (Tasks 1-6): `hasActiveEncounter` flows from that same query into
 * `GameTopBar`'s banner and `PlaySidebar`'s nav icon either way.
 */

const ENCOUNTER_ID = 77;

/**
 * Boots `/game` into an active scene with an already-active encounter, with
 * the sidebar on History (an unrelated mode, so the jump to Here is real;
 * the Conversations mode left for the rail in #4129).
 */
async function bootWithActiveEncounter(page: Page): Promise<Connection[]> {
  await mockRestRoutes(page, { activeEncounterId: ENCOUNTER_ID });
  const connections = await reachReadySession(page);
  await page
    .getByRole('navigation', { name: 'Sidebar modes' })
    .getByRole('button', { name: 'History', exact: true })
    .click();
  return connections;
}

test.describe('#3761 encounter reachability', () => {
  test('banner and nav icon both appear and both route to the rail while reading History', async ({
    page,
  }) => {
    await bootWithActiveEncounter(page);

    // Both Task 1-3/5 surfaces reach the SAME active encounter while the
    // sidebar is showing an unrelated mode (History, not Here).
    const banner = page.getByTestId('combat-banner');
    await expect(banner).toBeVisible();
    const sidebarNav = page.getByRole('navigation', { name: 'Sidebar modes' });
    const combatNavButton = sidebarNav.getByRole('button', { name: 'Combat', exact: true });
    await expect(combatNavButton).toBeVisible();

    // Click the TOP-BAR banner (Task 2) — assert it jumps the sidebar to
    // Here mode's Room tab, where CombatRail (Task 5's prop wiring) renders.
    await banner.getByRole('button', { name: 'In combat' }).click();

    await expect(sidebarNav.getByRole('button', { name: 'Here', exact: true })).toHaveAttribute(
      'aria-current',
      'page'
    );
    await expect(page.getByTestId('combat-rail')).toBeVisible();
    // A player's rail is the turn panel alone: the Your Turn and GM tabs show only to a GM.
    await expect(page.getByTestId('combat-rail').getByTestId('rail-tab-turn')).toHaveCount(0);
  });

  test('clicking the sidebar Combat nav icon also routes to the rail', async ({ page }) => {
    // The SECOND reachability path from Tasks 1-6 (the sidebar nav icon,
    // distinct from the top-bar banner exercised above) — both are real,
    // independently wired routes to the same destination.
    await bootWithActiveEncounter(page);

    const sidebarNav = page.getByRole('navigation', { name: 'Sidebar modes' });
    await sidebarNav.getByRole('button', { name: 'Combat', exact: true }).click();

    await expect(sidebarNav.getByRole('button', { name: 'Here', exact: true })).toHaveAttribute(
      'aria-current',
      'page'
    );
    await expect(page.getByTestId('combat-rail')).toBeVisible();
    // A player's rail is the turn panel alone: the Your Turn and GM tabs show only to a GM.
    await expect(page.getByTestId('combat-rail').getByTestId('rail-tab-turn')).toHaveCount(0);
  });

  // Regression for #6054: with Here already open, both buttons left the fight out of sight,
  // below everything the room panel lists.
  test('both ways to the fight bring it into view in a full room', async ({ page }) => {
    await mockRestRoutes(page, { activeEncounterId: ENCOUNTER_ID });
    const characters = Array.from({ length: 30 }, (_, index) => ({
      ...NYX,
      persona_id: 100 + index,
      name: `Bystander ${index + 1}`,
    }));
    await reachReadySession(page, { characters });
    const rail = page.getByTestId('combat-rail');
    const here = page.getByText('Characters (31)');
    await expect(here).toBeInViewport();
    await expect(rail).not.toBeInViewport();

    await page.getByTestId('combat-banner').getByRole('button', { name: 'In combat' }).click();
    await expect(rail).toBeInViewport();

    await here.scrollIntoViewIfNeeded();
    await expect(rail).not.toBeInViewport();
    await page
      .getByRole('navigation', { name: 'Sidebar modes' })
      .getByRole('button', { name: 'Combat', exact: true })
      .click();
    await expect(rail).toBeInViewport();
  });

  test('ordinary conversation keeps flowing while the rail is open', async ({ page }) => {
    const connections = await bootWithActiveEncounter(page);
    await page.getByTestId('combat-banner').getByRole('button', { name: 'In combat' }).click();
    await expect(page.getByTestId('combat-rail')).toBeVisible();
    // A player's rail is the turn panel alone: the Your Turn and GM tabs show only to a GM.
    await expect(page.getByTestId('combat-rail').getByTestId('rail-tab-turn')).toHaveCount(0);

    // A foreign persona's pose arrives over the WS while the rail is open in
    // the sidebar — the exact concern the human raised during design.
    const poseContent = 'A raven wheels overhead, unbothered by the fighting below.';
    pushForeignPose(connections[0], { id: 9101, content: poseContent });

    // It reaches the center reading pane...
    await expect(page.getByText(poseContent)).toBeVisible();
    // ...and the combat rail stayed mounted and visible throughout — the
    // reader and the rail are genuinely independent surfaces, not one
    // replacing the other.
    await expect(page.getByTestId('combat-rail')).toBeVisible();
    // A player's rail is the turn panel alone: the Your Turn and GM tabs show only to a GM.
    await expect(page.getByTestId('combat-rail').getByTestId('rail-tab-turn')).toHaveCount(0);
  });

  test('the composer stays enabled and accepts an ordinary pose during an active encounter', async ({
    page,
  }) => {
    const connections = await bootWithActiveEncounter(page);
    await expect(page.getByTestId('combat-banner')).toBeVisible();

    // The room composer (no conversation tab open) submits a plain pose via
    // REST `POST /api/interactions/submit-pose/` (CommandInput.tsx) — mock
    // it to succeed, exactly like a real server would while combat is live
    // (the composer carries zero encounter-awareness, so this is expected
    // to behave no differently than outside combat).
    let submittedContent: string | null = null;
    await page.route('**/api/interactions/submit-pose/', async (route) => {
      const body = route.request().postDataJSON() as { content?: string };
      submittedContent = body.content ?? null;
      await route.fulfill({ json: { id: 555 } });
    });

    // The composer, not the History sidebar's search and date fields.
    const editor = page.locator('textarea');
    const sendButton = page.getByRole('button', { name: 'Send', exact: true });
    // Nothing about an active encounter disables the room composer — the
    // real regression this test guards: if a future change ever gated
    // CommandInput on `hasActiveEncounter`, this would start failing here.
    await expect(editor).toBeEnabled();
    await expect(sendButton).toBeEnabled();

    const poseText = 'Tehom steadies her footing despite the chaos.';
    await editor.fill(poseText);
    await editor.press('Control+Enter');

    await expect.poll(() => submittedContent).toBe(poseText);
    // No disabled state blocked the submission or got stuck afterward.
    await expect(editor).toBeEnabled();
    await expect(sendButton).toBeEnabled();
    await expect(editor).toHaveValue('');

    // The feed itself is WS-driven (GamePage.tsx: "the WS-pushed interaction
    // with no React Query cache to invalidate") — echo the accepted pose
    // back the way a real backend broadcasts a newly created Interaction to
    // the room, including back to its own sender, and confirm it lands.
    connections[0].route.send(
      JSON.stringify([
        'interaction',
        [],
        {
          id: 555,
          persona: { id: 7, name: 'Tehom', thumbnail_url: '' },
          content: poseText,
          mode: 'pose',
          timestamp: new Date().toISOString(),
          scene_id: 1,
          place_id: null,
          place_name: null,
          receiver_persona_ids: [],
          target_persona_ids: [],
        },
      ])
    );
    await expect(page.getByText(poseText)).toBeVisible();
  });
});
