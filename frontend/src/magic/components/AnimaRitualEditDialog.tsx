/**
 * AnimaRitualEditDialog — Dialog for editing a player's anima ritual, or creating her first.
 *
 * With a ritual it submits via PATCH to /api/magic/rituals/{id}/ (usePatchRitual). With
 * `ritual={null}` it creates the character's first anima ritual for free, once, via POST
 * /api/magic/anima-ritual/define/ (useDefineAnimaRitual, #5210): the name, description,
 * statistic, skill and the two resonance picks, all in one form. An NPC's lesson opens the same
 * form, and the server rolls when it saves (#5603): the roll's line is shown when no scene
 * already showed it. The Anima Check is
 * two dropdowns, a statistic and a skill, listed by name from the same endpoints
 * character creation reads (useStatDefinitions, useSkills). Magic skills are not
 * offered: a magical roll adds those itself, and the server refuses one (#5222).
 *
 * Pattern mirrors RitualPerformDialog.tsx.
 */

import { useMemo, useState } from 'react';
import { toast } from 'sonner';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import { MAGIC_SKILL_CATEGORY } from '@/character-creation/constants';
import { useSkills, useStatDefinitions } from '@/character-creation/queries';
import { capitalize } from '@/character-creation/utils';
import { extractErrorMessage } from '@/lib/errors';
import {
  useAnimaRitualChoices,
  useDefineAnimaRitual,
  usePatchRitual,
  useSetUpAnimaRitual,
} from '@/rituals/queries';
import type { RitualWithSchema } from '@/rituals/types';
import { AnimaRitualAttuneDialog } from './AnimaRitualAttuneDialog';
import { AnimaRitualPillPicker } from './AnimaRitualPillPicker';
import { affinityInkClass } from './affinityInk';

// ---------------------------------------------------------------------------
// Props
// ---------------------------------------------------------------------------

export interface AnimaRitualEditDialogProps {
  /** The ritual to edit, or null to create the character's first one (#5210). */
  ritual: RitualWithSchema | null;
  /** The character whose ritual this is; the resonance picks are read and written for her. */
  characterSheetId: number;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onSuccess?: () => void;
}

// ---------------------------------------------------------------------------
// Form state
// ---------------------------------------------------------------------------

interface FormState {
  name: string;
  description: string;
  narrative_prose: string;
  /** Id of the chosen statistic, or '' while none is chosen. */
  stat_id: string;
  /** Id of the chosen skill, or '' while none is chosen. */
  skill_id: string;
  /** FK id for skills.Specialization — optional */
  specialization_id: string;
  target_difficulty_level: string;
}

/** What the ritual's own check config carries; the payload types it as an open object. */
function readCheckConfig(ritual: RitualWithSchema | null): Record<string, unknown> {
  return ritual?.check_config ?? {};
}

function idText(value: unknown): string {
  return typeof value === 'number' ? String(value) : '';
}

function initFormState(ritual: RitualWithSchema | null): FormState {
  const config = readCheckConfig(ritual);
  return {
    name: ritual?.name ?? '',
    description: ritual?.description ?? '',
    narrative_prose: ritual?.narrative_prose ?? '',
    stat_id: idText(config.stat),
    skill_id: idText(config.skill),
    specialization_id: idText(config.specialization_id),
    target_difficulty_level: idText(config.target_difficulty_level) || '0',
  };
}

// ---------------------------------------------------------------------------
// Validation
// ---------------------------------------------------------------------------

/** Whether `id` names one of the listed rows, so the select can show it as chosen. */
function selectable(rows: { id: number }[] | undefined, id: string): boolean {
  return (rows ?? []).some((row) => String(row.id) === id);
}

function isValid(form: FormState, creating: boolean): boolean {
  if (form.name.trim().length === 0) return false;
  if (!creating) return true;
  // A new ritual needs all four; the server refuses a blank description.
  return form.description.trim().length > 0 && form.stat_id !== '' && form.skill_id !== '';
}

// ---------------------------------------------------------------------------
// The two resonance picks (#5280)
// ---------------------------------------------------------------------------

/**
 * While the ritual has no resonance: two pill pickers and a free "Set resonances". Once set the
 * picks are read-only and "Attune" opens the paid change.
 */
