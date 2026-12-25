import { toast } from 'sonner';
import type { NavigateFunction } from 'react-router-dom';
import type { InteractionWsPayload } from './types';
import type { AppDispatch } from '@/store/store';
import { store } from '@/store/store';
import { addAmbientInteraction, addSceneInteraction, setActiveThreadTab } from '@/store/gameSlice';
import { myRosterEntry, switchTabCharacter } from '@/store/switchTabCharacter';
import { actingPersonaId } from '@/roster/persona';
import type { MyRosterEntry } from '@/roster/types';
import { queryClient } from '@/queryClient';
import { combatKeys } from '@/combat/queries';
import type { EncounterDetail } from '@/combat/types';
import { getThreadKey } from '@/scenes/hooks/useThreading';
import { wsPayloadToInteraction } from '@/scenes/hooks/useSceneInteractions';
import { narrativeBodyCache } from '@/game/narrativeRetention';
import { refreshSceneFeedRow } from '@/scenes/sceneFeedCache';

export function handleInteractionPayload(
  character: MyRosterEntry['name'],
  payload: InteractionWsPayload,
  dispatch: AppDispatch,
  navigate: NavigateFunction,
  connect: (name: MyRosterEntry['name']) => unknown
) {
  // Redux keeps bounded metadata only; body text lives in the normalized LRU.
  narrativeBodyCache.put(payload);
  if (payload.scene_id == null) {
    dispatch(addAmbientInteraction({ character, interaction: payload }));
  } else {
    dispatch(addSceneInteraction({ character, interaction: payload }));
    // An entrance carries the endorsers of the whole entry only on a re-read, and a
    // disguised pose's endorsee is hidden on the frame though a viewer who has
    // discovered the disguise sees it on the re-read (#4508).
    // A roll's row is read again for the people the server tells more than the room (#5381):
    // its roller reads what it was about, and staff read that and the reverie. The frame
    // itself carries neither.
    if (
      payload.entry_endorsers?.length ||
      (payload.mode === 'pose' && payload.endorsee_sheet_id === null) ||
      carriesRollToReadAgain(character, payload)
    ) {
      refreshSceneFeedRow(queryClient, {
        interactionId: payload.id,
        sceneId: payload.scene_id,
      }).catch((error) => console.error('Failed to refresh a live entrance', error));
    }
  }
  maybeToastWhisperAttention(character, payload, dispatch, navigate, connect);
  refreshEncounterOnOutcome(payload);
}

/**
 * An outcome line for a scene means a round or standoff step just resolved (#4147), so
 * the combat encounter for that scene is stale. The encounter queries already live in
 * the React Query cache with their `scene` id, so no separate "open encounter"
 * registry is needed; invalidating refetches only the ones with a mounted observer.
 */
function refreshEncounterOnOutcome(payload: InteractionWsPayload) {
  if (payload.mode !== 'outcome' || payload.scene_id == null) return;
  const cached = queryClient.getQueriesData<EncounterDetail>({
    queryKey: [...combatKeys.all, 'encounter'],
  });
  for (const [queryKey, encounter] of cached) {
    if (encounter?.scene !== payload.scene_id) continue;
    queryClient.invalidateQueries({ queryKey }).catch(() => {});
  }
}

/**
 * Interaction ids already toasted (#2166) — mirrors DuelChallengeNotifier's
 * `toastedIds` dedupe idiom, but module-level rather than a ref: this file has
 * no component instance, and `useGameSocket` opens one socket per character
 * (a fresh mount doesn't replay past frames), so a plain module `Set` is safe.
 *
 * Keyed by `${character}:${payload.id}` rather than bare `payload.id` — the
 * same whisper is delivered once per receiving character's own socket (e.g.
 * two of the player's characters both on the receiver list), and a bare-id
 * key would let whichever character's frame processes first swallow the
 * other's legitimate attention toast. A cap bounds unbounded growth for a
 * long-lived session; this Set is best-effort spam protection, not a
 * correctness-critical cache, so a blunt full clear at the cap is fine.
 */
const toastedWhisperIds = new Set<string>();
const MAX_TOASTED_WHISPER_IDS = 500;

/**
 * Own-persona detection (#2166 Task 3 decision, documented per the plan's
 * framework): a session's own persona id is NOT in Redux (only the roster
 * query has it), so this reads `primary_persona_id` for the RECEIVING
 * character straight out of the React Query cache via `queryClient
 * .getQueryData(['my-roster-entries'])` — the same cache
 * `useMyRosterEntriesQuery` populates, and the same field (`primary_persona_id`)
 * Task 2's `sessionAttention` call sites already use as "this session's
 * persona" for thread-key grouping, so the definition of "my persona" stays
 * consistent across the badge and the toast. By the time any socket message
 * arrives the roster has always already been fetched (a session can't exist
 * without the roster resolving the character first), so the cache is expected
 * to be warm; if it is ever empty (`ownPersonaId` stays `null`) this
 * deliberately does NOT suppress the toast — per the plan's documented MVP
 * fallback, a false-positive toast on a rare self-echo is preferable to
 * silently dropping a real cross-character whisper.
 */
function ownPersonaId(character: MyRosterEntry['name']): number | null {
  const rosterEntries = queryClient.getQueryData<MyRosterEntry[]>(['my-roster-entries']);
  return actingPersonaId(rosterEntries?.find((entry) => entry.name === character));
}

/**
 * Whether a live row carries a roll this viewer reads more of than the room does (#5381): one
 * rolled under the receiving character's own face, or any roll for a staff account. The
 * server decides what the re-read holds; a player who is neither gets no second request.
 */
function carriesRollToReadAgain(
  character: MyRosterEntry['name'],
  payload: InteractionWsPayload
): boolean {
  const lines = payload.check_lines ?? [];
  if (lines.length === 0) return false;
  if (store.getState().auth.account?.is_staff) return true;
  const mine = ownPersonaId(character);
  return mine != null && lines.some((line) => line.roller_persona_id === mine);
}

function maybeToastWhisperAttention(
  character: MyRosterEntry['name'],
  payload: InteractionWsPayload,
  dispatch: AppDispatch,
  navigate: NavigateFunction,
  connect: (name: MyRosterEntry['name']) => unknown
) {
  if (payload.mode !== 'whisper') return;

  const activeCharacter = store.getState().game.active;
  if (character === activeCharacter) return;

  const myPersonaId = ownPersonaId(character);
  if (myPersonaId != null && payload.persona.id === myPersonaId) return;

  const toastKey = `${character}:${payload.id}`;
  if (toastedWhisperIds.has(toastKey)) return;
  if (toastedWhisperIds.size > MAX_TOASTED_WHISPER_IDS) toastedWhisperIds.clear();
  toastedWhisperIds.add(toastKey);

  const threadKey = getThreadKey(wsPayloadToInteraction(payload));

  toast(`Whisper to ${character} from ${payload.persona.name}`, {
    action: {
      label: 'Switch',
      onClick: () => {
        const entry = myRosterEntry((each) => each.name === character);
        if (entry) {
          void dispatch(switchTabCharacter(entry, connect));
          dispatch(setActiveThreadTab({ character, threadKey }));
        }
        if (window.location.pathname !== '/game') {
          navigate('/game');
        }
      },
    },
  });
}
