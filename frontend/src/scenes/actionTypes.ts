// ---------------------------------------------------------------------------
// Legacy scene action types (now slimmed — fetchSceneActions has been removed)
// ---------------------------------------------------------------------------

import type { CheckCardData } from '@/checks/types';
import type {
  CastResonanceOption,
  PowerLedger,
  TechniqueEffectSummary,
  TechniqueForm,
} from '@/magic/types';
import type { CheckContextFields } from '@/quirks/types';

export interface TechniqueOption {
  id: number;
  name: string;
  capability_type: string;
  capability_value: number;
}

// ---------------------------------------------------------------------------
// Unified actions endpoint types — GET /api/actions/characters/<id>/available/
// ---------------------------------------------------------------------------

export interface ActionCheckType {
  id: number;
  name: string;
}

export interface ActionTemplateMinimal {
  id: number;
  name: string;
  /** Default audience routing for the action's result echo (#903). */
  default_delivery: string;
}

export interface ActionRef {
  backend: string;
  challenge_instance_id: number | null;
  approach_id: number | null;
  technique_id: number | null;
  registry_key: string | null;
  clash_id?: number | null;
  clash_action_slot?: string | null;
  /** Destination position PK — present on move_to_position registry actions (#532). */
  position_id?: number | null;
  /** Blueprint PK — present on set_the_stage registry actions (#1017). */
  blueprint_id?: number | null; // #1017
  /** Feature PK — present on perform_stunt registry actions (#4675). */
  feature_id?: number | null;
  /** WORLD_INTERACTION target identity (#2503). */
  application_id?: number | null;
  target_object_id?: number | null;
  /** Sent instead of the object id for a character under another face (#5403). */
  target_persona_id?: number | null;
}

// ---------------------------------------------------------------------------
// Inline shape carried by PlayerAction — target spec and enhancements
// ---------------------------------------------------------------------------

export interface TargetFilters {
  in_same_scene: boolean;
  exclude_self: boolean;
  must_be_conscious: boolean;
}

export interface TargetSpec {
  kind: string;
  cardinality: string;
  filters: TargetFilters;
}

export interface SoulfrayWarningData {
  stage_name: string;
  stage_description: string;
  has_death_risk: boolean;
  /** Anima the cast costs beyond what she has (#5397); 0 when it only names her current stage. */
  anima_shortfall?: number;
  /** The server's one sentence for that shortfall; empty when there is none. */
  shortfall_line?: string;
  /** How dire the stage's risk of losing the character reads (#5424); null when it has none. */
  loss_risk?: 'risk' | 'high' | null;
  /** The server's one line for that risk; empty when the stage cannot lose the character. */
  loss_risk_line?: string;
}

export interface AvailableEnhancement {
  technique_id: number;
  technique_name: string;
  effective_cost: number;
  soulfray_warning: SoulfrayWarningData | null;
}

/**
 * A Fury tier: a preset amount of control surrendered for the rest of the engagement
 * (#1543, #4738). Mirrors the backend FuryTierOption serializer shape.
 */
export interface FuryTierOption {
  id: number;
  name: string;
  depth: number;
  control_surrendered: number;
  is_berserk: boolean;
  /** The most intensity the tier can buy (best authored share), no strength scaling. Server-side. */
  full_intensity: number;
}

/** The most one Fury tier can buy at one resonance's strength (#4738, #5124). */
export interface FuryResonanceTierIntensity {
  tier_id: number;
  full_intensity: number;
}

/**
 * A resonance the character can give in to for a combat-cast technique (#5124).
 * Mirrors the backend FuryResonanceOption serializer shape.
 */
export interface FuryResonanceOption {
  id: number;
  name: string;
  /** The kindled strength's name, the word the player reads. */
  strength_name: string;
  /** The control roll's name for the player, e.g. "Composure". */
  control_check_name: string;
  /** Pre-computed depth cap its strength allows, used for client-side tier gating. */
  provocation_cap: number;
  /** Per tier, the full-share intensity scaled by this resonance's strength. */
  tier_full_intensities: FuryResonanceTierIntensity[];
  /** The weakest strength's name, for "A faint passion goes only as far as ...". */
  weakest_strength_name: string;
  /** The deepest step the weakest strength reaches; blank when it reaches none. */
  weakest_depth_name: string;
}

