/**
 * RitualSessionDraftDialog — initiator drafts a new ritual session.
 *
 * Renders the ritual's session-level `fields` array (from input_schema), the
 * `participant_fields` the initiator fills in for their own part (#5765), and an invitee
 * picker (multi-select via InviteePicker — a local multi-character search built inline
 * because CharacterSearchField only supports single selection).
 *
 * Submits via useDraftRitualSession(). On success, closes and calls onSuccess
 * with the session id so the caller can navigate to the detail page.
 */

import { useState } from 'react';
import type React from 'react';
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  NO_DESCRIPTION,
} from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { extractErrorMessage } from '@/lib/errors';
import { RitualForm } from './RitualForm';
import { useDraftRitualSession } from '@/rituals/queries';
import { usePersonaSearch } from '@/roster/usePersonaSearch';
import { useAppSelector } from '@/store/hooks';
import type { RoomStateObject } from '@/hooks/types';
import { allAnswered, splitAnswers, withoutOutdated } from '../answers';
import type { FieldValues } from '../answers';
import type { RitualWithSchema } from '../types';
import type { RitualSessionDraft } from '../api';
import { plainName } from '@/lib/plainName';

// ---------------------------------------------------------------------------
// Props
// ---------------------------------------------------------------------------

export interface RitualSessionDraftDialogProps {
  ritual: RitualWithSchema;
  /** The initiator's character sheet id: the resonance picker lists what this character
   *  holds. The server begins the ritual as the character the tab plays. */
  characterSheetId: number;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onSuccess?: (session: RitualSessionDraft) => void;
  /** Session-level references to include in the draft POST body (e.g. a COVENANT reference
   *  for induction rituals). Sent with the ones the form asks for; a field that would ask for
   *  a reference given here is not shown. */
  sessionReferences?: Array<Record<string, unknown>>;
}

// ---------------------------------------------------------------------------
// Multi-character invitee picker
// ---------------------------------------------------------------------------

interface PersonaOption {
  id: number;
  name: string;
}

/** No room yet, or nobody in it: one stable empty list, so the selector does not re-render. */
const NO_ROOM_CHARACTERS: RoomStateObject[] = [];

/** Fewest typed letters that look anybody up, in the room or in the search. */
const MIN_QUERY_LENGTH = 2;

/**
 * The figures in the room whose shown name holds the query. A temporary mask is in no search
 * result, so the person standing here is found by the room's own list (#5403).
 */
function usePresentMatches(query: string): PersonaOption[] {
  const characters = useAppSelector((state) => {
    const active = state.game.active;
    return (active && state.game.sessions[active]?.room?.characters) || NO_ROOM_CHARACTERS;
  });
  const typed = plainName(query.trim());
  if (typed.length < MIN_QUERY_LENGTH) return [];
  return characters.flatMap((c) =>
    c.persona_id != null && plainName(c.name).includes(typed)
      ? [{ id: c.persona_id, name: c.name }]
      : []
  );
}

/** Drop personas already chosen so the search dropdown only offers new picks. */
function filterUnselected(results: PersonaOption[], selected: PersonaOption[]): PersonaOption[] {
  const selectedIds = new Set(selected.map((p) => p.id));
  return results.filter((r) => !selectedIds.has(r.id));
}

interface InviteePickerProps {
  selected: PersonaOption[];
  onAdd: (persona: PersonaOption) => void;
  onRemove: (id: number) => void;
  disabled?: boolean;
}

