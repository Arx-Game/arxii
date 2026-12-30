/** The Tidings page (#1450) — the public-reaction center's browse/pull view.
 *
 * Public awareness scopes to the ACTIVE character (never the account), so we resolve this
 * tab's browsing identity (#3479), exactly as the character sheet's IC tabs do. */
import { useBrowsingIdentity } from '@/roster/useBrowsingIdentity';

import { TidingsFeed } from '../components/TidingsFeed';

export function TidingsPage() {
  const { entryId: viewerEntryId } = useBrowsingIdentity();

  return (
    <div className="container mx-auto space-y-4 p-4">
      <div>
        <h1 className="text-2xl font-semibold">Tidings</h1>
      </div>
      <TidingsFeed viewerId={viewerEntryId} />
    </div>
  );
}
