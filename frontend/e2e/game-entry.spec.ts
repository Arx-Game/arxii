import { test, expect, type WebSocketRoute } from '@playwright/test';

import { CHARACTER, mockRestRoutes } from './support/gameHarness';

// A browser regression for the entry state from #3731. REST and socket data
// are fixtures; backend wire serialization is exercised by the Python tests.
test('a quiet-room entry preserves an editable draft until structured presence arrives', async ({
  page,
}) => {
  const character = {
    id: 1,
    name: 'Tehom',
    character_id: 18,
    profile_picture_url: null,
    primary_persona_id: 7,
    active_persona_id: 7,
    unread_narrative_count: 0,
    lifecycle_state: 'ALIVE',
    roster_type: 'Active',
    character_type: 'PC',
  };
  await page.route('**/api/**', async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === '/api/user/') {
      await route.fulfill({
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
          selected_entry_id: 1,
          selected_entry: character,
        },
      });
    } else if (path === '/api/roster/entries/mine/') {
      await route.fulfill({ json: [character] });
    } else {
      await route.fulfill({ status: 404, json: { detail: 'Not provided by this fixture.' } });
    }
  });
  let socket: WebSocketRoute | undefined;
  const sent: string[] = [];
  await page.routeWebSocket('**', (route) => {
    socket = route;
    route.onMessage((message) => sent.push(String(message)));
  });
  const errors: string[] = [];
  page.on('pageerror', (error) => errors.push(error.message));
  await page.goto('/game');
  const editor = page.getByRole('textbox');
  await expect(editor).toBeEnabled();
  // The client counts itself connected only once the puppet is confirmed and a room has
  // arrived, so the "Waiting for location" label never shows; wait for its puppet request.
  await expect.poll(() => sent.some((frame) => frame.startsWith('["puppet"'))).toBe(true);
  await editor.fill('A quiet beginning.\n\nThe draft stays here.');
  await expect(page.getByRole('button', { name: 'Send', exact: true })).toBeDisabled();
  // Enter sends (#3818); Shift+Enter is the line break. Both `\n`s above came
  // in through fill(), not the key.
  await editor.press('Enter');
  // Entry sends the puppet frame and nothing else before readiness (#3933):
  // no typed `@ic` command, and the Enter above must not send the draft while
  // the Send button is disabled.
  const parsedSent = sent.map((frame) => JSON.parse(frame));
  expect(parsedSent).toEqual([['puppet', [], { character: 'Tehom' }]]);

  socket!.send(
    JSON.stringify([
      'room_state',
      [],
      {
        room: { dbref: '#2', name: 'Quiet courtyard', description: 'Rain rests on the stones.' },
        characters: [],
        objects: [],
        exits: [],
        scene: null,
      },
    ])
  );
  socket!.send(
    JSON.stringify([
      'puppet_changed',
      [],
      {
        session_id: 162,
        character_id: 18,
        character_name: 'Tehom',
      },
    ])
  );
  await expect(page.getByText('In world', { exact: true })).toBeVisible();
  await expect(
    page
      .getByTestId('exploration-reader')
      .getByRole('heading', { name: 'Quiet courtyard', exact: true })
  ).toBeVisible();
  await expect(editor).toHaveValue('A quiet beginning.\n\nThe draft stays here.');
  await expect(page.getByRole('button', { name: 'Send', exact: true })).toBeEnabled();
  await expect(page.getByText(/puppet_changed/)).toHaveCount(0);
  const unnamedControls = await page
    .locator('button:visible, a:visible, textarea:visible')
    .evaluateAll((controls) =>
      controls
        .filter((control) => {
          const label =
            control.getAttribute('aria-label') ||
            control.getAttribute('title') ||
            control.textContent?.trim() ||
            control.getAttribute('placeholder');
          return !label;
        })
        .map((control) => control.outerHTML)
    );
  expect(unnamedControls).toEqual([]);
  expect(errors).toEqual([]);
  await page.screenshot({ path: 'test-results/3758-desktop.png', fullPage: true });
  await page.evaluate(() => document.documentElement.classList.add('dark'));
  const startScene = page.getByRole('button', { name: 'Start Scene', exact: true });
  await expect(startScene).toBeVisible();
  await page.waitForTimeout(500);
  expect(await startScene.evaluate((element) => getComputedStyle(element).color)).toBe(
    'rgb(250, 250, 250)'
  );
  await page.screenshot({ path: 'test-results/3758-dark-desktop.png', fullPage: true });
  await page.evaluate(() => document.documentElement.classList.remove('dark'));

  // Required responsive/a11y review states: the same live app fixture at
  // 320px, both pane choices, and 200% browser-style zoom. No demo assets are
  // committed; these files are copied to the review report only when captured.
  await page.setViewportSize({ width: 320, height: 800 });
  await expect(page.getByRole('button', { name: 'Sidebar', exact: true })).toBeVisible();
  await page.touchscreen.tap(
    (await page.getByRole('button', { name: 'Sidebar', exact: true }).boundingBox())!.x + 20,
    (await page.getByRole('button', { name: 'Sidebar', exact: true }).boundingBox())!.y + 20
  );
  await page.screenshot({ path: 'test-results/3758-mobile-sidebar.png', fullPage: true });
  for (const tab of await page.getByRole('tab').all()) {
    expect((await tab.boundingBox())?.height ?? 0).toBeGreaterThanOrEqual(44);
  }
  const storyButton = page.getByRole('button', { name: 'Story', exact: true });
  await storyButton.focus();
  await page.keyboard.press('Enter');
  await expect(storyButton).toHaveAttribute('aria-pressed', 'true');
  const sidebarButton = page.getByRole('button', { name: 'Sidebar', exact: true });
  await sidebarButton.focus();
  await page.keyboard.press('Enter');
  await expect(sidebarButton).toHaveAttribute('aria-pressed', 'true');
  await storyButton.focus();
  await page.touchscreen.tap(
    (await storyButton.boundingBox())!.x + 20,
    (await storyButton.boundingBox())!.y + 20
  );
  await expect(storyButton).toHaveAttribute('aria-pressed', 'true');
  await page.setViewportSize({ width: 960, height: 800 });
  await page.screenshot({ path: 'test-results/3758-960.png', fullPage: true });
  await page.evaluate(() => {
    document.documentElement.classList.add('dark');
  });
  await page.waitForTimeout(500);
  const tabletStartScene = page.getByRole('button', { name: 'Start Scene', exact: true });
  expect(await tabletStartScene.evaluate((element) => getComputedStyle(element).color)).toBe(
    'rgb(250, 250, 250)'
  );
  await page.screenshot({ path: 'test-results/3758-dark.png', fullPage: true });
  await page.evaluate(() => {
    document.documentElement.classList.remove('dark');
  });
  await page.setViewportSize({ width: 320, height: 800 });
  await page.getByRole('button', { name: 'Story', exact: true }).click();
  await page.evaluate(() => {
    document.documentElement.style.zoom = '2';
  });
  await page.screenshot({ path: 'test-results/3758-zoom-200.png', fullPage: true });
  await page.evaluate(() => {
    document.documentElement.style.zoom = '1';
  });
  // A scene end is an aftermath transition, not a readiness transition.
  socket!.send(
    JSON.stringify(['scene', [], { action: 'end', scene: { id: 1, viewer_has_log: true } }])
  );
  await expect(page.getByText('The scene has ended.', { exact: true })).toBeVisible();
  await page.screenshot({ path: 'test-results/3758-aftermath.png', fullPage: true });
});

