/**
 * MarkingsEditor (#2985, folio #3630) — CG appearance-stage authoring for body
 * markings.
 *
 * Tattoos, scars, brands, birthmarks, runes: each a row on the draft
 * (`/api/character-creation/draft-markings/`), materialized onto the
 * character's true form at finalization. Optional — no stage validation
 * reads these. Self-contained CRUD (react-query) rather than riding the
 * draft PATCH, since rows are structured records, not draft_data blobs.
 *
 * A marking is a feature: it can hold a striking feature (#5283), added in the
 * Striking features block under this one. Removing a marking takes its rows there
 * with it, so the draft and its CG points are asked for again.
 *
 * The form asks for the name, the kind and the region on one line, the last two
 * as dropdowns (#5241, owner ruling 2026-11-21). They were two rows of buttons,
 * five kinds directly above fourteen regions, and read as one block.
 *
 * The form is closed until "Add marking" opens it, and its ✕ closes it unsaved
 * (owner ruling 2026-12-07): most characters have no marking, so the section is
 * its heading and one button by default. A half-written one is kept in the browser and
 * opens again when the player comes back (#6265).
 */

import { LabelParts } from '@/components/LabelParts';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import {
  createDraftMarking,
  deleteDraftMarking,
  listDraftMarkings,
  type DraftMarkingCreate,
} from '../api';
import { Entry, EntryList, Field } from '../folio';
import { characterCreationKeys } from '../queries';
import type { CharacterDraft } from '../types';
import { useKeptState } from '../useKeptState';

const MARKING_KINDS = [
  { value: 'tattoo', label: 'Tattoo' },
  { value: 'scar', label: 'Scar' },
  { value: 'brand', label: 'Brand' },
  { value: 'birthmark', label: 'Birthmark' },
  { value: 'rune', label: 'Rune' },
];

const BODY_REGIONS = [
  { value: 'head', label: 'Head' },
  { value: 'face', label: 'Face' },
  { value: 'neck', label: 'Neck' },
  { value: 'shoulders', label: 'Shoulders' },
  { value: 'torso', label: 'Torso' },
  { value: 'back', label: 'Back' },
  { value: 'waist', label: 'Waist' },
  { value: 'left_arm', label: 'Left Arm' },
  { value: 'right_arm', label: 'Right Arm' },
  { value: 'left_hand', label: 'Left Hand' },
  { value: 'right_hand', label: 'Right Hand' },
  { value: 'left_leg', label: 'Left Leg' },
  { value: 'right_leg', label: 'Right Leg' },
  { value: 'feet', label: 'Feet' },
];

const EMPTY_FORM: DraftMarkingCreate = {
  body_region: 'torso',
  kind: 'tattoo',
  name: '',
  description: '',
};

export const MARKINGS_QUERY_KEY = ['draft-markings'] as const;

/** A marking's kind as a player reads it: "Scar". */
export const markingKindLabel = (value: string) =>
  MARKING_KINDS.find((k) => k.value === value)?.label ?? value;

/** A marking's region as a player reads it: "Left Arm". */
export const markingRegionLabel = (value: string) =>
  BODY_REGIONS.find((r) => r.value === value)?.label ?? value;

interface MarkingsEditorProps {
  /** Removing a marking refreshes it: its striking features and CG points change (#5283). */
  draft: CharacterDraft;
}

