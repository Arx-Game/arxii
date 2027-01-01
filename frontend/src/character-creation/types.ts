/**
 * Character Creation types
 */

/**
 * A stage's save of what the player has typed, registered with the page (#5369).
 * The page runs it before the stage changes, and quietly whenever a field on the
 * stage is left, so a reload keeps what was typed. A quiet save that fails answers
 * false and asks the player nothing; the save before leaving still asks.
 */
export type BeforeLeave = (options?: { quiet?: boolean }) => Promise<boolean>;

// Single definition lives with the shared guided-flow component; both CG and
// the character sheet mount (Task 6) import it from here.
export type { GlimpseTagOption } from '@/magic/components/glimpse/glimpseTypes';
import type { GlimpseMemory } from '@/magic/components/glimpse/glimpseTypes';
import type { QuirkKind } from '@/quirks/types';
export type { GlimpseMemory };

// Single definition lives in the magic module (#2898) — every technique
// surface imports the same shape rather than re-declaring it.
import type { TechniqueEffectSummary, TechniquePriceComponent } from '@/magic/types';
export type { TechniqueEffectSummary } from '@/magic/types';

// Reused for FamilyTemplate below: the house-claim template shape
// (charter_questions/features) already generated from the backend schema,
// extended rather than duplicated (#3648).
import type { components } from '@/generated/api';
import type { DraftDistinctionEntry } from '@/types/distinctions';
import type {
  CharacterSheetOwnSecret,
  CharacterSheetPayload,
  CharacterSheetStaffEdit,
} from '@/character_sheets/api';
import type { CharacterXpLedger } from '@/progression/types';

export interface StartingArea {
  id: number;
  name: string;
  description: string;
  crest_image: string | null;
  realm_theme: string;
  /** The realm page's route key and name (#3725); null when the area has no realm. */
  realm_slug: string | null;
  realm_name: string | null;
  /** The name staff wrote on the realm, shown beside the area (#4078); blank when none. */
  realm_formal_name: string | null;
  /**
   * The Almanach realm id the area's ladder lives under (#3983 Plan B),
   * once Task 3 adds it to the API — optional so a draft fetched before
   * that lands still typechecks. The Definer Almanach's realm switcher
   * falls back to the first realm `useRealms()` returns when this is
   * absent, per Task 4's controller-verified decision.
   */
  realm_id?: number | null;
  /** Species a character from here may be, a subspecies as its parent (#6210); null on a
   *  draft's own area, which does not carry the list. */
  species?: { name: string; beginnings: string[] }[] | null;
}

/** The world fact behind a heritage's CG age ceiling (#3663). */
export interface BeginningsHeritage {
  name: string;
  /** IC year the first of this heritage were born; null when the heritage has no anchor. */
  first_appeared_ic_year: number | null;
}

export interface Beginnings {
  id: number;
  name: string;
  description: string;
  /** The frame every character who starts here shares, read at the pick (#4395). */
  frame: string;
  /** The station this beginning starts a character at, in a few words (#4395). */
  station: string;
  /** A struck stage is absent from the life grids for this beginning (#4395). */
  strikes_childhood: boolean;
  strikes_youth: boolean;
  strikes_adulthood: boolean;
  /** What the life page shows in place of the stage rows when every stage is struck
   * (#4830, the Sleeper's); blank on a beginning that keeps its stages. */
  struck_stages_text: string;
  /** A character of this beginning has no memory of their Glimpse (#5292, the
   * Sleeper's): the Gift stage asks nothing about it. */
  no_glimpse_memory: boolean;
  art_image: string | null;
  allowed_species_ids: number[];
  /** Life Before Undeath choices for a layered species on this beginning (#5612). */
  allowed_base_species_ids: number[];
  grants_species_languages: boolean;
  cg_point_cost: number;
  codex_entry_ids: number[];
  heritage: BeginningsHeritage | null;
  /** No content behind this choice yet (#5197): listed and selectable, marked on the page. */
  not_yet_implemented: boolean;
}

/**
 * A holder's opinion about another subject, surfaced during CG picks (#3281).
 * From GET /api/character-creation/beginnings/{id}/perspectives/ and
 * GET /api/character-creation/traditions/{id}/perspectives/.
 */
export interface PerspectiveEntry {
  entry_id: number;
  name: string;
  summary: string;
  lore_content: string;
  subject_name: string;
}

export interface Species {
  id: number;
  name: string;
  description: string;
  parent?: number | null;
  parent_name?: string | null;
  stat_bonuses: Record<string, number>;
  codex_entry_id: number | null;
  eternal_youth: boolean;
  /** Sits on top of another species, the Life Before Undeath (Vampire, Dhampir; #5612). */
  is_layered: boolean;
  /** Layered and born into (Dhampir): the base comes from the vampire parent, never asked. */
  base_from_parent: boolean;
}

export interface CGPointBudget {
  id: number;
  name: string;
  starting_points: number;
  xp_conversion_rate: number;
  is_active: boolean;
}

export interface CGPointsBreakdown {
  starting_budget: number;
  spent: number;
  remaining: number;
  xp_conversion_rate: number;
  breakdown: Array<{
    category: string;
    item: string;
    cost: number;
  }>;
}

/** Facts a character inherits from their family's Family Template (#3648). */
export interface InheritedFacts {
  facets: { definition: string; option: string; description: string }[];
  features: { name: string; slug: string; description: string }[];
  liege_name: string;
}

export interface Family {
  id: number;
  name: string;
  // #3617: authored kind row (was a 'commoner' | 'noble' | 'crime' code).
  kind: { id: number; name: string; styles_as_house: boolean };
  influence: number;
  /** How the family is doing, 0-100 (50 neutral), read from its books: its domains'
   * prosperity, else its businesses' standing; null when it holds nothing (#4060). */
  standing: number | null;
  description: string;
  origin_realm?: number;
  // #3261 — resolved nobiliary particles ('' when the family has none).
  born_particle: string;
  taken_in_particle: string;
  /** Aspects/features/liege inherited from the family's Family Template (#3648). */
  inherited: InheritedFacts;
  /** A new character can still be seated here: an open seat or a counted opening
   * (#5130). A family without one is not offered in character creation. */
  has_open_seat: boolean;
  /** How many characters can still be seated here: open seats plus the places left in
   * its pools, less what other applications hold (#6163). */
  available_characters: number;
  /** The long text of the house rooted in this family; '' for none or a placeholder. */
  house_description: string;
}

/**
 * A Family Template the name path builds from (#3648): the same shape a
 * house-claim template uses (charter_questions, features), extended with
 * the fields the Upbringing name path needs rather than duplicated.
 */
export type FamilyTemplate = components['schemas']['HouseTemplateOption'] & {
  kind_name: string;
  org_type: number;
  served_house_choices: { id: number; name: string }[];
  /** A crew template (#4061): the family the player names claims one of `crew_slots`, an
   * authored corner under a gang, and swears to that gang; no liege choice is offered. */
  founds_a_crew: boolean;
  crew_slots: CrewSlot[];
};

// Open app-in positions for a family (#2062 slot mountain).
/** An open corner under a gang a new crew may claim (#4061). */
export interface CrewSlot {
  id: number;
  name: string;
  gang: string;
  rooms: string[];
}

/**
 * What a seat is to the head of the house (#5130): the kinship walk's label, or
 * 'kin' where the two are related and the walk has no closer word.
 */
export type HeadRelation =
  | 'kin'
  | 'self'
  | 'parent'
  | 'child'
  | 'sibling'
  | 'half-sibling'
  | 'step-parent'
  | 'step-child'
  | 'foster-parent'
  | 'foster-child'
  | 'foster-sibling'
  | 'spouse'
  | 'in-law'
  | 'grandparent'
  | 'grandchild'
  | 'aunt/uncle'
  | 'niece/nephew'
  | 'cousin'
  | 'past-incarnation'
  | 'later-incarnation';

export interface KinSlot {
  id: number;
  name: string;
  name_locked: boolean;
  description: string;
  age_min: number | null;
  age_max: number | null;
  allowed_genders: string[];
  family: number;
  /** Null when the house has no head on record, or the seat is no known relation
   * of theirs. Only the seats endpoint sends it; a Vacancy's seat has none. */
  head_relation?: HeadRelation | null;
}

export interface KinSlotPool {
  id: number;
  family: number;
  description: string;
  count_remaining: number;
  age_min: number | null;
  age_max: number | null;
  allowed_genders: string[];
  parent_names: string[];
}

