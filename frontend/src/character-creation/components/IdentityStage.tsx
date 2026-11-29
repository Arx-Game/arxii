/**
 * Stage 9: Identity (#3630).
 *
 * Name, concept and quote as writing fields on the hairline; worship stays a
 * native select (the catalog is long). The Background is written on Final
 * Touches (#5178), and this stage neither reads nor saves it. The record rail lists
 * the choices made so far, including the full-name preview this stage
 * computes; the one mechanically-loaded explanation (a secret worship mints
 * a Secret others might uncover) lives in the margin rather than under a
 * section heading (Decision 8).
 *
 * Between the quote and worship, the Personality block (#5255, owner ruling
 * 2026-11-21: the personality cards are picked here): this chapter's own offered
 * distinctions (`ChapterOffers chapter="identity"`), the life page's cards two
 * across. Four show at rest and the rest under "See N more"; where staff gave the
 * lines headings every card shows under its heading instead. The section is absent
 * when staff have placed no card here.
 */

import { HelpWord } from '@/help/HelpWord';
import { useCallback, useEffect } from 'react';
import { useForm } from 'react-hook-form';
import { ChapterLeaf, Field, Marginalia, Note, RecordRail, stageEyebrow } from '../folio';
import { useCGExplanations, useDraftOffers, useUpdateDraft, useWorshippedBeings } from '../queries';
import type { CharacterDraft } from '../types';
import { Stage } from '../types';
import { composeFullName } from '../utils';
import { cgRecord } from '../cgRecord';
import { useShownPicks } from '../useShownPicks';
import { ChapterOffers } from './offers/ChapterOffers';

interface IdentityStageProps {
  draft: CharacterDraft;
  onRegisterBeforeLeave?: (check: () => Promise<boolean>) => (() => void) | void;
}

interface IdentityFormValues {
  concept: string;
  quote: string;
}