export type ActionCategory = 'physical' | 'social' | 'mental';

export interface PlayerAction {
  backend: string;
  display_name: string;
  description: string;
  check_card: CheckCardData | null;
  prerequisite_met: boolean;
  prerequisite_reasons: string[];
  check_type: ActionCheckType;
  action_template: ActionTemplateMinimal | null;
  ref: ActionRef;
  target_spec: TargetSpec | null;
  enhancements: AvailableEnhancement[];
  /** Physical/social/mental arena (#614). Optional on this hand-written mirror;
   *  the API always supplies it (possibly null) for technique actions. */
  action_category?: ActionCategory | null;
  /**
   * Reach constraint for target selection (#532). Values: "same" | "adjacent" | "any" | null.
   * null / "any" → no restriction; "same" → must share a position; "adjacent" → same or neighbouring.
   */
  reach?: string | null;
  /**
   * Guardian-declaration flavor for combat-cast techniques (#2207). Values:
   * "barrier" | "blink" | "redirect" | null. null → the technique carries no
   * protective reactive-trigger handler, so it can't be offered as a Guard
   * declaration's protective technique.
   */
  protective_flavor?: string | null;
  /**
   * Flat reactive anima fee of the technique's protective condition (#3573).
   * null / absent when the technique carries no protective reactive-trigger
   * handler (mirrors protective_flavor's null case).
   */
  reactive_anima_cost?: number | null;
  /**
   * Cast-time position-targeting shape for this technique (#2206). Hand-typed
   * mirror of the backend `position_target_shape` field (generated api.d.ts
   * was not regenerated for this feature — see Task 5 brief). "none" → no
   * position target; "single" → one destination position; "pair" → two
   * positions (e.g. an origin/destination pair).
   */
  position_target_shape?: 'none' | 'single' | 'pair';
  /**
   * Soulfray warning for combat-cast techniques that risk death (#1543).
   * null / absent → no death-risk warning applies.
   */
  soulfray_warning?: SoulfrayWarningData | null;
  /** Available fury commitment tiers for combat-cast techniques (#1543). */
  available_fury_tiers?: FuryTierOption[];
  /** Resonances the character can give in to, whose strength caps the fury tier (#5124). */
  eligible_fury_resonances?: FuryResonanceOption[];
  /** The resonances a combat cast may be worked in (#5231); see `CastableTechnique.resonance_options`. */
  cast_resonance_options?: CastResonanceOption[];
  /**
   * Whether this technique is a readied ultimate for the current Audere/Audere
   * Majora combat declaration (#4098). Only ever true inside a COMBAT
   * engagement while the reveal holds — undefined/false everywhere else.
   */
  is_ultimate?: boolean;
  /** Movement option, including blocked crossings that use the challenge backend. */
  is_movement?: boolean;
  /**
   * What a combat cast would run at for this character right now (#4799): runtime
   * intensity and control and the anima cost they make, computed server-side.
   * null / absent for anything that is not a combat cast.
   */
  cast_preview?: CastPreview | null;
  /**
   * A weapon technique (#5026): it is cast into a Strike from the Strike's "Enchant with"
   * row, never declared on its own. Absent / false for every other action.
   */
  enchants_strike?: boolean;
  /** The damage types a weapon technique adds to a Strike ("fire"), once each. */
  enchant_damage_types?: string[];
  /**
   * A technique tagged Mend (#5436): aimed at an ally, the combat screen lists the ally's
   * wounds so the healer names the one it mends. Absent / false for every other action.
   */
  mends?: boolean;
  /**
   * The volatile objects in the fight's room this cast can be aimed at (#4154), one "Set off"
   * target row each. Empty or absent for any other action.
   */
  volatile_object_options?: VolatileObjectOption[];
  /**
   * The object a challenge or world-interaction action is aimed at (#4154): how the combat
   * screen tells a "Set off" action from any other. Null or absent when it has no object.
   */
  target_object_id?: number | null;
  /** The face that target wears, when the viewer is sent no number for it (#5403). */
  target_persona_id?: number | null;
}

