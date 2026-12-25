import { expect, test, type Page } from '@playwright/test';

/**
 * Review evidence for #5722: the character sheet's pages, magic, inventory, journals, covenants,
 * progression and the market after the wording pass. The production build, with prepared data.
 * Each test reads the exact words, then takes the picture.
 */

const ENTRY_ID = 1;
const SHEET_ID = 20;
const PERSONA_ID = 9;

const listOf = (results: unknown[]) => ({
  count: results.length,
  next: null,
  previous: null,
  results,
});

/** The lists the server sends in pages; the rest are plain lists. */
const PAGED =
  /personas|journals|my-messages|covenants|threads|teaching-offers|known|table-update-requests|table-memberships|outfits|inventory|equipped/;

const MINE = {
  id: ENTRY_ID,
  name: 'Ilsavet du Verane',
  character_id: SHEET_ID,
  profile_picture_url: null,
  primary_persona_id: PERSONA_ID,
  active_persona_id: PERSONA_ID,
  unread_narrative_count: 0,
  lifecycle_state: 'ALIVE',
  roster_type: 'Active',
  character_type: 'PC',
};

const AURA = {
  id: 42,
  shares: [
    { affinity_id: 2, affinity_name: 'Primal', percent: 58 },
    { affinity_id: 3, affinity_name: 'Abyssal', percent: 42 },
  ],
  dominant_affinity: 'Primal',
  picture: null,
  glimpse_story: '',
  glimpse_state: 'NOT_STARTED',
  glimpse_memory: 'remembered',
  glimpse_tags: [],
  can_finish_glimpse: true,
};

