import { useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { HeartPulse } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { actingPersonaId } from '@/roster/persona';
import { useBrowsingIdentity } from '@/roster/useBrowsingIdentity';
import { extractErrorMessage } from '@/lib/errors';
import { useTreatmentCandidates } from '../queries';
import { createActionRequest, TREAT_CONDITION_ACTION_KEY } from '@/scenes/actionQueries';
import { showActionResponse } from '@/scenes/components/showActionResultNotes';
import { refreshActionOutcome } from '@/scenes/actionOutcome';
import { WoundOption } from '@/vitals/components/WoundPicker';
import { selectedWoundId } from '@/vitals/woundLabels';
import type { TreatmentCandidate } from '../api';

interface Props {
  sceneId: string;
  targetPersonaId: number | null;
  /** The target's name, for the "Treat [target] with [treatment]" header of a wound list. */
  targetName: string;
}

/**
 * The request field that names a candidate's target. Mutually exclusive: only the id matching
 * the target effect type is set, so the other keys are genuinely absent (mirrors ActionPanel's
 * commitAction conditional-spread pattern; tests assert not.toHaveProperty).
 */
function targetIdField(candidate: TreatmentCandidate) {
  if (candidate.target_effect_type === 'wound' && candidate.wound !== null) {
    return { target_wound_id: candidate.wound.id };
  }
  const effectId = candidate.target_effect?.id;
  return candidate.target_effect_type === 'condition'
    ? { target_condition_instance_id: effectId }
    : { target_pending_alteration_id: effectId };
}

/** The key of one candidate row that is not a wound. */
function candidateKey(candidate: TreatmentCandidate): string {
  return `${candidate.treatment.id}-${candidate.target_effect_type}-${candidate.target_effect?.id}`;
}

/** One entry of the panel: a mending treatment with every wound it reaches, or one other row. */
type PanelItem =
  | { kind: 'wounds'; treatmentId: number; candidates: TreatmentCandidate[] }
  | { kind: 'single'; candidate: TreatmentCandidate };

/** Groups the wound candidates of each treatment into one entry, in the order first met. */
function panelItems(candidates: readonly TreatmentCandidate[]): PanelItem[] {
  const items: PanelItem[] = [];
  const groups = new Map<number, TreatmentCandidate[]>();
  for (const candidate of candidates) {
    if (candidate.target_effect_type !== 'wound' || candidate.wound === null) {
      items.push({ kind: 'single', candidate });
      continue;
    }
    const group = groups.get(candidate.treatment.id);
    if (group !== undefined) {
      group.push(candidate);
      continue;
    }
    const created = [candidate];
    groups.set(candidate.treatment.id, created);
    items.push({ kind: 'wounds', treatmentId: candidate.treatment.id, candidates: created });
  }
  return items;
}

interface WoundGroupProps {
  targetName: string;
  candidates: readonly TreatmentCandidate[];
  pendingTreatmentId: number | null;
  onOffer: (candidate: TreatmentCandidate) => void;
}

/**
 * The wounds one mending treatment reaches (#5436), as the approved demo draws it: a header
 * naming the patient and the treatment, one pickable row per wound with the most healable
 * picked, and one button that offers the treatment on the picked wound.
 */
function WoundTreatmentGroup({
  targetName,
  candidates,
  pendingTreatmentId,
  onOffer,
}: WoundGroupProps) {
  const [pickedId, setPickedId] = useState<number | null>(null);
  const wounds = candidates.flatMap((candidate) => (candidate.wound ? [candidate.wound] : []));
  const selectedId = selectedWoundId(wounds, pickedId, null);
  const chosen = candidates.find((candidate) => candidate.wound?.id === selectedId) ?? null;
  const treatment = candidates[0].treatment;
  return (
    <div className="space-y-2" data-testid={`treat-group-${treatment.id}`}>
      <p className="text-xs font-medium">
        <HeartPulse className="mr-1 inline h-3 w-3" />
        Treat {targetName} with {treatment.name}
      </p>
      <div className="space-y-1.5">
        {wounds.map((wound) => (
          <WoundOption
            key={wound.id}
            wound={wound}
            selected={wound.id === selectedId}
            onSelect={setPickedId}
            testId={`treat-wound-${wound.id}`}
          />
        ))}
      </div>
      {chosen !== null && chosen.bond_thread !== null && (
        <p className="text-xs italic text-muted-foreground">(requires bond thread)</p>
      )}
      <Button
        size="sm"
        disabled={chosen === null || pendingTreatmentId !== null}
        onClick={() => chosen !== null && onOffer(chosen)}
      >
        {pendingTreatmentId === treatment.id ? 'Offering…' : 'Offer treatment'}
      </Button>
    </div>
  );
}

/**
 * Panel listing treatments a helper may offer a target persona (#1486).
 *
 * Fetches candidate (treatment, target_effect) pairs from the treatments
 * discovery endpoint and POSTs an offer via the shared `createActionRequest`
 * path — the same seam ActionPanel uses for every action-request, not a
 * parallel `attemptTreatment`.  The backend creates a pending consent request;
 * the target responds separately.
 *
 * The panel resolves the helper's character ObjectDB pk (it splits the
 * discovery query's cache per character) and primary persona id (for the request
 * body) internally from the active roster entry — mirroring how ActionPanel and
 * PersonaContextMenu resolve these, so the parent only supplies the scene id
 * and target persona id.
 */
export function TreatActionPanel({ sceneId, targetPersonaId, targetName }: Props) {
  const queryClient = useQueryClient();
  const [offeredRequestId, setOfferedRequestId] = useState<number | null>(null);

  // Resolve the helper's character ObjectDB pk + primary persona from this
  // tab's browsing identity (#3479), the same resolution ActionPanel and
  // PersonaContextMenu perform.  characterId splits the discovery
  // query's cache per character; initiatorPersonaId goes on the action-request body.
  const { entry: activeEntry } = useBrowsingIdentity();
  const characterId = activeEntry?.character_id ?? null;
  const initiatorPersonaId = actingPersonaId(activeEntry);

  const { data, isLoading } = useTreatmentCandidates(targetPersonaId, characterId);
  const candidates = data?.candidates ?? [];

  const offerTreatment = useMutation({
    mutationFn: (candidate: TreatmentCandidate) => {
      return createActionRequest(sceneId, {
        action_key: TREAT_CONDITION_ACTION_KEY,
        initiator_persona: initiatorPersonaId ?? undefined,
        target_persona_id: targetPersonaId ?? undefined,
        treatment_id: candidate.treatment.id,
        ...targetIdField(candidate),
        // The backend ignores the client-supplied thread id and uses the matched
        // candidate's thread, but we send it to mirror the candidate. Harmless.
        ...(candidate.bond_thread !== null ? { bond_thread_id: candidate.bond_thread } : {}),
      });
    },
    onSuccess: (response) => {
      setOfferedRequestId(response.request_id ?? null);
      showActionResponse(response);
      refreshActionOutcome(queryClient, sceneId, characterId);
    },
  });

  // No target selected — muted prompt rather than a fetch.
  if (targetPersonaId === null) {
    return <p className="text-xs text-muted-foreground">Select a target to offer treatment.</p>;
  }

  if (isLoading) {
    return <p className="text-sm text-muted-foreground">Loading...</p>;
  }

  if (candidates.length === 0) {
    return <p className="text-sm text-muted-foreground">No treatable conditions.</p>;
  }

  const pendingTreatmentId = offerTreatment.isPending
    ? (offerTreatment.variables?.treatment.id ?? null)
    : null;

  return (
    <div className="space-y-2">
      {panelItems(candidates).map((item) => {
        if (item.kind === 'wounds') {
          return (
            <WoundTreatmentGroup
              key={`wounds-${item.treatmentId}`}
              targetName={targetName}
              candidates={item.candidates}
              pendingTreatmentId={pendingTreatmentId}
              onOffer={offerTreatment.mutate}
            />
          );
        }
        const { candidate } = item;
        const effectName = candidate.target_effect?.name ?? candidate.target_effect?.character_name;
        return (
          <div
            key={candidateKey(candidate)}
            className="flex items-center justify-between gap-2 rounded border border-muted px-2 py-1.5"
          >
            <div className="min-w-0 flex-1">
              <p className="truncate text-xs font-medium">
                <HeartPulse className="mr-1 inline h-3 w-3" />
                {candidate.treatment.name}
              </p>
              <p className="truncate text-xs text-muted-foreground">on {effectName ?? 'target'}</p>
              {candidate.bond_thread !== null && (
                <p className="text-xs italic text-muted-foreground">(requires bond thread)</p>
              )}
            </div>
            <Button
              size="sm"
              variant="outline"
              disabled={offerTreatment.isPending}
              onClick={() => offerTreatment.mutate(candidate)}
            >
              {pendingTreatmentId === candidate.treatment.id ? 'Offering…' : 'Offer'}
            </Button>
          </div>
        );
      })}

      {offeredRequestId !== null && offerTreatment.isSuccess && (
        <p className="text-xs text-muted-foreground" data-testid="treat-offer-confirmation">
          Offered: awaiting response (request #{offeredRequestId})
        </p>
      )}

      {offerTreatment.isError && (
        <p className="mt-1 text-xs text-destructive" role="alert">
          {extractErrorMessage(offerTreatment.error)}
        </p>
      )}
    </div>
  );
}