export interface FamilySlots {
  /** The head of the house as the family's own page names them; '' when none. */
  head_name: string;
  slots: KinSlot[];
  pools: KinSlotPool[];
}

/** An opening on a staff family, priced for this draft (#3648). */
export interface Vacancy {
  id: number;
  name: string;
  description: string;
  basis: 'kin' | 'retainer';
  importance: number;
  presumed_importance: number;
  cost: number;
  rank_name: string;
  count_remaining: number | null;
  organization: {
    id: number;
    name: string;
    family: { id: number; name: string; influence: number } | null;
  };
  kin_pool: KinSlotPool | null;
  kin_node: KinSlot | null;
}

// =============================================================================
// Tarot Card Types
// =============================================================================

export interface TarotCard {
  id: number;
  name: string;
  arcana_type: 'major' | 'minor';
  suit: 'swords' | 'cups' | 'wands' | 'coins' | null;
  rank: number;
  latin_name: string;
  description: string;
  description_reversed: string;
  surname_upright: string;
  surname_reversed: string;
}

export interface NamingRitualConfig {
  flavor_text: string;
  codex_entry_id: number | null;
}

export type Gender = 'male' | 'female' | 'nonbinary' | 'other';

export interface GenderOption {
  id: number;
  key: string;
  display_name: string;
}

/**
 * Skill specialization definition.
 */
export interface Specialization {
  id: number;
  name: string;
  description: string;
  tooltip: string;
  display_order: number;
  is_active: boolean;
  parent_skill_id: number;
  parent_skill_name: string;
}

/**
 * Skill definition with specializations.
 */
export interface Skill {
  id: number;
  name: string;
  category: string;
  category_display: string;
  description: string;
  tooltip: string;
  display_order: number;
  is_active: boolean;
  specializations: Specialization[];
}

/**
 * Lighter skill definition without specializations (for list views).
 */
export interface SkillListItem {
  id: number;
  name: string;
  category: string;
  category_display: string;
  tooltip: string;
  display_order: number;
  is_active: boolean;
}

/**
 * Skill point budget configuration for CG.
 */
export interface SkillPointBudget {
  id: number;
  path_points: number;
  free_points: number;
  total_points: number;
  points_per_tier: number;
  specialization_unlock_threshold: number;
  max_skill_value: number;
  max_specialization_value: number;
}

/**
 * Path skill suggestion for CG.
 * Suggested skill allocations that players can freely redistribute.
 */
export interface PathSkillSuggestion {
  id: number;
  path_id: number;
  path_name: string;
  skill_id: number;
  skill_name: string;
  skill_category: string;
  suggested_value: number;
  display_order: number;
}

/**
 * Character path definition.
 * Paths are the narrative-focused class system for Arx.
 */
export interface Path {
  id: number;
  name: string;
  description: string;
  stage: number; // 1=Prospect, 2=Potential, 3=Puissant, etc.
  minimum_level: number;
  icon_url: string | null;
  icon_name: string; // Lucide icon name (e.g., 'swords', 'eye')
  aspects: string[]; // Aspect names only (weights are staff-only)
  /**
   * The stats a character on this Path rolls for a magic check, in name order (#5394):
   * one for a starting Path, none until staff set it.
   */
  stats: PathTraitRef[];
  /** The Path's magic skill, which a new character starts with at 10; null when it names none. */
  skill: PathTraitRef | null;
  codex_entry_ids: number[];
  /** No content behind this choice yet (#5197): listed and selectable, marked on the page. */
  not_yet_implemented: boolean;
  skill_suggestions?: PathSkillSuggestion[];
}

/** A stat or a skill named on a Path card. */
export interface PathTraitRef {
  id: number;
  name: string;
}

export interface Pronouns {
  subject: string;
  object: string;
  possessive: string;
}

export const DEFAULT_PRONOUNS: Record<Gender, Pronouns> = {
  male: { subject: 'he', object: 'him', possessive: 'his' },
  female: { subject: 'she', object: 'her', possessive: 'hers' },
  nonbinary: { subject: 'they', object: 'them', possessive: 'theirs' },
  other: { subject: 'they', object: 'them', possessive: 'theirs' },
};

export interface HeightBand {
  id: number;
  name: string;
  display_name: string;
  min_inches: number;
  max_inches: number;
  is_cg_selectable: boolean;
  /** Staff-authored copy shown on this band's option (#3675 Task 15 fix round 1),
   * e.g. what opens a band players cannot normally take. Empty when unauthored. */
  cg_hint: string;
}

export interface Build {
  id: number;
  name: string;
  display_name: string;
  is_cg_selectable: boolean;
}

export interface FormTraitOption {
  id: number;
  name: string;
  display_name: string;
  sort_order: number;
  /**
   * The colour drawn for a colour option, as `#rrggbb` (#5241). Blank for an option
   * that is not a colour or has no single colour; the page draws that one striped.
   */
  color_hex: string;
  /** The five shades the Customize panel offers (#5611); none without a single color. */
  shades?: ShadeSwatch[];
  /** The option that stands for a color the species does not normally have. */
  uncanny?: boolean;
}

/** One of a color's five shades. A blank `shade` is the color as it is. */
export interface ShadeSwatch {
  shade: string;
  /** The shade's name on its button: "Pale", "Neutral (unshaded)". */
  label: string;
  color_hex: string;
}

/** A place a second color may sit, with the label of each color's row (#5611). */
export interface ColorPatternOption {
  value: string;
  label: string;
  base_place: string;
  second_place: string;
}

/**
 * One color of a draft's coloring as the server names it (#5611). `custom` says the
 * color came off the wheel; `shades` are the five the panel offers next.
 */
export interface ShownColor {
  option: number;
  name: string;
  shade: string;
  color_hex: string;
  description: string;
  uncanny: boolean;
  custom: boolean;
  words: string;
  shades: ShadeSwatch[];
}

/**
 * How a draft customizes one color feature (#5611): the exact shade, the pattern and
 * the second color. `trait_name` is the key `draft_data.form_traits` uses, and
 * `base_color.option` is the pick the save left there. `words` is the whole feature
 * as the sheet will read it.
 */
export interface DraftColoring {
  id: number;
  trait: number;
  trait_name: string;
  pattern: string;
  base_color: ShownColor;
  second_color: ShownColor | null;
  words: string;
}

/**
 * One striking feature on a draft (#5283): a quality on a form trait or on one of the
 * draft's markings. `trait_name` is the key `draft_data.form_traits` uses; it is blank
 * for a row on a marking.
 */
export interface DraftStrikingFeature {
  id: number;
  trait: number | null;
  trait_name: string;
  marking: number | null;
  quality: string;
}

/** A quality a striking feature can have: its stored value and the word on the page. */
export interface StrikingQualityOption {
  value: string;
  label: string;
}

export interface FormTrait {
  id: number;
  name: string;
  display_name: string;
  trait_type: 'color' | 'style' | 'feature';
  /** Drawn as an eye, with a pupil (#5611). */
  eye?: boolean;
  /** The gray text the description box of an Uncanny color shows while it is empty. */
  describe_hint?: string;
  /** The most characters a color's description takes. */
  describe_max_length?: number;
  /** The name of the choice of no pattern, and the patterns this draft may take. */
  plain_pattern?: string;
  patterns?: ColorPatternOption[];
}

export interface FormTraitWithOptions {
  trait: FormTrait;
  is_required: boolean;
  options: FormTraitOption[];
}

/** Cross-line options unlocked by a cross-species parent (#2815). */
export interface InheritedTraitGroup {
  trait: FormTrait;
  options: FormTraitOption[];
  source: string;
}

export interface FormOptionsResponse {
  traits: FormTraitWithOptions[];
  inherited: InheritedTraitGroup[];
}

export enum Stage {
  ORIGIN = 1,
  HERITAGE = 2,
  LINEAGE = 3,
  PATH = 5,
  GIFT = 6,
  ATTRIBUTES = 7,
  APPEARANCE = 8,
  IDENTITY = 9,
  FINAL_TOUCHES = 10,
  REVIEW = 11,
}

export const STAGE_LABELS: Record<Stage, string> = {
  [Stage.ORIGIN]: 'Origin',
  [Stage.HERITAGE]: 'Heritage',
  [Stage.LINEAGE]: 'Lineage',
  [Stage.PATH]: 'Path',
  [Stage.GIFT]: 'Gift',
  [Stage.ATTRIBUTES]: 'Attributes & Skills',
  [Stage.APPEARANCE]: 'Appearance',
  [Stage.IDENTITY]: 'Identity',
  [Stage.FINAL_TOUCHES]: 'Final Touches',
  [Stage.REVIEW]: 'Review',
};

