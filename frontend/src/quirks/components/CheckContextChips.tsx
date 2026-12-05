/**
 * CheckContextChips (#5381 rulings 27 and 42): what this viewer may read of the context of a
 * roll or a pose, as small chips beside the result: "Goal: <name>", "Like: <name>",
 * "Hang-up: <name>" and, where a reverie was spent, "Reverie".
 *
 * It draws exactly what the server sent to this viewer (`check_context` on the feed row) and
 * works nothing out: the server sends the tags to the entry's own player and to staff, the
 * reverie to the roller, the scene's GM and staff, and nothing at all to anyone else. The
 * room-wide live frame carries none, so a row shows them once it has been read again.
 */

import type { CheckContextPayload, EntryTag } from '../types';

const KIND_LABEL: Record<EntryTag['entry_kind'], string> = {
  goal: 'Goal',
  like: 'Like',
  hang_up: 'Hang-up',
};

const CHIP_CLASS = 'inline-flex items-center rounded-full border px-2 py-0.5 text-xs';

export function CheckContextChips({
  context,
}: {
  context: CheckContextPayload | null | undefined;
}) {
  if (!context) return null;
  if (context.tags.length === 0 && !context.reverie_spent) return null;
  return (
    <span className="inline-flex flex-wrap items-center gap-1.5" data-testid="check-context-chips">
      {context.tags.map((tag) => (
        <span
          key={`${tag.entry_kind}-${tag.id}`}
          data-testid={`check-context-tag-${tag.entry_kind}`}
          className={`${CHIP_CLASS} border-border bg-muted/50 text-foreground`}
        >
          {KIND_LABEL[tag.entry_kind]}: {tag.name}
        </span>
      ))}
      {context.reverie_spent && (
        <span
          data-testid="check-context-reverie-spent"
          className={`${CHIP_CLASS} border-violet-500/40 bg-violet-500/10 text-violet-700 dark:text-violet-300`}
        >
          Reverie
        </span>
      )}
    </span>
  );
}
