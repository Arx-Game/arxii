/**
 * Stage 3: Lineage (#3617, #4395).
 *
 * The beginning carries its family route (`OriginTemplate`, assigned with the
 * beginning; the Upbringing pick retired in #4395): the family block (claim a
 * staff-authored family, name a new one, or none), its path-scoped prompts, then the
 * life as grids by stage (`LifeGrids`). A spouse, children or a twin are not built
 * here: family of the character's own is made after creation (ADR-5102-A). See docs/systems/character_creation.md's
 * Lineage step section.
 */

import { HelpWord } from '@/help/HelpWord';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { HoverCard, HoverCardContent, HoverCardTrigger } from '@/components/ui/hover-card';
import { Label } from '@/components/ui/label';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { Switch } from '@/components/ui/switch';
import { cn } from '@/lib/utils';
import { motion } from 'framer-motion';
import { ChevronDown, ChevronRight, ExternalLink, Shuffle } from 'lucide-react';
import { urls } from '@/utils/urls';
import { useEffect, useState } from 'react';
import { CodexTerm } from '@/codex/components/CodexTerm';
import {
  useCGExplanations,
  useFamilies,
  useFamilySlots,
  useGenders,
  useNamingRitualConfig,
  useSpecies,
  useTarotCards,
  useUpdateDraft,
} from '../queries';
import { Input } from '@/components/ui/input';
import { ChapterLeaf, Paragraphs, RecordRail } from '../folio';
import { useShownPicks } from '../useShownPicks';
import { PARENT_FATES, resolveFamilyPath, Stage, STAGE_LABELS } from '../types';
import { joinParticle } from '../utils';
import type {
  CharacterDraft,
  Family,
  HeadRelation,
  KinSlot,
  KinSlotPool,
  ParentFate,
  TarotCard,
} from '../types';
import { UpbringingPrompts } from './lineage/UpbringingPrompts';
import { LifeGrids } from './lineage/LifeGrids';
import { FamilyPathSection } from './lineage/FamilyPathSection';
import { cgRecord } from '../cgRecord';

interface LineageStageProps {
  draft: CharacterDraft;
  onStageSelect: (stage: Stage) => void;
}

/** A lineage card shows its reversed face only while selected and flipped. */
function surnameFace(
  card: { surname_upright: string; surname_reversed: string },
  isSelected: boolean,
  isReversed: boolean
): string {
  if (isSelected && isReversed) return card.surname_reversed;
  return card.surname_upright;
}