/** Reference shape from /api/worship/beings/ — never carries pools/avatars (#2355). */
export interface WorshippedBeingRef {
  id: number;
  name: string;
  tradition_name: string;
}

export interface CharacterDraft {
  id: number;
  current_stage: Stage;
  selected_area: StartingArea | null;
  selected_beginnings: Beginnings | null;
  selected_species: Species | null;
  /** The Life Before Undeath the draft carries (#5612): picked for a vampire, read from
   * the vampire parent for a dhampir. Null for a species that is not layered. */
  selected_base_species: Species | null;
  selected_gender: { id: number; key: string; display_name: string } | null;
  age: number | null;
  birthday_month: number | null;
  birthday_day: number | null;
  family: Family | null;
  /** The Upbringing chosen for the Lineage stage and the family path it took (#3617). */
  selected_origin_template: OriginTemplate | null;
  family_path: FamilyPath | '';
  claimed_kin_slot: number | null;
  claimed_kin_pool: number | null;
  /** The Vacancy chosen on the name path, when the Upbringing offers one (#3648). */
  selected_vacancy: number | null;
  /** The land picked in the house builder, held for this application until it ends (#6162). */
  claimed_title: number | null;
  /** The house the chosen Vacancy's holder serves, when the vacancy allows a choice (#3648). */
  served_house: number | null;
  defer_parents: boolean;
  /** Species id of the invented non-dominant parent when cross-species (#2815). */
  second_parent_species: number | null;
  /** A vampire other parent's Life Before Undeath (#5612). */
  second_parent_base_species: number | null;
  height_band: HeightBand | null;
  /** The bands this draft may pick: the selectable ones plus any a taller height band
   *  card opens (#5315). */
  height_bands: HeightBand[];
  height_inches: number | null;
  build: Build | null;
  selected_path: Path | null;
  selected_tradition: Tradition | null;
  /** The combat style chosen in the Gift stage, one the Tradition teaches (#4921). */
  selected_combat_style: number | null;
  public_worship: WorshippedBeingRef | null;
  secret_worship: WorshippedBeingRef | null;
  cg_points_spent: number;
  cg_points_remaining: number;
  /**
   * Striking features (#5283): the draft's rows, oldest first, and the qualities a
   * feature can have here (one whose modifier target is missing is left out). The first
   * row costs no CG points and each one after it costs one; `cg_points_spent` has that
   * in it.
   */
  striking_features: DraftStrikingFeature[];
  striking_qualities: StrikingQualityOption[];
  /** The color features the Customize panel has changed (#5611), one row each. */
  colorings: DraftColoring[];
  stat_bonuses: Record<string, number>;
  draft_data: DraftData;
  stage_completion: Record<Stage, boolean>;
  stage_errors: Partial<Record<Stage, string[]>>;
  /** The surname so far (#5199): the claimed family's name, the new family's, or the one
   *  the drawn tarot card gives; '' until there is one. Worked out by the server. */
  surname: string;
  /** The stages this draft has been opened on (#5199); the stage list shows a to-do for
   *  these only. Kept by the server, written when `current_stage` changes. */
  visited_stages: Stage[];
  /** The stages that ask nothing (#5199); the stage list reads "optional" for them. */
  optional_stages: Stage[];
  has_existing_characters: boolean;
  stats_points_remaining: number;
  stats_budget: number;
  /** The total of goal points and the most one goal may hold, after the draft's cards
   *  (#5381). The Goals section counts against these, never a number of its own. */
  goal_points: { total: number; limit: number };
  /** Gift-stage technique pick budget (base 1 + distinction bonus, #2426). */
  starting_technique_picks: number;
  /** The points the Gift stage's resonance step spreads (DriftConfig.creation_points, #5123). */
  resonance_creation_points: number;
  /** The Magic-skill training pool, its fit bonuses and the allocation against it (#4659). */
  magic_training: MagicTraining;
  /**
   * The age range CG accepts for this draft; the server composes every cap (#3663). The
   * minimum rises with the career points spent on Lineage (#5202).
   */
  age_min: number;
  age_max: number;
  /** The career points the chosen age holds but the career picks do not spend (#5202). */
  career_points_unspent: number;
  /** The game calendar's month names in order, January's first (#4185). */
  ic_month_names: string[];
  /** Distinctions the draft's visible, picked Upbringing answers grant (#3660). */
  bundled_distinctions: BundledDistinction[];
  /**
   * OWN_FAMILY/SERVED_HOUSE GROUP questions' resolved org, keyed by slot id as a
   * string, or `null` when that source has nothing to resolve to yet (#3660 ruling
   * L). The frontend cannot derive these itself (no house org id for a claimed
   * family, no served-house lookup without the offering Family Template), so the
   * server hands back what it resolved.
   */
  derived_anchors: Record<string, DerivedAnchor | null>;
  /** Who the draft may name as its enemy (#3621): Lineage groups and persons, Beginning offers. */
  enemy_offers: EnemyOffer[];
  /** Both price scales, reach or power tier -> degree -> CG points awarded (#3621). */
  enemy_price_tables: Record<'group' | 'person', Record<string, Record<string, number>>>;
  /** Degree value -> the Distinction that degree grants (#3621), so the row can say so. */
  enemy_degree_grants: Record<string, string>;
  /** The authored reason list (#3709); the leaf filters it by the enemy's kind. */
  enemy_reasons: EnemyReason[];
  /** Which Introductions this draft is offered; the First Journal needs an Arx start (#3621). */
  introductions_offered: { first_journal: boolean };
  /**
   * The optional questions the held cards ask at Final Touches (#4846), `FinalTouchesPrompt`
   * values in enum order; empty when no held card asks one. The leaf hides the chapter when
   * this and its `final_touches` offers are both empty.
   */
  final_touches_prompts: FinalTouchesPrompt[];
  /** The justice list the `crime` prompt picks from (#4846). */
  crime_kinds: CrimeKind[];
  /**
   * The held cards behind the Final Touches prompts (#4852), one entry per card and prompt,
   * enum order then card name; `detail` names the Path's stronger Aspect for `path_aspect`.
   */
  final_touches_cards: FinalTouchesCard[];
  /**
   * The realm's organizations that admit player characters, for the `organization` prompt
   * (#4852); empty unless a held card asks it.
   */
  organization_choices: OrganizationChoice[];
}

/**
 * The optional question a card asks at Final Touches (#4846); `crime` is Jailbird's. A grant
 * sidecar raises its own (#4852): `prestige_story` (a prestige grant), `organization` (an
 * organization grant with no fixed organization), `path_aspect` (a path aspect grant; nothing
 * to answer, a line naming the Aspect).
 */
export type FinalTouchesPrompt =
  | 'crime'
  | 'enemy'
  | 'prestige_story'
  | 'organization'
  | 'path_aspect'
  | 'officially_dead'
  | 'alter_ego'
  | 'tie';

/**
 * One ask a held card raises at Final Touches (#4852); `choices` are the organizations an
 * `organization` or `tie` ask picks from (#4856), empty for every other prompt.
 */
export interface FinalTouchesCard {
  distinction_id: number;
  name: string;
  prompt: FinalTouchesPrompt;
  detail: string;
  choices: OrganizationChoice[];
}

/** What a card's organization tie takes (#4856): a seat on the bottom rung, or renown. */
export type TieKind = 'membership' | 'renown';

/** A card's organization tie as the draft stores it (#4856): one of the ask's choices and a kind. */
export interface DraftTie {
  organization_id: number;
  kind: TieKind;
}

/** One organization a card with an open organization grant may seat the character in (#4852). */
export interface OrganizationChoice {
  id: number;
  name: string;
  is_covert: boolean;
}

/** The longest story a prestige card takes; mirrors the backend's `PRESTIGE_STORY_MAX_LENGTH`. */
export const PRESTIGE_STORY_MAX_LENGTH = 500;

/** One crime kind the Final Touches crime prompt picks from (#4846). */
export interface CrimeKind {
  id: number;
  slug: string;
  name: string;
  description: string;
}

/** Jailbird's crime (#4846): a kind from `crime_kinds` and an optional line, saved on the draft. */
export interface DraftCrime {
  kind_id: number;
  line: string;
}

