/**
 * RemoveStoryDialog — GM confirms taking a story off their table.
 *
 * Calls `POST /api/stories/{id}/detach-from-table/`; the server lets the table's GM and
 * staff do it.
 */

import { toast } from 'sonner';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import { useDetachStoryFromTable } from '@/stories/queries';

interface RemoveStoryDialogProps {
  storyId: number;
  storyTitle: string;
  tableName: string;
  onClose: () => void;
}

export function RemoveStoryDialog({
  storyId,
  storyTitle,
  tableName,
  onClose,
}: RemoveStoryDialogProps) {
  const detach = useDetachStoryFromTable();

  function handleConfirm() {
    detach.mutate(storyId, {
      onSuccess: () => {
        toast.success(`${storyTitle} removed from ${tableName}`);
        onClose();
      },
      onError: () => toast.error('Failed to remove the story'),
    });
  }

  return (
    <Dialog open onOpenChange={(next) => !next && onClose()}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Remove story</DialogTitle>
          <DialogDescription>
            Remove <strong>{storyTitle}</strong> from <strong>{tableName}</strong>? The story will
            have no GM.
          </DialogDescription>
        </DialogHeader>
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button
            type="button"
            variant="destructive"
            onClick={handleConfirm}
            disabled={detach.isPending}
          >
            {detach.isPending ? 'Removing…' : 'Remove'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
