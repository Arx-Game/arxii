/**
 * RitualSessionDetailPage — full view of a single ritual session.
 *
 * Initiator view: shows Fire/Cancel controls + polling for live updates.
 * Participant view: read-only with a Respond button that opens the response dialog.
 *
 * The detail endpoint does not carry participant_fields schema. The response dialog
 * is passed the ritual's participant_fields from the ritual object (fetched via
 * useRitual when needed). For Slice B, we skip the participant_fields form in the
 * inline response and route them through the dialog props.
 *
 * Threshold logic (client-side derivation per spec):
 *   FORMATION  — all participants ACCEPTED, count ≥ 2
 *   INDUCTION  — more ACCEPTED than DECLINED, count ≥ 2
 *   BILATERAL  — exactly 2 ACCEPTED
 */

import { useState } from 'react';
import { useParams, useNavigate } from 'react-router-dom';
import { toast } from 'sonner';
import { useActiveCharacterId } from '@/gm-adjudication/useActiveCharacterId';
import { ErrorBoundary } from '@/components/ErrorBoundary';
import { Skeleton } from '@/components/ui/skeleton';
import { Button } from '@/components/ui/button';
import {
  useRitualSessionDetail,
  useFireRitualSession,
  useCancelRitualSession,
} from '@/rituals/queries';
import { RitualSessionResponseDialog } from '../components/RitualSessionResponseDialog';
import { SessionTerms } from '../components/SessionTerms';
import { isSessionOver, type RitualSessionDetail } from '../api';
import type { RitualInputSchema } from '../types';

// ---------------------------------------------------------------------------
// Loading skeleton
// ---------------------------------------------------------------------------

function DetailSkeleton() {
  return (
    <div className="space-y-4" data-testid="detail-skeleton">
      <Skeleton className="h-8 w-64" />
      <Skeleton className="h-4 w-full" />
      <Skeleton className="h-4 w-3/4" />
      <Skeleton className="h-32 w-full" />
    </div>
  );
}

// ---------------------------------------------------------------------------
// Threshold derivation
// ---------------------------------------------------------------------------

function isThresholdMet(session: RitualSessionDetail): boolean {
  const { participants, participation_rule } = session;
  const accepted = participants.filter((p) => p.state === 'ACCEPTED').length;
  const declined = participants.filter((p) => p.state === 'DECLINED').length;
  const total = participants.length;

  switch (participation_rule) {
    case 'FORMATION':
      // All accepted, at least 2 participants
      return total >= 2 && accepted === total;
    case 'INDUCTION':
      // More accepted than declined, at least 2 participants total
      return total >= 2 && accepted > declined;
    case 'BILATERAL':
      // Exactly 2 accepted
      return accepted === 2;
    default:
      // Unknown rule: require all accepted with ≥ 2 (safe fallback)
      return total >= 2 && accepted === total;
  }
}

// ---------------------------------------------------------------------------
// State badge
// ---------------------------------------------------------------------------

const STATE_LABELS: Record<string, string> = {
  INVITED: 'Invited',
  ACCEPTED: 'Accepted',
  DECLINED: 'Declined',
};

const STATE_CLASSES: Record<string, string> = {
  INVITED: 'bg-yellow-100 text-yellow-800',
  ACCEPTED: 'bg-green-100 text-green-800',
  DECLINED: 'bg-red-100 text-red-800',
};

// ---------------------------------------------------------------------------
// Mutation error message
// ---------------------------------------------------------------------------

/** Derive a user-facing error string from a mutation's error state, or null. */
function mutationErrorMessage(
  mutation: { isError: boolean; error: unknown },
  fallback: string
): string | null {
  if (!mutation.isError) return null;
  return mutation.error instanceof Error ? mutation.error.message : fallback;
}

