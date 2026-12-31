/**
 * Family path section (#3617).
 *
 * Rendered below the Upbringing's prompts. When the Upbringing allows more
 * than one family path, a path picker PATCHes family_path; then the
 * path-specific UI: name a new family, claim a staff-authored one, or the
 * tarot naming ritual for no family at all.
 */

import { HelpWord } from '@/help/HelpWord';
import { useEffect, useState } from 'react';
import { DefinerAlmanach } from '@/almanach/definer/DefinerAlmanach';
import { PICK_A_FAMILY, houseHeading } from '@/almanach/copy';
import { KinTreeGraph } from '@/kinship/components/KinTreeGraph';
import { useFamilyTree } from '@/kinship/queries';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { RadioGroup, RadioGroupItem } from '@/components/ui/radio-group';
import { useHouseClaim, useUpdateDraft, useVacancies } from '../../queries';
import { allowedFamilyPaths, resolveFamilyTemplate, Stage } from '../../types';
import type {
  CGExplanations,
  CharacterDraft,
  Family,
  FamilyPath,
  OriginTemplate,
} from '../../types';
import {
  FamilyNamePreview,
  InventedParentsCard,
  KinSlotPicker,
  TarotNamingRitual,
} from '../LineageStage';
import { ChoiceRow, Field } from '../../folio';
import { FamilyTemplateForm } from './FamilyTemplateForm';
import { InheritedFactsPanel } from './InheritedFactsPanel';
import { ServicePanel } from './ServicePanel';
import { VacancyPicker } from './VacancyPicker';

interface FamilyPathSectionProps {
  draft: CharacterDraft;
  template: OriginTemplate;
  path: FamilyPath | '';
  families: Family[] | undefined;
  familiesLoading: boolean;
  copy: CGExplanations | undefined;
}

// Plain choices for a new player (#4024): an established family, or one they
// create; creating their own is where the page starts when both are offered.
const PATH_LABELS: Record<FamilyPath, string> = {
  claimed: 'An established family',
  named: 'A new family',
  none: 'No family',
};

/** The name path says what kind of family it makes when its templates agree on one. */
function pathLabel(path: FamilyPath, template: OriginTemplate): string {
  const kinds = new Set(template.family_templates.map((t) => t.kind_name));
  if (path !== 'named' || kinds.size !== 1) return PATH_LABELS[path];
  return `A new ${[...kinds][0].toLowerCase()} family`;
}

/**
 * The server's three lines for a pick another application took while the player was away
 * ("That position was already claimed.", "That opening has been filled.", "Another
 * application is defining that house.", #6162). They name no family, so the filter below
 * would drop them; the server's own words are what get printed.
 */
const LOST_PICK_LINE = /already claimed|been filled|defining that house/i;

/** Server-side collision authority (validators.get_lineage_errors) for this stage. */
function familyErrorsFor(draft: CharacterDraft): string[] {
  return (draft.stage_errors[Stage.LINEAGE] ?? []).filter(
    (error) => error.toLowerCase().includes('family') || LOST_PICK_LINE.test(error)
  );
}

