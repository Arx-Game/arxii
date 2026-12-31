import { useMutation } from '@tanstack/react-query';
import { toast } from 'sonner';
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
import { dispatchRoomBuilder } from '@/buildings/api';
import type { ForRoomResult, RoomBuilderActionKey } from '@/buildings/types';

interface ApartmentBlockProps {
  characterId: number;
  entries: ForRoomResult['visitor_entries'];
  residentRoom: ForRoomResult['resident_room'];
  /** Called after an act that changed this room, to read it again. */
  onDone: () => void;
}

/** The Visitor's Entry of a Circle, and a resident's controls in their own room (#5819). */
export function ApartmentBlock({
  characterId,
  entries,
  residentRoom,
  onDone,
}: ApartmentBlockProps) {
  const act = useMutation({
    mutationFn: ({ key, kwargs }: { key: RoomBuilderActionKey; kwargs: Record<string, unknown> }) =>
      dispatchRoomBuilder(characterId, key, kwargs),
    onSuccess: ({ message, success }, { key }) => {
      if (success === false) {
        toast.error(message);
        return;
      }
      // A visit is a walk: the room arrived in shows itself, once.
      if (key === 'visit') return;
      toast.success(message);
      onDone();
    },
    onError: (error: Error) => toast.error(error.message),
  });

  return (
    <>
      {entries && entries.length > 0 && (
        <section className="border-b p-2" aria-label="Visitor's Entry">
          <h3 className="mb-1 text-sm font-medium">Visitor&apos;s Entry</h3>
          <div className="flex flex-wrap gap-2">
            {entries.map((entry) => (
              <Button
                key={entry.room_id}
                variant="outline"
                size="sm"
                disabled={act.isPending}
                onClick={() => act.mutate({ key: 'visit', kwargs: { room_id: entry.room_id } })}
              >
                {entry.name}
              </Button>
            ))}
          </div>
        </section>
      )}
      {residentRoom && (
        <section className="flex flex-wrap gap-2 border-b p-2" aria-label="Apartment room">
          <Button
            variant="outline"
            size="sm"
            disabled={act.isPending}
            onClick={() =>
              act.mutate({
                key: residentRoom.allows_forcing ? 'forbid_door_forcing' : 'allow_door_forcing',
                kwargs: { exit_id: residentRoom.exit_id },
              })
            }
          >
            {residentRoom.allows_forcing ? 'Forbid forcing the door' : 'Allow forcing the door'}
          </Button>
          {residentRoom.has_own_text && (
            <AlertDialog>
              <AlertDialogTrigger asChild>
                <Button variant="outline" size="sm" disabled={act.isPending}>
                  Restore the room
                </Button>
              </AlertDialogTrigger>
              <AlertDialogContent>
                <AlertDialogHeader>
                  <AlertDialogTitle>Restore the room</AlertDialogTitle>
                  <AlertDialogDescription>
                    This deletes the name and description you wrote.
                  </AlertDialogDescription>
                </AlertDialogHeader>
                <AlertDialogFooter>
                  <AlertDialogCancel>Cancel</AlertDialogCancel>
                  <AlertDialogAction
                    onClick={() => act.mutate({ key: 'restore_room_template', kwargs: {} })}
                  >
                    Restore
                  </AlertDialogAction>
                </AlertDialogFooter>
              </AlertDialogContent>
            </AlertDialog>
          )}
        </section>
      )}
    </>
  );
}
