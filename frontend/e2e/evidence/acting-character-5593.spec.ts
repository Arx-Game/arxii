import {
  test,
  expect,
  type Browser,
  type BrowserContext,
  type Page,
  type TestInfo,
} from '@playwright/test';

/**
 * Review evidence for #5593, against a live server (no mocked /api/**), run by
 * `RT_IDS=<json> just shot --db <seeded database> --spec e2e/evidence/acting-character-5593.spec.ts`.
 *
 * Needs the seed in the PR's Verification section: the account `twotabs` plays Kestrel (a
 * Sloop, 111 coppers) and Marlow (a Cog, 222 coppers); `solo` plays Wren (a Ketch, 333
 * coppers); `newcomer` plays nobody; `tablegm` runs a table with a public invite to Ysolde,
 * whom nobody plays. Kestrel's one asset is Bram the Fence and Marlow's is Old Tilda. Nobody
 * has an anima ritual, and each holds the resonances Hollow (Primal) and Ruin (Abyssal). The
 * seed prints the ids this reads from RT_IDS.
 *
 * Every expectation comes from the issue's Verification section, never from what the page
 * happens to print. The ritual test creates Marlow's ritual and the new account's test claims
 * the invite, so seed again before a second run.
 */

const VIEWPORT = { width: 1440, height: 1000 };
const PASSWORD = 'TestPass123!';
const WAIT_MS = 20_000;

test.use({ actionTimeout: WAIT_MS, navigationTimeout: 30_000 });
const REFUSAL = "That isn't one of your characters.";
const IDS = JSON.parse(process.env.RT_IDS ?? '{}') as {
  kestrel: number;
  kestrel_entry: number;
  marlow: number;
  marlow_entry: number;
  wren: number;
  wren_entry: number;
  ysolde: number;
  ysolde_entry: number;
  invite_code: string;
};

async function signIn(browser: Browser, username: string): Promise<BrowserContext> {
  const context = await browser.newContext({ viewport: VIEWPORT });
  const page = await context.newPage();
  await page.goto('/login');
  await page.getByPlaceholder('Username or Email').fill(username);
  await page.getByPlaceholder('Password').fill(PASSWORD);
  await page.getByRole('button', { name: 'Log In', exact: true }).click();
  await page.waitForURL((url) => !url.pathname.startsWith('/login'));
  await page.close();
  return context;
}

/** Every `X-Character-ID` a tab sends on its API requests, as the server receives it. */
function recordHeaders(page: Page): { url: string; acting: string | null }[] {
  const seen: { url: string; acting: string | null }[] = [];
  page.on('request', (request) => {
    const url = new URL(request.url());
    if (url.pathname.startsWith('/api/')) {
      seen.push({
        url: url.pathname + url.search,
        acting: request.headers()['x-character-id'] ?? null,
      });
    }
  });
  return seen;
}

/** Open the sheet's Estate section, where the property list is. */
async function openEstate(page: Page): Promise<void> {
  await page.getByRole('button', { name: 'Estate', exact: true }).click();
}

/** Open the sheet at `path`, go to Estate, and answer with the ships the tab was sent. */
async function shipsOn(
  page: Page,
  path: string
): Promise<{ acting: string | null; names: string[] }> {
  await page.goto(path);
  const [response] = await Promise.all([
    page.waitForResponse((r) => new URL(r.url()).pathname === '/api/ships/ships/', {
      timeout: WAIT_MS,
    }),
    openEstate(page),
  ]);
  expect(response.status()).toBe(200);
  const body = (await response.json()) as { results: { ship_type: { name: string } }[] };
  return {
    acting: response.request().headers()['x-character-id'] ?? null,
    names: body.results.map((ship) => ship.ship_type.name),
  };
}

/** Pick a character on its card in the Hall. The card's "Actions for" menu is a second button. */
async function pickInHall(page: Page, name: string): Promise<void> {
  await page.goto('/');
  await page
    .getByRole('button', { name: new RegExp(`^(?!Actions for).*${name}`) })
    .first()
    .click();
  // The pick is also saved on the account: let that finish before leaving the page.
  await page.waitForLoadState('networkidle');
}

async function shot(page: Page, testInfo: TestInfo, name: string): Promise<void> {
  await page.waitForLoadState('networkidle');
  await page.screenshot({ path: testInfo.outputPath(name), fullPage: true });
}

