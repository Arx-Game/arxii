import { readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';

import { test, expect, type Page, type TestInfo } from '@playwright/test';

/**
 * The road from applying for a roster character to withdrawing (#5751), against a live
 * server (no mocked /api/**). Runs with `--config e2e.backend.config.ts`.
 *
 * Needs the rows `integration_tests.live_seeds.seed_roster_application_spec` writes (the
 * real-test workflow seeds them after the server starts and writes them to the JSON file
 * named by ROSTER_APPLICATION_SEED): a character on offer, an applicant one character short
 * of full slots, another player, a staff account and an account with an unverified address.
 *
 * The mails are read from the server's own log. With DEBUG on, the server prints every mail
 * there (SERVER_LOG_DIR, by default src/server/logs). The staff mail goes to the addresses
 * in STAFF_NOTIFICATION_EMAILS, which the workflow sets to the two in STAFF_ADDRESSES.
 *
 * The expected results come from issue #5751: the server takes 50 to 2000 characters, only
 * the player who applied can withdraw, and an unverified address leads to
 * /register/verify-email.
 */

const STAFF_ADDRESSES = 'warden@example.com, steward@example.com';
const SENTENCE = 'Her quarrel with the harbor guild is the story I would most like to play out. ';

interface Seed {
  player_password: string;
  applicant_username: string;
  other_username: string;
  staff_username: string;
  staff_password: string;
  unverified_username: string;
  unverified_email: string;
  entry_id: number;
  character_name: string;
}

const readSeed = (): Seed =>
  JSON.parse(
    readFileSync(process.env.ROSTER_APPLICATION_SEED ?? '/tmp/roster-application-seed.json', 'utf8')
  ) as Seed;

/** A text of exactly `length` characters that neither starts nor ends with a space. */
const textOf = (length: number) => `${SENTENCE.repeat(40).slice(0, length - 1)}.`;

/** Writes one reading into the run's log, so that an evidence answer can quote it. */
const seen = (label: string, value: unknown) => {
  console.log(`[seen] ${label}: ${JSON.stringify(value)}`);
};

/** One picture of the whole page, once it has loaded and no toast covers a button. */
async function shoot(page: Page, info: TestInfo, name: string) {
  await page.waitForLoadState('networkidle');
  await expect(page.locator('[data-sonner-toast]')).toHaveCount(0, { timeout: 15_000 });
  await page.screenshot({
    path: info.outputPath(`${name}.png`),
    fullPage: true,
    animations: 'disabled',
  });
}

/** How many mails with this subject the server has sent to `to`, over all its log files. */
function mailsSent(subject: string, to: string): number {
  const folder = process.env.SERVER_LOG_DIR ?? '../src/server/logs';
  const log = readdirSync(folder)
    .filter((name) => name.startsWith('server.log'))
    .map((name) => readFileSync(join(folder, name), 'utf8'))
    .join('\n');
  // The headers of one mail stand on lines of their own: Subject, then From, then To.
  const headers = log.split('Subject: ').slice(1);
  return headers.filter((mail) => {
    const lines = mail.split('\n');
    const line = lines.slice(0, 5).find((text) => text.includes('To: '));
    return lines[0].trim() === subject && line?.split('To: ')[1].trim() === to;
  }).length;
}

async function submitLogin(page: Page, login: string, password: string) {
  await page.goto('/login');
  await page.getByPlaceholder('Username or Email').fill(login);
  await page.getByPlaceholder('Password').fill(password);
  await page.getByRole('button', { name: 'Log In', exact: true }).click();
}

async function logIn(page: Page, username: string, password: string) {
  await submitLogin(page, username, password);
  await page.waitForURL((url) => !url.pathname.startsWith('/login'), { timeout: 15000 });
}

test.describe('the road to a roster character (#5751)', () => {
  test('a player applies and withdraws, and staff follow it', async ({ page, browser }, info) => {
    test.setTimeout(120_000);
    const seed = readSeed();
    const character = `/characters/${seed.entry_id}`;
    const send = page.getByRole('button', { name: 'Send Application' });
    const withdraw = page.getByRole('button', { name: 'Withdraw' });
    const staffSubject = `[Arx II Staff] New Application: ${seed.character_name}`;
    const staffMailsBefore = mailsSent(staffSubject, STAFF_ADDRESSES);

    // The button is off at 2001 characters and on at 2000.
    await logIn(page, seed.applicant_username, seed.player_password);
    await page.goto(character);
    const text = page.getByPlaceholder('Why do you want to play this character?');
    await text.fill(textOf(2001));
    await expect(page.getByText('50 to 2000 characters. Written: 2001')).toBeVisible();
    await expect(send).toBeDisabled();
    seen('send button enabled at 2001 characters', await send.isEnabled());
    await shoot(page, info, '01-2001-characters');
    await text.fill(textOf(2000));
    await expect(page.getByText('50 to 2000 characters. Written: 2000')).toBeVisible();
    await expect(send).toBeEnabled();
    seen('send button enabled at 2000 characters', await send.isEnabled());
    await shoot(page, info, '02-2000-characters');

    // The player applies with those 2000 characters, and both staff addresses get the mail.
    await send.click();
    await expect(page.getByText(/^Application pending: submitted/)).toBeVisible();
    await expect(withdraw).toBeVisible();
    await shoot(page, info, '03-applied');
    await expect
      .poll(() => mailsSent(staffSubject, STAFF_ADDRESSES), { timeout: 10_000 })
      .toBe(staffMailsBefore + 1);
    seen(`mails "${staffSubject}" to ${STAFF_ADDRESSES}, before and after`, [
      staffMailsBefore,
      mailsSent(staffSubject, STAFF_ADDRESSES),
    ]);

    // The Hall's tile links to the page that has Withdraw.
    await page.goto('/');
    const tile = page.getByTestId('new-character-tile');
    const holder = tile.getByRole('listitem').filter({ hasText: seed.character_name });
    await expect(holder).toBeVisible();
    await shoot(page, info, '04-hall');
    await holder.getByRole('link', { name: 'Application pending' }).click();
    await expect(page).toHaveURL(character);
    await expect(withdraw).toBeVisible();
    seen("the Hall's link led to", new URL(page.url()).pathname);
    await shoot(page, info, '05-from-the-hall');

    // Another account on the same page is offered the form: no notice and no Withdraw.
    const other = await (await browser.newContext()).newPage();
    await logIn(other, seed.other_username, seed.player_password);
    await other.goto(character);
    await expect(other.getByRole('button', { name: 'Send Application' })).toBeVisible();
    await expect(other.getByText(/Application pending/)).toHaveCount(0);
    await expect(other.getByRole('button', { name: 'Withdraw' })).toHaveCount(0);
    seen('for another account: notices, Withdraw buttons', [
      await other.getByText(/Application pending/).count(),
      await other.getByRole('button', { name: 'Withdraw' }).count(),
    ]);
    await shoot(other, info, '06-another-account');
    await other.context().close();

    // Staff click the row in the inbox and land on the review page.
    const staff = await (await browser.newContext()).newPage();
    await logIn(staff, seed.staff_username, seed.staff_password);
    await staff.goto('/staff/inbox');
    const row = staff.getByRole('link').filter({
      hasText: `Application: ${seed.character_name}`,
    });
    await expect(row).toBeVisible();
    await shoot(staff, info, '07-staff-inbox');
    await row.click();
    await expect(staff).toHaveURL(/\/staff\/roster-applications\/\d+$/);
    await expect(staff.getByRole('heading', { name: 'Roster Application Review' })).toBeVisible();
    await expect(staff.getByText(seed.character_name)).toBeVisible();
    await expect(staff.getByRole('button', { name: 'Approve' })).toBeVisible();
    seen('the inbox row led to', new URL(staff.url()).pathname);
    await shoot(staff, info, '08-staff-review');

    // The player withdraws and gets the form back.
    await withdraw.click();
    await expect(
      page.getByText(`Withdraw the application for ${seed.character_name}?`)
    ).toBeVisible();
    await shoot(page, info, '09-withdraw-confirm');
    await page.getByRole('alertdialog').getByRole('button', { name: 'Withdraw' }).click();
    await expect(text).toBeVisible();
    await expect(page.getByText(/Application pending/)).toHaveCount(0);
    await shoot(page, info, '10-withdrawn');

    // The staff page names the withdrawal, and the inbox no longer lists the application.
    await staff.reload();
    await expect(staff.getByText('Withdrawal', { exact: true })).toBeVisible();
    await expect(staff.getByText('Withdrawn at', { exact: true })).toBeVisible();
    await expect(staff.getByText('Reviewed', { exact: true })).toHaveCount(0);
    await expect(staff.getByRole('button', { name: 'Approve' })).toHaveCount(0);
    const body = await staff.locator('main').innerText();
    seen('the staff page after the withdrawal', body.slice(body.indexOf('Withdrawal')));
    await shoot(staff, info, '11-staff-withdrawal');
    await staff.goto('/staff/inbox');
    await expect(staff.getByRole('heading', { name: 'Staff Inbox' })).toBeVisible();
    await expect(staff.getByText('Loading...')).toHaveCount(0);
    await expect(row).toHaveCount(0);
    await shoot(staff, info, '12-staff-inbox-after');
    await staff.context().close();
  });

  test('an unverified address leads to the page that sends the mail again', async ({
    page,
  }, info) => {
    const seed = readSeed();
    const count = () =>
      mailsSent('[Arx II] Please Confirm Your Email Address', seed.unverified_email);

    const beforeSignIn = count();
    const answer = page.waitForResponse((res) => res.url().endsWith('/auth/login'));
    await submitLogin(page, seed.unverified_email, seed.player_password);
    const response = await answer;
    const { data } = (await response.json()) as {
      data: { flows: { id: string; is_pending?: boolean }[] };
    };
    const pending = data.flows.filter((flow) => flow.is_pending).map((flow) => flow.id);
    seen('sign-in answered', { status: response.status(), pending });
    expect(response.status()).toBe(401);
    expect(pending).toEqual(['verify_email']);
    await expect(page).toHaveURL('/register/verify-email');
    seen('sign-in led to', new URL(page.url()).pathname);
    await shoot(page, info, '13-verify-email');

    const beforePress = count();
    await page.getByRole('button', { name: 'Resend Verification Email' }).click();
    await expect(page.getByText(/Verification email resent successfully/)).toBeVisible();
    await page.waitForTimeout(2000);
    const afterPress = count();
    seen('verification mails before the sign-in, before the press, after the press', [
      beforeSignIn,
      beforePress,
      afterPress,
    ]);
    await shoot(page, info, '14-mail-sent-again');
    expect(afterPress).toBe(beforePress + 1);
  });
});
