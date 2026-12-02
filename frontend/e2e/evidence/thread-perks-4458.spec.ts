import { readFileSync, writeFileSync } from 'node:fs';
import { Socket } from 'node:net';

import {
  test,
  expect,
  type Browser,
  type Locator,
  type Page,
  type TestInfo,
} from '@playwright/test';

/**
 * Review evidence for #4458 (thread perks), against a live server (no mocked /api/**), run by
 * `just shot --spec e2e/evidence/thread-perks-4458.spec.ts` on the `rt_4458` database.
 *
 * Needs the rows `integration_tests.live_seeds.seed_thread_perks_spec` writes (the coordinator
 * writes its result to the JSON file named by THREAD_PERKS_SEED, default
 * /tmp/thread-perks-seed.json), and the seed run again before every run of this spec: the imbue
 * frame climbs the main thread from level 22 to 30, and the seed is what puts it back.
 *
 * The account e2e_test_account plays three characters, each with a Stamina thread at level 22:
 * Tamsin Vale (the main one: 30 perk points earned, 13 spent, two perks held, four offered), Wren
 * Holloway (a scene is running in her room, so her refund is refused) and Odo Marsh (holds a perk
 * and its upgrade, so the perk's refund is refused). The thread pages scope by the thread's owner,
 * so each of the three opens whichever character the account has selected.
 *
 * One named PNG per frame, each written to the test's own output folder, which `just shot` lists
 * when the run ends. The first tests only read. The last three change the main thread, in this
 * order: a buy and a refund on the web, the same on telnet (its transcript is written beside the
 * PNGs), then the imbue. Run the seed again before every run.
 */

const ACCOUNT = 'e2e_test_account';
const PASSWORD = 'TestPass123!';
const VIEWPORT = { width: 1440, height: 900 };

interface Seed {
  main_name: string;
  main_roster_entry_id: number;
  main_character_id: number;
  main_thread_id: number;
  owned_holding_id: number;
  inactive_holding_id: number;
  perk_small_id: number;
  perk_inactive_id: number;
  perk_capability_id: number;
  perk_upgrade_id: number;
  perk_resonance_three_id: number;
  perk_costly_id: number;
  perk_level_thirty_id: number;
  imbue_amount: number;
  scene_name: string;
  scene_character_id: number;
  scene_thread_id: number;
  scene_holding_id: number;
  upgrade_name: string;
  upgrade_character_id: number;
  upgrade_thread_id: number;
  upgrade_base_holding_id: number;
  upgrade_holding_id: number;
  staff_username: string;
  staff_password: string;
}

// The invented names the seed writes (their angle quotes mark them as placeholders).
const CUSTOM_NAME = '‹custom name›';
const SECOND_CUSTOM_NAME = '‹second custom name›';
const CAPABILITY_PERK = '‹capability perk›';
const LEVEL_THIRTY_PERK = '‹level 30 perk›';
const RESONANCE_TWO = '‹resonance two›';
const RESONANCE_THREE = '‹resonance three›';
const BOUGHT_NAME = '‹name she gives it›';
const BOUGHT_DESCRIPTION = '‹how it looks on her›';
const TELNET_NAME = 'telnet name';

function readSeed(): Seed {
  return JSON.parse(
    readFileSync(process.env.THREAD_PERKS_SEED ?? '/tmp/thread-perks-seed.json', 'utf8')
  ) as Seed;
}

async function logIn(page: Page, username: string, password: string) {
  await page.goto('/login');
  await page.getByPlaceholder('Username or Email').fill(username);
  await page.getByPlaceholder('Password').fill(password);
  await page.getByRole('button', { name: 'Log In', exact: true }).click();
  await page.waitForURL((url) => !url.pathname.startsWith('/login'), { timeout: 15000 });
}

/** A fresh browser context signed in as one account, so each account reads on its own. */
async function signedInPage(browser: Browser, username: string, password: string): Promise<Page> {
  const context = await browser.newContext({ viewport: VIEWPORT });
  const page = await context.newPage();
  await logIn(page, username, password);
  return page;
}

/** One PNG of `target` (the page when none is given), named for the frame it shows. */
async function shot(
  testInfo: TestInfo,
  name: string,
  target: Page | Locator,
  options: { fullPage?: boolean } = {}
) {
  const path = testInfo.outputPath(name);
  if ('goto' in target) {
    await target.screenshot({ path, fullPage: options.fullPage ?? false });
  } else {
    await target.screenshot({ path });
  }
}