/** The longest line the crime prompt takes; mirrors the backend's `CRIME_LINE_MAX_LENGTH`. */
export const CRIME_LINE_MAX_LENGTH = 500;

export interface Stats {
  // Physical
  strength: number;
  agility: number;
  stamina: number;
  // Social
  charm: number;
  presence: number;
  composure: number;
  // Mental
  intellect: number;
  wits: number;
  stability: number;
  // Meta
  luck: number;
  perception: number;
  willpower: number;
}

/**
 * Stat definition from the backend API.
 */
export interface StatDefinition {
  id: number;
  name: string;
  trait_type: string;
  category: string;
  description: string;
}

// =============================================================================
// Magic System Types
// =============================================================================

/**
 * One standard schooling stance under a `living_masters` tradition (#3675).
 * Embedded on `Tradition.schooling`.
 */
export interface SchoolingLineRow {
  schooling_line_id: number;
  rank: number;
  name: string;
  player_line: string;
  price: number;
  techniques: number;
  /** Magic training points this stance's distinction adds to the pool (#4659). */
  training_points: number;
  grants_distinction_id: number | null;
  /** The distinction the stance grants at its rank, e.g. "Tradition Training" (#4659). */
  grants_distinction_name: string | null;
  offer_id: number | null;
}

/**
 * Magical tradition — how a character learned magic.
 * From /api/character-creation/traditions/?beginning_id=N
 */
export interface Tradition {
  id: number;
  name: string;
  description: string;
  is_active: boolean;
  sort_order: number;
  codex_entry_ids: number[];
  /** Whether this tradition still has living teachers (#3675). */
  state: 'self_taught' | 'teachers_gone' | 'living_masters';
  state_line: string;
  own_wording: string;
  refund: number;
  schooling: SchoolingLineRow[];
  /** The Gifts this Tradition teaches well (its gift grant rows, #4659). */
  favored_gift_names: string[];
  /** The affinities this Tradition teaches well (#4659). */
  favored_affinity_names: string[];
  /** The affinity skills this Tradition's teachers teach: Reflection and the skills staff chose (#5326). */
  taught_skill_names: string[];
  /** No content behind this choice yet (#5197): listed and selectable, marked on the page. */
  not_yet_implemented: boolean;
}

/** One distinction, at one rank, and what it adds to the Magic training pool (#4659). */
export interface MagicTrainingSource {
  name: string;
  rank: number;
  points: number;
  /** True only for a distinction with more than one rank: "Tradition Training, rank 1" vs "Studious". */
  show_rank: boolean;
}

/**
 * A Magic skill the training pool is spent on (#4659). `value` is the pool points spent
 * on it and `base` the rating it starts at before any are spent: 10 for the Path's
 * skill, 0 for the rest (#5394). The rating is `base + value`, up to `max`.
 */
export interface MagicTrainingSkill {
  id: number;
  name: string;
  value: number;
  base: number;
  max: number;
}

/**
 * The draft's Magic-skill training pool (#4659): the distinctions that feed it, the
 * Tradition's fit bonuses, the total, what must be spent, and the allocation.
 */
export interface MagicTraining {
  base_sources: MagicTrainingSource[];
  gift_bonus: number;
  affinity_bonus: number;
  /** What a Gift or affinity the Tradition favors is worth, as staff set it (#6195). */
  gift_match_points: number;
  affinity_match_points: number;
  favored_gift_name: string | null;
  favored_affinity_name: string | null;
  total: number;
  required_spend: number;
  /** How far one press moves a Magic skill: the active budget's points per tier. */
  step: number;
  allocated: number;
  skills: MagicTrainingSkill[];
}

// =============================================================================
// CG Gift/Technique Option Types (GiftStage funnel, #2426 Task 10)
// =============================================================================

/**
 * Gift row for the CG gift-options list.
 * From GET /api/character-creation/gifts/?draft_id=<id>
 */
export interface CGGiftOption {
  id: number;
  name: string;
  description: string;
  kind: string;
  codex_entry_id: number | null;
  /** The draft's Tradition teaches this Gift well (a gift grant row, #4659). */
  favored: boolean;
}

/** One weapon or armor kind a combat style fights with, by its gear label (#4921). */
export interface CGStyleGearKind {
  value: string;
  label: string;
}

/**
 * A combat style the draft's Tradition teaches, for the Gift stage's style step (#4921).
 * From GET /api/character-creation/combat-styles/?draft_id=<id>. How it attacks and
 * defends; never its vows.
 */
export interface CGCombatStyleOption {
  id: number;
  name: string;
  description: string;
  defense_style: string;
  defense_style_display: string;
  /** How much of the character's armor counts, in tenths (10 is all of it). */
  armor_share_tenths: number;
  hit_stat_name: string | null;
  weapon_kinds: CGStyleGearKind[];
  armor_kinds: CGStyleGearKind[];
}

/**
 * Technique row for the CG technique-options list (pool ∪ tradition grant ∪ species gift).
 * From GET /api/character-creation/technique-options/?draft_id=<id>&gift_id=<id>
 */
export interface CGTechniqueOption {
  id: number;
  name: string;
  description: string;
  category: 'attack' | 'defense' | 'buff' | 'debuff' | 'utility';
  codex_entry_id: number | null;
  is_tradition_technique: boolean;
  is_species_technique: boolean;
  /**
   * The shared effect block (#2898) — cost, reach, targeting, hostility, and
   * the plain-words summary line. CG is where a technique pick is least
   * reversible, so this is the surface that most needs it.
   */
  effect_summary: TechniqueEffectSummary;
}

/**
 * One chosen technique's "make it yours" pick (#4099): a name/description, a
 * perk on the technique's thread (#4458), an early specialized form, and a
 * price, each stored by id (or null to clear). Saved at `DraftData.technique_personalizations`,
 * keyed by the technique's id as a string.
 */
export interface TechniquePersonalizationPick {
  custom_name?: string;
  custom_description?: string;
  perk_id?: number | null;
  early_form_id?: number | null;
  price_id?: number | null;
}

/**
 * One perk, form or price a "make it yours" pick can take (#4099). All
 * text (`name`, `gloss`, a component's name, `inflicts`) is staff-authored.
 * `consumes` / `inflicts` are a price's real cost: empty / null for a perk
 * or a form.
 * From GET /api/character-creation/drafts/<id>/personalization-options/
 */
export interface PersonalizationOption {
  id: number;
  name: string;
  gloss: string;
  intensity_delta: number;
  control_delta: number;
  power_bonus: number;
  level: number;
  cost: number;
  consumes: TechniquePriceComponent[];
  inflicts: string | null;
}

/**
 * Everything the "make it yours" panel can offer for one chosen technique
 * (#4099). `needs_resonance` is true before the Gift Resonance step runs —
 * perks and forms are resonance-gated, so both arrive empty until then.
 * From GET /api/character-creation/drafts/<id>/personalization-options/
 */
export interface TechniquePersonalizationOptions {
  technique_id: number;
  technique_name: string;
  needs_resonance: boolean;
  flourishes: PersonalizationOption[];
  forms: PersonalizationOption[];
  prices: PersonalizationOption[];
}

// =============================================================================
// NEW Magic System Types (Build-Your-Own)
// =============================================================================

/**
 * Technique style — how a practitioner works magic. A property of the caster's
 * Path (#2700), not of the technique.
 * From /api/magic/styles/
 */
export interface TechniqueStyle {
  id: number;
  name: string;
  description: string;
}

/**
 * Effect type (what the technique does).
 * From /api/magic/effect-types/
 */
export interface EffectType {
  id: number;
  name: string;
  description: string;
  base_power: number | null;
  base_anima_cost: number;
  has_power_scaling: boolean;
}

/**
 * Restriction that grants power bonuses.
 * From /api/magic/restrictions/
 */
export interface Restriction {
  id: number;
  name: string;
  description: string;
  power_bonus: number;
  allowed_effect_type_ids: number[];
}

/**
 * Facet - flat imagery/symbolism vocabulary for motifs (flattened #3776 Task 1;
 * the prior Category>Subcategory>Specific hierarchy, and the `tree` endpoint
 * with it, are gone).
 * From /api/magic/facets/
 */
export interface Facet {
  id: number;
  name: string;
  description: string;
}

/** A facet the create endpoint answered with, and whether it already existed (#4197). */
export interface FacetMatch extends Facet {
  matched: boolean;
}