export function FamilyPathSection({
  draft,
  template,
  path,
  families,
  familiesLoading,
  copy,
}: FamilyPathSectionProps) {
  const updateDraft = useUpdateDraft();
  const allowed = allowedFamilyPaths(template);
  const showPathPicker = allowed.length > 1;
  const { data: vacancies } = useVacancies(draft.id);
  const kinVacancyChosen =
    vacancies?.some((v) => v.id === draft.selected_vacancy && v.basis === 'kin') ?? false;

  const setPath = (next: string) =>
    updateDraft.mutate({ draftId: draft.id, data: { family_path: next as FamilyPath } });

  // An established family is joined through a seat, and a seat's parents are the
  // ones staff wrote (#5130): only a family of the player's own has parents to name.
  const showInventedParents = path === 'named' && !draft.defer_parents;

  const adoptive = template.parentage === 'adoptive';

  // No known parents (#4024): no family to choose and no parents to name; the
  // tarot gives the surname, introduced as what is done for such children.
  if (template.parentage === 'unknown') {
    return (
      <section className="space-y-6">
        {copy?.tarot_no_parents_intro && (
          <p className="text-sm text-muted-foreground">{copy.tarot_no_parents_intro}</p>
        )}
        <TarotNamingRitual draft={draft} />
        {!kinVacancyChosen && (
          <ServicePanel draft={draft} heading={copy?.service_heading ?? 'Service'} />
        )}
      </section>
    );
  }

  // A route whose only path is "no family" has no family to choose: the heading (which
  // staff may word "Select a Family:") would stand over the naming ritual alone (#5331).
  const hasFamilyToChoose = showPathPicker || path !== 'none';

  return (
    <section className="space-y-6">
      {hasFamilyToChoose && (
        <div>
          <h3 className="theme-heading text-lg font-semibold">
            {adoptive
              ? (copy?.adoptive_family_heading ?? 'Adoptive family')
              : (copy?.family_path_heading ?? 'Family')}
          </h3>
        </div>
      )}

      {showPathPicker && (
        <RadioGroup
          value={path || undefined}
          onValueChange={setPath}
          className="flex flex-wrap gap-6"
        >
          {allowed.map((option) => (
            <div key={option} className="flex items-center gap-2">
              <RadioGroupItem value={option} id={`family-path-${option}`} />
              <Label htmlFor={`family-path-${option}`}>{pathLabel(option, template)}</Label>
            </div>
          ))}
        </RadioGroup>
      )}

      {path === 'named' && <NamedFamilyPath draft={draft} template={template} copy={copy} />}

      {path === 'claimed' && (
        <ClaimedFamilyPath
          draft={draft}
          template={template}
          families={families}
          familiesLoading={familiesLoading}
          copy={copy}
        />
      )}

      {path === 'none' && <TarotNamingRitual draft={draft} />}

      {path !== '' && !kinVacancyChosen && (
        <ServicePanel draft={draft} heading={copy?.service_heading ?? 'Service'} />
      )}

      {showInventedParents && <InventedParentsCard draft={draft} adoptive={adoptive} />}
    </section>
  );
}