// The page asks for the room again after 5 seconds and stops waiting 6 seconds later. A server
// that takes longer still answers, and that answer is neither a fault nor a failed refresh.
test('a room that arrives after the page stopped waiting shows no fault', async ({ page }) => {
  await mockRestRoutes(page);
  await page.clock.install();
  let socket: WebSocketRoute | undefined;
  const sent: [string, unknown[], Record<string, unknown>][] = [];
  await page.routeWebSocket('**', (route) => {
    socket = route;
    route.onMessage((message) => sent.push(JSON.parse(String(message))));
  });
  await page.goto('/game');
  await expect.poll(() => sent.some(([type]) => type === 'puppet')).toBe(true);

  await page.clock.runFor(5_000);
  await expect.poll(() => sent.some(([type]) => type === 'request_room_state')).toBe(true);
  const requestId = sent.find(([type]) => type === 'request_room_state')![2].client_request_id;
  await page.clock.runFor(6_000);

  const room = (sequence: number, extra: object = {}) => [
    'room_state',
    [],
    {
      room: { dbref: '#2', name: 'Quiet courtyard', description: 'Rain rests on the stones.' },
      characters: [],
      objects: [],
      exits: [],
      scene: null,
      state_epoch: 'epoch',
      state_sequence: sequence,
      ...extra,
    },
  ];
  const puppet = { session_id: 162, character_id: CHARACTER.character_id };
  const answer = { client_request_id: requestId, state_epoch: 'epoch', state_sequence: 2 };
  for (const frame of [
    room(1),
    ['puppet_changed', [], { ...puppet, character_name: CHARACTER.name }],
    room(2, { resync_request_id: requestId }),
    ['state_resync', [], { ...answer, room_dbref: '#2', room_id: 2, scene_id: null }],
  ]) {
    socket!.send(JSON.stringify(frame));
  }

  await expect(page.getByText('In world', { exact: true })).toBeVisible();
  await expect(page.getByText('Room refreshed.')).toBeVisible();
  const notice = page.getByRole('alert', { name: 'Connection notices' });
  await expect(notice).toHaveCount(0);

  // An answer with no room in it is malformed, whether or not a request is still out.
  socket!.send(JSON.stringify(['state_resync', [], answer]));
  await expect(notice).toContainText('Connection error. Try again.');
});