/** A volatile object a cast can be aimed at (#4154), from the technique's action. */
export interface VolatileObjectOption {
  /** Null for a character the viewer is sent only the face of (`persona_id`, #5403). */
  object_id: number | null;
  persona_id?: number | null;
  object_name: string;
  position_id: number;
  position_name: string;
}

export interface CastPreview {
  intensity: number;
  control: number;
  effective_anima_cost: number;
  /** The Soulfray stage this cast's anima shortfall would leave her in (#5397); null with none. */
  soulfray_warning?: SoulfrayWarningData | null;
  /**
   * Where she stands (#5018): the conjuring of her gift's substance this cast makes, its
   * power line, and any surroundings restriction the room fails. Shown under the cost.
   */
  surroundings?: SurroundingsLine[];
}

/** One line a cast card shows about where she stands (#5018). */
export interface SurroundingsLine {
  /** heading | source | power | conjure | blocked | needs | hint */
  kind: string;
  text: string;
  /** Signed points (source), signed power (power), or the penalty (needs). */
  amount: number;
  anima: number;
  /** A conjuring line's right-hand cost; empty for the other kinds. */
  detail: string;
  /**
   * A place hint's stage (#3771), which colours it: first | second | fortified. Null or
   * absent on every other line.
   */
  stage?: string | null;
}

/** One gift whose substance she can conjure with no technique, priced now (#5018). */
export interface ConjureOffer {
  gift_id: number;
  label: string;
  effective_cost: number;
  already_present: boolean;
  can_conjure: boolean;
  cost_line: string;
  /** "Anima: 18 · after: 15". */
  balance_line: string;
}

/**
 * One person the character can see here, by the face worn: a row of the scene picker's list
 * (GET /api/actions/characters/<id>/people-here/). The server lists it by the rule a typed
 * name is found by, so a concealed character is absent.
 */
export interface PersonHere {
  persona_id: number;
  name: string;
}

export interface PlayerActionsResponse {
  count: number;
  next: string | null;
  previous: string | null;
  results: PlayerAction[];
}

/** One wagered stake in a stakes-contract summary (#1770 pillar 9). */
export interface StakeSummaryEntry {
  id: number;
  player_summary: string;
  severity: number;
  severity_label: string;
}

/**
 * Beat-level stakes summary shown at commit surfaces (#1770 pillar 9).
 * What is wagered is visible; branch contents are never included.
 */
export interface StakesSummary {
  declared_risk: string;
  effective_risk: string;
  is_ready: boolean;
  stakes: StakeSummaryEntry[];
}

/** A boon's money/material sum tier (#2540) — relative to the target, never raw coppers. */
export type BoonSumTier = 'minor' | 'fair' | 'great';

/** What a Boon asks for (#2540, #2540 slice 3). */
export type BoonKind = 'money' | 'held_item' | 'vault_item' | 'deed' | 'material';

/**
 * Registry keys for every Boon ask flavor (#2540 slice 3): the base structured ask
 * plus its con/charm/menace siblings. They share the same structured-ask gate (the
 * target-confirm step must hold open for the ask form instead of committing) and the
 * same consent category server-side — mirrors `BOON_ACTION_KEYS` in
 * `world.scenes.boon_services`.
 */
export const BOON_ACTION_KEYS: readonly string[] = [
  'boon',
  'boon_con',
  'boon_charm',
  'boon_menace',
];

/**
 * The structured-ask payload on a boon dispatch (#2540). MATERIAL asks (#2540
 * slice 3) carry a `material_category_id` + `sum_tier` (reusing money's labels) —
 * but never a raw amount; no computed value is ever shown for material asks.
 */
export interface BoonAskPayload {
  kind: BoonKind;
  sum_tier?: BoonSumTier;
  item_instance_id?: number;
  deed_text?: string;
  material_category_id?: number;
}

