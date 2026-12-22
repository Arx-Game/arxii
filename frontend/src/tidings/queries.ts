/** React Query hooks for the public-reaction tidings feed (#1450). */
import { useQuery } from '@tanstack/react-query';

import { fetchPublicFeed } from './api';

export const tidingsKeys = {
  feed: (viewerId: number) => ['tidings', 'feed', viewerId] as const,
};

/** The active character's public feed. Disabled until there's an active character — public
 * awareness scopes to the active character, never the account. `viewerId` (a RosterEntry pk)
 * splits the cache per character and is not sent; the server reads `X-Character-ID`. */
export function usePublicFeedQuery(viewerId: number | null) {
  return useQuery({
    queryKey: tidingsKeys.feed(viewerId ?? 0),
    queryFn: () => fetchPublicFeed(),
    enabled: viewerId != null,
  });
}
