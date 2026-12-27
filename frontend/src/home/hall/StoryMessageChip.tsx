import { CountChip } from '@/components/folio';
import type { MyRosterEntry } from '@/roster/types';

/** How many story messages this character has not read; nothing when there are none. */
export function StoryMessageChip({
  entry,
  className,
}: {
  entry: Pick<MyRosterEntry, 'unread_narrative_count'>;
  className?: string;
}) {
  const count = entry.unread_narrative_count;
  return (
    <CountChip
      count={count}
      label={count === 1 ? 'unread story message' : 'unread story messages'}
      className={className}
    />
  );
}