const SHEET = {
  id: SHEET_ID,
  can_edit: true,
  staff_edit: null,
  identity: {
    name: MINE.name,
    fullname: MINE.name,
    concept: "A pawnbroker's daughter.",
    quote: '',
    age: 27,
    birthday: null,
    chronological_age: null,
    biological_age: null,
    withered_years: null,
    gender: { id: 1, name: 'Woman' },
    pronouns: { subject: 'she', object: 'her', possessive: 'hers' },
    species: { id: 2, name: 'Human' },
    heritage: null,
    beginnings: [],
    family: null,
    tarot_card: null,
    origin: null,
    path: null,
    worship: null,
    worship_sincere: null,
    current_mood: null,
    mood: [],
    vacancy: null,
  },
  appearance: {
    height_inches: null,
    height_band: 'Tall',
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
  magic: {
    gifts: [],
    motif: null,
    magic_check: null,
    anima_ritual: null,
    aura: AURA,
    resonances: [],
    ultimates: [],
  },
  story: { background: '', origin_story_state: 'NOT_STARTED', origin_slots: [] },
  actor_sheet: { enemy_public_line: '', enemy: null, introductions: [] },
  goals: [],
  quirks: [],
  known_for: [],
  beats: [],
  personas: [{ id: PERSONA_ID, name: MINE.name }],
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
  ties_ap_this_week: 0,
  secrets: [],
};

const RENOWN = {
  persona_id: PERSONA_ID,
  persona_name: MINE.name,
  prestige: { dwellings: 120, items: 45, orgs: 300, deeds: 210, fashion: 25, total: 700 },
  fame: {
    points: 340,
    tier: 'known',
    tier_label: 'Known',
    tier_multiplier: 1.5,
    next_tier: 'Famous',
    next_tier_threshold: 500,
  },
  reputation: [],
  recent_deeds: [],
  owned_dwellings: [],
  tenanted_rooms: [],
};

/** Signs a player in, plays `MINE`, and answers each path in `answers` with its data. */
async function open(page: Page, url: string, answers: Record<string, unknown> = {}) {
  const table: Record<string, unknown> = {
    '/api/user/': {
      id: 1,
      username: 'ilsavet',
      display_name: 'Ilsavet',
      email: '',
      email_verified: true,
      last_login: null,
      can_create_characters: false,
      is_staff: false,
      is_gm: false,
      available_characters: [{ id: SHEET_ID, name: MINE.name }],
      pending_applications: [],
      selected_entry_id: ENTRY_ID,
      selected_entry: MINE,
    },
    '/api/roster/entries/mine/': [MINE],
    [`/api/roster/entries/${ENTRY_ID}/`]: {
      id: ENTRY_ID,
      character: { id: SHEET_ID, name: MINE.name, galleries: [] },
      profile_picture: null,
      tenures: [],
      can_apply: false,
      fullname: MINE.name,
      quote: '',
      description: '',
      creation_provenance: 'player',
      creation_provenance_display: 'Player-created',
      created_for_table_name: null,
    },
    [`/api/character-sheets/${SHEET_ID}/`]: SHEET,
    '/api/goals/my-goals/': {
      goals: [],
      points_used: 0,
      points_total: 30,
      points_remaining: 30,
      point_limit: 30,
    },
    '/api/quirks/my-quirks/': { quirks: [] },
    '/api/magic/rituals/sessions/': [],
    '/api/magic/character-resonances/': [],
    [`/api/roster/kin/tree/${SHEET_ID}/`]: { nodes: [], parentage: [], unions: [] },
    ...answers,
  };
  await page.route('**/api/**', (route) => {
    const { pathname } = new URL(route.request().url());
    if (pathname in table) return route.fulfill({ json: table[pathname] });
    if (process.env.EVIDENCE_LOG) console.log('no data for', pathname);
    if (pathname.startsWith('/api/vitals/')) return route.fulfill({ status: 404, json: {} });
    return route.fulfill({ json: PAGED.test(pathname) ? listOf([]) : [] });
  });
  await page.goto(url);
}

async function expectNoMiddleDot(page: Page) {
  await expect(page.locator('body')).not.toContainText('·');
}

/** Opens one part of the character's own sheet from its row of sections. */
async function openSection(page: Page, name: string, answers: Record<string, unknown> = {}) {
  await open(page, `/characters/${ENTRY_ID}`, answers);
  await page.getByRole('button', { name, exact: true }).click();
}

const QUALITY = {
  id: 1,
  name: 'Fine',
  color_hex: '#88aa66',
  numeric_min: 1,
  numeric_max: 10,
  stat_multiplier: '1.0',
  sort_order: 1,
};

const item = (id: number, name: string) => ({
  id,
  game_object_id: 100 + id,
  template: {
    id,
    name,
    weight: '1.0',
    size: 1,
    value: 10,
    is_container: false,
    is_stackable: false,
    is_consumable: false,
    is_craftable: true,
    image_url: '',
  },
  quality_tier: QUALITY,
  suggested_value: 10,
  display_name: name,
  display_description: '',
  display_image_url: null,
  is_usable: false,
  contained_in: null,
  quantity: 1,
  charges: 0,
  is_open: false,
  access_policy: 'open',
  is_currency_instrument: false,
  can_steal: false,
  crafted_provenance: null,
  custom_name: '',
  custom_description: '',
  dedicated_to_name: null,
  designer_is_holder: false,
  crafter_name: null,
  designer_name: null,
  facet_workers: [],
  accents: [],
  silhouette: null,
  carries: [],
});

test.beforeEach(async ({ page }) => {
  await page.setViewportSize({ width: 1200, height: 900 });
});

test.describe('the character sheet', () => {
  test('Physical hides Condition with nothing to show, and shows it with vitals', async ({
    page,
  }, testInfo) => {
    await openSection(page, 'Physical');
    await expect(page.getByRole('heading', { name: 'Physique' })).toBeVisible();
    await expect(page.getByRole('heading', { name: 'Condition' })).toHaveCount(0);
    await page.screenshot({ path: testInfo.outputPath('physical-no-condition.png') });

    const rested = { current: 0, capacity: 20, percentage: 0, zone: 'fresh' };
    await page.unrouteAll({ behavior: 'wait' });
    await openSection(page, 'Physical', {
      [`/api/vitals/${SHEET_ID}/`]: {
        health: 80,
        max_health: 100,
        health_percentage: 0.8,
        wound_description: 'Bruised',
        status: 'alive',
        fatigue: { physical: rested, social: rested, mental: rested },
        rest_ap_cost: 5,
        held_breath: [],
      },
    });
    await expect(page.getByRole('heading', { name: 'Condition' })).toBeVisible();
    await page.screenshot({ path: testInfo.outputPath('physical-condition.png') });
  });

  test('renown gives each figure with no line under it', async ({ page }, testInfo) => {
    await openSection(page, 'Ties', {
      '/api/personas/': listOf([{ id: PERSONA_ID, name: MINE.name, persona_type: 'primary' }]),
      [`/api/personas/${PERSONA_ID}/renown/`]: RENOWN,
    });
    const rows = page
      .getByRole('listitem')
      .filter({ hasText: /^(Dwellings|Attire|Deeds|Fashion)/ });
    await expect(rows).toHaveText(['Dwellings120', 'Attire45', 'Deeds210', 'Fashion25']);
    for (const gone of [
      'Polished buildings',
      'Polish on equipped items',
      'Rank-weighted standing',
      'Permanent accumulation',
      'Acclaim from modeling',
    ]) {
      await expect(page.getByText(gone)).toHaveCount(0);
    }
    for (const line of ['No reputation yet.', 'No buildings.', 'No rooms.', 'No titles yet.']) {
      await expect(page.getByText(line, { exact: true })).toBeVisible();
    }
    await expectNoMiddleDot(page);
    await page.getByText('Prestige', { exact: true }).scrollIntoViewIfNeeded();
    await page.screenshot({ path: testInfo.outputPath('renown.png'), fullPage: true });
  });

  test('Magic says "No Glimpse yet." and the Glimpse opens on its parts', async ({
    page,
  }, testInfo) => {
    const tag = (id: number, axis: string, name: string) => ({
      id,
      axis,
      name,
      slug: name.toLowerCase(),
      description: '',
      example: '',
      sort_order: id,
      stands_alone: false,
      offers: [],
    });
    await openSection(page, 'Magic', {
      '/api/character-creation/glimpse-tags/': [
        tag(1, 'TRIGGER', 'Danger'),
        tag(2, 'REFLECTION', 'A stranger'),
        tag(3, 'TONE', 'Dread'),
        tag(4, 'CONSEQUENCE', 'A scar'),
        tag(5, 'WITNESS', 'Alone'),
      ],
    });
    await expect(page.getByText('No Glimpse yet.', { exact: true })).toBeVisible();
    await expect(page.getByText('Claim a resonance first.', { exact: true })).toBeVisible();
    await expectNoMiddleDot(page);
    await page.screenshot({ path: testInfo.outputPath('magic.png'), fullPage: true });

    await page.getByTestId('finish-glimpse-button').click();
    const dialog = page.getByRole('dialog');
    for (const question of [
      'Trigger: what was happening?',
      'The Reflection: what was seen within?',
      'Tone: how did it feel?',
      'Consequence: what did it leave behind?',
      'Witness & Secrecy: who saw?',
    ]) {
      await expect(dialog.getByText(question)).toBeVisible();
    }
    await expect(dialog).not.toContainText('What did you see?');
    await expect(dialog).not.toContainText('What did you hear?');
    await page.screenshot({ path: testInfo.outputPath('glimpse.png'), animations: 'disabled' });

    await dialog.getByText('Danger', { exact: true }).click();
    await dialog.getByRole('button', { name: 'Save answers' }).click();
    await expect(dialog.getByText('Answers are final.', { exact: true })).toBeVisible();
    await page.screenshot({
      path: testInfo.outputPath('glimpse-confirm.png'),
      animations: 'disabled',
    });
  });

  test('Knowledge: gossip and clues', async ({ page }, testInfo) => {
    await openSection(page, 'Knowledge');
    await expect(page.getByText('No clues yet.', { exact: true })).toBeVisible();
    await expect(page.getByText('No gossip to spread.', { exact: true })).toBeVisible();
    await expect(page.getByText('No secrets.', { exact: true })).toBeVisible();
    await expectNoMiddleDot(page);
    await page.screenshot({ path: testInfo.outputPath('knowledge.png'), fullPage: true });
  });

  test('Knowledge: a secret with a part not yet known', async ({ page }, testInfo) => {
    await openSection(page, 'Knowledge', {
      [`/api/character-sheets/${SHEET_ID}/`]: {
        ...SHEET,
        secrets: [
          {
            id: 5,
            level: 'Whispers',
            content: 'She sold the harbor seal.',
            provenance: '',
            can_grieve: false,
            subject: MINE.name,
            category: 'Crime',
            consequences: 'Unknown',
            author: '',
            anchored_to: [],
          },
        ],
      },
    });
    await expect(page.getByText('She sold the harbor seal.')).toBeVisible();
    await expectNoMiddleDot(page);
    await page.screenshot({ path: testInfo.outputPath('own-secret.png'), fullPage: true });
  });

  test('Growth: the points to spend', async ({ page }, testInfo) => {
    await openSection(page, 'Growth', {
      [`/api/character-sheets/${SHEET_ID}/stat-points/`]: {
        available_points: 0,
        stat_cap: 50,
        level: 3,
        stats: [],
      },
      [`/api/character-sheets/${SHEET_ID}/maturation/`]: {
        available_points: 0,
        stat_cap: 50,
        matured_years: 27,
        next_milestone_year: 30,
        stats: [],
      },
      [`/api/character-sheets/${SHEET_ID}/standoff-profile/`]: {
        opted_in: false,
        cause: '',
        cause_label: '',
        drives: [],
        locked: false,
        locked_reason: '',
        causes: [],
        properties: [],
        strengths: [],
      },
      [`/api/character-sheets/${SHEET_ID}/xp-ledger/`]: {
        earned: 40,
        spent: 10,
        locked: 0,
        transactions: [],
      },
      '/api/progression/durance/status/': {
        level: 3,
        target_level: 4,
        is_tier_boundary: false,
        unlock_gate: null,
        eligible_paths: [],
        intent: null,
        site_present: false,
      },
    });
    await expect(page.getByText('Each new level grants a stat point.')).toBeVisible();
    await expect(page.getByText('Next milestone at age 30.')).toBeVisible();
    await expect(page.getByText('No breakthroughs waiting.')).toBeVisible();
    await expect(page.getByText('No class-level unlocks.')).toBeVisible();
    await page.screenshot({ path: testInfo.outputPath('growth.png'), fullPage: true });
  });
});

test('the wardrobe, the item panel and the facet dialog', async ({ page }, testInfo) => {
  const facet = (id: number, facetId: number) => ({
    id,
    item_instance: 1,
    facet: facetId,
    is_inherent: false,
    applied_by_account: null,
    attachment_quality_tier: 1,
    applied_at: '2026-11-01T00:00:00Z',
  });
  const worn = (id: number, region: string) => ({
    id,
    character: SHEET_ID,
    item_instance: id,
    body_region: region,
    equipment_layer: 'base',
    body_region_display: region,
    equipment_layer_display: 'Base',
  });
  await open(page, '/wardrobe', {
    '/api/items/inventory/': listOf([
      item(1, 'Velvet cloak'),
      item(2, 'Riding boots'),
      item(3, 'Silk gloves'),
      item(4, 'Linen shirt'),
    ]),
    '/api/items/equipped-items/': listOf([
      worn(1, 'shoulders'),
      worn(2, 'feet'),
      worn(3, 'left_hand'),
      worn(4, 'torso'),
    ]),
    // The second row's facet is not in the catalog.
    '/api/items/item-facets/': listOf([facet(11, 7), facet(12, 99)]),
    '/api/items/inventory/1/meaning/': { total: 0, lines: [], made_from_cap: 0 },
    '/api/items/inventory/1/keepsake/': {
      keepsake: null,
      counts_now: false,
      status: { used: 0, limit: 1, wait_days: 7 },
      subjects: {},
      trophy_of: [],
      carried_days: 0,
    },
    '/api/magic/facets/': [
      { id: 7, name: 'Raven', description: '' },
      { id: 8, name: 'Thorn', description: '' },
    ],
    '/api/items/item-facets/quote/': {
      costs: { action_points: 5, action_points_have: 40, anima: 2, anima_have: 10, materials: [] },
      affordable: true,
      max_quality_tier: null,
      failure_risk: [],
      station_status: null,
      check_name: '',
    },
  });
  await expect(page.getByText('No saved outfits yet.', { exact: true })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('wardrobe.png'), fullPage: true });

  await page.getByRole('button', { name: 'Undress' }).click();
  await expect(page.getByText('All 4 worn items go back to your inventory.')).toBeVisible();
  await page.getByRole('button', { name: 'Cancel' }).click();

  await page.getByText('Velvet cloak').last().click();
  const panel = page.getByRole('dialog');
  await expect(panel.getByText('Raven', { exact: true })).toBeVisible();
  await expect(panel.getByText('Unknown facet', { exact: true })).toBeVisible();
  await expect(panel).not.toContainText('#');
  await page.screenshot({
    path: testInfo.outputPath('item-unknown-facet.png'),
    animations: 'disabled',
  });

  await panel.getByRole('button', { name: /attach facet/i }).click();
  const attach = page.getByRole('dialog', { name: 'Attach Facet' });
  await expect(attach.getByText('Raven', { exact: true }).first()).toBeVisible();
  await expect(attach.getByText('Unknown facet', { exact: true })).toBeVisible();
  await expect(attach.getByRole('button', { name: 'Remove facet Raven' })).toBeVisible();
  await expect(attach).not.toContainText('#');
  await attach.getByRole('button', { name: '+ Choose a facet' }).click();
  await page.getByRole('option', { name: 'Thorn' }).click();
  await expect(attach.getByText('Thorn', { exact: true })).toBeVisible();
  await expect(attach.getByText('Loading cost estimate')).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath('attach-facet.png'), animations: 'disabled' });
});