export function LineageStage({ draft, onStageSelect }: LineageStageProps) {
  const { data: copy } = useCGExplanations();
  // The beginning's route came with the beginning (#4395); none is a staff gap.
  const template = draft.selected_origin_template;
  const path = resolveFamilyPath(draft);
  const { data: families, isLoading: familiesLoading } = useFamilies(
    draft.selected_area?.id,
    template?.claimable_kind_ids ?? [],
    path === 'claimed'
  );
  const influence = path === 'claimed' ? (draft.family?.influence ?? 0) : 0;
  // The points as the page shows them, so the panel's line moves with a card click (#5141).
  const shown = useShownPicks(draft);
  const record = cgRecord(draft, { points: shown });

  // If no area selected, prompt user
  if (!draft.selected_area) {
    return (
      <motion.div
        initial={{ opacity: 0, y: 20 }}
        animate={{ opacity: 1, y: 0 }}
        className="py-12 text-center"
      >
        <p className="mb-4 text-muted-foreground">No starting realm chosen.</p>
        <Button onClick={() => onStageSelect(Stage.ORIGIN)}>Go to Origin</Button>
      </motion.div>
    );
  }

  // Prompt to select beginnings if not selected
  if (!draft.selected_beginnings) {
    return (
      <motion.div
        initial={{ opacity: 0, y: 20 }}
        animate={{ opacity: 1, y: 0 }}
        className="py-12 text-center"
      >
        <p className="mb-4 text-muted-foreground">No Beginning chosen.</p>
        <Button onClick={() => onStageSelect(Stage.HERITAGE)}>Go to Heritage</Button>
      </motion.div>
    );
  }

  // The same panel as every other stage (#5148): the selections so far and the points
  // line. The life's choices are listed under it by `LifeGrids`, through the leaf's slot.
  const rail = <RecordRail rows={[...record.head, record.points]} />;

  return (
    <ChapterLeaf
      stage={Stage.LINEAGE}
      titleKey="lineage_heading"
      title={copy?.lineage_heading ?? STAGE_LABELS[Stage.LINEAGE]}
      intro={copy?.lineage_intro}
      introKey="lineage_intro"
      aside={rail}
      railSlot
    >
      <div className="space-y-8">
        {!template && (
          <p className="text-muted-foreground">
            No family paths for this Beginning yet. Tell staff.
          </p>
        )}

        {template && (
          <>
            {/* The beginning's parentage note at body size under the beginning's name, so it
                reads as that beginning's and not as loose small print (#5102). */}
            {template.parentage_note && (
              <section aria-label={draft.selected_beginnings.name}>
                <h2 className="section-h">{draft.selected_beginnings.name}</h2>
                <div className="leaf-body">
                  <Paragraphs text={template.parentage_note} />
                </div>
              </section>
            )}
            {/* The house and the parents come first (#4124); a general write-in never
                renders. */}
            <FamilyPathSection
              draft={draft}
              template={template}
              path={path}
              families={families}
              familiesLoading={familiesLoading}
              copy={copy}
            />
            <UpbringingPrompts
              draft={draft}
              template={template}
              path={path}
              influence={influence}
              copy={copy}
              scope="any"
            />
            <UpbringingPrompts
              draft={draft}
              template={template}
              path={path}
              influence={influence}
              copy={copy}
              scope="path"
            />
          </>
        )}
        <LifeGrids draft={draft} copy={copy} />
      </div>
    </ChapterLeaf>
  );
}

// =============================================================================
// InventedParentsCard — name your parents; a cross-species parent unlocks
// their line's colors in the Appearance stage (#2815)
// =============================================================================

