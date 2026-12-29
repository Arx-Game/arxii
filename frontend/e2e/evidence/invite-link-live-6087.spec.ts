import { expect, test, type Browser } from '@playwright/test';

/**
 * Review evidence for #6087, against a live server, run by hand with
 * `just shot --db rt_6087 --spec e2e/evidence/invite-link-live-6087.spec.ts`.
 *
 * Needs a staff account `invite_warden` and registration closed. Staff make a link with no
 * address; two people then sign up with it at the same moment, each from a browser of their own.
 */
const PASSWORD = 'LanternMeadow!853';

async function fillSignUp(browser: Browser, link: string, name: string) {
  const page = await (await browser.newContext()).newPage();
  await page.goto(link);
  await page.getByLabel('Username').fill(name);
  await page.getByLabel('Email').fill(`${name}@example.com`);
  await page.getByLabel('Password', { exact: true }).fill(PASSWORD);
  await page.getByLabel('Confirm Password').fill(PASSWORD);
  await expect(page.getByLabel('Invite Code')).not.toHaveValue('');
  await expect(page.getByRole('button', { name: /sign up with/i })).toHaveCount(0);
  return page;
}

test('one link, two people at once, one account', async ({ page, browser }, info) => {
  test.setTimeout(120_000);
  await page.goto('/login');
  await page.getByPlaceholder('Username or Email').fill('invite_warden');
  await page.getByPlaceholder('Password').fill('TestPass123!');
  await page.getByRole('button', { name: 'Log In', exact: true }).click();
  await page.waitForURL((url) => !url.pathname.startsWith('/login'));
  await page.goto('/staff/invites');
  const run = `t${Date.now() % 1_000_000}`;
  await page.getByLabel("Who it's for (optional)").fill(`Kit ${run}`);
  await page.getByRole('button', { name: 'Create Invite Link' }).click();
  const shown = page.getByText(/\/register\?invite=/);
  await expect(shown).toBeVisible();
  const link = (await shown.textContent())!;
  await page.screenshot({ path: info.outputPath('1-link-made.png') });

  const pages = [
    await fillSignUp(browser, link, `${run}a`),
    await fillSignUp(browser, link, `${run}b`),
  ];
  const answers = await Promise.all(
    pages.map(async (each) => {
      const answer = each.waitForResponse((r) => r.url().endsWith('/auth/signup'));
      await each.getByRole('button', { name: 'Register', exact: true }).click();
      return (await answer).status();
    })
  );
  // 401 is "made, now verify your address".
  expect([...answers].sort()).toEqual([401, 403]);
  const refused = pages[answers.indexOf(403)];
  await expect(pages[answers.indexOf(401)]).toHaveURL(/verify-email/);
  await expect(refused.getByText(/invite/i).last()).toBeVisible();
  await refused.screenshot({ path: info.outputPath('2-refused.png') });

  await page.reload();
  const winner = `${run}${'ab'[answers.indexOf(401)]}`;
  await expect(page.getByText(`Joined as ${winner}`)).toBeVisible();
  await page.screenshot({ path: info.outputPath('3-used.png') });
});