/**
 * A built technique within a gift.
 */
export interface Technique {
  id: number;
  name: string;
  gift: number;
  effect_type: number;
  restriction_ids: number[];
  level: number;
  intensity: number;
  control: number;
  anima_cost: number;
  description: string;
  tier: number;
}

/**
 * NEW Gift type for build-your-own system.
 * Replaces the old Gift that had powers and level_requirement.
 */
export interface GiftDetail {
  id: number;
  name: string;
  affinity_breakdown: Record<string, number>;
  description: string;
  resonances: Resonance[];
  resonance_ids: number[];
  techniques: Technique[];
  technique_count: number;
}

/**
 * Lightweight gift for list views.
 */
export interface GiftListItemNew {
  id: number;
  name: string;
  affinity_breakdown: Record<string, number>;
  description: string;
  technique_count: number;
}

// =============================================================================
// Affinities & Resonances (/api/magic/affinities/, /api/magic/resonances/)
// =============================================================================

/** An Affinity row from /api/magic/affinities/ (AffinitySerializer). */
export interface Affinity {
  id: number;
  name: string;
  description: string;
}

/** One resonance and the creation points spread onto it (#5123). */
export interface ResonanceWeightPick {
  resonance_id: number;
  weight: number;
}

/** A Resonance row from /api/magic/resonances/ (ResonanceSerializer). */
export interface Resonance {
  id: number;
  name: string;
  affinity: number;
  affinity_name: string;
  description: string;
  codex_entry_id: number | null;
  /** The resonance's colour as `#RRGGBB`: the swatch on its card and the aura it makes. */
  color_hex: string;
}

/**
 * Projected resonance total from draft distinctions.
 * From /api/character-creation/drafts/{id}/projected-resonances/
 */
export interface ProjectedResonance {
  resonance_id: number;
  resonance_name: string;
  total: number;
  sources: Array<{
    distinction_name: string;
    value: number;
  }>;
}

export interface Gift {
  id: number;
  name: string;
  slug: string;
  affinity: number;
  affinity_name: string;
  description: string;
  level_requirement: number;
  resonances: Resonance[];
  powers: Power[];
}

/** One row of GET /api/magic/gifts/ (GiftListSerializer), read from the schema (#4669). */
export type GiftListItem = components['schemas']['GiftList'];

export interface Power {
  id: number;
  name: string;
  slug: string;
  gift: number;
  affinity: number;
  affinity_name: string;
  base_intensity: number;
  base_control: number;
  anima_cost: number;
  level_requirement: number;
  description: string;
  resonances: Resonance[];
}

/** Whether a like, a struggle or a goal is its player's alone or public (#5381). */
export type EntryVisibility = 'private' | 'public';
/** The two kinds of public entry (#5381): a rumor another character has to learn, or
 * well known and printed on the sheet. */
export type PublicReach = 'rumor' | 'well_known';

/**
 * Who can see a like, a struggle or a goal (#5381), the four keys the server stores on
 * each draft entry (`world.secrets.entry_visibility.EntryVisibilityKeys`). A private
 * entry has no reach and no level; `is_shareable` belongs to a private entry alone; a
 * rumor names one of the four secret levels (1 to 4) and anything else has null.
 */
export interface DraftEntryVisibility {
  visibility: EntryVisibility;
  is_shareable: boolean;
  public_reach: PublicReach | '';
  secret_level: number | null;
}

/**
 * One goal a draft holds (#5381); every one becomes an active goal at approval, numbered
 * in list order. A goal saved before the visibility keys existed has none of them and
 * reads as private.
 */
export interface DraftGoal extends Partial<DraftEntryVisibility> {
  title: string;
  /** The goal at length, in the player's words. */
  description: string;
  /** At least 1 and at most `goal_points.limit`; together at most `goal_points.total`. */
  points: number;
}

/** Mirrors `QUIRK_NAME_MAX_LENGTH` on the server. */
export const QUIRK_NAME_MAX_LENGTH = 200;

/** One like or struggle a draft holds (#5381), under `draft_data.quirks`: a name, a
 * description of any length and who can see it. It has no point value. */
export interface DraftQuirk extends DraftEntryVisibility {
  kind: QuirkKind;
  name: string;
  description: string;
}

/** The draft's enemy pick (#3621): a person or a group, at a degree. */
export interface DraftEnemy {
  kind: 'person' | 'group';
  organization_id: number | null;
  /** The person's name, or a free-written group's name; blank for an offered group. */
  name: string;
  /** A person's power on the ladder; blank for a group. */
  power_tier: string;
  degree: string;
  why: string;
  public_line: string;
  /** The authored reason picked (#3709), or null for none. */
  reason_id: number | null;
}

/** The Introductions' answers (#3621): three per journal, one rumor per line for the Whispers. */
export interface DraftIntroductions {
  first_journal: string[];
  application: string[];
  whispers: string;
}

/**
 * Officially dead (#4396): the face the world meets instead of the character's own. A
 * face name and the guise texts; a blank face name means the option was not taken. The
 * server refuses a face that carries any other key.
 */
export interface DraftOfficiallyDead {
  face_name: string;
  concept: string;
  quote: string;
  background: string;
}

/** One person or group the draft may name as its enemy (#3621, `enemy_offers`). */
export interface EnemyOffer {
  kind: 'person' | 'group';
  organization_id: number | null;
  name: string;
  reach: string;
  power_tier: string;
  why: string;
  source: 'lineage' | 'beginning';
  /** The reason a Beginning's offer arrives with already set (#3709), or null. */
  reason_id: number | null;
}

export interface DraftData {
  /**
   * The draft's distinctions as the server holds them (#5141), each with the price it was
   * charged. `cg_points_spent` in the same response was added up from this list, which is
   * what lets the page re-price a list it shows before the server has answered.
   */
  distinctions?: DraftDistinctionEntry[];
  first_name?: string;
  description?: string;
  background?: string;
  // Final Touches (#3621): the enemy pick and the Introductions
  enemy?: DraftEnemy | null;
  introductions?: DraftIntroductions;
  // Officially dead (#4396): the established face worn from day one, or null
  officially_dead?: DraftOfficiallyDead | null;
  // Jailbird's crime (#4846): the kind and the line, or null; written only while a held card asks
  crime?: DraftCrime | null;
  /** What people say happened, per prestige card (#4852), keyed by the card's id as text. */
  prestige_stories?: Record<string, string>;
  /** The organization a card seats the character in (#4852), keyed by the card's id as text. */
  organizations?: Record<string, number | null>;
  /** A second face the character is not wearing (#4856), the door's shape; null when skipped. */
  alter_ego?: DraftOfficiallyDead | null;
  /** The tie a card opens (#4856), keyed by the card's id as text; null takes none. */
  ties?: Record<string, DraftTie | null>;
  // Origin story guided flow (#2478); Upbringing prompt answers (#3617)
  origin_slots?: Record<string, string>;
  // Upbringing pick-list prompt answers: slot id -> choice id or null (#3617)
  origin_choices?: Record<string, number | null>;
  // GROUP question answers: slot id -> organization id or null (#3660). Never
  // set for an own_family/served_house question; the server resolves those.
  origin_anchors?: Record<string, number | null>;
  // PERSON question answers: slot id -> the named person's name (#3660)
  origin_figures?: Record<string, string>;
  // The beats of the life (#4124): beat id -> taken / unknown / the optional line.
  // The whole map is sent on every save; a beat absent from it is not taken.
  beats?: Record<string, DraftBeatState>;
  /**
   * The beginning whose suggested life was last loaded into this draft (#4865): the leaf
   * loads the life once per beginning and never over one the player edited or cleared.
   */
  life_loaded_for?: number;
  // The name given to a newly founded family on the 'named' family path (#3617)
  new_family_name?: string;
  concept?: string;
  quote?: string;
  stats?: Stats;
  path_skills_complete?: boolean;
  // Appearance - form traits (hair color, eye color, etc.)
  form_traits?: Record<string, number>;
  // Skills - maps skill ID to value (0, 10, 20, 30)
  skills?: Record<string, number>;
  // Specializations - maps specialization ID to value (0, 10, 20, 30)
  specializations?: Record<string, number>;
  // Magic fields - Aura distribution
  aura_celestial?: number;
  aura_primal?: number;
  aura_abyssal?: number;
  // Magic fields - Gift/technique picks (GiftStage funnel, #2426 Task 10)
  selected_gift_id?: number | null;
  selected_technique_ids?: number[];
  // Magic skill allocation of the training pool: skill id -> value (#4659). The
  // whole map is sent on every save.
  magic_skills?: Record<string, number>;
  // The Glimpse guided flow (#2427)
  glimpse_story?: string;
  glimpse_tag_ids?: number[];
  // How much of the Glimpse is remembered (#5292); absent reads as remembered
  glimpse_memory?: GlimpseMemory;
  // Magic fields - the weighted resonances that anchor the latent GIFT thread at CG
  // finalization (#1620, #5123). A partial spread may be saved; the stage reads complete
  // only when every creation point is placed.
  gift_resonance_weights?: ResonanceWeightPick[];
  magic_complete?: boolean;
  // Tarot card selection for familyless characters
  tarot_card_name?: string;
  tarot_reversed?: boolean;
  // Invented parents (#2815) — names + genders; species rides
  // CharacterDraft.second_parent_species
  line_parent_name?: string;
  other_parent_name?: string;
  line_parent_gender_id?: number | null;
  other_parent_gender_id?: number | null;
  /** The named parents' fates (#4870); blank or alive is alive. */
  line_parent_fate?: ParentFate | '';
  other_parent_fate?: ParentFate | '';
  // Goals for Final Touches stage
  goals?: DraftGoal[];
  /** The likes and struggles written on Final Touches (#5381). */
  quirks?: DraftQuirk[];
  // The Family Template picked on the name path, when the Upbringing offers
  // more than one (#3648); resolveFamilyTemplate() resolves the effective one.
  // null clears the pick (the backend treats null as unset; undefined would
  // be dropped by the JSON encoder and leave the prior pick untouched).
  family_template_id?: number | null;
  /** The open CrewSlot a crew template claims at finalize (#4061). */
  crew_slot_id?: number | null;
  // Aspect picks for the chosen Family Template: definition id -> option ids (#3648).
  family_facet_picks?: Record<string, number[]>;
  /** The god picked on the Family Template's patron question, or null (#5110). */
  family_patron_being_id?: number | null;
  // "Make it yours" picks (#4099), keyed by the chosen technique's id (as a
  // string). An unselected technique's entry is ignored by costs,
  // validation and finalize; the UI prunes it on deselect.
  technique_personalizations?: Record<string, TechniquePersonalizationPick>;
  [key: string]: unknown;
}