test('the market', async ({ page }, testInfo) => {
  await open(page, '/market', {
    '/api/items/market-squares/': [
      {
        id: 1,
        name: 'Harbor Square',
        realm: null,
        stalls: [
          { id: 1, name: 'The Empty Hook', owner_name: '', stock_listings: [], ware_listings: [] },
        ],
      },
    ],
    '/api/items/service-offers/': [],
  });
  await expect(page.getByText('Nothing for sale.', { exact: true })).toBeVisible();
  await expect(page.getByText('No offers yet.', { exact: true })).toBeVisible();
  await expect(page.getByText(/trade in the squares/)).toHaveCount(0);
  await expectNoMiddleDot(page);
  await page.screenshot({ path: testInfo.outputPath('market.png') });
});

test('a covenant, with a member whose name is missing', async ({ page }, testInfo) => {
  const role = {
    id: 1,
    name: 'Vanguard',
    slug: 'vanguard',
    covenant_type: 'durance',
    covenant_type_display: 'Durance',
    sword_weight: '1.0',
    shield_weight: '0',
    crown_weight: '0',
    speed_rank: 1,
    description: '',
    parent_role: null,
    technique_specialties: [],
  };
  const member = (id: number, sheet: number, name: string | null) => ({
    id,
    character_sheet: sheet,
    covenant: 3,
    covenant_role: role,
    anchor_role: role,
    rank: { id: 1, name: 'Sworn', tier: 1 },
    standing: 'full',
    engaged: false,
    joined_at: '2026-06-14T12:00:00Z',
    left_at: null,
    is_active: true,
    can_engage: true,
    engage_blocked_reason: null,
    viewer_capabilities: {
      can_invite: false,
      can_kick: false,
      can_manage_ranks: true,
      can_request_gm: false,
    },
    display_name: name,
  });
  await open(page, '/covenants/3', {
    '/api/covenants/covenants/3/': {
      id: 3,
      name: 'The Iron Vanguard',
      covenant_type: 'durance',
      covenant_type_display: 'Durance',
      level: 2,
      sworn_objective: 'Hold the northern gate.',
      formed_at: '2026-06-14T12:00:00Z',
      dissolved_at: null,
      is_active: true,
      is_dormant: false,
      battle_binding: 'standing',
      battle_binding_display: 'Standing',
      member_count: 2,
      legend_total: 0,
      storylines: [],
      treasury_balance: 0,
    },
    '/api/covenants/character-roles/': listOf([
      member(1, SHEET_ID, MINE.name),
      member(2, 31, null),
    ]),
    '/api/covenants/covenants/3/powers/': {
      rites: [
        {
          id: 5,
          ritual_id: 77,
          covenant_type: 'durance',
          covenant_type_display: 'Durance',
          min_covenant_level: 1,
          min_members_present: 2,
          duration_rounds: null,
          base_severity: 1,
          max_severity: null,
          level_met: true,
          members_present_met: false,
        },
      ],
      role_powers: [],
      group_abilities: [],
    },
  });
  await expect(page.getByText('2 members Level 2')).toBeVisible();
  await expect(page.getByTestId('member-row').nth(1)).toContainText('Unknown character');
  await expect(page.getByTestId('member-row').first()).toContainText(/Joined 6\/14\/2026/);
  await expect(page.getByText('Unknown rite', { exact: true })).toBeVisible();
  await expect(page.getByText('No ranks yet.', { exact: true })).toBeVisible();
  await expect(page.locator('main').last()).not.toContainText('#');
  await expectNoMiddleDot(page);
  await page.screenshot({ path: testInfo.outputPath('covenant.png'), fullPage: true });
});

