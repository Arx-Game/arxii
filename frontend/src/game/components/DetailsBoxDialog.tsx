/**
 * DetailsBoxDialog (#5403, demo screens 6 and 9): what a persona or a kit disguise shows.
 *
 * A non-primary persona sets its physical characteristics, says how parts and scars are
 * hidden and picks which perks show. A worn kit disguise (`persona` null) is worn as a
 * persona, so its editor is that persona's, titled "Disguise: (persona name)". The primary
 * persona reads the character sheet, so it only picks perks. One Save writes everything.
 */

import { useState, type FormEvent } from 'react';

import { Notice, SectionHeading } from '@/components/DetailsBoxText';
import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  NO_DESCRIPTION,
} from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { extractErrorMessage } from '@/lib/errors';
import { midSentence } from '@/lib/midSentence';
import { PerksThatShow } from '@/magic/components/PerksThatShow';
import { useShowThreadPerk } from '@/magic/queries';

import {
  useDetails,
  useSaveDetails,
  type DetailsEdit,
  type DetailsEditor,
} from '../detailsBoxQueries';
import type { SwitchablePersona } from '../personaQueries';

type EditedPersona = Pick<SwitchablePersona, 'id' | 'name' | 'persona_type'>;
/** The persona whose box is edited: the one opened, or the one a worn kit is worn as. */
type Face = Pick<EditedPersona, 'id' | 'name'>;

interface DetailsBoxDialogProps {
  characterSheetId: number;
  /** Null for the persona the worn kit disguise is worn as. */
  persona: EditedPersona | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

const UNKNOWN = '???';
const DEFAULT_PRONOUNS = 'they / them / their';
const SELECT_CLASS =
  'flex h-9 w-full rounded-md border border-input bg-transparent px-3 py-1 text-sm shadow-sm focus:outline-none focus:ring-1 focus:ring-ring';

export function DetailsBoxDialog({
  characterSheetId,
  persona,
  open,
  onOpenChange,
}: DetailsBoxDialogProps) {
  const form = { characterSheetId, persona, onSaved: () => onOpenChange(false) };
  const kit = useDetails(characterSheetId, null, persona === null);
  const kitTitle = kit.data ? `Disguise: ${kit.data.persona_name}` : 'Disguise';
  const title = persona ? persona.name : kitTitle;
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent {...NO_DESCRIPTION} className="max-h-[90vh] max-w-lg overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
        </DialogHeader>
        {persona?.persona_type === 'primary' ? (
          <EditorForm {...form} face={persona} editor={null} />
        ) : (
          <LoadedEditorForm {...form} />
        )}
      </DialogContent>
    </Dialog>
  );
}

interface FormProps {
  characterSheetId: number;
  persona: EditedPersona | null;
  onSaved: () => void;
}

function LoadedEditorForm(props: FormProps) {
  const query = useDetails(props.characterSheetId, props.persona?.id ?? null);
  if (query.error) {
    return (
      <p role="alert" className="text-sm text-destructive">
        {extractErrorMessage(query.error, 'The details could not be loaded.')}
      </p>
    );
  }
  if (query.data === undefined) return null;
  if (query.data === null) {
    return (
      <p role="alert" className="text-sm text-destructive">
        No kit disguise is worn.
      </p>
    );
  }
  const face = props.persona ?? { id: query.data.persona_id, name: query.data.persona_name };
  return <EditorForm {...props} face={face} editor={query.data} />;
}

interface Draft {
  speciesId: number | null;
  genderId: number | null;
  pronounsId: number | null;
  heightBandId: number | null;
  age: string;
  traits: Record<number, { optionId: number | null; text: string }>;
  how: Record<string, string>;
}

type FeatureRow = DetailsEditor['features'][number];
type ScarRow = DetailsEditor['scars'][number];

const featureKey = (row: FeatureRow) => `trait-${row.trait_id}`;
function scarKey(row: ScarRow): string {
  if (row.marking_id !== null) return `marking-${row.marking_id}`;
  if (row.corruption_condition_id !== null) return `corruption-${row.corruption_condition_id}`;
  return `scar-${row.scar_template_id}`;
}

function initialDraft(editor: DetailsEditor): Draft {
  return {
    speciesId: editor.species_id,
    genderId: editor.gender_id,
    pronounsId: editor.pronouns_id,
    heightBandId: editor.height_band_id,
    age: editor.age === null ? '' : String(editor.age),
    traits: Object.fromEntries(
      editor.traits.map((row) => [row.trait_id, { optionId: row.option_id, text: row.text }])
    ),
    how: Object.fromEntries([
      ...editor.features.map((row) => [featureKey(row), row.how]),
      ...editor.scars.map((row) => [scarKey(row), row.how]),
    ]),
  };
}

