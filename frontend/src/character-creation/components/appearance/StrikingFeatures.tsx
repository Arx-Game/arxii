/**
 * Striking features (#5283): the features of a character that are alluring, menacing
 * or majestic, one row each.
 *
 * A row is a feature, a quality and the player's description of the feature (owner
 * rulings 2026-11-22). The first row costs no CG points and each one after it costs
 * one; the price is said only in the hover on "Add a striking feature". There is no
 * counter and there are no tiers.
 *
 * The same feature can be picked again with another quality. The description belongs
 * to the feature, not to the row: a trait's is the draft's descriptor for that trait
 * and a marking's is the marking's own description. So the first row on a feature
 * carries the field, a later row on it shows the same words greyed, and removing the
 * first row hands the field to the next.
 *
 * A row is saved through its own endpoint (`draft-striking-features/`); the draft
 * carries the rows back (`draft.striking_features`) with the qualities this game can
 * offer (`draft.striking_qualities`). While a save is in flight the rows take no
 * second change.
 */

import { HelpWord } from '@/help/HelpWord';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useEffect, useId, useMemo, useState } from 'react';
import {
  createStrikingFeature,
  deleteStrikingFeature,
  updateStrikingFeature,
  type StrikingFeatureWrite,
} from '../../api';
import { characterCreationKeys } from '../../queries';
import type { CharacterDraft, DraftStrikingFeature } from '../../types';

/** A feature a striking feature can sit on: a trait with a value, or a marking. */
export interface StrikingFeatureChoice {
  /** `t:<trait id>` or `m:<marking id>`. */
  key: string;
  /** The feature's name as a player reads it: "Eye Color", or the marking's name. */
  label: string;
  /** The feature in the row's list when the name alone is not enough: "Seam (scar, face)". */
  optionLabel?: string;
  traitId?: number;
  traitName?: string;
  markingId?: number;
  /** The description saved for the feature. */
  description: string;
}

interface StrikingFeaturesProps {
  draft: CharacterDraft;
  /** The features that can take a row: traits with an option chosen, and markings. */
  features: StrikingFeatureChoice[];
  /** Save a feature's description; called when its field is left. */
  onDescribe: (feature: StrikingFeatureChoice, text: string) => void;
  /** The last row came off a trait. */
  onTraitLeft?: (traitName: string) => void;
  /** Staff's line for a save that failed (the copy key `offers_sync_error`). */
  syncErrorHint?: string;
}

/** The owner's words for the price (ruling 2026-11-22). */
const PRICE_LINE = 'Each additional striking feature after the first costs 1 CG point';

/** What the rows cost in CG points: nothing for the first, one for each after it. */
export function strikingFeatureCost(rowCount: number): number {
  return Math.max(0, rowCount - 1);
}

/** The feature a row sits on, as `StrikingFeatureChoice.key` spells it. */
export function rowKey(row: DraftStrikingFeature): string {
  return row.trait !== null ? `t:${row.trait}` : `m:${row.marking}`;
}

/** "Alluring eye color": a row as the side panel and a screen reader name it. */
export function strikingFeatureName(quality: string, feature: string): string {
  return `${quality} ${feature.toLowerCase()}`;
}

