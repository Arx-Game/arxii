import { selectedWoundId, type WoundSummary } from './woundLabels';
import { useWounds } from './woundQueries';

const NO_WOUNDS: readonly WoundSummary[] = [];

interface Args {
  /** The patient's combat participant id, or null with no patient (nothing is read). */
  patientParticipantId: number | null;
  /** The healer's own character id. */
  viewerCharacterId: number;
  /** The fight's round, so each round reads the wounds again. */
  round: number | null;
  /** The wound the healer picked this round, if any. */
  picked: number | null;
  /** The wound the round's declaration already names, if any. */
  declared: number | null;
}

/** The patient's wounds and the one shown as picked (#5436). */
export function useWoundChoice({
  patientParticipantId,
  viewerCharacterId,
  round,
  picked,
  declared,
}: Args) {
  const { data } = useWounds(patientParticipantId, viewerCharacterId, round);
  const wounds = data?.results ?? NO_WOUNDS;
  return { wounds, selectedId: selectedWoundId(wounds, picked, declared) };
}
