/**
 * RitualSessionResponseDialog — invitee accepts (with participant_fields form) or declines.
 *
 * Props:
 *   session        — full RitualSessionDetail (from useRitualSessionDetail)
 *   participantId  — the current user's character sheet id (used to look up their participant row)
 *   open           — dialog open state
 *   onOpenChange   — close handler
 *   onSuccess      — called after accept or decline succeeds
 *
 * The ritual's participant_fields schema is NOT in RitualSessionDetail — it lives in the
 * ritual's input_schema.participant_fields. Since we don't always have the full ritual
 * here, participant_fields schema is passed as an optional prop. If absent, only the
 * Decline button and a plain Accept button (no form) are shown.
 *
 * --- depends_on path resolution ---
 * Two strategies, tried together:
 *
 *  1. Session-reference path (induction): CovenantRolePickerField declares
 *     `depends_on: "session.target_covenant.covenant_type"`. We resolve this by:
 *     a. Reading covenant_type off the COVENANT-kind entry in session.session_references.
 *     b. Injecting it into formValues under the full depends_on key.
 *
 *  2. Bare session-kwargs key (formation): CovenantRolePickerField declares
 *     `depends_on: "covenant_type"`. We inject all string/number session_kwargs
 *     under their bare keys, so the picker finds the value directly — no fetch.
 *
 * CovenantRolePickerField reads formValues[field.depends_on]; the key matches the
 * depends_on string, so no changes are needed to CovenantRolePickerField itself.
 *
 * --- applies_to gating ---
 * Fields with applies_to === "candidate_only" are hidden from the initiator. The
 * effectiveSchema reflects only the fields the viewer should fill in.
 *
 * --- emits_reference ---
 * On accept, fields with emits_reference are sent as typed references entries (not
 * participant_kwargs). COVENANT_ROLE → ref_covenant_role_id; COVENANT → ref_covenant_id.
 */

import { useMemo, useState } from 'react';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import { extractErrorMessage } from '@/lib/errors';
import { allAnswered, splitAnswers } from '../answers';
import { RitualForm } from './RitualForm';
import { SessionTerms } from './SessionTerms';
import { useAcceptRitualSession, useDeclineRitualSession } from '@/rituals/queries';
import type { RitualSessionDetail } from '../api';
import type { RitualInputSchema } from '../types';

// ---------------------------------------------------------------------------
// Props
// ---------------------------------------------------------------------------

