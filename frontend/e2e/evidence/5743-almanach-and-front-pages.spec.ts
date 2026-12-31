import { expect, test, type Page, type Route, type TestInfo } from '@playwright/test';

import type { components } from '../../src/generated/api';
import { CHARACTER, mockRestRoutes, reachReadySession } from '../support/gameHarness';

/**
 * Pages of #5743: the middle dot between facts is gone, and so are some labels and help
 * lines. Every `/api/**` call is answered here with made-up rows. The dialogs on these
 * screens are opened and sent, and each test reads what the page posted.
 */

type Schemas = components['schemas'];

const pageOf = <T>(results: T[]) => ({
  count: results.length,
  next: null,
  previous: null,
  results,
});

async function picture(page: Page, info: TestInfo, name: string) {
  await page.evaluate(() => document.fonts.ready);
  await page.screenshot({
    path: info.outputPath(`${name}.png`),
    fullPage: true,
    animations: 'disabled',
  });
}

/** Answers the listed paths; anything else is a 404. */
async function answers(page: Page, byPath: Record<string, unknown>) {
  await page.route('**/api/**', (route) => {
    const { pathname } = new URL(route.request().url());
    if (pathname in byPath) return route.fulfill({ json: byPath[pathname] });
    return route.fulfill({ status: 404, json: { detail: 'Not provided by this fixture.' } });
  });
}

/** Answers the listed paths over whatever is routed already. */
async function also(page: Page, byPath: Record<string, unknown>) {
  await page.route(
    (url) => url.pathname in byPath,
    (route) => route.fulfill({ json: byPath[new URL(route.request().url()).pathname] })
  );
}

test("01 a realm's page", async ({ page }, info) => {
  const realm: Schemas['RealmDetail'] = {
    id: 1,
    name: 'Umbros',
    slug: 'umbros',
    formal_name: 'The Umbral Empire',
    theme: 'umbros',
    first_motto: 'Dare Greatly.',
    threshold_line: 'Speak thy name and testament.',
    sections: [{ sort_order: 1, body: 'A made-up testament.', motto: 'Dare Greatly.' }],
    societies: [],
    starting_area: null,
  };
  const orgs: Schemas['OrganizationShopWindow'][] = [
    {
      id: 2,
      name: 'House Example',
      description: '',
      words: 'Still here',
      colors: '',
      sigil_description: 'a lamp',
      org_type_name: 'Noble house',
      society_name: 'The Peerage',
      family_id: null,
    },
  ];
  await mockRestRoutes(page);
  await also(page, {
    '/api/realms/umbros/': realm,
    '/api/realms/umbros/organizations/': orgs,
    '/api/realms/umbros/notables/': { renown: [], legend: [] },
    '/api/roster/entries/': pageOf([]),
  });
  await page.goto('/realms/umbros');
  await expect(page.getByText('a lamp')).toBeVisible();
  await expect(page.getByText('Realm', { exact: true })).toHaveCount(0);
  await picture(page, info, '01-realm');
});

const DOSSIER: Schemas['OrgDossier'] = {
  name: 'House Example',
  org_type_name: 'Noble house',
  family_name: 'Example',
  band_name: 'Rising',
  headline: 'A made-up house.',
  trend: 'rising',
  perceived_total: 140,
  prestige_rank: 12,
  realm_rank: 3,
  realm_cohort_size: 9,
  pacts: [],
  betrothals: [],
  open_crises: [],
  recent_shifts: [],
  consorts: [],
};

test("02 a house's dossier", async ({ page }, info) => {
  await mockRestRoutes(page);
  await page.route('**/api/societies/organizations/7/dossier/', (route) =>
    route.fulfill({ json: DOSSIER })
  );
  await page.goto('/orgs/7/dossier');
  await expect(page.getByText('Prestige rank 12')).toBeVisible();
  await picture(page, info, '02-dossier');
});

test("03 the Almanach's front page", async ({ page }, info) => {
  await mockRestRoutes(page, { staff: true });
  const front = {
    noble: [{ kind: 'realm', id: 1, name: 'Inferna', titles: 6, held: 3, unclaimed: 2 }],
    crime: [{ kind: 'city', id: 7, name: 'Arx', families: 1, gangs: 2, crew_slots: 3 }],
    commoner: [{ kind: 'family', id: 4, name: 'Teale', sub: 'commoner', on_record: 9, appable: 2 }],
  };
  await page.route('**/api/almanach/front/**', (route) => route.fulfill({ json: front }));
  await page.route('**/api/almanach/realms/**', (route) => route.fulfill({ json: pageOf([]) }));
  await page.goto('/staff/almanach');
  await expect(page.getByText('6 titles', { exact: true })).toBeVisible();
  await expect(page.getByText('9 on record', { exact: true })).toBeVisible();
  await picture(page, info, '03-almanach-front');
});