/** Every claim, and only the traits and hidden things changed since `saved`. */
function editBody(editor: DetailsEditor, draft: Draft, saved: Draft): DetailsEdit {
  const traits = editor.traits
    .filter((row) => {
      const now = draft.traits[row.trait_id];
      const then = saved.traits[row.trait_id];
      return now.optionId !== then.optionId || now.text !== then.text;
    })
    .map((row) => ({
      trait_id: row.trait_id,
      option_id: draft.traits[row.trait_id].optionId,
      text: draft.traits[row.trait_id].text,
    }));
  const hiddenFeatures = editor.features
    .filter((row) => draft.how[featureKey(row)] !== saved.how[featureKey(row)])
    .map((row) => ({ trait_id: row.trait_id, how: draft.how[featureKey(row)] }));
  const hiddenScars = editor.scars
    .filter((row) => draft.how[scarKey(row)] !== saved.how[scarKey(row)])
    .map((row) => ({
      marking_id: row.marking_id,
      scar_template_id: row.scar_template_id,
      corruption_condition_id: row.corruption_condition_id,
      how: draft.how[scarKey(row)],
    }));
  return {
    species_id: draft.speciesId,
    gender_id: draft.genderId,
    pronouns_id: draft.pronounsId,
    height_band_id: draft.heightBandId,
    age: draft.age === '' ? null : Number(draft.age),
    traits,
    hidden: [...hiddenFeatures, ...hiddenScars],
  };
}

/** The editor is null for the primary persona, which has perks and no box. */
function EditorForm({
  characterSheetId,
  persona,
  face,
  onSaved,
  editor: loaded,
}: FormProps & { face: Face; editor: DetailsEditor | null }) {
  // The fields stay as they were opened: a later read never moves them under the player.
  const [editor] = useState(loaded);
  const [draft, setDraft] = useState(() => (editor ? initialDraft(editor) : null));
  // What the Server holds. It moves on its own: a perk save can fail after the details save.
  const [saved, setSaved] = useState(draft);
  const [perkChoices, setPerkChoices] = useState<ReadonlyMap<number, boolean>>(new Map());
  const [error, setError] = useState<string | null>(null);
  const save = useSaveDetails(characterSheetId, persona?.id ?? null);
  const showPerk = useShowThreadPerk(characterSheetId);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setError(null);
    try {
      if (editor && draft && saved) {
        await save.mutateAsync(editBody(editor, draft, saved));
        setSaved(draft);
      }
      for (const [holdingId, shown] of perkChoices) {
        await showPerk.mutateAsync({ holdingId, persona: face.id, shown });
      }
      onSaved();
    } catch (err) {
      setError(extractErrorMessage(err, 'The details could not be saved.'));
    }
  };

  return (
    <form onSubmit={submit} className="space-y-4">
      {editor && draft && (
        <DetailsFields editor={editor} face={face} draft={draft} onChange={setDraft} />
      )}
      <PerksThatShow
        characterSheetId={characterSheetId}
        personaId={face.id}
        choices={perkChoices}
        onChange={(holdingId, shown) => setPerkChoices((now) => new Map(now).set(holdingId, shown))}
      />
      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
      <DialogFooter>
        <Button type="submit" disabled={save.isPending || showPerk.isPending}>
          Save
        </Button>
      </DialogFooter>
    </form>
  );
}

/** "horns", "horns and tail", "horns, wings and tail". */
function featureList(rows: FeatureRow[]): string {
  const names = rows.map((row) => row.label.toLowerCase());
  const last = names.pop();
  return names.length ? `${names.join(', ')} and ${last}` : `${last}`;
}

