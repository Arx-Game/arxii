import * as path from 'node:path';
import { fileURLToPath } from 'node:url';

import { test, expect, type Page } from '@playwright/test';

/**
 * The region map's names and county lines (owner ruling 2026-12-07), on the production
 * bundle with every `/api/**` call answered by fixtures shaped like the serializers. An
 * empire of two kingdoms, four duchies each held by a different house, and three counties
 * in each duchy, so the counties of one duchy share its colour and only their lines tell
 * them apart. Screenshots go to `EVIDENCE_DIR`, or `test-results/` when it is unset.
 */
const __dirname = path.dirname(fileURLToPath(import.meta.url));
const EVIDENCE_DIR =
  process.env.EVIDENCE_DIR ?? path.resolve(__dirname, '..', '..', 'test-results', 'tier-names');
const shot = (name: string) => path.join(EVIDENCE_DIR, name);

const REALM_ID = 5;

const STAFF_CHARACTER = {
  id: 1,
  name: 'Archivist',
  character_id: 700,
  profile_picture_url: null,
  primary_persona_id: 700,
  active_persona_id: 700,
  unread_narrative_count: 0,
  lifecycle_state: 'ALIVE',
  roster_type: 'Active',
  character_type: 'PC',
};

const paginated = <T>(results: T[]) => ({
  count: results.length,
  next: null,
  previous: null,
  results,
});

function trackErrors(page: Page): string[] {
  const errors: string[] = [];
  page.on('console', (msg) => {
    if (msg.type() === 'error' && !/Failed to load resource/.test(msg.text())) {
      errors.push(msg.text());
    }
  });
  page.on('pageerror', (err) => errors.push(String(err)));
  return errors;
}

// --- the map: 8 x 6 cells of 10 pips, land with a water margin ----------------------
const REGION = {
  id: 1,
  name: 'Umbral Isle',
  area: null,
  area_name: '',
  anchor_x: 0,
  anchor_y: 0,
  width_cells: 8,
  height_cells: 6,
  pips_per_cell: 10,
  created_at: '2026-10-12T00:00:00Z',
  latest_upload: {
    id: 1,
    file_name: 'umbral.map',
    byte_size: 12,
    generator_version: '1.154.0',
    source_width_px: 1200,
    source_height_px: 900,
    uploaded_by_name: 'staff',
    uploaded_at: '2026-10-12T00:00:00Z',
    rasterized_at: '2026-10-12T00:00:00Z',
  },
};

const X0 = 3;
const X1 = 76;
const Y0 = 3;
const Y1 = 56;
const MID_X = 40;
const MID_Y = 30;
const isLand = (x: number, y: number) => x >= X0 && x <= X1 && y >= Y0 && y <= Y1;
const terrainAt = (x: number, y: number): string => {
  if (!isLand(x, y)) return 'water';
  if ((x * 7 + y * 3) % 23 < 5) return 'forest';
  if (y < 12) return 'hill';
  return 'plain';
};
const PIPS: [number, number, string, boolean][] = [];
for (let y = 0; y < 60; y += 1) {
  for (let x = 0; x < 80; x += 1) PIPS.push([x, y, terrainAt(x, y), false]);
}
const box = (x0: number, y0: number, x1: number, y1: number): [number, number][] => {
  const out: [number, number][] = [];
  for (let y = y0; y <= y1; y += 1) for (let x = x0; x <= x1; x += 1) out.push([x, y]);
  return out;
};

let nextArea = 100;
let nextTitle = 1000;
const footprints: Record<string, unknown>[] = [];
const add = (
  name: string,
  level: number,
  levelDisplay: string,
  parent: number | null,
  pips: [number, number][],
  holder: number,
  seat: [number, number] | null = null
): number => {
  nextArea += 1;
  nextTitle += 1;
  footprints.push({
    area_id: nextArea,
    name,
    level,
    level_display: levelDisplay,
    parent_id: parent,
    realm_id: REALM_ID,
    holder_org_id: holder,
    holder_name: `House ${holder}`,
    title_id: nextTitle,
    seat,
    pips,
    charters: [],
  });
  return nextArea;
};

