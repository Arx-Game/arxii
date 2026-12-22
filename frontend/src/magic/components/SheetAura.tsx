/**
 * SheetAura (#5642): the aura on the character sheet, as the picture and the words beside it.
 * It replaced the ring of #5123.
 *
 * The sheet itself carries the calm picture, the same for every reader. The character's own
 * player also gets the live one from their aura endpoint: what is kindled now, how far
 * Soulfray has gone, whether the aura is unsettled, and the dashed line that marks who the
 * character is.
 */

import '@/character_sheets/sheet.css';
import type { CharacterSheetAura } from '@/character_sheets/api';
import { useAffinities } from '@/character-creation/queries';
import { auraSentence } from '@/magic/aura';
import { soulfrayLine } from '@/magic/auraPicture';
import type { CharacterAura } from '@/magic/auraQueries';
import { AuraPicture } from './AuraPicture';

interface Props {
  aura: CharacterSheetAura;
  /** The reader's own aura; null for anyone else's. */
  ownAura: CharacterAura | null;
}

/** What staff wrote about each affinity, by its name (#5293). */
function useAffinityDescriptions(): Record<string, string> {
  const { data: affinities = [] } = useAffinities();
  return Object.fromEntries(
    affinities.map((affinity) => [affinity.name, affinity.description.trim()])
  );
}

export function SheetAura({ aura, ownAura }: Props) {
  const descriptions = useAffinityDescriptions();
  const picture = ownAura?.picture ?? aura.picture;
  const unsettled = ownAura?.unsettled ?? false;
  const split = auraSentence(
    aura.shares.map((share) => ({ name: share.affinity_name, percent: share.percent }))
  );
  const words = (unsettled && ownAura?.unsettled_line) || split;
  const soulfray = picture ? soulfrayLine(picture) : '';
  // A calm aura fills its plate. A glow, or a piece adrift, needs the room around it.
  const calm = picture?.soulfray_stage === 0 && picture.colors.every((row) => row.strength === 0);

  return (
    <div className="sheet-aura" data-testid="sheet-aura">
      {picture && (
        <div className="sheet-aura-plate">
          <AuraPicture
            className={calm ? 'sheet-aura-calm' : undefined}
            picture={picture}
            descriptions={descriptions}
            settledRing={ownAura?.shares.some((share) => Number(share.settled_percent) > 0)}
            unsettled={unsettled}
            unsettledAffinity={ownAura?.unsettled_affinity_name}
          />
        </div>
      )}
      <div className="sheet-aura-words">
        {words && (
          <p className="sheet-aura-sentence" data-testid="sheet-aura-sentence">
            {words}
          </p>
        )}
        {unsettled && (
          <span className="sheet-aura-status" data-testid="sheet-aura-status">
            Unsettled
          </span>
        )}
        {soulfray && <p data-testid="sheet-aura-soulfray">{soulfray}</p>}
      </div>
    </div>
  );
}
