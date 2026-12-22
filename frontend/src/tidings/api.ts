/** Public-reaction tidings feed REST calls (#1450). */
import { apiFetch } from '@/evennia_replacements/api';

import type { PublicFeedItem } from './types';

/** Recent public events (deeds + scandals) the acting character's societies are aware of.
 * IC awareness is per character, never the account: the server reads the tab's character from
 * the `X-Character-ID` header that `apiFetch` sends. */
export async function fetchPublicFeed(): Promise<PublicFeedItem[]> {
  const res = await apiFetch('/api/tidings/feed/');
  if (!res.ok) {
    throw new Error('Failed to load the tidings feed');
  }
  return res.json() as Promise<PublicFeedItem[]>;
}
