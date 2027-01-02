/**
 * Character sheet API client (#1446) — the rich per-character payload.
 *
 * Reads `/api/character-sheets/{id}/` (sheet id == character id). The view's
 * `CharacterSheetSerializer` (src/world/character_sheets/serializers.py) overrides
 * `to_representation` directly instead of declaring fields, so drf-spectacular can't infer a
 * response schema for it — `schema.json` / `generated/api.d.ts` record this operation as
 * "No response body" (no `components['schemas']['CharacterSheet']` exists). `CharacterSheetPayload`
 * is therefore hand-written to mirror the serializer's `to_representation` dict and the section
 * TypedDicts in `src/world/character_sheets/types.py`, not sourced from the generated schema.
 */

import { apiFetch } from '@/evennia_replacements/api';
import { throwApiError } from '@/lib/errors';
import type { components } from '@/generated/api';
import type { EntryVisibilityFields } from '@/goals/types';
import type { AuraPicture } from '@/magic/auraPicture';
import type { EntryKind } from '@/quirks/labels';
import type { QuirkKind } from '@/quirks/types';
import type {
  TechniqueEffectSummary,
  TechniqueForm,
  TechniqueNextPerk,
  TechniquePerk,
  TechniquePrice,
} from '@/magic/types';

/** Mirrors `world.character_sheets.types.TechniqueEntry`. */
export interface CharacterSheetTechnique {
  /** The owner's own name for the technique, or the catalog's (#4099). */
  name: string;
  /**
   * The catalog `Technique.name` — the only lookup key, shown so the owner
   * can tell their own name apart from what everyone else calls it (#4099).
   */
  catalog_name: string;
  level: number;
  style: string;
  /** The owner's own description, or the catalog's (#4099). */
  description: string;
  /** The shared effect block (#2898) — cost, reach, targeting, hostility, plain-words summary. */
  effect_summary: TechniqueEffectSummary;
  /**
   * Which forms of it this caster can work (#2901): base, each unlocked
   * variant, and one step ahead. Always at least one entry. The sheet
   * describes, so it carries the full catalogue; the cast list carries only a
   * compact affordance.
   */
  forms: TechniqueForm[];
  /** Every active thread perk held on this technique's thread; empty when none (#4458). */
  perks: TechniquePerk[];
  /** The price the owner pays to cast this technique, or null (#4099). */
  price: TechniquePrice | null;
  /**
   * The next perk this technique's thread will reach, or null when the owner
   * holds no active thread on it (#4099).
   */
  next_perk: TechniqueNextPerk | null;
}

/** Mirrors `world.character_sheets.types.GiftEntry`. */
export interface CharacterSheetGift {
  name: string;
  description: string;
  resonances: string[];
  techniques: CharacterSheetTechnique[];
}

/** Mirrors `world.character_sheets.types.MotifResonanceEntry`. */
export interface CharacterSheetMotifResonance {
  name: string;
  facets: string[];
  /** Styles bound to this resonance (#2030) — `Style.name` for each MotifStyleBinding. */
  styles: string[];
}

/** Mirrors `world.character_sheets.types.MotifSection`. */
export interface CharacterSheetMotif {
  description: string;
  resonances: CharacterSheetMotifResonance[];
}

/** Mirrors `world.character_sheets.types.AnimaRitualSection`. */
export interface CharacterSheetAnimaRitual {
  stat: string;
  skill: string;
  /** The Primal resonance the ritual feeds; blank while unset. */
  primal_resonance: string;
  /** The Celestial or Abyssal resonance it reaches for in the partner; blank while unset. */
  outward_resonance: string;
  description: string;
}

/** Mirrors `world.character_sheets.types.GlimpseTagEntry`. */
export interface CharacterSheetGlimpseTag {
  id: number;
  axis: string;
  name: string;
  description: string;
}

/** Mirrors `world.character_sheets.types.AuraShareEntry`. */
export interface CharacterSheetAuraShare {
  affinity_id: number;
  affinity_name: string;
  percent: number;
}

/** Mirrors `world.character_sheets.types.AuraData`. */
export interface CharacterSheetAura {
  /** CharacterAura pk — the id the aura action endpoints (`/api/magic/character-auras/{id}/...`) key on. */
  id: number;
  /** One row per affinity the character holds, highest percent first. */
  shares: CharacterSheetAuraShare[];
  /** The dominant affinity's name; blank before the aura holds any share. */
  dominant_affinity: string;
  /** The calm picture (#5642), the same for every reader; null with no resonance to draw. */
  picture: AuraPicture | null;
  glimpse_story: string;
  glimpse_state: 'NOT_STARTED' | 'TAGS_ONLY' | 'COMPLETE';
  /** How much of the Glimpse the character remembers (#5292). */
  glimpse_memory: 'remembered' | 'blacked_out' | 'no_memory';
  glimpse_tags: CharacterSheetGlimpseTag[];
  /**
   * Owner-only affordance (#5292): true while the player has a part left to answer or
   * the story to write; never with no memory of the Glimpse, and never for a viewer
   * who isn't privileged.
   */
  can_finish_glimpse: boolean;
}

/** Mirrors `world.character_sheets.types.ResonanceBalanceEntry`. */
export interface CharacterSheetResonanceBalance {
  name: string;
  balance: number;
  lifetime_earned: number;
}

/** Mirrors `world.character_sheets.types.KnownUltimateEntry` (#4098). */
export interface CharacterSheetUltimate {
  name: string;
  description: string;
  label: string;
}

/**
 * Mirrors `world.character_sheets.types.MagicCheckSection` (#5394): what the character's
 * magic check rolls. `stats` are her Path's, in name order, none while staff have not set
 * it; `skill` is the Path's magic skill, null when it names none.
 */