/** Answers a path on every POST and keeps what each POST carried. */
async function posts(page: Page, pattern: string, answer: unknown) {
  const bodies: Record<string, unknown>[] = [];
  await page.route(pattern, (route) => {
    if (route.request().method() !== 'POST') return route.fallback();
    bodies.push((route.request().postDataJSON() ?? {}) as Record<string, unknown>);
    return route.fulfill({ json: answer });
  });
  return bodies;
}

const DISPATCH = '**/api/actions/characters/*/dispatch/';
const DONE = { success: true, message: 'Done.' };

/** One rung of a realm ladder. */
function rung(title_id: number, name: string, tier: string, over: Record<string, unknown> = {}) {
  return {
    title_id,
    name,
    is_defined: name !== '',
    tier,
    level: 1,
    parent_title_id: null,
    house_id: null,
    house_name: '',
    state: 'Unclaimed',
    is_seat_of: '',
    sworn_to: '',
    sworn_to_house_id: null,
    sworn_to_title_id: null,
    demesne: 0,
    vassals: 0,
    claimable: true,
    seat_domain_id: null,
    comes_with: '',
    chain_top_id: title_id,
    population: 0,
    claimant_name: '',
    family_id: null,
    land_line: '',
    land_text: '',
    ...over,
  };
}

const REALM_ROW = {
  id: 30,
  name: 'Example Realm',
  formal_name: 'The Example Empire',
  default_tithe_pct: 10,
  unclaimed_by_tier: { duchy: 1 },
};

const CHARTER = {
  succession_law: { name: 'Example Primogeniture', codex_entry_id: 5 },
  particle: { born: 'za', taken_in: 'zas' },
  quiddity_prompt: '',
  capital_name: 'Example City',
};

test('04 the staff realm ladder with a row, and its two dialogs', async ({ page }, info) => {
  await mockRestRoutes(page, { staff: true });
  const rows = [rung(1, 'Example Duchy', 'duchy', { sworn_to: 'House Example (crown)' })];
  await answers(page, {
    '/api/user/': {
      id: 1,
      username: 'staff',
      display_name: 'Staff',
      email: '',
      email_verified: true,
      last_login: null,
      can_create_characters: false,
      is_staff: true,
      is_gm: false,
      available_characters: [],
      pending_applications: [],
      selected_entry_id: 1,
      selected_entry: CHARACTER,
    },
    '/api/roster/entries/mine/': [CHARACTER],
    '/api/almanach/realms/': pageOf([REALM_ROW]),
    '/api/almanach/realms/30/ladder/': { rows, unclaimed_by_tier: { duchy: 1 } },
    '/api/almanach/realms/30/charter/': CHARTER,
    '/api/almanach/houses/': pageOf([]),
  });
  const sent = await posts(page, DISPATCH, DONE);
  await page.goto('/staff/almanach/realms/30');
  await expect(page.getByRole('cell', { name: 'Example Duchy' }).first()).toBeVisible();
  await expect(page.getByText('succession, particles, quiddities')).toHaveCount(0);
  await picture(page, info, '04-realm-ladder');

  await page.getByRole('button', { name: 'plant a rung' }).click();
  const plant = page.getByRole('dialog');
  await plant.getByLabel('name').fill('Example County');
  await picture(page, info, '05-plant-a-rung');
  await plant.getByRole('button', { name: 'Plant', exact: true }).click();
  await expect(plant).toHaveCount(0);

  await page.getByRole('button', { name: 'batch unclaimed' }).click();
  const batch = page.getByRole('dialog');
  await picture(page, info, '06-batch-unclaimed');
  await batch.getByRole('button', { name: /^Mint/ }).click();
  await expect(batch).toHaveCount(0);
  await expect.poll(() => sent.length).toBe(2);
});