export function StrikingFeatures({
  draft,
  features,
  onDescribe,
  onTraitLeft,
  syncErrorHint,
}: StrikingFeaturesProps) {
  const queryClient = useQueryClient();
  const tipId = useId();
  const rows = draft.striking_features;
  const qualities = draft.striking_qualities;
  // What is being typed for a feature, by feature key. The saved text stands in until
  // a field is typed in, and a greyed copy reads the same entry as it is typed.
  const [typed, setTyped] = useState<Record<string, string>>({});
  const [focusRow, setFocusRow] = useState<number | null>(null);

  const byKey = useMemo(() => new Map(features.map((f) => [f.key, f])), [features]);
  /** A row's feature; one the page no longer offers (its option was cleared) keeps a name. */
  const featureOf = (row: DraftStrikingFeature): StrikingFeatureChoice =>
    byKey.get(rowKey(row)) ?? {
      key: rowKey(row),
      label: row.trait_name.replace(/_/g, ' ') || 'Marking',
      traitId: row.trait ?? undefined,
      traitName: row.trait_name || undefined,
      markingId: row.marking ?? undefined,
      description: '',
    };

  const qualityLabel = (value: string) => qualities.find((q) => q.value === value)?.label ?? value;
  /** The qualities other rows hold on a feature. */
  const taken = (key: string, except?: DraftStrikingFeature) =>
    rows.filter((r) => r !== except && rowKey(r) === key).map((r) => r.quality);
  const freeQualities = (key: string, except?: DraftStrikingFeature) => {
    const used = taken(key, except);
    return qualities.filter((q) => !used.includes(q.value));
  };
  const freeFeatures = (except?: DraftStrikingFeature) =>
    features.filter((f) => freeQualities(f.key, except).length > 0);

  // The draft's rows and points follow a save at once; the draft is then asked for
  // again, which replaces both with the server's own figures.
  const applyRows = (next: DraftStrikingFeature[]) => {
    queryClient.setQueryData<CharacterDraft>(characterCreationKeys.draft(), (cached) => {
      if (!cached || cached.id !== draft.id) return cached;
      const moved =
        strikingFeatureCost(next.length) - strikingFeatureCost(cached.striking_features.length);
      return {
        ...cached,
        striking_features: next,
        cg_points_spent: cached.cg_points_spent + moved,
        cg_points_remaining: cached.cg_points_remaining - moved,
      };
    });
    void queryClient.invalidateQueries({ queryKey: characterCreationKeys.draft() });
    void queryClient.invalidateQueries({
      queryKey: characterCreationKeys.draftCGPoints(draft.id),
    });
    void queryClient.invalidateQueries({ queryKey: characterCreationKeys.waitingSheet(draft.id) });
  };
  /** Tell the page when a change leaves a trait with no row. */
  const noteTraitsLeft = (before: DraftStrikingFeature[], after: DraftStrikingFeature[]) => {
    const still = new Set(after.map((r) => r.trait_name).filter(Boolean));
    const left = new Set(before.map((r) => r.trait_name).filter((n) => n && !still.has(n)));
    left.forEach((name) => onTraitLeft?.(name));
  };

  const add = useMutation({
    mutationFn: (data: StrikingFeatureWrite) => createStrikingFeature(data),
    onSuccess: (row) => {
      applyRows([...rows, row]);
      setFocusRow(row.id);
    },
  });
  const change = useMutation({
    mutationFn: ({ id, data }: { id: number; data: StrikingFeatureWrite }) =>
      updateStrikingFeature(id, data),
    onSuccess: (row) => {
      const next = rows.map((r) => (r.id === row.id ? row : r));
      applyRows(next);
      noteTraitsLeft(rows, next);
    },
  });
  const remove = useMutation({
    mutationFn: (id: number) => deleteStrikingFeature(id),
    onSuccess: (_void, id) => {
      const next = rows.filter((r) => r.id !== id);
      applyRows(next);
      noteTraitsLeft(rows, next);
    },
  });
  const busy = add.isPending || change.isPending || remove.isPending;
  const failed = add.isError || change.isError || remove.isError;

  // A new row's description takes the keyboard, so the player can type at once.
  useEffect(() => {
    if (focusRow === null) return;
    const field = document.getElementById(`striking-line-${focusRow}`);
    if (field) {
      field.focus();
      setFocusRow(null);
    }
  }, [focusRow, rows]);

  if (qualities.length === 0 && rows.length === 0) return null;

  const write = (feature: StrikingFeatureChoice): StrikingFeatureWrite =>
    feature.markingId !== undefined ? { marking: feature.markingId } : { trait: feature.traitId };

  const addRow = () => {
    // Prefer a feature no row names yet, so a new row starts with a field of its own.
    const open = freeFeatures();
    const fresh = open.filter((f) => !rows.some((r) => rowKey(r) === f.key));
    const feature = (fresh.length > 0 ? fresh : open)[0];
    if (!feature) return;
    add.mutate({ ...write(feature), quality: freeQualities(feature.key)[0].value });
  };

  const moveRow = (row: DraftStrikingFeature, key: string) => {
    const feature = byKey.get(key);
    if (!feature || key === rowKey(row)) return;
    const free = freeQualities(key, row);
    const keeps = free.some((q) => q.value === row.quality);
    change.mutate({
      id: row.id,
      data: keeps ? write(feature) : { ...write(feature), quality: free[0].value },
    });
  };

  const openFeatures = freeFeatures();
  const canAdd = !busy && openFeatures.length > 0;
  // A button that cannot be pressed says nothing of the price: the price of a further
  // row is no use to a player who cannot add one. It says why while saving and while
  // no feature is chosen; with every feature holding all three qualities it says nothing.
  let addTitle: string | undefined;
  if (busy) addTitle = 'Saving';
  else if (features.length === 0) addTitle = 'Choose a physical feature or add a marking first';

  return (
    <section aria-labelledby={`${tipId}-heading`}>
      {/* A part of Physical features, so a smaller heading under it (owner ruling
          2026-12-07). */}
      <h3 className="sub-h" id={`${tipId}-heading`}>
        <HelpWord>Striking features</HelpWord>
      </h3>
      {rows.length > 0 && (
        <div className="striking-rows">
          {rows.map((row) => {
            const feature = featureOf(row);
            const owns = rows.find((r) => rowKey(r) === feature.key) === row;
            const line = typed[feature.key] ?? feature.description;
            const name = strikingFeatureName(qualityLabel(row.quality), feature.label);
            // The row's own feature is always listed, whatever else is free.
            const featureOptions = freeFeatures(row);
            if (!featureOptions.some((f) => f.key === feature.key)) featureOptions.unshift(feature);
            const qualityOptions = freeQualities(feature.key, row);
            if (!qualityOptions.some((q) => q.value === row.quality)) {
              qualityOptions.unshift({ value: row.quality, label: qualityLabel(row.quality) });
            }
            return (
              <fieldset className="striking-row" aria-label={name} key={row.id}>
                <select
                  aria-label="Feature"
                  value={feature.key}
                  disabled={busy}
                  onChange={(e) => moveRow(row, e.target.value)}
                >
                  {featureOptions.map((f) => (
                    <option key={f.key} value={f.key}>
                      {f.optionLabel ?? f.label}
                    </option>
                  ))}
                </select>
                <select
                  aria-label="Quality"
                  value={row.quality}
                  disabled={busy}
                  onChange={(e) => change.mutate({ id: row.id, data: { quality: e.target.value } })}
                >
                  {qualityOptions.map((q) => (
                    <option key={q.value} value={q.value}>
                      {q.label}
                    </option>
                  ))}
                </select>
                <input
                  id={`striking-line-${row.id}`}
                  type="text"
                  value={line}
                  // A marking's description has no length limit of its own.
                  maxLength={feature.markingId === undefined ? 120 : undefined}
                  placeholder={owns ? '<description>' : ''}
                  disabled={!owns}
                  aria-label={
                    owns
                      ? `Describe ${feature.label.toLowerCase()}`
                      : `The description of ${feature.label.toLowerCase()}, written on the row above`
                  }
                  onChange={(e) => setTyped((t) => ({ ...t, [feature.key]: e.target.value }))}
                  onBlur={(e) => {
                    const text = e.target.value.trim();
                    if (text !== feature.description.trim()) onDescribe(feature, text);
                  }}
                />
                <button
                  type="button"
                  className="striking-remove"
                  aria-label={`Remove ${name.toLowerCase()}`}
                  disabled={busy}
                  onClick={() => remove.mutate(row.id)}
                >
                  ✕
                </button>
              </fieldset>
            );
          })}
        </div>
      )}
      <span className="tipwrap">
        <button
          type="button"
          className="btn-small"
          aria-describedby={canAdd ? tipId : undefined}
          disabled={!canAdd}
          title={addTitle}
          onClick={addRow}
        >
          Add a striking feature
        </button>
        {canAdd && (
          <span className="tip" role="tooltip" id={tipId}>
            {PRICE_LINE}
          </span>
        )}
      </span>
      {failed && (
        <p className="ledger-line" role="alert">
          {syncErrorHint ?? 'That did not save. Try again.'}
        </p>
      )}
    </section>
  );
}
