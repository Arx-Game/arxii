import { expect, test } from '@playwright/test';
import { mockRestRoutes } from '../support/gameHarness';

/**
 * Review evidence: Browse Stories with more than one page of stories shows Previous and Next
 * under the list. Made-up rows throughout.
 */

function row(id: number, title: string) {
  return {
    id,
    title,
    status: 'active',
    privacy: 'public',
    owner: 'character',
    owners_count: 1,
    active_gms_count: 0,
    participants_count: 1,
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-04-19T00:00:00Z',
  };
}

test('browse stories turns its pages', async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await mockRestRoutes(page);
  await page.route('**/api/stories/?**', (route) => {
    const second = new URL(route.request().url()).searchParams.get('page') === '2';
    return route.fulfill({
      json: {
        count: 101,
        next: second ? null : '/api/stories/?page=2',
        previous: second ? '/api/stories/' : null,
        results: [second ? row(101, 'The Last Example') : row(1, 'The First Example')],
      },
    });
  });
  await page.goto('/stories/browse');
  await expect(page.getByText('The First Example')).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('browse-page-1.png') });

  await page.getByRole('button', { name: 'Next' }).click();
  await expect(page.getByText('The Last Example')).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('browse-page-2.png') });
});
