/**
 * A Playwright reporter that puts the pictures of a run on one HTML page (#5745).
 *
 * The images are inlined, so CI can upload the page as a single file that GitHub shows in
 * the browser. After each test it takes in every PNG written since the last one, which is
 * how it knows the test a picture belongs to; e2e.evidence.config.ts runs one worker.
 *
 * tools/fetch_evidence_pictures.py reads the `<img>` tags back. Change both together.
 */
import { existsSync, mkdirSync, readFileSync, readdirSync, statSync, writeFileSync } from 'node:fs';
import * as path from 'node:path';
import { fileURLToPath } from 'node:url';
import { stripVTControlCharacters } from 'node:util';

import type { FullResult, Reporter, TestCase, TestResult } from '@playwright/test/reporter';

const frontend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const PAGE = path.join(frontend, 'test-results', 'evidence-pictures.html');
/** Where specs save pictures. The older ones use docs/reviews/<issue>/. */
const PICTURE_ROOTS = [
  path.join(frontend, 'test-results'),
  path.join(frontend, '..', 'docs', 'reviews'),
];
/** Playwright's own picture of the last screen, `test-finished-1.png`. */
const LAST_SCREEN = /^test-finished-\d+\.png$/;

interface Picture {
  name: string;
  png: Buffer;
}

function escapeHtml(text: string): string {
  return text
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function figure({ name, png }: Picture, source: string): string {
  const alt = escapeHtml(`${source} ${name}`.slice(-200));
  const src = `data:image/png;base64,${png.toString('base64')}`;
  return `<figure><figcaption>${escapeHtml(name)}</figcaption>\n<img alt="${alt}" src="${src}"></figure>`;
}

function pngFiles(): string[] {
  return PICTURE_ROOTS.filter((root) => existsSync(root)).flatMap((root) =>
    readdirSync(root, { recursive: true, encoding: 'utf8' })
      .filter((name) => name.endsWith('.png'))
      .map((name) => path.join(root, name))
  );
}

export default class EvidencePage implements Reporter {
  private seen = new Map<string, number>();
  private sections: string[] = [];
  private errors: string[] = [];

  onBegin() {
    this.newPictures();
  }

  /** The PNG files written or overwritten since the last call, oldest first. */
  private newPictures(): Picture[] {
    const fresh: { file: string; written: number }[] = [];
    for (const file of pngFiles()) {
      const written = statSync(file).mtimeMs;
      if (this.seen.get(file) === written) continue;
      this.seen.set(file, written);
      fresh.push({ file, written });
    }
    return fresh
      .sort((a, b) => a.written - b.written)
      .map(({ file }) => ({ name: path.basename(file), png: readFileSync(file) }));
  }

  onTestEnd(test: TestCase, result: TestResult) {
    const attached = result.attachments.flatMap(({ name, contentType, body }) =>
      body && contentType === 'image/png' ? [{ name, png: body }] : []
    );
    const taken = [...this.newPictures(), ...attached];
    const chosen = taken.filter(({ name }) => !LAST_SCREEN.test(name));
    const pictures = chosen.length > 0 ? chosen : taken;

    const spec = path.relative(path.join(frontend, 'e2e', 'evidence'), test.location.file);
    const title = test.titlePath().slice(3).join(' › ');
    const figures = pictures.map((picture) => figure(picture, `${spec} ${title}`));
    this.sections.push(
      [
        `<section><h2>${escapeHtml(title)}</h2>`,
        `<p><code>${escapeHtml(spec)}</code>: ${result.status}</p>`,
        ...(figures.length > 0 ? figures : ['<p>This test took no picture.</p>']),
        '</section>',
      ].join('\n')
    );
  }

  onError(error: { message?: string }) {
    this.errors.push(
      stripVTControlCharacters(error.message ?? 'Playwright stopped with an error.')
    );
  }

  onEnd(result: FullResult) {
    // A run that reaches its time limit ends without telling us about the test in progress.
    const unclaimed = this.newPictures();
    if (unclaimed.length > 0) {
      this.sections.push(
        [
          '<section><h2>Taken before the run stopped</h2>',
          ...unclaimed.map((picture) => figure(picture, 'the test that did not finish')),
          '</section>',
        ].join('\n')
      );
    }
    const errors = this.errors.map((message) => `<pre>${escapeHtml(message)}</pre>`);
    const html = `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Evidence pictures</title>
<style>
body { margin: 2rem auto; max-width: 1440px; padding: 0 1rem; font: 16px/1.5 system-ui, sans-serif; }
section { border-top: 1px solid #999; margin-top: 2rem; }
figure { margin: 1.5rem 0; }
img { border: 1px solid #999; height: auto; max-width: 100%; }
</style>
</head>
<body>
<h1>Evidence pictures</h1>
<p>Result of the run: ${result.status}</p>
${[...errors, ...this.sections].join('\n')}
</body>
</html>
`;
    mkdirSync(path.dirname(PAGE), { recursive: true });
    writeFileSync(PAGE, html);
  }

  printsToStdio() {
    return false;
  }
}