test('two tabs play two characters, and a new tab acts as the saved one', async ({
  browser,
}, testInfo) => {
  test.setTimeout(180_000);
  const context = await signIn(browser, 'twotabs');

  // Tab A plays Kestrel.
  const tabA = await context.newPage();
  await pickInHall(tabA, 'Kestrel');
  const kestrels = await shipsOn(tabA, `/characters/${IDS.kestrel_entry}`);
  expect(kestrels).toEqual({ acting: String(IDS.kestrel), names: ['Sloop'] });

  // Tab B picks Marlow, which also makes Marlow the account's saved selection.
  const tabB = await context.newPage();
  await pickInHall(tabB, 'Marlow');
  const marlows = await shipsOn(tabB, `/characters/${IDS.marlow_entry}`);
  expect(marlows).toEqual({ acting: String(IDS.marlow), names: ['Cog'] });

  // Tab A, reloaded after tab B's pick, is still Kestrel.
  const again = await shipsOn(tabA, `/characters/${IDS.kestrel_entry}`);
  expect(again).toEqual({ acting: String(IDS.kestrel), names: ['Sloop'] });
  console.log(`== tab A ships ${JSON.stringify(again)} | tab B ships ${JSON.stringify(marlows)}`);
  await shot(tabA, testInfo, '1a-tab-A-kestrel-sheet.png');
  await shot(tabB, testInfo, '1b-tab-B-marlow-sheet.png');

  // The market in both tabs: each tab's requests name its own character.
  const seenA = recordHeaders(tabA);
  const seenB = recordHeaders(tabB);
  await tabA.goto('/market');
  await tabB.goto('/market');
  await shot(tabA, testInfo, '1c-tab-A-kestrel-market.png');
  await shot(tabB, testInfo, '1d-tab-B-marlow-market.png');
  expect(seenA.length).toBeGreaterThan(0);
  expect(seenB.length).toBeGreaterThan(0);
  expect(new Set(seenA.map((r) => r.acting))).toEqual(new Set([String(IDS.kestrel)]));
  expect(new Set(seenB.map((r) => r.acting))).toEqual(new Set([String(IDS.marlow)]));
  console.log(
    `== market requests: tab A ${seenA.length} as ${IDS.kestrel}, tab B ${seenB.length} as ${IDS.marlow}`
  );

  // A third tab has no identity of its own, so it acts as the saved selection: Marlow.
  const tabC = await context.newPage();
  const fresh = await shipsOn(tabC, `/characters/${IDS.marlow_entry}`);
  expect(fresh.names).toEqual(['Cog']);
  console.log(`== new tab ships ${JSON.stringify(fresh)}`);
  await shot(tabC, testInfo, '2-new-tab-acts-as-saved-selection.png');

  // No page lists assets, so ask the running server for each tab's list, as apiFetch would.
  for (const [character, contact] of [
    [IDS.kestrel, 'Bram the Fence'],
    [IDS.marlow, 'Old Tilda'],
  ] as const) {
    const reply = await tabA.request.get('/api/assets/', {
      headers: { 'X-Character-ID': String(character) },
    });
    expect(reply.status()).toBe(200);
    const body = await reply.text();
    console.log(`== assets as ${character}: ${body}`);
    const others = ['Bram the Fence', 'Old Tilda'].filter((name) => name !== contact);
    expect(body).toContain(contact);
    for (const name of others) expect(body).not.toContain(name);
  }

  // A forged header: another account's character, then an id that names nobody.
  for (const forged of [IDS.wren, 999_999]) {
    const refused = await tabA.request.get('/api/ships/ships/', {
      headers: { 'X-Character-ID': String(forged) },
    });
    const body = (await refused.json()) as { detail: string };
    console.log(`== forged X-Character-ID ${forged}: ${refused.status()} ${JSON.stringify(body)}`);
    expect(refused.status()).toBe(403);
    expect(body.detail).toBe(REFUSAL);
  }

  // Tab A opens Marlow's sheet: the page is about Marlow, the tab still acts as Kestrel.
  const onAlt = recordHeaders(tabA);
  await tabA.goto(`/characters/${IDS.marlow_entry}`);
  await openEstate(tabA);
  await tabA.waitForLoadState('networkidle');
  const aboutMarlow = onAlt.filter((r) => r.url.includes(`character_sheet=${IDS.marlow}`));
  console.log(`== on Marlow's sheet in Kestrel's tab: ${JSON.stringify(aboutMarlow)}`);
  expect(aboutMarlow.length).toBeGreaterThan(0);
  expect(new Set(onAlt.map((r) => r.acting))).toEqual(new Set([String(IDS.kestrel)]));
  expect(onAlt.some((r) => r.url.startsWith('/api/ships/ships/'))).toBe(false);
  await shot(tabA, testInfo, '4-kestrel-tab-on-marlow-sheet.png');
});

test('an account with one character sees its pages', async ({ browser }, testInfo) => {
  test.setTimeout(120_000);
  const context = await signIn(browser, 'solo');
  const page = await context.newPage();
  const wrens = await shipsOn(page, `/characters/${IDS.wren_entry}`);
  expect(wrens).toEqual({ acting: String(IDS.wren), names: ['Ketch'] });
  await shot(page, testInfo, '5a-solo-sheet.png');
  await page.goto('/market');
  await shot(page, testInfo, '5b-solo-market.png');
});

