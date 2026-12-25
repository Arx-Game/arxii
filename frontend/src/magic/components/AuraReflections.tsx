/**
 * AuraReflections (#5124, Screen 6 of the approved demo): the aura card's reflections.
 *
 * Under the aura, for the owner only: the reflections written since the last rite of settling
 * ("Reflections", each with the writing that carries it), one "Settle the aura" button
 * that opens the rite, shown only while a reflection waits, and "Not yet reflected on": the
 * kindled deeds no reflection names, with the open chance to atone when one is open. Renders
 * nothing when there is nothing to list.
 */

import { useState } from 'react';
import { LabelParts } from '@/components/LabelParts';
import { Subheading } from '@/character_sheets/components/sheet/primitives';
import { Button } from '@/components/ui/button';
import {
  usePendingDriftConversionOffers,
  useReflectionOptions,
  useSettlingRite,
} from '@/magic/queries';
import { atoneChanceLine } from '@/magic/riteText';
import { SettleAuraDialog } from './SettleAuraDialog';

interface Props {
  /** CharacterSheet pk (the character's own pk). */
  characterSheetId: number;
}

export function AuraReflections({ characterSheetId }: Props) {
  const [settleOpen, setSettleOpen] = useState(false);
  const { data: rite } = useSettlingRite(characterSheetId);
  const { data: options } = useReflectionOptions(characterSheetId);
  const { data: offers } = usePendingDriftConversionOffers();

  const reflections = rite?.reflections ?? [];
  // The unsettling resonance is the aura itself; a burden already waiting on a reflection
  // is reflected on.
  const deeds = (options ?? []).filter(
    (option) => option.kind !== 'resonance' && !option.replaces_waiting
  );
  const chance = atoneChanceLine(
    offers?.results?.find((offer) => offer.character_id === characterSheetId)
  );

  // The dialog stays mounted while open: a rite that settles the last thing listed here
  // still has to show its result.
  if (reflections.length === 0 && deeds.length === 0 && !chance && !settleOpen) return null;

  return (
    <div className="refsheet-stack" data-testid="aura-reflections">
      {reflections.length > 0 ? (
        <>
          <Subheading>Reflections</Subheading>
          <ul className="refsheet-ledger space-y-1" data-testid="aura-reflections-waiting">
            {reflections.map((reflection) => (
              <li key={reflection.id}>
                <LabelParts>
                  {reflection.where}
                  {reflection.title}
                </LabelParts>
              </li>
            ))}
          </ul>
          <div>
            <Button size="sm" onClick={() => setSettleOpen(true)} data-testid="settle-aura-button">
              Settle the aura
            </Button>
          </div>
        </>
      ) : null}
      {deeds.length > 0 || chance ? (
        <>
          <Subheading>Not yet reflected on</Subheading>
          <ul className="refsheet-ledger space-y-1" data-testid="aura-reflections-deeds">
            {deeds.map((deed) => (
              <li key={deed.id}>{deed.label}</li>
            ))}
          </ul>
          {chance ? (
            <p className="refsheet-ledger" data-testid="aura-atone-chance">
              {chance}
            </p>
          ) : null}
        </>
      ) : null}
      <SettleAuraDialog
        characterSheetId={characterSheetId}
        open={settleOpen}
        onOpenChange={setSettleOpen}
      />
    </div>
  );
}