export interface CharacterDraftUpdate {
  claimed_kin_slot_id?: number | null;
  claimed_kin_pool_id?: number | null;
  claimed_title_id?: number | null;
  defer_parents?: boolean;
  current_stage?: Stage;
  selected_area_id?: number | null;
  selected_beginnings_id?: number | null;
  selected_species_id?: number | null;
  selected_base_species_id?: number | null;
  selected_gender_id?: number | null;
  age?: number | null;
  birthday_month?: number | null;
  birthday_day?: number | null;
  family_id?: number | null;
  selected_origin_template_id?: number | null;
  family_path?: FamilyPath | '';
  height_band_id?: number | null;
  height_inches?: number | null;
  build_id?: number | null;
  selected_path_id?: number | null;
  selected_tradition_id?: number | null;
  selected_combat_style_id?: number | null;
  public_worship_id?: number | null;
  secret_worship_id?: number | null;
  second_parent_species_id?: number | null;
  second_parent_base_species_id?: number | null;
  selected_vacancy_id?: number | null;
  served_house_id?: number | null;
  draft_data?: Partial<DraftData>;
}

/**
 * Get default stat values for character creation.
 * All stats start at 20 during character creation.
 */
export function getDefaultStats(): Stats {
  return {
    strength: 20,
    agility: 20,
    stamina: 20,
    charm: 20,
    presence: 20,
    composure: 20,
    intellect: 20,
    wits: 20,
    stability: 20,
    luck: 20,
    perception: 20,
    willpower: 20,
  };
}

// === Application Review System Types ===

export type ApplicationStatus =
  'submitted' | 'in_review' | 'revisions_requested' | 'approved' | 'denied' | 'withdrawn';

export type CommentType = 'message' | 'status_change';

export interface ApplicationComment {
  id: number;
  author: number | null;
  author_name: string | null;
  text: string;
  comment_type: CommentType;
  created_at: string;
}

export interface DraftApplication {
  id: number;
  draft: number;
  draft_name: string;
  player_name: string;
  status: ApplicationStatus;
  submitted_at: string;
  reviewer: number | null;
  reviewer_name: string | null;
  reviewed_at: string | null;
  submission_notes: string;
  expires_at: string | null;
}

export interface DraftApplicationDetail extends DraftApplication {
  comments: ApplicationComment[];
  draft_summary: DraftSummary;
}

/**
 * Admin-editable explanatory text for all CG stages.
 * Key-value model — each key maps to a text string (e.g. "origin_heading").
 */
export type CGExplanations = Record<string, string>;

export interface DraftSummary {
  id: number;
  first_name: string;
  description: string;
  background: string;
  concept?: string;
  quote?: string;
  species: string | null;
  area: string | null;
  beginnings: string | null;
  family: string | null;
  gender: string | null;
  age: number | null;
  stage_completion: Record<number, boolean>;
  path: string | null;
  tradition: string | null;
  gift: string | null;
  techniques: string[];
  stats: Record<string, number>;
  skills: { name: string; value: number }[];
  cards: { name: string; rank: number }[];
}

// Origin story guided flow (#2478); extended into the Upbringing model (#3617)

/** A `DistinctionOffer` embedded on an Upbringing answer row (#3675). */
export interface AnswerOffer {
  offer_id: number;
  distinction_id: number;
  name: string;
  player_line: string;
  arrives_as: 'choice' | 'bundled';
  cost_per_rank: number;
  max_rank: number;
}

/** One priced answer on a pick-list Upbringing prompt. */
export interface OriginTemplateSlotChoice {
  id: number;
  name: string;
  description: string;
  cg_point_cost: number;
  cost_per_influence: number;
  offers: AnswerOffer[];
  sort_order: number;
}

/** The family path a slot prompt is scoped to, or 'any' for every path. */
export type FamilyPath = 'claimed' | 'named' | 'none';

/**
 * A definer-written kin's relation to the head of the claimed house (#3983
 * Plan B; mirrors `world.societies.houses.constants.ClaimKinRelation`).
 * The definer dialog (Plan B Task 5) offers every value but `grandparent`.
 */
export type ClaimKinRelation =
  | 'head'
  | 'mother'
  | 'father'
  | 'spouse'
  | 'sibling'
  | 'child'
  | 'grandparent'
  | 'ward'
  | 'position';

/** What kind of thing an Upbringing prompt asks for (#3660). */
export type QuestionKind = 'text' | 'pick' | 'group' | 'person';

/** Which groups a 'group' question offers, or '' for a non-group question (#3660). */
export type AnchorSource = '' | 'pool' | 'listed' | 'same_as' | 'served_house' | 'own_family';

/**
 * An OWN_FAMILY/SERVED_HOUSE GROUP question's resolved org (#3660 ruling L).
 * Mirrors the generated `DerivedAnchor` schema - no `gloss`, unlike `OriginGroup`,
 * since this backs a fact card, not a picker.
 */
export interface DerivedAnchor {
  id: number;
  name: string;
  influence: number | null;
}

/** One group a GROUP question offers, for the frontend picker (#3660). */
export interface OriginGroup {
  id: number;
  name: string;
  gloss: string;
  influence: number | null;
}

export interface OriginTemplateSlot {
  id: number;
  name: string;
  prompt: string;
  example: string;
  sort_order: number;
  is_required: boolean;
  applies_to: 'any' | FamilyPath;
  allows_text: boolean;
  kind: QuestionKind;
  /** What the tie was; a tag shown on the page and the sheet (#3660). */
  connection_kind: string;
  /** When the tie was formed; a tag (#3660). */
  life_stage: string;
  /** Which groups a 'group' question offers (#3660). */
  anchor_source: AnchorSource;
  /** GROUP with SAME_AS: the earlier group question whose answer is this anchor.
   *  PERSON: the group question this person belongs to (#3660). */
  same_anchor_as: number | null;
  /** Shown only once this earlier question is answered (#3660). */
  follow_up_to: number | null;
  /** Choice ids on `follow_up_to` that reveal this slot; `[]` means any answer. */
  shown_for_choice_ids: number[];
  /** Groups a POOL/LISTED question offers; `[]` for every other source (#3660). */
  groups: OriginGroup[];
  choices: OriginTemplateSlotChoice[];
}