const BUILDING = {
  building: {
    id: 7,
    name: 'Example House',
    kind: 'House',
    style: null,
    renovation_cost: 1000,
    space_budget: 100,
    space_used: 25,
    space_remaining: 75,
    entry_room_id: 1,
    floors: [0],
  },
  rooms: [
    {
      id: 1,
      name: 'Example Hall',
      description: '',
      is_public: false,
      size_name: null,
      size_units: null,
      grid_x: 0,
      grid_y: 0,
      floor: 0,
      is_entry: true,
      tenancies: [],
      may_appoint_trustee: false,
    },
  ],
  exits: [],
};

test('07 the building manager, with no room chosen and with one', async ({ page }, info) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await mockRestRoutes(page);
  const json = (body: unknown) => (route: Route) => route.fulfill({ json: body });
  await page.route(
    '**/api/buildings/manager/for-room/**',
    json({
      building_id: 7,
      is_owner: true,
      is_tenant: false,
      can_manage: true,
      is_primary_home_here: false,
      visitor_entries: [],
      resident_room: null,
    })
  );
  await page.route('**/api/buildings/manager/7/', json(BUILDING));
  await page.route(
    '**/api/buildings/manager/room/1/comfort/**',
    json({
      enclosure: 'fully_enclosed',
      level: 4,
      points: 12,
      amenity: 2,
      axes: [{ key: 'cold', pressure: 6, mitigation: 4, net: 2, sheltered: false }],
      fixtures: [],
      fixture_kinds: [],
    })
  );
  const sent = await posts(page, DISPATCH, DONE);
  await reachReadySession(page, { scene: false });
  await page
    .getByTestId('play-sidebar-scroll')
    .getByRole('button', { name: 'Manage Building' })
    .click();
  const manager = page.getByRole('dialog');
  await expect(manager.getByText('Private', { exact: true })).toBeVisible();
  await expect(manager.getByText('Click + to dig a room')).toHaveCount(0);
  await picture(page, info, '07-building-no-room-chosen');

  await manager.getByText('Example Hall').click();
  const comfort = manager.getByTestId('comfort-section');
  await expect(comfort.getByText('Amenity +2')).toBeVisible();
  await comfort.scrollIntoViewIfNeeded();
  await picture(page, info, '08-building-comfort');
  await manager.getByRole('textbox').first().fill('Example Great Hall');
  await manager.getByRole('button', { name: 'Save changes' }).click();
  await expect.poll(() => sent.length).toBe(1);
});

test('09 a codex entry that is not uncovered yet', async ({ page }, info) => {
  await mockRestRoutes(page);
  await page.route('**/api/codex/categories/tree/**', (route) => route.fulfill({ json: [] }));
  await page.route('**/api/codex/entries/5/**', (route) =>
    route.fulfill({
      json: {
        id: 5,
        name: 'Example Entry',
        summary: 'A made-up summary.',
        companion: null,
        lore_content: null,
        mechanics_content: null,
        lore_links: [],
        mechanics_links: [],
        subject: 1,
        subject_name: 'Example Subject',
        subject_path: [],
        learn_threshold: 10,
        knowledge_status: 'uncovered',
        research_progress: 3,
        known_by: [],
        perspective_of: null,
        also_filed_under: [],
        art_url: null,
      },
    })
  );
  await page.goto('/codex?entry=5');
  await expect(page.getByText('A made-up summary.')).toBeVisible();
  await expect(page.getByText('Continue researching')).toHaveCount(0);
  await picture(page, info, '09-codex-entry');
});

test('10 the appeal form on a house dossier', async ({ page }, info) => {
  await mockRestRoutes(page);
  await page.route('**/api/societies/organizations/7/dossier/', (route) =>
    route.fulfill({ json: DOSSIER })
  );
  const sent = await posts(page, '**/api/societies/appeals/', {});
  await page.goto('/orgs/7/dossier');
  await page.getByTestId('appeal-to-org-trigger').click();
  const form = page.getByRole('dialog');
  await expect(form.getByLabel('Title')).not.toHaveAttribute('placeholder');
  await picture(page, info, '10-appeal-form');
  await form.getByLabel('Title').fill('Aid on the road');
  await form.getByLabel('Appeal', { exact: true }).fill('A made-up appeal.');
  await form.getByTestId('appeal-submit').click();
  await expect(form).toHaveCount(0);
  expect(sent).toHaveLength(1);
});