/** The ask riding a pending request — what the defender is being asked for (#2540). */
export interface BoonReadPayload {
  kind: BoonKind;
  sum_tier: BoonSumTier | '';
  /** Concrete coppers frozen at ask time (money asks only; always 0 for material). */
  amount: number;
  item_name: string | null;
  deed_text: string;
  /** Crafting category name (material asks only) — #2540 slice 3. */
  material_category_name: string | null;
}

/** One money-sum option against a specific target: 'Fair (200 coppers)' (#2540). */
export interface BoonSumOption {
  tier: BoonSumTier;
  label: string;
  coppers: number;
}

/**
 * One entry of the STATIC public material-category picker (#2540 slice 3) — NEVER
 * filtered by the target's actual holdings (that would leak wealth OOC; an ask
 * against an empty bucket is instead honestly refused at request-creation time).
 */
export interface BoonMaterialCategory {
  id: number;
  name: string;
}

/**
 * One of the asker's pointer-known items relevant to a specific target (#2540
 * slice 3, 2026-08-27 exact-pointer ruling) — computed server-side from the
 * asker's OWN pointers (clues/codex/secrets), NEVER a browse of the target's
 * actual holdings. `source` distinguishes an item the target physically holds
 * from one sitting in a vault the target can withdraw from.
 */
export interface BoonPointerItem {
  item_instance_id: number;
  name: string;
  source: 'held' | 'vault';
}

/** The full boon-options read (#2540, #2540 slice 3) — the ask UI's display seam. */
export interface BoonOptions {
  sum_tiers: BoonSumOption[];
  material_categories: BoonMaterialCategory[];
  pointer_items: BoonPointerItem[];
}

/** Mirrors SceneActionRequestSerializer's FLAT payload (#892 — keep in sync). */
export interface ActionRequest {
  id: number;
  /** Persona pk — the serializer emits the FK id, not a nested object. */
  initiator_persona: number;
  initiator_name: string;
  action_key: string;
  /** The registry's player-facing name for the action (#5363). */
  action_name: string;
  technique: number | null;
  technique_name: string | null;
  /** Risk level of the encounter accepting this hostile cast would join (#777). */
  combat_risk_level?: string | null;
  /** Stakes summaries for staked beats behind the gating encounter (#1770). */
  combat_stakes?: StakesSummary[] | null;
  /** The structured ask on a boon request (#2540) — null for every other action. */
  boon?: BoonReadPayload | null;
  /** True when an NPC-started contested action leaves the target only a resist roll (#4418). */
  resist_only: boolean;
  /** Name of the check the target rolls to resist; null when not resist-only (#4418). */
  resist_check_name: string | null;
  /** What an Anima ritual will do to the partner's fatigue; blank for anything else (#5181). */
  ritual_partner_effect?: string;
  /** What the initiator says the action is for, the tail of `attempt_line`; blank for none (#5381). */
  aim?: string;
  /** The server's sentence: "<Initiator> is trying to <act> <target>[ <aim>]." (#5381). */
  attempt_line?: string;
  created_at: string;
}

/**
 * One row in the account-wide consent-request inbox
 * (`GET /api/action-requests/?status=pending&role=incoming`, #2166).
 *
 * A narrower slice of SceneActionRequestSerializer's FLAT payload than
 * `ActionRequest` above — this is used OUTSIDE a scene context (the
 * app-root `ConsentAttentionNotifier`), so unlike `ActionRequest` it needs
 * `scene` (to route navigation) and `target_persona`/`target_name` (the
 * scene-scoped ConsentPrompt already knows the target is "me").
 */
export interface IncomingConsentRequest {
  id: number;
  scene: number;
  /** Persona pk being addressed. Null only for area actions/standalone casts (never PENDING+targeted). */
  target_persona: number | null;
  target_name: string;
  initiator_name: string;
  action_key: string;
  action_name: string;
  technique_name: string | null;
  created_at: string;
}

export interface CheckResultData {
  outcome: string;
  success_level: number;
}

export interface ConsequenceData {
  label: string;
  outcome_tier: string;
}