export interface RitualSessionResponseDialogProps {
  session: RitualSessionDetail;
  participantId: number;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** Optional participant_fields schema — when provided, Accept shows the form. */
  participantFieldsSchema?: RitualInputSchema | null;
  onSuccess?: () => void;
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

/**
 * The type of the covenant the session is about, from its session-level COVENANT reference.
 * The invited candidate is no member yet and may not read the covenant itself (#5765).
 * session_references is typed as `string` in the generated schema (SerializerMethodField),
 * but at runtime it's an array of reference objects.
 */
function targetCovenantType(session: RitualSessionDetail): string | null {
  const raw = session.session_references as unknown;
  if (!Array.isArray(raw)) return null;
  const refs = raw as Array<{ kind: string; covenant_type?: string }>;
  return refs.find((r) => r.kind === 'COVENANT')?.covenant_type ?? null;
}

/**
 * Extract session_kwargs as a flat record suitable for depends_on resolution.
 *
 * FORMATION's chosen_covenant_role field uses depends_on: "covenant_type" — a
 * bare key into session_kwargs. By injecting all session kwargs under their
 * bare keys, CovenantRolePickerField finds the value via formValues[field.depends_on].
 *
 * Only string and number values are injected; nested objects/arrays are skipped
 * (no current depends_on key references them).
 */
function extractSessionKwargsForDependsOn(sessionKwargs: unknown): Record<string, string | number> {
  const result: Record<string, string | number> = {};
  if (typeof sessionKwargs !== 'object' || sessionKwargs === null) return result;
  const kw = sessionKwargs as Record<string, unknown>;
  for (const [k, v] of Object.entries(kw)) {
    if (typeof v === 'string' || typeof v === 'number') {
      result[k] = v;
    }
  }
  return result;
}

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

/** Whichever of the two mutations failed, in the player's words. */
function mutationErrorText(
  accept: { isError: boolean; error: unknown },
  decline: { isError: boolean; error: unknown }
): string | null {
  if (accept.isError) return extractErrorMessage(accept.error, 'Operation failed');
  if (decline.isError) return extractErrorMessage(decline.error, 'Operation failed');
  return null;
}

export function RitualSessionResponseDialog({
  session,
  participantId,
  open,
  onOpenChange,
  participantFieldsSchema,
  onSuccess,
}: RitualSessionResponseDialogProps) {
  // Gate fields by applies_to: the initiator does not see candidate_only fields.
  // Hoisted above useState so the initial seed uses the same filtered field set.
  const isInitiator = participantId === session.initiator_id;
  const effectiveSchema = useMemo(() => {
    if (!participantFieldsSchema) return participantFieldsSchema;
    const visibleFields = participantFieldsSchema.fields.filter(
      (f) => !(f.applies_to === 'candidate_only' && isInitiator)
    );
    return { ...participantFieldsSchema, fields: visibleFields };
  }, [participantFieldsSchema, isInitiator]);

  const [participantValues, setParticipantValues] = useState<
    Record<string, string | number | null>
  >(() => {
    if (!effectiveSchema) return {};
    return Object.fromEntries(effectiveSchema.fields.map((f) => [f.name, null]));
  });

  const acceptMutation = useAcceptRitualSession();
  const declineMutation = useDeclineRitualSession();

  // Resolve depends_on paths.
  //
  // Two resolution strategies, tried in order:
  //  1. Session-reference path (induction): "session.target_covenant.covenant_type"
  //     — read the covenant_type the server sends with the COVENANT reference.
  //  2. Bare session-kwargs key (formation): "covenant_type"
  //     — read the value directly from session.session_kwargs.
  //
  // CovenantRolePickerField reads formValues[field.depends_on]; we inject the
  // resolved value under that key so the picker can find it.
  /**
   * What the session says already, for the fields that depend on it (e.g.
   * CovenantRolePickerField). Never mixed into the participant's own answers.
   */
  const resolvedValues: Record<string, string | number | null> = {
    // Session-kwargs values: inject every session kwarg under its bare key so
    // fields with depends_on pointing at a session kwarg (e.g. "covenant_type"
    // in FORMATION) resolve without a separate fetch.
    ...extractSessionKwargsForDependsOn(session.session_kwargs),
    // Session-reference path (induction): the resolved covenant_type from the
    // COVENANT session-reference, injected under the full path key.
    'session.target_covenant.covenant_type': targetCovenantType(session),
  };

  function resetForm() {
    setParticipantValues(
      effectiveSchema ? Object.fromEntries(effectiveSchema.fields.map((f) => [f.name, null])) : {}
    );
    acceptMutation.reset();
    declineMutation.reset();
  }

  function handleOpenChange(next: boolean) {
    onOpenChange(next);
    if (!next) resetForm();
  }

  function handleDecline() {
    declineMutation.mutate(session.id, {
      onSuccess: () => {
        handleOpenChange(false);
        onSuccess?.();
      },
    });
  }

  function handleAccept() {
    const own = splitAnswers(effectiveSchema?.fields ?? [], participantValues);
    acceptMutation.mutate(
      {
        id: session.id,
        body: {
          participant_kwargs: own.kwargs,
          references: own.references,
        },
      },
      {
        onSuccess: () => {
          handleOpenChange(false);
          onSuccess?.();
        },
      }
    );
  }

  const hasSchema = effectiveSchema && effectiveSchema.fields.length > 0;

  // Required-field validation: all required participant_fields must have a value
  const canAccept = allAnswered(effectiveSchema?.fields ?? [], participantValues);

  const isPending = acceptMutation.isPending || declineMutation.isPending;

  const errorMessage = mutationErrorText(acceptMutation, declineMutation);

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>Respond to Invitation</DialogTitle>
          <DialogDescription>
            {session.ritual_name} from {session.initiator_name}
          </DialogDescription>
        </DialogHeader>

        {/* Proposed terms */}
        {session.proposed_terms && (
          <p className="mt-4 rounded-md bg-muted px-3 py-2 text-sm italic text-muted-foreground">
            {session.proposed_terms}
          </p>
        )}

        <SessionTerms terms={session.terms} />

        {/* Error banner */}
        {errorMessage && (
          <div className="mt-4 rounded-md bg-destructive/10 px-4 py-3 text-sm text-destructive">
            <p>{errorMessage}</p>
          </div>
        )}

        {/* Participant fields form (shown before accepting) */}
        {hasSchema && (
          <div className="mt-4">
            {effectiveSchema.fields.some((field) => field.required) && (
              <p className="mb-2 text-sm font-medium text-foreground">
                Choices (required to accept):
              </p>
            )}
            <RitualForm
              schema={effectiveSchema}
              values={participantValues}
              otherValues={resolvedValues}
              onChange={setParticipantValues}
              disabled={isPending}
              characterSheetId={participantId}
            />
          </div>
        )}

        <DialogFooter className="mt-6 flex gap-2">
          <Button
            type="button"
            variant="outline"
            onClick={() => handleOpenChange(false)}
            disabled={isPending}
          >
            Close
          </Button>
          <Button
            type="button"
            variant="destructive"
            onClick={handleDecline}
            disabled={isPending}
            data-testid="decline-button"
          >
            {declineMutation.isPending ? 'Declining…' : 'Decline'}
          </Button>
          <Button
            type="button"
            onClick={handleAccept}
            disabled={!canAccept || isPending}
            data-testid="accept-button"
          >
            {acceptMutation.isPending ? 'Accepting…' : 'Accept'}
          </Button>
        </DialogFooter>

        {/* Note about participantId (used externally for display; no-op here) */}
        <input type="hidden" value={participantId} />
      </DialogContent>
    </Dialog>
  );
}
