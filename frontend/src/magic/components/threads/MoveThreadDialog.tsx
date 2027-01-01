/**
 * MoveThreadDialog (#6164): move a facet thread to another facet for gold. Its level and
 * resonances go with it. The price and every refusal come from the server.
 */
import { useState } from 'react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  NO_DESCRIPTION,
} from '@/components/ui/dialog';
import { useFacets } from '@/character-creation/queries';
import { formatCoppers } from '@/lib/currency';
import { FacetPicker, type FacetRef } from '../FacetPicker';
import { useMoveThread } from '../../queries';
import type { Thread } from '../../types';

interface MoveThreadDialogProps {
  thread: Thread;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

export function MoveThreadDialog({ thread, open, onOpenChange }: MoveThreadDialogProps) {
  const [facet, setFacet] = useState<FacetRef | null>(null);
  const facets = useFacets();
  const move = useMoveThread(thread.id);

  function handleMove() {
    if (!facet) return;
    move.mutate(facet.id, {
      onSuccess: () => {
        toast.success(`Thread moved to ${facet.name}.`);
        onOpenChange(false);
      },
    });
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent {...NO_DESCRIPTION} data-testid="move-thread-dialog">
        <DialogHeader>
          <DialogTitle>Move {thread.display_name}</DialogTitle>
        </DialogHeader>

        <div className="flex flex-wrap items-center gap-3 text-sm">
          <FacetPicker
            facets={facets.data}
            label={facet ? facet.name : 'Choose a facet'}
            onPick={(picked) => {
              move.reset();
              setFacet(picked);
            }}
          />
          <span data-testid="move-thread-cost">Cost {formatCoppers(thread.move_cost ?? 0)}</span>
        </div>

        {move.isError && (
          <p className="text-sm text-destructive" role="alert">
            {move.error.message}
          </p>
        )}

        <DialogFooter>
          <Button type="button" onClick={handleMove} disabled={!facet || move.isPending}>
            Move thread
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