export interface AppliedEffectData {
  type: string;
  condition?: string;
  duration?: string;
}

/** One line about a place that tests a cast (#3771), and how the cast card draws it. */
export interface PlaceLineData {
  text: string;
  card_style: 'plain' | 'strong' | 'muted' | 'gain' | 'harm';
}

export interface TechniqueResultData {
  confirmed: boolean;
  anima_spent: number;
  soulfray_stage: string | null;
  mishap_label: string | null;
  /** What conjuring her gift's substance took on this cast (#5018), if anything. */
  substance_conjuring?: SubstanceConjuringData | null;
  /**
   * What an unsettled caster is told about her focus on this cast (#5123), the sentences
   * telnet prints; empty when she was settled.
   */
  focus_lines?: string[];
  /**
   * What the caster is told about her resist of a place that tests this cast (#3771), the
   * sentences telnet prints, each with its card style; empty when nothing tested it.
   */
  place_lines?: PlaceLineData[];
  /**
   * What the caster's affinity check made the cast worth (#5308), the sentence telnet prints,
   * for example "Your Villainy check made it worth 130 percent."; empty when nothing changed.
   */
  worth_line?: string;
  /**
   * The sentences about the Abyss past the safe amount (#5347), the ones telnet prints: how far
   * past safe she went, then one line for each place the surplus landed. Empty when the cast
   * had no surplus. Hand-typed: `TechniqueResultSerializer` is not in `api.d.ts`.
   */
  containment_lines?: string[];
  /**
   * The outcome tier the containment roll landed in (#5347), for example "Partial Success";
   * empty when the cast made no containment roll. Hand-typed like `containment_lines`.
   */
  containment_outcome?: string;
  /**
   * The cast's power as rows (#5347), one per part, for example Technique 18, Pull +4, Burned
   * Cruelty +10, Abyssal edge +3; empty when it has none. Hand-typed like `containment_lines`.
   */
  power_parts?: PowerPartData[];
  /** The sum of `power_parts` (#5347). */
  power_total?: number;
}

export interface PowerPartData {
  label: string;
  value: number;
}

export interface SubstanceConjuringData {
  label: string;
  anima: number;
  /** Why nothing was conjured: no_place, or empty. */
  blocked: string;
}

export interface ActionResolutionStepData {
  step_label: string;
  check_outcome: string;
  consequence_id: number | null;
}

export interface ActionResolutionData {
  current_phase: string;
  main_result: ActionResolutionStepData | null;
  gate_results: ActionResolutionStepData[];
}

export interface AnimaRecoveryData {
  recovered: number;
  soulfray_reduced: number;
  new_pool: number;
  /** Anima of `recovered` the Chosen's patron added; 0 or absent when it added none. */
  patron_bonus?: number;
  patron_name?: string;
}

export interface ActionResultData {
  interaction_id: number;
  action_key: string | null;
  action_resolution: ActionResolutionData;
  technique_result: TechniqueResultData | null;
  technique_name: string | null;
  /** @deprecated Use action_resolution.main_result instead */
  check_result: CheckResultData | null;
  /** @deprecated Use technique_name instead */
  selected_consequence: ConsequenceData | null;
  applied_effects: AppliedEffectData[];
  /** Present when an anima ritual resolves; absent for all other action types. */
  anima_recovery?: AnimaRecoveryData;
  /** Set when this action moved a persona-bearing NPC's affection (#2158). */
  progress?: import('@/components/ChallengeMeter').MeterView | null;
  disposition_message?: string | null;
}

export interface ActionRequestResponse {
  status: 'pending' | 'resolved';
  request_id?: number;
  result?: ActionResultData;
  /**
   * Honest-unavailability refusal (#2540 slice 3) — present (`true`) only on the
   * 200 shape `SceneActionRequestViewSet.create` returns for a well-formed MATERIAL
   * boon ask the target's bucket is empty of. No `SceneActionRequest` row was
   * created; `detail` carries the diegetic refusal text (e.g.
   * `BOON_MATERIAL_REFUSAL_TEXT`) that MUST reach the player — see
   * `performAction.onSuccess` in `ActionPanel.tsx`.
   */
  boon_refused?: boolean;
  /** Refusal text accompanying `boon_refused: true`. */
  detail?: string;
}

