/**
 * Every face the viewer's played character can wear (#5373, #2378).
 *
 * A roll names its roller by the face the roll was made under (`roller_persona_id`), never
 * by character sheet: a sheet id would tie a mask to the same character's other faces. A
 * roll is "mine" when that face is one the played character owns. A player may have rolled
 * under one face and now wear another, so the match reads all of them, not the worn one.
 * The faces come from the persona switcher's own query; until it loads, the worn face
 * stands in.
 */

import { useMemo } from 'react';
import { useCharacterPersonasQuery } from '@/game/personaQueries';
import { useViewerPersonaId } from '@/roster/persona';
import { useViewerSheetId } from './useViewerSheetId';

const NO_PERSONAS: readonly never[] = [];

/** The persona ids of the played character, or an empty set with no character. */
export function useViewerPersonaIds(): ReadonlySet<number> {
  const sheetId = useViewerSheetId();
  const wornId = useViewerPersonaId();
  const { data: personas = NO_PERSONAS } = useCharacterPersonasQuery(sheetId);
  return useMemo(() => {
    const ids = new Set<number>(personas.map((persona) => persona.id));
    if (wornId !== null) ids.add(wornId);
    return ids;
  }, [personas, wornId]);
}

/** Whether a roll's face is one of the viewer's own. */
export function isOwnRoll(
  rollerPersonaId: number | null,
  viewerPersonaIds: ReadonlySet<number>
): boolean {
  return rollerPersonaId !== null && viewerPersonaIds.has(rollerPersonaId);
}