const empire = add('The Umbral Empire', 65, 'Empire', null, box(X0, Y0, X1, Y1), 1);
const kingdoms = [
  { name: 'Vestyr', x0: X0, x1: MID_X - 1, holder: 2 },
  { name: 'Norbyria', x0: MID_X, x1: X1, holder: 3 },
];
const duchyNames = [
  ['Carradyn', 'Hollin'],
  ['Saltreach', 'Aldmoor'],
];
const countyNames = [
  ['Aberwen', 'Brack', 'Corwen', 'Dunmere', 'Eskby', 'Fallow'],
  ['Greythorn', 'Harrowgate', 'Ivel', 'Jessop', 'Kestrel', 'Lorne'],
];
const baronyNames = [
  ['Kingsport', 'Lowfen', 'Marrow', 'Nettle', 'Oxgate', 'Pell'],
  ['Quarry', 'Redwater', 'Stile', 'Thornby', 'Underhill', 'Vane'],
];
kingdoms.forEach((k, ki) => {
  const kingdom = add(k.name, 60, 'Kingdom', empire, box(k.x0, Y0, k.x1, Y1), k.holder);
  [
    [Y0, MID_Y - 1],
    [MID_Y, Y1],
  ].forEach(([y0, y1], di) => {
    const holder = 10 + ki * 2 + di;
    const duchy = add(duchyNames[ki][di], 56, 'Duchy', kingdom, box(k.x0, y0, k.x1, y1), holder);
    // three counties: the west half, and the east half split north and south
    const midX = Math.floor((k.x0 + k.x1) / 2);
    const midY = Math.floor((y0 + y1) / 2);
    const parts: [number, number, number, number][] = [
      [k.x0, y0, midX, y1],
      [midX + 1, y0, k.x1, midY],
      [midX + 1, midY + 1, k.x1, y1],
    ];
    parts.forEach(([cx0, cy0, cx1, cy1], ci) => {
      const index = di * 3 + ci;
      const seat: [number, number] = [
        Math.floor((cx0 + cx1) / 2) + 2,
        Math.floor((cy0 + cy1) / 2) + 3,
      ];
      const county = add(
        countyNames[ki][index],
        53,
        'County',
        duchy,
        box(cx0, cy0, cx1, cy1),
        holder,
        seat
      );
      add(baronyNames[ki][index], 40, 'Barony', county, [seat], holder, seat);
    });
  });
});

const PIPS_PAYLOAD = {
  region: REGION,
  terrains: ['water', 'plain', 'forest', 'hill'],
  pips: PIPS,
  footprints,
  landless_titles: [],
};

async function mockApi(page: Page) {
  await page.route('**/api/**', async (route) => {
    const p = new URL(route.request().url()).pathname;
    if (p === '/api/user/') {
      return route.fulfill({
        json: {
          id: 1,
          username: 'archivist',
          display_name: 'Archivist',
          email: '',
          email_verified: true,
          last_login: null,
          can_create_characters: false,
          is_staff: true,
          is_gm: false,
          available_characters: [],
          pending_applications: [],
          selected_entry_id: 1,
          selected_entry: STAFF_CHARACTER,
        },
      });
    }
    if (p === '/api/roster/entries/mine/') return route.fulfill({ json: [STAFF_CHARACTER] });
    if (p === '/api/world-builder/areas/grants/')
      return route.fulfill({ json: { is_staff: true, grants: [] } });
    if (p === '/api/world-builder/region-maps/')
      return route.fulfill({ json: [{ id: 1, name: 'Umbral Isle' }] });
    if (p === '/api/world-builder/region-maps/1/pips/')
      return route.fulfill({ json: PIPS_PAYLOAD });
    if (p === '/api/almanach/realms/')
      return route.fulfill({ json: paginated([{ id: REALM_ID, name: 'Umbral Empire' }]) });
    if (p === `/api/almanach/realms/${REALM_ID}/ladder/`)
      return route.fulfill({ json: { rows: [], unclaimed_by_tier: {} } });
    const arrays = [
      '/api/magic/character-resonances/',
      '/api/precapture-consent-requests/',
      '/api/items/makeover-requests/',
      '/api/gm/summon-offers/',
      '/api/ceremonies/seance-offers/',
      '/api/ceremonies/conversion-offers/',
      '/api/magic/rituals/sessions/',
      '/api/personas/',
      '/api/world-builder/areas/unfiled-rooms/',
    ];
    if (arrays.includes(p)) return route.fulfill({ json: [] });
    if (p === '/api/interactions/') return route.fulfill({ json: { results: [], next: null } });
    return route.fulfill({ json: paginated([]) });
  });
}

test.describe('Region map: names by tier and county lines', () => {
  test.beforeEach(async ({ page }) => {
    await mockApi(page);
    await page.setViewportSize({ width: 1440, height: 1000 });
  });

  test('All draws every county line and names each tier in its own style', async ({ page }) => {
    const errors = trackErrors(page);
    const viewport = page.getByTestId('region-map-viewport');
    await page.goto('/staff/world-builder/map/1');
    await expect(page.getByRole('heading', { name: 'Umbral Isle' })).toBeVisible();
    await expect(viewport).toHaveAttribute('data-map-view', 'all');
    // the twelve counties carry their lines in All
    await expect(viewport).toHaveAttribute('data-county-lines', '12');
    await page.screenshot({ path: shot('1-all-fit.png'), fullPage: true });

    const plus = page.getByRole('button', { name: '+', exact: true });
    for (let i = 0; i < 3; i += 1) await plus.click();
    await page.screenshot({ path: shot('2-all-closer.png'), fullPage: true });
    for (let i = 0; i < 3; i += 1) await plus.click();
    await page.screenshot({ path: shot('3-all-closest.png'), fullPage: true });

    // County off: no county lines
    await page.getByRole('button', { name: 'County', exact: true }).click();
    await expect(viewport).toHaveAttribute('data-county-lines', '0');
    expect(errors).toEqual([]);
  });
});
