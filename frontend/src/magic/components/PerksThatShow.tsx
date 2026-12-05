/**
 * PerksThatShow (#5403, demo screen 6): which held perks add to how one persona looks.
 *
 * One checkbox per held perk. A tick is only a choice: the persona editor that mounts this
 * writes the choices with its own Save.
 */

import { SectionHeading } from '@/components/DetailsBoxText';

import { useHeldPerks } from '../queries';

interface PerksThatShowProps {
  characterSheetId: number;
  personaId: number;
  /** Unsaved ticks, by holding id; a holding not named shows what is saved. */
  choices: ReadonlyMap<number, boolean>;
  onChange: (holdingId: number, shown: boolean) => void;
}

export function PerksThatShow({
  characterSheetId,
  personaId,
  choices,
  onChange,
}: PerksThatShowProps) {
  const { data: groups = [] } = useHeldPerks(characterSheetId);
  const perks = groups.flatMap((group) => group.owned);

  if (perks.length === 0) return null;

  return (
    <section className="space-y-2" data-testid="perks-that-show">
      <SectionHeading>Perks that show</SectionHeading>
      {perks.map((perk) => (
        <label key={perk.holding_id} className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={choices.get(perk.holding_id) ?? perk.shown_persona_ids.includes(personaId)}
            onChange={(e) => onChange(perk.holding_id, e.target.checked)}
          />
          {perk.display_name}
        </label>
      ))}
    </section>
  );
}
