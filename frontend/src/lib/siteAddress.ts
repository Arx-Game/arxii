import { useCallback } from 'react';
import { useNavigate } from 'react-router-dom';

/**
 * The first part of every address the server answers itself. The web client's routes draw all
 * the others. The server keeps this split in `src/web/urls.py` and the site's front server in
 * `infra/ansible/roles/caddy/templates/Caddyfile.j2`; `siteAddress.test.ts` reads both files
 * and fails when this list differs.
 */
export const SERVER_PATHS: ReadonlySet<string> = new Set([
  '.well-known',
  'accounts',
  'admin',
  'api',
  'arxmush-archive',
  'placeholder-portrait.svg',
  'static',
  'webclient',
]);

/** Whether the server, and not a route of the web client, draws the page at `address`. */
export function isServerAddress(address: string): boolean {
  return SERVER_PATHS.has(address.split(/[/?#]/)[1] ?? '');
}

/**
 * `value` as an address of this site, or '/' for anything else. The browser's own parser
 * decides, because it reads a backslash as a slash and drops tabs and line breaks, so a
 * check of the text alone passes an address that leads to another site. The parsed path is
 * checked too: `/.//host` parses as an address on this site, but its path is `//host`, which
 * a browser would open as another site.
 */
export function ownAddress(value: string | null): string {
  if (!value?.startsWith('/')) return '/';
  const { origin } = window.location;
  let url: URL;
  try {
    url = new URL(value, origin);
  } catch {
    return '/';
  }
  if (url.origin !== origin || url.pathname.startsWith('//')) return '/';
  return `${url.pathname}${url.search}${url.hash}`;
}

/** The sign-in page, told to send the reader on to `address` afterwards. */
export function loginAddress(address: string): string {
  return address === '/' ? '/login' : `/login?next=${encodeURIComponent(address)}`;
}

/** Where a signed-in account goes from a page that is only for guests. */
export function addressAfterSignIn(
  account: { email_verified: boolean },
  next: string | null
): string {
  return account.email_verified ? ownAddress(next) : '/account/unverified';
}

/**
 * Sends the reader to an address of this site, in place of the current page. A page the
 * server draws needs a real page load: the router would answer it with "Page Not Found".
 */
export function useGoTo(): (address: string) => void {
  const navigate = useNavigate();
  return useCallback(
    (address: string) => {
      if (isServerAddress(address)) {
        window.location.replace(address);
      } else {
        navigate(address, { replace: true });
      }
    },
    [navigate]
  );
}
