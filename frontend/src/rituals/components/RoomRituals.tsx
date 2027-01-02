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
import { ErrorBoundary } from '@/components/ErrorBoundary';
import { askedOfParticipants, RitualSessionDetailInner } from '../pages/RitualSessionDetailPage';
import { useRitualSessionDetail, useRitualSessionsForCharacter } from '../queries';
import { RitualSessionResponseDialog } from './RitualSessionResponseDialog';

interface OpenRitualProps {
  sessionId: number;
  characterId: number;
  onDone: () => void;
}

/** The invitation to answer, or the session the character leads or has joined. */
function OpenRitual({ sessionId, characterId, onDone }: OpenRitualProps) {
  const { data: session, error } = useRitualSessionDetail(sessionId);
  const mine = session?.participants.filter((p) => p.character_sheet_id === characterId) ?? [];
  const invited = mine.length > 0 && mine.every((p) => p.state === 'INVITED');

  // Nothing until it is read, so that an invitation never opens as a session first.
  if (!session && !error) return null;
  if (session && invited) {
    return (
      <RitualSessionResponseDialog
        session={session}
        participantId={characterId}
        participantFieldsSchema={askedOfParticipants(session)}
        open
        onOpenChange={(open) => !open && onDone()}
      />
    );
  }
  return (
    <Dialog open onOpenChange={(open) => !open && onDone()}>
      <DialogContent {...NO_DESCRIPTION}>
        <DialogTitle className="sr-only">Ritual</DialogTitle>
        <RitualSessionDetailInner sessionId={sessionId} onDone={onDone} />
      </DialogContent>
    </Dialog>
  );
}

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
          className="h-auto min-h-8 whitespace-normal py-1.5"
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
      {openId !== null && (
        <ErrorBoundary>
          <OpenRitual sessionId={openId} characterId={characterId} onDone={() => setOpenId(null)} />
        </ErrorBoundary>
      )}
    </div>
  );
}
