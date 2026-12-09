import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { useDraftApplication } from '../queries';

const LIVE_STATUSES = new Set(['submitted', 'in_review', 'revisions_requested']);

interface RestartDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  draftId: number | undefined;
  pending: boolean;
  onRestart: () => void;
}

/**
 * The question before a restart. A restart withdraws a live application before the draft
 * goes (#5203), and the question says so. The application is asked for only while the
 * dialog is open: a draft never submitted has none, and every stage asking would answer
 * 404 on every load. Restart waits for the answer.
 */
export function RestartDialog({
  open,
  onOpenChange,
  draftId,
  pending,
  onRestart,
}: RestartDialogProps) {
  const { data: application, isFetched } = useDraftApplication(open ? draftId : undefined);
  const live = application != null && LIVE_STATUSES.has(application.status);
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="rounded-none">
        <DialogHeader>
          <DialogTitle className="theme-heading">Restart character creation</DialogTitle>
          <DialogDescription>
            {live
              ? 'This withdraws your application, deletes everything you have chosen so far ' +
                'and starts a fresh character. This cannot be undone.'
              : 'This deletes everything you have chosen so far and starts a fresh character. ' +
                'This cannot be undone.'}
          </DialogDescription>
        </DialogHeader>
        <DialogFooter>
          <Button variant="outline" className="rounded-none" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button
            variant="destructive"
            className="rounded-none"
            onClick={onRestart}
            disabled={!isFetched || pending}
          >
            {pending ? 'Restarting…' : 'Restart'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
