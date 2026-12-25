import type { Page } from '@playwright/test';

/**
 * The character sheet with prepared answers, shared by the specs that photograph it
 * (`sheet-wording-5722`, `after-the-join-5820`).
 */

export const ENTRY_ID = 1;
export const SHEET_ID = 20;
export const PERSONA_ID = 9;

export const listOf = (results: unknown[]) => ({
  count: results.length,
  next: null,
  previous: null,
  results,
});

/** The lists the server sends in pages; the rest are plain lists. */
const PAGED =
  /personas|journals|my-messages|covenants|threads|teaching-offers|known|table-update-requests|table-memberships|outfits|inventory|equipped/;

export const MINE = {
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

export const SHEET = {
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

/** Signs a player in, plays `MINE`, and answers each path in `answers` with its data. */
export async function open(page: Page, url: string, answers: Record<string, unknown> = {}) {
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

/** Opens one part of the character's own sheet from its row of sections. */
export async function openSection(page: Page, name: string, answers: Record<string, unknown> = {}) {
  await open(page, `/characters/${ENTRY_ID}`, answers);
  await page.getByRole('button', { name, exact: true }).click();
}

/** What Growth asks for beyond the sheet itself. */
export const GROWTH_ANSWERS = {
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
};