test('XP and kudos', async ({ page }, testInfo) => {
  await open(page, '/xp-kudos', {
    '/api/progression/account/': {
      xp: { total_earned: 40, total_spent: 10, current_available: 30 },
      kudos: { total_earned: 12, total_claimed: 2, current_available: 10 },
      xp_transactions: [],
      kudos_transactions: [],
      claim_categories: [
        {
          id: 1,
          name: 'xp',
          display_name: 'XP',
          description: '',
          kudos_cost: 5,
          reward_amount: 1,
        },
      ],
    },
    '/api/progression/random-scenes/': [
      {
        id: 1,
        target_persona_name: 'Bram Holt',
        slot_number: 1,
        claimed: false,
        claimed_at: null,
        first_time: true,
        rerolled: false,
      },
    ],
    '/api/magic/pending-alterations/': listOf([]),
  });
  await expect(page.getByText('First time', { exact: true })).toBeVisible();
  await expect(page.getByTitle('Reroll', { exact: true })).toBeVisible();
  await expect(page.getByTitle('Claim', { exact: true })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('xp-kudos.png'), fullPage: true });
  await page.getByRole('button', { name: 'Convert to XP' }).click();
  await page.getByLabel('Amount to convert').fill('10');
  await expect(page.getByRole('dialog')).not.toContainText('→');
  await page.screenshot({ path: testInfo.outputPath('kudos-convert.png'), animations: 'disabled' });
});