export interface CharacterSheetMagicCheck {
  stats: { id: number; name: string }[];
  skill: { id: number; name: string } | null;
}

/** Mirrors `world.character_sheets.types.MagicSection`. */
export interface CharacterSheetMagic {
  gifts: CharacterSheetGift[];
  motif: CharacterSheetMotif | null;
  /** Null for a character with no Path. */
  magic_check: CharacterSheetMagicCheck | null;
  /** Null until the character defines her ritual, which happens after creation. */
  anima_ritual: CharacterSheetAnimaRitual | null;
  aura: CharacterSheetAura | null;
  /** Claimed-resonance spendable balances (#2032/#3042) — sorted by name server-side. */
  resonances: CharacterSheetResonanceBalance[];
  /** Known ultimates (#4098), shown by name with the authored category label. */
  ultimates: CharacterSheetUltimate[];
}

/** Mirrors `world.character_sheets.types.DistinctionEntry`. */
export interface CharacterSheetDistinction {
  /** CharacterDistinction pk — matches the aura glimpse-link endpoints' `character_distinction_id`. */
  id: number;
  name: string;
  rank: number;
  notes: string;
  is_secret: boolean;
  /** True when `CharacterDistinction.from_glimpse` points at this character's aura (#2427). */
  is_from_glimpse: boolean;
}

/** Mirrors `world.character_sheets.types.SkillRef`. */
export interface CharacterSheetSkillRef {
  id: number;
  name: string;
  category: string;
}

/** Mirrors `world.character_sheets.types.SpecializationEntry`. */
export interface CharacterSheetSpecialization {
  id: number;
  name: string;
  value: number;
}

/** Mirrors `world.character_sheets.types.SkillEntry`. */
export interface CharacterSheetSkill {
  skill: CharacterSheetSkillRef;
  /** The number a roll uses: the stored rating plus `modifier` (#4820). */
  value: number;
  /** Distinction, equipment and condition bonuses folded into `value`; 0 when none. */
  modifier: number;
  /** True when the skill is parked at an XP boundary (19/29/39/49) — a breakthrough check. */
  at_boundary: boolean;
  specializations: CharacterSheetSpecialization[];
}

/**
 * The full `/api/character-sheets/{id}/` payload.
 *
 * `identity`, `appearance`, `path`, `story`, `goals`, `personas`, `theming`, `profile_picture`,
 * and `current_residence` are left loosely typed here — refine as their consuming sections land.
 * `stats` and `skills` were typed precisely in #3042 (mirroring
 * `world.character_sheets.types._build_stats`/`SkillEntry`); `distinctions` and `magic` in
 * Tasks 9 & 10.
 */
/**
 * Mirrors `world.character_sheets.types.OriginSlotEntry`. `kind`/`connection_kind`/`life_stage`
 * mirror the prompt (#3660); `choice_name`/`choice_description` are the picked choice's own
 * fields. `organization_id`/`organization_name` are the resolved anchor (a GROUP question's
 * pick, or the group a PERSON question's named figure belongs to). `figure_name` is blanked
 * for a non-privileged (foreign) viewer.
 */
export interface CharacterSheetOriginSlot {
  slot_id: number;
  slot_name: string;
  slot_prompt: string;
  value: string;
  kind: string;
  connection_kind: string;
  life_stage: string;
  choice_name: string;
  choice_description: string;
  organization_id: number | null;
  organization_name: string;
  figure_name: string;
}

export interface CharacterSheetStory {
  background: string;
  origin_story_state: string;
  origin_slots: CharacterSheetOriginSlot[];
}

/** Mirrors `world.character_sheets.types.BeatEntry` (#4124): a beat of the life, on the
 * private sheet. The list arrives empty for anyone but the owner and staff. */
export interface CharacterSheetBeat {
  beat_id: number;
  name: string;
  life_stage: string;
  prompt: string;
  unknown: boolean;
  line: string;
  answers: string[];
}

/** Mirrors `world.character_sheets.types.EnemyEntry` (#3621); owner, staff and GM only. */
export interface CharacterSheetEnemy {
  kind: 'person' | 'group';
  name: string;
  power_tier: string;
  reach: string;
  degree: string;
  price: number;
  why: string;
  public_line: string;
  status: string;
  has_secret: boolean;
}

/** Mirrors `world.character_sheets.types.IntroductionEntry` (#3621). */
export interface CharacterSheetIntroduction {
  id: number;
  kind: 'first_journal' | 'application' | 'whispers';
  title: string;
  body: string;
  created_at: string;
}

/** Mirrors `world.character_sheets.types.ActorSheetSection` (#3621). */
export interface CharacterSheetActorSheet {
  enemy_public_line: string;
  enemy: CharacterSheetEnemy | null;
  introductions: CharacterSheetIntroduction[];
}

/**
 * Mirrors `world.character_sheets.types.PersonaEntry`. A privileged viewer (owner/staff) gets
 * every face of the character; a non-privileged viewer gets exactly one entry — the presented
 * (active) persona — so `personas[0].id` is always a safe "which persona is this sheet
 * currently showing" fallback for a foreign, non-privileged view (#3466).
 */
export interface CharacterSheetPersona {
  id: number;
  name: string;
  thumbnail: string | null;
}

/**
 * Mirrors `world.character_sheets.types.GoalEntry` (#3621, #5381) — one numbered goal.
 * The list arrives empty for anyone but the owner and staff (#4106), which is
 * indistinguishable from "wrote none"; both render as no goals. It carries the
 * records (completed, inactive) beside the active goals; `status` is a `GoalStatus`
 * value, and only active goals count toward goal points.
 */
