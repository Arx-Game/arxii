/**
 * Unread story message counter for the top-level navigation.
 *
 * Counts the unacknowledged messages of the character that is played, and links to that
 * character's sheet on the section that lists them. With no count it renders nothing.
 */

import { Link } from 'react-router-dom';
import { Badge } from '@/components/ui/badge';
import { useUnreadNarrativeCount } from '@/narrative/queries';
import { useMyRosterEntriesQuery } from '@/roster/queries';
import { useBrowsingIdentity } from '@/roster/useBrowsingIdentity';

export function UnreadNarrativeBadge() {
  const count = useUnreadNarrativeCount();
  const { data: myEntries } = useMyRosterEntriesQuery();
  const { entry: activeEntry } = useBrowsingIdentity();

  if (count === 0) return null;

  const targetCharacterId = activeEntry?.id ?? myEntries?.[0]?.id;
  const to = targetCharacterId
    ? `/characters/${targetCharacterId}?section=growth#messages`
    : '/roster';

  return (
    <Link to={to} aria-label={`${count} unread story ${count === 1 ? 'message' : 'messages'}`}>
      <Badge variant="destructive" className="bg-red-600 hover:bg-red-700">
        {count}
      </Badge>
    </Link>
  );
}
