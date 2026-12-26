import { expect, test, type Page, type TestInfo } from '@playwright/test';

import type { components } from '../../src/generated/api';
import { CHARACTER, mockRestRoutes } from '../support/gameHarness';

/**
 * Two player pages of the #5627 leftovers: labels in ordinary case, and no middle dot between
 * facts. Every `/api/**` call is answered here with made-up rows.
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

/** Answers one path, over whatever the harness answers. */
async function answer(page: Page, pathname: string, json: unknown) {
  await page.route(
    (url) => url.pathname === pathname,
    (route) => route.fulfill({ json })
  );
}

test('01 the mission journal', async ({ page }, info) => {
  const entry: Schemas['JournalEntry'] = {
    instance_id: 1,
    template_name: 'A made-up errand',
    status: 'active',
    current_node_key: 'start',
    is_contract_holder: true,
    deeds: [{ node_key: 'gate', outcome_name: 'Success' } as Schemas['JournalDeed']],
    summary: 'A made-up summary.',
    epilogue: '',
    current_node_flavor: 'The gate is shut.',
    compass_rooms: ['Lantern Row Inn', 'Merchants Guildhall'],
    compass_anywhere: false,
    pending_invites: [],
    participant_count: 1,
    tale: null,
    can_tell_tale: true,
    last_unseen_count: 0,
  };
  await mockRestRoutes(page, { availableCharacters: [CHARACTER] });
  await answer(page, '/api/missions/journal/', pageOf([entry]));
  await answer(page, '/api/missions/journal/pending-invites/', []);
  await answer(page, '/api/missions/journal/opportunities/', {
    here: [],
    nearby: [],
    your_organizations: [],
  });
  await page.goto('/missions/journal');
  await expect(page.getByTestId('journal-compass')).toHaveText(
    'Where: Lantern Row Inn, Merchants Guildhall'
  );
  await picture(page, info, '01-journal');
});

test("02 a table's bulletin", async ({ page }, info) => {
  const table = {
    id: 5,
    gm: 2,
    gm_username: 'Hobb',
    name: 'A made-up table',
    description: '',
    status: 'active',
    created_at: '2026-12-01T12:00:00Z',
    archived_at: null,
    member_count: 3,
    story_count: 0,
    viewer_role: 'member',
    viewer_memberships: [],
  };
  const post = {
    id: 1,
    table: 5,
    story: null,
    author_persona: 7,
    author_persona_name: 'Nyx',
    title: 'Next session',
    body: 'We meet at the harbor.',
    allow_replies: true,
    created_at: '2026-12-20T12:00:00Z',
    updated_at: '2026-12-21T12:00:00Z',
    replies: [],
  };
  await mockRestRoutes(page);
  await answer(page, '/api/gm/tables/5/', table);
  await answer(page, '/api/table-bulletin-posts/', pageOf([post]));
  await answer(page, '/api/stories/', pageOf([]));
  await page.goto('/tables/5');
  await page.getByRole('tab', { name: 'Bulletin' }).click();
  await expect(page.getByText('(edited)')).toBeVisible();
  await expect(page.locator('body')).not.toContainText('·');
  await picture(page, info, '02-bulletin');
});
