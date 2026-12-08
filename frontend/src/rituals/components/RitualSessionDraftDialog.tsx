/**
 * RitualSessionDraftDialog — initiator drafts a new ritual session.
 *
 * Renders the ritual's session-level `fields` array (from input_schema) plus
 * an invitee picker (multi-select via InviteePickerField — a local multi-character
 * search built inline because CharacterSearchField only supports single selection).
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
import type { RitualWithSchema, RitualInputSchema } from '../types';
import type { RitualSessionDraft } from '../api';

// ---------------------------------------------------------------------------
// Props
// ---------------------------------------------------------------------------

export interface RitualSessionDraftDialogProps {
  ritual: RitualWithSchema;
  /** The initiator's character sheet id. The backend infers the initiator from the
   *  authenticated session — this is kept for caller symmetry with RitualPerformDialog. */
  characterSheetId: number;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onSuccess?: (session: RitualSessionDraft) => void;
  /** Session-level references to include in the draft POST body (e.g. a COVENANT reference
   *  for induction rituals). Passed directly as `session_references`. */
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
  const typed = query.trim().toLowerCase();
  if (typed.length < MIN_QUERY_LENGTH) return [];
  return characters.flatMap((c) =>
    c.persona_id != null && c.name.toLowerCase().includes(typed)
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
// Required-field validation (mirrors RitualPerformDialog)
// ---------------------------------------------------------------------------

function hasAllRequired(
  schema: RitualInputSchema | null,
  values: Record<string, string | number | null>
): boolean {
  if (!schema) return true;
  return schema.fields
    .filter((f) => f.required === true)
    .every((f) => {
      const v = values[f.name];
      if (v === null || v === undefined) return false;
      if (typeof v === 'string') return v.trim().length > 0;
      return true;
    });
}

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

export function RitualSessionDraftDialog({
  ritual,
  characterSheetId: _characterSheetId,
  open,
  onOpenChange,
  onSuccess,
  sessionReferences,
}: RitualSessionDraftDialogProps) {
  const schema = ritual.input_schema as RitualInputSchema | null;

  const initialValues = (): Record<string, string | number | null> => {
    if (!schema) return {};
    return Object.fromEntries(schema.fields.map((f) => [f.name, null]));
  };

  const [values, setValues] = useState<Record<string, string | number | null>>(initialValues);
  const [invitees, setInvitees] = useState<Array<{ id: number; name: string }>>([]);
  const [proposedTerms, setProposedTerms] = useState('');

  const draftMutation = useDraftRitualSession();

  function resetForm() {
    setValues(initialValues());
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

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();

    // Build session_kwargs from schema field values
    const session_kwargs: Record<string, unknown> = {};
    if (schema) {
      for (const f of schema.fields) {
        const v = values[f.name];
        if (v !== null && v !== undefined) {
          session_kwargs[f.name] = v;
        }
      }
    }

    draftMutation.mutate(
      {
        ritual_id: ritual.id,
        proposed_terms: proposedTerms,
        invitee_persona_ids: invitees.map((p) => p.id),
        session_kwargs: Object.keys(session_kwargs).length > 0 ? session_kwargs : undefined,
        session_references: sessionReferences,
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
    hasAllRequired(schema, values) &&
    !draftMutation.isPending &&
    // At least one invitee required to form a session
    invitees.length > 0;

  const errorMessage = draftMutation.isError
    ? extractErrorMessage(draftMutation.error, 'Failed to draft ritual session')
    : null;
  const isPending = draftMutation.isPending;

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogContent {...NO_DESCRIPTION} className="sm:max-w-lg">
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

            {/* Dynamic session-level fields (if any) */}
            {schema && schema.fields.length > 0 && (
              <RitualForm
                schema={schema}
                values={values}
                onChange={setValues}
                disabled={isPending}
              />
            )}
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
