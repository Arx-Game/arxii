/**
 * Every fixture-backed Playwright spec (#5156): the production build served by
 * `vite preview`, with REST and the socket answered by each spec's own fixtures.
 *
 * It is playwright.config.ts minus three groups: the specs in `e2e/live-specs.txt`
 * (real-test.yml runs those against a live server), the specs in `e2e/manual-specs.txt`
 * (a live server, run by hand) and `e2e/evidence/` (one-off review specs). CI's
 * `frontend-e2e` job runs it on every PR that changes `frontend/`.
 *
 * Usage:  pnpm test:e2e:fixtures
 */
import { readFileSync } from 'node:fs';
import * as path from 'node:path';
import { fileURLToPath } from 'node:url';

import { defineConfig } from '@playwright/test';

import base from './playwright.config';

const here = path.dirname(fileURLToPath(import.meta.url));

/** The spec file names a list file names, one `e2e/<name>.spec.ts` per line. */
function listed(file: string): string[] {
  return readFileSync(path.join(here, 'e2e', file), 'utf8')
    .split('\n')
    .map((line) => line.trim())
    .filter((line) => line && !line.startsWith('#'))
    .map((line) => `**/${path.basename(line)}`);
}

export default defineConfig({
  ...base,
  testIgnore: ['**/evidence/**', ...listed('live-specs.txt'), ...listed('manual-specs.txt')],
});