export interface ActionAttachmentInfo {
  actionKey: string;
  name: string;
  target?: string;
  requiresTarget: boolean;
  techniqueId?: number;
  targetPersonaId?: number;
  /** Whether the server charges a thread pull declared on this action (`takesThreadPull`). */
  takesPull?: boolean;
  /** Whether the action can say what it is for (`takesAim`, #5381). */
  takesAim?: boolean;
}

/**
 * What the composer sends with an attached action once its pose is accepted (#5381): the
 * context of its roll and the fields of its set-up (effort, thread pull, aim), the same
 * ones the action panel's set-up card sends.
 */
export type AttachedActionFields = CheckContextFields & {
  effort_level?: string;
  aim?: string;
  pull?: CastPullRequestBody;
  /**
   * Who is told the result: "whisper" or "table_talk" for an action written in that mode,
   * so the result never reaches more people than the line it went with. Absent otherwise,
   * and the action's own default applies.
   */
  delivery?: string;
};

export interface Place {
  id: number;
  name: string;
  description: string;
  /**
   * Whether one of the viewer's own personas is currently present at this
   * place (#2156). Served by `PlaceSerializer.viewer_is_present` — hand-typed
   * here because the generated `api.d.ts` from Task 1 doesn't carry it yet
   * (schema regen deferred to Task 8).
   */
  viewer_is_present: boolean;
}

// ---------------------------------------------------------------------------
// Speaker queue types (#2356)
// ---------------------------------------------------------------------------

export interface SpeakerQueueEntry {
  id: number;
  persona: number;
  persona_name: string;
  position: number;
  joined_at: string;
}

export interface SpeakerQueue {
  id: number;
  room: number;
  scene: number | null;
  is_active: boolean;
  opened_by: number | null;
  opened_by_name: string;
  opened_at: string;
  closed_at: string | null;
  entries: SpeakerQueueEntry[];
}

// ---------------------------------------------------------------------------
// Tavern games types (#3292)
// ---------------------------------------------------------------------------

export interface TavernGame {
  id: number;
  name: string;
  rules_blurb: string;
  min_ante: number;
  max_ante: number;
  resolution_kind: string;
  is_active: boolean;
}

export interface GameSeat {
  id: number;
  persona: number;
  persona_name: string;
  ante_paid: number;
  roll_result: number | null;
  seated_at: string;
}

export interface GameSession {
  id: number;
  place: number;
  place_name: string;
  game: number;
  game_name: string;
  state: 'open' | 'resolved' | 'abandoned';
  ante: number;
  pot: number;
  opened_by: number;
  opened_at: string;
  resolved_at: string | null;
  seats: GameSeat[];
}

// ---------------------------------------------------------------------------
// Standalone technique cast types
// ---------------------------------------------------------------------------

/**
 * A technique the persona can cast standalone.
 * Mirrors the CastableTechniqueSerializer shape from the backend.
 */
export interface CastableTechnique {
  id: number;
  name: string;
  /** Prose description (#2898) — previously absent from this list entirely. */
  description: string;
  anima_cost: number;
  tier: number;
  intensity: number;
  control: number;
  /** True if casting this against another PC will seed/feed a combat encounter. */
  hostile: boolean;
  /** Cardinality of target selection: "self" | "single" | "area" | "filtered_group". */
  target_type: string;
  /** Positional reach constraint: "same" | "adjacent" | "any". */
  reach: string;
  /** Target picker spec — null for SELF-targeting techniques. */
  target_spec: TargetSpec | null;
  /** The shared effect block (#2898) — cost, reach, targeting, hostility, plain-words summary. */
  effect_summary: TechniqueEffectSummary;
  /**
   * The forms of this technique the caster can work right now (#2901): the base
   * form plus each unlocked resonance-specialized one. Always at least one
   * entry, exactly one of which is `is_default`. Locked forms are omitted here
   * (the character sheet shows those); pick one by sending its `resonance_id`
   * as `preferred_resonance_id`, or the base form via `use_base_form`.
   */
  forms: TechniqueForm[];
  /**
   * The resonances this cast may be worked in (#5231), one per resonance on the Gift's thread:
   * which is the caster's usual, which are kindled, which is stronger and which adds
   * corruption. Pick one by sending its `resonance_id` as `preferred_resonance_id`.
   */
  resonance_options?: CastResonanceOption[];
  /**
   * Flat reactive anima fee of this technique's protective condition (#3573).
   * null when the technique carries no protective reactive-trigger handler.
   */
  reactive_anima_cost?: number | null;
  /** The cast as it would run here and now (#5018): cost with any conjuring, and lines. */
  cast_preview?: CastPreview | null;
}

