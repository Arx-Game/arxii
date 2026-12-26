import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
} from '@/components/ui/alert-dialog';
import { Button } from '@/components/ui/button';
import { useWithdrawApplication } from '@/roster/queries';
import { CharacterApplicationForm } from './CharacterApplicationForm';
import type { RosterEntryData } from '@/roster/types';
import type { AccountData } from '@/evennia_replacements/types';

interface ApplicationSlotProps {
  entry: RosterEntryData;
  account: AccountData | null;
}

/**
 * Renders the "Apply to Play" slot on the character sheet: a pending-application
 * notice, with the button that withdraws it (#5751), when the viewing account already has a PENDING application for THIS
 * character (matched by `character_id`, added in #2162 task 1), otherwise the
 * application form when the entry is open to applications.
 */
export function ApplicationSlot({ entry, account }: ApplicationSlotProps) {
  const withdraw = useWithdrawApplication(entry.id);
  const myPendingApp = account?.pending_applications?.find(
    (app) => app.character_id === entry.character.id
  );

  if (myPendingApp) {
    return (
      <section>
        <h3 className="text-xl font-semibold">Apply to Play</h3>
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-md border bg-muted p-4 text-sm">
          <p>
            Application pending: submitted{' '}
            {new Date(myPendingApp.applied_date).toLocaleDateString()}. Staff will email you when
            it's reviewed.
          </p>
          <AlertDialog>
            <AlertDialogTrigger asChild>
              <Button variant="outline" size="sm" disabled={withdraw.isPending}>
                Withdraw
              </Button>
            </AlertDialogTrigger>
            <AlertDialogContent>
              <AlertDialogHeader>
                <AlertDialogTitle>
                  Withdraw the application for {myPendingApp.character_name}?
                </AlertDialogTitle>
                <AlertDialogDescription>Staff will no longer review it.</AlertDialogDescription>
              </AlertDialogHeader>
              <AlertDialogFooter>
                <AlertDialogCancel>Cancel</AlertDialogCancel>
                <AlertDialogAction onClick={() => withdraw.mutate(myPendingApp.id)}>
                  Withdraw
                </AlertDialogAction>
              </AlertDialogFooter>
            </AlertDialogContent>
          </AlertDialog>
        </div>
      </section>
    );
  }

  return entry.can_apply ? <CharacterApplicationForm entryId={entry.id} /> : null;
}
