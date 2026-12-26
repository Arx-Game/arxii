import type { EncounterDetail } from '../types';

export interface CommitmentPanelProps {
  encounter: EncounterDetail;
}

function weakenedNote(times: number): string {
  if (times <= 0) return '';
  return ` (weakened ${times} ${times === 1 ? 'time' : 'times'})`;
}

/** Observable commitment, reaction, and ally-protection state for coordination. */
export function CommitmentPanel({ encounter }: CommitmentPanelProps) {
  const commitments = encounter.sustained_actions ?? [];
  const protection = encounter.protection_commitments ?? [];
  const reactions = encounter.participants.filter(
    (p) => p.reactions_used != null && p.reactions_used > 0
  );
  if (commitments.length === 0 && protection.length === 0 && reactions.length === 0) return null;
  return (
    <section
      className="space-y-2 rounded-md border border-border bg-muted/20 p-3"
      data-testid="commitment-panel"
    >
      <h3 className="section-label">Commitments & reactions</h3>
      {commitments.map((commitment) => (
        <p
          key={commitment.id}
          className="text-xs text-foreground"
          data-testid="sustained-commitment"
        >
          {commitment.participant_name} holds {commitment.subject}. Rounds left:{' '}
          {commitment.rounds_until_resolution}
          {weakenedNote(commitment.downgrades)}.
        </p>
      ))}
      {protection.map((item, index) => (
        <p
          key={`${item.participant_id}-${item.maneuver}-${index}`}
          className="text-xs text-foreground"
          data-testid="protection-commitment"
        >
          {item.participant_name} commits to {item.maneuver === 'cover' ? 'cover' : 'interpose for'}{' '}
          {item.protected_participant_name ?? 'an ally'}.
        </p>
      ))}
      {reactions.map((participant) => (
        <p
          key={participant.id}
          className="text-xs text-muted-foreground"
          data-testid="reaction-availability"
        >
          {participant.character_name}: {participant.reactions_used} reaction
          {participant.reactions_used === 1 ? '' : 's'} this round
        </p>
      ))}
    </section>
  );
}