/** The thread page with its Perks panel loaded; returns the panel. */
async function openThread(page: Page, threadId: number): Promise<Locator> {
  await page.goto(`/threads/${threadId}`);
  const panel = page.getByTestId('thread-perks-panel');
  await expect(panel).toBeVisible({ timeout: 20000 });
  await expect(panel.getByTestId('thread-perk-points')).toBeVisible();
  return panel;
}

/** One owned perk's row on the Perks panel. */
function ownedRow(panel: Locator, holdingId: number): Locator {
  return panel.getByTestId(`thread-perk-owned-${holdingId}`);
}

/** One offered perk's row on the Perks panel. */
function availableRow(panel: Locator, perkId: number): Locator {
  return panel.getByTestId(`thread-perk-available-${perkId}`);
}

/** Opens a refund dialog on an owned perk and returns it. */
async function openRefund(page: Page, panel: Locator, holdingId: number): Promise<Locator> {
  await ownedRow(panel, holdingId).getByRole('button', { name: 'Refund', exact: true }).click();
  const dialog = page.getByTestId('thread-perk-refund-dialog');
  await expect(dialog).toBeVisible();
  return dialog;
}

/** A telnet session on the shot server: say a line, then wait for the text that answers it. */
class Telnet {
  private heard = '';
  private readonly socket = new Socket();

  async open(port: number): Promise<void> {
    this.socket.on('data', (chunk) => {
      this.heard += chunk.toString('latin1');
    });
    await new Promise<void>((resolve, reject) => {
      this.socket.once('error', reject);
      this.socket.connect(port, '127.0.0.1', () => resolve());
    });
    await this.pause(1500);
  }

  pause(ms: number): Promise<void> {
    return new Promise((resolve) => setTimeout(resolve, ms));
  }

  /** Sends *line* and returns what the server said, once it holds *until* (30 seconds at most). */
  async say(line: string, until: string): Promise<string> {
    const from = this.heard.length;
    this.socket.write(`${line}\r\n`);
    for (let waited = 0; waited < 30000; waited += 250) {
      if (this.heard.slice(from).includes(until)) break;
      await this.pause(250);
    }
    return this.heard.slice(from);
  }

  /** Everything heard, with colour codes and telnet negotiation bytes removed. */
  transcript(): string {
    return this.heard
      .replace(new RegExp(`${String.fromCharCode(27)}\\[[0-9;]*m`, 'g'), '')
      .replace(/[^\n\r\t\u0020-\u007e]/g, '')
      .replace(/\r/g, '');
  }

  close(): void {
    this.socket.destroy();
  }
}

test.use({ viewport: VIEWPORT });

