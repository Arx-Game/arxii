/**
 * SheetAura (#5642): the aura on the character sheet, as the picture and the words beside it.
 * It replaced the ring of #5123.
 *
 * The sheet itself carries the calm picture, the same for every reader. The character's own
 * player also gets the live one from their aura endpoint: what is kindled now, how far
 * Soulfray has gone, whether the aura is unsettled, and the dashed line that marks who the
 * character is.
 *
 * An affinity's name in the words opens what staff wrote about it.
 */

import '@/character_sheets/sheet.css';
import type { CharacterSheetAura } from '@/character_sheets/api';
import { useAffinities, useResonances } from '@/character-creation/queries';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { auraSentence } from '@/magic/aura';
import { soulfrayLine } from '@/magic/auraPicture';
import type { CharacterAura } from '@/magic/auraQueries';
import { AuraPicture } from './AuraPicture';

interface Props {
  aura: CharacterSheetAura;
  /** The reader's own aura; null for anyone else's. */
  ownAura: CharacterAura | null;
}

/** What staff wrote about each row, by its name. */
function descriptionsByName(rows: readonly { name: string; description: string }[] = []) {
  return Object.fromEntries(rows.map((row) => [row.name, row.description.trim()]));
}

/** The words beside the picture; the name of a described affinity opens its description. */
function AuraWords({ words, shares }: { words: string; shares: CharacterSheetAura['shares'] }) {
  const descriptions = descriptionsByName(useAffinities().data);
  const named = shares.map((share) => share.affinity_name).filter((name) => descriptions[name]);
  if (named.length === 0) return words;
  return words.split(new RegExp(`\\b(${named.join('|')})\\b`, 'i')).map((part, index) => {
    const name = named.find((affinity) => affinity.toLowerCase() === part.toLowerCase());
    if (!name) return part;
    return (
      <Popover key={index}>
        <PopoverTrigger className="italic underline decoration-dotted underline-offset-2 hover:decoration-solid">
          {part}
        </PopoverTrigger>
        <PopoverContent
          align="start"
          collisionPadding={8}
          aria-label={name}
          className="max-h-[var(--radix-popover-content-available-height)] w-96 max-w-[90vw] space-y-2 overflow-y-auto text-sm"
        >
          <p className="font-semibold">{name}</p>
          <p className="whitespace-pre-line">{descriptions[name]}</p>
        </PopoverContent>
      </Popover>
    );
  });
}

export function SheetAura({ aura, ownAura }: Props) {
  const descriptions = descriptionsByName(useResonances().data);
  const picture = ownAura?.picture ?? aura.picture;
  const unsettled = ownAura?.unsettled ?? false;
  const split = auraSentence(
    aura.shares.map((share) => ({ name: share.affinity_name, percent: share.percent }))
  );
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
        {split && (
          <p className="sheet-aura-sentence" data-testid="sheet-aura-sentence">
            <AuraWords words={split} shares={aura.shares} />
          </p>
        )}
        {unsettled && ownAura?.unsettled_line && (
          <p className="sheet-aura-sentence" data-testid="sheet-aura-unsettled">
            {ownAura.unsettled_line}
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