export interface CharacterSheetGoal extends EntryVisibilityFields {
  id: number;
  title: string;
  description: string;
  ordinal: number;
  points: number;
  status: string;
}

/**
 * Mirrors `world.character_sheets.types.QuirkEntry` (#5381): one like or struggle as the
 * owner and staff read it, inactive and hidden ones included. The list arrives empty for
 * anyone else, who reads `known_for`.
 */
export interface CharacterSheetQuirk extends EntryVisibilityFields {
  id: number;
  kind: QuirkKind;
  name: string;
  description: string;
  /** A `QuirkStatus` value: active, inactive or hidden. */
  status: string;
}

/**
 * Mirrors `world.character_sheets.types.KnownForEntry` (#5381): one like, struggle or goal
 * a viewer who is neither the character's player nor staff may read. The server decides
 * which: a well known entry, or a rumor the viewer's own character has learned. `name` is
 * a goal's title.
 */
export interface CharacterSheetKnownFor {
  entry_kind: EntryKind;
  id: number;
  name: string;
  description: string;
  public_reach: 'rumor' | 'well_known';
}

/** Mirrors `world.character_sheets.types.IdNameRef`. */
export interface IdNameRef {
  id: number;
  name: string;
}

/** Mirrors `world.character_sheets.types.PronounsData`. */
export interface CharacterSheetPronouns {
  subject: string;
  object: string;
  possessive: string;
}

/** Mirrors `world.character_sheets.types.VacancyRef` (#3648). */
export interface CharacterSheetVacancy {
  name: string;
  presumed_importance: number;
  /** Owner/staff only; null for every other viewer. */
  importance: number | null;
}

/**
 * Mirrors `world.character_sheets.types.IdentitySection`.
 *
 * The age axes, `worship_sincere` and `mood` are owner/staff only and arrive null (the
 * mood: empty) for every other viewer (the leak table) — render them only where the sheet
 * is already showing owner-gated material, and never infer "no mood" from an empty list.
 * `mood` is the word of every feeling the character carries, deepest first (#5614).
 */
export interface CharacterSheetIdentity {
  name: string;
  fullname: string;
  concept: string;
  quote: string;
  age: number | null;
  birthday: string | null;
  chronological_age: number | null;
  biological_age: number | null;
  withered_years: number | null;
  gender: IdNameRef | null;
  pronouns: CharacterSheetPronouns;
  species: IdNameRef | null;
  heritage: IdNameRef | null;
  /**
   * Every Beginnings this character holds (#3775) — what the sheet calls their
   * "Beginning". NOT `origin`, which is the realm they are from; binding the
   * Beginning row to `origin` was the bug this replaced.
   */
  beginnings: IdNameRef[];
  family: IdNameRef | null;
  tarot_card: IdNameRef | null;
  origin: IdNameRef | null;
  path: IdNameRef | null;
  worship: IdNameRef | null;
  worship_sincere: boolean | null;
  mood: string[];
  vacancy: CharacterSheetVacancy | null;
}

/**
 * Mirrors `world.character_sheets.types.FormTraitEntry` — one hair/eye/skin row.
 *
 * `plain` is `value` with none of the player's own words in it (#6286).
 *
 * `colors` and `pattern` are the feature's natural colors as `#rrggbb` and where the
 * second one sits (#5611), for the swatch drawn beside the words; `eye` says it is
 * drawn as an eye. `colors` is empty for a plain pick and under a dye.
 */
export interface CharacterSheetFormTrait {
  trait: string;
  value: string;
  plain: string;
  pattern: string;
  colors: string[];
  eye: boolean;
}

/**
 * Mirrors `world.character_sheets.types.AppearanceSection`.
 *
 * `height_inches` is owner/staff only (#1325) — everyone else reads `height_band`.
 * `description` is the real prose only when the presented identity is revealed; a mask
 * shows its own description (#4033) or nothing, so it never leaks identifying prose.
 * A described trait's `value` is its value with the description after it in brackets
 * (#5283). `striking_features` is empty for a viewer who is shown a mask or a disguise.
 * `unknown_lines` are the details lines the face leaves unfilled, the ones look reads as
 * unknown (#5403); each carries the text to show.
 */
export interface CharacterSheetAppearance {
  height_inches: number | null;
  height_band: string | null;
  build: IdNameRef | null;
  description: string;
  form_traits: CharacterSheetFormTrait[];
  striking_features: CharacterSheetStrikingFeature[];
  unknown_lines: CharacterSheetUnknownLine[];
}

/** Mirrors `world.character_sheets.types.UnknownLineEntry` (#5403). */
export interface CharacterSheetUnknownLine {
  /** `species`, `gender`, `age`, `height` or `trait:<id>`. */
  key: string;
  label: string;
  value: string;
}

/**
 * Mirrors `world.character_sheets.types.StrikingFeatureEntry` (#5283): a feature that
 * is alluring, menacing or majestic, with its quality words.
 */
export interface CharacterSheetStrikingFeature {
  feature: string;
  qualities: string[];
}

/** Mirrors `world.character_sheets.types.PathHistoryEntry`. */
export interface CharacterSheetPathHistory {
  path: string;
  stage: number;
  tier: string;
  date: string;
}

/** Mirrors `world.character_sheets.types.PathDetailSection`. */
export interface CharacterSheetPath {
  id: number;
  name: string;
  stage: number;
  tier: string;
  history: CharacterSheetPathHistory[];
}

