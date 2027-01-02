/**
 * The rites the active character can take part in from the room: those they lead or are
 * invited to, and the Durance where a trainer teaches. Everything happens over the room page,
 * so nobody leaves the roleplay to answer or perform one.
 */
import { useState } from 'react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogTitle, NO_DESCRIPTION } from '@/components/ui/dialog';
import { useConveneDuranceMutation, useDuranceStatusQuery } from '@/progression/queries';
import { RitualSessionDetailInner } from '../pages/RitualSessionDetailPage';
import { useRitualSessionsForCharacter } from '../queries';

interface RoomRitualsProps {
  characterId: number;
  roomId: number;
}

export function RoomRituals({ characterId, roomId }: RoomRitualsProps) {
  const [openId, setOpenId] = useState<number | null>(null);
  const { data: sessions = [] } = useRitualSessionsForCharacter(characterId);
  const { data: durance } = useDuranceStatusQuery({ characterId, roomId });
  const convene = useConveneDuranceMutation();

  if (sessions.length === 0 && !durance?.site_present) return null;

  return (
    <div className="flex flex-col gap-2 border-b px-3 py-2">
      {sessions.map((session) => (
        <Button
          key={session.id}
          variant="secondary"
          size="sm"
          className="h-auto whitespace-normal"
          onClick={() => setOpenId(session.id)}
        >
          {session.ritual_name}
        </Button>
      ))}
      {durance?.site_present && (
        <Button
          variant="outline"
          size="sm"
          disabled={convene.isPending}
          onClick={() =>
            convene.mutate(undefined, {
              // The trainer waits while the room roleplays. Pressed again, it is the answer.
              onSuccess: ({ session_id: id }) => {
                if (sessions.some((session) => session.id === id)) setOpenId(id);
              },
              onError: (error: Error) => toast.error(error.message),
            })
          }
        >
          Convene the Durance
        </Button>
      )}
      <Dialog open={openId !== null} onOpenChange={(open) => !open && setOpenId(null)}>
        <DialogContent {...NO_DESCRIPTION}>
          <DialogTitle className="sr-only">Ritual</DialogTitle>
          {openId !== null && (
            <RitualSessionDetailInner sessionId={openId} onDone={() => setOpenId(null)} />
          )}
        </DialogContent>
      </Dialog>
    </div>
  );
}