export function MarkingsEditor({ draft }: MarkingsEditorProps) {
  const queryClient = useQueryClient();
  const { data: markings = [] } = useQuery({
    queryKey: MARKINGS_QUERY_KEY,
    queryFn: listDraftMarkings,
  });
  const [form, setForm] = useKeptState<DraftMarkingCreate>(`${draft.id}:marking`, EMPTY_FORM);
  // The form opens only when asked for: most characters have no marking, so the
  // section is its heading and one button until a player wants one. One left half
  // written opens again with what was typed.
  const [open, setOpen] = useState(form !== EMPTY_FORM);
  const close = () => {
    setOpen(false);
    setForm(EMPTY_FORM);
  };

  const invalidate = () => queryClient.invalidateQueries({ queryKey: MARKINGS_QUERY_KEY });
  const addMutation = useMutation({
    mutationFn: createDraftMarking,
    onSuccess: () => {
      close();
      void invalidate();
    },
  });
  const removeMutation = useMutation({
    mutationFn: deleteDraftMarking,
    onSuccess: () => {
      void invalidate();
      // The marking's striking features go with it on the server, and their points
      // with them (#5283), so the draft's rows and every total change in this request.
      void queryClient.invalidateQueries({ queryKey: characterCreationKeys.draft() });
      void queryClient.invalidateQueries({
        queryKey: characterCreationKeys.draftCGPoints(draft.id),
      });
    },
  });

  const regionLabel = markingRegionLabel;
  const kindLabel = markingKindLabel;
  const fields = (
    <MarkingFields
      form={form}
      setForm={setForm}
      saving={addMutation.isPending}
      onSave={() => addMutation.mutate({ ...form, name: form.name.trim() })}
    />
  );

  return (
    <>
      {markings.length > 0 && (
        <EntryList label="Markings">
          {markings.map((marking) => (
            <Entry
              key={marking.id}
              name={marking.name}
              tag={
                <LabelParts>
                  {kindLabel(marking.kind)}
                  {regionLabel(marking.body_region)}
                </LabelParts>
              }
              chosen={false}
              open
            >
              <p>{marking.description}</p>
              <div className="entry-act">
                <button
                  type="button"
                  className="btn-quiet"
                  onClick={() => removeMutation.mutate(marking.id)}
                  disabled={removeMutation.isPending}
                >
                  Remove
                </button>
              </div>
            </Entry>
          ))}
        </EntryList>
      )}

      {open ? (
        <div className="marking-form" role="group" aria-label="New marking">
          <button
            type="button"
            className="marking-close"
            aria-label="Close the new marking"
            title="Close"
            onClick={close}
          >
            ✕
          </button>
          {fields}
        </div>
      ) : (
        <p className="ledger-line">
          <button type="button" className="btn-small" onClick={() => setOpen(true)}>
            Add marking
          </button>
        </p>
      )}
    </>
  );
}

interface MarkingFieldsProps {
  form: DraftMarkingCreate;
  setForm: (form: DraftMarkingCreate) => void;
  saving: boolean;
  onSave: () => void;
}

/** The new marking's fields: name, kind and region on one line, then the description. */
function MarkingFields({ form, setForm, saving, onSave }: MarkingFieldsProps) {
  // The disabled door says why (accessibility floor, #3630). Only the name is
  // required: kind and region always carry a default, and the description is
  // optional.
  let saveTitle: string | undefined;
  if (!form.name.trim()) {
    saveTitle = 'A name is required';
  } else if (saving) {
    saveTitle = 'Saving';
  }

  return (
    <>
      <div className="field-row marking-row">
        <Field id="mk-name" label="Name">
          <input
            id="mk-name"
            type="text"
            value={form.name}
            maxLength={100}
            onChange={(e) => setForm({ ...form, name: e.target.value })}
          />
        </Field>
        <Field id="mk-kind" label="Kind">
          <select
            id="mk-kind"
            value={form.kind}
            onChange={(e) => setForm({ ...form, kind: e.target.value })}
          >
            {MARKING_KINDS.map((kind) => (
              <option key={kind.value} value={kind.value}>
                {kind.label}
              </option>
            ))}
          </select>
        </Field>
        <Field id="mk-region" label="Region">
          <select
            id="mk-region"
            value={form.body_region}
            onChange={(e) => setForm({ ...form, body_region: e.target.value })}
          >
            {BODY_REGIONS.map((region) => (
              <option key={region.value} value={region.value}>
                {region.label}
              </option>
            ))}
          </select>
        </Field>
      </div>
      <Field id="mk-desc" label="Description">
        <textarea
          id="mk-desc"
          rows={2}
          value={form.description}
          onChange={(e) => setForm({ ...form, description: e.target.value })}
        />
      </Field>
      <p className="ledger-line">
        <button
          type="button"
          className="btn-small"
          disabled={!form.name.trim() || saving}
          title={saveTitle}
          onClick={onSave}
        >
          Save marking
        </button>
      </p>
    </>
  );
}