test('11 an organization: standing and appeal answers', async ({ page }, info) => {
  await mockRestRoutes(page);
  const org: Schemas['Organization'] = {
    id: 7,
    name: 'House Example',
    description: '',
    words: '',
    colors: '',
    sigil_description: '',
    society_name: 'The Peerage',
    org_type_name: 'Noble house',
    ranks: [],
    house: null,
  };
  const appeal = {
    id: 3,
    organization: 7,
    title: 'Aid on the road',
    body: 'A made-up appeal.',
    state: 'open',
    petitioner_persona_name: 'Nyx',
    resolution_text: '',
    resolved_by_persona_name: '',
    signons: [],
  };
  const reads: Record<string, unknown> = {
    '/api/societies/organizations/7/': org,
    '/api/societies/memberships/': pageOf([
      { organization: 7, rank: { can_declare_standing: true } },
    ]),
    '/api/societies/standing-declarations/': pageOf([]),
    '/api/societies/appeals/': pageOf([appeal]),
    '/api/personas/': pageOf([{ id: 44, name: 'Nyx', character_sheet: 18 }]),
  };
  await also(page, reads);
  const declared = await posts(page, DISPATCH, DONE);
  const signed = await posts(page, '**/api/societies/appeals/3/signon/', appeal);
  const resolved = await posts(page, '**/api/societies/appeals/3/resolve/', appeal);
  await page.goto('/orgs/7');

  await page.getByRole('button', { name: 'Declare Standing' }).click();
  const standing = page.getByRole('dialog');
  await expect(standing.getByText('Once per person per IC week.')).toBeVisible();
  await expect(standing.getByText('Officially declare')).toHaveCount(0);
  await picture(page, info, '11-declare-standing');
  await standing.getByLabel('Persona *').fill('Ny');
  await standing.getByRole('button', { name: 'Nyx' }).click();
  await standing.getByLabel('Public citation *').fill('A made-up reason.');
  await standing.getByRole('button', { name: 'Declare', exact: true }).click();
  await expect(standing).toHaveCount(0);

  await page.getByTestId('appeal-signon-trigger').click();
  const signon = page.getByRole('dialog');
  await picture(page, info, '12-appeal-sign-on');
  await signon.getByRole('button', { name: 'Sign On' }).click();
  await expect(signon).toHaveCount(0);

  await page.getByTestId('appeal-resolve-trigger').click();
  const resolve = page.getByRole('dialog');
  await picture(page, info, '13-appeal-answer');
  await resolve.getByRole('button', { name: 'Grant', exact: true }).click();
  await expect(resolve).toHaveCount(0);
  expect([declared.length, signed.length, resolved.length]).toEqual([1, 1, 1]);
});

/** A definer's kin row, born into another house. */
const bornInto = (key: string, name: string, relation: string) => ({
  key,
  name,
  relation,
  gender_id: null,
  age: null,
  is_deceased: false,
  born_into_id: 5,
  born_into_name: 'House Elsewhere',
  is_household: false,
});

