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
 * The stage offers no cards: the personality cards it once listed between the quote
 * and worship (#5255) are picked in one grid on Final Touches (#5381).
 */

import { HelpWord } from '@/help/HelpWord';
import { useForm } from 'react-hook-form';
import { useStageFormSave } from '../useStageFormSave';
import { ChapterLeaf, Field, Marginalia, Note, RecordRail, stageEyebrow } from '../folio';
import { useCGExplanations, useUpdateDraft, useWorshippedBeings } from '../queries';
import type { BeforeLeave, CharacterDraft } from '../types';
import { Stage } from '../types';
import { draftFullName } from '../utils';
import { cgRecord } from '../cgRecord';

interface IdentityStageProps {
  draft: CharacterDraft;
  onRegisterBeforeLeave?: (check: BeforeLeave) => (() => void) | void;
}

interface IdentityFormValues {
  concept: string;
  quote: string;
}

export function IdentityStage({ draft, onRegisterBeforeLeave }: IdentityStageProps) {
  const updateDraft = useUpdateDraft();
  const { data: copy } = useCGExplanations();
  const { data: beings } = useWorshippedBeings();
  const record = cgRecord(draft);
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

  const form = useForm<IdentityFormValues>({
    defaultValues: {
      concept: draftData.concept ?? '',
      quote: draftData.quote ?? '',
    },
  });
  const { register } = form;
  useStageFormSave<IdentityFormValues>(draft.id, form, onRegisterBeforeLeave);

  // The first name is asked on the Origin leaf (#4874); this stage shows how it renders.
  const fullNamePreview = draftFullName(draft, '');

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
