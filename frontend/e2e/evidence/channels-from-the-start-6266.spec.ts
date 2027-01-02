import { expect, test, type Page } from '@playwright/test';

import { mockRestRoutes, reachReadySession } from '../support/gameHarness';

/** Public on the play page, channels to join under it, and Channels in the top menu (#6266). */

const SUBSCRIPTION = {
  id: 1,
  channel: 1,
  display_tenure: 5,
  display_label: 'Tehom',
  muted: false,
  collapsed: false,
  notification_level: 'badge',
  sort_order: 0,
  unread_count: 0,
};

function channel(id: number, name: string, kind: string, joined: boolean) {
  return { id, name, description: '', kind, subscription: joined ? SUBSCRIPTION : null };
}

async function mockChannels(page: Page) {
  await page.route('**/api/channels/channels/', (route) =>
    route.fulfill({
      json: [
        channel(1, 'Public', 'public', true),
        channel(2, 'The Lantern Guild', 'org', false),
        channel(3, 'House Corve', 'org', false),
      ],
    })
  );
  await page.route('**/api/channels/messages/?*', (route) =>
    route.fulfill({
      json: {
        count: 2,
        next: null,
        previous: null,
        results: [
          {
            id: 2,
            channel: 1,
            speaker: 'Odo Brightwater',
            body: ':waves from the bridge.',
            created_at: '2027-01-01T20:01:00Z',
            is_own: false,
            is_hidden: false,
          },
          {
            id: 1,
            channel: 1,
            speaker: 'Odo Brightwater',
            body: 'Evening, all. Anyone walking the lantern route tonight?',
            created_at: '2027-01-01T20:00:00Z',
            is_own: false,
            is_hidden: false,
          },
        ],
      },
    })
  );
}

for (const staff of [false, true]) {
  const who = staff ? 'staff' : 'player';
  test(`a ${who} finds Public and the other channels on the play page`, async ({
    page,
  }, testInfo) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await mockRestRoutes(page, { staff });
    await mockChannels(page);
    await reachReadySession(page);

    const rail = page.getByTestId('conversation-rail');
    await rail.getByTestId('rail-channels').getByRole('button', { name: 'Public' }).click();
    await expect(page.getByText('Talk in Public as Tehom')).toBeVisible();
    await expect(page.getByText('Anyone walking the lantern route tonight?')).toBeVisible();

    const joinable = rail.getByRole('region', { name: 'Join a channel' });
    const guild = joinable.getByText('The Lantern Guild', { exact: true });
    if (staff) {
      // Staff can reach every organization's channel, so their list starts folded.
      await expect(guild).toBeHidden();
      await page.screenshot({ path: testInfo.outputPath('play-staff-folded.png') });
      await joinable.getByText('Join a channel', { exact: true }).click();
    }
    await expect(guild).toBeVisible();
    await page.screenshot({ path: testInfo.outputPath(`play-${who}.png`) });
  });
}

test('the play page opens on everything, and the OOC chip filters channel lines out', async ({
  page,
}, testInfo) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await mockRestRoutes(page);
  await mockChannels(page);
  await reachReadySession(page);

  // All and its seven chips; the ninth button, "+", adds a chip and is never pressed.
  const filters = page.getByRole('toolbar', { name: 'Feed filters' });
  await expect(filters.getByRole('button', { pressed: true })).toHaveCount(8);
  const lines = page.locator('[data-testid="feed-note"][data-kind="channel"]');
  await expect(lines.nth(0)).toContainText('[Public] Odo Brightwater: Evening, all.');
  await expect(lines.nth(1)).toContainText('[Public] Odo Brightwater waves from the bridge.');
  await page.screenshot({ path: testInfo.outputPath('play-everything.png') });

  await filters.getByRole('button', { name: /^OOC/ }).click();
  await expect(lines).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath('play-ooc-off.png') });
});

test('the top bar has Channels beside Inbox and fits the widest viewer', async ({
  page,
}, testInfo) => {
  await mockRestRoutes(page, { staff: true });
  await mockChannels(page);
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto('/channels');
  const bar = page.getByRole('banner');
  await expect(bar.getByRole('link', { name: 'Channels', exact: true })).toBeVisible();
  await expect(page.getByRole('region', { name: 'Public', exact: true })).toBeVisible();
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBe(1280);
  await page.screenshot({ path: testInfo.outputPath('channels-page.png') });

  await page.setViewportSize({ width: 400, height: 850 });
  await page.getByRole('button', { name: 'Open menu' }).click();
  await expect(page.getByRole('dialog').getByRole('link', { name: 'Channels' })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('phone-menu.png') });
});