test('14 a house from seat to review: holdings, family, produce', async ({ page }, info) => {
  const template = {
    id: 70,
    name: 'Example Charter',
    description: 'A made-up charter.',
    kind: 2,
    name_pattern: '.*',
    charter_questions: [],
    features: [],
    holdings: [{ name: 'Farmland' }, { name: 'Vineyard' }],
    default_succession_law: null,
    starting_kin_slots: 3,
  };
  const overlord = { house_id: 10, house_name: 'House Example', state: 'Held', claimable: false };
  const rows = [
    rung(200, 'Example Kingdom', 'kingdom', { ...overlord, level: 0 }),
    rung(207, 'Example March', 'march', overlord),
    rung(201, 'Example Duchy', 'duchy', { parent_title_id: 200, sworn_to: 'House Example' }),
    rung(208, 'Example Barony', 'barony', { parent_title_id: 201, claimable: false }),
  ];
  const draft = {
    id: 501,
    current_stage: 3,
    selected_area: { id: 1, name: 'Example City', realm_id: 30, realm_slug: 'arx' },
    selected_beginnings: {
      id: 1,
      name: 'Ward of the House',
      allowed_species_ids: [1],
      codex_entry_ids: [],
    },
    selected_species: { id: 1, name: 'Human', description: '' },
    selected_gender: { id: 2, key: 'female', display_name: 'Female' },
    family: null,
    selected_origin_template: {
      id: 102,
      name: 'Ward of the House',
      frame_narrative: 'A made-up beginning.',
      allows_claim_family: true,
      parentage: 'known',
      claimable_kind_ids: [],
      family_templates: [],
      slots: [],
    },
    family_path: 'claimed',
    striking_features: [],
    striking_qualities: [],
    stat_bonuses: {},
    draft_data: {},
    stage_completion: { 1: true, 2: true, 3: true },
    cg_points_spent: 0,
    cg_points_remaining: 100,
    stage_errors: {},
    bundled_distinctions: [],
    derived_anchors: {},
    enemy_offers: [],
    enemy_price_tables: { group: {}, person: {} },
    enemy_degree_grants: {},
    enemy_reasons: [],
    introductions_offered: {},
  };
  await mockRestRoutes(page);
  await answers(page, {
    '/api/user/': {
      id: 1,
      username: 'definer',
      display_name: 'Definer',
      email: '',
      email_verified: true,
      last_login: null,
      can_create_characters: true,
      is_staff: false,
      is_gm: false,
      available_characters: [],
      pending_applications: [],
      selected_entry_id: null,
      selected_entry: null,
    },
    '/api/roster/entries/mine/': [],
    '/api/backgrounds/': [],
    '/api/character-creation/can-create/': { can_create: true, reason: '' },
    '/api/character-creation/explanations/': {},
    '/api/character-creation/drafts/': [draft],
    '/api/character-creation/origin-templates/': [draft.selected_origin_template],
    '/api/character-creation/families/': [],
    '/api/character-creation/vacancies/': [],
    '/api/character-creation/genders/': [],
    '/api/character-creation/house-titles/': [
      {
        id: 201,
        name: 'Example Duchy',
        tier: 'duchy',
        realm_name: 'Example Realm',
        seat_domain_name: '',
        templates: [template],
      },
    ],
    '/api/almanach/realms/': pageOf([REALM_ROW]),
    '/api/almanach/realms/30/ladder/': { rows, unclaimed_by_tier: { duchy: 1 } },
    '/api/almanach/realms/30/charter/': CHARTER,
    '/api/almanach/land-shapes/': pageOf([]),
    '/api/almanach/houses/': pageOf([]),
  });
  // The land is saved on the draft before the page treats it as taken (#6162).
  await page.route('**/api/character-creation/drafts/501/', (route) =>
    route.fulfill({ json: { ...draft, claimed_title: 201 } })
  );
  // The house claim: none until it is sent.
  await page.route('**/api/character-creation/drafts/501/house-claim/', (route) =>
    route.fulfill({ status: 404, json: { detail: 'No house claim.' } })
  );
  const claims = await posts(page, '**/api/character-creation/drafts/501/house-claim/', {
    id: 900,
    house_name: 'Example',
    status: 'pending',
    review_note: '',
  });
  await page.addInitScript(
    (saved) => window.localStorage.setItem('almanach-founder-501', saved),
    JSON.stringify({
      house_name: 'Example',
      words: 'Still here',
      colors: 'grey',
      sigil_description: 'a lamp',
      backstory: 'A made-up house.',
      kin: [bornInto('a', 'Ana', 'spouse'), bornInto('b', 'Beno', 'child')],
      estate_name: 'Example Townhouse',
      estate_description: 'A made-up townhouse.',
    })
  );
  await page.goto('/characters/create');
  // The land is picked on the houses overview (#6163), its chain up to the crown beside it.
  await page.getByRole('button', { name: 'Example Duchy', exact: true }).click();
  await expect(page.locator('.ho-chain')).toHaveText('Example Kingdom');
  await picture(page, info, '14-seat-holdings');

  await page.getByRole('button', { name: 'Customize' }).click();
  const next = page.getByRole('button', { name: 'Next', exact: true });
  await next.click();
  await expect(page.getByText('Ana, born')).toBeVisible();
  await expect(page.getByText('Beno, born')).toBeVisible();
  await picture(page, info, '15-family-and-linked-houses');
  await next.click();
  await next.click();
  await next.click();
  await expect(page.getByText('Farmland, Vineyard')).toBeVisible();
  await picture(page, info, '16-house-review');
  await page.getByRole('button', { name: 'Submit for review' }).click();
  await expect(page.getByRole('heading', { name: 'Submitted' })).toBeVisible();
  expect(claims).toHaveLength(1);
});