/**
 * Mirrors `world.character_sheets.types.LookEntry` (#3898) — one image of the
 * character, tagged with the mood it shows.
 *
 * `tenure_media_id` is what `POST /api/roster/entries/{pk}/set_profile_picture/`
 * takes, so the owner can wear any look from the sheet. `look` is blank for an
 * untagged image. A non-privileged viewer receives only public-gallery images plus
 * the current one.
 */
export interface CharacterSheetLook {
  tenure_media_id: number;
  url: string;
  title: string;
  look: string;
  is_current: boolean;
}

/** The four plate inks (`world.character_sheets.types.PlateInk`, #3898). */
export type PlateInk = 'ember' | 'verdigris' | 'rose' | 'night';

/** The prose fields staff edit mode versions (`world.character_sheets.types.ProfileTextField`). */
export type StaffProseField =
  'description' | 'background' | 'concept' | 'real_concept' | 'quote' | 'obituary' | 'glimpse';

/**
 * Mirrors `world.character_sheets.types.StaffEditFields` (#3988): the stored values
 * staff edit mode edits, present for staff only. The rest of the payload is shaped
 * for the viewer; this is the character as stored.
 */
/** Mirrors `world.character_sheets.types.StaffEditRows` (#4221): the CG rows by id. */
export interface CharacterSheetStaffRows {
  /** Stored value (10 to 50 for a CG-built character) by stat trait id. */
  stats: Record<string, number>;
  skills: Record<string, number>;
  specializations: Record<string, number>;
  distinctions: {
    id: number;
    distinction: number;
    name: string;
    rank: number;
    max_rank: number;
  }[];
  /** Option id by form trait id. */
  form: Record<string, number>;
  markings: { id: number; name: string; body_region: string; kind: string }[];
  beginnings: number | null;
  path: number | null;
  class_level: number | null;
  public_being: number | null;
  secret_being: number | null;
  has_vitals: boolean;
  has_gift: boolean;
  has_aura: boolean;
  /** #4226: kinship, estate and reputation, for piece D's editors. */
  kin_node: StaffOption | null;
  residences: StaffOption[];
  properties: StaffOption[];
  reputations: { organization: number; name: string; value: number }[];
  /** #4229: group fit, for piece E's editors. */
  personas: StaffPersonaRow[];
  titles: { id: number; name: string; persona: number; persona_name: string }[];
  noble_titles: StaffOption[];
  ties: StaffTieRow[];
  covenant_roles: StaffCovenantRoleRow[];
  mentor_bonds: StaffMentorBondRow[];
}

/** The cover-bio fields a guise carries (#1270), in the order the editor shows them. */
export const GUISE_FIELDS = ['concept', 'quote', 'background'] as const;
export type GuiseField = (typeof GUISE_FIELDS)[number];

/** A face of the character other than their own (#4229). */
export interface StaffPersonaRow {
  id: number;
  name: string;
  persona_type: string;
  guise: Record<GuiseField, string>;
}

/** One side of a tie; ``waiting`` marks a staff label that binds when a player picks up. */
export interface StaffTieSide {
  id: number;
  tier: number;
  summary: string;
  labels: { id: number; type: number; name: string; awareness: string; waiting: boolean }[];
}

/** A tie with another character: ``toward`` is this character's side, ``back`` theirs. */
export interface StaffTieRow {
  other: number;
  other_name: string;
  toward: StaffTieSide | null;
  back: StaffTieSide | null;
}

export type StaffTieDirection = 'toward' | 'from';

export interface StaffCovenantRoleRow {
  id: number;
  covenant: number;
  covenant_name: string;
  role: number;
  role_name: string;
  rank: number;
  rank_name: string;
  standing: string;
  engaged: boolean;
  is_secondary: boolean;
}

/** ``warning`` says why the pair breaks the level band; staff may bond it anyway. */
export interface StaffMentorBondRow {
  id: number;
  covenant_name: string;
  other_name: string;
  as_mentor: boolean;
  warning: string;
}

export interface CharacterSheetStaffEdit {
  rows: CharacterSheetStaffRows;
  prose: Record<StaffProseField, string>;
  name: string;
  ic_birth_year: number | null;
  true_height_inches: number | null;
  weight_pounds: number | null;
  vocation: string;
  social_rank: number;
  build: number | null;
  gender: number | null;
  pronouns: number | null;
  species: number | null;
  heritage: number | null;
  origin_realm: number | null;
  family: number | null;
  tarot_card: number | null;
  tarot_reversed: boolean;
}

/** One field of a staff edit (#3988): any subset is sent, each key its stored value. */
export type StaffEditBody = Partial<
  Omit<CharacterSheetStaffEdit, 'prose' | 'rows'> & Record<StaffProseField, string>
>;

/** #5206 — one thing that gives part of a bonus total: a card, a home's comfort. */
export interface CharacterSheetBonusSource {
  label: string;
  value: number;
}

/** #5206 — one thing the character's bonuses add to, with its total and sources. */
export interface CharacterSheetBonusRow {
  target: string;
  /** The term as a card prints it ("martial"). */
  label: string;
  /** The term's definition, the same hover text the card's term shows. */
  definition: string;
  total: number;
  /** A source grants immunity to negative values on this target. */
  immune: boolean;
  /** #5337 — how the total and each share read: a plain number, a percent, or no number at
   * all (the label says the whole effect). */
  reads_as: components['schemas']['ReadsAsEnum'];
  sources: CharacterSheetBonusSource[];
}

/** #5206 — one kind of bonus (a modifier category) and its rows. */
export interface CharacterSheetBonusGroup {
  category: string;
  heading: string;
  rows: CharacterSheetBonusRow[];
}

