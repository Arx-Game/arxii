/**
 * PerksThatShow (#5403, demo screen 6): which held perks add to how one persona looks.
 *
 * One checkbox per held perk. A change is saved at once
 * (POST thread-perks/<holding_id>/show/). Mounted by the persona editor.
 */

import { extractErrorMessage } from '@/lib/errors';
import { useHeldPerks, useShowThreadPerk } from '../queries';

interface PerksThatShowProps {
  characterSheetId: number;
  personaId: number;
}

export function PerksThatShow({ characterSheetId, personaId }: PerksThatShowProps) {
  const { data: groups = [] } = useHeldPerks(characterSheetId);
  const show = useShowThreadPerk(characterSheetId);
  const perks = groups.flatMap((group) => group.owned);

  if (perks.length === 0) return null;

  return (
    <section className="space-y-2" data-testid="perks-that-show">
      <h3 className="font-semibold">Perks that show</h3>
      {perks.map((perk) => (
        <label key={perk.holding_id} className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={perk.shown_persona_ids.includes(personaId)}
            disabled={show.isPending}
            onChange={(e) =>
              show.mutate({
                holdingId: perk.holding_id,
                persona: personaId,
                shown: e.target.checked,
              })
            }
          />
          {perk.display_name}
        </label>
      ))}
      {show.error && (
        <p role="alert" className="text-sm text-destructive">
          {extractErrorMessage(show.error, 'Failed to save the perk.')}
        </p>
      )}
    </section>
  );
}
