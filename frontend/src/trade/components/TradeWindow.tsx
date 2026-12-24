/**
 * TradeWindow — the character's open trades on the game page (#5758).
 *
 * One `TradePanel` per open trade, in the column above the feed, so the line a player types
 * on stays in view: it takes at most part of the column and scrolls inside itself. A trade
 * that is done or cancelled is no longer open, so its panel goes.
 */

import type { RoomStateObject } from '@/hooks/types';
import { useOpenTradeSessions } from '../queries';
import { TradePanel } from './TradePanel';

export interface TradeWindowProps {
  /** ObjectDB pk of the viewer's active character. */
  characterId: number | null;
  /** Everyone the viewer sees in the room, by the face each shows; null until it is known. */
  present: RoomStateObject[] | null;
}

export function TradeWindow({ characterId, present }: TradeWindowProps) {
  const { data: sessions = [] } = useOpenTradeSessions(characterId);
  if (characterId === null || sessions.length === 0) return null;
  return (
    <section
      aria-label="Trade"
      className="max-h-[45%] shrink-0 space-y-2 overflow-y-auto border-b px-2 pt-2"
      data-testid="trade-window"
    >
      {sessions.map((session) => (
        <TradePanel
          key={session.id}
          sessionId={session.id}
          actorCharacterId={characterId}
          partnerAway={
            present !== null &&
            !present.some((person) => person.persona_id === session.partner_persona_id)
          }
        />
      ))}
    </section>
  );
}