function NamedFamilyPath({
  draft,
  template,
  copy,
}: {
  draft: CharacterDraft;
  template: OriginTemplate;
  copy: CGExplanations | undefined;
}) {
  const updateDraft = useUpdateDraft();
  const [name, setName] = useState(draft.draft_data.new_family_name ?? '');
  const offered = template.family_templates;
  const familyTemplate = resolveFamilyTemplate(draft);
  const picks = draft.draft_data.family_facet_picks ?? {};
  // The patron question is answered with a god (#5110): its pick is its own key in
  // the draft, never one of the option picks.
  const patronQuestion = familyTemplate?.charter_questions.find((q) => q.sets_patron);
  const patronPick = draft.draft_data.family_patron_being_id ?? null;

  useEffect(() => {
    setName(draft.draft_data.new_family_name ?? '');
  }, [draft.draft_data.new_family_name]);

  const commit = () => {
    if ((draft.draft_data.new_family_name ?? '') === name.trim()) return;
    updateDraft.mutate({
      draftId: draft.id,
      data: { draft_data: { new_family_name: name.trim() } },
    });
  };

  const toggleAspect = (definitionId: number, optionId: number, maxPicks: number) => {
    if (definitionId === patronQuestion?.id) {
      updateDraft.mutate({
        draftId: draft.id,
        data: { draft_data: { family_patron_being_id: patronPick === optionId ? null : optionId } },
      });
      return;
    }
    const current = picks[String(definitionId)] ?? [];
    let next: number[];
    if (current.includes(optionId)) next = current.filter((id) => id !== optionId);
    else if (maxPicks === 1) next = [optionId];
    else if (current.length >= maxPicks) return;
    else next = [...current, optionId];
    updateDraft.mutate({
      draftId: draft.id,
      data: { draft_data: { family_facet_picks: { ...picks, [definitionId]: next } } },
    });
  };

  return (
    <div className="max-w-xl space-y-4">
      {familyTemplate?.founds_a_crew && (
        <ChoiceRow
          label={copy?.crew_slot_heading ?? 'Corner'}
          options={familyTemplate.crew_slots.map((slot) => ({
            value: slot.id,
            label: `${slot.name} (${slot.gang}: ${slot.rooms.join(', ')})`,
          }))}
          value={draft.draft_data.crew_slot_id ?? null}
          clearable
          onChange={(value) =>
            updateDraft.mutate({
              draftId: draft.id,
              data: { draft_data: { crew_slot_id: value } },
            })
          }
        />
      )}
      {offered.length > 1 && (
        <>
          <ChoiceRow
            label={copy?.family_template_heading ?? 'Family template'}
            options={offered.map((t) => ({ value: t.id, label: t.name }))}
            value={familyTemplate?.id ?? null}
            clearable
            onChange={(value) =>
              updateDraft.mutate({
                draftId: draft.id,
                data: { draft_data: { family_template_id: value } },
              })
            }
          />
          {familyTemplate?.description && (
            <p className="text-sm text-muted-foreground">{familyTemplate.description}</p>
          )}
        </>
      )}
      <Field id="new-family-name" label="Family name">
        <Input
          id="new-family-name"
          value={name}
          onChange={(e) => setName(e.target.value)}
          onBlur={commit}
        />
      </Field>
      {familyErrorsFor(draft).map((error) => (
        <p key={error} className="text-sm text-destructive">
          {error}
        </p>
      ))}
      {name && (
        <FamilyNamePreview
          firstName={draft.draft_data.first_name}
          family={{ name, born_particle: '', taken_in_particle: '' }}
        />
      )}
      {familyTemplate && (
        <FamilyTemplateForm
          template={familyTemplate}
          picks={{
            ...Object.fromEntries(Object.entries(picks).map(([k, v]) => [Number(k), v])),
            ...(patronQuestion
              ? { [patronQuestion.id]: patronPick != null ? [patronPick] : [] }
              : {}),
          }}
          onToggle={toggleAspect}
        />
      )}
      {familyTemplate && familyTemplate.served_house_choices.length > 0 && (
        <ChoiceRow
          label={copy?.served_house_heading ?? 'House the family served'}
          options={familyTemplate.served_house_choices.map((h) => ({ value: h.id, label: h.name }))}
          value={draft.served_house}
          onChange={(value) =>
            updateDraft.mutate({ draftId: draft.id, data: { served_house_id: value } })
          }
        />
      )}
    </div>
  );
}

interface ClaimedFamilyPathProps {
  draft: CharacterDraft;
  template: OriginTemplate;
  families: Family[] | undefined;
  familiesLoading: boolean;
  copy: CGExplanations | undefined;
}