test.describe('Thread perks (#4458)', () => {
  test.setTimeout(120000);

  test('the thread page lists owned and offered perks with their counters', async ({
    browser,
  }, testInfo) => {
    const seed = readSeed();
    const page = await signedInPage(browser, ACCOUNT, PASSWORD);
    const panel = await openThread(page, seed.main_thread_id);

    const counters = panel.getByTestId('thread-perk-points');
    await expect(counters).toContainText('30 perk points earned');
    await expect(counters).toContainText('13 perk points spent');
    await expect(counters).toContainText('17 perk points free');
    await expect(panel.getByRole('heading', { name: 'Perks', exact: true })).toBeVisible();
    await expect(panel.getByRole('heading', { name: 'Owned', exact: true })).toBeVisible();
    await expect(panel.getByRole('heading', { name: 'Available', exact: true })).toBeVisible();

    // The held perk of the second resonance is inactive: the thread has 6 of the 8 points it needs.
    const inactive = ownedRow(panel, seed.inactive_holding_id);
    await expect(inactive).toContainText(SECOND_CUSTOM_NAME);
    await expect(inactive.getByTestId('thread-perk-inactive-reason')).toContainText(
      `This perk needs 8 points of ${RESONANCE_TWO}. This thread has 6 points.`
    );

    // Offered: the capability and the upgrade can be bought, the other two say why not.
    const capability = availableRow(panel, seed.perk_capability_id);
    await expect(capability).toContainText(CAPABILITY_PERK);
    await expect(capability.getByRole('button', { name: 'Buy' })).toBeVisible();
    const upgrade = availableRow(panel, seed.perk_upgrade_id);
    await expect(upgrade.getByTestId('thread-perk-requires')).toHaveText(`Requires ${CUSTOM_NAME}`);
    await expect(upgrade.getByRole('button', { name: 'Buy' })).toBeVisible();
    const third = availableRow(panel, seed.perk_resonance_three_id);
    await expect(third.getByTestId('thread-perk-need')).toContainText(
      `This perk needs 10 points of ${RESONANCE_THREE}. This thread has 4 points.`
    );
    await expect(third.getByRole('button', { name: 'Buy' })).toHaveCount(0);
    const costly = availableRow(panel, seed.perk_costly_id);
    await expect(costly.getByTestId('thread-perk-short')).toContainText('3 perk points short.');
    await expect(costly.getByRole('button', { name: 'Buy' })).toHaveCount(0);
    // The level 30 perk is not offered to a level 22 thread.
    await expect(panel).not.toContainText(LEVEL_THIRTY_PERK);

    await shot(testInfo, '01-thread-page-perks-panel.png', page, { fullPage: true });
    await page.context().close();
  });

  test('buying a perk opens a dialog with the staff text, two fields and the cost', async ({
    browser,
  }, testInfo) => {
    const seed = readSeed();
    const page = await signedInPage(browser, ACCOUNT, PASSWORD);
    const panel = await openThread(page, seed.main_thread_id);

    await availableRow(panel, seed.perk_capability_id).getByRole('button', { name: 'Buy' }).click();
    const dialog = page.getByTestId('thread-perk-dialog');
    await expect(dialog).toBeVisible();
    await dialog.getByLabel('Custom name').fill('‹my name for it›');
    await dialog.getByLabel('Custom description').fill('‹my own description of it›');
    await expect(dialog).toContainText('Costs 6 perk points');
    await expect(dialog).toContainText('17 perk points free');
    await expect(dialog.getByTestId('thread-perk-guidance')).toBeVisible();

    // The Buy button is never pressed: the later frames start from the seeded holdings.
    await shot(testInfo, '02-buy-dialog.png', dialog);

    await dialog.getByRole('button', { name: 'Cancel' }).click();
    await expect(dialog).toBeHidden();
    await page.context().close();
  });

  test('an owned perk can have its name and look edited', async ({ browser }, testInfo) => {
    const seed = readSeed();
    const page = await signedInPage(browser, ACCOUNT, PASSWORD);
    const panel = await openThread(page, seed.main_thread_id);

    await ownedRow(panel, seed.owned_holding_id)
      .getByRole('button', { name: 'Edit name and look' })
      .click();
    const dialog = page.getByTestId('thread-perk-dialog');
    await expect(dialog).toBeVisible();
    await expect(dialog.getByLabel('Custom name')).toHaveValue(CUSTOM_NAME);
    await shot(testInfo, '02b-edit-dialog.png', dialog);

    await dialog.getByRole('button', { name: 'Cancel' }).click();
    await expect(dialog).toBeHidden();
    await page.context().close();
  });

  test('a refund shows what comes back and what it costs', async ({ browser }, testInfo) => {
    const seed = readSeed();
    const page = await signedInPage(browser, ACCOUNT, PASSWORD);
    const panel = await openThread(page, seed.main_thread_id);

    const dialog = await openRefund(page, panel, seed.inactive_holding_id);
    await expect(dialog.getByTestId('thread-perk-refund-points')).toContainText(
      '12 perk points come back'
    );
    await expect(dialog.getByTestId('thread-perk-refund-cost')).toContainText(
      'Costs 1 action point'
    );
    // Cancel, not Refund: the main thread keeps its perks for the frames after this one.
    await shot(testInfo, '03a-refund-dialog.png', dialog);

    await dialog.getByRole('button', { name: 'Cancel' }).click();
    await expect(dialog).toBeHidden();
    await page.context().close();
  });

  test('a refund is refused while a scene is running in her room', async ({
    browser,
  }, testInfo) => {
    const seed = readSeed();
    const page = await signedInPage(browser, ACCOUNT, PASSWORD);
    const panel = await openThread(page, seed.scene_thread_id);

    const dialog = await openRefund(page, panel, seed.scene_holding_id);
    await dialog.getByTestId('thread-perk-refund-confirm').click();
    await expect(dialog.getByRole('alert')).toContainText(
      'A perk cannot be refunded during a scene.'
    );
    // The dialog has two Close buttons: its footer's and the corner one.
    await expect(dialog.getByRole('button', { name: 'Close' }).first()).toBeVisible();
    await shot(testInfo, '03b-refund-refused-in-a-scene.png', dialog);

    await page.context().close();
  });

  test('a refund is refused while a held perk is an upgrade of it', async ({
    browser,
  }, testInfo) => {
    const seed = readSeed();
    const page = await signedInPage(browser, ACCOUNT, PASSWORD);
    const panel = await openThread(page, seed.upgrade_thread_id);

    const dialog = await openRefund(page, panel, seed.upgrade_base_holding_id);
    await dialog.getByTestId('thread-perk-refund-confirm').click();
    await expect(dialog.getByRole('alert')).toContainText(
      `${seed.upgrade_name} requires this perk. Refund ${seed.upgrade_name} first.`
    );
    await shot(testInfo, '03c-refund-refused-by-an-upgrade.png', dialog);

    await page.context().close();
  });

  test('the character sheet lists the held perks under Perks', async ({ browser }, testInfo) => {
    const seed = readSeed();
    const page = await signedInPage(browser, ACCOUNT, PASSWORD);
    // The held perks sit in the sheet's Ties section, which `section=ties` opens.
    await page.goto(`/characters/${seed.main_roster_entry_id}?section=ties`);
    const group = page.getByTestId(`held-perks-thread-${seed.main_thread_id}`);
    await expect(group).toBeVisible({ timeout: 20000 });
    await expect(group.getByTestId('held-perk')).toHaveCount(2);
    await expect(group).toContainText(CUSTOM_NAME);

    // The section's own "Perks" heading sits above the group, so the shot is of its parent.
    const section = group.locator('xpath=..');
    await section.scrollIntoViewIfNeeded();
    await shot(testInfo, '05-sheet-held-perks.png', section);

    await page.context().close();
  });

  test('staff edit a perk, its points per level and the refund cost in admin', async ({
    browser,
  }, testInfo) => {
    const seed = readSeed();
    const page = await signedInPage(browser, seed.staff_username, seed.staff_password);

    await page.goto(`/admin/arxii/threadperk/${seed.perk_inactive_id}/change/`);
    await expect(page.locator('#threadperk_form')).toBeVisible({ timeout: 20000 });
    await expect(page.locator('body')).toContainText('12 perk points');
    await shot(testInfo, '06-admin-thread-perk-form.png', page, { fullPage: true });

    await page.goto('/admin/arxii/modifierlevelbaseline/?lane__exact=thread_perk_points');
    await expect(page.locator('#changelist')).toBeVisible({ timeout: 20000 });
    await shot(testInfo, '07-admin-perk-point-baselines.png', page, { fullPage: true });

    await page.goto('/admin/arxii/threadperkconfig/1/change/');
    await expect(page.locator('#threadperkconfig_form')).toBeVisible({ timeout: 20000 });
    await expect(page.locator('#id_refund_ap_cost')).toHaveValue('1');
    await shot(testInfo, '08-admin-thread-perk-settings.png', page, { fullPage: true });

    await page.context().close();
  });

  // From here the tests change the main thread. The seed gives it 30 points earned and 13 spent,
  // and the capability perk costs 6, so a buy leaves 19 spent and 11 free.
  test('she buys a perk with her own name on the web, then refunds it', async ({
    browser,
  }, testInfo) => {
    const seed = readSeed();
    const page = await signedInPage(browser, ACCOUNT, PASSWORD);
    const panel = await openThread(page, seed.main_thread_id);
    const counters = panel.getByTestId('thread-perk-points');

    await availableRow(panel, seed.perk_capability_id).getByRole('button', { name: 'Buy' }).click();
    const dialog = page.getByTestId('thread-perk-dialog');
    await dialog.getByLabel('Custom name').fill(BOUGHT_NAME);
    await dialog.getByLabel('Custom description').fill(BOUGHT_DESCRIPTION);
    await dialog.getByTestId('thread-perk-submit').click();
    await expect(dialog).toBeHidden();

    await expect(counters).toContainText('19 perk points spent');
    await expect(counters).toContainText('11 perk points free');
    const bought = panel
      .getByTestId('thread-perks-owned')
      .getByTestId(/^thread-perk-owned-\d+$/)
      .filter({ hasText: BOUGHT_NAME });
    await expect(bought).toBeVisible();
    await expect(bought.getByTestId('thread-perk-custom-description')).toHaveText(
      BOUGHT_DESCRIPTION
    );
    await expect(bought).toContainText(CAPABILITY_PERK);
    await expect(availableRow(panel, seed.perk_capability_id)).toHaveCount(0);
    await shot(testInfo, '02c-after-buy.png', page, { fullPage: true });

    await bought.getByRole('button', { name: 'Refund', exact: true }).click();
    const refund = page.getByTestId('thread-perk-refund-dialog');
    await expect(refund.getByTestId('thread-perk-refund-points')).toContainText(
      '6 perk points come back'
    );
    await refund.getByTestId('thread-perk-refund-confirm').click();
    await expect(refund).toBeHidden();
    await expect(counters).toContainText('13 perk points spent');
    await expect(counters).toContainText('17 perk points free');
    await expect(availableRow(panel, seed.perk_capability_id)).toBeVisible();
    await expect(panel.getByTestId('thread-perks-owned')).not.toContainText(BOUGHT_NAME);
    await shot(testInfo, '03d-after-refund.png', page, { fullPage: true });
    await page.context().close();
  });

  test('telnet buys and refunds the same perk', async () => {
    const testInfo = test.info();
    const seed = readSeed();
    const telnet = new Telnet();
    await telnet.open(Number(process.env.ARX_PORT_BASE ?? 4100));
    try {
      await telnet.say(`connect ${ACCOUNT} ${PASSWORD}`, '\n');
      await telnet.pause(3000);
      await telnet.say(`ic ${seed.main_name}`, '\n');
      await telnet.pause(3000);

      const before = await telnet.say('threads perks Stamina', 'perk points free');
      expect(before).toContain('30 perk points earned');
      expect(before).toContain('17 perk points free');

      const buy = await telnet.say(
        `threads perk buy Stamina = ${seed.perk_capability_id}/${TELNET_NAME}`,
        'Bought'
      );
      expect(buy).toContain(`Bought ${TELNET_NAME}.`);
      const held = await telnet.say('threads perks Stamina', 'perk points free');
      expect(held).toContain('19 perk points spent');
      expect(held).toContain('11 perk points free');
      expect(held).toContain(TELNET_NAME);

      const refund = await telnet.say(
        `threads perk refund Stamina = ${seed.perk_capability_id}`,
        'come back'
      );
      expect(refund).toContain('6 perk points come back.');
      const after = await telnet.say('threads perks Stamina', 'perk points free');
      expect(after).toContain('13 perk points spent');
      expect(after).toContain('17 perk points free');
    } finally {
      writeFileSync(testInfo.outputPath('09-telnet-buy-and-refund.txt'), telnet.transcript());
      telnet.close();
    }
  });

  // Last: the imbue changes the main thread (level 22 to 30, 50 perk points earned), and the seed
  // has to be run again before anything reads the main thread's panel after it.
  test('an imbue climbs to level 30, earns perk points and opens new perks', async ({
    browser,
  }, testInfo) => {
    const seed = readSeed();
    const page = await signedInPage(browser, ACCOUNT, PASSWORD);
    await openThread(page, seed.main_thread_id);

    const imbue = page.getByTestId('imbue-panel');
    await expect(imbue).toBeVisible();
    // The amount is a stepper that starts at 1, so the seed leaves only a few points of the
    // climb to press for.
    await expect(imbue.getByTestId('imbue-amount')).toHaveText('1');
    for (let i = 1; i < seed.imbue_amount; i += 1) {
      await imbue.getByTestId('imbue-increment').click();
    }
    await expect(imbue.getByTestId('imbue-amount')).toHaveText(String(seed.imbue_amount));
    await imbue.getByTestId('imbue-button').click();

    const result = imbue.getByTestId('imbue-result');
    await expect(result).toContainText('perk points earned.', { timeout: 30000 });
    await expect(result.getByTestId('imbue-new-perks-open')).toHaveText(
      'New perks are open on this thread.'
    );
    await expect(result.getByTestId('imbue-levels-gained')).toContainText('level 30');
    await shot(testInfo, '04-imbue-result.png', imbue);

    // The perks panel under it now offers the level 30 perk.
    const panel = page.getByTestId('thread-perks-panel');
    await expect(panel).toContainText(LEVEL_THIRTY_PERK);
    await page.context().close();
  });
});