export function IdentityStage({ draft, onRegisterBeforeLeave }: IdentityStageProps) {
  const updateDraft = useUpdateDraft();
  const { data: copy } = useCGExplanations();
  const { data: beings } = useWorshippedBeings();
  // The cards this stage offers (#5255). The points line reads the picks as the page
  // shows them, so it moves with a card click (#5141).
  const { data: identityOffers } = useDraftOffers(draft.id, 'identity');
  const cards = identityOffers?.offers ?? [];
  const cardsAreGrouped = cards.some((offer) => offer.group);
  const shown = useShownPicks(draft);
  const record = cgRecord(draft, { points: shown });
  const draftData = draft.draft_data;

  const handleWorshipChange = (
    field: 'public_worship_id' | 'secret_worship_id',
    value: number | null
  ) => {
    updateDraft.mutate({
      draftId: draft.id,
      data: { [field]: value },
    });
  };

  const { register, getValues, reset, formState } = useForm<IdentityFormValues>({
    defaultValues: {
      concept: draftData.concept ?? '',
      quote: draftData.quote ?? '',
    },
  });

  const saveFields = useCallback(async () => {
    if (!formState.isDirty) return true;

    try {
      await updateDraft.mutateAsync({
        draftId: draft.id,
        data: {
          draft_data: {
            ...getValues(),
          },
        },
      });
      // Clear isDirty so a re-registered save doesn't resend unchanged values.
      reset(getValues());
      return true;
    } catch {
      return window.confirm('Failed to save. Discard changes and continue?');
    }
  }, [draft.id, updateDraft, formState.isDirty, getValues, reset]);

  useEffect(() => {
    if (!onRegisterBeforeLeave) return;
    // Return the unregister as cleanup (2026-07 audit): without it, an
    // unmounted stage's save closure stayed registered and re-fired on every
    // later navigation, PATCHing stale values over newer edits.
    return onRegisterBeforeLeave(saveFields) ?? undefined;
  }, [onRegisterBeforeLeave, saveFields]);

  // The first name is asked on the Origin leaf (#4874); this stage shows how it renders.
  const localFirstName = draftData.first_name ?? '';
  const familyName = draft.family?.name ?? '';
  const fullNamePreview = composeFullName(localFirstName, familyName, '');

  const rail = (
    <>
      <RecordRail
        rows={[
          ...record.head,
          { label: 'Public worship', value: draft.public_worship?.name },
          { label: 'Secret worship', value: draft.secret_worship?.name },
          record.points,
        ]}
        ledger={stageEyebrow(draft.current_stage)}
      />
      <Marginalia id="note-identity">
        {/* PLACEHOLDER: Apostate rewrite */}
        <Note lead="Secret worship">
          is the truth behind the front. Choosing one mints a Secret others might uncover.
        </Note>
      </Marginalia>
    </>
  );

  return (
    <ChapterLeaf
      stage={Stage.IDENTITY}
      titleKey="identity_heading"
      title={copy?.identity_heading ?? 'Name & Identity'}
      intro={copy?.identity_intro}
      introKey="identity_intro"
      aside={rail}
    >
      <h2 className="section-h">
        <HelpWord copyKey="identity_name_heading">{copy?.identity_name_heading ?? 'Name'}</HelpWord>
      </h2>
      <p className="ledger-line" data-testid="identity-name">
        {fullNamePreview ||
          (copy?.identity_name_missing ?? 'No first name yet; it is asked on the first page.')}
      </p>

      <h2 className="section-h">
        <HelpWord copyKey="identity_concept_heading">
          {copy?.identity_concept_heading ?? 'Concept'}
        </HelpWord>
      </h2>
      <Field id="concept" label="Character concept">
        <input
          id="concept"
          type="text"
          {...register('concept')}
          placeholder="A short tagline for your character..."
          maxLength={255}
        />
      </Field>

      <h2 className="section-h">
        <HelpWord copyKey="identity_quote_heading">
          {copy?.identity_quote_heading ?? 'Quote'}
        </HelpWord>
      </h2>
      <Field id="quote" label="Character quote">
        <input
          id="quote"
          type="text"
          {...register('quote')}
          placeholder="A signature quote or motto..."
          maxLength={500}
        />
      </Field>

      {cards.length > 0 && (
        <>
          <h2 className="section-h">
            <HelpWord copyKey="identity_personality_heading">
              {copy?.identity_personality_heading ?? 'Personality'}
            </HelpWord>
          </h2>
          <ChapterOffers
            draft={draft}
            chapter="identity"
            showOpener={false}
            layout="grid"
            pricing="signed"
            terms={identityOffers?.terms ?? []}
            groupBy={(offer) => offer.group}
            firstLook={!cardsAreGrouped}
            syncErrorHint={copy?.offers_sync_error}
            wordPerRank={copy?.offers_word_per_rank}
            wordSpent={copy?.offers_word_spent}
            wordAwards={copy?.offers_word_awards}
            wordSeeMore={copy?.offers_word_see_more}
            wordHeld={copy?.offers_word_held}
            pair
          />
        </>
      )}

      <h2 className="section-h">
        <HelpWord copyKey="identity_worship_heading">
          {copy?.identity_worship_heading ?? 'Worship'}
        </HelpWord>
      </h2>
      <Field id="public_worship" label="Public worship">
        <select
          id="public_worship"
          value={draft.public_worship?.id ?? ''}
          onChange={(e) =>
            handleWorshipChange(
              'public_worship_id',
              e.target.value === '' ? null : Number(e.target.value)
            )
          }
        >
          <option value="">None</option>
          {(beings ?? []).map((being) => (
            <option key={being.id} value={being.id}>
              {being.name} ({being.tradition_name})
            </option>
          ))}
        </select>
      </Field>
      <Field id="secret_worship" label="Secret worship">
        <select
          id="secret_worship"
          value={draft.secret_worship?.id ?? ''}
          onChange={(e) =>
            handleWorshipChange(
              'secret_worship_id',
              e.target.value === '' ? null : Number(e.target.value)
            )
          }
        >
          <option value="">None</option>
          {(beings ?? []).map((being) => (
            <option key={being.id} value={being.id}>
              {being.name} ({being.tradition_name})
            </option>
          ))}
        </select>
      </Field>
    </ChapterLeaf>
  );
}