export interface CharacterSheetPayload {
  id: number;
  can_edit: boolean;
  /** #3988 — the stored values behind the sheet, for staff edit mode; null for anyone else. */
  staff_edit: CharacterSheetStaffEdit | null;
  identity: CharacterSheetIdentity;
  appearance: CharacterSheetAppearance;
  /** Stat name -> stored value (a stat of 2 dots is 20; #5091). */
  stats: Record<string, number>;
  /**
   * #4730 — stat name -> the value the game uses, display scale, only for a stat whose
   * buffed value differs from the stored one in `stats`.
   */
  buffed_stats: Record<string, number>;
  /**
   * #5206 — each bonus total by kind, with what gave it. Empty when the viewer cannot see
   * the stats section.
   */
  bonuses: CharacterSheetBonusGroup[];
  skills: CharacterSheetSkill[];
  path: CharacterSheetPath | null;
  distinctions: CharacterSheetDistinction[];
  magic: CharacterSheetMagic | null;
  story: CharacterSheetStory;
  actor_sheet: CharacterSheetActorSheet;
  goals: CharacterSheetGoal[];
  /** The likes and struggles (#5381); empty for anyone but the owner and staff. */
  quirks: CharacterSheetQuirk[];
  /**
   * What another viewer may read of the likes, struggles and goals (#5381): likes first,
   * then struggles, then goals. Empty for the owner and staff, who read every entry in
   * `goals` and `quirks`, and under a face the viewer has not seen through.
   */
  known_for: CharacterSheetKnownFor[];
  /** The beats of the life (#4124); empty for anyone but the owner and staff. */
  beats: CharacterSheetBeat[];
  personas: CharacterSheetPersona[];
  theming: Record<string, unknown>;
  /**
   * The worn look's cropped URL (#4151), or null. A viewer of a mask or a worn alternate
   * self gets that face's own picture or the placeholder instead (#4889).
   */
  profile_picture: string | null;
  /**
   * #4151 — whether the viewer sees NSFW pictures plain: the owner, staff, and the
   * owner's friends do; anyone else sees them veiled until clicked. False for a viewer of
   * a mask or a worn alternate self (#4889).
   */
  viewer_is_friend: boolean;
  current_residence: IdNameRef | null;
  /** #3898/#4151 — the character's looks (cropped pictures), worn one first. */
  looks: CharacterSheetLook[];
  /** #3898 — OOC chrome: the ground colour the plate is printed in. */
  plate_ink: PlateInk;
  /** #3898 — what the character has on. Empty for anyone but the owner and staff (#5403). */
  worn: CharacterSheetWorn[];
  /** #4898 — claws, a bite or horns a gift gave them. Empty for anyone but the owner and staff. */
  natural_weapons: CharacterSheetNaturalWeapon[];
  /** #4921: how the character was taught to fight, with its skill value. Null for anyone
   * but the owner and staff, and for a character with no style. */
  combat_style: CharacterSheetCombatStyle | null;
  /** #3898 — active Mentor's Vow bonds. Empty for anyone but the owner and staff. */
  mentors: CharacterSheetMentor[];
  /** #3901 — land the character's organizations hold. Empty for anyone but the owner. */
  domains: CharacterSheetDomain[];
  keyring: CharacterSheetKeyringEntry[];
  /** #3906 — where the presented face stands. Gated by `standing_visibility`. */
  standing: CharacterSheetStanding;
  /** #3906 — active covenant roles. Public. */
  covenants: CharacterSheetCovenantRole[];
  /**
   * #3957 — the cast. One card per active side of a tie, already shaped for the viewer:
   * a third party's cards carry no numbers and a tie with no open Public label is not
   * in this list at all.
   */
  ties: CharacterSheetTie[];
  /**
   * #3957 — AP the owner has set across every tie this week. `null` for anyone but the
   * owner and staff, which is also what says the AP ledger line must not be drawn.
   */
  ties_ap_this_week: number | null;
  /**
   * #5206 (owner ruling 2026-11-26) — the character's own secrets, the ones it knows about
   * itself, for the Knowledge tab: most dangerous first, then newest. Empty for anyone but
   * the owner and staff.
   */
  secrets: CharacterSheetOwnSecret[];
}

/** One of the character's own secrets (`world.character_sheets.types.OwnSecretEntry`),
 * shaped like a known-secrets row so the Secrets tab draws it. */
export type CharacterSheetOwnSecret = Omit<components['schemas']['KnownSecret'], 'found_at'> & {
  found_at: string | null;
};

/**
 * Mirrors `world.character_sheets.types.TieLabelEntry` (#3957) — one label on a tie
 * card. `awareness` is `public` for an unmarked label, and a third party only ever
 * receives public, unended ones.
 *
 * `valence` is the label TYPE's warm/hostile/neutral. It rides the card so the cast's
 * chips are colour-coded the way the tie page's already are: without it the grid was
 * monochrome and a reader could not tell a lover from an enemy without opening each
 * tie.
 *
 * `label_id` is the label row's own id and the only safe React key for a chip: two
 * FORMER labels of one type are identical in every other field, so a key built from
 * type/awareness/former collides after declare -> end -> declare -> end.
 */
export interface CharacterSheetTieLabel {
  label_id: number;
  type_name: string;
  awareness: string;
  valence: string;
  is_former: boolean;
  is_mutual: boolean;
}

/**
 * Mirrors `world.character_sheets.types.TieCardEntry` (#3957) — one card on the cast.
 *
 * `depth`/`tier` are null for a third party, and that null IS the instruction: the card
 * prints `summary_line` in place of the numbers rather than a zero. `thread` arrives as
 * the finished sentence the server built, not as its parts.
 */