export interface CastPullRequestBody {
  tier: 1 | 2 | 3;
  /** The threads may mix resonances; each is paid from its own (#5066). */
  thread_ids: number[];
  /**
   * Thread id -> the resonance id paying for that thread (#5123). A thread left out is
   * paid by its leading resonance.
   */
  payers?: Record<number, number>;
  /** The burn parts (#5347): one entry per resonance burned. */
  burn?: { resonance_id: number; points: number }[];
}

export interface CastRequestBody extends CheckContextFields {
  scene: number;
  initiator_persona: number;
  technique_id: number;
  target_persona?: number | null;
  /** For FILTERED_GROUP casts: the subset of personas selected by the player. */
  target_persona_ids?: number[];
  pull?: CastPullRequestBody;
  /** Cast the unspecialized base form (#1581) — telnet's `cast <tech> base`. */
  use_base_form?: boolean;
  /**
   * Work the form specialized to this resonance (#2901) — telnet's
   * `cast <tech> variant=<resonance>`. Omit for the default form.
   */
  preferred_resonance_id?: number | null;
  /**
   * The caster's explicit consent (#3573) to hold a ward-bearing cast's
   * protective condition alive past zero anima via Soulfray. Only meaningful
   * when the cast technique's reactive_anima_cost is non-null. Defaults to
   * unconsented server-side when omitted.
   */
  soulfray_consented?: boolean;
}

/** Immediate-path cast result (EnhancedSceneActionResultSerializer). */
export interface CastResultPayload {
  action_key: string;
  power_ledger: PowerLedger | null;
  action_resolution: ActionResolutionData;
  technique_result: TechniqueResultData | null;
  /** Present when an anima ritual resolves; absent for all other action types. */
  anima_recovery?: AnimaRecoveryData;
}

export interface CastResponse {
  /** The created SceneActionRequest id. */
  id: number;
  status: string;
  /** Present only on the immediate path. */
  result?: CastResultPayload;
  /** Narrator OUTCOME pose id (immediate path). */
  outcome_interaction?: number;
  /**
   * ACTION interaction id whose persisted ledger backs the gated
   * action-outcome-details endpoint. For the in-response ledger data,
   * read `result.power_ledger` instead.
   */
  action_interaction?: number | null;
  /**
   * Present when this cast seeded or joined a CombatEncounter
   * (`action_views.py:601-605`). Absent for casts that don't touch combat.
   */
  encounter?: { id: number; status: string };
}

// Mirrors SceneActionTargetSerializer (#1177). Kept in sync with the backend.
export interface PendingActionTarget {
  action_target_id: number;
  action_request_id: number;
  target_persona_id: number;
  status: string;
  initiator_persona: number;
  initiator_name: string;
  scene: number;
  action_key: string;
  action_name: string;
  action_template: number | null;
  technique: number | null;
  technique_name: string | null;
  pose_text: string;
  combat_risk_level?: string | null;
  /** Stakes summaries for staked beats behind the gating encounter (#1770). */
  combat_stakes?: StakesSummary[] | null;
  /** True when an NPC-started contested action leaves only a resist roll (#4418). */
  resist_only: boolean;
  resist_check_name: string | null;
  /** What an Anima ritual will do to the partner's fatigue; blank for anything else (#5181). */
  ritual_partner_effect?: string;
  created_at: string;
}
