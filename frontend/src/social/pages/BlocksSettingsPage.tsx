/**
 * BlocksSettingsPage (#1278) — the characters you've blocked, with Unblock / Share.
 *
 * A lifted block stays active for another hour. Share extends a block on one character to their
 * player, after the same warning as a new block. Only the character that was blocked is ever named here, never the player's others.
 */
import { useState } from 'react';

import { ErrorBoundary } from '@/components/ErrorBoundary';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';

import { BlockDialog } from '../BlockDialog';
import { useBlocks, useUnblock } from '../queries';
import type { Block } from '../types';

function BlockRow({ block }: { block: Block }) {
  const unblock = useUnblock();
  const [sharing, setSharing] = useState(false);
  return (
    <div
      className="flex items-center justify-between rounded-lg border bg-card p-4"
      data-testid="block-row"
    >
      <div className="space-y-0.5">
        <p className="font-medium">
          {block.blocked_persona_name}
          {!block.account_level && (
            <span className="ml-2 text-xs text-muted-foreground">(this character only)</span>
          )}
        </p>
        {block.reason && <p className="text-xs text-muted-foreground">Reason: {block.reason}</p>}
        {block.pending_removal_at && (
          <p className="text-xs text-amber-600">
            The block ends within the hour. You cannot block them again for a week after that.
          </p>
        )}
      </div>
      <div className="flex gap-2">
        {!block.account_level && (
          <Button variant="outline" size="sm" onClick={() => setSharing(true)}>
            Share
          </Button>
        )}
        <Button
          variant="outline"
          size="sm"
          onClick={() => unblock.mutate(block.id)}
          disabled={unblock.isPending || block.pending_removal_at !== null}
        >
          Unblock
        </Button>
      </div>
      {sharing && block.blocked_persona !== null && block.blocker_persona !== null && (
        <BlockDialog
          personaId={block.blocked_persona}
          personaName={block.blocked_persona_name}
          blockerPersonaId={block.blocker_persona}
          onClose={() => setSharing(false)}
        />
      )}
    </div>
  );
}

export function BlocksSettingsPage() {
  const { data, isLoading } = useBlocks();
  const blocks = data?.results ?? [];
  const renderBlocks = () => {
    if (isLoading) {
      return <Skeleton className="h-20 w-full" />;
    }
    if (blocks.length === 0) {
      return <p className="text-sm text-muted-foreground">You haven't blocked anyone.</p>;
    }
    return (
      <div className="space-y-3">
        {blocks.map((block) => (
          <BlockRow key={block.id} block={block} />
        ))}
      </div>
    );
  };

  return (
    <ErrorBoundary>
      <div className="space-y-4">
        <div>
          <h2 className="text-lg font-semibold">Blocked</h2>
          <p className="text-sm text-muted-foreground">
            You and these players do not see each other in the game. After you lift a block, you
            cannot block the same character again for a week.
          </p>
        </div>
        {renderBlocks()}
      </div>
    </ErrorBoundary>
  );
}

export default BlocksSettingsPage;
