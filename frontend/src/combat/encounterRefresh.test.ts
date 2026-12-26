import { QueryObserver } from '@tanstack/react-query';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { handleCombatEncounterStatePayload } from '@/hooks/handleCombatEncounterStatePayload';
import { handleInteractionPayload } from '@/hooks/handleInteractionPayload';
import type { InteractionWsPayload } from '@/hooks/types';
import { queryClient } from '@/queryClient';
import { combatKeys } from './queries';

const SCENE = 9;
const read = vi.fn();
let close: () => void;

function resultLine(id: number) {
  const line = { id, mode: 'outcome', scene_id: SCENE, content: 'She strikes and misses.' };
  const row = {
    ...line,
    persona: { id: 1, name: 'Narrator', thumbnail_url: '' },
    timestamp: '2026-12-26T00:00:00Z',
    place_id: null,
    place_name: null,
    receiver_persona_ids: [],
    target_persona_ids: [],
  } as InteractionWsPayload;
  handleInteractionPayload('Ysmay', row, vi.fn(), vi.fn(), vi.fn());
}

beforeEach(() => {
  vi.useFakeTimers();
  read.mockReset().mockImplementation(async () => ({ id: 17, scene: SCENE }));
  queryClient.setQueryData(combatKeys.encounter(17), { id: 17, scene: SCENE });
  // The fight panel is open: something on the page is reading this encounter.
  close = new QueryObserver(queryClient, {
    queryKey: combatKeys.encounter(17),
    queryFn: read,
    staleTime: Infinity,
  }).subscribe(() => {});
});

afterEach(() => {
  close();
  queryClient.clear();
  vi.useRealTimers();
});

// Regression for a round in a crowded fight: each of its result lines read the whole
// fight again, so one round asked the server twelve times for each open page.
it('reads the fight once for all the result lines of a round', async () => {
  for (let id = 1; id <= 10; id += 1) {
    resultLine(id);
    await vi.advanceTimersByTimeAsync(50);
  }
  handleCombatEncounterStatePayload({ encounter_id: 17, round_number: 2 });
  await vi.advanceTimersByTimeAsync(5000);

  expect(read).toHaveBeenCalledTimes(1);
});

it('still reads the fight when a result line comes with no word of a new round', async () => {
  resultLine(1);
  await vi.advanceTimersByTimeAsync(5000);

  expect(read).toHaveBeenCalledTimes(1);
});