function StateBadge({ state }: { state: string }) {
  const label = STATE_LABELS[state] ?? state;
  const cls = STATE_CLASSES[state] ?? 'bg-muted text-muted-foreground';
  return <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${cls}`}>{label}</span>;
}

// ---------------------------------------------------------------------------
// Participant row
// ---------------------------------------------------------------------------

function ParticipantRow({ participant }: { participant: RitualSessionDetail['participants'][0] }) {
  return (
    <div className="flex items-center justify-between gap-4 rounded-md border bg-muted/30 px-3 py-2">
      <div className="flex items-center gap-2">
        <span className="text-sm font-medium">{participant.character_name}</span>
        <StateBadge state={participant.state} />
      </div>
      {participant.responded_at && (
        <span className="text-xs text-muted-foreground">
          {new Date(participant.responded_at).toLocaleDateString()}
        </span>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Inner page
// ---------------------------------------------------------------------------

interface DetailInnerProps {
  sessionId: number;
  /** Set where the session opens over another page: called in place of leaving for a list. */
  onDone?: () => void;
}

export function RitualSessionDetailInner({ sessionId, onDone }: DetailInnerProps) {
  const navigate = useNavigate();
  // The character this tab acts as. Its id == CharacterSheet pk.
  const characterSheetId = useActiveCharacterId();

  // Over another page the answer opens at once, and closing it closes the session too.
  const [respondOpen, setRespondOpen] = useState(onDone !== undefined);
  const [cancelConfirm, setCancelConfirm] = useState(false);

  const { data: session, isLoading, isError, error } = useRitualSessionDetail(sessionId);
  const fireMutation = useFireRitualSession();
  const cancelMutation = useCancelRitualSession();

  if (isLoading) return <DetailSkeleton />;

  if (isSessionOver(error)) {
    return (
      <p className="py-8 text-center text-muted-foreground">
        This ritual has been performed or called off.
      </p>
    );
  }

  if (isError || !session) {
    return (
      <p className="py-8 text-center text-destructive" data-testid="detail-error">
        Failed to load session. It may have expired or been cancelled.
      </p>
    );
  }

  // Determine the current user's role in this session
  const isInitiator = session.initiator_id === characterSheetId;
  // Somebody invited under two faces holds two rows: the one they joined on counts (#5403).
  const myRows = characterSheetId
    ? session.participants.filter((p) => p.character_sheet_id === characterSheetId)
    : [];
  const myParticipant = myRows.find((p) => p.state === 'ACCEPTED') ?? myRows[0];
  const canRespond =
    !isInitiator && myParticipant?.state === 'INVITED' && characterSheetId !== null;

  const thresholdMet = isThresholdMet(session);

  function handleFire() {
    fireMutation.mutate(sessionId, {
      onSuccess: () => {
        toast.success(`${session?.ritual_name} is performed.`);
        if (onDone) onDone();
        // result_kind/result_id are not exposed in the response, so the list is next.
        else navigate('/rituals');
      },
    });
  }

  function handleCancel() {
    cancelMutation.mutate(sessionId, {
      onSuccess: () => {
        if (onDone) onDone();
        else navigate('/rituals/sessions/inbox');
      },
    });
  }

  const fireError = mutationErrorMessage(fireMutation, 'Failed to perform the ritual');
  const cancelError = mutationErrorMessage(cancelMutation, 'Failed to cancel session');

  return (
    <div className="space-y-6">
      {/* Header */}
      <div>
        <h1 className="text-2xl font-bold" data-testid="session-ritual-name">
          {session.ritual_name}
        </h1>
        <p className="mt-1 text-sm text-muted-foreground">
          Initiated by <span className="font-medium">{session.initiator_name}</span>
        </p>
      </div>

      {/* Proposed terms */}
      {session.proposed_terms && (
        <div className="rounded-md bg-muted px-3 py-2 text-sm italic text-muted-foreground">
          {session.proposed_terms}
        </div>
      )}

      <SessionTerms terms={session.terms} />

      {/* Error banners */}
      {fireError && (
        <div className="rounded-md bg-destructive/10 px-4 py-3 text-sm text-destructive">
          {fireError}
        </div>
      )}
      {cancelError && (
        <div className="rounded-md bg-destructive/10 px-4 py-3 text-sm text-destructive">
          {cancelError}
        </div>
      )}

      {/* Participants */}
      <section>
        <h2 className="mb-2 text-lg font-semibold">Participants</h2>
        <div className="space-y-2" data-testid="participants-list">
          {session.participants.map((p) => (
            <ParticipantRow key={`${p.character_sheet_id}-${p.character_name}`} participant={p} />
          ))}
        </div>
        {/* Threshold status */}
        {!thresholdMet && (
          <p className="mt-2 text-sm text-muted-foreground">Waiting for replies.</p>
        )}
      </section>

      {/* Actions */}
      <div className="flex flex-wrap gap-3">
        {isInitiator && (
          <>
            <Button
              onClick={handleFire}
              disabled={!thresholdMet || fireMutation.isPending}
              data-testid="fire-button"
            >
              {fireMutation.isPending ? 'Performing…' : 'Perform Ritual'}
            </Button>

            {cancelConfirm ? (
              <div className="flex gap-2">
                <span className="self-center text-sm text-muted-foreground">
                  Cancel this session?
                </span>
                <Button
                  variant="destructive"
                  size="sm"
                  onClick={handleCancel}
                  disabled={cancelMutation.isPending}
                  data-testid="cancel-confirm-button"
                >
                  {cancelMutation.isPending ? 'Cancelling…' : 'Yes, cancel'}
                </Button>
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => setCancelConfirm(false)}
                  disabled={cancelMutation.isPending}
                >
                  Keep
                </Button>
              </div>
            ) : (
              <Button
                variant="outline"
                onClick={() => setCancelConfirm(true)}
                data-testid="cancel-button"
              >
                Cancel Session
              </Button>
            )}
          </>
        )}

        {canRespond && characterSheetId !== null && (
          <>
            <Button onClick={() => setRespondOpen(true)} data-testid="respond-button">
              Respond
            </Button>
            <RitualSessionResponseDialog
              session={session}
              participantId={characterSheetId}
              participantFieldsSchema={
                session.participant_fields &&
                (session.participant_fields as unknown as RitualInputSchema['fields']).length > 0
                  ? { fields: session.participant_fields as unknown as RitualInputSchema['fields'] }
                  : null
              }
              open={respondOpen}
              onOpenChange={(open) => {
                setRespondOpen(open);
                if (!open) onDone?.();
              }}
              onSuccess={() => {
                setRespondOpen(false);
              }}
            />
          </>
        )}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Page export
// ---------------------------------------------------------------------------

export function RitualSessionDetailPage() {
  const { id } = useParams<{ id: string }>();
  const sessionId = id ? Number(id) : 0;

  if (!sessionId || isNaN(sessionId)) {
    return (
      <div className="container mx-auto px-4 py-6 sm:px-6 sm:py-8 lg:px-8">
        <p className="text-destructive">Ritual session not found.</p>
      </div>
    );
  }

  return (
    <div className="container mx-auto px-4 py-6 sm:px-6 sm:py-8 lg:px-8">
      <ErrorBoundary>
        <RitualSessionDetailInner sessionId={sessionId} />
      </ErrorBoundary>
    </div>
  );
}
