import { useMemo } from 'react';
import { useAppSelector } from '@/store/hooks';
import type { ThreadPersona } from './useThreading';

/**
 * The faces in the played character's room, by persona. `useThreading` names a whisper's receiver
 * from these before they have written anything (#5759). The composer finds a whisper's target in
 * the same list.
 */
export function useRoomPeople(): ThreadPersona[] {
  const characters = useAppSelector((state) =>
    state.game.active ? state.game.sessions[state.game.active]?.room?.characters : undefined
  );
  return useMemo(
    () =>
      (characters ?? []).flatMap((character) =>
        character.persona_id == null
          ? []
          : [
              {
                id: character.persona_id,
                name: character.name,
                thumbnailUrl: character.thumbnail_url,
              },
            ]
      ),
    [characters]
  );
}