/** A tag label for `OriginTemplateSlot.connection_kind` (#3660). */
export const CONNECTION_KIND_LABELS: Record<string, string> = {
  raised_by: 'Raised by',
  taught_by: 'Taught by',
  served: 'Served',
  sailed_with: 'Sailed with',
  owes: 'Owes',
  sworn_to: 'Sworn to',
  hunted_by: 'Hunted by',
};

/** A tag label for `OriginTemplateSlot.life_stage` (#3660). */
export const LIFE_STAGE_LABELS: Record<string, string> = {
  childhood: 'Childhood',
  youth: 'Youth',
  adulthood: 'Before the Glimpse',
  at_the_glimpse: 'At the Glimpse',
  since_the_glimpse: 'Since the Glimpse',
};

/** A Distinction bundled at no extra cost by a picked Upbringing answer (#3660). */
export interface BundledDistinction {
  distinction_id: number;
  name: string;
  cost_per_rank: number;
  secret_by_default: boolean;
  slot_id: number;
  slot_name: string;
  choice_id: number;
  choice_name: string;
  organization_id: number | null;
  organization_name: string;
}

/** An "Upbringing" in CG copy: the authored content row chosen in the Lineage step. */
export interface OriginTemplate {
  id: number;
  name: string;
  frame_narrative: string;
  is_active: boolean;
  sort_order: number;
  cg_point_cost: number;
  allows_claim_family: boolean;
  allows_name_family: boolean;
  allows_no_family: boolean;
  /**
   * Who raised a character with this Upbringing (#4024): known parents (today's
   * behaviour), no known parents (no family, the tarot surname), or adoptive
   * (the family and parents are framed as adoptive).
   */
  parentage: Parentage;
  /** What a new player reads about their parents here; blank shows nothing. */
  parentage_note: string;
  claimable_kind_ids: number[];
  /** Family Templates offered on the name path (#3648; replaces named_family_kind). */
  family_templates: FamilyTemplate[];
  slots: OriginTemplateSlot[];
  /**
   * The highest House tier this Upbringing may define (#3983 Plan B), a
   * `TitleTier` value (e.g. `'duchy'`) or `''` for no ceiling. Required as
   * of Plan B Task 6 (the backend field itself is non-optional,
   * `src/generated/api.d.ts`'s `OriginTemplate.max_claim_tier`) —
   * `permittedRank` (`steps.ts`) still treats a blank string the same as
   * "no ceiling."
   */
  max_claim_tier: string;
}

/** The family paths this Upbringing allows, in claim/name/none order. */
/** An Upbringing's parentage (#4024), mirroring `world.character_creation.constants.Parentage`. */
export type Parentage = 'known' | 'unknown' | 'adoptive';

export function allowedFamilyPaths(t: OriginTemplate): FamilyPath[] {
  const paths: FamilyPath[] = [];
  if (t.allows_claim_family) paths.push('claimed');
  if (t.allows_name_family) paths.push('named');
  if (t.allows_no_family) paths.push('none');
  return paths;
}

/**
 * The family path in effect for the draft's chosen Upbringing: the single
 * allowed path when there is only one, the draft's stored pick when it is
 * still one of the allowed paths, 'named' when an established family and your own are
 * both offered and nothing is chosen (#4024), else '' when nothing is resolved yet.
 */
export function resolveFamilyPath(draft: CharacterDraft): FamilyPath | '' {
  const t = draft.selected_origin_template;
  if (!t) return '';
  const allowed = allowedFamilyPaths(t);
  if (allowed.length === 1) return allowed[0];
  if (allowed.includes(draft.family_path as FamilyPath)) return draft.family_path as FamilyPath;
  // An established family and the player's own both offered and nothing chosen:
  // creating your own is where the page starts (#4024). Mirrors the draft model.
  if (allowed.includes('claimed') && allowed.includes('named')) return 'named';
  return '';
}

/** The Family Template in effect on the name path: the only one, else the stored pick. */
export function resolveFamilyTemplate(draft: CharacterDraft): FamilyTemplate | null {
  const offered = draft.selected_origin_template?.family_templates ?? [];
  if (offered.length === 1) return offered[0];
  const chosen = draft.draft_data.family_template_id;
  return offered.find((t) => t.id === chosen) ?? null;
}

/** A pick-list choice's CG point cost, scaled by the claimed family's influence. */
export function choiceCost(choice: OriginTemplateSlotChoice, influence: number): number {
  return choice.cg_point_cost + choice.cost_per_influence * influence;
}

/**
 * Whether the draft has answered `slot` in the way its kind needs (#3660).
 * Mirrors `world.character_creation.questionnaire.is_answered`.
 */
/** Whether a GROUP question has an anchor to answer with, by anchor source (#3660). */
function hasGroupAnchor(slot: OriginTemplateSlot, draft: CharacterDraft): boolean {
  if (slot.anchor_source === 'own_family' || slot.anchor_source === 'served_house') {
    // The server is the only side that can resolve these (ruling L): a claimable
    // family with no house org, or no served house picked yet, must read as
    // unanswered here too, not just at validation - `draft.family`/`served_house`
    // being set is not the same thing as the org resolving.
    return draft.derived_anchors[String(slot.id)] != null;
  }
  return (draft.draft_data.origin_anchors?.[String(slot.id)] ?? null) != null;
}

export function isAnswered(slot: OriginTemplateSlot, draft: CharacterDraft): boolean {
  const picked = draft.draft_data.origin_choices?.[String(slot.id)] ?? null;
  const validPick = picked != null && slot.choices.some((c) => c.id === picked);
  const text = Boolean((draft.draft_data.origin_slots?.[String(slot.id)] ?? '').trim());
  if (slot.kind === 'text') return text;
  if (slot.kind === 'pick') return validPick || (slot.allows_text && text);
  if (slot.kind === 'person') {
    return Boolean((draft.draft_data.origin_figures?.[String(slot.id)] ?? '').trim());
  }
  // GROUP: an anchor, plus a stance when the question offers any.
  const hasAnchor = hasGroupAnchor(slot, draft);
  if (slot.choices.length === 0) return hasAnchor;
  return hasAnchor && validPick;
}

/**
 * Ids of the questions shown to this draft, evaluated in sort order (#3660).
 * Mirrors `world.character_creation.questionnaire.is_shown`/`visible_slot_ids`.
 */
/**
 * A free-text question asked on every family path (#4395): retired from creation. Mirrors
 * `questionnaire.is_general_write_in`; the server also leaves it out of the route payload.
 */
export function isGeneralWriteIn(slot: OriginTemplateSlot): boolean {
  return (
    slot.applies_to === 'any' &&
    slot.kind === 'text' &&
    slot.allows_text &&
    slot.choices.length === 0
  );
}

export function shownSlotIds(
  template: OriginTemplate,
  draft: CharacterDraft,
  path: FamilyPath | ''
): Set<number> {
  const slots = [...template.slots].sort((a, b) => a.sort_order - b.sort_order || a.id - b.id);
  const slotsById = new Map(slots.map((s) => [s.id, s]));
  const picks = draft.draft_data.origin_choices ?? {};
  const shown = new Set<number>();
  for (const slot of slots) {
    if (isGeneralWriteIn(slot)) continue;
    if (slot.applies_to !== 'any' && slot.applies_to !== path) continue;
    if (slot.follow_up_to == null) {
      shown.add(slot.id);
      continue;
    }
    const target = slotsById.get(slot.follow_up_to);
    if (!target || !shown.has(target.id) || !isAnswered(target, draft)) continue;
    if (slot.shown_for_choice_ids.length === 0) {
      shown.add(slot.id);
      continue;
    }
    const targetPick = picks[String(target.id)];
    if (targetPick != null && slot.shown_for_choice_ids.includes(targetPick)) {
      shown.add(slot.id);
    }
  }
  return shown;
}

/**
 * The groups a GROUP question offers this draft, for the picker (#3660).
 * POOL/LISTED come straight from the slot's own `groups`; SAME_AS looks up the
 * earlier question's `groups` by its stored anchor id; SERVED_HOUSE/OWN_FAMILY
 * resolve from draft state the server also derives at validation/finalize time.
 */