export function InventedParentsCard({
  draft,
  adoptive = false,
}: {
  draft: CharacterDraft;
  /** An adoptive Upbringing (#4024): these are adoptive parents, not by blood. */
  adoptive?: boolean;
}) {
  const updateDraft = useUpdateDraft();
  const { data: genders } = useGenders();
  const { data: species } = useSpecies();
  const otherParentLayered =
    species?.find((entry) => entry.id === draft.second_parent_species)?.is_layered ?? false;

  const draftData = draft.draft_data;
  const [lineName, setLineName] = useState<string>(draftData.line_parent_name ?? '');
  const [otherName, setOtherName] = useState<string>(draftData.other_parent_name ?? '');

  useEffect(() => {
    setLineName(draftData.line_parent_name ?? '');
    setOtherName(draftData.other_parent_name ?? '');
  }, [draftData.line_parent_name, draftData.other_parent_name]);

  const lineGenderId = draftData.line_parent_gender_id ?? null;
  const otherGenderId = draftData.other_parent_gender_id ?? null;
  const sameGender = lineGenderId !== null && lineGenderId === otherGenderId;

  // Parents are optional, so a name is all the page asks for until the player opens them.
  const [startsOpen] = useState(
    Boolean(
      draftData.line_parent_name || draftData.other_parent_name || draft.second_parent_species
    )
  );

  const commitDraftData = (patch: Record<string, unknown>) => {
    updateDraft.mutate({ draftId: draft.id, data: { draft_data: patch } });
  };

  const commitName = (key: 'line_parent_name' | 'other_parent_name', value: string) => {
    if ((draftData[key] ?? '') === value.trim()) return;
    commitDraftData({ [key]: value.trim() });
  };

  return (
    <details className="space-y-2" open={startsOpen}>
      <summary className="cursor-pointer text-sm font-medium text-muted-foreground">
        {adoptive ? 'Adoptive parents (optional)' : 'Parents (optional)'}
      </summary>
      {sameGender && !adoptive && (
        <p className="text-xs text-muted-foreground">
          Two parents of the same gender bore you through the Tree of Souls. The first parent
          invoked the ritual and carries your line.
        </p>
      )}
      <div className="grid gap-3 sm:grid-cols-2">
        <div className="space-y-2">
          <Label htmlFor="line-parent-name" className="text-xs">
            <HelpWord>{adoptive ? 'First parent' : 'Line parent (same species)'}</HelpWord>
          </Label>
          <Input
            id="line-parent-name"
            placeholder="Name (optional)"
            value={lineName}
            onChange={(e) => setLineName(e.target.value)}
            onBlur={(e) => commitName('line_parent_name', e.target.value)}
          />
          <Select
            value={lineGenderId !== null ? String(lineGenderId) : ''}
            onValueChange={(value) =>
              commitDraftData({ line_parent_gender_id: parseInt(value, 10) })
            }
          >
            <SelectTrigger aria-label="Line parent gender">
              <SelectValue placeholder="Gender" />
            </SelectTrigger>
            <SelectContent>
              {(genders ?? []).map((gender) => (
                <SelectItem key={gender.id} value={String(gender.id)}>
                  {gender.display_name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <ParentFateRow
            label="Line parent fate"
            value={draftData.line_parent_fate || 'alive'}
            onChange={(fate) => commitDraftData({ line_parent_fate: fate })}
          />
        </div>
        <div className="space-y-2">
          <Label htmlFor="other-parent-name" className="text-xs">
            <HelpWord>Other parent</HelpWord>
          </Label>
          <Input
            id="other-parent-name"
            placeholder="Name (optional)"
            value={otherName}
            onChange={(e) => setOtherName(e.target.value)}
            onBlur={(e) => commitName('other_parent_name', e.target.value)}
          />
          <Select
            value={otherGenderId !== null ? String(otherGenderId) : ''}
            onValueChange={(value) =>
              commitDraftData({ other_parent_gender_id: parseInt(value, 10) })
            }
          >
            <SelectTrigger aria-label="Other parent gender">
              <SelectValue placeholder="Gender" />
            </SelectTrigger>
            <SelectContent>
              {(genders ?? []).map((gender) => (
                <SelectItem key={gender.id} value={String(gender.id)}>
                  {gender.display_name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <ParentFateRow
            label="Other parent fate"
            value={draftData.other_parent_fate || 'alive'}
            onChange={(fate) => commitDraftData({ other_parent_fate: fate })}
          />
          {!adoptive && (
            <Select
              value={
                draft.second_parent_species !== null && draft.second_parent_species !== undefined
                  ? String(draft.second_parent_species)
                  : ''
              }
              onValueChange={(value) =>
                updateDraft.mutate({
                  draftId: draft.id,
                  data: {
                    second_parent_species_id: value === 'same' ? null : parseInt(value, 10),
                    second_parent_base_species_id: null,
                  },
                })
              }
            >
              <SelectTrigger aria-label="Other parent species">
                <SelectValue placeholder="Species (same as the character)" />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="same">Same as the character</SelectItem>
                {(species ?? [])
                  .filter((entry) => entry.id !== draft.selected_species?.id)
                  .map((entry) => (
                    <SelectItem key={entry.id} value={String(entry.id)}>
                      {entry.name}
                    </SelectItem>
                  ))}
              </SelectContent>
            </Select>
          )}
          {!adoptive && otherParentLayered && (
            // A vampire parent is named with the species they were (#5612).
            <Select
              value={
                draft.second_parent_base_species !== null &&
                draft.second_parent_base_species !== undefined
                  ? String(draft.second_parent_base_species)
                  : ''
              }
              onValueChange={(value) =>
                updateDraft.mutate({
                  draftId: draft.id,
                  data: { second_parent_base_species_id: parseInt(value, 10) },
                })
              }
            >
              <SelectTrigger aria-label="Other parent life before undeath">
                <SelectValue placeholder="Life Before Undeath" />
              </SelectTrigger>
              <SelectContent>
                {(species ?? [])
                  .filter((entry) => !entry.is_layered)
                  .map((entry) => (
                    <SelectItem key={entry.id} value={String(entry.id)}>
                      {entry.name}
                    </SelectItem>
                  ))}
              </SelectContent>
            </Select>
          )}
        </div>
      </div>
    </details>
  );
}

// =============================================================================
// FamilyNamePreview — the particled name, live as the player picks (#3261)
// =============================================================================

// Mirrors the backend join rule: an apostrophe-terminal particle attaches
// unspaced ("Sybel D'Regente"); others join with spaces ("Elia du Vaelmont").
function composeParticledName(
  firstName: string | undefined,
  particle: string,
  familyName: string
): string {
  const surname = joinParticle(particle, familyName);
  return firstName ? `${firstName} ${surname}` : surname;
}

export function FamilyNamePreview({
  firstName,
  family,
}: {
  firstName?: string;
  // Narrowed to what this preview reads: a real Family from the API, or a
  // synthetic stand-in for a not-yet-saved 'named' family path (#3617).
  family?: Pick<Family, 'name' | 'born_particle' | 'taken_in_particle'>;
}) {
  if (!family) return null;
  const fullName = composeParticledName(firstName, family.born_particle, family.name);
  return (
    <Card className="max-w-md" data-testid="family-name-preview">
      <CardContent className="pt-6 text-center">
        {firstName ? (
          <p className="text-lg">
            Your character will be known as <span className="font-bold">{fullName}</span>
          </p>
        ) : (
          <p className="text-lg">
            Members carry the name <span className="font-bold">{fullName}</span>
          </p>
        )}
        {family.taken_in_particle && family.taken_in_particle !== family.born_particle && (
          <p className="mt-1 text-sm text-muted-foreground">
            Those who marry or are adopted into the house wear &ldquo;{family.taken_in_particle}
            &rdquo; instead.
          </p>
        )}
      </CardContent>
    </Card>
  );
}

// =============================================================================
// KinSlotPicker: the open seats of the chosen family (#2062, #5130)
// =============================================================================

interface KinSlotPickerProps {
  draft: CharacterDraft;
  familyId: number;
  heading: string;
}

/** A seat's relation to the head of the house, in the words a card prints. */
const HEAD_RELATION_WORDS: Partial<Record<HeadRelation, string>> = {
  parent: 'Parent',
  child: 'Child',
  sibling: 'Sibling',
  'half-sibling': 'Half-sibling',
  'step-parent': 'Stepparent',
  'step-child': 'Stepchild',
  'foster-parent': 'Foster parent',
  'foster-child': 'Foster child',
  'foster-sibling': 'Foster sibling',
  spouse: 'Spouse',
  'in-law': 'In-law',
  grandparent: 'Grandparent',
  grandchild: 'Grandchild',
  'aunt/uncle': 'Aunt or uncle',
  'niece/nephew': 'Niece or nephew',
  cousin: 'Cousin',
  // Past these the card says kin, never "second cousin once removed".
  kin: 'Kin',
};

/**
 * "Head of house" for the head's own seat, "Child of Aldric" and the like for a
 * relative; '' when the house has no head on record or the seat is no known
 * relation of theirs.
 */
function headRelationLine(relation: HeadRelation | null | undefined, headName: string): string {
  if (relation === 'self') return 'Head of house';
  const word = relation ? HEAD_RELATION_WORDS[relation] : undefined;
  return word && headName ? `${word} of ${headName}` : '';
}

function seatConstraints(item: {
  age_min: number | null;
  age_max: number | null;
  allowed_genders: string[];
}): string {
  const parts: string[] = [];
  if (item.age_min !== null || item.age_max !== null) {
    parts.push(`age ${item.age_min ?? '?'}-${item.age_max ?? '?'}`);
  }
  if (item.allowed_genders.length > 0) {
    parts.push(item.allowed_genders.join('/'));
  }
  return parts.join(', ');
}

const SEAT_CARD = 'rounded-md border p-3 text-left text-sm transition-colors';

function seatCardClass(chosen: boolean): string {
  return cn(SEAT_CARD, chosen ? 'border-primary bg-primary/10' : 'hover:bg-muted/50');
}

/**
 * An established family is joined through a seat staff opened (#5130): a named
 * seat or one of a counted pool of openings. There is no card for joining
 * without one. A second press on the chosen card clears it.
 */
export function KinSlotPicker({ draft, familyId, heading }: KinSlotPickerProps) {
  const updateDraft = useUpdateDraft();
  const { data: openings, isLoading } = useFamilySlots(familyId);

  if (isLoading) {
    return <div className="h-10 animate-pulse rounded bg-muted" />;
  }
  const slots = openings?.slots ?? [];
  const pools = openings?.pools ?? [];
  if (slots.length === 0 && pools.length === 0) {
    return null;
  }
  const headName = openings?.head_name ?? '';

  const selectedSlotId = draft.claimed_kin_slot ?? null;
  const selectedPoolId = draft.claimed_kin_pool ?? null;

  const pick = (slot: KinSlot | null, pool: KinSlotPool | null) => {
    updateDraft.mutate({
      draftId: draft.id,
      data: {
        claimed_kin_slot_id: slot ? slot.id : null,
        claimed_kin_pool_id: pool ? pool.id : null,
      },
    });
  };

  return (
    <div className="space-y-2">
      <Label className="text-sm font-medium text-muted-foreground">
        <HelpWord>{heading}</HelpWord>
      </Label>
      <div className="grid gap-2 sm:grid-cols-2">
        {slots.map((slot) => {
          const chosen = selectedSlotId === slot.id;
          const relation = headRelationLine(slot.head_relation, headName);
          const constraints = seatConstraints(slot);
          return (
            <button
              key={`slot-${slot.id}`}
              type="button"
              aria-pressed={chosen}
              onClick={() => pick(chosen ? null : slot, null)}
              className={seatCardClass(chosen)}
            >
              <span className="block font-medium">
                {slot.name || 'An open seat'}
                {/* A written name is the seat's; only one the player may change is marked. */}
                {slot.name && !slot.name_locked && <span title="This name can be changed">*</span>}
              </span>
              {relation && <span className="block text-xs text-muted-foreground">{relation}</span>}
              {slot.description && (
                <span className="block text-xs text-muted-foreground">{slot.description}</span>
              )}
              {constraints && (
                <span className="mt-1 block text-xs text-muted-foreground">{constraints}</span>
              )}
            </button>
          );
        })}
        {pools.map((pool) => {
          const chosen = selectedPoolId === pool.id;
          const constraints = seatConstraints(pool);
          return (
            <button
              key={`pool-${pool.id}`}
              type="button"
              aria-pressed={chosen}
              onClick={() => pick(null, chosen ? null : pool)}
              className={seatCardClass(chosen)}
            >
              <span className="block font-medium">
                {pool.description || 'An open seat'} ({pool.count_remaining} left)
              </span>
              {pool.parent_names.length > 0 && (
                <span className="block text-xs text-muted-foreground">
                  Child of {pool.parent_names.join(' & ')}
                </span>
              )}
              {constraints && (
                <span className="mt-1 block text-xs text-muted-foreground">{constraints}</span>
              )}
            </button>
          );
        })}
      </div>
    </div>
  );
}

// =============================================================================
// TarotNamingRitual Component
// =============================================================================

interface TarotNamingRitualProps {
  draft: CharacterDraft;
}

export function TarotNamingRitual({ draft }: TarotNamingRitualProps) {
  const updateDraft = useUpdateDraft();
  const { data: cards, isLoading } = useTarotCards();
  const { data: ritualConfig } = useNamingRitualConfig();

  const [selectedCardName, setSelectedCardName] = useState<string | null>(
    draft.draft_data.tarot_card_name ?? null
  );
  const [isReversed, setIsReversed] = useState<boolean>(draft.draft_data.tarot_reversed ?? false);
  // The deck is 78 cards. It stays folded behind "Choose a card" (#5201, owner ruling
  // 2026-11-18), so the draw and the surname are all that stand above the life; fold
  // state is local and never saved.
  const [deckOpen, setDeckOpen] = useState(false);

  // Sync local state when draft data changes externally
  useEffect(() => {
    setSelectedCardName(draft.draft_data.tarot_card_name ?? null);
    setIsReversed(draft.draft_data.tarot_reversed ?? false);
  }, [draft.draft_data.tarot_card_name, draft.draft_data.tarot_reversed]);

  const majorArcana = cards?.filter((c) => c.arcana_type === 'major') ?? [];
  const minorBySuit = {
    swords: cards?.filter((c) => c.suit === 'swords') ?? [],
    cups: cards?.filter((c) => c.suit === 'cups') ?? [],
    wands: cards?.filter((c) => c.suit === 'wands') ?? [],
    coins: cards?.filter((c) => c.suit === 'coins') ?? [],
  };

  const selectedCard = cards?.find((c) => c.name === selectedCardName) ?? null;

  const getSurname = (card: TarotCard, reversed: boolean): string => {
    return reversed ? card.surname_reversed : card.surname_upright;
  };

  const handleSelectCard = (cardName: string, reversed: boolean) => {
    setSelectedCardName(cardName);
    setIsReversed(reversed);
    updateDraft.mutate({
      draftId: draft.id,
      data: {
        draft_data: {
          tarot_card_name: cardName,
          tarot_reversed: reversed,
        },
      },
    });
  };

  const handleToggleReversed = (reversed: boolean) => {
    if (selectedCardName === null) return;
    handleSelectCard(selectedCardName, reversed);
  };

  const handleRandomDraw = () => {
    if (!cards?.length) return;
    const card = cards[Math.floor(Math.random() * cards.length)];
    const reversed = Math.random() < 0.5;
    handleSelectCard(card.name, reversed);
  };

  const firstName = draft.draft_data.first_name;
  const currentSurname = selectedCard ? getSurname(selectedCard, isReversed) : null;

  if (isLoading) {
    return (
      <section className="space-y-4">
        <h3 className="theme-heading text-lg font-semibold">Naming Ritual</h3>
        <div className="h-32 animate-pulse rounded bg-muted" />
      </section>
    );
  }

  const flavor = ritualConfig?.flavor_text;

  return (
    <section className="space-y-6" data-testid="tarot-naming-ritual">
      {/* Section header */}
      <div>
        <h3 className="theme-heading text-lg font-semibold">Naming Ritual</h3>
        {flavor && (
          <p className="mt-1 text-sm italic text-muted-foreground">
            {ritualConfig?.codex_entry_id ? (
              <CodexTerm entryId={ritualConfig.codex_entry_id}>{flavor}</CodexTerm>
            ) : (
              flavor
            )}
          </p>
        )}
      </div>

      {/* Surname preview */}
      <Card className="max-w-md">
        <CardContent className="pt-6">
          {currentSurname ? (
            <div className="text-center">
              {firstName ? (
                <p className="text-lg">
                  Your character will be known as{' '}
                  <span className="font-bold">
                    {firstName} {currentSurname}
                  </span>
                </p>
              ) : (
                <p className="text-lg">
                  Surname: <span className="font-bold">{currentSurname}</span>
                </p>
              )}
              <p className="mt-1 text-sm text-muted-foreground">
                {selectedCard?.name} ({isReversed ? 'Reversed' : 'Upright'})
              </p>
            </div>
          ) : (
            <p className="text-center text-muted-foreground">
              No card drawn. The card sets the surname.
            </p>
          )}
        </CardContent>
      </Card>

      {/* Controls: the draw, the door to the deck, and the orientation toggle */}
      <div className="flex flex-wrap items-center gap-4">
        <Button onClick={handleRandomDraw} variant="outline">
          <Shuffle className="mr-2 h-4 w-4" />
          Draw Random Card
        </Button>
        <Button
          type="button"
          variant="outline"
          aria-expanded={deckOpen}
          aria-controls="tarot-deck"
          onClick={() => setDeckOpen((open) => !open)}
        >
          {deckOpen ? (
            <ChevronDown className="mr-2 h-4 w-4" />
          ) : (
            <ChevronRight className="mr-2 h-4 w-4" />
          )}
          Choose a card
        </Button>

        {selectedCardName !== null && (
          <div className="flex items-center gap-2">
            <Label htmlFor="tarot-orientation" className="text-sm">
              Upright
            </Label>
            <Switch
              id="tarot-orientation"
              checked={isReversed}
              onCheckedChange={handleToggleReversed}
            />
            <Label htmlFor="tarot-orientation" className="text-sm">
              Reversed
            </Label>
          </div>
        )}
      </div>

      {deckOpen && (
        <div id="tarot-deck" className="space-y-6">
          {/* Major Arcana */}
          <div className="space-y-3">
            <h4 className="text-sm font-semibold text-muted-foreground">Major Arcana</h4>
            <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
              {majorArcana.map((card) => (
                <TarotCardItem
                  key={card.id}
                  card={card}
                  isSelected={selectedCardName === card.name}
                  isReversed={selectedCardName === card.name ? isReversed : false}
                  onSelect={() => handleSelectCard(card.name, isReversed)}
                />
              ))}
            </div>
          </div>

          {/* Minor Arcana */}
          <div className="space-y-4">
            <div className="flex items-center justify-between">
              <h4 className="text-sm font-semibold text-muted-foreground">Minor Arcana</h4>
              {selectedCardName !== null && (
                <div className="flex items-center gap-2">
                  <Label htmlFor="tarot-orientation-minor" className="text-xs">
                    Upright
                  </Label>
                  <Switch
                    id="tarot-orientation-minor"
                    checked={isReversed}
                    onCheckedChange={handleToggleReversed}
                  />
                  <Label htmlFor="tarot-orientation-minor" className="text-xs">
                    Reversed
                  </Label>
                </div>
              )}
            </div>
            {(Object.entries(minorBySuit) as [string, TarotCard[]][]).map(([suit, suitCards]) => {
              if (suitCards.length === 0) return null;
              const suitSurname = suitCards[0]
                ? getSurname(suitCards[0], isReversed)
                : suit.charAt(0).toUpperCase() + suit.slice(1);
              return (
                <div key={suit} className="space-y-2">
                  <div className="flex items-center gap-2">
                    <Label className="text-sm font-medium capitalize">{suit}</Label>
                    <span className="text-xs text-muted-foreground">(Surname: {suitSurname})</span>
                  </div>
                  <div className="grid gap-1.5 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5">
                    {suitCards.map((card) => {
                      const showReversed = isReversed && card.description_reversed;
                      const minorDesc = showReversed ? card.description_reversed : card.description;
                      const cardElement = (
                        <Card
                          key={card.id}
                          className={cn(
                            'cursor-pointer px-3 py-2 transition-all',
                            selectedCardName === card.name && 'ring-2 ring-primary',
                            selectedCardName !== card.name && 'hover:ring-1 hover:ring-primary/50'
                          )}
                          onClick={() => handleSelectCard(card.name, isReversed)}
                        >
                          <p className="text-sm font-medium">{card.name}</p>
                        </Card>
                      );

                      if (minorDesc) {
                        return (
                          <HoverCard key={card.id} openDelay={200}>
                            <HoverCardTrigger asChild>{cardElement}</HoverCardTrigger>
                            <HoverCardContent className="w-60">
                              <p className="mb-1 text-xs font-semibold text-muted-foreground">
                                {showReversed ? 'Reversed' : 'Upright'}
                              </p>
                              <p className="text-sm">{minorDesc}</p>
                            </HoverCardContent>
                          </HoverCard>
                        );
                      }

                      return cardElement;
                    })}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}
    </section>
  );
}

// =============================================================================
// TarotCardItem (Major Arcana card display)
// =============================================================================

interface TarotCardItemProps {
  card: TarotCard;
  isSelected: boolean;
  isReversed: boolean;
  onSelect: () => void;
}

export function TarotCardItem({ card, isSelected, isReversed, onSelect }: TarotCardItemProps) {
  const surname = surnameFace(card, isSelected, isReversed);

  const description =
    isSelected && isReversed && card.description_reversed
      ? card.description_reversed
      : card.description;

  return (
    <Card
      className={cn(
        'cursor-pointer transition-all',
        isSelected && 'ring-2 ring-primary',
        !isSelected && 'hover:ring-1 hover:ring-primary/50'
      )}
      onClick={onSelect}
    >
      <CardHeader className="p-3">
        <CardTitle className="text-sm">{card.name}</CardTitle>
        <p className="text-xs font-medium text-primary/80">{surname}</p>
      </CardHeader>
      {description && (
        <CardContent className="px-3 pb-3 pt-0">
          <CardDescription className="line-clamp-2 text-xs">{description}</CardDescription>
        </CardContent>
      )}
    </Card>
  );
}

// =============================================================================
// FamilyCard Component
// =============================================================================

interface FamilyCardProps {
  family: Family;
  isSelected: boolean;
  onSelect: () => void;
}

/** How a family is doing, as a bar (#4060): no label, no number; the length is the read. */
function StandingBar({ standing }: { standing: number }) {
  const width = Math.max(0, Math.min(100, standing));
  return (
    <div
      role="meter"
      aria-label="standing"
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={width}
      className="mt-2 h-1 w-full rounded bg-muted"
    >
      <div className="h-1 rounded bg-primary" style={{ width: `${width}%` }} />
    </div>
  );
}

export function FamilyCard({ family, isSelected, onSelect }: FamilyCardProps) {
  return (
    <Card
      className={cn(
        'cursor-pointer transition-all',
        isSelected && 'ring-2 ring-primary',
        !isSelected && 'hover:ring-1 hover:ring-primary/50'
      )}
      onClick={onSelect}
    >
      <CardHeader className="p-3">
        <CardTitle className="text-sm">{family.name}</CardTitle>
        {family.standing !== null && family.standing !== undefined && (
          <StandingBar standing={family.standing} />
        )}
      </CardHeader>
      <CardContent className="space-y-2 px-3 pb-3 pt-0">
        {family.description && (
          <CardDescription className="text-xs">{family.description}</CardDescription>
        )}
        {/* The card carries a line of introduction; the family's own page holds the
            rest (#5106). It opens beside character creation so the draft stays put,
            and the click is the link's, not the card's pick. */}
        <a
          className="inline-flex items-center gap-1 text-xs text-primary underline-offset-2 hover:underline"
          href={urls.family(family.id)}
          target="_blank"
          rel="noreferrer"
          onClick={(event) => event.stopPropagation()}
        >
          {family.kind.styles_as_house ? 'House page' : 'Family page'}
          <ExternalLink className="h-3 w-3" aria-hidden="true" />
        </a>
      </CardContent>
    </Card>
  );
}

/** A named parent's fate (#4870): alive, dead or missing, saved as it is picked. */
function ParentFateRow({
  label,
  value,
  onChange,
}: {
  label: string;
  value: ParentFate;
  onChange: (fate: ParentFate) => void;
}) {
  return (
    <Select value={value} onValueChange={(fate) => onChange(fate as ParentFate)}>
      <SelectTrigger aria-label={label}>
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        {PARENT_FATES.map((fate) => (
          <SelectItem key={fate.value} value={fate.value}>
            {fate.label}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}
