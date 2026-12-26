import { describe, it, expect } from 'vitest';
import { handleCombatEncounterStatePayload } from '../handleCombatEncounterStatePayload';
import { combatKeys } from '@/combat/queries';
import { magicKeys } from '@/magic/queries';
import { queryClient } from '@/queryClient';

// A handler unit: the socket routes the frame here, and no journey reaches the browser cache.
describe('handleCombatEncounterStatePayload', () => {
  it('marks the encounter the ping names stale, and no other', () => {
    queryClient.setQueryData(combatKeys.encounter(17), { id: 17 });
    queryClient.setQueryData(combatKeys.encounter(18), { id: 18 });

    handleCombatEncounterStatePayload({ encounter_id: 17, round_number: 3 });

    expect(queryClient.getQueryState(combatKeys.encounter(17))?.isInvalidated).toBe(true);
    expect(queryClient.getQueryState(combatKeys.encounter(18))?.isInvalidated).toBe(false);
  });

  it("refetches that encounter's rolls for the Last Outcome card, and no other's (#4858)", () => {
    const mine = combatKeys.consequenceOutcomes({ character: 10, encounter: 17, page_size: 2 });
    const other = combatKeys.consequenceOutcomes({ character: 10, encounter: 18, page_size: 2 });
    queryClient.setQueryData(mine, []);
    queryClient.setQueryData(other, []);

    handleCombatEncounterStatePayload({ encounter_id: 17, round_number: 4 });

    expect(queryClient.getQueryState(mine)?.isInvalidated).toBe(true);
    expect(queryClient.getQueryState(other)?.isInvalidated).toBe(false);
  });

  // Regression for #3771: an automatic defensive pull is paid while a round resolves, and
  // the balance on screen stayed old until a reload.
  it('marks the resonance balances stale', () => {
    const balances = [...magicKeys.characterResonanceList(), 100];
    queryClient.setQueryData(balances, []);

    handleCombatEncounterStatePayload({ encounter_id: 17, round_number: 5 });

    expect(queryClient.getQueryState(balances)?.isInvalidated).toBe(true);
  });

  // Regression for a player struck by a cast: the page learned of a new fight only on a reload.
  it("asks again which fight the scene holds, so a new one shows on everybody's page", () => {
    const sceneFights = combatKeys.encountersForScene(4);
    queryClient.setQueryData(sceneFights, []);

    handleCombatEncounterStatePayload({ encounter_id: 19, round_number: 1 });

    expect(queryClient.getQueryState(sceneFights)?.isInvalidated).toBe(true);
  });
});