test('a sheet page writes to the character it is about, not the one the tab plays', async ({
  browser,
}, testInfo) => {
  test.setTimeout(120_000);
  const context = await signIn(browser, 'twotabs');
  const page = await context.newPage();
  await pickInHall(page, 'Kestrel');
  await page.goto(`/characters/${IDS.marlow_entry}`);
  await page.getByRole('button', { name: 'Magic', exact: true }).click();
  const seen = recordHeaders(page);
  await page.getByTestId('anima-ritual-create-button').click();
  await page.getByTestId('field-name').fill('The Lantern Vigil');
  await page.getByTestId('field-description').fill('Marlow keeps a candle lit through the night.');
  await page.getByTestId('field-stat').selectOption({ label: 'Willpower' });
  await page.getByTestId('field-skill').selectOption({ label: 'Ritualism' });
  await page.getByTestId('create-primal-picker').getByRole('button', { name: 'Hollow' }).click();
  await shot(page, testInfo, '4b-kestrel-tab-creating-marlows-ritual.png');
  await page.getByTestId('anima-ritual-save-button').click();
  await expect(page.getByTestId('spellbook-anima-ritual')).toBeVisible();
  await shot(page, testInfo, '4c-marlows-sheet-shows-her-ritual.png');

  const ritualCalls = seen.filter((r) => r.url.startsWith('/api/magic/anima-ritual/'));
  console.log(`== anima ritual calls in Kestrel's tab: ${JSON.stringify(ritualCalls)}`);
  expect(ritualCalls.some((r) => r.url.includes('/define/'))).toBe(true);
  for (const call of ritualCalls) {
    expect(call.url).toContain(`character_sheet=${IDS.marlow}`);
    expect(call.acting).toBe(String(IDS.kestrel));
  }
  // Kestrel, whose tab it was, still has none.
  const rituals = async (sheet: number) =>
    (
      (await (await page.request.get(`/api/character-sheets/${sheet}/`)).json()) as {
        magic: { anima_ritual: { primal_resonance: string } | null };
      }
    ).magic.anima_ritual;
  expect((await rituals(IDS.marlow))?.primal_resonance).toBe('Hollow');
  expect(await rituals(IDS.kestrel)).toBeNull();
});

test('a new account claims an invite, is approved, and then has a character', async ({
  browser,
}, testInfo) => {
  test.setTimeout(180_000);
  const context = await signIn(browser, 'newcomer');
  const page = await context.newPage();
  const seen = recordHeaders(page);

  // Before anything: no character, and a page that lists per character is empty, not refused.
  const before = await page.request.get('/api/user/');
  expect(
    ((await before.json()) as { available_characters: unknown[] }).available_characters
  ).toEqual([]);
  const emptyShips = await page.request.get('/api/ships/ships/');
  expect(emptyShips.status()).toBe(200);
  expect(((await emptyShips.json()) as { results: unknown[] }).results).toEqual([]);

  // The invite link, as the GM would send it.
  await page.goto(`/invites/claim?code=${IDS.invite_code}`);
  await shot(page, testInfo, '6a-newcomer-invite-page.png');
  await page.getByRole('button', { name: 'Claim Invite' }).click();
  await expect(page.getByText('Application submitted.')).toBeVisible();
  await shot(page, testInfo, '6b-newcomer-claimed.png');
  expect(seen.every((r) => r.acting === null)).toBe(true);

  // The table's GM approves it from their queue.
  const gm = await signIn(browser, 'tablegm');
  const gmPage = await gm.newPage();
  await gmPage.goto('/');
  const csrf = (await gm.cookies()).find((c) => c.name === 'csrftoken')?.value ?? '';
  const queue = (await (await gmPage.request.get('/api/gm/queue/')).json()) as {
    results: { id: number }[];
  };
  expect(queue.results).toHaveLength(1);
  const approved = await gmPage.request.post(`/api/gm/queue/${queue.results[0].id}/approve/`, {
    headers: { 'X-CSRFToken': csrf },
    data: {},
  });
  console.log(`== GM approve: ${approved.status()} ${await approved.text()}`);
  expect(approved.status()).toBe(200);

  // The newcomer now has Ysolde, with no saved selection ever made.
  const after = (await (await page.request.get('/api/user/')).json()) as {
    available_characters: { id: number; name: string }[];
    selected_entry_id: number | null;
  };
  console.log(
    `== newcomer after approval: ${JSON.stringify(after.available_characters)} selected=${after.selected_entry_id}`
  );
  expect(after.available_characters.map((c) => c.id)).toEqual([IDS.ysolde]);
  await page.goto('/');
  await expect(page.getByRole('button', { name: /Ysolde/ }).first()).toBeVisible();
  await shot(page, testInfo, '6c-newcomer-hall-with-ysolde.png');
  await pickInHall(page, 'Ysolde');
  const ysoldes = await shipsOn(page, `/characters/${IDS.ysolde_entry}`);
  expect(ysoldes).toEqual({ acting: String(IDS.ysolde), names: [] });
  await shot(page, testInfo, '6d-newcomer-on-ysolde-sheet.png');
});
