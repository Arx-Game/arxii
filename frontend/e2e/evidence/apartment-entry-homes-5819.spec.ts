import { expect, test, type Page } from '@playwright/test';
import { mockRestRoutes, reachReadySession } from '../support/gameHarness';

/**
 * Review evidence for #5819: the Visitor's Entry and a resident's door buttons in the Here
 * panel, and the Homes list on a sheet as another player reads it. Every `/api/**` call is
 * answered here with made-up rows.
 */

const PANEL = {
  building_id: null,
  is_owner: false,
  is_tenant: false,
  is_primary_home_here: false,
};

async function openRoom(page: Page, panel: object) {
  await page.setViewportSize({ width: 1280, height: 800 });
  await mockRestRoutes(page);
  await page.route('**/api/buildings/manager/for-room/**', (route) =>
    route.fulfill({ json: { ...PANEL, ...panel } })
  );
  const [connection] = await reachReadySession(page, { scene: false });
  return { here: page.getByTestId('play-sidebar-scroll'), connection };
}

test("the Visitor's Entry in a Circle", async ({ page }, testInfo) => {
  const { here, connection } = await openRoom(page, {
    visitor_entries: [
      { room_id: 1, name: 'Example Resident' },
      { room_id: 2, name: 'Another Resident' },
    ],
    resident_room: null,
  });
  await expect(here.getByRole('button', { name: 'Example Resident' })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('visitors-entry.png') });

  // #6125: the walk shows the room, so the page asks for no second look at it.
  await page.route('**/api/actions/characters/*/dispatch/', (route) =>
    route.fulfill({ json: { success: true, message: '' } })
  );
  const before = connection.sent.length;
  await here.getByRole('button', { name: 'Example Resident' }).click();
  await expect(here.getByRole('button', { name: 'Example Resident' })).toBeEnabled();
  expect(connection.sent.slice(before).filter((frame) => frame.includes('look'))).toEqual([]);
});

test('a guest reads the words a resident just wrote (#6125)', async ({ page }, testInfo) => {
  const { here, connection } = await openRoom(page, { visitor_entries: [], resident_room: null });
  await here.getByText('Description', { exact: true }).click();
  await expect(here.getByText('Rain rests on the stones.')).toBeVisible();
  connection.route.send(
    JSON.stringify([
      'room_state',
      [],
      {
        room: { dbref: '#2', name: 'Quiet courtyard', description: 'Lorem ipsum.' },
        characters: [],
        objects: [],
        exits: [],
        scene: null,
      },
    ])
  );
  await expect(here.getByText('Lorem ipsum.')).toBeVisible();
  await expect(here.getByText('Rain rests on the stones.')).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath('guest-reads-new-words.png') });
});

test('a resident at home', async ({ page }, testInfo) => {
  const { here } = await openRoom(page, {
    is_tenant: true,
    is_primary_home_here: true,
    visitor_entries: [],
    resident_room: { exit_id: 5, allows_forcing: false, has_own_text: false },
  });
  await expect(here.getByRole('button', { name: 'Allow forcing the door' })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('resident-controls.png') });
  await here.getByRole('button', { name: 'Edit', exact: true }).click(); // #6125
  await expect(page.getByLabel('Description')).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('resident-edits.png') });

  // The first words of their own bring the button that takes them back.
  const restore = here.getByRole('button', { name: 'Restore the room' });
  await expect(restore).toHaveCount(0);
  await page.route('**/api/actions/characters/*/dispatch/', (route) =>
    route.fulfill({ json: { success: true, message: 'Room updated.' } })
  );
  await page.route('**/api/buildings/manager/for-room/**', (route) =>
    route.fulfill({
      json: {
        ...PANEL,
        is_tenant: true,
        visitor_entries: [],
        resident_room: { exit_id: 5, allows_forcing: false, has_own_text: true },
      },
    })
  );
  await page.getByLabel('Description').fill('Lorem ipsum.');
  const sent = page.waitForRequest('**/dispatch/');
  await page.getByRole('button', { name: 'Save' }).click();
  expect((await sent).postDataJSON().kwargs).toEqual({ description: 'Lorem ipsum.' });
  await expect(restore).toBeVisible();
});

const SHEET = {
  id: 20,
  can_edit: false,
  staff_edit: null,
  identity: {
    name: 'Example Resident',
    fullname: 'Example Resident',
    concept: 'PLACEHOLDER concept line.',
    quote: '',
    age: 24,
    birthday: null,
    chronological_age: null,
    biological_age: null,
    withered_years: null,
    gender: null,
    pronouns: { subject: 'they', object: 'them', possessive: 'their' },
    species: null,
    heritage: null,
    beginnings: [],
    family: null,
    tarot_card: null,
    origin: null,
    path: null,
    worship: null,
    worship_sincere: null,
    current_mood: null,
    vacancy: null,
    mood: [],
  },
  appearance: {
    height_inches: null,
    height_band: null,
    build: null,
    description: '',
    form_traits: [],
    striking_features: [],
    unknown_lines: [],
  },
  stats: {},
  buffed_stats: {},
  bonuses: [],
  skills: [],
  path: null,
  distinctions: [],
  magic: null,
  story: { background: '', origin_story_state: 'NOT_STARTED', origin_slots: [] },
  actor_sheet: { enemy_public_line: '', enemy: null, introductions: [] },
  goals: [],
  quirks: [],
  known_for: [],
  beats: [],
  personas: [],
  theming: {},
  profile_picture: null,
  viewer_is_friend: false,
  current_residence: null,
  looks: [],
  plate_ink: 'ember',
  worn: [],
  natural_weapons: [],
  combat_style: null,
  mentors: [],
  domains: [],
  keyring: [],
  standing: { memberships: [], reputations: [] },
  covenants: [],
  ties: [],
  ties_ap_this_week: null,
  secrets: [],
};

const ENTRY = {
  id: 9,
  character: { id: 20, name: 'Example Resident', galleries: [] },
  profile_picture: null,
  tenures: [],
  can_apply: false,
  fullname: 'Example Resident',
  quote: '',
  description: '',
  creation_provenance: 'player',
  creation_provenance_display: 'Player-created',
  created_for_table_name: null,
};

test('the Homes list on another sheet', async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1280, height: 900 });
  await mockRestRoutes(page);
  await page.route('**/api/**', (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === '/api/roster/entries/9/') return route.fulfill({ json: ENTRY });
    if (path === '/api/character-sheets/20/') return route.fulfill({ json: SHEET });
    if (path === '/api/character-sheets/20/homes/') {
      return route.fulfill({
        json: [
          { id: 1, name: 'Example House', where: 'Example City - Example Ward', is_house: true },
          {
            id: 1,
            name: 'Example Bedroom',
            where: 'Example City - Example Ward - Example Building',
            is_house: false,
          },
        ],
      });
    }
    if (path === '/api/user/' || path === '/api/roster/entries/mine/') return route.fallback();
    const paged =
      /my-messages|pending-alterations|help\/entries|duel-challenges|personas|action-requests/;
    return route.fulfill({
      json: paged.test(path) ? { count: 0, next: null, previous: null, results: [] } : [],
    });
  });
  await page.goto('/characters/9');
  const homes = page.getByRole('heading', { name: "Example Resident's Homes" });
  await expect(homes).toBeVisible();
  await homes.scrollIntoViewIfNeeded();
  await page.screenshot({ path: testInfo.outputPath('homes.png'), fullPage: true });
});
