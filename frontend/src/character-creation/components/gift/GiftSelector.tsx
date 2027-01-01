/**
 * GiftSelector (#3630) — gifts as index entries, second step of the Gift
 * funnel.
 *
 * Lists the gifts pickable for the draft's chosen tradition + path
 * (GET /api/character-creation/gifts/?draft_id=). Selecting a gift resets any
 * previously chosen techniques, since the technique catalog is scoped per-gift.
 * A Gift the draft's Tradition favors carries a "+10 training" tag (#4659), once the draft
 * has training: the bonus is added to training, and a draft with none gets nothing.
 * A list of one arrives open (#5204).
 */

import { useEffect } from 'react';
import { CodexLine, Entry, EntryDoors, EntryList } from '../../folio';
import { useCGExplanations, useCGGifts, useUpdateDraft } from '../../queries';
import { useReadOnlyStage } from '../../folio/readOnlyStage';
import type { CharacterDraft } from '../../types';
import { trainingBonusLabel } from './magicTraining';

interface GiftSelectorProps {
  draft: CharacterDraft;
}

export function GiftSelector({ draft }: GiftSelectorProps) {
  const updateDraft = useUpdateDraft();
  const {
    data: gifts,
    isLoading,
    isFetching,
  } = useCGGifts(draft.id, draft.selected_path?.id, draft.selected_tradition?.id);
  const { data: copy } = useCGExplanations();
  const selectedGiftId = draft.draft_data.selected_gift_id ?? null;

  const handleSelect = (giftId: number) => {
    if (giftId === selectedGiftId) return;
    updateDraft.mutate({
      draftId: draft.id,
      data: {
        draft_data: {
          selected_gift_id: giftId,
          // Techniques are scoped to the chosen gift's catalog — clear stale picks.
          selected_technique_ids: [],
        },
      },
    });
  };

  const readOnly = useReadOnlyStage();
  // Clear a stale gift pick (and its now-orphaned technique picks) once the
  // fetched gift list has settled and no longer contains it — e.g. after a
  // tradition switch, the previously chosen gift may not belong to the new
  // tradition's catalog. Mirrors TechniqueSelector's defensive reset one
  // level down. Gated on `!isFetching` so it never fires against a stale
  // cached list while a refetch (triggered by the tradition switch) is
  // still in flight.
  useEffect(() => {
    if (readOnly || isFetching || !gifts) return;
    if (selectedGiftId === null) return;
    if (gifts.some((gift) => gift.id === selectedGiftId)) return;
    updateDraft.mutate({
      draftId: draft.id,
      data: {
        draft_data: {
          selected_gift_id: null,
          selected_technique_ids: [],
        },
      },
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- only re-run when the fetched gift list settles, not on every draft mutation
  }, [gifts, isFetching]);

  if (!draft.selected_tradition) {
    return <p className="ledger-line">No tradition chosen.</p>;
  }

  if (!draft.selected_path) {
    return <p className="ledger-line">No Path chosen.</p>;
  }

  if (isLoading) {
    return (
      <p className="ledger-line" aria-busy="true">
        Loading gifts…
      </p>
    );
  }

  if (!gifts || gifts.length === 0) {
    return <p className="ledger-line">No gifts for this tradition and Path.</p>;
  }

  const training = draft.magic_training;
  const bonus =
    (training?.base_sources.length ?? 0) > 0
      ? trainingBonusLabel(copy, training.gift_match_points)
      : '';

  return (
    <EntryList label="Gifts">
      {gifts.map((gift) => {
        const isSelected = selectedGiftId === gift.id;
        return (
          <Entry
            key={gift.id}
            name={gift.name}
            tag={gift.kind}
            tags={gift.favored && bonus ? [bonus] : undefined}
            chosen={isSelected}
            open={isSelected || gifts.length === 1}
            onChoose={() => handleSelect(gift.id)}
          >
            <p>{gift.description}</p>
            <CodexLine entryId={gift.codex_entry_id} name={gift.name} />
            <EntryDoors
              chooseLabel={`Select ${gift.name}`}
              onChoose={() => handleSelect(gift.id)}
              chosen={isSelected}
            />
          </Entry>
        );
      })}
    </EntryList>
  );
}