test('threads, sanctums and Mage Scars', async ({ page }, testInfo) => {
  const summary = {
    balances: [],
    ready_thread_ids: [],
    near_xp_lock_thread_ids: [],
    blocked_thread_ids: [],
    weaving_eligibility: {},
    weavable_traits: [],
    weavable_techniques: [],
    weavable_relationship_type_ids: [],
  };
  const sanctum = {
    feature_instance_id: 4,
    room_profile_id: 50,
    room_name: 'The Quiet Chapel',
    level: 1,
    resonance_type_id: 1,
    resonance_type_name: 'Ember',
    owner_mode: 'personal',
    last_homecoming_ritual_at: null,
    last_purging_ritual_at: null,
    pending_sacrifice_overflow: '0',
    homecoming_sum: 5,
    pending_weaving: 2,
    pending_owner_bonus: 1,
    is_founder: true,
  };
  await open(page, '/threads', { '/api/magic/thread-hub-summary/': summary });
  await expect(page.getByText('No threads yet.', { exact: true })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('threads.png') });

  await page.unrouteAll({ behavior: 'wait' });
  await open(page, '/sanctums', { '/api/magic/sanctums/': [sanctum] });
  await expect(page.getByText('Absorb it in the Sanctum room.')).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('sanctum.png') });

  await page.unrouteAll({ behavior: 'wait' });
  await open(page, '/sanctums');
  await expect(
    page.getByText('No Sanctums yet. To make one, open an install Project in a room you own.', {
      exact: true,
    })
  ).toBeVisible();

  await page.unrouteAll({ behavior: 'wait' });
  await open(page, '/magic/alterations');
  await expect(
    page.getByText("An unresolved scar blocks that character's XP spending. Cosmetic scars do not.")
  ).toBeVisible();
  await expect(page.getByText('No unresolved Mage Scars.', { exact: true })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('mage-scars.png') });
});

test('journals and stolen property', async ({ page }, testInfo) => {
  await open(page, '/journals', {
    '/api/journals/entries/disposition/': {
      posthumous_journal_disposition: 'private',
      retort_consent: 'anyone',
      posts_this_week: 1,
      rewarded_posts_per_week: 3,
    },
  });
  await expect(page.getByText('No entries yet.', { exact: true })).toBeVisible();
  await page
    .getByRole('button', { name: 'Write' })
    .or(page.getByRole('link', { name: 'Write' }))
    .first()
    .click();
  await expect(page.getByText(/White journal\s+Public/).first()).toBeVisible();
  await expect(page.getByText(/Black journal\s+Private/).first()).toBeVisible();
  await expectNoMiddleDot(page);
  await page.screenshot({ path: testInfo.outputPath('journals.png') });

  await page.unrouteAll({ behavior: 'wait' });
  await open(page, '/reclamation');
  await expect(page.getByText('No known thefts.', { exact: true })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('stolen-property.png') });
});