export function groupsFor(
  slot: OriginTemplateSlot,
  template: OriginTemplate,
  draft: CharacterDraft
): OriginGroup[] {
  switch (slot.anchor_source) {
    case 'pool':
    case 'listed':
      return slot.groups;
    case 'same_as': {
      const target = template.slots.find((s) => s.id === slot.same_anchor_as);
      if (!target) return [];
      const anchorId = draft.draft_data.origin_anchors?.[String(target.id)] ?? null;
      if (anchorId == null) return [];
      const found = groupsFor(target, template, draft).find((g) => g.id === anchorId);
      return found ? [found] : [];
    }
    case 'served_house':
    case 'own_family': {
      // Neither source has a stored answer to look up client-side: the server
      // resolves the real org (a claimed family's house, or the served house
      // pick) and hands it back on the draft (#3660 ruling L). A DerivedAnchor
      // carries no gloss (it backs a fact card, not a picker), so it maps into
      // the OriginGroup shape with an empty one.
      const anchor = draft.derived_anchors[String(slot.id)] ?? null;
      return anchor ? [{ ...anchor, gloss: '' }] : [];
    }
    default:
      return [];
  }
}

/**
 * The single group currently in effect for a GROUP question: the only offered
 * group (SAME_AS/SERVED_HOUSE/OWN_FAMILY, or a single-item POOL/LISTED list),
 * else the player's stored pick among several offered groups (#3660).
 */
export function chosenGroupForSlot(
  slot: OriginTemplateSlot,
  template: OriginTemplate,
  draft: CharacterDraft
): OriginGroup | null {
  const groups = groupsFor(slot, template, draft);
  if (groups.length === 1) return groups[0];
  const anchorId = draft.draft_data.origin_anchors?.[String(slot.id)] ?? null;
  return groups.find((g) => g.id === anchorId) ?? null;
}

/**
 * Influence that multiplies `cost_per_influence` for one question's answer
 * (#3660). A GROUP question prices off its chosen group's own influence;
 * every other question keeps pricing off the claimed family's influence.
 */
export function questionInfluence(
  slot: OriginTemplateSlot,
  group: OriginGroup | null,
  draft: CharacterDraft,
  path: FamilyPath | ''
): number {
  if (slot.kind === 'group') return group?.influence ?? 0;
  if (path === 'claimed' && draft.family) return draft.family.influence;
  return 0;
}

// =============================================================================
// Distinctions are offered by CG chapter (#3675), not a standalone stage:
// each chapter (Path/Tradition, Glimpse, Lineage, Appearance, the
// personality grid on Final Touches) surfaces the offers it opens via
// GET /api/character-creation/drafts/{id}/offers/?chapter=<OfferChapter>.
// =============================================================================

/** Which CG chapter's `GET .../offers/?chapter=` is being requested (#3675). */
export type OfferChapter =
  | 'tradition_step'
  | 'glimpse'
  | 'lineage'
  | 'appearance'
  | 'enemy'
  | 'backgrounds'
  | 'final_touches'
  // The personality cards (#5381), one grid on Final Touches. It replaces the Actor's
  // Sheet chapter and the Identity chapter, which the server now answers with a 400.
  | 'personality';

/** One beat of the Backgrounds library as this draft meets it (#4124):
 * `GET /api/character-creation/drafts/{id}/beats/`. Its answers are the
 * `backgrounds` chapter's offers whose `opener_key` is `beat:<beat_id>`. */
export interface BeatPoolEntry {
  beat_id: number;
  name: string;
  prompt: string;
  life_stage: string;
  selection: 'one_of' | 'any';
  taken: boolean;
  unknown: boolean;
  line: string;
  answer_offer_ids: number[];
  /** How many answers the beat allows this draft (#4395): one, more with the years
   * lived on an age-scaled beat, or null for any number. */
  allowance: number | null;
  /** True when `allowance` is career points spent by rank (#4829): a rank-four card
   * spends four. False when it counts cards. */
  allowance_is_points: boolean;
}

/** The most the Background may run (#5178); mirrors the backend's
 * `BACKGROUND_MAX_LENGTH`, which refuses a longer one naming this number. */
export const BACKGROUND_MAX_LENGTH = 4000;

/** The draft's own state on one beat, under `draft_data.beats[<beat_id>]` (#4124). */
export interface DraftBeatState {
  taken?: boolean;
  unknown?: boolean;
  line?: string;
  /** The life page's marks (#4874, slice 9 of #4813): the picks on this beat marked
   * secret, the same row's answer shown in a secret's place (null means
   * Unremarkable, the row's no-cost card), and the figure named on a person card by
   * offer id. Shape-checked by the server; a mark on an unpicked offer is ignored at
   * finalize. */
  secret_offer_ids?: number[];
  cover_offer_id?: number | null;
  figures?: Record<string, string>;
}

/** The server's `FIGURE_NAME_MAX_LENGTH` (#4874): a figure's name on a person card. */
export const FIGURE_NAME_MAX_LENGTH = 60;

/** The stages of a life in the order a life has them (#4124); the values sort
 * alphabetically, which is not that order. */
export const LIFE_STAGE_ORDER: readonly string[] = [
  'childhood',
  'youth',
  'adulthood',
  'at_the_glimpse',
  'since_the_glimpse',
];

/** The grid headings at creation (#4395): the sheet keeps `LIFE_STAGE_LABELS`. */
export const LIFE_GRID_LABELS: Record<string, string> = {
  childhood: 'Childhood',
  youth: 'Youth',
  adulthood: 'Before the Glimpse',
  at_the_glimpse: 'The Glimpse',
  since_the_glimpse: 'After the Glimpse',
};

/** A named parent's fate (#4870): `draft_data.line_parent_fate` / `other_parent_fate`. */
export type ParentFate = 'alive' | 'dead' | 'missing';
export const PARENT_FATES: { value: ParentFate; label: string }[] = [
  { value: 'alive', label: 'Alive' },
  { value: 'dead', label: 'Dead' },
  { value: 'missing', label: 'Missing' },
];

/** A distinction offer visible to the draft in the requested chapter (#3675). */
export type VisibleOffer = components['schemas']['VisibleOffer'];

/** One authored reason an enemy wants the character to fail (#3709). */
export type EnemyReason = components['schemas']['EnemyReason'];

/** The `offers` payload `GET .../offers/?chapter=` returns (#3675); a card the route
 * closes is absent from it and named nowhere (#4979). */
export type OffersResponse = components['schemas']['OffersResponse'];
/** One card the Glimpse has given the draft (#5292); `axis` is blank for the card
 * that marks a blackout or no memory. */
export type GlimpseCard = components['schemas']['GlimpseCard'];

/** A term on a card's mechanics line with its definition (#4874). */
export type OfferTerm = components['schemas']['OfferTerm'];
/** One effect of an offered card with its magnitude (#4874). */
export type OfferEffectTerm = components['schemas']['OfferEffectTerm'];

// === The waiting sheet (#5206) ===

/** The application's state, for the waiting sheet's "Awaiting approval" mark. */
export interface WaitingSheetAwaiting {
  status: ApplicationStatus;
  status_label: string;
}

/** One thing a new character will carry, shaped like an inventory row; `id` is below zero. */
export interface WaitingSheetCarriedItem {
  id: number;
  display_name: string;
  quality_tier: { id: number; name: string } | null;
  suggested_value: number | null;
}

/** One of the character's own secrets, as the in-game sheet carries them; `id` is below
 * zero, since the Secret is made at approval. */
export type WaitingSheetSecret = CharacterSheetOwnSecret;

/**
 * `GET /api/character-creation/drafts/{id}/sheet/` (#5206): a submitted draft laid out as
 * the in-game sheet will read for its owner (`WaitingSheetPayload` in
 * `world/character_creation/types.py`, built by `sheet_preview.py`). Typed by hand because
 * the schema carries no body shape for it. Every in-game key in its own section type, then
 * the keys only the waiting page reads. There is no character yet, so `id` is null; ids of
 * rows approval will create are negative. `staff_edit` is the draft's stored values for the
 * Edit switch, sent to staff while the application is in review (#6198), else null.
 */
export interface WaitingSheetPayload extends Omit<CharacterSheetPayload, 'id' | 'staff_edit'> {
  id: null;
  staff_edit: CharacterSheetStaffEdit | null;
  awaiting: WaitingSheetAwaiting;
  purse: { balance: number };
  carried: WaitingSheetCarriedItem[];
  xp_ledger: CharacterXpLedger;
  languages: components['schemas']['MyLanguage'][];
}