export interface CharacterSheetTie {
  relationship_id: number;
  other_name: string;
  other_sheet_id: number | null;
  other_entry_id: number | null;
  other_companion_id: number | null;
  labels: CharacterSheetTieLabel[];
  depth: number | null;
  tier: number | null;
  summary_line: string;
  thread: string | null;
}

/**
 * Mirrors `world.character_sheets.types.StandingSection` (#3906) — which houses the
 * presented face belongs to and what each thinks of them. Both lists are empty for a
 * viewer whose access does not meet the character's `standing_visibility`, which
 * defaults to FRIENDS: the only one of the sheet's five tiers that does not default to
 * SELF.
 *
 * Reputation is the NAMED TIER only, never the raw value.
 */
export interface CharacterSheetStanding {
  memberships: {
    organization_id: number;
    organization: string;
    title: string;
    /** The house's verdict on a standing member (#4106), as its label; '' when in favour. */
    favor: string;
    favor_note: string;
  }[];
  reputations: {
    organization_id: number;
    organization: string;
    tier: string;
    /** The newest reason lines, staff-authored copy per cause (#4448); owner and staff only. */
    reasons: string[];
  }[];
}

/**
 * Mirrors `world.character_sheets.types.CovenantRoleEntry` (#3906) — one active
 * covenant role. Public, the way the Titles block beside it has always been.
 */
export interface CharacterSheetCovenantRole {
  /** The face the vow was sworn under (#4208), named only when it is not the face the
   * sheet is presenting; blank otherwise. */
  sworn_as: string;
  id: number;
  covenant_id: number;
  covenant: string;
  role: string;
  rank: string;
  engaged: boolean;
}

/**
 * Mirrors `world.character_sheets.types.OrgDomainEntry` (#3901) — one landholding an
 * organization this character belongs to owns. A domain is never the character's own;
 * the row says whose it is and where, so a player new to the character can find it.
 */
export interface CharacterSheetDomain {
  id: number;
  name: string;
  organization: string;
  where: string;
}

/**
 * Mirrors `world.character_sheets.types.KeyringEntry` (#3902) — one place this
 * character may walk into, and on whose authority.
 *
 * The discovery half of the guest-key ruling: a friend hands this character a key and
 * nothing on the sheet could say the house exists, so the next player of that
 * character never learns it. A family keep reached through an organization is the
 * same row with `through` filled in.
 *
 * `rung` is the human label of the grant's role (Guest / Tenant / Trustee), never a
 * raw value. `through` and `granted_by` are empty strings rather than null when they
 * do not apply — an org-less grant and a world-granted one respectively.
 */
export interface CharacterSheetKeyringEntry {
  id: number;
  place: string;
  where: string;
  rung: string;
  through: string;
  granted_by: string;
}

/**
 * Mirrors `world.character_sheets.types.MentorBondEntry` (#3898) — one active Mentor's
 * Vow bond. `role` says what the OTHER party is to this character: their Mentor, or
 * their Student.
 */
export interface CharacterSheetMentor {
  id: number;
  name: string;
  role: string;
  covenant: string;
}

/**
 * Mirrors `world.character_sheets.types.WornEntry` (#3898) — one piece the character
 * is wearing. `is_hidden` is only ever true for the owner and staff: a piece the layer
 * walk says is covered is dropped for everyone else.
 */
export interface CharacterSheetWorn {
  id: number;
  name: string;
  description: string;
  is_hidden: boolean;
}

/**
 * Mirrors `world.character_sheets.types.NaturalWeaponEntry` (#4898) — one natural weapon.
 * `from_species` is true when the gift came as a species grant. `facets_used` counts the
 * crafted facets, the ones `facet_capacity` limits.
 */
export interface CharacterSheetNaturalWeapon {
  id: number;
  name: string;
  gift_name: string;
  from_species: boolean;
  damage: number;
  /** The damage type's name, blank when it has none. */
  damage_type: string;
  facets: string[];
  facets_used: number;
  facet_capacity: number;
}

/**
 * The character's combat style (#4921): how it attacks and defends, in the same fields
 * the list of styles has (`CombatStyleOption`), and the character's value in its skill.
 */
export interface CharacterSheetCombatStyle {
  id: number;
  name: string;
  description: string;
  defense_style: string;
  defense_style_display: string;
  armor_share_tenths: number;
  hit_stat_name: string | null;
  weapon_kinds: { value: string; label: string }[];
  armor_kinds: { value: string; label: string }[];
  /** The style's own skill, blank when it has none. */
  skill_name: string;
  skill_value: number;
  /** The character's active Tradition when it teaches the style, else the first that does. */
  tradition_name: string | null;
  /** The vows the style works with, in name order. */
  vows: { id: number; name: string }[];
}

/** A fighting style as a player choosing one reads it (#6214). */
export type CombatStyleOption = Omit<
  CharacterSheetCombatStyle,
  'skill_name' | 'skill_value' | 'tradition_name'
>;

export async function fetchCombatStyles(): Promise<CombatStyleOption[]> {
  const res = await apiFetch('/api/covenants/combat-styles/');
  if (!res.ok) throw new Error('Failed to load fighting styles');
  return (await res.json()) as CombatStyleOption[];
}

export async function fetchCharacterSheet(sheetId: number): Promise<CharacterSheetPayload> {
  const res = await apiFetch(`/api/character-sheets/${sheetId}/`);
  if (!res.ok) throw new Error('Failed to load character sheet');
  return (await res.json()) as CharacterSheetPayload;
}

