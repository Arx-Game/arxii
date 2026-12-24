/**
 * The specs in `e2e/evidence/` that take the pictures of a changed screen (#5745).
 *
 * The production build served by `vite preview`, as in e2e.fixture.config.ts: each spec
 * answers the API with its own fixtures. CI's `frontend-e2e` job runs only the specs a PR
 * adds or changes. It names them in the file EVIDENCE_SPECS_FILE points at (written by
 * tools/evidence_specs.py), because a name on the command line is read as a pattern.
 *
 * The reporter puts every picture on one page, `test-results/evidence-pictures.html`.
 *
 * Usage:  pnpm build && pnpm exec playwright test --config e2e.evidence.config.ts <spec>
 */
import { readFileSync } from 'node:fs';
import * as path from 'node:path';
import { fileURLToPath } from 'node:url';

import { defineConfig } from '@playwright/test';

import base from './playwright.config';

const here = path.dirname(fileURLToPath(import.meta.url));

/** One pattern per listed spec that matches that file alone, whatever its name holds. */
function listedSpecs(file: string): RegExp[] {
  return readFileSync(file, 'utf8')
    .split('\0')
    .filter(Boolean)
    .map((spec) => {
      const literal = path.join(here, spec).replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
      return new RegExp(`^${literal}$`);
    });
}

const specsFile = process.env.EVIDENCE_SPECS_FILE;

export default defineConfig({
  ...base,
  testDir: './e2e/evidence',
  testMatch: specsFile ? listedSpecs(specsFile) : '**/*.spec.ts',
  // Its own folder: Playwright empties it first, and the fixture run's traces are beside it.
  outputDir: 'test-results/evidence',
  // One worker, so the reporter knows which test took a picture. The run ends itself before
  // CI's step limit does, or the page would never be written.
  workers: 1,
  globalTimeout: 8 * 60_000,
  reporter: [['list'], ['./e2e/support/evidencePage.ts']],
  use: {
    ...base.use,
    // A picture of the last screen of every test, for a test that takes none or fails.
    screenshot: 'on',
    launchOptions: process.env.E2E_CHROMIUM_EXECUTABLE
      ? { executablePath: process.env.E2E_CHROMIUM_EXECUTABLE }
      : undefined,
  },
});
