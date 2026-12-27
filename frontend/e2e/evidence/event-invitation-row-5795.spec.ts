import { expect, test, type Page } from '@playwright/test';

/**
 * Review evidence for #5795: an event invitation's row in the Hall names the event (a link),
 * its time and who asked. Every `/api/**` call is answered here with made-up rows.
 */

const ENTRY = {
  id: 1,
  name: 'Example Resident',
  character_id: 41,
  profile_picture_url: null,
  primary_persona_id: 7,
  active_persona_id: 7,
  unread_narrative_count: 0,
  unread_direct: 0,
  has_ambient_unread: false,
  attention_as_of_id: 0,
  lifecycle_state: 'ALIVE',
  roster_type: 'Active',
  character_type: 'PC',
  activity_state: 'ACTIVE',
  activity_requirement: 'NONE',
  creation_provenance: 'player',
  thaw_available_at: null,
};

const INVITATION = {
  id: 9,
  target_type: 'persona',
  target_persona: 7,
  target_organization: null,
  target_society: null,
  target_name: 'Example Resident',
  event: 31,
  event_name: "The Lamplighter's Ball",
  event_scheduled_real_time: '2027-01-09T20:00:00Z',
  invited_by_name: 'Another Resident',
  viewer_character_id: 41,
  can_bring_guests: false,
  response: 'pending',
  responded_at: null,
  invited_at: '2027-01-01T00:00:00Z',
};

async function mountHall(page: Page) {
  await page.route('**/api/**', async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname === '/api/user/') {
      await route.fulfill({
        json: {
          id: 1,
          username: 'example',
          display_name: 'Example',
          email: 'a@example.com',
          email_verified: true,
          last_login: null,
          can_create_characters: false,
          character_slots: {
            total: 2,
            used: 1,
            activity_total: 1,
            activity_used: 0,
            holders: [],
          },
          is_staff: false,
          is_gm: false,
          available_characters: [],
          pending_applications: [],
          selected_entry_id: null,
          selected_entry: null,
        },
      });
    } else if (url.pathname === '/api/roster/entries/mine/') {
      await route.fulfill({ json: [ENTRY] });
    } else if (url.pathname === '/api/events/invitations/') {
      await route.fulfill({
        json: { count: 1, next: null, previous: null, results: [INVITATION] },
      });
    } else {
      await route.fulfill({ status: 404, json: { detail: 'Not provided by this fixture.' } });
    }
  });
  await page.goto('/');
  await expect(page.getByRole('link', { name: "The Lamplighter's Ball" })).toBeVisible();
}

for (const [name, size] of [
  ['desktop', { width: 1280, height: 900 }],
  ['phone', { width: 390, height: 844 }],
] as const) {
  test(`the invitation row at ${name} width`, async ({ page }, testInfo) => {
    await page.setViewportSize(size);
    await mountHall(page);
    await expect(page.getByText(/Invited by Another Resident\./)).toBeVisible();
    await page.screenshot({ path: testInfo.outputPath(`hall-invitation-${name}.png`) });
  });
}
