import { readFileSync } from 'node:fs';
import path from 'node:path';
import { describe, expect, it } from 'vitest';
import { SERVER_PATHS, isServerAddress, loginAddress, ownAddress } from './siteAddress';

const REPO = path.resolve(__dirname, '..', '..', '..');
const read = (file: string) => readFileSync(path.join(REPO, file), 'utf8');

// Regression for #5788.
describe('which pages the server draws', () => {
  it('is what the site’s own urls and its front server say', () => {
    const urls = read('src/web/urls.py');
    const front = read('infra/ansible/roles/caddy/templates/Caddyfile.j2');
    const named = [
      ...[...urls.matchAll(/^ {4}path\(\s*"([^/"]+)/gm)].map((match) => match[1]),
      ...[...front.matchAll(/^\s*handle_path \/([^/\s]+)\//gm)].map((match) => match[1]),
    ];
    expect(named).toContain('admin');
    expect(named).toContain('arxmush-archive');
    expect(new Set(named)).toEqual(new Set(SERVER_PATHS));
  });

  it.each(['Caddyfile.j2', 'Caddyfile.rehearsal.j2'])(
    '%s names the whole address of an archive page to the server',
    (file) => {
      const front = read(`infra/ansible/roles/caddy/templates/${file}`);
      const gate = front.slice(front.indexOf('forward_auth {{'));
      expect(gate.slice(0, gate.indexOf('}\n\t\troot'))).toContain(
        'header_up X-Forwarded-Uri {http.request.orig_uri}'
      );
    }
  );

  it.each(['/admin', '/admin/', '/admin?x=1', '/arxmush-archive/lore/', '/api/schema/'])(
    'the server draws %s',
    (address) => expect(isServerAddress(address)).toBe(true)
  );

  it.each(['/', '/tables', '/administer', '/staff/inbox', '/codex?next=/admin/'])(
    'the web client draws %s',
    (address) => expect(isServerAddress(address)).toBe(false)
  );
});

describe('an address to go on to stays on this site', () => {
  it.each(['/', '/admin/', '/admin/auth/?x=1&y=2', '/tables/4#stories', '/arxmush-archive/lore/'])(
    'keeps %s',
    (address) => expect(ownAddress(address)).toBe(address)
  );

  it.each([
    null,
    '',
    'tables',
    'https://evil.example/',
    'javascript:alert(1)',
    '//evil.example/',
    '/\\evil.example/',
    '/\t/evil.example/',
    '/\n/evil.example/',
    '/.//evil.example/',
    '/tables/..//evil.example/',
    '//[',
  ])('refuses %j', (address) => expect(ownAddress(address)).toBe('/'));

  it('is named in full on the way to the sign-in page', () => {
    expect(loginAddress('/')).toBe('/login');
    const asked = '/tables?tab=a&b=c#d';
    const next = new URL(loginAddress(asked), 'https://arx.test').searchParams.get('next');
    expect(next).toBe(asked);
  });
});