/** PATCH the staff edit (#3988); answers with the refreshed sheet payload. */
export async function patchStaffEdit(
  sheetId: number,
  body: StaffEditBody
): Promise<CharacterSheetPayload> {
  const res = await apiFetch(`/api/character-sheets/${sheetId}/staff-edit/`, {
    method: 'PATCH',
    body: JSON.stringify(body),
  });
  if (!res.ok) await throwApiError(res, 'The edit was not saved.');
  return (await res.json()) as CharacterSheetPayload;
}

/** Restore a past prose version as the current text (#3988); a restore adds a version. */
export async function restoreProfileTextVersion(
  sheetId: number,
  versionId: number
): Promise<CharacterSheetPayload> {
  const res = await apiFetch(
    `/api/character-sheets/${sheetId}/profile-text-versions/${versionId}/restore/`,
    { method: 'POST' }
  );
  if (!res.ok) await throwApiError(res, 'The version was not restored.');
  return (await res.json()) as CharacterSheetPayload;
}

/** One row of a lookup list a staff picker offers. */
export interface StaffPickerOption {
  value: string;
  label: string;
}

/** A lookup list as picker options; every endpoint here returns an unpaginated array. */
async function fetchOptions(
  url: string,
  label: (row: Record<string, unknown>) => string
): Promise<StaffPickerOption[]> {
  const res = await apiFetch(url);
  if (!res.ok) await throwApiError(res, 'Failed to load the choices.');
  const rows = (await res.json()) as Record<string, unknown>[];
  return rows.map((row) => ({ value: String(row.id), label: label(row) }));
}

const nameOf = (row: Record<string, unknown>) => String(row.name ?? '');
const displayNameOf = (row: Record<string, unknown>) => String(row.display_name ?? row.name ?? '');

/** The lookup endpoints behind each identity choice staff edit mode offers (#3988). A sheet
 *  may hold any build; a draft (the waiting sheet, #6198) takes only a selectable one. */
export const STAFF_CHOICE_SOURCES = {
  build: (draft: boolean) =>
    fetchOptions(draft ? '/api/forms/builds/' : '/api/forms/builds/?all=true', displayNameOf),
  gender: () => fetchOptions('/api/character-creation/genders/', displayNameOf),
  pronouns: () => fetchOptions('/api/character-creation/pronouns/', displayNameOf),
  species: () => fetchOptions('/api/character-creation/species/', nameOf),
  heritage: () => fetchOptions('/api/character-sheets/heritages/', nameOf),
  origin_realm: () => fetchOptions('/api/realms/', nameOf),
  family: () => fetchOptions('/api/roster/families/', nameOf),
  tarot_card: () => fetchOptions('/api/character-creation/tarot-cards/', nameOf),
} as const;

export type StaffChoiceField = keyof typeof STAFF_CHOICE_SOURCES;

/** One id/name a staff row editor picks from (#4221). */
export interface StaffOption {
  id: number;
  name: string;
}

/** `GET /api/character-sheets/{id}/staff-options/`: what the row editors pick from. */
export interface StaffOptions {
  stats: StaffOption[];
  skills: StaffOption[];
  specializations: StaffOption[];
  distinctions: StaffOption[];
  form_traits: (StaffOption & { options: StaffOption[] })[];
  beginnings: StaffOption[];
  paths: StaffOption[];
  beings: StaffOption[];
  marking_regions: StaffChoice[];
  marking_kinds: StaffChoice[];
  enemy_kinds: StaffChoice[];
  enemy_degrees: StaffChoice[];
  enemy_power_tiers: StaffChoice[];
}

/** A fixed choice (a TextChoices member) a staff row editor offers. */
export interface StaffChoice {
  value: string;
  label: string;
}

export async function fetchStaffOptions(sheetId: number): Promise<StaffOptions> {
  const res = await apiFetch(`/api/character-sheets/${sheetId}/staff-options/`);
  if (!res.ok) await throwApiError(res, 'Failed to load the choices.');
  return (await res.json()) as StaffOptions;
}