function DetailsFields({
  editor,
  face,
  draft,
  onChange,
}: {
  editor: DetailsEditor;
  face: Face;
  draft: Draft;
  onChange: (draft: Draft) => void;
}) {
  // A line left blank reads ???.
  const blank = UNKNOWN;
  const speciesId = draft.speciesId;
  const species = editor.species.find((choice) => choice.id === speciesId)?.name;
  const lacks = (row: FeatureRow) => speciesId === null || !row.species_ids.includes(speciesId);
  const listed = editor.features.filter(
    (row) => lacks(row) || row.how || draft.how[featureKey(row)]
  );
  const showing = species
    ? editor.features.filter((row) => lacks(row) && !draft.how[featureKey(row)].trim())
    : [];

  const setHow = (key: string, how: string) =>
    onChange({ ...draft, how: { ...draft.how, [key]: how } });
  const setTrait = (traitId: number, change: Partial<Draft['traits'][number]>) =>
    onChange({
      ...draft,
      traits: { ...draft.traits, [traitId]: { ...draft.traits[traitId], ...change } },
    });

  return (
    <>
      <section className="space-y-2">
        <SectionHeading>Physical characteristics</SectionHeading>
        <ChoiceField
          id="details-species"
          label="Species"
          blank={blank}
          choices={editor.species}
          value={draft.speciesId}
          onChange={(value) => onChange({ ...draft, speciesId: value })}
        />
        <ChoiceField
          id="details-gender"
          label="Gender"
          blank={blank}
          choices={editor.genders}
          value={draft.genderId}
          onChange={(value) => onChange({ ...draft, genderId: value })}
        />
        <ChoiceField
          id="details-pronouns"
          label="Pronouns"
          blank={DEFAULT_PRONOUNS}
          choices={editor.pronouns}
          value={draft.pronounsId}
          onChange={(value) => onChange({ ...draft, pronounsId: value })}
        />
        <div className="space-y-1">
          <Label htmlFor="details-age">Age</Label>
          <Input
            id="details-age"
            inputMode="numeric"
            maxLength={4}
            placeholder={blank}
            value={draft.age}
            onChange={(e) => onChange({ ...draft, age: e.target.value.replace(/\D/g, '') })}
          />
        </div>
        <ChoiceField
          id="details-height"
          label="Height"
          blank={blank}
          choices={editor.height_bands}
          value={draft.heightBandId}
          onChange={(value) => onChange({ ...draft, heightBandId: value })}
        />
        {editor.traits.map((row) => (
          <div key={row.trait_id} className="space-y-1">
            <ChoiceField
              id={`details-trait-${row.trait_id}`}
              label={row.label}
              blank={blank}
              choices={row.options}
              value={draft.traits[row.trait_id].optionId}
              onChange={(value) => setTrait(row.trait_id, { optionId: value })}
            />
            <Input
              aria-label={`${row.label} description`}
              placeholder="Description"
              maxLength={120}
              value={draft.traits[row.trait_id].text}
              onChange={(e) => setTrait(row.trait_id, { text: e.target.value })}
            />
          </div>
        ))}
      </section>

      {listed.length > 0 && (
        <section className="space-y-2">
          <SectionHeading>
            {species ? `Non-${species} features that must be hidden to pass as one:` : 'Oddities'}
          </SectionHeading>
          {listed.map((row) => (
            <HowField
              key={row.trait_id}
              id={`details-how-${featureKey(row)}`}
              label={row.label}
              value={draft.how[featureKey(row)]}
              onChange={(value) => setHow(featureKey(row), value)}
            />
          ))}
          {showing.length > 0 && (
            <Notice>
              {`The ${featureList(showing)} will show under Oddities, and ` +
                `${midSentence(face.name)} will not ` +
                `look quite ${species}.`}
            </Notice>
          )}
        </section>
      )}

      {editor.scars.length > 0 && (
        <section className="space-y-2">
          <SectionHeading>Scars</SectionHeading>
          {editor.scars.map((row) => (
            <HowField
              key={scarKey(row)}
              id={`details-how-${scarKey(row)}`}
              label={row.label}
              value={draft.how[scarKey(row)]}
              onChange={(value) => setHow(scarKey(row), value)}
            />
          ))}
        </section>
      )}
    </>
  );
}

function ChoiceField({
  id,
  label,
  blank,
  choices,
  value,
  onChange,
}: {
  id: string;
  label: string;
  blank: string;
  choices: { id: number; name: string }[];
  value: number | null;
  onChange: (value: number | null) => void;
}) {
  return (
    <div className="space-y-1">
      <Label htmlFor={id}>{label}</Label>
      <select
        id={id}
        className={SELECT_CLASS}
        value={value ?? ''}
        onChange={(e) => onChange(e.target.value ? Number(e.target.value) : null)}
      >
        <option value="">{blank}</option>
        {choices.map((choice) => (
          <option key={choice.id} value={choice.id}>
            {choice.name}
          </option>
        ))}
      </select>
    </div>
  );
}

function HowField({
  id,
  label,
  value,
  onChange,
}: {
  id: string;
  label: string;
  value: string;
  onChange: (value: string) => void;
}) {
  return (
    <div className="space-y-1">
      <Label htmlFor={id}>{label}: how hidden</Label>
      <Input id={id} maxLength={200} value={value} onChange={(e) => onChange(e.target.value)} />
    </div>
  );
}