function InviteePicker({ selected, onAdd, onRemove, disabled }: InviteePickerProps) {
  const [query, setQuery] = useState('');

  // Debounced, race-safe persona search (2026-07 audit — shared hook), minus
  // anyone already selected.
  const { results: searched, isFetching: searching } = usePersonaSearch(query, {
    minLength: MIN_QUERY_LENGTH,
  });
  const present = usePresentMatches(query);
  const presentIds = new Set(present.map((p) => p.id));
  const results = filterUnselected(
    [...present, ...searched.filter((p) => !presentIds.has(p.id))],
    selected
  );

  function handleSelect(persona: PersonaOption) {
    onAdd(persona);
    setQuery('');
  }

  function handleInputChange(e: React.ChangeEvent<HTMLInputElement>) {
    setQuery(e.target.value);
  }

  return (
    <div className="space-y-2">
      <Label>Invitees</Label>

      {/* Selected chips */}
      {selected.length > 0 && (
        <div className="flex flex-wrap gap-1" data-testid="invitee-chips">
          {selected.map((p) => (
            <span
              key={p.id}
              className="flex items-center gap-1 rounded-full bg-accent px-2 py-0.5 text-xs"
            >
              {p.name}
              <button
                type="button"
                onClick={() => onRemove(p.id)}
                disabled={disabled}
                className="ml-0.5 text-muted-foreground hover:text-foreground"
                aria-label={`Remove ${p.name}`}
              >
                ×
              </button>
            </span>
          ))}
        </div>
      )}

      {/* Search input */}
      <div className="relative">
        <Input
          value={query}
          onChange={handleInputChange}
          placeholder="Search for a character to invite…"
          autoComplete="off"
          disabled={disabled}
          data-testid="invitee-search-input"
        />
        {searching && (
          <span className="absolute right-2 top-2 text-xs text-muted-foreground">Searching…</span>
        )}
        {results.length > 0 && (
          <ul className="absolute z-50 mt-1 max-h-48 w-full overflow-auto rounded-md border bg-popover shadow-lg">
            {results.map((p) => (
              <li key={p.id}>
                <button
                  type="button"
                  className="w-full px-3 py-2 text-left text-sm hover:bg-accent"
                  onClick={() => handleSelect(p)}
                >
                  {p.name}
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

export function RitualSessionDraftDialog({
  ritual,
  characterSheetId,
  open,
  onOpenChange,
  onSuccess,
  sessionReferences,
}: RitualSessionDraftDialogProps) {
  const given = sessionReferences ?? [];
  const fields = (ritual.input_schema?.fields ?? []).filter(
    (f) => !given.some((reference) => reference.kind === f.emits_reference)
  );
  // What every participant chooses, less what is asked of the invited candidate alone.
  const ownFields = (ritual.input_schema?.participant_fields ?? []).filter(
    (f) => f.applies_to !== 'candidate_only'
  );

  const [values, setValues] = useState<FieldValues>({});
  const [ownValues, setOwnValues] = useState<FieldValues>({});
  const [invitees, setInvitees] = useState<Array<{ id: number; name: string }>>([]);
  const [proposedTerms, setProposedTerms] = useState('');

  const draftMutation = useDraftRitualSession();

  function resetForm() {
    setValues({});
    setOwnValues({});
    setInvitees([]);
    setProposedTerms('');
    draftMutation.reset();
  }

  function handleOpenChange(next: boolean) {
    onOpenChange(next);
    if (!next) resetForm();
  }

  function handleAddInvitee(persona: { id: number; name: string }) {
    setInvitees((prev) => {
      if (prev.some((p) => p.id === persona.id)) return prev;
      return [...prev, persona];
    });
  }

  function handleRemoveInvitee(id: number) {
    setInvitees((prev) => prev.filter((p) => p.id !== id));
  }

  function handleValuesChange(next: FieldValues) {
    const changed = Object.keys(next).filter((name) => next[name] !== values[name]);
    setValues(withoutOutdated(fields, next, changed));
    setOwnValues((own) => withoutOutdated(ownFields, own, changed));
  }

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();

    const session = splitAnswers(fields, values);
    const own = splitAnswers(ownFields, ownValues);
    const session_references = [...given, ...(session.references ?? [])];

    draftMutation.mutate(
      {
        ritual_id: ritual.id,
        proposed_terms: proposedTerms,
        invitee_persona_ids: invitees.map((p) => p.id),
        session_kwargs: session.kwargs,
        session_references: session_references.length > 0 ? session_references : undefined,
        initiator_participant_kwargs: own.kwargs,
        initiator_references: own.references,
      },
      {
        onSuccess: (session) => {
          handleOpenChange(false);
          onSuccess?.(session);
        },
      }
    );
  }

  const canSubmit =
    allAnswered(fields, values) &&
    allAnswered(ownFields, ownValues) &&
    !draftMutation.isPending &&
    // At least one invitee required to form a session
    invitees.length > 0;

  const errorMessage = draftMutation.isError
    ? extractErrorMessage(draftMutation.error, 'Failed to start the ritual session')
    : null;
  const isPending = draftMutation.isPending;

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogContent {...NO_DESCRIPTION} className="max-h-[90vh] overflow-y-auto sm:max-w-lg">
        <form onSubmit={handleSubmit}>
          <DialogHeader>
            <DialogTitle>{ritual.name}</DialogTitle>
          </DialogHeader>

          {/* Narrative prose */}
          {ritual.narrative_prose && (
            <p className="mt-4 rounded-md bg-muted px-3 py-2 text-sm italic text-muted-foreground">
              {ritual.narrative_prose}
            </p>
          )}

          {/* Error banner */}
          {errorMessage && (
            <div className="mt-4 rounded-md bg-destructive/10 px-4 py-3 text-sm text-destructive">
              <p>{errorMessage}</p>
            </div>
          )}

          <div className="mt-4 space-y-4">
            {/* Proposed terms */}
            <div className="space-y-2">
              <Label htmlFor="proposed-terms">Proposed terms</Label>
              <Input
                id="proposed-terms"
                value={proposedTerms}
                onChange={(e: React.ChangeEvent<HTMLInputElement>) =>
                  setProposedTerms(e.target.value)
                }
                placeholder="Optional notes for invitees…"
                disabled={isPending}
                data-testid="proposed-terms-input"
              />
            </div>

            {/* Invitees */}
            <InviteePicker
              selected={invitees}
              onAdd={handleAddInvitee}
              onRemove={handleRemoveInvitee}
              disabled={isPending}
            />

            <RitualForm
              schema={{ fields }}
              values={values}
              onChange={handleValuesChange}
              disabled={isPending}
              characterSheetId={characterSheetId}
            />
            <RitualForm
              schema={{ fields: ownFields }}
              values={ownValues}
              otherValues={values}
              onChange={setOwnValues}
              disabled={isPending}
              characterSheetId={characterSheetId}
            />
          </div>

          <DialogFooter className="mt-6">
            <Button
              type="button"
              variant="outline"
              onClick={() => handleOpenChange(false)}
              disabled={isPending}
            >
              Cancel
            </Button>
            <Button type="submit" disabled={!canSubmit} data-testid="draft-submit-button">
              {isPending ? 'Sending…' : 'Send Invitations'}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
