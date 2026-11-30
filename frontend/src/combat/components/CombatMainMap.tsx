/**
 * CombatMainMap - the battle map as the main view of a fight (#4670).
 *
 * Mounted in the wide column of the scene page and the game page while an
 * encounter is on; the turn panel and log sit beside it in the rail. Reads
 * the shared cast-position pick state so a place click fills the cast.
 */

import { useMemo } from 'react';
import { useAppSelector } from '@/store/hooks';
import { useMyRosterEntriesQuery } from '@/roster/queries';
import { useCombatPick } from '@/combat/combatPick';
import { cn } from '@/lib/utils';
import { CombatTacticalMap } from '@/combat/components/CombatTacticalMap';

interface CombatMainMapProps {
  sceneId: number;
  encounterId: number;
  /**
   * True where the map shares a fixed-height column with the feed: the map then gives up
   * height, down to 10rem, before the feed does (#3771).
   */
  yieldsHeight?: boolean;
}

export function CombatMainMap({ sceneId, encounterId, yieldsHeight = false }: CombatMainMapProps) {
  const activeCharacter = useAppSelector((state) => state.game.active);
  const { data: myRosterEntries = [] } = useMyRosterEntriesQuery();
  const characterId = useMemo(
    () => myRosterEntries.find((e) => e.name === activeCharacter)?.character_id ?? 0,
    [myRosterEntries, activeCharacter]
  );
  const { positionShape, pickPosition } = useCombatPick();
  return (
    <div
      className={cn(
        'h-[clamp(320px,55vh,640px)] max-md:h-[40vh]',
        yieldsHeight ? 'play-fight-map min-h-40 shrink-[999]' : 'shrink-0'
      )}
      data-testid="combat-main-map"
    >
      <CombatTacticalMap
        sceneId={sceneId}
        encounterId={encounterId}
        characterId={characterId}
        positionShape={positionShape}
        onPickPosition={pickPosition}
      />
    </div>
  );
}