function ClaimedFamilyPath({
  draft,
  template,
  families,
  familiesLoading,
  copy,
}: ClaimedFamilyPathProps) {
  const updateDraft = useUpdateDraft();

  const handleFamilySelect = (familyId: number) => {
    updateDraft.mutate({ draftId: draft.id, data: { family_id: familyId } });
  };

  // A family with no seat to take is not offered (#5130). The one the draft
  // already holds stays, so its error has something to stand beside.
  const offered = families?.filter((f) => f.has_open_seat || f.id === draft.family?.id) ?? [];
  const otherFamilies = offered.filter((f) => !f.kind.styles_as_house);
  // The overview draws every house on its land, a house with no character left too (#6163).
  const houses = families?.filter((f) => f.kind.styles_as_house) ?? [];
  // Defining asks whether this beginning claims houses at all, seats or no seats.
  const canDefineHouse = template.claimable_kind_ids.length === 0 || houses.length > 0;
  const selectedFamily = families?.find((f) => f.id === draft.family?.id);
  // The house the player defined is still theirs to go back to after a click on another
  // family (#5773); on this path nothing else clears that pick.
  const { data: claim } = useHouseClaim(draft.id);
  const definedHouse = draft.family && claim && claim.status !== 'rejected' ? claim : null;
  // A house that was joined is its own screen; another family keeps its list beside it.
  const inHouse = !!draft.family && !!selectedFamily?.kind.styles_as_house;

  return (
    <div className="space-y-4">
      {/* The way back to the overview, or to the house the player defined (#6142). A
          refused house leaves no way back: the panel would show its refusal only. */}
      {draft.family && (definedHouse || canDefineHouse) && claim?.status !== 'rejected' && (
        <Button
          variant="outline"
          onClick={() => updateDraft.mutate({ draftId: draft.id, data: { family_id: null } })}
        >
          {definedHouse ? houseHeading(definedHouse.house_name) : PICK_A_FAMILY}
        </Button>
      )}

      {!draft.family && canDefineHouse && (
        <DefinerAlmanach
          draft={draft}
          houses={houses}
          onJoin={(familyId) =>
            updateDraft.mutate(
              { draftId: draft.id, data: { family_id: familyId } },
              {
                // Join sits under the cards; the house's family opens at its top.
                onSuccess: () => {
                  document.documentElement.scrollTop = 0;
                  document.body.scrollTop = 0;
                },
              }
            )
          }
        />
      )}

      {familiesLoading ? (
        <div className="h-10 animate-pulse rounded bg-muted" />
      ) : (
        <div className="space-y-6">
          {otherFamilies.length > 0 && !inHouse && (
            <div className="space-y-2">
              <Label className="text-sm font-medium text-muted-foreground">
                <HelpWord>Families</HelpWord>
              </Label>
              <Select
                value={draft.family?.id?.toString() ?? ''}
                onValueChange={(id) => handleFamilySelect(parseInt(id, 10))}
              >
                <SelectTrigger className="w-full max-w-xs">
                  <SelectValue placeholder="Select a family" />
                </SelectTrigger>
                <SelectContent>
                  {otherFamilies.map((family) => (
                    <SelectItem key={family.id} value={family.id.toString()}>
                      {family.name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          )}

          {offered.length === 0 && (
            <p className="text-sm text-muted-foreground">
              No families are open to this upbringing. Contact staff.
            </p>
          )}
        </div>
      )}

      {familyErrorsFor(draft).map((error) => (
        <p key={error} className="text-sm text-destructive">
          {error}
        </p>
      ))}

      {draft.family && (
        <FamilyNamePreview firstName={draft.draft_data.first_name} family={selectedFamily} />
      )}

      {draft.family && <InheritedFactsPanel family={selectedFamily} />}
      {draft.family && <FamilyTree familyId={draft.family.id} />}
      {draft.family && (
        <ClaimVacancies draft={draft} organizationFamilyId={draft.family.id} copy={copy} />
      )}
    </div>
  );
}

/** The family a player joined, as its family page draws it (#6163), above its places. */
function FamilyTree({ familyId }: { familyId: number }) {
  const { data: tree } = useFamilyTree(familyId);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const nodes = tree?.nodes ?? [];
  if (nodes.length === 0) return null;
  return (
    <KinTreeGraph
      nodes={nodes}
      parentage={tree?.parentage ?? []}
      unions={tree?.unions ?? []}
      selectedNodeId={selectedId}
      onSelectNode={(node) => setSelectedId(node.id)}
    />
  );
}

function ClaimVacancies({
  draft,
  organizationFamilyId,
  copy,
}: {
  draft: CharacterDraft;
  organizationFamilyId: number;
  copy: CGExplanations | undefined;
}) {
  const updateDraft = useUpdateDraft();
  const { data } = useVacancies(draft.id);
  const kin = (data ?? []).filter(
    (v) => v.basis === 'kin' && v.organization.family?.id === organizationFamilyId
  );
  const heading = copy?.vacancy_heading ?? 'Place in the family';
  if (kin.length === 0) {
    return <KinSlotPicker draft={draft} familyId={organizationFamilyId} heading={heading} />;
  }
  return (
    <div className="space-y-2">
      <Label className="text-sm font-medium text-muted-foreground">
        <HelpWord>{heading}</HelpWord>
      </Label>
      <VacancyPicker
        draft={draft}
        vacancies={kin}
        onPick={(id) =>
          updateDraft.mutate({ draftId: draft.id, data: { selected_vacancy_id: id } })
        }
      />
    </div>
  );
}