/** The staff row actions (#4221); each answers with the refreshed sheet payload. */
export type StaffRowAction =
  | { path: 'staff-stats'; method: 'PATCH'; body: { stats: Record<string, number> } }
  | {
      path: 'staff-skills';
      method: 'PATCH';
      body: { skills?: Record<string, number>; specializations?: Record<string, number> };
    }
  | { path: 'staff-distinctions'; method: 'POST'; body: { distinction: number; rank?: number } }
  | {
      path: 'staff-distinction';
      method: 'PATCH';
      body: { character_distinction: number; rank?: number };
    }
  | {
      path: 'staff-form';
      method: 'PATCH';
      body: { values?: Record<string, number>; descriptors?: Record<string, string> };
    }
  | { path: 'staff-beginnings'; method: 'PUT'; body: { beginnings: number } }
  | { path: 'staff-path'; method: 'PATCH'; body: { path?: number | null; level?: number } }
  | {
      path: 'staff-worship';
      method: 'PUT';
      body: { public_being: number | null; secret_being: number | null };
    }
  | {
      path: 'staff-glimpse-memory';
      method: 'PUT';
      body: { memory: CharacterSheetAura['glimpse_memory'] };
    }
  | {
      path: 'staff-markings';
      method: 'POST';
      body: { body_region: string; kind: string; name: string; description?: string };
    }
  | { path: 'staff-marking-remove'; method: 'PATCH'; body: { marking: number } }
  | {
      path: 'staff-introductions';
      method: 'POST';
      body: { kind: string; title: string; body: string };
    }
  | {
      path: 'staff-enemy';
      method: 'PUT';
      body: {
        kind: string;
        degree: string;
        figure_name?: string;
        power_tier?: string;
        price?: number;
        why?: string;
        public_line?: string;
      };
    }
  | { path: 'staff-vitals'; method: 'POST'; body: Record<string, never> }
  | { path: 'staff-magic'; method: 'POST'; body: StaffMagicBody }
  | {
      path: 'staff-kinship';
      method: 'POST';
      body: { node?: number | null; family?: number | null };
    }
  | { path: 'staff-residence'; method: 'POST'; body: { room_profile: number } }
  | { path: 'staff-property'; method: 'POST'; body: { profile?: number | null } }
  | { path: 'staff-house-claim'; method: 'POST'; body: { claim: number } }
  | { path: 'staff-vacancy'; method: 'POST'; body: { vacancy: number } }
  | { path: 'staff-reputation'; method: 'PUT'; body: { organization: number; value: number } }
  | { path: 'staff-personas'; method: 'POST'; body: { name: string } }
  | {
      path: 'staff-persona';
      method: 'PATCH';
      body: { persona: number; name?: string } & Partial<Record<GuiseField, string>>;
    }
  | { path: 'staff-persona-remove'; method: 'POST'; body: { persona: number } }
  | {
      path: 'staff-titles';
      method: 'POST';
      body: { persona: number; reward?: number | null; legend_entry?: number | null };
    }
  | { path: 'staff-title-remove'; method: 'POST'; body: { title: number } }
  | { path: 'staff-noble-title'; method: 'POST'; body: { title: number } }
  | {
      path: 'staff-tie-labels';
      method: 'POST';
      body: { other: number; direction: StaffTieDirection; type: number; awareness: string };
    }
  | {
      path: 'staff-tie-label';
      method: 'PATCH';
      body: { label: number; new_type?: number | null; awareness?: string; end?: boolean };
    }
  | {
      path: 'staff-tie';
      method: 'PATCH';
      body: { other: number; direction: StaffTieDirection; summary?: string; tier?: number };
    }
  | {
      path: 'staff-covenant-roles';
      method: 'POST';
      body: { covenant: number; covenant_role: number; rank?: number | null };
    }
  | {
      path: 'staff-covenant-role';
      method: 'PATCH';
      body: {
        membership: number;
        covenant_role?: number;
        rank?: number;
        engaged?: boolean;
        as_secondary?: boolean;
        end?: boolean;
      };
    }
  | {
      path: 'staff-mentor-bonds';
      method: 'POST';
      body: { covenant: number; other: number; as_mentor: boolean };
    }
  | { path: 'staff-mentor-bond-end'; method: 'POST'; body: { bond: number } };

/** `GET .../staff-group-options/?character=` (#4229): what piece E's editors pick from. */
export interface StaffGroupOptions {
  characters: StaffOption[];
  faces: StaffOption[];
  relationship_types: StaffOption[];
  awareness: StaffChoice[];
  tiers: StaffOption[];
  title_rewards: StaffOption[];
  deeds: StaffOption[];
  noble_titles: StaffOption[];
  covenants: (StaffOption & { roles: StaffOption[]; ranks: StaffOption[] })[];
}

export async function fetchStaffGroupOptions(
  sheetId: number,
  character: string
): Promise<StaffGroupOptions> {
  const params = new URLSearchParams();
  if (character) params.set('character', character);
  const res = await apiFetch(`/api/character-sheets/${sheetId}/staff-group-options/?${params}`);
  if (!res.ok) await throwApiError(res, 'Failed to load the choices.');
  return (await res.json()) as StaffGroupOptions;
}

/** `GET .../staff-estate-options/?room=` (#4226): what piece D's editors pick from. */
export interface StaffEstateOptions {
  open_positions: StaffOption[];
  families: StaffOption[];
  rooms: StaffOption[];
  grant_profiles: StaffOption[];
  house_claims: StaffOption[];
  vacancies: StaffOption[];
  organizations: StaffOption[];
}

export async function fetchStaffEstateOptions(
  sheetId: number,
  room: string
): Promise<StaffEstateOptions> {
  const params = new URLSearchParams();
  if (room) params.set('room', room);
  const res = await apiFetch(`/api/character-sheets/${sheetId}/staff-estate-options/?${params}`);
  if (!res.ok) await throwApiError(res, 'Failed to load the choices.');
  return (await res.json()) as StaffEstateOptions;
}

/** `POST .../staff-magic/` (#4224): a giftless sheet's starting magic, as CG would write it. */
export interface StaffMagicBody {
  tradition: number;
  gift: number;
  techniques: number[];
  resonance: number;
  glimpse?: string;
}

/** `GET .../staff-magic-options/?tradition=&gift=`: what Grant magic offers so far. */
export interface StaffMagicOptions {
  traditions: StaffOption[];
  gifts: StaffOption[];
  techniques: StaffOption[];
  resonances: StaffOption[];
  technique_limit: number;
}

export async function fetchStaffMagicOptions(
  sheetId: number,
  tradition: string,
  gift: string
): Promise<StaffMagicOptions> {
  const params = new URLSearchParams();
  if (tradition) params.set('tradition', tradition);
  if (gift) params.set('gift', gift);
  const res = await apiFetch(`/api/character-sheets/${sheetId}/staff-magic-options/?${params}`);
  if (!res.ok) await throwApiError(res, 'Failed to load the choices.');
  return (await res.json()) as StaffMagicOptions;
}

export async function runStaffRowAction(
  sheetId: number,
  request: StaffRowAction
): Promise<CharacterSheetPayload> {
  const res = await apiFetch(`/api/character-sheets/${sheetId}/${request.path}/`, {
    method: request.method,
    body: JSON.stringify(request.body),
  });
  if (!res.ok) await throwApiError(res, 'The change was not saved.');
  return (await res.json()) as CharacterSheetPayload;
}