function AnimaRitualResonances({ characterSheetId }: { characterSheetId: number }) {
  const { data: choices, isError, error } = useAnimaRitualChoices(characterSheetId);
  const setUp = useSetUpAnimaRitual(characterSheetId);
  const [primalId, setPrimalId] = useState<number | null>(null);
  // undefined until she picks: the outward slot starts with nothing selected, "None" included.
  const [outwardId, setOutwardId] = useState<number | null | undefined>(undefined);
  const [attuneOpen, setAttuneOpen] = useState(false);

  if (isError) {
    return (
      <p role="alert" className="text-sm text-destructive" data-testid="anima-ritual-choices-error">
        {extractErrorMessage(error, 'Failed to load your ritual resonances')}
      </p>
    );
  }
  if (!choices) return null;

  if (choices.locked) {
    return (
      <div className="space-y-3" data-testid="anima-ritual-resonances-locked">
        <div className="flex flex-wrap gap-4">
          <div className="min-w-0 flex-1 basis-56">
            <span className="block text-sm font-medium">What you feel</span>
            <span
              className={`mt-1 block rounded-md border border-dashed px-3 py-2 text-sm ${affinityInkClass(choices.primal_pick?.affinity_name)}`}
            >
              {choices.primal_pick?.name ?? 'None'}
            </span>
          </div>
          <div className="min-w-0 flex-1 basis-56">
            <span className="block text-sm font-medium">What it does to them</span>
            <span
              className={`mt-1 block rounded-md border border-dashed px-3 py-2 text-sm ${affinityInkClass(choices.outward_pick?.affinity_name)}`}
            >
              {choices.outward_pick?.name ?? 'None'}
            </span>
          </div>
        </div>
        <Button
          type="button"
          variant="outline"
          onClick={() => setAttuneOpen(true)}
          data-testid="anima-ritual-attune-button"
        >
          Attune
        </Button>
        {attuneOpen && (
          <AnimaRitualAttuneDialog
            characterSheetId={characterSheetId}
            choices={choices}
            open={attuneOpen}
            onOpenChange={setAttuneOpen}
          />
        )}
      </div>
    );
  }

  const setUpError = setUp.isError
    ? extractErrorMessage(setUp.error, 'Failed to set your ritual resonances')
    : null;

  return (
    <div className="space-y-3" data-testid="anima-ritual-resonances-unset">
      {setUpError && (
        <p role="alert" className="text-sm text-destructive" data-testid="anima-ritual-setup-error">
          {setUpError}
        </p>
      )}
      <div className="flex flex-wrap gap-4">
        <AnimaRitualPillPicker
          label="What you feel when you perform it"
          hint="Primal resonances in the aura"
          resonances={choices.primal}
          selectedId={primalId}
          onSelect={setPrimalId}
          disabled={setUp.isPending}
          testId="setup-primal-picker"
        />
        <AnimaRitualPillPicker
          label="What it does to the other person"
          hint="Celestial and Abyssal resonances in the aura"
          resonances={choices.outward}
          selectedId={outwardId}
          onSelect={setOutwardId}
          allowNone
          disabled={setUp.isPending}
          testId="setup-outward-picker"
        />
      </div>
      <Button
        type="button"
        disabled={(primalId === null && !outwardId) || setUp.isPending}
        onClick={() =>
          setUp.mutate({
            primal_resonance_id: primalId,
            outward_resonance_id: outwardId ?? null,
          })
        }
        data-testid="anima-ritual-set-resonances-button"
      >
        Set resonances
      </Button>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

function ritualSubmitLabel(creating: boolean, pending: boolean) {
  if (creating) return pending ? 'Creating…' : 'Create';
  return pending ? 'Saving…' : 'Save';
}

export function AnimaRitualEditDialog({
  ritual,
  characterSheetId,
  open,
  onOpenChange,
  onSuccess,
}: AnimaRitualEditDialogProps) {
  const creating = ritual === null;
  const [form, setForm] = useState<FormState>(() => initFormState(ritual));
  // The two resonance picks, chosen in the form itself when creating.
  const [primalId, setPrimalId] = useState<number | null>(null);
  const [outwardId, setOutwardId] = useState<number | null | undefined>(undefined);

  const patchMutation = usePatchRitual();
  const defineMutation = useDefineAnimaRitual(characterSheetId);
  const mutation = creating ? defineMutation : patchMutation;
  const { data: choices } = useAnimaRitualChoices(characterSheetId);
  const { data: statDefinitions } = useStatDefinitions();
  const { data: skills } = useSkills();

  // A magical roll adds Magic-category skills itself, so none is offered (#5222).
  const pickableSkills = useMemo(
    () => (skills ?? []).filter((skill) => skill.category !== MAGIC_SKILL_CATEGORY),
    [skills]
  );

  function resetForm() {
    setForm(initFormState(ritual));
    setPrimalId(null);
    setOutwardId(undefined);
    patchMutation.reset();
    defineMutation.reset();
  }

  function handleOpenChange(next: boolean) {
    onOpenChange(next);
    if (!next) resetForm();
  }

  function handleChange(field: keyof FormState, value: string) {
    setForm((prev) => ({ ...prev, [field]: value }));
  }

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();

    const statId = parseInt(form.stat_id, 10);
    const skillId = parseInt(form.skill_id, 10);
    const difficulty = parseInt(form.target_difficulty_level, 10);
    const specializationId = form.specialization_id ? parseInt(form.specialization_id, 10) : null;
    const finish = () => {
      handleOpenChange(false);
      onSuccess?.();
    };

    if (ritual === null) {
      defineMutation.mutate(
        {
          name: form.name.trim(),
          description: form.description.trim(),
          stat_id: statId,
          skill_id: skillId,
          primal_resonance_id: primalId,
          outward_resonance_id: outwardId ?? null,
        },
        {
          onSuccess: (made) => {
            if (made.message) toast(made.message);
            finish();
          },
        }
      );
      return;
    }

    patchMutation.mutate(
      {
        id: ritual.id,
        body: {
          name: form.name.trim(),
          description: form.description.trim(),
          narrative_prose: form.narrative_prose.trim(),
          check_config: {
            stat_id: Number.isNaN(statId) ? undefined : statId,
            skill_id: Number.isNaN(skillId) ? undefined : skillId,
            target_difficulty_level: Number.isNaN(difficulty) ? 0 : difficulty,
            specialization_id: Number.isNaN(specializationId) ? null : specializationId,
          },
        },
      },
      { onSuccess: finish }
    );
  }

  const pending = mutation.isPending;
  const submitLabel = ritualSubmitLabel(creating, pending);
  const canSubmit = isValid(form, creating) && !pending;
  const errorMessage = mutation.isError
    ? extractErrorMessage(
        mutation.error,
        creating ? 'Failed to create the ritual' : 'Failed to update ritual'
      )
    : null;

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-lg">
        <form onSubmit={handleSubmit}>
          <DialogHeader>
            <DialogTitle>{creating ? 'Create Anima Ritual' : 'Edit Anima Ritual'}</DialogTitle>
            <DialogDescription>
              Customise your personal anima ritual. All fields marked * are required.
            </DialogDescription>
          </DialogHeader>

          {/* Error banner */}
          {errorMessage && (
            <div
              className="mt-4 rounded-md bg-destructive/10 px-4 py-3 text-sm text-destructive"
              data-testid="anima-ritual-edit-error"
            >
              <p>{errorMessage}</p>
            </div>
          )}

          <div className="mt-4 space-y-4">
            {creating ? (
              choices && (
                <div className="flex flex-wrap gap-4" data-testid="anima-ritual-create-pickers">
                  <AnimaRitualPillPicker
                    label="What you feel when you perform it"
                    hint="Primal resonances in the aura"
                    resonances={choices.primal}
                    selectedId={primalId}
                    onSelect={setPrimalId}
                    disabled={pending}
                    testId="create-primal-picker"
                  />
                  <AnimaRitualPillPicker
                    label="What it does to the other person"
                    hint="Celestial and Abyssal resonances in the aura"
                    resonances={choices.outward}
                    selectedId={outwardId}
                    onSelect={setOutwardId}
                    allowNone
                    disabled={pending}
                    testId="create-outward-picker"
                  />
                </div>
              )
            ) : (
              <AnimaRitualResonances characterSheetId={characterSheetId} />
            )}

            {/* Name */}
            <div>
              <label htmlFor="anima-ritual-name" className="mb-1 block text-sm font-medium">
                Name *
              </label>
              <input
                id="anima-ritual-name"
                type="text"
                value={form.name}
                onChange={(e) => handleChange('name', e.target.value)}
                disabled={pending}
                data-testid="field-name"
                className="w-full rounded-md border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
                required
              />
            </div>

            {/* Description */}
            <div>
              <label htmlFor="anima-ritual-description" className="mb-1 block text-sm font-medium">
                {creating ? 'Description *' : 'Description'}
              </label>
              <textarea
                id="anima-ritual-description"
                value={form.description}
                onChange={(e) => handleChange('description', e.target.value)}
                disabled={pending}
                data-testid="field-description"
                rows={2}
                className="w-full rounded-md border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
              />
            </div>

            {/* Narrative prose */}
            {!creating && (
              <div>
                <label
                  htmlFor="anima-ritual-narrative-prose"
                  className="mb-1 block text-sm font-medium"
                >
                  Narrative Prose
                </label>
                <textarea
                  id="anima-ritual-narrative-prose"
                  value={form.narrative_prose}
                  onChange={(e) => handleChange('narrative_prose', e.target.value)}
                  disabled={pending}
                  data-testid="field-narrative-prose"
                  rows={3}
                  className="w-full rounded-md border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
                />
              </div>
            )}

            {/* Statistic */}
            <div>
              <label htmlFor="anima-ritual-stat" className="mb-1 block text-sm font-medium">
                {creating ? 'Statistic *' : 'Statistic'}
              </label>
              <select
                id="anima-ritual-stat"
                value={selectable(statDefinitions, form.stat_id) ? form.stat_id : ''}
                onChange={(e) => handleChange('stat_id', e.target.value)}
                disabled={pending}
                data-testid="field-stat"
                className="w-full rounded-md border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
              >
                {!selectable(statDefinitions, form.stat_id) && (
                  <option value="" disabled>
                    Select
                  </option>
                )}
                {(statDefinitions ?? []).map((stat) => (
                  <option key={stat.id} value={stat.id}>
                    {capitalize(stat.name)}
                  </option>
                ))}
              </select>
            </div>

            {/* Skill */}
            <div>
              <label htmlFor="anima-ritual-skill" className="mb-1 block text-sm font-medium">
                {creating ? 'Skill *' : 'Skill'}
              </label>
              <select
                id="anima-ritual-skill"
                value={selectable(pickableSkills, form.skill_id) ? form.skill_id : ''}
                onChange={(e) => handleChange('skill_id', e.target.value)}
                disabled={pending}
                data-testid="field-skill"
                className="w-full rounded-md border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
              >
                {!selectable(pickableSkills, form.skill_id) && (
                  <option value="" disabled>
                    Select
                  </option>
                )}
                {pickableSkills.map((skill) => (
                  <option key={skill.id} value={skill.id}>
                    {skill.name}
                  </option>
                ))}
              </select>
            </div>

            {/* Specialization and difficulty are edited once the ritual exists. */}
            {!creating && (
              <>
                {/* Specialization (optional FK id) */}
                <div>
                  <label
                    htmlFor="anima-ritual-specialization-id"
                    className="mb-1 block text-sm font-medium"
                  >
                    Specialization ID{' '}
                    <span className="text-xs text-muted-foreground">(optional)</span>
                  </label>
                  <input
                    id="anima-ritual-specialization-id"
                    type="number"
                    min={1}
                    value={form.specialization_id}
                    onChange={(e) => handleChange('specialization_id', e.target.value)}
                    disabled={pending}
                    data-testid="field-specialization-id"
                    className="w-full rounded-md border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
                  />
                </div>

                {/* Target difficulty */}
                <div>
                  <label
                    htmlFor="anima-ritual-target-difficulty"
                    className="mb-1 block text-sm font-medium"
                  >
                    Target Difficulty Level
                  </label>
                  <input
                    id="anima-ritual-target-difficulty"
                    type="number"
                    min={0}
                    max={30}
                    value={form.target_difficulty_level}
                    onChange={(e) => handleChange('target_difficulty_level', e.target.value)}
                    disabled={pending}
                    data-testid="field-target-difficulty"
                    className="w-full rounded-md border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
                  />
                </div>
              </>
            )}
          </div>

          <DialogFooter className="mt-6">
            <Button
              type="button"
              variant="outline"
              onClick={() => handleOpenChange(false)}
              disabled={pending}
            >
              Cancel
            </Button>
            <Button type="submit" disabled={!canSubmit} data-testid="anima-ritual-save-button">
              {submitLabel}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
