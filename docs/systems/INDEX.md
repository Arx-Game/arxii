# Arx II Systems Index

[Challenge meters](challenge-meters.md) covers staff presets, live ownership and progress in scenes and combat.

> Quick reference for AI agents and developers. For each system: what it does,
> key models, key functions/methods, and what it connects to.
>
> **For detailed documentation**, follow the links to individual system docs.

---

## Game Systems

### Events

Scheduled gatherings (`world/events`): an `Event` in a room, its `EventHost` faces,
`EventInvitation`s and the lifecycle actions (`actions/definitions/events.py`), reached by
`/api/events/` and the `event` command. Starting one creates its scene with owners; an
invitation records who sent it, so a block or a mute hides it
(`invitations_not_hidden`, `invited_event_ids`, `is_event_host`). Details:
[scenes.md](scenes.md) "Events obey the invariant", [../roadmap/events.md](../roadmap/events.md).

### Magic

- **Abyssal places and room charge (#3771, ADR-3771-A, ADR-3771-B, ADR-3771-C, ADR-3771-D,
  ADR-3771-E):** a charge step (`ResonanceChargeStep`: `rank`, `name`, `starts_at`,
  `resist_difficulty_level`, `kindled_strength`, `added_share`, `failure_harm`, `botch_harm` (harm
  severities); a blank effect is off) names how charged a room is, and only a character who senses the charge reads the
  word (`services/resonance_charge.py`: `charge_rows_for`, `perceived_resonance_ids`,
  `reveal_charge`, `place_charge_step`, `place_resonance`, `place_share_percent`; `PrimumSighting`
  with `resonance` set; the `charge` block of `room_state`). An `AffinityInteraction` with a
  `place_condition` and `fortified_condition` makes a place test casts of its source affinity.
  `services/place_conditions.py` is the only writer of a character's stage (`place_tests`,
  `reconcile_place_conditions`, `reconcile_where_they_stand`, `resist`, `move_one_level`,
  `worsen`, `place_forced_burn`, `place_roll_for_cast`, `remember_shaken_off`, `shaken_off_in_scene`,
  `harm_from_place`, `resists_for_cast`, `settle_cast_place_resists`,
  `finish_place_resists`, `tell_place_resists`, `tell_condition_change`,
  `tell_treatment_eased`, `reset_place_stages_for_room`, `end_scene_place_stages`);
  `techniques.apply_place_second_stage` settles a cast outside `use_technique`; `SceneConditionStage`
  keeps the stage and the Break Free and Rally times for a scene, and
  `ConditionInstance.place_room` / `place_scene` mark what a place laid.
  `use_technique(deliberate=, prior_place_resists=, prior_worth_by_affinity=)` and
  `resist_place_for_affinities(before_rolling=, pull_only=)` roll the resist on casts and pulls;
  `conditions.services.place_cast_scope` limits a place condition's check modifiers to casts of its
  own affinity. Config: `ResonanceEnvironmentConfig.resist_check_type`, `resist_fatigue_cost`.
  Harm is the pairing's `AffinityInteraction.harm_condition`, applied at the step's harm severity;
  its authored `CONDITION_APPLIED` trigger calls `conditions.services.deal_condition_harm(*,
  payload, damage_type)`, which spends it and deals non-lethal damage. Break Free, both Rallies and treatments move one level. Details:
  [magic.md](magic.md) "Abyssal places and room charge".
- **Substances and Primum (#5018, #5125, ADR-5018, ADR-5125):** `Substance` is one shared
  staff-authored list that a major `Gift.substance` (null on a minor gift), a lair's
  `PlacePrimum`, a creature kind's `CreaturePrimum`, a Primum `ItemTemplate.primum_substance`
  and an item's `ItemSubstance` all point at; `SubstanceRelation` authors related and opposed
  pairs once. Tuning rows: `PrimumStep`, `SubstancePowerStep`, `HarvestOutcome`, and the
  `substance_*` and `harvest_*` columns on `ResonanceEnvironmentConfig`. Transient:
  `PrimumConjuring`, `PrimumSighting`. Services: `world/magic/services/primum.py`
  (`gift_substance`, `place_amount`, `step_for`, `cast_points`, `points_to_power`),
  `substance.py` (`plan_substance_conjuring`, `substance_power`, `apply_substance_plan`,
  `conjure_offers`, `mark_substance_present`, `clear_caster_substance`,
  `clear_scene_substance_marks`), `primum_perception.py` (`perceived_substance_ids`, `reveal`,
  `sensed_primum`, `clear_sightings`), `harvest.py` (`harvest_offers`, `harvest`),
  `substance_relations.py` (`relation_kinds_for`), and `world/items/services/primum_items.py`
  (`item_substance_rows`, `mint_primum_items`, `stamp_primum_substances`);
  `get_runtime_caster_stats` (`services/techniques.py`). Effect `EffectType.REVEAL_PRIMUM`.
  Actions `conjure_substance`, `stage_substance`, `gm_list_substances`, `harvest_primum`;
  telnet `conjure`, `stage present|absent`, `extract` (the field-food `harvest` is separate);
  REST `GET /api/action-requests/conjure-offers/`, the `primum` block of `room_state`, the
  combat opponent's `harvest_offers`, the item's `carries`; combat participant `conjure`.
  `Restriction.surroundings_stat/min/max` + `services/surroundings.py` (heavy named penalty,
  never a refusal). Spending Primum on a thread or a cast is `[ABSENT]` (not alpha). Details:
  [magic.md](magic.md) "Substances and Primum" and [items.md](items.md) "Crafting with
  Primum".
- **Technique marks (#5066, ADR-5066):** a technique's effect properties are its own
  `Technique.properties`, never its gift's resonances. `world/magic/services/technique_marks.py`:
  `effect_property_ids_by_technique` (read by capability sources, applications and clash
  opposition: `_get_technique_sources`, `world/combat/clash.py` `_technique_effect_property_ids`,
  `CharacterTechniqueHandler.effect_property_ids_for`); it also unions in the gift lineage's
  `Substance.property`, so every technique of a major gift always carries it (#5125) and
  nothing is ticked or stored. Capability sources
  carry their marks (`CapabilitySource.effect_property_ids`): a technique its own, a condition
  its template's and stage's (`_get_condition_sources`, one source per condition instance),
  a carried item its template's properties (`_get_item_sources`, #4445), trained ability,
  species and distinctions none; `source_matches_application`
  (`world/mechanics/services.py`) is the one match test for movement, dodging and challenge
  approaches.
- **Combat damage on levels (#5424):** an attack roll per target, then an impact roll against
  the target's toughness, then damage read from the per-level range and cut by
  `mitigation_percent`; built in `world/combat/services/damage_level.py` (`DamageGatherer`,
  `resolve_impact`, `toughness_level`, `npc_blow_damage`). The penetration contest, the
  damage budget columns, `DamageSuccessLevelMultiplier` and flat soak are removed (ADR-5424-B);
  `ignores_soak`, `resistance_shift` and `bypasses_wards` stay and now act on toughness levels
  and the barrier pool. The damage parts of one hit (a technique's typed profiles, an enchanted
  Strike's weapon part and typed parts) share one level: `DamageGatherer.part` gives each part's
  own size, and `DamageGatherer.levels` joins them into the hit's one level and the slice of its
  range each part takes. The hit's one impact roll meets the target's toughness averaged across
  the parts' damage types, each weighted by its slice (`hit_toughness`), so authoring order
  never changes the roll; mitigation and resistance stay per part. Details: [Combat Defense Composition](COMBAT_DEFENSES.md).

- **Magical skills (#4450, ADR-4450):** every magical roll adds skills staff choose in admin;
  no skill is named in code. `MagicActivity` (25 kinds of roll, with `THREAD_WEAVING` and `GIFT_LEARNING` for lessons, #4456) plus `MagicActivitySkill`
  (`activity`, `skill`, `weight`) map a roll to skills; `TechniqueStyle.skill` (the casting
  style's skill: a Gift's own style, else the caster's Path style, via
  `world/magic/services/casting_style.py`, #5002) and `Technique.skill` (override) set a cast's
  skill; `ConditionCategory.adds_loss_of_self_skills` marks the
  conditions whose resists add the `RESISTING_LOSS_OF_SELF` skills. Services in
  `world/magic/services/magic_skills.py`: `activity_skill_terms`, `technique_skill_term`,
  `technique_skill_term_for_path`, `cast_check_type(path, technique)`, `path_stat_terms`,
  `path_magic_skill`, `resolve_cast_check` / `resolve_cast_check_for_path` / `CastCheck`,
  `involved_trait_ids`, `cast_involved_trait_ids`;
  `loss_of_self_terms` in `world/conditions/services.py`. The terms ride the check engine's
  `extra_traits`; cast thread pulls include the traits the magic check rolls.
  **The magic check (#5394, ADR-5394):** a character with a Path rolls the shared "Magic Check"
  check type (`seeds_cast.get_magic_check_type()`, no trait row, no aspect row) with the technique
  skill and each stat on her Path (`Path.stats`) as terms; a character with no Path rolls the
  technique's template check. The personal check type is the anima ritual's only, and
  `get_character_cast_check` is gone. Character creation asks for no Anima Check. Three Required
  content probes list unmapped activities, casting styles in use with no skill (#5002) and
  active Paths whose stat count is not their stage number (`path-stat-counts`). Since #4547 the pickers offer and accept Magic skills
  only (`MAGIC_SKILL_CHOICES` in `world/magic/skill_choices.py`), no seeder names a skill for
  magic, and the `check-types-weight-no-magic-skill` probe lists check types that weight a
  Magic skill directly. Details: [magic.md](magic.md) "Magical skills".
- **Tradition training and Academy skill courses (#4457, ADR-4457-A; pool and fit #4659,
  ADR-4659-B):** a Tradition's schooling stance gives magical training points to spend on Magic
  skills at creation (the granted distinction's `magic_training_points` effect, read by
  `CharacterDraft.magic_training_pool`; the old `SchoolingLine.magic_skill_floor` column was dropped
  by migration 0298 with no carry, since production held no schooling lines, ADR-0237 "empty in
  production"). A Tradition's teaching fit
  (`world/magic/services/teaching_fit.py`: `teaching_fit`, `major_gift_for`, `gift_affinity_for`,
  `student_traits`, `student_fit` (the Academy's entry), `get_teaching_config`) comes from
  `TraditionGiftGrant` (favored Gifts) and `Tradition.favored_affinities` (compared with an
  `Affinity` row by foreign key: the picked Gift resonance's in character creation, the resonance on
  the student's Major Gift thread in the Academy), tuned by the `TraditionTeachingConfig`
  singleton. Fit adds a flat bonus to the pool only when the draft has some training, and eases
  Academy course checks; it never decides who may teach (that is the teacher rule below, #5326). The Gift stage validates `draft_data["magic_skills"]`
  against the pool and finalize writes it. Aura-based fit is #4672; the starting aura comes from the weighted resonance picks (#5123).
  `SCHOOLING_MAX_RANK_BY_STATE`
  (`character_creation/constants.py`) sets which states open which stances: LIVING_MASTERS up to
  rank 2, TEACHERS_GONE up to rank 1, SELF_TAUGHT none. CG skill points never buy a Magic skill or
  one of its specializations. A character catches up by use, weekly training with a mentor whose
  Tradition teaches the skill (no magical skill is learned by self-study, #5326), or an Academy
  `SKILL_COURSE` offer: `SkillCourseOfferDetails` and `SkillCourseEnrollment` in `npc_services`,
  the handler `run_skill_course_offer` (enroll once for coin and a Golden Hare, then rolled
  sessions at AP each, one per course per game week, development scaled by `TrainingOutcomeAward`,
  every refusal charging nothing). Trainer-menu price line: `OfferPrice`, `format_offer_price`,
  `InteractionOfferSerializer.price` (a course under a Tradition adds `teaching_line` and `fit_line`, and `outsider_line` for a student whose own Tradition does not teach its governed skill; `_course_terms` in `npc_services/effects.py` returns the fit ease that lowers the check difficulty and the outsider's added difficulty). `train_skill` and `points_to_next_boundary` in
  `world.skills.services`. `AcademyOfferApCostError` replaced `TrainOfferMisconfiguredError`;
  `_academy_for` is shared by TRAIN, the course and settle-obligation. Three Required content
  TUNING rows. Details: [magic.md](magic.md) "Tradition training and Academy skill courses".
- **Which Traditions teach which skills (#5326, ADR-5326):** no Magic-category skill is learned by
  self-study. `Tradition.taught_skills` (M2M `Skill`, reverse `teaching_traditions`, limited to the Celestial and
  Abyssal affinities' skills: Heroism and Villainy; Reflection is taught by every Tradition with no tick; a
  fighting style's skill is taught by the Traditions in `CombatStyle.taught_by`) and the rule module
  `world/magic/services/tradition_teaching.py` (`tradition_teaches`, `is_tradition_governed`, `is_outsider`,
  `TeachingContext`, `build_teaching_context`, `build_outsider_context`, `traditions_offered_in_creation`,
  `training_verdict` -> `TrainingVerdict.refusal`, `training_asking_refusal`, `mentor_acceptance_refusal`,
  `taught_affinity_skill_filter`, `taught_affinity_skill_names_by_tradition`; value types in
  `world/magic/types/tradition_teaching.py`) answer every question for creation, weekly training and
  courses. `create_training_allocation` / `update_training_allocation` refuse a Magic skill with no teacher and another of
  her own characters as mentor, and naming a mentor only asks her (nothing about her is checked). A mentor must
  agree (ruled 2026-11-28): `TrainingAllocation.mentor_accepted_at`, `world/skills/mentoring.py`
  (`accept_mentoring`, `decline_mentoring`, `stop_mentoring`, `mentoring_for_account`, `answerable_allocation_ids`),
  `AnswerMentoringAction`, telnet `train skill requests|accept|decline|stop` and the training viewset's `mentoring/`,
  `accept-mentoring/`, `decline-mentoring/` and `stop-mentoring/` routes; a mentor who has not agreed counts as no
  mentor. `process_weekly_training` asks again for every standing allocation and skips a stale one with one
  narrative line and no AP spent. A course in a governed skill is refused at authoring (`SkillCourseOfferDetails.clean`) and at
  enrollment (`_refuse_closed_course`); an outsider's session adds
  `TraditionTeachingConfig.other_tradition_course_difficulty` (`CourseTerms`). Creation offers a draft only the
  affinity skills its Tradition teaches (`training_skills`, `reconcile_magic_training`,
  `TraditionSerializer.taught_skill_names`). The one exception is the `self_teaching` lever a staff-authored
  distinction effect can grant (`world.mechanics.levers.self_teaching_granted`). Three Required content TUNING
  rows (`affinity-skills-taught`, `governed-skills-taught`, `courses-taught-by-their-tradition`). Details: [magic.md](magic.md) "Which
  Traditions teach which skills".

- **Drift correction (#4733, slice 4 of #4672):** a deed (`DEED_GAIN_SOURCES` /
  `NON_DEED_GAIN_SOURCES` in `constants.py`, a total classification of `GainSource`) that grows
  a resonance of the character's main affinity, made in a live scene by a character who is unsettled
  (#5123) and holds convertible resonance past who they are ("drift", not the older `AuraDrift`), opens a
  `DriftConversionOffer` (one per sheet, open until the rite spends it, #5124) with a
  `DriftConversionCap` per target resonance (`open_or_extend_conversion_offer`, called from
  `grant_resonance`). Nothing settles without a reflection (`Reflection`, #5124): the one rite of
  settling, `perform_settling_rite` (`services/drift_correction.py`), takes every waiting reflection
  with one offering and one roll. `DriftCorrectionConfig` (singleton: `rite`, `check_type`,
  `check_difficulty_level`, `cap_percent`, `disown_deed_percent`) and `DriftCorrectionOutcomeShare` (share of
  each reflection carried out per `CheckOutcome`) feed it; it grows embraced deeds (`GainSource.EMBRACED_DEED`),
  converts disowned resonance through `convert_resonance_amount`
  (`services/conversion.py`) as `GainSource.DRIFT_CORRECTION` at the `AffinityInteraction` pair rate,
  accepts the aura's change (`accept_aura_change(sheet, fraction=)`, #5123, now only the rite's step), and
  settles the Mire a Sineater carries (`Reflection.tether`, Absolve / Condemn / Succumb,
  `services/mire_settling.py`, #5177).
  Embracing a deed grows `embraced_amount` (the deed's amount x the share x the direction rate for the
  main-to-deed pair, #4751). It is the only rite for a changing aura: the Rite of Atonement was removed in
  #4751 (ADR-4751), and "atonement" now only names a reflection that turns away from something.
  `RitualComponentRequirement.matches_target_resonance` +
  `min_item_meaning` add a third component mode (`ComponentMode`: material, facet, keepsake;
  `qualifying_components_by_target`). Helpers: `drift_holdings`, `convertible_drift`, `focus_bonus`,
  `rite_resonances`, `offerings_for`, `settling_rite_reading` (`services/settling_preview.py`),
  `max_yield_per_earned_point`. Exceptions:
  `DriftCorrectionError` with `DriftCorrectionNotConfiguredError` and `NoWaitingReflectionError`,
  `NotUnsettledError`. Action `perform_settling_rite`; telnet `aura` / `aura settle <offering>`; REST
  `/api/magic/settling-rite/` (GET reading, POST perform) and `/api/magic/drift-correction/pending/`;
  React `SettleAuraDialog` and the sheet's `AuraReflections`, and `SheetAura` on the sheet. One Required
  content rows, `drift-correction-config` and `affinity-conversion-pairs` (#4751). Details: [magic.md](magic.md) "Drift correction".

- **The picture of an aura (#5642, ADR-5642) [BUILT & WIRED]:** `aura_picture(sheet, *, live)`
  (`services/aura_picture.py`) is the one place that works out an aura's colours by resonance, their kindled
  strengths and the Soulfray stage. A look that aura sight read and the character's own player get the live
  one, every other reader of a sheet the calm one. A second look makes no query, and any write to what
  kindles her shows on the next one. React `AuraSwirl` draws it and `AuraPicture` names the
  colour under the pointer. Details: [magic.md](magic.md) "The picture of an aura".
- **Kindled resonances (#5124) [BUILT & WIRED]:** a resonance is kindled when one of its staff-authored
  `KindlingSituation` rows holds (`models/kindling.py`: set on a `resonance` or once on an `affinity`;
  `strength` a rank; `reason_text`), or a Rally, a GM or a clear moment (#5614, #5618) kindled it
  (`Kindling`, `source` RALLY/GM/MOMENT, `situation_row`, ends with its fight or scene). Since #3771 the strongest of each kind of source
  (`KindlingKind` plus RALLY and GM) counts and the kinds add, capped at the highest written tier
  (ADR-3771-C). Staff author `KindledStrengthTier` (rank, name, `min_bond_tier`,
  `min_severity`, `pull_levels`, `give_in_max_depth`, `give_in_bonus_percent`, `give_in_ease_tenths`,
  `dig_deep_scale_percent`, `earn_percent`, and since #5231 `cast_power`), the singleton `KindlingConfig` (`harm_property`, and since #5327 `recorded_act_days`, and since #5614 `mood_fatigue_cost`),
  `KindledDeedAward`, `AnimaRitualResonanceAward`, `RallyKindlingStrength` (also read by a moment that comes from a character's own roll)
  on one admin page; `Resonance.feeling` (Property FK)
  and `missions.MissionTheme` (`themes` on `MissionTemplate` and `MissionOption`) feed the
  situations. Seven kindling `Situation` members (`THREAD_ANCHOR_PRESENT`, `OWN_FEELING`,
  `SHARED_FEELING`, `TARGET_IN_STATE_THEY_CAUSED`, `SOMEONE_IN_TROUBLE`, `MISSION_THEME` and, since
  #3771, `PLACE_CHARGED`; `Situation` had 32 values then and has 57 since #5347, #3771, #5614 and #5618). The first six also
  serve vow perks (`PLACE_CHARGED` is in `KINDLING_ONLY_SITUATIONS`), and `SituationRequirementMixin` gained
  `mission_theme` and `enemies_only`. The 20 clear moments (`MOMENT_SITUATIONS`: a roll at long odds, then the
  finds, spectacles, goals, likes, another try and Dig deep of #5618) are kindling only. The game reads each as it happens
  and no evaluator does. A find never takes its strength from the roll. A shared moment is equal for
  everyone it reaches (ADR-5618; reach table in [magic.md](magic.md) "Clear moments"). Reads (`services/kindling.py`): `kindled_resonances`, `kindled_for`,
  `kindled_resonances_now`, `kindling_context_for`, `kindled_tiers`, `kindled_resonances_for_acts`;
  writes of a moment (`services/kindling_moments.py`): `kindle_situation`, `kindle_moments` (the one writer of
  rows), `take_back_moments`, and the reach helpers (`sheets_in_fight`, `sheets_who_noticed_in_fight`,
  `sheets_who_noticed`, `roll_onlookers`); `Resonance.cached_moment_rows`; a declared mood (#5614, ADR-5614), which a reach or a mark never does:
  `MoodDeclaration` (`models/kindling.py`: the reason a player wrote and the levels added, kept after the
  scene; written only by `declare_mood`), `MoodOption.condition` and `MoodOption.fatigue_category`
  (`character_sheets`), `KindlingConfig.mood_fatigue_cost`, and in `services/moods.py` `declare_mood` (the one
  writer), `feelings_felt` and `mood_words` (her mood: every feeling she carries, never stored), `clear_free_feelings`, `end_feelings_with_scene` (every feeling ends with the scene), the cached `character.feelings` (`CharacterFeelingHandler`, `handlers.py`), `mood_choices_for`, `pending_mood_from` and `record_pending_mood` (the pose's two
  steps), with types `MoodDeclared`, `PendingMood` and `MoodChoice` (`types/moods.py`). Doors: `SetMoodAction`
  (inputs `mood`, `reason`, `depth`; telnet `feel <word> [depth <n>] because <reason>`) and a pose's
  `mood_id`, `mood_reason` and `mood_depth` (`PoseAction`, `POST /api/interactions/submit-pose/`,
  `MoodFieldsMixin`). Read: `GET /api/magic/mood-choices/?character_sheet=<id>` (`MoodChoiceViewSet`, rows
  `{id, name, fatigue_category, level_cost, description, resonance_names, carried, cap}`). The panel's
  feeling line is `_feeling_reasons` in `own_feeling_evidence`: her word and latest reason, else a GM's note;
  types `KindledResonance`, `KindlingAct`, `KindlingEvidence`, `KindlingActKind`. Uses: drawing
  strength (`resolve_pull_effects(kindled=)`, `pull_kindling` in `services/resonance.py`, returning `PullKindling`,
  `CombatPullThread.kindled_strength`),
  giving in (`fury.give_in_strength`, `give_in_refusal`; `CommittingDeclaration.fury_resonance`
  replaced `fury_anchor`), Dig deep and Rally by resonance (`dig_deep(participant, resonance=)`,
  `declare_rally(..., resonance=)`, `CombatRoundAction.rally_resonance`, `record_rally_kindling`), GM
  `kindle_by_gm` (action `stage_kindle`, `gm_list_kindling`; telnet `stage kindle`; with no target or the room it
  kindles for everyone here and only raises, #5618; the list and the refusals name only resonances of
  characters the GM perceives, and a hidden character who has the resonance is kindled all the same). Earning:
  `award_kindled_deeds` pays only an authored choice (a mission option's theme, `CHOSEN_DEED_SITUATIONS`), in full at once, as `GainSource.KINDLED_DEED` grants (`ResonanceGrant.source_kindling_situation`, and `deed_label`, what the character did in her own words, from `KindlingAct.label`), whether or not the resonance is in her aura (never a Primal one she lacks); every other situation only suggests (#5327, ADR-5327). A mission option's `feeds` shows what its theme pays.
  Marking (#5327, `services/marking.py`, `models/recorded_act.py`): every other act that has an award row is written
  down as a `RecordedAct` with `RecordedActSuggestion` rows; a pose or journal entry that names a resonance and
  points at an act (`reach_act_id` with `reach_resonance_id`) pays it at once as `GainSource.MARKED_ACT`:
  `pending_mark_from`, `record_pending_mark`, `mark_base_amount`, `weekly_percent_paid` (staff table
  `WeeklyMarkReturn`), types `PendingMark`, `MarkResult`, `WeeklyStanding`, error `MarkError`. Each gain
  costs someone fatigue (`Affinity.gain_fatigue`; `services/gain_fatigue.py`: `charge_gain_fatigue`,
  `gain_fatigue_payer`; `fatigue_cost_for`, `fatigue_room` and `add_fatigue_points` in `world/fatigue/services.py`;
  type `GainFatigueCharge`). A witness's pick on a pose that named no resonance waits for the poser
  (`PoseEndorsement.awaiting_acceptance`; `accept_pose_proposal`, `decline_pose_proposal`,
  `change_pose_endorsement`, `withdraw_pose_endorsement`; REST `POST /api/magic/pose-endorsements/<id>/change|accept|decline/`,
  DELETE for the endorser's own). Only the scene's GM and staff name a tag's resonance outside the character's
  aura and nobody tags her own character (`create_dramatic_moment_tag`, `is_scene_gm_or_staff` in
  `world/scenes/services.py`; a system outcome passes `by_system=True`, charges no fatigue and skips both rules). Staff and
  the scene's GM undo a reward (`services/undo.py`: `undo_resonance_grant`, `may_undo_grant`,
  `REWARD_SCENE_PATHS` for the six scene-bound rewards; `ResonanceGrant.nullified_at`, `nullified_by`;
  `POST /api/magic/resonance-grants/<id>/undo/` answers `{id, nullified_at}`; `ResonanceUndoError`). `RecordedAct.act_phrase`
  keeps the act's label without the target's name so each reader of a pose sees the target under the name they know
  (`pose_marks._act_text`). Five Required content rows report what marks need (`weekly-mark-returns`,
  `affinity-gain-fatigue`, `affinity-claim-verbs`, `kindled-deed-awards`, `kindled-strength-tier`). Claiming (#5181) is removed. Readers: `GET /api/magic/recorded-acts/?character_sheet=<id>`
  (`RecordedActViewSet`) and telnet `acts` (each act by its own id, newest 20) list the acts a mark can point at, both from
  `services/marking.pointable_acts_queryset`; the web "Pointing at" row is `ReachRow.tsx`; `act_marks` and
  `pending_picks` ride on the pose feed and the live frame (`services/pose_marks.py`). Why intent is said by
  the player and checked by people: `docs/adr/adr-5327-resonance-is-earned-by-attested-acts-and-situations-only-suggest.md`.
  Rates (#5181): `Affinity.earn_rate_percent` scales what `grant_resonance` records except for
  `AFFINITY_RATE_EXEMPT_SOURCES` (read from the affinity of the resonance earned since #5231, whoever earns it),
  `Affinity.learn_rate_percent` scales `credit_technique_progress` (still by the main affinity), and
  `Affinity.claim_verb` is the verb of a mark's private line. `Affinity.kindled_boost_percent` (#5231) scales the pull levels and
  the cast power a kindled resonance of that affinity gives. Reflections: `Reflection` and
  `SettlingRite` (`models/reflection.py`), `GainSource.EMBRACED_DEED`, `reflectable_for`,
  `record_reflection`, `unsettling_resonance`; pose and journal actions take `reflect_*` kwargs.
  Endpoints: `GET /api/magic/kindled-resonances/`, `GET /api/magic/reflectables/`,
  `GET|POST /api/magic/settling-rite/`. Telnet: `resonances`, `reflect`, `pose/reflect`,
  `journal/reflect`, `combat digdeep [<resonance>]`, `combat rally <ally>[=<resonance>]`,
  `givein=<resonance>:<tier>`. React: `KindledResonancesPanel`, `ReflectingOnRow`. Journeys:
  `test_your_resonances_journeys`, `test_kindled_dig_deep_and_rally_journeys`,
  `test_surrendering_control_to_fury_journeys`, `test_earning_kindled_deeds_journeys`,
  `test_reflection_journeys`, `test_drift_correction_journeys`. Details: [magic.md](magic.md)
  "Kindled resonances"; why Fury's anchor became a resonance: `docs/adr/adr-5124-furys-anchor-person-became-a-kindled-resonance.md`.

- **Affinity skills and the bonus resonance check (#5308) [BUILT & WIRED]:** staff link one Magic skill to
  each affinity (`Affinity.skill`, a one-to-one to `Skill`, so Villainy, Heroism and Reflection) and set
  `Affinity.spend_worth_floor_percent`. Every earned resonance gain rolls one bonus check per affinity it pays:
  `ResonanceGainConfig.bonus_check_type` and `bonus_difficulty_level` name the check, the act's own stat
  replaces its stat and the affinity's skill is added (`services/resonance_checks.py`: `roll_gain_bonus`,
  `roll_spend_worth`, `act_stat`, `worth_clause`; type `GainBonus`, `NO_GAIN_BONUS`). Since #5394
  `act_stat(check_type, extra_traits=())` also reads the roll's call-time terms, because a magic check
  carries its Path's stats as terms: `KindlingAct.extra_traits` and `PullActionContext.extra_traits` pass them,
  and a recorded act stores the stat on `RecordedAct.stat` (migration 0499) for the mark that comes
  later (`marking.recorded_act_stat`). The staff table
  `ResonanceCheckAward` (an `OutcomeTierAward`: `gain_bonus_percent`, `spend_worth_percent`) says what each
  result is worth, and `ResonanceGainSourceStat` names the stat a source rolls when the act rolled none.
  `GAIN_BONUS_EXEMPT_SOURCES`, `GAIN_BONUS_CALLER_ROLLED_SOURCES` and `GAIN_BONUS_ROLLED_SOURCES`
  (`constants.py`) split every `GainSource`; `grant_resonance` takes `act_stat=` and `gain_bonus=` and records
  `ResonanceGrant.bonus_outcome` and `bonus_percent`. Pulls and kindled casts roll a worth check instead:
  `PullActionContext.check_type`, `ResonancePullResult.worth_by_affinity`,
  `spend_resonance_for_pull(worth_by_affinity=)`, `PowerTermContext.resonance_worth_percent`;
  `commit_combat_pull` now returns the pull result. A deed she chose in a Celestial or Abyssal resonance a character does not hold earns it
  (`kindled_resonances(include_named_unheld=True)`, set by `award_kindled_deeds` and the mission preview), through
  rows on `CHOSEN_DEED_SITUATIONS` only (a mission option's theme); since #5327 that holds for every
  resonance, and every other row only suggests. The entry flourish accepts an unheld resonance. A pose can name the resonance it reaches for with no act (`PoseResonanceReach`,
  `services/reach.py`: `pending_reach_from`, `record_pending_reach`, `resolve_reach_name`; `ReachError`;
  `Interaction.cached_resonance_reach`; wire field `reach_resonance_id`, payload `reached_resonance`; telnet
  `pose/reach <resonance>=<text>`), and an endorsement of a reached pose pays that resonance
  (`create_pose_endorsement(resonance=None)`; on a pose that named none it takes any resonance and waits for the poser). The daily residence and worn-piece ticks write
  `TrickleAccrual` rows (`TrickleSource`) instead of granting; an anima ritual harvests them
  (`harvest_trickles` in `services/ritual_bond.py`, `GainSource.TRICKLE_HARVEST`, `HarvestedTrickle`,
  `AnimaRitualPerformance.outward_bonus_outcome` and `outward_bonus_percent`), and `waiting_trickles(sheet)`
  feeds the `waiting_trickle` field of `GET /api/magic/kindled-resonances/` and telnet `resonance kindled`. The
  settling rite adds the skill of the affinity it converts toward. Journeys:
  `test_affinity_skill_journeys`; properties: `fuzz/test_affinity_skill_properties`. Details:
  [magic.md](magic.md) "Affinity skills and the bonus resonance check" and
  `docs/adr/adr-5308-every-earned-gain-rolls-once-per-affinity-and-trickles-wait-for-the-anima-ritual.md`.

- **Thread retune (slice 6 of #4672, reshaped by #5123):** `services/thread_resonance.py` moves
  part of one `ThreadResonance` row of a thread to another resonance's row through the SERVICE
  ritual at `THREAD_RESONANCE_SERVICE_PATH` (`thread_resonance_ritual`, `thread_resonance_options`
  -> `ThreadResonanceOption`, `check_thread_resonance_change` -> `ThreadRetuneMove`,
  `change_thread_resonance` -> `ThreadResonanceChangeResult`, `ThreadResonanceChangeError`); within
  the source resonance's affinity one to one, across it at the authored pair rate floored at 1.
  Level and `developed_points` do not change; `refresh_leading_resonance` follows. The Fall and
  Redemption convert and merge a thread's rows (`conversion._reanchor_threads`).
  `PerformRitualAction._precheck` refuses before anything is spent. Telnet `ritual <rite>
  thread=<id> [from=<id>] [amount=<n>] resonance=<id>`; REST `GET
  /api/magic/threads/{id}/resonance-options/`. Anchor rules: `thread_resonance_refusal` (sanctum,
  signed technique), gift threads narrowed to the gift's resonances. Required content rows
  `thread-resonance-ritual`, `thread-resonance-ritual-single`, `thread-resonance-ritual-web-payable`.
  Details: [magic.md](magic.md) "Thread retune".

- **Facet vocabulary guards (#4197, ADR-4197):** `Facet` is a flat vocabulary typed by many
  hands. `world/magic/services/facets.py` holds the one spelling rule (`facet_key`),
  `find_facet` / `near_facets` (what a spelling resolves to, and what it is near; aliases
  count), and `merge_facets(winner, losers) -> FacetMerge` (repoints every relation onto `Facet`
  in one transaction, including `related_name="+"` ones such as a past
  `CeremonyOffering.facet` (#4591), drops a binding an owner already has on the winner, retires the
  losers as `FacetAlias` rows, refuses with `UnmergedFacetRelation` when a relation has no
  handler). API: `GET /api/magic/facets/near/?name=`; `POST /api/magic/facets/` is staff-only
  and answers an existing facet with `matched: true` for a spelling that already resolves.
  Admin: `FacetAdmin` action **Merge into...** with a confirmation page; `FacetAlias` and
  `FacetEffectBonus` (#4815, a facet's bonus to a maneuver effect) inlines.
  Frontend: `FacetPicker` (`frontend/src/magic/components/`), used by the deity page and item
  crafting; `facetKey` mirrors the rule in TypeScript.
Powers, affinities, auras, resonances, threads-as-currency, rituals, and Mage Scars.

- **Acting aura and Audere alternate self (#4731):** `acting_aura(sheet)`
  (`world/magic/services/acting_aura.py`) is the aura she acts with (alternate self's
  resonance, else true `CharacterAura`); `AlternateSelf.ultimate_techniques` / `revert_kind` /
  `emergence_condition` and `ActiveAlternateSelf.assumed_at_audere` with
  `assume_alternate_self_for_audere` / `revert_audere_alternate_self(s)`
  (`world/forms/services`): a self chosen in the Audere reveal is assumed on the choice's
  commit and reverted from `end_audere` and encounter cleanup; `working_affinities(sheet, resonances)` makes a cast
  work in the worn self's affinity. See magic.md.
- **A cast is worked in one resonance (#5231, ADR-5231) [BUILT & WIRED]:** `cast_resonance_for(character,
  technique, preferred)` and `resonance_on_gift_thread` (`world/magic/specialization/services.py`) name the one
  resonance a cast is worked in and test a named one against the Gift's thread; `cast_resonance_options`
  (`services/cast_resonance_options.py`, with `kindling_by_resonance` and `stronger_marks`) lists the choices for the
  scene cast panel and the combat declaration; `CombatRoundAction.cast_resonance` and
  `SceneActionRequest.cast_resonance` hold the choice; `ResonanceNotOnGiftThread`; `_build_resonance_involvements`
  gives the whole intensity to that resonance; `cast_corruption_part` with `CorruptionConfig.light_corruption_percent`,
  `light_corruption_ratio_percent` and `full_corruption_from_share` scales the corruption by how Abyssal the caster is
  (the share itself from the switch share, #5347); `kindled_cast_power_term` / `kindled_cast_parts`
  (`KindledStrengthTier.cast_power`, `Affinity.kindled_boost_percent`) add power, the cast resonance's whole and every
  other kindled resonance on a pulled thread by its share of the thread, free (#5347); a pull adds every other kindled
  resonance on the thread by its share (`_kindled_share_boost`, which replaced `_second_resonance_boost`) and marks the
  stronger payer (`PayerOption.stronger`); Sineating moves
  corruption in the resonance on the thread with the most of the Sinner's own (`_plea_resonance`) and pays her across
  the thread (`_earning_parts`); `Resonance.color_hex` and the React `AuraSwirl`, `CastResonancePicker` and
  `StrengthStep` (creation takes one Primal pick and at most one Celestial or Abyssal pick). See magic.md "A cast is
  worked in one resonance".
- **Unsettled and Resonance Conflict (#4732, #5123):** `DriftConfig` (singleton, `get_drift_config()`),
  `CharacterAuraShare.settled_percent`, `drift_for(sheet)` (the
  unsettled reading on the true aura, a `DriftReading` of `shares`, `settled_shares` and `excess_points`; the range before Unsettled and step are per main affinity,
  `Affinity.unsettled_tolerance_percent` / `unsettled_step_percent` through `_unsettled_numbers`, #4751; which affinities are
  read and at which range is chosen by side in `_range_for`, with `DriftConfig.own_side_tolerance_percent` for a Primal
  character's own side, and a tie in the main affinity goes to Primal, #5231),
  and `check_resonance_focus` (once per cast, inside
  `use_technique`'s `_complete_technique_cast`, so every cast path rolls it); the conflict
  condition is authored and `ConditionCategory.self_shakeable` lets `breakfree`/`rally` reach it.
  See magic.md.
- **Audere control step and Soulfray anima-0 stage (#4740):**
  `AudereThreshold.control_per_stage_earlier` + `required_stage_order(threshold,
  runtime_control)` (`world/magic/audere.py`) let high control open the Audere offer at an
  earlier Soulfray stage (steps back along the ladder, never below the first;
  `stages_lowered_by_control` feeds the offer's "break through earlier" line on web and
  telnet); `check_audere_eligibility` /
  `maybe_create_audere_offer` take `runtime_control`, stored as
  `PendingAudereOffer.fired_control`. `SoulfrayConfig.anima_zero_stage` +
  `anima_zero_ceiling(current_anima)` keep Soulfray below that stage while anima is left
  (`_handle_soulfray_accumulation`, lower of it and the non-lethal cap). Since #5397 a
  cast adds Soulfray only below 0 anima (`calculate_soulfray_severity(deficit, config)`),
  so a cast's own severity never meets this cap.
  `IntensityTier.control_modifier` is 0 or more; Required content row
  `intensity-tiers-never-lower-control`. See magic.md.
- **Models:**
  - **Identity/aura/techniques:** `Affinity`, `Resonance`, `CharacterAura`,
    `CharacterResonance` (reshaped Spec A §2.2: `balance` + `lifetime_earned`, plus
    `corruption_current` / `corruption_lifetime` and `lifetime_helped`; `mire_lifetime`, #5123, was
    removed in #5177; `CharacterAuraShare.settled_percent` is who the character is),
    `Gift` (self-FK `parent`, PROTECT — **gift lineage** (#2891, ADR-0192): holding a
    gift reaches its ancestors' techniques on ONE thread and ONE cap, so shared species
    material lives once in an umbrella gift; `Gift.lineage` / `lineage_ids` /
    `inherited_techniques`, `resolve_owned_gift`, `gift_threads_for`. Distinct axis from
    `species.SpeciesGiftGrant.inheritable`, which walks the *species* chain — both exist),
    `CharacterGift`, `Technique`, `CharacterTechnique` (both carry an `origin`
    field, `AcquisitionOrigin` TextChoices — #3055 acquisition-provenance ledger;
    every creation site stamps it — CG catalog pick, path/species grant, covenant
    role auto-grant, org thread weave, alt-self ability suite, the training/teaching
    mint seam, and player-authored techniques; see "Acquisition Provenance" below),
    `TechniqueStyle`, `EffectType`, `Restriction`, `IntensityTier`,
    `TechniqueCapabilityGrant` (what one cast can do; knowing the technique gives none of
    it, #5503, ADR-5503),
    `TechniqueFunctionTag` (#2443, NK `(technique, function)`, lore-repo content —
    which fine-grained `TechniqueFunction` labels a technique carries; see
    `constants.TechniqueFunction`, a 15-value code-defined vocabulary shared by
    Layer 2 per-vow specialties (`covenants.CovenantRoleTechniqueSpecialty`),
    Layer 4 situational perks (#2536), and the #2645 Insight rider (PERCEPTION
    gates `covenants.insight.maybe_produce_insight`); every reader asks
    `services/technique_functions.py` (`functions_of`, `carries_function_q`,
    `function_tags_by_technique`), where a technique that puts up a magical sight
    counts as PERCEPTION with no tag (#5403)),
    `AbstractCapabilityGrant` / `AbstractDamageProfile` / `AbstractAppliedCondition`
    (abstract payload bases shared by `Technique*` and `TechniqueDraft*` rows),
    `TechniqueDraft` (one-per-CharacterSheet in-progress design workbench —
    `related_name="technique_draft"`; no JSON; all proper columns),
    `TechniqueDraftCapabilityGrant` / `TechniqueDraftDamageProfile` /
    `TechniqueDraftAppliedCondition` (draft payload children — inherit abstract bases)
  - **Cast-position targeting (#2206):** `position_target_shape(technique)`
    (`services/targeting.py`) classifies a technique's declared-position input shape
    (pair/single/none); combat's declaration→resolver→condition-handler wiring for the
    three placeholder-destination effect-palette techniques (Barricade/Phase Jump/Force
    Grip) lives in [combat.md](combat.md#choosing-a-destination);
    see `docs/systems/magic.md`'s Effect Palette section for the updated per-effect status.
  - **Motif style binding (#2030):** `MotifResonanceStyle` (`motif_resonance` FK,
    `style` FK to `items.Style`; cap 3/resonance) is now player-authorable, not
    admin-only. Service (`services/motif_style.py`): `bind_motif_style` /
    `unbind_motif_style` / `motif_style_bindings`; exceptions `StyleResonanceUnclaimed`
    / `StyleBindingCapExceeded` / `StyleNotBound`. Actions (`actions/definitions/
    motif_style.py`, REGISTRY): `BindMotifStyleAction` / `UnbindMotifStyleAction` /
    `ListMotifStylesAction`. Telnet: `CmdMotif` (`commands/motif.py`, key `"motif"`).
    Web: `MotifStyleViewSet` (`/api/magic/motif-styles/`) + the Style catalog
    `StyleViewSet` (`/api/items/styles/`). Consumer-side wiring (coherence walker,
    style-presentation endorsement) predates this issue — see `docs/systems/magic.md`.
  - **Motif facet binding (#5021):** `MotifResonanceAssociation` (cap 5/resonance) is
    player-authorable in play. Service
    (`services/motif_facet.py`): `bind_motif_facet` / `unbind_motif_facet` /
    `motif_facet_bindings`; exceptions `FacetBindingCapExceeded` /
    `FacetNotBound` / `FacetNeededByFlourish` (+ `StyleResonanceUnclaimed`). Actions
    (`actions/definitions/motif_facet.py`): `BindMotifFacetAction` /
    `UnbindMotifFacetAction`. Telnet: `motif bindfacet|unbindfacet <facet>=<resonance>`.
    Web: `MotifStyleViewSet` `bind-facet/` / `unbind-facet/`; admin facet inline on
    `MotifResonanceAdmin`. CG picks no facets and offers no facet-gated perk (#5204). See
    `docs/systems/magic.md`.
  - **Thread perks (ADR-4458, #4458) [BUILT & WIRED]:** one staff-authored catalog, `ThreadPerk`
    (`models/perks.py`; the vow pick table renamed and widened; `name` unique, `target_kind`
    plus seven nullable target FKs, `target_relationship_type` / `former_relationship_type`,
    `soul_tether_role`, `trait_type`, `resonance` / `affinity`, `min_thread_level`,
    `required_resonance_points`, `required_facet`, `value`, `requires`, `condition_template`,
    `flat_intensity_delta`, `look_text`, `sight_text`, `creation_point_cost`), `ThreadPerkLimit`,
    `ThreadPerkConfig` (`refund_ap_cost`), `ThreadPerkHolding` (`held()` leaves refunded rows
    out; `points_spent`, `custom_name`, `custom_description`, `custom_look_text`,
    `custom_sight_text`), `ThreadPerkShown`, `ThreadPerkDamageProfile` /
    `ThreadPerkAppliedCondition` (the cast payload). It replaces the vow pick budget and the
    Rite of Re-swearing, the signature bonus (`SignatureMotifBonus`, `Thread.signature_bonus`)
    and the crossing option offer (`CrossingOption`, `CrossingChoice`, `PendingCrossingOffer`);
    `VowFocusPick` is a proxy over the perks made for a vow. Points:
    `ModifierLane.THREAD_PERK_POINTS` read by `level_baseline` (the one lane with a row at
    level 0). Service module `services/perks.py`: `perks_open_to`, `buy_thread_perk`,
    `refund_thread_perk`, `rename_thread_perk`, `grant_creation_perk`, `set_perk_shown`,
    `shown_perk_text`, `preview_perk_lines` (how a perk looks on a persona, #5403),
    `sync_thread_perks` (the only writer of perk conditions), `perk_points`, `resonance_points`,
    `active_perk_holdings`, `thread_perk_listing`, `held_perks_for_sheet`. Cast wiring
    (`services/perk_casts.py`): `perk_intensity_delta`, `apply_perk_conditions` (shared
    `apply_technique_conditions` seam), `perk_damage_profiles`, `tell_perk_sights_of_cast`
    (the private line a perk-reading sight gets on a cast, #5403).
    Effect lines: `services/perk_effects.py` `perk_effect_lines`. Requirements: a fifth unlock
    target `thread_perk`, `check_requirements_for_thread_perk`. Actions: `buy_thread_perk` /
    `refund_thread_perk` / `rename_thread_perk` / `show_thread_perk`
    (`actions/definitions/thread_perks.py`).
    Web: `ThreadPerkViewSet` (`/api/magic/thread-perks/`: list by thread, `held/`, `buy/`,
    `<id>/refund/`, `<id>/rename/`, `<id>/show/`, `preview/`); `ThreadPerksPanel` on the thread page and `HeldPerksList`
    on the sheet. Telnet: `threads perks <thread>`, `threads perk buy|refund|rename`. Admin:
    `ThreadPerkAdmin`, `ThreadPerkConfigAdmin` (shared form in `perk_admin_shared.py`).
    Required content: `thread-perk-points`, `thread-perks-that-do-nothing`. Crossing beats
    (ADR-0094) stay and point to `threads perks <thread>`. See `docs/systems/magic.md`
    "Thread perks".
  - **Specialization engine (ADR-0055 — #1578):** `AbstractSpecializedVariant`
    (shared abstract base — the "one specialization engine"), `TechniqueVariant`
    (concrete — resonance-specialized form of a parent `Technique`, `unlock_thread_level`≥30, a stored thread level since #5091);
    `CovenantRole` refactored to inherit the base (schema no-op). Resolved derive-on-read
    via `resolve_specialized_variant(entity, character)` (`resolve_effective_role` is a
    shim); discovery beat generalized as `fire_variant_discoveries` (dispatch on
    `target_kind`). GIFT thread substrate: `TargetKind.GIFT` + `Thread.target_gift` +
    latent provisioning at CG + `gift_resonances_for` (the four cast sites; the thread's
    resonances in row order, #5123).
  - **Anima / rituals:** `CharacterAnima`, the personal anima ritual (a SCENE_ACTION
    `Ritual`, never performed alone since #5280: the web dispatch, the bare verb and the
    ritual's own name all refuse with "Name someone else to take part in your ritual."), the ritual
    with a partner (#5181, #5280, ADR-5280: `start_partner_ritual`, `check_partner_ritual`,
    `resolve_ritual_request`, `ritual_succeeded`, `ritual_earning_parts`, `apply_ritual_bond`,
    `AnimaRitualResonanceAward`, `GainSource.ANIMA_RITUAL`, `Affinity.ritual_partner_fatigue`; telnet
    `ritual anima <partner>`; `PersonaMenu.anima_ritual_available`), its two resonance picks
    (`RitualCheckConfig.primal_resonance` and `outward_resonance`; `anima_ritual_choices`,
    `set_up_anima_ritual_resonances`; `/api/magic/anima-ritual/`), the edit of its statistic and skill
    (`change_anima_check`, #5222: rebuilds the character's own check type so the ritual's roll follows;
    refuses a Magic skill with `AnimaCheckChangeError`; since #5394 that check is the ritual's alone and
    no magic check reads it, and a character has no ritual until she learns one from an NPC, #5603, or
    creates one from her sheet, #5210),
    the partner's answer
    (`AnimaRitualPerformance.endorsement`, `answer_anima_ritual`, `lapse_pending_endorsements`,
    `EndorseAnimaRitualAction`; `/api/magic/anima-ritual-endorsements/`; telnet `ritual endorse` and
    `ritual withhold`), and attunement (`attune_anima_ritual`, `AttuneAnimaRitualAction`,
    `AnimaConfig.attunement_*`; telnet `ritual attune`); journeys `test_anima_ritual_partner_journeys`,
    `test_attuning_the_anima_ritual_journeys`,
    `AnimaRitualPerformance`, `SoulfrayConfig`, `MishapPoolTier`,
    `TechniqueOutcomeModifier`. `ANIMA_BANDS` + `anima_band_for(current, maximum)`
    (`constants.py`, PLACEHOLDER labels pending Apostate rewrite) derive the
    qualitative band word; `CharacterAnimaSerializer.band` surfaces it for the
    web Status tab + `sheet/status` telnet section (#1446)
  - **Ritual anima pools / blood economy (#3001, ADR-0205):**
    `Ritual.anima_requirement`, `RitualAnimaContribution` (audit; outlives its
    session), `AnimaConfig` (`daily_regen_percent` of the maximum, `level_zero_maximum` /
    the `anima_pool` lane's baseline (#5093), a steep table with a new floor at each tier
    (#5664), via `recompute_max_anima` on both level-write spines and the daily tick, `death_harvest_multiplier` ×20). Services
    (`services/ritual_pool.py`): `contribute_channel/prick/gash/sacrifice`,
    `pool_total`, `resolve_pool_gate` (deficit-bumped check; fizzle consumes the
    pool — `RitualFizzledError`), `ritual_visible_to` (hedge_accessible wired as
    the browse+perform eligibility predicate). Blood taints via authored
    `CompromiseActType` rows (`grant_blood_taint` in `services/feeding.py`);
    killing drains yield ×20 the victim's maximum. `RitualSessionViewSet.contribute`
    has no web route; deep detail in `docs/systems/magic.md`
  - **Which character a group ritual acts as** (`RitualSessionViewSet`): who begins it, the
    invitation accepted or declined, the anima contributed and the right to fire or cancel
    are the acting character's (`acting_persona`). With no acting character a new ritual is
    refused. Lists and the detail read cover every character in `readable_sheet_ids`
    (`web/api/permissions.py`: played or able to be acted as, a borrowed NPC included).
  - **Mage Scars (renamed from Magical Scars — display-only, §7.2):**
    `MagicalAlterationTemplate`, `PendingAlteration`, `MagicalAlterationEvent`.
    `PendingAlteration.is_cosmetic` (#4501) marks a cosmetic scar with no drawbacks that never
    gates advancement (`has_pending_alterations` skips it); see `docs/systems/magic.md`.
    `marks_body` / `body_region` say where a scar sits, and `CharacterScarLook` keeps a
    character's own spot and sight text (#5403; `set_scar_look`, `/api/magic/mage-scars/`).
  - **What a viewer reads of magic (#5403, ADR-5403-B):** `services/sight_reading.py`
    (`scar_oddity_lines`, `known_sight_techniques`); what a look or a study reads is
    `forms.services.study` (`read_look`, `study_person`, `study_item`, #5423).
  - **Spec A Thread + Currency (NEW):** `Thread` (discriminator + typed FKs:
    `target_trait` / `target_technique` / `target_facet` / `target_relationship`
    / `target_capstone` / `target_covenant_role` / `target_gift` / `target_mantle`
    / `target_sanctum_details` — bare `ROOM` removed; SANCTUM is the leveled room
    anchor, cap = sanctum level × 10, in-sanctum pull boost; one thread per anchor, `Thread.resonance`
    is the LEADING resonance), `ThreadResonance` (#5123: a thread's resonances, one row per
    `(thread, resonance)` with a cumulative `amount`; ADR-5123-A), `ThreadLevelUnlock`, `ThreadPullCost`,
    `ThreadXPLockedLevel`, `ThreadPullEffect`, `ImbuingProseTemplate`,
    `Ritual` (four dispatch kinds: SERVICE → `service_function_path`; FLOW →
    `FlowDefinition`; CEREMONY → `PendingRitualEffect` + finisher command; SCENE_ACTION →
    `RitualCheckConfig`; `draft_validator_path` — new CharField, blank — is called
    inside `draft_session` before the session row is created, letting domain code gate
    who may initiate the ritual without coupling magic to any specific domain),
    `PendingRitualEffect` (in-progress CEREMONY record; unique per `(character, ritual)`;
    created by `PerformRitualAction`, consumed by finisher action `WeaveThreadAction`
    or `ImbueAction`; the web performs rite and finisher together through
    `actions.definitions.ritual.perform_rite_and_finish`, #5827),
    `RitualComponentRequirement` (exactly one of three modes, by `CheckConstraint`:
    template-mode `item_template`; touchstone-mode `min_touchstone_tier` FK to
    `ResonanceTier`, #707, ADR-0087; target-resonance mode `matches_target_resonance` with
    optional `min_item_meaning`, #4733), `ResonanceTier` (ordered potency lookup for resonance-tied items,
    independent of `items.QualityTier` — `name`, `tier_level`, `description`),
    `ThreadWeavingUnlock`,
    `CharacterThreadWeavingUnlock`, `ThreadWeavingTeachingOffer`,
    `SoulTetherConfig` (singleton pk=1: Sineating check and sizes, settling the Mire, resistance, rescue
    tuning knobs), `SineatingOutcomeAward` (share of full resonance per outcome tier, #5177),
    `MireHolding` (corruption a Sineater carries per Sinner and resonance, #5177; the jackpot and fall counters are `CharacterRelationship.mire_purified_since_payout` / `mire_succumbed_since_fall`),
    `ImpulseShown` (an impulse a character was told of in a scene, #5177),
    `SoulfrayReveal` (the outcome wheel for a Soulfray stage draw, #4089 - `title`,
    `check_result`, `rows` (the stage pool's rows), `selected` and `hidden_ids`, handed to
    `deliver_wheel`),
    `ThreadSurvivabilityTuning` (per-`VitalBonusTarget` tuning row for the
    universal thread survivability baseline — `vital_target` unique choice,
    `coefficient`, `cap`, `half_saturation`; one row each for DR and MAX_HEALTH;
    seeded via `seed_thread_survivability_tuning()`, staff-tunable in admin, #1175)
  - **Combat-side Spec A surface (in `world/combat`):** `CombatPull`, `CombatPullThread`
    (a pulled thread with its `paying_resonance`, #5123; the scene-action twin is
    `ScenePullThread` in `world/scenes`), `CombatPullResolvedEffect`. A pull's per-use bonuses (FLAT_BONUS, INTENSITY_BUMP)
    reach only the uses its threads relate to: `pull_helpers.round_pull_bonus` matches
    each effect's thread with `_anchor_in_action` against the use's `pull_action_context`,
    the context `commit_combat_pull` validates against (#5067); dodges and blinks read it too
    (#5066). A pull declared on its own: `combat_pull` (`PullForTheRoundAction`,
    `actions/definitions/round_pull.py`; telnet `combat pull`), matched against
    `pull_helpers.pull_alone_context`; `commit_combat_pull(action_context=)` takes it. The
    automatic defensive pull: `world/combat/services/auto_pull.py`. Pull cost is per thread
    (`threads.pull_cost_totals`: every thread pays the tier's resonance and anima, #5066)
  - **Combat AoE targeting (#1321, in `world/combat`):** `CombatRoundActionTarget` (join
    table; per-`CombatOpponent` row for AREA/FILTERED_GROUP technique actions)
  - **Dramatic moment tagging (#545 / #1139):**
    `DramaticMomentType` (inherits `RenownAwardConfig`; staff-authored catalog —
    `label`, `resonance` FK, `resonance_amount`, `per_scene_cap`),
    `DramaticMomentTag` (per-event tag — `moment_type`, `character_sheet`,
    `scene`, `tagged_by` AccountDB, `interaction` pose anchor with
    `db_constraint=False` + `interaction_timestamp` denormalized, `tagged_at`)
  - **Entry-flourish declaration (#1140):** `PendingEntryFlourishOffer`
    (`entry_flourish.py`; one per character, nullable `scene` FK),
    `EntryFlourishRecord` (`models/endorsement.py`; actor self-grant receipt with
    partial UniqueConstraint `(character_sheet, scene) WHERE scene IS NOT NULL`).
    `ResonanceGainConfig.entry_flourish_grant` (default 10). The #904
    reaction-window framework is peer-only and was rejected for this use.
  - **Technique Entrance + Dramatic Moment Suggestion (#2183, ADR-0113):** a "make an
    entrance" whose check IS a technique cast (`entry <technique>[=<target>]` /
    `EntranceAction._execute_technique_entrance`) — one roll drives flourish +
    disposition + a GM-facing recognition nudge instead of a separate social check.
    `DramaticMomentType.suggest_on_technique_entrance` / `.suggestion_min_success_level`
    opt a moment type into the bridge; a PENDING `GMPrompt` of kind `dramatic_moment`
    (PENDING/CONFIRMED/DISMISSED/NARRATED, unique per `(moment_type, character_sheet, scene)`
    while PENDING; was `DramaticMomentSuggestion`, renamed and moved to `world/gm` by
    #4101) is the suggestion row. Services: `maybe_suggest_dramatic_moments` /
    `resolve_dramatic_moment_suggestion` (`services/gain.py`). Actions:
    `ConfirmDramaticMomentSuggestionAction` / `DismissDramaticMomentSuggestionAction`
    (account-authorized, `actions/definitions/dramatic_moments.py`). Web (#4101): the one
    GM prompt queue, `GMPromptViewSet` (`/api/gm/prompts/?scene=<id>`), replacing the
    retired `DramaticMomentSuggestionViewSet`. Telnet: `CmdMoment` (`moment
    suggestions|confirm <id>|dismiss <id>`). See
    magic.md "Technique Entrance" + "Dramatic Moment Suggestion" for the full deferral
    matrix (inline / hostile-seeded / PENDING-consent / soulfray-gated) and the
    combat-side `from_entrance` marker + benign-intervention join (see [combat.md](combat.md#how-a-fight-starts)).
  - **GM Prompt Queue: narration of mechanical events (#4101, `world/gm`):** the
    `dramatic_moment` kind above plus six narration kinds (`audere_surge`,
    `audere_ultimate`, `crossing`, `miracle`, `death`, `stake_outcome`) on one `GMPrompt`
    model, each fired by `world.gm.prompt_services.route_narratable_event` from its own
    event source (`world.magic.audere`/`audere_majora`/`services.ultimates`,
    `world.worship.services`, `world.vitals.services`, `world.stories.services
    .stake_resolution`). A GM narrates via `EmitAction`/`PemitAction` (`prompt`
    kwarg) linked back by `GMPromptNarration`; the authored room/private defaults
    release only when the prompt's event CLOSES, never on narration alone. Per-GM
    opt-out via `GMPromptFilter` (`GMPromptGroup`). Full detail + the release/
    frozen-persona rules: `docs/systems/scenes.md` "GM narration of mechanical events",
    `docs/systems/magic.md` "GM Prompt Queue", ADR-4101.
  - **Vow added effects: payload seams (#4581, ADR-4581-A) [BUILT & WIRED]:** the shared
    condition seams in `world/magic/services/condition_application.py` take a vow row's
    payload without a parallel path: `apply_technique_conditions(severity_bonus=,
    duration_bonus=)`, `remove_technique_conditions(removed_condition_rows=)`,
    `apply_technique_treatments(treatment_rows=)` (which now skips a target with no
    `CharacterSheet` instead of raising). `TechniqueFunction` gained `STRIKE` and `MEND` (15
    values). `render_payload_clauses(...)` (`services/technique_effects.py`) renders the
    "Deals / Applies / Strips / Treats" clauses for both a technique sentence and a vow row's
    summary; `validate_inert_removal_knobs` (`models/techniques.py`) is the shared removal-row
    knob check. Detail: `docs/systems/magic.md` "Vow added effects: the payload seams".
  - **Technique effect summary (#2898):** the one block every technique surface
    shows. `summarize_technique_effects(technique) -> TechniqueEffectPayload`
    (`services/technique_effects.py`, types in `types/technique_effects.py`)
    reads the payload tables - `TechniqueCapabilityGrant` /
    `TechniqueAppliedCondition` / `TechniqueDamageProfile` /
    `TechniqueRemovedCondition` / `TechniqueTreatment` (joined in
    #3682) / `TechniqueMoraleEffect` (joined in #4619) - none of which reached any display surface
    before, and renders both structured data and a plain-words line ("Cast on an
    ally, anywhere in the room, in the physical arena. Costs 5 anima. Applies
    Guarded."). A capability grant reads "Grants: X.": what one cast can
    do (#5503, ADR-5503). It **composes** `is_technique_hostile` and
    `derive_target_relationship` rather than restating them; no model field is
    added (`Technique.target_type`'s help text forbids a stored relationship).
    Cached on the row as `Technique.cached_effect_summary`; drop it with
    `invalidate_technique_payload_caches` after writing payload rows.
    Serialized once by `TechniqueEffectSummarySerializer` (`serializers.py`) and
    embedded as `effect_summary` on all four surfaces: `TechniqueSerializer`,
    `CGTechniqueOptionSerializer`, `CastableTechniqueSerializer` (which also
    gained `description`), and `TechniqueEntry` via `_build_magic_gifts`.
    Telnet: bare `cast` is the cast list, `sheet/magic` prints the same line;
    both and the web castable-techniques endpoint read
    `castable_techniques_for_sheet` (`world/scenes/cast_services.py`).
    Authoring gaps are reported, not guessed at —
    `technique_relationship_is_ambiguous` (payload rows carry more than one
    `target_kind`, so the derived relationship is a guess) and
    `technique_is_underspecified` (nothing authored at all), collected by
    `technique_effect_authoring_gaps()` and surfaced on `TechniqueAdmin` as
    columns + a filter. `technique_is_not_castable_standalone` (#3682) reports a
    third state — no `action_template`, so the cast gate refuses it and the cast
    list hides it while CG still offers it as a pick. It is a fact about the cast
    linkage, not a verdict: it stays out of `technique_effect_authoring_gaps()`
    (every authored technique lacks a template today) and filters in SQL on the
    admin instead. See magic.md "Technique effect summary".
  - **Per-caster technique forms (#2901):** the effect summary above describes
    the *authored* technique, which is the whole story for the two catalog
    surfaces (CG, the magic API) but not for the two per-character ones. A
    variant does not replace a technique — it makes an alternate version
    available — so the character sheet and the in-scene cast list carry a
    **list** of forms, not one resolved answer.
    `available_technique_forms(character, technique, *, character_technique=None,
    sheet=None) -> list[TechniqueFormPayload]` (`services/technique_forms.py`)
    returns the base form, each unlocked `TechniqueVariant` (at most one per GIFT
    thread resonance — `matching_variant` shadows lower tiers), and the next
    locked form per resonance as a visible goal.
    `technique_perks_by_technique` returns the active thread perks beside it, never
    inside it (ADR-0072; it replaced `technique_signature_payload`, #4458). Every entry is derived by **calling
    `resolve_specialized_variant`**, never by re-implementing its selection rule;
    the `is_default` marker comes from the `preferred_resonance=None` call, the
    path that folds in the active alt-self resonance override.
    No per-caster cache exists or is needed: a resolved form is fully determined
    by `(parent_technique, variant)`, so its summary caches on
    `TechniqueVariant.cached_effect_summary` (drop it with
    `invalidate_variant_payload_caches`). Serialized by
    `TechniqueFormSerializer`; embedded as `forms` on `CastableTechniqueSerializer`
    (unlocked only — the scene shows what you can work now) and on `TechniqueEntry`
    via `_build_magic_gifts` (the full catalogue plus `perks` and `next_perk`).
    `preferred_resonance_id` on the cast request is the web counterpart to
    telnet's `cast <tech> variant=<resonance>` (#1619); before #2901 the web had
    `use_base_form` alone and could not reach a specialized form at all.
    Since #5231 it also names the resonance a cast is worked in (separate from the form picker).
    See magic.md "Per-caster technique forms".
  - **Ritual Liturgy (#1352):** `RitualLiturgy` (OneToOne → `Ritual`; `opening_call`
    TextField — the officiant's authored ceremonial words; public, non-spoiler).
    Seeded alongside the Ritual of the Durance via `RitualLiturgyFactory`.
  - **Audere Majora + legend-deed minting (#953):**
    `RenownAwardConfig` (abstract base — relocated to
    `world/societies/renown_config.py` in #1621 so any app can inherit it
    without a magic import cycle; shared by `AudereMajoraThreshold`,
    `DramaticMomentType`, and the societies propaganda models; carries
    `magnitude` / `risk` / `reach` / `archetypes`; provides
    `as_renown_award_kwargs()`),
    `AudereMajoraThreshold` (inherits `RenownAwardConfig`; adds `deed_title`
    public field),
    `AudereMajoraCrossing` (inherits `AbstractClassLevelAdvancement` from
    `world.progression.models.advancement`; adds `chosen_path`, `legend_entry`
    OneToOneField → `societies.LegendEntry`; null when `risk == NONE` or no
    primary persona). Deed minting fires via `_mint_crossing_deed` in `cross_threshold`.
  - **Resonance-environment interaction (2026-05-16):** `AffinityInteraction` (9-row
    tuning table; gains `consequence_pool` FK), `ResonanceEnvironmentConfig` (singleton),
    `ResonanceAlignmentBoonTier` (authored ALIGNED boon tiers per affinity/magnitude band)
  - **Spec C Resonance Gain (endorsements + audit — #1138):** `ResonanceGainConfig`
    (singleton pk=1 tuning surface), `PoseEndorsement` (weekly deferred; `endorser_sheet`
    FK, `resonance` FK (PROTECT), `persona_snapshot` FK to `scenes.Persona` (SET_NULL;
    the endorsee's face), `endorser_persona` FK to `scenes.Persona` (RESTRICT, so a mask that endorsed cannot be deleted; the face the
    endorser wore when endorsing, what the endorser badge shows, #5290; on the shared
    `EndorsementBase`, so all four endorsement tables carry it),
    unique `(endorser_sheet, interaction)`; `awaiting_acceptance` since #5327 marks a witness's proposed
    resonance that waits for the poser, and settlement skips it), `SceneEntryEndorsement` (immediate flat
    grant; same FK shape, unique `(endorser_sheet, endorsee_sheet, scene)`),
    `StylePresentationEndorsement` (#1152 — immediate flat grant like scene-entry, keyed
    on the endorsee's claimed resonance rather than a pose; immutable, create+retrieve
    only, no settlement/delete), `ResonanceGrant` (universal audit ledger —
    discriminator `source` + typed source FKs). Read surface: `InteractionListSerializer`
    now nests `pose_kind`, `endorsee_sheet_id`, `endorsable_resonances`,
    `pose_endorsers`/`my_pose_endorsement`, `entry_endorsers`/`entry_endorsed_by_me` on
    every `GET /api/interactions/?scene=<id>` row. Frontend: `EndorsementControl` in
    `PoseUnit` (`frontend/src/scenes/components/`) — `kind` prop is `'pose' | 'entry' |
    'style'` (style added #2031), POSTing to `pose-endorsements/` /
    `scene-entry-endorsements/` / `style-presentation-endorsements/` respectively.
  - **Residence declaration + room aura, live end-to-end (#2036):** the room residence daily
    trickle (`TrickleSource.ROOM_RESIDENCE` since #5308; the `GainSource` of that name is
    legacy and no longer written) is reachable via a full declare→tag→tick loop:
    `SetPrimaryHomeAction` (`world.locations.services.set_primary_home`) writes
    `CharacterSheet.current_residence`, `tag_room_resonance`/`untag_room_resonance`
    (`world.magic.services.gain`) write/remove the room's aura as a
    `LocationValueModifier(key_type=RESONANCE)` row, and `residence_trickle_tick()` writes a
    `TrickleAccrual` row (an anima ritual harvests it, #5308) for the intersection of tagged and
    claimed resonances. A new character's
    apartment bedroom (#5819) becomes their residence at approval, so they reach the gate with
    zero manual step. A Sanctum's Ritual of Homecoming happens to write the same
    row shape onto its own room, so a resident Sanctum owner trickles from Homecoming growth
    for free — see `world/magic/CLAUDE.md` "Residence declaration + room aura tagging" for the
    full mechanism.
  - **Aura drift (#1737):** `CharacterAura`'s stored percentages recompute from
    `CharacterResonance.lifetime_earned` on every `grant_resonance()` call, firing
    achievements on authored `AuraAffinityThreshold` crossings; see magic.md
    §"Aura Drift (#1737)" for the full mechanism, including the new
    `GainSource.MISSION_REWARD` deed source.
  - **Distinctions grant/shape resonance (#1834):** `DistinctionResonanceGrant`
    (`world/magic/models/grants.py` — sidecar join, `distinctions.Distinction` × `Resonance`,
    fields `flat_amount_per_rank` / `earn_rate_bonus_per_rank`; lives in `world.magic` per
    ADR-0010). `GainSource.DISTINCTION` + `ResonanceGrant.source_character_distinction` typed
    FK. `ACCELERATED_GAIN_SOURCES` / `NON_ACCELERATED_GAIN_SOURCES` (ADR-0041, total
    classification test) gate which `GainSource`s get the earn-rate accelerator. See
    `docs/systems/distinctions.md` "Distinctions grant/shape Resonance" for the two axes
    (standing/currency vs. potency). Reverse direction (#2037):
    `DistinctionResonanceRankThreshold` (same module; unique `(distinction, resonance,
    rank)`, field `lifetime_earned_threshold`) — sustained accelerated-source gains rank up
    a **held** distinction via `check_distinction_rank_thresholds`; see distinctions.md
    "Reverse direction".
- **Handlers:**
  - `character.threads` (`CharacterThreadHandler`) — cached thread list,
    `passive_vital_bonuses(vital_target)` for tier-0 VITAL_BONUS
    aggregation, and the thread rows (#5123): `resonances_of(thread)` (leading first),
    `amount_of(thread, resonance)`; every writer of `ThreadResonance` rows calls
    `character.threads.invalidate()`
  - `character.resonances` (`CharacterResonanceHandler`) —
    `balance(resonance)`, `lifetime(resonance)`, `get_or_create(resonance)`,
    `most_recently_earned()` (used by Mage Scars)
  - `character.combat_pulls` (`CharacterCombatPullHandler` in `world/combat`)
    — `active()`, `active_for_encounter()`, `active_pull_vital_bonuses()`
- **Key Services:**
  - **Soulfray ladder (#4089, `world/magic/services/soulfray.py`):** the Soulfray template
    is whichever `ConditionTemplate` `SoulfrayConfig.condition` names (#4122; never matched by
    name): `soulfray_condition_id()`, `get_soulfray_template()`, `soulfray_stages()`
    (every `ConditionStage` of the Soulfray template, ladder order), `is_soulfray_stage(stage)`,
    `soulfray_ladder_summary() -> list[SoulfrayStageSummary]` (each stage's EFFECTIVE
    consequences - own pool entries merged with its shared parent's, two queries total -
    read by the admin Soulfray Stage Builder, the Required-content pools/death-risk probes,
    and `nonlethal_ceiling_for`), `nonlethal_ceiling_for(summaries)` (highest severity a
    non-lethal cast may reach: the lowest `severity_threshold` among stages that can kill,
    minus one, floored at 0; `None` when no stage with a threshold can kill). Authoring: the
    **Soulfray Stage Builder** (`src/web/admin/soulfray_builder/`) is the single page that
    edits a stage's own consequence pool, its shared parent, and each own row's effects
    (a shared parent's rows are drop/reweight only there); see
    `src/web/admin/CLAUDE.md`'s "Soulfray Stage Builder" section and `docs/systems/magic.md`'s
    "Soulfray" section.
  - Economy: `grant_resonance(character_sheet, resonance, amount, source, source_ref=None)`,
    `spend_resonance_for_imbuing(character_sheet, thread, resonance, amount) -> ThreadImbueResult`
    (rolls the paying resonance's affinity skill through `roll_imbue_bonus` and adds a share of the
    amount to the thread, #4456)
    (spends that held resonance and grows the thread's `ThreadResonance` row for it, #5123),
    `spend_resonance_for_pull(..., payers=None)` (low-level spend; called by the pull helpers; each
    thread pays from its payer, default its leading resonance),
    `preview_resonance_pull(..., payers=None) -> PullPreviewResult` (read-only preview; `per_thread`
    lists every held resonance as a payer option with its cost, perks and level read),
    `resolve_pull_effects(threads, tier, *, in_combat, target=None, ..., payers=None)`,
    `resolve_pull_payers(owner_sheet_id, thread_ids, payer_ids)` (`services/pull_payers.py`: the
    wire's thread-id to resonance-id map into held resonances),
    `refresh_leading_resonance(thread)`, `add_to_resonance_row`, `write_resonance_rows`,
    `payer_level_read(thread, payer)` (`services/thread_rows.py`: the level a payer's perks read at,
    `None` for no perks), `seed_creation_resonance(sheet, resonance, lifetime)` (creation's
    lifetime-only seed, `GainSource.CHARACTER_CREATION`),
    `cross_thread_xp_lock(character_sheet, thread, level)`.
    Pull commit is routed through `world/combat/pull_helpers.py`:
    `commit_combat_pull` (combat cast + clash), `build_cast_pull_declaration`,
    `resolve_pull_from_kwargs`. Non-combat cast calls
    `request_technique_cast(cast_pull=…)` instead.
  - **Burning resonance as a Strain option (#4736, `world/magic/services/burn.py`):**
    `resolve_burn` (a list of parts, one per resonance she holds: each part capped by its own balance, one
    ceiling = floor(runtime intensity x `StrainConfig.burn_per_intensity`) shared in proportion, one strain
    check, `StrainBurnReach` reach per outcome tier), `value_burn` (`Affinity.burn_value`;
    a hasty fall for an Abyssal acting aura burning another affinity converts at the Fall pair
    rate, corruption x `CorruptionConfig.hasty_fall_multiplier`), `preview_burn`, `capped_burn`,
    `announce_burn`; types `BurnPartRequest`, `BurnPartResult`, `BurnResult`, `BurnValuation`, `BurnPreview`,
    `SafeAmount`, `SurplusDraw`. Rides the pull:
    `spend_resonance_for_pull(burn=<BurnResult>, burned_for=)`, `PullBurnPart` rows (`combat_pull` or
    `scene_declaration`, `resonance`, `requested`, `reached`, `valued_points`, `strain_units`, `hasty_fall`,
    `forced`) on `CombatPull.burn_parts` (+ `burned_for`) and `SceneActionPullDeclaration.burn_parts` (#5347);
    a pull may mix resonances, each thread paid from its own, and a burn may name any resonance she holds;
    one burn strains only the declared action
    (`use_technique(combat_burn_for=)`); `StrainConfig.engagement_share_percent` feeds a share of
    the strain bonus into `CharacterEngagement.intensity_modifier`. Telnet
    `burn=<resonance>:<points>[,...]` on `cast` and `clash` (`resonance=` is refused); web `pull_burn`
    (combat dispatch) and `pull.burn` (scene cast), each a list of `{resonance_id, points}`; the pull
    preview carries a `burn` block with one row per resonance, plus `safe` and `power`. See `docs/systems/magic.md` "Burning Resonance as a Strain
    Option". The web declaration's focused-cast pull is now committed by
    `CombatRoundContext._commit_focused_pull` (it was dropped before).
  - **What the fight's requests answer when refused (#5838):** every `CombatEncounterViewSet` request that
    dispatches an action returns the action's own sentence as `detail` (`_answer`); the view's fixed line is
    used only for an action with no sentence. A request may send `labels` beside its ids, the names the
    page showed, and a not-found line quotes them (`'Tomas' not found.`, never a name the server looked
    up). The fight panel sends them for the ally or foe it names. Begin Round and Resolve Round answer with
    `RoundStepRefusedError.user_message`. The fight panel shows the sentence: beside the button, or as a
    toast for Join, Leave, the combo upgrade and the specialist choice. A passive-slot declaration keeps the
    focused cast's Fury step and accepted Soulfray risk (`CombatRoundContext`).
  - **Passive slots and the fight's state (#5848):** a passive slot takes a technique of its own
    `action_category`. The fight panel lists only those (`ActionDeclarationCard`), and
    `_validate_passive_slot` refuses any other with `PASSIVE_WRONG_CATEGORY`; a passive the round's row
    already holds is left alone. Telnet `cast/secondary` takes the slot from the technique. A declaration
    or round step made at the wrong moment answers with `fight_moment_sentence(status)`
    (`declaration_validation.py`): in the combat services, at the actions' declaring gates
    (`not_in_round_message`), and on a cast sent from the page (`_require_declaring_round`). Setting
    off an object keeps "The declaration window for this round is closed." An unfit character reads
    `CANNOT_ACT_SENTENCE`. A refused leave reads `leave_refusal(sheet)`: the fight's kind or moment
    while the seat is active, otherwise that they have left, or that a GM removed them, for a fight
    in this room.
  - **The Abyss in a Primal cast, affinity edges and held nudges (#5347, ADR-5347-A, -B, -C) [BUILT & WIRED]:**
    `world/magic/services/surplus.py` (`safe_amount`, `thread_abyss_amounts`, `spread_surplus`,
    `without_infection_rows`, `declared_combat_burn`; the safe amount is the Abyss's share of the pulled threads
    plus spare control at `StrainConfig.safe_burn_per_spare_control`, the surplus is the Abyssal points reached
    past it), `roll_containment` and `surplus_context` in `services/soulfray.py` (one containment roll for the
    mishap draw and every Soulfray stage draw), `EffectType.INFECT_FROM_SURPLUS` with
    `ConsequenceEffect.infection_target` (`InfectionTarget`) and `surplus_percent`, `forced_burn.py`
    (`compelled_burn`, `with_forced_part`; `CompulsionWant.WORK_RESONANCE`, `Compulsion.resonance`,
    `ConditionStruggleBand.forced_burn_percent`, `impulses.pressing_resonance`), `entity_affinity.py` (`entity_affinity`,
    `beaten_affinity`), `edges.py` (`edge_lines`, `defence_edge_modifier`, `edge_target_for_cast`;
    `AuraPowerConfig.affinity_edge_percent` and `edge_mitigation_percent_per_skill_point`),
    `earn_scaling.py` (`scale_earned_gain`, `crowded_aura_percent`; `Affinity.other_affinity_gain_floor_percent`),
    `cast_preview.py` (`preview_cast_power`, `cast_power_parts`; `CastPowerPreview`, `PowerPart`), `Wound.source_affinity`,
    `ConditionResonanceEffect` and `ResonanceEffectAction`, `GainSource.SURPLUS_INFECTION` /
    `CONDITION_EFFECT` and the matching `CorruptionSource` members, `AlternateSelf.assumption_act` with
    `TransformationCause`, `Situation.THREAD_TIE_IN_DANGER` / `COVENANT_IN_BAD_SHAPE` / `TARGET_AFFINITY` /
    `WOUND_SOURCE_AFFINITY`, and `world/conditions/consent.py` (`needs_consent_hold`, `hold_for_consent`,
    `answer_condition_consent`, `held_nudges`; `ConditionInstance.awaiting_consent`; action
    `answer_condition_consent`, telnet `nudge`). `ClashConfig.affinity_tilt_coefficient` and `clash.affinity_tilt`
    were removed. See magic.md "Burning Resonance as a Strain Option" and "Affinity edges, one affinity read, a
    crowded aura and held nudges".
  - Distinction → resonance (#1834, `world/magic/services/distinction_resonance.py`):
    `reconcile_distinction_resonance_grants(character_distinction)` (establish + idempotent
    seed top-off; called by `create_distinction_modifiers`/`update_distinction_rank`),
    `distinction_earn_rate_for(character_sheet, resonance) -> Decimal` (summed earn-rate
    bonus; read by `grant_resonance` for `ACCELERATED_GAIN_SOURCES`),
    `check_distinction_rank_thresholds(character_sheet, resonance)` (#2037 reverse
    direction — ranks up held distinctions past authored
    `DistinctionResonanceRankThreshold` rows; called by `grant_resonance` for
    `ACCELERATED_GAIN_SOURCES` only, failure-isolated). Potency (POWER axis):
    `power_flat_bonus_for_resonance(sheet, resonance_id) -> int`
    (`world/mechanics/services.py`) folded into a standalone pull by
    `_fold_distinction_pull_bonus` (`world/magic/services/resonance.py`); a cast already
    reads the same modifier via `_derive_power`'s FLAT stage.
  - **Target-aware pull modulation (#1831, #1849):** `resolve_pull_effects`'s `target` param
    (the live cast/combat target; `PullActionContext.target` in `world/magic/types/pull.py`,
    populated by `commit_combat_pull` and `use_technique`'s `pull_target` kwarg) is fed
    through `apply_target_modulation(thread, target, effect_row, base_scaled)`
    (`world/magic/services/pull_modulation.py`) — the per-`target_kind` modulation seam
    (no-op unless a rule is registered for `thread.target_kind`). Two rules registered:
    `court_regard_modulation(...)` (`world/magic/services/pull_modulation_court.py`) empowers
    a COVENANT_ROLE pull by the Court leader's signed `NpcRegard` (#1717) for the target,
    sign-directed by `ThreadPullEffect.regard_polarity` (`RegardPolarity`: OFFENSIVE /
    PROTECTIVE / NEUTRAL, `world/magic/constants.py`). Tuning constant
    `COURT_REGARD_PULL_K` (placeholder, `1.0`). `relationship_bond_modulation(...)`
    (`world/magic/services/pull_modulation_relationship.py`, #1849) empowers a
    RELATIONSHIP_TRACK pull by the tie's own `CharacterRelationship.pair_depth()` (#3957 —
    both sides' depth pooled) to the thread's threaded person, when the live target IS that
    person or is hostile toward them (a side whose `conflict` exceeds its `affection`) — no
    polarity gate, saturating-curve magnitude via
    `RelationshipBondPullTuning` (staff-tunable singleton). Two additive valence-aware
    terms (#2034, ADR-0110) layer on top: **fraught** (keyed on
    `min(affection, conflict)` — rewards a
    bond moved in both directions at once) and **devotion** (keyed on
    `max(0, pair_depth() - devotion_threshold)` — rewards depth alone, no
    ritual gate), each with its own tuning columns on the same singleton. The combat-UI picker
    (`compute_thread_applicability`, `world/magic/services/pull_applicability.py`) surfaces
    `InapplicabilityReason.COURT_LEADER_NO_STAKE` / `RELATIONSHIP_NO_STAKE` respectively when
    no candidate effect would ever be empowered against the given `target_persona_id`.
  - Thread lifecycle: `weave_thread(...)`, `update_thread_narrative(...)`,
    `imbue_ready_threads(character_sheet)`, `near_xp_lock_threads(...)`,
    `threads_blocked_by_cap(character_sheet)`
  - Thread XP-lock crossing: `cross_thread_xp_lock(character_sheet, thread, level)` —
    reachable via the legacy `POST /api/magic/threads/{id}/cross-xp-lock/` web action
    and via the shared Unlock Shop (`/api/progression/unlocks/purchase/` + telnet
    `progression unlock thread=<id> level=<n>`)
  - ThreadWeaving acquisition: `compute_thread_weaving_xp_cost(unlock, learner) -> int`,
    `accept_thread_weaving_unlock(learner, offer) -> LessonPurchase` (the unlock row and the lesson's
    bonus, #4456). A weaving lesson and a taught Gift unlock (`spend_xp_on_gift_unlock`) keep their fixed
    XP price and roll afterwards: `award_lesson_bonus(learner, activity, *, teacher, label)`
    (`services/lesson_bonus.py`) awards development points to the skills staff mapped to
    `THREAD_WEAVING` or `GIFT_LEARNING`, sized by `LessonOutcomeAward` per outcome tier and
    `GiftAcquisitionConfig.lesson_difficulty_level`
  - Cap helpers: `compute_anchor_cap(thread) -> int` (FACET uses
    `lifetime_earned // DIVISOR`; COVENANT_ROLE uses `current_level × 10`; SANCTUM uses
    `sanctum.feature_instance.level × 10`; GIFT: the owner's level cap; ORGANIZATION: the
    org's granted cap), `compute_level_cap(character_sheet) -> int` (character level ×
    10, #4585), `compute_effective_cap(thread) -> int` (min of the two),
    `thread_rung(level) -> int` (`level // 10`, #5091: an internal step for formulas tuned
    per 10 thread levels, never shown; every authored thread threshold is a stored level
    compared directly), `is_thread_crossing_level(level) -> bool` (30, 60, 110, 160, 210)
  - Specialization engine (ADR-0055 — #1578, `world/magic/specialization/services.py`):
    `resolve_specialized_variant(*, entity, character)` (the one resolver — Technique →
    `_ResolvedTechnique` value object with variant deltas; CovenantRole → cached-handler
    read; `resolve_effective_role` is a shim over it),
    `gift_resonances_for(character, gift) -> list[Resonance]` (derive-on-read seam
    replacing `technique.gift.resonances.all()` at the four cast sites; the thread's resonances,
    leading first),
    `provision_latent_gift_thread(sheet, gift, *, resonances)` (idempotent level-0 GIFT
    thread at CG, one thread per gift with a row at 0 per resonance). Discovery ceremony
    `fire_variant_discoveries(*, thread, starting_level, new_level)` in
    `world/covenants/discovery.py` dispatches on `target_kind` (COVENANT_ROLE → single
    parent; GIFT → iterate `gift.techniques`); called from `spend_resonance_for_imbuing`.
  - Path-crossing grant (ADR-0055 (Gift × Path) leg — #1579): `PathGiftGrant`
    (`world/magic/models/grants.py`, per `(path, gift)` curated `starter_techniques` M2M) +
    `grant_path_magic(sheet, path) -> PathMagicGrantResult` (`world/magic/services/path_magic.py`,
    idempotent — mints CharacterGift + latent GIFT thread + CharacterTechnique rows via the shared
    `grant_gift_to_character` primitive, announces via `AccessChangeSource.PATH_ADVANCEMENT`).
    Fired through the `cross_into_path(sheet, path)` seam (`world/progression/services/advancement.py`)
    used by **both** `cross_threshold` (Audere Majora) **and** the Ritual of the Durance level-3
    POTENTIAL semi-crossing (`_maybe_semi_cross_into_potential_path`, ADR-0063 — no Audere Majora).
    Proven by `test_path_crossing_grant_e2e.py` + `test_advancement.py::DuranceSemiCrossingTests`.
  - **CG catalog magic — Path → Tradition → Gift → Technique (#2426, ADR-0136):**
    `TraditionGiftGrant` (`world/magic/models/grants.py`, per `(tradition, gift)`
    grant with a `special_techniques` M2M — a Gift the tradition favors; since #4659 it no
    longer gates the CG Gift pick, any tradition may teach any Major Gift).
    `PathGiftGrant.starter_techniques` is now read as CG pick *availability*
    (the techniques for that Path and Gift; a `TraditionGiftGrant` listing restricts a
    technique to the listing traditions, #4555, ADR-4555-A), not an automatic grant — `grant_path_magic`
    still mints from the same rows at the level-3 Durance semi-crossing (ADR-0063,
    unchanged). `EffectType.category` (`TechniqueCategory` choices — Offense/Defense/
    Enhancement/Affliction/Utility) is the player-facing archetype grouping, replacing
    the retired `Cantrip.archetype`; `Gift.codex_entry` / `Technique.codex_entry`
    (nullable FKs → `codex.CodexEntry`) back the expanding-card → lore-modal pattern
    (#2410) on every CG catalog card. Read service (`world/magic/services/cg_catalog.py`):
    `get_gift_options(tradition, path) -> list[Gift]` /
    `cg_gift_offerings() -> GiftOfferings` (every tradition and path pairing that offers a gift,
    #5197: the "Not Yet Implemented" marks and the dashboard read it) /
    `get_technique_options(path, gift, tradition) -> TechniqueOptions` (callers pass
    `draft.selected_tradition` / `draft.selected_path`); both filter pools through
    `cg_technique_queryset(*, include_unready, exclude_gated) -> QuerySet[Technique]`,
    and `cg_takeable_techniques()` is the picker's rule the Required content dashboard
    also reads (#4545); `tradition_listings(gift_ids)` / `offered_to_tradition(technique_id,
    tradition_id, listings)` are the Tradition restriction, shared with Academy training and
    `grant_path_magic` (#4555). The rankable
    **Tradition Training** distinction (`ModifierTarget` "Starting Technique Picks")
    adds +1 CG technique pick per rank above the Unbound baseline of 1, read via
    `CharacterDraft._get_distinction_bonus`. `Organization.tradition` (nullable FK →
    `magic.Tradition`, specific→general per ADR-0010) marks an org as a tradition's
    teaching structure; `Tradition.society` (no live consumer) was dropped. The `Cantrip`
    model + its full API/admin/frontend stack were removed. See `docs/systems/magic.md`
    and `docs/systems/character_creation.md` for the CG stage/endpoint detail.
  - **Technique personalization at creation (#4099, ADR-4099) [BUILT & WIRED]:** CG's
    Gift stage offers, per chosen technique, a free name/description plus a priced
    perk (`ThreadPerk` with a `creation_point_cost`), early form (`TechniqueVariant`), and price
    (`Restriction`, `kind=PRICE`) whenever staff set that row's `creation_point_cost`.
    A price may consume carried items (`PriceComponentRequirement`) and inflict a
    condition (`Restriction.inflicted_condition`) on each cast that pays it;
    `price_paid_for_cast` (`world/magic/services/technique_personalization.py`), called
    once in `use_technique`, is the one decision, and a caster lacking a component casts
    without the price. Picks live on `CharacterTechnique` (the hold), never the catalog, and are written at
    finalize by `apply_creation_personalizations`
    (`world/magic/services/creation_personalization.py`); the perk pick (draft key `perk_id`) writes a holding at no perk points and also weaves a
    TECHNIQUE thread up to `CREATION_PERSONALIZATION_MAX_LEVEL` (10, a new character's level cap in stored thread
    levels, #4585/#5091) via
    `weave_creation_technique_thread`, so creation never skips a crossing. The old hard
    level-30 floor on signing is gone; `ThreadPerk.min_thread_level` is the only
    gate, so perks keep opening in play as the thread is imbued. Endpoint: `GET
    drafts/{id}/personalization-options/`. Supersedes part of ADR-0136 ("personalization
    starts at level 3"). See `docs/systems/magic.md`'s "Technique personalization"
    section and `docs/systems/character_creation.md`'s Magic API section.
  - **The Glimpse's cards and memory (#5292, ADR-5292):** an answer of Trigger, The
    Reflection, Tone or Consequence carries one card, free with the answer (a
    `DistinctionOffer` of the Glimpse chapter, always bundled); every axis takes one
    answer. `GlimpseMemory` (`CharacterAura.glimpse_memory`,
    `DistinctionOffer.glimpse_memory`, `Beginnings.no_glimpse_memory`).
    `services/glimpse.py`: `write_glimpse(aura, *, by_staff, answers, story)` (the one
    in-play write; final for the player), `give_glimpse_cards(aura)`,
    `set_glimpse_memory(aura, memory)`, `player_can_finish_glimpse(aura, *, path_id)`.
    Draft side: `world/character_creation/glimpse.py` and `offers.glimpse_cards(draft)`.
  - **Guided Glimpse Story (#2427):** `GlimpseTag` (`models/glimpse.py`, content model —
    `CONTENT_MODELS` `magic.glimpsetag` — `axis` (`GlimpseTagAxis`), `name`, `slug`
    natural key, `description`, `example`, `sort_order`, `is_active`, `stands_alone`
    (#5193: cannot be chosen with any other tag of its axis)),
    `CharacterGlimpseTag` (instance data, never exported; `aura` FK
    `related_name="glimpse_tags"`, `tag` FK PROTECT, unique per `(aura, tag)`).
    A tag's suggested distinctions are `character_creation.DistinctionOffer` rows
    (`chapter=glimpse`, `glimpse_tag=<tag>`; #3675, retired the tag's own
    `GlimpseTagDistinctionSuggestion` pairing table). `GlimpseTagAxis`/`GlimpseState`/`GLIMPSE_AXIS_CONFIG`
    (`constants.py`) — five axes (TRIGGER single-select, what caused the
    awakening [#2611]; TONE single-select; CONSEQUENCE, WITNESS, SENSORY
    multi-select, SENSORY renders as prose prompts) and the NOT_STARTED/TAGS_ONLY/
    COMPLETE deferral cache. `GlimpseTag.paths` (M2M to `classes.Path`, empty =
    all paths; #2611) gates tag visibility by path. `CharacterAura.glimpse_state` (cache maintained
    exclusively by `world.magic.services.glimpse`, mirrors the `is_secret`
    FK-presence precedent) + `world.distinctions.models.CharacterDistinction
    .from_glimpse` (nullable FK → `CharacterAura`, SET_NULL — provenance, mirrors
    `CharacterDistinction.secret`). Services (`services/glimpse.py`):
    `refresh_glimpse_state(aura) -> GlimpseState`, `set_glimpse_tags(aura, tags, *,
    axis)` (refuses a stand-alone tag beside another), `keep_stand_alone(tags)`,
    `set_glimpse_prose(aura, text, *, edited_by)` (versioned, #4224), `link_distinction_to_glimpse(character_distinction,
    aura)` / `unlink_distinction_from_glimpse(character_distinction)`. CG finalize
    (`world.character_creation.services.finalize_magic_data`) consumes
    `draft_data["glimpse_tag_ids"/"glimpse_story"]` through these services;
    `link_distinction_to_glimpse` is now called per picked distinction whose
    `offer_ids` name a `DistinctionOffer` with `glimpse_tag` set, not a separate
    `glimpse_linked_distinction_ids` draft_data key (#3675, see
    `docs/systems/magic.md`'s Glimpse section). API: CG catalog `GET
    /api/character-creation/glimpse-tags/` (`CGGlimpseTagViewSet`, filterable
    by `?axis=` and `?path_id=<N>` [#2611], embeds
    `offers` (its own active `DistinctionOffer` rows, #3675)) + four `CharacterAuraViewSet` actions
    (`set-glimpse-tags` / `set-glimpse-prose` / `link-glimpse-distinction` /
    `unlink-glimpse-distinction`). Sheet payload: `AuraData.glimpse_story` /
    `.glimpse_state` / `.glimpse_tags` / `.can_finish_glimpse` (privileged-only);
    `DistinctionEntry.is_from_glimpse`. Frontend: `GlimpseFlow` (shared,
    presentational), mounted by CG's `GlimpseSection` and the character sheet's
    `GlimpseEditorDialog` ("finish later"). See `docs/systems/magic.md`'s "Guided
    Glimpse Story (#2427)" section for the full detail.
  - Soul Tether config: `get_soul_tether_config() -> SoulTetherConfig` (lazy pk=1 singleton)
  - Soul Tether events: `SOUL_TETHER_DISSOLVED` emitted by `dissolve_soul_tether`
  - Soul Tether strain: `CharacterSheet.get_tether_strain_stage() -> int` (current Sineater
    Strain stage; one shared condition per Sineater; used in the Sineating plea's offer payload)
  - **Sineating and the Mire (#5177, ADR-5177):** Sineating is a ritual with a roll, asked for by the
    Sinner's pose and performed by the Sineater's pose: `services/sineating.py` (`request_sineating`,
    `perform_sineating`, `decline_sineating`, `sineating_lines`, `sineating_is_ready`,
    `sineating_options_for`), actions `entreat_sineating` / `perform_sineating` / `decline_sineating`
    (`actions/definitions/sineating.py`), pose fields `sineating_role` / `sineating_partner_id` /
    `sineating_units`, telnet `pose/entreat` and `pose/sineat`, `sineater decline|pleas|brace|rescue`,
    REST `GET /api/magic/sineating-options/` and `POST /api/magic/soul-tether/sineating/decline/`, React
    `SineatingRow`. The Mire is corruption a Sineater carries for their Sinners (`services/mire.py`:
    `take_on_corruption`, `release_mire`, `corruption_that_can_move`, `add_to_largest_holding`,
    `mire_carried_by`; `MireHolding`); it is settled through the settling rite by Absolve, Condemn or Succumb
    (`services/mire_settling.py`; `Reflection.tether`, `ReflectionTargetKind.BURDEN`, telnet
    `mire:<Sinner>`), and the fall pays every Sinner. Forming a tether also weaves the Sineater's own thread
    (`ensure_sineater_thread`, `default_sineater_resonance`); presence is by character
    (`shared_active_scene`, `sineater_has_fallen`, `SineaterFallenError`); the Soul Tether detail is read
    only by the bond's two parties and staff.
  - **Impulses (#5177):** `services/impulses.py` (`corruption_display_name`, `impulses_now`,
    `refresh_impulses`, `earned_in_scene`, `give_in_to_compulsion`), `CorruptionConfig` stage fields and
    `compulsion_condition`, `Resonance.impulse_text`, `ImpulseShown`, `CorruptionSource.INDULGED`;
    the `impulses` list on `GET /api/magic/kindled-resonances/` and telnet `resonance kindled`; React
    `KindledResonancesPanel`.
  - VITAL_BONUS routing: `recompute_max_health_with_threads(character_sheet) -> int`,
    `apply_damage_reduction_from_threads(character, damage_amount) -> int`.
    `recompute_max_health_with_threads` calls `world.vitals.services.recompute_max_health`,
    which derives the base from `derive_base_max_health` when `base_max_health IS NULL`.
  - **Level-derived health (#1256, `world.vitals.services`):**
    - `derive_base_max_health(character_sheet) -> int` — base = class_term + stamina_term +
      covenant_term. Reads `effective_combat_level`; class_term sums
      `ClassStageHealthRate.health_per_level` per level via `stage_for_level`; stamina_term =
      `stamina × VitalsConsequenceConfig.stamina_to_health_weight`; covenant_term via
      `covenant_role_health`. Used when `CharacterVitals.base_max_health IS NULL`.
    - `covenant_role_health(character, level) -> int` — sum of
      `level × CovenantRoleBonus.bonus_per_level` over ENGAGED roles targeting the
      `max_health` ModifierTarget; one DB query, no query-in-loop.
  - Thread survivability baseline (#1175): `survivability_baseline(character, vital_target) -> int`
    (soft-capped formula `round(cap × S / (S + half_saturation))` keyed by
    `ThreadSurvivabilityTuning`; injected into DR and MAX_HEALTH paths above),
    `get_thread_survivability_tuning(vital_target) -> ThreadSurvivabilityTuning | None`,
    `seed_thread_survivability_tuning()` (idempotent; called by dev seed)
  - Resonance-environment (2026-05-16): `magical_profile(character_sheet) -> CharacterAura | None`
    (derived magic-capability gate; None = Quiescent);
    `resonance_environment_for_cast(*, caster_sheet, room_profile, technique)` (OPPOSED
    backfire, called as "Step 10" in the technique-use orchestrator);
    `refresh_resonance_alignment(*, character_sheet)` / `clear_resonance_alignment(*,
    character_sheet)` (ALIGNED presence buff, wired to `Character.at_post_move` /
    `at_pre_move` / `at_post_unpuppet`)
  - Outfit trickle (Spec D PR1, changed by #5308): `outfit_daily_trickle_for_character(sheet) -> int`:
    writes `TrickleAccrual` rows (source=OUTFIT_TRICKLE, `outfit_item_facet` typed FK) for each
    worn item with matching facets, and returns how many; the rows wait until an anima ritual
    harvests them as `GainSource.TRICKLE_HARVEST` grants. `ResonanceGrant` rows with source
    OUTFIT_TRICKLE exist only from before #5308. `resonance_daily_tick()` calls this alongside
    the residence trickle
  - Effect palette (#1584):
    `ensure_effect_palette_content()` (`world/magic/effect_palette_content.py`) — idempotent
    entry point that seeds all 9 castable effects (Summon Spirit, Aegis Field, Mirror Ward,
    Phase Step, Phase Jump, Barricade, Ghostform, Earthmeld, Force Grip). Calls individual
    `ensure_*_content()` sub-builders. Effect handlers live in
    `world/magic/services/effect_handlers.py`: `absorb_pool`, `reflect_damage`, `blink_dodge`,
    `summon_ally`, `move_position`, `create_obstacle`; adapters: `summon_ally_on_condition`,
    `move_position_on_condition`, `create_obstacle_on_condition`, `init_absorb_buffer`.
    See magic.md §"Effect Palette" for the full handler/adapter table.
    `strike_back(*, payload, instance)` (#4584) is read directly where combat damage lands on a PC
    (`_answer_with_strike_backs`), not through a flow; `UNTIL_USED` wards and the `*_on_condition`
    markers end after a successful fire through `spend_condition_use`.
  - Ally + party ward variants (#2208, ADR-0118): Aegis Ward/Communion, Mirror Vigil/Communion,
    Phase Guard/Communion — ALLY SINGLE/FILTERED_GROUP Technique variants of the three reactive
    wards above (no new ConditionTemplates); reactive fire (`_try_spend_reactive`) and upkeep
    (`drain_reactive_upkeep`) both debit `ConditionInstance.source_character`, falling back to
    the bearer, so an ally ward strains its caster; an unpaid fire narrates via
    `_narrate_reactive_fizzle` (#3574). See magic.md §"Ally + party ward variants".
  - Technique authoring draft workbench (#1496):
    `get_or_start_draft(character) -> TechniqueDraft`,
    `discard_draft(character)`,
    `set_draft_fields(draft, **fields) -> TechniqueDraft`,
    `add_draft_restriction` / `remove_draft_restriction`,
    `add_draft_capability_grant` / `add_draft_damage_profile` / `add_draft_applied_condition`
    and `remove_*` counterparts (`services/technique_draft.py`).
    `draft_to_design(draft) -> TechniqueDesignInput` — completeness gate → design input.
    `validate_design_for_character(design, policy, character)` (`services/technique_builder.py`)
    — gift-ownership gate; single source of truth (telnet + web converge on it).
  - Standalone casting (#1306):
    `ensure_technique_cast_content()` (`seeds_cast.py`) — idempotent seed: shared
    "Technique Cast" `ActionTemplate` + fallback `CheckType` + graded "Magic: Technique
    Cast" `ConsequencePool`; called by the magic dev seed.
    `get_standalone_cast_template()` (`seeds_cast.py`) — retrieves the shared
    ActionTemplate; used as default by `create_technique`.
    `ensure_magic_check_type()` / `get_magic_check_type()` (`seeds_cast.py`, #5394) — the
    shared "Magic Check" `CheckType` every character with a Path rolls for a magic check; it
    holds no trait row and no aspect row, and `world/seeds/config_prerequisites.py` ensures it
    before a content load.
    `resolve_cast_check(character, technique)` (`services/magic_skills.py`) — the one
    resolver of a magic check: the shared check type plus the technique skill and the Path's
    stats as terms, or the template check and the technique skill for a caster with no Path.
    `ensure_character_magic_check_type(character_sheet, *, stat, skill)` (`seeds_checks.py`)
    — synthesizes a per-character `CheckType` (name from `character_magic_check_type_name()`)
    for the stat + skill of the character's anima ritual. No magic check rolls it (#5394).
    `get_character_anima_ritual(character)` (`services/anima.py`) — retrieves the
    character's personal SCENE_ACTION `Ritual` (their anima ritual): the one her roster
    entry knows (`CharacterRitualKnowledge`), never her account's (#5280);
    `character_scene_action_rituals(character_id)` is the shared query.
    `provision_player_anima_ritual(...)` (`services/anima.py`) — creates a player's anima
    ritual and points `RitualCheckConfig.check_type` at her per-character check.
    Since #5394 creation and staff Grant magic no longer call it; `define_anima_ritual(sheet, account,
    *, name, description, stat, skill, primal=None, outward=None)` does (#5210), the one writer of a
    first ritual from a player's picks. `POST /api/magic/anima-ritual/define/` reaches it through
    `create_first_ritual` (`world/npc_services/anima_ritual_teaching.py`, #5603).
  - Technique morale effect (#4619, ADR-4619-A): `TechniqueMoraleEffect` (one-to-one payload
    row, `Technique.cached_morale_effect`), `TechniqueDraftMoraleEffect` (draft copy), shared
    columns and `compute_morale` on `AbstractMoraleEffect`; `MoraleEffectSpec` /
    `TechniqueDesignInput.morale_effect` (builder, priced per point like damage);
    `set_draft_morale_effect` / `clear_draft_morale_effect` (`services/technique_draft.py`);
    `_morale_valuation` (`services/technique_power_eval.py`, ESTIMATE). Detail:
    `docs/systems/magic.md` "Technique morale effect".
  - Technique targeting (#1321):
    `derive_target_relationship(technique) -> ConditionTargetKind` (`world/magic/services/targeting.py`)
    - ENEMY if hostile (damage, an ENEMY condition or removal, or a morale row, #4619); ALLY if
    any applied, removed or treatment row has `target_kind=ALLY`; ENEMY if a treatment row
    targets an enemy; else SELF.
    Hostility itself reads the payload rows only — `EffectType.base_power` is a
    magnitude knob and is NOT consulted (ADR-0281, #3682): it used to be, which
    made all 54 authored Defense techniques classify as hostile.
    `validate_cast_target(*, technique, initiator_persona, target_personas)` — raises
    `InvalidCastTarget` on cardinality or relationship violations.
    `resolve_targets(*, technique, initiator_persona, supplied_personas) -> list[Persona]` —
    expands `Technique.target_type` to concrete personas (SELF→caster; SINGLE→one;
    AREA→everybody else the caster can see in the room; FILTERED_GROUP→the picked people,
    whom `request_technique_cast` has checked she can see). Who she can see is `PersonSeen`, as
    in the picker (#5774).
    `apply_technique_conditions(*, technique, success_level, effective_power, targets_by_kind,
    source_character) -> list[AppliedConditionResult]` (`world/magic/services/condition_application.py`)
    — shared by both combat and standalone cast paths; extracted from combat's `_apply_conditions`.
    `Technique.target_prerequisites` (#1793, M2M to `mechanics.Prerequisite`) — Property-gated
    targeting precondition; enforced symmetrically in both cast paths — non-combat
    (`validate_cast_target`/`resolve_targets`, `world/magic/services/targeting.py`) and combat
    (`_check_combat_target_prerequisites`/`_filter_by_target_prerequisites` under
    `resolve_combat_technique`, `world/combat/services/`): SINGLE and SELF raise
    `InvalidCastTarget` pre-flight (SELF checks the caster directly); AREA/FILTERED_GROUP get NO
    pre-flight check and instead silently filter ineligible targets out of the resolved set.
    `Prerequisite.evaluate` counts a property an active condition grants (template or current
    stage `properties`) as present at value 1, so "only bleeding enemies" works (#4811).
  - Dramatic moment tagging (#1139):
    `create_dramatic_moment_tag(*, character_sheet, moment_type, tagged_by, scene, interaction=None) -> DramaticMomentTag`
    — validates resonance claim + per-scene cap; atomically creates tag, calls
    `grant_resonance(source=DRAMATIC_MOMENT)`, and calls `fire_renown_award` for the
    primary persona (skipped if none)
- **Key Methods:** `CharacterAura.dominant_affinity` / `percent_for(affinity)` (shares are `CharacterAuraShare` rows), `Affinity.objects.get_celestial_affinity()` and siblings,
  `Thread.target` (populated FK), `Thread.display_name`, `Thread.resonance_rows` (the
  `ThreadResonance` rows, leading first),
  `ThreadWeavingUnlock.display_name`
- **Enums:** `TargetKind` (Thread discriminator — values: TRAIT,
  TECHNIQUE, FACET, RELATIONSHIP_TRACK, RELATIONSHIP_CAPSTONE, COVENANT_ROLE,
  MANTLE, SANCTUM; bare ROOM removed), `EffectKind` (ThreadPullEffect — includes
  `RESISTANCE`: species-gift drawback mitigation, #1580; `resistance_amount` +
  optional `resistance_damage_type` FK; `target_gift` FK on `ThreadPullEffect` scopes
  passives to a specific gift; `get_pull_effects_for_thread` resolves gift-specific
  then generic rows),
  `VitalBonusTarget`, `RitualExecutionKind`, `AnimaRitualCategory`,
  `PendingAlterationStatus`, `AlterationTier`,
  `ConditionTargetKind` (SELF/ALLY/ENEMY — `world/magic/models/techniques.py`; derived
  relationship axis for targeting, distinct from `ActionTargetType` cardinality),
  `ActionTargetType` (SELF/SINGLE/AREA/FILTERED_GROUP — `actions/constants.py`; per-technique
  cardinality field `Technique.target_type`)
- **Exceptions (used by services + views):** `AnchorCapExceeded`,
  `InvalidImbueAmount`, `ResonanceInsufficient`, `WeavingUnlockMissing`,
  `RelationshipBondNotOwned` (weaving a RELATIONSHIP_TRACK/RELATIONSHIP_CAPSTONE
  thread on a track/capstone row whose `relationship.source` isn't the weaver, #2033),
  `XPInsufficient`, `RitualComponentError`,
  `NoMatchingWornFacetItemsError` (FACET thread pull with no worn matching item),
  `InvalidCastTarget` (`world/magic/services/targeting.py`; raised by `validate_cast_target`
  on cardinality/relationship violations),
  `NoActiveTechniqueDraft` (no draft to work with),
  `TechniqueDraftIncomplete` (required fields missing at `draft_to_design` time; its subclass
  `TechniqueDraftMoraleRemovesNothing` refuses a draft morale row that removes no morale, #4619),
  `UnknownTechniqueVocab` / `UnknownGift` (unknown vocab/gift name in telnet parser),
  `GiftNotOwned` (character doesn't own the design's gift; `validate_design_for_character`),
  `TechniqueRequirementsNotMet` (#4097; `charge_and_learn` raises this when an active
  requirement targeting the technique is unmet; `.failed` carries the per-requirement
  messages),
  `TrainingFundsInsufficient` (#4523; `charge_and_learn` raises this via
  `enforce_can_afford_training` when the learner's purse is short of `gold_cost`, before
  anything is charged; `.cost` / `.balance`, `user_message` names both in coin),
  all with `user_message` properties for safe API responses.
- **Technique prerequisites + thread carry (#4097):** a `Technique` can carry its own
  authored requirements (`AbstractUnlockRequirement.technique` target, in
  `world.progression`) gating whether a character may *learn* it.
  `check_requirements_for_technique` gates both `charge_and_learn` front doors
  (`accept_technique_offer`, Academy TRAIN); `get_technique_options(...,
  exclude_gated=True)` excludes gated techniques from CG pick lists outright (a draft
  has no character to evaluate the gate against). `TechniqueKnownRequirement` rows
  double as the prerequisite graph: `world.magic.services.technique_prerequisites
  .prerequisite_technique_ids` walks it to build `PullActionContext
  .involved_technique_closure`, which `_anchor_in_action`'s TECHNIQUE branch reads so a
  thread woven into a prerequisite technique empowers, at full level, everything that
  technique transitively unlocks. Full detail: `docs/systems/magic.md`'s "Technique
  Prerequisites" and "Thread Carry Through Technique Prerequisites" sections;
  `docs/systems/progression.md`'s "Path and Technique Requirements" section;
  `docs/adr/adr-4097-threads-carry-through-technique-prerequisites.md`.
- **Ultimates (#4098):** `Technique.is_ultimate` flags a technique as a Path x
  major-Gift / patron / companion / alternate-self / minor-gift ultimate, discovered through `KnownUltimate`
  (`character`, `technique`, nullable `crossing`, `readied` - constrained to one row
  per `(character, technique)` and at most one `readied=True` row per character),
  never a `CharacterTechnique`. Attachment M2Ms: `PathGiftGrant.ultimate_techniques`,
  `WorshippedBeing.ultimate_techniques` (`world.worship`), `CompanionArchetype
  .ultimate_techniques` (`world.companions`), (#4731) `AlternateSelf.ultimate_techniques`
  (`world.forms`, revealed as `UltimateSource.ALTERNATE_SELF` through
  `_alternate_self_pools`), and (#4118) `Gift.ultimate_techniques`
  (minor gifts only, revealed as `UltimateSource.GIFT` through `_gift_pools`). Services
  (`world.magic.services.ultimates`): `ultimate_reveal_for(sheet)` (derives
  the reveal on read - owned/owned-known/bond pools, grouped by category, filtered by
  #4097's prerequisite gate), `has_reveal_cards`, `choose_ultimate` (readies a pick
  under `select_for_update`), `readied_ultimate`, `clear_readied_ultimate`,
  `castable_technique_named`, `audere_ultimate_state`. Types
  (`world.magic.types.ultimates`): `UltimateRevealCard`/`Group`, `UltimateReveal`,
  `AudereUltimateState`. Exceptions: `UltimateNotLearnable`, `UltimateChoiceError`
  (`UltimateRevealClosed`/`UltimateChoiceUnavailable`). Every ordinary acquisition
  surface (CG catalog, covenant role grants, Sphinx shopping list, ORGANIZATION thread
  weave, alternate-self grants, item `TechniqueGrant`, GM award, ritual SERVICE
  dispatch) excludes `is_ultimate=True` via the shared `enforce_not_ultimate` guard.
  Castable only in combat (an active DECLARING round), through the ordinary
  `use_technique` pipeline, never via clash or a scene cast. REST: `GET
  /api/magic/audere/ultimates/`, `POST /api/magic/audere/ultimates/choose/`
  (`world/magic/views.py`); `PendingAudereOfferSerializer.reveal_framing_text`.
  Telnet: `UltimateRevealHandler` (keyword `"ultimate"`, `world/magic/offer_handlers
  .py`), appended to the surge/crossing accept messages; snapshotted against
  `caller.ndb.ultimate_reveal_choice_keys` so a stale listing is refused, not resolved
  blind. Frontend: `UltimateRevealDialog`/`UltimateRevealGate`
  (`frontend/src/magic/components/`), `ActionDeclarationCard`, `SpellbookTab`.
  Required-content probes (`web/admin/tuning/required_content.py`) flag a Path x
  major-Gift grant with no ultimates and an `AudereThreshold` copy field still
  carrying PLACEHOLDER text. Full detail: `docs/systems/magic.md`'s "Ultimates"
  section; `docs/adr/adr-4098-ultimates-are-flagged-techniques-revealed-at-audere.md`.
- **Manifesting a bound entity (#4118):** `TechniqueManifestOption` (`technique`, one of
  `being` -> `WorshippedBeing` / `archetype` -> `CompanionArchetype`, `tier`, and (#4076)
  `threat_pool`, what a being does each round; authored
  inline on the Technique admin) and `CharacterManifestation` (`character`, `technique`,
  `option`, nullable `companion`; unique per character and technique; `bond_is_active()`,
  `clean()` enforces option-belongs-to-technique and an active bond), both in
  `world/magic/models/manifestation.py`. Service `manifest_bound_entity(participant,
  technique)` (`world/magic/services/effect_handlers.py`) is called from
  `CombatTechniqueResolver`; it moves a being's avatar into the caster's room and adds it
  as an ALLY `CombatOpponent`, or materializes the character's own companion. Probes
  `manifest-being-avatars`, `manifest-archetype-abilities`, `manifest-tier-templates`,
  `manifest-being-threat-pools`. An ultimate's roll is floored at success in
  `CombatTechniqueResolver._floor_ultimate_at_success` (#4076).
  **The technique picker (#4341):** a player sets her own `CharacterManifestation`:
  `world/magic/services/manifestation.py` (`manifest_choices_for` lists each manifesting
  technique she knows with every option, unavailable ones with the reason;
  `set_character_manifestation`; `manifesting_technique_named`/`_by_id`,
  `manifest_option_named`; refusals raise `ManifestChoiceError`), action `manifest_set`
  (`ManifestSetAction`), telnet `manifest` / `manifest <technique>=<option>`,
  `GET /api/magic/manifest-choices/?character_sheet=<id>` (`ManifestChoiceViewSet`), and the
  Spellbook's `ManifestPickerPanel`. A being option holds for any active patronage, a pact's
  included. Not built: a CG picker, manifestation outside combat, a persistent Companion
  made by a cast. Coexists with the flow-payload `summon_ally`. Detail:
  `docs/systems/magic.md`'s "Manifesting a bound entity"; ADR-4118.
- **Integrates with:** traits (thread anchor kind TRAIT), progression (XP
  spend for ThreadWeaving and XP-lock crossings), relationships (soul tether,
  magical_flavor; thread anchors RELATIONSHIP_TRACK / RELATIONSHIP_CAPSTONE),
  journals (`JournalEntry.related_threads` M2M), combat (CombatPull,
  DamagePreApply for DAMAGE_TAKEN_REDUCTION), vitals
  (MAX_HEALTH recompute), conditions (CAPABILITY_GRANT effects + Mage Scars),
  mechanics (Property via Ritual site_property; Property-gated targeting via
  `Technique.target_prerequisites`, #1793),
  items (RitualComponentRequirement FKs ItemTemplate / QualityTier, or `ResonanceTier` in
  touchstone-mode; `ItemTemplate.tied_resonance`/`resonance_tier` FK into magic, #707),
  flows (Ritual FLOW dispatch via FlowDefinition),
  covenants (`draft_validator_path` on Covenant Induction ritual → `assert_initiator_can_induct`)
- **Touchstone attunement (#707 — ADR-0087):** `attune_touchstone(*, character_sheet, ritual,
  item_instance)` (`world.magic.services.touchstones`) binds a resonance-tied `ItemInstance`
  to the performer (does not consume it); dispatched by the seeded "Rite of Attunement"
  `Ritual` (SERVICE, `seeds_touchstones.py`) through the generic `perform_ritual` seam — same
  `POST /api/magic/rituals/perform/` / `CmdRitual` path every SERVICE ritual uses. The shared
  `resolve_and_consume_ritual_components(*, ritual, components, performer_sheet,
  resonance_context=None)` (`world.magic.services.ritual_components`) validates/consumes
  template-mode, touchstone-mode and target-resonance-mode requirements atomically
  (all-or-nothing); it is `resolve_ritual_components` (the no-write resolver, returning the
  `(item, amount)` allocations; the drift rite calls it directly so nothing is spent before
  its roll) followed by `consume_materials`. Called from both
  `PerformRitualAction._validate_components` and `SanctumInstallAction.execute()` (Sanctification
  is `client_hosted=True` and does not dispatch through `PerformRitualAction` at all — see the
  Sanctum entry above and ADR-0087).
- **API endpoints (Spec A §4.5):**
  - `GET/POST/DELETE /api/magic/threads/`,
    `GET /api/magic/threads/{id}/` — list/create/soft-retire owned threads;
    requires `character_sheet_id` on create
  - `GET /api/magic/character-resonances/` — per-character balance +
    lifetime_earned rows
  - `POST /api/magic/thread-pull-preview/` — read-only preview of a pull's
    resonance/anima cost and resolved effects (the only standalone pull endpoint;
    commit is via cast/clash dispatch, not a separate endpoint)
  - `POST /api/magic/rituals/perform/` — dispatches the `perform_ritual` action (`PerformRitualAction.run()`, shared with telnet `CmdRitual`, #1331)
    (resolves primitive `thread_id` → Thread instance for Imbuing)
  - `GET /api/magic/teaching-offers/` — ThreadWeavingTeachingOffer listing
  - `POST /api/magic/pose-endorsements/` + `DELETE .../pose-endorsements/{id}/` — create/retract pose endorsement (Spec C)
  - `POST /api/magic/scene-entry-endorsements/` — create entry endorsement; fires `grant_resonance` synchronously (Spec C)
  - `GET /api/magic/resonance-grants/` — paginated audit ledger (Spec C)
  - `GET /api/magic/consequence-pool-catalog/` - the #1995 flavor catalog
    (`?action_category=` narrows to combat/technique catalogs; no param is the flat
    union). `?scope=beat` (#3562) widens it to every authored `ConsequencePool`, ordered
    by name, for the stories app's beat-authoring stakes picker; `retrieve` is always
    unfiltered and returns `ConsequencePoolDetailSerializer`'s resolved `entries` (see
    `docs/systems/magic.md`'s "Beat-authoring parity" note)
- **API endpoints (dramatic moment tagging — #1139):**
  - `GET /api/magic/dramatic-moment-types/` — unpaginated catalog for the tag-picker
  - `POST /api/magic/dramatic-moment-tags/` — create tag; `IsSceneGMOrOwnerOrStaff` gated
  - `GET /api/magic/dramatic-moment-tags/` — list tags; filterable by `character_sheet`/`scene`
- **API endpoints (entry-flourish declaration — #1140):**
  - `GET /api/magic/entry-flourish/pending/` + `GET .../pending/<id>/` — account-scoped
    pending entry-flourish offer inbox (#1140)
  - `POST /api/magic/entry-flourish/respond/` — body `{offer_id, resonance_id}`; resolves
    offer via `resolve_entry_flourish_offer` and fires the self-grant (#1140)
- **API endpoints (guided Glimpse story — #2427):**
  - `GET /api/character-creation/glimpse-tags/` — active `GlimpseTag` catalog
    (`CGGlimpseTagViewSet`, read-only, unpaginated, filterable by `?axis=`); embeds
    `offers` per tag (its active `DistinctionOffer` rows, #3675). Shared by CG and the
    post-CG "finish later" surface
  - `POST /api/magic/character-auras/{id}/set-glimpse-tags/` — body `{axis, tag_ids[]}`
  - `POST /api/magic/character-auras/{id}/set-glimpse-prose/` — body `{text}`
  - `POST /api/magic/character-auras/{id}/link-glimpse-distinction/` — body
    `{character_distinction_id}`
  - `POST /api/magic/character-auras/{id}/unlink-glimpse-distinction/` — body
    `{character_distinction_id}`
- **Portal travel (#2222, ADR-0121):** `PortalAnchorKind` (staff-authored anchor medium
  catalog — arrival/departure verbs) + `PortalAnchor` (stackable per-room install, FK
  `room_profile`, PROTECT FK `kind`, soft-deleted via `dissolved_at`, partial-unique per
  `(room_profile, kind)` while active) + `Technique.travel_anchor_kind` (nullable FK — marks
  a technique as portal-travel through that medium). Services
  (`world/magic/services/portal_travel.py`): `travel_anchor_kinds_for` /
  `portal_destinations` / `portal_route` / `perform_portal_travel` /
  `install_portal_anchor` / `dissolve_portal_anchor`. Eligibility never consults
  `RoomProfile.is_public` — reachability is the anchor's own `is_network_open` flag OR
  owner/tenant standing at the destination. `TravelAction`'s portal branch
  (`actions/definitions/movement.py`, key `travel_to`) tries this FIRST, falling back to
  #2163's walking pathfinder unchanged when ineligible. Install costs a flat
  `settings.PORTAL_ANCHOR_INSTALL_COST` (default 5000 copper) via `InstallPortalAnchorAction`
  (key `portal_anchor_install`)/`DissolvePortalAnchorAction` (key `portal_anchor_dissolve`,
  owner-gated, no refund); telnet `CmdPortalAnchor` (`portal/install <kind>=<name>` /
  `portal/dissolve [<kind>]`). API: `GET
  /api/locations/portal-destinations/` (`world.locations.views
  .PortalDestinationsViewSet` — lives in `world.locations`, not `world.magic`, alongside the
  sibling `ComfortViewSet`; see Locations section). Frontend: `PortalsBlock`
  (room-panel). Seed: `ensure_portal_travel_content()` — starter anchors on the
  content-authored "Mirror" anchor kind, in the seeded magic-story cascade rooms. The
  "Mirrorwalking"/"Mirrorwalk" placeholder it used to invent was obliterated (#2967), so
  **no authored technique sets `travel_anchor_kind` yet and the feature has no content**.
  See magic.md "Portal travel" for the full eligibility chain + exception table.
- **Offer registry** (`commands/offer_registry.py`): generic pending-offer dispatch; `SurgeOfferHandler` and `CrossingOfferHandler` in `world/magic/offer_handlers.py`. Telnet: `accept <keyword>` / `decline <keyword>`.
- **Technique authoring action:** `AuthorTechniqueAction` (key `"author_technique"`, category
  `"magic"`) — single seam; telnet `CmdTechnique` and web `POST /api/magic/techniques/author/`
  both converge here. Telnet: `technique draft|show|set|restrict|grant|damage|condition|price|author|discard`
  (`cmd:perm(Builder)` — staff/GM only).
- **Cast observation (#2710, ADR-0170; #2734, ADR-0187; #2905, ADR-0199):**
  `resolve_cast_audience(*, caster, technique, cast_openly=False) -> CastAudience`
  (`world/magic/services/cast_observation.py`) — who perceived a cast worked in a
  concealed `TechniqueStyle.cast_concealment` style, and **how much of it they could
  attribute**, resolved per co-located observer at cast time. Concealment prefers the
  technique's gift's style when set, falling back to the caster's Path style exactly
  as before (#2905, ADR-0199) — a species-granted Minor Gift casts however the gift
  says, not however the caster's Path does. Concealment hides
  attribution, not the event: `full` (caster + technique) / `vague` (the effect, plus
  that it was a working) / `effect_only` (the effect alone). Only a technique with
  `has_perceptible_effect=False` still hides outright; a `SAME`-reach technique is never
  concealed at all, since contact gives the actor away. Materialised as
  `InteractionReceiver` rows under the `InteractionVisibility.PERCEIVED_ONLY` tier
  (writer + receivers + staff + scene GM; stricter than `VERY_PRIVATE`, which admits no
  exception). A line sent during a hidden cast, or when a ward laid by one goes off, reads the
  same answer through `CastNotice`, `noticing_cast`, `audience_for_line_about` and
  `audience_of_standing_effect` (#5659). Wired into **both** cast paths — standalone
  (`world/scenes/cast_services.py`) and combat
  (`world.combat.services._record_and_broadcast_pc_action`, **not**
  `broadcast_action_outcome`, which has ~15 non-cast callers). See magic.md's "Cast
  observation" section for the full mechanism, the four enforcement points
  (`InteractionQuerySet.visible_to`, `SceneActionRequestViewSet.get_queryset`,
  `can_view_interaction`, `ActionOutcomeDetailsView`), and the lore-repo content this
  stays inert without.
- **Source:** `src/world/magic/`
- **Details:** [magic.md](magic.md) · cast lifecycle (How Magic Works):
  [technique-use-pipeline.md](../architecture/technique-use-pipeline.md) · power ledger
  (the penetration contest was removed, #5424): [power-derivation.md](../architecture/power-derivation.md)

### Scene Interaction Threads
Anchored, nestable reply threads for scene, place, and fixed-party whisper interactions,
plus the reachability rule (#3787).

- **Models:** `scenes.InteractionThread`, whose members are replies and whose anchor is
  derived as the first member with `thread_services.thread_anchor_ids` (`Min("id")`), with
  `parent` naming the enclosing thread and the top of the nesting tree derived by walking
  `parent`; nullable `scenes.Interaction.thread` identifies the thread containing an
  answer. The anchor is a member of its own thread. No dedicated anchor, timestamp, or
  top-of-tree fields or one-thread-per-anchor constraint are stored, and there is no
  `InteractionReply` bridge (ADR-0293, decision 4).
- **Write target:** serializer-only `reply_to` (`id` + RFC3339 `timestamp`).
- **Read payload:** `thread_id`, `root_thread_id` (the exchange key a nested back-and-forth
  groups by; null when the row's own thread is the root), `reply_to` (derived from the
  thread's anchor, gated on the parent's own `visible_to`); existing visibility and
  delivery rules remain canonical.
- **Reachability (#3787):** `world.scenes.reachability.persona_can_receive` is the shared
  predicate behind both the tagging refusal (`UnreachableError`, `create_interaction`) and
  the reply refusal (`InteractionThreadError`, `assign_interaction_thread`). Player-authored
  targets also pass through `block_services.social_control_excluded_target_ids` so active Block
  and IC Mute controls refuse the write without disclosing the matching moderation row. A
  Place-held
  draft may answer a Scene-held target in the same scene; the reverse direction remains
  refused. Both refusals preserve the writer's draft; reply refusals currently carry no
  venue hint. `tagReachability.ts` (#3810) mirrors tagging for a pre-emptive composer
  check. `replyReachability.ts` (#3787) remains permissive because there is no ratified
  pre-emptive refusal copy; the server remains authoritative. See ADR-0293.
- **Targeting vs. grouping (#3787):** `target_persona_ids` drives the involvement mark and
  `attention.ts`'s `direct` badge tier; it does not drive reader grouping - `getThreadKey`
  keys `action`/`outcome` mode rows by scene, not by target, so a multi-target combat round
  stays one reader group. Combat's ACTION/OUTCOME writers now pass `target_personas`
  through the shared `write_target_personas` helper, unvalidated by reachability (a
  resolved action's targets are already governed by the encounter's own targeting rules;
  Battle scenes have no location for `persona_can_receive` to test against). See ADR-0293.
- **Source:** [`scene-interaction-threads.md`](scene-interaction-threads.md).

### Traits
Character statistics and dice rolling mechanics.

- **Scale (ADR-5091, #5091; superseded ADR-0193):** storage is the fine-grained 1-100
  range for all trait values, and every surface shows the stored value for stats and
  skills alike (strength 20 reads 20, a skill at 35 reads 35). A stat point is
  `STAT_POINT_VALUE` (10); `whole_stat_points(value)` (`value // 10`) is an internal step
  for per-point formulas (fatigue capacity), never shown. CG allocates stats 10-50 in
  steps of 10 and writes them as allocated; it bridges CG skills into
  `CharacterTraitValue` rows.
- **Models:** `Trait`, `CharacterTraitValue`, `PointConversionRange`, `CheckRank`, `ResultChart`, `ResultChartOutcome`,
  `CharacterTraitChange` (#3055 acquisition-provenance ledger — durable record of every
  in-place `CharacterTraitValue.value` mutation: `character_sheet`, `trait`, `old_value`,
  `new_value`, `source` (`TraitChangeSource`: `CHARACTER_CREATION` / `DEVELOPMENT_LEVEL_UP`
  / `MATURATION` / `GM_GRANT`), optional `granting_tenure` FK (PROTECT, reserved for the
  #3055 slice-1c GM story-reward surface). Lives here rather than `world/progression/`
  despite `DevelopmentPoints.award_points` being its biggest writer — both `progression`
  and `character_creation` already depend one-directionally on `traits`, and the record
  answers a traits-domain question ("this value mutated") independent of which subsystem
  drove it. Writers: CG finalize's stat/skill baseline stamp (`_create_stat_values` /
  `_create_skill_values` / `_apply_post_cg_bonuses`, `world/character_creation/
  services.py`), `DevelopmentPoints.award_points` (level-up), and
  `world.progression.services.maturation.spend_maturation_point` /
  `sync_maturation_spends`. No production writer exists yet for `GM_GRANT`.
- **Handlers:** `TraitHandler` (via `character.traits`), `StatHandler` (via `character.stats`)
- **Key Functions:**
  - `character.traits.get_trait_value(name)` — with modifiers applied
  - `character.traits.get_base_trait_value(name)` — raw, no modifiers
  - `character.traits.get_traits_by_type(type)` — dict[name → value]
  - `character.traits.calculate_check_points(trait_names)` — weighted points
  - `character.stats.get_stat(name)`: the stored value
- **9 Primary Stats:** strength, agility, stamina, charm, presence, perception, intellect, wits, willpower
- **Trait Types:** stat, skill, modifier, other
- **Trait Categories:** physical, social, mental, magic, combat, general, crafting, war, other
- **Integrates with:** magic (intensity calculations), skills (bonuses), mechanics (modifier stacking), checks (point calculation)
- **Source:** `src/world/traits/`
- **Details:** [traits.md](traits.md)
### Skills
Character abilities with parent skills and specializations, plus weekly training
allocations that convert AP to development points.

- **Models:** `Skill` (a proxy of `Trait`, no table, #5008; see [traits.md](traits.md) "A skill
  is a Trait"), `Specialization`, `CharacterSpecializationValue`, `TrainingAllocation`
- **The rating is `CharacterTraitValue` (#5010):** a skill's rating is the skill's own
  `traits.CharacterTraitValue`, the one row the sheet shows and checks read (`skill_rating`, `set_skill_trait`
  in `world/skills/services.py`). `CharacterSkillValue` is gone. See skills.md.
- **One development ledger (#5010):** a skill's progress and rust live in its trait's
  `progression.DevelopmentPoints`; use, GM awards and training (`train_skill`) all go through
  `award_points`, which parks a skill at 19/29/39/49 and counts from its current rating. One
  weekly rust pass (the rollover's) spares a skill used or trained that week.
- **Actions:** `ManageTrainingAction` (`registry_key="manage_training"`) — shared by
  web `TrainingAllocationViewSet` and telnet `train skill` command
- **Cron:** `run_weekly_skill_cron()` (training only) registered as `skills.weekly_training` in
  `world/game_clock/tasks.py`
- **Weekly AP budget (shared with ties, #3957):** `create_training_allocation` /
  `update_training_allocation` validate the character's training total PLUS their standing
  `RelationshipAllocation` rows (`relationships.services.standing_tie_ap`) against
  `ActionPointConfig.get_weekly_regen()`. Ties and training are one weekly commitment paid
  from one `ActionPointPool`, and BOTH doors enforce it — the tie door reads
  `standing_weekly_ap` (ties + training), the training door reads its own training total
  plus `standing_tie_ap`, so neither counts a row twice.
- **Magic skills (#4450):** staff map skills to magical rolls (`MagicActivitySkill`) and to
  casts (`TechniqueStyle.skill`, `Technique.skill`; #5002), so a trained
  skill adds points to those rolls and develops from them. A new character starts with her Path's
  magic skill at 10 and character creation asks for no Anima Check (#5394). See [magic.md](magic.md) "Magical skills". Since #4457 a schooled
  character starts with the Magic skills the player spent their Tradition training points on (#4659) and CG points never buy one; `train_skill` (the one
  writer for development from training, shared with weekly training) and `points_to_next_boundary`
  are in `world.skills.services`.
- **Integrates with:** traits (skill checks), character_creation (skill selection),
  action_points (weekly AP spend), progression (`DevelopmentTransaction` rows),
  relationships (the shared weekly AP budget above)
- **Source:** `src/world/skills/`
- **Details:** [skills.md](skills.md)
### Distinctions
Character advantages and disadvantages. No CG stage of its own since #3675: each CG
chapter offers the distinctions that belong to it via `character_creation.DistinctionOffer`
rows, read through `world.character_creation.offers` (`offers_for`/
`reconcile_offer_picks`); see the Character Creation section below and
[distinctions.md](distinctions.md)'s "CG Integration".

- **Models:** `DistinctionCategory`, `Distinction`, `DistinctionEffect`,
  `DistinctionEffectRankSize` (#4660: an effect's size from one rank up),
  `DistinctionCrashoutCondition` (#5381: a condition, an amount and `needs_goal_tag`, read by
  `world.quirks.check_context.run_crashout` for every card the roller holds),
  `SocialFatiguePresenceRule` (#5381: one row for a card, four signed percents on social fatigue
  cost by how many other played characters are present, `percent_for(others)`; read by
  `world.fatigue.services.social_presence_percent`), `CharacterDistinction`
  (`from_glimpse` nullable FK → `magic.CharacterAura`, SET_NULL, #2427 — FK presence is
  the Glimpse-provenance state, mirroring `.secret`; set via
  `world.magic.services.glimpse.link_distinction_to_glimpse`/`unlink_distinction_from_glimpse`)
- **Key Methods:** `Distinction.calculate_total_cost()`, `Distinction.get_mutually_exclusive()`
- **Finalize grant sidecars (#4852, #4856, slice 6 of #4813):** `societies.DistinctionPrestigeGrant`,
  `societies.DistinctionOrganizationGrant`, `classes.DistinctionPathAspectGrant`,
  `scenes.DistinctionPersonaGrant` (a second face; worn gates the Officially dead door),
  `societies.DistinctionOrganizationTie`, read through
  `Distinction.*_grant_or_none` and priced in `effects_summary`; each raises its own ask at
  Final Touches (`character_creation.offers.final_touches_cards`). See
  [distinctions.md](distinctions.md)'s "The finalize grants of the life cards".
- **Check lane (#4638):** `DistinctionEffect.modifier_size` (Paramount refused): on a check-scoped
  target the effect reads the check value table at its holder's level and the size its held rank
  names (`DistinctionEffect.size_at_rank`: the highest `DistinctionEffectRankSize` at or below
  the rank, else `modifier_size`; rank never multiplies it, #4660, ADR-4660-A); blank keeps the
  flat per-rank value. Rank sizes are an inline on the standalone effect admin page. The list serializer's generated
  effect line names the size ("+Large <target>") for such an effect. See [checks.md](checks.md).
- **Enums:** `DistinctionOrigin` (`CHARACTER_CREATION`, `GAMEPLAY` vestigial, `GM_AWARD`,
  `ACHIEVEMENT_AUTO_GRANT`, `CONSEQUENCE_POOL`, `ENDORSEMENT_THRESHOLD`), `OtherStatus`
- **Key Services:** `grant_distinction(character, distinction, *, origin, rank=None,
  source_description="") -> CharacterDistinction` (#2037) — the single seam every in-play
  (post-CG) acquisition/rank-up goes through; `rank=None` advances one step, an explicit rank
  only raises; `origin` is stamped once at creation and never rewritten by a rank-up; raises
  `DistinctionExclusionError` on a mutual/variant conflict (service-layer port of the CG draft
  view's checks). No XP path. See [distinctions.md](distinctions.md) "Post-CG acquisition" for
  the four ratified sources (`GMAwardDistinctionAction`/telnet `grant_distinction`, achievement
  `RewardType.DISTINCTION`, consequence-pool `EffectType.GRANT_DISTINCTION`, magic's
  `ENDORSEMENT_THRESHOLD`) and the skip-on-conflict pattern each one uses.
- **Integrates with:** character_creation (draft storage; CG-only writer besides this seam and
  admin), traits (stat modifiers), gm/actions (`GMAwardDistinctionAction`, JUNIOR-tier),
  commands (telnet `CmdGrantDistinction`), achievements (`RewardType.DISTINCTION` reward
  dispatch), checks/mechanics (`EffectType.GRANT_DISTINCTION` consequence-pool dispatch), magic
  (`DistinctionResonanceGrant` — a distinction can grant/shape `Resonance` standing and
  potency, #1834; `DistinctionResonanceRankThreshold` — the reverse direction, #2037; both
  sidecar models live in `world.magic` per ADR-0010 — see below and
  [distinctions.md](distinctions.md) "Distinctions grant/shape Resonance")
- **No distinction stands for a feature's quality (#5283, ADR-5283):** a character holds a
  distinction once. The per-feature storage of #3739 and #5241 (`taken_per_feature`,
  `cg_max_rank`, `CharacterDistinction.feature_trait` / `feature_marking`, `feature_key`) is
  removed; a striking feature is stored as the allure, menace or majesty modifier itself. See
  [forms.md](forms.md) "Striking features".
- **Source:** `src/world/distinctions/`
- **Glossary:** `src/world/distinctions/AGENT_GLOSSARY.md`
- **Details:** [distinctions.md](distinctions.md)

### Checks
Check resolution engine — converts trait values to ranks and rolls against result charts.

- **Outcome tiers and the lift (#5381):** two tiers above Critical Success, Spectacular Success (3) and Inhumanly Successful (4), in `LIFTED_OUTCOME_LEVELS` (`world/traits/constants.py`) beside the five of `CANONICAL_OUTCOME_LEVELS`; Required content row `lifted-outcome-tiers`. `perform_check(..., outcome_lift=0)` moves a result up that many tiers after the outcome guarantees and stops at the top tier (`perform_check_with_modifiers` and `start_action_resolution` pass it through; the check context passes 1 when the roller spent a reverie). `world/checks/outcome_tiers.py` holds `lifted_outcome` and the one rule for a table keyed on a tier: a tier above Critical Success with no row reads the nearest lower success tier that has one (`nearest_tier_row`, `tier_read_by`, `level_read_by`, `tiers_needing_a_row`). See [checks.md](checks.md), "Outcome tiers and the lift".

- **Resisted rolls (#4418):** `ActionTemplate.resist_check_type` is the check a PC rolls when
  a story NPC uses the template on them; `mirrored_outcome(outcome)` reads that outcome from
  the NPC's side. Required content sentinel `npc-resist-checks`. See [checks.md](checks.md).
- **Models:** `CheckCategory` (`is_social`, #5381: staff tick it, and a crashout on a check in a social category pays from the social fatigue pool), `CheckType`, `CheckTypeTrait`, `CheckTypeAspect`, `CheckTypeCapabilityModifier` (#2505 — curated authored `(check_type, capability)` weight, `related_name="capability_modifiers"`), `CheckCall`/`CheckCallTarget` (#3295 — a GM's room-visible request that named targets roll a catalog check; one `CheckCallTarget` row per target, `status` PENDING/ANSWERED/DECLINED)
- **Scene check invocation (#3295, ADR-restating #2118's firewall):** every check anyone rolls in a scene is an authored `CheckType` at a `DifficultyChoice` band — never a freeform stat/skill/difficulty invention. `world.checks.catalog_invocation` is the shared resolve/find/band-validation core, consumed by the SENIOR ad-hoc `InvokeCatalogCheckAction` (#2118) and three new REGISTRY actions in `actions/definitions/scene_checks.py`: `SceneSelfCheckAction` (key `scene_self_check`, any player, SELF-only, rolls through `perform_check_with_modifiers` with the room's active scene so worn items, buffs, conditions and distinctions count (#4629), broadcasts to the room via `record_interaction`/`render_challenge_outcome_narration`), `CallForCheckAction` (key `call_for_check`, JUNIOR+ GM, creates a `CheckCall` + `CheckCallTarget` rows), `AnswerCheckCallAction`/`DeclineCheckCallAction` (keys `answer_check_call`/`decline_check_call` — a target's one-tap response; answering dispatches the same self-check core bound to the call's own check/band). None of these select, compose, or fire a `ConsequenceOutcome`/consequence pool. Telnet: `check`/`check call` (`commands/scene_checks.py`). Web: `SelfCheckPanel`/`CheckCallPromptCard` (`frontend/src/scenes/components/`) + a `CallForCheckTab` on `GMAdjudicationPanel`. When the catalog lacks a fitting check, `ProposeCheckAction` (key `propose_check_type`) routes a structured `CheckProposal` (`world.player_submissions.models`, `SubmissionCategory.CHECK_PROPOSAL`) to the staff inbox via `submit_check_proposal` — it never creates a live `CheckType` row; adoption is a separate manual staff act.
- **Seeded check types:** `Composure` (willpower-weighted; resistance-specific — seeded via `create_resistance_check_types()` in `checks/factories.py`; used by `compute_resist_increment`)
- **Key Functions:** `perform_check(character, check_type, target_difficulty, extra_modifiers) -> CheckResult`, `get_rollmod(character) -> int`, `compute_check_rating(character, check_type, extra_modifiers=0) -> int` (pre-roll total points, no dice roll — the one answer for "what does this character bring to this check"), `compute_resist_increment(defender_character, resist_effort_level, *, level_override=None, award_development=False) -> int` (#2707, ADR-0166: routes through `compute_check_rating` on the Composure CheckType, so it now carries the defender's full rating — trait, specialization, aspect, and capability points, but NOT perk points, since `compute_check_rating` takes no `situation_ctx` and `_situational_perk_check_bonus` short-circuits to 0 without one — plus the effort modifier, plus every modifier the defender carries on a Composure roll (#4720, ADR-4720: `collect_check_modifiers` with no scene, `extra_modifiers_total`; a `poise` modifier raises it, a condition's Composure penalty lowers it), clamped ≥ 0; the ACTIVE half of an opposed check. `level_override` SUBSTITUTES for the defender's resolved level so a `CombatOpponent`'s authored `level` reaches the resist path. `award_development=True` (#3066, opt-in, scene call sites only) awards the defender check-based dp for a player-declared resist effort via the same chokepoint `perform_check` uses internally), `level_opposition(check_type, *, level, character=None) -> int` (#2707, ADR-0166, #5093: the PASSIVE half — an NPC's difficulty is its level's CHECK baseline plus, when `character` is given, the acting check's aspects scored against the defender's Path (each match a share of one level's width) and the defender's active condition modifiers at their derived value, so a debuff lowers it; a player character (`is_player_character`) who is the obstacle counts as her full check total instead, `compute_obstacle_rating(character, check_type, *, extra_modifiers=0, level_override=None, stat_override=None)`, which `compute_resist_increment` is on Composure plus effort, and every other obstacle, sheeted NPC or not, counts as its level's baseline; `level_points(level)` is the character's level term, `CheckScaleConfig.level_share` x the baseline; deliberately exclusive with `compute_resist_increment` — a call site uses one or the other, never both, since an active rating already contains level points; combat's clash roll is the deliberate exception that opposes neither, staying at `target_difficulty=0` since a clash grades two rolls against each other instead)
- **Result-chart shape (#4593, slice (a) of #4551):** fifteen charts, rank difference -8 to +6; every "at least X" chance is non-decreasing across differences (data migration `0284` repaired charts -4 and -2 of production), charts -6 and -5 keep 1% and 5% Success, charts -7 (no Success, small Partial Success) and -8 (failures only) are the impossible zone, both named "Impossible", and a check read there is listed to the player with the difficulty word Impossible instead of dropped from the available-actions lists. See `docs/systems/checks.md`, "Result charts".
- **Result-chart direction (ADR-0165):** `rank_difference = roller_rank - target_rank`; positive means the roller is stronger and gets the easier chart — the convention `ResultChart.rank_difference`'s own `help_text` states and the engine computes; guarded by `world/checks/tests/test_chart_direction.py`.
- **Niche botch immunity (#4386, ADR-4386, amends ADR-0152):** a `botch_immunity` `ModifierCategory` (`world.mechanics.constants.BOTCH_IMMUNITY_CATEGORY_NAME`) whose targets name one `CheckCategory` (`target_check_category`) or one `CheckType` (`target_scope_check_type`); any modifier source can grant it. `world/checks/services.py`: `is_botch_immune(sheet, check_type)` (positive `get_modifier_total` + `get_condition_modifier_total`), `botch_immunity_sources` (the named sources), `botch_floor_level(levels)` (the level a botch rises to, for the odds previews). `_apply_outcome_guarantees(..., check_type)` floors a raw botch at Failure on every rolled check, no situation context needed, unannounced; `collect_check_modifiers` adds a value-0 `ModifierSourceKind.BOTCH_IMMUNITY` "Cannot botch: <source>" line shown to the roller and staff only. `compute_matchup(botch_immune=)` and `EvalContext.botch_immune` price it in the tuning previews. See `docs/systems/checks.md`, "Niche botch immunity".
- **The slide (#4601, slice (b) of #4551, ADR-4601-A; pin removed by #4723, ADR-4723-A):** `world/checks/slide.py` (`band_position`, `slide_chart`, `resolve_standing` -> `CheckStanding`, `CheckRoll`). Each total has a band position; the fractional difference picks chart `lo` and slides it toward `lo + 1` over its own outcomes only; one d100 face plus a fraction. Both totals count every point, modifiers included, so enough buffs lift a check off an impossible chart (#4723). Guarantees capped at the chart's best outcome. `CheckResult.standing` / `rank_text` / `standing_text`; tuning dashboard `compute_slide_table`. See `docs/systems/checks.md`, "The slide".
- **Key Types:** `CheckResult` (outcome, chart, roller_rank, target_rank, rank_difference, trait_points, aspect_bonus, level_points, specialization_points, capability_points, standing)
- **Pipeline:** trait points (weighted via CheckTypeTrait) + aspect bonus (path level) + level points (`level_points(class level)` = `CheckScaleConfig.level_share` x the CHECK baseline at the level, guaranteed on EVERY check — #2707, ADR-0166, #5093) + capability points (weighted via authored `CheckTypeCapabilityModifier` as `weight x capability_points_from_innate`, the levels above or below the innate level as points, curated gate — #2505, #5350, ADR-5350-B) + modifiers → CheckRank + band position (both sides) → the slid ResultChart (#4601) → roll+rollmod plus a fraction inside the face → outcome
- **Integrates with:** traits (lookup tables), skills (check bonuses), progression (`get_character_path_level` — sole source of a character's class level, #2707), conditions (check modifiers + `get_effective_capability_value` agency oracle for authored capability points), goals (bonuses), scenes (active resistance via `compute_resist_increment`), combat (opposed difficulty on offense/penetration/NPC-attack defense, and `CombatOpponent.level` fed into the resist path for social verbs), mechanics (`resolve_challenge()` gathers `collect_check_modifiers` once before the roll, adds the gathered `extra_modifiers_total` to `extra_modifiers` (no capability value of its own since #5350: a technique cast's value is weighed through the check's links, `cast_link_points`, and recorded as a CAPABILITY row in the stored breakdown so its modifiers add up to the roll), and stores that same breakdown on the `ConsequenceOutcome`, #4629)
- **One check display (#5373, ADR-5373-A):** `world/checks/display.py` `describe_check(character,
  check_type, target_difficulty, consequences=(), *, ...) -> CheckCard` (check name, `difficulty_word`,
  `rank_gap`, `can_kill`, one `CardResult` per success level with its `chance_percent` and `CardOutcome`
  rows, and `ModifierLine`s as size words; nothing is rolled), with `visible_modifier_rows`,
  `modifier_size`, `modifier_lines`, `pool_rows`, `hidden_consequence_ids`, `chance_percents` and
  `difficulty_word`; `world/checks/text.py` (`check_head`, `card_text`, `result_text`, `call_text`: the
  telnet form); `world/mechanics/services.py` `describe_challenge_check`. Serializers in
  `world/checks/serializers.py`: `CheckCardSerializer`, `CheckLineSerializer` (the public part of a
  stored roll, sent as `check_lines` on every Interaction payload), `ConsequenceOutcomeSerializer`
  (adds the roller's `modifiers` and `roll_breakdown`; `modifier_total` and `outcome_display` are
  gone). Endpoints: `GET /api/checks/difficulty-words/`, `/api/checks/call-preview/` (GM or staff who runs the scene) and
  `/api/checks/card/`. New fields (migration `0497`): `ConsequenceOutcome.rank_gap` and `.outcome`,
  `ConsequenceOutcomeModifier.size`, `DramaticSurgeRecord.rank_gap`, `ConditionTemplate.discovery_achievement`;
  migration `0498` renames placeholder chart names. Recorders: `roll_recorder`
  (`actions/definitions/scene_checks.py`) and `combat_roll_recorder`
  (`world/combat/interaction_services.py`). Frontend: `frontend/src/checks/` (`CheckCard`, `CheckLine`,
  `CheckModifiers`, `CheckWheel`, `useViewerSheetId`). See "One check display" in [checks.md](checks.md).
- **The GM's words (#5373, ADR-5373-B; #5405, ADR-5405):** `world/checks/gm_words.py`
  (`gm_word_difficulty`, `held_between_gm_words`, `gm_words`, `preview_check_call`);
  `GM_WORD_RANK_GAPS` (`world/scenes/action_constants.py`). Each of the six stored words is a rank
  gap from a level, and `gm_word_difficulty` is the only way from a word and a level to points.
- **What level a check is pitched at (#5405):** `world/scenes/level_services.py` (`scene_level`:
  `Scene.level`, else the running beat's `target_level`, else 1; `scene_for_character`;
  `level_for_character_scene`) and `mission_level` (`world/missions/services/resolution.py`). A
  difficulty is never scaled to the roller. See "What level a check is pitched at" in
  [checks.md](checks.md).
- **The one selection function and the wheel (#5373):** `select_consequence_from_result`
  (`world/checks/consequence_resolution.py`) is the one draw among consequence rows by tier and
  returns a `PendingResolution` with `rows` and `hidden_ids`. `world/checks/theater.py`
  (`build_wheel_payload`, `should_spin`, `deliver_wheel`) builds the two-level `roulette_result`
  payload from the chart and the authored outcomes, decides whether it spins, and delivers it on
  commit to everyone `outcome_recipients` (`world/scenes/interaction_services.py`) gives for the
  roll's Interaction, or the roller alone. See "The wheel" in [checks.md](checks.md).
- **Discoverable conditions (#5373, ADR-5373-C):** `ConditionTemplate` takes `DiscoverableContent`;
  an outcome applying an undiscovered condition is hidden on the card and the wheel;
  `_fire_condition_discovery` (`world/conditions/services.py`) credits the first character to gain it.
- **Call-time skill terms (#4450, ADR-4450):** `ExtraTraitTerm(trait, weight)` in
  `world/checks/types.py`; the keyword-only `extra_traits=()` on `perform_check`,
  `perform_check_with_modifiers`, `select_consequence`, `compute_check_rating`,
  `preview_check_difficulty` and `collect_check_modifiers` scores each term like an extra
  `CheckTypeTrait` row (a trait present twice scores twice), develops each trait once per roll,
  and adds the trait ids to the roll's `involved_traits` for capability and thread matching.
  Magic is the first user. See "extra_traits" in [checks.md](checks.md).
- **Check scale config (#5093):** `CheckScaleConfig` (`world/checks/scale_config.py`), a pk-1 singleton with `level_share` (seed 0.5); `get_singleton()`; `world.checks.services.level_points(level)` = `level_share` x the CHECK baseline at the level, plus `tier_bonus(level)`. Admin: Check scale config.
- **Tier jumps (#5093):** `LevelTier(start_level, bonus_points)` (`world/checks/modifier_models.py`, seeded 3 at 0 points and 6/11/16/21/26 at 24 points), `modifier_values.tier_bonus(level)` / `load_tier_table()`; the bonus is added in full to `level_points`, `level_opposition` and `difficulty_points`, and `slide.load_ranks()` runs the rank ladder past 30 (derived "Rank N" names). Admin: Level tiers.
- **Modifier level, size and taper (#4594, ADR-4594-A, #5093):** `ModifierSizeFraction`
  (`lane`, `size`, `fraction`: a modifier's value is fraction x one level's width), `ModifierValue`
  (an override at one exact `level`, `size`), `ModifierLevelBaseline`, `ModifierTaper`
  (`modifier_models.py`) with readers `load_value_table`, `load_taper_rules`, `level_baseline`,
  `level_width`, `rank_band_share`
  (`modifier_values.py`); enums `ModifierLane`, `ModifierSize`. `ModifierContribution` carries
  `level`/`size`/`vow_part`; `ModifierBreakdown(contributions, tapers)` tapers each kind's bonus
  and penalty piles (7/8, floor 2/3 in the example seed) and `counted()` shows the per-item count.
  `collect_check_modifiers` loads the check lane's tapers. First sized source: technique buffs
  (`TechniqueAppliedCondition.modifier_size`, `CastPowerLevel`, `CastOutcomeLevelShift`, see
  Magic). Seed cluster `modifier_values`; tuning dashboard modifier pile (`compute_modifier_pile`).
  Second sized source, worn items (#4628, ADR-4628-A): `ItemCheckModifier.modifier_size` at the
  worn instance's `QualityTier.modifier_level` (the item level rows), valued through
  `ValueTable.signed_value`; crafted modifiers are one EQUIPMENT contribution per worn piece; the
  equipment walk's vow terms (`equipment_walk_parts(...).vow_part`) ride untapered.
  Third and fourth, distinctions and scene surroundings (#4638, ADR-4638-A):
  `DistinctionEffect.modifier_size` at the holder's `CharacterSheet.current_level`, stepped up
  the size ladder by rank through `DistinctionEffectRankSize` (#4660, ADR-4660-A), through `get_modifier_breakdown(..., value_lane=ModifierLane.CHECK)` (kept in the
  CHARACTER kind); `SceneCheckModifier.modifier_level`/`modifier_size` authored together,
  valued in `_scene_check_contributions`.
  The stat lane (#4726, ADR-4726-A): `ModifierLane.STAT` rows value a buff to a stat in stored
  units and taper its piles; `TraitHandler._get_stat_modifier` totals the stat target's
  `modifier_target_contributions(sheet, target, lane=...)` (CHARACTER + EQUIPMENT, the builder
  the check seam shares) and `conditions.services.condition_target_contributions` (CONDITION),
  so every stat reader sees one buffed number.
  The maneuver effect lanes (#4876): `ModifierLane.DAMAGE`, `TO_HIT` and `PARTIAL_PROTECTION`
  value a sized modifier on those effect kinds (`EFFECT_KIND_LANE`, `ModifierTarget.value_lane`);
  `mechanics.effect_targets._modifier_total` reads a laned target through the same two builders
  and tapers by the lane's rows. A size on any other kind is refused.
  Derived amounts (#4878): `DerivedAmountMixin` (`mechanics/derived_amount_models.py`) gives
  `DistinctionEffect` and `ConditionModifierEffect` an input (`AmountInput`), a "per N" step and
  a cap; `mechanics.derived_amounts.derived_amount` computes it at read time. The target's soak
  input (#4892) is carried in `DerivedInputs.target_soak` from the technique damage step, which
  reads the opponent's before each profile (`combat.services.damage.soak.target_soak_of`), and
  from the basic Strike's damage (`_strike_damage`).
  The vow size step (#4747, ADR-4747-A): `ConditionInstance.modifier_vow_level` and
  `modifier_vow_tenths`, stamped at cast by `magic.services.modifier_sizing.caster_vow_step`
  (`VowStep`), add (value(L, size + 1) minus value(L, size)) x tenths / 10, rounded half up
  (`checks.types.round_half_up`), to each sized condition modifier as an untapered `vow_part`
  (`conditions.services._priced_sized_modifier`), on the check, opponent and stat paths.
- **Source:** `src/world/checks/`
- **Details:** [checks.md](checks.md)

### Authored Movement Redirection (#3416, ADR-0242)
Special movement (labyrinths, one-way thresholds, doors that lead elsewhere by time of
day) is **authored as rows, never modeled per space.** There is deliberately no
`Labyrinth` model and no model naming any particular space - see ADR-0242.

- **The seam:** `Character.move_to` (`typeclasses/characters.py`) dispatches
  `MOVE_PRE_DEPART` itself and honors the payload's (possibly redirected)
  `destination`. It must happen there, not in `at_pre_move`: Evennia binds
  `destination` as a local in `move_to` before calling the hook, so `at_pre_move`
  can veto a move but can never change where it goes. `MovePreDepartPayload` is
  deliberately unfrozen for this (`MovedPayload` beside it is `frozen=True`); a
  one-shot `ndb.suppress_move_pre_depart` flag stops `at_pre_move` re-emitting for
  the same move and running every trigger twice.
- **Generic verbs:** `flows.service_functions.movement.redirect_move_to_bearer_at_stage`
  (land in a random object bearing condition X at stage N) and `redirect_move` (land
  somewhere fixed); `world.conditions.services.advance_condition_stage` (event-driven
  stage progression - the round tick is the only other driver) and
  `remove_condition_by_name`.
- **How a space is expressed:** depth is `ConditionInstance.current_stage`; the dwell
  budget per depth is `ConditionStage.rounds_to_next`, so **the arrival bound is the
  authored sum of that field, not a rule in Python**; per-depth effects are
  `ConditionStage.on_entry_conditions`; room-to-depth grouping is a condition on the
  **room** (`ConditionInstance.target` accepts rooms). Logic is a `TriggerDefinition`
  + `FlowDefinition`, discriminated by `Trigger.additional_filter_condition`.
- **Worked example:** `flows/tests/test_authored_movement_redirection.py` builds a
  complete labyrinth from rows and asserts no `Labyrinth*` model exists.
- **Authoring gap:** flows/triggers are only editable in raw Django admin today - #3417.

### Conditions
Lasting states on a character or object, such as poison, charm, concealment or drunkenness, and
what they change. Main entry points: `apply_condition`, `remove_condition`, `end_conditions` in
`src/world/conditions/`. See [conditions.md](conditions.md).

### Species
Species/race definitions with stat bonuses, trait-backed language fluency/comprehension (#2993,
ADR-0214), and species-gift provisioning.

- **Models:** `Species`, `SpeciesStatBonus`, `Language` (`trait` O2O to a `TraitType.LANGUAGE`
  `Trait` — per-character fluency is the ordinary `CharacterTraitValue`; `is_universal` grants at CG
  regardless of species/Beginnings), `CharacterSheet.current_language` / `Interaction.language` FKs,
  `SpeciesGiftGrant` (through-model: species → MINOR `Gift` + optional `drawback_condition`/
  `benefit_condition` FKs to `conditions.ConditionTemplate`, optional `drawback_distinction`
  FK to `distinctions.Distinction`, and `cg_point_cost` (PositiveInteger, default 0);
  natural key `(species, gift)`; `clean()` asserts `gift.kind=MINOR`; FK direction
  specific→general per ADR-0010. Four independent, freely-combinable balance shapes —
  condition drawback, benefit condition, drawback distinction, CG point cost — plus the
  all-null/0 free-weak-gift default; per-species shape assignment is lore-repo content.
  See [species.md](species.md).)
- **Key Services:** `provision_species_gifts(sheet, *, resonances=())` (`world/species/services.py`) —
  mints the MINOR `CharacterGift`, the latent level-0 GIFT thread (via
  `provision_latent_gift_thread`), applies any drawback/benefit condition, and grants any
  forced `drawback_distinction` (via `distinctions.services.grant_distinction`,
  `origin=DistinctionOrigin.SPECIES`) idempotently; called from `finalize_magic_data`
  (CG, after the Major-gift block). See ADR-0071. `cg_point_cost` is summed across the
  selected species + ancestors into the `"species"` line of
  `CharacterDraft.calculate_cg_points_breakdown()` (character_creation).
  Appetites (#2853, ADR-0182): `services/appetites.py` (upkeep/glut/Ravenous/regen-skip),
  `services/feeding.py` (`feed_anima` + feed/drain consent resolvers), models
  `AppetiteUpkeep`/`AppetiteUpkeepReceipt`/`FeedingRecord`, `FeedingRestraintAward` (graded
  restraint, #5353), `CharacterAnima.glut`;
  `vitals.mark_fed_to_death` is the NPC gorge-kill seam. See magic.md.
  Sunlight bane/allergy (#2846, ADR-0179): `sun_exposure.felt_sun_exposure` (graded
  breakdown), `sun_sensitivity.sun_sensitivity_for`/`sun_severity` (tag-anchored tier →
  severity), `reconcile_sunlight_exposure` + `reconcile_sun_exposure_safely` (movement/
  cron/equip/position triggers; staged condition sync), `sun_refuge.find_sun_refuge`/
  `flee_to_sun_refuge` (AFK auto-flee), `species_innate_distinction_ids` (CG gate),
  `tasks.sun_reconcile_tick` (`species.sun_reconcile` cron), factories
  `ensure_sunlight_exposure_content` (staged template) + `ensure_sunlight_distinctions`
  (Bane/Allergy: Sunlight anchor rows); PLACEHOLDER constants in `sun_constants.py`.
  Moon control (#2845, #4802, ADR-4802): `moon_pull.felt_moon_pull`/`moon_clarity_instance_value`,
  `moon_sensitivity.reconcile_moon_pull` (the sweep: fires the character's moon
  `ControlLossTrigger` through `world.conditions.control_loss`; band applies Berserk and forced
  shift) + `reconcile_cani_unease` (umbrella flavor state),
  `moon_provisioning.ensure_lycan_battle_form` (lazy battle-form provisioning),
  `tasks.moon_reconcile_tick` (`species.moon_reconcile` cron), factories
  `ensure_moon_bound_distinction`/`ensure_moonlit_unease_condition`; seeded content in
  `_seed_moon_content` ("The Wolf's Fury" grant); Berserk production seed + Restore-to-Sense
  removal effect and compulsion rows in `world/conditions/berserk_content.py`; compulsion
  resolution in `world/combat/compulsion.py` (see the Losing control entry below);
  `moon_constants.py` keeps only the pull's own magnitudes.
  Losing control (#4802, ADR-4802): see `docs/systems/conditions.md`.
  Language mechanics (#2993, ADR-0214): `language_constants.py` (`Fluency` bands
  broken/conversational/fluent, `BAND_KEEP_RATIO`, `FLUENT_GRANT_VALUE=70`),
  `language_services.py` (`garble_text`, `speech_seed`, `fluency_value`, `effective_band`,
  `render_speech` — deterministic per-viewer comprehension, live-recomputed on every render, never
  snapshotted), `provision_starting_languages(sheet, *, beginnings)` (universal + Beginnings/species
  grant at CG, called from `finalize_magic_data`); actions `set_language`/`train_language`
  (`actions/definitions/language.py`) + telnet `speak`/`train_language`
  (`src/commands/language.py`); `say`/`whisper`/`mutter` resolve a per-utterance language
  (`_resolve_spoken_language`, `actions/definitions/communication.py`); `GET
  /api/species/my-languages/` (`MyLanguagesViewSet`). See species.md's Language Mechanics section.
  **Comprehension from active conditions + XP locks (#4090, ADR-0214 amendment):**
  `comprehension_value(sheet, language)` / batched `comprehension_values(sheet_ids, language, *,
  trained_by_sheet=None)` (`language_services.py`): trained fluency plus active-condition
  `ConditionModifierEffect` bonuses toward the language trait's `ModifierTarget`, listener-side
  only, via `conditions.services.condition_modifier_totals_by_sheet`;
  `condition_language_bonuses(sheet)` backs the sheet's temporary rows. Weekly training dp rates
  are tuned on the singleton `LanguageTrainingConfig` (admin, TUNING dashboard entry;
  `language_progression.get_language_training_config`); a LANGUAGE trait's
  `DevelopmentPoints.award_points` parks one rating below an authored `TraitRatingUnlock`,
  discarding surplus dp instead of banking it, until `purchase_language_breakthrough(sheet,
  language)` spends XP (telnet `progression unlock language=<id>`; see progression.md's Unlock
  Shop).
- **Key Methods:** `Species.get_stat_bonuses_dict()`, `Species.is_subspecies`
- **Layered species (#5612, ADR-5612):** `Species.is_layered` / `base_from_parent`; the
  `base_species` FK on `CharacterSheet`, `Kinsperson` and the draft
  (`selected_base_species`, `second_parent_base_species`); `Beginnings.allowed_base_species`.
  `world.species.layers.species_layers(species, base_species)` (every species a character
  carries, base first), `has_eternal_youth`, `layered_display_name` ("Human Vampire").
- **Integrates with:** character_creation (Beginnings.allowed_species, CG points
  breakdown, `provision_starting_languages` at CG finalize), forms (physical traits — per-species
  palettes + `is_required` identity markers on `SpeciesFormTrait`), roster heredity (Parent Dominance
  species inheritance, #2815 / ADR-0173), magic (GIFT thread via
  `provision_latent_gift_thread`), scenes (`Interaction.language` + per-viewer comprehension in
  interaction serializers, #2993), conditions (drawback/benefit condition application),
  distinctions (forced drawback distinction grant)
- **Source:** `src/world/species/`
- **Details:** [species.md](species.md)
### Forms
Physical appearance options (height, build, hair/eye colors) and the alternate-self
shapeshift lifecycle.

- **Models:** `HeightBand`, `Build`, `FormTrait` (+ `composite_option` FK, #2632 — the
  umbrella value blends resolve to: multihued hair, mismatched eyes), `FormTraitOption`
  (+ `requires_teaching`, #2632 — exotic looks gated on knowing them), `CharacterForm`,
  `FormValueComponent` (#2632 — the ACTUAL ordered components of a blended value, so the
  normalized layer renders "Red-Green" honestly under descriptor concealment),
  `CharacterKnownStyle` (#2632 — learned by having it done: NPC stylist or a knowing PC
  stylist teaches on application), `FormCombatProfile`, `FormCombatProfileEffect`,
  `AlternateSelf`, `ActiveAlternateSelf`, `FormMarking` (#2985 — tattoo/scar/brand/
  birthmark/rune on a form's body region; concealed by clothing, Reveal/Cover state),
  `PersonaTraitDescriptor`, `DetailsBox`, `HiddenFeature`, `LookResult`, `LookOutcomeAward`
  (#5403: what a persona or kit claims and hides, and the stored rolls against it),
  `NaturalColor` (#5611, ADR-5611: the exact shade, second color with its `pattern`
  and description of the coloring a character was born with, which no dye touches)
- **Enums:** `TraitType` (color/style/feature — FEATURE = structural species markers:
  horns, wings, fangs, #2815), `FormType` (TRUE/ALTERNATE/DISGUISE), `DurationType`,
  `MarkingKind` / `MarkingSource` (#2985, `constants.py`), `ColorShade` / `ColorPattern` /
  `ColorBand` (#5611, `constants.py`: the shade word, where a second color sits, and the
  sixteen bands that name an Uncanny color)
- **Key Services:** `assume_alternate_self(sheet, alt)`, `revert_alternate_self(sheet)`,
  `switch_form(character, target_form)`, `revert_to_true_form(character)` (with no true form
  on record the body goes back to no active form),
  `get_presented_appearance(character)` (a thin name over the one appearance resolver),
  `resolve_appearance(sheet, *, reveal, persona)` / `revealable_detail_keys` / `presented_traits`
  / `real_traits` / `FaceRead` (one reading of a face per render)
  (`services/appearance.py`, #5403, ADR-5403-A), `glance_reveal` / `roll_once` / `face_roll_once`
  (`services/looks.py`, one roll per face per scene or day), `read_look` / `study_person` /
  `study_item` / `study_after_cast` (`services/study.py`, #5423; a study made with a sight in a
  fight waits in `Room.studies_after_cast`, `studies_after_cast.py`), `sees_real_face`
  (`services/identification.py`), `edit_details` /
  `read_details_editor` (`services/details_editor.py`, `/api/forms/details-box/`),
  `change_appearance(..., blend=)` (#2632 — blend ADDS the color: composite value +
  component rows; a full application clears components),
  `knows_style(sheet, option)` / `learn_style(sheet, option)` (#2632),
  `trigger_transformation(sheet, alt, *, cause, instance_value=1.0)` (the seam both non-command cause-paths call; #1604),
  `identification_difficulty(viewer_sheet, target_character)` / `attempt_identification(viewer, target, guess_name=None)` (`world/forms/services/identification.py`, #1107 slice 5 — the PC-to-PC "who's really under this mask" check; second `PersonaDiscovery` producer, see [appearance_and_identity.md](appearance_and_identity.md) §"Identification loop (slice 5)"),
  `grant_marking(sheet, ...)` / `visible_markings_for(character, observer)` (`world/forms/services/markings.py`, #2985 — the marking write seam + the observer-filtered read behind look's "Markings:" line and `GET /api/items/visible-markings/`),
  `get_cg_form_options(species)` (the species' CG palette: `allowed_options`, minus each
  trait's `unnatural_option`, the umbrella reached only from a parent who has it; the
  draft's full list adds the parents' colors, `heredity.allowed_trait_options`, #5605);
  `add_striking_feature(sheet, *, quality, trait=None, marking=None)` /
  `striking_features(sheet)` / `quality_targets()` (`world/forms/services/striking.py`,
  #5283 — a striking feature is one `CharacterModifier` on allure, menace or majesty
  whose `ModifierSource` names the feature; `StrikingQuality` and
  `STRIKING_FEATURE_VALUE` in `world/forms/constants.py`); `described_value(value,
  description)` (`world/forms/types.py`, #5283 — "Grey (grey as a winter sea)", the one
  composition of a trait's value and its description); `value_look(value)` /
  `natural_colors_showing(value)` / `resolve_listed_color` / `resolve_exact_color` /
  `offered_patterns` / `set_natural_coloring` (`world/forms/services/coloring.py`, #5611:
  the one reader of what a color value reads as, and the rule that names an exact color
  or refuses it), over the pure color functions in `world/forms/colors.py` (`shade_of`,
  `distance`, `band_of`, `coloring_words`)
- **Key Exceptions:** `ColorNotAllowedError` (#5611), `RevertBlockedError`, `AlternateSelfActiveError`, `FormOwnershipError`,
  `StrikingFeatureError` and its three kinds (#5283),
  `TraitNotBlendableError`, `StyleNotKnownError` (#2632; items-side wrappers
  `BlendNotSupported` / `StyleNotKnown` / `StyleChoiceRequired` on `use_item`)
- **Integrates with:** character_sheets (appearance, character anchor), scenes (Persona,
  `PersonaDiscovery`, `CharacterRelationship`-adjacent familiarity), mechanics
  (ModifierSource / CharacterModifier), magic (CharacterTechnique), npc_services
  (`random_active_functionary` botch picker), actions (`StudyAction`, registry key `study`;
  `StudyItemAction`, `study_item`; #5423)
- **Source:** `src/world/forms/`
- **Details:** [forms.md](forms.md)
### Appearance & Identity (architecture)
How Persona (identity), Form (real body), disguise/illusion (fake overlay), and the
true-form/natural baseline compose into what a viewer sees — plus the per-persona
descriptor overlay, cosmetic editing, and shapeshift slots.

- **Spans:** forms (body), scenes (Persona), character_sheets (anchor), npc_services
  (Functionary botch picker), actions (`StudyAction`, `StudyItemAction`, `LookAction`, `GlanceAction`,
  `build_persona_menu`), flows (`object_states/character_look.py`, the parts of a look)
- **Key ideas:** four-question model; `(Persona × FormTrait)` descriptor; single
  render composition (viewer-gated); real-vs-fake truth ledger; cosmetic vs disguise;
  PC-to-PC identification loop (familiarity-staged intellect+Investigation check vs.
  the illusion-piercing contest, kept distinct)
- **What a character looks like (#5403, ADR-5403-A, BUILT & WIRED):** a persona claims and one
  resolver shows (`forms.services.appearance`). `look` shows the details box, Oddities, Health,
  markings, worn items, the player's description and what a magical sight reads, with a Study
  menu that reads the same roll for hidden things, identity and mood
  (`forms.services.study`, #5423); `glance`
  (`glance` action, `CmdGlance`) shows the box and health and never rolls. One look roll per
  viewer per face per scene or day (`forms.services.looks`). Web: `LookDialog`,
  `DetailsBoxDialog`, `PerksThatShow`, `MageScarLookCard`.
- **A roster page is a persona's page (#5403, ADR-5403-F, BUILT & WIRED):**
  `world.roster.services.roster_page` (`roster_page_persona`, `roster_page_entry_id`) and
  `forms.services.appearance.page_reading`. For anyone but the owner and staff the character
  page never changes with what is worn or what lies on the body; today only the primary
  persona has one.
- **A face's own description and portrait (#4033, #4889, BUILT):** `Persona.description`
  (`mask_description`, read by `look` for a viewer who has not seen through the
  face), `world.scenes.face_services` (`set_persona_description`, `set_face_portrait`,
  `sync_persona_portrait`, `pickable_portrait_media`), `FacePlaceholderConfig` +
  `placeholder_portrait_url` / `persona_face_url` (`world.conditions.thumbnail_services`),
  `CloudinaryGalleryService.copy_image` and `enforce_player_media_limits` under
  `lock_player_media` (`world.roster.services.gallery_services`), the `set-description`,
  `set-portrait` and `portrait-choices` persona actions and the alternate self's `set-portrait`.
  See [appearance_and_identity.md](appearance_and_identity.md) and [scenes.md](scenes.md).
- **Status:** design (slices 1-4); **slice 5 (PC-to-PC identification loop) BUILT,
  #1107** — since #5423 a study for identity (`study` registry action, telnet `identify` an
  alias of `CmdStudy`, the `PersonaMenu` Study submenu); depends on #1044. A botched study's
  false name carries the same success flag as a true one (#5618). **Look now gated the same way as the sheet (#4030,
  supersedes the "not wired" note that used to sit against the render-composition row):**
  `identity_revealed_to_viewer` (`world.scenes.persona_display`) is the one reveal rule
  `LookAction`/`CharacterState.get_display_desc` follows (`look`
  through `written_description_revealed_to_viewer`, which adds that a kit disguise over the
  primary face withholds the description, #5403), so a masked persona's real description no longer leaks through `look` for a
  viewer who hasn't seen through the mask (self, staff, and a discoverer still see it). **Sight (#4396, #5337):** sight through a kind of mask
  (`disguise_sight` lever target per `DisguiseKind`) never reveals here: it eases the
  identification check (`forms.services.identification.disguise_sight_ease`, `IdentificationOdds
  .sight_ease`); see `mechanics.md` "Levers". **The viewer is the one character
  being played (#4413, ADR-4413-A):** the resolvers take `viewer_sheet`, the looker's or
  actor's `character_sheet` on telnet and the sheet of the request's acting persona
  (`ActingPersonaMixin`) on the web; another character of the same account is a stranger to the mask.
  `GET /api/actions/characters/<id>/personas/<pid>/menu/`
  (`actions.persona_menu.build_persona_menu`) is the server-composed list behind the
  right-click persona menu (Look, Identify, Challenge, and the scene-only actions), reusing
  each action's own `check_availability()` rather than a second gate.
- **Details:** [appearance_and_identity.md](appearance_and_identity.md)
### Classes (Paths)
Character paths with evolution hierarchy through stages of power; also owns the
per-class, per-stage health rate authoring and the primary-class level service.

- **Models:** `Path`, `CharacterClass`, `CharacterClassLevel`,
  `ClassStageHealthRate` (authored per `(CharacterClass, PathStage)`;
  `health_per_level` SmallInt — the HP gained per level while in that stage band;
  unique `(character_class, stage)`), `DistinctionPathAspectGrant` (#4852, slice 6 of
  #4813: a card's bonus on the holder's Path's stronger Aspect, Capable Mentor; creation's
  finalize resolves the heaviest `PathAspect` through
  `character_creation.offers.strongest_path_aspect` and writes one `CharacterModifier`
  sourced to the pick; see [classes.md](classes.md))
- **Enums:** `PathStage` (Prospect L1, Potential L3, Puissant L6, True L11,
  Grand L16, Transcendent L21)
- **Key Services (`world.classes.services`):**
  - `stage_for_level(level) -> PathStage` — maps a class level to its PathStage band
    (breakpoints L1/3/6/11/16/21; clamps <1 to PROSPECT).
  - `set_primary_class_level(character, character_class, level) -> CharacterClassLevel`
    — upserts the primary class level and triggers a full `recompute_max_health_with_threads`
    so vitals reflect the new level immediately. **Always use this, never mutate
    `CharacterClassLevel` rows directly.**
  - `ensure_default_character_class() -> CharacterClass` — get-or-creates the single
    shared placeholder `CharacterClass` (`DEFAULT_CHARACTER_CLASS_NAME`, "Adventurer")
    every character is stamped with pre-class-selection (#3038); CG finalize and the
    #2121 `select_initial_path` recovery seam both call it before stamping level 1.
- **Key Methods:** `Path.parent_paths`, `Path.child_paths` (evolution hierarchy)
- **The Path's magic check (#5394, ADR-5394):** `Path.stats` (M2M to `Trait`, stats only,
  migration 0498) lists the stats a magic check of a character on the Path rolls, each at
  full weight; `Path.cached_stats` is its prefetch target, in name order. The Path's magic
  skill is its casting style's (`Path.style.skill`, read through
  `magic_skills.path_magic_skill`). A Path holds as many stats as its stage number:
  `PathAdminForm` refuses more and allows fewer, and the Required content row
  `path-stat-counts` lists every active Path whose count differs.
- **Integrates with:** progression (level requirements), character_creation (Prospect
  selection), vitals (`derive_base_max_health` reads `ClassStageHealthRate` + `stage_for_level`)
- **Source:** `src/world/classes/`
- **Details:** [classes.md](classes.md)
### Areas
Spatial hierarchy for organizing rooms into a nested tree of areas, from individual
buildings up to entire planes. A `Room` is not its own `Area` level — it hangs off a
`Building`-level `Area` via `RoomProfile.area`. Staff may mint a one-way exit
(`StaffLinkRoomsAction` `one_way`, the Atlas exit dialog; #3860, ADR-0301) and reach area-less
rooms through the Atlas's Unfiled rooms listing (`unfiled-rooms`); owner and story links stay
symmetric.

- **World map (#4242, ADR-0328):** `RegionMap` (a region on the one world grid: anchor cell,
  width in cells), `RegionMapUpload` (every uploaded Fantasy Map Generator file, kept whole as
  gzip bytes), `TerrainPip` (one 10-mile pip: `Terrain`, height, river, `PipSource`
  generator/staff) and `AreaFootprintPip` (one row per pip naming its lowest holder; every
  ancestor's footprint is derived by walking `Area.parent`, so containment holds by construction). `worldmap/azgaar.py` rasterizes the file's
  grid arrays and river paths; `worldmap/services.py` carries `create_region_map`,
  `import_region_map_file`, `paint_terrain`, `paint_river` and `reset_rivers` (rivers are
  drawn by staff and only seeded by the file's major rivers, #5189, ADR-5189), `set_footprint` (reports each pip's holder before
  and after), `clear_footprint`, `restore_pips` (the staff undo's write, #4905, ADR-4905),
  `holder_at`, `region_read`; actions `atlas_create_region_map`/`atlas_carve_footprint`/
  `atlas_clear_footprint`/`atlas_restore_footprint`/`atlas_paint_terrain`/
  `atlas_paint_river`/`atlas_reset_rivers`; the staff
  `region-maps` API (upload, pips, file) on the world-builder router; the Atlas's region-map
  view with its Brush, Fill and Loop tools, undo and redo, and Clear (#4905). See
  `docs/systems/areas.md` "World map".
- **Models:** `Area` (nullable `grid_x`/`grid_y` parent-local rendering coordinates,
  #2223; `slug` unique `SlugField` + `NaturalKeyMixin` (`NaturalKeyConfig.fields =
  ["slug"]`) + `origin` (`GridOrigin`), #2436/#2448), `AreaClosure` (unmanaged,
  materialized view), `AreaElevationRequirement` (authored config: `to_level` unique
  `AreaLevel`, `min_held_buildings`, `min_order_stat`, `cost_coppers`, #696 gap 3)
- **Enums:** `AreaLevel` (low to high: Building, Neighborhood, Ward, Barony, County,
  Duchy, Kingdom, Empire, Continent, World, Plane — sizes only: County/Duchy/Empire are
  the #3983 feudal rungs, ADR-0309; Barony absorbed City at value 40 and Region was
  retired in #4085, ADR-0325; the boundary gossip travels across is not a level, see
  Secrets); `GridOrigin` (both `world.areas.constants` —
  AUTHORED/STORY/PLAYER, #2436/#2448): who authored a grid
  element. Only `origin=AUTHORED` areas/rooms (with their identity key set) export to
  the lore repo via `grid_export.export_grid_bundles()`; `STORY` (GM-built) and
  `PLAYER` (player-built) rows never export. Default is `PLAYER` so nothing exports by
  accident; promotion to `AUTHORED` is a deliberate staff act. `evennia_extensions.
  RoomProfile` carries the matching `fixture_key` (permanent, slugged identity,
  natural-keyed) + `origin` pair — see "Grid content export/import" below.
- **Key Functions:** `get_ancestry()` (root first) and `containing_areas()` (self first):
  both walk `parent` links in memory, matview-free (#4085, #5557), `get_descendant_areas()`, `get_rooms_in_area()`,
  `reparent_area()`, `area_grid_path(area) -> list[tuple[int | None, int | None]]`
  (#2223, root->area chain of parent-local `(grid_x, grid_y)` pairs; rendering-hint
  data only, never consulted by `find_route()` or any routing code)
- **Elevation (#696 gap 3, `elevation_services.py`):** the earned, player-declared
  sibling of the staff/GM-warrant-gated `EditAreaAction` level edit. `next_level(area)`,
  `elevation_eligibility(area, declarer=) -> ElevationEligibility` (checks held
  BUILDING-level descendants via `locations.services.effective_owner_for_area` +
  `area_stat_total(area, StatKey.ORDER)` against the `AreaElevationRequirement` row for
  the area's next level), `declare_elevation(area, declarer=, treasury_or_purse=)`
  (re-checks in a transaction, sinks `cost_coppers` via `currency.services.transfer`
  with no destination, writes `area.level`). `DeclareElevationAction`
  (`actions/definitions/areas.py`, key `declare_elevation`) gates on the declarer being
  the area's own effective owner. See [areas.md](areas.md) "Elevation" section.
- **Presence & Travel (#1463 + #2163 + #2222 + #2223):** `where_listing()` — public presence
  directory, returns `WhereEntry(persona_name, room_path, room_id)` per online
  character in a publicly-listed room; `find_route(origin_room, destination_room) ->
  list[ObjectDB] | None` (`world.areas.positioning.travel`) — frontier-batched BFS
  pathfinder that crosses Area boundaries via the room exit graph (ADR-0120; no
  separate Area-to-Area adjacency model), public-rooms-only, capped at
  `settings.TRAVEL_MAX_HOPS`. `TravelAction`/`StopTravelAction` (`registry_key`s
  `travel_to`/`stop_travel`) auto-walk a computed route one hop at a time; shared by
  telnet `CmdTravel` and "Go there" buttons on the scene browser + presence panel.
  `TravelAction.execute()` tries a portal-travel branch FIRST (#2222 — instant relocation via
  a known travel-mode `Technique` + matching anchors at both ends), falling back to this
  walking pathfinder unchanged when ineligible; see the Magic section's "Portal travel" entry.
  See [areas.md](areas.md) "Presence & Travel" and "Coordinates" sections.
- **Pattern:** Postgres materialized view with recursive CTE for hierarchy queries
- **Integrates with:** realms (Area.realm FK), evennia_extensions (RoomProfile.area FK)
- **Area Quality (#1889):** `AreaQuality` sidecar (per-Area quality 0-5, 3=Ordinary).
  Raised by `CLEANUP` TIERED_PERIOD projects (players contribute AP/money/items;
  graded at deadline into quality-delta tiers). Eroded by crime heat (`accrue_heat`
  calls `erode_area_quality`) and `OPEN_ENCOUNTER` combat (via `ENCOUNTER_COMPLETED`
  trigger). Weekly decay sweep (`cleanup_quality_decay_tick`) decays above-normal
  quality after `CLEANUP_DWELL_DAYS` and regains below-normal after
  `CLEANUP_REGAIN_WEEKS`. Room descriptions get quality-based suffixes at display
  time, appended after any #3291 season/phase description variant has already
  replaced the base desc (see `RoomState.get_display_desc`,
  `flows/object_states/room_state.py`). Contributors earn celestial resonance (via
  `ProjectKindResonanceAward`) and society reputation (via `bump_society_reputation`
  with `area.dominant_society`).
- **One description store per kind (#4329, ADR-4329):** a room's, plain object's or exit's
  base description is `ObjectDisplayData.permanent_description` (shared writer:
  `evennia_extensions.services.display.set_permanent_description`; read through the data
  handler's `get_display_description()`); a character's is its sheet's `additional_desc`; an
  item's is its `ItemInstance.display_description`. `BaseState.description` reads the right
  one. Walking into a room runs `LookAction` at the room (`Character._send_arrival_look`),
  never Evennia's stock look, and staff `desc` (`commands.evennia_overrides.builder.CmdDesc`)
  writes each kind's store. Evennia's `desc` Attribute is retired (`evennia-desc-attribute`
  hook); `setdesc` is removed, `@set <obj>/desc` goes through the same `write_description`,
  and `@spawn` and `@copy` are removed (#4338, ADR-4329). Staff `@name` renames through the
  owning service (`write_name`: `rename_character`, `set_room_display_data`,
  `items.services.materialize.set_item_name`) and `@sethome` on a character through
  `set_primary_home`.
- **Room Description Variants (#3291):** `evennia_extensions.RoomDescVariant`
  (`room_profile` FK, nullable `season`/`phase` TextChoices reusing
  `world.game_clock.constants.Season`/`TimePhase`, `description` text, unique on
  `(room_profile, season, phase)`) - optional builder-authored prose for a specific
  IC season/time-of-day. `resolve_room_description(profile, ic_now)`
  (`evennia_extensions.services.room_desc_variants`) resolves most-specific-wins:
  `(season, phase)` > `(season, -)` > `(-, phase)`, falling back to the base desc
  (including when the game clock is unset). An event's `temporary_description`
  overlay (`world.events.services._apply_room_overlay`) always takes precedence
  over a variant. Authoring: `RoomDescVariantInline` on `RoomProfileAdmin`, plus
  `staff_set_room_desc_variant`/`staff_remove_room_desc_variant` in the staff
  world-builder canvas below.
- **Staff World-Builder Canvas (#2449, epic #2436):** `world.areas.grid_services`
  extracts the area-generic room-graph core (`create_room`, `create_exit_pair`,
  `cell_occupied`, `place_room_on_grid`, `stranded_rooms` BFS, `promote_to_authored`,
  `suggest_fixture_key`, `ensure_slug_change_allowed`) out of
  `world.buildings.room_services` (#670), so the owner-facing Room Builder and the
  staff canvas share one substrate instead of two drifting copies. Forty-three
  REGISTRY actions (`src/actions/definitions/world_builder.py`,
  `category="world_builder"`, `target_type=SELF`) — `create_area` (takes
  parent-local `grid_x`/`grid_y`; answers with `data.area_id`)/`edit_area`/
  `staff_dig_room` (answers with `data.room_id`, so the Atlas chains a link or a
  first-room dig without waiting for a refetch)/`staff_edit_room`/
  `staff_link_rooms`/`staff_unlink_rooms`/`staff_rename_exit`/`staff_place_room`/
  `staff_publish_room`/`staff_remove_room`/`staff_remove_area`/`staff_move_room`/
  `promote_room`/`promote_area` + the six #2451 discovery/portal verbs + the #3269
  Phase B room-authoring set (stats/places/ambient/feature/staffing/travel/
  blueprint/bindings/exit-detail/duplicate/batch-dig; `edit_area` carries the
  Phase C area metadata) + the #3291 `staff_set_room_desc_variant`/
  `staff_remove_room_desc_variant` pair — gated by `BuildWarrantPrerequisite`
  (#3477 Task 1, replacing the old `StaffOnlyPrerequisite`: staff bypass
  unconditionally, a non-staff GM additionally passes with an `AreaBuildGrant`
  over the resolved area at the `BUILDING` floor — no ownership/tenancy standing
  otherwise) except `edit_area` (the stricter level-aware variant) and
  `author_clue` (`MinimumGMLevelPrerequisite(SENIOR)`, #3432). `staff_dig_room`
  requires an AUTHORED area and always authors the new room outright — and, as of
  #3477 Task 2, births it *unpublished*: `RoomProfile.published_at` defaults to
  `now()` (an ordinary/PLAYER room is live immediately) but `create_room` sets it
  to `NULL` for `origin=AUTHORED`, and an unpublished room does not exist in the
  live world — not enterable (`ExitState.can_traverse`) and its exits hidden from
  the room-state payload (`RoomStatePayloadSerializer._exit_hidden_from_looker`)
  — for anyone but a story-runner (GM/Staff, `is_story_runner`). `staff_publish_room`
  (kwarg `room_id`) stamps `published_at=now()`; idempotent (a re-publish just
  refreshes the stamp), no unpublish verb, no separate "done" flag. Publishing an outdoor
  room also opens the owned buildings of its ward that had no street (#5766, Buildings below).
  `staff_remove_room` refuses an
  already-exported room (report-never-delete pipeline territory, not the canvas);
  `staff_unlink_rooms`'s stranding guard is the narrower "would this drop leave an
  *occupied* room with zero exits" rule, not the Room Builder's anchor-room BFS
  (there's no single anchor world-wide). `world.locations.services.
  set_room_display_data` gained `persona=None`/`bypass_ownership=False` kwargs so
  `staff_edit_room` can write display data with no owner/tenant standing. Read-only
  staff API: `WorldBuilderViewSet` (`src/world/areas/builder_views.py`, mounted at
  `/api/world-builder/areas/` — `IsAdminUser`-gated; `GET .../<id>/manager/` returns
  the area's full room+exit payload, private rooms included, unlike the player-facing
  `AreaViewSet`/`RoomProfileViewSet`). Frontend: shared `map-canvas/` primitives
  (`MapCanvasShell`, `useMapNodeInteraction`, `coords`/`edges`/`ghosts`/`GhostNode`)
  extracted so buildings, battles, and the new `world-builder/` app
  (`/staff/world-builder`, linked from the profile dropdown + Game Setup hub) render
  off one canvas shell instead of three parallel ones. Not built this slice:
  `edit_area` UI. **GM story areas (#2450, epic #2436
  slice 3) BUILT** — a GM's own build-and-run space on the same substrate, gated by
  GM trust rather than the staff flag; see the GM system's "Story areas & story
  rooms" entry above for the full model/service/action/API/telnet rundown.
  **Discovery/portal authoring (#2451, epic #2436 slice 4) BUILT** — clue/portal
  layers land in the staff canvas: `RoomDetailPanel` gains staff-only "Clues" and
  "Portal anchors" sections (`PlaceClueDialog`/`PlacePortalAnchorDialog`),
  `WorldRoomNode` shows a combined clue+trigger count badge, and `WorldCanvas`
  renders paired same-kind `PortalAnchor`s as dashed edges (`pairPortalAnchors` +
  `portalEdges` in `map-canvas/edges.ts`; an unpaired anchor still shows, just with
  no edge). Six new REGISTRY actions
  (`staff_place_clue`/`staff_remove_clue`/`staff_place_clue_trigger`/
  `staff_remove_clue_trigger`/`staff_place_portal_anchor`/`staff_remove_portal_anchor`)
  and a new staff-authoring service, `install_portal_anchor_as_staff` (no owner/tenant
  standing check, no currency cost — see magic.md's "Portal travel" section). The
  grid bundle format gains `clues`/`clue_triggers`/`portal_anchors` sidecar sections;
  see the "Investigation & Discovery" system entry below for the clue-side
  model/action detail. **Area art cascade + ambient-condition authoring (#3477 Task
  3):** `Area.art` (FK to `arxii.Media`, mirrors `PageBackground.art`'s shape) resolves
  most-specific-wins down the hierarchy like climate/realm; area and room payloads gain
  `art_url` (`WorldBuilderAreaSerializer.get_art_url` walks the area chain directly, the
  same inline-cascade convention as `get_effective_climate` on that serializer;
  `world.locations.services.resolve_area_art(room_profile)` is the room-level entry
  point — a room's own `ObjectDisplayData.thumbnail` wins outright, else it falls back to
  the area cascade). Authoring (#3535): `staff_edit_room`/`edit_area` take an `art_id`
  (`Media` pk; falsy takes the art down, absent leaves it untouched), reached from both
  documents' marginalia via the shared `ArtDialog` (library + upload reuse
  `/api/roster/media/`). Two new REGISTRY actions, `staff_add_ambient_condition`/
  `staff_remove_ambient_condition`, wire the pre-existing (BUILT NOT WIRED)
  `AmbientEmoteCondition` model to the canvas — kwargs `line_id`/`condition_type`/
  `target_id` plus per-type extras (`minimum_value` for RESONANCE_MIN, `min_fame_tier`/
  optional `perceiving_society_id` for RENOWN_MIN; LEGEND_DEED needs no ref). The
  room-detail payload's `ambient_lines` now nest a `conditions` list
  (`{id, condition_type, label}`; `world.narrative.ambient_content.describe_condition`
  renders the label). Every ambient line/condition write re-derives the delivery
  Trigger graph in place via `world.narrative.ambient_triggers.
  resync_room_ambient_triggers`/`resync_area_ambient_triggers` (#3477 fix round 2) —
  entry lines deliver only through pre-derived Triggers with frozen line groups
  (`ensure_ambient_group_trigger`, moved there from `grid_import`, which now
  delegates), so without the resync a canvas write was invisible until a re-import
  ADR-0238 forbids on a populated database.
- **Source:** `src/world/areas/`
- **Details:** [areas.md](areas.md)

### Locations (Ambient Value Cascade)
Authored substrate for room/area values that cascade through the `Area` hierarchy:
ambient stats (crime, order, lighting, climate-driven exposure), magical resonance magnitudes, and
(#1744) per-hazard damage-type shelter — plus deed/tenancy ownership tracking.
A room profile and each area keep their own override, modifier, ownership and tenancy rows in
memory (`world/locations/row_lists.py`, #5557): a single-room reader walks the room and the areas
above it and folds those lists, so a repeat read makes no query, and a row's save or delete drops
the list it is in (`PopsParentRowsMixin`). `current_tenants()` and `tenancies_for()` return lists.

- **Models:** `LocationValueOverride` (absolute claim, most-specific wins), `LocationValueModifier`
  (additive, `change_per_day` decay/growth), `LocationOwnership` (deed/title, cascades
  most-specific-wins), `LocationTenancy` (granted use right, ALL applicable rows collected, not
  most-specific-wins; **the one tenancy model** — #670 removed the old
  `RoomProfile.tenant_persona` pointer — with `is_primary_home` (the Arx-1
  `addhome`; one active per persona via partial unique constraint; drives
  home-anchored `prestige_from_dwellings` and syncs the #1514 Evennia-`home`
  residence), plus `kind` and `granted_by` (#3902 — which rung of the access ladder the grant
  confers, and who handed it over; `granted_by` is NULL for a system grant, meaning "the world
  granted this" rather than "unknown"))
- **Enums:** `StatKey` (CRIME/ORDER/LIGHTING/NOISE/AMENITY/COLD/HEAT/WET/WIND/DRY/…),
  `LocationParentType` (AREA/ROOM), `key_type` discriminator (STAT/RESONANCE/DAMAGE_TYPE — selects
  `stat_key` CharField vs `resonance` FK (`magic.Resonance`) vs `damage_type` FK
  (`conditions.DamageType`)), `HolderType` (PERSONA/ORGANIZATION), `LocationRole`
  (GUEST/TENANT/TRUSTEE — #3902's access ladder, cumulative; OWNER is deliberately NOT a member
  because the deed is a `LocationOwnership` row, and `OWNER_RANK` tops `LOCATION_ROLE_RANK` so the
  comparison stays total across both models)
- **Damage-type axis (#1744):** hazard shelter per room, generic across any `conditions.DamageType`
  row — adding a new hazard needs zero new discriminator code, only new `LocationValueModifier`/
  `LocationValueOverride` rows. `hazard_is_covered(room, damage_type, *, threshold=1)` is the
  read-side hard boolean gate ("does the hazard reach this place at all"), distinct from
  `ConditionResistanceModifier` arithmetic ("how much damage gets through") — see ADR-0069.
- **Key Functions:** `effective_value(room, stat_key=… | resonance=… | damage_type=…)` (single-axis
  polymorphic read), `effective_values_for_rooms()` (bulk), `hazard_is_covered()`,
  `felt_exposure()`/`room_discomfort()`/`comfort_points()`/`comfort_level()` (climate → comfort
  cascade, #1514/#1522; since #5018 an enclosure keeps out only `weather:` rows and the climate
  base, so a room's own rows count indoors, and walls also keep weather's LIGHTING out),
  `felt_reading(room, stat_key=, exclude_source=)` (#5018: the unclamped reading, optionally
  without one writer's own row), `resolve_area_art(room_profile)` (#3477 — a room's own
  `ObjectDisplayData.thumbnail` wins outright, else most-specific-wins up `Area.art`, mirroring
  `get_effective_climate`), `character_comfort_summary()`/`comfort_mitigation()` (per-character
  readout), `effective_owner()`/`current_tenants()`/`ownership_for()`/`is_owner()`/
  `rooms_owned_by(persona, profiles)` (the same rule for many rooms in one read)/`tenancies_for()`/
  `has_standing(persona, room, at_least=LocationRole.…)`/`role_at()`/`can_grant()` (ownership and
  access-ladder lookups; **`is_tenant()` was REMOVED in #3902** — it meant "holds any grant" and
  became a silent "guest included" once grants gained a rung, so the eleven call sites that
  composed `is_owner or is_tenant` each name a rung now), `assign_room_tenant()`/
  `end_room_tenancy()`/
  `set_primary_home()` (#670 player tenancy seam, rung-gated since #3902 — a TENANT hands out
  GUEST keys, a TRUSTEE hands out tenancies, only the owner appoints a trustee; revocation follows
  `granted_by`, not rank: the holder always departs, the owner ends anything, otherwise only the
  granter takes it back; syncs the #1514 Evennia-`home` residence + recomputes prestige). #2036 widened
  `set_primary_home()`: it now also writes `CharacterSheet.current_residence` (via
  `world.magic.services.gain.set_residence`, the daily resonance-trickle gate) on every deliberate
  declaration, accepts org-derived owner/tenant standing (not only a direct `LocationTenancy` row)
  by minting a personal tenancy first via `grant_tenancy()`. `end_tenancy()` recounts
  `prestige_from_dwellings` (as `hand_over_building` does for seller and buyer, #5829) and clears
  `current_residence` when nothing else gives any persona of the character TENANT-or-above
  standing in that room. The daily trickle asks for that standing too, because a sold deed or an
  ended organization lease clears nothing.
  `maybe_default_residence()` was widened the same way — the first room a persona rents/acquires
  now defaults both Evennia `home` and `current_residence`; a guest key does neither, and cannot
  be marked as the primary home, and a trusteeship does neither until the trustee chooses the
  room (#5677). Room aura tagging —
  `tag_room_resonance()`/`untag_room_resonance()` (`world.magic.services.gain`) — writes/removes
  the `LocationValueModifier(key_type=RESONANCE, source=ROOM_RESONANCE_TAG_SOURCE)` row a room's
  resident resonances trickle from; reached via Actions `tag_room_resonance`/`untag_room_resonance`
  (telnet `room/aura <resonance>` / `room/aura clear <resonance>`, web `RoomAuraPicker`), gated by
  `IsRoomTenantPrerequisite` (widened #2036 to owner-OR-tenant standing, not a direct tenancy row
  only — same widened gate now used by `SetPrimaryHomeAction` itself).
- **API:** `GET /api/locations/comfort/` (`ComfortViewSet`) — personal comfort
  readout for the acting character (`X-Character-ID`); `GET /api/locations/portal-destinations/`
  (`PortalDestinationsViewSet`, #2222) — every portal-network anchor that character could
  travel to right now (list-only discovery; travel itself dispatches `travel_to` — see the
  Magic section's "Portal travel" entry)
- **Frontend:** `ComfortWidget` (`frontend/src/comfort/`) — silent unless something is biting
- **Integrates with:** areas (`AreaClosure` cascade walk), magic (resonance axis feeds Sanctum
  income, `world/magic/CLAUDE.md`), conditions (`DamageType` FK for the hazard-shelter axis),
  weather (`Climate` folds into exposure axes, `world/weather/CLAUDE.md`), items
  (`GarmentMitigation` feeds per-character comfort mitigation), mechanics (`CharacterModifier`
  comfort-mitigation targets), buildings (`place_decoration`/`RoomDecoration` write the AMENITY
  axis this app resolves; the bare `comfort_level()` this app exposes is what #2991's room-state
  `comfort_level` field surfaces in scenes — see the Buildings section's "Building purchase,
  priced decoration & the crafted-furniture seam" entry)
- **Source:** `src/world/locations/`
- **Details:** `src/world/locations/CLAUDE.md`

### Positioning (#530 + #1017 + #1018 + #2006 + #2209)
Room-anchored spatial graph: named position nodes, traversable edges, per-object
occupancy, capability-gated movement, GM terrain blueprints, a spatial tactical-map
UI (scene + combat), dynamic battlefield reshaping (aerial layer, chasms,
consequence effects for graph mutation and flight), and Rampart living barriers
(#2209 — a position-anchored entity with a shared integrity pool, see ADR-0125).

- **Models:** `Position` (`PositionKind` discriminator; `elevation_anchor` self-FK —
  the ground node an AERIAL or CHASM node is anchored to; `layout_x`/`layout_y`
  nullable-small-integer cosmetic tactical-map coordinates, #2006), `PositionEdge` (optional
  `gating_challenge` FK + `is_passable` + `flight_ward_level` (a level a flier must out-level, #5350); a conjured wall's nullable
  `integrity`/`max_integrity` and `source_rampart` FK, #4606), `ObjectPosition` (OneToOne
  occupancy); **abstract bases** `PositionNodeBase` (with the cover facts `is_roofed` /
  `screens_ranged`, #4608, ADR-4608-A: no strike between the air and a roofed position, a
  missile at a screened one only from beside it; `roof_between` / `screen_blocks` /
  `set_position_cover`) / `PositionEdgeBase` shared by live and blueprint layers; **blueprint models** `PositionBlueprint` (reusable GM-authored
  layout), `BlueprintPosition` (`layout_x`/`layout_y` too), `BlueprintEdge`;
  `RoomProfile.default_blueprint` FK (`evennia_extensions`) links a room to its
  preferred layout. **Rampart trio (#2209):** `Rampart` (`OneToOneField` → `Position`,
  `integrity`/`max_integrity`, `element_profile` FK, `crack_state` property),
  `RampartElementProfile` (authored Stone/Wind/Fire/Thorn rows, one `RampartSignature`
  behavior each), `RampartElementResistance` (per-damage-type resist/vulnerability row).
- **Key Services:** `create_position` / `remove_position` / `connect_positions` /
  `disconnect_positions` / `edge_between` / `place_in_position` /
  `move_to_position` (adjacency + the walker rule `edge_blocks_crossing` + MOVEMENT capability) /
  `force_move_to_position` / `position_of` / `reachable_positions` /
  `adjacent_open_positions` / `position_graph(room) -> PositionGraph` (full node+edge
  graph for the tactical map — keeps impassable/gated edges, unlike
  `room_position_adjacency`; #2006); **blueprint authoring** `create_blueprint` /
  `add_blueprint_position` / `connect_blueprint_positions` / `remove_blueprint`;
  **staging** `instantiate_blueprint(blueprint, room, *, replace=False)`;
  **aerial layer** `materialize_aerial_layer(room)` / `teardown_aerial_layer(room)` /
  `enter_aerial(objectdb)` / `leave_aerial(objectdb)`;
  **fall seam** `maybe_emit_fall(objectdb, position)` — emits `EventName.FELL` when entering a CHASM;
  **ramparts** `raise_rampart` / `rampart_at` / `damage_rampart` (shared mutation seam — also
  used by combat's WARD-Clash progress sync) / `expire_rampart_rounds` / `teardown_ramparts` (#2209),
  each opening the edges its Rampart sealed via `unseal_rampart_edges` (#4606);
  **conjured walls** `create_conjured_obstacle` / `restore_edge` / `damage_barrier` /
  `expire_obstacle_rounds` / `teardown_conjured_obstacles` (#2019, #4606; seed
  `barrier_content.ensure_conjured_barrier_content`, the "Conjured Barrier" challenge)
- **Features and stunts (#4675, slice 3 of #4651, ADR-4675) [BUILT & WIRED]:** `FeatureType` (staff catalog: `name`,
  `art`, `reach` = `FeatureReach` ADJACENT / ANY_PLACE / SAME_TYPE / ELEVATED_ADJACENT,
  `challenge_template`), `PositionFeature` and `BlueprintFeature` (place + optional square, inside the
  place's area; `instantiate_blueprint` copies them); `attach_feature` / `detach_feature`;
  `stunts.stunt_options` / `stunts.perform_stunt` (`StuntOutcome` CLEAN / PARTIAL / MISSED; a miss
  stays and still spends the hop); actions `perform_stunt`, `gm_attach_feature`, `gm_detach_feature`;
  `features[]` on every position node; `GET /api/areas/feature-types/` (GM/staff). NPCs do not use
  features. Details: `docs/systems/areas.md`, "Features and stunts". Not the same as
  `world/room_features` (lab stations).
- **Enums:** `PositionKind` (PRIMARY / FEATURE / ELEVATED / AERIAL / BARRIER_SIDE / CHASM);
  `PositionDestination` in `world/checks/constants.py`
  (ACTOR_POSITION / GATING_FAR_SIDE / NAMED / AWAY_FROM_ACTOR) — governs `MOVE_TO_POSITION`
  effect destination; AWAY_FROM_ACTOR is combat's knockback primitive (#1317)
- **Seed factory:** `AerialPropertyFactory` (`world/mechanics/factories.py`) — get-or-create
  factory for the `"aerial"` `Property` tag used to track airborne objects
- **Shared serializers** (`positioning/serializers.py`): `PositionSummarySerializer`,
  `PositionAdjacencyItemSerializer`, `PersonaPositionSerializer`, `PositionNodeSerializer`,
  `PositionEdgeSerializer` (the last two are the tactical-map node/edge shapes, #2006 —
  used by both combat and scenes layers; `PositionNodeSerializer` gained `rampart_element` /
  `rampart_integrity` / `rampart_max_integrity` / `rampart_crack_state`, all `None` when
  uncovered, #2209)
- **Actions:** `MoveToPositionAction` (`registry_key="move_to_position"`), `TakePositionAction`
  (`registry_key="take_position"` — voluntary PRIMARY/FEATURE entry for an UNPLACED actor,
  #2005), `GMPlaceInPositionAction` (`registry_key="gm_place_in_position"` — staff/scene-GM
  unchecked placement, #2005; surfaced to the web via the `_gm_place_in_position_actions`
  adapter and to telnet via `position/place`, #3385) + `SetTheStageAction`
  (`registry_key="set_the_stage"`, gated on `MinimumGMLevelPrerequisite(GMLevel.STARTING)`,
  staff bypass preserved, #2117)
- **Telnet:** `CmdPosition` (`position` / `position <name>` / `position/place <target>=<position
  name>`, #2005/#3385) — list/take/move face over `TakePositionAction`/`MoveToPositionAction`,
  room-scoped name resolution, plus a GM-only `place` switch dispatching
  `GMPlaceInPositionAction`; see [areas.md](areas.md) "Telnet" section. `CmdEncounter add`
  (`commands/encounter.py`) also gained an optional position token (#3385).
- **Scene API:** `SceneDetailSerializer` exposes `positions`, `position_adjacency`,
  `persona_positions`, and (#2006) `position_nodes`/`position_edges` — the full tactical-map
  graph for the scene's room, via `position_graph(obj.location)`
- **Combat API:** `EncounterDetailSerializer` exposes `position_nodes`/`position_edges`
  (same shape, via `position_graph(obj.room)`, #2006); `Participant.current_position` /
  `Opponent.current_position` (`PositionSummarySerializer | null`) locate each combatant
  directly on the row (combat doesn't use a `persona_positions`-style side list)
- **Frontend (#2006):** `TacticalMap` (shared read-only `@xyflow/react` canvas,
  `frontend/src/areas/components/`) + `SceneTacticalMap` (scene wrapper, replaces the old
  `RoomPositionsPanel`, `frontend/src/scenes/components/`) + `CombatTacticalMap` (combat
  wrapper: occupants from `current_position` not `persona_positions`; since #4670 drawn as
  the SVG `BattleMap` and mounted as the main view of a fight by `CombatMainMap`, with the rail
  holding "Turn"/`CombatTurnPanel` and, for a GM, "GM" (#2197: `CombatRail`
  renders in-scene on `SceneDetailPage`'s `/scenes/:id`, not a dedicated route,
  `frontend/src/combat/components/`) + `MovementActions` (shared adjacent-position button
  list, `frontend/src/combat/components/`). `PositionMapNode` renders a covering Rampart as
  a colored ring (solid/dashed/pulsing-dashed by `crack_state`, #2209). `TacticalMap` gained
  an `onGMPlace` prop (#3385) — GM click-to-place, consumed after the #2206
  `onPickPosition` cast-targeting hook; `SceneTacticalMap`/`CombatTacticalMap` both grew a
  "Place" toggle + target picker over the room's co-located participants/opponents/personas
  when a `gm_place_in_position` `PlayerAction` is available.
  **#3557:** while an encounter is active `SceneDetailPage` unmounts `SceneTacticalMap`
  and `CombatTacticalMap` is the page's only map (#4670: in the wide column, not the rail); it takes `sceneId`, reads the page's
  cached scene detail, and draws non-combatant personas as dimmed bystanders
  (`OccupantSummary.bystander`). `CombatRail` gained a GM tab (`CombatGMTab`: encounter
  controls + the combat `GMAdjudicationPanel` tabs), and the idle header panels fold
  behind a "Scene tools" accordion (ADR-0274).
- **Pattern:** Spatial obstacles reuse `mechanics.ChallengeInstance` — no parallel obstacle model;
  aerial edges mirror ground adjacency but are always passable/ungated (flight bypasses obstacles)
- **Reactive fall consumer (built — #1228):** `begin_plummet` / `advance_plummet` /
  `dispatch_catch` → `resolve_catch` (`plummet.py`) — STRICT danger round (#1466) + `Plummeting` +
  per-round descent/impact + capability-gated bystander catch
- **Gated blueprint edges (built — #1216):** `BlueprintEdge.gating_challenge_template` →
  `instantiate_blueprint` mints a live `ChallengeInstance` via `instantiate_challenge`
  (`world.mechanics.challenge_resolution`) on staging.
- **Integrates with:** combat (`CombatParticipant.current_position` / `CombatOpponent.current_position`;
  `add_opponent(..., position=...)` spawns an opponent already placed, #2005),
  mechanics (Challenge/gating + `ConsequenceEffect` reshape handlers),
  flows (`EventName.FELL` reactive seam),
  actions (`MoveToPositionAction` / `TakePositionAction` / `GMPlaceInPositionAction` /
  `SetTheStageAction`), commands (`CmdPosition`, #2005)
- **Source:** `src/world/areas/positioning/`
- **Details:** [areas.md](areas.md)
### Apartments (#5819)
A bedroom for every new character, in buildings that grow by themselves off a staff-made
Circle.

- **Models:** `ApartmentSite`, `ApartmentTemplate`, `ApartmentHall`, `ApartmentRoom`
- **Key Functions:** `grant_apartment(sheet, site)`, `grant_for_beginnings`, `grant_for_mission`,
  `apply_template`; `doors.hidden_door_ids`, `doors.forcing_refused`
- **Integrates with:** character_creation (approval), missions (terminal seam), locations
  (tenancy, home), areas (room and exit creation), combat (strikes at a door)
- **Also:** `knock`, the Visitor's Entry (`visit`), `homes_of` (`sheet/homes`) and the mission
  node location "Character's Home" (see the details page).
- **Source:** `src/world/apartments/`
- **Details:** [apartments.md](apartments.md)

### Instances
Temporary instanced rooms spawned on demand for missions, GM events, and tutorials.

- **Models:** `InstancedRoom` (+ `entrance_exit` FK to `ExitProfile`, the temporary one-way doorway, #696 gap 7)
- **Enums:** `InstanceStatus` (Active, Completed)
- **Key Functions:** `spawn_instanced_room(anchor_room=, area=)` (area: explicit override, else the anchor's; an anchor mints a one-way entrance gated by the `instance_entrance` behavior package to the run's people and hidden from everyone else by the room-state serializer), `complete_instanced_room()` (also deletes the entrance)
- **Pattern:** Lifecycle record attached to regular Room via OneToOneField; rooms with scene history are preserved
- **Integrates with:** character_sheets (owner FK), scenes (preservation check), evennia_extensions (ObjectDisplayData for description), areas (`create_exit`, area inheritance), behaviors (`instance_entrance_package`), missions (`MissionOption.instance_area`; resolution anchors the spawn and inherits a fulfilled `OrgTask`'s target-domain Area)
- **Source:** `src/world/instances/`
- **Details:** [instances.md](instances.md)
### Realms
Game world realms (Arx, Luxen, etc.) for geographical/political organization, and the
public realm pages (#3725): the Realms hub and each realm's page (testament, societies,
houses and organizations, the two boards, the roster).

- **Models:** `Realm`, `RealmTestamentSection`
- **API:** `/api/realms/` (hub), `/api/realms/<slug>/` (+ `organizations/`, `notables/`); `realm_by_slug`
- **Integrates with:** societies (Society.realm FK; shop-window and realm boards), character_creation (StartingArea; `realm_slug`), roster (`?realm=` filter), character_sheets (Profile.origin_realm)
- **Source:** `src/world/realms/`
- **Details:** [realms.md](realms.md)
### Weather (Climate baseline + transient weather — #1522)
Mechanical regional climate + transient weather feeding the #1514 comfort substrate.

- **Models:** `Climate` (signed `temperature`/`moisture` baseline + `codex_subject` lore FK), `WeatherType` (name natural key; `is_automated`, `selection_weight`, `min`/`max_temperature` climate band), `WeatherTypeExposure` (`(type, stat_key) -> value`, mirrors `StyleAffinity`), `WeatherEmit` (season `in_*` + phase `at_*` gated flavour lines), `RegionWeatherState` (current weather per region Area), `FeastDay` (recurring `ic_month`/`ic_day` → special `WeatherType`)
- **Designation:** `Area.climate` FK (mirrors `Area.realm`); `RegionWeatherState.area` OneToOne
- **Climate services:** `get_effective_climate(area)` (most-specific-wins walk-up), `current_temperature_shift()` (per-month curve off the IC `game_clock`), `climate_exposure_base(climate, stat_key, *, temperature_shift=0)` (signed weights → floored COLD/HEAT/WET/DRY; WIND never climate-driven)
- **Weather services:** `get_effective_weather(area)` (resolver), `eligible_weather_types(area)` (climate-temp-band filter), `roll_region_weather(area, *, weather_type=None)` (weighted-random eligible type → state + decaying source-tagged `weather:<area_pk>` exposure modifiers), `apply_weather_exposure`/`clear_region_weather`, `select_weather_emit(area, *, season=None, phase=None)` (season/phase-gated, weighted), `current_conditions(room) -> ConditionsSummary` (IC time + phase + season + weather + emit)
- **Live loop + surface:** `world.weather.tasks.roll_and_echo_weather` cron (registered in `game_clock` at 2h real ≈ 6 IC h — rerolls each climate region + echoes one emit to online occupants as a `NarrativeCategory.WEATHER` message); telnet `time`/`weather` command (`commands/weather.py` `CmdTime`, with `weather squelch`/`unsquelch`); `GET /api/weather/conditions/?room_id=` (`WeatherViewSet` → `Conditions` schema) + the React `WeatherWidget` (`frontend/src/weather/`) in the `GameTopBar`
- **Squelch:** `narrative.UserCategoryMute` (account, category) + `narrative.services.set_category_mute`/`is_category_muted` — suppresses a category's live push (e.g. WEATHER) while keeping it readable; gated in `send_narrative_message`
- **Comfort integration:** climate folds into `world.locations.services.felt_exposure` before the 0-floor (a cooling fixture fights a desert's heat); weather writes the same cascade modifiers; `effective_value` stays climate-free
- **Constants:** `MONTH_TEMPERATURE_SHIFT` (12-value seasonal curve), `WEATHER_FADE_DAYS`, `WEATHER_SOURCE_PREFIX` — PLACEHOLDER magnitudes
- **Integrates with:** locations (exposure axes + comfort cascade), areas (`Area.climate`, `RegionWeatherState.area`), game_clock (IC season/phase/month), codex (lore), battles (read-only `get_effective_weather(area)` via `Battle.region` to seed ambient weather; `Battle.weather_override`/`BattlePlace.weather_override` are battle-owned casts, not writes into `world.weather`, #1715 — see the "Battles" section)
- **Feast days:** `special_weather_for_today()` — on an `ic_month`/`ic_day` match the tick forces the feast's special `WeatherType` (Eclipse / Moon Madness) world-wide, overriding the climate-gated roll (the GM-lever automation)
- **Not yet wired:** re-seed-as-upsert for edited emits (loaddata duplicates keyless emit rows). Madness *mechanical* effects on characters are out of scope (Tehom)
- **Source:** `src/world/weather/` — see `world/weather/CLAUDE.md`
### Societies
Social structures, organizations, reputation, and legend tracking.

- **Models:** `Society`, `OrganizationType`, `Organization` (`admits_player_characters` #4852 — a player may join from creation; the organizations of a realm with it are `character_creation.offers.organization_choices`), `DistinctionPrestigeGrant` and `DistinctionOrganizationGrant` (#4852, slice 6 of #4813 — a card's starting prestige, paid once at finalize by `renown.apply_starting_prestige` through `award_deed_prestige`, and the membership a card opens, seated through `join_organization`; see [societies.md](societies.md)), `DistinctionOrganizationTie` (#4856 — a card's tie at Final Touches: a membership at the entry rank or renown at `types.FAVORED_FLOOR` with one of the realm's admitting organizations of its `org_type`), `OrganizationRank` (`can_resolve_appeals` #3293 — leader gate for appeal resolution; `can_declare_standing` #3290 — leader gate for standing declarations, alongside `can_invite`/`can_kick`/`can_manage_ranks`/`can_lead_rituals`), `OrganizationMembership` (`favor` + `favor_note`, #4106, ADR-0327: the organization's verdict on a standing member, in favour / in disgrace / exiled, distinct from `exiled_at` which removes them), `OrganizationMembershipOffer`, `OrganizationOffice` (#2239 — named portfolio: `slug`/`title`/`holder`/`feeds_check`), `OrganizationObligation` (#2428 — personal Golden Hare debt: `debtor` CharacterSheet → `creditor` Organization, `origin`/`state` TextChoices, never deleted; distinct from `currency.OrgObligation`'s org-to-org tithe/tax), `OrgAppeal` / `OrgAppealSignon` (#3293 — appeals to organizations: free-text IC ask, OPEN → GRANTED/DECLINED/WITHDRAWN, partial-unique one OPEN appeal per (org, petitioner); see ADR-0231 for the Appeal/Petition vocabulary split), `SocietyReputation`, `OrganizationReputation`, `OrganizationReputationEvent` (#4448 - one recorded change to an organization's reputation of a persona: `reputation` FK, `cause` (`OrganizationReputationCause`), applied `amount`, `value_before`/`value_after` (staff only), `tier_before`/`tier_after`, nullable citation FKs `legend_entry`/`mission_deed`/`secret`/`stake_resolution`/`standing_declaration`/`source_event`; `clean()` enforces the citation per cause), `OrganizationReputationReasonLine` (#4448 - staff-authored player reason text, one row per cause, `{tier}`/`{title}`/`{organization}`/`{other_tier}` tokens), `NamedOrganization` (#4473 - an organization a `MissionRenownAward` or LEGEND_AWARD `ConsequenceEffect` names as HARMED/HELPED; one owner, `only_if_exposed` on harmed rows, `base_amount` on consequence rows), `DeedOrganization` (#4473 - which organizations a `LegendEntry` or `MissionDeedRecord` named), `OrganizationRelation` (#4473 - staff-authored RIVAL/ALLY follow of another organization's reputation changes, `share_percent` 1 to 50), `StandingDeclaration` (#3290 — leader favor/disfavor audit row: `organization`/`target_persona`/`declared_by_persona` FKs, `direction` (`StandingDirection` FAVOR/DISFAVOR), `delta_applied`, `citation`, `game_week` FK (rate-limit key), `created_at`; unique per (organization, target_persona, game_week)), `LegendEntry`, `LegendSpread`, `LegendHonor` (#3466 — paid testimony that
  raises a deed's `base_value`), `LegendLevelCalibration` (#3466 — per-level honor Hare
  cost/value-added/title-threshold dials)
- **`Vacancy` model (#3648, ADR-0273):** an opening on a staff-minted family's org
  (`organization`, `name`, `description`, `importance`/`presumed_importance`,
  `cg_point_cost`/`cost_per_influence` priced via `cost_for(influence)`, `rank`,
  `kin_pool`/`kin_node` (at most one; sets `basis` to `kin`, else `retainer`),
  `holder_kinsperson` (#3983 — the NPC filling a retainer opening; distinct from
  `kin_node`, which marks a *kin* vacancy on the family's claim path — a Household
  member is a retainer with a holder, never a kin vacancy),
  `count_remaining` (blank = standing, always open), `allowed_upbringings`,
  `is_active`). `NaturalKeyMixin` + `CreditedContent` (visible
  in the Authoring Workbench) but not in `CONTENT_MODELS`: it belongs to one
  installation's family, not the corpus. `OrganizationMembership.vacancy` FK records
  which Vacancy a membership was taken through. `houses.almanach.add_household_member`
  (#3983) is the service seam that mints/updates a FILLED retainer Vacancy for a house's
  household, and `open_household_position` the one that posts an EMPTY one; both refuse when the
  house has no `family` on record. Vacancy is unique on `(organization, name)`, so each row is
  KEYED by its holder (`Ward: <name>`) or by the job (`Master-at-arms`), never by the relation;
  `household_position_label` turns that key back into the label the household read shows.
- **`vacancy_services.py` (#3648):** `reachable_vacancies(draft, *, require_open=True)`,
  open (unless `require_open=False`, used by CG draft validation re-checking an
  already-selected Vacancy), realm-matched, Upbringing-gated CG offer;
  `take_vacancy(vacancy_id)`, locks and claims one opening inside the caller's
  `transaction.atomic()`, raising `VacancyExhaustedError` if closed. Consumed by
  `character_creation.services._bind_vacancy` at finalize.
- **Office services** (`office_services.py`, #2239): `appoint_office` / `vacate_office` / `office_holder` / `holds_office`
- **Obligation services** (`obligation_services.py`, #2428): `settle_obligation(obligation, token)` (redeems the Hare via `currency.redeem_favor_token`, flips `OWED` → `SETTLED`, stamps `settled_at`/`settled_by_token`; raises `ObligationNotOwedError` if not `OWED`) / `has_open_obligation(sheet, org)` (read-only gate for training/entrance flows)
- **Reputation reasons** (`reputation_reasons.py`, #4448): `reason_lines_by_reputation(reputation_ids)` (newest three lines each, one query), `reason_line(event, copy)`, `copy_by_cause()`; `notifications.notify_reputation_tier_change(event)` sends the RENOWN message on a tier change. `renown.bump_organization_reputation(persona, organization, delta, *, cause, <citation>, scale_gain=True)` is the one writer and records an `OrganizationReputationEvent` in the same transaction; after a change from play it ripples each `OrganizationRelation` follower's share as `RELATED_ORGANIZATION` (one step; #4473). **Named organizations** (`named_organizations.py`, #4473): `mission_reactions(award)` / `consequence_reactions(effect, tier_multiplier)` build `NamedReaction`s, `reaction_total(reaction, archetypes)` sizes one (principle adjustment capped at half the base, never across zero), `react_to_named_organizations(...)` applies them for an open act or holds the harmed ones as victims on a secret for a covert, contained or private act; `renown.fire_renown_award(named_reactions=, mission_deed=)` and `services.create_legend_event(named_reactions=)` are the two callers' seams; `RenownMagnitudeAward.named_organization_award` sizes a mission reaction.
- **Standing declarations** (`standing_services.py`, #3290): `declare_standing(*, organization, target_persona, declared_by_persona, direction, citation)` rank-gates on `can_declare_standing`, gates DISFAVOR through the #2170 antagonism-consent seam (the All Antagonism `SocialConsentCategory`, `ANTAGONISM_CATEGORY_KEY`, the same one `world.secrets.services.accusation_permitted` consults for frame-job denounce, #5412), rate-limits to one declaration per (organization, target_persona) per IC `GameWeek`, applies the PLACEHOLDER `STANDING_DECLARATION_FAVOR_DELTA`/`STANDING_DECLARATION_DISFAVOR_DELTA` (`constants.py`) via the existing `bump_organization_reputation` (never a parallel writer), and mints the `StandingDeclaration` audit row. Typed errors: `NotAuthorizedToDeclareStandingError`, `InvalidStandingTargetError`, `StandingConsentBlockedError`, `StandingRateLimitedError`.
- **Appeal services** (`appeal_services.py`, #3293): `lodge_appeal` / `signon_appeal` / `resolve_appeal` (rank `can_resolve_appeals` or staff) / `withdraw_appeal` (petitioner-only) / `can_resolve_org_appeals(persona, organization)`, `asks_hidden_from_members(asks, memberships)` (#5846: the open appeals and applications to join that a block or mute keeps out of a reader's list; `appeals_hidden_from_members` asks it for appeals)
- **Enums:** `ReputationTier`, `OrganizationMembershipOffer.Kind`, `OrganizationMembershipOffer.Status`, `StandingDirection` (#3290 — FAVOR/DISFAVOR), `OrgAppealState` (OPEN/GRANTED/DECLINED/WITHDRAWN)
- **Key Services:** `ensure_default_rank_ladder`, `join_organization`, `leave_organization`, `invite_to_organization`, `apply_to_organization`, `accept_invitation`, `decline_invitation`, `accept_application`, `decline_application`, `promote_member`, `demote_member`, `expel_member`
- **Action Keys:** `org_invite`, `org_apply`, `org_join`, `org_leave`, `org_promote`, `org_demote`, `org_expel`, `declare_standing` (#3290 — direction kwarg picks FAVOR/DISFAVOR, shared by both telnet subverbs and the web dialog), `org_appeal_lodge`, `org_appeal_signon`, `org_appeal_resolve`, `org_appeal_withdraw` (#3293)
- **Telnet:** `org <subverb>` command (`favor`/`disfavor <person> in <org>=<citation>` added #3290); `appeal <org>=<title>/<body>` / `appeal list <org>` / `appeal signon <id>[=<note>]` / `appeal resolve <id>=grant|decline/<answer>` / `appeal withdraw <id>` (`CmdAppeal`, #3293); `accept org` / `decline org` offer responses
- **DRF:** `OrganizationViewSet` (`?name=` iexact filter), `OrganizationMembershipViewSet`, `OrganizationRankViewSet`, `OrganizationMembershipOfferViewSet` (+ `respond` detail action, #3412 — `POST /offers/{id}/respond/` accept/decline via the existing `membership_services` functions, no staff bypass, matching telnet's `accept org`/`decline org`), `OrganizationReputationViewSet`, `OrgAppealViewSet` (list/retrieve + `signon`/`resolve`/`withdraw` actions, member-gated: members + own appeals), `StandingDeclarationViewSet` (#3290 — public read, unlike the self-scoped reputation viewset; writes go through `declare_standing_action`, never a POST here), `DeedViewSet` (#3466 — public read of active `LegendEntry` rows + `honor` detail action, `POST /deeds/{id}/honor/`), `LegendEventViewSet` (#3466 — public read of `LegendEvent` rows + `establish` detail action, `POST /events/{id}/establish/`; both honor actions dispatch through `PerformRitualAction` against the seeded "Rite of Honors" ritual, never `honor_deed` directly) at `/api/societies/organizations/`, `/api/societies/memberships/`, `/api/societies/ranks/`, `/api/societies/offers/`, `/api/societies/reputations/` (self-scoped org standing, #1446), `/api/societies/standing-declarations/`, `/api/societies/appeals/`, `/api/societies/deeds/`, and `/api/societies/events/`
- **Principle Axes:** mercy, method, status, change, allegiance, power (-5 to +5)
- **Battle Legend (#3467):** `apply_battle_legend_awards` delegates to
  `world.battles.legend_settlement`. A battle prices from the beat it was fought over
  (`activate_stakes_for_battle` locks that contract), so the flat 25/12/15 constants are
  retired. ADR-0080 is preserved: a war's *stakes* stay un-scaled by who turned up,
  while each individual's *Legend* prices on their own `personal_risk` — different
  questions. A battle with no staked beat has no target level, hence no station, hence
  no advancement Legend. ADR-0122's curation survives (RESCUE/ROUT/BREACH, per-kind
  titles) and its standout stacking is preserved battle-side.
- **Mission Legend (#3468):** both mission Legend paths price through
  `world.missions.services.legend_pricing`. A mission is its own settled context —
  its template's `risk_tier` is the declaration and the bottom of its level range
  (`mission_level`, #5405) is the threat level, so no `StakeContractActivation` is consulted (which is what makes the
  deferred POST_CRON payout tractable, since the contract has long closed by cron
  time). `_grant_legend_points` is unsealed: a queued `LEGEND_POINTS` row now mints a
  priced solo deed stamped at station, and a row that prices to **zero** still flips
  `applied` — "correctly priced to nothing" is a settled outcome, not a fault.
- **Legend settlement (#3463, ADR-0249):** Legend is **settled at the end of a story
  unit**, never minted at the act. `world.societies.legend_settlement.settle_legend_for`
  is the single seam (#4599, ADR-4599: per participant danger x worth x stage x fight
  size, every percent a `LegendSize` row, authored amounts are ceilings; the peril floor
  and `LegendSettlementConfig.risk_floor` are gone; adapters
  `world.combat.legend_settlement` and `world.missions.services.legend_pricing` join the
  stories and battles ones): personal danger (risk priced against each earner's OWN
  level via `SettlementParticipant.personal_risk`), held-objective share, station stamp (`LegendEntry.earned_at_level` =
  `min(earner level, threat level)`), and a standout pass that pays brilliance even on
  a lost unit (ADR-0122 generalized past `Battle`). New models: `LegendContribution`
  (the ledger, written at the `perform_check` chokepoint; `success_level` is
  SERVER-ONLY), `RenownMagnitudeAward` and `LegendSettlementConfig` (authored tuning,
  with the Python constants demoted to fallbacks). `societies` stays the reusable
  primitive — consumers adapt into the seam (ADR-0010);
  `world.stories.services.legend_settlement` is the stakes-contract adapter and
  `world.scenes.beat_selectors` shares the scene→running-beat precedence chain with
  the #3433 risk badge. Station is stamped but NOT folded into `base_value`, and
  `station_multiplier()` is applied on read by `LegendRequirement`, so retuning never
  requires recomputing history and `CharacterLegendSummary` stays the tale-worth total.
- **Rite of Honors (#3466, ADR-0252, ADR-0253):** `world.societies.honors.honor_deed` —
  spend Golden Hares + write a public journal to raise a witnessed deed's `base_value`, or
  establish a fresh solo deed for an act settlement never credited. Capped at
  double `LegendEntry.original_base_value` (**ADR-4599**, superseding ADR-0252), and it
  refuses any character one account plays. Establishing refuses when the honoree already has an
  active deed anchored to that event (one deed per act, not one per honorer); a struck
  (`is_active=False`) deed proves nothing, counts toward no station max, and blocks nothing.
  Unrestricted by life-state (honoring the dead is by design). New models: `LegendHonor`
  (the paid testimony — deed/honorer/journal/Hares spent/value added/`established_deed`;
  story-significant, never hard-deleted, struck via the deed's own `is_active`),
  `LegendLevelCalibration` (per-level Hare cost/value-added/title-threshold dials; authored,
  deliberately-unguarded lookups). Dispatched by the seeded "Rite of Honors" `magic.Ritual`
  row (`SERVICE` kind, `hedge_accessible=False` — a Gifted rite) via both telnet
  (`commands.ritual.CmdRitual`, free-text grammar special-cased for this one ritual) and web
  (`DeedViewSet.honor` / `LegendEventViewSet.establish`, both converging on
  `PerformRitualAction`, never calling `honor_deed` directly). **Titles retarget to Persona
  in the same PR (ADR-0253):** see the Achievements section's `PersonaTitle` entry — a deed
  earned behind a mask titles the mask and can never surface on the character sheet.
- **Legend deed from crossing:** `LegendEntry.audere_majora_crossing` — reverse OneToOne to `AudereMajoraCrossing` (magic app); set when `cross_threshold` mints a deed via `fire_renown_award` + `_mint_crossing_deed`.
- **Scandal reach fork (#1464, ADR-0082):** `world/societies/scandal.py` —
  `route_deed_reach` runs at scene-deed birth (`create_solo_deed` /
  `create_legend_event`, both now taking `archetypes=`): scandal = archetype
  dot ≤ `SCANDAL_THRESHOLD` per society (`scandalous_societies`); private or
  successfully-contained scandalous acts mint an act-anchored contained
  `Secret` (blackmail material); public news/leaks set `societies_aware`,
  fire `apply_archetype_society_reputation`, and scale `spread_multiplier`
  by the involved personas' fame (`FAME_SPREAD_FACTORS`). Containment (#1824):
  a declared `WitnessApproach` (`WITNESS_APPROACHES` registry — intimidation /
  seduction / manipulation→Con-or-Deceive / bribery / household;
  `witness_approaches_for(character, household=)` is the one eligibility
  predicate; a declared bribery attempt tags the deed with the `bribery`
  CrimeKind), else the legacy auto-pick (Household Command for own-household
  witnesses, Con/Intimidation by stat). Both rolls are Normal at the level of the roller's
  scene, harder for each witness (#5405). Act-time Stealth is wired:
  `concealed=True` on the deed services rolls `reduce_witnesses_by_stealth`
  (weakest link on group events; full success sheds all outsiders AND
  auto-contains via `fully_concealed`); a Stealth mission `ChallengeApproach`
  declares it (`ResolutionContext.chosen_approach` → `_legend_award`).
  Untagged deeds skip the fork.
- **`Organization`/`Society` as `NpcRegard` target (#1717):** either can now be the *target* (not
  holder) of a notable NPC's external opinion — see the Regard bullet in the NPC Services
  section above.
- **Integrates with:** realms (Society.realm FK), character_sheets (Persona for identity; `OrganizationObligation.debtor` FK, #2428), currency (`OrganizationObligation.settled_by_token` → `FavorTokenDetails`, string FK + `obligation_services.py` deferred-imports `redeem_favor_token`; FK direction societies→currency, ADR-0010 — currency never imports societies for this), magic (Audere Majora crossing deed via `AudereMajoraCrossing.legend_entry`), secrets (contained-scandal minting + exposure, #1464), justice (leaked crimes mint heat via the knowledge seam, #1765), actions (shared `action.run()` / `dispatch_player_action()` seam), battles (consumer — `world.battles.legend_wiring` calls `create_legend_event`/`create_solo_deed` from a battle-conclusion hook, win-gated Legend, #2184; FK direction battles→societies, ADR-0010 — this app never imports `world.battles`)
- **Source:** `src/world/societies/`
- **Details:** [societies.md](societies.md)

### Houses (#1884)
Noble/merchant/crime houses as first-class play — a house IS an `Organization`
(`family` FK → `roster.Family`) on the kinship graph (#2062, ADR-0098).

- **Nobility is macro, the grid keeps developments (#5069, ADR-5069-A; slice 1 #5071):** a `Domain` exists only at BARONY and COUNTY (a barony is one pip, a county its baronies plus a rural-pool hinterland; a duchy and above are organization with no ground, their numbers sums on read, their prose on `Area.description`); `almanach.house_holding_area` answers who holds any rung; population is a read-time formula (`demography.population_now`, base + `population_rebased_at` toward `population_capacity`), capacity is terrain (`DomainTerrainCount` cached at every carve, times the authored `TerrainCalibration`, times `DominionConfig.barony_capacity_factor` on a barony); a Domain's TERRITORY gross is people times `DominionConfig.coppers_per_head` (ADR-0319 amended; a Turf still pays by rooms). Sited `DomainHolding`s (ADR-0320/0321/0322) are the grid layer and stay. **Dormancy (slice 3, #5078):** `Organization.dormant_since` marks a house (an organization with a family and income) nobody plays, stamped by one statement at the head of `run_weekly_economy` and cleared by a member's login or roster approval; the income, materials, interest and obligation phases skip it, the land keeps running by formula, every phase logs rows and wall time. **Regional events (slice 4, #5080):** `RegionalEventKind` (authored: capacity cut, prosperity and unrest deltas, the crisis an awake house gets) and `RegionalEvent` (one open row over an Area); `regional_events.open_regional_event` rebases the land beneath and opens one `DomainCrisis` (`CrisisOrigin.REGIONAL`) per awake house, `populations_now` reads the cut while the row is open, `close_regional_event` rebases again and the land recovers by formula; two `almanach_*` actions, two staff list endpoints, the title page's Events row and the Atlas's strike tint. Details: [houses.md](houses.md) Models and "House state / published lifecycle".
- **Models** (`world/societies/houses/`): `NobiliaryParticle`, `HouseRecognitionRule`, `FealtyEdge`, `SuccessionLaw`, `Title`, `LandShape`, `Domain`, `DominionConfig`, `TerrainCalibration`, `DomainTerrainCount`, `RegionalEventKind`, `RegionalEvent`, `DomainGarrisonPost`, `HoldingKind`, `DomainHolding`, `DomainImprovementDetails`, `DomainCrisis`, `CrisisIntel`, `MarriagePact`, `PactCommitment`; plus `Organization.family` / `Organization.default_succession_law` / `Organization.house_state` / `Organization.published_at`
- **Charter options point at real things (#4205, ADR-4205; "aspects" until #4532):** `HouseCharterOption.being`
  (PROTECT, nullable) says an authored answer IS a god or a totem; `codex_entry` stays the
  lore target; `target_entry_id` is the one entry a pick opens. **The patron (#5110,
  ADR-5110):** `HouseCharterQuestion.sets_patron` marks the one question per charter whose
  answer is the house's patron, and `patron_tradition` names its worship; the choices are
  derived (`creator.patron_choices`: active gods of that tradition with a public Codex
  page), the pick travels as `patron_being_id`, and `creator._stamp_facets` writes
  `Organization.patron` when the house is defined. Every house read goes through
  `almanach_reads.facet_payload` / `patron_payload`; the deity's Codex companion lists
  its sworn houses. Member effects (quiddity, totem bonuses) are a later issue.
- **Developments (#4060 slice 2, ADR-0320):** a `DomainHolding` is the physical
  income-generating thing a family possesses: `HoldingKind.site_kind`
  (ABSTRACT/LAND/BUILDING), `units_required`, `requires_field` (a farm);
  `DomainHolding.room_profile`/`building`/`field`, `level`, `standing`. `add_holding`
  validates the site before writing (a farm on a FIELD feature under the domain, LAND
  on an outdoor room with free land units, BUILDING on a Building, no units);
  `site_holding` places one created `unsited=True` (house-claim templates, seeds);
  unsited yields nothing; accrual × `level × standing / 50`; sited LAND units come out
  of the domain's TERRITORY base yield. One farm: "Farmland PLACEHOLDER" is a farm
  (`requires_field`, data migration 0164), agriculture's FIELD is its food half.
  **Slice 4 (ADR-0322):** `DomainHolding.owner_org` (a family's business on another's
  land; blank = the domain's owner), `add_holding(owner_org=, standing=)`;
  `build_family_org(home_domain=, standing=)` gives a CG-named family its template's
  businesses on the home city's domain at the standing the Upbringing answer set
  (`OriginTemplateSlotChoice.family_standing`, `questionnaire.picked_family_standing`);
  `standings_for_families` feeds `FamilySerializer.standing` for the CG family list.
- **Backgrounds, the beats of a life (#4124, grids and strikes #4395, ADR-4395-A):**
  `LifeBeat` (content; `life_stage`, `selection` one-of / any-that-apply, prompt,
  `picks_scale_with_age`, `offered_to`: `BeatAudience` every-but-listed / only-listed, #4978), `LifeBeatExclusion` (beat x Beginning, the beat's list, read as `offered_to` says), `Beginnings.beat_mode` (`POOL` only since #4830), `Beginnings.struck_stages_text` and `draft_data["recent_history"]` -> the background's lead-in paragraph (#4830),
  (pool / one kept) and `Beginnings.strikes_childhood`/`strikes_youth`/
  `strikes_adulthood` (`struck_stages()`: a struck stage leaves the pool), `Beginnings
  .frame`/`station` (read at the pick), `DistinctionOffer.beat` as the
  `OfferChapter.BACKGROUNDS` opener (every answer a priced `CHOICE`; a beat grants
  nothing free; open while the beat is pooled and not unknown, `open_beat_ids`),
  `CharacterOriginSlot.beat` + `unknown` (a row names a slot or a beat; the stage row and
  `draft_data["stage_descriptions"]` of #4872 were removed by #5178), the Background
  (#5178, ADR-5178: one free text, `draft_data["background"]`, `BACKGROUND_KEY`,
  `BACKGROUND_MAX_LENGTH`, written at Final Touches and copied to `Profile.background` word
  for word; `RETIRED_BACKGROUND_KEYS` are refused), the life page's marks
  on a beat (#4872: `secret_offer_ids`, `cover_offer_id`, `figures` under
  `draft_data["beats"]`, `offers.beat_marks -> BeatMarks`; a secret pick is minted a Secret
  and its cover a `CharacterDistinction.is_cover` row at finalize, `_write_cover_stories`;
  a figure's name lands in the pick's notes on a `Distinction.asks_figure_name` card),
  `DistinctionOffer.group` (the heading a beat's answer sits under), `VisibleOffer.effects`
  + `OffersResponse.terms` (`offers.effect_terms`, `offers.terms_for`: the magnitudes and
  the definitions from `Trait`/`Aspect`/`ModifierTarget.description`),
  `draft_data["beats"]`, `GET drafts/<id>/beats/` (`offers.beats_for`,
  `BeatPoolEntry` with `allowance` and `allowance_is_points`: `beat_allowance`,
  `age_pick_allowance` (#4829: career points, 19 / every 5 years / cap 59,
  `AGE_PICKS_FROM_AGE`/`AGE_PICKS_YEARS_PER_PICK`/`AGE_PICKS_CAP_AGE`),
  `youngest_age_for_points` and `age_scaled_points_spent` behind the serializer's age
  floor; #5202: `draft_max_age` (the age a beat reads), `career_minimum_age`,
  `career_points_spent`, `career_points_unspent` and `raise_age_to_career_minimum`),
  `beat_pick_conflicts(offers, age=, ranks=) -> list[BeatConflict]` in the
  distinctions sync (ranks summed on a career-point beat), the named parents' fates
  (`ParentFate`; kin rows retired, ADR-5102-A),
  `_finalize_beats`, the prose composed from answers and beats for the Durance testament
  (`assemble_origin_prose`; no longer written into `Profile.background`, #5178), the
  sheet's private block (`_build_beats`, `BeatEntry`),
  `Secret.resolves_beat`, `CharacterSheet.maturation_floor` (milestones at or below the
  creation age never bank), `Species.cg_point_cost`. Admin: `LifeBeatAdmin` with its
  answers and exclusions inline; the Distinction Builder's offer row takes a beat.
- **Levies (#4060 slice 3, ADR-0321):** `Levy` (rung: area or outdoor room; `kind` TAX
  taken by the Domain owner / PROTECTION taken by the Turf holder; `rate_pct`; own `LEVY`
  stream on the current controller). `societies.levies`: `set_levy`, `levies_over`,
  `apply_levies` (off a holding stream's gross at accrual, never either/or, never the
  payer's own rung, capped at the gross), `ensure_levy_streams` (weekly). Protection
  streams follow a turf flip; tax streams never do.
- **The crime ladder (#4061, ADR-0323):** `CrimeTier` derived from `Turf` (crew / gang /
  family; the Empire is the crown); `CrimeVoteWeight` (seeded per tier and rung);
  `CrownBid` (a real month, one OPEN per city), `CrownVote` (one per sheet, weight of the
  highest seat held, persona recorded), `Crown` (one sitting per city, `term_ends_at`,
  `deposed_at`). `societies.crown`: `crime_tier`, `criminal_wards`, `may_call_vote` (majority
  own plus vassals), `call_crown_vote`, `vote_weight`, `cast_crown_vote`, `close_crown_bids`
  (daily cron), `recognize_crown` (deposes, holds the city turf, swears liege-less families
  at `CROWN_TITHE_PCT`). Surfaces: actions `call_crown_vote` / `cast_crown_vote`, telnet
  `crown`, `GET /api/societies/crown/<city_id>/` (`CrownView`; tally hidden while open).
  **Crew slots (slice 3):** `CrewSlot` (a gang's authored corner: outdoor rooms, open until
  claimed); `HouseTemplate.founds_a_crew`; `crew_slots.open_crew_slots(realm=)` /
  `claim_crew_slot` (Turf on the rooms, fealty to the gang); the CG name path requires
  `draft_data["crew_slot_id"]` for a crew template and claims it at finalize.
- **Enums:** `TitleTier`, `RecognitionRuleKind`, `SuccessionDerivation`, `SuccessionOrdering`, `PactCommitmentKind`, `PactDissolutionReason`, `DomainCrisisSeverity`
- **Family Kind (#3617):** `NobiliaryParticle.kind` / `HouseTemplate.kind` are FKs to
  `roster.FamilyKind` (replaces the retired `family_type` code list). Authoring recipes
  for family standing, subordination, patronage, and culture-specific facts through this
  layer: [family-authoring-recipes.md](family-authoring-recipes.md) (recipes 4-7 and 9
  use the houses layer); design record: ADR-0268, ADR-0269.
- **Key Services:** `full_display_name` (degree-aware particle naming, #3261) / `resolve_particle` (+ `particles_for_families`, the batched form the families list uses, #3654) / `sync_name_aliases` (derived-name telnet aliases), `recognize_birth` / `acknowledge_into_family`, `derive_succession_candidates` / `pass_title` / `register_gifted_power_rater`, `swear_fealty` / `release_fealty` (ends one oath and its tithe together, #4064) / `vassals_of` / `liege_chain_of`, `sign_marriage_pact` / `dissolve_pact` / `handle_death_for_pacts` / `breach_commitment`, `create_domain` / `add_holding`, `start_domain_improvement` (+ `DOMAIN_IMPROVEMENT` `ProjectKind` handler), `is_org_leader` / `can_administer_domain` (#2239 — the in-play domain-management gate: leader OR `domain-steward` office), the house ORG channel via `world.channels.services.provision_org_channel` (#3299; `sync_house_channel` retired); `house_feed_for` lives in `world/tidings/services.py`. **In-play surface (#2239):** the CG/seed-only `add_holding`/`start_domain_improvement` are now reachable via `actions/definitions/domains.py` (`add_domain_holding` / `start_domain_improvement` / `appoint_domain_office` / `vacate_domain_office`) + telnet `CmdDomain` (`domain <subverb>`). **Garrison (#696 gap 5):** `effective_defenses(domain)` = `Domain.defenses` + `garrison_term(domain)` (a seam returning 0 until TehomCD's military side wires a real garrison bonus off `DomainGarrisonPost` units); `assign_garrison`/`relieve_garrison` (gated on `can_administer_domain`, unit's `owner_org` must match) are reachable via `AssignGarrisonAction`/`RelieveGarrisonAction` (`actions/definitions/domains.py`, registry keys `assign_garrison`/`relieve_garrison`).
- **Proclamations & edicts (#2842, ADR-0178):** `StanceArchetype` (sibling of `PhilosophicalArchetype` — positions, not deed-judgments) + `Proclamation` (issuer, optional org voice, stance, display-only prose, stored roll) in societies; the oratory roll is made at the level of the speaker's scene plus `levels_above` (default 0, #5405); `issue_proclamation` applies the renown dot-product per society with asymmetric roll scaling (support earned on success only; provocation mitigated by success, amplified on botch) — `world/societies/proclamations.py`. `EdictKind` (inherent stance + payload: income %, weekly unrest, upkeep) + `DomainEdict` (one active per domain) in houses; `enact_edict` proclaims the stance and persists the payload, read by `accrue_income_stream`, the weekly `edict_weekly_tick` rollover processor, spy `domain_report`, and the PROCLAMATION feed kind. Seeds: `proclamations` cluster (9 stances + 6 edict kinds). API: `/api/societies/proclamations/` (+`proclaim`, #3412 slice 3 — now dispatches through `IssueProclamationAction.run()`, `actions/definitions/organizations.py`, instead of calling the `proclamations` service functions directly; the offscreen-act gate (ADR-0246) now refuses a captured/unconscious/dead issuer before the service layer's own leadership/domain-authority checks ever run).
- **Threat/opportunity loop (#2837, ADR-0177):** `DomainCrisisType` gains `valence` (threat/opportunity) + `audience` (domain/org/criminal-org); `DomainCrisis` gains a nullable `org` leg (exactly-one-of), `surfaces_at` (generated crises spawn covert for `COVERT_WINDOW_DAYS`; hidden even from their target until surfaced or swept), and `CrisisIntel` (org × crisis early knowledge, minted by spy sweeps). `crisis_generation_tick` (weekly rollover processor) ambient-spawns per domain and per eligible org (active income streams or covert org type); opportunities expire after `OPPORTUNITY_LIFETIME_DAYS`; org-target threats skim stream accrual (`org_crisis_income_factor` in `accrue_income_stream`); MISSION options now actually mint (`choose_crisis_option` → `staff_assign_mission`); `apply_crisis_boon` pays seizure (owner: prosperity; anyone else: treasury coppers). Catalog seeded by the `crisis_types` cluster (`world/seeds/crisis_types.py`). Spy counterplay: `reveal_schemes` / `crisis_severity_delta` / `exploit_crisis` route payouts + `TaskTargetKind.CRISIS` (see tasking).
- **Civ-stats drive gameplay (#2238):** `Domain.income_multiplier` (prosperity / `DOMAIN_PROSPERITY_BASELINE`) scales a holding's gross in `currency.accrue_income_stream` — prosperity now drives income, not just display. `unrest_crisis_chance` / `maybe_open_unrest_crisis` roll a `DomainCrisis` when unrest is high (called from the weekly `domain_consumption_tick`). Unrest also skims food collection (`agriculture._apply_unrest_skim`) and a well-fed week recovers prosperity/unrest toward equilibrium (`agriculture` recovery drift). Still deferred (own PR): unrest→justice-heat *suppression* + crackdown loop (unrest makes a domain heat-safe until a crackdown spikes heat)
- **DRF:** `OrganizationSerializer.house` block + `/api/societies/organizations/{id}/feed/`
- **Web:** `/orgs/:id` house section + House Tidings; **Telnet:** `sheet/house`
- **House creator (Phase D, CG-only):** `HouseTemplate` + `HouseClaim`; gates in `houses/creator.py` (`submit_house_claim`, `approve_house_claim`, `materialize_house_claim` at CG finalization, now built on the shared `build_family_org`); admin review; `/api/character-creation/house-titles/` + draft `house-claim` action
- **The charter catalog is lore-repo content (#2875):** `SuccessionLaw`, `HoldingKind`, `HouseTemplate` and `HouseFeature` all carry `NaturalKeyMixin` (`name`) + `CreditedContent` and sit in `CONTENT_MODELS`, the same shape #2868 already gave `HouseCharterQuestion`/`HouseCharterOption` below. `world/seeds/houses.py` looks all four up via `authored_or_sample()` (#2875 Task 2) rather than inventing them with `get_or_create()`; the Crown organization and its Society (plain seeder-owned config, not `CONTENT_MODELS`) moved to `world.seeds.config_prerequisites._house_charter_anchors`, run before the content load so a content-repo row can FK them by name (ADR-0171). `SuccessionLaw` also carries a `description` field now (the writer's field, how the law shapes inheritance), and all four models have a registered `ModelAdmin` so the Workbench change link and backlog queue reach them. Authoring guide (what a charter holds, the Workbench/admin authoring path per ADR-0238, the liege/society code prerequisites, and what founding copies): "Authoring a realm's charter" in [houses.md](houses.md).
- **`HouseTemplate` generalized past nobles (#3648, ADR-0273):** verbose name "Family
  Template". `liege`/`default_succession_law` are now nullable (only a title-path
  template needs them) and `org_type` (FK `OrganizationType`, required) and
  `served_house_choices` (M2M `Organization`, blank, installation-specific:
  `EXPORT_FIELD_EXCLUSIONS["societies.housetemplate"]`) are new. The Caretaker/crime
  family/crew cases in [family-authoring-recipes.md](family-authoring-recipes.md)
  use the same model as a noble charter.
- **Regional flavor (#2079):** `HouseCharterQuestion`/`HouseCharterOption` (required catalog-only choices per template, ADR-0101), `HouseFeature` (slug-anchored cultural facts), `HouseClaimFacet` picks → `OrganizationFacet`/`OrganizationFeature` facets at materialization; `Organization.words/colors/sigil_description` stylings (all org types); `Domain.description` lands writeup. **The aspect catalog is lore-repo content (#2868)** — both aspect models carry `NaturalKeyMixin` and sit in `CONTENT_MODELS`; `HouseCharterOption.codex_entry` binds an option to its lore write-up (Inferna's House Quiddities), surfaced to CG as `codex_entry_id`
- **House Stature (#3091, ADR-0209/0210):** perceived-vs-true deterrence for landed orgs. Models: `StatureBand` (authored percentile tiers; `threat_multiplier` scales ambient predation; headline templates), `HouseStature` (components renown/military/economic/allied, `crisis_penalty`, true/perceived totals, band + trend, `prestige_rank`, stored realm rank), `StatureShift` (why-it-moved ledger → tidings), `PrestigeRankBand` (rank-relative benefits → prosperity drift), `OrgPrestigeRank` (unlanded orgs). Services in `stature_services.py`: `recompute_stature` (renown channels: members, head's COURT covenant, kin via `Kinsperson.gifted_rating`, union partners — marriage both-ways full, consorts half/senior-only/landed-title-gated/capped, paramours zero), `converge_perceived`, `apply_death_shock` (vitals seam), `apply_pact_shift`, `crisis_stature_shift` (covert threats hit perceived only after surfacing), `apply_whisper`, `assign_bands`/`assign_realm_ranks`/`recompute_org_prestige_ranks`, `apply_prestige_prosperity_drift` (zero-open-threats gate; ~3x income ceiling via prosperity clamp), `weekly_stature_tick` (rollover processor before crisis generation), `gifted_power_rating` (first live `MOST_POWERFUL_GIFTED` rater), `award_marriage_tier_prestige`. Six-step `TitleTier` (empire/kingdom/duchy/march/county/barony). Surfaces: org API `house.stature` panel, `domain stature` telnet, `FeedItemKind.STATURE` tidings, spy `_stature_lines` + `whisper_stature_delta` payout. Seeds: cluster `stature` (bands, rank bands, consort/paramour `UnionKind` rows — Luxen's non-recognition = no row)
- **Predator ecology (#3093, ADR-0211):** named NPC antagonists in `world/predators/` (thin dedicated models, never Organizations): `PredatorKind` (authored vocabulary), `PredatorBand` (strength/loot/prey/home region + `MenaceStage` ladder: rumors → lawlessness → robbery → raids → terror, ~10 weekly crons rumor→raid, advancing only while unanswered), `MenaceEvent` (tidings source), `AfflictionSign` (the dread week before an outbreak). Services: `weekly_menace_tick` (spawn/stalk/pressure/escalate; prey = weakest-perceived landed org honoring consort regional peace), `strike_band`/`sabotage_band` (counterplay: burn, knockdown, dormancy, disband; wired into `resolve_crisis` for attributed raids), `weekly_affliction_tick` (SIGNS → deterrence-blind outbreak → capped one-hop spread; `DomainCrisisType.ignores_stature`/`affliction_spreads`, `DomainCrisis.aggressor_band`/`spread_count`, `CrisisOrigin.PREDATOR`/`AFFLICTION`). Espionage: `TaskTargetKind.PREDATOR` + `scout_predator`/`sabotage_predator` payouts. `FeedItemKind.MENACE` tidings. Grand displays: `apply_grand_display` (event PROVISION quality → bounded upward perceived-stature bluff, seamed at `complete_event`). **Defenses resist predation (#696 gap 5):** LAWLESSNESS's unrest tick and ROBBERY's skim percentage are each reduced by `houses.services.effective_defenses(domain) // PLACEHOLDER_DEFENSE_STEP`, floored at 0; `_ensure_raid_crisis` targets the prey's lowest-`effective_defenses` domain, not its lowest-prosperity one. Seeds: cluster `predators`. Details: [predators.md](predators.md)
- **Org pacts & marriage-in-play (#2999, ADR-0212):** `PactKind` lever catalog + `OrgPact` (propose/ratify by leadership; income tithe mints `OrgObligation`; BETRAYAL is a stamped world event with a permanent prestige cost, auto-flagged when offensive spy tasks hit a pact partner), `Betrothal`/`BetrothalTerm` (25% stature preview; breaking costs standing), `solemnize_wedding` via the WEDDING `CeremonyTypeKey` (union + marriage pact + tier prestige in one rite — first in-play `record_union` caller; **a betrothal is optional since #4232/ADR-4232**: a consented wedding with none records the marriage alone through `kinship.record_marriage`; #2358 adds officiant-driven dual consent at ceremony start and `initiate_divorce` — unilateral, `Union.ended_at` + `PactDissolutionReason.DIVORCE`, both spouses' prestige hit, initiator steeper). Stature's allied slot reads ratified OrgPacts at their authored share. **Match dossier**: `dossier_services.build_dossier` + `GET .../organizations/{id}/dossier/` + `/orgs/:id/dossier` — any authenticated player; covert crises enriched only via the viewer org's `CrisisIntel`. Telnet `CmdPact`. Seeds: cluster `pacts`. Union membership reads the m2m through table (idmapper corrupts `prefetch_related` grouping — `_union_membership`). A wedding under a face (#5403) keeps `Union.made_under_faces` + `UnionFace` rows and is read only by the couple, staff and whoever knows every face (`union_faces_known`)
- **Almanach de Catenys (#3983, ADR-0309–0313, ADR-0316):** staff feudal-ladder builder + house record.
  `world.societies.houses.almanach`: `plant_rung`/`batch_unclaimed`/`name_rung` (Title+Area+Domain
  seat chains down to a barony seat; new `AreaLevel` rungs BARONY(46)/COUNTY(53)/DUCHY(56)/
  EMPIRE(65) between CITY and CONTINENT, mapped via `TIER_TO_AREA_LEVEL`), `liege_for_title`/
  `assign_holder`/`rehome_vassals` (liege by containment, walked over plain `Area.parent` — no
  matview dependency, so it works on the SQLite test tier too), `set_house_state`/`publish_house`/
  `unpublish_house` (`Organization.house_state`/`published_at`), `describe_demesne` (`Domain.hall`,
  `LandShape` tags), `plan_estate`, `add_household_member` (a filled `Vacancy` at the org's
  `Household` rank, titled after its holder, never `kin_node`/`kin_pool`),
  `open_household_position` (the counterpart: an OPEN post titled by the job, no `Kinsperson` at
  all), `record_public_belief` (`Kinsperson.believed_deceased`, independent of `is_deceased`, and
  read viewer-gated — a believed death reads as death to everyone but `OMNISCIENT`). Reads (`almanach_reads.py`): `ladder_for_realm`/
  `document_for_house`, one in-memory `Title`/`Area` graph pass. Ten REGISTRY actions
  (`actions/definitions/almanach.py`, `almanach_*` keys, staff-only), including
  `AlmanachEditKinAction` (create, or a present-only-field update that refuses a foreign-family
  `kinsperson_id` or a relation kwarg riding alongside one). API `/api/almanach/`
  (`almanach_views.py`/`almanach_urls.py`) + React console `frontend/src/almanach/` — permissioned
  per endpoint, not blanket staff-only: `AlmanachHouseViewSet` stays `IsAdminUser`, but
  `AlmanachRealmViewSet` (realms/`/charter/`/`/ladder/?for=founder`) and `LandShapeViewSet` are
  `IsAuthenticated` (Plan B Task 3 opened the definer-facing reads). `LandShape`: authored
  land-shape catalog, `CONTENT_MODELS`.
- **Station, chartered fiefs and claims (#4983 slice 1 / #4984, ADR-4983):** `Title.station`
  (`TitleStation` seated/titular/potential; `is_claimable` only on a seated title below kingdom),
  `Title.pledged_liege` (a crown the oath goes to over land; `assign_holder`/`rehome_vassals`
  honor it), `CharteredFief` (title → fief, the historical charter; the border is the union of
  the fiefs' footprints, `chartered_extent`), `TitleClaim` (character or house claims a title, any
  tier, several per title; replaces `Title.claimant_org`, dropped in 0369). Services in
  `almanach.py`: `set_station`, `set_pledged_liege`, `charter_fief`/`uncharter_fief`,
  `record_claim`/`withdraw_claim`, `move_rung(force=)`. Ladder state words Titular/Potential;
  `rung_document` gains `chartered_fiefs`/`chartered_by`/`claims`/`chain`; six new `almanach_*`
  actions. Region read: `FootprintRead.charters`, `RegionRead.landless_titles`
  (`LandlessTitleRead`). UI: title page **Present Holdings** / **Historical Charter** / chain
  rail / "On the map"; region map Select-mode pickers and the Historical Charter ghost.
- **Border tools (#4983 slice 3 / #4988):** `set_footprint(take_from_siblings=)` (Adjust: a
  sibling's or a sibling's county's pips move sideways, never a barony's seat), `move_seat`
  (a barony's pip onto another pip its county holds), action `atlas_move_seat`, the carve
  action's `take_from_siblings` kwarg; the region map's Carve mode gains the Adjust toggle and
  the seat drag, both undoable. Details: [areas.md](areas.md).
- **Region map tiers, capitals and Adjust across the kingdom (#5157, ADR-5157):** `mapViews.ts`
  gains `MAP_TIERS`/`MapTiers`, `seatMarkers` and tier-aware `borderWidths`/`placeNames`
  (four tier toggles under the view picker, sized capital markers, names under barony and
  capital markers); `_adjust_scope` widens Adjust to the carved area's kingdom;
  `FootprintRead.seat` is the title's capital barony; the seat drag grabs the drawn marker
  and shows its drop targets. Details: [areas.md](areas.md).
- **Region map names by tier and county lines (owner ruling 2026-12-07):** `nameStyles.ts`
  (`NAME_STYLES`, `nameTierOfLevel`, `applyNameStyle`): empire and kingdom names sprawl in
  wide capitals under the rest, duchy, county and barony names step down; `mapViews.ts`
  `countyLines` and `regionMapCanvas.ts` `edgeSegments`/`COUNTY_LINE_PX` draw every drawn
  county's edge at one screen width in every view but Geography. Details: [areas.md](areas.md).
- **Laying out a realm (#4983 slice 2 / #4986, ADR-4983-B):** `houses/layout.py`
  (`parse_layout`, `preview_layout`, `lay_out_realm`, `LayoutError`, `LayoutRefused`,
  `LayoutReport`) and `houses/partition.py` (`partition`, `capital_seed`, `farthest_pips`,
  `centroid_land`, pure): a typed layout plants duchies, counties and seat baronies under a
  drawn kingdom, partitions its footprint with the capital child largest, names from the
  realm's place bank (`NamePart.PLACE`, `NameCulture.realm`, migration 0372), writes
  placeholder figures, and records titular/potential crowns, pledges, charters and claims.
  Action `almanach_lay_out`; `LayOutDialog` on the realm ladder page.
  A kingdom line's `names <culture>` word (#4994) draws its names from one regional culture;
  `world/seeds/place_names.py` (`PLACE_BANKS`, `ensure_place_names`) loads the eight banks with
  the `npc_services` seed cluster. Details: [houses.md](houses.md) "Laying out a realm".
- **Almanach, every family (#4239, ADR-4239):** the Almanach as the one place every family
  lives (noble, crime, commoner), a browser of the graph with Create in place on every slot.
  `world.societies.houses.almanach`: `create_family` (a Family row alone for a background
  family; `build_family_org` only when it takes standing, with its holding by default via
  `plant_rung`/`assign_holder` and `set_personal_holder`), `found_organization`
  (`build_family_org(existing_family=...)`), `create_kin` (`create_person`, no organization
  needed), `link_kin` (parentage or union to anyone in any family), `correct_parentage`,
  `set_life_status` (`Kinsperson.is_deceased`/`is_missing`/`believed_deceased`/`obituary`),
  `promote_kin` (tier only rises; SHEETED mints a Story NPC via `mint_story_npc` and
  `attach_sheet`), `attach_sheet`, `set_appable`, `set_personal_holder`.
  `world.societies.turf_services.claim_ward`/`add_gang`, `crew_slots.open_crew_slot` (the
  crime ladder's authoring, #4081 folded in). Reads (`almanach_pages.py`): `front_rolls`,
  `search`, `person_document`, `rung_document`, `family_document`, `books_for`, `forces_for`,
  `openings_for`, `turf_for`; `document_for_house` grows `books`/`forces`/`openings`/`turf`.
  Fourteen more REGISTRY actions (`almanach_create_family` ... `almanach_edit_person`,
  staff-only). API `/api/almanach/` adds `people`, `titles`, `families` (`/document/`),
  `front/?q=`, `search/?q=`, `kinds`, `templates`, `union-kinds`, all `IsAdminUser`. React:
  `frontend/src/almanach/{front,person,title,family,shared}/`, routes
  `/staff/almanach` (front), `/people/:id`, `/titles/:id`, `/families/:id`. Staff pages
  show NPC tier as 0/1/2/3 and long after the name (`NPC_TIER_LABEL`); players never see it.
- **Definer mode (#3983 Plan B, ADR-0314/ADR-0315):** the CG-facing claim journey — the whole
  draft lives client-side (ADR-0314) until one submit, `POST
  /api/character-creation/drafts/{id}/house-claim/` (`HouseClaimSubmitSerializer`), nested
  `HouseClaimKin`/`HouseClaimLand`/`HouseClaimObservance` rows and all (an observance is a
  house's own day of remembrance, #4206: an IC month and day, a name and the house's prose,
  copied onto the org as `OrganizationObservance` and shown on the org page and the Almanach
  document through `format_ic_month_day`). `claim_grants(title)` is what a claim actually
  seats the house on: the seat chain plus the loose baronies inside it, never a vassal's own held
  seat (ADR-0315). `record_kin` is the shared kin-writing engine both the definer finalize path and
  staff's `AlmanachEditKinAction` place nodes through. See [houses.md](houses.md)'s "Definer mode"
  section for the gates, the payload shape, the rows finalize writes, and the admin review inlines.
- **Seeds:** cluster `houses` (rides `kinship`); `seed_land_shapes()` (#3983, `authored_or_sample`
  style) seeds the `LandShape` catalog independent of the demo realm's own existence. The definer
  demo ladder (#3983 Plan B Task 7): an unclaimed duchy chain + a loose barony + a sibling county
  under a Kingdom-tier rung the demo house holds, plus the realm's `is_capital` city — so
  `?for=founder` lists a claimable duchy under a published liege out of the box.
- **Integrates with:** roster kinship (recognition/succession read parentage; RESIDENCY writes `FamilyMembership`), currency (`OrgIncomeStream` holdings, `OrgObligation` subsidies, treasury dowries), projects (`DOMAIN_IMPROVEMENT`), areas (Domain decorates an Area; the Almanach's rungs are Area levels, #3983), tidings (house feed), secrets (breach scandal channel)
- **Source:** `src/world/societies/houses/`
- **Details:** [houses.md](houses.md)

### Goals
A character's goals with their goal points, written progress against one goal, a bonus on a check from one goal, and a monthly award for completing one. Goal domains were removed by #5381, and so were short term and long term: a character's goals are one numbered list.

- **Models:** `CharacterGoal` (`title`, `description`, `ordinal`, the goal's number, unique for its character, `points`, `status`; read off the sheet through the `goal_rows` handler, ADR-0278; who can see a goal is the goal's own since #5381, which replaced #4106's "the owner's and staff's only"), `GoalJournal` (points at one `goal`, or names none; an entry about a like or a struggle is one of these with a `QuirkJournalLink` in quirks, ADR-5381-K), `GoalBonusUsage` (shares the character sheet's key: `day`, `used`; what the day's budget of goal bonuses is counted from). A goal used on a stored check is recorded by `TaggedCheck` (Quirks below); `GoalApplication` was removed by #5381
- **Goal points:** `get_total_goal_points` (30 plus the `goal_points/total_points` lever) and `get_goal_point_limit` (30 plus `goal_points/per_goal_limit`); `validate_goal_points` is the one check, run by play, the character creation draft's save and finalize. Only active goals count; an active goal holds at least 1 point
- **Write services:** `set_character_goals` (no limit on how often; a row with an `id` changes that goal in place; completed goals are never touched), `log_goal_progress` (against one goal or none; the one journal and the one weekly XP cap for goal and quirk entries alike), `complete_goal` (the month's first completion pays 10 XP through `award_xp`) in `services.py`; `GoalError` user-safe exception in `types.py`
- **Bonus:** `get_goal_bonus(goal)` is the one goal's points plus the `goal_points/flat_bonus` lever, times the `goal_percent/all` lever; a player gets it through the check context (`open_check_context`), one use a day for the character (`get_daily_application_budget`). The budget is counted from use, in a stored scene, an ephemeral one or none: `use_goal_bonus(sheet)` counts one under the sheet's row lock and answers False past the budget, `goal_bonuses_used_today(sheet)` reads the count, `return_goal_bonus_use(sheet)` gives one back for a roll that did not happen (ADR-5381-J)
- **Action-backed (#1350, ADR-0001):** `set_character_goals` / `log_goal_progress` / `complete_goal` Actions wrap the services; web `CharacterGoalViewSet`/`GoalJournalViewSet` + telnet `CmdGoal` converge on `action.run()`. Telnet names a goal by its number (`goal set 2 points=5`), and `goal log like=<n>` or `struggle=<n>` writes the entry about a quirk; `GET /api/goals/journals/?goal=` gives one goal's entries. Telnet `goal record [<goal>]` lists each use of a goal and `goal note <record number>=<text>` writes the note on one (the `annotate_tagged_check` action, see Quirks below)
- **Web surface (#3045, #5381):** `GoalsPanel` (`frontend/src/goals/components/`), mounted on
  `XpKudosPage`, lists the goals with the points used out of the total, sets the active goals
  ("Edit Goals"), completes one ("Complete"), takes an inactive one up again ("Reactivate")
  and writes a progress entry against one goal ("Log Progress"). The character's own player
  also works on goals from the sheet (`frontend/src/quirks/components/sheet/OwnEntries.tsx`,
  #5381): one numbered list with the points used of the total, each goal opening to its
  record of uses, its notes and its journal, with Edit, Complete, Retire and Reactivate.
  Another player reads a goal only in the sheet's "Known for" list.
- **Integrates with:** progression (XP rewards), mechanics (the goal levers, read through `lever_total`), character creation (draft goals run the same check), actions (write paths Action-backed)
- **Who can see a goal (#5381):** each goal carries `visibility`, `is_shareable`, `public_reach` and `rumor_secret` from `world.secrets.entry_visibility.VisibleEntry`, set through `set_entry_visibility`; the goals update takes the four fields on each row. See Quirks below
- **Source:** `src/world/goals/`
- **Details:** [goals.md](goals.md)

### Quirks (#5381)
A character's likes and struggles, written by the player, the rule for who can see a like, a struggle or a goal, and the store of reveries. A roll its player says is about a goal or a quirk is a tagged check; a tagged check that fails is a crashout.

- **Reveries:** `ReveriePool` (shares the character sheet's key: `held`), `ReverieEarning` (character, game week, `source` like / struggle / goal, `count`; unique on the three; no column holds a weekly total), `QuirkConfig` (one row at pk 1, `get_singleton()` falls back to unsaved field defaults: 7 held, 1 a week from each source, the crashout's numbers, the goal completion XP). `reveries_held(sheet)`, `reverie_limit(sheet)`, `reveries_per_week(sheet, source)`, `earn_reverie(sheet, source) -> bool` (pays only while the source has count left this week and the character holds fewer than the limit; a full pool writes nothing), `spend_reverie(sheet) -> bool`. Levers `reverie` / `held_limit`, `likes_per_week`, `struggles_per_week`, `goals_per_week`. `GET /api/quirks/reveries/` returns `{held, limit}`. Written progress on a goal earns the goal source's reverie (`log_goal_progress`). The lift a reverie buys is `perform_check(outcome_lift=)`, see Checks

- **Names (ADR-5381-I):** what a like, a struggle and a goal are called is three rows of `EntryNames` in `world/secrets/constants.py` (`LIKE_ENTRY_NAMES`, `STRUGGLE_ENTRY_NAMES`, `GOAL_ENTRY_NAMES`; helpers `one_of_entries`, `either_entry_name`, `all_of_entries`). `QuirkKind` and `EntryKind` take their labels from them and expose `.names`; every refusal, lever reading, help text and telnet word that names a kind is put together from them. The web's rows are `ENTRY_LABELS` in `frontend/src/quirks/labels.ts`. The stored value (`struggle`) is separate. The negative quirk was named Hang-up before 2026-12-05
- **Models:** `Quirk` (character sheet, `kind` like or struggle, `name`, `description`, `status` active / inactive / hidden, and the four visibility columns). No point value. Read off the sheet through `CharacterSheet.quirk_rows`
- **Visibility (shared with goals):** `world/secrets/entry_visibility.py`: `VisibleEntry` (abstract base), `clean_visibility_choice`, `set_entry_visibility` (the one writer; makes, rewrites and lets go of a rumor's `Secret`), `sync_rumor_secret`, `entries_shown_to_others` (the one read rule), `rumor_levels`. A rumor is a `SecretProvenance.PERSONAL_ENTRY` secret at the level the player chose; level 1 is seeded with gossip (`gossip.seed_gossip`)
- **Services:** `create_quirk`, `update_quirk`, `delete_quirk`, `entry_has_record` (blocks deleting an entry with a record: any `TaggedCheck` naming it, and for a goal its written progress) in `services.py`; `QuirkError` in `types.py`
- **The check context (`check_context.py`):** `CheckContext` (a goal, a like or struggle, spend a reverie); `check_context_from_ids` reads the request fields `tag_goal_id`, `tag_quirk_id`, `spend_reverie`; `open_check_context(sheet, context, *, check_type) -> OpenedCheckContext` before a roll (the goal's bonus within the day's budget and counted against it, the `tagged_check_tier` difficulty step, the reverie taken) and `settle_check_context(opened, check_result, *, interaction=, consequence_outcome=, recorded_act=, ephemeral=)` after it (writes `TaggedCheck`, pays a reverie on Success or better, runs `run_crashout` on Failure or worse). Both functions also kindle the moments of the tags (#5618). A failed goal roll or a released context takes its own kindling back; `store_check_context` / `open_stored_check_context` / `release_check_context` for an action declared now and rolled later (`StoredCheckContext`); `tag_interaction` for a tag with no roll. Wired into the plain scene roll, the scene action, the scene cast, the mission step and the combat action (a focused declaration's dispatch kwargs, read in `CombatRoundContext` and rolled in `resolve_pc_technique`; `read_stored_check_context`, `move_stored_check_context` and `release_unrolled_combat_contexts` keep, carry and drop a context on a combat round row)
- **The crashout (`check_context.py`):** `run_crashout(sheet, tagged_check, check_result)` on a tagged roll whose final result is Failure or worse: `crashout_fatigue_for(sheet)` (`QuirkConfig.crashout_fatigue`, 10, scaled by the lever `crashout` / `fatigue_percent`) into the pool `crashout_pool(check_type)` names (social when `CheckCategory.is_social`, else mental, never physical); `QuirkConfig.crashout_dismay` (2) points of `QuirkConfig.dismay_condition` (none while it is empty; Required content row `dismay-condition`); each `distinctions.DistinctionCrashoutCondition` row of a card the roller holds (`needs_goal_tag` rows only on a roll about a goal), through `apply_condition` / `advance_condition_severity` so the bearer's build rate applies, a first application then placed at the stage its points reach by `conditions.services.set_stage_from_severity(instance)` (2 Dismay is below Alas's 10, so no level); and `crashout_line(pool, zone)`, the owner's one line, sent to the roller alone through `tell_player`
- **Records:** `TaggedCheck` (character, goal, quirk, `outcome`, `check_type`, `consequence_outcome`, `interaction` + `interaction_timestamp`, `recorded_act`, `goal_bonus`, `reverie_spent`, `note`, `game_week`, `development_settled`); nothing is written in an ephemeral scene. `GET /api/quirks/tagged-checks/` (`?goal=`, `?quirk=`; staff `?character=`), `PATCH /api/quirks/tagged-checks/{id}/` (the player's note). `TaggedCheck.rolled_check` names the check for a reader (the record's own `check_type`, else the stored roll's). Read-only admin list, limited to the records staff may read by `readers.records_staff_may_read()`, the filter the API applies to staff
- **Rewards from a tagged check (`rewards.py`):** `tagged_nomination_awards(nominations)` (a character's second nomination award of the week, on a curve of its own from `QuirkConfig.tagged_check_first_xp` (3): the distinct people who nominated the character's interactions that carry a rolled tagged check, paid once for the week whatever and however many the entries and interactions were, reason `ProgressionReason.TAGGED_NOMINATION`, read by the weekly nomination settlement); `process_weekly_tagged_development(game_week)` and `weekly_tagged_development_task()` (the levers `tagged_development` / `struggle`, `like`: development for a successful roll, once for the roll and once more for each nomination, to the skills and held specializations of `TaggedCheck.check_type`, up to `tagged_development_weekly_cap(sheet)`, 100 times the level; registered in the weekly rollover; `TaggedCheck.development_settled` stops a second run); `tagged_resonance_bonus(act)` (the levers `tagged_resonance` / `quirk`, `goal`, added once in `record_pending_mark`)
- **Who reads a tag (`readers.py`):** `check_context_payload(interaction, viewer)` feeds the scene feed's `check_context`: tags to their player and staff, "a reverie was spent" to the roller, the scene's GM and staff, a very private interaction to its player alone, nothing on the live frame
- **API:** `GET/POST /api/quirks/my-quirks/`, `PATCH/DELETE /api/quirks/my-quirks/{id}/`, scoped to the active character by `X-Character-ID`
- **Journal entries about a quirk (ADR-5381-K):** `log_quirk_entry(character=, quirk=, title=, content=, is_public=)` writes a `GoalJournal` entry through `log_goal_progress` (the shared weekly XP cap, no reverie) and a `QuirkJournalLink` (one-to-one to the entry, RESTRICT to the quirk) naming the quirk; an entry is about a goal, a quirk or nothing, never two; a quirk with an entry is never deleted (`entry_has_record`). `GET/POST /api/quirks/journals/` (`?quirk=`, `?kind=`, paginated, the writer's own); telnet `goal log like=<n>|struggle=<n> title=<text> content=<text> [public]`; web hooks `useQuirkJournalsQuery` / `useCreateQuirkJournalMutation` (no page yet)
- **Actions and telnet:** `create_quirk` / `update_quirk` / `delete_quirk` and `annotate_tagged_check` (the player's note on one use of their own record; the web PATCH and telnet both run it) in `actions/definitions/quirks.py`; telnet `quirk`, typed as `like` or `struggle` (`commands/quirks.py`), with `record [<n>]` and `note <record number>=<text>`, which `goal` takes too
- **Sheet:** `quirks` (owner and staff) and `known_for` (anyone else: well known entries and learned rumors of likes, struggles and goals; `character_sheets.serializers.known_for` is the one read, also behind telnet `sheet/known`; it takes a required `identity_revealed` and lists nothing while the character presents a mask the viewer has not seen through or a named alternate identity). On the web (`frontend/src/quirks/components/sheet/`): the character's own player works on Likes, Struggles and Goals on the private sheet (`OwnEntries`: visibility, each entry's record of uses with its notes, its journal, and the changes the server allows), another player reads the one "Known for" list (`KnownFor`), and staff and the waiting sheet read the entries with no control (`ReadOnlyEntries`); the page draws what the server sent and decides nothing about who may read an entry
- **Character creation:** `draft_data.quirks` and four visibility keys on each draft goal; finalize writes them in `_write_entry_visibility`
- **Integrates with:** secrets (a rumor is a Secret; gossip finds a level 1 rumor), goals (the shared visibility base), character sheets (the payload), character creation (draft and finalize), actions
- **Source:** `src/world/quirks/`, `src/world/secrets/entry_visibility.py`
- **Details:** [quirks.md](quirks.md)
### Journals
Character journal entries (public/private), praises, retorts, condemnations, freeform tags,
weekly XP — read at **World › Journals**, the Reading Room (#3941).

- **Models:** `JournalEntry` (FK CharacterSheet author; `about` FK CharacterSheet, nullable,
  `SET_NULL`, the entry's subject, #3941; self-FK parent for responses, `RESTRICT` since
  #4464: an entry another player answered cannot be deleted alone, but a wipe that takes the
  response too still works;
  `posthumous_override`/`revealed_at`/`revealed_by_settlement` #3287), `JournalTag`,
  `WeeklyJournalXP`, `JournalBequestGrant` (recipient_sheet/deceased_sheet FKs CharacterSheet,
  created_by_settlement FK estates.EstateSettlement, #3287). Two new `CharacterSheet` columns
  (#3941): `retort_consent` (`RetortConsent`: RIVALS default / ANYONE) and `journals_visited_at`
  (one since-last-visit timestamp per character).
- **Write services:** `create_journal_entry` / `create_journal_response` / `edit_journal_entry`
  / `set_retort_consent` / `mark_journals_visited` / `journal_settings` (#3941); read helpers
  `visible_entries_q` (the one visibility rule, #3941 Decision 1) and `can_retort` (the
  rivalry-or-consent predicate, ADR-0307); `JournalError` user-safe exception in `types.py`
- **Kept lists and tags (#5796):** an entry's `cached_responses` is a `PrunedCachedProperty`
  that a response's save or delete drops (`PopsParentRowsMixin`); it is shared by every reader,
  so the author's own cut (without the responders they muted) is made by
  `JournalEntryDetailSerializer.get_responses` and is never written on the entry. `create_journal_entry` stores one
  tag for spellings that differ in case or outer spaces and drops blank ones; a response is
  dated in character like any entry. No player path edits an entry's tags.
- **Action-backed (#1350, ADR-0001):** `create_journal_entry` / `respond_to_journal` / `edit_journal_entry` / `set_journal_disposition` (#3287) / `set_retort_consent` (#3941, ADR-0307) Actions wrap the services; web `JournalEntryViewSet` + telnet `CmdJournal` (`journal write|respond|edit|disposition|consent`) converge on `action.run()`
- **Web surface — the Reading Room (#3941, replaces the #2160 two-list page):** `/journals` is
  one centered stream, newest first, of every entry the viewer may read (public, revealed,
  their own, or, for staff, everything — banded when black or a post mortem). A row opens in
  place on click; the IC date (`ic_timestamp`) flips to the posting date on click. A Search
  panel folds under the header: find a writer by name, filter About someone or by tag, Show
  (newest / since-your-last-visit-with-a-count / Introductions / post mortems / staff-only
  black-only), plus an index table. `?writer=<id>` opens a character's journal (pills: All,
  About &lt;name&gt; per subject, Written about them); `?mine=1` opens **Own journal** — white
  and black entries together, the after-death and retort-consent switches, and Write. Linked
  from the World menu, the Hall (labelled "Journal"), and every character sheet. A
  `JournalTab` quick-compose panel remains in the in-scene sidebar. `/journal` (singular) stays
  freed from the missions ledger (moved to `/missions/journal` in #2160) — see Missions below
  and `journals/AGENT_GLOSSARY.md`'s disambiguation entry for the "journal" homonym across apps.
- **Integrates with:** progression (weekly XP awards, nominations), achievements (`journals.total_written`/`total_public` stats), threads (`JournalEntry.related_threads` M2M), estates (posthumous reveal + writings bequest, #3287), relationships (the rivalry predicate behind Retort/Condemn, ADR-0307)
- **Account block/mute (#2996):** the public feed excludes an account-level-blocked account's
  entries both directions, and an account-level-muted account's entries from the muter's own
  feed only (`services.exclude_blocked_and_muted_authors`); a praise/retort/condemn response
  between a blocked pair is rejected with a neutral shared failure, a muted pair's response
  persists but is hidden from the entry author's own read only — see `world/scenes/CLAUDE.md`'s
  Block/Mute entries and ADR-0204
- **Posthumous afterlife (#3287, ADR-0229):** a `CharacterSheet.posthumous_journal_disposition`
  (REVEAL default / SEAL) plus a per-entry `JournalEntry.posthumous_override`
  (INHERIT default / REVEAL / SEAL) decide what happens to a character's private entries at
  death. `services.reveal_journals_for_settlement` and `services.grant_journal_bequest` are
  called explicitly from `estates.services.execute_settlement` (no signals) — the reveal always
  runs; the grant only when the will carries a `BequestKind.WRITINGS` line. SEAL always wins,
  even over a bequest grant (enforced at the read path via `services.sealed_effective_q` /
  `entry_visible_via_bequest`, never by excluding sealed rows from the grant itself). A revealed
  entry — a **post mortem** (#3941's interface word) — is not public and so takes no
  Praise/Retort/Condemn/Nomination. Read paths: the public feed includes `revealed_at`-stamped
  entries (`is_public` is never mutated by a reveal); a bequest recipient browses the deceased's
  non-sealed private corpus via `GET /api/journals/entries/?deceased=<sheet_id>`.
- **Retort/Condemn consent gate (#3941, ADR-0307):** `ResponseType.CONDEMN` joins praise/retort
  (XP mirrors retort: `CONDEMN_GIVEN_XP`/`CONDEMN_RECEIVED_XP`). Both are offered only when the
  author's `retort_consent` is ANYONE, or the viewer is a rival — which since #3957 means
  `relationships.services.mutual_hostile`: BOTH sides hold an open HOSTILE-valence label
  (Rival / Enemy / Nemesis) at Clandestine or Public under a still-open tenure
  (`services.can_retort`, the one function ADR-0307 said the relationships pass would narrow
  in place; `annotate_can_retort` uses `mutual_hostile_expression`). Enforced in `create_journal_response`, not only the UI; a refusal is the neutral
  shared `JournalError.UNAVAILABLE`. Praise and Nominate are never gated.
- **Kinds (#3621):** `JournalEntry.kind` (`JournalKind`: entry, first_journal, application,
  whispers) marks the three CG Introductions so the sheet and, later, an institution's reading
  room can find them; `create_journal_entry(kind=...)`; findable via `?kind=<JournalKind>` or
  the `?kind=introductions` alias (#3941).
- **API (#3941):** `GET /api/journals/entries/` filters — `writer` (name contains), `about`
  (sheet id), `kind` (a `JournalKind` or `introductions`), `post_mortem=1`,
  `since=<iso timestamp>`, `black_only=1` (staff only), plus the existing
  `author`/`tag`/`deceased`; `?mark_visit=1` stamps the viewer's visit after computing
  `since_visit_count` and `visited_at` against the prior mark, and the response carries both
  (absent on a `?deceased=` listing) so the client can ask for that cut later via `?since=`.
  Rows gain `about`, `about_name`, `ic_timestamp`, `can_retort`, `is_own`; the list reads
  answer `can_retort` from the `viewer_can_retort` annotation
  (`services.annotate_can_retort`, the query-shaped twin of `services.can_retort`) so the
  predicate costs one EXISTS per page rather than one per row. `GET/PATCH
  /api/journals/entries/disposition/` is now the owner's full journal settings: reads/writes
  `posthumous_journal_disposition` and `retort_consent`, plus read-only `posts_this_week`/
  `rewarded_posts_per_week`.
- **Source:** `src/world/journals/` (no dedicated `docs/systems/journals.md`; see the app's
  `CLAUDE.md` and `AGENT_GLOSSARY.md`)
### Fatigue
Three pools of fatigue for each character (physical, social, mental), what an action costs them, and how it comes back (#5381). See [fatigue.md](fatigue.md).

- **Models:** `FatiguePool` (shares the character sheet's key: `physical_current`, `social_current`, `mental_current`, `last_sleep_wipe_ic_date`), `FatigueConfig` (singleton: `stat_multiplier`, `willpower_multiplier`, `regain_percent` 30, `rest_ap_cost` 25; `get_singleton()`). `well_rested`, `rested_today`, `dawn_deferred` and `well_rested_percent` are removed.
- **Capacity:** `get_fatigue_capacity(sheet, category)`, `get_fatigue_capacities(sheet, categories)`: stat terms, the level bonus lane, and a flat lever `fatigue_capacity` / `physical`, `social`, `mental`. Reads no pool. `get_fatigue_zone`, `get_fatigue_zone_readonly`, `get_fatigue_penalty`, `fatigue_room`, `get_full_status(sheet, *, pool)`.
- **Cost:** `fatigue_cost_for(sheet, category, base_cost, effort_level)`, `apply_fatigue(sheet, category, base_cost, effort_level)`, `add_fatigue_points`; `fatigue_cost_percent(sheet, category)` adds the general lever `fatigue_cost` / `fatigue_cost`, the pool's lever `fatigue_cost` / `<pool>` and, for the social pool, `social_presence_percent(sheet)` (the `distinctions.SocialFatiguePresenceRule` of each card held, at `others_present(sheet)`: `roster.services.npc_lending.played_sheets_in_room(room)` less herself).
- **Recovery:** `regain_fatigue(sheet)` (30 percent of capacity; task `fatigue.regain`, `FrequencyType.IC`, every 8 in-character hours, `tasks.fatigue_regain_task`), `wipe_fatigue(sheet)`, `wipe_fatigue_on_sleep(sheet) -> bool` (first Sleep of an in-character day, not in a fight; called by `SleepAction`), `rest(sheet) -> RestResult` (called by `RestAction`), `recover_fatigue(sheet, category, amount)`. `fatigue_regain_percent(sheet, category)` (lever `fatigue_regain` / `<pool>` plus conditions carrying a `ConditionModifierEffect` on it) and `recovered_fatigue(amount, percent, current)` scale all three. Required content row `dismay-slows-mental-regain`.
- **Removed (#5381):** `reset_fatigue`, `fatigue_dawn_reset_task` (`fatigue.dawn_reset`), `process_deferred_fatigue_resets`, `REST_AP_COST`, the `well_rested` argument of the capacity readers.
- **Web (#5381):** the vitals payload (`GET /api/vitals/<id>/`) carries `rest_ap_cost` from `FatigueConfig`. The game's Status panel (`frontend/src/status/components/StatusPanel.tsx`) has Rest (`RestButton`, printing that cost), Sleep and Wake under its fatigue line; each runs its registry action for the tab's character over the socket and the server's line for the outcome is shown. No web page calls `POST /api/fatigue/rest/`
- **Source:** `src/world/fatigue/`

### Action Points
Time/effort resource economy with regeneration via cron. The most complete gate pattern in the codebase.

- **Models:** `ActionPointConfig`, `ActionPointPool`
- **Key Methods:**
  - `ActionPointPool.get_or_create_for_character(character)` — safe accessor
  - `pool.can_afford(amount) -> bool` — check before spending
  - `pool.spend(amount) -> bool` — atomic via `select_for_update`
  - `pool.unbank(amount) -> int`, `pool.consume_banked(amount) -> bool` (no `bank()` — removed
    as dead code; `banked` only accrues via the codex teaching flow)
  - `pool.get_effective_maximum() -> int` — base + distinction modifiers
  - `pool.apply_daily_regen()`, `pool.apply_weekly_regen()`
- **Pattern:** Fully integrated with mechanics modifier system via `get_modifier_total(sheet, modifier_target)` for regen rates and pool max. Uses `select_for_update` for race-condition safety.
- **Surfaces:** `GET /api/action-points/{character_id}/` (`ActionPointPoolView`) — self-scoped
  read `{current, effective_maximum, banked}` for the web Status tab + `sheet/status` telnet
  section; `current` is the authoritative weekly-remaining figure (#1446)
- **Integrates with:** codex (teaching costs AP), mechanics (AP modifiers from distinctions), cron (daily/weekly regeneration)
- **Source:** `src/world/action_points/`
- **Details:** [action_points.md](action_points.md)

### Codex
Lore storage and character knowledge tracking.

- **Models:** `CodexCategory`, `CodexSubject`, `CodexEntry`, `CharacterCodexKnowledge`, `OrganizationCodexGrant` (#3780: an entry an organization's active membership knows, the Deity Editor's Obscure tier; applied on `join_organization`),
  `CodexEntryFiling` (secondary cross-listing of an entry under a second subject;
  ADR-0275)
- **Key Methods:** Character learning from starting choices or teaching; `services.
  file_entry_under`/`unfile_entry` are the only sanctioned way to add/remove a filing.
  Reach tooling (#3775, ADR-0303): every grant model (`BeginningsCodexGrant`,
  `PathCodexGrant`, `DistinctionCodexGrant`, `TraditionCodexGrant`,
  `OrganizationCodexGrant`, `RealmCodexGrant`) has `holder_roster_entries()`, and
  `services.grant_to_current_holders(grant)` hands its entry to everyone already
  holding the group; `species_holder_roster_entries(entry)`/
  `grant_entry_to_species_holders(entry)` are the species-side equivalent.
- **Visibility (ADR-0221):** entries are the only unit of secrecy; categories/subjects
  with no visible entry in their subtree are hidden by every endpoint. Reader knowledge
  is the union across the account's characters (`?character=` narrows; `known_by`
  per-character breakdown in entry payloads) — `CodexVisibilityMixin` in
  `world/codex/views.py`; the account's knowledge map is `Account.cached_codex_knowledge`
  (#3597), cleared on every knowledge write, so the mixin holds no per-request state.
  Staff accounts (`is_staff`) see every entry with full content; GMs are not staff
  (#3775, ADR-0303)
- **Art (#2408):** `CodexEntry.art` — nullable FK → `evennia_extensions.Media`,
  `SET_NULL`; illustration rendered in the codex-modal lore-card (`CodexModal.tsx`).
  No art set falls back to the existing placeholder convention.
- **Quote (#3776 Task 10):** `CodexEntry.quote` — optional `CharField` (max 300, blank
  hides it), an italic intro line meant atop any entry's page; general-purpose (not
  worship-specific) so `worship.WorshippedBeing.codex_entry` (below) can reuse it.
  Exposed as `quote` on both entry serializers and drawn as the opener of the entry page
  and the modal (#3780).
- **Companion (#4198, ADR-4198):** `CodexEntryDetailSerializer.companion` - the facts an
  entry's owner shows beside the prose (a rail of groups) and under it (sections), from a
  provider the owner registers at `ready()` through `codex/companions.py`
  `register_companion`; the Codex imports no owner. Rides the prose's research gate; a
  line to another entry is drawn only when the reader may open it
  (`types.CompanionReader`). The deity's provider is `worship/companion.py`; cards,
  gifts and species are open slots. Web: `frontend/src/codex/components/Companion.tsx`.
- **Integrates with:** action_points (teaching costs), consent (visibility), character_creation (starting knowledge), evennia_extensions (`Media`, art)
- **Source:** `src/world/codex/`
- **Details:** [codex.md](codex.md)

### Help entries (#5346)
Out-of-character explanations a heading or field label links to. The codex is game lore and
never holds them (ADR-5346).

- **Store:** Evennia's own `HelpEntry` (read by telnet `help`). `world.help` adds
  `HelpHoverText` (the mouse-over text, one-to-one) and `HelpTextVersion` (each text a save
  replaced); `character_creation.CGExplanationVersion` does the same for CG copy.
- **Key functions:** `world.help.services`: `readable_help_entries`, `find_help_entry`,
  `save_help_entry`, `restore_help_text`, `follow_heading_rename`, `staff_contributor`.
  `world.character_creation.cg_copy`: `save_cg_copy`, `restore_cg_copy`, `before_text_change`.
- **API:** `/api/help/entries/` (read: signed in; write: staff; no delete) and the staff-only
  `/api/character-creation/copy/{key}/`.
- **Frontend:** `frontend/src/help/`: `HelpProvider`, `HelpWord`, `HelpPanelSlot`,
  `HelpEditSwitch`, `HelpEditor`, `CardWordsEditor`.
- **Rewording a card from the web (#5654, ADR-5654):** with the Edit switch on, a card on a
  character creation page opens `CardWordsEditor`: its name and description
  (`world.distinctions.card_words.save_card_words`, `/api/distinctions/card-words/{id}/`) and
  each effect's words and hover text (`world.mechanics.target_words.save_target_words`,
  `/api/mechanics/target-words/{id}/`; `ModifierTarget.player_words`, read through
  `world.mechanics.levers.target_words`). Staff only, text only, no delete; replaced texts are
  kept in `DistinctionTextVersion` and `ModifierTargetTextVersion`
  (`core.kept_text.KeptTextVersion`, `web.api.kept_text_views.KeptTextViewSet`).
- **Details:** `docs/systems/help.md`

### Investigation & Discovery
The mystery core loop: a clue points at something worth finding (codex entry, mission, a
held captive to rescue, a character secret, or a masked identity); players acquire clues by
**searching** a room, via passive **triggers**, or by an NPC **revealing** one (#3428), then
resolve them automatically or through a collaborative **research project**.

- **Models:** `Clue` (DiscriminatorMixin — `target_kind` ∈ CODEX / MISSION / RESCUE / SECRET /
  PERSONA_LINK / ITEM + a per-kind FK; never exists without a target. PERSONA_LINK (#2120) is
  the documented multi-discriminator exception: `target_persona` + `target_persona_linked`, both
  FKs → `scenes.Persona`, required together. ITEM (#2540 exact-pointer ruling) is a second such
  exception: `target_item_template` (required, FK → `items.ItemTemplate`) + optional
  `target_item_instance` (FK → `items.ItemInstance`, must match the template's instance when
  both set) — template-only means "any of this kind", instance-pinned means "this exact one".
  ITEM has no "already known"/AUTOMATIC-grant concept; the held `CharacterClue` row IS the
  knowledge, read by `scenes.boon_services.character_has_item_pointer`. Also carries a
  `NaturalKeyMixin` `slug`
  (#2451) and is a `CONTENT_MODELS` citizen — a `Clue` now exports/imports as
  lore-repo content, natural-keyed by slug), `CharacterClue` (held-clue, roster-scoped),
  `RoomClue` (search-anchored placement + `detect_difficulty_level` + `eligibility_rule` +
  `fixture_key`), `ClueTrigger` (passive on-entry placement + `eligibility_rule` +
  `fixture_key`), `ResearchProjectDetails`
  (the clue a `ProjectKind.RESEARCH` project researches toward)
- **Staff authoring (#2451, epic #2436 slice 4):** `RoomClue`/`ClueTrigger` both carry
  a nullable-unique `fixture_key` (same pattern as `RoomProfile.fixture_key`),
  set when placed from the staff world-builder canvas. `staff_place_clue`/
  `staff_remove_clue`/`staff_place_clue_trigger`/`staff_remove_clue_trigger`
  (`src/actions/definitions/world_builder.py`, `category="world_builder"`,
  `StaffOnlyPrerequisite`-gated) place/hard-delete these rows; the grid bundle
  format gains `clues`/`clue_triggers` sidecar sections (keyed by `fixture_key`,
  referencing rooms by their `fixture_key` and the clue by its `slug`), upserted
  by `grid_import.load_grid_bundles()`'s 5th pass and report-never-deleted when a
  fixture-keyed row is absent from a reimported bundle.
- **Authoring the clue itself (#3432):** `author_clue`
  (`src/actions/definitions/world_builder.py`, `category="world_builder"`,
  `MinimumGMLevelPrerequisite(GMLevel.SENIOR)` — staff bypass built in) mints the `Clue`
  row (name/description/target_kind/target ids; `slug` generated + uniquified), closing the
  admin-only gap the staff-authoring canvas above left. **SECRET-target clues are
  additionally staff-only** (no GM-scoped secrets listing exists yet) — canon-creating
  surfaces gate hard by owner ruling; see the system doc's "Authoring the clue itself"
  section. Frontend: the shared `AuthorClueDialog`
  (`frontend/src/clues/components/`), reached from `PlaceClueDialog`'s "New clue…" and
  `StaffSecretsPanel`'s "Author a clue to this secret".
- **Key functions (`world/clues/services.py`, `research.py`):** `find_clue(roster_entry, clue)`
  (#4331, the one "found a clue" entry point: `acquire_clue` + `grant_clue_target` when AUTOMATIC), `acquire_clue`
  (hold-only primitive),
  `target_already_known`, `clue_target_kind_allowed(account, target_kind)`
  (#3566 - the clue-authoring policy as one callable: staff → anything,
  SENIOR+ GM required otherwise, SECRET staff-only; shared by `author_clue`
  and the stake reward-line CLUE-sink gate), `search_room` (Search check per hidden clue), `grant_clue_target`
  (AUTOMATIC resolution — codex KNOWN / rescue mission / secret fact / persona-link
  `PersonaDiscovery` via `_grant_persona_link_target`, #2120 — the only in-game
  `PersonaDiscovery` producer; mask piercing stays GM-authored per ADR-0033), `maybe_grant_clue_triggers`
  (on room entry), `plant_rescue_clue` / `clear_rescue_clues` (#931), `start_research_project`
  / `contribute_research` (floored CHECK→progress) / `resolve_research` (RESEARCH handler —
  CODEX/SECRET/MISSION targets grant to every distinct contributor; MISSION grants via
  `staff_assign_mission`, log-and-continue per contributor, #3429)
- **Action:** `SearchAction` (`actions/definitions/investigation.py`) — AP + mental fatigue
  via the declarative cost on the `Action` base; rolls the seeded "Search" CheckType
- **NPC reveal (#3428):** `npc_services.OfferKind.CLUE_REVEAL` +
  `ClueRevealOfferDetails` — a role-anchored acquisition surface parallel to Search/triggers;
  see the "NPC Services" system entry above and `docs/systems/npc-lifecycle.md` for the
  interaction-loop side, and `investigation_and_discovery.md`'s "Acquisition surfaces"
  section for how it composes with `acquire_clue` / `grant_clue_target`.
- **Two-layer gating:** the detect (skill) check *and* an `eligibility_rule` predicate on
  each placement (access layer; empty rule = open to anyone)
- **Read surface (#1575):** `GET /api/clues/held/?character_sheet=<id>` (`MyHeldCluesView`,
  `HeldClueSerializer`) — the held-clue *journal*, scoped to characters the requester plays
  (`for_account`; no cross-player leak). Web `CluesTab` on `CharacterSheetPage` (own character
  only). A telnet `sheet/clues` section + active-research "pursuit" tracking are follow-ups.
- **GM search surface (#3566):** `GET /api/clues/search/?q=` (`ClueSearchView`,
  `IsAuthenticated` + `IsGMOrStaff`) - a small picker endpoint for the stake
  reward-line editor's CLUE sink, not a general clue browser. Filters to
  `RESOLVABLE_CLUE_TARGET_KINDS`, then policy-filters each row through
  `clue_target_kind_allowed` for the requester; returns at most 25
  `{id, name, target_kind}` rows (`ClueSearchResultSerializer`).
- **Integrates with:** codex (codex-target grant via `add_progress`), missions
  (`grant_rescue_mission` for RESCUE's AUTOMATIC mission target; `staff_assign_mission`
  for a RESEARCH-resolved MISSION target, #3429), projects (RESEARCH kind), captivity
  (RESCUE clues planted on capture / cleared on resolution), predicates (eligibility),
  checks (`perform_check`), actions (search), narrative (trigger notification + RESEARCH
  MISSION-grant story text), typeclasses (`Character.at_post_move` trigger hook)
- **Source:** `src/world/clues/`
- **Details:** [investigation_and_discovery.md](investigation_and_discovery.md)

### Secrets (#1334)
Hidden facts about a character — cover identities, crimes, private distinctions, secret
relationships. The privacy layer for the mystery loop: **bio/story stay public**, sensitive
info is *relocated* into Secrets that must be earned and shared. A Secret is the missing 4th
primitive alongside Distinction / Condition / Resonance. *Slices 1–3 (content model, discovery,
secret-tab display) + the #1269 distinction migration + the **act-anchor cross-link** (#1573 —
`legend_deed`/`mission_deed`/`scene`, one act = one secret) + the **blackmail → leverage loop**
(#1680) are built; action-anchored minting and the PersonaDiscovery subsumption are later slices.*

- **Models:** `Secret` (subject-anchored to a `CharacterSheet`, which **owns** it — single-owner,
  no shared/group rows; `level` 1–4 / `category` FK / `consequences` — each may be Unknown;
  `provenance` ∈ GM / action / player-flavor; `author_persona` for OOC attribution;
  `subject_item_template`/`subject_item_instance`, nullable FKs → `items.ItemTemplate`/
  `ItemInstance` — #2540 exact-pointer ruling, an optional "this secret is about an item"
  pointer, same shape as `Clue`'s ITEM target; dependency stays specific→general per
  ADR-0010, `secrets` points items-ward, never the reverse),
  `SecretCategory` (staff-editable lookup; null category = Unknown), `SecretKnowledge`
  (roster-scoped held record with partial-knowledge layers — fact / `knows_category` /
  `knows_consequences`, monotonic; tracks *others* learning a secret),
  `Leverage` (#1680 — standing coercive hold `holder_sheet → subject_sheet`, `founded_on` a
  `Secret`; minted by a successful Blackmail; over the face its secret is about, #5403).
  `Secret.subject_persona` (#5403) is the face a secret is about (null = the PRIMARY face);
  `Secret.subject_face` / `subject_name` and `about_face_q` are the one way to read it
- **Blackmail → leverage loop (#1680):** the `Blackmail` social action (register-gated by a
  `blackmail` `SocialConsentCategory` at `FRIENDS_WHITELIST` default, resolved by the defender's
  plausibility band, ammo = a `SecretKnowledge` you hold about the target) mints `Leverage`.
  Spend it two ways: **`coerce`** (`CoerceAssetAction`) extracts an NPC that does not answer for itself (unheld, or held by a GM or Guide; an NPC a
  staff account holds is refused like a player character, #5439) as a
  `COERCION` `NPCAsset` of a chosen kind (a played/piloted target keeps agency — routed back to
  the register); **`reveal_secret`** (`reveal_leveraged_secret`) exposes the secret to the
  subject's societies and spends the leverage. Services in `world/secrets/services.py`
  (`mint_leverage` / `has_leverage` / `character_knows_secret` / `reveal_leveraged_secret`) +
  `world/assets/services.py` (`coerce_into_asset`).
- **Invariant:** anchor-scales-with-level — only Level-1 player-flavor may be free-authored
  (it carries no mechanical effect, so its truth is moot); heavier secrets must be GM- or
  action-anchored, so player flavor can never masquerade as canon (`Secret.clean`)
- **Key functions (`world/secrets/services.py`):** `author_secret`, `author_player_flavor_secret`,
  `grant_secret_knowledge`, `secret_known_to`, `set_secret_act_anchor` /  `secrets_explaining`
  (the act-anchor cross-link both directions, #1573)
- **Frame-jobs / accusations (#1825, ADR-0114):** `SecretProvenance.ACCUSATION` — a
  player-authored false scandal about *someone else*, exempt from the player-flavor caps so it
  carries weight + mints heat/reputation like a true scandal (falsity emergent). `mint_accusation`
  (thin over `author_secret`) + `accusation_permitted` (consent gate: the target's All Antagonism
  group, #2170, #5412; NPC always frameable). `MintAccusationAction` (key `mint_accusation`), telnet
  `accuse <char> = <claim>` (`commands/social/accusations.py`). A *criminal* accusation bridges
  into pursuit heat justice-side via `AccusationCrimeClaim` + `file_criminal_accusation`
  (see Justice, #1825) — wild L2 (named crime, no real deed → easily refuted) vs L3 frame
  (a real deed pinned on someone who didn't do it → robust)
- **Counter-play, secrets side (#1825):** `gossip.plant_smear` (one-move L1 smear:
  Gossip roll gates mint + heat seed + counter-clue; the clue's level is the smearer's level
  plus the roll's tier minus one, #5405; `SmearAction`, `gossip smear`),
  `gossip.refute_accusation` + `AccusationRebuttal` (the consentless defense — partial
  compensating reversal; Normal at the author's level, else the refuter's scene's level,
  harder for a graver charge, #5405; `RefuteAccusationAction`, `accuse/refute`),
  `reverse_secret_exposure` (the shared compensating-bump seam; full reversal =
  justice's nullification), public `hub_area_for`/`societies_for_area`/`heat_for` seams.
- **Reach (#4085, ADR-0324):** `SecretGossip.area` is the highest area a rumor has climbed
  to; `gossip.climb_gossip` moves it up a parent each time heat meets that level's
  `GOSSIP_CLIMB_THRESHOLDS` entry (merging rows that meet), every hub inside the reach hears
  it (`areas.services.containing_areas`), and it never descends. No region rung exists.
  The evidence/frame/nullify/denounce/case-file machinery is justice-side (see Justice)
- **Discovery:** secrets are a `Clue` `target_kind` (`SECRET` + `target_secret` FK) — found
  through the same Search / `acquire_clue` loop; `grant_clue_target` teaches the fact
- **Staff authoring (#3266):** `AuthoredSecretViewSet` at `/api/secrets/authored/`
  (`IsAdminUser`, no player IC scope): list (`?subject=` required), create, patch, and a
  `categories` action; no delete (secrets are story data). `AuthoredSecretSerializer` fixes
  provenance server-side (`GM_AUTHORED` + `author_persona=None`) and exposes `author_secret`'s
  `subject_aware` kwarg; `SecretVictim`/`archetypes` (reputation) stay admin-only, off the API (a `SecretVictimInline` on the Secret admin, #4448; `secrets.services.add_secret_victim` is the service seam a spy job's residue uses).
  Frontend: `StaffSecretsPanel` + `AuthorSecretDialog`, staff-only-mounted on
  `CharacterSheetPage`.
- **Hooks and truths (#4397):** `Secret.hook` (nullable self-FK, `truths`; one level, same
  subject, `Secret.clean`); `author_truth` (subject-unaware, under a hook), `hooks_for_subject`
  + `truths_by_hook`; read and written by the table GM at
  `GET/POST /api/gm/tables/<table>/players/<sheet>/hooks/` (`gm.services.may_read_table_hooks`,
  `table_seats_sheet`); the Hooks tab on the table page. See secrets.md "Hooks and truths".
- **Codex boundary:** cut on *authorship* — Codex = canon lore (lore-authority, reviewed);
  Secret = self-serve hidden fact about a concrete entity
- **Source:** `src/world/secrets/`
- **Links (#4528):** `Secret.about_persona` (who it is about when not the subject) and `Secret.story` (the story anchor), staff-set; `CharacterDistinction.secret` is a plain FK so one secret holds many distinctions, ticked from the Secret admin (`set_secret_distinctions`).
- **Details:** [secrets.md](secrets.md)

### Justice (#1765)
Local law + persona pursuit heat: how actively local forces hunt a *persona* in an *area* —
distinct from `SocietyReputation` (regard). Laws are per-area data rows resolving
most-specific-wins up the `Area` tree; knowledge propagation is the accrual engine
(hot where the deed is *known*, falloff emergent); jurisdiction scopes minting and
reading to the enforcing society's dominion (ADR-0080 — sanctuary and cross-border
immunity are the same mismatch rule). Masks (TEMPORARY personas) deliberately soak
heat; identity-association copies it (`associate_heat` — the #1334 outing seam).
Lifecycle (#1826, `justice/lifecycle.py`): **lie low** (`LieLowState` — declared
go-to-ground: ×`LIE_LOW_DECAY_MULT` decay in the area + CRIME_KICKUP collection
malus for member orgs; broken by any IC action there — interaction or fresh heat);
**bribe** (`attempt_bribe` — coin sink scaled by heat, `perform_check`-banded;
botch mints a `bribery` crime); **pardon** (`pardon_persona` — magistrate office
or org leadership of the enforcing society; `PardonGrant` audit + public feed
item); **wanted visibility** (`wanted_rows_for_area` — at/above
`WANTED_VALUE_FLOOR` the warrant flips public: tier + presented name + crime
kinds, never numbers; `GET /api/justice/wanted/` also carries the area's
awaiting-trial `held` list — public record, the help-the-accused discovery
seam — and `viewer_can_pardon` for the lord's-grant control gate; the room
hub payload (`_get_hub`, flows room_state serializer) exposes `area_id` so
the frontend `WantedBoard` renders at notice boards/criers, and `CrimeTab`
shows the captive's own case + stand-trial control via `GET
/api/justice/my-case/`).
Pipeline (#2378, `justice/pipeline.py`): guard pressure is **event-driven rolls
against active public play** — the trigger ladder (`maybe_guard_encounter`) fires
on NPC transactions at wanted, any public interaction at hunted, room arrival at
max (hooks: `dispatch_offer_effect`, the interaction seam, `Character.at_post_move`;
never offline, never private rooms). Evasion check → escape / seen (+heat) /
captured (`resolve_guard_encounter`); capture brigs via captivity and opens a
`JusticeCase`. **The trial waits on the captive** (`initiate_trial` — the accused's
argument check, nobody prosecutes); others can only help
(`submit_exculpatory` — threshold releases outright; manufactured evidence
exposed backfires on the SUBMITTER). Sentences scale with prosecution weight
(fine/brig/humiliation/exile), a society's `SentenceLadderRung` can override the
kind on repeat offenses (`ARENA_TRIAL` seeded but INERT pending the combat
substrate); **the lethal wall holds** (ADR-0023):
`PlayerData.lethal_consequences_opt_in` + an exhausted case (`failed_outs`)
gate PC execution — NPCs may hang; a non-opted PC's terminal instead lands
BANISHMENT, the non-lethal terminal ADR-0233 adds (amends ADR-0023's scope
note, doesn't supersede it).

**Sentence enforcement (#2378, `justice/sentences.py`):** `schedule_sentence`
dispatches a TRIED case's verdict to its enforcement path; `sentence_sweep_tick`
is the daily cron (`justice.sentence_sweep`) that serves matured BRIG_TERM
releases and carries out (or voids, on rescue/pardon) due terminal sentences.
EXILE mints an `ExileDecree` + floors/holds heat at `pin_heat_for_decree`
(shared with terminal BANISHMENT) and ejects to `Area.exile_destination`
(`eject`, null-safe); returning under an active decree mints its own
`breach-of-exile` CrimeKind heat (`pipeline._mint_breach_heat`) and forces a
near-auto-botch evasion roll unless magically concealed (`is_magically_concealed`
— seam, always False today, TehomCD's detection substrate). CONFISCATION seizes
carried goods into the area's Brig room (`room_features.brig_services
.find_brig_for_area`/`brig_has_capacity` — also the capture-time custody route,
promoted from #1862) or falls back to a double-rate fine. HUMILIATION applies a
clamped deed-prestige hit (`apply_humiliation`, mechanics-only — Apostate authors
the real copy), persisted onto `JusticeCase.humiliation_prestige_hit`. **Two-layered
humiliation (#2378 follow-up, ADR-0235):** a PERMANENT physical brand
(`mint_humiliation_brand` — documented no-op seam, scar substrate, TehomCD's
domain) atop a TEMPORARY reputational layer (the prestige hit + a persona-scoped
examine/profile explanation, `active_humiliation_mark` → `PersonaSerializer
.humiliation_mark`) that fades at `HUMILIATION_TERM_DAYS`, restored by
`sentence_sweep_tick`'s `_sweep_humiliation_restores` leg (ADR-0081 "automatic
gain" nuance addressed in ADR-0235 — it's a reversal of the sweep's own earlier
automatic loss, not new value). `active_public_marks(area)` derives the wanted
board's public record (no stored row) from live humiliations/decrees/pending
terminals, surfaced on `GET /api/justice/wanted/`'s `records` field and `GET
/api/justice/my-case/`'s sentence/countdown fields; a sentenced verdict also
fires a `tidings` VERDICT feed item. `justice/notifications.py`:
`notify_verdict`/`notify_verdict_safely` deliver a verdict/carried-out/voided
notice (three DISTINCT bodies — a voided terminal never re-sends
sentence-affirming copy) to the case's reachable audience (accused + exculpatory
submitters — accusers/victims deliberately out of scope, ratified #2378
follow-up: broader reach lives in the area-scoped public record instead, never a
direct push); `notify_brig_visitation` OOC-adverts a served brig term to the
accused's active friends. Public records are permanent IC history — removed
only via pardon/exoneration (ratified #2378 follow-up, ADR-0235).

- **Models:** `CrimeKind` (normalized vocabulary; **content rule: no sexual crimes,
  ever**), `AreaLaw` (`heat_weight` posture + `exempts`), `DeedCrimeTag`
  (→ `LegendEntry`), `CharacterCrimeNote` (→ `CharacterSheet` × `CrimeKind` + a note: the
  crime Jailbird's card asked the player to name at Final Touches, written by creation's
  finalize, staff-only, no heat and no deed tag, #4846), `PersonaHeat` (persona × area × enforcing society;
  `pinned_until` — decay-exempt exile-pin hold, #2378), `HeatSource`
  (allegation provenance — false accusations are emergent, never flagged),
  `AccusationCrimeClaim` (→ `secrets.Secret` — the frame-job→heat bridge; `real_deed`
  null = wild L2, set = L3 frame for a real crime; `retracted_at` set by
  nullification, #1825), `CrimeEvidence` (physical evidence a crime-tagged deed
  left at its scene; → `items.ItemInstance` when gathered; states
  AT_SCENE→GATHERED→TAMPERING→OFF_GRID→PRODUCED/DISPOSED), `FrameJobDetails`
  (FRAME_JOB Project payload), `AccusationNullification` (proven-fabrication
  record + the authorship secret), `DenounceRecord` (once-only backfire guard),
  `ExileDecree` (persona × area × society banishment; `ends_at` null = permanent,
  #2378), `SentenceLadderRung` (per-society escalation step keyed on
  `(society, level)`, matched against `failed_outs - 1`, #2378),
  `WitnessReactionTarget` (`scenes.ReactionWindow` O2O sidecar for the WITNESS reaction
  kind, `legend_entry` FK to the public act bystanders react to, #2987;
  `checks.ConsequenceEffect.crime_kinds` is the authored M2M that makes a
  `LEGEND_AWARD` deed born crime-tagged, the seam that opens the window); `JusticeCase`
  gains `sentence_ends_at`/`terminal_due_at`/`terminal_carried_out_at` (#2378) and
  `humiliation_prestige_hit` (#2378 follow-up — the exact restorable hit);
  `areas.Area` gains `exile_destination` (RoomProfile the banished are ejected to,
  #2378)
- **Key functions (`world/justice/services.py`):** `law_for`, `enforcing_society_for`,
  `accrue_heat`, `accrue_for_deed_knowledge` (evidence-disposal dampener), `heat_for`,
  `associate_heat`, `report_witnessed_crime` (the shared report core: `accrue_heat` +
  a reputation sting; called by both `crime_watch.flag_crime` and the WITNESS
  reaction handler's "report" choice, #2987), `tag_deed_crimes` (+ evidence
  generation), `heat_decay_tick`
  (daily cron); accusation bridge (#1825): `record_accusation_crime`,
  `accrue_accusation_heat` (skips retracted claims), `file_criminal_accusation`
  (composes `secrets.mint_accusation` + claim + heat — justice→secrets, ADR-0010);
  counter-play (#1825): `evidence.generate_crime_evidence`/`gather_evidence`/
  `dispose_evidence`, `frame_jobs.start_frame_job`/`resolve_frame_job` (FRAME_JOB
  handler), `nullification.nullify_accusation`, `denounce.denounce_framer`,
  `case_file.has_local_authority`/`produce_case_evidence`/`examine_evidence`;
  sentence enforcement (`justice/sentences.py`, #2378): `schedule_sentence`,
  `sentence_sweep_tick`, `apply_exile`, `apply_confiscation`, `apply_humiliation`,
  `mint_humiliation_brand` (no-op seam, #2378 follow-up), `active_public_marks`,
  `active_humiliation_mark` (persona-scoped sibling, #2378 follow-up),
  `terminal_kind_for`, `pin_heat_for_decree`, `eject`, `is_magically_concealed`;
  seeds: `seeds.seed_placeholder_sentence_ladders`
  (Umbros/Inferna placeholder rungs, skips gracefully when a society is absent)
- **Writers:** deed-knowledge seam (`grant_deed_knowledge(room=…)`); mission report
  CRIME_WATCH sink (`missions.integrations.crime_watch.flag_crime` + the
  MOSTLY_ACCURATE dodge + masked-report association chance)
- **Surfaces (self-only):** room-desc tier line + `heat` on the room-state payload;
  safe-now relief line on movement; `sheet/crime` + web Crime tab over
  `GET /api/justice/heat/` (tiers only, never raw values; `PersonaHeatSerializer`
  also carries `society` id for the web Reputation tab's client-side join, #1446);
  public standing (#2378): the wanted board's `records` field (`PublicMarkSerializer`)
  and `GET /api/justice/my-case/` (`MyCaseSerializer` — `sentence_kind`,
  `sentence_amount`, `sentence_ends_at`, `terminal_due_at`, `failed_outs`) plus web
  sentence-countdown UI on the character sheet's Crime tab; examine/profile
  (#2378 follow-up): `PersonaViewSet`'s `PersonaSerializer.humiliation_mark`
  (`HumiliationMarkSerializer` — `kind`/`until`/neutral `explanation`), None once
  the term passes. Fix
  round (#2378 Task 7): `scenes` serializer identity leaks closed —
  `endorsee_sheet_id` and `dramatic_moment_tags`' sheet ids now gate behind the same
  reveal predicate as the rest of a masked persona's identity, so a disguised
  persona can no longer be unmasked through those two fields.
- **Source:** `src/world/justice/`
- **Details:** [justice.md](justice.md)

### Tidings / Public-reaction feed (#1450)
The pull/browse vector of the public-reaction "contextual center" (#1446) — recent public events
scoped to what a viewer's persona would have heard. **Modelless and greenfield-light:** there is no
feed table; the service aggregates two awareness M2Ms other apps already own.

- **No models.** `world.tidings` is a service + API app (no migrations).
- **Birthday digest (#2756):** `_birthday_items()` is a crier-scope-only source folded into
  `hub_feed_for_room` — upcoming celebrated birthdays (next 3 IC weeks) of Active-roster,
  alive, non-dormant characters, as `FeedItemKind.BIRTHDAY` rows. Merge-on-read like every
  other source. The enum also gained `PARDON`/`CRISIS` (fix-on-sight: those emitters
  previously bypassed the serializer's choices).
- **Key functions (`world/tidings/services.py`):** `public_feed_for_societies(society_ids, *,
  limit)` is the core read; `public_feed_for(persona, *, limit)` (viewer scope: union of
  `SocietyReputation` societies + `OrganizationMembership` orgs' societies) and
  `hub_feed_for_room(room, *, limit)` (civic-hub scope: `societies_for_area` ancestor walk) both
  delegate to it. Returns `PublicFeedItem` dataclasses (`kind` / `headline` / `subject` /
  `occurred_at` / `category`), newest first. The web is sent `PublicFeedItem.label` as
  `category` (the category, else the kind's words), so every page shows the server's words (#5796). Merges **deeds** (`societies.LegendEntry` filtered by
  `societies_aware`) + **scandals** (`secrets.Secret` filtered by `societies_exposed`). `category`
  is the authored scandal-category label — the first attached archetype named `*Scandal` (#1806).
- **Faces:** web `/api/tidings/feed/` (`PublicFeedView`, the acting character) → React `/tidings`
  page (`TidingsFeed`); telnet `tidings` / `tidings local` (`CmdTidings`). All converge on the one
  service. (Named *tidings*, not `gossip`/`news`: `gossip` is reserved for level-1-secret access,
  `news` for OOC game news; criers are NPCs.)
- **Civic-hub reader (#1450 final slice):** rooms carrying a `NOTICE_BOARD` or `TOWN_CRIER`
  `RoomFeatureKind` (see Room Features; `active_hub_feature(room_profile)` is the gate) surface the
  local slice: arrival echo of the two freshest items (`Room._echo_hub_tidings`), telnet
  `tidings local`, and a `hub` block on the `room_state` payload (`_get_hub` in
  `flows/service_functions/serializers/room_state.py`) rendered by the web `HubTidingsPanel`.
  Installing a Town Crier places a "Town Crier" `Functionary` in the room
  (`handle_town_crier_progression` → `place_functionary`). Kinds + the crier `NPCRole` seed via
  the `civic_hubs` cluster (`world/seeds/clusters.py`).
- **Source:** `src/world/tidings/`
- **Echo (push) vector — staff/GM gemits with reach (#1450), in `world.narrative`:**
  `broadcast_gemit` broadcasts a **hand-authored, verbatim** message (colour codes and all) to a
  `reach` — `GemitReach` ∈ GAME_WIDE / SPECIFIED; SPECIFIED carries any mix of
  `Gemit.reach_societies` / `reach_organizations` (societies and orgs are not exclusive). Audience =
  sessions whose **active persona** is a member of any target society/org (a TEMPORARY mask holds
  none, so the disguised fall out — by design). History is reach-scoped so a specified gemit never
  leaks to outsiders (staff see all).
  Faces: telnet `gemit` (`CmdGemit`, staff `perm(Admin)`) + web `POST /api/narrative/gemits/`.
### Command syntax (#5350, ADR-5350)

- **Inputs, forms and shared refusals:** an `Action` declares `inputs` (kinds in
  `src/actions/inputs/kinds.py`: `Target`, `Tool`, `Record`, `Choice`, `Number`, `Flag`, `Text`,
  with `many=True` and `Pair`) and `needs`; a command declares `forms`
  (`src/commands/syntax/forms.py`: `Form`, `Clause`, `parse_line`) and its usage lines are
  generated (`syntax/usage.py`). `bind_inputs` (`actions/inputs/binding.py`) finds each input
  through its `Shape` (`shapes.py`: `Present`, `PersonSeen`, `KnownFace`, `RealPerson`,
  `ItemSeen`, `ContainerInReach`, `OpponentInFight`, `NamedRow` and others), checks its
  `Requirement` (`requirements.py`: `HasCapability`, `HasWayOfPerceiving`, `HasProperty`, `Open`,
  `IsItem`), and refuses with the shared lines of `actions/errors.py` (`not_found`,
  `TARGET_INVALID_MESSAGE`, `TARGET_UNAVAILABLE_MESSAGE` plus a `RefusalReason`,
  `NOT_ABLE_MESSAGE`, `NOT_IN_ROOM_MESSAGE`; `cannot_now` in
  `actions/definitions/state_refusals.py`). Web keys: `kwarg_for_web`, `sent_as`, `text_keys`,
  `id_keys`, `object_id_keys`, `wire`, `label`, and the web's `labels` dict. A shape that cannot be
  read at this moment says why (`Shape.closed_to`), and `bind_inputs` refuses with that line before
  looking anything up. The fight's ally and foe shapes use it: with no round taking declarations
  the line is the maneuvers' own (`not_in_round_message`), never that the name was not found. An
  optional input with no default that was left out is not asked, so `rally` outside a fight still
  works, and `AnyFighter` (`taunt`, `use ... on`) says it only to somebody in a fight. The
  `command-forms`
  hook rejects a command with a `key` and no `forms`; a suppression carries its reason. Details:
  [command-syntax.md](command-syntax.md).

### Consent
OOC visibility groups and per-category social consent preferences for player-controlled
content sharing and social action targeting (#1141). Consent mutations are shared REGISTRY actions
so web and telnet converge on the same write path.

- **Refusable from NPCs (#4418):** `SocialConsentCategory.refusable_from_npcs` (inherited by
  `is_refusable_from_npcs()`; romantic is True, seeded and by migration 0251). A PC may
  refuse an NPC's action only in such a category; everything else is resist-only.
- **Models:** `ConsentGroup`, `ConsentGroupMember`, `VisibilityMixin` (abstract),
  `SocialConsentCategory` (NaturalKey on `key`; forms a **tree** via `parent` self-FK, #2170 —
  a player rule on a group or any group above it applies, nearest first; with none on the chain
  the group's **own** `default_mode` applies (#5412, ADR-5412-B); `ancestor_chain()` returns
  `[leaf, …, root]`),
  `SocialConsentPreference` (OneToOne on tenure),
  `SocialConsentCategoryRule` (preference + category + ConsentMode), `SocialConsentWhitelist`
  (owner_tenure / allowed_tenure / category), `SocialConsentBlacklist` (#1698 —
  owner_tenure / blocked_tenure / category; a row refuses in every mode, #5412)
- **ConsentMode (#1698):** `EVERYONE` / `ALL_BUT_BLACKLIST` / `FRIENDS_WHITELIST` (OOC friends via
  `scenes.Friendship`) / `RIVALS` (**mutual** hostile relationship labels since #3957:
  `relationships.services.mutual_hostile` — both sides hold an open Rival/Enemy/Nemesis
  label at Clandestine or Public under a still-open tenure, so the IC declaration IS the
  opt-in and a roster successor's inherited label opens nothing until re-declared.
  `scenes.Rivalry`, `RivalryViewSet`, `declare_rival`/`is_rival`, the telnet
  `rival`/`unrival`/`rivals` verbs and `RivalButton` are gone) / `ALLOWLIST`. Settable at
  any tree node; `CONSENT_MODE_GUIDANCE`
  + `consent_mode_guidance()` (constants) give the per-mode pros/cons copy the settings page /
  telnet `consent modes` / `GET /api/consent/categories/modes/` render (PLACEHOLDER, #2170).
  Onboarding: the "Terms of Engagement" tutorial side-step (tutor-offered, gated on T1;
  `world/seeds/game_content/tutorial.py`) walks a new player to the consent tree
- **Consent tree (#2170):** seed builds an **All Antagonism** root (`FRIENDS_WHITELIST`) with
  every detriment-capable category (`hostile`, `blackmail`, `drain`, `boon`, `manipulative`,
  `theft`, `receiving-stolen-goods`, `espionage`, `embezzlement`, `secret-investigation`)
  parented under it (`world/seeds/consent.py`). Since #5412 each group uses its own default:
  the social groups (`hostile`, `blackmail`, `drain`, `boon`, `manipulative`) seed to
  `ALL_BUT_BLACKLIST` and the rest stay `FRIENDS_WHITELIST` (the unseeded `theft_category()`
  fallback stays `ALLOWLIST`). `effective_consent_mode(pref, category)` is the shared walk-up
  (nearest rule wins, else the category's own default; ADR-0113 as amended by ADR-5412-B).
  `makeover_category()` (#2632, default `ALLOWLIST`, NOT under All Antagonism — friendly but
  body-autonomy) gates PC stylists applying cosmetic items to another character's real form
  (`use_item`'s pre-charge `_require_makeover_consent`; NPC targets never gate)
- **Key Methods:** `VisibilityMixin.is_visible_to()`, `_tenure_blocks_actor()` (thin delegator
  to `consent_blocks_targeting`, #1909), `decide_consent_block()` (takes `is_rival`),
  `effective_consent_mode()`. A target's settings close a social action through one persona
  decision, `social_action_closed_to_sender` / `social_actions_closed_to_sender`
  (`world/scenes/action_services.py`, #5412, ADR-5412-A), asked by `create_action_request`
  (`_refuse_closed_social_targets`), by `SocialConsentPrerequisite` (`actions/prerequisites.py`,
  so `Action.run()` agrees) and by the persona menu (`actions/persona_menu.py`, which drops a
  closed action without a word). The sender reads `<target> is not receptive.` whatever the
  cause (`not_receptive_refusal`). The decision reads the face each character is wearing, never
  the persona id a client names, and an identity hidden from the other character (an unseen
  mask or a named alter ego, by `identity_revealed_to_viewer`) reads the sender as a stranger.
  A blacklist row refuses in every mode. Framing and declared disfavor read the All Antagonism
  row (`ANTAGONISM_CATEGORY_KEY`), not Hostile. PvP opt-out is
  the duel-start gate only (#1698): `ChallengeAction` refuses opted-out
  (`_consent_blocked`) + blocked (`block_services.sheet_blocked_for_viewer`) challengers; since
  #5412 either cause gives the one `not_receptive_refusal` sentence and no Challenge menu item.
- **Key Functions:** `seed_social_consent_categories()` (`world/seeds/consent.py`),
  `make_default_categories()` (`world/consent/factories.py`)
- **Key Services:** `set_social_consent_preference()`,
  `set_social_consent_category_rule()`, `remove_social_consent_category_rule()`,
  `add_social_consent_whitelist()`, `remove_social_consent_whitelist()`,
  `add_social_consent_blacklist()`, `remove_social_consent_blacklist()` (#1698),
  `get_social_consent_summary()`, `consent_blocks_targeting(*, owner_tenure, category,
  actor_tenure)` (#1909/#2170 — the public single-tenure gate decision; resolves the effective
  mode by walking the category's ancestor chain, nearest rule wins else the root default),
  `effective_consent_mode(pref, category)` (#2170 — shared walk-up used by read surfaces),
  `consent_outcome(*, owner_tenure, category, actor_tenure) -> ConsentOutcome` (#4187 — the
  three-valued ALLOW / ASK / REFUSE decision; `consent_blocks_targeting` is its REFUSE face;
  ASK only for a category with `asks_before_acting`, today `makeover`),
  `theft_category()` (#1909; the unseeded fallback for the "theft" category, its own `ALLOWLIST` root; the seed puts `theft` under All Antagonism with its own Friends-and-whitelist default, #5412;
  `makeover_category()` was removed in #4187: the seed and the required-content sentinel own
  that row now)
  (`world/consent/services.py`)
- **Action Keys:** `set_social_consent_preference`, `set_social_consent_category_rule`,
  `add_social_consent_whitelist`, `remove_social_consent_whitelist`,
  `add_social_consent_blacklist`, `remove_social_consent_blacklist` (#1698)
  (`actions/definitions/consent_preferences.py`)
- **Telnet:** `consent` namespace (`commands/consent_preferences.py`) — `consent on|off`,
  `consent modes` (#2170 — per-mode pros/cons), `consent category <key>=<mode>`,
  `consent whitelist add|remove|list`, `consent blacklist add|remove|list` (#1698); plus
  `accept/<difficulty>` + `deny/blacklist` on the consent-response commands (`commands/consent.py`)
- **API:** `/api/consent/` — categories (read-only, now carry `parent` + `default_mode` +
  `asks_before_acting` for the tree; `GET /categories/modes/` returns the mode guidance rows,
  #2170; a `category-rules` write with `mode=ask` is rejected unless the category asks, #4187),
  preferences,
  category-rules, whitelist, blacklist (#1698); writes dispatch through the consent Actions via
  `dispatch_player_action()`
- **Pattern:** RosterTenure-based (player's tenure, not character); absent preference row and
  absent per-category rule fall through to the category's `default_mode` (#1909) — `EVERYONE`
  preserves the legacy allow-all default; a category like theft opts into default-deny
- **Integrates with:** actions (`ActionTemplate.consent_category` FK), roster (RosterTenure),
  codex (visibility), seed loader (`arx seed dev`)
- **Source:** `src/world/consent/`
- **Details:** [consent.md](consent.md)
### Progression
XP, kudos, development points, and unlock system. Contains the most explicit prerequisite framework.

- **Models:** `ExperiencePointsData`, `XPTransaction`, `CharacterXP`, `DevelopmentPoints`, `DevelopmentTransaction`, `DevelopmentCostConfig` (singleton: the one geometric development cost curve, `services/dev_cost.py` `dp_cost_for_step` / `dp_cost_for_band` / `cumulative_dp_for_level`, #5093), `KudosPointsData`, `KudosTransaction`, `CharacterUnlock`, `XPCostChart`, `XPCostEntry`, `CharacterPathHistory`, `PathIntent` (player's declared next-path preference — one per character sheet; FK to `CharacterSheet` + `Path`), `KudosDifficultyWeight` (staff-tunable band→multiplier for good-sport kudos; one row per `DifficultyChoice`), `WeeklySocialEngagement` (per-account weekly pending-kudos accumulator; `pending_points`, `granted`, `game_week` FK; `distinct_initiators` is a derived property counting child rows), `WeeklyEngagementInitiator` (child row recording each unique initiator toward a ledger; `UniqueConstraint(ledger, initiator_account)`),
  **Class-Level Advancement (#1352):** `AbstractClassLevelAdvancement` (abstract base shared by `ClassLevelAdvancement` and `AudereMajoraCrossing`; carries `scene`, `declaration_interaction`, `level_before`, `level_after`, `created_at`), `ClassLevelAdvancement` (within-tier Durance receipt — `character_sheet`, `character_class`, `officiant`, `ritual`, `witnesses` M2M → `scenes.Persona`),
  **Training Site (#1700):** `DuranceTrainingSite` (room + trainer-of-record pair; enables site-convened sessions — `room_profile` FK → `RoomProfile`, `officiant` FK → `CharacterSheet`, `training_path` FK → `Path` (nullable), `is_active`; unique `(room_profile, officiant)`),
  **Maturation Points (#2756, ADR-0172; milestones retuned by #3635 to `MATURATION_MILESTONES` = 24, 27, 30, 34, 38, 42, 47, 52, 58, 64, 75, none after; `next_milestone_year` null past 75; since #4124 milestones at or below `CharacterSheet.maturation_floor`, the creation age, never bank, so a new character arrives with none; starting under 21 costs `UNDERAGE_CG_POINT_COST` in the CG breakdown):** `MaturationStatCap` (admin "Band caps": authored per-`PathStage` stat cap, seeded 50/60/110/160/210/250 (stored units, restated x10 by #5091) per the #3001 ruling — `seed_maturation_stat_caps` in `progression/seeds.py`, previously never authored; plus the nullable `skill_cap` (#4585, stored units since #5091, blank = no cap, unseeded) read by `skill_cap_for` and enforced on every skill raise path, see skills.md "Band skill cap") + `MaturationSpend` (sheet FK, trait FK, `milestone_year`, `is_active` — active iff `milestone_year <= sheet.matured_years`; unique per (sheet, milestone_year)). Services in `progression/services/maturation.py`: `milestone_count` / `available_points` / `spend_maturation_point` (+1 stat point = +10 stored, `STAT_POINT_VALUE`, stage-capped; caps are authored in stored units and compared directly, ADR-5091) / `sync_maturation_spends` (reversal deactivates, re-aging reactivates — every `matured_years` writer outside the birthday tick must call it). Both writers also stamp a `traits.CharacterTraitChange` row (`source=MATURATION`, #3055) for each ±1 stat point they apply

  **Level Stat Points (#3001, ADR-0205):** `LevelStatPointSpend` (sheet FK, trait FK, `level_granted` 2..N, `is_active`; unique per (sheet, level_granted)) — one point per class level past the first, balance derived (`level − 1` minus active spends, no grant hook). Services in `progression/services/stat_points.py`: `stat_points_earned` / `available_stat_points` / `spend_level_stat_point` (same `MaturationStatCap` stage cap) / `sync_level_stat_point_spends` (called from `apply_class_level_advance` so reversals refund). Both writers stamp `traits.CharacterTraitChange` rows (`source=LEVEL_STAT_POINT`, #3055). API: `GET /api/character-sheets/{id}/stat-points/` + `POST .../spend-stat-point/`; frontend `StatPointPanel` beside `MaturationPanel`
- **Unlock Requirements** (all have `is_met_by_character(character) -> tuple[bool, str]`):
  - `TraitRequirement` — checks CharacterTraitValue
  - `LevelRequirement` — checks character_class_levels
  - `ClassLevelRequirement` — checks specific class level
  - `MultiClassRequirement` — multiple class levels
  - `TierRequirement` — tier 1 vs tier 2
  - `AchievementRequirement` — checks `CharacterAchievement` for a granted `Achievement`
  - `RelationshipRequirement` — counts the character's own active **sides** that hold an open
    label and have claimed `tier >= minimum_tier`, optionally narrowed to one `required_type`
    (FK to `RelationshipType`, null = any), against `minimum_count`. The count is
    `.values("relationship_id").distinct()`, so two labels on one side count once: the gate
    is "N ties", never "N labels" (#2116, retargeted #3957)
  - `ItemRequirement` — possession-only check of a physical touchstone/trophy item, template or touchstone mode (#1859)
  - `CodexKnowledgeRequirement` — checks `CharacterCodexKnowledge` at `KNOWN` status for a specific `CodexEntry`; gates Path selection behind codex knowledge (#2603)
  - `GiftHeldRequirement` (#4097): holds a gift; named is lineage-aware, blank means any held gift
  - `TechniqueKnownRequirement` (#4097): already knows a specific technique; the row `world.magic.services.technique_prerequisites.prerequisite_technique_ids` walks to build the thread-carry closure (see `docs/systems/magic.md`'s "Thread Carry" section)
  - **Technique learning gate (#4097):** `AbstractUnlockRequirement` grew a fourth polymorphic target, `technique`, so any requirement type can gate learning a `Technique` directly (not just a class-level/thread-crossing/path unlock); `LegendRequirement`/`ItemRequirement` reject it. A fifth target, `thread_perk` (#4458), gates buying a thread perk (`check_requirements_for_thread_perk`; every kind accepts it, and `exclude_unmet_requirements(character, candidates, target_field)` is the batched filter). `concrete_requirement_types()` (below) replaced a hand-maintained requirement-type list with discovery over `apps.get_models()`, so a new type is picked up the moment its model is defined
- **Key Functions:**
  - `check_requirements_for_unlock(character, unlock) -> tuple[bool, list[str]]`
  - `check_requirements_for_technique(character, technique) -> tuple[bool, list[str]]` (#4097): the technique-learning-gate checker; called by `world.magic.services.gift_acquisition.charge_and_learn`, which raises `TechniqueRequirementsNotMet` on failure
  - `check_requirements_for_thread_perk(character, perk) -> tuple[bool, list[str]]` (#4458): the thread-perk-buying-gate checker; called by `world.magic.services.perks.buy_thread_perk`, which raises `PerkRequirementsUnmet` on failure
  - `concrete_requirement_types() -> list[type[AbstractUnlockRequirement]]` (#4097): every concrete requirement subclass, discovered rather than hand-listed; shared by every `_check_requirements` caller
  - `get_available_unlocks_for_character(character) -> AvailableUnlocks`
  - `ExperiencePointsData.can_spend(amount) -> bool`
  - `CharacterXP.can_spend(amount) -> bool` — a locked (CG) pool only; a `transferable=True` row is an attribution ledger, not a pool (#3748)
  - `award_xp(account, amount, ..., *, character) -> XPTransaction` (`services.awards`) — `character` is keyword-only with no default; `None` only for an award no character earned (#3748)
  - `spend_xp_for_character(sheet, amount, description, *, reason, gm) -> XPTransaction | None` (`services.xp_ledger`) — **the seam every XP purchase debits through** (class levels, skill breakthroughs, gift and thread-weaving unlocks, distinction sheet changes); raises `InsufficientXPError` / `NoAccountForCharacterError` (#3748, ADR-0288)
  - `character_xp_ledger(sheet) -> CharacterXPLedger` (`selectors.py`, #3748) — lifetime `earned`/`spent`/`locked` for one character; read by the sheet panel, the admin, and the death-kudos cap (ADR-0131)
  - `current_path_for_character(character) -> Path | None` (`selectors.py`) — returns the character's most-recent `CharacterPathHistory` path
  - `next_path_options(character) -> list[Path]` (`selectors.py`) — returns active child paths of the current path (or all top-level paths if no current path); used by `PathOptionsView`
  - `eligible_advanced_paths_for(sheet) -> list[Path]` (`selectors.py`, #1700) — active child paths at the next level's stage (for the semi-crossing resolver); empty when not at a stage boundary
  - `resolve_advanced_path_by_name(sheet, name) -> Path | None` (`selectors.py`, #1700) — case-insensitive name match against `eligible_advanced_paths_for`
- **API Endpoints (progression):**
  - `GET /api/progression/path-options/` — current path + selectable next paths (character via `X-Character-ID` header) → `PathOptions` schema; transition-generic, reused beyond any single transition type
  - `GET /api/progression/path-intent/` — declared `PathIntent` or `null` (character via `X-Character-ID` header)
  - `PUT /api/progression/path-intent/` — declare a path intent; body `{ path_id }` (character via `X-Character-ID` header)
  - `DELETE /api/progression/path-intent/` — clear declared intent (character via `X-Character-ID` header)
  - `GET /api/progression/unlocks/` — purchasable unlocks for the played character; paginated, filterable by `unlock_type` (`class_level` / `thread_xp_lock` / `skill_breakthrough`, #2115)
  - `POST /api/progression/unlocks/purchase/` — buy a `class_level`, `thread_xp_lock`, or `skill_breakthrough` unlock with XP; dispatches `PurchaseUnlockAction`
  - `GET /api/progression/durance/status/` — Durance readiness hub for the played character; mirrors telnet `durance status` exactly (#3045)
  - `POST /api/progression/durance/convene/` — open a site-convened Durance session at the played character's room; calls `convene_durance_at_site` directly, not a dispatch seam (#3045)
  - `GET /api/character-sheets/{id}/xp-ledger/` — what this character earned and what was spent on them (`{earned, spent, locked}`); owner-only. On the sheet viewset, not `/api/progression/`, because the question is per-character (#3748)
  - `GET`/`POST`/`PATCH`/`DELETE /api/skills/training-allocations/` — deliberate skill training allocations (`world.skills`, `TrainingAllocationViewSet`); dispatches `ManageTrainingAction`
- **Web Advancement tab (#3045):** `frontend/src/progression/components/advancement/` —
  `AdvancementTab` (mounted on `CharacterSheetPage`, own-sheet + active-puppet gated) hosts
  `BreakthroughsCard` / `ClassUnlocksCard` (both over the Unlock Shop above) / `TrainingCard`
  (over `TrainingAllocationViewSet`) / `DuranceCard` (over the Durance endpoints above, joining
  via the existing `RitualSessionViewSet.accept`, now auto-firing a site-convened session to
  match telnet's `ritual join` — see `docs/systems/progression.md`). Closed the "every SPEND
  path was telnet-only" gap; `RandomScenePanel` (earn-path, previously built-but-orphaned) now
  mounts on `XpKudosPage` instead.
- **Nominations (#3738, ADR-0286):** `Nomination` (`models/nominations.py`) replaced `WeeklyVote`/`WeeklyVoteBudget`:
  an OOC act by the account off a pose or public journal from the current week the nominator could
  see; one per account per nominee per week however many pieces cited; no budget; invisible to the
  nominee. A row names the face that was read (#5403). `services/nominations.py` (`nominate`, `withdraw_nomination`, `nominations_by_account`,
  `has_nominated`), `services/nomination_processing.py` (`stepped_xp`, `process_weekly_nominations`,
  `weekly_nomination_processing_task` on the weekly rollover: four paths, one stepped curve),
  `NominationViewSet` at `/api/progression/nominations/`. Frontend `NominateButton` + `NominationsPanel`.
- **Actions:**
  - `PurchaseUnlockAction` (`registry_key="purchase_unlock"`) — shared unlock purchase path for web and telnet
  - `ClaimKudosAction` (`registry_key="claim_kudos"`) — kudos→XP conversion; shared by web and telnet (#1348)
  - `NominateAction` / `WithdrawNominationAction` (`"nominate"` / `"withdraw_nomination"`) — nominating a character for good RP off a pose or journal (#1348 seam, #3738 replaced the vote budget)
  - `ClaimRandomSceneAction` / `RerollRandomSceneAction` (`"claim_random_scene"` / `"reroll_random_scene"`) — weekly random-scene bounty claims/rerolls (#1348)
  - `SetPathIntentAction` / `ClearPathIntentAction` (`"set_path_intent"` / `"clear_path_intent"`) — declare/clear preferred next path for Audere Majora (#1348)
- **New service module (#1348):** `world.progression.services.path_intent` — `set_path_intent(sheet, path)` / `clear_path_intent(sheet)`; single seam for `PathIntentViewSet` + `durance intent`
- **Telnet Commands:** `progression unlocks`, `progression unlock class=<id>`, `progression unlock thread=<id> level=<n>` (in `commands/progression.py`);
  `kudos`, `nominate`, `rscene` (alias `randomscene`) (in `commands/progression_rewards.py`, #1348, #3738);
  `durance [status|intent|convene]` (in `commands/durance.py`, #1700)
- **`award_kudos` real-time push + privacy guard (#2161):** every `award_kudos` call
  schedules `notify_kudos_received` via `transaction.on_commit`, pushing a `kudos_received`
  WS frame (amount/source_category/description) to the recipient's connected sessions —
  central to the service, not per-caller, so GM awards, writeup kudos, and
  the social-engagement roll below all get the toast for free. `KudosTransactionSerializer`
  no longer exposes `awarded_by`/`awarded_by_name` to the recipient (ADR-0033 structural
  guard — the awarder's identity never leaks to the person they kudos'd).
- **Good-sport kudos accrual:**
  - `accrue(account, initiator_account, points) -> WeeklySocialEngagement` (`services/engagement.py`) — adds points to the weekly pending ledger; tracks `WeeklyEngagementInitiator` rows for distinct-initiator anti-farm; resets stale ledgers lazily on the game-week boundary.
  - `grant_social_engagement_kudos() -> int` (`services/engagement.py`) — called at weekly rollover; for each ungranted ledger with `engagement_events > 0`, rolls the diminishing-chance curve once per event (`_roll_good_sport_points`, guaranteed first point, capped at `GOOD_SPORT_WEEKLY_CAP`) and awards kudos via `award_kudos` when the roll yields > 0; every ledger is marked `granted=True` regardless of the rolled amount. There is no distinct-initiator floor — `distinct_initiators` (from `WeeklyEngagementInitiator` rows) is tracked on the ledger but not read by this function. Requires the `"social_engagement"` `KudosSourceCategory` to exist (seeded by the "kudos" cluster, #2026) or it logs a warning and no-ops.
  - `KudosDifficultyWeight.weight_for(band) -> Decimal` — returns configured multiplier for the difficulty band; falls back to `Decimal("1.0")` when no row exists.
- **Class-level advancement spine (#1352 — `services/advancement.py`):**
  - `primary_class_level(character) -> CharacterClassLevel | None` — primary (or highest-level) class level row; None when absent.
  - `apply_class_level_advance(sheet, *, level_after) -> None` — shared level-write + cache invalidation; no receipt, no scene side-effects. Called by both `cross_threshold` and the Durance service.
  - `assert_can_officiate(*, officiant_sheet, inductee_sheet, target_level) -> None` — raises `OfficiantIneligibleError` when level gate or Path-lineage gate fails.
  - `advance_class_level_via_session(*, session) -> list[ClassLevelAdvancement]` — `fire_session` dispatch target for the Ritual of the Durance; advances each ACCEPTED inductee, posts their testament pose, records witnesses, writes receipts.
  - `convene_durance_at_site(*, inductee_sheet, room) -> RitualSession` (#1700) — drafts a Durance session using the room's `DuranceTrainingSite` trainer as initiator; raises `NoDuranceSiteError` when no eligible site is present.
- **Advancement exceptions (`exceptions.py`):** `ClassLevelAdvancementError` (base), `TierBoundaryRequiresCrossing`, `AdvancementRequirementsNotMet`, `AdvancementUnlockNotPurchasedError` (#2116 — missing `CharacterUnlock` purchase, an additional gate stacked alongside `AdvancementRequirementsNotMet`), `OfficiantIneligibleError`, `NoDuranceSiteError` (#1700) — all carry `user_message`.
- **Pattern:** `AbstractClassLevelRequirement` base class with polymorphic `is_met_by_character()` — extend this for new prerequisite types (society, relationship, etc.)
- **Integrates with:** traits (unlock requirements), classes (path unlocks), goals (XP rewards), magic (Audere Majora offer pre-selects from `PathIntent.intended_path_id` via `get_intended_path_id` on `PendingAudereMajoraOfferSerializer`; `advance_class_level_via_session` dispatched from `fire_session` on the Ritual of the Durance; `AudereMajoraCrossing` inherits `AbstractClassLevelAdvancement`), scenes (good-sport kudos accrued at consent; weekly grant via game-clock rollover)
- **Source:** `src/world/progression/`
- **Fixed XP, resonance and copper awards:** [Tuning fixed awards](progression.md#tuning-fixed-awards)
- **Details:** [progression.md](progression.md)

### Character Sheets
Character identity, appearance, demographics, and guise system.

- **Owner editing (#4418):** `can_edit_npc_sheet` (staff, or the GM who owns the story NPC)
  gates seven staff-edit actions (`staff-edit`, `-stats`, `-skills`, `-path`, `-magic`,
  `-magic-options`, `-options`); `can_staff_edit_sheet` stays staff-only.
- **Models:** `CharacterSheet`, `Profile` (bio + lineage, #1270; the three Actor's Sheet answers that replaced `personality` in #3621 were removed by #5381; `beginnings`, an M2M to `character_creation.Beginnings` through `ProfileBeginnings` (`source`, `note`, `gained_at`), every origin the character holds, #3775, ADR-0303), `ProfileBeginnings` (the through row; `source` is `character_creation`/`recovered_memory`/`past_life`, one `character_creation` row per profile), `CharacterEnemy` (the priced enemy, #3621, ADR-0279), `ProfileTextVersion`
  (#2631 — snapshot-on-write history for `ProfileTextField` prose; since #3988 every
  prose field: background, concept, real_concept, quote,
  obituary and the physical description (`CharacterSheet.additional_desc`, versioned on
  the true profile; `set_physical_description` writes through it): full text per version, stamped with IC datetime + active `stories.Era`;
  written ONLY through `services.update_profile_text`, which also captures the CG
  original on the first post-CG write; admin edits route through it via
  `ProfileAdmin.save_model`), `Heritage` (`first_appeared_ic`, #3663: nullable IC date
  the first of a heritage were born; `character_creation.services.age_bounds` caps CG
  age at the whole IC years since, floor 18 — Misbegotten 980 AS; `HeritageAdmin` sets
  it on production), `Gender`, `Pronouns`, `MoodOption`
- **Mood (#2994, #5614):** a character's mood is every feeling she carries, worked out by
  `mood_words(sheet)` (`magic/services/moods.py`) and never stored. `feel <mood>` declares one
  (`SetMoodAction`, key `set_mood`), `feel` alone lists them (`ListFeelingsAction`, `list_feelings`)
  and `feel clear` drops the free ones (`ClearMoodAction`, `clear_mood`). Silent by design: no room
  echo, no scene Interaction row, no look/appearance rendering. A feeling needs a running scene and
  ends with it. A word alone has no mechanical effect; a word declared with a reason lays a hidden
  condition (`MoodOption.condition`, `fatigue_category`) that kindles a resonance, see `magic.md`'s
  "A declared mood kindles". Owner/
  staff-only on `CharacterSheetSerializer`'s identity section; any other viewer learns it only on the
  scene's one look roll, in two ways that show the same words and depths: a study for mood (`study`
  with `purpose="mood"`, telnet `sense`, #5423), gated on a `skills.Specialization` named "Empathy"
  and raised by its value (a content gap that fails cleanly until the lore repo authors it), and a
  look with aura sight up (#5617). See
  `character_sheets.md`'s "Mood" section.
- **API:** `GET /api/character-sheets/{pk}/profile-text-versions/` — the prose-history
  timeline; staff see every version, the current player only those written since their
  own current tenure began (ADR-3988, amending #2631), everyone else an empty list;
  entries carry era/IC-date stamps + the applying request's reasoning caption.
  **Staff edit mode (#3988):** `PATCH .../staff-edit/` (any subset of the prose, identity
  scalars and identity choices; `services.staff_edit_sheet`, gated by
  `can_staff_edit_sheet`), `POST .../profile-text-versions/{version_id}/restore/`
  (`restore_profile_text_version`, a restore is a new version), `rename_character` (key,
  primary persona name and particled aliases together), `ensure_true_profile`; the sheet
  payload's `staff_edit` block (stored values, staff only); `GET
  /api/character-sheets/heritages/` for the picker. Group fit (#4229): the
  `staff-personas`, `staff-persona`, `staff-persona-remove`, `staff-titles`,
  `staff-title-remove`, `staff-noble-title`, `staff-tie-labels`, `staff-tie-label`,
  `staff-tie`, `staff-covenant-roles`, `staff-covenant-role`, `staff-mentor-bonds`,
  `staff-mentor-bond-end` and `staff-group-options` actions, written through
  `world.character_sheets.group_writer`. Table update requests stay limited to
  `PLAYER_REQUESTABLE_TEXT_FIELDS`.
- **Absence vocabulary (#2728 §5):** `CharacterSheet.objects` carries the single
  answer to "is this character absent?" — `.active()` (ACTIVE + ALIVE),
  `.dormant()` (its exact complement), `.claimable()` (delegates to
  `RosterEntryQuerySet.available_characters()`, never a second copy of the
  predicate), and `.inactive_at_least(tier)` (the DB-level twin of the
  `decay_tier` property, pinned to it by a parity test). Consumers ask these
  instead of each deriving absence from raw timestamps or flags — mothballing,
  the sanctum gates and applications previously used three different
  definitions. Derived, never stored: a stored tier would need maintaining on
  both the cron path and the login path. The manager is based on
  `SharedMemoryManager` (identity map preserved) but deliberately NOT
  `ArxSharedMemoryManager`, whose `cached_all()` is a footgun on a
  playerbase-scoped table.
- **State axes (#671, split #2728 §2):** `ActivityState` is OOC (is the player
  showing up); `LifecycleState` is IC (what is true in the fiction) — orthogonal
  by design. `LifecycleState.UNKNOWN` is separate from `CAPTURED`: captured means
  someone is holding them (the captivity system drives it), unknown means
  whereabouts are genuinely unknown and investigation can resolve it.
  `DecayTier.SHORT_INACTIVE` (30d) is named so it stops colliding with
  `ActivityState.INACTIVE` — a day-count tier and a swept flag are not the same
  thing.
- **Age axes (#2756, ADR-0172):** `matured_years` + `withered_years` +
  `aging_paused` + nullable `ic_birth_year` + `birthday_month`/`birthday_day`
  (celebrated date; Sleeper waking day — `Heritage.chronological_age_unknown`
  leaves the birth year null). Derived properties `biological_age` (= matured +
  withered), `apparent_age` (= biological; cosmetic overrides are free and live
  in the appearance layer), `chronological_age` (vs `get_ic_now()`, None =
  "Unknown"). Old `age`/`real_age`/`birthday` columns retired. Maturation
  Points live in progression; decline/Frailty/dying window live in vitals;
  the birthday digest lives in tidings. Sheet API: identity carries public
  `age` (apparent) + `birthday`, owner/staff-only `chronological_age`/
  `biological_age`/`withered_years`; owner actions `GET …/maturation/` +
  `POST …/spend-maturation-point/` (the character's present player and staff:
  `can_edit_character_sheet`, #5766).
- **The Reference Sheet (#3898):** the web sheet is an artist's reference sheet on the
  Folio system — a night plate (art, name + titles, concept, quote, two glance lines,
  the looks strip) over nine sections, six public (Gallery added by #4151) and three
  the owner alone reads (Knowledge, Estate, Growth). Friends moved to `/profile/friends`. Gating is
  render-or-vanish: a band a viewer may not read is absent, never an empty state.
  Payload additions: `looks` (#4151: every look the character may show, a picture
  with a saved 4:5 crop, at its cropped URL, with the `MoodOption` it shows),
  `viewer_is_friend` (the Gallery's NSFW veil), `plate_ink` (`PlateInk`, OOC chrome), `worn` (what the character has on,
  gated by the #2985 layer walk rather than a visibility tier), `mentors` (#1165
  Mentor's Vow bonds, owner and staff only), `domains` (#3901 — land the character's
  organizations hold, gated on active membership; owner and staff only), and `standing` +
  `covenants` (#3906 — org memberships and reputation off the presented persona, gated by
  the new `standing_visibility` field, which is the one visibility tier defaulting to
  FRIENDS rather than SELF; covenant roles are public). Standing and Covenant read the
  payload rather than the society/covenant-role endpoints, which answer only for the
  requester's own characters and so returned nothing to a visitor and everything on the
  account to an owner. Styles: `frontend/src/character_sheets/sheet.css` under
  `.refsheet`.
- **The Bonuses band (#5206):** the payload's `bonuses` (`_build_bonuses`, `BonusGroupEntry` /
  `BonusRowEntry` / `BonusSourceEntry` in `types.py`) lists every bonus total by kind and what
  gave it, built from `world.mechanics.bonuses.bonus_groups_for_sheet`. It is built only when
  the stats section shows, so it follows `stats_visibility`. `BonusesBand.tsx` draws it on the
  Sheet tab under Abilities. See `character_sheets.md` "The Bonuses band".
- **`compose_fullname(key, family_name)` (#5206):** the real full name, the family's name added
  only to a key that does not already end with it; the identity section and the
  character-creation waiting sheet both call it.
- **Integrates with:** roster (character management, `set_profile_picture` wears a look,
  `TenureMedia.look`), character_creation (sheet setup),
  gm (table update requests apply prose rewrites), stories (`Era` stamps),
  game_clock (chronological derivation + aging crons), progression (Maturation
  Points), vitals (Frailty decline, read as words on Physical), species (`eternal_youth`,
  `decline_start_age`), tidings (birthday digest), magic (`ThreadFilter.owner` narrows
  the thread list to one character), currency (the purse on Estate)
- **Source:** `src/world/character_sheets/`
- **Details:** [character_sheets.md](character_sheets.md)
### Character Creation
Multi-stage character creation flow with draft system. The rows finalize writes are public
services on a live sheet (`sheet_writers.py`, #4221), shared with staff edit mode; magic's are
`magic_writer.provision_magic` (#4224); kinship, estate and reputation's are
`estate_writer.py` (#4226).

- **A draft never expires.** It can be submitted and approved however long it has waited.
- **Models:** `CharacterDraft`, `StartingArea` (`crest_art` — nullable FK →
  `evennia_extensions.Media`, `SET_NULL`, #2408 — replaced a raw-URL field, gradient
  placeholder when unset), `Beginnings` (`art` — same `Media` FK shape, #2408; `prelude_mission`
  nullable FK → `missions.MissionTemplate`, #2470 — the Beginning's auto-granted first-hour Mission)
- **Key Functions:** Stage validation, draft progression, and at `finalize_character`
  `world.apartments.services.grant_for_beginnings` (#5819): a bedroom in the Beginning's
  apartment building, which becomes the character's home. No tenancy on the starting room.
- **Prelude mission auto-grant (#2470):** `_grant_prelude_mission()`
  (`world/character_creation/services.py`) — called from `finalize_character` right after
  the starting location is set. No-op when `draft.selected_beginnings.prelude_mission` is null;
  otherwise calls `world.missions.services.run.staff_assign_mission()` verbatim (no new
  missions-app surface). Deliberately NOT best-effort — a misconfigured template raises and rolls
  back the whole finalization transaction (a content-authoring bug, not contention).
- **First steps missions (placeholders, #5747, ADR-5747):** migration 0227 adds two missions
  whose every text is `[PLACEHOLDER]`. The first is the `prelude_mission` of each Beginning that
  had none: home, using the room, the Academy. The second, learning an anima ritual, is offered
  by the ritual teacher to a character who finished the first. It also adds a home room and an
  Academy room with exits to the starting room, and places the teacher. The home is one room
  everybody shares, with no tenants, until housing is designed. The Required content line
  `first-steps-placeholders` lists every row that still holds the mark.
- **Starting in Salvation (placeholders, ADR-5747):** migration 0233 gives each Beginning of the
  starting area "Salvation", except "The Blessed", a `starting_room_override` and a
  `prelude_mission` of its own: three rooms, one step in each, and an exit from the third into the
  placeholder Academy with no way back. Each step can also be taken at the Academy, for a
  character who walked out first. The teacher then offers the lesson mission.
- **Home after a starting city:** a `starting_room_override` is the character's `home` from
  approval. On the first arrival outside that city (the nearest area around the room that is a
  Barony or larger, and all that lies in it), `world.locations.services.leave_starting_city`, called by
  `Character.settle_into_room`, moves `home` to the fallback starting room, unless the character
  lives there by choice (`current_residence`). A room in no area does not count as outside.
- **Colors with a shade, a pattern or an Uncanny color (#5611, ADR-5611):** `DraftColoring`
  (one row per draft and color feature: the pick's exact shade, a pattern and the second
  color), written through `DraftColoringViewSet` (`/api/character-creation/draft-colorings/`)
  by `coloring.set_draft_coloring`, kept in line with the picks by
  `coloring.reconcile_colorings`, and turned into the character's natural coloring at
  finalize (`coloring.trait_colorings`, `sheet_writers.set_true_form_values`). The server
  names every color; see [character_creation.md](character_creation.md) and the Forms
  entry above.
- **The Path's magic check in creation (#5394, ADR-5394):** creation asks for no Anima Check and
  finalize writes no anima ritual (the character learns it from an NPC, #5603, or creates it from
  her sheet, #5210). The Path card
  names the stats and the skill the Path's magic check rolls (`PathSerializer.stats`, `skill`). The
  Path's skill starts at 10 (`PATH_SKILL_START`; `magic_training.path_skill`, `skill_start`,
  `training_capacity`, `magic_skill_ratings`; `constants.skill_headroom`), the training pool raises it, and
  `magic_training.skills` rows carry `base` beside `value`. The sheet and the waiting sheet carry
  `magic.magic_check` (`character_sheets.serializers.magic_check_section`). Staff Grant magic and
  the NPC powers form ask for no stat or skill.
- **Technique personalization (#4099, ADR-4099):** the Gift stage's "make it yours"
  panel (`GET drafts/{id}/personalization-options/`, `draft_data["technique_personalizations"]`,
  priced via the `"magic"` breakdown category) lets a player name, describe, price and
  early-form a chosen technique at creation. Full detail lives in `docs/systems/magic.md`'s
  "Technique personalization" section (service functions, models, visibility); the draft-side
  shapes are in `docs/systems/character_creation.md`'s "Magic (Gift/Technique Selection,
  #2426)" API section.
- **Seeded CG-world content (#1333):** `seed_character_creation_dev()` (`src/world/seeds/character_creation.py`) — the `"character_creation"` cluster; seeds the 12 stat Traits unconditionally, plus every `RosterType` shelf via `world.roster.seeds.ensure_rosters()` (#2728 — replaced two name-keyed `Roster.objects.get_or_create` calls that created duplicates of Active/Available while never creating Inactive, Frozen or Restricted at all), so `finalize_character` runs on a fresh DB. Species/Gender/HeightBand/Build/FormTrait family/Distinction family/CGExplanation are all `CONTENT_MODELS` (#2698, ADR-0168) — looked up via `authored_or_sample()` and invented only under `SEED_SAMPLE_CONTENT`; Realm/StartingArea/Beginnings/TarotCard/Path are open-ended world content gated behind the same flag. Part of `seed_dev_database()` (the admin "Load sane defaults" Big Button); surfaced in the superuser-only **Game Setup** hub.
- **Email notifications (#2162):** `world.character_creation.email_service.CGEmailService` —
  submission/approved/revisions-requested/denied notices, called (best-effort) from
  `submit_draft_for_review`/`approve_application`/`request_revisions`/`deny_application`.
  Extends `world.roster.email_service.EmailServiceBase` (split out of `RosterEmailService` in
  the same change so a sibling domain service can reuse `_send_email`/`_get_staff_emails`
  without subclassing `RosterEmailService` itself, whose approve/deny methods take a
  roster-specific `tenure` arg). See [character_creation.md](character_creation.md#email-notifications-2162).
- **Lineage stage: the beginning's route (#3617, #4395):** each beginning carries one
  `OriginTemplate` (its family route, formerly the "Upbringing" pick; since #4395
  assigned with the beginning by `services.route_for_beginning`/`assign_route` (saving one on the
  Upbringing Builder also gives it to the drafts that chose the beginning while it had none), never
  picked) with a CG point cost and a family path (claim a staff-authored family, name a
  new one, or none); a general write-in question never shows
  (`questionnaire.is_general_write_in`). Authoring recipes (a route, an orphan, a family with influence, a
  new `FamilyKind`, and more): [family-authoring-recipes.md](family-authoring-recipes.md);
  the design decisions: ADR-0268, ADR-0269.
- **Lineage stage: Family Templates and Vacancies (#3648, ADR-0273):**
  `OriginTemplate.family_templates` (M2M `HouseTemplate`, related_name
  `upbringings`) names which Family Template(s) the name path offers;
  `named_family_kind` is retired. `CharacterDraft.selected_vacancy`,
  `served_house`, and `resolve_family_template()` back the family block; the
  `GET .../vacancies/?draft=` endpoint (`vacancy_services.reachable_vacancies`)
  serves the open, priced Vacancy rows; `_bind_vacancy` (in
  `character_creation.services`) takes the Vacancy at finalize, before
  `_bind_kinship_node`. See [character_creation.md](character_creation.md)'s
  Lineage step section and [family-authoring-recipes.md](family-authoring-recipes.md)
  recipes 10-12.
- **Lineage stage: formative connections (#3660, ADR-0277):** an Upbringing
  prompt now has one of four `QuestionKind`s (text, pick, "pick a group", "name a
  person"); a group question ties the answer to a real `societies.Organization`
  (five `AnchorSource` rules: a pool, a named list, the same group as an earlier
  question, the served house, or the character's own family), tags when and what
  kind of tie it was, and may show only after an earlier question or only for one
  of its answers; an answer may grant a Distinction bundled free and seed the
  group's opinion at finalize. Staff author a whole route on one page, the
  Upbringing Builder (`src/web/admin/upbringing_builder/`); the character sheet's
  Origins panel (`OriginsSection.tsx`) shows the resulting ties, entity-linked and
  life-stage-tagged. See [character_creation.md](character_creation.md)'s "Question
  kinds and connections" subsection and ADR-0277.
- **Integrates with:** All character-related systems (traits, skills, magic, sheets)
- **The waiting sheet (#5206):** `sheet_preview.build_waiting_sheet(draft)` lays a submitted
  draft out in the in-game sheet's typed sections, reading only, plus the waiting page's own
  keys (`WaitingSheetPayload`). `GET /api/character-creation/drafts/{id}/sheet/`
  (`WaitingSheetSerializer`) serves it to the draft's account and staff while the
  application is in `sheet_preview.WAITING_STATUSES` (submitted, in review, revisions
  requested); anyone else gets 404. Finalize's writers gained read halves that finalize and
  the builder both call (`whisper_lines`, `planned_introductions`, `starting_locked_xp`,
  `origin_story_state_for`, `magic_writer.creation_affinity_base` / `creation_seed_amounts`,
  and outside the app `starting_grant_for`, `item_grants_for`, `starting_languages`,
  `species_gift_grants`, `creation_technique_forms`, `creation_next_perk`,
  `glimpse_nudged_shares`, `rounded_aura_shares`). `tests/test_waiting_sheet_parity.py`
  approves a full draft and compares the two sheets key by key. The page is
  `/characters/create/sheet` (`WaitingSheetPage.tsx`), linked "Review Sheet" from the Review
  stage. See character_creation.md "The waiting sheet".
- **Officially dead (#4396):** a Final Touches door names the established face the world meets
  while the character's own is believed dead (`draft_data.officially_dead`, `_write_officially_dead`:
  `create_persona` + `set_persona_profile` + `set_active_persona`, `believed_deceased` on the
  PRIMARY and the kin node); see `character_creation.md` "The Actor's Sheet".
- **Actor's Sheet (#3621, ADR-0279):** Final Touches holds the personality cards in one grid
  (#5381: `OfferChapter.PERSONALITY`; the three questions it once asked, `Profile.never_do`/
  `protect`/`fear`, are removed), likes and struggles, goals in one numbered list, one priced enemy
  (asked only of a draft holding a card whose `final_touches_prompt` is `enemy`, #5255, ADR-5255:
  `enemy_is_open`, `enemy_answer`; `character_creation/enemies.py`: `enemy_price`, `enemy_offers`, `resolve_enemy`;
  `BeginningEnemyOffer` rows; `CharacterEnemy` written at finalize with reputation and heat
  seeds and, since #3709, the picked `EnemyReason`; the degree's mark is a bundled offer line
  on `OfferChapter.ENEMY`) and The Introductions (white journals by `JournalKind`; Whispers
  lines as Level-1 secrets with gossip heat). See character_creation.md's "The Actor's Sheet".
- **Offers hang off the question and the reason (#3709, ADR-0282):** every chapter's offer line
  names its opener (an `EnemyReason` row or a marking
  degree on the enemy chapter; an `AppearanceSection` row on Appearance), the Beginning pins a
  first look (`OfferFirstLook`; its `preselected` flag is the beginning's suggested life, #4865:
  `offers.load_default_life` / `clear_life` behind the draft's `load-default-life` and
  `clear-life` actions), `offers_for` returns `opener_key`/`first_look`/`held`/
  `effect_line`, `degree_marks` replaces the retired `ENEMY_DEGREE_DISTINCTION_NAMES`, and the
  Distinction Builder's "Add from a table" (`web/admin/distinction_builder/paste.py`) lands new
  rows in bulk, additions only (an effect on a skill with no modifier target yet is not an
  error: the create step makes the target, #4820).
- **Import Data hub (#5001):** the admin header's Import Data button opens
  `web/admin/import_hub/` (`import_hub`): the table pastes (distinctions; place names,
  `place_names.py`, `culture | name | weight`, additions only, the production route for the
  realm place banks; a city grid, `grid.py`, `area`/`room`/`exit` rows, #5866), the JSON fixture upload (disaster recovery), the content-repo load. Pastes
  share `web/admin/paste_common.py` and `templates/admin/_paste_preview.html`; a superuser with
  no contributor is linked and credited on the spot. Details: `src/web/admin/CLAUDE.md`.
- **Distinctions are offered by CG chapter, not gated by a stage (#3675, ADR-0280):** the
  Distinctions stage is retired; `character_creation.DistinctionOffer` (`distinction`,
  `chapter` [`OfferChapter`: tradition_step/glimpse/lineage/appearance/personality/enemy/backgrounds/final_touches;
  a `personality` line, a card in the one grid on Final Touches, takes no opener, #5381],
  `arrives_as` [`OfferArrival`: choice/bundled/carried], `name`, `player_line`, exactly one opener
  of its chapter's kind [`schooling_line`/`glimpse_tag`/`origin_choice`/`enemy_reason`/
  `enemy_degree`/`appearance_section`/`beat`/`unlocked_by` (#4846: the Final Touches chapter, the card a draft must hold for the line to show; `Distinction.final_touches_prompt` is the optional question a held card asks there, `final_touches_prompts`), #3709], `first_look` [M2M `Beginnings` through
  `OfferFirstLook`, #3709]) is the one row that says where a distinction is shown, what opens
  it there and how it arrives, read by `world.character_creation
  .offers` (`offers_for`, `reconcile_offer_picks`, `visible_offers`). A
  tradition's slate line (`BeginningTradition.state`, `TraditionState`:
  SELF_TAUGHT/TEACHERS_GONE/LIVING_MASTERS) prints one of three staff-authored standard lines
  (`TraditionStateLine`, per-tradition `own_wording` override, never its own price) and, for
  LIVING_MASTERS (ranks 0-2) and TEACHERS_GONE (ranks 0-1, #4457), offers the standard schooling
  set (`SchoolingLine`, each granting a distinction at its rank, priced
  `grants.cost_per_rank * rank`, and granting the Tradition training points a draft spends on Magic skills, #4457, #4659). `OriginTemplate
  .closed_distinctions` names distinctions a route never offers, in any chapter; a closed one
  is absent for the player and named nowhere (#4979, ADR-4979). `GET
  /api/character-creation/drafts/{id}/offers/?chapter=<chapter>` returns
  `{"offers": [...], "terms": [...]}` for one chapter; `reconcile_offer_picks` runs after every
  draft PATCH, `select-tradition`, and once at the start of every finalize path. Four staff
  admin builders author this surface (Distinction Builder, tradition slate, the Upbringing
  Builder's per-answer offers + route closes, a `GlimpseTag` change-form inline), reachable
  from a Builders panel on the Authoring Workbench dashboard; see `src/web/admin/CLAUDE.md`.
  See [character_creation.md](character_creation.md)'s "Distinction offers" section and
  [distinctions.md](distinctions.md)'s "CG Integration".
- **Source:** `src/world/character_creation/`
- **Details:** [character_creation.md](character_creation.md)
### Market (#2066, standing gating #2995)
Two-tier commerce: capital market squares (NPC stock sinks + PC stalls of
unfinished wares w/ buyer finishing passes) and crafter shops (stations +
craft-as-service offers). The description belongs to the player; dual
provenance ("Crafted by X, Designed by Y"). A persona-bearing NPC seller
(`MarketStall.shopkeeper_persona` / `CraftingServiceOffer.crafter_persona`)
reads `NpcRegard` (#1717) at purchase time — a functionary service, not a
static shop: standing shifts price, gates reserved stock, and past a
hostile floor refuses service outright.

- **Models:** `MarketSquare`, `MarketStall` (host-org cuts,
  `shopkeeper_persona`), `StockListing` (`min_regard`), `WareListing`,
  `FinishingPass`, `CraftingServiceOffer` (`min_regard`), `MarketSale`;
  `ItemInstance.designer_*` pair (stamped only when that character writes
  text, #4512), `ItemInstance.dedicated_*` (who a piece was made for, permanent),
  `ItemLineage` (what a piece was worked from)
- **Services:** `world.items.market.services` — purchase_stock/list_ware/
  purchase_ware/finish_ware/set_service_offer/run_service_craft (offering
  crafter as skill source, done at the shop's own station wherever the crafter is, every
  refusal before the first payment #5757, regard-gated + regard-adjusted
  price; the buyer may write name, description and a dedication, #4512; the
  words and dedication rules live in `world.items.services.dedication` /
  `lineage`, the credits in `crafted_display.crafted_provenance_line`), dual_provenance_line, `_shopkeeper_regard`/`_regard_adjusted_price`/
  `_check_regard_gate` (`world.items.market.constants` bands/floor)
- **Surfaces:** 8 `market_*` REGISTRY actions; `/api/items/market-squares/`
  + `/service-offers/` + `/finishing-passes/` (read-only; directory advertises, execution requires
  visiting; regard-gated rows hidden per-viewer); web `/market` (`CommissionDialog`, the pieces waiting for a name); telnet
  `market` namespace; seeds cluster `market`
- **Source:** `src/world/items/market/`
- **Details:** [market.md](market.md)

### Trade (#2990)
Player<->player negotiated exchange: both sides stage items/coin, either side
restages until both confirm, atomic swap. Barter falls out for free; auction
is deferred to its own follow-up (not two-party-confirm shaped).

- **Models:** `TradeSession` (`CharacterSheet`-keyed, `PROPOSED`/`ACTIVE`/
  `COMPLETED`/`CANCELLED`, the face each side trades as (#5403), plain coin columns per side),
  `TradeItemStake`
- **Services:** `world.items.trade.services` — propose_trade/accept_trade/
  stake_item/unstake_item/set_coin_offer/confirm/cancel_trade/execute_trade
  (mirrors `resolve_crossing_offer`'s two-phase `select_for_update` shape;
  item relocation mirrors `give()`; coin via `currency.services.transfer`)
- **Surfaces:** 7 REGISTRY actions; `/api/items/trade-sessions/` (read-only,
  IC-scoped); the `trade_state` frame to both sides after each change (#5758); web:
  Trade in the menu on a name, `TradeWindow` on the game page with one `TradePanel`
  (two-column staging card) per open trade
- **Source:** `src/world/items/trade/`
- **Details:** [trade.md](trade.md)

### Tavern Games (#3292)
A pure social-fun coin sink: characters at a table in a social hub open a
curated coin-stakes dice game, ante in, roll, winner takes the pot, visible
to the room. Pure chance at MVP (no skill input); server-side `randint`.

- **Models:** `TavernGame` (`NaturalKeyMixin`, curated content, one row at
  MVP), `TavernGamblingConfig` (singleton, weekly loss cap), `GameSession`
  (place + game + escrowed pot, OPEN/RESOLVED/ABANDONED), `GameSeat`
  (ante_paid + nullable roll_result), `GamblingLossLedger`
  (character_sheet + game_week, mirrors `currency.PurseDrainWeek`)
- **Services:** `world.tavern_games.services` - open_session/join_session/
  roll/leave_session; ante is a currency sink into `GameSession.pot`, payout
  is a currency mint from the pot, refund on leaving before a roll; loss-cap refusal locks +
  bumps the week's ledger row in the same transaction as the ante sink;
  highest-roll resolve with whole-table re-roll on a tie; public POSE/OUTCOME
  narration via `world.scenes.interaction_services`
- **Surfaces:** 4 REGISTRY actions (`tavern_game_open`/`_join`/`_roll`/
  `_leave`); `/api/tavern-games/` (`games/` read-only catalog, `sessions/`
  read + open/join/roll/leave custom actions); telnet `wager` namespace; web
  Place-bar game widget; seeds cluster `tavern_games`
- **Source:** `src/world/tavern_games/`
- **Details:** [tavern-games.md](tavern-games.md)
- **Glossary:** `src/world/tavern_games/AGENT_GLOSSARY.md`

### Roster
Character lifecycle management with web-first applications and player anonymity.

- **Playing major NPCs (#4418, ADR-4418):** `StoryNPCSettings` (O2O on `RosterEntry`:
  `listed_on_npc_roster`, `lend_policy`, `borrow_audience`, `notes_for_player`,
  `is_template`) and `NPCLoan` (`roster_entry`, `borrower`, `offered_by`, nullable `scene`,
  `status` OFFERED/REQUESTED/ACTIVE/DECLINED/ENDED; one ACTIVE loan per entry).
  Owner is `RosterEntry.created_by_account`. Services: `npc_lending` (`offer_npc`,
  `request_borrow`, `answer_loan`, `end_loan`, `end_scene_loans`, `playable_entries`),
  `npc_copy` (`copy_npc_section`, `copy_npc_as_new`), `npc_placement`
  (`place_npc_in_scene`), `activity.is_story_npc` / `story_npc_sheet_ids` /
  `is_pvp_protected_victim`, and `activity.answers_for_itself` /
  `is_staff_held_story_npc` (#5439, ADR-5439: a story NPC a staff account holds is asked
  first as a player character is; the target-side test for consent prompts and settings). `Character.active_account` returns a lent NPC's borrower;
  minted NPCs carry the `can_play()` puppet lock (`server/conf/lockfuncs.py`). API:
  `/api/roster/npcs/` (list, detail/PATCH, `templates`, `borrow`, `offers`, `answer`,
  `regard`, `preferences`, `copy-section`, `copy-as-new`; `IsGMOrGuide`);
  `entries/mine/` rows add `loan`, `npc_notes`, `is_crowd_voice`. Actions: `offer_npc`,
  `take_back_npc`, `answer_npc_loan`, `request_npc_borrow`. Copy sources are own NPCs,
  staff templates and any listed NPC; notes copy only for the owner or staff. An NPC's
  owner reads its `entries/{id}/` and manages its gallery (any story NPC they own).
  `Scene.finish_scene` and `conclude_battle` both end the scene's loans. Who plays or owns is shown through
  `cast_list_services.player_names`. Details: [roster.md](roster.md)
- **Models:** `Roster`, `RosterEntry`, `RosterTenure`, `RosterApplication`, `PlayerMail`
- **Character slots (#3996, ADR-0317):** `services/slots.py` is the only counter —
  `character_slots(account)` / `assert_slot_available(...)` over tenures (not frozen or
  retired), open drafts and pending applications, one activity-requirement slot,
  staff exempt, `CHARACTER_SLOTS_BASELINE` + `PlayerData.extra_character_slots`. Roster
  vs original character is `RosterEntry.creation_provenance`; `freeze_character` /
  `release_tenure` free a slot behind `POST entries/{id}/freeze|thaw|give-up/`.
- **`Roster.roster_type` is the key (#2728):** a `RosterType` TextChoices
  (`ACTIVE`/`INACTIVE`/`AVAILABLE`/`RESTRICTED`/`FROZEN`/`PENDING`/`NPC` — PENDING and
  NPC were previously real shelves living outside the enum, matched on `name` text)
  is the unique, DB-`CheckConstraint`-enforced identity for a shelf; `name` is a
  free-text display label only, editable by staff without creating a second shelf.
  `world.roster.seeds.ensure_rosters()` is the single seeding path (idempotent,
  `get_or_create` on `roster_type`) — service functions look up a shelf via
  `Roster.objects.get(roster_type=...)`, never by calling `ensure_rosters()` at
  runtime (that function is seeding-only).
- **Activity + auto-release (#2728 §4/§6/§7):** `RosterEntry.activity_requirement` is
  **authored per character** (staff-editable), deliberately not on `Roster` — approval
  moves a character Available → Active, which would flatten a shelf-level value. It
  governs which signals count (HIGH = IC action + login; LOW = login only) and whether
  inactivity also *releases*; it no longer decides whether a character is swept at all.
  `sweep_activity_states` is **demotion-only**, scoped to the Active shelf (NPCs are
  excluded by shelf, not by a special case); promotion is event-driven via
  `mark_character_active` from `at_post_puppet`. Hiatus expiry runs after demotion so a
  lapsed vacation doesn't cost the character in the same tick. Release is narrower than
  the flag — HIGH/LOW released, NONE and OCs never — and ends the tenure rather than
  deleting it, so `RosterApplication.approve` can re-seat a returning player onto their
  own row instead of renumbering them as a second player.
- **Sweep cost is writes-only (#2728):** the cron's population is the whole active
  playerbase, so its per-character cost is what matters. It `select_related`s the shelf
  and `true_profile` and prefetches the tenures + player account via
  `Prefetch(..., to_attr="cached_tenures")` — `decay_tier` otherwise walks
  `roster_entry → current_tenure → player_data → account` per sheet.
  `RosterEntry.cached_tenures` reads `.all()` (an `order_by` on a related manager always
  re-queries, silently voiding a caller's prefetch; newest-first now lives in
  `RosterTenure.Meta.ordering`). Because `SharedMemoryModel` reuses instances, any bulk
  fill or tenure mutation must call `RosterEntry.invalidate_tenure_cache()` or the fill
  answers with a stale snapshot for the life of the process — `test_sweep_query_slope`
  guards both the slope and the cleanup.
- **`RosterApplication` uniqueness (#2162):** a PENDING-only `UniqueConstraint` on
  `(player_data, character)` (was a status-blind `unique_together`, which blocked
  re-applying for a character after denial/withdrawal, not duplicate submissions —
  those were always serializer-blocked). The create serializer catches the two-tab
  race `IntegrityError` and returns the existing `DUPLICATE_PENDING_APPLICATION`
  error code. `web.api.serializers.PendingApplicationSerializer` gained
  `character_id` (alongside `character_name`) so the frontend can match a pending
  application against `available_characters`.
- **Email service split (#2162):** `world.roster.email_service.EmailServiceBase` now
  hosts the shared `_send_email`/`_get_staff_emails` primitives, and `mail_text(html)` beside
  it makes the text part of every HTML mail (#5751); `RosterEmailService`
  extends it unchanged. `world.character_creation.email_service.CGEmailService`
  extends the same base — see Character Creation above.
- **OOC mail web surface (#2160, ADR-0226):** `PlayerMailViewSet` gained two actions —
  `POST /api/roster/mail/{id}/mark-read/` (idempotent, recipient-scoped via the queryset) and
  `GET /api/roster/mail/unread-count/` (unread + unarchived, across the requester's tenures).
  Sending mail fires `notify_mail_arrived` via `transaction.on_commit` (the
  `notify_battle_state_changed` pattern), pushing a new `WebsocketMessageType.MAIL_ARRIVED`
  (`src/web/webclient/message_types.py`) payload — `mail_id`/`sender_display`/`subject` only, no
  account identifiers. Frontend: in-scene "Message the player" quick-compose
  (`MessagePlayerDialog` pre-filling `ComposeMailForm`) from the character card, an
  `UnreadMailBadge` in the header, and a mark-read-on-open flow in `ReceivedMailList`. An
  unsent letter stays in the pose draft store (`useDraftStore`, this browser tab) until the
  server has taken it, it is emptied or the player signs out. While it is on its way each form
  that shows it is locked (`useSendMail`), and a refused one is still there. It belongs to the
  chosen sender, or to the character being played until a sender is chosen; a reply is kept with the letter it answers. No
  telnet mail command exists or is planned. PlayerMail is OOC between players; IC missives
  are the separate, built system in `world.messengers` (#3289, ADR-0226; see
  [missives.md](missives.md)).
- **Game invites (#2483):** `GameInvite` model + `GameInviteViewSet` for
  player-to-friend contextual invites. Any authenticated player may send one;
  `registration_open` is the only gate (#3182, #3726 — the `PlayerTrust`
  threshold that used to sit beside it refused every player, since nothing ever
  granted a trust level). Token-in-URL flow: inviter creates invite with a message
  → friend registers via `/register?invite=TOKEN` → claims on first login
  → invite annotates their first `DraftApplication.invited_via` FK → inviter
  gets a websocket push on submission. Services use the `game_invite` prefix
  (`create_game_invite`/`claim_game_invite`/`revoke_game_invite`) to avoid
  collision with `world/gm/services.py`'s `GMRosterInvite` functions. See
  ADR-0141. **Gated on `RegistrationConfig.registration_open` (#3182):** while
  registration is closed, `create_game_invite` and `claim_game_invite` raise
  `RegistrationClosedError` (403 at the API) and `resolve_invite` returns None
  (404) — a player invite is never a side door around the staff
  `AccountInvite` gate.
- **Staff application review queue (#3265):** `RosterApplicationViewSet`
  (`/api/roster/applications/`, staff-only via `CanApproveApplications` →
  `PlayerData.can_approve_applications()`) surfaces the review workflow the admin
  bulk actions previously gated alone. List/detail use the new
  `RosterApplicationListSerializer` and the (now-wired) pre-existing
  `RosterApplicationDetailSerializer`; `review` posts through the pre-existing
  `RosterApplicationApprovalSerializer` to `RosterApplication.approve()`/`.deny()`.
  `withdraw` is the one action for the player who applied, gated by `IsApplicant` (#5751).
  Fixed in the same change: `character_name` on both serializers now sources
  `character.character.db_key` (was `character.db_key`, one hop short of the
  `ObjectDB` - `character` here is the `CharacterSheet`, not the game object).
  Frontend: `/staff/roster-applications` (queue) + `/staff/roster-applications/:id`
  (detail, approve/deny), linked from the staff hub's "Roster Character
  Applications" card; the pre-existing hub card was retitled "Character
  Applications" to disambiguate from CG's DraftApplication queue.
- **Durable character selection (#3412 slice 1, ADR-0241):** `PlayerData.selected_entry`
  is the account's server-side "who am I browsing as" fact (state 2.5 — selected but
  not necessarily puppeting). Sole mutator `world.roster.services.selection.set_selected_entry`;
  sole reader for "who is this request acting as" `selection.selected_character(account)`
  (missions journal, NPC interactions, the persona reveal rule's web viewer since #4413;
  ADR-0260 says why not `request.user.puppet`), which reads the account's
  `cached_selected_entry` (one query per account per process);
  `POST /api/roster/entries/select/` + `selected_entry`/`selected_entry_id` on
  `GET /api/user/`. Zero lifecycle/session/puppeting side effects — selection is not
  presence. Frontend mirrors it in `gameSlice` and surfaces it as `SelectedCharacterChip`
  in `Header` — see [roster.md](roster.md)'s "Frontend: Selection Chrome" section for
  the full detail. **Per-tab browsing identity (#3479, ADR-0302):** the column is the
  default, not the only identity. Each browser tab keeps its own `RosterEntry` id in
  `sessionStorage` (`frontend/src/store/browsingIdentity.ts`, mirrored as
  `gameSlice.browsingEntryId`, read through `useBrowsingIdentity()`); the account
  refetch seeds an empty tab and never overwrites one. Every web request carries it as the
  `X-Character-ID` header `apiFetch` sets, and a view reads it as
  `ActingPersonaMixin.acting_persona` (`src/web/api/mixins.py`, #5593, ADR-5593: own
  characters only, 403 otherwise; no header falls back to the column). A character a
  page is about is named by `?character_sheet=` and guarded by `PlaysCatalogSheet`.
- **The Hall — logged-in home surface (#3412 slice 2, ADR-0245):** `GET
  /api/roster/entries/mine/` annotates `unread_narrative_count` per character (one
  aggregated JOIN/GROUP BY over unacknowledged `NarrativeMessageDelivery` rows, not
  per-row queries); `MyRosterEntrySerializer.get_unread_narrative_count` reads the
  annotation off `obj.__dict__` when present, falling back to a direct count on the
  unannotated `select`-endpoint path. Drives the "Characters" band's tidings
  `CountChip` on `/` — see [roster.md](roster.md)'s API Endpoints section. The same
  band (`CharactersBand`) carries an extra grid tile for a staff/GM account
  (`account.is_gm`/`is_staff`) — `GMSlot` (#3478), the Hall's GM onboarding/edit
  surface; see the GM section's "GM onboarding lives on the Hall" entry.
- **Presence is a server fact (#4321, ADR-4321):** `GET /api/roster/entries/mine/`
  also carries `session_count` and `room_name`, read from the sessions puppeting each
  character (`world.roster.services.presence`), and
  `POST /api/roster/entries/{id}/disconnect/` closes every session on the account's
  own character with the `quit` reason. The header chip, the Hall card and the world
  menu state presence through one client rule (`useCharacterPresence`: this tab's
  socket first, the server's count when it has none), so a second tab or device never
  says "Not in the world" about a character in a room; "Disconnect Character" offers
  "This connection" / "Every connection" only with a local socket and another session
  (`useDisconnectCharacter`). See [roster.md](roster.md)'s API Endpoints section.
- **The offscreen-act gate (#3412 slice 3, ADR-0246):** `MyRosterEntrySerializer` also
  exposes `lifecycle_state` (plain read-only `CharField` mirror of
  `CharacterSheet.lifecycle_state`, no annotation, no migration), letting the Hall's
  OffscreenActsPlate render world-voice refusal prose for a docked
  CAPTURED/DEAD/RETIRED/UNKNOWN character instead of the offscreen-act rows. The
  actual gate — `actions.offscreen_gate.offscreen_act_state` — runs server-side in
  `Action.check_availability()` for journal/goal/persona/proclamation acts; see the
  Actions section above and ADR-0246.
- **Integrates with:** accounts, character_sheets, scenes
- **Source:** `src/world/roster/`
- **Details:** [roster.md](roster.md)

### Kinship (#2062)
Person-node genealogy: typed parentage/union edges, truth-vs-public-record via
Secrets, souls with per-life-knowledge reincarnation chains, app-in slots/pools.

- **Models:** `Family` (`kind` FK `FamilyKind`, `influence`, #3617),
  `FamilyKind` (authored rows: Commoner, Noble, Crime, or any kind staff add;
  `styles_as_house`), `Kinsperson` (5 definition tiers; heredity stubs
  `species`/`power_band`, #2815; `believed_deceased` — the public record's
  belief about a death, independent of `is_deceased` the private truth,
  #3983; `is_missing` and `obituary`, the record's two further facts, #4239), `FamilyMembership`, `UnionKind`/`Union` (`is_betrothal` on the kind and `separated_at` on the union, #4870, with `kinship.betrothal_union_kind` and `separate_union`),
  `ParentageEdge` (6 kinds; step/in-law DERIVED; `is_ritual_invoker` marks the
  Tree of Souls dominant line), `KinspersonTraitValue` (lazily-pinned parent
  colors), `Soul`/`SoulIncarnation`, `KinSlotPool`; `Secret.subject_aware` delta
- **Enums:** `PowerBand` (Quiescent→Transcendent; null = assumed sub-Puissant)
- **Services:** `world.roster.services.kinship` — viewer-aware walks
  (`derive_relationship`, `family_tree_for`, `parents_of`...), writers
  (`record_parentage`/`record_union`/`record_incarnation`, memberships,
  `mint_from_pool`/`claim_appable_node`/`define_deferred`); `OMNISCIENT` sentinel.
  `world.roster.services.heredity` (#2815) — Parent Dominance:
  `derive_lines_for_child`/`derivable_species`/`allowed_trait_options` (#5605: the
  species' colors plus the parents', the one rule every color reader uses).
  `world.societies.houses.almanach.record_public_belief` (#3983) is the one
  writer of `believed_deceased` — a house's staff/service-placed retainer
  **household** (never a `FamilyMembership`) is a societies-side concept
  built alongside it; see `docs/systems/houses.md`'s Almanach de Catenys
  section.
- **Surfaces:** `families/` (+`has_open_positions`/`area_id` filters) +
  `families/:id/tree/` + `families/:id/slots/` REST — the same `FamilyViewSet`
  is also mounted at `/api/character-creation/families/` for CG; (#3003)
  `kin/tree/<character_id>/` (viewer-filtered graph payload for one character;
  since #4210 each node also carries `roster_entry_id`, the sheet route's id,
  beside `sheet_id`; since #4209 both tree payloads carry `house` (the gate
  shape), `realm_name`, and per node `full_name`/`short_name` from
  `houses.services.tree_names_for`, and `family_tree_for` reaches one hop
  past the name to a member's visible parents and children) +
  `kin/relationship/?a=&b=` (viewer-derived relationship
  label); (#4209) the family page `/families/:id`
  (`frontend/src/kinship/pages/FamilyPage.tsx`: gate, description, roll,
  tree, selected person, open seats; linked from the sheet's House row, the
  org house block's `family_id` and the realm hub's `family_id`); CG slot claim
  (draft `claimed_kin_slot/_pool`, `_bind_kinship_node` at finalize; FE
  `KinSlotPicker`; required on the claim path since #5130, ADR-5130: the list's
  `has_open_seat` via `open_seat_family_ids`, each seat's `head_relation` via
  `relations_to` and `houses.services.head_of_family`); CG invented parents
  (name and none paths only since #5130) (`second_parent_species` + draft_data
  names/genders → `_bind_invented_parents` + `_pin_heredity_back_inference` at
  finalize; FE `InventedParentsCard`); parent-aware
  `form-options/:species_id/?draft=` (inherited option groups + `is_required`);
  telnet `sheet/family`; staff admin. (#3003) Character-sheet FE:
  `KinshipPanel` (Kinship tab, `KinTreeGraph` + relationship readout). Seeds:
  cluster `kinship`
- **Consumed by:** #1884 recognition/succession law; #1985 estates (future);
  future child-generation spec (deferred, #2815)
- **Source:** `src/world/roster/models/families.py`, `services/kinship.py`,
  `services/heredity.py`
- **Details:** [kinship.md](kinship.md) · ADR-0097 · ADR-0173

### GM
Player-GM identity, tables, roster recruitment, and the trust ladder that caps what a
GM at a given level may author (#2000, ADR-0097).

- **Guides (#4418):** `GuideProfile` (O2O account, `granted_by`, `granted_at`, `is_active`,
  `display_name`: the public handle GMs see; never an account or character name). Staff
  grant it in admin (`GuideProfileAdmin` lists the NPCs a Guide plays and ends their loans).
  `GET /api/gm/guides/` (GMs and staff) lists active Guides by `display_name` for the GM
  choosing who to lend to. `IsGuidePrerequisite(or_gm=True)` gates answering and asking for
  loans; `is_guide` is in the account payload. A Guide gets no GM panel.
- **Models:** `GMProfile` (OneToOne account, `level: GMLevel`, `approved_at`/`approved_by`,
  `last_active_at` stub, `contact_times`/`ooc_info` freeform `TextField`s (#3478) —
  writable only through the GM's own `mine` endpoint below), `GMApplication` (freeform
  text, staff response, one PENDING
  per account), `GMTable` (a GM's working group; ACTIVE/ARCHIVED lifecycle; its
  `players/<sheet>/hooks/` action is the GM's read of a seated character's hooks and the truths
  under them, #4397, see Secrets), `GMTableMembership` (persona-pinned, soft-leave via
  `left_at`), `GMRosterInvite`
  (single-use recruitment code, public or private-with-email-match, 30-day default
  expiry), `GMLevelCap` (one row per `GMLevel`, staff-tunable: `max_beat_risk`
  (`RenownRisk`), `allow_custom_stakes`, `allow_global_scope_authoring`,
  `auto_clear_regional`, `max_story_areas`, `max_story_rooms_per_area`,
  `max_story_npcs`, `allow_item_rewards` (#3566 - gates ITEM-sink
  `StakeRewardLine` authoring, seeded `True` for EXPERIENCED/SENIOR only);
  seeded via `factories.seed_default_gm_level_caps`), `GMLevelChange` (audit row: `profile`,
  `old_level`, `new_level`, `changed_by`, `reason`, `created_at`; written only by
  `promote_gm`, never edited by hand), **`GMRewardConfig`** (#2123 — pk=1 singleton,
  `load()` classmethod; every GM Story Reward award value as a proper column:
  `beat_xp_per_player`/`beat_xp_cap`, `episode_xp_per_player`/`episode_xp_cap`,
  `story_completion_xp_per_player`/`story_completion_xp_cap`, `weekly_reward_cap`,
  `feedback_xp_per_rating_point`; staff-editable in admin, seeded via the `gm`
  cluster seeder, surfaced read-only on the Game Ops Story/GM panel), **`GMWeeklyRewardTracker`**
  (#2123 — OneToOne `GMProfile`, FK `game_clock.GameWeek` (SET_NULL),
  `xp_awarded_this_week`; mirrors `journals.WeeklyJournalXP`'s get-or-reset-by-week shape).
  **Scenario catalog (#2127, ADR-0110):**
  `SituationKind` (`NaturalKeyMixin`, cross-cutting taxonomy tag — "Chase",
  "Negotiation" — `minimum_gm_level` breadth-gates visibility; `objects` has
  `cached_all()` via `CachedAllMixin`, mirrors `ConsequencePoolManager`; holds no FK
  to `mechanics.SituationTemplate` — ADR-0010, `gm` depends on `mechanics`, not the
  reverse), `CheckTypeSituationFit` (through, `checks.CheckType` ↔ `SituationKind`,
  `fit_notes`), `SituationDifficultyGuide` (`situation_kind` + `risk: RenownRisk` +
  `recommended_difficulty: DifficultyChoice` + `guidance_text`; `unique_together`),
  `ConsequencePoolGuide` (`situation_kind` + `pool: actions.ConsequencePool` +
  `selection_criteria` + `is_default`; ADVISORY TEXT ONLY — no code path reads it to
  select/write a live `consequence_pool` FK, Decision 7), `CatalogSuggestion`
  (`submitted_by: accounts.AccountDB`, `situation_kind` nullable, `proposal_kind`,
  `proposal_text`, `status: player_submissions.SubmissionStatus` — reused directly,
  Decision 8 — `reviewer`, `review_notes`, `resolved_at`).
  **`GMSummonOffer`** (#3071 — consent-prompted GM summon: `target_sheet`, `invited_by`
  (`GMProfile`, nullable — `None` for a staff account with no profile),
  `gm_display_name` (snapshot, not a live FK walk), `room` (`RoomProfile`, destination),
  `scene` (nullable, display only), `created_at`; `unique_pending_gm_summon_offer` on
  `target_sheet` — row existence IS pending status, deleted by
  `resolve_gm_summon_offer` on accept or decline, mirroring `PendingCast`/
  `PendingAudereOffer` rather than `DuelChallenge`'s status-enum shape)
- **Enums (`constants.py`):** `GMLevel` (STARTING/JUNIOR/GM/EXPERIENCED/SENIOR),
  `GM_LEVEL_ORDER` + `gm_level_index(level)` (position on the ladder, 0–4),
  `GMApplicationStatus`, `GMTableStatus`, `CatalogSuggestionProposalKind`
  (NEW_SITUATION/CHECK_FIT/DIFFICULTY_GUIDE/POOL_GUIDE/OTHER) + `PROPOSAL_KIND_MIN_LEVEL`
  (dict: the minimum `GMLevel` required to submit each kind — Decision 9),
  `TableRequestKind` (PROFILE_TEXT/DISTINCTION_CHANGE), `TableRequestStatus`
  (PENDING/APPROVED/REJECTED/WITHDRAWN/COMPLETED), `TableRequestRole` (MINE/GM)
- **Table update requests (#2631, ADR-0155):** `TableUpdateRequest` (FK
  `GMTableMembership` — table-routed by design: no table → no requests; `kind`,
  `player_reasoning`, `status`, `gm_notes`, `resolved_by`, timestamps) with 1:1 payload
  models `ProfileTextRequestDetails` (`field`, `proposed_text`, `applied_version` →
  `character_sheets.ProfileTextVersion`) and `DistinctionChangeRequestDetails`
  (`action`, `distinction`/`character_distinction`, `sheet_update_request` →
  `distinctions.SheetUpdateRequest`). Services:
  `submit_profile_text_request`/`submit_distinction_change_request`,
  `signoff_table_update_request` (prose applies immediately; distinction
  creates-and-approves a #2628 `SheetUpdateRequest` — XP auto-debits — both →
  COMPLETED), `withdraw_table_update_request`, `gm_may_review_for_persona` (the
  #2631 review-pool rule: staff or any GM whose table the persona actively sits at,
  but never the GM who plays the character, `is_own_character_request`, #5034;
  also gates the #2628 `review_sheet_update` action).
  API: `TableUpdateRequestViewSet` (`/api/gm/table-update-requests/`, actions
  `signoff`/`withdraw`, FilterSet `status`/`kind`/`role`)
- **Types (`types.py`):** `GMEvidenceSummary` (dataclass: `profile_id`, `level`,
  `approved_at`, `last_active_at`, `stories_running`, `beats_completed_by_risk`,
  `feedback_by_category`, `level_changes`), `CategoryFeedback` (`category_name`,
  `average_rating`, `rating_count`), `DiscoveryResult` (#3564: `templates`,
  `challenges`, `kinds: list[KindResult]`, what `find_situations` returns and
  both its faces render), `KindResult` (`kind`, `check_fits`,
  `difficulty_guide` (the guide for the requested risk or `None`),
  `all_guides` (the full ladder), `pool_guides`)
- **Key Services (`services.py`):** `create_table`/`archive_table`/`transfer_ownership`,
  `join_table`/`leave_table` (auto-detaches CHARACTER-owned stories on leave),
  `gm_application_queue(gm)`/`approve_application_as_gm`/`deny_application_as_gm`,
  `surrender_character_story`, `create_invite`/`revoke_invite`/`claim_invite`
  (`select_for_update`-raced), **`promote_gm(profile, new_level, *, changed_by, reason) ->
  GMLevelChange`** — the only path that writes `GMProfile.level`; raises `ValueError` on
  same-level or unknown-level input (programmer-error guard, real validation lives in
  `PromoteGMInputSerializer`), **`gm_evidence_summary(profile) -> GMEvidenceSummary`** —
  aggregate track record (stories running, beats completed by risk, feedback by trust
  category, level-change audit trail) backing a staff promotion/demotion decision,
  **`award_gm_story_reward(*, gm_profile, players_served, per_player_xp, event_cap,
  description) -> XPTransaction | None`** (#2123) — the single choke point for GM Story
  Reward XP: `raw = min(per_player_xp * players_served, event_cap)`, further truncated by
  `GMRewardConfig.weekly_reward_cap` headroom in `GMWeeklyRewardTracker` for the current
  `GameWeek`; awards via `progression.award_xp(reason=ProgressionReason.GM_STORY_REWARD)`.
  Never raises — a bug here logs and returns `None` rather than aborting the beat
  mark/episode resolve/story completion/feedback submission that triggered it.
  **`find_situations(*, query, risk, actor_level_index) -> DiscoveryResult`**
  (#3564): the one catalog search behind telnet `stage situation find` and
  `GET /api/gm/discovery/`; kinds always come from `SituationKind.objects
  .cached_all()` filtered to `actor_level_index`, templates and challenges only
  when `query` is non-empty (capped `FIND_RESULT_LIMIT = 15`), fits/guides/pool
  guidance loaded with three grouped `filter(situation_kind_id__in=...)`
  queries rather than a `to_attr` prefetch onto the identity-mapped kinds
  (ADR-0263). **`user_breadth_index(user) -> int`**: the web caller's
  `find_situations` breadth: staff get the top index, a GM their own level
  index, an account with no `GMProfile` get `0`; mirrors
  `FindSituationAction._actor_breadth_index` for a request user rather than an
  actor object.
- **Trust-ladder consumers:** `cap_for_profile(profile) -> GMLevelCap | None`
  (`world.gm.services`, #3562) is the single `GMLevelCap.objects.get(level=profile.level)`
  lookup - `None` when the level is unseeded, never raises. `stories.BeatSerializer`'s risk
  gate (`gm_max_risk`, `world.gm.services`) and `stories.StakeSerializer`'s custom-stakes/
  global-scope gates (`_gm_allows_custom_stakes`/`_gm_allows_global_scope`,
  `world.stories.serializers`) all delegate to it instead of re-deriving the query (staff
  bypass unchanged, handled by each caller); `stories.StakeRewardLineSerializer`'s
  ITEM-sink gate (`_gm_allows_item_rewards`, #3566) does the same;
  `combat.StakesLevelRequirement.minimum_gm_level`
  gates on `gm_account.gm_profile.level` directly (no profile → STARTING). `GMProfileMineSerializer`
  (below) also reads it to surface the caller's own cap on the wire.
- **API Endpoints:** `GMApplicationViewSet` (`/api/gm/applications/`; create for
  players, list/review/update for staff — approval auto-creates a `GMProfile`),
  `GMProfileViewSet` (`/api/gm/profiles/`, read-only list for any authenticated user;
  `POST /api/gm/profiles/{id}/promote/` and `GET /api/gm/profiles/{id}/evidence/`, both
  `IsAdminUser`; `GET`/`PATCH /api/gm/profiles/mine/` (#3478) — the requesting account's
  own `GMProfile` via `GMProfileMineSerializer`, `contact_times`/`ooc_info` writable,
  `level` read-only, 404 for a non-GM account. **`max_beat_risk`/`allow_custom_stakes`
  (#3562)** are read-only `SerializerMethodField`s built from `cap_for_profile` - staff
  get `RenownRisk.EXTREME`/`True` regardless of any cap row, a non-staff GM gets its own
  `GMLevelCap.max_beat_risk`/`allow_custom_stakes` (`RenownRisk.NONE`/`False` when the
  level is unseeded); a PATCH body naming either field is silently ignored
  (`SerializerMethodField` is never writable). The beat-authoring frontend
  (`useGMProfileMine`, `frontend/src/gm/queries.ts`) reads this payload to build its
  risk-select options and stakes-picker gating from the same ceiling the API enforces,
  instead of a client-side guess; `POST /api/gm/profiles/character/` (#3478)
  mints the account's own GM/Staff character via `mint_gm_character`
  (`world.roster.services.staff_characters`, role-aware: staff mints
  `typeclasses.gm_characters.StaffCharacter`, an approved GM mints `GMCharacter`, anyone
  else refused; one GM/Staff character per account, enforced via an active
  `RosterTenure` on an existing GM/Staff-typeclassed character), returning
  `character_id`/`name`, a `StaffMintError` surfacing as 400 — both typeclasses'
  `get_display_name` append an unconditional `(GM)` tag
  (`typeclasses/gm_characters.py`'s `_MechanicallyImmuneCharacterMixin`)), `GMTableViewSet`
  (`/api/gm/tables/`; staff sees all, GMs their own,
  players tables where an active persona holds membership; `CanWriteGMTable`: a GM opens
  their own, the table's GM and staff change it;
  `viewer_memberships` lists the viewer's own seats; delete and `archive`/`transfer_ownership`
  staff-only), `GMTableMembershipViewSet` (`CanWriteGMTableMembership`: the table's GM or
  staff add, those two or the character's own player end, no update), `GMRosterInviteViewSet`,
  `GMApplicationQueueView`/`GMApplicationActionView` (a GM's own pending-application
  queue), `GMInviteClaimView`, `DemandRansomView`, `GMSummonOfferViewSet`
  (`/api/gm/summon-offers/`, read-only, #3071, see "GM summon" below),
  `DiscoveryView` (`GET /api/gm/discovery/?q=&risk=`, `IsAuthenticated` +
  `IsGMOrStaff`, #3564: the web GM panel's and beat form's catalog browse;
  invalid `risk` 400s, empty `q` returns kinds only, see "Scenario catalog"
  below). **UI-wired
  (#3268):** the invite/application group (`GMRosterInviteViewSet`,
  `GMApplicationQueueView`/`GMApplicationActionView`) renders in `RecruitmentTab` on
  `frontend/src/tables/pages/TableDetailPage.tsx`; `GMInviteClaimView` renders in
  `frontend/src/tables/pages/ClaimInvitePage.tsx` (route `/invites/claim`); the
  `character_creation` app's `finalize-gm` draft action renders in
  `FinalizeForTableDialog` off the CG Review stage (see character_creation.md).
  `GMDashboardView` (`GET /api/gm/dashboard/`) payload gained `pending_applications`
  (count from `gm_application_queue(gm)`) and `open_invites` (this GM's unclaimed,
  unexpired `GMRosterInvite` rows) as the tile source for those same recruitment
  surfaces (#3268). **`GMAttentionView` (`GET /api/gm/attention/`, `IsGM`, #4188)**
  returns `gm_attention(account)` (`world/gm/services.py`, a `GMAttention` dataclass
  in `world/gm/types.py`): counts of pending story offers, received pending crossover
  invites, the pending sheet-update review pool (`table_update_requests_for`, the same
  `table_update_review_pool_q` filter `TableUpdateRequestViewSet` ORs with the player's
  own rows), the Lead GM queue's claims to approve and assigned session requests, the
  GM's own open assistant claims, and their `total`. One payload feeds the header's
  GMing badge and the Dashboard's "Needs attention" strip (ADR-4188).
- **GM onboarding lives on the Hall (#3478):** the Hall's GM slot
  (`frontend/src/home/hall/GMSlot.tsx`) is the sole surface for both
  `mine`/`character` endpoints above — `CreateGMCharacterDialog` mints via
  `mintGMCharacter`, `EditGMProfileDialog` edits `contact_times`/`ooc_info`; the slot
  hides its edit affordance rather than rendering the 404 for a staff account with no
  `GMProfile` row. **This replaced the world-builder page's inline mint form**
  (`mint-builder-character`, #3283's original staff-only stopgap): that endpoint and
  its frontend caller (`mintBuilderCharacter`, `frontend/src/world-builder/api.ts`)
  are deleted; `WorldBuilderPage`'s no-actor banner
  (`data-testid="world-builder-actor-banner"`) became a plain "set up your GM Profile
  from the Hall" message linking to `/` — until #3538 retired `WorldBuilderPage`
  entirely (the Atlas, #3477/#3533, replaced the grid-first canvas). See
  `docs/roadmap/tooling.md`'s "GM onboarding moves to the Hall" entry and
  `gm-system.md`'s Phase 9.
- **Telnet:** `CmdGMTable` (`gm table`) — table admin parity. `CmdGMTrust` (`gm trust`,
  #2000) — `gm trust show [account]` (self-service; naming another is staff-only),
  `gm trust evidence <account>` (staff-only), `gm trust promote <account>=<level>
  reason=<why>` (staff-only; `reason` required) — thin over the same `promote_gm` /
  `gm_evidence_summary` services the web actions call. `gm dashboard` gains an
  "Open group requests: N" line + `gm claim <request-id>` (#2119), dispatching
  `stories.ClaimGroupStoryRequestAction`.
- **Adjudication toolkit (#2118, ADR-0110):** `IsSceneGMPrerequisite` (`actions/prerequisites.py`
  — staff bypass, else `Scene.is_gm(actor.active_account)` on the actor's active scene) gates
  three catalog-only Actions in `actions/definitions/gm_adjudication.py`:
  `InvokeCatalogCheckAction` (key `gm_invoke_check` — invokes an authored `CheckType` at a
  `DifficultyChoice` band via `perform_check_with_modifiers` (the target's own modifiers count,
  #4629), plus a `find`/list catalog-search mode; never an
  integer difficulty or a consequence-pool reference; #2857: gated on
  `MinimumGMLevelPrerequisite(GMLevel.SENIOR)` — a staff/senior stopgap; JUNIOR/STARTING
  player GMs are funneled to `SetSituationAction`), `GMAwardAction` (key
  `gm_award_progression` — `award_xp`/`award_development_points` with
  `ProgressionReason.GM_AWARD`, gated additionally on `MinimumGMLevelPrerequisite(GMLevel
  .JUNIOR)`; `award_type="favor_token"` (#2428) mints a Golden Hare from an org via
  `currency.mint_favor_token`, resolving `org_ref` pk-or-name against `societies.Organization`
  and requiring a non-empty `description` as the token's `provenance_note`; two more kinds
  (#3055 slice 1c) write the acquisition-provenance ledger: `award_type="stat"` raises an
  authored `Trait` (must be `TraitType.STAT`) by one stat point (10) via
  `progression.award_stat_raise`, writing a `traits.CharacterTraitChange` with
  `source=GM_GRANT` and `granting_tenure` set to the GM's own current tenure (`None` for a
  staff-piloted GM); `award_type="technique"` mints a `Technique` via the shared
  `magic.learn_technique` seam, passing `origin=AcquisitionOrigin.GM_GRANT` and
  `source=AccessChangeSource.GM_AWARD` with `ap_cost=0` for an immediate mint),
  `GMApplyConditionAction` (key `gm_apply_condition` — `apply_condition` against an
  authored `ConditionTemplate` via `get_by_name`, same JUNIOR floor). Telnet: `gm check find
  <term>` / `gm check <char> for <check>=<band> [edge=<reason>] [setback=<reason>]`, `gm award
  <char> xp=<amount>|dev=<trait> amount=<n>|hare=<organization> reason=<text>|stat=<trait>|
  technique=<name>`, `gm condition <char>
  condition=<name> [severity=<n>] [duration=<n>] [note=<text>]` (`commands/gm_ops.py`'s
  `CmdGMDashboard`). **Web (#3070):** `GMAdjudicationPanel`
  (`frontend/src/scenes/components/`), gated on `scene.viewer_can_gm`, rendered on the
  scene detail page. Dispatches `gm_invoke_check`/`gm_award_progression`/
  `gm_apply_condition` (plus `set_situation`/`place_challenge`, below) directly over
  the generic REGISTRY REST dispatch seam (`useDispatchPlayerAction` ->
  `POST /api/actions/characters/{id}/dispatch/`) — mirroring
  `PersonaContextMenu.tsx`'s `challenge`/`identify` items, since none of these five
  actions carry an `ActionTemplate` and so are absent from `get_player_actions`. The
  REST dispatch path does no ObjectDB resolution of its own (nor does the websocket
  inputfunc), so `_resolve_gm_target`
  (`actions/definitions/gm_adjudication.py`) resolves the `target` kwarg from either
  an already-resolved `ObjectDB` (telnet) or a plain int pk (the web panel sends the
  target character's id — a `CharacterSheet`'s pk equals its owning `ObjectDB`'s pk).
  Catalog pickers: `checks.CheckTypeViewSet` (new, `GET /api/checks/check-types/`,
  `IsGMOrStaff`, `search`/`category` filters, excludes inactive and
  per-character-synthesized rows) for Call Check; the pre-existing
  `conditions.ConditionTemplateViewSet` (`/api/conditions/templates/`),
  `mechanics.SituationTemplateViewSet`/`ChallengeTemplateViewSet`
  (`/api/mechanics/situation-templates/`/`challenge-templates/`) for Condition and
  Situation/Challenge placement, reused as-is.
- **GM summon (#3071):** ruled 2026-08-08 — a GM may move a party mid-session, but only
  WITH consent, and only into a scene they actually run. `SummonPlayerAction` (key
  `summon_player`, `actions/definitions/gm_adjudication.py`) is gated the same as
  `GMAwardAction`/`GMApplyConditionAction` (`IsSceneGMPrerequisite` +
  `MinimumGMLevelPrerequisite(GMLevel.JUNIOR)`) and creates/replaces a `gm.GMSummonOffer`
  row naming the target, the GM's current room, and their active scene (a summon does not
  stack — re-summoning the same target just refreshes the invite). It does NOT move anyone
  itself. The target responds via `AcceptGMSummonAction`/`DeclineGMSummonAction` (keys
  `accept_gm_summon`/`decline_gm_summon`, `actions/definitions/gm_summon_offers.py`,
  `target_type=SELF`, no GM gating — a player always decides their own consent); accept calls
  `world.gm.services.resolve_gm_summon_offer(offer, accept=True)`, which moves the target's
  ObjectDB via `move_to()` to the offer's room and deletes the row either way (row existence
  IS pending status, mirroring `PendingCast`/`PendingAudereOffer` rather than
  `DuelChallenge`'s status-enum shape). Leak analysis: the consent prompt names the GM
  (`gm_display_name`, a snapshot taken at offer time — never a live account-username walk)
  and the scene title only, never room contents or other occupants.
  **Telnet:** `gm summon <character>` (`commands/gm_ops.py`'s `CmdGMDashboard`) resolves the
  target GLOBALLY (`caller.search(name, global_search=True)`, unlike every other `gm`
  subverb's room-scoped `_resolve_target` — the target need not be co-located, that's the
  point of a summon); `accept summon` / `decline summon` route through
  `GMSummonPendingHandler` (`world/gm/offer_handlers.py`, registered in `world/gm/apps.py`'s
  `ready()`), the offer-registry pattern the soulfray/crossing/surge handlers use
  (`commands/offer_registry.py`).
  **Web:** `GET /api/gm/summon-offers/` (`GMSummonOfferViewSet`, read-only, mirrors
  `DuelChallengeViewSet`'s account-scoped-inbox shape — `pagination_class = None`, at most
  one pending offer per played character) backs `SummonPromptNotifier`
  (`frontend/src/gm-adjudication/SummonPromptNotifier.tsx`, mounted once at the app root
  alongside `DuelChallengeNotifier`/`HazardPromptNotifier`/`ConsentAttentionNotifier`) — a
  15s-polled toast with inline Accept/Decline dispatching `accept_gm_summon`/
  `decline_gm_summon` over the generic REGISTRY REST seam. `GMAdjudicationPanel` also gained
  a Summon tab reusing the existing `ParticipantPicker` (scene participants only — an
  arbitrary off-scene target needs a global character-search affordance the panel doesn't
  have yet; telnet's `gm summon <character>` has no such limit).
- **GM fiat levers mid-combat (#3387):** three adjacent gaps flagged in the 2026-08-26
  combat audit, ruled the same session. (1) **Edge/Setback** — two curated
  `ConditionTemplate` rows (`world/conditions/gm_edge_content.py`,
  `ensure_gm_edge_content()`, wired into `ensure_conditions_content()`) applied through
  the existing `gm_apply_condition` lever, no new mechanism: `default_duration_type=ROUNDS`,
  `default_duration_value=1` (expires at that round's own end-of-round tick, so it covers
  every check made in the round it's applied to), one `ConditionCheckModifier` each scoped
  to `check_category=Combat` (±10, `scales_with_severity=True`). `GMAdjudicationPanel`'s
  Condition tab gained "Quick Edge"/"Quick Setback" buttons dispatching `gm_apply_condition`
  with only `target`/`condition_ref` set, falling back to the template's authored defaults.
  (2) **Manual dramatic beat** — `GMTriggerDramaticBeatAction` (key
  `gm_trigger_dramatic_beat`, `actions/definitions/gm_combat.py`), gated
  `MinimumGMLevelPrerequisite(GMLevel.SENIOR)` (staff bypass) alongside the encounter's
  scene-GM/staff check (`_active_encounter_for_gm`) — the first `gm_combat.py` action to
  combine both. Resolves the target `CombatParticipant` by `character_sheet_id=target.pk`
  (the ObjectDB/CharacterSheet shared-pk O2O) — deliberately NOT
  `_resolve_participant_in_encounter`'s string lookup, whose digit branch treats a numeric
  string as a participant pk, not a character pk. Requires a non-empty `reason`, calls
  `apply_dramatic_surge(..., trigger_kind=SurgeTriggerKind.GM_MANUAL, subject_sheet=None,
  reason=reason)` with `amount=encounter.escalation_curve.spike_intensity_amount` (fallback
  `2`); a repeat trigger on the same character is `DramaticSurgeRecord`'s existing dedup
  no-op, surfaced as a distinct refusal rather than a silent success. Telnet: `gm dramatic
  <character> reason=<text>` (`commands/gm_ops.py`'s `CmdGMDashboard`). Web:
  `GMAdjudicationPanel` gained a Dramatic Beat tab (reason `Input` + submit; server-side
  Prerequisite is the only gate, no client-side trust check). (3) **Situation declaration —
  no override, by design:** recorded as ADR-0240 rather than built; GM tooling investment
  goes toward making state genuinely true (positioning #3385, encounter settings #3383).
- **GM web parity: Grant Item, Stage, Traps tabs + condition removal (#3431):** the
  2026-08-28 GM storytelling-tools audit found `grant_item`, `stage_prop`/
  `stage_property`, and `list_room_traps`/`arm_trap`/`gm_disarm_trap` `[BUILT &
  WIRED]` on telnet only (zero web callers), and GM condition *removal* fully
  `[ABSENT]` (`GMApplyConditionAction` had no off-switch). **Backend (one new
  pair, `actions/definitions/gm_adjudication.py`):** `GMRemoveConditionAction`
  (key `gm_remove_condition`) — gated identically to `GMApplyConditionAction`
  (`IsSceneGMPrerequisite` + `MinimumGMLevelPrerequisite(GMLevel.JUNIOR)`);
  resolves `target` via `_resolve_gm_target`, `condition` (a template name, but
  resolved against the target's own ACTIVE `ConditionInstance`s via
  `get_active_conditions` — refuses when the target doesn't currently carry it,
  unlike `remove_condition_by_name`'s silent no-op), and a required `reason`
  echoed in the result message (no persisted field — `remove_condition` carries
  no note/description of its own). `GMListConditionsAction` (key
  `gm_list_conditions`, same gates) returns the target's active instances
  (template name, severity, `rounds_remaining`, `expires_at`) as result data —
  the `list_room_traps` pattern (a REGISTRY dispatch, not a ViewSet) — because no
  read path exposes this to a GM: `CharacterConditionsViewSet` is self-only and
  its `observed` action filters to `is_visible_to_others=True`, hiding a GM's own
  fiat-applied hidden conditions from the GM who applied them. Telnet: `gm
  condition remove <character> condition=<name> reason=<text>` extends
  `CmdGMDashboard`'s existing `gm condition` subverb (`commands/gm_ops.py`).
  **Frontend:** `GMAdjudicationPanel` gained three tabs, all thin dispatches over
  the pre-existing telnet-only actions above, plus a Remove mode on the Condition
  tab: **Grant Item** (participant picker + a searchable `ItemTemplateViewSet`
  select feeding `template_name`, dispatching `grant_item` with `target_name`
  resolved from the picked participant's persona display name — that action
  resolves its target by `actor.search()`, not pk, a telnet-era shape this spec
  didn't change); **Stage** (prop mode → `stage_prop` with `item_template`;
  property mode → `stage_property` with a free-text `property` name — no
  `Property` enumeration endpoint exists and none was added — and an optional
  `target_id` from the shared participant picker, omitted to tag the room
  itself); **Traps** (mounts-on-open dispatch of `list_room_traps` — Radix
  `Tabs.Content` unmounts inactive tabs, so "on mount" is "on open" — rendering
  its result-data rows with per-row Arm/Disarm buttons dispatching
  `arm_trap`/`gm_disarm_trap` then refreshing the list); **Condition → Remove**
  (participant picker feeds `gm_list_conditions` to populate an active-instance
  select, then dispatches `gm_remove_condition` with the picked template name +
  a required reason).
- **Pool opacity split between vitals and anima (#3071 superseded for vitals by #3434,
  2026-08-29):** the two views no longer match. `CharacterAnimaViewSet.get_queryset`
  (`world/magic/views.py`) stays staff-or-own-tenure only - no `viewer_can_gm` carve-out -
  per the original 2026-08-08 #3071 ruling: a scene's GM narrates off public wound text
  (badges, pose descriptions) and what a character chooses to show, not raw anima
  numbers. This is least-privilege BY DESIGN for anima, not a gap that got missed - its
  `get_queryset` carries a docstring pointing back here so a future agent doesn't "fix"
  it without a fresh ruling. `CharacterVitalsView._can_view` (`world/vitals/views.py`)
  gained a narrower carve-out (#3434, the fresh ruling #3071 asked for): staff, own
  tenure, OR the GM of an active non-battle scene at the character's location, at JUNIOR+
  GM trust (`HasGMTrust`), with the target actually present in that scene right now
  (`Scene.has_character_present` - location-derived, not participation-derived, so a
  participant who steps out of the room drops out of the carve-out). Matches the parity
  combat already grants via `CombatParticipantSerializer._can_view_vitals`
  (`world/combat/serializers.py:285`). Feeds the GM story rail (#3434,
  `GET /api/scenes/{id}/gm-rail/`, see `docs/systems/scenes.md`'s "API Endpoints"
  section) as one of its per-participant sections.
- **Scenario catalog (#2127, ADR-0110):** extends the same "discovery, never invention"
  shape from checks to situations. Since #3564 the search itself lives in one
  service, `find_situations` (`world.gm.services`), behind two faces:
  `FindSituationAction` (key `gm_find_situation`, read-only, gated
  `MinimumGMLevelPrerequisite(GMLevel.STARTING)`, lower than
  `SetSituationAction`'s JUNIOR floor since browsing mutates nothing) formats
  the result for telnet, and `DiscoveryView` (`GET /api/gm/discovery/`) formats
  it for the web; both search `mechanics.SituationTemplate`/`ChallengeTemplate`
  by name/description(/goal) and, independently by the same term, any matching
  `SituationKind`, returning its `CheckTypeSituationFit`,
  `SituationDifficultyGuide`, and `ConsequencePoolGuide` rows (text on telnet,
  structured JSON on the wire). An empty query is a kind-first cold open:
  every kind in breadth, no templates or challenges, on both faces.
  `SituationKind` results are filtered server-side on `minimum_gm_level` against the
  caller's own `GMLevel` (staff see everything) — a kind above a GM's tier never
  appears, even on an exact name match. `SubmitCatalogSuggestionAction` (key
  `gm_submit_catalog_suggestion`, same STARTING floor) creates a `CatalogSuggestion`
  via `world.gm.services.submit_catalog_suggestion`, gated additionally on
  `PROPOSAL_KIND_MIN_LEVEL[proposal_kind]` (Decision 9) — refuses a below-tier
  `proposal_kind` with a level-appropriate message; staff bypass every gate. Both
  actions live in `actions/definitions/gm_catalog.py`. Telnet: `stage situation find
  <term>` (extends `commands/setsituation.py`, mirroring `gm check find`'s
  shape) and `gm suggest <kind>=<text>` (`commands/gm_ops.py`'s
  `CmdGMDashboard`, kind one of
  `new_situation`/`check_fit`/`difficulty_guide`/`pool_guide`/`other`). **Web
  (#3564):** `DiscoveryView` (`IsAuthenticated` + `IsGMOrStaff`) backs
  `SituationFinder.tsx` (`frontend/src/gm-adjudication/`), which renders kind
  cards (fits, difficulty guide, pool guidance always marked advisory) plus
  templates and challenges, with host-injected Stage/Place/Use-this-check
  buttons and a "Suggest an entry" dialog (`CatalogSuggestionDialog.tsx`,
  dispatches `gm_submit_catalog_suggestion`) shown only when a character is
  active. Three hosts embed it behind a "Browse the catalog" toggle: beat
  prep's staged-templates editor (`StagedTemplatesEditor` in
  `stories/components/BeatFormDialog.tsx`, Stage appends a row), the scene
  panel's Situation tab below (one-click Place), and its Call Check tab
  (a fitting check selects it and pre-fills the difficulty band from the
  guide for the running beat's risk, `GMAdjudicationPanel`'s
  `scene.running_beat?.risk`; the same running beat may also carry a scene
  clock, `scene.clock` - see "Scene clock (#3567)" below). Suggestion inbox: `SubmissionCategory
  .CATALOG_SUGGESTION` (`world.player_submissions.constants`) +
  `_catalog_suggestion_to_item` in `world.staff_inbox.services.get_staff_inbox`,
  mirroring `GMApplication`'s exact mapping shape (Decision 8); staff triage via
  `CatalogSuggestionViewSet` (`/api/gm/catalog-suggestions/`, list/retrieve/update,
  `IsAdminUser` — no create route, creation only through the Action). Starter
  taxonomy (Chase/Negotiation/Infiltration + a `SituationDifficultyGuide` row per
  `RenownRisk` tier) provided by `world.gm.factories.seed_catalog_starter_content`,
  composed into the `"gm"` cluster seeder alongside `seed_default_gm_level_caps`.
  **Since #2865 that taxonomy is content-repo-owned**: `gm.situationkind`,
  `gm.checktypesituationfit`, `gm.situationdifficultyguide` and
  `gm.consequencepoolguide` are registered in `CONTENT_MODELS` (natural keys added
  to the latter three), so `seed_catalog_starter_content` looks rows up via
  `authored_or_sample` and invents only under `SEED_SAMPLE_CONTENT` (ADR-0168).
  `mechanics.situationtemplate`/`situationchallengelink`/`situationtraplink` are
  registered too — the situation catalog was previously unexportable even once
  authored.
- **Quick challenge placement (#2865, ADR-0110):** `PlaceChallengeAction` (key
  `place_challenge`, `actions/definitions/situations.py`, gated
  `MinimumGMLevelPrerequisite(GMLevel.JUNIOR)` — same floor as `SetSituationAction`,
  it mints the same class of live row per ADR-0091) places ONE authored
  `mechanics.ChallengeTemplate` against a GM-named target object, minting a
  standalone `ChallengeInstance` (`situation_instance=None`) through the pre-existing
  `instantiate_challenge`. The one adaptation permitted is a one-band shift with a
  required reason, persisted as `ChallengeInstance.severity_adjustment_tenths` /
  `adjustment_reason` (two DB `CheckConstraint`s; GM-facing only, never in
  `ChallengeInstanceSerializer`) and read back through the new
  `ChallengeInstance.effective_severity`. Band-shift helpers are shared with
  `InvokeCatalogCheckAction` via `actions/definitions/gm_shift.py`.
  `FindSituationAction` also searches `ChallengeTemplate` now, so one browse surface
  covers both placement verbs. Telnet: `stage situation challenge
  <template>=<target name> [edge=<why>] [setback=<why>]`. **Web (#3070):**
  `GMAdjudicationPanel`'s Situation tab dispatches `set_situation`
  (`situation_id`) or `place_challenge` (`template_id` +
  `target` + optional `edge_reason`/`setback_reason`) the same generic REST way as the
  check/award/condition tabs above — both act on the GM's own room
  (`target_type=SELF`), so this tab has no participant picker. **Since #3564**
  the same tab embeds `SituationFinder` behind a "Browse the catalog" toggle;
  choosing a template or challenge card there dispatches the same
  `set_situation`/`place_challenge` one-click, with an empty challenge target
  refused server-side rather than client-validated. Two fold-ins:
  `ChallengeTemplate.severity_level` is a level (default 2; its baseline feeds
  `perform_check`'s `target_difficulty` directly, #5093), and
  `instantiate_challenge` now honours `discovery_type` instead of hardcoding
  `is_revealed=True`, which silently defeated `DiscoveryType.DISCOVERABLE`.
- **Story areas & story rooms (#2450, epic #2436 slice 3, ADR-0141):** a GM's own
  build-and-run space, layered on the #2436/#2449 grid substrate. Models:
  `StoryArea` (sidecar per ADR-0010 — `gm.StoryArea.area` OneToOne to a
  `GridOrigin.STORY` `Area`, `gm` FK; row survives a staff promotion to AUTHORED as
  provenance, but cap counting filters `area__origin=STORY` so a promoted area stops
  counting), `StoryRoomGrant` (consent-first join grant: `room`
  (`evennia_extensions.RoomProfile`) + `character` + `granted_by`, unique
  `(room, character)`; `return_location` captured at join, cleared on leave — gates
  the JOIN only, walking inside rides ordinary exits, ADR-0141), `GMLevelCap
  .max_story_areas`/`max_story_rooms_per_area` (per-level caps, #2450),
  `instances.InstancedRoom.gm_owner` (nullable FK — a temp scene room a GM spun up
  rather than a mission/player instance). `world.instances.services
  .spawn_instanced_room` gained a `gm_owner` kwarg and now always forces
  `RoomProfile.is_public=False` regardless of the model default, so no instanced
  room (GM scene room, mission room, captivity cell) can leak into public listings.
  **Services (`world.gm.story_services`):** `create_story_area`/`remove_story_area`
  (cap-checked create, empty-only remove), `story_room_cap_check` (raises before a
  dig would exceed `max_story_rooms_per_area`), `grant_story_room`/
  `revoke_story_room` (idempotent grant create; revoke returns an in-room character
  first, via `_return_character`, then deletes the row), `join_story_room`/
  `leave_story_room` (the character's own move, captures/consumes
  `return_location`), `spin_up_scene_room`/`close_scene_room` (temp-room lifecycle
  over `world.instances.services`; `close_scene_room` is deliberately
  non-atomic and retryable — `move_to` has non-DB side effects a DB rollback can't
  undo, so a blocked return leaves the grant/instance alone rather than faking
  atomicity). **Actions (`actions/definitions/story_builder.py`, 15 REGISTRY
  keys):** category `story_builder` (GM-authored, `MinimumGMLevelPrerequisite
  (STARTING)`, staff bypass) — `create_story_area`/`edit_story_area`/
  `remove_story_area`, `story_dig_room`/`story_edit_room`/`story_remove_room`,
  `story_link_rooms`/`story_unlink_rooms`/`story_place_room`,
  `grant_story_room`/`revoke_story_room` (resolves either a story-area room or an
  active GM-owned temp room), `spin_up_scene_room`/`close_scene_room`; category
  `story_rooms` (player-side, no GM standing required — authorization is the grant
  itself) — `join_story_room`/`leave_story_room`. Story rooms dug via
  `story_dig_room` are always `origin=STORY`, `is_public=False`, and never carry a
  `fixture_key`. `world.areas.grid_services` gained two public helpers
  (`has_character_occupants`/`has_non_exit_contents`) so the story-builder module's
  stranding/occupancy guards don't reach into private members. **Telnet**
  (`commands/story_rooms.py`, play verbs only — canvas authoring stays web-only per
  epic Decision 2): `storyroom open <name> = <description>` / `storyroom close <#id>`
  (GM lifecycle, thin over `SpinUpSceneRoomAction`/`CloseSceneRoomAction`),
  `storyroom join [<#id>|<name>]` (bare form lists the caller's own grants),
  `storyroom leave`. **API:** `StoryBuilderViewSet` (`/api/gm/story-areas/`,
  `IsGMOrStaff`, read-only — mutations go through action dispatch) reuses
  `world.areas.builder_views.area_manager_payload` (extracted from
  `WorldBuilderViewSet.manager`, #2449) for `GET .../<id>/manager/`, attaching
  per-room `grants` (granted character names); `GET .../instances/` lists the
  caller's active GM-owned temp scene rooms (staff: all), unpaginated. STORY-origin
  areas/rooms are excluded from `AreaViewSet`/`RoomProfileViewSet` (the
  player-facing grid API) even when `is_public=True` on the room —
  `evennia_extensions.models.room_is_publicly_listed` treats any
  `GridOrigin.STORY` room as never publicly listed, defense in depth alongside the
  area-level exclusion. Frontend: `/gm/story-builder`
  (`frontend/src/story-builder/`) on the shared `map-canvas/` + world-builder
  components, with a story-specific tool palette. **Player web join surface
  (#2450 spec Decision 1 fix):** `MyStoryGrantsViewSet`
  (`/api/gm/my-story-grants/`, `IsAuthenticated`, read-only, paginated
  `LargeResultsSetPagination`) lists the requesting account's own
  `StoryRoomGrant`s (`character__character__db_account=request.user`) with
  `room_id`/`room_name`/`character_id`/`character_name`/`is_inside`/
  `created_at`; `character_id` matters because `join_story_room`/
  `leave_story_room` resolve their actor from `actor.sheet_data` with no
  target-character kwarg, so the frontend must dispatch each row against the
  exact character the grant names. Frontend: `/story-rooms`
  (`frontend/src/story-rooms/`) — a Join/Leave button per grant row,
  dispatching the same `join_story_room`/`leave_story_room` REGISTRY actions
  telnet's `storyroom join`/`storyroom leave` already used; linked from
  `ProfileDropdown`'s general (non-staff) menu section.
- **GM story-NPC on-ramp (#3426):** `mint_story_npc`
  (`world.roster.services.staff_characters`) — JUNIOR+ `GMProfile` (staff bypass) +
  the new `GMLevelCap.max_story_npcs` per-level cap (most-restrictive/refuse when
  unconfigured; enforced by the shared `check_story_npc_cap`), delegating to
  `_mint_character_working_set` for the working set (#3283 — Character + sheet +
  PRIMARY persona + NPC-shelf `RosterEntry` + active `RosterTenure` binding it to
  the GM's own account, the same tenure the persona picker and telnet `@ic` key
  on). `description` writes `CharacterSheet.additional_desc` via
  `set_physical_description`. In-scope bugfix: `_mint_character_working_set`'s
  shelf lookup re-keyed from `name="NPC"` to `roster_type=RosterType.NPC` (unique;
  `roster/seeds.py`'s seeded shelf is named "NPCs", so the old lookup missed it and
  collided on create). Heavyweight sibling: `finalize_gm_character(draft,
  claim_as_npc=True)` (`world.character_creation.services`) lands a full-CG
  character on the NPC shelf with the same tenure hand-off instead of tenure-less
  on Available, gated by the same `check_story_npc_cap`. **Action + telnet:**
  `MintStoryNPCAction` (key `mint_story_npc`, `actions/definitions/gm_npcs.py`,
  `MinimumGMLevelPrerequisite(JUNIOR)`); `gm npc name=<name> [description=<text>]`
  (`CmdGMDashboard`, `commands/gm_ops.py`). **API:**
  `CharacterDraftViewSet.finalize_gm`'s `claim_as_npc` body flag;
  `FinalizeForTableDialog`'s matching checkbox. **Leak fix:** `RosterEntryViewSet`
  (`AllowAny`) now excludes `RosterType.NPC` entries from its general queryset
  (staff and the entry's own tenure holder still see them) — previously
  individually reachable even though `RosterViewSet` already hid the shelf itself.
  Frontend: an "NPCs" block on `GMDashboardPage` + a mint dialog. See
  `docs/systems/npc-lifecycle.md`'s "GM story-NPC on-ramp" section for the full
  rundown and how this relates to the ambient-NPC ladder.
- **Story-NPC statline presets (#3427):** `NPCStatlinePreset`
  (`world.roster.models`, `NaturalKeyMixin + CreditedContent`, registered in
  `CONTENT_MODELS` — staff-authored catalog, GMs select but never edit values,
  ADR-0176 intact) + its child rows `NPCPresetTraitLine`
  (STAT trait, `value` 10-100 in stored units) / `NPCPresetSkillLine` (SKILL, 1-100),
  unique per (preset, trait)/(preset, skill), admin page with two inlines.
  `apply_npc_preset(sheet, preset)` (beside `mint_story_npc`) mirrors CG
  finalize's write shape exactly (`_create_stat_values`/`_create_skill_values`,
  `world.character_creation.services`): trait lines at their
  `value` (stored units, #5091), skill lines as the skill's `CharacterTraitValue`
  (a skill's one rating store, #5010, ledger aligned), every line stamped with a
  `CharacterTraitChange` (`old_value=0`, `source=TraitChangeSource.NPC_PRESET`).
  Refuses re-application to a sheet already carrying an NPC_PRESET stamp — no
  re-apply path in v1, staff adjust via admin instead.
  `mint_story_npc`/`MintStoryNPCAction` gain a keyword-only/optional `preset`
  (resolved by natural key; unknown name → refusal, no mint). Telnet: `gm npc
  <name>[=<description>] [preset=<name>]` (`CmdGMDashboard`, `commands/gm_ops.py`).
  **API:** `NPCStatlinePresetViewSet` (`/api/roster/npc-presets/`, read-only,
  `IsGMOrStaff`, `SearchFilter` on `name`) feeds a preset `Select` in the #3426
  mint dialog (`GMDashboardPage`). Seed: 3-4 starter presets (Guard, Courtier,
  Innkeeper, Investigator) via `authored_or_sample` in the roster seed cluster
  (`world.roster.seeds.ensure_starter_npc_presets`) — modest values, staff
  rewrite freely.
- **Integrates with:** stories (`GMTable.primary_stories`, risk/custom-stakes gates;
  `GroupStoryRequest.claimed_by` → `GMProfile`, #2119 — claiming creates the GROUP
  Story and seats the covenant via `join_table`; `world.stories.services.gm_rewards`
  (#2123) — `players_served_for_owner`/`credit_gm_story_reward`, called from
  `record_gm_marked_outcome`, `resolve_episode`, `complete_story`, and
  `world.stories.services.feedback.submit_story_feedback` — is the specific side of
  the dependency per ADR-0010; `world.gm` never imports `world.stories` at module
  level), combat (`StakesLevelRequirement
  .minimum_gm_level`), roster (`GMRosterInvite` → `RosterApplication`), scenes
  (`GMTableMembership` pinned to `Persona`, `Scene.is_gm` for the adjudication
  toolkit's gate), checks (`InvokeCatalogCheckAction` → `perform_check_with_modifiers`;
  `CheckTypeSituationFit` → `checks.CheckType`), progression (`GMAwardAction` →
  `award_xp`/`award_development_points`;
  `award_gm_story_reward` → `award_xp(reason=ProgressionReason.GM_STORY_REWARD)`, #2123),
  conditions (`GMApplyConditionAction` → `apply_condition`), mechanics
  (`FindSituationAction` → `mechanics.SituationTemplate`, text-search only, no FK),
  actions (`ConsequencePoolGuide.pool` → `actions.ConsequencePool`, advisory only),
  player_submissions/staff_inbox (`CatalogSuggestion` → `SubmissionCategory
  .CATALOG_SUGGESTION`), areas (`StoryArea.area` → a `GridOrigin.STORY` `Area`;
  `world.areas.grid_services` for room/exit CRUD, #2450), evennia_extensions
  (`StoryRoomGrant.room` → `RoomProfile`), instances (`InstancedRoom.gm_owner` →
  `GMProfile`; `spawn_instanced_room`/`complete_instanced_room` back
  `spin_up_scene_room`/`close_scene_room`, #2450)
- **Source:** `src/world/gm/`
- **Glossary:** `src/world/gm/AGENT_GLOSSARY.md`
- **Details:** [../roadmap/gm-system.md](../roadmap/gm-system.md),
  [../adr/0110-gm-content-is-catalog-and-adaptation-never-invention.md](../adr/0110-gm-content-is-catalog-and-adaptation-never-invention.md),
  [../adr/0097-gm-trust-is-gmprofile-level.md](../adr/0097-gm-trust-is-gmprofile-level.md),
  [../adr/0141-story-room-access-is-player-side-join.md](../adr/0141-story-room-access-is-player-side-join.md)

### Beta Reset (#3055 PR 2, PR 3)
Guarded management command that wipes every play-provenance row back to a pristine
CG/authoring-only baseline at the alpha→beta cutover, filtering on the acquisition-
provenance ledger (ADR-0206). Never an admin surface; four independent guards (hardcoded
constant, one-way DB latch, typed confirmation phrase, verified-fresh-backup precheck)
must all pass before `--execute` touches a row; defaults to a dry-run.

- **Models:** `ReleaseLatch` (`released_at`, `released_by` PROTECT AccountDB, `note`)
- **Services:** `world.beta_reset.services.wipe_pristine_world` /
  `preview_pristine_world_wipe` / `mark_released`; `SCOPE_TABLE` is the introspectable
  per-model delete/filter list (wholesale vs provenance-filtered)
- **Cutover policy (PR 3):** `world.beta_reset.cutover.run_beta_cutover` / `plan_cutover`
  (roster characters, reserved original characters and `--carry-over` characters are released
  to Available and progress-reset, then the wipe runs, one transaction);
  `world.beta_reset.progress.reset_character_progress` / `plan_progress_reset`;
  `world.roster.services.activity.is_reserved_against` /
  `end_all_tenures_to_available`; `world.distinctions.services.delete_character_distinction`
- **Commands:** `arx manage beta_reset [--execute --confirm "..." --backup-verified-at ...
  --carry-over <sheet id>]`,
  `arx manage mark_beta_release --released-by <username>`
- **Source:** `src/world/beta_reset/`, `src/world/management/commands/beta_reset.py`,
  `src/world/management/commands/mark_beta_release.py`
- **Details:** [beta_reset.md](beta_reset.md) · ADR-0206 · ADR-0207 · ADR-3055

### Scenes
Roleplay session recording with participant tracking, interaction logging, persona-based identity, social
action consent flow, and a three-mode non-combat round framework. Every pose and say line is rendered
with its actor at display time by `line_rendering.render_line` (#3858, ADR-0299; `line` on the
WebSocket payload and `InteractionListSerializer`).
Who is in a scene is read off its log
(`participation.py`, #3867, ADR-0300): the first room-heard line is the entrance, a present character
without one stands at the threshold (marked in the Here panel, not addressable room-heard).

- **Surroundings on checks (#4638):** `SceneCheckModifier.modifier_level`/`modifier_size`,
  authored together on the scene admin's `SceneCheckModifierInline`, value a surroundings
  modifier from the check value table at its own level; blank keeps the flat value.
- **Played NPCs (#4418, ADR-4418):** a story NPC is auto-accepted as a target whoever plays
  it. When one acts on a PC with a contested social template (social, single target) the PC
  rolls `ActionTemplate.resist_check_type` (`start_resisted_action_resolution`, difficulty
  from the NPC's `check_type` rating, `checks.services.mirrored_outcome` picks the
  consequences); `request_is_resist_only` / `ResistOnlyError` refuse DENY unless the
  category is `refusable_from_npcs`; `resist_only` is on the request and target
  serializers. Cast list: `cast_list_services.scene_cast_list`,
  `GET /api/scenes/{id}/cast-list/` (`CastListEntry` incl. `opponent_ids`). GM tools take a
  `scene_id` (`RunsScenePrerequisite`): `offer_npc`, `take_back_npc`, `voice_crowd`,
  `describe_crowd` (`CombatOpponent.voice_persona`), `place_npc_in_scene`. Details:
  [scenes.md](scenes.md)
- **Models:** `Scene` (incl. `running_beat` FK → `stories.Beat`, nullable, #3425 — the beat this
  scene is currently running, set by `RunBeatAction`/cleared by `finish_scene_full`; see
  stories.md's "Session prep"), `SceneClock` (#3567 - an authored countdown on the beat a scene
  is running: `scene`/`beat` FKs, `size`/`filled`, `closed_at`/`closed_reason`
  (`SceneClockClosedReason`); one open clock per beat (`UniqueConstraint`); see scenes.md's
  "Scene clock" and ADR-0264), `SceneParticipation`, `Persona`, `SceneActionRequest`, `SceneActionTarget`,
  `SceneCastPullDeclaration`,
  **Round framework (#1351):** `SceneRound` (room-anchored non-combat round — `room` FKs
  `evennia_extensions.RoomProfile` since #2608, as do `Place.room` and `SpeakerQueue.room`;
  fields: `mode`
  (`SceneRoundMode`), `advance_quorum_pct`, `max_actions_per_round`, `per_target_repeat_lock`;
  `mode`/`start_reason` orthogonal — danger rounds are STRICT, ensured via
  `ensure_round_for_acute_condition`, #1466), `SceneRoundDefaultsConfig` (singleton pk=1 — staff-tunable
  defaults: `default_mode`, `advance_quorum_pct`, `max_actions_per_round`, `per_target_repeat_lock`,
  `anti_spam_seconds`, `abandonment_grace_rounds` (#1479: N action-driven beats an abandoned downed
  victim waits before fate resolves; default 2); accessed via `get_scene_round_defaults_config()`),
  `SceneActionDeclaration`
  (per-round ledger; `is_immediate=True` for OPEN/POSE_ORDER actions, `is_immediate=False` for STRICT
  deferred declarations; carries `target_persona` FK; multiple rows per participant per round up to
  `max_actions_per_round`; `succor_target` FK (`SceneRoundParticipant`) + `succor_resolution` (float,
  cached graded outcome) for the scene-round Succor sibling, #1744), `SceneRoundParticipant`,
  `Boon` (#2540, `boon_models.py` — the payload of a structured social ask, 1:1 with its
  `SceneActionRequest`: `kind` (`BoonKind`: MONEY/HELD_ITEM/VAULT_ITEM/DEED/MATERIAL), `amount`,
  `item_instance`, `deed_text`, `fulfilled_at`, `material_category` (nullable FK →
  `items.MaterialCategory`, MATERIAL asks only).
  `character_has_item_pointer(*, sheet, item)` (`boon_services.py`) —
  the exact-pointer predicate for a named-item ask: True when the roster entry holds a
  discovered ITEM-target clue, a KNOWN codex entry, or known secret knowledge naming the
  instance (or its template with no instance pinned) — see `ClueTargetKind.ITEM` and the
  matching `CodexEntry`/`Secret` item-pointer FKs below. **Wired into `validate_boon_ask`
  (2026-08-27 ruling, slice 3):** `_validate_held_item_ask`/`_validate_vault_item_ask` also
  require `character_has_item_pointer(sheet=asker_sheet, item=item)` (`asker_sheet` threaded
  from `create_action_request`'s `initiator_persona`) — a pointer-less ask on a valid,
  target-held item id fails with a neutral message, never revealing whether the item exists.
  `pointer_known_items_for_target(*, asker_sheet, target_persona)` is the boon-options display
  seam: the asker's pointer-known items relevant to one target (held or vault-accessible),
  batched from the asker's own pointers, never a browse of the target's holdings — surfaced as
  `boon-options`' `pointer_items` (requires an `initiator_persona` query param owned by the
  caller, since this reveals private knowledge). **Co-presence gate (2026-08-27 fix wave 3):**
  returns `[]` (200, never an error) unless the asker and target currently share an active scene
  (`_asker_and_target_share_an_active_scene`, reusing `interaction_services.get_active_scene`) —
  `pointer_items` must not become a remote discovery surface for holder identity. Named-item ask
  validation is unaffected; the action-dispatch flow itself does not enforce scene co-presence on
  `target_persona` (verified, not fixed — see `world/scenes/CLAUDE.md`).
  Slice 2 wired the full loop (`boon_services`):
  `BoonAsk` + `validate_boon_ask` (dial-1 ask-time eligibility — an ask the target could not
  grant never exists: penniless-target money, unheld item, empty deed rejected before any row).
  **Money asks are relative sum tiers (#2540 ruling): `BoonSumTier` MINOR/FAIR/GREAT *to the
  target* (PLACEHOLDER pcts of their purse), never raw coppers — nothing to probe a purse with;
  `boon_sum_values` is the UI display seam (tier → concrete coppers, OOC reveal accepted) and
  the coppers freeze onto `Boon.amount` at ask time.** The `boon` action key on
  `BoonAction` (`actions/definitions/social.py`) + `ActionTemplate`/`boon`-consent-category seeds,
  `npc_boon_tier_shift` (the mandatory dial-2 NPC band — for money and material, the chosen tier
  IS the band, fed into
  `resolved_difficulty_word(extra_tier_modifier=…)`; piloted defenders are never band-shifted),
  and the `boon` resolver (`register_resolver`) — fulfillment + the per-Boon stacking affection
  cost (`BOON_AFFECTION_COST`, PLACEHOLDER) fire on BOTH consent paths, never via `execute()`.
  Every kind fulfills: MONEY via `currency.transfer`, VAULT_ITEM via the org vault's audited
  withdraw (target as authority, asker as recipient), HELD_ITEM via a lean sheet-level
  hand-over (`items.services.holding.hand_item_over`) with an `OwnershipEvent(TRANSFERRED)`
  snapshotting the scene's presented personas, MATERIAL via `world.items.gems.buckets`'
  spend/credit pair (amount computed fresh AT FULFILLMENT — tier pct of the target's bucket,
  min 1, never frozen at ask time like money) — and DEED RP-only.
  **MATERIAL kind + honest unavailability (slice 3, #2540):** `BoonAsk.material_category_id` +
  `sum_tier` (reuses money's tier labels; NEVER a computed value — deliberate money asymmetry).
  The boon-options endpoint's `material_categories` is the STATIC public `MaterialCategory` list
  (`[{id, name}]`), never filtered by the target's holdings (a filtered picker would leak wealth
  OOC — the ruling accepts the honest-refusal boolean reveal at ask time instead).
  `check_boon_availability`, called right after `validate_boon_ask`, raises `BoonUnavailable`
  (distinct from `ValidationError`) when a well-formed MATERIAL ask names an empty bucket — for
  BOTH NPC and piloted targets, before any request row exists (no roll, no consent burn, no
  affection drain). `SceneActionRequestViewSet.create` maps `BoonUnavailable` to a 200
  `{"boon_refused": true, "detail": ...}` (non-error UX; chosen over a 400 since the existing
  payload-less-boon guard's 400 has no FE error surface today). **Explicit dispatch (recon trap
  fix):** `validate_boon_ask`/`fulfill_boon` dispatch on `kind` through explicit per-kind tables
  (`_BOON_ASK_VALIDATORS`/`_BOON_FULFILLERS`) — an unhandled kind raises `ValueError` loudly
  instead of silently falling through to DEED's handling (the original if/elif chains' trap).
  **Ask flavors (slice 3, #2540):** three sibling `ActionTemplate` singletons over the same
  Boon payload — Con a Boon (`boon_con`, Con check), Charm a Boon (`boon_charm`, Seduction
  check), Menace a Boon (`boon_menace`, Intimidation check, +1 tier like Seduce-harder-than-
  Flirt) — join plain `boon` in `BOON_ACTION_KEYS` (the frozenset replacing the old single
  `BOON_ACTION_KEY` everywhere: the server payload guard, the resolver registration loop, and
  the FE `ActionPanel` gate). All four share the `boon` consent category and one resolver
  registration loop — one opt-in, one fulfillment path; only the check type differs per
  flavor (rejected: a `flavor` payload field selecting the check type at resolution time — the
  check type belongs on the template, ADR-0235).
  **Standing-gap audacity shift (slice 3, #2540):** `npc_boon_tier_shift` (dial 2's NPC band)
  now sums the existing relative-cost band with `_rank_gap_shift`, one difficulty tier per
  `RANK_GAP_TIER_BANDS` (PLACEHOLDER magnitudes) threshold crossed by how far the asker's
  inverted `social_rank` sits below the target's — asking a much higher-standing NPC is
  harder; punching down or asking an equal never adds a tier. NPC-only: a piloted target's own
  `difficulty_choice` always rules (`action_services.py`'s piloted call site omits
  `extra_tier_modifier` by design, per the July piloted-consent ruling). See ADR-0235.
- **The "is trying to" line (#5381, ADR-5381-L, ADR-5381-M):** while a scene action waits for its
  target, the interaction it was sent with reads "<Actor> is trying to <attempt phrase>[ <aim>]."
  `ActionTemplate.attempt_phrase` (staff-written, `{target}` required; `actions/attempt_phrases.py`:
  `validate_attempt_phrase`, `render_attempt_phrase`, `TargetPronouns`) and `ActionTemplate.key` (the
  coded action's registry key; `ActionTemplate.objects.for_action(key=, name=)`,
  `actions.registry.social_action_for_template`). `SceneActionRequest.aim` (120 characters, one
  line; `ACTION_AIM_MAX_LENGTH`) and `SceneActionRequest.source_interaction` (the pose, say,
  whisper or table talk it was sent with). `world/scenes/pending_actions.py`: `clean_aim`,
  `source_interaction_for`, `attempt_text`, `attempt_line`, `own_attempt_line`,
  `pending_requests_by_interaction`, `pending_actions_payload`,
  `notify_request_interaction_changed`. `create_action_request(..., aim="", source_interaction=None)`;
  the create endpoint takes `aim` and `interaction_request_id` and the request serializer sends
  `aim` and `attempt_line`. See `docs/systems/scenes.md`, "The scene reads that she is trying it".
- **Abstract base:** `DefenderConsentFields` (`action_models.py`) — shared by `SceneActionRequest` and `SceneActionTarget`; carries `difficulty_choice` (DifficultyChoice plausibility band, authored by the defender), `resolved_difficulty`, `resist_effort_level` (EffortLevel, optional active resistance).
- **Effort/difficulty split:** The initiator declares `effort_level` (EffortLevel) at dispatch; the defender authors per-target `difficulty_choice` at consent. The resolver adds `EFFORT_CHECK_MODIFIER[effort_level]` to the check pool and charges the initiator social fatigue. The defender's plausibility base + optional `compute_resist_increment()` produce the numeric `difficulty_override`; active resistance charges the defender `RESIST_FATIGUE_BASE` social fatigue.
- **Social action consent:** `SceneActionRequest` owns the full lifecycle (dispatch → consent → resolution) for the primary target; `SceneActionTarget` rows carry additional targets, each with independent consent and result. Resolvers fire once per accepted target (primary via `respond_to_action_request`, additional via `respond_to_action_target`).
- **Key Functions:**
  - `create_action_request(scene, initiator_persona, target_persona, action_key, ..., effort_level)` dispatches a request; NPC targets (primary or additional) auto-accept immediately (#2214), guarded so an unresolvable request stays PENDING instead of raising. Before any row exists it refuses a social action a target's consent settings close to the sender, with `<target> is not receptive.` (#5412; `_refuse_closed_social_targets`), and a contested social template with no consent group against a player character.
  - `respond_to_action_request(action_request, decision, difficulty=None, resist_effort="")` — primary-target consent + resolution; defender supplies plausibility band + optional active resistance.
  - `respond_to_action_target(action_target, decision, difficulty=None, resist_effort="")` — per-additional-target consent + resolution (never touches siblings).
  - `broadcast_scene_message(scene, action)` — pushes scene state to participants via WebSocket.
  - `create_scene_in_room(room, *, name, privacy_mode, event=None, by_account=None)`
    (`place_services.py`, #5753) — the one creator of a scene held in a room; announces it to the
    room when it commits, on the web and on telnet.
  - `ensure_scene_for_location(room, privacy_mode=None)` (`place_services.py`) — find-or-create the
    active scene for a room. Returns the existing active scene unchanged (caller's `privacy_mode`
    ignored on reuse); when creating, derives `privacy_mode` from the room when omitted —
    PUBLIC if publicly listed, else PRIVATE.
  - `ensure_scene_participation(scene, character)` (`interaction_services.py`) — create a
    `SceneParticipation` for the character's account in the scene if one does not already exist.
    Public API consumed by combat to record fighters as first-class scene participants, and by
    a standalone cast made in the scene's room to record its caster (#3771).
  - `narrate_privately(character, text)` (`interaction_services.py`): Narrator whisper to ONE
    character on both channels (#3574); extracted from `announce_dormant_perks`, reused by
    combat/magic fizzle and lapse narration.
  - **Round framework (`round_services.py`, #1351):**
    - `get_scene_round_defaults_config() -> SceneRoundDefaultsConfig` (`models.py`) — get-or-create the singleton config.
    - `active_round_for_room(room) -> SceneRound | None` — public service; returns the active
      (non-completed) round for a room, or None. One-active-round-per-room constraint makes
      `.first()` unambiguous. Consumed by `SceneDetailSerializer.get_active_round` (#1467).
    - `actions_this_round(scene_round, participant) -> int` — declaration count for a participant.
    - `distinct_actors_this_round(scene_round) -> int` — distinct participants with declarations this round.
      Both skip a Rally record (`SceneActionDeclaration.is_rally`, #3771): a Rally is a social slot
      of its own, once a round for each helper.
    - `record_pose_order_action(scene_round, participant, target_persona=None)` — write an `is_immediate=True` ledger row.
    - `advance_pose_order_round_if_quorum(scene_round) -> SceneRound` — advance `round_number` when quorum met (round stays DECLARING).
    - `scene_round_is_complete(scene_round) -> bool` — quorum-gated (#1480): True when ≥ `ceil(advance_quorum_pct / 100 × present_active_count)` present ACTIVE `can_act` participants have a deferred (`is_immediate=False`) declaration; at 100 reduces to unanimity. Absent and present-`not can_act` participants are implicit passes.
    - `resolve_scene_round(scene_round)` — social-only resolver: runs CHALLENGE declarations in
      initiative order, fires end tick, advances round. **AFK own-peril skip (#1480):** an undeclared
      present `can_act` participant is excluded from the END-tick target set so their own acute
      conditions don't advance (ADR-0004). **Downed-victim narrowing (#1479):** a DOWNED victim's
      acute peril (Bleeding Out) advances on the END tick only when the peril's `source_character`
      declared this round (`hostile_drove_round`); otherwise the peril HOLDS and
      `ConditionInstance.abandoned_since_round` is stamped (`mark_abandoned`) when a potential
      rescuer is present. After the END tick, `_resolve_abandonment_grace` resolves any victim whose
      `round_number − abandoned_since_round ≥ SceneRoundDefaultsConfig.abandonment_grace_rounds` via
      `world.vitals.services.resolve_abandonment`; a resolved peril lets the danger round auto-end.
    - `advance_scene_round(scene_round, *, acted_by=None)` and
      `advance_scene_round_for_action(scene_round, *, acted_by=None)` — the OPEN/POSE_ORDER tick.
      `acted_by` is whose action drives it. A dying participant who did not act is left out of the
      whole tick unless a hostile party drove the round, and a conscious faller who did not act
      lands at 1 health (#5664).
    - `idle_character_ids(scene_round, acted_by=None)` — participants who could act and took no
      action this round; `resolve_scene_round` spares them in a fall too.
    - `resolve_solo_abandoned_victims(room, *, departing=None)` (#1479 Task 8) — when a departure
      removes the last potential rescuer, any still-downed victim's fate resolves immediately via
      `resolve_abandonment`; wired into `typeclasses.rooms.Room.at_object_leave`. `departing` is
      excluded from the rescuer check so the mover is not counted as a remaining rescuer.
    - `maybe_resolve_scene_round(scene_round)` — resolves iff `scene_round_is_complete` is True.
  - **Scene-round Succor (#1744) — the non-combat sibling of combat's Succor maneuver:**
    - `declare_succor_scene(participant, ally)` (`round_services.py`) — writes/updates a deferred
      `SceneActionDeclaration.succor_target` for the current round; always names a specific ally
      (mirrors `world.combat.services.declare_succor`).
    - `ensure_succor_challenges_for_round(scene_round)` (`succor_content.py`) — round-resolution
      pre-pass: binds a Succor `ChallengeInstance` to each protected ally declared this round.
      Called from `resolve_scene_round` right before `_resolve_scene_declarations`. No prior
      scene-round "bind a reactive challenge" plumbing existed — this is the scene-round
      equivalent of combat's `_ensure_succor_challenges`, keyed off
      `SceneActionDeclaration.succor_target` instead of `CombatRoundAction`.
    - `SceneRoundContext.get_cover_for(target, damage_type)` (`round_context.py`) — resolves and
      caches this round's Succor cover multiplier on `SceneActionDeclaration.succor_resolution`,
      mirroring `CombatRoundContext.get_cover_for`'s caching contract.
    - `SuccorSceneAction` (`actions/definitions/rounds.py`, key `"scene_succor"`) — the REGISTRY
      dispatch surface wrapping `declare_succor_scene`; shared by telnet `scene succor <ally>`
      (`CmdScene`) and the web dispatcher.
  - **Out-of-combat sudden-harm Interpose (#1316) — the non-combat sibling of combat's Interpose
    maneuver, for one-shot ambush/trap damage rather than a recurring hazard tick:**
    - `PendingSuddenHarm` (`models.py`) — one-shot damage payload held pending a reactive Interpose
      beat: `target_sheet` (OneToOne `CharacterSheet`), `scene_round` FK, `amount`, `damage_type`
      (nullable FK), `source_description`, `source_sheet` (nullable FK, who caused the harm, #5664).
    - `arm_or_apply_sudden_harm(target, amount, damage_type, *, source_description="",
      source_character=None)`
      (`sudden_harm.py`) — called from `world.mechanics.effect_handlers._deal_damage`; applies
      immediately via `apply_resolved_damage` below `sudden_harm_interpose_threshold` or with no
      bystander present, else binds an Interpose `ChallengeInstance`, bootstraps a DANGER round
      (`ensure_round_for_acute_condition`), and creates a `PendingSuddenHarm` row.
    - `declare_interpose_scene(participant, ally)` (`round_services.py`) — writes/updates a
      deferred `SceneActionDeclaration.interpose_target` for the current round; named-ally only
      (mirrors `declare_succor_scene`'s #1744 narrowing).
    - `resolve_pending_interpose_harm(scene_round)` (`sudden_harm.py`) — called from
      `resolve_scene_round` right after the END tick; resolves each pending harm via the unchanged
      `world.combat.services.dispatch_interpose` against this round's `interpose_target`
      declaration (if any), applies the result via `apply_resolved_damage`, then cleans up the
      `ChallengeInstance` and `PendingSuddenHarm` row. No declaration -> full harm lands (AFK-safe
      default).
    - `InterposeSceneAction` (`actions/definitions/rounds.py`, key `"scene_interpose"`) — the
      REGISTRY dispatch surface wrapping `declare_interpose_scene`, registered and callable via
      the web dispatcher (`Action().run()`) and telnet (`scene interpose <ally>`,
      `commands/scene.py`'s `CmdScene`, mirroring `scene succor <ally>`).
  - **Scene administration (`scene_admin_services.py`, #1445):**
    - `actor_can_administer_scene(actor, scene) -> bool` — permission gate; True for GM/Staff characters (`is_story_runner`), staff accounts, scene co-owners (`is_owner=True`), or the scene's GM (`is_gm=True`).
    - `actor_owns_scene(actor, scene) -> bool` — the same gate without the scene's GM.
    - `resolve_actor_account(actor) -> AccountDB | None` — controlling account for a PC actor; None for GM/Staff/NPC.
    - `add_present_as_co_owners(scene, room)` — mark every present character with a controlling account as a co-owner at scene creation (anti-grab: latecomers are non-owners).
    - `finish_scene_full(scene, by_account=None)` — full scene-finish orchestration: `finish_scene()` → `on_scene_finished()` → `broadcast_scene_message(END)` on commit. Idempotent. The one path a room's scene ends by, a completed event included (#5774). (The deferred fatigue reset went with the dawn wipe, #5381.)
    - `set_scene_round_mode(scene_round, *, mode, advance_quorum_pct, max_actions_per_round, per_target_repeat_lock) -> SceneRound` (`round_services.py`) — apply mode/knob changes in-place; raises `RoundModeError` on STRICT-exit with pending declarations (#1466 removed the DANGER-immutable block — danger rounds are ordinary STRICT rounds). #1480: after applying, re-checks completion on a DECLARING STRICT round so a quorum change takes effect immediately.
    - `ensure_round_for_acute_condition(character_sheet) -> SceneRound | None` (`round_services.py`) — ensure an active scene round for the room (enrolling everyone present); creates a STRICT `SceneRound(start_reason=DANGER)` when none active, else the peril rides the existing round (#1466; renamed from `auto_start_or_extend_danger_round`).
- **Read-visibility surface (canonical):**
  - `Scene.objects.viewable_by(account)` — queryset; staff=all, auth non-staff=public OR participant,
    anonymous=public. Use in `get_queryset()` / filter chains.
  - `scene.is_viewable_by(account)` — per-instance predicate; same semantics; uses
    `participations_cached` (zero queries for identity-mapped scenes). Use in object-permission checks.
  - `Interaction.objects.visible_to(account, persona_ids=..., since=...)` — queryset; the
    pose-level read tiers (room-heard public, pinned party, present/participated, GM-of-scene;
    very-private excluded except for the party). Consumed by `InteractionViewSet.get_queryset`
    and `SceneViewSet.highlight_reel`.
  - **Do not inline this logic.** `SceneViewSet`, `ReadOnlyOrSceneParticipant`, the combat
    encounter read gate, and the interaction/reel read gates all consume these forms.
- **Highlight reel (#1241; re-ranked #2161; nominations #3738):** `GET /api/scenes/{id}/highlight-reel/` — a
  fully-sealed featured moment + ranked index, carrying `reaction_count` per pose only.
  Ranked by all-time `Nomination` count first (survives weekly settlement; never counted out
  loud, a nomination is invisible), `InteractionReaction` count as tie-break, recency last;
  GM-tagged poses headline. Filtered through `Interaction.objects.visible_to`. Frontend:
  `HighlightReel` (`frontend/src/scenes/components/`) — direct-mounted (no extra Accordion
  wrapper, it's already self-collapsing) in the `/game` right sidebar's Room tab by
  `RoomPanel` (`frontend/src/game/components/`), in addition to its original mount on
  `SceneDetailPage`.
- **API Endpoints:** `GET/POST /api/action-requests/`, `POST /api/action-requests/{id}/respond/`,
  `GET /api/action-targets/` (read-only; filterable by `scene` + `status`; surfaces pending
  additional-target consent rows for the authenticated player's personas).
- **Frontend:** `ConsentPrompt` polls both `GET /api/action-requests/?scene={id}&status=pending`
  and `GET /api/action-targets/?scene={id}&status=pending` every 5 s and renders amber consent cards for
  each; additional-target accepts/denies pass `target_persona_id` to the shared respond endpoint.
- **Privacy ↔ room-publicness invariant (#1287):** a Scene in a publicly-listed room must be PUBLIC;
  `Scene.save()`/`clean()` enforce this via `_validate_privacy_against_room()`;
  `ensure_scene_for_location` derives the default. Shared helper: `room_is_publicly_listed(room)`
  in `evennia_extensions/models.py`. See [scenes.md](scenes.md) §"Scene Privacy ↔ Room-Publicness Invariant".
- **Scene admin actions (#1445):**
  - `StartSceneAction` (key `"start_scene"`, `actions/definitions/scenes.py`) — creates scene + grants co-ownership to all present PCs; records actor as non-owner participant if scene already exists. **Web convergence (#3069):** `SceneViewSet.perform_create` (`world/scenes/views.py`) dispatches this Action instead of a bespoke `Scene.objects.create`, so the web "Start Scene" button now gets the same privacy derivation + co-owner/GM enrollment telnet always had.
  - `FinishSceneAction` (key `"finish_scene"`, `actions/definitions/scenes.py`) — finishes active scene; gated by `actor_can_administer_scene`.
  - `SetRoundModeAction` (key `"set_round_mode"`, `actions/definitions/rounds.py`) — changes mode/knobs of active round; gated by `actor_can_administer_scene`; `costs_turn=False`.
  - `TruncatePrecaptureAction` (key `"truncate_precapture"`, `actions/definitions/scenes.py`, #3069 sub-item 4) — lists/truncates pre-scene-captured poses; gated by `actor_owns_scene`. See [scenes.md](scenes.md) §"Pre-scene RP capture".
- **Pre-scene RP capture (#3069 sub-item 4):** `StartSceneAction`'s new-scene branch now folds prior unattached (`scene=None`) poses into the scene via `world/scenes/precapture_services.py`'s `capture_prescene_interactions` — present authors attach immediately, absent authors get a `PrecaptureConsentRequest` (`precapture_models.py`) needing explicit accept (`world/scenes/precapture_offer_handler.py`'s telnet `accept precapture`/`decline precapture` + web `PrecaptureConsentRequestViewSet`). See [scenes.md](scenes.md) §"Pre-scene RP capture" for the full design (candidate window, privacy invariants, truncation).
- **`CmdScene`** (`commands/scene.py`) — telnet face for `scene start [name]` / `scene finish` / `scene round [open|pose_order|strict] [quorum=<pct>] [cap=<n>] [lock=on/off]` / `scene capture [<n>]` (#3069) / `scene status`. Thin over the Actions above; no business logic.
- **`is_story_runner`** character property (`typeclasses/characters.py`) — `False` on base `Character`; `True` on `GMCharacter` and `StaffCharacter` (`typeclasses/gm_characters.py`); used by `actor_can_administer_scene` as the GM/Staff fast-path.
- **API endpoint:** `POST /api/scenes/{id}/set-round-mode/` — coarse-gated `IsSceneGMOrOwnerOrStaff`; dispatches `SetRoundModeAction`; returns updated scene detail.
- **`active_round` read field on `SceneDetailSerializer`** (#1467): nullable nested field serialized by
  `SceneRoundSerializer` (read-only). Exposes `mode`, `advance_quorum_pct`, `max_actions_per_round`,
  `per_target_repeat_lock`, `status`, `round_number`, `is_danger`. `null` when no location or no active round.
- **`RoundSettingsDialog`** (React, `frontend/src/scenes/components/RoundSettingsDialog.tsx`, #1467):
  GM/owner/staff-gated (`viewer_can_gm && is_active`) dialog for setting round mode and knobs;
  consumes `active_round` from the scene detail and dispatches `useSetRoundMode` →
  `POST /api/scenes/{id}/set-round-mode/`. Wired into `SceneHeader.tsx`.
- **Reaction windows (#904):** `ReactionWindow`/`WindowReaction` (`reaction_models.py`):
  a timed window on a scene event that a kind-specific choice vocabulary + effect handlers
  attach to (`ReactionKindConfig`, registered per kind via
  `reaction_services.register_reaction_kind`, usually from the owning app's `AppConfig.ready()`).
  `ReactionWindowKind` (`world.scenes.constants`): `ENTRANCE` (Make an Entrance), `KUDOS`
  (`react-to-interaction`'s lazy-open kind, #911), `SPREAD_ASSIST` (Acclaim the Telling, sidecar
  `societies.SpreadAssistTarget` boosting a `LegendEntry`'s spread, #915), `WITNESS` (Witness a
  Public Act, sidecar `justice.WitnessReactionTarget` linking to the `LegendEntry` bystanders
  react to, #2987, hidden/`public=False` so reports stay anonymous; handler
  `justice.reaction_kinds.WITNESS_KIND` resolves "report" immediately, on reaction,
  as one `justice.report_witnessed_crime` call per `DeedCrimeTag` on the deed against
  the deed-time actor persona; "intervene"/"ignore" have no mechanical effect). A
  WITNESS window opens from the deed-creation call sites themselves:
  `societies.services.create_solo_deed`/`create_legend_event` take an
  `interaction` keyword and call `justice.reaction_kinds.open_witness_window`
  right after the deed's #1464 reach fork when the caller passed an
  `interaction`, the deed's room is publicly listed, and the deed carries a
  `justice.DeedCrimeTag`; a social-pose solo deed with no interaction opens
  none. Bystanders learn a WITNESS window exists via
  `GET /api/reaction-windows/pending/` (`ReactionWindowViewSet.pending`,
  `reaction_views.py`, #2987 Task 4) rather than the interaction feed a
  hidden kind never surfaces on: `?kind=` defaults to `witness`, scoped to
  the caller's active persona (`active_persona_for_sheet`, never
  `primary_persona`) via the same eligibility `react_to_window` enforces
  (scene participation + `can_view_interaction`), excluding the persona's
  own deed, already-reacted windows, and settled windows. Each item carries
  `id`/`interaction_id`/`scene_id`/`kind`/`choices` only, never a reactor
  list, keeping report anonymity intact on the read side too. Today only
  combat-aftermath deeds reach this: `world.combat.services
  ._apply_aftermath_rules` sets `ResolutionContext.interaction`
  (`world.checks.types`) to the encounter's already-created OUTCOME
  interaction before its consequence pool fires `_legend_award`, which
  forwards it through. The generic scene-action pipeline is a named gap
  (see the comment at `world.scenes.action_services` line 931,
  `_resolve_action_against_persona`): its result interaction is created
  after `apply_resolution` runs, and its `ResolutionContext` never sets
  `participants`, so a `LEGEND_AWARD` effect cannot fire there at all today.
  Also unwired: no authored `LEGEND_AWARD` `ConsequenceEffect` carries crime
  kinds, so the first live producer of a public, crime-tagged,
  interaction-anchored deed needs that content authored. A kind needing
  per-window data beyond the generic `ReactionWindow` row carries a 1:1
  sidecar model (the `SceneEntryEndorsement` pattern) rather than widening
  `ReactionWindow` itself.
- **Places (#1866):** `Place`/`PlacePresence` (`place_models.py`) — a named sub-location
  within a room. `JoinPlaceAction`/`LeavePlaceAction` (`actions/definitions/places.py`)
  are the seam both `PlaceViewSet` (`place_views.py`) and telnet `CmdPlaces` (`places`,
  `commands/places.py`) dispatch through. The web acts for the character the tab plays, and
  moving to another room by any way gives up the seat (`Character.settle_into_room`, #5774);
  logging out and changing face keep it.
- **Block/Mute/Friendship (#1278, #1727, #2170, #2996):** the OOC safety + connection
  primitives, all keyed on `PlayerData`/`RosterTenure` (never derived from IC relationships).
  Rivalry is the exception and left this set in #3957: antagonism consent is now an IC
  declaration (mutual hostile relationship labels), not an OOC pairing.
  `Block` (mutual, account-first by default since #2996) and `Mute` (one-way, also account-first
  by default) are the enforcement primitives every OOC delivery seam (mail, journal
  reactions/feed, event invites, kudos, pages/tells, friend adds) consults via the shared query
  helpers `block_services.account_block_active`/`blocked_player_ids_for` and
  `mute_services.account_muted`/`muted_player_ids_for`; `Friendship` is the positive
  connection primitive (`friend_services.py`) feeding the `FRIENDS_WHITELIST` consent mode
  (`RIVALS` reads `relationships.services.mutual_hostile` instead since #3957). A friend or
  consent list row names a tenure and the face that was shown (#5403, ADR-5403-E). See `world/scenes/CLAUDE.md`'s Block/Mute entries and ADR-0204 for the full seam table.
- **Perception & altered reality (#2997):** three axes for "who perceives what is
  real" — room-broadcast membership exclusion (Axis 1, `register_broadcast_exclusion`/
  `resolve_broadcast_exclusions` in `flows/service_functions/perception_registry.py`),
  per-viewer content shape/tiering on a recorded event (Axis 2, ADR-0170 snapshot vs
  ADR-0214 live recompute — deliberately not unified), and downstream read-time
  feed filtering (Axis 3, mute/block/`visible_to`). Orthogonal canonical check seam:
  `resolve_perception_check(observer_sheet, *, level, word=DifficultyChoice.NORMAL, specialization=None, scene=None, ease=0, silent=False)`
  (`world/checks/perception_services.py`) — the one AD&D-style roll every
  perceive-the-real mechanic resolves through; ADR-0033 boundary: reveals wrongness,
  never identity. See [scenes.md](scenes.md) §"Perception & altered reality" for the
  full taxonomy and decision checklist.
- **Reliable pose delivery — idempotent submission + safe drafts (#3760):** `PoseSubmission`
  (`persona`/`client_request_id`/`interaction` nullable, `UniqueConstraint` on
  `(persona, client_request_id)`) is the idempotency ledger `idempotent_record_interaction`
  (`interaction_services.py`) writes on acceptance, in the same transaction as the
  `Interaction` it points to; a retried `client_request_id` with matching
  `comparison_fields` replays (no re-roll, no duplicate row, no second broadcast), a
  mismatched replay is a `payload_conflict`, and a race between two retries resolves via
  the `IntegrityError`-catch-and-reread path. `record_fn` (default `record_interaction`)
  lets a caller substitute a differently-shaped recorder — `WhisperAction` passes
  `record_whisper_interaction` so its ephemeral-scene branch keeps whisper delivery
  receiver-scoped instead of leaking to the whole scene, a real privacy-preserving
  generalization found during implementation. Writer-only lookup: `GET
  /api/play/submissions/{client_request_id}/` (`PoseSubmissionDetailView`,
  `play_views.py`, a plain `APIView` under the existing `/api/play/` convention, not a
  `/api/scenes/...` ViewSet) — 404s for a non-owner rather than 403ing. Cleanup:
  `pose_submission_cleanup_task` (`tasks.py`, alongside the pre-existing
  `block_finalize_task`) prunes rows older than 24h, registered hourly via
  `world.game_clock.task_registry`. `_resolve_pose_place` (`actions/definitions/
  communication.py`) requires a genuine `PlacePresence` before trusting a
  client-asserted place id for tabletalk sends. Frontend: `useDraftStore`
  (`frontend/src/game/useDraftStore.ts`) persists one draft per account/persona/
  conversation to `sessionStorage` — the composer's single source of truth for its own
  text since #3784 (`draft.content` is the textarea's value; no parallel local string) —
  preserving the original send `mode` across an
  unmodified retry (never re-derived from whatever mode is live at retry time — closes
  a real privacy leak where a stranded whisper draft could redispatch as a public
  say/pose) and re-capturing it fresh only on a genuine content edit;
  `reconcileStoredDrafts` (called from `useGameSocket.ts`'s reconnect handler) resolves
  stranded drafts against the lookup endpoint; a per-character connection-generation
  counter discards belated frames/callbacks from a superseded connection; and the
  room-anchor composer's `draftScope` is keyed on the character's actual physical room
  id (`GamePage`'s `roomData?.id`), not a constant string, so walking through an exit no
  longer carries unsent text into the wrong room's composer — with the entry-time
  placeholder (`room:unknown`, before the first `room_state`) declared provisional
  (#3784) so a draft typed during "Entering world" moves into the room once it is
  identified instead of being stranded under the placeholder. See
  [scenes.md](scenes.md) §"Reliable Pose Delivery — Idempotent Submission & Safe
  Drafts" for the full contract.
- **Outcome delivery (#3807):** a resolved social-check result, treatment outcome, or cast
  outcome pose is delivered live, on commit, via `deliver_outcome_interaction`
  (`interaction_services.py`): no persisted row goes undelivered. `push_interaction` gained
  an optional `location` kwarg for Narrator-authored rows (the Narrator's character is never
  physically placed). See "Result delivery" in [scenes.md](scenes.md) and ADR-0297.
- **Integrates with:** roster (characters), stories (EpisodeScene join), instances (preservation check),
  flows (auto-logging via message_location), combat (encounter read gate + participation convergence via
  `Scene.objects.viewable_by` / `ensure_scene_participation`),
  actions (`SCENE_ADAPTIVE` backend dispatch + `CastTechniqueAction`; resolver registry via
  `get_resolver(action_key)`), consent (`SocialConsentCategory` enforcement)
- **Source:** `src/world/scenes/`
- **Details:** [scenes.md](scenes.md)
- **Play API (narrative reader, #3759):** `/api/play/*` reader contracts (`play_views.py`) —
  conversations, threads, poses, a cursor-paged context window, and bounded search all ride the
  same `InteractionQuerySet.visible_to` authorization the scene feed uses. The sixth endpoint, a
  read-marking POST, is the exception — it doesn't gate reads at all, it privately records the
  calling account's own read state and is never serialized to any other viewer. See scenes.md's
  "Play API (narrative reader)" section.
- **History titles and a scene-less line's room (#5482):** `world/scenes/play_titles.py`
  (`ConversationNames`) gives each History row a real title, participants and excerpt through the
  viewer's own scene access and masks; `Interaction.room` (FK `RoomProfile`, set by
  `interaction_services.room_profile_of`) keeps conversations in different rooms apart. The
  conversations list is newest first and pages back on the same signed cursor.
- **Cross-device attention counting (#3774):** `account_attention(*, account, entries) ->
  AccountAttention` (`world/scenes/attention_services.py`) answers what is waiting for each of an
  account's characters, in five queries total, none per character/row; it deliberately never calls
  `InteractionQuerySet.visible_to`, since that queryset's staff/player branches return far more than
  one account's own waiting attention. An open scene attributes to a character by pose authorship OR
  physical presence in its room (Finding 1, #3774 final review). See scenes.md's "Cross-device
  attention counting" section.
- **Speaker Queue (#2356):** Room-scoped turn-order utility for structured RP gatherings (court, sermons, Q&A). Does NOT gate actions — players can pose/say/react freely.
  - **Models** (`speaker_queue_models.py`): `SpeakerQueue` (one active per room, UniqueConstraint on `is_active=True`; FK room PROTECT, scene SET_NULL for auto-clear, opened_by persona), `SpeakerQueueEntry` (ordered membership; FK queue CASCADE + persona CASCADE; position 1=current speaker; unique per queue+persona).
  - **Services** (`speaker_queue_services.py`): `open_queue`, `close_queue`, `join_queue`, `leave_queue`, `advance_queue`, `skip_speaker`, `get_active_queue`, `queue_entries`, `clear_queue_on_scene_finish`, `remove_persona_from_room_queues`. `get_active_queue` reads the room profile's `cached_active_speaker_queues`, which a `SpeakerQueue` save or delete clears (#5557; `docs/systems/scenes.md` "A repeat say and a repeat step read nothing").
  - **Actions** (`actions/definitions/speaker_queue.py`): 6 REGISTRY actions — `open_speaker_queue`, `close_speaker_queue`, `join_speaker_queue`, `leave_speaker_queue`, `advance_speaker_queue`, `skip_speaker`. All `target_type=SELF`, `category="scenes"`.
  - **Telnet** (`commands/speaker_queue.py`): `CmdLine` (`queue`) — subverb-routed: `queue open|close|join|leave|next|skip <name>`.
  - **Web** (`speaker_queue_views.py`): `SpeakerQueueViewSet` — read + `open`/`close`/`join`/`leave`/`advance`/`skip` action endpoints.
  - **Frontend** (`scenes/components/SpeakerQueueBar.tsx`): Inline scene panel component, mirrors `PlaceBar`.
  - **Auto-cleanup:** Scene finish (`finish_scene_full`), departure (`Room.at_object_leave`), disconnect (`Character.at_post_unpuppet`; the scene itself waits two minutes first, `round_services.finish_empty_scene_after_wait`).
### Stories
Player-driven narrative campaign system with hierarchical structure and task-gated progression.

- **Models:** `Story` (incl. `summary` - player-facing "The Story So Far"; `description` = GM pitch; `owner` = who it belongs to, `StoryOwner`; `scope` = how big it is, `ImpactTier`), `Chapter`, `Episode`, `Transition`, `Beat` (incl. `outcome_key`, denormalised from `BeatCompletion.outcome_key`, #3565), `BeatCompletion` (incl. `outcome_key`), `EpisodeResolution`, `TransitionRequiredOutcome` (incl. `required_outcome_key`, #3565), `StoryProgress`, `GroupStoryProgress`, `GlobalStoryProgress`, `AggregateBeatContribution`, `AssistantGMClaim`, `SessionRequest`, `StoryGMOffer` (directed CHARACTER-owned player→GM offer), `GroupStoryRequest` (covenant-scoped broadcast ask for a GM, #2119 - see below), `StoryNote` (append-only OOC authorial memory, never player-visible), `Era`, `StoryParticipation`, `TrustCategory` (a feedback-rating dimension, not a gate — #3726), `BeatOpponentLine`/`BeatStagedTemplate` (session prep child rows on ENCOUNTER/SITUATION beats, #3425 - see below), `BeatStagedBattle`/`BeatStagedBattleUnit` (a whole pre-staged battle on an ENCOUNTER beat, O2O + child rows, mutually exclusive with `BeatOpponentLine`, #3569 - see below), `StoryScenario` (`story` FK + `template` O2O onto `missions.MissionTemplate`, `related_name="story_scenario"`; the ownership link that makes the mission scenario graph a story beat's body, #3565 - see below and Missions & Living Grid)
- **The scenario graph is a beat's body, not a second option engine (#3565):** a `Beat` (SITUATION or TASK kind) points at a `missions.MissionTemplate` via `required_mission`; when that template is `StoryScenario`-owned, the story's Lead GM authored it under the trust ladder rather than staff. `Transition.mode`/`TransitionMode`/`AmbiguousTransitionError` are retired: routing is fully automatic, the lowest `(order, pk)` eligible outbound transition fires, and `services/routing.py`'s `routing_report`/`RoutingReport` (surfaced as `routing_problems` on the episode payloads and `EpisodeDetailSerializer.routing_ambiguous`, #3563) warns the author tree when two transitions could both be eligible at once, or when a beat/stake outcome has no accepting transition. `Beat.predicate_type` defaults to `OUTCOME_TIER` (was `GM_MARKED`) - a beat resolves from its graph, an encounter, a battle, or a decisive check by default; GM-marked is now the exception, authored only for an out-of-band fact a machine grader cannot see. See stories.md's "StoryScenario" section and Missions & Living Grid below.
- **Session prep + Run Beat (#3425, #3569):** a GM authors `BeatOpponentLine` (creature × count × position hint) on an ENCOUNTER beat, `BeatStagedTemplate` (situation XOR challenge template) on a SITUATION beat, or - mutually exclusive with `BeatOpponentLine` - a whole `BeatStagedBattle` (blueprint/region/name/party side + `BeatStagedBattleUnit` lines) on an ENCOUNTER beat, #3569 - nested read-write on `BeatSerializer`, including the id-based-diff update path for the child lists and an omitted-vs-null convention for the single nested `staged_battle`. `RunBeatAction` (`run_beat`)/`GMListRunnableBeatsAction` (`gm_list_runnable_beats`, `actions/definitions/gm_story.py`) instantiate the authored prep into the GM's live scene in one call: for ENCOUNTER, creates a `CombatEncounter`/spawns opponents, or - when a `BeatStagedBattle` exists - stages a `Battle` from its blueprint instead (`Battle.story_beat=beat`, units spawned by side/place, the running scene's present party enlisted on the declared side, idempotent re-run); for SITUATION, instantiates situations/challenges; and sets `scenes.Scene.running_beat` (the first-class "scene is running this beat" pointer, cleared by `finish_scene_full`). Web: `BeatFormDialog`'s kind-gated repeatable rows (plus an Opponents/Battle toggle for ENCOUNTER, mounting `BattlePrepEditor` in Battle mode) + `GMAdjudicationPanel`'s Run Beat tab ("Start siege" for a staged-battle row, navigates to `/scenes/{battle_scene_id}/battle`). See stories.md's "Session prep"/"Run Beat" sections and scenes.md's "Session prep: Run Beat".
- **Scene clock (#3567; ADR-0264):** `Beat.clock_size` (0 = no clock) authors a countdown that
  `RunBeatAction` opens as a `world.scenes.models.SceneClock` (`scenes` app, keyed by beat, one
  open row per beat) when the beat runs. Filled by two sources - combat round starts
  (`begin_declaration_phase`, `world.combat.services`; battle rounds never call it, so a staged
  battle's own rounds don't tick) and the GM `advance_clock` gesture (`AdvanceClockAction`,
  `actions/definitions/gm_story.py`, telnet `story clock [n]`) - both via `tick_scene_clock`
  (`world.scenes.clock_services`, the sole writer of `SceneClock` rows: also
  `start_scene_clock`/`open_clock_for_beat`/`close_open_clock_for_beat`/`close_scene_clocks`). A
  full clock stamps FILLED and schedules the beat's EXPIRED completion via
  `transaction.on_commit`, lock-then-checked so a later round-pipeline failure can never roll
  back a completion players were already told about. `finish_scene_full` closes every clock
  opened in that scene as SCENE_ENDED (no completion); any other beat completion closes the open
  clock as COMPLETED. Player-visible on every scene viewer as `SceneDetailSerializer.clock`
  (`{size, filled}`, no beat/consequence named) rendered by `SceneClockPips.tsx` on the scene
  header; the GM story rail additionally shows the beat's authored `clock_size` plus an Advance
  control. See stories.md's "Scene clock" (Run Beat section) and scenes.md's "Scene clock".
- **Declared-risk badge (#3433):** `SceneDetailSerializer.declared_risk` - the player-visible
  sibling of the GM-gated `running_beat` field, tier string only (`RenownRisk`, never a beat
  id/name). Precedence: `scene.running_beat.risk` → the active `CombatEncounter.story_beat.risk`
  → the scene's PENDING `DecisiveCheckMarker.beat.risk` → `null`; `RenownRisk.NONE` also renders
  nothing. Web: `SceneHeader.tsx`'s `DeclaredRiskBadge`, beside the "In Combat" badge. See
  scenes.md's "Declared-risk badge" section.
- **Room art backdrop (#3556):** `SceneDetailSerializer.art_url` - the scene room's resolved art
  (`world.locations.services.resolve_area_art`: room thumbnail, then the nearest ancestor area's
  art, #3477 cascade); `null` when nothing designates art anywhere. No new authoring surface.
  Web (render-or-vanish, never a card): `SceneHeader.tsx` as a scrimmed banner behind the title,
  and `TacticalMap.tsx`'s optional `artUrl` prop (wired only from `SceneTacticalMap.tsx`) as a
  dimmed backdrop behind the position-node graph. See scenes.md's "Room art backdrop" section.
- **Authoring backbone enums:** `StoryOwner.UNASSIGNED` (new default), `StoryMaturity` (PITCH/OUTLINE/PLOT — per-node authoring completeness on Story/Chapter/Episode), `BeatKind` (SITUATION/ENCOUNTER/TASK/REQUIREMENT), `ProgressStatus` (ACTIVE/WAITING_FOR_GM/RESTING/COMPLETED on the three Progress models; **not currently exposed to the frontend** — see stories.md follow-ups)
- **`BeatPredicateType.FACTION_STANDING_AT_LEAST` (#1760):** a Beat gates on accumulated `SocietyReputation`/`OrganizationReputation.value` — `Beat.required_society`/`required_organization` (exactly one) + `required_standing`; evaluator `_evaluate_faction_standing_at_least` (`world.stories.services.beats`). Read-side complement to the Stakes Contract Engine's `FACTION` `subject_standing_delta` writer (below)
- **`BeatPredicateType.NPC_REGARD_AT_LEAST` (#3570):** a Beat gates on a named NPC's `NpcRegard` for the character, using `Beat.required_npc_sheet` (the NPC, FK → CharacterSheet, SET_NULL) + `required_standing` (shared with the faction predicate above); evaluator `_evaluate_npc_regard_at_least` reads `NpcRegard` from the NPC's primary persona toward the character's primary persona (missing row = 0, never `NPCStanding.affection` or the relationships affection track). Read-side complement to the Stakes Contract Engine's `NPC_FATE` `npc_regard_delta` writer and the structured-consequence `SHIFT_NPC_REGARD` pool effect (below); GROUP/GLOBAL scopes fall through to UNSATISFIED like the faction sibling (neither is in the ANY-member predicate set)
- **GM↔player visibility contract:** `description`/`consequences` are GM/staff-only; `summary` is player-facing ("The Story So Far"), blanked while node `maturity == PITCH`. Enforced server-side in two places: the three Detail serializers' `to_representation` (via `_gm_text_gate`, default-deny when no request) **and** `serialize_story_log` (per-beat internals gated to privileged roles). No dedicated `pitch` field by design — `description`=GM pitch, `summary`=player recap
- **Reactivity entry points (Phase 3):** `stories.services.reactivity.on_character_level_changed` / `on_achievement_earned` / `on_condition_applied` / `on_condition_expired` / `on_codex_entry_unlocked` / `on_story_advanced`. The general-purpose `on_character_state_changed` also gets called directly (#3570): `world.npc_services.regard.record_npc_regard_event` (after its regard write) and `world.societies.renown.bump_society_reputation`/`bump_organization_reputation` (after a non-zero reputation write), so an `NPC_REGARD_AT_LEAST`/`FACTION_STANDING_AT_LEAST` beat can flip in the same request
- **Key Services:** `evaluate_auto_beats`, `record_gm_marked_outcome`, `record_scenario_outcome` (`world.stories.services.beats`; a scenario run's ending on an OUTCOME_TIER beat, #3565, closes #3560), `record_aggregate_contribution`, `get_eligible_transitions` (`services/transitions.py`), `routing_report` / `routing_reports_for_episodes` (`services/routing.py`, authoring-time dead-end + ambiguity report, #3563), `resolve_episode` (reconciles ProgressStatus on advance; distinguishes routing-block from authoring frontier; routing is now fully automatic, no `chosen_transition` input), `create_character_progress` / `create_group_progress` / `create_global_progress` (reject UNASSIGNED scope), `services.frontier.resolve_frontier` / `set_progress_status`, `services.maturity.promote_episode_maturity`, `services.dashboards.compute_story_status_line`, `catch_up_character_stories` (called from `Character.at_post_puppet`), `services.scenarios.create_scenario_for_beat` (#3565, the write side of `POST /api/beats/{id}/scenario/`)
- **API Endpoints:** `POST /api/episodes/{id}/promote/` (set node maturity; PLOT-gate mirrored in `PromoteEpisodeInputSerializer` → 400 on gate violation), `POST /api/episodes/{id}/resolve/` (fire `resolve_episode`; body `{progress_id?, gm_notes?}` - no `chosen_transition`, #3565, routing is automatic), `POST /api/beats/{id}/scenario/` (GM authors a scenario graph as the beat's body, #3565: creates the `MissionTemplate` + `StoryScenario` row, sets `beat.required_mission`; idempotent), `GET /api/scenes/{id}/scenario/` (#3565, `world.scenes` - the running scenario's node/options for the party, ballots + node for the GM, see stories.md), `POST /api/stories/{id}/assign-to-owner/` (lift a story out of UNASSIGNED; sets owner + creates the matching progress record; 400 if already-assigned or owner↔target invariant violated), `GET /api/stories/gm-queue/` + `GET /api/stories/staff-workload/` (now query-bounded with `assertNumQueries` locks; staff-workload per-GM membership is status-agnostic), plus standard ViewSet CRUD and the existing `log/` / `my-active/` / beat-`mark`/`contribute` / AGM-claim / session-request actions, and append-only `/api/story-notes/`
- **Authoring/run-control UI:** `StoryAuthorPage` (`/stories/author`, and
  `/stories/author/<id>` for the chosen story) carries the run-control surface — `PromoteMaturityButton` (inline PLOT-gate 400), `ScopeAssignDialog`, GM Notes tab (StoryNote), inline `ProgressStateBanner`, Resolve/Mark run-control, nimble +Beat/+Branch quick-add; `BeatFormDialog` exposes kind/advances/risk (risk staff-gated); forms use "Internal GM Description" / "The Story So Far" labels + episode `resting_conclusion`/`is_ending`
- **Integrates with:** scenes (episode content), roster (participants), achievements / conditions / codex / classes (predicate evaluation + reactivity hooks fire from their services), narrative (beat completions and episode resolutions emit NarrativeMessages)
- **Player→GM recruitment loop (#2119):** `GroupStoryRequest` — a covenant officer's open,
  broadcast ask for a GM (PENDING/ACCEPTED/WITHDRAWN; one PENDING per covenant, DB partial-unique
  constraint). Authoring gated by `covenants.CovenantRank.can_request_gm` (new flag, mirrors
  `can_lead_rituals`) via `covenants.services.can_request_gm_for_covenant`. Services
  (`stories.services.tables`): `request_gm_for_covenant`, `claim_group_story_request` (creates the
  GROUP-owned `Story` + `GroupStoryProgress` bound to the claiming GM's table, and seats every
  active `CharacterCovenantRole`'s persona at that table via the existing `gm.services.join_table`
  — no schema change to `GMTableMembership`), `withdraw_group_story_request`. Actions
  (`actions/definitions/gm_stories.py`): `RequestGMForCovenantAction`, `ClaimGroupStoryRequestAction`,
  `WithdrawGroupStoryRequestAction` — REGISTRY backend, reachable from web via the generic
  `POST /actions/characters/<id>/dispatch/` **and** telnet (`covenant request-gm`/
  `withdraw-gm-request`, `gm claim <id>`) — deliberately not a bespoke DRF `@action` (the gap that
  left `StoryGMOffer` telnet-less). Read-only `GroupStoryRequestViewSet`
  (`/api/group-story-requests/`; staff see all, any GM sees the PENDING queue + their own claims,
  others see only their own covenants' requests). `GMQueueView`/`GMDashboardView` gain
  `open_group_requests` (visible to any GM, not scoped to existing tables/stories).
- **Source:** `src/world/stories/`
- **Details:** [stories.md](stories.md)

### Stakes Contract Engine (#1770 PR1-4; web editor + GM-pick retirement #3561)
GM-authored, player-visible "what's actually at risk" contract backing a story
`Beat`'s risk declaration — named stakes with WIN/LOSS/WITHDRAWAL branches, banded
by designer-tunable calibration rows, priced for the actual party at scene-start
lock (activation wired at every commit surface, PR4), read by the Legend award,
resolved per-stake at beat completion (machine grading; a named branch is chosen
by the completing beat's authored `outcome_key`, never a runtime GM pick - #3561,
ADR-0259), and paying authored win-reward lines through an anti-farming activation
gate (PR3). ADR-0067. The full contract is now editable from the story author
page (`StakesPanel` on the beat, #3561) - see the "Web editor + GM-pick
retirement" entry below.

- **Models:** `RiskCalibration` (per-tier severity floor/ceiling + `max_fuse_hops`
  chain-rule bound; `reward_floor`/`reward_ceiling` band the WIN reward total —
  PR3, ceiling 0 = unconfigured), `StakeTemplate`
  (menu-first catalog, `min_risk`/`max_risk` band), `Stake` (beat FK
  `related_name="stakes"`; typed subject FKs incl. `subject_asset` (#3561, →
  `assets.NPCAsset`) + `subject_label`; `player_summary`),
  `StakeResolution` (stake FK `related_name="resolutions"`; `column`
  WIN/LOSS/WITHDRAWAL; `outcome_key` (#1760 — designer slug naming a branch
  within `column`'s polarity, blank = plain default; unique
  `(stake, column, outcome_key)`); `consequence_pool`; `escalates_to_risk`;
  PR2 writer payloads `forfeits_subject_item` / `subject_standing_delta`
  (dispatch by `subject_kind` — `NPC_FATE` writes `NPCStanding`, `FACTION`
  writes `SocietyReputation`/`OrganizationReputation`, #1760) /
  `sets_subject_lifecycle` — pillar-12 validated; `machine_match_lifecycle_state`
  (#1760 — generalizes the old NPC-vitals DEAD-only override to the full
  `LifecycleState` ladder; a match wins over the beat-derived column, even
  crossing WIN/LOSS polarity); `npc_regard_delta` (#2039 writer, exposed on the
  serializer #3561) and `transitions_subject_asset` (#3561 writer, `ASSET`-only,
  transitions `subject_asset` to COMPROMISED/LOST/DISMISSED)), `StakeRewardLine`
  (PR3; ITEM/CLUE/CODEX sinks added #3566; resolution FK
  `related_name="reward_lines"`; `sink` MONEY/RESONANCE/ITEM/CLUE/CODEX;
  `amount` per-participant money-equivalent scalar (pinned to
  `item_template.value` for ITEM); `resonance`/`item_template` (PROTECT)/
  `clue` (PROTECT)/`codex_entry` (PROTECT) each required iff `sink` matches),
  `StakeContractActivation`
  (lock + audit row; partial-unique open-per-beat; `effective_risk`),
  `StakeOutcome` (PR2 per-stake resolution audit/routing row; exactly one per
  stake; `method` is always MACHINE since #3561 retired `GM_PICK`);
  `Beat.target_level`; `TransitionRequiredOutcome.stake` +
  `required_stake_column` (PR2 stake-level transition routing, authorable via
  `TransitionFormDialog`'s stake-column routing mode, #3561).
- **Enums:** `StakeSeverity` (SETBACK…REMOVAL, 1-5), `StakeSubjectKind` (incl.
  `ASSET`, #3561), `StakeResolutionColumn`, `StakeOutcomeMethod` (`MACHINE` only
  since #3561 retired `GM_PICK`), `StakeRewardSink` (MONEY/RESONANCE/ITEM/CLUE/
  CODEX, #3566 added the last three - no Legend sink; Legend stays automatic),
  `RISK_LADDER`, `DEFAULT_RISK_CALIBRATIONS`.
- **Key Services (`world.stories.services.stakes`):** `compute_effective_risk`
  (party-level-vs-target-level curve, `LEVELS_PER_TIER=2`, bounded +1 under-level
  upgrade), `validate_stakes_readiness` (severity bands + WIN reward band (PR3)
  + jeopardy-reachability fuse walk over the failure cascade — PITCH episodes
  never count),
  `activate_stakes_contract` (idempotent lock; unready → effective `NONE`),
  `effective_risk_for_beat` (read seam consumed by `_legend_award`),
  `resolve_open_activation` (wired into the beat-completion tail).
- **Key Services (`world.stories.services.stake_resolution`, PR2; branch
  selection reworked #3561):** `resolve_stakes_for_completion` (completion-tail
  machine grading; NPC-vitals DEAD → LOSS override; `outcome_key`-matched named
  branch selection, #3561; withdrawal and revoked-consent branch firing both
  record the empty outcome when unauthored, Decision 2 #3561; idempotent audit
  rows), `_branch_for_column` (#3561 - the shared branch picker: lifecycle
  match, then `outcome_key` match, then plain default, then first authored),
  `stake_resolution_payload_problems` + `sheet_is_player_held` (pillar-12
  no-fiat validation; #3561 added the `transitions_subject_asset`-requires-ASSET
  check), `_apply_stake_rewards` (PR3 - WIN payout per line x
  participant, gated on a ready effective-risk-bearing activation; each
  line x participant delivery individually try/excepted since #3566 so one
  failure doesn't stop the rest; sinks: `currency.deliver_mission_money`,
  `magic.grant_resonance` with `GainSource.STAKE_REWARD`,
  `items.narrative_grants.grant_touchstone_item_to_character` (#3566),
  `clues.grant_clue_target` (#3566), `codex.grant_codex_entry` (#3566);
  deliberately NOT the missions deed router). CLUE/CODEX delivery
  (`_deliver_knowledge_reward_line`) skips an NPC participant with no
  `roster_entry_or_none` while MONEY/RESONANCE/ITEM still pay that
  participant (#3566).
  `resolve_stake_by_gm_pick` and `POST /api/stakes/{id}/resolve/` are removed
  (#3561, ADR-0259). Cross-app writers: `items.forfeit_item_instance`
  (soft-forfeit), `npc_services.adjust_npc_affection`,
  `roster.set_lifecycle_state`, `assets.transition_asset_status` (#3561);
  `vitals._mark_dead` now propagates
  `LifecycleState.DEAD` to the roster lifecycle.
- **Opt-in surfaces (PR4):** `check_stake_boundaries`
  (`world.stories.services.boundaries` — real hard-line/treasured-subject
  registry since #1771, see [Boundaries](#boundaries) below;
  `StakeBoundaryReport` in `world.stories.types`; `blocked_reason_private` is
  staff-only, ADR-0033); `stakes_summary_for_beat` +
  `StakesSummarySerializer`/`StakeSummarySerializer` (pillar 9 — branch contents
  never serialized; `StakeSummarySerializer.reward_kinds`, #3566, is the one
  exception in spirit only - sorted/deduped payout *category* labels
  (`REWARD_KIND_BY_SINK`: money/resonance/item/knowledge, CLUE and CODEX both
  read as "knowledge"), never an amount or a target); `GET
  /api/beats/{id}/stakes-summary/`; `GET
  /api/scenes/{id}/stakes-summary/` (#3561 - the scene-scoped sibling, since a
  player never receives the running beat's id from any scene payload; delegates
  to the same builder); `combat_stakes` on
  both consent-prompt serializers (`world.scenes.action_serializers`) rendered
  by `ConsentPrompt`; activation wired at `create_pvp_duel`/`create_lethal_duel`/
  `seed_or_feed_encounter_from_cast` (via `combat.beat_wiring.
  activate_stakes_for_scene` + `staked_unsatisfied_beats_for_scene`), at
  `issue_mission` (via `missions.services.beat.activate_stakes_for_instance`), at the first
  act of anyone on a mission run (`activate_stakes_for_party`, before the result, #5780),
  and via the `declare_stakes` GM action (freeform scenes);
  `missions.MissionRiskAcknowledgement` + `MISSION_RISK_ACK_TIER` gate with the
  two-phase `acknowledge_risk` opt-in inside `npc_resolve`
  (`MissionRiskUnacknowledgedError`); `InteractionOfferSerializer.risk_tier`
  pre-accept surfacing. NPC mission offers now carry the opt-in themselves
  (#1780): `MissionOfferDetails.source_beat` (staff-authored, exposed on
  `MissionOfferDetailsSerializer`) copies onto `MissionInstance.source_beat` at
  `issue_mission`, so the risk gate also fires — and surfaces the linked
  beat's `player_summary` stake lines — whenever that beat is staked
  (`risk != NONE`), independent of the template's own `risk_tier`; ADR-0085
  puts the FK on `MissionOfferDetails`, not the unified `NPCServiceOffer`.
  `MissionOfferDetails.target_project` (#2045) copies onto
  `MissionInstance.target_project` at `issue_mission` — same instance-binding
  shape as `source_beat`. A PROJECT reward sink (`DeedRewardSink.PROJECT`)
  routes through `apply_deed_rewards` → `add_contribution(kind=MISSION)` →
  `maybe_complete_immediately`. Loud refusal at issuance when PROJECT lines
  exist but no project is bound; soft-skip-with-notice at payout when the
  project is non-ACTIVE or null. ADR-0103.
  GM-tier mission assignment (#2048): `gm_assign_mission` creates a
  `MissionInstance` with `source_beat` set (direct drop, no accept gate).
  `Beat.required_mission` is wired as the beat's authoring pointer
  (writable on `BeatSerializer`). Stakes arm lazily on the player's first
  beat action (engagement-armed stakes), not at assignment time.
  `BeatViewSet.assign_mission` action (`POST /api/beats/{id}/assign-mission/`,
  `CanAssignMissionToBeat` — Lead GM or staff). ADR-0104.
- **Web editor + GM-pick retirement (#3561, ADR-0259):** `StakesPanel` mounted
  under the beat in `StoryAuthorTree` (collapsible) and `BeatFormDialog` (edit
  mode) - `StakeRow` (template, `SubjectRefFields` subject picker with a new
  ASSET case), `BranchColumns` (WIN/LOSS/WITHDRAWAL, per-subject-kind writer
  fields), `RewardLinesEditor`, `ReadinessStrip`. Every write goes through the
  existing CRUD viewsets - no new write endpoint. `TransitionFormDialog`'s
  `AddRoutingRow` gained a stake-column routing mode (writes
  `TransitionRequiredOutcome.stake`/`required_stake_column`). `GMStoryRail`
  gained a Stakes section (`rail_services._serialize_stakes`/
  `_serialize_activation`) showing each stake's outcome once fired plus the
  activation strip. `SceneHeader`'s declared-risk badge is now a toggle opening
  a "What is wagered" panel reading the scene stakes-summary endpoint above.
  `NPCAssetViewSet`'s search (`?name=`) backs the ASSET subject picker, widened
  for a non-staff GM to their own assets plus assets promoted within a story
  they lead (never every player's assets). Readiness gained two problems for
  named-branch authoring gaps: a column with a named branch but no default,
  and a named key the beat's scenario doesn't declare.
- **Three-concepts disambiguation:** `Beat.risk`+contract (stakes/reward) is
  distinct from `combat.RiskLevel` (cast-pull acknowledgement gate) and
  `combat.StakesLevel` (GM access scope) — see stakes.md.
- **Integrates with:** stories (`Beat.risk`/`target_level`, `Transition` fuse
  walk + stake-level routing), societies (`RISK_LEGEND_AWARDS`), mechanics
  (`_legend_award` scaling), checks (`Consequence.character_loss` reachability
  test; branch pools via the shared `_fire_pool_with_context`), combat
  (FLED/ABANDONED withdrawal wire + PR4 activation seams), items /
  npc_services / roster / assets (writers - `assets.transition_asset_status`,
  #3561), currency / magic (PR3 win-reward sinks),
  scenes / missions / actions (PR4 opt-in surfaces; #3561 adds the GM rail
  Stakes section + scene stakes-summary)
- **Source:** `src/world/stories/` (models/services/serializers/views — search `#1770`)
- **Details:** [stakes.md](stakes.md)

### Custody & Cross-GM Clearance (#2001)
GM-authorable protection guarding a story's load-bearing assets (NPCs, items, factions,
locations, custom subjects — `StoryProtectedSubject`, replaces the NPC-only
`StoryNPCDependency`) from being appeared-with/harmed/removed by actors at *other*
tables, absent an active `CustodyClearance` at sufficient scope (APPEAR < HARM <
REMOVE). One seam (`check_subject_custody`) gates every enforcement point: the NPC
death guard, stake authoring, `StakeResolution` writer fire-time recheck, and
`add_opponent` spawning. Clearance requests may name the protection by pk or (the only
self-serviceable path when the requester doesn't know the pk — see ADR-0099) by
`subject_kind` + typed identity ref, fanning out across every story independently
protecting that identity. Grant/deny is the protecting story's Lead GM only (no staff
bypass); a denied or stale request escalates to staff. Story-declared narrative
structure — distinct from `world.boundaries` (player-declared emotional safety, see
below); ADR-0098.
- **Key Models:** `StoryProtectedSubject`, `CustodyClearance`
- **Key Services (`world.stories.services.custody` / `custody_clearance`):**
  `check_subject_custody`, `is_death_prevented_by_story`, `request_clearance`,
  `grant_clearance`/`deny_clearance`, `escalate_clearance`, `resolve_escalation`,
  `revoke_clearance`, `matching_active_protected_subjects`
- **API:** `/api/protected-subjects/` (owner/lead-GM CRUD, soft-deactivate `DELETE`),
  `/api/custody-clearances/` (list/create + `grant`/`deny`/`escalate`/`resolve`/`revoke`
  actions)
- **Telnet:** `story protect`, `story clearance` (`src/commands/story.py`)
- **Frontend:** `ProtectedSubjectsPanel` (StoryAuthorPage tab), `ClearanceInbox`
  (GMQueuePage section) — `frontend/src/stories/components/`
- **Integrates with:** stakes (custody gates on `StakeSerializer`/`StakeResolution`
  writers), boundaries (shared `_subject_identity` matching, separate axis), combat
  (`add_opponent` APPEAR gate), GM (`GMProfile`/`GMTable.gm` custodian identity)
- **Source:** `src/world/stories/` (search `#2001`)
- **Details:** [custody.md](custody.md)

### Boundaries
Player-private content-boundary registry backing `check_stake_boundaries` (#1771):
hard lines (auto-blocked `ContentTheme` matches, always private) and treasured
subjects (specific entities requiring an explicit pre-scene sign-off), plus a
consent-style sharing layer, a scene "lines & veils" aggregate, and a privacy-safe
GM availability read. ADR-0086 (extends ADR-0024, ADR-0033).

- **Models:** `ContentTheme` (NaturalKey on `key`, staff-authored),
  `PlayerBoundary` (owner `PlayerData`; `kind` HARD_LINE/ADVISORY; `theme` FK,
  `PROTECT`; `detail`; + `VisibilityMixin`), `TreasuredSubject` (owner
  `RosterTenure`; `subject_kind`; typed subject FKs mirroring `Stake` —
  `character_sheets.CharacterSheet` / `items.ItemInstance` / `societies.Society` /
  `societies.Organization`, all `SET_NULL`; `subject_label`; + `VisibilityMixin`).
  Stories-side: `StakeTemplate.content_themes` (M2M → `ContentTheme`),
  `TreasuredSignoff` (beat/player_data/treasured_subject FKs; `active` property).
- **Enums:** `BoundaryKind` (HARD_LINE/ADVISORY), `TreasuredSubjectKind` (mirrors
  `StakeSubjectKind` values verbatim, no `stories` import — ADR-0010).
- **Two matching mechanisms:** hard lines are a coarse `ContentTheme` intersection
  (player hard-line ∩ `StakeTemplate.content_themes` blocks the whole contract);
  treasured subjects are a fine specific-entity identity match
  (`_subject_identity`, shared by the enforcement check and the withdrawal
  override) requiring a `TreasuredSignoff`, not a block.
- **Key Services (`world.boundaries.services`):** `scene_lines_and_veils(scene,
  viewer_tenure) -> SceneLinesAndVeils` — anonymized, hard-line-free scene
  aggregate (`world.boundaries.types`: `SharedAdvisoryBoundary`,
  `SharedTreasuredSubject`, `SceneLinesAndVeils`).
- **Key Services (`world.stories.services.boundaries`, per ADR-0010 dependency
  direction — `boundaries` never imports `stories`):** `check_stake_boundaries`
  (real registry since #1771, unchanged contract), `grant_treasured_signoff`,
  `withdraw_treasured_signoff`, `stake_availability(beat, character_sheets) ->
  StakeAvailability` (`world.stories.types`: `available`/`blocked`/
  `needs_signoff` counts only). Resolution override:
  `resolve_stakes_for_completion` routes a withdrawn treasured stake to
  `StakeResolutionColumn.WITHDRAWAL` at ordinary completion (siblings unaffected).
- **API:** `/api/boundaries/` — `content-themes` (read-only), `player-boundaries`,
  `treasured-subjects` (owner-scoped `ModelViewSet`s, no staff carve-out),
  `scenes/{id}/lines-and-veils/`; `/api/treasured-signoffs/` +
  `/api/beats/{id}/stake-availability/` (mounted on the stories router, same
  dependency-direction reason).
- **Frontend:** `frontend/src/boundaries/` — `BoundariesPage`
  (`/profile/boundaries`, a Profile tab): boundary authoring, treasured-subject
  flagging, pre-scene sign-off; `SceneLinesAndVeilsCard` on `SceneDetailPage`.
- **Privacy invariant (ADR-0033/ADR-0086):** hard-line `theme`/`detail` and
  `blocked_reason_private` never reach a player- or GM-facing surface —
  structurally (owner-scoped querysets, hard-line-only-ever-excluded queries,
  counts-only value objects), not by convention.
- **Seed data:** `world.boundaries.factories.make_default_content_themes()` — a
  small starter `ContentTheme` set (child endangerment, suicide/self-harm, sexual
  violence, torture); not yet wired into a `world/seeds/clusters.py` cluster.
- **Integrates with:** stories (stakes contract enforcement + resolution), consent
  (`VisibilityMixin` reuse), roster (`RosterTenure` ownership), character_sheets /
  items / societies (typed subject FKs), scenes (`persona_handler` participant
  resolution for the lines-&-veils aggregate).
- **Source:** `src/world/boundaries/`; enforcement/sign-off/availability in
  `src/world/stories/services/boundaries.py`
- **Details:** [boundaries.md](boundaries.md)

### Narrative
General-purpose IC message delivery — GM/Staff/automated messages to characters. Used by stories for beat and episode-resolution informs; also available for atmosphere, visions, happenstance.

- **Models:** `NarrativeMessage` (body, ooc_note, category, sender_account, optional related_story / related_beat_completion / related_episode_resolution FKs), `NarrativeMessageDelivery` (message + recipient_character_sheet, delivered_at, acknowledged_at), `AmbientEmoteLine` (authored prose + weight/cooldown/fire-chance), `AmbientEmoteCondition` (0+ leaf conditions per line, AND/OR-composed)
- **Categories:** STORY, ATMOSPHERE, VISIONS, HAPPENSTANCE, SYSTEM, COVENANT, RENOWN,
  WEATHER (weather tick emits),
  ABILITY (access-change notifications — gained/lost techniques or capabilities; also used
  by `announce_achievement` for first-ever Discovery ceremonies on discoverable content)
- **Key Services:**
  - `send_narrative_message(recipients, body, category, ...)` — atomic create + fan-out + real-time push to puppeted recipients via `character.msg()` with the `|R[NARRATIVE]|n` color tag (a VISIONS message gets `|G[VISION]|n`, #3779) and `{"type": "narrative", "category": ...}` on the frame, then a `story_messages_changed` frame on commit, on which the web client reads the list and unread numbers again; offline recipients stay queued
  - `deliver_queued_messages(sheet)` — drains queued deliveries at login (called from `at_post_puppet` via stories login service)
- **Pattern:** One message fans out to many recipients via NarrativeMessageDelivery rows (e.g., GM sends covenant message to 5 of 8 members — one message, five delivery rows). Messages are immutable; delivery rows track per-recipient state.
- **API Endpoints:** `GET /api/narrative/my-messages/?character_sheet=<id>` (required; a character the requester can act as, `PlaysCatalogSheet`; paginated, filterable by category / related_story / acknowledged), `POST /api/narrative/deliveries/{id}/acknowledge/`
- **Integrates with:** stories (beat completions + episode resolutions emit messages via `stories.services.narrative`), character_sheets (recipient), accounts (sender)
- **Ambient room reactions (#2471 v2):** `AmbientEmoteLine` (authored prose + weight/cooldown/
  fire-chance) + `AmbientEmoteCondition` (0+ leaf conditions per line, AND/OR-composed) — species/
  resonance-threshold/distinction/fame-tier/legend-deed conditions compile (`world.narrative.ambient_content
  .compile_line_filter`) to real Trigger-system filter conditions, extending the DSL's existing
  method-dispatch pattern (`Character.has_property`/`has_capability`/`shares_covenant_with`) with
  four methods (`has_resonance_at_least`/`has_public_distinction`/`fame_tier_at_least`/
  `has_legend_deeds`). The `LEGEND_DEED` condition (#2523) gates on the entering persona having
  common-knowledge, non-secret deeds (via `Persona.legend_murmur` handler, cached). Lines with
  `{name}`/`{deeds}` placeholders in their body are dynamically templated from the entering
  persona's display name and deed titles (`_render_body`); static lines pass through unchanged,
  and a line whose slot cannot be filled is not sent (#5422). `entry_line_problem(text)` refuses
  any other word in braces. One delivery path, `send_entry_text(EntryText, character, room, *, wait_keys)`
  (`narrative/types.py` holds `EntryText`), serves room and area lines and a Mage Scar's text
  (`MagicalAlterationTemplate.entry_line`/`own_entry_line`, #5422), which
  `deliver_scar_lines(character, room)` sends from `Character.at_post_move`. Every entry line waits
  in the room it fired in: `Room.line_cooldowns` (`narrative/line_cooldowns.py`, `LineCooldowns`,
  `line_key`, `scar_line_key`, `scar_bearer_key`), in memory only, the cooldown mechanism for
  lines (PR #5505).
  Dispatched via the existing Flows/Triggers `MOVED` event: at grid-bundle import
  (`core_management.grid_import._install_ambient_triggers`), lines are grouped by their compiled,
  identical condition set, and each distinct group gets one DERIVED `TriggerDefinition`/
  `FlowDefinition`/`Trigger` (not authored directly, not a fixed config singleton — computed from
  content, like `RegionWeatherState`). `deliver_ambient_group` only picks among an
  already-matched group's own lines (weighted + cooldown + fire-chance); it never re-decides
  whether a condition matched. Supersedes `world.societies.fame_reactions` (#881, retired).
- **Ambient room texture (#2988):** `AmbientEmit` (periodic room-*linger* flavor — fires
  while occupants remain, unlike entry-triggered `AmbientEmoteLine`; text-only, no NPC/
  encounter spawning). One model serves both roaming flavor and risk telegraphing — the only
  difference is whether `gate_stat_key` is set (a `StatKey` gate against
  `world.locations.services.effective_value`, single axis per row, mirrors `WeatherType`'s
  `min`/`max_temperature` shape). Plain nullable `area`/`room_profile` scope (not a
  `DiscriminatorMixin` pair — most rows are scope-free); selection
  (`world.narrative.ambient_texture.select_ambient_emit`) picks the most-specific non-empty
  scope pool (room > area > generic), filters season/phase flags (`WeatherEmit`'s exact
  shape) + cooldown + the state gate, then weighted-picks
  (`checks.outcome_utils.select_weighted`). Driver
  `roll_and_echo_ambient_texture` rides the `game_clock` scheduler exactly like
  `roll_and_echo_weather` (shared phase-transition guard,
  `game_clock.task_registry.phase_transitioned_since_last_run`); delivery audience is derived
  from **live sessions** (`evennia.SESSION_HANDLER`), never a grid-wide room scan. Delivered
  via `send_narrative_message` under `NarrativeCategory.ATMOSPHERE` (never `message_location`
  — this is a systemic emit, not actor-driven scene text). Content round-trip splits by scope
  like `AmbientEmoteLine`/`WeatherEmit`: room/area-scoped rows are meant to ride the
  grid-import bundle (not yet wired — admin-authored only today); scope-free gated-pool rows
  ride `content_export.py`'s natural-key round trip (`CONTENT_MODELS` entry
  `narrative.ambientemit`, filtered to `area`/`room_profile` both null via `EXPORT_FILTERS`).
  Risk telegraphing (a "seedy district can spawn pickpockets" read) is text-only here — actual
  encounter/NPC spawning off the gate is #2378's job, a later consumer of the same substrate.
- **Source:** `src/world/narrative/`

### Achievements
Cross-cutting meta-engagement layer: hidden milestones characters earn across every game system,
plus the shared access-change announcement surface that fires discovery ceremonies when a character
gains a discoverable content item for the first time.

- **Models:** `StatDefinition` (normalized stat key — dot-separated, e.g.
  `"relationships.total_established"`; `CONTENT_MODELS` since #2698), `StatTracker` (per-character integer counter),
  `Achievement` (staff-authored; `hidden` default True, `notification_level`, chained via
  `prerequisite` self-FK, `is_active`; natural key `slug`; `CONTENT_MODELS` since #2832),
  `AchievementStatRequirement` (stat threshold comparison per
  achievement; composite natural key `(achievement, stat, threshold, comparison)`; `CONTENT_MODELS` since #2832;
  renamed from `AchievementRequirement` by #2906's Task 3, disambiguating it from
  `progression.AchievementRequirement`),
  `Discovery` (OneToOne → `Achievement`; records first-ever earner timestamp plus a required
  `discovered_by_tenure` FK → `roster.RosterTenure` (`on_delete=PROTECT`) +
  `shared_with_tenures` M2M for simultaneous co-discoverers, anchoring the
  discovery to the (player-as-this-character) join object — a sheet with no player tenure is
  structurally incapable of claiming a first-ever slot, #3055),
  `CharacterAchievement` (earned record; required `earned_by_tenure` FK →
  `roster.RosterTenure` (`on_delete=PROTECT`, #3055) — stamped from the earning sheet's
  current tenure inside `grant_achievement`, giving every co-earner of a party grant their
  own individually durable (player, character) pairing, not just the primary `Discovery`
  slot's discoverer. No `discovery` FK exists — removed #3055 as a redundant parallel
  mechanism (credit died with the character, couldn't distinguish primary/shared);
  `is_discoverer()` derives discoverer status by comparing `earned_by_tenure` against the
  achievement's `Discovery.discovered_by_tenure`/`shared_with_tenures`),
  `RewardDefinition` (TITLE / BONUS / COSMETIC / PRESTIGE / DISTINCTION reward catalog;
  `distinction` nullable FK → `distinctions.Distinction`, mirrors `modifier_target`, #2037;
  natural key `key`; `CONTENT_MODELS` since #2832),
  `AchievementReward` (per-achievement reward with optional `reward_value` amount, or an
  explicit rank for DISTINCTION; composite natural key `(achievement, reward)`; `CONTENT_MODELS` since #2832),
  `PersonaTitle` (earned display-only title record on a `Persona`, not the character sheet,
  #3466; exactly one of `reward` (TITLE `RewardDefinition`) or `legend_entry`
  (`societies.LegendEntry`) is set — see `maybe_grant_deed_title`),
  `ConditionStatRule` (bridge: condition event type → stat increment; composite natural key
  `(stat, condition, event_type)`; `CONTENT_MODELS` since #2832),
  **`DiscoverableContent`** (abstract base — adds nullable `discovery_achievement` FK to any
  content model whose instances can be discovered for the first time; inherited by `Technique`,
  `CovenantRole`, and `CodexEntry`; null = not discoverable; see ADR-0061)
- **Enums:** `NotificationLevel` (PERSONAL / ROOM / GAMEWIDE), `ComparisonType` (GTE / EQ / LTE),
  `RewardType` (TITLE / BONUS / COSMETIC / PRESTIGE / DISTINCTION), `ConditionEventType` (GAINED),
  `AccessChangeSource` (ASSUMED_ALTERNATE_SELF / REVERTED_ALTERNATE_SELF /
  COVENANT_ROLE_ENGAGED / COVENANT_ROLE_DISENGAGED / CHARACTER_CREATION / PATH_ADVANCEMENT /
  GIFT_ACQUISITION / TECHNIQUE_GRANT / ACADEMY_TRAINING / CODEX_LEARNING)
- **Handlers:** `character_sheet.stats` (`StatHandler`) — `get(stat_def) -> int`,
  `increment(stat_def, n, *, check_achievements=True) -> int` (atomic F() expression; checks
  requirement thresholds after increment unless `check_achievements=False`, used by the batch
  seam below, #3075)
- **Key Services (`world/achievements/services.py`):** `grant_achievement(achievement,
  sheets) -> AchievementGrantResult` (`world/achievements/types.py` — frozen dataclass with
  `character_achievements: list[CharacterAchievement]` and `created_discovery: Discovery |
  None`, the latter non-None only when this call minted the achievement's Discovery row, the
  "first-ever" ceremony signal `execute_ceremony_beat` reads). Drops any sheet that fails
  `can_earn_achievements`, returning an empty result and creating no Discovery if none
  remain; for a first-ever grant, the Discovery's `discovered_by_tenure` is the *first*
  eligible sheet in the list — the triggering sheet for party grants; the remaining eligible
  sheets' tenures land in `Discovery.shared_with_tenures` as simultaneous shared credit;
  co-earners still get `CharacterAchievement` rows but no second Discovery, #3055; every
  earner's own `CharacterAchievement.earned_by_tenure` is stamped from that sheet's own
  current tenure, #3055),
  `can_earn_achievements(character_sheet) -> bool` (current, non-staff `RosterTenure`; #3024,
  ADR-0202), `apply_achievement_rewards(sheet, achievement)`,
  `get_stat(sheet, stat_def) -> int`, `increment_stat(sheet, stat_def, n) -> int`,
  `increment_stat_for_group(sheets, stat_def, n=1) -> None` (#3075, batch stat-check seam below)
- **Discoverers are named by face (#5403):** `grant_achievement` records the face each
  discoverer wore in `Discovery.discoverer_faces`, and `discoverer_names` reads those names
  (an older row with none falls back to the tenures' character names).
- **Display rule (#3063):** `DiscoverySerializer.shared` (`world/achievements/serializers.py`)
  is `True` iff `shared_with_tenures` is non-empty — the primary `discovered_by_tenure` FK is
  pure bookkeeping in the group case (it has to point somewhere) and must never be read as a
  display privilege; every co-discoverer displays symmetrically as "shared". **A group grant
  must be ONE `grant_achievement(achievement, sheets)` call, never a per-sheet loop** — looping
  `grant_achievement`/`execute_ceremony_beat` once per participant lets the first iteration's
  call claim the sole `Discovery` row before the others run, so co-participants earn the
  `CharacterAchievement` but never land in `shared_with_tenures`. `fire_combo_discovery`
  (`world/combat/combo_discovery.py`) is the reference implementation: it grants the whole combo
  participant group in one call rather than routing through the single-sheet
  `execute_ceremony_beat` helper (see that module's docstring).
- **Batch stat-check seam (#3075):** `increment_stat_for_group(sheets, stat, amount=1)`
  increments every sheet's tracker with the per-sheet achievement check deferred
  (`StatHandler.increment(..., check_achievements=False)`), then runs ONE group evaluation
  (`_check_achievements_for_group`, the same evaluator `_check_achievements` delegates into for
  the single-sheet case) — per candidate achievement, the crossing set is every sheet (caller
  order) that meets the requirements now and doesn't already hold it, and `grant_achievement` is
  called once per achievement with that set, so the first crossing sheet takes the primary
  Discovery slot and the rest share it. A sheet that doesn't cross this increment earns the
  achievement solo, non-shared, later. Wired callers: combat encounter completion
  (`world/combat/services/::_increment_completion_counters`, bucketed by outcome via
  `world/combat/achievement_counters.py::increment_combat_counter_for_group`) and relationship
  reciprocation (`world/relationships/services.py::create_first_impression`).
- **Access-change + discovery surface (`world/achievements/discovery.py` — ADR-0061):**
  - `announce_access_change(character_sheet, *, gained, lost, source)` — sends an ABILITY
    `NarrativeMessage` to the character listing what techniques/capabilities changed, then for
    each gained item with a non-null `discovery_achievement` FK fires `grant_achievement` and
    `announce_achievement`. Source-agnostic: callers never branch on covenant vs. form vs. CG.
    Gated by two eligibility checks before the per-item loop: (1) the same `can_earn_achievements`
    predicate `grant_achievement` enforces globally (#3024, ADR-0202), checked again here only to
    skip the ceremony (not the plain gained/lost message) early; (2) content reachable through a
    CG catalog table is excluded regardless of route (`_cg_catalog_exclusions`, #2899). Gate (2)
    remains local to this function by design; gate (1) is inherited by every `grant_achievement`
    caller, including paths outside this function such as `execute_ceremony_beat`; see
    `world/achievements/CLAUDE.md`.
  - `announce_achievement(earners, *, is_first, first_body, personal_body, category)` —
    gamewide to all active player sheets when `is_first` (first-ever Discovery); otherwise
    personal to the earner list.
- **Wired callers of `announce_access_change`:** `world/forms/services.py` (assume/revert
  alternate self), `world/covenants/services.py` (engage/disengage covenant role, via
  `_announce_capability_diff`), `world/character_creation/services.py` (CG starter-catalog
  Gift/Technique grant), `world/magic/services/technique_acquisition.py` (`learn_technique`),
  `world/magic/services/path_magic.py` (`grant_path_magic`), `world/codex/services.py`
  (`grant_codex_entry`, #2899)
- **API Endpoints:**
  - `GET /api/achievements/persona-titles/?persona=<id>` — a persona's earned titles, newest
    first; `persona` is required (400 if absent), #3466
- **Integrates with:** magic (`Technique` inherits `DiscoverableContent`; `discovery_achievement`
  FK), covenants (`CovenantRole` inherits `DiscoverableContent`), codex (`CodexEntry` inherits
  `DiscoverableContent`; `codex.entries_learned` stat, #2899), narrative
  (`send_narrative_message` with ABILITY category), roster (`active_player_character_sheets()`
  for gamewide first-ever recipient selection), mechanics (BONUS reward → `CharacterModifier`),
  societies (PRESTIGE reward → `award_deed_prestige`), distinctions (DISTINCTION reward →
  `grant_distinction(origin=ACHIEVEMENT_AUTO_GRANT)`, #2037), conditions (`ConditionStatRule`
  bridge), stories (reactivity hook `on_achievement_earned`)
- **Source:** `src/world/achievements/`
- **Glossary:** `src/world/achievements/AGENT_GLOSSARY.md`

### Tasking (covert orgs & spy networks)
The dual-fulfillment job primitive (#2820, all 5 phases): an org issues a discrete,
deadline-bearing `OrgTask` against an authored template; an NPC agent resolves it
offscreen as a double check (handler dispatch margin × agent tradecraft roll) with
outcome-tier payout routes, or a PC runs the template's linked mission into the
same routes. Spy networks, tax runs, crime jobs, and military actions are
consumers, not systems.

- **Models:** `TaskTemplate` (check + duration + `target_kind` + nullable
  `mission_template`/`consequence_pool`), `TaskOutcomeRoute` (per
  `traits.CheckOutcome` tier: money, clue-pool draw, report template; fail closed;
  nullable `collection_success_level` — set = this route lands the issuing org's
  `currency.collect_org_income` graded at that level via `success_level_override`,
  with the handler as collector; null = no collection, #696 item 2), `OrgTask`
  (status lifecycle, `DiscriminatorMixin` target, nullable `derived_difficulty`:
  the steward-set target every roll on the task uses via `task_difficulty`, #696
  gap 8), `TaskFulfillment`
  (`npc_asset` XOR `mission_instance`, stored dispatch check, report),
  `ListenerPost` (buzz meter on a LISTENER `NPCAssignment` + hidden counterplay
  state), `ListenerHarvest` (caught Secret XOR planted red herring)
- **Services:** `create_task` (derives `derived_difficulty` at issue: local order via
  the template's level moved by `locations.services.area_order_pressure` and then by the
  steward's own check, `BRIEFING_TENTHS_PER_SUCCESS` per success level, #5405; the roll is
  never stored), `assign_agent`
  (own or issuing-org agents),
  `resolve_task` (risk via consequence pool with `ResolutionContext.npc_asset`
  scoping per ADR-0092), `resolve_due_tasks` (hourly cron), `accept_task` +
  `resolve_task_for_mission` (PC path, `_finish_terminal` seam),
  `listener_services` (post/sweep/collect — weekly cron `tasking.listener_sweep`;
  mechanical residue only, ADR-0175), `counterplay_services`
  (suppress/flip/plant/detect/clear; `espionage` consent category)
- **Covert layer (societies/assets):** `Organization.is_covert` (#4570: on the organization, not its type),
  `Organization.parent_org`, `OrganizationMembership.covert_secret`
  (`sync_covert_membership_secret` — level tracks rank tier),
  `NPCAsset.promoter_org` XOR `promoter_persona` (`transfer_asset_to_org`),
  `SPYMASTER_OFFICE` + `can_oversee_org`/`overseen_org_ids` (parent READ access)
- **API:** `/api/tasking/` — staff `templates/`+`routes/`; member `tasks/`
  (create/assign/accept), `roster/`, `posts/` (+collect), `counterplay/`;
  React `OperationsSection` (Roster/Postings/Operations) on `OrgPage`
- **Spy Job Kit (#2833):** ten route payouts (`spy_payouts.py`) —
  movements report, unmask (PERSONA_LINK), gossip heat ±, building
  condition ±, suborn-NPC, the incriminating-residue rule (handler
  secret + hub trail), plus cross-system payouts: domain report, domain
  unrest ± (foment/soothe), organization report (treasury banded),
  military strength assay; issue-time espionage consent gate covers PCs
  AND PC-led orgs/domains; sample templates in `world/seeds/spy_tasks.py`
- **Domain collection worked example (#696 item 3):** "Collect the Levies" —
  a DOMAIN-target `TaskTemplate` (`category=DOMAIN`, `check_type=Tax
  Collection`) linked to a single-node CHECK `MissionTemplate` of the same
  name, so a member can `accept_task` it as a mission; each terminal
  `CheckOutcome` tier's route grades `collection_success_level` straight off
  `currency.COLLECTION_BAND_PCTS`' own floors (2/1/0/-1; Critical Failure
  below -1 = catastrophe) — one payout surface, no mission-side MONEY reward.
  PLACEHOLDER prose/tuning throughout; seeded by
  `world.seeds.domain_tasks.seed_domain_collection_task` (the `domain_tasks`
  cluster, after `governance` + `missions`/`checks`).
- **Actions + telnet:** 11 REGISTRY actions (`actions/definitions/tasking.py`)
  are the ADR-0001 seam — viewsets dispatch through them; telnet `network`
  family (`commands/network.py`: board/issue/assign/accept/post/collect/
  sweep/clear/suppress/flip/plant)
- **Boundary:** standing "stay until recalled" postings are `NPCAssignment`
  rows, never tasks — every task ends; prose is never a surveillance input
- **Source:** `src/world/tasking/` · **Doc:** `docs/systems/tasking.md` ·
  **ADRs:** 0174, 0175
- **Glossary:** `src/world/tasking/AGENT_GLOSSARY.md`

### NPC Lifecycle (tier ladder)
One identity climbs a ladder of tiers on the sheet-spine (ADR-0176: the sheet is
the person; personas are faces — identically for PCs and NPCs). #2827, all 5
phases.

- **Models:** `StaffingProfile`/`StaffingProfileLine` (BuildingKind → baseline
  crew, applied at building activation + weekly `staffing.weekly_refill` cron),
  `Functionary.persona` (the materialization link), `NameCulture`/
  `NameCultureEntry` (area-resolved name pools; `Family.name` surnames),
  `PersonalityTrait`/`NpcPreference` (likes/dislikes with check-easing teeth),
  `tasking.NpcTaskAptitude` (job-family bands)
- **Services:** `staffing.py` (ensure/refill), `instantiation.py`
  (`materialize_functionary` — sheet+persona minted at first engagement via the
  `npc_start` hook; NPC-roster shelf entry), `personality.py`
  (`preference_modifier` → cultivation + counterplay rolls),
  `assets.extract_asset` (dual-mode recruitment: in-place default, extraction
  as a choice), `lifecycle.py` (`promote_to_standing`/`demote_to_instantiated`/
  `standing_candidates`/`graduate_to_roster`)
- **API:** staff CRUD `staffing-profiles|staffing-lines`, staff ops
  `/api/npc-services/lifecycle/…`, player `/api/assets/{id}/extract/`
- **Source:** `src/world/npc_services/` · **Doc:** `docs/systems/npc-lifecycle.md`

### NPC Services
Unified "ask NPC for thing" framework: per-NPC-role offer surface, persona-keyed standing,
per-kind effect handler dispatch. Covers permits today; missions/loans/training/favors
register as additional kinds.

- **Models:** `NPCRole`, `NPCServiceOffer` (kind discriminator + draw_mode + eligibility_rule),
  `PermitOfferDetails` (1:1 per-kind details; mirrors `ItemFacet` composition; fully
  authorable over `/api/npc-services/permit-details/` since #1684 — building_kind FK,
  default_approved_wards M2M, size cap, permit cost; `role` filter walks `offer__role_id`),
  `NPCStanding` (per-(PC persona, NPC persona); relocated from `world.missions.MissionGiverStanding`),
  `Functionary` (#1766 — a class-1 NPC placement = `NPCRole` + `room` FK; the non-piloted room-feature
  anchor for gameplay loops; see ADR-0070 for the Functionary/Standing NPC/Story NPC ontology),
  `NpcRegard` (#1717 — a notable NPC's signed opinion of a persona/Organization/Society;
  see the Regard bullet below and ADR-0085)
- **Content pipeline (#3056):** MISSION-kind `NPCServiceOffer` rows (+ `MissionOfferDetails`) are
  lore-repo content, natural key `(role, label)`; other offer kinds stay seeder-owned. See the
  missions "Content pipeline (#2470)" bullet for the full export/import detail.
- **NPC ontology (ADR-0070):** **Functionary** (class-1, abstracted, room-anchored via its own FK) /
  **Standing NPC** (class-2, named Persona + object) / **Story NPC** (class-3/4, object + sheet, piloted).
  Presence: `functionaries_in_room` / `functionary_in_location` (`world.npc_services.functionaries`);
  `hire <name>` prefers a co-located Functionary, falling back to a global role lookup; staff place
  them with the `functionary place/remove` command (`commands/functionary.py`); they surface on
  `look` (`actions.definitions.examine_extras.gather_examine_extras`, the `LookAction` seam —
  ADR-0213).
- **Reaction lines (#2632):** `NPCReactionLine` — banded, data-authored NPC reactions
  ("Alphonso sees to <name>…"): per-role defaults + per-functionary override sets;
  `metric` (`ReactionMetric`, ALLURE first — resolves via `reactions.METRIC_RESOLVERS`,
  one function per metric, never per-NPC code), `band_floor` (highest floor <= value
  wins), `<name>` interpolation. Leads the STYLING resolution message when authored;
  the serving placement resolves via `functionaries_in_location` (co-located
  functionary of the offer's role → its `display_name` + personal lines). Staff CRUD:
  `/api/npc-services/reaction-lines/`.
- **Styling & Archive profiles (#2632):** `StylingOfferDetails` (kind=STYLING — one offer
  per (cosmetic `FormTrait`, `FormTraitOption`), coppers price; `run_styling_offer`
  charges the purse then applies via the shared `change_appearance` seam),
  `ProfileRecordingOfferDetails` + `RecordedProfile` (kind=PROFILE_RECORDING — pay for an
  Archive sitting → COMMISSIONED `RecordedProfile`; the player's write-up completes via
  `complete_recorded_profile`, which sets the character's description through
  `character_sheets.set_physical_description` and archives the text forever with IC-date +
  Era stamps — the diegetic desc history). API:
  `/api/npc-services/recorded-profiles/` (owner-scoped list + `complete`). Seeds:
  `world.seeds.styling` (stylist + scribe roles, cosmetic templates incl. the
  enchanted-lens eye-color gate).
- **NPC-held clues (#3428):** `ClueRevealOfferDetails` (kind=CLUE_REVEAL — 1:1 `offer` +
  `clue` FK PROTECT → `clues.Clue`; mirrors `PermitOfferDetails`'s shape). Staff attaches a
  pre-authored clue to an `NPCRole`; `available_offers()` excludes the offer once the
  character's roster entry already holds the clue
  (`services._clue_reveal_not_yet_held`). Final offers skip the engine's own check
  application, so the handler (`run_clue_reveal_offer`) rolls `offer.check_type` /
  `check_difficulty_level` itself when set (mirrors `raise_court_grant`); on success (or a null
  check_type — auto-success) it calls `acquire_clue` + `grant_clue_target` — the same
  chokepoint Search/Research use — voiced as reaction-line flavor + the clue's description.
  Fails closed with a plain message when the finder has no roster tenure. See
  `docs/systems/investigation_and_discovery.md` for the clue-side detail. Editor: Mission
  Studio's `AddOfferForm`/`ClueDetailsPanel` (`NPCRoleEditorPage.tsx`) — no Django admin
  round-trip beyond a debugging-only `ClueRevealOfferDetailsAdmin`.
- **Constants:** `OfferKind` (PERMIT / MISSION / LOAN / COLLECTION / IMPROVEMENT (#930) /
  INFORMANT / CONTACT / PERSONAL_FAVOR / GUARD / FAN / MINOR_ALLY / ASSET_TASK_INTEL /
  ASSET_TASK_COLLECT / TRAIN (#2440) / SETTLE_OBLIGATION (#2428 whole-branch fix) /
  STYLING / PROFILE_RECORDING (#2632) / CLUE_REVEAL (#3428) / SKILL_COURSE (#4457) /
  ANIMA_RITUAL (#5603);
  `RecordedProfileStatus` (COMMISSIONED/RECORDED); future POLITICAL_FAVOR/...),
  `DrawMode` (MENU, POOL).
  `NPCServiceOffer.ap_cost` (#930) charges the resolving character before any effect
  dispatches (`InsufficientAPError` rolls the grant back) — a generic knob on every kind;
  TRAIN offers leave it at 0 and charge AP through the technique-acquisition multiplier
  seam instead (see below).
- **Effect dispatch:** `OFFER_EFFECT_HANDLERS: dict[str, Callable]` in
  `world.npc_services.effects` — keyed on `OfferKind`: `issue_permit` (buildings),
  MISSION (registered by `world.missions.apps.ready`), `grant_loan`, the #930
  domain-running pair `run_collection` / `run_improvement` (over
  `currency.collect_org_income` / `improve_org_domain`; org resolved via the shared
  `_resolve_authority_org` single-treasury-authority rule), `run_train_offer` (#2440,
  below), `run_skill_course_offer` (#4457, below), and `run_anima_ritual_offer` (#5603, below).
- **Learning the anima ritual (#5603, ADR-5603):** `OfferKind.ANIMA_RITUAL` with
  `AnimaRitualOfferDetails` (`offer`, `consequence_pool`). The handler changes nothing: the player
  writes the ritual in the web form. `world/npc_services/anima_ritual_teaching.py` holds the rules:
  `teacher_for(sheet, account) -> AnimaRitualTeacher | None` (who the sheet sends her to; it asks
  `services.npc_would_offer(offer, *, character, npc_persona)`, the conversation's own rule),
  `create_first_ritual(...) -> FirstAnimaRitual` (the one way a first ritual is made from the form;
  it rolls when an NPC taught it), `can_learn_anima_ritual(sheet)`,
  `anima_ritual_offer_problems(offer)`, `anima_ritual_pool_problems(pool)` and
  `anima_ritual_teaching_gaps()` (the Required content row `anima-ritual-teacher`). Details:
  [magic.md](magic.md), "Learning the anima ritual from an NPC".
- **TRAIN offers — Academy training (#2440):** `NPCRole.teaches_tradition` (nullable FK →
  `magic.Tradition`, `SET_NULL`) scopes which tradition's signature techniques a trainer
  role can teach; `TrainOfferDetails` (1:1 per-offer details — `technique` FK, `learn_ap_cost`,
  `gold_cost`, `instruction_bonus`, #2741) authors **one offer row per teachable technique** (mirrors how MISSION/PERMIT
  enumerate per-template/per-kind rows — the smallest shape consistent with MENU/POOL
  selection; MENU-mode already lists every eligible offer as its own menu line). Handler
  (`run_train_offer`): resolve the Academy (`offer.role.faction_affiliation`) → obligation
  gate (`societies.obligation_services.has_open_obligation`, #2428 — an OWED Academy debt
  blocks further training) → availability gate (the learner's own Path's list for the gift
  (`PathGiftGrant`); a technique a Tradition grant lists (#4555) needs their ACTIVE
  `CharacterTradition` membership in a listing tradition
  (`TraditionGiftGrant`, `left_at__isnull=True` since #2441 Task 8 — see "Tradition
  membership lifecycle" below) via `magic.services.cg_catalog.get_technique_options`; a
  signature technique is teachable only when the trainer's own `teaches_tradition` matches
  the learner's currently active tradition — pool techniques are teachable by any Academy
  trainer regardless of tradition) → resolve exactly one unredeemed Golden Hare (`currency.FavorTokenDetails`)
  issued by the Academy and held by the learner (`NoAvailableFavorTokenError` if none) →
  charge AP + coin + the Hare → acquire via `magic.services.gift_acquisition
  .charge_and_learn` — the extracted shared charge+acquire core `accept_technique_offer`
  (#1587, player-to-player teaching) also delegates to; one seam, two front doors. A purse
  short of `gold_cost` is refused first with `TrainingFundsInsufficient` (price and balance in
  the message, nothing charged, #4523); the "Someone else called in that Hare" refusal is only
  for a Hare redemption that really lost the race. The Hare
  is always redeemed to the ACADEMY (not the trainer's own taught tradition) — Hares are
  Academy-specific venue tokens (ruling on #2428). The generic `hire` command/
  `InteractionSession` loop lists and resolves TRAIN offers with no command-layer changes —
  the offer kind is fully expressible through the existing eligibility/dispatch machinery.
- **Academy skill courses (#4457, ADR-4457-A):** `OfferKind.SKILL_COURSE` is an Academy teacher's
  course in one skill (staff pick the skill on each offer; any skill, with one per Magic skill kept
  by a Required content row). `SkillCourseOfferDetails` (1:1 per offer: `skill`,
  `total_development`, `session_development`, `session_ap_cost`, `coin_cost`, `check_type`,
  `check_difficulty_level`; `clean()` requires `NPCServiceOffer.ap_cost` 0) and `SkillCourseEnrollment`
  (`character_sheet`, `course`, `development_remaining`, `last_session_week`, `completed_at`; one
  open enrollment per sheet and course). Handler `run_skill_course_offer`: `_academy_for` (the
  role's `faction_affiliation`, and the owed-obligation refusal; shared with TRAIN and
  settle-obligation) -> lock the learner's AP pool -> every refusal checked before any charge
  (already trained this course this game week, the skill at an XP boundary, short of AP, and when
  enrolling short of coin or of a Golden Hare). Enrolling pays the coin (skipped when 0) and one
  Hare once and runs the first session; each later acceptance is a session costing
  `session_ap_cost`, rolled against `check_type` and `check_difficulty_level`, development =
  floor(`session_development` x the `TrainingOutcomeAward` multiplier) capped at what is left, applied
  by `skills.services.train_skill(..., stop_at_boundary=True)` so development past an XP boundary
  stays in the course. One session per course per game week across enrollments, recorded on the
  enrollment, not as an offer cooldown (`resolve_offer` writes one even on a refusal). No Unbound
  surcharge. `AcademyOfferApCostError` (replacing `TrainOfferMisconfiguredError`) is the runtime
  backstop for a TRAIN or SKILL_COURSE offer authored with a nonzero `ap_cost`. **Trainer menu
  price line:** `InteractionOfferSerializer.price` (`OfferPriceSerializer`) from `_offer_price` /
  `OfferPrice` (`npc_services/types.py`) and `format_offer_price`, the same line on the web menu and
  in telnet `hire`; TRAIN's reads "<coin> · 1 Golden Hare · N points of training or more, paid in AP"
  because `learn_ap_cost` is the training meter's base, not AP charged at acceptance. An enrolled
  course reads "Next session · ..." or, once this game week's session has run, "Next session next
  week · ...". Journeys:
  `integration_tests/test_academy_skill_course_journeys.py`,
  `test_tradition_training_journeys.py`. Details: [magic.md](magic.md).
- **Great Archive self-study (#2440 ruling 5):** the post-Vanishing path for orphaned
  traditions — a quest-completion flag unlocks self-teaching, mechanically a TRAIN offer
  set on a "Great Archive Librarian" `NPCRole` (`faction_affiliation` = Shroudwatch
  Academy — same Hare/coin seam as any other Academy trainer; `teaches_tradition=None`,
  shared pool only). Gate mechanism: reuses `NPCServiceOffer.eligibility_rule` — already
  THE offer visibility/selectability predicate — with the existing `has_achievement` leaf
  (`world.predicates.predicates`) rather than a new FK; no migration needed for the gate
  itself. Seeded by `ensure_great_archive_librarian_role()` (`world.npc_services.seeds`),
  which also get-or-creates the PLACEHOLDER `Achievement` row
  (`GREAT_ARCHIVE_SELF_STUDY_ACHIEVEMENT_SLUG`) the offers gate on — granting it to a
  character is the lore-repo quest's job, not this seed's. Self-study teaches the shared
  (Path × Gift) pool only — it does **not** restore an orphaned tradition's own signature
  technique list; that recovery is story content, not a mechanical unlock.
- **Ghost tutors — summoned teachers for orphaned traditions (#2460):** a SERVICE-kind
  `Ritual` ("Summon Ghostly Tutor") dispatches `world.magic.services.ghost_tutor
  .summon_ghost_tutor`, which validates the performer has an active
  `CharacterTradition` membership for the target tradition (members-only) and
  creates a permanent `GhostTutelage` record. The tutelage extends
  `_technique_available_to_learner` (`world.npc_services.effects`) so the existing
  generalist Academy trainer (whose `teaches_tradition=None`) can surface that
  tradition's signature techniques for the summoning learner — the learner still
  pays AP + coin + a Golden Hare via the standard TRAIN offer / `charge_and_learn`
  seam. One summoning unlocks the entire tradition signature list (per-tradition
  scope); the tutelage is permanent (the story-gate is the summoning ritual's
  components + site access, not an upkeep loop). This is one route into the broader
  Path-discovery system (#2603); it does not model the full research/discovery
  progression that gates Path selection. Seeded by `wire_ghost_tutor_content()`
  (`world.magic.factories`), called by `seed_magic_dev()`.
- **Trial training points (#4501):** `credit_technique_progress(progress, points)`
  (`world.magic.services.technique_progress`) is the add-points and mint-on-full steps of
  `contribute_to_technique_progress`, with no AP charge and no weekly tracker; the
  `TECHNIQUE_TRAINING` consequence effect calls it. Whether trial points count toward the weekly
  cap is an open question for the action-point owner (#4343 "For Apostate", item 2); today they
  do not. `technique_teaching_sources(technique)` (`technique_acquisition.py`) says where a
  technique is taught.
- **Check-based technique training (#2727):** `resolve_training_check()`
  (`world.magic.services.technique_training`) wraps
  `contribute_to_technique_progress` with a learning check. The learner
  rolls intellect ("Technique Training" `CheckType`, seeded by
  `ensure_technique_training_content()`) plus the skills staff map to
  `TECHNIQUE_LEARNING`, plus the technique's own casting skill (its skill, else its casting
  style's) through `magic_skills.technique_learning_terms`, counted once (#2740; the seed
  names no skill, #4547). The
  check outcome maps to a dev-point multiplier via
  `TrainingOutcomeAward(OutcomeTierAward)` (botch/failure=0×, partial=0.5×,
  success=1.0×, critical=1.5×). AP is always spent; only dev-point yield
  varies. `contribute_to_technique_progress` was changed to accept
  `dev_points` + `ap_to_spend` as co-equal params (decoupling AP from
  dev points). Difficulty: `target_difficulty = (technique.tier × step)
  − (learner_level // divisor) − teacher_skill_bonus
  + (self_study_penalty if neither a player teacher nor an Academy trainer taught it)`.
  A meter an Academy TRAIN offer opened (`TechniqueProgress.source = ACADEMY_TRAINING`) is paid
  instruction (#2741): no self-study penalty, and its `instruction_bonus` (copied from
  `TrainOfferDetails.instruction_bonus` at acceptance by `charge_and_learn`) joins the roll as
  one labelled `CHARACTER` modifier, "Academy instruction". Four tuning knobs on
  `GiftAcquisitionConfig`.
- **Player-facing training trigger (#2739):** the production caller #2727 shipped
  without. `TrainTechniqueAction` (`actions/definitions/technique_training.py`, key
  `"train_technique"`, REGISTRY, `category="magic"`) is the `action.run()` seam
  telnet and web converge on — resolves the learner's `TechniqueProgress` meter for
  a `technique_id` kwarg (no meter → clean failure naming the front doors that
  create one: accepting a teaching offer or an Academy TRAIN offer), resolves a
  co-present teacher (`progress.teacher_tenure`'s character sharing the learner's
  room *at session time* — Decision 3a: never a location hard-block, silent
  self-study fallback otherwise; an Academy meter is never self-study, #2741), and
  calls `resolve_training_check`. `ap_to_invest` defaults to 1 (no base-session-cost
  constant exists yet) and is rejected when non-positive; the action does not
  pre-bound it further — the seam spends it in full and raises
  `WeeklyTrainingCapExceeded`/`MagicError` (mapped to failure `ActionResult`s) or a
  bare `ValueError` (mapped the same way) when the meter's technique arrived by
  another route while the meter sat open (a staff grant, a `TechniqueGrant` item).
  **Telnet:** `CmdTrain` (`commands/training.py`, key `"train"`) — `train technique <technique>
  [=<ap>]` dispatches the action by resolved `technique_id`; bare `train technique` lists the
  caller's `TechniqueProgress` meters (name, progress/total, teacher-or-dash) with no
  dispatch. **Web:** `TechniqueProgressViewSet`
  (`world/magic/views_technique_progress.py`, routed at
  `/api/magic/technique-progress/`) — `GET` lists the scoped character's own meters
  (`TechniqueProgressSerializer`: technique id/name, `points_accumulated`/
  `total_required`, teacher name-or-null via `RosterTenure.display_name`, source
  label, a batched-query `weekly_remaining`); `POST <technique_id>/train/` dispatches
  the action, mapping a failure `ActionResult` to HTTP 400 with its message.
  Character scoping mirrors `MotifStyleViewSet` (#2030): `X-Character-ID` header,
  validated as owned, takes precedence over the active puppet. `<technique_id>` is
  the `Technique` pk (matching the action's own kwarg), not the `TechniqueProgress`
  row's pk — a technique with no meter yet surfaces the action's own "you aren't
  training that" failure as a clean 400 rather than a router-level 404. **Frontend:**
  `TechniqueProgressPanel` (`frontend/src/magic/components/`), mounted in
  `SpellbookTab` below `MotifStylePanel`, own-view only — one card per meter (progress
  bar/fraction, teacher-or-self-study, weekly remaining, an optional AP-to-invest
  input, a Train button); the session outcome and any 400 message render inline per
  row. See `frontend/src/magic/CLAUDE.md` for the wire-contract detail.
- **SETTLE_OBLIGATION — the Academy Registrar (#2428 whole-branch fix):** closes the gap
  where `societies.obligation_services.settle_obligation` (Task 1) shipped with no live
  caller — an Unbound Prospect had no in-game way to ever pay off their Academy entrance
  debt. Handler `run_settle_obligation_offer`: resolve the offer's org
  (`offer.role.faction_affiliation`) → fetch the learner's OWED `OrganizationObligation`
  against it (`None` → typed refusal, not an error) → resolve one unredeemed Golden Hare
  (reuses `_resolve_unredeemed_hare`, same row-lock as TRAIN) → `settle_obligation`
  redeems it and flips the row to SETTLED, inside one outer `transaction.atomic()`.
  Seeded by `ensure_academy_registrar_role()` (`world.npc_services.seeds`) as an
  ungated, always-visible offer on a class-1 "Academy Registrar" bursar role — a debtor
  must always be able to find someone to pay. A second seed,
  `ensure_academy_generalist_trainer_role()`, mirrors the Great Archive librarian's shape
  (same one-technique-per-starter-Gift sample) but with no achievement gate, so a
  fresh-DB Prospect has ≥1 reachable TRAIN offer immediately, without needing the
  Archive's not-yet-authored quest content. Both are PLACEHOLDER-flagged dev-minimum
  content — real Academy trainer curricula are lore-repo authored.
- **Tradition membership lifecycle (#2441 Task 8):** `magic.CharacterTradition` gained
  `left_at` (nullable) + a partial-unique `unique_active_tradition_per_character`
  constraint (`character` WHERE `left_at IS NULL`) — mirrors
  `societies.OrganizationMembership.left_at`. `unique_together` on `(character,
  tradition)` was dropped (a character may rejoin a tradition they previously left,
  creating a second historical row for the same pair). `world.magic.services.
  tradition_membership`: `join_tradition(sheet, tradition, *, via_membership=None)` —
  ends the active row (`left_at`), creates a new one, and, when the joined tradition
  is not orphaned (`_tradition_is_orphaned`, reading `character_creation.
  BeginningTradition.state == TraditionState.TEACHERS_GONE` as of #3675, was a
  tag-matched `required_distinction` FK pre-#3675, the only place "no living
  teachers" is recorded in the schema), deletes any held
  `unbound`/`orphaned-tradition` drawback `CharacterDistinction` row (direct queryset
  delete; `grant_distinction` has no removal counterpart, see
  `world/distinctions/CLAUDE.md`). Raises `AlreadyInTraditionError` on a no-op re-join.
  `leave_tradition(sheet)` — `left_at` only, no replacement row; re-applies the
  self-taught drawback (`world.character_creation.offers.self_taught_drawback()`, the
  SELF_TAUGHT `TraditionStateLine.carries` FK, #3675) via
  `grant_distinction(origin=DistinctionOrigin.GAMEPLAY)` (defensive no-op, logged, if
  no SELF_TAUGHT line carries a drawback yet), catching `DistinctionExclusionError`.
  Raises `NoActiveTraditionError` if already traditionless. **Wired trigger:** `societies.membership_services.
  _maybe_join_tradition`, called from both `accept_invitation` and `accept_application`
  when `organization.tradition_id` is set (ruling 1 on #2441 — a tradition is joined
  through its teaching org's membership-offer accept flow); swallows
  `AlreadyInTraditionError` so re-accepting an org invite never fails the membership
  accept. `leave_tradition` has no live caller yet — a symmetric
  `leave_organization`/`expel_member` hook is a natural future wiring point, deliberately
  left undecided by this task. Learned techniques are never revoked on switch (ruling 3,
  "learned is learned") — only the TRAIN-offer signature-list *access* gate
  (`npc_services.effects._technique_available_to_learner`) was upgraded to read
  `left_at__isnull=True`; `magic.services.ritual_knowledge.reconcile_ritual_knowledge`'s
  "all traditions in history" walk is deliberately unchanged (a different, intentionally
  permanent grant).
- **Unbound magic-learning AP surcharge (#2442):** the "Unbound" drawback `Distinction`
  (slug `unbound`, seeded by `world.seeds.character_creation
  .ensure_unbound_drawback_distinction`, mirroring Task 5's `orphaned-tradition` shape —
  `cost_per_rank=-2`, `max_rank=1`, category "Arcane") carries a +50 `DistinctionEffect` on
  the new `magic_learning_ap_cost` `ModifierTarget` (category `magic`, seeded by
  `wire_magic_learning_ap_cost_target`). `charge_and_learn` (`magic.services
  .gift_acquisition`) reads it live via `world.mechanics.services.get_modifier_total` (the
  post-CG `CharacterModifier` resolution path — NOT the CG-draft `_get_distinction_bonus`
  helper) and scales AP: `ceil(ap_cost × (100 + surcharge%) / 100)`, applied identically to
  both `charge_and_learn` front doors (accept + TRAIN). TIME, not power — resonance
  earning/spending is untouched (a corrected-in-review alternative: taxing resonance would
  have made the Unbound weaker, not slower). Every Unbound `BeginningTradition` row reads
  `state=TraditionState.SELF_TAUGHT` (#3675, was a `required_distinction=<Unbound drawback>`
  FK pre-#3675); the SELF_TAUGHT `TraditionStateLine` carries the drawback, and
  `select_tradition` (`character_creation.views`) applies it to the draft through the
  generic `reconcile_offer_picks` call every tradition pick runs, no name-matched special
  case, and no gate the player must already hold something to clear (Orphaned
  Tradition/Metallic Order carry theirs the identical way, via TEACHERS_GONE). Shed by
  `join_tradition`/re-applied by `leave_tradition` above; the `CharacterModifier` row
  cascade-deletes with the `CharacterDistinction` row
  (`ModifierSource.character_distinction` is `on_delete=CASCADE`), so the surcharge
  disappears automatically, no separate cleanup.
- **Disposition (#1591):** two-tier model. Durable `NPCStanding.affection` (per
  `(pc_persona, npc_persona)`) is atomically accumulated by
  `adjust_npc_affection(pc_persona, npc_persona, delta=...)` via `F()`. Social action
  graded outcomes route through `apply_social_disposition_delta(actor, target_persona_id,
  result)`. Persona-less NPCs (mooks) use the session-scoped
  `world.npc_services.ephemeral_disposition` store; the promotion seam to durable rows is
  future work (ADR-0058).
- **Allegiance (#1590, #4091, ADR-4091):** `effective_allegiance(opponent, instances)` /
  `effective_allegiances(opponents)` (`world.npc_services.allegiance`) derive `ENEMY` /
  `ALLY_OF_CASTER` / `TURNED` / `NEUTRAL` from the stored `CombatOpponent.allegiance` composed
  with the bearer's active `ConditionTemplate.sets_allegiance`-flagged conditions, read by that
  field, never by a condition's name or `alters_behavior`. Consumed by combat's
  `select_npc_actions` per opponent and by `_classify_encounter_outcome`'s won-over victory
  check; see the Combat system doc's Allegiance entries.
- **Regard (#1717):** `NpcRegard` — a notable NPC's signed opinion
  (`-1000`..`1000`) of a persona/Organization/Society, mirroring
  `LocationOwnership`'s discriminator pattern. Read via `get_regard(holder_persona,
  target)`. Deliberately separate from `NPCStanding` (see ADR-0085). Consumed by
  `is_on_organization_business`, which gates Covenant of the Court engagement and the
  organization thread's free boost (`world/societies/on_business.py`, #2731).
- **Regard buildup / toxic-bond family (#2039):** `NpcRegardEvent` — a per-event
  ledger on top of `NpcRegard`, mirroring justice's `HeatSource`/`PersonaHeat`
  shape. `record_npc_regard_event(*, holder_persona, target, amount, reason,
  source_pc_combat_action=None, source_npc_combat_action=None, source_scene=None,
  source_stake_resolution=None)` (`world/npc_services/regard.py`) is the single
  write seam — wrapped in `transaction.atomic()`, clamps `amount` to
  `RegardEventConfig.max_event_delta` and the resulting `NpcRegard.value` to
  `REGARD_MIN`/`REGARD_MAX`. `NpcRegardEventReason` (6 values) each carry a
  distinct, DB-enforced citation requirement (`NpcRegardEvent.clean()`) — a
  PC-attributed reason (`NPC_HARMED_PC_INTEREST`, `PC_FOILED_NPC_PLAN`) must cite
  a real resolved `CombatOpponentAction`/`CombatRoundAction`, never a freetext
  claim; `SOCIAL_ACTION_RESOLVED` cites the resolved `Scene`;
  `STAKE_RESOLUTION` cites the `StakeResolution` row that pre-authored it;
  `GM_MANUAL_ADJUSTMENT` may optionally cite any of those; `DISTINCTION_SEED`
  cites none. `is_bond_story_vital(regard)` derives "vital to your story" status
  from `|value| >= RegardEventConfig.story_vital_threshold` — no stored flag,
  matching `NpcRegard`'s "no separate enemy flag" design; symmetric for hostile
  and infatuated (toxic-bond-family) valence alike. `record_npc_regard_event`
  also calls `stories.services.reactivity.on_character_state_changed(target.character_sheet)`
  inside its own transaction, after the relationships-track mirror call, so a
  `BeatPredicateType.NPC_REGARD_AT_LEAST` beat gated on this NPC's regard can
  flip in the same request instead of waiting for the character's next login
  (#3570)
  - **Four authoring paths:** (1) combat auto-hooks in
    `world/combat/services/`'s `_resolve_pc_action`/`_resolve_npc_action_on_target`
    fire on a genuine defeat/critical-hit against a persona-backed opponent; (2) the
    structured-consequence `EffectType.SHIFT_NPC_REGARD` +
    `ConsequenceEffect.npc_regard_amount` + `_shift_npc_regard` handler
    (`world/mechanics/effect_handlers.py`) mirrors `SHIFT_AFFECTION` for social
    actions — content-authored amounts only, never GM-freehanded; (3)
    `StakeResolution.npc_regard_delta` (`world/stories/`) lets a GM pre-bind "if
    this stake resolves this way, regard shifts by N" before the scene plays out,
    dispatched through the existing `NPC_FATE` `subject_kind` branch; (4)
    `DistinctionRegardSeed` (lookup sidecar, mirrors `DistinctionResonanceGrant`'s
    shape) lets a CG distinction pre-seed a bond with a named NPC, reconciled via
    `reconcile_distinction_regard_seeds()` in the chargen `CharacterDistinction`
    bulk-create loop.
  - **Bridge to #2013:** `mirror_npc_regard_event(event)`
    (`world/relationships/services.py`) moves the PC's own side toward the NPC through
    `move_gauges` (positive → Affection, negative → Conflict), dedup-free because it is
    driven per event row — every `record_npc_regard_event` call mirrors onto the PC's own
    `CharacterRelationship`, so #2013's hated-foe surge picks up nemesis buildup for free.
    Renamed from `mirror_npc_regard_event_to_track` with the system tracks in #3957.
- **Interaction state machine:** ephemeral `InteractionSession` (lives in caller's
  session for one interaction). `start_interaction(role, persona, character, npc_persona=None)`
  → `available_offers(session)` (single-predicate filtered) → `resolve_offer(session, offer)`
  → `end_interaction(session)`. `missions_offered_by(roles, persona=, character=)` asks the same
  rule for many roles at once, for a list that sends her to them (`mission opportunities`).
  For class-2+ NPCs `resolve_offer` adds each non-final
  choice's rapport to `NPCStanding.affection` after its effect succeeds (a refused offer
  moves nothing), and `end_interaction` writes no affection, only makes sure the row exists.
- **Predicate engine reuse:** `world.predicates` (shared utility — see entry below).
  `min_npc_standing` and persona-scoped `has_item` leaves live there.
- **Seeding:** `ensure_builders_guild_clerk_role()`, `ensure_great_archive_librarian_role()`
  (#2440), `ensure_great_archive_self_study_achievement()` (#2440) in
  `world.npc_services.seeds` — idempotent get_or_create; NOT a committed fixture (per #683).
  The Archive seed rides the Big Button via the `"npc_services"` cluster
  (`world.seeds.clusters`), after `"progression"` (Shroudwatch Academy org + starter
  Gift/Technique catalog it depends on).
- **API:** `/api/npc-services/standings/`, `/api/npc-services/roles/`, `/api/npc-services/offers/`,
  `/api/npc-services/cooldowns/`, `/api/npc-services/permit-details/` — staff CRUD.
  `/api/npc-services/interactions/{start,resolve,end}/` — player-facing interaction state machine
  (session-backed; one conversation per character, and `start` replaces the one that character
  left. `resolve` adds what a choice moved to `NPCStanding.affection` at once, and `end`
  writes no affection).
  `/api/npc-services/summons/` — directed-offer summonses (#2050): GM/staff create + list; players
  list their own + respond via `/api/npc-services/summons/{id}/respond/`.
- **Cross-app dependencies:** `world.predicates` (engine), `world.scenes.Persona`,
  `world.items.ItemInstance`, `world.societies.Organization`, `world.checks` (perform_check
  for non-final check-based actions), `world.covenants` (Court grant config for summons
  escalation), `core.mixins`.
- **Source:** `src/world/npc_services/`

### NPC Guard Assignment (#2178)
Owner-gated NPC guard postings with post-arrival detection. A room owner
assigns a Functionary or NPCAsset as a GUARD; when an unauthorized character
enters, the intruder rolls Stealth vs. a difficulty constant.

- **Model:** `NPCAssignment` (`world.npc_services.models`) — join model with
  `DiscriminatorMixin` (Functionary XOR NPCAsset), `room` FK, `assignment_role`
  (GUARD/DOORMAN/SERVANT), `assigned_by` persona FK, `is_active`/`ended_at`.
  One active GUARD per room (partial unique constraint).
- **Detection service:** `check_guard_detection(character, room)`
  (`world.npc_services.guard_services`) — fires from
  `Character.at_post_move` as a `run_safely` block. Resolves the room's active
  GUARD; an unauthorized arrival branches on the sneak stance (#3288): a loud
  (non-sneaking) entrant is noticed automatically — no roll — while a sneaking
  entrant contests `resolve_security_check(SNEAK)` at
  Normal for the scene's level (#5405); a guard win strips the stance.
  On detection: room echo + owner `.msg()` if online and co-located.
- **Actions:** `assign_guard` / `unassign_guard` / `list_guard_assignments`
  (REGISTRY, `IsRoomOwnerPrerequisite`-gated, `target_type=SELF`).
- **Telnet:** `guard` command (`guard assign <npc>` / `guard unassign` / `guard`).
- **Deferred:** persistent security log.
- **Source:** `src/world/npc_services/guard_services.py`

### Mundane Stealth — sneak/unsneak stance (#3288, ADR-0228, ADR-5534)
Hidden identity, disclosed presence: a sneaking character drops off IC
surfaces via the #1225 `Concealed` condition (sneak-sourced instances only —
magical concealment is untouched), while every room they occupy discloses an
identity-free unseen presence. Disclosure is one-way: arrivals always announce
(anonymous echo + `room_state` flag), departures are silent (normal "X leaves"
broadcast suppressed while concealed by anything, and the logout line too, #4336, #5534).
Every arrival announces whatever moved the character (#5534): a quiet move and staff
`tel/quiet` still re-roll and announce, a hidden login and a dreamwalk announce the
same nameless line. One concealment roll per room per visit
(`.ndb` anti-spam token); arriving re-rolls automatically — failure strips the
stance and the arrival is a normal visible one. The room is not told of the attempt; the
character alone reads `SEEN_ON_ARRIVAL_LINE`, as one still hidden reads `SLIP_IN_LINE`.

- **Services:** `world.stealth.services` — `is_sneaking` / `start_sneaking` /
  `stop_sneaking` (instance-scoped by `source_description="sneaking"`),
  `roll_sneak` (SNEAK oracle at Normal for the scene's level, #5405),
  `reroll_on_arrival`, per-room token helpers (a concealment change pushes room
  state from `world.conditions.services._refresh_room_if_concealing`, #5534),
  `announce_unseen_arrival` (the one nameless arrival line, through the
  broadcast-exclusion seam). Player lines live in `world.stealth.constants`.
- **Presence marker (#5534):** `world.conditions.services.has_unseen_presence(room, viewer)`
  (someone here is hidden from this viewer, by `concealed_from`) is the one source: the web room panel, the scene badge (`has_unseen_observer`), the scene page
  (`SceneDetailSerializer.has_unseen_presence`) and the telnet room text ("Someone here is
  hidden.", `RoomState.get_display_characters`) all read it.
- **Allies (#5534):** `RevealToAction` (`reveal_to`; telnet `sneak/reveal <name>`, web
  persona menu "Let them see you", shown only while the viewer is hidden) writes the chosen
  person into `detected_by` through `reveal_concealment_to`. The list ends with the
  concealment (a failed re-roll, an unsneak).
- **Oracle:** `resolve_security_check` (`world.checks.security_services`) now
  delegates to `perform_check_with_modifiers` — conditions/equipment reach
  security rolls; first live caller of the #2180 SNEAK kind.
- **Actions:** `sneak` / `unsneak` (REGISTRY, `target_type=SELF`,
  `actions/definitions/stealth.py`). **Telnet:** `sneak` / `unsneak`
  (`commands/stealth.py`, `CmdHide`-style verb branch).
- **Movement hooks:** `Character.move_to` turns `quiet=True` into the `quiet_move` kwarg
  so the announce hooks always run; `announce_move_from` (silent while concealed or
  quiet) / `announce_move_to` (re-roll resolves BEFORE the announce; still concealed →
  anonymous echo, never silence; quiet drops only the origin). A caller with its own
  named arrival line passes `arrival_announced` (portal travel).
- **Disclosure:** `room_state` payload's `has_unseen_presence` — per recipient
  (an occupant concealed from that viewer; scene-independent). The scene badge
  `has_unseen_observer` reads the same check for the scene's room (#5534 removed the
  stored `SceneUnseenObserver` rows). A concealed character with no session is left
  out of `objects` too. Frontend:
  unseen-presence row in the room panel (`UnseenPresenceRow.tsx`) with the
  identity-free report dialog.
- **Report path:** `POST /api/player-submissions/player-reports/hidden-presence/`
  — `report_hidden_presence` (`world.player_submissions.services`) resolves the
  room's concealed occupants into staff-visible `PlayerReport`s; the reporter
  never learns identity.
- **Counter-play:** the existing `search` verb (`SearchAction`, AP+fatigue)
  already pierces concealed characters per-observer — no new discovery verb.
- **Source:** `src/world/stealth/services.py`

### Servant/Doorman Assignment, Pampering Ambience, Expulsion (#2989)
Household daily-life behaviors riding the #2178 `NPCAssignment` substrate:
SERVANT/DOORMAN assignment mirrors GUARD's action triplet; servants pamper
(meal/bath prep, servant-fetch's delay+echo idiom) and a doorman announces
every arrival (deterministic, no check). A separate, unresistable OOC
expulsion valve (`ExpulsionBar`) covers "get rid of a disruptive character" —
access-challenge doorman behavior stays deferred pending a real
invitation/guest-list primitive (see the #2989 spec's Decision 4).

- **Actions:** `assign_servant` / `unassign_servant` / `list_servant_assignments`
  and `assign_doorman` / `unassign_doorman` / `list_doorman_assignments`
  (REGISTRY, `IsRoomOwnerPrerequisite`-gated, `target_type=SELF`,
  `actions/definitions/npc_assignments.py`). `assign_guard`/`unassign_guard`/
  `list_guard_assignments` (#2178) were refactored onto the same
  `_assign_npc_role`/`_unassign_npc_role`/`_list_npc_role` helpers when
  SERVANT/DOORMAN shipped — one implementation of "assign/unassign/list an
  NPC role" parameterized by role, not three near-duplicate GUARD-only
  bodies plus three more for SERVANT/DOORMAN; guard behavior/messages are
  unchanged (existing guard tests are the regression oracle).
  `servant_prepare_meal` / `servant_prepare_bath` (REGISTRY, gated
  like servant fetch — owner/tenant standing + an active SERVANT in reach,
  not owner-only) and `expel_character` / `lift_expulsion_bar` (REGISTRY,
  `IsRoomOwnerPrerequisite`-gated) live in `actions/definitions/npc_ambience.py`.
- **Telnet:** `servant` (`servant assign <npc>` / `unassign` / `meal` / `bath`),
  `doorman` (`doorman assign <npc>` / `unassign`), `expel <character>` /
  `expel/lift <character>` (`commands/servant.py`, `commands/doorman.py`,
  `commands/expulsion.py`).
- **Doorman announcement:** `announce_arrival(character, room)`
  (`world.npc_services.doorman_services`) — fires from `Character.at_post_move`
  alongside `check_guard_detection`; deterministic room echo naming the
  arriver via the doorman's `get_active_target_name()`, excludes the arriving
  character. No check, no owner/tenant gate — announces everyone.
- **Servant pampering ambience:** `prepare_meal(actor)` / `prepare_bath(actor)`
  (`world.npc_services.servant_ambience`) — same delay+departure/arrival-echo
  shape as `servant_fetch.servant_fetch_item`. Meal is pure ambience (no
  mechanical payoff — "appetites"/"catering" don't verify as a hookable
  ordinary-meal system, see the #2989 spec's anti-reinvention ledger). Bath
  additionally recovers a flat amount of PHYSICAL fatigue via
  `world.fatigue.services.recover_fatigue` (the #2852 partial-recovery seam
  food/drink already ride) — a genuine one-line hook, so it's wired rather
  than staying prop-only.
- **Household word-spread — deferred, not one line:** `world.tidings.services
  .house_feed_for` is a read-only aggregator over other domains' own models
  (Stature shifts, proclamations, open crises) with no generic
  push-a-custom-message write path, so servant-carried household word-spread
  (ratified amendment 1) does not verify as a one-call hook and ships
  deferred, pending the future Arx-1-style messenger system.
- **Expulsion (unresistable OOC soft gate):** `world.npc_services
  .expulsion_services.expel_character(actor, target, imposed_by)` — moves the
  target through the room's first exit (deterministic, ordered by `db_key`)
  and writes/reactivates an `ExpulsionBar`. No check, no roll, no
  prerequisite bypass on the target, regardless of character power — a
  consent/disruption valve, not a combat surface. `lift_expulsion_bar(actor,
  room, name)` clears an active bar by the name of the face it was made against
  (`scenes.known_faces.matches_face_name`), worn now or not, and the reply names
  that face (#5403). The real name reaches it only for a viewer who may know who
  is behind that face. A bar with no stored face is matched by the face worn now.
- **Model:** `ExpulsionBar` (`world.npc_services.models`) — `room` FK
  (RoomProfile), `barred_sheet` FK (CharacterSheet), `barred_persona` FK
  (Persona, nullable, SET_NULL: the face shown out), `imposed_by` persona FK,
  `imposed_at`/`lifted_at` (null while active). Partial-unique per
  `(room, barred_sheet)` while `lifted_at IS NULL`, mirroring
  `NPCAssignment`'s active-row pattern.
- **Entry enforcement:** pre-traversal at every commit-a-move seam (not
  post-arrival like guard detection/ward reaction, since a barred character
  must never even land in the room) — all three read
  `expulsion_services.active_bar_for(destination, caller_sheet)` before the
  move. `flows.service_functions.movement.check_exit_traversal` raises
  `CommandError` (covers ordinary exit traversal and `TravelAction`'s
  walking hop-pacing, both call it). `world.magic.services.portal_travel
  .perform_portal_travel` raises the same `CommandError` before any anima
  debit or broadcast (covers `TravelAction`'s portal fast-path, the DEFAULT
  route when a portal exists — `_try_portal_travel` catches it and returns a
  failure `ActionResult`). `actions.definitions.movement.HomeAction` checks
  inline and returns a failure `ActionResult` (covers the `home` command, a
  narrower vector: only reachable when a barred character's declared home is
  the room they were shown out of).
- **Source:** `src/world/npc_services/doorman_services.py`,
  `src/world/npc_services/servant_ambience.py`,
  `src/world/npc_services/expulsion_services.py`

### Missions & Living Grid
Branching narrative quest chains — a character receives a mission with broad objectives,
makes decisions at branching points gated by skills/traits/predicates, and the consequences
reshape the world around them. No engine arbitration: the player picks, pick+check routes;
state is node position + snapshots + already-applied consequences, never a scratch blob.

- **Mission themes (#5124):** `MissionTheme` (`name`, `description`, `player_text`, `display_order`;
  natural key `name`) is what a mission or an option is about, attached through `themes` on
  `MissionTemplate` and `MissionOption`. It is not a category (categories sort the board). A
  `MISSION_THEME` kindling situation names a theme, and `resolve_option` calls
  `award_kindled_deeds` after a CHECK or CONTEST roll (an auto-succeeding approach earns at the
  lowest success tier, both inside one transaction with the routing). `BeatOption.feeds`
  (`KindledFeed(resonance_name, strength_name, reason)`, no amounts) tells the owner which kindled
  resonance an option would feed; telnet `mission beat` prints it. Admin: `MissionThemeAdmin`.
  Details: [magic.md](magic.md) "Kindled resonances".
- **Trials (#4501, spec #4343):** a trial is not a model; it is a `MissionTemplate` whose CHECK
  option's routes carry consequences with `GRANT_CODEX` (`grants_known`), `TECHNIQUE_TRAINING` and
  a cost effect. See Mechanics' "Added in #4501" and `docs/systems/checks.md`; the save rules are
  `world/checks/trial_rules.py`. Missions charge no action points yet, so a trial has no AP cost.
  **Authoring page (#4513):** `web/admin/trial_builder/` (`/admin/_trial_builder/<option>/`, superuser):
  `state.py` reads an option's routes back per outcome tier, `proposal.py` builds unsaved
  `Consequence`/`ConsequenceEffect` rows and asks slice 1's rules (no second copy), `live.py` is the
  rail, `save.py` writes routes + consequences + effects in one transaction (credited to the
  operator's contributor), `views.py` also serves the live check (`.../check/`, writes nothing),
  `.../delete/` and an index. A consequence another row also uses is shown read-only. A
  `MAGICAL_SCARS` effect no longer needs a condition template (the handler reads only severity).
- **Mission Studio graph check (#4558):** `world/missions/services/graph_check.py` (`check_mission_graph`, kinds in `GraphProblemKind`: no entry, unreachable node, missing tiers, joint node problems, encounter without a risk level, empty random route; a joint check needs a route for every rolled tier like any node, since each participant rolls on its own) behind `GET /api/missions/templates/<id>/graph-check/`; `GET /api/missions/outcome-tiers/` (`OutcomeTierViewSet`, list only) lists the tiers a route can key on, with `rolled_by_checks` true for those a result chart names. Node and option DELETE answer 409 with a plain message when a mission run recorded them; node `copy/` and `copy-subtree/` answer 400 with one when a key is taken. Problems warn, never block a save.
- **Models:** `MissionTemplate` (authored graph: entry node + availability metadata — level
  band, risk tier, draw weight, visibility) → `MissionNode` (`track_successes`/
  `track_failures`/`track_success_target`/`track_failure_target`/`track_success_beat_outcome`/
  `track_failure_beat_outcome`, #3568 - a progress-track node: 0/0 = not a track, both
  thresholds travel together; `is_track` property reads `track_successes > 0`) →
  `MissionOption` (`OptionKind`: `BRANCH` / `CHECK` / `EXTERNAL_ACT` / `ENCOUNTER` (#3565) /
  `CONTEST` (#3568 - a CHECK whose difficulty adds `level_opposition` for the option's
  `opposition_sheet` at `effective_combat_level`, checked with `opposition_check_type`; the
  NPC never rolls, tiers and routes are a CHECK's)) → `MissionOptionRoute`
  (outcome-tier-keyed, optionally weighted `Candidate`s; `beat_outcome` (SUCCESS/FAILURE,
  blank), meaningful only on a terminal route, #3565 - a terminal route can declare the
  linked story beat FAILURE even when the party reached an ending, so walking away isn't
  silently a win) → `MissionOptionRouteReward` (`DeedRewardSink`: MONEY / LEGEND_POINTS /
  RESONANCE / RUMOR / CRIME_WATCH / BEAT / ITEM / FOLLOW_ON_SUMMONS / PROJECT).
  `MissionInstance` (the live run — `current_node`, participant set, status),
  `MissionParticipant`, `MissionDeedRecord` (+ child `MissionDeedRewardLine` rows, no dict
  payloads), `MissionTrackProgress` (#3568 - per-run `successes`/`failures` counter for a
  track node, one row per (instance, node); `move_to_node` resets it to 0/0 on every entry,
  matching `MissionNodeSnapshot`'s per-visit semantics; play state, resettable),
  `MissionRiskAcknowledgement`, `MissionRunTale` (#2047 player-authored epilogue),
  `MissionGiver` (`GiverKind`: `ROOM_TRIGGER` / `ENVIRONMENTAL_DETAIL` / `BOARD` — a Notice
  Board; a room or detail giver gives nothing to a character who already holds the contract on
  an active mission that such a giver can give), `MissionAssistPattern` (support-move density catalog; retired with `is_active`,
  and `MissionSupportDeclaration.pattern` / `.support_option` are `PROTECT` since #4464, so a
  used pattern or support gem is never deleted), `MissionInvite` (one per face; the participant
  who accepts keeps that face in `MissionParticipant.persona`/`face_name` and `run_face` names
  them by it, #5403)/
  `MissionGroupBallot` (co-op), `MissionOption.encounter_risk_level` (`RiskLevel`, ENCOUNTER
  options only, #3565), `MissionOptionOpponentLine` (the `BeatOpponentLine` shape keyed on
  an ENCOUNTER option instead of a beat, #3565).
- **External-Act Beat (#1035, ADR-0112):** `OptionKind.EXTERNAL_ACT` +
  `MissionOption.required_act` (`ExternalAct`: `TECHNIQUE_CAST` / `THREAD_WOVEN` /
  `COVENANT_SWORN` / `ANIMA_RITUAL_LEARNED` (#5603)) — an option presented like any other but never pickable; it resolves when
  `satisfy_external_act(character_sheet, act)` (`world.missions.services.external_acts`) is
  called directly (log-and-continue) from `weave_thread`, `create_covenant`/
  `induct_member_via_session`, `use_technique` and `define_anima_ritual` after each succeeds. Durable acts
  (`THREAD_WOVEN`/`COVENANT_SWORN`/`ANIMA_RITUAL_LEARNED`) also fast-forward at `enter_node`; `TECHNIQUE_CAST` never
  does. The `THREAD_WOVEN` check at `enter_node` (`has_woven_a_thread`, `world.magic.services.threads`) does not count the threads that character
  creation makes: the one to a Gift, and one for each perk picked there. A beat's payload says `waits_for_act` when the step has such an
  option where the reader stands (`services/play.py`); the web beat cards and
  `mission beat` read it when there is nothing to pick. Powers the seeded Tutorial Chain (`world.seeds.game_content.tutorial`, `"tutorial"`
  seed cluster) — seven templates walking a new character through the level-1 loops.
- **Story beats run on the scenario graph, GM-owned scenarios (#3565):** `StoryScenario`
  (`world.stories`) links a `MissionTemplate` to a story with no reverse FK from missions
  (ADR-0010) - ownership reads through `template.story_scenario.story`. A story-owned
  template is created RESTRICTED with an empty `availability_rule` and `base_weight=0`, and
  is excluded from `services/boards.py`/`services/opportunities.py`'s querysets by
  `story_scenario__isnull=True`, so a GM's scenario never becomes a public quest offer.
  `IsStaffOrScenarioOwner` (`world.missions.permissions`) opens `MissionTemplateViewSet` /
  `MissionNodeViewSet` / `MissionOptionViewSet` / `MissionOptionRouteViewSet` /
  `MissionOptionRouteCandidateViewSet` / `MissionOptionRouteRewardViewSet` /
  `MissionCategoryViewSet` (read) / `PredicateLeafCatalogViewSet` (read) to a Lead GM over
  their own story's scenarios, staff unrestricted; `MissionGiverViewSet` and
  `MissionInstanceViewSet` stay `IsAdminUser`. Read scope: `scenario_scope_q` (OPEN templates
  within the caller's risk cap, OR a `StoryScenario` their table leads); write scope:
  `user_leads_template`. `max_risk_tier_for` caps a non-staff author's writes at the
  `RiskLevel`↔`RenownRisk` mapping of their `GMLevelCap.max_beat_risk`
  (`world.gm.services.gm_max_risk`, moved off `world.stories.serializers._gm_max_risk` so
  neither app imports the other for it). Template creation is staff-only except through
  `POST /api/beats/{id}/scenario/` (`world.stories.services.scenarios.create_scenario_for_beat`)
  - a GM cannot create a bare `MissionTemplate` and cannot take ownership of a catalog one.
  Frontend: `MissionCanvasPage`/`NodePage`/`OptionPage` (unchanged components) mount a second
  time under `/stories/scenarios/:id/canvas|nodes/:nodeId|nodes/:nodeId/options/:optionId`
  behind `GMRoute` (`account.is_gm || account.is_staff`), alongside the staff-only
  `/staff/missions/...` mount; `studioPaths` (`frontend/src/missions/studioPaths.ts`) is the
  shared link builder both mounts' pages use so the components stay identical between them.
  `scenario_scope_q`'s OPEN branch also requires `risk_tier__gte=1` (#3562) - `risk_tier=0` is
  an unset sentinel, never a living tier, and without the floor it slipped into scope under any
  positive ceiling (`0 <= max_risk_tier_for(user)` for any GM with a profile).
  `BeatSerializer.validate` (`world.stories.serializers`) reuses `scenario_scope_q` too: a
  non-staff GM's `required_mission` write is rejected (`{"required_mission": "..."}`, 400)
  unless the template is in that same scope - see `docs/systems/stakes.md`'s API table for the
  sibling GM readiness endpoint this task also added.
- **What a resolution tells the player (#5746):** the STORY line is the fired candidate's
  `outcome_text`, else the taken route's (with no roll, the option's null-tier route), else a
  generated placeholder. A resolution the player's tab did not ask for (external act, fight,
  group decision) tags that frame `missions_changed`, and the web client re-reads journal,
  beats and opportunities (`refreshMissionRuns`, `frontend/src/missions/queries.ts`); the
  journal query also re-reads each time it mounts.
  A terminal result is kept client-side (`useEndedMissions`) so the Stories tray still shows it
  after the mission leaves the active list, until the player presses Continue. The scene
  page's `ScenarioCard` keeps it the same way.
- **How an ending is read (#5686):** `MissionInstance.closing_text` says whether a run has a
  closing text to show: the template's epilogue while the run is RESOLVED or COMPLETE, else "".
  The journal, the answer (`ResolvedBeat.epilogue`) and the message all read it.
  `resolution.tell_party_the_ending(instance, reader=)` sends it once, after the last step's
  text. Whoever starts what ends the run calls it: `resolve_group_node`, `satisfy_external_act`,
  `_grade_pending_deed` (a fight) and `run.begin_run` (a run whose first steps were already
  done). `reader` is the character whose own answer shows the text; they get no message. A
  caller that does not show the result passes `group_beat(..., shows_ending=False)`, as the
  scene's scenario read does. `fast_forward_external_acts` never sends it.
- **A mission several players share (#5780):** `services/multiplayer.py` owns who has answered
  a beat: `group_answers(instance, node)` returns a `GroupAnswers` (picked, voted, helped at
  this visit; `phase`, `is_done`), and help stands for the helper's pick and vote. The web
  payload's `members` (`GroupAnswer` each), `asks_reader` and `support_moves` come from it too
  (`answer_of`, `asks`, `takes_help_from`, #5786). `SupportMoveSerializer` sends a rumored move
  as its `rumor_text` alone; any other move carries its roll's card (`support.with_rolls`).
  Help given while the group picks takes a pick back; a helper who is not asked is refused a pick and a
  vote.
  `_presented_pick` is the one reading of what a player picked, for the vote, the roll, its
  line and the story. `resolution.lock_run` makes the second of two answers at the same moment
  wait and then find the beat resolved, or the run paused by the fight that the first one
  started. An act elsewhere (`satisfy_external_act`) takes the same lock. A choice that fails
  leaves nothing in memory, and an ENCOUNTER option finds its scene before it opens a room.
  `resolve_group_node(..., stories=, reader=)` tells every participant the text of what happened and
  hands it to the caller. `is_group_beat` / `play.refuse_group_beat` refuse one player's choice
  for the group. `resolution.move_to_node` is the one way a run reaches a node (snapshots for
  everybody, track counter reset); `enter_node` adds the external-act fast-forward.
  `resolution.finish_run` gives every part of an ending a choice reaches: the linked beat with
  its stakes, reward lines, renown. `resolution._apply_route_consequence` applies a route's
  consequence with or without dice. `report_mission` pays every deed of the run once, under a
  row lock; a random turn that comes up again on a later visit is the same reward to whoever was
  due it before, and a new one to a friend who joined since. A track that
  ends the run gives no route's rewards.
- **Presence pause (#1899, #5373):** `world.missions.services.play.settle_mission_pause(sheet,
  leaving_session=)` is the one rule for a pause that follows who is present. A run is
  `is_paused` while any participant is away and resumes once every participant is here. A
  participant is here when the account that plays the character (`current_player_of`: the
  borrower of a lent NPC, else the tenure holder) has a session other than the one just
  unpuppeted, whichever of its characters that session is on; one account counts once, and a
  character nobody plays is away. It settles every run any character that account plays is in.
  It is called from `Character.at_post_unpuppet` (when the last session leaves) and from the
  first-session entry step of `at_post_puppet`, so a reload does not leave a run paused. A run a scenario
  fight holds paused (a pending ENCOUNTER deed) is skipped; the fight's end lifts that.
  Fights and battles have a rule of their own (`players_away`, #5770): there the player has to be
  on a character seated in that fight. See `docs/architecture/combat-resolution-loop.md`.
- **ENCOUNTER option: objective-first (#3565, ADR-0258):** picking (or a group vote landing
  on) an ENCOUNTER option creates a `CombatEncounter` in the scene via the same service
  `RunBeatAction._run_encounter_beat` uses. An option with a room of its own
  (`spawns_instance`) holds the fight there and brings the whole party in (#5780). It spawns the option's authored
  `MissionOptionOpponentLine` roster (`world.combat.encounter_prep.spawn_opponent_lines`),
  pauses the run (`MissionInstance.is_paused`), and stamps the pending
  `MissionDeedRecord` on `CombatEncounter.scenario_deed` (SET_NULL) - never
  `story_beat`. `start_encounter_for_option`/`complete_encounter_for_option`
  (`world.missions.services.encounter_option`) mint the deed+fight and, on
  `ENCOUNTER_COMPLETED`, classify the encounter's (outcome, risk_level) via
  `classify_battle_outcome` + `EncounterOutcomeMapping` into a `CheckOutcome` tier and route
  it through `resolution._route_graded_outcome` exactly like a rolled CHECK. FLED and
  ABANDONED are tiers like any other here - the GM authors their routes, required content on
  the admin sentinel (#3444) alongside #3559's rows. `world.combat.beat_wiring
  .encounter_completed_beat_handler` branches on `encounter.scenario_deed_id` first: a
  scenario ENCOUNTER never touches the linked story beat, only the graph's eventual terminal
  does (a fight is incidental to the objective, never grades the beat by itself).
- **CONTEST option and track nodes - multi-stage scenes on the scenario graph, not a second
  engine (#3568, ADR-0265):** `OptionKind.CONTEST` resolves inside `resolve_option` exactly
  like an AUTHORED CHECK, except the target difficulty is `_contest_opposition(option)`
  alone (#5405): `compute_obstacle_rating(option.opposition_sheet.character,
  option.opposition_check_type, level_override=effective_combat_level
  (option.opposition_sheet))`. The opposition is an authored `CharacterSheet` (usually an
  NPC's), never a second roller, and the mission's level and the option's word play no part. `MissionOption.clean()`'s `_contest_errors` requires AUTHORED source,
  both check types, `opposition_sheet`, and forbids `branch_target` (a CONTEST is always a
  dice resolution, like a CHECK). A **track node** is a `MissionNode` with both
  `track_successes`/`track_failures` set (`is_track`): its CHECK/CONTEST options' routes may
  not set `target_node`/`is_random_set` (`MissionOptionRoute.clean()`) - "the track decides."
  `_route_graded_outcome` still applies the resolving route's per-tier consequence, then (when
  `node.is_track` and the option is CHECK/CONTEST) hands the graded deed to `_advance_track`
  instead of routing/terminating; `tier_is_success(outcome)` (`success_level >= 1`) decides
  which counter on the per-run `MissionTrackProgress` row increments. Reaching
  `track_successes` routes to `track_success_target` with `track_success_beat_outcome` (default
  SUCCESS); reaching `track_failures` routes to `track_failure_target` with
  `track_failure_beat_outcome` (default FAILURE); `_end_track` enters the target node when set,
  else calls `_finish_terminal(instance, beat_outcome=...)` for a null target. `move_to_node`
  resets a re-entered track's counter to 0/0. `MissionNode.clean()`'s `_validate_track` forbids
  a track node on `ConflictMode.JOINT` (each attempt would count once per participant, not
  once for the node) and forbids ENCOUNTER/EXTERNAL_ACT options on a track
  (`_track_node_kind_errors`) - a track's tier comes only from a CHECK or CONTEST deed.
  Presentation: `TrackView` (`successes`/`needed`/`failures`/`allowed`, counts only - no
  opposition sheet, no check type, no difficulty number) on `BeatView.track`/
  `GroupBeatView.track`, built by `services/play.py`'s `_track_view`; the web `BeatCard`/
  `GroupBeatCard` render it via the generic `frontend/src/components/ui/pips.tsx` `Pips`
  component (two rows: successes toward the threshold, failures toward theirs) rather than a
  bespoke scene-clock widget. `MissionNodeSerializer`/`MissionOptionSerializer`/
  `MissionOptionRouteSerializer` (`world.missions.serializers`) each gained a `validate()` that
  builds a probe model instance and calls its `clean()` - DRF's `ModelSerializer` skips
  `clean()` on `save()`, so without this a bad CONTEST/track row 500'd instead of 400'ing (the
  fix also closed two pre-existing gaps: `MissionOptionRoute.save()` never called `clean()` at
  all, and the node/option serializers hadn't mirrored their models' pre-#3568 kind-pairing
  invariants either).
- **Key services:** `services/resolution.py` (`resolve_option`, `enter_node`, `move_to_node` (resets
  `MissionTrackProgress` on track re-entry, #3568), `tier_is_success` (#3568 - whether a graded
  `CheckOutcome.success_level >= 1`), `_route_graded_outcome` - shared tier-routing tail for a
  rolled CHECK, a completed ENCOUNTER (#3565), and a track-node CHECK/CONTEST hand-off to
  `_advance_track` (#3568), `_advance_track`/`_end_track` (#3568 - count a track deed and route
  a threshold hit)), `services/run.py` (`start_scenario_for_scene(beat, scene)` - starts or
  rejoins the beat's scenario for the scene's whole party, #3565), `services/beat.py`
  (`beat_outcome_for_route`, `on_mission_complete_for_beat(instance, *, route=, option=,
  beat_outcome=)` - the mission→beat report-back seam, reads the resolving option's key and
  applies the `beat_outcome` rule before calling `stories.services.beats
  .record_scenario_outcome`, #3565; the `beat_outcome` keyword (#3568) overrides the derived
  outcome with a track node's authored terminal outcome - the route's graded tier, when any,
  still records as `outcome_tier`),
  `services/encounter_option.py` (`start_encounter_for_option`, `complete_encounter_for_option`,
  #3565), `services/play.py` (journal/beat presentation + `abandon_mission`), `services/report.py`
  (after-action payout + `ReportStyle`), `services/boards.py` (Notice Board preview-then-take; a take needs
  the board in the character's room and no running `MissionGiverCooldown`, #5034, and holds the
  giver's row, so two takes at once of a posting with a wait give one mission; a posting with no
  wait can be taken again, at once too),
  `services/opportunities.py` (here/nearby/your-orgs discovery; an organization's mission is
  listed only while `npc_would_offer` says its NPC would offer it), `services/multiplayer.py`
  (GROUP_VOTE/JOINT group beats), `services/rewards.py` (deed reward routing).
- **What two requests at once, or a fight, may do to a run:** abandoning, helping and answering
  an invitation read the run under `lock_run`, as a choice does. A group's pick, vote and help
  are written through `play._answering`, which holds that lock, refuses a run that has left the
  beat or that a fight holds, and has the phase of the vote read inside it. `move_to_node` drops
  the picks and votes of the node it leaves. While a fight holds the run, picks, votes and help are refused
  (help that was already on its way too) and
  an act outside the mission does not move it. A group's fight that cannot begin (no scene) when
  the window runs out leaves the beat open: a read says nothing, and a pick, vote or help saved
  after that is answered with the reason. The party is told a roll and a call on favor under
  the name on the group's card (`play._party_name`).
- **Court situational-perk scoping (#2536 slice 3, ADR-0153):** all six mission `perform_check`
  call sites — `resolution.py`'s `_resolve_challenge_check` + `resolve_option`'s AUTHORED CHECK
  branch, `support.py`'s `_roll_and_bank`, `report.py`'s `_run_embellish_check` /
  `_run_consequence_dodge_check` / `_apply_masked_deed_association` — thread a
  `SituationContext(mission=instance, ...)` via the shared `services/_situation.py
  .mission_situation_ctx(character, instance)` helper (hoisted out of the three call-site files
  where it was originally byte-for-byte duplicated), so a Court-scoped `VowSituationalPerk`
  (`mission_category`/`mission_template` scope columns) can fire on a mission check.
  `mission_situation_ctx` returns `None` when the character has no `CharacterSheet` — mirrors
  `checks.services._situational_perk_check_bonus`'s own sheet guard, so a checker without a
  sheet stays byte-identical to the pre-#2536 default.
- **Legend-Risk Floor (ADR-0107):** any `LEGEND_POINTS`-sink reward or legend-paying renown
  award requires the parent template's `risk_tier ≥ LEGEND_RISK_FLOOR_TIER` (4); enforced at
  `clean()`. See also the Co-Presence (Solo-Darkness) Guard entry in the missions
  `AGENT_GLOSSARY.md` for the broader solo-legend stance.
- **Report target required to pay out (#1753, #3040):** `report_to_role_for(instance)` —
  `MissionTemplate.report_to_role`, else the accepting `NPCServiceOffer.role` — decides
  whether a terminal run pauses at RESOLVED (awaiting a report) or jumps straight to COMPLETE
  with no payout (`_finish_terminal`, `services/resolution.py`). A trigger/environmental/board
  grant carries no `source_offer`, so its template must set `report_to_role` explicitly or its
  authored MONEY/RESONANCE/etc. lines are silently orphaned — the starter board's 3
  `MissionTemplate` rows (`world.seeds.game_content.missions`) and the Tutorial Chain's T1/T2
  (`world.seeds.game_content.tutorial`) all set it to the "Threshold Warden" `NPCRole`
  (co-located with both the board and the tutor Functionary in the canonical starting room);
  T4-T7 set it too for robustness against a non-offer grant (e.g. `staff_assign_mission`).
- **API:** `/api/missions/journal/` (+ `.../opportunities/`, `.../{id}/report/`,
  `.../{id}/tale/`, `.../{id}/invite/`, group-pick/vote/beat), `/api/missions/boards/<pk>/take/`.
  Authoring viewsets (`/api/missions/templates/`, `/api/missions/nodes/`,
  `/api/missions/options/`, `/api/missions/routes/`, ... - `world.missions.urls`) are
  `IsStaffOrScenarioOwner`-gated (#3565, see above), not `IsAdminUser` any more;
  `POST /api/beats/{id}/scenario/` (stories app) and `GET /api/scenes/{id}/scenario/`
  (scenes app) are the story-side authoring and play seams - see stories.md.
  `.../{id}/report/` request/response are typed (`MissionReportRequestSerializer`/
  `MissionReportResultSerializer`, #3040 — was raw dict access). The web Journal
  (`frontend/src/missions/pages/JournalPage.tsx`) surfaces a RESOLVED entry under its own
  "Awaiting report" section with a `ReportMissionDialog` offering all four `ReportStyle`
  choices; a co-location 400 renders inline verbatim rather than being pre-computed client-side.
- **Web front doors (#3044):** the three authored discovery surfaces are mouse-reachable in
  the room view, not just typed telnet commands. **Board:** `ObjectsList`
  (`frontend/src/game/components/room-panel/ObjectsList.tsx`) flags a row `is_mission_board`
  (a batched `MissionGiver.objects.filter(giver_kind=BOARD, is_active=True, target_id__in=...)`
  lookup added to `ObjectStateSerializer`/`RoomStatePayloadSerializer`,
  `flows/service_functions/serializers/room_state.py` — a board has no dedicated typeclass, so
  this can't be derived from the payload's existing fields) and offers "View Board", opening
  `MissionBoardDialog` (`frontend/src/missions/components/MissionBoardDialog.tsx`) over the
  pre-existing `GET .../boards/<pk>/postings/` + `POST .../take/` client (`getBoardPostings`/
  `takeBoardPosting`, previously dead code with zero consumers). **Examine:** `ObjectsList` rows
  expand on click and dispatch the `look` REGISTRY action (`{ref: {backend: 'registry',
  registry_key: 'look'}, kwargs: {target: <objectdb pk>}}`) through the same
  `dispatch_player_action` seam telnet's `CmdLook` uses, rendering the returned description
  inline. This closes a real gap found while wiring it: `LookAction.execute()`
  (`actions/definitions/perception.py`) renders through the flows-layer
  `BaseState.return_appearance`, which never touched the mission
  ENVIRONMENTAL_DETAIL/BOARD-rendering hook on `ObjectParent.at_examined`
  (`typeclasses/mixins.py`) — that hook only fires from the typeclass's OWN
  `return_appearance`, which nothing in the live look pipeline (telnet included) actually
  called. `LookAction.execute()` called `maybe_dispatch_on_examine` explicitly (`run_safely`,
  matching the mixin's own pattern) so examine-triggered mission dispatch worked from real play on
  BOTH surfaces for the first time, not just from tests that called the service directly — #3084
  later generalized this into `actions.definitions.examine_extras.gather_examine_extras`, the one
  aggregation seam for every examine-time display extra (see ADR-0213), and deleted the dead
  typeclass path entirely. Also
  added the precedented `_resolve_look_target` int-pk fallback (mirroring `_resolve_room`/
  `_resolve_identify_target`) since REST dispatch sends a raw int, never a pre-resolved
  `ObjectDB`. **NPC talk:** `Functionary` placements (class-1+ NPC givers — carry no `ObjectDB`
  of their own, so they can never appear in the room's `characters`/`objects` lists) surface as a
  new `npc_givers` room-state field (`role_id` + display name, room-scoped via
  `RoomProfile`/`get_room_profile`); `NpcGiversBlock`
  (`frontend/src/game/components/room-panel/NpcGiversBlock.tsx`) renders a "Talk" button per
  giver that mounts the pre-existing `NPCInteractionDialog` (previously only reachable from
  `OrgBooksPage`) — same dialog, no fork. The Opportunities tab is deliberately untouched
  (ADR-0094: it stays the map, never a door).
- **Telnet:** `CmdMission` (`commands/missions.py`) — forms over the sub-verb actions in
  `actions/definitions/mission_commands.py`, which call `services.play`; `mission`/`mission beat`/`mission resolve`/`mission report`/`mission take`/
  `mission invite`/`mission pick`/`mission vote`.
- **Integrates with:** `npc_services` (`NPCServiceOffer(kind=MISSION)`, Notice Board givers,
  Directed Summons via `OfferSummons`), `magic` (thread weaves, technique casts),
  `covenants` (covenant founding/induction; Layer 4 Court situational-perk scoping via
  `mission_situation_ctx`, #2536 slice 3), `predicates` (`availability_rule`/`rule_json`
  gating, `has_completed_mission` chain leaf), `mechanics` (Challenge-sourced options),
  `stakes contract engine` (`activate_stakes_for_instance`), `justice` (CRIME_WATCH sink).
- **Content pipeline (#2470):** `MissionTemplate`/`MissionNode`/`MissionOption` (+ authored `key`
  slug)/`MissionOptionRoute`/`MissionOptionRouteCandidate`/`MissionOptionRouteReward` (+ NK-only
  `sequence`, auto-assigned in `save()`)/`MissionRenownAward` (+ `sequence`) all carry
  `NaturalKeyMixin` and are in `core_management.content_export.CONTENT_MODELS` — the lore repo can
  author a mission graph as a fixture and install it via the ordinary export/import pipeline, same
  as any other content model. `checks.CheckType`/`checks.CheckCategory` joined the allowlist in the
  same change (needed for `MissionOption.authored_check_type` to round-trip). `checks.Consequence`
  remains un-keyed (documented gap). `npc_services.NPCServiceOffer` gained a `(role, label)` natural
  key in #3056: MISSION-kind offers (+ `MissionOfferDetails`, keyed on its O2O `offer`) are exported
  content, filtered to `kind="mission"` via `EXPORT_FILTERS`, with `source_beat`/`target_project`
  stripped via `EXPORT_FIELD_EXCLUSIONS`, so `MissionOptionRouteReward.followon_offer` round-trips
  by natural key; other offer kinds stay seeder-owned. The seeded Tutorial Chain is unaffected -
  it predates this pipeline and stays imperatively seeded.
- **Source:** `src/world/missions/`. Roadmap: `docs/roadmap/missions.md`.

### Currency & Org Economy (#923–#932, #930 active collection)
Ledger money (`transfer` is the single audited mutation point), org treasuries/books, and
the **active-collection income model** (ADR-0081): income never lands passively — each
`OrgIncomeStream` accrues its gross into an uncapped `uncollected_pool` weekly, and money
reaches the treasury only through a steward-summon collection dispatch whose Tax
Collection check band decides how much of the gathered aggregate arrives (graft leaks off
the *collected* amount; the catastrophic band loses the whole pool — collector-incident
encounter seam, combat domain). Obligations/withholding ride collection declarations, so
an idle org reaches stasis in both directions (loan interest still accrues — opted-in risk).

- **Models:** `CharacterPurse`, `OrganizationTreasury`, `CurrencyTransfer` (audit; each side snapshots
  `*_holder_kind` / `*_holder_name` on save, so deleting a character sheet or organization keeps
  its money history - the holder FKs go null, the snapshot stays, and `currency_transfer_not_void`
  reads the kinds, #4467),
  `OrgIncomeStream` (`uncollected_pool`, optional `area` FK — authored anchor for a future
  local order/crime difficulty modifier; optional `room_profile` FK and kind `TERRITORY`
  since #4060 — a held rung's base land value, gross recomputed at accrual), `IncomeDeclaration` (actual-vs-declared),
  `OrgEconomicsProfile` (`graft_pct`), `OrgObligation`, `DebtInstrument`, `Contract`,
  `Business`, `CharacterEmployment`, `DistinctionStartingGrant` (#4062 - per-distinction
  inheritance: `coppers` paid into the purse once at CG finalize by `apply_starting_grant`),
  `DistinctionPurseDrain` (#2613 — per-distinction weekly
  purse-drain config: `drain_percent`/`floor_coppers`; the "Somehow Always Broke" sidecar,
  in `currency` not `distinctions` per ADR-0010), `PurseDrainWeek` (#2613 — per-holder
  per-week baseline persisted between the `SNAPSHOT` and `DRAIN` cron bands + drain audit row)
- **Key functions (`world/currency/services.py`):** `transfer`, `lock_holders` (locks every purse
  and treasury money moves between, always in one order, so two people who pay each other at the
  same moment both pay; a caller with several payments in one transaction calls it first),
  `accrue_income_stream`
  (weekly pool growth), `collect_org_income` (the dispatch: check → band pct → graft →
  per-stream proportional landing), `improve_org_domain` (Domain Investment check → gross
  bump + graft crackdown), `process_income_stream(stream, amount)` (landing path),
  `settle_obligations` (run by the rollover's `obligations` phase, after `debt_service`, per org; declarations settle once, an unaffordable org retries next week, #4435), `run_weekly_economy` (Sunday rollover phases),
  `snapshot_purse_drains` / `run_purse_drains` (#2613 — the two-band Somehow Always Broke
  weekly drain: `SNAPSHOT` records each holder's opening balance before income, `DRAIN` empties
  the purse down to `opening − outflows` after upkeep, so only that week's income survives;
  ordered via `CronPhase`, ADR-0150),
  `withdraw_from_treasury(*, organization, persona, amount)` (#2540 — the discretionary-spend
  primitive: a `can_spend_treasury`-authorized member draws treasury→purse; the treasury→member
  outflow #930 never built. Action-driven, so inherently piloted-only; never automate it),
  `distribute_allowance(*, organization, surplus)` (#2540 — the non-discretionary allowance rail:
  a PLACEHOLDER `ALLOWANCE_SURPLUS_PCT` share of surplus auto-splits treasury→purse among *active
  piloted* members [account login within `ACTIVE_WEEK_LOGIN_DAYS`; pure NPCs excluded], the head
  cannot withhold it; the active-piloted member scan itself lives in the shared
  `_active_allowance_sheets(organization, cutoff)` helper, reused below),
  `distribute_material_allowance(*, organization, landed_by_category)` (#2540 slice 2, "the
  crafting draw" — the materials analogue of `distribute_allowance`: for each
  `(MaterialCategory, landed)` in `landed_by_category`, a PLACEHOLDER `MATERIALS_ALLOWANCE_PCT`
  share splits evenly across `_active_allowance_sheets`'s population into each member's
  `MaterialBucket` via `items.gems.buckets.credit_materials`; `OrgMaterialStock` [`select_for_update`]
  is debited by exactly the total actually credited [`per_member * member_count`, floor
  remainder stays in stock], capped at the stock's current value so a concurrent spend can
  never drive it negative — the cap recomputes `per_member` down rather than over-crediting. A
  category with nothing landed, or a missing stock row [shouldn't happen], is skipped. Returns
  `MaterialAllowanceResult(total_by_category, member_count)`),
  `collect_and_distribute(*, organization, character, success_level_override=None)` (#2540,
  ruled 2026-07-20 — THE distribution dispatch, both live call sites now wired: the active
  piloted collection (`npc_services.effects.run_collection`) and the route-graded mission
  landing (`tasking._land_route_collection`, which passes its own
  `success_level_override`) — collect → `service_debt_principal` [a mandatory PLACEHOLDER
  `DEBT_PRINCIPAL_GROSS_PCT` of GROSS toward debt principal, oldest first, diverting debts
  skipped, capped by treasury; a catastrophe funds no debt service; complements the weekly
  at-source ARREARS/interest withholding #927] → `distribute_allowance` on the post-debt
  remainder of what landed → `distribute_material_allowance` (#2540 slice 2) on
  `collection.landed_by_category` → `auto_sell_excess_materials` (#2540 slice 2, ALWAYS LAST —
  liquidates whatever `OrgMaterialStock` the allowance leg didn't already draw down) — each
  phase independently atomic; the coin remainder stays in the treasury, the materials remainder
  stays in `OrgMaterialStock`.
  `success_level_override` passes straight through to `collect_org_income` for a
  caller that already resolved the run's outcome elsewhere. Returns `DistributionResult`, which
  carries `material_allowance: MaterialAllowanceResult` alongside `allowance` and `auto_sold:
  int` (coppers minted to the treasury from the auto-sell leg, 0 when nothing sold)). Both entry
  points append one report line ("Raw materials went out to N members")
  only when `material_allowance.total_by_category` is non-empty.
  `auto_sell_excess_materials(*, organization)` (`world.currency.services`, #2540 slice 2;
  asking price #696 gap 6) - the org-level analogue of `market.sell_materials`: for each
  `OrgMaterialStock` row over the PLACEHOLDER `MATERIAL_AUTO_SELL_THRESHOLD`, sells
  `excess = value - threshold` at the row's house-set `asking_price_pct` (#696 gap 6 - the ONE
  liquidation path; the field defaults to the old fixed `MATERIAL_SALE_RATE_PCT` via
  `DEFAULT_ASKING_PRICE_PCT`, so an unpriced stock liquidates exactly as before; 0 means never
  sell) into the treasury, writing one SALE `OrgMaterialLedgerEntry` per category sold; rows
  read/debited under `select_for_update`, same locking discipline as the
  allowance leg since both debit the same stock table. A category whose excess rounds to zero
  coppers is left alone; each category liquidates independently. Called ONLY from the end of
  `collect_and_distribute` — never the weekly cron directly (ADR-0081/ADR-0234: automatic gain
  is not automatic).
- **Steward material grants + asking price (#696 gap 6):** `world.items.services.org_materials` -
  `grant_material_stock(*, organization, material_category, value, to_sheet, granted_by)` (the
  discretionary org-to-one-member sibling of the automatic allowance: gated on
  `houses.services.can_steward_org` [org leader OR `domain-steward` office holder - the org-level
  half of `can_administer_domain`, factored out], recipient must hold an active membership,
  stock debited under `select_for_update` [`InsufficientMaterialStock` when short], recipient's
  `MaterialBucket` credited via `credit_materials`, one GRANT `OrgMaterialLedgerEntry` written)
  and `set_asking_price(*, organization, material_category, pct, by)` (same gate; pct bounded
  0..PLACEHOLDER `MAX_ASKING_PRICE_PCT`; creates a zero-value stock row when the category has
  none yet). `OrgMaterialLedgerEntry` (`world.items.materials_models`: organization,
  material_category, kind GRANT/SALE, value, nullable `counterparty_sheet`, created_at) is the
  append-only audit rail - the `OrgVaultEvent` analogue for bulk material. Actions
  `GrantMaterialAction` (`grant_materials`) / `SetAskingPriceAction` (`set_asking_price`)
  (`actions/definitions/domains.py`); member-only read at
  `GET /api/currency/org-books/{org}/material-ledger/`.
- **Checks (#930):** Tax Collection / Household Command (presence + Leadership + Stewardship) and Domain
  Investment (intellect + Scholarship + Economics), seeded by the `governance` cluster
- **Collection difficulty (#696 item 1):** `_collection_target_difficulty` derives the Tax
  Collection check's target difficulty from local order/crime — worst-stop wins: for each
  stream with an authored `area`, `world.locations.services.area_order_difficulty(area, level)`
  (net pressure = area CRIME total − area ORDER total via `area_stat_total`, moving Normal at
  the level of the collector's scene with each point a tenth of a level, held between Trivial
  and Harrowing at that level, #5405; the derivation
  the steward's issue-time check shares, #696 gap 8), and the MAX across an org's streams
  is the run's difficulty. `collect_asset_income` and `improve_org_domain` roll Normal at
  the level of the collector's scene.
  PLACEHOLDER tuning — a tenth per point and worst-stop-wins are first guesses pending
  real turf-war stat magnitudes. `collect_org_income`'s `success_level_override` lets a
  caller that already resolved the run's outcome elsewhere (a mission's terminal grade, via
  `tasking.TaskOutcomeRoute.collection_success_level`) skip the check and band on that grade
  instead (#696 item 2) — see Tasking's `resolve_task_for_mission`.
- **Books surface:** `GET /api/currency/org-books/{org}/` (`OrgBooksViewSet`) — treasury,
  graft, income streams w/ pools + `uncollected_total`, debts, obligations, contributions,
  ledger; per-line summon affordances drive the npc_services interaction dialog
  (`frontend/src/org_books/`)
- **Vault-events surface (#2540):** `GET /api/currency/org-books/{org}/vault-events/`
  (`OrgBooksViewSet.vault_events`, `OrgVaultEventSerializer`) — read-only reader for the
  item vault's `OrgVaultEvent` audit rail (kind, item display name, actor persona name,
  `created_at`; newest first, capped at 50); same membership gate as the books
  (`_require_member_org` — visible to any active member, not just withdraw-authorized
  ones, since the audit trail is how embezzlement gets discovered)
- **Purse surface:** `GET /api/currency/purse/{character_id}/` (`CharacterPurseView`) —
  self-scoped `{balance}` coppers (vitals-view gating: staff or active tenure, else 404);
  lazy-creates the purse at zero. Feeds the web Status tab (`formatCoppers`) and
  `sheet/status` telnet section (#1446)
- **Physical currency (#1909):** ledger money can leave the books as a real, holdable
  `ItemInstance` — a coin cache or grand instrument, born physical (a materialized
  `game_object` in the minter's inventory) so it can be dropped/given/stowed/**stolen**
  like any other item. `Denomination.LOOSE` is the everyday-cash face (arbitrary
  `face_value`, no mint fee) alongside the six fixed grand-coin denominations (which do
  carry `MINT_FEE_PCT`, a deliberate sink, #923).
  - **Key functions:** `mint_loose_cache(*, amount, holder_sheet, from_purse=None,
    from_treasury=None) -> ItemInstance` (fee-free, arbitrary face value);
    `mint_instrument(*, denomination, holder_sheet, ...)` (fixed denomination + fee);
    both call `world.items.services.materialize.create_item_for_character`, which births
    the physical object. `redeem_instrument(*, instance, to_purse=None, to_treasury=None)`
    — fee-free deposit/redemption for *any* instrument (loose or grand); consumes the
    physical object (`game_object.delete()` CASCADEs the `ItemInstance` row;
    `OwnershipEvent` rows survive via `SET_NULL`, #1025 provenance) so a redeemed coin
    never lingers as a ghost item.
  - `parse_coppers(text) -> int | None` (`world.currency.constants`) — parses
    `"1g 2s 3c"`-style free text into coppers; `None` when the text isn't money. Used by
    telnet `CmdGive` to branch into `give_coins` and by the withdraw-coins grammar.
  - **Action keys:** `withdraw_coins` (mints a loose cache), `deposit_coins` (redeems any
    instrument), `give_coins` (coppers straight to a co-located recipient's purse) —
    `actions/definitions/currency.py`. Telnet: `withdraw coins <amount>` (via the existing
    `CmdWithdraw`), `deposit <item>` (`CmdDeposit`), `give <amount>` (via `CmdGive`,
    auto-detected through `parse_coppers`).
- **Golden Hares / favor tokens (#2428):** an org-issued deed token — a gold coin bearing
  a rabbit with emerald eyes, one Hare = one deed done for `issuing_organization`.
  Deliberately NOT coppers-denominated (a distinct instrument from `CurrencyInstrumentDetails`);
  tradeable as an ordinary item via existing give/trade (no market machinery). Deed-provenance
  is story-significant, so redemption never hard-deletes: `FavorTokenDetails` (`item_instance`
  OneToOne, `issuing_organization` FK, `provenance_note`, `minted_at`, `redeemed_at`) rows and
  their `ItemInstance` both survive redemption.
  - **Key functions:** `mint_favor_token(org, recipient_character, *, provenance_note) ->
    FavorTokenDetails` (mirrors the coin-mint item-creation shape, no ledger transfer/fee);
    `redeem_favor_token(token, *, redeemer_org) -> None` — only the issuing org may redeem its
    own Hare; soft-disposes the item (stamps `ItemInstance.destroyed_at`, relocates the
    game_object out of play, logs a CONSUMED `OwnershipEvent`) rather than hard-deleting it,
    mirroring the items app's provenance-preserving soft-delete norm
    (`consume_item_charges`'s preserve branch / `forfeit_item_instance`), not
    `redeem_instrument`'s hard-delete.
  - Substrate for the tradition-sponsorship cluster (#2428/#2440/#2441/#2442): Academy
    training costs a Hare; sponsorship is a Hare spent on the Prospect's behalf at CG.
  - **Minting hook (Task 4, #2428):** `GMAwardAction` (`gm_award_progression`, see the
    GM Adjudication Toolkit entry below) gains `award_type="favor_token"` — thin over
    `mint_favor_token`, resolving `org_ref` (pk-or-name) against `societies.Organization`
    and requiring a non-empty `description` (becomes the token's `provenance_note`).
    Same JUNIOR-tier GM-fiat trust bar as the existing `xp`/`development` award types.
    Missions have an authored per-route reward surface (`MissionOptionRouteReward` /
    `DeedRewardSink`), but no sink resolves to an `Organization` today and adding one
    (`FAVOR_TOKEN` sink + an org FK on the reward template) is a schema change — out of
    scope here. Until that lands, mission-triggered Hares are GM-tool + authored-content
    driven (a GM hands one out via this action mid-scene), not an automatic completion
    payout.
- **Source:** `src/world/currency/`

### Predicates (shared rule engine)
Structural rule-tree evaluator + leaf-resolver registry. Consumers: missions
(`MissionTemplate.availability_rule`, `MissionOption.rule_json`), npc_services
(`NPCServiceOffer.eligibility_rule`). (`distinctions.DistinctionPrerequisite`, an
earlier consumer, was retired #3675 -- distinctions are offered by CG chapter now,
never gated by a prerequisite rule tree.)

- **Module:** `src/world/predicates/predicates.py` (no models — pure Python)
- **Key entry points:** `evaluate(rule: dict, ctx: PredicateContext) -> bool`,
  `CharacterPredicateContext(character, presented_persona=None)` (concrete context),
  `LEAF_RESOLVERS: dict[str, Callable]` (registered leaf names)
- **Leaves shipped:** `has_distinction`, `has_achievement`, `has_condition`, `has_capability`,
  `has_thread`, `min_thread_level`, `min_trait`, `has_skill`, `min_character_level`,
  `has_completed_mission`, `has_codex_entry`, `has_resonance`, `min_npc_standing`,
  `has_item`, `is_member_of_org`, `is_member_of_society`, `min_org_rank`,
  `min_org_reputation`, `min_resonance_level`, `min_society_standing`, `has_species`,
  `has_upbringing`, and (#4361) `max_org_reputation`, `max_society_standing`,
  `associated_with_org`, `associated_with_society` (association lives in
  `world/societies/association.py`). `catalog.leaf_catalog()` is the one palette the
  mission studio endpoint and the admin predicate widget serve; tier params carry `choices`.
  `describe.explain_leaf_for_staff` gives staff the hidden tier or tie behind a match.
- **Extension:** add a leaf by writing `_resolve_*(ctx, **params) -> bool` and registering
  it in `LEAF_RESOLVERS`. Persona-aware resolvers read `ctx.presented_persona`; sheet-keyed
  resolvers walk `ctx.sheet`; legacy ObjectDB-keyed resolvers walk `ctx.character`.
- **Source:** `src/world/predicates/`

### Projects (delayed multi-tick endeavors)
Project framework: kind-discriminated long-running endeavors with contributions and
outcome rolls. Kinds: BUILDING_CONSTRUCTION, ROOM_FEATURE_PROGRESSION, RESEARCH,
RANSOM (#1500), and PROPAGANDA (#1621 — the money→prestige sink; the only kind whose
completion fires a renown award; details/handler owned by `world.societies`, mirroring
captivity's RANSOM ownership).

- **Models:** `Project` (kind discriminator + status + completion_mode), `Contribution`
  (per-actor per-project contribution log; privacy-aware; `contribution_method` FK on
  CHECK rows), `ContributionMethod` (#1574 — admin-authorable, per-`ProjectKind`
  check-based method: `check_type` + `ap_cost` + `progress_on_success`), per-kind details
  models (`BuildingConstructionDetails`, `RoomFeatureProgressionDetails`)
- **Constants:** `ProjectKind`, `ProjectStatus`, `CompletionMode`, `ContributionKind`
  (AP/MONEY/ITEM/CHECK/**MISSION** — #2045 adds MISSION for mission→project payouts),
  `ContributionPrivacy`
- **`open_project` opens every project (#5350, #5685):** a system that starts a project calls
  `open_project(kind=, owner_persona=, lasts=, threshold_target=, description=)` and then creates the kind's details row. Never call `Project.objects.create`
  for one: `Project.status` defaults to PLANNING, while `add_contribution` and
  `scan_active_projects` handle ACTIVE only, so such a project can be neither funded nor
  finished. `open_project` sets the status, `started_at` and `time_limit` (now plus `lasts`)
  and accepts none of them. The kind decides the completion mode: a new kind that is graded at
  its time limit goes into `TIERED_PERIOD_KINDS` (`world/projects/constants.py`). `threshold_target` must be given; `None` is for a TIERED_PERIOD
  project with no target, and is refused for a SINGLE_THRESHOLD one. The one exception is `staff_install_feature`
  (`world/room_features/services.py`), which records a staff install as a COMPLETED project.
- **Contribution surface (#1574):** `donate_to_project` (money → progress at 1/100c),
  `contribute_check_to_project` (spends a method's AP, rolls its check, advances on
  success), `set_contribution_story`. Telnet `CmdProject` (`+project`, `project/donate`,
  `project/check`, `project/story`); web via `DonateToProjectAction` /
  `CheckContributeAction` / `StoryContributeAction`.
- **Instant-completion kinds (#1500):** `register_instant_completion_kind` marks a kind
  (RANSOM, PROPAGANDA) that resolves the moment its threshold is funded —
  `maybe_complete_immediately` fires the kind handler post-contribution instead of
  waiting for the cron resolver. Every other SINGLE_THRESHOLD kind is finalized by
  `scan_active_projects` in the tick that completes it (#4325): target met resolves
  with the canonical "Success" `CheckOutcome`, time limit lapsed with the target unmet
  with "Failure", through `resolve_project`; projects already stranded in RESOLVING are
  recovered on the next tick. `register_kind_handler(..., success_only=True)` marks a
  handler that ignores the tier (buildings, ships, room features, ransom, item
  refinement, org capability), so it never runs for a failure.
- **Expiry-only kinds (#4333):** `register_expiry_only_kind` marks a SINGLE_THRESHOLD kind
  (PLEDGE) that is completion-ready only when its time limit passes, never when its
  threshold is met: its own closing act (a pledge's closing rite) resolves it, by setting
  RESOLVING and calling `resolve_project` itself. `is_expiry_only_kind`; the registry is in
  `snapshot_registries` / `restore_registries`.
- **Propaganda campaigns (#1621):** `PropagandaCampaignTier` + `PropagandaDetails`
  (both inherit `RenownAwardConfig`; live in `world/societies/models.py`),
  `launch_propaganda_campaign` / `resolve_propaganda_project`
  (`world/societies/propaganda.py`; registered at societies app-ready). The handler
  fires `fire_renown_award` for `owner_persona` exactly once (`renown_fired` guard),
  only if the threshold was reached — under-funded deadline resolutions award nothing
  and refund nothing. `LaunchPropagandaCampaignAction`
  (key `"launch_propaganda_campaign"`); telnet `project/launch <tier>=<name>` (bare
  form lists active scales). Seeds: `propaganda` cluster (3 PLACEHOLDER tiers).
- **Stat definitions:** Project achievement stats are created lazily on first
  contribution (same pattern as combat achievement counters)
- **PROJECT_CONTRIBUTION resonance payout (#2038):** `ProjectKindResonanceAward`
  (per-`ProjectKind` opt-in: `kind` unique, `resonance_award_amount`; missing
  row/amount 0 = no payout) + `_maybe_grant_project_contribution_resonance`,
  called at the end of `add_contribution` for every `ContributionKind`. Grants
  `Project.resonance` via `grant_resonance(..., source=GainSource.PROJECT_CONTRIBUTION)`
  (see "Resonance Gain Surfaces" in [magic.md](magic.md)); exception-guarded (a
  payout failure never rolls back the contribution) and uncapped (repeat
  contributions each grant again). Seeded via `ensure_project_kind_resonance_awards`
  (`world/projects/seeds.py`, `project_resonance` cluster) — only
  `ORGANIZATION_CAPABILITY` opts in today, at +5.
- **Cross-app dependencies:** `world.scenes.Persona`, `societies.Organization`
- **Source:** `src/world/projects/`

### Captivity (held characters + crowdfundable ransom)
A character can be held captive (#931): captured into an instanced cell by an NPC
captor org, freed by escape, rescue, ransom, or release. #1500 reframes ransom as a
**crowdfundable RANSOM Project** standing in the cell.

- **Models:** `Captivity` (captive + cell + captor_organization + status; `ransom_project`
  FK → the crowdfundable RANSOM Project #1500 — the single ransom route since the
  org-treasury Contract path was retired), `CaptivityConfig` (singleton authored
  cell/clue/mission defaults)
- **Constants:** `CaptivityStatus` (HELD / ESCAPED / RESCUED / RANSOMED / RELEASED)
- **Ransom-as-project (#1500):** `demand_ransom_project` (GM surface creates the RANSOM
  project in the cell), `resolve_ransom_project` (kind handler — frees the captive on full
  funding via `resolve_captivity(RANSOMED)`; idempotent). Anyone pays via the generic
  `project/donate`; the cell-room appearance shows a red OOC captive-status banner. GM
  demand surfaces: telnet `CmdDemandRansom` (staff) + web `DemandRansomView`
  (`POST /api/gm/demand-ransom/`, `IsGMOrStaff`), both converging on `demand_ransom_project`.
- **Other services (`world.captivity.services`):** `capture_character` / `capture_party`,
  `resolve_captivity`, `rescue_captive`, `escape_captivity`
- **Integrates with:** projects (RANSOM kind + instant-completion), missions
  (escape/rescue loops), clues (rescue-clue planting), instances (the cell),
  the `LookAction` examine-extras seam (captive banner — ADR-0213)
- **Source:** `src/world/captivity/`

### Buildings (Permits + Construction + Materials)
Plan 3 (#668). Permits authorize **(ward × kind)** building construction via the
unified NPCServiceOffer PERMIT effect handler. Buildings spawn from completed
`BUILDING_CONSTRUCTION` Projects with materials snapshotted onto the building.

- **Models:** `BuildingKind` (open catalog with 9 non-exclusive flags: residential/
  commercial/fortified/occult/maritime/agrarian/aerial/subterranean/secret),
  `BuildingSizeTier` (#670: `tier` → `space_budget` lookup, PLACEHOLDER seeded
  Hut 50 → Citadel 5000), `Building` (decorates an Area at level BUILDING;
  `target_size`, `target_grandeur`, `space_budget`, `entry_room` FK →
  RoomProfile; `fortification_level` — persistent defense investment, #1713,
  capped at `MAX_FORTIFICATION_LEVEL`), `BuildingMaterial`
  (per-building snapshot of materials used at construction), `MaterialLoreEffect`
  (per-template special properties — godswar stone → resonance_amp etc.; zero
  rows shipped; content-authored via the `MaterialLoreEffectAdmin` Django admin
  registration, #695), `BuildingPermitDetails` (persona-scoped permit
  holder, building_kind + approved_wards M2M), `BuildingConstructionDetails`
  (Project per-kind payload for BUILDING_CONSTRUCTION),
  `BuildingExtensionDetails` (#670: BUILDING_EXTENSION payload — `added_budget`,
  `applied_at` idempotency marker), `InteriorDesignDetails` (#670:
  INTERIOR_DESIGN payload — `template` FK ProjectTemplate, `building`, nullable
  `room` target, `applied_at`), `FortificationUpgradeDetails` (#1713:
  FORTIFICATION_UPGRADE payload — `building`, `target_level`, `applied_at`
  idempotency marker; monotonic max-set on completion, not additive),
  `BuildingRenovationDetails` (#1858: BUILDING_RENOVATION payload — `building`,
  `target_kind` FK BuildingKind, `applied_at` idempotency marker; re-points
  `Building.kind` to a different catalog kind on completion, set-once — does
  not mutate per-building flags, which are catalog-level per the glossary).
- **Key functions** (`world.buildings.services`):
  - `issue_permit(offer, persona) -> EffectResult` — real PERMIT effect handler
    (replaces Plan 2's stub; registered via `world.buildings.apps.ready()`)
  - `validate_permit_site(permit_details, site_room, acting_persona, target_size) -> ValidationResult`
    — raises typed `PermitValidationError` subclasses with `user_message`
  - `activate_permit(permit_details, site_room, acting_persona, target_size, target_grandeur) -> Project`
    — consumes the permit, spawns the construction project
  - `complete_building_construction(project) -> Building` — runs at project completion;
    spawns Building, snapshots materials, deletes consumed instances, and hands the
    building to the project's owner (`hand_over_building`)
  - `set_building_owner(building, persona)` (`world.buildings.handover_services`) writes `Building.owner_persona` and
    counts the prestige of the earlier and the new owner again; an estate uses it too
  - `hand_over_building(building, persona, *, notes)` (`world.buildings.handover_services`,
    #5766) — the one place a character is given a building, whether granted, built or
    bought: the deed (`transfer_ownership` of the area) and `Building.owner_persona` move
    together, then `open_way_in(building)` makes an exit pair between a street of the ward
    and `entry_room`, unless an exit already leads in. A street is an outdoor, public,
    published room of the ward's areas, outside any building (the ward's own rooms first,
    then the oldest). The street's exit is named after the `BuildingKind`, numbered when
    the name is taken ("House", "House 2"); the way back is "out". A ward with no street
    leaves the house waiting: `open_waiting_ways_in(area)`, called when staff publish, edit,
    move or remove a room or put an area under another, opens every owned building around
    `area` that no exit leads into. In a building, `expel` shows a guest through an exit
    that leaves it before any other
  - `contribution_value_for_construction(contribution) -> int` — material/money
    value formula (materials ~110% baseline, lore-bearing materials scale by
    `lore_value`)
- **Fortification investment** (`world.buildings.fortification_services`, #1713):
  `start_fortification_upgrade(persona, building, target_level) -> Project` — opens
  a FORTIFICATION_UPGRADE Project (raises `FortificationLevelExceedsMaximumError` if
  `target_level` isn't strictly greater than the current level or exceeds
  `MAX_FORTIFICATION_LEVEL`); `complete_fortification_upgrade(project)` — kind
  handler, monotonic `max(current, target_level)` set on `Building.fortification_level`
  so completion order never regresses it. Consumed by `world.battles.services
  .create_fortification`, which snapshots the level once into a new `Fortification`'s
  `max_integrity` — see [battles.md](battles.md#sieges-1713).
- **Building renovation** (`world.buildings.renovation_services`, #1858):
  `start_building_renovation(persona, building, target_kind) -> Project` — opens
  a BUILDING_RENOVATION Project (owner-gated; raises `RoomBuildError` for a
  no-op reassignment to the building's current kind);
  `complete_building_renovation(project)` — kind handler, re-points
  `Building.kind` to the target catalog `BuildingKind` exactly once via the
  `applied_at` marker. Flags stay catalog-level per the glossary — a renovation
  swaps the catalog row, it does not mutate per-building flags. Slice #1 of
  epic #673 (future ProjectKind values).
- **Condition tiers & upkeep (#1930, ADR-0093):** `Building.condition_tier`
  (`ConditionTier` IntegerChoices ladder Decayed…**Excellent**…Immaculate) +
  `condition_since` / `upkeep_arrears` (capped) / `ultra_upkeep` /
  `mothballed_at` / building-scoped `consecutive_missed_upkeep` +
  `consecutive_paid_upkeep`. Weekly cron `buildings.weekly_upkeep`
  (`upkeep_services.apply_weekly_upkeep_all_buildings`, walks ALL buildings):
  paid weeks hold Excellent (one-tier regain per `REGAIN_WEEKS_PER_TIER` below
  it); misses accrue arrears capped at `ARREARS_CAP_WEEKS ×` weekly cost, then
  slide one tier per `SLIP_WEEKS_PER_TIER` past `GRACE_MISSES` (floor DECAYED —
  **polish/feature rows are never mutated by nonpayment**; the #676 decay +
  restoration machinery is deleted). Above-Excellent tiers dwell-decay
  (`ABOVE_NORMAL_DWELL_DAYS`); Immaculate holds only via the ultra-upkeep
  premium. `set_condition_tier` is the single tier write path (stamps + fires
  the prestige recompute). Prestige: `recompute_persona_prestige_from_dwellings`
  step-multiplies each building-derived component by
  `CONDITION_PRESTIGE_MULTIPLIER[tier]` (5%–200%; home-room polish follows the
  containing building's tier). Recovery (`condition_services`, purse sinks):
  `settle_upkeep_arrears`, `refurbish_building` (to Excellent;
  arrears-settled gate; "refurbish" ≠ the kind-swap "renovation"),
  `set_ultra_upkeep`; `ConditionServiceError.user_message` on refusals.
  **Grand Preparation is a project** (Apostate 2026-07-06): the
  `BUILDING_PREPARATION` kind + `BuildingPreparationDetails`
  (`start_building_preparation` / `complete_building_preparation`, registered
  kind handler) — threshold = `PREPARE_COST_PERCENT_OF_PRESTIGE` (25%/50%) ×
  `building_prestige_base(building)` (BuildingPolish + style bonus; also the
  recompute input), floored per `PREPARE_COST_FLOOR_COPPERS` × target_size;
  created ACTIVE (ransom precedent) and funded via `project/donate`
  (1 progress/100c) or sped by the AP "Direct the Household"
  `ContributionMethod` (Household Command check; seeded by
  `ensure_preparation_contribution_method`, cluster `building_condition`);
  an underfunded time-limit lapse fizzles (tier applied only when the
  threshold was met).
  Mothballing (`mothball_services`, weekly cron `buildings.mothball_sweep`):
  owner decay-tier ≥ LONG_INACTIVE hides the building's rooms
  (`RoomProfile.is_public` snapshotted per-room in `MothballedRoomState`) and
  freezes accrual; return restores with zeroed misses, no back-billing. The
  renown payload's `owned_dwellings` carries only the public
  `condition_label`; arrears/misses/ultra state are owner-only via the action
  family.
- **Space budget (#670, ADR-0075):** `Building.space_budget` snapshots
  `BuildingSizeTier[target_size]` at construction; rooms spend their
  `RoomSizeTier` units (`evennia_extensions`) from it. Replaces the old
  `max_rooms = rooms_per_size_tier × target_size` flat count — rooms trade
  count for grandeur freely. Rooms within budget are instant/free;
  `BUILDING_EXTENSION` grows the budget via the contribution pipe.
- **Room Builder** (`world.buildings.room_services`, #670):
  - `dig_room(persona, from_room, direction, name, description="", like=None, size=None)`
    — stub creation (direction + name only), exit pair with standard aliases,
    cosmetic grid coords (never block creation), `like=` exemplar copy
  - `resize_room(persona, room, size)` / `remove_room(persona, room)` (guards:
    entry room, installed feature, active design project, graph connectivity;
    deletes the room's exits both ways, then evicts tenants + contents to
    `entry_room`; #3657 tranche 19: the exits had moved with the contents, an
    exit being one, and outlived the room in the entry hall)
  - `link_rooms` / `unlink_rooms` (connectivity-guarded, the last way in from outside
    included, #5766) / `rename_exit`. These two and `dig_room` refuse a name or alias that
    another exit of the room already has
  - `place_room(persona, room, grid_x, grid_y, floor=None)` (#670 PR2) —
    cosmetic map re-placement (web canvas drag); only guard is cell collision
  - `space_used(building)` / `space_remaining(building)` / `building_for_room(room)`
    / `building_exits(building)`
  - `start_building_extension(persona, building, added_budget)` +
    `complete_building_extension` handler; `commission_decoration(persona,
    building, template, room=None)` + `complete_interior_design` handler —
    finally drives the polish machinery (`apply_project_completion` /
    `apply_room_polish_delta`)
  - `render_building_map(building, floor=0)` (`world.buildings.map_render`) —
    telnet ASCII floor map (budget header, connectors, unplaced list)
- **Actions:** `ActivatePermitAction` (in `src/actions/definitions/items.py`);
  the #670 builder family in `src/actions/definitions/locations.py` —
  `dig_room`, `resize_room`, `remove_room`, `link_rooms`, `unlink_rooms`,
  `rename_exit`, `place_room`, `assign_room_tenant`, `end_room_tenancy`,
  `set_primary_home`, `commission_decoration`, `start_building_extension`,
  plus the #1930 condition family `settle_building_arrears`,
  `refurbish_building`, `prepare_building`, `toggle_ultra_upkeep` (bare
  invocation prints the owner-only condition/arrears status; `confirm` pays) —
  gated on owner-or-trustee (`IsRoomTrusteePrerequisite`, #5829) except the four
  upkeep verbs and `set_building_style`, which are the owner's (`IsRoomOwnerPrerequisite`),
  and home/grant (`IsRoomTenantPrerequisite`)/tenancy-end. Structural actions accept an
  explicit `room_id` anchor (+ `to_room_id`/`exit_id`) so the web canvas can
  operate building-wide; the prerequisite gates on the resolved room (#670 PR2).
  Telnet: the `room` family (`CmdRoom`, aliases `build`/`manageroom`).
- **REST API (#670 PR2, `world/buildings/{serializers,views,urls}.py`, mounted
  at `/api/buildings/`):** `manager/<building_id>/` (owner-or-trustee manager
  payload — rooms w/ sizes+grid+tenancies+`may_appoint_trustee`, exits, budget, floors;
  pinned at 12 queries), `manager/for-room/<room_id>/` (RoomPanel resolver: `building_id`,
  `is_owner`, `is_tenant`, `can_manage` (owner or trustee of the entry room),
  `is_primary_home_here` — ids/booleans only),
  `room-size-tiers/` + `decoration-templates/` ReadOnly catalogs. Viewer =
  `?character_id=` validated via `RosterEntry.objects.for_account` →
  `active_persona_for_sheet`. Writes go through action dispatch, never REST.
- **Web builder** (`frontend/src/buildings/`, #670 PR2): `BuildingBuilderDialog`
  (mounted from RoomPanel "Manage Building"; full-screen, keeps the game
  websocket alive), React Flow `BuilderCanvas` (grid rooms, ghost-cell digs,
  drag → `place_room`, exit-pair edges), `RoomDetailPanel` (identity/size/
  exits/tenants/remove), Dig/Decoration/Extension dialogs, `BudgetMeter`;
  tenants get "Set as Home" on RoomPanel (`set_primary_home`).
- **Architectural style tiers (#1469):** `ArchitecturalStyle.is_default` /
  `prestige_bonus` / `cost_multiplier` (PLACEHOLDER magnitudes; cost charging
  awaits the economy pass). Throwback (non-default) styles gate on codex
  knowledge of `codex_subject` — `can_build_style(persona, style)`
  (`world/buildings/services.py`); unlocked via the clue→RESEARCH pipeline
  (ADR-0079). `SetBuildingStyleAction` (key `set_building_style`, owner-gated,
  `room_id` anchor) is the player verb; telnet `room/style <name>`. Owned home
  building's style adds `prestige_bonus` in
  `recompute_persona_prestige_from_dwellings`. Seeds:
  `ensure_architectural_styles()` (2 default + 2 discoverable PLACEHOLDER rows
  w/ codex subjects/entries/clues).
- **Comfort fixtures + owner build-HUD (#1514 close-out):**
  `PlaceFixtureAction`/`RemoveFixtureAction` (keys `place_room_fixture` /
  `remove_room_fixture`, owner or trustee, `room_id` anchor; telnet `room/fixture` /
  `room/removefixture`) — the first production callers of
  `place_decoration`/`remove_decoration`. `ensure_decoration_kinds()` seeds 3
  PLACEHOLDER kinds. HUD read: `GET
  /api/buildings/manager/room/<room_id>/comfort/` (owner or trustee) — enclosure,
  comfort level/points/amenity, per-axis pressure/mitigation/net
  (`world.locations.services.room_exposure_breakdown`), placed fixtures, and
  the kinds catalog; rendered by `ComfortSection` in the web builder's room
  panel.
- **Predicate leaf:** `has_item` (persona-scoped) registered with the
  `building_permit` dispatch entry — checks if a persona holds an unconsumed
  building permit.
- **Seeding:** `ensure_plan_3_seeds()` in `world.buildings.seeds` (get-or-create
  the BuildingPermit ItemTemplate + House BuildingKind + wires House onto
  Builders Guild Clerk PERMIT offers). NOT a committed fixture (per #683).
- **Out of scope, filed as followups:** BuildingKind catalog expansion (#694),
  MaterialLoreEffect catalog content — authoring surface shipped in #695;
  ongoing staff content authoring, not a code task — Building → Neighborhood →
  Domain progression (#696), BUILDING_RENOVATION / BUILDING_UPGRADE project kinds
  (#673; EXTENSION + INTERIOR_DESIGN shipped with #670).
- **Cross-app dependencies:** `world.areas` (Area + AreaClosure + ward fields),
  `world.items` (ItemTemplate + ItemInstance + OwnershipEvent + `lore_value`),
  `world.projects` (Project + Contribution), `world.npc_services` (NPCRole +
  NPCServiceOffer + PermitOfferDetails), `world.scenes` (Persona), `world.predicates`
  (`has_item` leaf dispatch); `world.battles` reads `Building.fortification_level`
  (`Fortification.building` FK, #1713) but this app never imports `world.battles` —
  the dependency runs one-way, buildings→battles direction avoided (FK direction
  specific→general, ADR-0010).
- **Source:** `src/world/buildings/`
- **Property grants (generic "hand a persona an already-existing Building"
  primitive):** `PropertyGrantProfile` (catalog: `building_kind`, nullable
  `ward_area` — falls back to a shared placeholder Ward Area, lazily created;
  `initial_condition_tier`; nullable `activation_target_tier` — unset means
  the grant is already active, set means it starts upkeep-exempt and needs a
  `BUILDING_ACTIVATION` project; `activation_cost_floor_coppers`),
  `BuildingActivationDetails` (per-project payload: `building`, snapshotted
  `target_tier`, `applied_at` idempotency marker). `Building` gains
  `granted_via_profile` / `property_granted_at` / `property_activated_at`.
  Not content-specific — `character_creation.Beginnings.property_grant_profile`
  is the only current caller (via `finalize_character`), but
  `grant_property_house` is callable from anywhere (a future GM/story grant
  needs no new plumbing). **Key functions**
  (`world.buildings.property_grant_services`): `grant_property_house(persona,
  profile) -> Building` (creates the Area/Building/entry-room shape
  `complete_building_construction` produces, minus the permit/project, and ends in
  the same `hand_over_building`),
  `start_building_activation(*, persona, building) -> Project` (owner or trustee,
  `BUILDING_ACTIVATION` kind, `SINGLE_THRESHOLD`, cost = `profile.
  activation_cost_floor_coppers × building.target_size`), `complete_building_
  activation(project, outcome_tier=None)` (kind handler — sets
  `condition_tier` to the snapshotted target, stamps `property_activated_at`,
  idempotent via `applied_at`). Weekly upkeep (`apply_weekly_upkeep_for_
  building`) exempts a granted-not-activated building the same way it exempts
  a mothballed one; `refurbish_building` refuses on one (typed
  `ConditionServiceError`) — the first-time bring-to-life arc is deliberately
  the `BUILDING_ACTIVATION` project, not the instant purse-priced refurbish
  path. Action: `StartBuildingActivationAction` (`"start_building_activation"`,
  owner or trustee via `IsRoomTrusteePrerequisite`). Dev seed: `world.buildings.seeds.ensure_placeholder_
  property_grant_profile` (cluster `"property_grants"`) — a generic
  placeholder profile/kind so the feature is exercisable before real content
  wires a `Beginnings` row at it.
- **Building purchase, priced decoration & the crafted-furniture seam (#2991):** the
  real coin front door onto `LocationOwnership`, alongside the CG-only
  `grant_property_house` freebie above. `BuildingListing` (O2O → `Building`,
  `price_coppers`, nullable `organization` treasury FK — falls back to a shared
  placeholder ward-office org, `is_available` / `sold_to_persona` / `sold_at`) mirrors
  `WareListing`'s shape at building scope; MVP inventory is staff/content-curated
  (player-to-player resale is a deferred follow-up once this loop is proven — reuse
  `WareListing`/`purchase_ware` when it lands). **Key function**
  (`world.buildings.services`): `purchase_building(*, persona, listing) -> BuildingListing`
  — validates `is_available`, debits the buyer's purse into the listing's (or the
  placeholder) treasury via `transfer()`, calls `hand_over_building` (above; ends any
  prior active `LocationOwnership`, cascades most-specific-wins to every room, and moves
  `Building.owner_persona`, which `upkeep_services`/`polish_services` read), flips the
  listing sold. Raises typed `BuildingPurchaseError`.
  Action: `PurchaseBuildingAction` (key `purchase_building`, `target_type=SELF`, kwarg
  `listing_id`, gated only by `HasCharacterSheetPrerequisite` — funds/availability are
  checked service-side). Dev seed: `ensure_placeholder_building_listing` (cluster
  `"building_listings"`) — a schema-exercising placeholder Building + listing.
  **Priced decoration placement:** `DecorationKind.cost_coppers` (PLACEHOLDER, default 0
  — the pre-#2991 seeded catalog stays free); `place_decoration` gains `buyer_persona`/
  `item_instance` kwargs and charges `cost_coppers` via `transfer()` before creating the
  `RoomDecoration` row (no partial placement on insufficient funds); raises
  `DecorationPlacementError`. `PlaceFixtureAction` passes the caller's persona and an
  optional `item_instance_id` kwarg through; its success message carries the charged
  amount. **Crafted-furniture seam (Ratified amendment, riding ADR-0192 — not a parallel
  furniture path, no new recipe machinery, recipe content stays lore-repo authored):**
  `DecorationKind.crafted_item_template` (nullable FK → `items.ItemTemplate`) marks a
  kind as crafted-economy furniture; `RoomDecoration.source_item_instance` (nullable O2O
  → `items.ItemInstance`) anchors the specific placed piece. `crafted_decoration_amenity
  (kind, quality_tier) -> int` is the ADR-0192 mapping — `round(kind.amenity *
  quality_tier.stat_multiplier)`, falling back to the flat `amenity` when
  `quality_tier is None` — applied automatically by `_materialize_decoration` whenever a
  placement carries a `source_item_instance`. `place_decoration` validates the held
  instance matches the kind's template and isn't already placed elsewhere. **Room-state
  legibility:** `flows.service_functions.serializers.room_state` gains additive
  `decorations: list[str]` (ordered `RoomDecoration.kind.name` by `placed_at`) and
  `comfort_level: int` (bare `comfort_level(room)`, no per-character offset) fields —
  makes decor/comfort visible where scenes already read the room, without touching the
  room's authored `desc` or `comfort_summary`. **Deferred:** player-to-player building
  resale, comfort-flex/decor-driven prestige (#1522's natural next consumer — the
  room-state field above is the read hook, not the prestige math), rent/tenancy pricing.

### Ships (#1832)
Persistent upgrades + repair + ship-as-sanctum + covenant-scale combat bridge, the
follow-up to #1714's battle-time-only `BattleVehicle`. A ship is a per-kind
extension of `buildings.Building` (composition, mirroring `Covenant`↔`Organization`);
the hull stat IS `Building.fortification_level`, reused not duplicated. Full detail:
[ships.md](ships.md).

- **Models:** `ShipType` (open catalog: base hull/handling/armament/crew/cargo),
  `ShipDetails` (OneToOne PK → `Building`; `ship_type`, `handling_level`,
  `armament_level`, `crew_capacity`, `cargo_capacity`, `needs_repair`;
  `effective_handling()`/`effective_armament()`/`effective_hull()`),
  `ShipDeployment` (links a `ShipDetails` to its in-battle `BattleVehicle` for one
  `Battle` — FK direction ships→battles per ADR-0010), `ShipConstructionDetails` /
  `ShipUpgradeDetails` / `ShipRepairDetails` (per-Project payload rows, `applied_at`
  idempotency marker, mirror `FortificationUpgradeDetails`'s shape).
- **Key functions** (`world.ships.services`): `start_ship_construction` /
  `complete_ship_construction` (spawns Area+Building+deck room+`ShipDetails`),
  `start_ship_upgrade` / `complete_ship_upgrade` (`SHIP_UPGRADE` Project,
  monotonic max-set), `start_ship_hull_upgrade` (thin wrapper over
  `buildings.fortification_services.start_fortification_upgrade` — no separate
  hull Project kind), `start_ship_repair` / `complete_ship_repair` (clears
  `needs_repair`). All four completion handlers registered via
  `world.projects.services.register_kind_handler` at `world.ships.apps.ready()`.
- **Ship-as-sanctum** (`world.ships.sanctum_bonus`): `ship_sanctum_bonus(ship) ->
  ShipStatBonus` / `ship_sanctum_capability_grants(ship) -> list[ShipCapabilityGrant]`
  read the ship's installed `SanctumDetails`' woven SANCTUM threads (at most one sanctum
  room per ship for MVP) — snapshotted at materialize time, not read live. Both halves
  are **authored content**: tier-0 `TargetKind.SANCTUM` `ThreadPullEffect` rows, the
  stat bonus via `VITAL_BONUS` + a `SHIP_HULL`/`SHIP_HANDLING`/`SHIP_ARMAMENT`
  `vital_target`, the capability via `CAPABILITY_GRANT` curved by
  `apply_capability_curve`. Unauthored resonance = inert, never an error (ADR-0188,
  #2736). Zero rows authored in the lore repo today.
- **Combat bridge** (`world.ships.battle_bridge`):
  `materialize_ship_as_battle_vehicle(ship, battle, side, place_name=None) ->
  BattleVehicle` — one-way snapshot of persistent stats (+ sanctum bonus) into a
  `create_battle_vehicle`-built `BattleVehicle` (hull integrity, `speed`
  capability, `strength`, the sanctum's authored capability rows); links a
  `ShipDeployment`. Mints no `CapabilityType` — it writes only what the catalog
  resolved (ADR-0188). From there REPOSITION/BREACH/sinking/ejection run through
  unmodified `world.battles` machinery — see [battles.md](battles.md#battlevehicle).
- **Repair writeback** (`world.ships.battle_wiring`): `apply_ship_battle_outcome`
  registered as a **battle-conclusion hook**
  (`world.battles.conclusion_hooks.register_battle_conclusion_hook`, new pattern
  for `battles`) — on `conclude_battle`, flags any deployed ship whose hull ended
  `breached` as `needs_repair`, gating further investment until a `SHIP_REPAIR`
  Project clears it. `battles` imports nothing from `ships` (ADR-0010).
- **Telnet:** `CmdShip` (`ship`, `src/commands/ships.py`) — `ship [status]`,
  `ship commission ship=<name> [covenant=<name>] name=<ship name>`,
  `ship upgrade stat=<handling | armament | hull> level=<n>`, `ship repair`; the three
  commission values each run to the next `key=`, and a ship reads as its area name
  (`Sloop 'Wavecutter'`; #3657 tranche 17).
- **Actions** (`actions/definitions/ships.py`, REGISTRY, `category="ships"`):
  `CommissionShipAction` (`commission_ship`), `UpgradeShipAction` (`upgrade_ship`)
  / `RepairShipAction` (`repair_ship`, both gated `IsShipOwnerPrerequisite`),
  `ShipStatusAction` (`ship_status`, read-only).
- **REST API:** `GET /api/ship-types/` (catalog), `GET /api/ships/`
  (`ShipViewSet` — read-only, scoped to the requester's owned ships, direct or
  covenant-held).
- **Cross-app dependencies:** `world.buildings`, `world.areas`, `world.projects`,
  `world.battles` (ships depends on battles' reusable primitives, never the
  reverse — ADR-0010), `world.magic` (read-only sanctum/thread reads),
  `world.locations`, `world.scenes`, `world.covenants`.
- **Source:** `src/world/ships/`

### Companions (#672)
Generic bound-creature substrate plus one concrete consumer: a Beastlord-style
Gift letting a PC bind a wild beast archetype as a persistent, room-present
companion. Full detail: [companions.md](companions.md).

- **Models:** `CompanionArchetype` (staff-authored catalog: `domain`, `name`,
  `bind_difficulty_level`, `capacity_cost` — binding is archetype-selection, no
  discrete in-room "wild creature" object), `Companion` (the bound instance:
  `owner` → `CharacterSheet`, `archetype`, `granting_gift` → `magic.Gift`,
  `name`, `objectdb` → live `CompanionObject`, `bonded_at`/`released_at`;
  never hard-deleted).
- **Companion Capacity** (`world.companions.services`): `companion_capacity` /
  `used_companion_capacity` compute a PC's capacity from the granting Gift's
  `Thread.level` via the existing `ThreadPullEffect` mechanism
  (`TargetKind.GIFT`, `EffectKind.FLAT_BONUS`, tier 0) — no new magic enum
  values (ADR-0088).
  `bind_companion` / `release_companion` create/tear down the `Companion` row
  + its live `CompanionObject` (release soft-deletes: `released_at` set,
  `objectdb` cleared, never a hard delete).
- **Typeclass:** `typeclasses.companions.CompanionObject` extends `Character`
  (ADR-0088), not `Object` — a valid future combat participant without a
  typeclass migration. `Character.companions`
  (`world.companions.handlers.CharacterCompanionHandler`) exposes a PC's
  active companions; `Character.at_post_move` moves them along with their
  owner between rooms.
- **Actions** (`actions/definitions/companions.py`, REGISTRY,
  `category="companions"`): `BindCompanionAction` (`bind_companion`) — gated
  by `HasCompanionCapacityPrerequisite`, executes via `perform_check` against
  `CompanionArchetype.bind_difficulty_level`. `CompanionEmoteAction`
  (`companion_emote`, #3294) — pose *as* a bonded, present companion, gated
  by `CompanionPresentPrerequisite` (owned + active + co-located).
- **Companion emote (#3294):** `world.scenes.models.Interaction
  .attributed_companion` — nullable FK → `Companion`, purely cosmetic feed
  attribution (`Interaction.persona` stays the owner for block/mute/consent).
  Telnet `companion emote <name|id> <text>`; web `POST
  /api/companions/companions/{id}/emote/` + a composer toggle gated on
  `CompanionSerializer.is_present`. Full detail: [companions.md](companions.md#companion-emote-3294),
  [scenes.md](scenes.md#companion-pose-attribution-3294).
- **REST API:** `world.companions.views.{CompanionViewSet,
  CompanionArchetypeViewSet}` — read endpoints are read-only; write endpoints
  (`bind`/`release`/`fight`/`deploy`/`order`/`emote`) converge on
  `action.run()` as the request's acting persona, mounted at `/api/companions/`.
- **Defeat resolution (#3652, #1873 Decision 4):** `resolve_companion_defeat`
  is now called at both completion seams - `_resolve_companion_defeats`
  (`world.combat.services`, inside `complete_encounter`) and
  `apply_companion_battle_outcome` (`world.companions.battle_wiring`, on the
  battle-conclusion hook registry). At EXTREME/LETHAL risk it draws from the
  authored `companion_defeat` `ConsequencePool` (seeded by
  `world.seeds.clusters._seed_companions` for a fresh database, staff-tunable
  in admin) between three outcomes: no effect, the **Savaged** condition
  (blocks `companion fight`/`companion deploy` via
  `CompanionFitToFightPrerequisite` for 72 IC hours, then self-expires), or
  `release_companion`. A death is narrated publicly
  (`narrate_companion_loss`) and named in the owner's private aftermath
  digest. `resolve_bonded_companion(opponent)` is the shared "is this ALLY
  opponent someone's living companion" resolver, also used by the #3575
  surge. `companion_opponent(companion, encounter)` asks the same from the
  companion's side: its own active place in that fight, if any (#5853). Full detail: [companions.md](companions.md#bond-with-the-owner-3575-adr-0272).
- **Cross-app dependencies:** `world.character_sheets`, `world.magic`
  (Gift/Thread/ThreadPullEffect), `world.checks` (`perform_check`).
- **Source:** `src/world/companions/`

### Assets (#1872)

Promotes a class-1 `Functionary` into a permanently-owned, named NPC
(informant/contact/personal-favor/guard/fan/minor-ally) once rapport crosses a
threshold and a capability trait gate is met. Modeled as a plain
`NPCServiceOffer` on the existing offer/effect-dispatch framework — see
ADR-0091.

- **Models:** `NPCAsset` (`promoter_persona`, `asset_persona` — both FK
  `scenes.Persona`; `role_context`; `source_functionary` FK `Functionary`
  (nullable — NULL for CG-granted assets); `acquisition_source` enum
  (`PROMOTION` runtime, `DISTINCTION_GRANT` CG, `COERCION` blackmail — #1680, both source FKs
  null); `source_distinction_grant` FK
  `DistinctionAssetGrant` (nullable — idempotency key for CG grants);
  `status`; `weekly_income` (coppers per cycle, 0 = none — #2294);
  `uncollected_pool` (accrued income awaiting active collection — #2294);
  `created_at`). No `standing` field — ongoing affection reads
  through the existing `NPCStanding` row for the same persona pair.
- **`DistinctionAssetGrant`** sidecar (`world.assets.models`): staff-authored
  mapping of a `Distinction` → `NPCRole` + `role_context` + `starting_affection`
  + `asset_display_name`. Reconciled at CG finalization via
  `reconcile_distinction_asset_grants` (#1906), mirroring the
  `DistinctionResonanceGrant` pattern. Lives in `world.assets` per ADR-0010.
- **`OfferKind`** additions: `INFORMANT`, `CONTACT`, `PERSONAL_FAVOR`
  (#1872); `GUARD`, `FAN`, `MINOR_ALLY` (#1907)
  (`world.npc_services.constants`).
- **Effect handlers** (`world.assets.effects`): resolve the Functionary from
  the PC's current location + the offer's role, roll `offer.check_type`
  directly (final offers don't auto-roll), and on success spawn a
  Character+CharacterSheet+PRIMARY Persona via
  `create_character_with_sheet`, place it in the Functionary's room, create
  the `NPCAsset` row, and deactivate the source Functionary. Registered via
  `world.assets.apps.ready()`.
- **Seed content** (`world.assets.content`): reuses the existing
  Stealth/Leadership/Persuasion/Scholarship check content
  (`world.seeds.stealth_checks`/`governance_checks`/`social_checks`) rather
  than inventing new Trait rows — framework-proving only. The #1907 variants
  gate on Persuasion (GUARD, FAN) and Scholarship (MINOR_ALLY), rolling
  Intimidation/Gossip/Domain Investment checks respectively.
- **Intel tasking** (#1905, #2293): `ASSET_TASK_INTEL` `OfferKind` +
  `run_asset_intel_task` effect handler. The PC directs an owned asset to
  gather intel — a `perform_check` gates success (failure = "nothing useful
  to report"), and on success a `Clue` is drawn from a weighted `CluePool`
  (#2293: replaced the single fixed `clue` FK with a `clue_pool` FK on
  `AssetTaskIntelDetails`). The draw excludes clues the promoter's
  `RosterEntry` already holds (via `CharacterClue`), and when the pool is
  exhausted (all clues held) the offer becomes ineligible — hidden from
  `available_offers` via `_intel_pool_has_unheld_clues` in
  `world.npc_services.services`. Per-(offer, persona) `OfferCooldown` still
  gates recurrence. The asset itself can be lost (`AssetStatus.COMPROMISED`/
  `LOST`/`DISMISSED`), removing the intel source entirely. This embodies
  ADR-0081: no dependable, entirely passive generation — the pool is finite,
  the check can fail, the cooldown gates recurrence, and the asset can be
  lost. Staff must add new clues to replenish an exhausted pool.
  - **`CluePool`** (`world.assets.models`): named, reusable collection of
    clues with weighted `CluePoolEntry` rows (default weight 1, min 1).
    Mirrors `ConsequencePool`'s shape but purpose-built for clues — no
    inheritance/exclusion machinery.
  - **`CluePoolEntry`**: links a `Clue` to a `CluePool` with a draw weight.
    Unique per (pool, clue). Drawn via the shared `select_weighted` utility
    (`world.checks.outcome_utils`).
- **Income collection** (#2294): `ASSET_TASK_COLLECT` `OfferKind` +
  `run_asset_collect_task` effect handler. An asset with `weekly_income > 0`
  accrues coppers into its `uncollected_pool` each weekly economy cycle
  (no cap — ADR-0081). The PC actively collects via an offer dispatch; a
  `Tax Collection` check (reusing `COLLECTION_BAND_PCTS`) decides how much
  arrives — catastrophe loses the entire pool. Money lands in the PC's
  `CharacterPurse` via `transfer()` with a `CurrencyTransfer` audit row.
  Offer is hidden when no active asset has `uncollected_pool > 0`
  (`_asset_has_collectable_income` in `world.npc_services.services`).
- **REST API:** `world.assets.views.NPCAssetViewSet` — read-only, mounted
  at `/api/assets/`, scoped by default to the requesting user's own promoted
  assets. **Widened for a non-staff GM (#3561):** own assets plus assets
  promoted by a persona whose character sheet participates in a story that GM
  leads (staff see every asset) - backs the stakes editor's ASSET subject
  picker; `NPCAssetFilter`'s `name` filter (`icontains` on the promoted
  persona's name) is the search field. Never every player's assets.
- **Source:** `src/world/assets/`

Deferred follow-ups: distinction-granted starting assets (`needs-design`),
voluntary asset sharing.

### Room Features (Plan 4 framework — Subsystem E)
Plan 4 (#669, shipped via #703). Generic per-room enhancement framework — a
`RoomFeatureInstance` decorates a `RoomProfile` and dispatches per-kind logic
via a strategy enum. Shipped kinds: **SANCTUM** (see Sanctum below),
**COMMAND_CENTER** (#930), **LAB** (#1234), and the civic-hub readers
**NOTICE_BOARD** / **TOWN_CRIER** (#1450 — `active_hub_feature(room_profile)`
resolves a room's hub; crier install places a "Town Crier" `Functionary` via
`handle_town_crier_progression`), **SOCIAL_HUB** (#1694 — the
owner-upgradeable amplifier on top of `RoomProfile.is_social_hub`; see Social
Hub below), and **SHRINE** (#3778 — founded by the room's holder through
`worship.consecration_services.found_shrine`, never by a project; the
`ShrineDetails` sidecar lives in `world.worship`, see Worship & Ceremonies). Future kinds (Library, Training Room, etc. — #675) plug in by
registering a service strategy + per-kind details model.

- **Models** (`world.room_features.models`):
  - `RoomFeatureKind` — open catalog row. Carries `service_strategy`
    (TextChoices: `SANCTUM`, `LIBRARY`, `TRAINING_ROOM`, `LAB`,
    `COMMAND_CENTER`, `GRANARY`, `SIEGE_DECK`, `CAPTAINS_QUARTERS`,
    `NOTICE_BOARD`, `TOWN_CRIER`, `SOCIAL_HUB`, `SHRINE`), `max_level` (cap on
    `RoomFeatureInstance.level`), display copy, install-cost knobs.
  - `RoomFeatureKindInstallRitual` — M2M-shape: which Rituals can install
    this kind. Lets one kind admit multiple install rites
    (Sanctification of own home vs. Covenant Sanctification).
  - `RoomFeatureKindOwnerType` — M2M-shape: which `RoomFeatureOwnerType` values
    (PERSONA / ORG_NOBLE / ORG_TRADE / ORG_CRIMINAL / ORG_COVENANT / ORG_DEVOTIONAL)
    may own this kind. Consulted by Covenant Sanctification's leader gate
    (`world.magic.services.sanctum_install._covenant_ownership_allowed_for_sanctum`,
    #708); no other install path (e.g. the generic `StartRoomFeatureProjectAction`
    Project flow) checks it yet.
  - `RoomFeatureInstance` — per-(room, kind) decoration. OneToOne to
    `RoomProfile`; `level` field mutable via upgrade projects. One
    instance per room (unique constraint). `dissolved_at` (nullable
    `DateTimeField`) marks soft-deleted instances; `.active()` queryset
    excludes them.
  - `RoomFeatureProgressionDetails` — Project per-kind payload for
    `ROOM_FEATURE_PROGRESSION` projects (install + upgrade). Carries the
    `feature_kind` + `target_level` + `existing_instance` (null for
    install; set for upgrade).
- **Dispatch:** each `service_strategy` value resolves to a
  `handler(project, target_level, outcome_tier) -> None` strategy
  function (`world/room_features/services.py`). SANCTUM strategy lives at
  `world.magic.services.sanctum.handle_progression`; future kinds
  register their own.
- **Tests:** `src/world/room_features/tests/`. SANCTUM install and
  upgrade are exercised end-to-end via the SanctumDetails layer below.
- **Source:** `src/world/room_features/`
- **Traps** (`world.room_features.models.Trap`, #1051/#520 Phase 6, position-scoped #1317):
  a room-anchored (or, optionally, `Position`-anchored) hazard resolved through the shared
  check/consequence-pool path — see `trap_services.py`'s `check_room_traps_on_entry` /
  `check_traps_at_position(character, position, *, caused_by=None)`. `caused_by` is whoever forced
  the character onto the spot. The trap's harm names them, unless another player's character made
  the trap: then it names its maker, so it never kills a player's character (#5664, ADR-0023). Not a `RoomFeatureInstance` kind; a plain FK to `RoomProfile`
  since a room may hold several.
  - **Placement is situation-driven** (ADR-0199): the authored blueprint is
    `mechanics.SituationTrapLink`, and `instantiate_situation` mints an armed `Trap` per
    link. There is no standalone trap catalog row and no `place_trap` verb; a GM places
    traps with `set_situation` (telnet `stage situation <name|id>`).
  - **GM management** (#3002, `actions/definitions/traps.py`): `list_room_traps`,
    `arm_trap` and `gm_disarm_trap`, telnet `gm trap list|arm <id>|disarm <id>`. Each is
    gated on `MinimumGMLevelPrerequisite(JUNIOR)`, and each resolves the trap strictly
    within the actor's own room - but WHICH traps in that room an actor may act on is a
    per-row rule (`_room_traps`): staff and the active scene's GM may act on every trap
    there; anyone else (e.g. a JUNIOR GM staging a room ahead of a scene) may only act on
    traps they placed themselves (`created_by_sheet` matches their own sheet).
    `list_room_traps` returns a filtered list rather than refusing outright. These actions
    also reach technique-conjured zone hazards (see "Lifetime" below), not just
    situation-placed traps - `arm_trap` refuses to re-arm one whose duration is already
    spent (`duration_rounds == 0`). `arm_trap` deliberately leaves `detected_by` alone, so
    a re-armed trap fires for newcomers and stays inert for anyone who already resolved
    it. `gm_disarm_trap` rolls nothing, unlike the player's `disarm_trap`, which rolls
    `disarm_check_type` and fires the trap on a failed roll.
  - **Lifetime:** a GM-placed trap carries `created_by_sheet` (stamped by
    `instantiate_situation`'s `placed_by_sheet` kwarg) and is disarmed at scene end by
    `teardown_conjured_hazards`, wired into `finish_scene_full` beside the obstacle and
    rampart teardowns. An admin-authored trap has a null `created_by_sheet` and stays
    armed permanently. That teardown saves per instance rather than bulk-updating,
    because a bulk `.update()` sends no `post_save` and leaves SharedMemoryModel's
    identity map serving a stale `is_armed`.
  - **Player half** (#3011): detect in `search`, see what you detected, disarm it.
    `search_room_traps` (`trap_services.py`) is a sibling of `world.clues.services
    .search_room` — traps carry their own per-trap `detect_check_type`/`detect_difficulty_level`
    (clues share one Search `CheckType`), so it does not slot into the clue roll for free;
    `SearchAction` (`actions/definitions/investigation.py`) calls both and folds detected
    traps into the same result message. `Trap.is_hidden` gets its first readers here:
    `is_hidden=False` skips the roll entirely on both detection paths (entry via
    `resolve_trap_on_character`, and `search_room_traps`) — an authored obvious hazard is
    just visible, no chance to fail spotting it. A hidden trap still rolls on entry
    (`check_room_traps_on_entry`/`check_traps_at_position`), which now also messages the
    detector directly (spotted vs triggered) since entry carries no `ActionResult` of its
    own. Read surface: `RoomTrapViewSet` (`views_traps.py`, `GET
    /api/room-features/traps/`) — personal like `ComfortViewSet`/
    `PortalDestinationsViewSet` (the acting character, `X-Character-ID`, doubles as
    "present in the room"); lists armed traps that are `is_hidden=False` OR already in the viewer's own
    `detected_by` (never another character's detection, never an unarmed trap); serializer
    exposes only `id`/`name`/`is_armed` (no consequence pool, no difficulties). Frontend:
    `TrapsBlock` (`frontend/src/game/components/room-panel/TrapsBlock.tsx`) in `RoomPanel`,
    reading `useRoomTrapsQuery` (`frontend/src/room_features/`) and dispatching
    `disarm_trap` via the standard registry-action seam; a failed disarm's consequence
    message surfaces through the same toast as a success. Telnet: `trap disarm <trap name>`
    (`commands/traps.py`, `CmdDisarm`) resolves by name among the traps visible to the
    caller (same leak rule as the ViewSet) and dispatches `DisarmTrapAction` directly.
- **`PreparedGround`** (`world.room_features.models`, #2646): a room a character has
  prepared as their battleground ahead of time — "the fight was won yesterday." Plain FK
  to `RoomProfile` (a room may hold several characters' prepared grounds) but `prepared_by`
  is a OneToOne to `character_sheets.CharacterSheet` — one active prepared ground per
  character; re-preparing elsewhere MOVES the row rather than stacking a second one.
  Recorded/refreshed by `world.covenants.perks.services.record_ground_preparation_from_cast`
  — a rider on an out-of-combat standalone cast of a perception (`magic.
  TechniqueFunction.PERCEPTION`, from `functions_of`) technique by a character holding an active engaged
  `CharacterCovenantRole` whose `covenant_role.prepares_ground` flag is set (data-authored;
  not every role prepares ground), called from `world.scenes.cast_services.
  _resolve_and_pose_cast` after the cast resolves — not a new player verb, an existing one's
  side effect. Consumed by `world.combat.chosen_ground.compute_on_chosen_ground`, which
  stamps `CombatEncounter.on_chosen_ground` ([combat.md](combat.md#how-a-fight-starts)) at
  encounter-CREATE time. Not a `RoomFeatureInstance` kind.
- **Installable exit/room defenses — bars/ward/alarm** (`world.room_features.models`,
  #2177): three independent details models, siblings of `RoomFeatureInstance` (like
  `Trap` above) — **NOT** `RoomFeatureKind` instances. A room can hold a
  `RoomFeatureInstance` (e.g. LAB or SANCTUM) *and* a `RoomWardDetails` *and* a
  `RoomAlarmDetails` simultaneously; an `ExitBarsDetails` hangs off a specific exit, not
  a room, so one room's several exits can each carry their own bars independently.
  - `ExitBarsDetails` — OneToOne to `evennia_extensions.ExitProfile`. `level` scales
    durability; gates `flows.object_states.exit_state.ExitState.can_traverse`
    **alongside** the pre-existing lock check (both must pass) rather than replacing it.
    Bypassed by breaking through: `BreakExitAction` (#2176, key `break_exit`) always
    succeeds and drops `level` by 1 per hit, dissolving the row (soft-delete via
    `dissolved_at`) at 0 rather than flooring it — the same intruder path that bypasses
    a locked exit.
  - `RoomWardDetails` — OneToOne to `RoomProfile`. `level` scales the reaction;
    `resonance` (FK to `magic.Resonance`) + `resonance_reserve` fund a daily upkeep
    cost drained by the `room_ward_upkeep_tick` cron job (`world/room_features/
    services.py`); reserve hitting 0 sets `lapsed_at` (ward stops reacting, but is
    never dissolved by lapsing alone — a lapsed ward can be refunded). Reaction is
    **deterministic, not a CheckType roll** (Decision 5): applies `reaction_condition`
    (FK to `conditions.ConditionTemplate`, filtered to `ConditionTemplate.is_negative=True`
    at install time per #2280) and/or `reaction_damage_amount` to an
    unauthorized entrant. Both fields are set at install/upgrade time through
    `StartDefenseInstallationAction` (kwargs `reaction_condition`/`reaction_condition_id`
    + `reaction_damage_amount`), carried by `DefenseProgressionDetails`, and applied
    by `_install_or_level_ward` on project completion.
  - **Who reads them:** `exit-bars/`, `room-wards/` and `room-alarms/` list the defenses
    of rooms the acting persona may build in (`can_modify_room_features`, the standing
    installing asks for); staff read all (#5692).
  - `RoomAlarmDetails` — OneToOne to `RoomProfile`, independent of `RoomWardDetails`
    (a room may hold both). No resonance upkeep — only the ward is magical. On an
    unauthorized entry, echoes to the room (identity-transparent, ADR-0083) and
    notifies the room's owner persona via `send_narrative_message` (offline-safe).
  - **Reaction dispatch:** both ward and alarm react from one shared entry point,
    `react_to_unauthorized_entry(actor, room)` (`world/room_features/services.py`),
    called by `flows.service_functions.movement.traverse_exit` immediately after a
    successful unauthorized move (`_trigger_ward` / `_trigger_alarm`) — the same seam
    every exit traversal already goes through, so no separate polling/trigger wiring
    was needed.
  - **Installation/upgrade** rides the pre-existing Project + Progression-details
    pattern (`DefenseProgressionDetails`, mirroring `RoomFeatureProgressionDetails`)
    via `StartDefenseInstallationAction` / `FundRoomWardAction`
    (`actions/definitions/room_features.py`); dispatched by both the web
    `DefenseInstallViewSet` (`world/room_features/views_defense.py`) and telnet
    `CmdDefense` (`commands/defenses.py`, `defense install <bars|ward|alarm>` /
    `defense upgrade` / `defense fund`) through the same seam. Ward installs
    accept optional `condition=<name>` (telnet) / `reaction_condition_id` (web)
    and `damage=<n>` / `reaction_damage_amount` kwargs (#2280) to configure the
    ward's reaction at install time; the condition must be a harmful
    (`is_negative=True`) one.

### Boards (player-postable bulletin boards - #3286)
The IC read/write layer the Notice Board room feature and org pages were
missing: a `Board` is anchored to EITHER a `RoomProfile` (LOCATION board,
riding the shipped NOTICE_BOARD room feature) OR an `Organization` (ORG
board) - never both (DB check constraint, no JSON). Posts are signed,
persistent, exact-text notices authored by a `scenes.Persona` - a masked
persona posts under its false identity. Distinct from #2986 rumors
(distorting, spreading) and the GM-only `TableBulletinPost` (OOC,
table-scoped) - see `docs/adr/0228-board-posts-are-authored-by-persona.md`.

- **Models** (`world.boards.models`): `Board` (nullable `room_profile` /
  `organization` FKs, exactly-one-set check constraint + a per-anchor unique
  constraint - one board per room, one per org; `max_active_posts`, default
  30, newest-first display cap - no auto-expiry at MVP, older posts stay in
  the DB), `BoardPost` (`board` FK, `author_persona` FK `scenes.Persona`,
  `title`, `body`, `created_at`, `edited_at`, soft-delete
  `removed_by_persona` / `removed_at` - moderation never hard-deletes).
- **Permission booleans** on `societies.OrganizationRank`: `can_post_to_board`
  (every default rank grants it - org boards are rank-and-file coordination),
  `can_moderate_board` (leadership-only by default, mirrors
  `can_manage_ranks`).
- **Services** (`world.boards.services`): `create_board_post` /
  `edit_board_post` / `remove_board_post` (permission logic lives here,
  raises typed `BoardError`) - LOCATION posting/remove-own requires physical
  presence in the board's room; ORG posting requires `can_post_to_board`,
  removing another member's post requires `can_moderate_board` or staff.
  `get_or_create_location_board` / `get_or_create_org_board`;
  `visible_posts_for_board` (display-cap + soft-delete filter);
  `exclude_blocked_and_muted_board_authors` (mirrors
  `journals.services.exclude_blocked_and_muted_authors`).
- **Room-feature integration:** `room_features.services.handle_notice_board_progression`
  get-or-creates the LOCATION board on install; `PostToBoardAction` also
  lazily get-or-creates it at first post (covers a NOTICE_BOARD room
  installed before #3286 shipped).
- **Action-backed (ADR-0001):** `PostToBoardAction` / `EditBoardPostAction` /
  `RemoveBoardPostAction` (`actions/definitions/boards.py`); telnet
  `CmdBoard` (`board`, `board read <n>`, `board post <title>=<body>`,
  `board remove <n>`, scoped to the caller's current room) and the web
  dispatch seam converge on the same Actions.
- **API:** `BoardViewSet` / `BoardPostViewSet` (`world/boards/views.py`,
  read-only - writes go through action dispatch); ORG board visibility is
  gated on active `OrganizationMembership` (mirrors
  `tasking.views.OrgTaskViewSet`), LOCATION boards are public reads.
- **Web:** OrgPage's Board section (`orgs/pages/OrgPage.tsx`), and the room
  panel's board block (`game/components/RoomPanel.tsx`,
  `boards/components/BoardPanel.tsx`) - both share one `BoardPanel` read/post
  component.
- **Examine integration:** `actions/definitions/examine_extras.py`'s room
  section renders the LOCATION board's current postings under the existing
  Notice Board hint line.
- **Source:** `src/world/boards/` (see the app's `AGENT_GLOSSARY.md` and
  `docs/systems/boards.md` for the full write-up).

### Missives (IC letters between personas - #3289)
In-character letters carried from one persona to another by a staff-tuned
`TransmissionMethod` (a seeded universal "Messenger" at MVP), delayed in game time, with
optional coin and items held until the recipient accepts or refuses them. Not `PlayerMail`
(OOC, tenure-routed, ADR-0226); authored and addressed by `scenes.Persona`. Full write-up:
[missives.md](missives.md); decision: ADR-3289-A.

- **Models** (`world.messengers.models`): `TransmissionMethod` (natural key `name`,
  `ic_delay_minutes`, `can_carry_items`/`can_carry_coin`, `is_universal`,
  `required_capability` hook; the only one with an admin), `Missive` (sender/recipient
  Persona PROTECT, `method`, `body`, `ic_sent_at`, `available_at`, `arrival_notified_at`,
  `undeliverable`, `read_at`, `in_reply_to`), `MissiveAttachment` (item XOR coin check
  constraint, one pending attachment per item, `AttachmentResolution`). No admin for
  `Missive`/`MissiveAttachment` (private letters).
- **Services** (`world.messengers.services`): `send_missive`, `read_missive`,
  `accept_missive`, `refuse_missive`, `visible_missives_for`, `unread_count_for`,
  `get_visible_missive`, `available_methods_for`, `addressable_personas`,
  `find_addressable_persona`, `addressable_persona`, `reply_sender_for`, `sent_by`/`sent_by_q`, `deliver_due_missives`.
  Display rule in `world.messengers.display` (`display_map_for`, `shown_name`,
  `missive_correspondents`): a mask stays a mask, a typed name stays as typed.
- **Delivery:** availability is lazy (`available_at` has passed); the `missives.deliver`
  cron (every 5 real minutes, `world.messengers.tasks`) announces arrivals; a block placed in
  transit is re-checked at read time as well as in the sweep. Blocks are write-then-suppress
  (`undeliverable`, never shown; attachments stay held).
- **Actions + telnet:** `send_missive`, `reply_missive`, `read_missive`, `accept_missive`,
  `refuse_missive` (`actions/definitions/missives.py`); telnet `CmdMissive`
  (`missive`, `/read`, `/send <name>[+coin 5s][+item x]=<msg>`, `/reply`, `/accept`,
  `/refuse`); web writes go through `POST /api/actions/characters/<id>/dispatch/`.
- **API:** read-only `MissiveViewSet` at `/api/missives/` (list with `direction`/`unread`
  filters, retrieve, `unread-count/`, `addressees/?search=` for the compose To picker, id and
  name only). Push frame `missive_arrived`
  (`MissiveArrivedPayload`): ids and persona-voiced names only.
- **Web:** `frontend/src/missives/` (`MissivesSheet`, `MissiveList`, `MissiveComposeDialog`),
  opened from the top bar.
- **Source:** `src/world/messengers/` (see the app's `AGENT_GLOSSARY.md`).
### Channels (player OOC channels - #3299)
Persistent named out-of-character chat: one PUBLIC channel, one ORG channel per
non-covert, non-covenant organization, optional STAFF channels. Our own models;
Evennia's `@channel`, bridge commands, `DEFAULT_CHANNELS` and `house_<pk>`
channels are retired (migration 0394 deleted the old rows, history discarded).
A speaker is a `RosterTenure` chosen per channel, never an account name
(ADR-3299).

- **Models** (`world.channels.models`): `Channel` (`kind` PUBLIC/ORG/STAFF,
  nullable O2O `organization`, check constraint ORG iff organization;
  `display_name` reads the org name live), `ChannelMessage` (`author_tenure`
  frozen at post time), `ChannelSubscription` (per account: `display_tenure`,
  `muted`, `collapsed`, `notification_level`, `sort_order`, `last_read_at`),
  `ChannelBan`. `RosterTenure.speaker_name` renders the speaker.
- **Services** (`world.channels.services`): `accessible_channels_for` /
  `can_access_channel` / `findable_channels_for`, `eligible_tenures` /
  `default_tenure_for`, `subscribe` / `update_subscription` / `unsubscribe`,
  `post_to_channel`, `deliver_channel_message`, `history_for`,
  `hidden_author_player_ids` / `hidden_author_sheet_ids`,
  `unread_counts` / `mark_read`, `delete_channel_message` /
  `ban_channel_author` (staff), `provision_org_channel`,
  `ensure_public_channel`, `prune_channel_history` (hourly
  `channels.prune_history` task). Raises `ChannelError`.
- **Access:** ORG = account-union of active memberships held by each
  character's primary persona (never an established face) in the org or a
  non-covert vassal house (the #1884 house vassal cascade; a covert vassal cuts
  its branch). Staff read every non-covert channel; posting stays
  identity-gated. Blocked authors (account-level, or a block on the author's
  primary persona) are hidden rows ("N hidden"), account-muted authors dropped.
- **Actions** (`actions/definitions/channels.py`, account-authorized,
  `actor=None`): `post_to_channel`, `join_channel`, `leave_channel`,
  `set_channel_mute`, `set_channel_identity`, `delete_channel_message`,
  `ban_channel_author`. `account` is in `SERVER_SUPPLIED_KWARGS`
  (`actions/player_interface.py`), stripped from client dispatch kwargs, so web
  writes go through REST.
- **Telnet:** `CmdChannel` (`commands/channels.py`, `channel`/`chan`/`channels`,
  AccountCmdSet).
- **API:** `/api/channels/channels/` (+ `identities/`), `subscriptions/`
  (+ `mark-read/`), `messages/?channel=` (POST to post; staff DELETE and `ban/`).
- **Frames:** `channel_message`, `channel_message_removed`
  (`web/webclient/message_types.py`).
- **Web:** `frontend/src/channels/` - channel lines are `channel` feed lines in
  the `/game` main column under the OOC chip (`useChannelFeedNotes`), posted from
  the rail's Channels group; the `/channels` page holds the controls; the
  `PlaySidebar` "Channels" mode is the opt-in "Channels in sidebar" setting.
- **Source:** `src/world/channels/` (see its `AGENT_GLOSSARY.md` and
  `docs/systems/channels.md`).

### Sanctum (Plan 4 §F — first Room Feature kind)
Plan 4 §F (#669 §F, shipped via #703). Per-resonance per-room
generation surface installed via the Ritual of Sanctification. Two
ownership modes (`SanctumOwnerMode`): `PERSONAL` (persona-owned home)
and `COVENANT` (covenant-owned sacred ground). Resonance income is
NOT stored on the Sanctum — it accumulates per-weaver into
`SanctumPendingPayout` "wells" via the daily cron tick, and weavers
drain the well by physically visiting and performing an absorb action.

- **Models** (`world.magic.models.sanctum`):
  - `SanctumDetails` — OneToOne to `RoomFeatureInstance` (the framework
    decoration), carrying `resonance_type` (FK to `Resonance`),
    `owner_mode`, optional `founder_character_sheet` (set at
    Sanctification; null only for seed/historical/test rows), ritual
    cooldown timestamps, and `pending_sacrifice_overflow` escrow. One
    PERSONAL Sanctum per founder (partial unique constraint).
  - `SanctumPendingPayout` — per-(sanctum, weaver) "well" with separate
    `pending_weaving` + `pending_owner_bonus` totals. Capped at
    `SANCTUM_PENDING_PAYOUT_CAP = 1000` (sum of both fields); ticks
    no-op once full. Unique per (sanctum, weaver_character_sheet).
- **Key functions** (`world.magic.services.sanctum_install`):
  - `perform_sanctification(room_profile, leader, resonance, *, owner_mode) -> SanctificationResult`
    — Ritual of Sanctification entry point. Validates physical
    presence, ownership match, no-existing-feature, founder-cap (1
    Personal per founder); creates `RoomFeatureInstance` + `SanctumDetails`.
  - `perform_dissolution(sanctum, leader) -> DissolutionResult` —
    Ritual of Dissolution. Tiered recovery (BOTCH 0% / FAIL 10% /
    SUCCESS 50% / CRIT 80%); founder-vs-non-founder difficulty
    multiplier 2.0×; cascades the Sanctum decoration off the room.
  - `absorb_sanctum_pool(sanctum, weaver) -> AbsorbResult` — drains
    the weaver's `SanctumPendingPayout` into `grant_resonance` ledger
    rows (`SANCTUM_WEAVING` + `SANCTUM_OWNER_BONUS` as separate
    sources) when the weaver is physically present in the room.
- **Cron** (`world.magic.services.sanctum_cron`):
  - `sanctum_resonance_generation_tick()` — daily, registered as
    `sanctum.resonance_generation_tick`. Walks every SANCTUM
    `RoomFeatureInstance`; per-Sanctum, computes per-weaver income
    `max(thread.level, 1) × effective_value(room, resonance) ×
    LEVEL_MULTIPLIERS[level-1] × K_INCOME_RATE` and bumps the well
    (capped). Owner / active-covenant-member weavers also accrue +1
    `pending_owner_bonus` per OTHER thread.
- **Dormancy gating (#671):** `_sanctum_is_dormant(sanctum, threads)`
  early-returns from `_payout_for_sanctum` when the Sanctum is
  Dormant. PERSONAL gates on `founder.is_dormant`; COVENANT gates on
  `all(t.owner.is_dormant for t in threads)`. Public
  `world.magic.services.sanctum_state.sanctum_is_dormant(sanctum)`
  for UI / API callers.
- **Dissolution is a soft-delete** (#1497): `perform_dissolution` sets
  `RoomFeatureInstance.dissolved_at` (nullable `DateTimeField`) rather than deleting
  the row. `RoomFeatureInstance.active()` excludes dissolved instances. SANCTUM-anchored
  threads are soft-retired (`Thread.retired_at`) on dissolution; the
  `one_personal_per_character_sheet` DB `UniqueConstraint` on `SanctumDetails` was
  removed — one-personal-per-founder is enforced in the service layer (excluding
  dissolved). Re-sanctifying the same room is a deferred follow-up.
- **TELNET+WEB** (#1497): 7 REGISTRY Actions in `actions/definitions/sanctum.py`
  (keys `sanctum_install` / `sanctum_homecoming` / `sanctum_purging` / `sanctum_weave`
  / `sanctum_dissolve` / `sanctum_absorb` / `sanctum_sever`). `CmdSanctum`
  (`commands/sanctum.py`) is the namespaced telnet surface (`sanctum <subverb>`);
  the web `SanctumViewSet` dispatches the same Actions via `Action().run()`.
- **Component-gated Sanctification (#707):** both Sanctification `Ritual` rows carry seeded
  `RitualComponentRequirement` rows (a touchstone-mode row + 3 generic reagent rows, see the
  magic system doc's "Touchstones + reagents" section). `sanctum_install` validates/consumes
  them via `resolve_and_consume_ritual_components` before creating the Sanctum. `CmdSanctum`
  auto-gathers carried items (`_gather_components`); the web `install` endpoint takes an explicit
  `components` list of `ItemInstance` pks (`SanctifyActionSerializer.components`).
- **API endpoints** (`world.magic.views_sanctum`):
  - `POST /api/magic/sanctums/install/` — `perform_sanctification` wrapper.
  - `POST /api/magic/sanctums/<id>/dissolve/` — `perform_dissolution`.
  - `POST /api/magic/sanctums/<id>/absorb/` — `absorb_sanctum_pool`.
  - `GET /api/magic/sanctums/` — list + per-sanctum detail with
    viewer-context `pending_weaving` / `pending_owner_bonus` / `is_founder`.
- **Cross-app dependencies:** `world.room_features` (the framework),
  `world.locations` (`effective_value` / `LocationValueModifier`
  RESONANCE rows that feed the income pool, `effective_owner` for
  bonus eligibility), `world.magic.models.Thread` (SANCTUM-targeted
  threads with `SanctumSlotKind` PERSONAL_OWN / COVENANT / HELPER),
  `world.character_sheets` (`is_dormant` for #671 gating),
  `world.covenants` (`CharacterCovenantRole` for covenant-mode bonus).
- **Source:** `src/world/magic/models/sanctum.py`,
  `src/world/magic/services/sanctum*.py`.

### Agriculture (Field + Granary crop/food system — #1864)
A coupled pair of Room Feature kinds implementing an accrue-then-collect food
system. The Field produces food into an `uncollected_pool` on a daily cron tick;
a character actively collects it via a lossy check-based dispatch (mirrors
`collect_org_income`); the Granary's level gates storage capacity; a domain's
population consumes food weekly with shortage raising unrest and lowering
prosperity.

**Food collection mini-game (#2218):** Collection is a two-event reactive flow.
Before the pool is zeroed, `FOOD_PRE_COLLECT` fires with a mutable
`FoodPreCollectPayload` — reactive flows may inspect the pool size, adjust the
`difficulty_modifier` (intimidation, persuasion, bribery), or cancel the
collection entirely (pool stays intact). After the outcome resolves,
`FOOD_COLLECTED` fires with a frozen `FoodCollectedPayload` for post-hoc
reactions (spawn a bandit ambush on catastrophe, etc.). Pool size scales
difficulty: pools above `FoodConfig.pool_difficulty_threshold` add +1 difficulty
per `pool_difficulty_step`, capped at `pool_difficulty_max_bonus`; the roll reads each
point as a tenth of a level above Normal at the level of the collector's scene (#5405).

- **Models** (`world.agriculture.models`):
  - `CropType` — staff-authored catalog (name, base_production, description).
  - `FieldDetails` — OneToOne to `RoomFeatureInstance`; carries `crop_type` FK
    and `uncollected_pool` (accrued food awaiting active collection).
  - `GranaryDetails` — OneToOne to `RoomFeatureInstance`; no stored amount
    (the domain-level `FoodStockpile` holds the balance; level→capacity is
    derived at read time via `max_food_capacity(domain)`).
  - `FoodStockpile` — OneToOne to `Domain`; `stored` balance + `last_collected_at`.
    Lazily created via `get_or_create` in `collect_field_food`.
  - `FoodConfig` — singleton (pk=1) tuning knobs: production rate, consumption
    per capita, shortage penalties, granary capacity per level, pool-size
    difficulty scaling (`pool_difficulty_threshold` / `pool_difficulty_step` /
    `pool_difficulty_max_bonus`, #2218), and army provisioning knobs
    (`army_food_per_member` / `max_provisioning_morale_penalty` /
    `max_provisioning_strength_penalty`, #2375).
  - `FoodTransfer` — audit row for inter-domain food transfers (#2219);
    source_domain, target_domain, amount, acting_persona, created_at.
    Mirrors `CurrencyTransfer`.
- **Services** (`world.agriculture.services`):
  - `field_production_tick()` — daily cron; accrues `base_production × level ×
    multiplier` into each active Field's `uncollected_pool`. Its `food_accrued` is what
    grew in that run, not what waits in the fields (#5710).
  - `collect_field_food(character, field_instance)` — active collection dispatch;
    emits `FOOD_PRE_COLLECT` (cancellable, #2218), zeroes pool, rolls a Food
    Collection check at effective difficulty (base + pool bonus + reactive
    modifier), applies `COLLECTION_BAND_PCTS` (reused from currency), then
    **unrest skims the haul** (`_apply_unrest_skim`, #2238), lands food into
    domain's `FoodStockpile` (capped at Granary capacity; excess is
    overflow/lost), emits `FOOD_COLLECTED`.
  - `domain_consumption_tick()` — weekly cron (part of weekly rollover); the
    domain **civ-stat update**: population consumes food; shortage raises unrest +
    lowers prosperity; a **well-fed** week instead relaxes unrest + recovers
    prosperity toward `FoodConfig.prosperity_equilibrium` (#2238, recovery drift);
    then rolls `houses.maybe_open_unrest_crisis` per domain. No stockpile row =
    perpetual shortage. Telemetry: `domains_processed` / `shortages` / `crises_opened`.
    It costs the same queries however many domains exist (#5575): stockpiles and
    open crises are each read once, and the changed stockpiles and domains are
    written together with `bulk_update_with_reason`, both tables or neither. Only
    a crisis that opens costs queries of its own.
  - `provision_army(covenant)` (#2375) — called at battle covenant mobilization
    (`rise_battle_covenant_via_session`). Counts engaged members, computes
    `needed = engaged_count × army_food_per_member`, deducts from the covenant's
    org's domains' `FoodStockpile` reserves (proportionally, exactly the needed amount
    when the reserves cover it, #5710), and stores the
    resulting `provisioning_ratio` (0.0–1.0) on `Covenant`. `add_unit()` reads this
    ratio and reduces the `MilitaryUnit`'s starting morale/strength by
    `(1 - ratio) × max_penalty`, capped at config knobs, never below 1. Cleared at
    `stand_down_battle_covenant()`. Fires a narrative message to engaged members.
  - `resolve_domain_for_feature(instance)` — walks `RoomProfile.area` →
    `AreaClosure` ancestor chain to find the `Domain`.
  - `max_food_capacity(domain)` — sums `granary.level × capacity_per_level`
    across all active Granaries in the domain's area subtree.
  - `transfer_food(*, source_domain, target_domain, amount, acting_persona,
    character)` (#2219) — moves food from source `FoodStockpile` to target
    (capped at Granary capacity; overflow lost). Emits `FOOD_PRE_TRANSFER`
    (cancellable) + `FOOD_TRANSFERRED` (frozen) events. Creates a `FoodTransfer`
    audit row.
- **Flow service functions** (`flows.service_functions.agriculture`):
  - `food_collection_difficulty` — flow-callable wrapper that computes the
    pool-size difficulty bonus for a collection attempt (#2218).
- **Action:** `CollectFoodAction` (key `"collect_food"`, category
  `"agriculture"`) — the single commit seam for telnet + web. The Field is the active
  FIELD feature of the room the collector stands in (#5692); a `field_instance_id` (web)
  that is not that room's finds nothing. Handles cancelled results (returns
  failure with `cancelled: True`). **Surfaces (#2237):** telnet `harvest`
  (`commands/agriculture.py` `CmdHarvest`) + web `POST /api/agriculture/collect/`
  (`CollectFoodView`, body `{field_instance_id}`). Without a surface the loop
  couldn't close — the pool filled but never drained.
- **Events:** `FOOD_PRE_COLLECT` (cancellable pre-collect, #2218),
  `FOOD_COLLECTED` (post-collect outcome), `FOOD_SHORTAGE`,
  `FOOD_PRE_TRANSFER` (cancellable pre-transfer, #2219),
  `FOOD_TRANSFERRED` (post-transfer outcome) (in `flows/constants.py`).
  Payloads: `FoodPreCollectPayload` (mutable), `FoodCollectedPayload` (frozen),
  `FoodPreTransferPayload` (mutable), `FoodTransferredPayload` (frozen) in
  `flows/events/payloads.py`.
- **Cron tasks:** `agriculture.field_production` (daily 24h),
  `agriculture.domain_consumption` (weekly, via weekly rollover).
- **Seeds:** `ensure_field_granary_kinds()` + `ensure_starter_crop_types()`
  (Wheat/Barley/Root Vegetables with PLACEHOLDER production values).
- **Source:** `src/world/agriculture/`

### Lab (crafting-station economy — #1234)
Second Room Feature kind (`RoomFeatureServiceStrategy.LAB`), registered by
`world.items`. A per-Lab durability meter gates and wears down under crafting
attempts, with a coppers-only repair economy.

- **Models:** `LabStationDetails` (`world.items.crafting.models`) — per-kind
  state, OneToOne to `RoomFeatureInstance` (mirrors `SanctumDetails`);
  `durability` / `max_durability` + `is_broken` property.
- **Key functions** (`world.items.crafting.station`):
  `handle_lab_progression` (the LAB strategy — installs/upgrades the feature
  instance, (re)setting durability to the new level's max on both), and
  `repair_station_durability` (coppers-only repair via
  `currency.services.transfer`, cost scales with level and points restored).
- **Crafting integration:** `CraftingRecipe.requires_station` gates
  `run_crafting_recipe` (raises `CraftingStationRequired` /
  `CraftingStationBroken`) and wears the station by 1 durability per attempt
  that reaches the roll; `CraftingQuote.station_status` surfaces a read-only
  snapshot. See [items.md](items.md) for the full pipeline.
- **TELNET+WEB:** `StartRoomFeatureProjectAction` / `RepairLabStationAction`
  (`actions/definitions/room_features.py`); `CmdLabStation` (`lab`,
  `commands/crafting_station.py`) and `LabStationViewSet`
  (`/api/items/lab-stations/`) converge on the same Actions.
- **Source:** `src/world/items/crafting/station.py`.

### Library, Training Room, Siege Deck, Captain's Quarters (#675)
Four Room Feature kinds that **broaden existing systems** via read-time
bonus lookups (mirrors Sanctum's pattern — `instance.level` is the bonus
input, no per-kind details model). Install/upgrade reuse the shared
`_install_or_level_feature` handler + `StartRoomFeatureProjectAction`.
Genuinely-new-mechanics features (Brig/prisoner, Stables/mount,
Field+Granary/crop) are split to `needs-design` follow-up issues.

- **Library** (`RoomFeatureServiceStrategy.LIBRARY`, `max_level=10`):
  discounts codex-learning AP. Consumer hook:
  `CodexTeachingOffer.accept(room_profile=...)` in
  `world/codex/models.py` calls `active_library_in(room_profile)` and
  reduces `learn_cost` by `level * LIBRARY_AP_DISCOUNT_PER_LEVEL` (floor 1).
- **Training Room** (`TRAINING_ROOM`, `max_level=3`): discounts
  technique-learning AP. Consumer hook: `learn_technique(..., location=...)`
  in `world/magic/services/technique_acquisition.py` resolves the room
  profile from the location, calls `active_training_room_in(room_profile)`,
  and reduces `ap_cost` by `level * TRAINING_ROOM_AP_DISCOUNT_PER_LEVEL`
  (floor 0). Callers `learn_technique_from_ritual` and
  `accept_technique_offer` pass `character.location`.
- **Siege Deck** (`SIEGE_DECK`, `max_level=5`, renamed from Cannon Deck —
  pre-gunpowder: ballistae/catapults/scorpions): adds to a ship's effective
  armament in battle. Maritime-gated via `allowed_building_kinds` (the
  Vessel `BuildingKind`; airship kinds added as a content edit when they
  arrive). Consumer hook: `_siege_deck_armament_bonus(ship)` in
  `world/ships/sanctum_bonus.py` sums `level *
  SIEGE_DECK_ARMAMENT_PER_LEVEL` across active Siege Decks on the ship's
  rooms; folded into the `armament` slot of `ShipStatBonus` consumed at
  `battle_bridge.py:96`.
- **Captain's Quarters** (`CAPTAINS_QUARTERS`, `max_level=1`):
  maritime-gated reachability feature (like Command Center). No numeric
  bonus; its "content" is that surfaces are reachable where it stands.
  Consumer hook deferred (`needs-design`).
- **Social Hub** (`SOCIAL_HUB`, `max_level=5`, #1694): the owner-upgradeable
  amplifier on top of `RoomProfile.is_social_hub` (#1572). Store/room owners
  (`PERSONA` / `ORG_TRADE`) install it via the plain ROOM_FEATURE_PROGRESSION
  project; `handle_social_hub_progression` flips `is_social_hub` on and
  reconciles a crowd-draw `TRAFFIC` `LocationValueModifier`
  (`sync_social_hub_traffic` → `world.locations.services.set_room_stat_modifier`,
  `level * SOCIAL_HUB_CROWD_DRAW_PER_LEVEL`). That bonus flows through the
  location cascade into `room_activity_band`, which the **deed-spreading path**
  already reads (`world/societies/spread_services.py`) — so a bigger hub spreads
  deeds further and earns more **fame** from the retelling. Prestige (awarded at
  the deed, no room context) is intentionally not hub-amplified. Dissolving
  clears the amplification (a reconcile drops the modifier; `active_social_hub_in`
  returns None) but leaves the baseline hub bool. Magnitudes PLACEHOLDER.
- **Helpers** (`world/room_features/services.py`): `active_library_in`,
  `active_training_room_in`, `active_siege_deck_in`,
  `active_captains_quarters_in`, `active_social_hub_in` — each filters by
  `service_strategy` + `.active()`, mirroring `active_hub_feature`.
- **Source:** `src/world/room_features/seeds.py`, `services.py`, `apps.py`.

### Mechanics
Unified modifier system — categories, types, sources, and per-character modifier values.

- **Challenge retries (#5350):** `ChallengeTemplate.once_per_scene` and `once_ever` (both off by
  default; per character), checked in `challenge_resolution._validate`; the per-scene wait is
  scene memory (`LineCooldowns`, `CHALLENGE_ATTEMPT`, forgotten by `Scene._forget_scene_memory`),
  never a table; `CharacterChallengeRecord` has no unique constraint. `EffectType.WEAR_ITEM`
  (`_wear_item` in `effect_handlers.py`) wears the tool used, through
  `ResolutionContext.used_item`; a tool worn to 0 grants nothing (`_item_source`). See
  `mechanics.md` "Retrying a challenge".

- **Casting a capability (#5503, ADR-5503):** a technique's capability counts only when cast. `world.mechanics.technique_casts.cast_for_roll(character, technique_id, capability_id, roll)` (pays anima through `use_technique`, rolls with the grant's value at the cast's power); `resolve_challenge` casts for a TECHNIQUE source; `castable_technique_sources` (`services.py`); missions' `technique_to_cast` (`world.missions.services.challenge_options`); `CAST_ENTRY_PAID` names the cost on the action list (`actions.player_interface._name_cast_costs`). See `mechanics.md` "Casting a capability".
- **Condition percent targets (#5381, fade rate #5579):** the `condition_intensity_percent` (build rate), `condition_penalty_percent`, `condition_fade_percent` (fade rate: `get_condition_fade_percent_modifier(character_sheet, condition)`, applied by `_passive_fade` in `decay_all_conditions_tick` only; `decay_at_fade_rate(amount, percent)`; held instances counted in `DecayTickSummary.fade_held`) and `condition_control_percent` categories (`CONDITION_PERCENT_CATEGORY_NAMES`); `ModifierTarget.target_condition` (FK `ConditionTemplate`, SET_NULL) names the condition, required in those categories and refused elsewhere (`clean()`, one target per category and condition); `ModifierTarget.get_for_condition(category_name, condition_id)` (cached). Readers in `world.conditions.services`: `get_condition_build_rate_percent_modifier`, `get_condition_penalty_percent_modifier`, `get_condition_control_percent_modifier` (each `(character_sheet, condition)`), applied by `_built_severity` in `apply_condition`, `bulk_apply_conditions` and `advance_condition_severity` (opt out with `apply_build_rate=False`) and by `_check_modifier_for_target`. Required content row `condition-percent-targets-linked`. See `conditions.md` "A card's percent on a condition".
- **Botch immunity targets (#4386, ADR-4386):** the `botch_immunity` category; `ModifierTarget.target_check_category` (FK `CheckCategory`) and `target_scope_check_type` (FK `CheckType`), exactly one set on such a target and neither elsewhere (`clean()`, a unique constraint per scope); `ModifierTarget.botch_immunity_targets_for(check_type)` (cached, the active targets for a check's type or category). The `ModifierTarget` admin shows the scope fields and lists every authored grantor. See `mechanics.md` "Levers" and `checks.md` "Niche botch immunity".
- **Maneuver effects (#4783, ADR-4783-A):** `ManeuverEffect` (`key`, `base_value`, `notes`; twelve
  fixed rows, admin edit-only) holds each combat maneuver's numbers (Charge to hit, damage and
  reach; Cover escape bonus; Succor and Interpose partial protection; Rally morale and surge
  intensity; the Strike's base and bare-hands damage, miss intensity and intensity to hit, #4858). `ModifierTarget.scope_maneuver_effect` / `scope_effect_kind` (category
  "maneuver_effect") let any modifier source target one effect or one kind across maneuvers.
  `effect_value(sheet, key)` and `effect_modifier_total(sheet, key)` in
  `world/mechanics/effect_targets.py`; `get_maneuver_effect(key)`,
  `ensure_maneuver_effect_rows()` (the seeder) and `ensure_maneuver_effects()` (rows plus
  category) in `world/mechanics/maneuver_effects.py`; `EffectKind`,
  `ManeuverEffectKey`, `MANEUVER_EFFECT_KIND`, `MANEUVER_EFFECT_DEFAULTS` in
  `world/mechanics/constants.py`. Replaced `CHARGE_CHECK_BONUS`/`CHARGE_DAMAGE_BONUS`/
  `CHARGE_MAX_HOPS`, `FLEE_COVER_BONUS`, `FleeConfig.cover_bonus`, the combat
  `RALLY_MORALE_PER_LEVEL`, the interpose divisor, the succor partial tier and
  `CovenantRoleActionScaling`. See `mechanics.md` "Maneuver effects".
- **Technique effect scopes (#4822, slice 2 of #4783):** `ModifierTarget` gained `scope_technique`,
  `scope_gift`, `scope_technique_function`, `scope_damage_type` and `scope_resonance` (they
  combine; unset means any; a technique scope needs a kind and no single maneuver effect;
  `modifier_target_technique_scope_needs_kind`), and `EffectKind` gained `CONDITION_SEVERITY` and
  `CONDITION_DURATION`. Readers in `world/mechanics/effect_targets.py`: `technique_effect_context`,
  `technique_effect_targets`, `technique_effect_total`, `TechniqueConditionBonus`
  (`for_cast(...).for_target(...)`) and `effect_modifier_total(kind_wide=False)`; the frozen `TechniqueEffectContext` is in
  `world/mechanics/types.py`. Wired to a flat damage term per profile in combat
  (`TechniqueDamageBonus` in `technique_resolver.py`) and to the severity and duration of a
  technique's own conditions in combat, scene casts and passive techniques
  (`bonused_severity`, `bonused_duration` in `magic/services/condition_application.py`). Opponent
  scopes shipped in #4823 (see below); derived and sized amounts are #4824. See `mechanics.md`
  "Technique effect scopes".
- **Opponent scopes (#4823, slice 3 of #4783):** `ModifierTarget` gained `scope_opponent_property`
  (FK `Property`) and `scope_opponent_condition` (FK `ConditionTemplate`), with the technique scope
  rules (they combine, need a kind, never ride with one maneuver effect) and
  `has_opponent_scope`. `opponent_facts(target)` returns the frozen `OpponentFacts`
  (`world/mechanics/types.py`), `opponent_targets_exist(targets)` gates the read, and
  `TechniqueConditionBonus.for_cast(sheet, technique).for_target(target)` works out the condition
  severity and duration per target; `apply_technique_conditions` takes it as `target_bonus`.
  `TechniqueDamageBonus.read_opponent` / `for_type(type, opponent)` cache per (damage type,
  opponent). Not built: opponent scopes on a single maneuver effect, to hit, or derived and sized
  amounts. See `mechanics.md` "Opponent scopes".
- **Volatile objects set off in a fight (#4154):** one service,
  `world.combat.services.detonation.detonate_volatile_object`, serves the guardian redirect,
  a capability attempt and a technique cast; it catches only active ENEMY-allegiance
  opponents at the object's spot, spends the object and posts one line. A technique trigger
  deals the cast's damage times `PropertyDetonation.amplify_percent` / 100; any other trigger
  applies the pool's damage for the check's outcome tier. Equipment as a capability source
  stays open as #4445. See `mechanics.md` "Volatile objects" and `magic.md` "Cast at a
  volatile object".
- **Things take damage (#5350):** `PropertyDurability` (a property's toughness level and profile)
  and `ObjectDamage` (a pool's damage and `broken_at`, play state) in `world/mechanics/models.py`;
  `world.combat.services.thing_damage` (`strike_thing`, `damage_thing`, `thing_pool`,
  `things_to_strike`) serves `door break`, the conjured barrier and a Strike declared at a thing
  in a fight round (`declare_strike_thing`). A blow at a target that cannot defend itself lands
  as a critical hit; a point-blank ranged blow at one that can lands as an ordinary hit
  (`world.combat.services.defenselessness`). See `mechanics.md` "Things take
  damage".
- **Repair is a project (#5350):** `StructureRepairDetails` in `world/room_features/models.py`,
  `start_structure_repair` / `complete_structure_repair` in `world/room_features/services.py`,
  `StartStructureRepairAction` (`repair <thing>`), the `STRUCTURE_REPAIR` project kind, and
  `PropertyDurability.repair_threshold` / `repair_days`. See `mechanics.md` "Repair is a project".
- **Locks carry a level (#5350):** `ExitProfile.is_locked` and `lock_level`, read through
  `is_locked` / `set_locked` in `evennia_extensions/services/exits.py`. See `mechanics.md` "Locks
  carry a level".
- **Which room a door guards (#5829):** a door is two exits, paired by
  `world.buildings.room_services.exit_pair`. `room_the_lock_guards(exit)`
  (`world/apartments/doors.py`) names the one room a lock or bars on either of them guard: the
  bedroom at an apartment; within a building, the room the door cuts off from the entry; else the
  room in a building, then the one let to someone other than its owner, then the one with an owner,
  then the one the exit leads into. The lock stops those with no standing there from going in,
  from either side, and never from coming out. `IsExitRoomOwnerPrerequisite` and
  `builtin_traversal_allowed` both ask it; `door pick` and a blow at either exit reach what holds
  the door (`holding_halves`). `window open` / `window close` still ask about the room the window
  is in (`door=False`). When `link_rooms` makes a way round a held door, a lock or bars that would
  turn to the other room move to the door's other exit, and the link is refused where neither exit
  would still guard the same room (`guards_turned_by_a_new_way`, `move_guard`). An apartment door ignores a lock or bars on the way out. Where the two exits
  guard different rooms, the person has standing in both, and each room has another way out that is
  not locked or barred, `lock` and new bars go on both exits (`exits_a_lock_moves`,
  `exits_bars_go_on`). When the door is the last way out of one of the rooms, they go only on the
  exit that guards that room, so whoever is inside can still leave.
- **Volatile object kind builder (#4154):** a superuser admin page per volatile `Property`
  (`web/admin/volatile_kind_builder/`, `_volatile_kind/<property_pk>/`, `/new/`, `/pick/`):
  edits the property, its `PropertyDetonation` (pool and `amplify_percent`) and the
  `Application` rows for it on one page in one save, and links each default challenge
  template to the property through `ChallengeTemplateProperty` and an approach copied from the
  template's check type. See
  `src/web/admin/CLAUDE.md`.
- **Power Builder (#5066 item 8):** a superuser admin page per `Application`
  (`web/admin/power_builder/`, `_power_builder/<pk>/`): edits the application, compares every
  technique and other source of its capability at a reference character, lists near misses and
  adds a technique on a gift and path. See `mechanics.md` "Power Builder".
- **The Bonuses band and the shared bonus valuation (#5206):** `distinction_effect_value` and
  `value_held_effects` (`services.py`) value a held distinction effect with amplification and
  immunity for any caller, rows or none; `get_modifier_breakdown` calls them.
  `bonuses.bonus_groups` groups, values and filters every bonus by kind;
  `bonus_groups_for_sheet(sheet)` feeds it a sheet's rows, worn crafted pieces and the
  equipment walk (`equipment_walk_target_ids`), and the character-creation waiting sheet feeds
  it a draft's cards. New column `ModifierTarget.spent_at_creation` (migrations 0484 and 0485)
  marks the bonuses creation uses up, which the band leaves out. `ModifierTarget.roll_lane` is
  the lane a roll prices a target's sized modifiers in (CHECK for every target the check seam
  reads), read by the band. `terms.py`'s `term_label` / `term_definition` name and define a target the
  same way on a card and on the sheet. See `mechanics.md` "The Bonuses band".
- **Levers (#4394):** five `ModifierCategory` rows (`income`, `reputation_gain`,
  `relationship_gain`, `comfort`, `fatigue_cost`) read at one seam each through
  `world/mechanics/levers.py`; see `mechanics.md` "Levers". Fatigue by pool (#5381):
  `fatigue_cost` / `physical`, `social`, `mental` beside the general target, `fatigue_regain` /
  `<pool>` and `fatigue_capacity` / `<pool>` (`FATIGUE_POOL_TARGET_NAMES`), read in
  `world.fatigue.services`; `lever_totals` and `lever_targets` read several targets of one
  category in one query. The card levers #5381 added that never touch a tagged check: `gear_percent` / `allure`,
  `majesty` (`gear_percent_bonus`), `social_defense` / `tier`, `subtle_tier`, `trusted_tier`
  (`checks.social_target.social_defense_tiers`), `thread_cost` / `relationship_imbue_percent`,
  `relationship_pull_flat` (`magic.services.threads`), `reputation_loss` / `general` and
  `fame_gain` / `general` (`societies.renown`), `check_rank` / `social`
  (`checks.services.social_rank_shift`); `lever_words(category, target)` gives a lever's
  words by its two names. Beside them: `DistinctionPurseDrain.is_random` /
  `takes_whole_purse` and `Distinction.granted_condition` (see `distinctions.md`).
- **Models:** `ModifierCategory`, `ModifierTarget`, `ModifierSource`, `CharacterModifier`, `ConsequenceEffect`, `ObjectProperty`, `ChallengeTemplateProperty`, `PropertyDamageModifier` (#1793), `PropertyDetonation` (#2210; `amplify_percent`, #4154), `SituationTemplate`, `SituationChallengeLink`, `SituationTrapLink` (#1625), `SituationInstance`
- **Key Functions:**
  - `instantiate_situation(template, location) -> SituationInstance` (#1625) — mints
    a SituationInstance + materializes its SituationTrapLink rows into Trap rows.
    Traps only; does not mint ChallengeInstances (see mechanics.md Situation System).
  - `property_damage_bonus(target, damage_type) -> int` (#1793) — sums `PropertyDamageModifier`
    rows for a target's active `Property` set; folded into combat technique damage in
    `CombatTechniqueResolver.plan_profile` (`world/combat/services/`)
  - `volatile_object_property(target) -> ObjectProperty | None` (#2210) — the
    `ObjectProperty` row making `target` "volatile" (its `Property` carries a
    `PropertyDetonation`), or `None`. Consumed by combat redirect resolution
    (`world/combat/services/`'s `_try_technique_interpose` REDIRECT branch) — see
    combat.md's Redirect section — and, since #4154, by the declared-challenge post-pass
    and the technique resolver when a capability attempt or a cast sets the object off.
  - `get_modifier_total(sheet, modifier_target) -> int` — Spec D PR1: invokes equipment
    walk (`passive_facet_bonuses` + `covenant_role_bonus`) when category is in
    `EQUIPMENT_RELEVANT_CATEGORIES`
  - `get_modifier_breakdown(sheet, modifier_target) -> ModifierBreakdown` — with sources, immunity, amplification
  - `create_distinction_modifiers(char_distinction) -> list[CharacterModifier]`
  - `world/mechanics/lever_rows.py` (#5581) — `missing_lever_rows() -> list[MissingLeverRow]`,
    `create_missing_lever_rows(*, written_by=None) -> LeverRowsCreated` (every `LEVER_TARGETS`
    row the database lacks; the Modifier target list's "Create the missing lever rows" page,
    `admin:arxii_modifiertarget_create_lever_rows`, and `ensure_lever_targets`) and
    `create_condition_card_levers(conditions, *, written_by=None) -> LeverRowsCreated` (a
    condition's build rate, penalty and fade rate targets; the Condition template list's
    "Create card levers" action). Create only, credited to the operator. Required content row
    `lever-rows` lists the missing rows (mechanics.md, "Lever rows created for staff")
  - `world/seeds/default_rows/` (#5607, #5609, #5640, #5660, #5662, #5669) — `default_specs() -> tuple[DefaultSpec, ...]`
    (every listed write, in the order a press makes them), `missing_default_rows() ->
    list[MissingDefaultRow]` and `create_missing_default_rows(groups, *, written_by=None) ->
    DefaultRowsCreated`, which does the writes of the groups staff ticked. `DEFAULT_ROWS` is the part
    of the list that needs nothing read from the database; `facts.read_facts()` reads the rest (the
    languages, the stage 1 Paths, the placeholder fighting styles, the level 2 unlocks, whether a role
    already teaches the anima ritual, #5603). Four spec
    kinds (`specs.py`): `RowSpec` creates a missing row, `FillSpec` fills a column that is null or
    blank, `LinkSpec` adds a many-to-many link the row lacks, and `ChangeSpec` changes a listed value
    from its listed old one. The rows are in `first_rows`, `magic_rows`, `named_rows`,
    `condition_rows`, `play_rows`, `pressure_rows` (surges, Berserk's compulsion, unsettled auras,
    the settling and retuning rites, #5660), `people_rows` (sunlight and blood hunger, the Lycan's
    moon, the check that resists an NPC's social action, #5662), `system_rows` (covenant levels,
    honored deeds, standoffs, conjured walls, companion defeat, sizing up a foe, level in magic,
    #5662), `vow_rows` (the front-line vow, vow specialties, perks and picks, #5669), `style_rows`
    (fighting styles, what each Tradition favors, training, unseen casting, #5669) and
    `setting_rows` (relationship tiers, claws and fangs, tools, creation wording, harmful
    conditions, starting areas, Ceremony Rites, stored levels, two card effects, renamed skills,
    #5669). The changed values are in `corrections` (the layered species too, #5662), and the
    sentence the page shows beside a group that changes play is in `notes.GROUP_NOTES`. `reader.py` works out what is
    missing and `writer.py` does it in one transaction, validated, credited to the operator and
    logged. **Each write is done once**: `DefaultRowRecord` (`world/seeds/models.py`: `key`, the
    list's own key for the write, and `row_id`, the row it was done to) means a row staff renamed is
    still found, and one they deleted, unlinked, blanked or set back is left alone (ADR-5640). Nothing
    is deleted and no link is removed. A write whose row is missing is listed blocked, and one that
    needs a row of a group that is not ticked names that group. The superuser page "Create the missing
    default rows" is `admin_default_rows` (`web/admin/default_rows_views.py`); Required content row
    `default-rows`. Beside it, `ensure_canonical_check_outcome` and the other `ensure_*` helpers
    correct a drifted row, so this writer never calls them
  - `ensure_aspect_target(aspect) -> ModifierTarget | None` (#4827) — the aspect-category target
    (`ModifierTarget.target_aspect`) a card's `+N <aspect>` lands on, created if missing; called by
    `AspectAdmin.save_model` and `world/seeds/levers.py:ensure_aspect_targets`; read by the check
    seam's ASPECT block (checks.md, "The aspect lever")
  - `rename_skill_target(skill, old_name) -> ModifierTarget | None` (#5669): gives a renamed
    skill's bonus row the new name, unless staff named the row or another row has the name. The
    Skill, Trait and Combat style admins call it through `skills.admin_shared`
  - `ensure_skill_target(trait) -> ModifierTarget | None` (#4820) — the stat-category target a
    skill's bonuses land on, created if missing; called by `SkillAdmin.save_model` and the
    Distinction Builder's paste at create time
  - `trait_modifiers_for_sheet(sheet, traits) -> dict[int, int]` (#4820, stats #4730) — the
    modifier a roll on each skill or stat gets, for the sheet's `SkillEntry.modifier` and
    `buffed_stats`; cards, conditions and worn equipment (crafted pieces, the equipment
    walk) all count
  - `delete_distinction_modifiers(char_distinction) -> int`
  - `passive_facet_bonuses(sheet, target) -> int` (Spec D §5.2) — sums tier-0 FACET
    `ThreadPullEffect` contributions per worn item, plus the worn facets' own
    `FacetEffectBonus` rows on a maneuver-effect target (#4815, `amount_tenths` of the FACET_EFFECT_BONUS lane at the facet thread's rung, #5093); called by `get_modifier_total`
  - `covenant_role_bonus(sheet, target) -> int` (Spec D §5.6, #985) — loops
    `currently_engaged_roles()` × equipped items; compatible slot adds `role_bonus`
    (stacks on combat's gear read); incompatible slot adds `max(0, role_bonus -
    gear_stat)`; 0 when no roles engaged. `role_base_bonus_for_target` and
    `item_mundane_stat_for_target` now wired (#985)
  - `resolve_challenge(character, challenge_instance, approach, capability_source, *, extra_modifiers=0) -> ChallengeResolutionResult` — resolve a character's action against a challenge. The roll gathers the character's modifiers (worn items, buffs, conditions, distinctions, the active scene's modifiers) once, before it, and the stored `ConsequenceOutcome` breakdown is that same one, with the capability source as a CAPABILITY row (#4629). `ResolutionContext.target` is now populated from `challenge_instance.target_object` (#2503, was always `None`), so an `EffectTarget.TARGET` consequence lands on the actual object.
  - `select_consequence(character, check_type, difficulty, consequences) -> PendingResolution` — generic: perform check + select weighted consequence (in `checks/consequence_resolution.py`)
  - `apply_resolution(pending, context, *, deals_lethal_hit=True) -> list[AppliedEffect]` — generic: dispatch ConsequenceEffects (in `checks/consequence_resolution.py`). A result ticked "Can kill" with no damage of its own then deals `deal_lethal_hit(target, level, *, source_character=None)` (`mechanics/effect_handlers.py`, #5664): health to 0, then one blow of the level past it. `killing_consequence_ids(character, rows)` (`checks/display.py`) is what the card and the confirmation warn from
  - **Bare-object affordances (#2503, ADR-0147):** `Application.default_template` (nullable FK
    to `ChallengeTemplate`) is a curated gate — when set, `get_available_actions` also
    synthesizes an `AvailableAction` straight from an `ObjectProperty` match on any object at
    the location (no authored `ChallengeInstance` needed), via `_bare_object_actions`. Surfaced
    through a second action backend, `ActionBackend.WORLD_INTERACTION` (`ActionRef.application_id`
    + `target_object_id`); `dispatch_player_action` re-validates, mints via
    `instantiate_challenge(resolved_default_template, location, target_object)`, then resolves
    through the same `resolve_challenge()`. `stage_property(target, property_, value=1)` — the
    GM improv upsert wrapping `ObjectProperty.objects.update_or_create` (used by
    `StagePropertyAction`, see the Actions section). See
    `docs/architecture/action-template-pipeline.md`'s "Bare-Object Affordances" section.
- **Categories:** stat, magic, affinity, resonance, action_points, development, height_band,
  condition_control_percent, condition_fade_percent, condition_intensity_percent,
  condition_penalty_percent, goal
- **Constants (Spec D PR1):**
  `EQUIPMENT_RELEVANT_CATEGORIES = frozenset({"stat", "magic", "affinity", "resonance"})`
  — gates the equipment modifier walk in `get_modifier_total`
- **Pattern:** `DistinctionEffect` → `ModifierSource` → `CharacterModifier`. Equipment
  bonuses flow through `passive_facet_bonuses` + `covenant_role_bonus` (called inline
  by `get_modifier_total`, not stored as `CharacterModifier` rows). **Exception (#1834):** a
  resonance-category `DistinctionEffect` never enters this pattern at all — no
  `ModifierSource`/`CharacterModifier` row — it flows through
  `reconcile_distinction_resonance_grants` (the `DistinctionResonanceGrant` sidecar in
  `world.magic`) instead. A POWER-category `DistinctionEffect` (potency) is unaffected and
  follows the pattern normally.
- **EffectType values** (`world/checks/constants.py` — dispatched by `world/mechanics/effect_handlers.py`):
  - Pre-#1018: `APPLY_CONDITION`, `REMOVE_CONDITION`, `ADD_PROPERTY`, `REMOVE_PROPERTY`,
    `DEAL_DAMAGE`, `LAUNCH_ATTACK`, `LAUNCH_FLOW`, `GRANT_CODEX`, `MAGICAL_SCARS`,
    `LEGEND_AWARD`, `CAPTURE`, `ESCAPE_CAPTIVITY`, `RESCUE_CAPTIVE`
  - Added in #1018: `CREATE_POSITION`, `MOVE_TO_POSITION`, `SEVER_EDGE`,
    `CONNECT_EDGE`, `GRANT_FLIGHT`, `REMOVE_FLIGHT` (since #4608 a fall, not a landing:
    `ground_flier` hands an airborne target to the plummet rules; a combat opponent lands at
    once with the fall damage on its health)
  - Added in #1697: `SET_RELATIONSHIP_CONDITION`, `SHIFT_AFFECTION`
  - Added in #2037: `GRANT_DISTINCTION` — `ConsequenceEffect.distinction` FK (CASCADE, mirrors
    `property`) + `distinction_rank` (nullable, mirrors `property_value`; null = advance one
    step). Handler `_grant_distinction` calls the shared `distinctions.grant_distinction` seam
    with `origin=DistinctionOrigin.CONSEQUENCE_POOL`; a `DistinctionExclusionError` is caught
    and turned into a skipped `AppliedEffect` (mirrors `_apply_capture`'s
    `AlreadyCapturedError` skip pattern) — never crashes the surrounding resolution.
  - Added in #3071: `GRANT_SECRET` — mirrors `GRANT_CODEX`'s shape (`ConsequenceEffect.secret`
    FK, CASCADE, nullable) but not its bypass: `_grant_codex` deliberately hand-rolls
    `get_or_create(status=UNCOVERED)` to stay below `grant_codex_entry`'s full-KNOWN grant,
    while `_grant_secret` calls the canonical `world.secrets.services.grant_secret_knowledge`
    directly — `SecretKnowledge` has no UNCOVERED-equivalent status field to bypass; holding
    the row at all already means the fact is known, and `knows_category`/`knows_consequences`
    are two independently-unlockable boolean layers on top. Left at their defaults (`False`),
    that call already IS the "a scene hands you a lead, not the answer" grant. Skips gracefully
    (mirrors `_grant_codex`) when the character has no `RosterEntry`.
  - Added in #4501 (trials, spec #4343): `TECHNIQUE_TRAINING` (`technique` FK, `training_points`,
    `training_meter_size`, `grants_technique_outright`) trains or grants the technique an entry
    opens, through `learn_technique` (origin `TRIAL`, prerequisites still checked) and
    `credit_technique_progress`; `GRANT_CODEX.grants_known` makes the entry KNOWN through
    `grant_codex_entry`; `MAGICAL_SCARS.scar_is_cosmetic` queues a cosmetic Mage Scar
    (`PendingAlteration.is_cosmetic`, never gates advancement). `Consequence.deliberately_free`
    / `free_reason`. Save rules: `world/checks/trial_rules.py`. `grant_codex_entry` now also
    announces the techniques a newly known entry opens (`codex.services.techniques_opened_by`).
- **Integrates with:** distinctions (modifier sources), conditions (modifier sources), traits (stat modifiers),
  action_points (AP modifiers), goals (the goal point levers; goal domains were removed by #5381), positioning (reshape handlers in effect_handlers.py)
- **The effect layer is lore-authorable (#3071):** `checks.consequence`,
  `checks.consequenceeffect`, `actions.consequencepool`, `actions.consequencepoolentry` are
  registered in `CONTENT_MODELS` (`core_management/content_export.py`) — the load-bearing gap
  the anti-reinvention ledger flagged: the template/link layer (`ChallengeTemplate`, mission
  routes) was already lore-authorable, but the layer that actually FIRES a reward
  (`ConsequenceEffect`, via `apply_all_effects`) was seeder/admin-only. `ConsequencePool`
  already carried `NaturalKeyMixin` (#1871, keyed `name`) but was never registered.
  `Consequence` is keyed `(outcome_tier, label)`, `ConsequenceEffect` is keyed `(consequence,
  execution_order)` — neither is DB-enforced (mirrors `ActionEnhancement`, #3034: several
  production seeders write these tables via `.objects.get_or_create()`/`.objects.create()`
  directly). `ConsequencePoolEntry` is keyed `(pool, consequence)`, backed by the pre-existing
  `unique_pool_consequence` constraint (mirrors `TechniqueVariant`, #3034). All four now carry
  `CreditedContent` (their prose fields — `Consequence.mechanical_description`,
  `ConsequencePool.description`, and several `ConsequenceEffect` narrative-payload fields —
  are classified in `core_management/prose_fields.py`). Rows are authored-only (every
  production creation site is a seeder/factory, no player-facing mutation path), so no
  `EXPORT_FILTERS` row-level split was needed.
- **Source:** `src/world/mechanics/`
- **Details:** [mechanics.md](mechanics.md)

### Items & Equipment
Items, equipment, inventory, and currency. Spec D PR1 shipped facets, equip/unequip

- **Natural weapons (#4898, slice 4 of #4844):** `Gift.natural_weapon_template` (nullable FK
  to an Unarmed `ItemTemplate`, PROTECT) and the marker `ItemInstance.natural_weapon_gift`
  (nullable FK to `Gift`, PROTECT, `related_name="natural_weapon_items"`, readonly in admin).
  `world/items/services/natural_weapons.py`: `provision_natural_weapon(sheet, gift)`
  (idempotent, never adopts a plain copy; called from `grant_gift_to_character` and the
  covenant role grant), `deprovision_natural_weapon(sheet, gift)` (losing the gift: NPC
  copy, beta reset, gift admin and API delete), `deprovision_all_natural_weapons(sheet)`
  (deleting the body: `Character.at_object_delete`, the sheet admin), `is_natural_weapon(item)` (the marker, no query), `require_removable`.
  Exceptions `NaturalWeaponNotRemovable`, `NaturalWeaponInTheWay`. Every removal path refuses
  one (backstops in `unequip_item`, `set_item_holder` and `destroy_consumed_item_instance`);
  `covered_regions` skips it; Required content `natural-weapon-templates`. The character
  sheet payload's `natural_weapons` (`NaturalWeaponEntry`, owner and staff only; the
  weapon then leaves their Wearing list) feeds the Physical section's Natural weapons
  block. See docs/systems/items.md ("Natural weapons").

- **Item template family pages (#5041):** four proxy models on `ItemTemplate` (no table):
  `WeaponTemplate`, `ArmorTemplate`, `ShieldTemplate`, `WornTemplate` (clothing and jewelry),
  each with `family_kinds` (`WEAPON_TEMPLATE_KINDS` / `ARMOR_TEMPLATE_KINDS` /
  `SHIELD_TEMPLATE_KINDS` / `WORN_TEMPLATE_KINDS` in `world/items/constants.py`) and an
  `ItemTemplateFamilyManager` that keeps only those gear archetypes. Each has its own admin
  page in `world/items/admin.py` showing only its family's fields; the all-kinds
  `ItemTemplateAdmin` stays for everything else. Shared admin pieces (inlines, all
  `extra = 0`; `ItemTemplateAdminBase`; `ItemTemplateFamilyAdminBase`) live in
  `world/items/template_admin_parts.py`. `credited_content_models()` leaves every proxy out (the `Skill` proxy of `Trait` too).
  See docs/systems/items.md ("Authoring pages").

- **Enchantment authoring (#3430):** `ItemCheckModifier`/`ItemTemplateProperty`
  (template check-bonus + default-Property authoring; `checks/services.py`'s
  `collect_check_modifiers` EQUIPMENT block is the runtime consumer of the former,
  `materialize.apply_template_properties` of the latter) were runtime-wired but
  shell-only — now inline on `ItemTemplateAdmin` and the family pages
  (`ItemCheckModifierInline`/`ItemTemplatePropertyInline`,
  `src/world/items/template_admin_parts.py`). New `ItemTemplate.requires_attunement` gates a
  flagged template's `ItemCheckModifier` contribution and `use_item` dispatch on
  `ItemInstance.attuned_to_character_sheet`: the EQUIPMENT block's queryset
  constrains equipped-and-attuned to the SAME joined instance in one `.filter()`
  call (apply-once stacking — two equipped instances, one attuned, contributes
  once, never doubled); attunement writers are unchanged (touchstone ritual +
  admin). See docs/systems/items.md ("Enchantment authoring").
  #4628: `ItemCheckModifier.modifier_size` + `QualityTier.modifier_level` put a worn
  item's check bonus on the check lane's value table (level from the best worn
  instance's quality tier); `CharacterEquipmentHandler.crafted_modifier_by_piece`.

- **Fashion vocabulary (#2907):** `Silhouette` (the wearable FORM — umbrella
  hierarchy, `WearFamily`, prose skins via `silhouette_prose_noun`: cut/garments,
  setting/jewelry) with `ItemTemplate.silhouette` (authored default) +
  `ItemInstance.silhouette` (family-validated crafter pick at making;
  `effective_silhouette` resolves the fallback); `Style` re-ruled
  cultural/historical (`origin`, `era` current/ancient, `founder` persona FK —
  intent adjectives rejected as Accent-redundant); seed cluster `fashion`
  (47 PLACEHOLDER forms + 9 registers). Modeling economy: `CachetWallet` +
  `ShowcaseState` toggle (`ShowcaseAction`/`CmdShowcase`), entrance
  auto-stake → `FashionShowing` ledger → weekly-cron settlement
  (`settle_fashion_showings`; never immediate), acclaim on items/outfits +
  Silhouette/Style vogue momentum. Coverage ruling (#2965, ADR-0194): accents
  multiply per visible slot, prestige per-piece, legend pierces concealment;
  `compute_worn_visibility` + `RevealAction`/`reveal`. See docs/systems/items.md.

- **#2862-review gap closures (#2869 follow-through):** telnet `hazard endure`/`hazard retreat`
  (hazard prompt answers — the prompt now names them), `turf` / `turf push <crew>`
  (turf status + the war's opening move), `gm shade <character>` (GM tool; the only
  caller `apply_shade_undeath` has ever had), the `inventory` burden line
  (encumbrance was invisible before), the `weather` and `justice_laws` seed clusters
  (`world/seeds/weather_content.py`, `world/seeds/justice_laws.py` — the latter is
  what makes crime mint heat at all), the Shade anchor + daily-drain production seed,
  and admin for `MarketStall` (where a fence gets placed), `Turf`,
  `CarriedBody`, `AppetiteUpkeep`(+receipts), `FeedingRecord`, `HazardResponseState`.
- **The underworld (#2862, ADR-0185):** the fence (`MarketStall.stall_kind=FENCE`,
  `sell_to_fence` — the first sell-to-NPC path; first consumer of `ItemTemplate.value`;
  first live heat producers for the dormant `contraband`/`smuggling` CrimeKinds, AreaLaw-
  weighted); Dust/Haze intoxicant ladders (`condition_template` override on INTOXICATE —
  Dusted's pass-out reaches the dream realm via the built Unconscious rule; Hazed cannot
  drop anyone); `CraftingRecipe.required_feature_kind` (LAB hardcode generalized — drug
  refinement gates on the Workshop of Iniquity); `Turf` (was `NeighborhoodTurf`; since
  #4060 one row per site: an outdoor room, a NEIGHBORHOOD, WARD or CITY area) +
  `turf_services` (grip/flip; writes the site's `StatKey.CRIME`, re-targets CRIME_KICKUP
  and the site's TERRITORY stream, provokes Retaliation crises); **territory (#4060):**
  `societies.territory` — land units are outdoor rooms, yield at the lowest controlled
  rung per `ControlKind`, one `TERRITORY` `OrgIncomeStream` per held `Domain`/`Turf`
  recomputed at accrual (ADR-0319); the orphaned gang-turf project machinery finally moves state via
  `complete_gang_turf` + `start_gang_turf` action); guard pressure scales with area
  CRIME (`area_stat_total` in locations services); 7 RESTRICTED criminal missions on a
  covert board + first `MissionCategory` rows + the standing smuggling route
  (`TaskTemplate` + linked mission — the dual-execution bridge); seeds in
  `world/seeds/underworld.py` (cluster `underworld`), all PLACEHOLDER.
- **Consumables + cooking (#2852, ADR-0184):** three consequence EffectTypes
  (`RESTORE_FATIGUE` → new `fatigue.services.recover_fatigue`; `RESTORE_ANIMA` clamped —
  consumption, never regeneration; `INTOXICATE` → `imbibe`) make every edible pure content:
  a consumable ItemTemplate + deterministic on-use pool (`seed_consumable_catalog` — bread,
  stew, wine, ale, firebrandy, Cardian Ambrosia, all PLACEHOLDER). Cooking check-spine
  activation (`world/seeds/provisioning_checks.py`, cluster `provisioning`): Cooking
  skill/CheckType (wits+agility avg + Cooking, Brewing spec linked as a
  `CheckTypeSpecialization` row at weight 1.0 — #2894), the live 12-rung QualityTier
  ladder (Poor→Legendary, #2878) + the 7-rung AccentLevel ladder. **The stationless
  ITEM_CREATE recipes (Hearty Stew, Honeyed Wine, Dream Dust, Haze) + their ingredient
  ItemTemplates + skill caps moved to the lore repo (#3006 Task 4)** — the seeder no
  longer mints them (see "Production data path" above); a fresh deploy with no lore
  fixtures has the Cooking check spine but no recipes to roll it against. Event
  catering: `EventCatering` snapshot rows
  (#2869 reshaped: `designate_catering_container` flags a vessel — banquet table,
  amphora, tray — and the `put_in` path tags any consumable set out in it via
  `tag_catered_provision`; nothing is consumed, and the tag is permanent and deduped
  per (event, item), so food taken back out still counts and shuffling cannot farm
  prestige); at `complete_event` the tagged provisions' quality sum mints the host's
  Hospitality deed via `create_solo_deed` (`_award_catering_prestige` — the one
  event-completion reward hook). Items carry their catering history on examine
  ("This amphora was used for catering at ..."), rendered through the
  `LookAction` examine-extras seam (ADR-0213). Telnet: `event cater <container>`.
  **Event grandeur (#2357):** a catering-shaped sibling for once-in-a-lifetime events
  (royal wedding, coronation, grand ball) — `EventGrandeurContribution` tags a
  currency-sink spend (`contribute_grandeur`, `world.currency.services.transfer`,
  null destination) against a `GrandeurCategory` (VENUE/ENTERTAINMENT/FAVORS/DECOR —
  food stays catering's lane). At `complete_event`, `_award_grandeur_prestige` sums
  spend into a sqrt-diminishing-returns score (`_grandeur_score`, capped), mints the
  primary host's "Grandeur" deed via the same `create_solo_deed` +
  `_apply_grand_display` pipeline catering uses (independent scores — both can fire on
  one event), and — only when the event has a linked, COMPLETED `Ceremony` whose
  `ceremony_type.key` is WEDDING or CORONATION — mints an additive per-honoree deed
  (`_award_grandeur_honoree_cut`, a flat percent of the host's deed value, mirroring
  `CeremonyConfig.officiant_cut_percent`'s shape) on top of whatever `finish_ceremony`
  already awarded them (the COMPLETED gate, not merely "linked," stops an
  `abandon_ceremony`'d wedding from still paying a cut — event completion and
  ceremony finish/abandon are independent triggers). Ratified 2026-08-15: no
  `is_milestone` flag and no cooldown bookkeeping — for a ceremony-linked event the
  economic cost of the spend IS the gate; plain diminishing returns apply to every
  event alike. **Nonrefundable on cancellation** (controller-ruled, spec silent):
  `cancel_event` has no grandeur unwind — a cancelled SCHEDULED event's contributions
  stay spent (real sink, no prestige minted) as nonrefundable-deposit flavor. The
  org's existing 10% member-deed trickle (`Organization.accumulated_prestige`) feeds
  off the bigger score automatically — no new house-benefit code path. Action:
  `event_invest_grandeur` (`ContributeGrandeurAction`, treasury-sourced spends gated
  on `can_spend_treasury`
  at the Action layer). Telnet: `event grandeur <id> category=<...> amount=<n>
  [org=<name>]`. Frontend: `GrandeurPanel` on the event detail page.
services, and equipment-modifier integration. Spec D PR2 (#1031) added the generic
crafting framework and check-driven facet/style attachment. #2211 added the ITEM_CREATE
mint pipeline; #2240 made it playable web-first: `ItemCreateCraftViewSet` serves
`GET .../crafting/create/recipes/` (browse) + `.../quote/` (cost/quality) alongside the
`POST` mint, and the React `CreateItemDialog` (Wardrobe "Craft item") drives them.
#2242 added **recipe knowledge**: `CraftingRecipe.requires_knowledge` gates a pattern
behind `CharacterRecipeKnowledge` (a character↔recipe join) — open recipes stay open,
gated ones need a learned row. Both the browse endpoint and `run_crafting_recipe` enforce
it; `world.items.crafting.knowledge` carries `character_knows_recipe` / `grant_recipe_knowledge`
/ `teach_recipe` (teacher must know it), raising `RecipeNotKnown`. Discovery via the clue
loop is a future hook. #2243 added the crafting **reward loop**:
`world.items.services.pricing.appraise(instance)` (quality tier × `template.value` +
material `lore_value` → suggested worth, surfaced as the read-only
`ItemInstanceReadSerializer.suggested_value`) and **masterwork→renown**
(`world.items.crafting.reward` — a craft whose tier's `stat_multiplier` meets
`MASTERWORK_STAT_MULTIPLIER_THRESHOLD` mints a solo `LegendEntry` for the maker via
`create_solo_deed`, from `run_crafting_recipe`). Mint self-provenance now stamps
`designer_*` too (#2066/#2243). Magnitudes PLACEHOLDER.

**Theft reclamation (#2368):** `ReclamationClaim` (claimant/original-claimant sheets —
the immunity anchor never moves on assignment; `estate_claim` bridge FK; `acquired_from`
lineage) + `ClaimTraceStep` (one revealed hop per row). Services
(`world.items.services.reclamation`): `file_theft_claim` (provenance-victim gate),
`open_trace_for_estate_claim`, `assign_claim`, `advance_trace` (check-banded, one hop
per success, botch chills `TRACE_CHILL_HOURS`), `file_reclamation_accusation` (lawful
route — mints receiving-stolen-goods heat on the holder),
`execute_lawful_seizure` / `record_steal_back` (both `_return_item` → RECOVERED
provenance event clears the hot flag), `has_reclamation_standing`. API:
`/api/items/reclamation-claims/` (list/file/claimable/advance/report/take-back,
self-scoped; `claimable` lists the viewer's unfiled thefts — the filing seam). Web:
`/reclamation` (`ReclamationPage` — file at discovery, follow the trail hop by hop,
then choose lawful seizure vs steal-back; linked from the inventory sidebar). The
holder is never notified a claim exists.

- **Models:**
  - `Keepsake` (#4530, an item a player declared stands for a tie, deed, being, organization,
    person or place; scored by its subject after `keepsake_wait_days`, never by its words;
    `services/keepsakes.py`, actions `keepsake_declare` / `keepsake_release`, telnet
    `keepsake`, `GET /api/items/inventory/{id}/keepsake/`; trophies: `services/trophies.link_trophy`,
    `MissionDeedRewardLine.granted_item`; see `items.md`)
  - `DistinctionItemGrant` (#4398, a starting item a distinction mints at finalize; sibling of
    `currency.DistinctionStartingGrant`, see `distinctions.md`)
  - `QualityTier`, `InteractionType`, `ItemTemplate`, `WeaponClass` (#2879 — weighted
    strength/agility blend for `ItemTemplate.weapon_class`, replaces the small/medium/heavy
    override; see `world.combat.stat_mapping`), `TemplateSlot`, `ItemInstance`,
    `TemplateInteraction`, `EquippedItem`, `OwnershipEvent`, `CurrencyBalance`
  - `ItemFacet` (Spec D §4.2) — through-model linking `ItemInstance` ↔ `Facet` with
    `attachment_quality_tier`; unique per (item_instance, facet). `is_inherent` (#3776
    Task 4, default `False`) marks a row auto-stamped from `ItemTemplate.inherent_facets`
    rather than a crafter's `attach_facet_to_item` call — excluded from
    `assert_facet_attachable`'s `facet_capacity` count
  - `ItemStyle` — through-model linking `ItemInstance` ↔ `Style` with
    `attachment_quality_tier`; unique per (item_instance, style)
  - `Style.audacity` (#2029) — `StyleAudacity` tier (UNDERSTATED/EXPRESSIVE/BOLD/
    OUTRAGEOUS; default EXPRESSIVE) scaling how much a Style is mechanically rewarded.
    `AudacityTuning` (singleton, pk=1, mirrors `magic.RelationshipBondPullTuning`) is the
    staff-tunable per-tier multiplier (defaults 0.75/1.00/1.35/1.75); accessed via
    `get_audacity_tuning()` / `audacity_multiplier_for(style)`
    (`world.items.services.styles`). Two consumers: the passive motif-coherence bonus
    (`_compute_motif_coherence_bonus`, `world/mechanics/services.py`) multiplies each
    matched binding's quality contribution by its style's audacity multiplier; the peer
    style-presentation endorsement grant (`create_style_presentation_endorsement`,
    `world/magic/services/gain.py`) scales the base grant by the *highest*-audacity match
    when the endorsee wears multiple items whose styles bind to the endorsed resonance.
    Seeded vocabulary: `seed_style_vocabulary()` (`world/seeds/game_content/items.py`) —
    16 names, four per tier.
  - **Crafting sub-models** (`world.items.crafting`, registered under the `items` app):
    `CraftingRecipe` (one per `CraftingRecipeKind`; carries check config + AP/anima cost +
    default consumption policy), `CraftingMaterialRequirement` (ingredient rows — each
    targets **either** a specific `item_template` **or** a `MaterialCategory` (xor,
    DB-enforced); a category requirement is satisfied by any member template. Build 0a.
    `world.items.seeds_facet_reagents.ensure_facet_attach_reagent_requirement(recipe)`
    seeds a generic reagent requirement onto a FACET_ATTACH recipe, content-only, #707),
    `CraftingSkillCap` (skill-rank → quality ceiling ladder, read by the quote and the craft
    alike with `quality.crafter_skill_value`: the skill plus the recipe's specialization),
    `CraftingRecipeConsequence`
    (weighted consequence pool entry with per-row `cost_consumption` override). Replaces
    the old `FacetCraftingConfig` singleton. **Production data path (#3006):** all four
    models (+ `MaterialCategory`) carry natural keys and are in `CONTENT_MODELS`, so the
    lore repo authors/overrides recipes, skill caps, material requirements, and
    consequence rows directly; `CONFIG_PREREQUISITES["crafting"]` seeds a floor row for
    each null-`check_type`-raising kind (`FACET_ATTACH`/`STYLE_ATTACH`/`GEM_CUT`, one
    shared "Enchanting" `CheckType`, plus the FACET_ATTACH reagent default) before the
    content load so a fresh deploy is never `CraftingNotConfigured`; authored fixtures win
    via upsert. `ITEM_CREATE` recipes raise nothing when absent, so they're pure content —
    the four example recipes (Hearty Stew, Honeyed Wine, Dream Dust, Haze) moved out of
    `world.seeds.provisioning_checks` to the lore repo; that seeder now only ensures the
    Cooking check spine + QualityTier/AccentLevel ladders. See `docs/systems/items.md`
    "Production data path" for detail.
  - **`MaterialCategory`** (`world.items.models`, lookup) — a crafting-equivalence class of
    materials (e.g. "Precious Gemstones"); `ItemTemplate.material_category` FK points into it
    (specific→general, ADR-0010). The *eligibility* axis only; value-denominated requirements
    ("N value of a tier") are Build 0b, gated on the gemstone-value ladder. Crafting
    *execution* and the read-only quote both honor category requirements (#5125).
  - **Gem value model** (`world.items.gems`, Build 0b slice 1) — gem *types* are ordinary
    `ItemTemplate` rows decorated by a `GemDetails` sidecar (`quality_level` 1–15; tier =
    `MaterialCategory`; motif reuses `tied_resonance`), so they stay requirable/consumable like
    any material. A cut gem *instance* is an `ItemInstance` decorated by `GemInstanceDetails`
    carrying its size/purity/cut `GemGrade`s (one axis-discriminated lookup, `multiplier` floor
    1.0). Worth = `template.value × size × purity × cut` via `world.items.gems.services
    .compute_gem_worth`, folded into the wired `appraise()` (`services/pricing.py` → `suggested_value`).
    Accessors: `ItemTemplate.gem_type_or_none`, `ItemInstance.gem_or_none`. No standalone gem
    roster (would orphan the consumption stack); `quality_level` is a plain int, not new
    `QualityTier` rows. Mining / cut-recipe are later 0b slices.
  - **Gem adornment** (`world.items.gems`, Build 0b slice 2) — `Adornment` (standalone model,
    *not* an `ItemAttachment` subclass — that base requires a non-null `attachment_quality_tier`,
    meaningless for a grade-carrying gem) links a host `ItemInstance` to an embedded `gem_instance`
    with `narration` + `set_by_account`/`set_at`. `world.items.gems.services.adorn_item()` gates on
    `ItemTemplate.adornment_capacity` (mirrors `facet_capacity`), validates the offered instance is
    a gem and unset, embeds it (clears holder), and adds its worth to the host's `lore_value` so the
    wired `appraise()` reflects it. `adorned_materials(host)` is the queryable "materials on this
    piece" seam magic reads. Exceptions: `AdornmentCapacityExceeded` / `NotAGem` / `GemAlreadyAdorned`.
    Safe craft-time path only. **Risky prying** (`pry_adornment`, Build 0b slice 6): the risky
    end of the lifecycle — a `perform_check` (skill feeds the roll) removes a set gem; the stone
    leaves the piece either way (host `lore_value` drops by its worth), freed to the pryer's
    inventory on success or **shattered** on a botch (same shatter spine as gem cutting).
    Returns `PryResult`; spends AP up front.
  - **Gem cutting** (`world.items.gems.services.cut_gem`, Build 0b slice 3) — the risky value-add
    axis, "very much crafting": reuses a `CraftingRecipe` (`CraftingRecipeKind.GEM_CUT`) config +
    the `perform_check` primitive (crafter's `skill_trait` feeds the roll), spends the recipe's AP,
    and resolves `success_level` **directly to an improved cut `GemGrade`** (`resolve_cut_grade` —
    no `QualityTier` detour, since the framework's outcome type doesn't fit a gem grade). A botch
    (`success_level < min`) **shatters** the stone (deleted); success advances the cut ladder and
    worth recomputes. Returns `CutResult`. **Player-reachable (#3006 Task 3):** `CutGemAction`
    (key `cut_gem`, `actions/definitions/crafting.py`) wraps `cut_gem` directly — not
    `run_crafting_recipe`/the handler registry, since gem cutting has no attach/create
    handler, consequence pool, or material staging — resolving the `GEM_CUT` recipe via
    the same `_resolve_recipe_for_run` seam `run_crafting_recipe` uses (the Task 2 seeded
    default row is what makes a fresh deploy playable). `GemCutViewSet`
    (`GET/POST /api/items/gem-cuts/`, `GET .../quote/`) mirrors `ItemFacetViewSet`/
    `ItemStyleCraftViewSet`; the quote (`build_gem_cut_quote`) reports AP cost/difficulty
    plus an explicit shatter-risk sentence before the player commits. Telnet: `craft cut
    item=<id>` (`CmdCraft`). Deferred: a hard skill-value cap (`CraftingSkillCap`
    style) and the consequence-pool narrative outcomes; risky adornment prying reuses this shatter
    spine.
  - **Gem mining engine** (`world.items.gems.mining.roll_gem_haul`, Build 0b slice 4) — the pure,
    deterministic (injected `roll` seam) haul generator. One mine cycle → a common-gem **aggregate
    value** (`GemHaul.common_value`, never instanced) plus, rarely, a few **Rare-Find** gem
    `ItemInstance`s (born uncut, loose). Mine quality + minister bonus both raise the Rare-Find
    chance (base 1%) and shift every axis roll up; a find rolls 1d4 stones with `size`/`purity`
    floored above common (type not floored), top-heavy grade distribution (`_grade_index`, roll²).
    Does **not** schedule or wire domains — the weekly cron, the per-holding
    `HoldingMaterialSource` row (#2540 slice 2; was the `mine_quality` field), and the
    schema-only minister-check seam (`OrganizationOffice.feeds_check`, #2239) are the
    Build-1 wiring that *calls* this; where common value accrues is handled by
    `accrue_holding_materials` (below). All magnitudes PLACEHOLDER.
  - **Material value buckets + bulk requirements** (`world.items.gems.buckets`, Build 0b slice 5,
    generalized #2540 slice 2) — `MaterialBucket` (`world.items.materials_models`; a crafter's
    material value per category — a `MaterialCategory` — never instanced; the type-blind bulk
    source, originally gem-only). `credit_materials` / `spend_materials` / `material_value`
    (canonical mutate-then-save, not `F()`; `InsufficientMaterialStock` — kept distinct from the
    pre-existing instance-consumption `InsufficientMaterials`).
    `CraftingMaterialRequirement.required_value` (nullable, category-only, DB-constrained) is a
    "N value of {category}" **bulk** requirement: `stage_and_assert_affordable` splits value reqs
    from instance reqs — instance reqs go through `gather_consumable_pks` (0a, unchanged), value
    reqs are aggregated per category and checked against the crafter's buckets (via
    `StagedCost.bucket_spends`); `consume_cost` spends them. Named Rare-Find stones are never
    auto-consumed — only this fungible bulk source is. This is the "gem-covered table, don't care
    which" path; the primary use is still adornment. Common value crediting from mining is the
    Build-1 cron's job.
  - **Holding material accrual** (`world.items.materials_production.accrue_holding_materials`,
    #2540 slice 2 Task 2 — replaces the deleted, gem-mine-only `accrue_mine_cycle`) — the weekly
    cycle for a holding, iterating *every* `HoldingMaterialSource` row it carries (not just one).
    A `GEM_MINE` source (`quality` + `material_category`) still calls `roll_gem_haul` (`gems.mining`,
    unchanged; `minister_bonus` passthrough kept for the #2239 seam); a `BULK` source produces flat
    `quality * BULK_YIELD_PER_QUALITY` (new constant, PLACEHOLDER 100, `world.items.constants`) with
    no rare finds. Both credit **uncollected** pools on the holding's `OrgIncomeStream` — common
    value into `StreamMaterialPool` (`world.items.materials_models`, per stream/category; the gem
    analogue of `OrgIncomeStream.uncollected_pool`), GEM_MINE Rare Finds into `PendingRareFind` (a
    loose stone awaiting collection). Returns `MaterialHaul` (`common_value_by_category:
    list[tuple[MaterialCategory, int]]`, `rare_finds: list[ItemInstance]`) — the multi-source
    generalization of `GemHaul`. "Lumped with tax collection": both ride the **same** active
    `collect_org_income` dispatch (same band/graft/catastrophe loss) into the house's stock — see
    Mine collection (below). A holding with no income stream accrues nothing. Lives in a new
    top-level `world.items.materials_production` module, not `gems.mining` — it is no longer
    gem-specific, and only imports the gem roller as one of its two source-kind branches.
  - **Mine collection** (`world.items.gems.collection`, Build 0b domain-cron collection) —
    `collect_org_income` gathers the org's pending gems alongside coin and applies the *same* Tax
    Collection band + graft + catastrophe. `collect_org_materials` (renamed from
    `collect_org_gems`, #2540 slice 2) zeros the pools, credits net common value to the shared
    **`OrgMaterialStock`** (`world.items.materials_models`; `organization`+`material_category`;
    `credit_org_materials`, the stock members craft from), delivers
    `floor(count × band × (1−graft))` of the stones to the collector, and destroys the rest
    (catastrophe loses all). `org_has_pending_materials` (renamed from `org_has_pending_gems`)
    widens the empty-gate so a gems-but-no-coin mine still collects. `CollectionResult`
    (`world.currency.types`) grew `material_value_landed` (renamed from `gem_value_landed`) /
    `landed_by_category` / `stones_delivered` / `stones_lost`. Currency reaches this via a lazy
    import (FK direction preserved — currency stays free of an items dependency at load).
    Remaining sub-slices: only the minister seam
    (#2239) — the `game_clock` scheduling shipped (#2610) and the crafting draw itself shipped
    (see the currency section's `distribute_material_allowance`).
  - **Personal material sale** (`world.items.market.services.sell_materials`,
    `@transaction.atomic`, #2540 slice 2) — sells `amount` of a `CharacterSheet`'s
    `MaterialBucket` value for one category at the market's PLACEHOLDER
    `MATERIAL_SALE_RATE_PCT` (40%), coppers minted straight to the seller's purse
    (`sell_to_fence`'s mint-to-purse convention). Apostate's frictionless ruling (ADR-0234):
    unlike the fence (#2862), needs no stall, no NPC, no location gate — bulk material is
    abstract bucket value, not a physical good to haggle over. The coin computation happens
    BEFORE the bucket is touched, so a sale too small to round up to a single copper is refused
    outright rather than debiting the bucket for nothing; raises `MarketServiceError` (wrapping
    `InsufficientMaterialStock`) when the bucket falls short — nothing moves in that case.
    Surfaced via `SellMaterialsAction` (`actions.definitions.market`, key `sell_materials`,
    kwargs `material_category_id`/`amount`). Both this and `sell_to_fence` are
    `@transaction.atomic` (fix commit `32b1a8d37` — a mid-sale exception previously left a
    spent-but-unpaid seller). The org-level auto-sell sibling
    (`currency.services.auto_sell_excess_materials`) is documented in the currency section.
- **Org vault (#2540 Layer 4, `org_vault_models.py` + `services/org_vault.py`):** logical org
  custody of items — the ratified "model B with model D's access surface". `OrganizationVault`
  (OneToOne org, get-or-create; `withdraw_rank_max`, the `spend_rank_max` twin),
  `VaultHolding` (vault + OneToOne `ItemInstance` + `deposited_by`/`deposited_at`; created on
  deposit, deleted on withdrawal), `OrgVaultEvent` (append-only audit — the `CurrencyTransfer`
  analogue for items; how embezzlement gets discovered). Services (sole mutators):
  `get_or_create_org_vault`, `can_access_vault` (active membership at tier <=
  `withdraw_rank_max`), `deposit_item_to_vault` (any active member, must hold the item; holder
  goes null + `game_object` dematerialized via `usage.dematerialize_item_instance` — custody is the
  row, not the prop; withdraw materializes a fresh object),
  `withdraw_item_from_vault` (rank-gated; `to_persona` directs the item elsewhere — the
  VAULT_ITEM boon shape, its first live caller). **Collection return leg (#2540 ruling
  2026-07-20):** `VaultTransit` — collection is a mission; `collect_org_gems` mints one
  in-transit custody row per stone delivered to the collector's hands, and
  `resolve_vault_transit(organization, carrier_persona, keep_item_ids)` completes the mission:
  unlisted items resolve DEPOSITED (→ `VaultHolding` + audited event, reason "collection
  deposit"), `keep_item_ids` resolve KEPT (embezzled) behind the **double gate** —
  `can_embezzle_from` requires at least one *piloted* org leader whose dedicated
  `embezzlement` consent category (seeded under `antagonism`) admits the carrier (strict-all
  across piloted heads, PLACEHOLDER semantic), AND the carrier's explicit keep list is the
  opt-in. A KEPT stone stays in the carrier's hands and books NO vault event — the resolved
  transit row is the staff-side record; the tally-vs-deposits gap is the in-world discovery
  hook. In-transit loss deliberately not built (loss lives in the collection roll). **The
  WHERE gate is now wired** (#2540 economy wiring — supersedes the earlier follow-up note):
  `VaultDepositAction`/`VaultWithdrawAction` (`actions/definitions/org_vault.py`, keys
  `vault_deposit`/`vault_withdraw`, REST int kwargs), **`TreasuryWithdrawAction`** (key
  `treasury_withdraw` — draws coppers from the org treasury via
  `currency.withdraw_from_treasury`; the CONTROLLER RULING extending the same access
  surface to coin, not just items, cites the Layer 4 access-surface ruling on #2540), and
  **`DeliverCollectionAction`** (key `deliver_collection`, "Deliver the Take" — the
  collection mission's return leg over `resolve_vault_transit`; `keep_item_ids` is the
  carrier's embezzlement opt-in, subset-validated against the actor's own open
  `VaultTransit` rows and resolved atomically) are ALL performable only where an active
  **BANK** `RoomFeatureServiceStrategy` feature stands (a bank room on grid or an
  owner-installed bank-access decor feature — the ratified access surface; reachability-only
  handler in `room_features`, COMMAND_CENTER's shape; seeded via `ensure_bank_kind()`,
  `world/room_features/seeds.py`). Distinct from the physical room-feature
  VAULT (#2179), which secures loose items in a room. **Weekly material accrual is wired**:
  `run_weekly_economy`'s `materials` phase (`_weekly_mine_accrual`, renamed key #2540 Task 2) runs
  one `accrue_holding_materials` per holding with a `HoldingMaterialSource` row (#2540 slice 2) —
  haul amasses uncollected per ADR-0081; only an active collection delivers it.
- **New fields on `ItemTemplate` (Spec D PR1):** `facet_capacity` (max attachable facets,
  default 0), `gear_archetype` (CharField, `GearArchetype` enum choices)
- **New field on `ItemTemplate` (`inherent_facets`, #3776 Task 4):** M2M to `magic.Facet`
  (`related_name="inherent_on_templates"`) — facets this archetype always carries (a
  "Scythe" template always carries the Scythe facet). Auto-stamped onto every new
  `ItemInstance` by `ItemInstance.save()` (`is_new` branch, deferred import to avoid a
  circular import with `services/facets.py`) via `stamp_inherent_facets`; does not
  consume the instance's own `facet_capacity`.
- **New field on `ItemTemplate` (#1024):** `on_use_target_kind` (nullable `TargetKind` CharField)
  — null = self-use only; CHARACTER/ITEM/ROOM = requires an external target of that kind (validated
  by `OnUseTargetPrerequisite` before `use_item` is called); PERSONA and unknown values fail closed
- **New fields on `ItemTemplate` (touchstones, #707):** `tied_resonance` (nullable FK to
  `magic.Resonance`) + `resonance_tier` (nullable FK to `magic.ResonanceTier`) — mark a template
  as a resonance-tied touchstone; `CheckConstraint` requires both set together or both null
- **New fields on `ItemInstance` (touchstone attunement, #707):** `attuned_to_character_sheet`
  (nullable FK to CharacterSheet, `SET_NULL`) + `attuned_at` (nullable DateTimeField) — set by
  `world.magic.services.touchstones.attune_touchstone()`
- **Enums:** `BodyRegion` (17 body regions), `EquipmentLayer` (skin/under/base/over/outer/
  accessory), `OwnershipEventType` (created/given/stolen/transferred/activated/consumed),
  `GearArchetype`; `PROVENANCE_EVENT_TYPES` frozenset (GIVEN/STOLEN/TRANSFERRED — transfer
  provenance used by the lore-critical predicate); `CraftingRecipeKind` (FACET_ATTACH,
  STYLE_ATTACH, ITEM_CREATE — the mint pipeline, #2211); `CostConsumption` (NONE, PARTIAL,
  FULL); `ContainerAccessPolicy` (#1909 —
  `OPEN` / `FRIENDS` / `OWNER_ONLY`, who may take contents out of a container; steal
  bypasses it with consequences); `StyleAudacity` (#2029 — UNDERSTATED/EXPRESSIVE/BOLD/
  OUTRAGEOUS ordinal tier on `Style`)
- **New field on `ItemInstance` (#1909):** `access_policy` (`ContainerAccessPolicy`, default
  `OPEN`) — container-only; non-containers ignore it. Set via
  `flows.service_functions.inventory.set_container_policy` (owner-only).
- **Ownership + container-access gate (#1909):** a plain `pick_up`/`take_out` on a
  someone-else's-owned room item, or on an item in a container whose `access_policy` bars
  the taker, raises `OwnedByAnother` / `ContainerAccessDenied`. The single test —
  `flows.service_functions.inventory.take_requires_steal(taker_sheet, item_instance) -> bool`
  — decides room-item ownership directly and container-item access via the container's
  policy (a container item owned by the container's owner still passes on an `OPEN`
  policy — sanctioned borrowing). Sheet-less actors (GM/staff/companion tooling) always
  return `False` (legacy free-take — theft consequences are sheet-anchored). `steal`
  (below) is the deliberate bypass.
- **Steal (#1909):** `flows.service_functions.inventory.steal(character, item)` — takes an
  item that plain take refuses, transferring ownership (`OwnershipEvent(STOLEN)`, never
  destroyed) and birthing a crime-tagged, concealed `LegendEntry` deed
  (`world.societies.services.create_solo_deed`, `concealed=True` rolls Stealth to shed
  witnesses, #1824; `scene=None` when no active scene — the theft spreads cold).
  `steal_permitted(taker_sheet, item_instance) -> bool` is the target-side-only
  availability predicate (visibility = eligibility): requires `take_requires_steal` first,
  then NPC-owned holdings (owner sheet has no active `RosterTenure`) are always
  antagonism-allowed; player-owned holdings gate on `world.consent.services
  .consent_blocks_targeting(category=theft_category())` (default-deny — opt-in required).
  Lazy rows: `_theft_crime_kind()` (`justice.CrimeKind`, slug `"theft"`),
  `_theft_source_type()` (`societies.LegendSourceType`, name `"Crime"`).
- **Handlers:**
  - `character.equipped_items` (`CharacterEquipmentHandler`) — `iter()`,
    `iter_item_facets()`, `item_facets_for(facet)`, `invalidate()`
- **Key Services:**
  - **Makeover ask (#4187, `services/makeover_requests.py`):** `offer_makeover(*, user,
    target, item_instance, option_id, blend, descriptor) -> MakeoverConsentRequest`,
    `respond_to_makeover_request(request, *, accept, remember)`,
    `pending_makeover_requests_for(sheet)`, `expire_if_lapsed(request)`,
    `describe_offer` / `offer_line`; `services/usage.py`'s `makeover_outcome(user, target)
    -> ConsentOutcome` and `use_item(..., consent=)`; model `MakeoverConsentRequest`
    (`makeover_models.py`); telnet `accept makeover` / `decline makeover`
    (`offer_handlers.py`). See items.md "Makeover consent ask".
  - `equip_item(*, character_sheet, item_instance, body_region, equipment_layer) -> EquippedItem`
    — raises `SlotConflict` / `SlotIncompatible`
  - `unequip_item(*, equipped_item) -> None`
  - `attach_facet_to_item(*, crafter, item_instance, facet, attachment_quality_tier) -> ItemFacet`
    — raises `FacetAlreadyAttached` / `FacetCapacityExceeded`
  - `remove_facet_from_item(*, item_facet) -> None`
  - `stamp_inherent_facets(item_instance) -> None` (#3776 Task 4) — idempotent; creates an
    `ItemFacet(is_inherent=True)` row for every facet on `item_instance.template
    .inherent_facets` not already attached. Resolves `attachment_quality_tier` (a required
    FK with no schema default) via `QualityTier.for_score(0)` rather than a crafted value,
    since inherent facets are never crafted. Called from `ItemInstance.save()` on creation.
  - `use_item(item_instance, user, target=None) -> UseItemResult` — applies on-use pool effects;
    consumables spend a charge and are destroyed at 0 (soft- or hard-delete); non-consumable
    usable items are reusable (no charge spent, `ACTIVATED` event logged). Raises `ItemNotUsable`
    (no `on_use_pool`) or `NoChargesRemaining` (consumable at 0 charges)
  - `dematerialize_item_instance(item_instance) -> None` (`world/items/services/usage.py`) — drops
    only the game object and keeps the item row (#4474); never delete `game_object` directly.
  - `hard_delete_item_instance(item_instance) -> None` (`world/items/services/usage.py`) —
    deletes the whole footprint: ledger rows then game_object/instance; no dangling FKs
  - `destroy_consumed_item_instance(item_instance, *, preserve=None, note, event_type=CONSUMED) -> None`
    (`world/items/services/usage.py`, #4099) — THE rule for an item consumption uses up:
    soft-delete when `differs_from_template` (destroyed_at, game object out of play,
    CONSUMED event, or `event_type`), else `hard_delete_item_instance`; unequips first
    and invalidates the holder's `carried_items`. Called by `consume_item_charges`,
    `consume_materials`, building completion, shattered gems, `sell_to_fence` and
    `forfeit_item_instance`. A soft-deleted item is held by nobody: holder and
    `contained_in` are cleared (last holder: `provenance.last_holder`, from the exit
    event), a container's contents spill to where it was; holder-keyed readers also
    use `in_play()`
  - `purge_expired_soft_deleted_items(*, grace=None) -> int` (`world/items/services/cleanup.py`)
    — hard-deletes soft-deleted, non-lore-critical items past the grace period; called
    by the `items.soft_delete_cleanup` daily cron task (#1025)
  - **Crafting orchestration** (`world.items.crafting.services`):
    - `run_crafting_recipe(*, kind, crafter_account, crafter_character, item_instance, target)
      -> CraftRunResult` — atomic 8-step pipeline (pre-validate → afford → roll →
      consequence → consume → attach); raises `CraftingNotConfigured` / `CraftingCostUnaffordable`
    - `build_crafting_quote(*, kind, crafter_character, crafter_character_sheet, target)
      -> CraftingQuote` — read-only cost+quality snapshot; no mutation
    - `stage_and_assert_affordable(*, recipe, crafter_character, crafter_character_sheet)
      -> StagedCost` (`world.items.crafting.cost`)
    - `consume_cost(*, crafter_character, staged, consumption) -> dict`
      (`world.items.crafting.cost`)
    - `resolve_capped_tier(*, recipe, crafter_character, check_result) -> QualityTier`
      (`world.items.crafting.quality`)
  - **Domain wrappers** (`world.items.services.crafting`):
    - `craft_attach_facet(*, crafter_account, crafter_character, item_instance, facet)
      -> FacetCraftResult`
    - `craft_attach_style(*, crafter_account, crafter_character, item_instance, style)
      -> StyleCraftResult`
    - `compute_quality_score(check_result, *, step, min_success_level) -> int`
  - **Shared material helper** (`world.items.services.materials`):
    - `gather_consumable_pks(*, available, requirements) -> list[tuple[ItemInstance, int]]` —
      validates inventory, returns (instance, amount) allocations to consume; also used by the
      ritual path. Matches a requirement by its `material_category_id` (any member template)
      when set, else by `item_template_id` (Build 0a; ritual requirements have no category
      and their caller pre-filters to `item_template_id`, so that path is unchanged)
    - `consume_materials(allocations) -> None`: decrements each stack; a stack that
      reaches 0 goes through `destroy_consumed_item_instance` (`usage.py`, #4099), soft-
      or hard-delete, never a bare `delete()` that would leave a ghost game object
    - `consumption_restored_on_raise(items)` (context manager): entered outside the
      consuming `transaction.atomic()`, puts the items, their game objects and holders'
      contents back in memory when the block raises (the ritual perform, #4735)
    - `meets_quality_tier(inst, requirement) -> bool`
  - **Narrative acquisition** (`world.items.services.narrative_grants`, #707 — no shop/
    merchant system exists anywhere in this codebase):
    - `grant_touchstone_item_to_character(*, character_sheet, template, granted_by=None)
      -> ItemInstance` — creates one `ItemInstance` of `template`, held by
      `character_sheet`. `granted_by` is audit-only, never surfaced to the recipient
      (mirrors `award_kudos`). Called by `GrantItemAction` (`registry_key="grant_item"`,
      gated on `MinimumGMLevelPrerequisite(GMLevel.JUNIOR)`, staff bypass preserved, #2117)
      via telnet `CmdGrantItem` (`grant_item <character>=<item template name>`,
      `src/commands/grant_item.py`) and by the Mission `DeedRewardSink.ITEM` reward sink
      (`world.missions.services.rewards._route_line`, `IMMEDIATE`-dispatched, not queued)
- **Predicates on `ItemInstance`:**
  - `differs_from_template` — True if instance has any per-instance data (custom name/desc,
    lore_value, quality_tier, facets, or non-CREATED provenance); gates soft- vs. hard-delete
    at 0 charges
  - `is_lore_critical` — True if the item must never be auto-purged: `lore_value != 0`,
    OR has facets, OR has GIVEN/STOLEN/TRANSFERRED provenance
- **Usable vs consumable:** `ItemTemplate.is_usable` (an `on_use_pool` or a disguise kit effect) is the
  canonical predicate; `use_item`, `ItemUsablePrerequisite`, and the serializer all delegate to it.
  *Consumable* is the subset where `template.is_consumable` is True; consumables spend a charge
  per use and are destroyed at 0 charges. Non-consumable usable items are reusable.
- **Serializer field `is_usable`:** `ItemInstanceReadSerializer` exposes `is_usable` (bool,
  `SerializerMethodField`) — equal to `template.is_usable`. Clients gate the
  Use button on this field.
- **Serializer fields (#1909):** `ItemInstanceReadSerializer` additionally exposes
  `game_object_id`, `access_policy`, `is_currency_instrument` (has a
  `CurrencyInstrumentDetails` row — drives the Deposit affordance), and `can_steal`
  (`SerializerMethodField` wrapping `steal_permitted` for the requesting viewer — drives
  the Steal affordance). Frontend wiring: Drop/Give/Put-in/Deposit/Secure/Steal/Withdraw.
- **`UseItemAction`** (`key="use_item"`, `src/actions/definitions/items.py`) — action-layer entry
  point routing both telnet and web through prerequisites + `use_item`. kwargs: `item` (held
  instance), optional `target` (validated by `OnUseTargetPrerequisite` against
  `on_use_target_kind`). Visibility gate routes through the `can_perceive` seam (#1225): same-location
  plus the `Concealed`-condition producer contract (`ConditionCategory.conceals_from_perception`,
  per-observer detection via `ConditionInstance.detected_by`) — see ADR-0083 for the OOC
  unseen-observer transparency guarantee this composes with. Stealth witness-reduction (#1464) and
  disguise-piercing (forms) remain deferred automated producers of concealment/detection.
  Telnet: `CmdUse` (`use <item>` / `use <item> on <target>`).
- **Exceptions:** `FacetAlreadyAttached`, `FacetCapacityExceeded`, `StyleAlreadyAttached`,
  `StyleCapacityExceeded`, `SlotConflict`, `SlotIncompatible`, `ItemNotUsable`,
  `NoChargesRemaining`, `CraftingNotConfigured`, `CraftingCostUnaffordable`, `CrafterSpent`
  (its subclass: the crafter's AP or anima is short, #5775),
  `OwnedByAnother` (#1909 — plain take refused a someone-else's-owned room item),
  `ContainerAccessDenied` (#1909 — container's `access_policy` bars this taker),
  `TheftNotPermitted` (#1909 — `steal` refused: no ownership gate to bypass, or consent
  denies it) — all in `world.items.exceptions`
- **Steal + policy Actions (#1909, `actions/definitions/currency.py`):** `StealAction`
  (key `"steal"`) — gated by `CanStealPrerequisite`, which delegates to `steal_permitted`
  (the same predicate `steal` re-checks at execution time); `SetContainerPolicyAction`
  (`"set_container_policy"`) — owner-only, wraps `set_container_policy`. Telnet:
  `CmdSteal` (`steal <item>` / `steal <item> from <container>`, `commands/currency.py`),
  `CmdSecure` (`secure <container>=<open|friends|owner_only>`).
- **API Endpoints:**
  - `/api/items/quality-tiers/`, `/api/items/interaction-types/`, `/api/items/templates/`
    (read-only catalog)
  - `GET /api/items/makeover-requests/` (the caller's pending makeover asks as target, lapsed
    ones dropped) and `POST /api/items/makeover-requests/{id}/respond/`
    `{decision: grant|decline, remember: always|never|null}` (#4187; 400 answered twice,
    409 lapsed, 404 not yours)
  - `GET/POST /api/items/item-facets/` — list/attach via `craft_attach_facet`
    (owner-or-staff perm); returns `FacetCraftResult` (201 on attach, 200 on failed roll);
    `DELETE /api/items/item-facets/{id}/` — remove
  - `GET /api/items/item-facets/quote/` — `?item_instance=<pk>&facet=<pk>` — read-only
    crafting quote; returns `CraftingQuoteSerializer`
  - `GET/POST /api/items/item-styles/` — list/attach via `craft_attach_style`; returns
    `StyleCraftResult`; `GET /api/items/item-styles/quote/` — read-only quote
  - `GET /api/items/equipped-items/` — list/retrieve (read-only); equip and
    unequip route through the action layer via the WebSocket `execute_action`
    inputfunc (`{action: "equip" | "unequip", kwargs: {target_id: N, ...}}`)
    or the telnet `wear` / `remove` / `get` / `drop` commands
  - `GET /api/items/inventory/` — read-only inventory list (`.in_play()` filtered)
  - `POST /api/items/inventory/<pk>/use/` — use item on its holder; owner-or-staff gated; runs
    `UseItemAction` and returns `UseItemResultSerializer`'s fields; a refusal → HTTP 400
- **Telnet (#1866, gem cut #3006 Task 3):** `CmdCraft` (`craft`, `commands/crafting.py`) drives
  facet/style attach-detach + gem cut (`craft cut item=<id>`) through
  `AttachFacetAction`/`DetachFacetAction`/`AttachStyleAction`/`CutGemAction`
  (`actions/definitions/crafting.py`); `CmdOutfit` (`outfit`, `commands/outfit.py`)
  drives outfit CRUD through `SaveOutfitAction`/`RenameOutfitAction`/
  `DeleteOutfitAction`/`AddOutfitSlotAction`/`RemoveOutfitSlotAction`
  (`actions/definitions/outfits.py`) — the same Actions the `ItemFacetViewSet`/
  `ItemStyleCraftViewSet`/`OutfitViewSet`/`OutfitSlotViewSet` now dispatch through.
- **Template-authored default Properties (#2503):** `ItemTemplateProperty`
  (`world/items/models.py`, migration `0041`) declares which `mechanics.Property` rows a
  template's instances carry by default (e.g. a Torch template → `flammable`). Applied at the
  materialization chokepoint — `apply_template_properties(obj, item_template)`
  (`world/items/services/materialize.py`), called from `_create_item_object_db`, the single
  place any `ItemInstance` gains a physical `ObjectDB` — so every materialization path
  (character inventory, GM-staged room prop) upserts the same `mechanics.ObjectProperty` rows
  a granted-technique Property would use. `stage_prop(item_template, room)`
  (`world.items.services.staging`) is the GM stage-prop wrapper over
  `materialize_item_game_object_in_room` — see the Actions section's `StagePropAction`.
- **Pattern:** Templates define archetypes; instances hold per-item state. Equipment uses
  region + layer grid (unique constraint per character). Facets attach up to `facet_capacity`
  per item via the crafting framework; worn facets feed the mechanics modifier walk (see
  Mechanics §EQUIPMENT_RELEVANT). Crafting is data-driven: new kinds register a handler +
  author a `CraftingRecipe` row — no schema change.
- **Frontend:** `WardrobePage` (outfits, equipped items, inventory grid, item detail drawer);
  `ItemDetailPanel` shows a **Use** button when `item.is_usable` is true (disabled for
  depleted consumables), calls `POST /api/items/inventory/<pk>/use/`, and renders an inline
  result block (charges remaining / consumed / text); errors toast the backend `user_message`.
  `AttachFacetDialog` (facet-only picker surfacing rolled outcome/tier) launched from
  `ItemDetailPanel`'s action row.
- **Integrates with:** mechanics (equipment modifier walk via `passive_facet_bonuses` +
  `covenant_role_bonus`), magic (outfit trickle, `outfit_item_facet` ResonanceGrant FK,
  ritual material consumption via shared `gather_consumable_pks`; touchstone
  `tied_resonance`/`resonance_tier` FKs into `magic.Resonance`/`ResonanceTier`, #707),
  covenants (gear archetype compatibility), checks (`perform_check` + consequence pool),
  missions (`DeedRewardSink.ITEM` reward line grants via `grant_touchstone_item_to_character`;
  a Success run links the item to its deed as a trophy, #4530), stories (a won stake's ITEM
  line does the same after settlement)
- **Source:** `src/world/items/`
- **Details:** [items.md](items.md)

### Covenants
Magically-empowered group oaths with roles, a per-covenant rank
ladder, a Mentor's Vow bond system for level-mismatched parties (#1165), and a Covenant
of the Court type for master/servant pacts (#1589).

**Standing invariant:** `CovenantRole` = combat power (SWORD/SHIELD/CROWN blend
weights, speed_rank, Thread pulls). `CovenantRank` = administrative authority
(invite/kick/manage). These two axes are orthogonal — never re-merge them.

- **Models:**
  - `CharacterCovenantRole` — per-character membership row; `left_at IS NULL` =
    currently active. Fields include `covenant` FK, `covenant_role` FK, `engaged`
    boolean, `rank` FK → `CovenantRank`, `is_secondary` boolean (#2641, ADR-0159 —
    marks an engaged SECONDARY vow; at most one engaged PRIMARY + one engaged
    SECONDARY per (character_sheet, covenant type); chassis layers 1/3 never read
    secondary memberships, Layers 2/4 scale a secondary's contribution by
    `SecondaryVowConfig.potency_tenths`; see `docs/systems/covenants.md`'s
    "Secondary vows" section for the full split), `standing`
    (`MembershipStanding.CORE`/`MINOR`, #2992, ADR-0213 — MINOR is DURANCE-only,
    engages the secondary lane only, may engage it without an engaged primary
    (a waiver on the #2641 rule), and bypasses `add_member`'s level-band gate;
    see `docs/systems/covenants.md`'s "Minor covenant membership" section).
  - `SecondaryVowConfig` (#2641) — singleton (pk=1) potency dial,
    `potency_tenths` (default 6 = ×0.6), lazy-created via
    `secondary_vow_config()` (`world.covenants.services`).
  - `CovenantRole.sword_weight`/`.shield_weight`/`.crown_weight` (#2529, ADR-0149) —
    Decimal weights forming the combat-identity blend; stored on primary roles only
    (sum to 1), sub-roles delegate via `blend_weight_for(axis) -> Decimal`. Replaced
    the single-value `archetype` enum. Lore-repo content (`NaturalKeyMixin`,
    `CONTENT_MODELS`).
  - `CovenantRole` sub-role fields — `parent_role` (self-FK), `resonance` (FK →
    `magic.Resonance`), `unlock_thread_level` (PositiveInt, 0 for primary / >0 for sub-roles),
    `discovery_achievement` (FK → `achievements.Achievement`, nullable, sub-roles only),
    `codex_entry` (FK → `codex.CodexEntry`, nullable, sub-roles only).
  - `CovenantRoleActionScaling` and `CovenantScaledAction` — **removed in #4783**
    (ADR-4783-A). A vow scales a maneuver through a `VowStatScaling` row on a "maneuver_effect"
    `ModifierTarget` (see the Maneuver effects entry under Mechanics).
  - `CovenantRoleTechniqueSpecialty` (#2443, ADR-0149's 2026-07-20 amendment; **Layer 2**
    of the vow-power model) — one row per `(covenant_role, function)` keyed on
    `magic.TechniqueFunction`, `multiplier_tenths` (default 10 = ×1.0). Valid on both
    primary roles AND sub-roles — sub-role rows ADD to the parent's (unlike the blend
    weights anchor-only rule). Read by
    `covenant_role_specialty_power_term` (`world.magic.services.power_terms`).
    Lore-repo content.
  - `VowSituationalPerk` / `VowSituationalPerkSituation` / `VowSituationalPerkRung`
    (#2536 slices 1-3, ADR-0151/ADR-0152/ADR-0153; **Layer 4** of the vow-power model — "the
    point of vows", now COMPLETE) — deterministic, situational bonuses. `VowSituationalPerk` (NK
    `(covenant_role, name)`): `beneficiary` (SELF/COVENANT_ALLIES/WHOLE_GROUP), `effect_kind`
    (all four values live: POWER_BONUS/CHECK_BONUS slice 1; TIER_FLOOR/BOTCH_IMMUNITY slice 2),
    `magnitude_tenths` (no negatives — structural, `PositiveIntegerField`), `announce_template`,
    optional `check_type` scope, optional `floor_success_level` (SmallInt, canonical −10..+10
    scale — TIER_FLOOR-only, `clean()`-enforced both directions, ADR-0152). Slice 3 adds three
    scope columns (ADR-0153): `mission_category`/`mission_template` (FKs, CHECK_BONUS-only) and
    `battle_action_kind` (`BattleActionKind` CharField, CHECK_BONUS/POWER_BONUS only) — every
    non-empty scope on a row must match (AND), narrowing WHEN a fired perk applies (distinct
    from a `Situation`, which asks whether the game state holds at all). #5092 adds `roll_kind`
    (admin "Applies to", `PerkRollKind`: "Any roll" / "Attack rolls", CHECK_BONUS-only): one
    boost per attack on an opponent, matched against `SituationContext.roll_kind` (ADR-5092).
    `VowSituationalPerkSituation` (AND-composed situation attachments) + `VowSituationalPerkRung`
    (cumulative escalation tiers — rung N requires rungs 1..N-1 too, highest qualifying rung's
    magnitude replaces the base). Both inherit `SituationRequirementMixin` (#2623, ADR-0154) —
    four typed, nullable/blank parameter columns (Situation Parameters): `threshold_percent`
    (0-100), `count_threshold`, `affinity` (FK to `Affinity`), `origin_side`
    (`SituationOriginSide.OURS`/`THEIRS`, blank = side-blind). No JSON (ADR-0007). Which
    situation reads/requires which params is `SITUATION_PARAM_SPECS`
    (`world.covenants.perks.constants`); the mixin's `clean()` enforces both directions. All
    lore-repo content. Situations are drawn from `world.covenants.perks.constants.Situation`, a
    code-defined library (15 values as of #2646: slice 1's 9 plus `CHAMPION_DUEL`,
    `COMBAT_OPENED_FROM_PARLEY`, `AMBUSH_UNDERWAY`, `ALLY_INTERCEPTED_FOR_ME`, and
    `ATTACKER_AFFINITY` — the Abyssal-only attacker-typing situation renamed and parameterized to
    all three affinity rows by #2623 — plus `ON_CHOSEN_GROUND` (#2646)) with a registered
    evaluator per value
    (`world.covenants.perks.evaluators.SITUATION_EVALUATORS`) — attaching a situation to a perk
    (and tuning its params) is content; adding a new situation to the library is code.
    `world.covenants.perks.services
    .applicable_perks(subject, *, effect_kind, resolution, target, attacker=None)` is the
    beneficiary evaluation point every delivery seam calls (`effect_kind` accepts a single kind
    or a `tuple[str, ...]`, slice 2 — same fixed query ceiling; `attacker`, slice 3, threads the
    defense-side attacking entity through). `perk_scope_matches(perk, ctx, *,
    mission_category_ids=None)` (slice 3) filters a fired set by the three scope columns above.
    `announce_fired_perks` is the dual-dispatch (WS + a direct telnet `location.msg_contents()`
    call, NOT `message_location`) presentation-contract seam for LIVE firings;
    `dormant_perk_firings`/`announce_dormant_perks` (slice 3, ruling 2 — "the loud OFF state")
    deliver `"your vow lies dormant — {perk.name} would have answered here"` to the HOLDER
    ALONE (WHISPER Interaction + telnet `.msg()`, never the room) when a DISENGAGED role would
    have fired — see `docs/systems/covenants.md`'s "Court/Battle scoping + defense-side seam"
    and "Dormant-vow messaging" sections and ADR-0151/ADR-0152/ADR-0153 for the full design
    (registry pattern, query ceiling, why `broadcast_action_outcome` alone was insufficient for
    telnet parity). Delivery: `POWER_BONUS` via `vow_situational_power_term`
    (`world.magic.services.power_terms`, see the Magic section above); `CHECK_BONUS` via
    `perform_check`'s optional `situation_ctx` parameter (`world.checks.services`) — both
    thread-scaled and (slice 3) scope-filtered. `TIER_FLOOR`/`BOTCH_IMMUNITY` also ride
    `perform_check`, via `_apply_outcome_guarantees` AFTER the outcome is determined
    (rolled or test-rig forced) — ABSOLUTE, never thread-scaled, ungated; `TIER_FLOOR` guarantees
    `success_level >= floor_success_level`, `BOTCH_IMMUNITY` downgrades a botch
    (`success_level <= world.checks.constants.BOTCH_SUCCESS_LEVEL_MAX`) to the least-bad
    non-botch outcome; announces only when a guarantee actually altered the outcome. Slice 3
    (ADR-0153) threads `situation_ctx` into all six mission `perform_check` sites
    (`world.missions.services._situation.mission_situation_ctx`) and every Battle warfare-roll
    check/cast (`world.battles.resolution._battle_situation_ctx`), and threads
    `SituationContext(attacker=opponent_action.opponent, ...)` into the defender's
    `perform_check` in `world.combat.services.resolve_npc_attack` — the defense-side seam, the
    only defense-check site carrying `attacker` in v1.
  - `InsightTableEntry` (#2645, NK `["name"]`, `CONTENT_MODELS`) — the Know need's
    once-per-fight ace: a curated random table of large, narrowly-scoped, ONE-ROUND
    effects (never instant-win — that ceiling belongs to the audere arc; enforced
    editorially by curation, not an engine check). Fields: `prose` (announced reading,
    `{caster}`/`{target}` placeholders), `condition` FK → `conditions.ConditionTemplate`
    (PROTECT — author a one-round `default_duration_value` on the condition itself),
    `target_kind` (`InsightTargetKind`: SELF/ALLY/TEAM), `weight`
    (`PositiveSmallIntegerField`, default 1 — weighted-random draw), `is_active`.
    Lore-repo content — **never seeded in arxii**; the first dozen entries are a
    companion lore commit. `CovenantRole.grants_insight` (BooleanField, riding rule —
    a sub-role without its own grant rides an engaged parent's) is the rider flag.
    `CombatParticipant.insight_used` (`world.combat.models`) is the per-encounter
    once-only stamp — a per-encounter row needs no reset machinery. Rider service:
    `world.covenants.insight.maybe_produce_insight(caster_sheet, technique,
    resolution_participant) -> bool` — fires when the caster's engaged
    `grants_insight` role's technique cast counts as PERCEPTION
    (`magic` `functions_of`) and the participant hasn't used their Insight this
    encounter; draws a weighted-random active entry, resolves targets (ALLY → the
    cast's declared `CombatRoundAction.focused_ally_target`, falling back to the
    caster; TEAM → every ACTIVE `CombatParticipant` in the encounter; SELF → the
    caster), applies the entry's condition via `conditions.services.apply_condition`
    (`source_character=caster`), and announces the entry's prose on BOTH channels
    (`combat.interaction_services.broadcast_action_outcome` for the WS payload +
    `encounter.room.msg_contents` for telnet parity, mirroring
    `world.combat.escalation`'s room-wide surge narration). Hooked into
    `world.combat.services._resolve_pc_action` right after a focused technique cast
    resolves (`_maybe_produce_insight_for_cast`, best-effort/failure-isolated like the
    sibling `_maybe_suggest_entrance_dramatic_moment`). Distinct in weight from the
    light "Look out!" callout (#2637): the callout is frequent/small/names-no-counter,
    the Insight is rare/large/specific.
  - `GearArchetypeCompatibility` — **removed in #4975** (slice 3 of #4844, ADR-4975). Which
    gear works with a vow is read from the character's `CombatStyle` (`CombatStyleGear` kinds
    plus `compatible_roles`), see `style_gear_reach` under "Combat seams" below.
  - `CovenantRoleBonus` — authored config: one row per
    `(CovenantRole, ModifierTarget)` with `bonus_per_level` SmallInt.
    `role_base_bonus_for_target(role, target, char_level)` returns
    `char_level × bonus_per_level`; no row → 0. Lore-repo content (#2533,
    `NaturalKeyMixin`, `CONTENT_MODELS`).
  - `DefenseStyle` (`TextChoices`, #2533, ADR-0149 Layer 3) — `GEAR_SOAK`
    (labelled "Mitigation" since #4759) / `EVASION`/`BARRIER`, how a character
    defends (read through `CombatStyle.defense_style`). Code-defined vocabulary (Layer 4's situational perks, #2536, key on these
    labels).
  - **Vow focus picks and combat styles (#4759 slice 1, ADR-4759) [BUILT & WIRED]:**
    `VowFocusPick` is now a proxy over `ThreadPerk` for the covenant role kind (#4458, ADR-4458;
    NK `name`, `min_thread_level` any level, `value`; it was a table of its own with `pick_level`
    10/20/30), with `ThreadPerkLimit` (NK `(perk, kind)`, `FocusPickLimitKind`,
    `frequency_tenths`, `reduction`) and `ThreadPerkConfig` (singleton, `refund_ap_cost`)
    instead of `VowFocusPickLimit` and `VowFocusPickConfig` (`budget_per_level` was
    dropped), and a held pick is a `ThreadPerkHolding` on her vow thread instead of
    `CharacterVowFocusPick`. `CombatStyle`
    (NK `name`, `defense_style`, `armor_share_tenths`; `CharacterSheet.combat_style`;
    since #4884 `skill`, `hit_stat`, `taught_by`, `compatible_roles` and
    `CombatStyleGear` (NK `(style, gear_archetype)`)). `world.covenants.style_fit`
    (`style_fit_for_attack`, `style_fit_for_defense`, `StyleFit`, `StyleLapse`) puts the
    style skill on Strike, technique hit and PC defense rolls while the weapon, armor and
    vow are on the style [BUILT & WIRED]. Since #4921 a player chooses the style in
    creation (`CharacterDraft.selected_combat_style`, `GET
    /api/character-creation/combat-styles/`, `world.character_creation.magic_training`:
    `taught_styles`, `training_skills`, `reconcile_magic_training`) and the Sphinx's
    `SphinxVerdict.style` (`SphinxStyleLine`, `style_fit.style_lists_vow`) says whether it
    suits a vow [BUILT & WIRED].
    Nullable `focus_pick` on `VowAddedEffect` / `VowSituationalPerk` /
    `VowStatScaling`; `VowSituationalPerk.covenant_role` is nullable (#4458: a row with no role
    belongs to its pick alone). `SituationRequirementMixin.condition_property` (FK
    `Property`) and Situations `TARGET_HAS_CONDITION_PROPERTY`,
    `ENEMIES_WITH_CONDITION_PROPERTY_NEARBY`, `TARGET_LOW_HEALTH` (evaluators stubbed
    False until slice 3). Services in `world.covenants.focus_picks` (now a thin module over
    `world.magic.services.perks`): `pick_price`, `price_for`, `MIN_PICK_PRICE`,
    `active_perk_ids_by_holder` (also `chosen_pick_ids_by_holder`), `holder_has_pick`,
    `choosable_role_ids`, `pick_effect_lines`. Players buy and refund picks as thread perks
    (see "Thread perks" above). Removed in #4458: `vow_level`, `validate_character_focus_pick`,
    `vow_focus_pick_config`, `focus_pick_budget`, `choose_vow_focus_pick`,
    `resolve_pick_for_choice`, `vow_pick_catalogs` (`VowPickCatalog`/`VowPickLevel`/
    `VowPickEntry`), `limits_line`, `new_picks_lines`, `picks_opened_by_imbuing`,
    `announce_open_vow_picks`, `VowFocusPickRefusedError`, `ChooseVowFocusPickAction`, `GET
    /api/covenants/character-roles/vow-picks/`, the telnet `vow` command, and the Rite of
    Re-swearing (`reswear_vow_pick`, `check_reswear`, `reswear_ritual`, `reswear_options`, `GET
    /api/covenants/character-roles/reswear-options/`). See `covenants.md` "Vow focus picks and
    combat styles".
  - `CovenantRoleDefenseProfile` (#2533) — **removed in #4975** (slice 3 of #4844,
    ADR-4975). A character's defense style and armor share now come from their
    `CombatStyle` only; migration 0365 carried each profile onto a placeholder style.
  - `CovenantRank` — per-covenant administrative authority tier.
    Fields: `covenant` FK, `name`, `tier` (1 = top authority), `description`,
    `can_invite`, `can_kick`, `can_manage_ranks`, `can_lead_rituals` (may lead
    this covenant's group rituals), `can_request_gm` (#2119 — may post an open
    ask for a GM via `GroupStoryRequest`; deliberately separate from `can_invite`
    — petitioning an outside GM is a different authority from admitting members).
    Unique `(covenant, tier)` and `(covenant, name)`.
  - **`Covenant.leader`** (#1589) — FK → `character_sheets.CharacterSheet`
    (`null=True`, `on_delete=SET_NULL`). Required for COURT covenants, forbidden for others.
    Identifies the master character. The master may be a worshipped being's avatar sheet
    (#4439); `Covenant.clean` refuses a master at power tier 1.
  - **`CourtPact`** (#1589) — per-(Court covenant, servant) sworn-fealty bond. Fields:
    `covenant` FK (PROTECT), `servant_sheet` FK → `CharacterSheet` (PROTECT),
    `granted_pull_cap` (PositiveSmallIntegerField — master-set thread-pull ceiling,
    now negotiable post-swearing, #1718 — see "Court services" below),
    `sworn_at` (auto), `released_at` (null = active). Partial-unique on
    `(covenant, servant_sheet)` when active. Custom queryset: `.active()`.
  - **`Covenant.court_grant_role`** (#1718) — FK → `npc_services.NPCRole`
    (`null=True`, `on_delete=SET_NULL`), auto-provisioned by
    `ensure_court_grant_role`; carries the Court's `OfferKind.COURT_GRANT`
    petition offer.
  - **`CourtGrantConfig`** (pk=1 singleton, lazy get-or-created via
    `get_court_grant_config()`, #1718) — `base_headroom`, `affection_divisor`,
    `mission_divisor`, `emergency_draw_max_bonus` (max the emergency draw may
    exceed the ceiling by), `debt_repay_affection_divisor`,
    `debt_repay_mission_divisor`, `petition_failure_escalation_threshold`,
    plus nullable `petition_check_type` / `escalation_consequence_pool` FKs.
  - **`MentorBondConfig`** (pk=1 singleton, #1165) — `band_width` (default 2),
    `adjacency_offset` (default 1), `max_sidekicks_per_mentor` (nullable = unlimited).
    Staff-tunable in Django admin.
  - **`MentorBond`** (#1165) — per-pair bond record. `covenant`, `mentor_sheet`,
    `sidekick_sheet`, `adjusted_party` (`MentorBondAdjusted.MENTOR`/`SIDEKICK`),
    `formed_at`, `dissolved_at` (null = active). Partial unique on
    `(covenant, sidekick_sheet)` when active; dissolved bonds are retained as audit
    trail. Custom manager: `.active()` → `dissolved_at__isnull=True`.
- **Handlers:**
  - `character.covenant_roles` (`CharacterCovenantRoleHandler`) — `has_ever_held(role)`,
    `currently_held_role_in(covenant)`, `currently_engaged_roles()` (returns resolved
    sub-roles via `resolve_effective_role`), `anchor_role_in(covenant)` (stored parent
    role, ignoring sub-role resolution), `invalidate()`
- **Key Services:**
  - `resolve_effective_role(*, character, role) -> CovenantRole` (`world.covenants.services`) —
    derive-on-read sub-role resolution; called by `currently_engaged_roles()` per row.
  - `fire_subrole_discoveries(*, thread, starting_level, new_level)` (`world.covenants.discovery`)
    — discovery beat hooked into `spend_resonance_for_imbuing`; grants achievement, unlocks
    codex entry, sends narrative message on threshold crossing.
  - `active_player_character_sheets() -> list[CharacterSheet]` (`world.roster.selectors`) —
    returns all active player character sheets (current RosterTenure with `end_date=None`);
    used by `fire_subrole_discoveries` for gamewide first-ever recipient selection.
  - `add_member(*, covenant, character_sheet, role, standing=CORE) -> CharacterCovenantRole`
    (#2992) — MINOR standing bypasses the level-band gate.
  - `assign_covenant_role(sheet, role) -> CharacterCovenantRole`
  - `end_covenant_role(role_assignment) -> None`
  - `change_role(*, membership, new_role) -> CharacterCovenantRole` — a new row with the same
    rank, standing (#5794) and sworn face.
  - `engage_refusal(membership) -> str | None` (`world.covenants.handlers`, #5794) — why a
    member who presses Engage is refused; the page's row, its request and the command
    answer with it.
  - `swear_core(*, membership) -> None` / `step_back_to_minor(*, membership) -> None`
    (#2992) — MINOR↔CORE standing transitions; `swear_core` re-runs the level-band
    gate, `step_back_to_minor` un-engages a primary-lane engagement first.
  - `leave_covenant(*, membership) -> None` / `kick_member(*, target, actor) -> None` —
    Covenants never dissolve from attrition (#2992, ADR-0042 amendment — the covenant
    persists at any active-member count, including zero); `kick_member` raises
    `CannotKickEqualOrHigherRankError`, `NotAuthorizedToKickError`, `CannotKickSelfError`
  - `style_gear_reach(character).allows(role, archetype) -> bool` (`world.covenants.style_fit`,
    #4975, through the combat style)
  - `role_base_bonus_for_target(role, target, char_level) -> int` (in
    `world.mechanics.services`)
  - **Rank management** — all require `actor.rank.can_manage_ranks=True`:
    `create_rank`, `set_rank_capabilities` (name and flags), `reorder_ranks`,
    `delete_rank`, `assign_rank`, `transfer_top`. Lock-out invariant:
    `LastManagerRankError` if an op would leave zero active managers. Each refuses before
    it changes a row, and `delete_rank` moves ended memberships too (#5794).
    `set_member_rank(*, membership, rank)` (#4229) is `assign_rank`'s write without the
    actor check (cross-covenant and lock-out rules kept), for staff edit mode.
  - **Induction draft gate (#1231):**
    - `can_invite_to_covenant(covenant, *, character_sheet) -> bool`
      — canonical predicate: True iff the character's active rank in that covenant
      has `can_invite=True`. There is no account form: authority is the acting
      character's (#5288). Returns False when the character is not a member or holds
      no rank.
    - `assert_initiator_can_induct(*, session: RitualSession) -> None`
      — draft-time validator dispatched via `Ritual.draft_validator_path` from
      `draft_session`. Reads the COVENANT `RitualSessionReference` from the session,
      calls `can_invite_to_covenant`, and raises `NotAuthorizedToInviteError` when
      the initiator's rank lacks `can_invite`. Wired on the Covenant Induction ritual
      factory as `draft_validator_path = "world.covenants.services.assert_initiator_can_induct"`.
    - `can_request_gm_for_covenant(covenant, *, character_sheet) -> bool`
      (#2119) — same shape as `can_invite_to_covenant` but filters
      `rank__can_request_gm=True`; `RequestGMForCovenantAction` and the withdrawal pass
      the acting character's sheet.
  - **Mentor's Vow services** (`world.covenants.mentorship`, #1165):
    - `effective_combat_level(sheet) -> int` — bond-adjusted combat level used by
      `compute_party_profile`; returns the raw primary level when no active
      non-graduated bond applies.
    - `bond_adjusted_level(sheet) -> int | None` — adjusted level or None.
    - `active_bond_adjusting(sheet) -> MentorBond | None` — the active non-graduated
      bond where sheet is the adjusted party; None if absent.
    - `establish_mentor_bond(*, covenant, mentor_sheet, sidekick_sheet,
      staff_override=False) -> MentorBond` — `staff_override` (#4229) bonds a pair that
      breaks the band rule (sidekick adjusted); the sidekick cap still holds.
    - `mentor_band_problem(*, covenant, mentor_sheet, sidekick_sheet) -> str` — why the
      pair breaks the band rule (exactly one party outside it), else "".
    - `dissolve_mentor_bond(bond) -> None`
    - `is_bond_graduated(bond) -> bool` — True when adjusted party is now in band.
    - `assert_membership_level_allowed(*, covenant, character_sheet) -> None` — **Vow gate**:
      raises `VowGateError` if character is out-of-band and has no active bond in this
      covenant (for non-COURT types); raises `CourtGulfViolationError` if the servant's
      power tier is not strictly below the leader's (for COURT). Called by `add_member`;
      `create_covenant` is ungated.
    - `establish_mentor_bond_via_session(*, session) -> MentorBond` — service function
      wired to `MentorsVowRitualFactory` (consensual BILATERAL_SERVICE ritual).
  - **Court services** (`world.covenants.services`, #1589):
    - `swear_court_pact(*, covenant, servant_sheet, granted_pull_cap) -> CourtPact` —
      creates an active pact; raises `CourtPactExistsError` if one already exists.
    - `release_court_pact(*, pact) -> None` — sets `released_at = now()`.
    - `active_court_pact_for(*, covenant, servant_sheet) -> CourtPact | None`
  - **Court grant negotiation** (`world.covenants.court_grant`, #1718):
    - `court_grant_ceiling(*, covenant, servant_sheet) -> int` — max grant the
      master is currently willing to formalize; reads affection + completed
      Court missions, nets against `outstanding_debt(...)`, floored at 0.
    - `raise_court_pact_grant(*, pact, new_cap) -> CourtPact` — strictly
      monotonic; raises `CourtGrantNotMonotonicError` on any attempted decrease
      (equal is a no-op).
    - `ensure_court_grant_role(covenant) -> NPCRole` — idempotent,
      `@transaction.atomic` with a `select_for_update()` re-fetch of the
      `Covenant` row (race-safe); auto-provisions the Court's
      `OfferKind.COURT_GRANT` petition offer the first time any servant
      negotiates.
    - `completed_court_mission_count(*, character_sheet, covenant) -> int`
    - Emergency thread-bond draw: not a service here — see the
      "Grant negotiation" section of `docs/systems/covenants.md` for the
      `beseech=` token / `_resolve_emergency_draw` seam
      (`world.combat.pull_helpers`).
  - **Court engagement** (#1589, reworked #2731): the COURT arm of `can_engage_membership`
    reads `world.societies.on_business.is_on_organization_business(character_sheet,
    covenant.organization)`, the same check the organization thread's free boost reads
    (a place, a person the organization has an opinion of, a commissioned mission, or a
    story that names the organization as a subject). `court_missions.py` and `has_active_court_mission` are gone.
  - **Court gulf helper** (`world.covenants.power_tier`, #1589):
    - `power_tier_for_level(level: int) -> int` — maps levels 1–5 → tier 1,
      6–10 → tier 2, 11–15 → tier 3, etc. (`ceil(level / TIER_ONE_MAX_LEVEL)`).
      Used by the COURT gulf check in `assert_membership_level_allowed`.
  - **The Sphinx of Black Quartz** (`world.covenants.sphinx`, #2640, ADR-0157) — read-only
    vow-suitability oracle, never a gate. `judge_vow(sheet, role) -> SphinxVerdict`
    re-runs `covenant_role_specialty_power_term`'s kit∩demand join as a three-tier report
    (`SphinxTier.TAKES`/`DORMANT`/`NOT_YET`, `world.covenants.constants`): demand =
    the role's (+ parent's, for a sub-role) `CovenantRoleTechniqueSpecialty` functions
    UNION the creator-functions its SELF-beneficiary `VowSituationalPerk`
    situations/rungs require (via the new code-defined
    `SITUATION_CREATOR_FUNCTIONS: dict[str, frozenset[str]]`,
    `world.covenants.perks.constants` — the `TARGET_DISTRACTED`/`TARGET_SWAYED_BY_ALLY`
    provenance mapping run in reverse; a situation absent from it demands nothing).
    `SphinxVerdict.shopping_list` — up to 3 learnable techniques per uncovered function
    (gift-ownership — `learn_technique`'s own gate; #2700/ADR-0167). `audit_vow_coverage()
    -> list[SphinxCoverageRow]` — the staff instrument (built first per the spec): every
    active anchor role × every active Tradition, specialty-demand-only coverage
    (`"full"`/`"partial"`/`"none"`), rendered at the staff-only `_sphinx/` admin page
    (`admin_sphinx_audit`, linked from Game Setup). Player surface:
    `GET /api/covenants/roles/sphinx/?role=<id-or-slug>` (self-character only) and the
    `sphinx <vow name>` telnet command (`commands/sphinx.py`) — both call `judge_vow`
    directly, no parallel logic.
- **Combat seams (#985, #1174, #1165, #2533, #4975):** `apply_equipped_armor_soak` splits worn
  armor into role-compatible vs incompatible buckets through the character's combat style
  (`world.covenants.style_fit.style_gear_reach` / `StyleGearReach.allows`, #4975: clothing,
  jewelry and other kinds always fit; a weapon or armor kind fits when the style lists the kind
  and the held vow, a sub-role by its anchor; no style, none), and both buckets are scaled by the
  style's `armor_share_tenths` (`1.0` with no style); final soak = `compat_physical +
  max(incompat_physical, resonant_pool)` where the resonant pool =
  `equipment_walk_total_unblended` (facet + `covenant_role_base_total` +
  covenant-level + mantle + motif-style). The soak itself is the pure read
  `equipped_armor_soak` (#4892), which wears nothing; `apply_equipped_armor_soak`
  subtracts it and wears the contributing pieces. `_weapon_augmented_budget` adds
  `_combat_target_bonus(sheet, WEAPON_DAMAGE_TARGET_NAME)` to technique budget
  via `get_modifier_total` → `covenant_role_bonus`. In combat,
  `_combat_target_bonus(sheet)` passes `bond_adjusted_level(sheet)` as `level_override`
  so role bonuses reflect the bond-adjusted level (not raw). Encounter scaling:
  `compute_party_profile` calls `effective_combat_level` per ACTIVE participant before
  averaging — outlier distortion is absorbed in the bond math; graduated bonds dissolve
  at `begin_declaration_phase`.
- **Vow added effects (#4581, ADR-4581-A) [BUILT & WIRED]:** staff-authored payload a
  covenant vow adds to a technique cast. Models: `VowAddedEffect` (header: `covenant_role`,
  `function`, optional `gift` / `technique`, `cast_context`, `situation`, `beneficiary`,
  `frequency`, `unlock_thread_level`, the three `*_tenths` scalers (severity, duration, damage, each on its own lane), `upgrades`
  self-FK `RESTRICT`) and its four children `VowAddedEffectAppliedCondition`,
  `VowAddedEffectRemovedCondition`, `VowAddedEffectTreatment`,
  `VowAddedEffectDamageProfile`; the play-state ledger `VowAddedEffectFiring` lives in
  combat (below). Enums `VowEffectContext`, `VowEffectFrequency`; `Situation.TARGET_IS_BOSS`.
  Read seams in `world.covenants.added_effects`: `vow_added_effects_for_cast(subject,
  technique, *, resolution, target) -> list[FiredVowEffect]` (upgrade rule, then the
  frequency ledger, then dedupe and thread-level scaling), `apply_vow_effect_payloads`,
  `vow_damage_profiles`, `record_vow_effect_firings`, and `vow_added_effects_on_technique`
  (the static view, does not filter by beneficiary; `vow_added_effects_on_techniques` is its
  batched form, read by the admin kit view `admin_kit_view`, #4918);
  `effect_rides_technique` / `techniques_ridden_by` are the one catalog match (#4880). Runs
  in combat (`CombatTechniqueResolver`) and out of it (`cast_services`) on casts at success
  level 1 or higher only. The perk machinery exposed `VowHolderCandidate`,
  `vow_holder_candidates`, `vow_holder_thread_levels` and `SituationCheck`
  (`world.covenants.perks.services`). Known limits: on AREA casts vow damage reaches every
  resolved opponent while the situation reads the primary target only; out of combat the
  payload is applied but not narrated in the pose. Admin: `VowAddedEffectAdmin` plus a
  read-only inline on `CovenantRole`; summary via `summarize_vow_added_effect`. Detail:
  `docs/systems/covenants.md` "Vow added effects".
- **Covenant Treasury (#2992):** `world.covenants.treasury` —
  `covenant_treasury(covenant) -> OrganizationTreasury` (lazy-created on the
  covenant's backing `Organization`); `deposit_covenant_funds(*, membership, amount,
  reason="") -> CurrencyTransfer` (any active member, core or minor);
  `withdraw_covenant_funds(*, membership, amount, reason="") -> CurrencyTransfer`
  (rank-gated: `membership.rank.tier <= treasury.spend_rank_max`, default 1 =
  Founder tier). Covenant treasury authority derives from `CharacterCovenantRole`,
  not `OrganizationMembership`. See `docs/systems/covenants.md`'s "Covenant
  Treasury" section.
- **Enums:** `MentorBondAdjusted` (`MENTOR`/`SIDEKICK` — which party is adjusted);
  `MembershipStanding` (`CORE`/`MINOR`, #2992)
- **Exceptions:** `world.covenants.exceptions` —
  `CovenantRoleNeverHeldError`, `CannotKickEqualOrHigherRankError`,
  `NotAuthorizedToKickError`, `CannotKickSelfError`,
  `NotAuthorizedToManageRanksError`, `LastManagerRankError`,
  `CrossCovenantRankError`, `IncompleteRankReorderError`,
  `CannotTransferToDepartedMemberError` (rank management, #1027),
  `NotAuthorizedToInviteError` (induction draft gate, #1231),
  `SupremeCommanderEngagedError`, `ChampionEngagedError` (the seat is taken, #5794),
  `MentorBondError` (bond creation/cap), `VowGateError` (membership level gate),
  `CourtGulfViolationError` (servant tier not below leader's, #1589),
  `CourtPactExistsError` (duplicate active pact for pair, #1589),
  `CourtGrantNotMonotonicError` (grant raise would lower the cap, #1718),
  `MinorStandingRequiresSecondaryEngageError`, `MinorStandingDuranceOnlyError`
  (minor covenant membership, #2992), `CovenantTreasuryError` (base) →
  `NotAnActiveCovenantMemberError`, `NotAuthorizedToSpendCovenantTreasuryError`,
  `CovenantTreasuryTransferError` (covenant treasury, #2992)
- **Action Keys:** `engage_covenant_membership`, `disengage_covenant_membership`,
  `leave_covenant`, `kick_covenant_member`, `assign_covenant_rank`,
  `transfer_covenant_top_rank`, `stand_down_battle_covenant`,
  `deposit_covenant_funds`, `withdraw_covenant_funds` (#2992)
  (`actions/definitions/covenants.py`, #1346)
- **Telnet:** `covenant <subverb>` command (`commands/covenant.py`, #1346) for
  engage/disengage/leave/kick/rank/transfer/standdown/deposit/withdraw
  (deposit/withdraw added #2992: `covenant deposit <amount> [in <covenant>]` /
  `covenant withdraw <amount> [in <covenant>]`); `covenant request-gm
  <message> [in <covenant>]` / `covenant withdraw-gm-request [in <covenant>]`
  (#2119) dispatch `RequestGMForCovenantAction`/`WithdrawGroupStoryRequestAction`;
  covenant induction via
  `ritual draft ... covenant=<name>` / `ritual join <id> role=<role>` / `ritual fire <id>`,
  banner-call rise via `ritual draft ... covenant=<name>` / `ritual join <id>` /
  `ritual fire <id>` — both adapter-dispatched from `CmdRitual` via
  `commands/ritual_adapters.py`; `sphinx <vow name>` (#2640, `commands/sphinx.py`) — the
  Sphinx of Black Quartz's three-tier verdict, telnet parity for the REST endpoint below.
- **Selectors (`world.covenants.selectors`):**
  `resolve_actor_membership(*, covenant, character_sheets, capability=None)`,
  `get_active_memberships(*, character_sheet)` — shared by viewsets and the covenant Actions.
- **API Endpoints:**
  - `GET /api/covenants/gear-compatibilities/` — removed in #4975
  - `GET /api/covenants/character-roles/` — read-only; non-staff scoped to own
    currently-played sheets; exposes nested `rank` + `viewer_capabilities`
    (`can_invite`/`can_kick`/`can_manage_ranks`/`can_request_gm` bools — the last
    gates the "Request a GM" CTA, #2119)
  - `GET /api/group-story-requests/` (`world.stories`, #2119) — read-only
    `GroupStoryRequestViewSet`; staff see all, any GM sees the PENDING queue +
    their own claims, everyone else sees only their own covenants' requests
  - `GET|POST /api/covenants/ranks/` — list / create ranks (#1027)
  - `GET|PATCH|DELETE /api/covenants/ranks/{pk}/` — retrieve / update / delete
  - `POST /api/covenants/ranks/reorder/` — bulk tier reorder
  - `POST /api/covenants/ranks/{pk}/assign-member/` — assign member to rank
  - `POST /api/covenants/ranks/{pk}/transfer-top/` — move top rank to member
  - `GET /api/covenants/roles/sphinx/?role=<id-or-slug>` (#2640) — the Sphinx of Black
    Quartz's verdict for the requesting account's own active character; self-character
    only, read-only, never gates
- **Permission classes:** `CanKickFromCovenant` (rank.can_kick + tier precedence),
  `CanInviteToCovenant` (unattached seam — delegates to `can_invite_to_covenant` with
  `account=`; NOT currently wired to any ViewSet; induction-draft authorization is
  enforced by `assert_initiator_can_induct` via `Ritual.draft_validator_path`),
  `CanManageCovenantRanks` (rank.can_manage_ranks)
- **Frontend:** The covenant detail page's "Induct New Member" CTA is rendered only when
  `viewer_capabilities.can_invite` is true (read from the first member row of the
  `character-roles` endpoint). The induction `RitualSessionDraftDialog` sets the
  COVENANT reference so `assert_initiator_can_induct` can validate rank at draft time.
  `RitualSessionResponseDialog` renders `candidate_only` participant fields (role picker),
  resolves the COVENANT reference from `session.session_references` to filter the role
  picker, and converts `emits_reference: "COVENANT_ROLE"` into a typed reference on
  accept — completing the draft → accept-with-role → fire → `CharacterCovenantRole`
  round-trip. Covered by `RitualInductionRoundTripTests` (backend) + `RitualSessionPages`
  component tests (frontend). `GroupStoryRequestPanel` (#2119) on `CovenantDetailPage`
  shows the covenant's open GM ask (if any) with a Withdraw control, or a "Request a GM"
  form gated on `viewer_capabilities.can_request_gm`; `GMDashboardPage` gets an "Open Group
  Requests" section with a Claim control per row. Both dispatch through the generic
  `POST /api/actions/characters/{id}/dispatch/` endpoint (REGISTRY actions), not a
  bespoke `@action`.
- **Integrates with:** stories (`GroupStoryRequest` → `Covenant`/claiming `GMProfile`,
  #2119 — claim seats every active `CharacterCovenantRole`'s persona at the GM's table),
  magic (COVENANT_ROLE Thread anchor cap = `current_level × 10`;
  `MentorsVowRitualFactory`; `Ritual.draft_validator_path` for induction gate;
  `spend_resonance_for_imbuing` hooks `fire_subrole_discoveries` after each imbue),
  mechanics (`covenant_role_bonus` in modifier walk; `level_override` via `bond_adjusted_level`),
  items (`gear_archetype` on `ItemTemplate`),
  combat (`apply_equipped_armor_soak` + `_weapon_augmented_budget`; `compute_party_profile`),
  vitals (`covenant_role_health` in `world.vitals.services` reads `CovenantRoleBonus` rows
  targeting the `max_health` ModifierTarget to compute the covenant-role health armor term
  in `derive_base_max_health`; recompute triggers fire on role engagement/membership change),
  achievements (`discovery_achievement` FK; `grant_achievement` on threshold crossing),
  codex (`codex_entry` FK; `CharacterCodexKnowledge(KNOWN)` on crossing),
  narrative (`send_narrative_message` for discovery announcements),
  currency (`world.currency.services.get_or_create_treasury`/`get_or_create_purse`/
  `transfer` back the Covenant Treasury, #2992)
- **Source:** `src/world/covenants/`
- **Details:** [covenants.md](covenants.md)

### Standoffs (#4145, #4354, #4361, #4373, #4415, #4441, #4323)
The moment before a fight: round zero of a `CombatEncounter`, where a party reads groups of
creatures, presses them with social approaches and names terms that settle them. Derived
from live (OPEN or PROPOSED) `StandoffGroup` rows, never a stored flag (ADR-4145-A). In a
scene a GM is running, a firing cause becomes a GM proposal (ADR-4354-A). A placement's
edits over its template are stamped on each opponent at spawn (ADR-4361-A). A named NPC is
its own group, read live from its persona (ADR-4373-A), and verbal approaches and terms pass a
language gate. Hunger, Hatred and Territory run on each group's clock and on faction rules that
provoke; a Calm or Charmed hold that ends asks the NPC's cause again (ADR-4415-A). A player
character who opts in, with drives and a cause of their own, can be read and pressed by other
player characters as a persona group (ADR-4441-A). The terms that settle the last group are the
only act that pays: the character's own resonance, renown and, when another player's character
witnessed it, a legend deed, graded by the roll's result tier (ADR-4323).

- **Models:** `CreatureDrive`, `FactionRule` (was `RegardRule`), `StandoffApproach`,
  `StandoffTerms`, `StandoffConfig` (singleton), `StandoffCauseGloss`, `StandoffGroup`,
  `StandoffReveal`, `StandoffAngleShare` (was `StandoffSparkShare`), `StandoffMoraleRuling`,
  `StandoffEndingAward` (#4323: result tier to a `DramaticMomentType` and a deed worth),
  `OpponentLineDrive`, `OpponentLineFactionRuleSuppression`; `FactionRule.organization` /
  `society` (one owner); `FactionRule.cause_effect` (`CauseEffect`: NONE, SUPPRESS, PROVOKE);
  `CreatureTemplate.cause` (NONE, PREDATION, ORDERS, HUNGER, HATRED, TERRITORY) /
  `cause_margin_percent` / `organization` (affiliation); placement fields
  `cause_override` / `cause_margin_override` / `organization` on both opponent lines
  (`PlacementEdits`); snapshot `CombatOpponent.cause` / `cause_margin_percent` /
  `organization` / `suppressed_faction_rules`; `societies.AssociationConfig`;
  `OpponentTierTemplate.force_weight_percent`; `MissionOption.opens_as_standoff`;
  `BeatOpponentLine.opens_as_standoff` / `persona`; `GMPrompt.standoff_group` /
  `resolution_note` (`GMPromptKind.STANDOFF_CAUSE`, a decision kind); `StandoffGroup.persona`;
  `StandoffApproach.is_verbal`; `CreatureTemplate.language`;
  `StandoffConfig.regard_per_band` / `regard_max_bands` / `hunger_margin_step` /
  `territory_patience`; `StandoffGroup.actions_elapsed`; `CharacterStandoffProfile` /
  `CharacterDrive` (a player character's opt-in, cause and drives).
- **Key functions:** `open_standoff`, `end_standoff_into_fight`,
  `begin_round_or_break_standoff` (`services/state.py`); `evaluate_causes`,
  `cause_fire_reason`, `cause_fires`, `cause_clock`, `hunger_margin`, `patience_line`,
  `group_is_broken` (`services/force.py`); `cause_effects`, `cause_effect_from`
  (`services/faction_rules.py`); `retest_cause_on_release`, `release_reason`, `group_of`
  (`services/release.py`); `config_preview` (`services/describe.py`); `standoff_is_gm_run`, `propose`,
  `resolve_proposal` (`services/proposals.py`); `shift_group_morale`
  (`services/gm_morale.py`); `build_gm_standoff_view`, `build_standoff_summary`
  (`services/gm_view.py`); `settled_tier` (`services/routing.py`); `faction_rule_matches`,
  `shifting_rule_ids`, `run_rules_against` (`services/faction_rules.py`);
  `placement_profile`, `draft_from_line`, `stamp_opponent`, `save_placement`,
  `placement_errors`, `template_context` (`services/placement.py`); `group_cause`,
  `group_drives`, `group_rules`, `inherited_rules`, `affiliation_rules`, `persona_drives`
  (`services/profile.py`); `member_filter`, `attack_line` (`services/state.py`);
  `group_languages`, `persona_languages`, `language_refusal` (`services/language.py`);
  `regard_for` (`services/verbs.py`); `pay_standoff_ending`, `ending_award`
  (`services/ending.py`); `apply_profile_change`, `build_profile_view`,
  `is_standoff_player_character`, `target_refusal`, `is_in_live_standoff`, `drive_catalog`
  (`services/character_profile.py`); `story_npc_personas`, `may_stand_persona`
  (`world/stories/services/cast.py`);
  predicate leaves `max_org_reputation`, `max_society_standing`, `associated_with_org`,
  `associated_with_society`; `association_with_org` / `association_with_society`
  (`world/societies/association.py`); `standoff_read`, `standoff_press`, `standoff_terms`,
  `standoff_fight`, `standoff_share_angle` (`services/verbs.py`); `build_standoff_view`
  (`services/view.py`); `social_target_difficulty` (`world/checks/social_target.py`, one
  grade for every social check on a character, ADR-4145-B).
- **Surfaces:** actions `standoff_*` (incl. `standoff_profile`) and `gm_standoff_*` /
  `gm_open_standoff`, `/api/character-sheets/<id>/standoff-profile/` and the sheet's
  `StandoffProfilePanel`, telnet
  `standoff` (incl. `standoff profile`), `gm prompt confirm|hold|override`, `gm standoff shake|steady`; `StandoffCard`,
  `GMStandoffPanel` and `StandoffSummaryCard` from the encounter detail's `standoff`,
  `gm_standoff` and `standoff_summary` blocks; `PlacementPanel` in the beat dialog and the
  mission studio's option page; `/api/combat/creature-templates/<id>/placement-context/`,
  `/api/combat/placement-organizations/`, `/api/combat/placement-properties/`,
  `/api/combat/placement-personas/`; telnet `encounter addnamed`; admin pages:
  the Standoff Profile Builder (`web/admin/standoff_profile/`), Placement
  (`web/admin/standoff_placement/`), Faction Rules (`web/admin/faction_rules/`) and the
  predicate rule widget (`web/admin/predicate_widget.py`).
- **Details:** [standoffs.md](standoffs.md)

### Spectacle (#4147)
An earned display of power shakes the enemies who witness it: their morale falls once per
caster and move, and allied NPCs take heart. Ultimates never fail (ADR-4147).

- **Models (`world/combat/models.py`):** `SpectacleConfig` (singleton, `load()` creates it
  with working defaults; hits per kind, level-gap scaling, thresholds, mindless and ally
  shares), `SpectacleRecord` (one row per opponent, caster and move, which is the technique
  when there is one, else the kind; play state), `SpectacleReactionLine` (authored flavour
  by reaction, optional creature and kind). Choices in `combat/constants.py`:
  `SpectacleKind` (audere_entry, ultimate, crossing, critical_technique,
  devastating_action), `SpectacleReaction` (shaken, faltering, broken, heartened). Also
  `AudereThreshold.check_level_bonus`, `AudereMajoraThreshold.check_level_bonus`,
  `StandoffApproach.casts_technique`, `StandoffConfig.terms_ease_faltering` / `terms_ease_broken`.
  #4759: `StandoffApproach.target_condition` / `ally_condition` (nullable `ConditionTemplate`,
  laid on a successful press by #4759 slice 4, not yet wired).
- **Key functions:** `apply_spectacle`, `classify_cast`, `is_devastating`, `spectacle_hit`,
  `encounter_for_character`, `deliver_spectacle` (`combat/spectacle.py`; its morale helpers
  `tier_morale_map` and `mindless_share` moved to `combat/morale.py` in #4619);
  `audere_check_level_bonus`, `shake_witnesses` (`magic/audere.py`); `floor_ultimate_check`
  (`magic/services/ultimates.py`). The combat action rider is unguarded, but every spectacle
  line posts after commit (`deliver_spectacle`, `robust=True`); Audere entry and a Crossing
  also defer the morale write itself. When a concealed cast earned the display, its lines
  name the caster, so they reach only those who saw the caster (#5618).
- **Surfaces:** admin for the three models; Required content entry
  `spectacle-reaction-lines`; the standoff display press and a public `morale_state` on each
  opponent and standoff group.
- **Lines:** the credit line has one sentence per resulting state, so no witness is
  credited a state it did not reach: "The <groups> break before <persona>'s <display>. The
  <groups> falter. The <groups> hold." (the first sentence present carries the credit; "hold"
  names only groups still Steady, and a group already Faltering that stays so gets no clause;
  with no state change at all, "The <groups> are shaken by <persona>'s <display>."), then
  "The <allies> take heart." naming only allies whose morale rose. A verb is singular only
  when the named group has one active member. With no GM running the scene, the most
  specific authored line for the strongest enemy reaction (`<group>` = the groups that
  showed it) and, when allies rose, a Heartened line (`<group>` = those allies) follow.
- **Details:** [standoffs.md](standoffs.md), [magic.md](magic.md), ADR-4147.

### Combat
The turn-based fight between player characters and opponents: rounds, strikes, techniques,
guarding, boss fights and duels. Code in `src/world/combat/`. See [combat.md](combat.md).

### Battles (#1592)
Large-scale battle scenes (war covenant engagements, sieges, pitched fields) resolved
through abstract round-based VP mechanics. `Battle` is a 1:1 extension of `scenes.Scene`.

- **Models:** `Battle` (O2O Scene, `campaign_story` FK, `round_limit`, `outcome` / `concluded_at`;
  `is_concluded` property; `current_round` property; `region` FK → `areas.Area`, nullable —
  seeds ambient weather via `get_effective_weather(region)`; `weather_override` /
  `weather_override_expires_round` — the battle-wide default set by a `BATTLE`-scoped
  `SET_ENVIRONMENT` cast, #1715), `BattleSide` (`role` ATTACKER/DEFENDER,
  `covenant` FK → `covenants.Covenant` (nullable, #1710) fielding this side, `posture`
  (`BattlePosture`, #1711), `victory_points`, `victory_threshold`; unique `(battle, role)`),
  `BattlePlace` (named front; `combat_encounter` FK bridge seam; `terrain_type`
  (`TerrainType`, #1711); `movement_cost` (authored, no consuming action yet, #1711);
  `controlled_by` FK → `BattleSide`, nullable, set by a successful HOLD declaration, #1712;
  `weather_override` / `weather_override_expires_round` — a `PLACE`-scoped local exception
  that beats the battle-wide value at this front only, #1715),
  `BattleUnit` (`descriptor` free-text flavor tag — renamed from the spine's `unit_type`,
  #1711; `properties` (M2M → `mechanics.Property`, presence-only tags) and `capabilities`
  (M2M → `conditions.CapabilityType` through `BattleUnitCapability`, authored per-unit
  magnitude) replace #1711's single-select `composition`/`UnitComposition`, #1794;
  `individual_count` (nullable, mirrors `CombatOpponent.swarm_count`'s naming, #1794;
  drives a banded STRIKE bonus + proportional STRIKE/ROUT body loss via
  `swarm_strike_modifier`/`_apply_swarm_losses`, #1841); `quality` (`UnitQuality`) drives mechanics, #1711; `commander` / `summoned_by` FK
  → `character_sheets.CharacterSheet`, #1711; `strength` attrited by STRIKE; `morale` — a
  second resource, starts well below its ceiling, damaged by ROUT / restored by RALLY,
  #1712; `status` always DERIVED jointly from `strength` + `morale` via
  `resolution._compute_unit_status`, never written directly; `effective_capability`/
  `has_property` conform to `mechanics.types.HasCapabilities`/`HasProperties`, #1794),
  `BattleUnitCapability` (authored `(unit, capability) → magnitude` through row, #1794;
  unique `(unit, capability)`),
  `BattleRound` (subclasses `AbstractRound`; partial unique constraint: one active round per
  battle), `BattleParticipant` (`character_sheet` FK, `side`, `place`, `status`; unique
  `(battle, character_sheet)`), `BattleActionDeclaration` (`technique` FK required,
  `action_kind` STRIKE/SUPPORT/RESCUE/ROUT/RALLY/REPEL/HOLD/BREACH/FORTIFY (#1713),
  `target_unit`, `target_ally`,
  `scope` (`BattleActionScope` UNIT/PLACE/SIDE, #1710) + `target_place`/`target_side`,
  `target_fortification` (#1713, set for BREACH/FORTIFY),
  `resolved`, `success_level`; unique `(battle_round, participant)`);
  `TechniquePropertyAffinity` / `TerrainPropertyEffect` (authored type-matchup /
  terrain-effect catalogs keyed on `Property`, summed across a unit's matching properties,
  #1794, replacing #1711's `TechniqueCompositionAffinity`/`TerrainCompositionEffect`);
  `WeatherTypePropertyEffect` / `WeatherTypeCapabilityChallenge` (authored
  `(weather_type, property) -> modifier` / `(weather_type, capability, threshold) -> modifier`
  catalogs, #1715 — mirror `TerrainPropertyEffect`'s shape but key on the place's *effective*
  weather rather than static `terrain_type`; `WeatherTypeCapabilityChallenge` is the first
  absence/threshold-based battle modifier, applying when `effective_capability(capability)`
  falls strictly below `threshold`);
  `BattleOutcomeMapping` (`BattleOutcome` → `CheckOutcome`
  tier for beat resolution, #1785); `Battle.afk_peril_override` (BooleanField, default
  False — narrow ADR-0004 exception for Surrounded peril escalation, #1733);
  `Fortification` (#1713: a defensible structure — wall/gate/battlement — at a
  `BattlePlace`; `defending_side` FK gates BREACH/FORTIFY ownership; `building` FK →
  `buildings.Building` (nullable) snapshots `max_integrity` from
  `Building.fortification_level`; `integrity`/`max_integrity`/`breached`);
  `BattleVehicle` (#1714: a ship/airship/dragon/kraken modeled as one in-fiction
  object pairing a `unit` O2O → `BattleUnit` (the thing that fights) with a
  `place` O2O → `BattlePlace` (what other units/participants embed onto via
  their own `place` FK); `vehicle_kind` (`VehicleKind` SHIP/AIRSHIP/DRAGON/KRAKEN);
  `is_structural` (default True — structural vehicles get a hull `Fortification`
  via `create_battle_vehicle`; living mounts route destruction through
  `BattleUnitStatus.DESTROYED` instead); `BattlePlace.x`/`y`/`footprint_radius`
  (#1714, ADR-0085) place every `BattlePlace` on a shared battle-map plane —
  `places_overlap` compares two footprints' center distance against the sum of
  their radii)
- **Key Services (`world.battles.services`):**
  - Setup: `create_battle`, `add_side`, `add_place`, `add_unit` (`properties`/
    `capability_values`/`individual_count` kwargs, #1794), `enlist_participant`,
    `set_battle_side_posture` (#1711), `assign_unit_commander` (#1711),
    `create_fortification` (snapshots `max_integrity` from `Building.fortification_level`
    if a `building` is given, #1713)
  - Lifecycle: `begin_battle_round` (opens DECLARING round; raises `BattleConcludedError`;
    the first round open also calls `activate_stakes_for_battle` - scoped to
    `battle.story_beat` alone when it is set and itself a staked, still-UNSATISFIED
    beat, else falling back to every staked beat sharing `battle.scene`, #3569, so a
    battle pre-staged onto one beat via session prep never also locks a sibling
    staked beat that merely shares its scene - see battles.md's "Stakes / Beat Wiring"),
    `declare_battle_action` (requires `technique`; update_or_create; now dispatches 11
    `BattleActionKind` values; scope/command-tier validated for PLACE/SIDE, #1710;
    REPEL/HOLD require scope=PLACE, #1712; BREACH/FORTIFY validate `target_fortification`
    ownership, #1713; SET_ENVIRONMENT requires scope=BATTLE or PLACE and a
    `technique.target_weather_type`, #1715; REPOSITION bypasses the command-tier gate,
    validated instead against `target_place.vehicle.unit.commander`, #1714; a UNIT-scope
    STRIKE against a non-overlapping `target_unit`, or a BREACH against a non-overlapping
    vehicle hull, is rejected via `places_overlap` regardless of command tier — the
    boarding gate, #1714),
    `open_champion_duel` (binds a `BattlePlace` to a
    lethal duel via `create_lethal_duel`, gated on an engaged `is_champion_role`, #1710),
    `open_siege_engine_encounter` (same bridge/duel call, no Champion-role gate, #1713)
  - Vehicles (#1714): `create_battle_vehicle` (creates a paired `BattleUnit` +
    `BattlePlace`, plus a hull `Fortification` if `is_structural`), `places_overlap`
    (predicate: do two `BattlePlace` footprints intersect on the battle map, ADR-0085),
    `eject_vehicle_occupants` (clears embedded units'/participants' `place` FK and
    applies a drowning/falling hazard consequence; called from resolution on hull
    breach or living-mount defeat)
  - Conclusion: `check_victory` (graded outcome: decisive if margin ≥ 50, else marginal),
    `conclude_battle` (sets outcome + ends scene; resolves the one story beat this
    battle grades, if any, via `resolve_battle_beats`, #1785, #3559; runs every registered
    `battles.conclusion_hooks` hook, including win-gated Legend wiring below; still never
    calls `complete_story`),
    `maybe_conclude_on_timer` (timeout: defender holds unless attacker met threshold)
- **Legend wiring (`world.battles.legend_wiring`, #2184):** `apply_battle_legend_awards`
  — a `battles.conclusion_hooks` hook (`battles` importing `societies`, the ratified
  direction, both general/reusable systems). Win-gated `create_legend_event` ("Victory at
  {battle.name}") for the winning `BattleSideRole`'s participants + unit commanders (25
  decisive / 12 marginal, `BattleOutcome`-driven); a separate standout pass
  (`create_solo_deed`, 15) fires for *either* side on a resolved RESCUE/ROUT/BREACH
  declaration with `success_level >= 2` — stacks with the victory event. Idempotent via a
  lazy `"Battle"` `LegendSourceType` existence check on `battle.scene`. See
  [battles.md](battles.md#legend-wiring-2184), ADR-0122.
- **Resolution (`world.battles.resolution`):** `resolve_battle_round(battle_round)` →
  `BattleRoundResult` — casts each declaration's `technique` via `resolve_battle_technique`
  (routes through the real `use_technique` magic envelope, not a generic shared check),
  folding in the full modifier stack (Property affinity, terrain, weather property/
  capability, unit quality, swarm-count band bonus, commander bonus, posture, move cost —
  #1711/#1794/#1715/#2007/#1841); REPEL resolves before every other kind so its defense
  bonus is live for STRIKE in the same round (#1712). STRIKE/ROUT attrite
  strength/morale + award VP; SUPPORT/REPEL/HOLD award flat VP; RALLY restores morale;
  RESCUE clears Surrounded; BREACH attrites a `Fortification`'s `integrity` (setting
  `breached=True` at 0) + awards VP; FORTIFY restores it (capped at `max_integrity`) +
  awards flat VP (#1713); failure debits PC health + `process_damage_consequences`. A
  swarm-style target (`individual_count` not None) also loses bodies proportional to
  STRIKE's net attrition / ROUT's actual morale loss via `_apply_swarm_losses` (#1841).
  Returns `BattleRoundResult(vp_awarded, units_destroyed, units_routed, casualties,
  unit_losses)`.
  `BattleTechniqueResolver` is the `resolve_fn` passed to `use_technique`; its roll counts the
  caster's condition check modifiers and spends once-only ones (#3771).
- **Round context (`world.battles.round_context`):** `BattleRoundContext(RoundContext)` —
  wired into `get_active_round_context` (after combat branch); `resolve_battle_round_context`
  finds the character's ACTIVE participant in an active-scene battle.
- **Action Keys:** `begin_battle_round` / `resolve_battle_round` / `conclude_battle` (GM,
  `target_type=AREA`) · `declare_battle_action` (player, `target_type=SELF`, requires
  `technique_id`; forwards `action_kind`/`target_unit`/`target_ally`/`scope`/
  `target_place`/`target_side`/`target_fortification` — all 12 `BattleActionKind` values,
  including BREACH/FORTIFY, are reachable through this Action, see
  [battles.md](battles.md#sieges-1713)) ·
  `challenge_champion_duel` (player, `target_type=AREA`, #1710)
- **Telnet:** `battle [declare strike|support|rescue|rout|rally|repel|hold|breach|fortify|
  set_environment|move|reposition ... with <technique>|duel <front> vs <boss name>|round|
  resolve|conclude]` — `strike`/`rout`/`rally` also accept `side` or `place <name>` scope
  tokens (#1710/#1712); `breach`/`fortify` require `place <name> fortification <kind>`
  (#1713).
- **Enums:** `BattleSideRole`, `BattleUnitStatus`, `BattleParticipantStatus`,
  `BattleActionKind` (12 values, #1713 adds BREACH/FORTIFY, #1714 adds REPOSITION,
  #1715 adds SET_ENVIRONMENT, #2007 adds MOVE),
  `BattleActionScope` (#1710),
  `BattleOutcome`, `UnitQuality`, `TerrainType`, `BattlePosture` (all #1711),
  `FortificationKind` (WALL/GATE/BATTLEMENT, #1713; HULL added for vehicle hulls, #1714),
  `VehicleKind` (SHIP/AIRSHIP/DRAGON/KRAKEN, #1714)
- **Exceptions:** `BattleError` (base + `user_message`) → `BattleConcludedError`,
  `RoundNotOpenError`, `NotAParticipantError`, `CharacterDoesNotKnowTechniqueError`,
  `TechniqueNotBattleReadyError`, `NoCommandHierarchyError`, `InsufficientCommandTierError`,
  `MissingScopeTargetError`, `CannotStrikeOwnSideError` (#1710; guards STRIKE and ROUT
  since #1712), `NotAChampionError`,
  `PlaceAlreadyDuelingError` (#1710; also raised by `open_siege_engine_encounter`, #1713),
  `PlaceScopeRequiredError` (#1712; also raised for REPOSITION outside PLACE scope, #1714),
  `FortificationTargetRequiredError`,
  `FortificationOwnershipMismatchError`, `FortificationAlreadyBreachedError` (#1713),
  `NotVehicleCommanderError` (REPOSITION by a non-commander, #1714),
  `PlacesDoNotOverlapError` (UNIT-scope STRIKE or BREACH targeting a non-overlapping
  place — the boarding gate, #1714)
- **Command Hierarchy & the Champion (#1710):** `CovenantRole.command_tier`
  (NONE/SUBORDINATE/SUPREME) + `.is_champion_role`, settable only on `CovenantType.BATTLE`
  roles; `BattleSide.covenant` links a side to the fielding War Covenant. PLACE/SIDE-scope
  declarations fan out across every unit/participant at the scope target instead of a
  single one. The Champion duel reuses `create_lethal_duel` unmodified, binding the
  `CombatEncounter` to `BattlePlace.combat_encounter`; outcome feedback (rout/destroy the
  loser's unit, VP bonus to the winner) is wired via `world.battles.duel_wiring`.
- **Battle-flow actions (#1712):** `BattleUnit.morale` is a second numeric resource
  alongside `strength` — `status` is always derived jointly from both. ROUT damages an
  enemy unit's morale (own-side excluded); RALLY restores a friendly unit's morale
  (including already-ROUTED units); REPEL/HOLD are PLACE-scope only — REPEL raises a
  same-round STRIKE-defense bonus at a front, HOLD captures/sustains
  `BattlePlace.controlled_by`. No action kind denies/subtracts VP from a side (award-only).
- **Environmental weather (#1715, ADR-0084):** two-tier — `Battle.region`/`weather_override`
  is the battle-wide default (`BATTLE`-scoped `SET_ENVIRONMENT` cast, or ambient-seeded from
  `region` via the Weather system's `get_effective_weather`, see the "Weather" section);
  `BattlePlace.weather_override` (`PLACE`-scoped cast) is a local exception that beats it at
  one front only. `resolution.effective_weather(place)` resolves the precedence: place
  override → battle override → ambient → none, each with a round-count expiry
  (`weather_override_expires_round`, cleared at round-boundary). Feeds the same
  modifier-stack resolvers as terrain via `WeatherTypePropertyEffect`/
  `WeatherTypeCapabilityChallenge`. `world.weather` internals are unchanged — battles only
  ever calls `get_effective_weather(area)` read-only, never writes into `RegionWeatherState`.
- **Peril / Rescue (#1733):** isolated participants can be Surrounded — a staged,
  3-stage acute-peril `ConditionTemplate` (seeded by
  `world.vitals.factories.ensure_surrounded_content`) resolved through the same
  guarded-consequence-pool core (`_resolve_peril_via_pool`) Bleeding-Out uses. Entry
  roll on isolated declaration failure (`_maybe_apply_surrounded`); per-round escalation
  tick gated on declaring-this-round or `Battle.afk_peril_override`
  (`_advance_surrounded_participants` / `advance_surrounded`); terminal stage routes to
  an enemy-vs-pvp pool (`select_surrounded_terminal_pool`, ADR-0023-safe); a
  `BattleActionKind.RESCUE` clears an ally's Surrounded condition
  (`_resolve_rescue_success`), declared via `battle declare rescue <ally> with
  <technique>`. See ADR-0074 for the AFK-safety exception.
- **Sieges (#1713):** `Fortification` (wall/gate/battlement, per `BattlePlace`, each
  independently breachable — ADR-0083) + `BREACH`/`FORTIFY` `BattleActionKind` values,
  ownership-validated in `declare_battle_action`. `open_siege_engine_encounter` binds a
  siege-engine skirmish the way `open_champion_duel` binds a Champion challenge, without
  the Champion-role gate. `create_fortification` snapshots starting integrity from
  `Building.fortification_level`, itself raised via a persistent `FORTIFICATION_UPGRADE`
  Project (`world.buildings.fortification_services`). BREACH/FORTIFY are reachable
  through `DeclareBattleActionAction` and `CmdBattle`'s telnet grammar, the same as every
  other `BattleActionKind` (#1713). See [battles.md](battles.md#sieges-1713) for the full
  mechanism.
- **Vehicles (#1714):** `BattleVehicle` pairs a `BattleUnit` (fights, takes STRIKE
  damage, can be destroyed) with a `BattlePlace` (what other units/participants embed
  onto). `create_battle_vehicle` builds the pair, plus a hull `Fortification` for
  structural vehicles (ship/airship) — living mounts (dragon/kraken) have none and
  route destruction through `BattleUnitStatus.DESTROYED` instead. `REPOSITION` moves
  a vehicle's `BattlePlace` on the shared `(x, y)` battle-map plane (ADR-0085),
  gated on `target_place.vehicle.unit.commander` rather than covenant `command_tier`.
  `places_overlap` then range-gates cross-vehicle targeting: a UNIT-scope STRIKE or a
  BREACH against another vehicle's hull is rejected (`PlacesDoNotOverlapError`) unless
  the acting side's place overlaps the target's — the mechanism that makes "boarding"
  mean something, independent of the room-scoped `can_perceive`. On hull breach or
  living-mount defeat, `eject_vehicle_occupants` clears every embedded unit's/
  participant's `place` FK and applies a drowning (ship/kraken) or falling
  (airship/dragon) hazard consequence (ADR-0073) — abstract units take a flat
  strength penalty unless they carry the matching `flying`/`aquatic` `Property`; real
  participants route damage through `mitigate_flat_damage` (resistance counts as toughness) then
  `process_damage_consequences`. Reposition movement resolution is built
  (`_resolve_reposition_success` in `resolution.py`), and its `CmdBattle` telnet
  subcommand (`battle declare reposition <place> <dx> <dy> with <technique>`)
  shipped with #2007; a player-facing embark action (setting a unit/participant's
  `place` FK to a vehicle's place, today only doable by direct model manipulation)
  remains deferred. See [battles.md](battles.md#battlevehicle) for the full
  mechanism.
- **REST/WS surface (#2009):** `BattleViewSet` (`IsAuthenticated`, scene-gated exactly like
  `CombatEncounterViewSet` — staff unfiltered, else `scene__in=Scene.objects.viewable_by`,
  404s a private battle rather than leaking a 403) exposes `GET /api/battles/` (list,
  `?scene=`/`?outcome=` filters) and `GET /api/battles/<pk>/` (`BattleDetailSerializer` —
  the single aggregate: sides → places (x/y/footprint/terrain/`controlled_by`/
  `encounter_scene_id`/`vehicle`/`fortifications`) → units → participants (persona
  id/name/thumbnail only)). `notify_battle_state_changed` sends a slim `BATTLE_STATE`
  WS ping (`{battle_id, round_number}`, no battle data) to connected participants from
  `begin_battle_round`/`resolve_battle_round`/`conclude_battle`, each via
  `transaction.on_commit` (see ADR-0095: ping-plus-refetch, not a state payload push).
  Frontend: `/scenes/:id/battle` — a read-only React Flow `BattleMapPage`, refetching
  the aggregate via React Query on `BATTLE_STATE` receipt. See
  [battles.md](battles.md#web-surface-2009) for the full contract.
- **Staging (#2010):** the setup layer had no mutation path at all before this — a Battle
  could only exist via admin/tests/factories. New parallel catalog models:
  `BattleMapBlueprint` (`name` unique, `is_active`) → `BlueprintBattlePlace`
  (`terrain_type`/`movement_cost`/`x`/`y`/`footprint_radius`, unique `(blueprint, name)`)
  → `BlueprintFortification` (`kind`/`max_integrity`/`defending_side_role`) —
  catalog-time counterparts to `BattlePlace`/`Fortification`, copied onto a live
  `Battle` by `instantiate_battle_blueprint`; `BattleUnitTemplate` (`name` unique,
  `quality`/`strength`/`morale`/`individual_count`/`properties` M2M/`capabilities` M2M
  through `BattleUnitTemplateCapability`) — catalog-time counterpart to `BattleUnit`,
  copied by `spawn_units_from_template`. **Services** (`world.battles.staging`):
  `stage_battle` (creates a Battle + both sides, optionally cloning a blueprint;
  `location` kwarg binds `battle.scene.location` — battles stay location-less by
  default, ADR-0081), `instantiate_battle_blueprint` (`replace=True` guarded against
  an already-live battle — a round opened, or a unit/participant stationed —
  `BattleStagingError`), `spawn_units_from_template` (clamped to
  `MAX_TEMPLATE_SPAWN=20`). **Actions** (all `MinimumGMLevelPrerequisite(GMLevel.JUNIOR)`,
  `target_type=SELF`): `create_battle`, `stage_battle_map`, `spawn_battle_units`,
  `enlist_battle_participant` (the latter three battle-scoped, re-verifying
  `_actor_may_gm_battle`), `browse_battle_catalog` (read-only, `is_active=True` only —
  the one surface the catalog-visibility rule is enforced on). `CreateBattleAction` is
  a third writer of `SceneParticipation.is_gm` (see the "Scenes" section). **Telnet**:
  `battle create/stage/spawn/enlist/maps/units` subverbs (`CmdBattle`). **Catalog API**:
  `GET /api/battles/map-blueprints/` / `GET /api/battles/unit-templates/`
  (`ReadOnlyModelViewSet`s gated `world.gm.permissions.HasGMTrust` — new JUNIOR-tier
  DRF permission class, staff bypass). **Web**: `StagingPanel`
  (`frontend/src/battles/components/`) on `BattleMapPage`, gated by dispatchable-action
  presence, dispatching through the same generic Action seam
  (`DispatchResultSerializer.success` is now nullable on the wire to distinguish an
  honest failure from a real success). See ADR-0111 and [battles.md](battles.md#staging-2010)
  for the full contract.
- **Deferred follow-ups:** battle writeup page (#1735 — should reuse
  `BattleDetailSerializer`'s aggregate rather than authoring a second one; the live
  strategic map itself shipped, #2009); naval/aerial embark actions remain deferred
  (#1714) — the vehicle model, REPOSITION declaration and movement resolution,
  overlap-gated boarding, hull-breach/living-mount-defeat ejection, and REPOSITION's
  telnet subcommand are built (see the Vehicles subsection above; the telnet gap
  closed with #2007). Live narration of battle actions (any kind, not
  vehicle-specific) is also unbuilt — `push_ephemeral_interaction` requires a
  player `persona` and battle-linked Scenes are created with `location=None`,
  skipping room-based broadcast entirely; see the narration-scope correction note
  in [battles.md](battles.md#battlevehicle).
- **Test coverage:** unit + integration tests in `src/world/battles/tests/`
  (including `test_siege.py`'s three E2E siege journeys, #1713, and
  `test_seed_staging_catalog.py`, #2010) and
  `src/world/buildings/tests/test_fortification_upgrade_kind.py` (#1713); E2E journeys
  `src/integration_tests/pipeline/test_battle_telnet_e2e.py`, `test_battle_peril_rescue_e2e.py`,
  `test_battle_staging_telnet_e2e.py` (#2010)
- **Integrates with:** scenes (1:1 extension), character_sheets (participant/commander FK),
  vitals (damage consequences; shared `_resolve_peril_via_pool` core for Surrounded, #1733),
  conditions (the "Surrounded" staged `ConditionTemplate`, #1733; `CapabilityType` via
  `BattleUnit.capabilities`/`BattleUnitCapability`, #1794), weather (read-only
  `get_effective_weather(area)` via `Battle.region` to seed ambient weather, #1715 —
  see the "Weather" section above; no write dependency), areas (`Battle.region` FK), magic
  (`BattleActionDeclaration.technique` FK; `resolve_battle_technique`
  → `use_technique`; `TechniquePropertyAffinity.technique` FK, #1794; `Technique.target_weather_type`
  for `SET_ENVIRONMENT` casts, #1715; military-grade
  `summon_ally(payload.military=True)` now reading `payload.properties`/
  `payload.capabilities`, #1711/#1794), mechanics (`Property` via `BattleUnit.properties`;
  `HasProperties`/`HasCapabilities` `Protocol`s, #1794), checks (`perform_check` sourced from
  `resolve_cast_check` (`world/magic/services/magic_skills.py`) — the shared "Magic Check" with the Path's stats and the
  technique skill as terms, falling back to the technique's `action_template.check_type` only for a caster with no Path, ADR-5394 — via
  `use_technique`; `select_consequence` for the Surrounded entry roll and resist checks,
  #1733), combat
  (`BattlePlace.combat_encounter` bridge, now wired for Champion duels, #1710, and
  siege-engine skirmishes, #1713; shared `RoundStatus` / `AbstractRound`), covenants
  (`BattleSide.covenant`; `CovenantRole.command_tier`/`.is_champion_role`, #1710), stories
  (`campaign_story` FK — beat-resolution linkage via `world.battles.beat_wiring`'s
  campaign-stakes propagation, #1785; also read directly as the `story=` arg to the
  win-gated `create_legend_event` call, #2184), societies (`world.battles.legend_wiring`
  imports `societies.services.create_legend_event`/`create_solo_deed` +
  `societies.models.LegendEntry`/`LegendSourceType` — a battle-conclusion hook, `battles`
  importing `societies`, #2184), buildings (`Fortification.building` FK, nullable,
  #1713 — `create_fortification` reads `Building.fortification_level` once at creation;
  this app does not import `world.buildings` beyond that FK),
  actions (REGISTRY + `get_active_round_context` seam), gm (`world.gm.permissions.HasGMTrust`
  gates the two staging catalog `ReadOnlyModelViewSet`s; `MinimumGMLevelPrerequisite
  (GMLevel.JUNIOR)` gates the 5 staging Actions, #2010)
- **Source:** `src/world/battles/`
- **Details:** [battles.md](battles.md)

### Worship & Ceremonies (#2355/#2289)
Gods as authorable data with worship economies, and ceremonies (funerals first) as
lightly-structured freeform RP. Full doc: `docs/systems/worship.md`; model decision ADR-0132.

- **Worship models** (`world/worship`): `WorshipTradition` (name, `rites_specialization` FK →
  skills.Specialization), `WorshippedBeing` (tradition FK, `domains` free-text spheres (#3776, no
  lookup table — no mechanical matching need confirmed), `resonance_pool` + `lifetime_worship`
  BigIntegers, nullable OneToOne `avatar_sheet`, `is_active`, `tarot_cards` M2M → `tarot.TarotCard`
  (through `BeingTarotCard`, #4198: the link row carries `is_reversed`; the auto table adopted in place)
  (#3776 Task 9, blank, no cap, `related_name="represented_beings"`), nullable `codex_entry` FK →
  `codex.CodexEntry` (#3776 Task 11, `PROTECT`, `related_name="worshipped_beings"` — mirrors
  `Gift.codex_entry`/`Technique.codex_entry`/`HouseCharterOption.codex_entry`; visibility reads
  entirely through the linked entry's `is_public` tier)), `BeingFacet` (favored
  aesthetic Facets, #3776), `BeingNickname` (#3776: alternate names worshippers use, unique per
  being+name; a house's patron is the god itself, `societies.Organization.patron`, #5110), `BeingResonance` (#3776: `resonance` FK + `tier` (`BeingResonanceTier`:
  FAVORED/ASSOCIATED), unique per being+resonance — FAVORED pays double on future worship-rite
  reward calculation, #3777), `BeingRelationship` (#3776: `being_a`/`being_b` FKs +
  `valence` (`BeingRelationshipValence`: ALLY/RIVAL/FEUD/UNKNOWN) + `story_from_a`/`story_from_b`
  (#4198, one telling per side, `story_from(being_id)`); NO
  hidden-truth field, a real hidden truth is a separately-authored `CodexEntry` reached
  via a `Clue`; `save()` sorts being_a/being_b into pk-ascending order, DB-enforced, so
  a caller can't record the same undirected pair twice under swapped args),
  `WorshipFeastDay` (#3776 Task 9: `being` FK + `ic_month`/`ic_day` (no year, mirrors
  `weather.FeastDay`'s shape) + `name`/`lore`, unique per being+date — worship gets its own
  model rather than reusing weather's; doubles a worship-rite award on the day, #3777),
  `RiteKind` (#3777: pantheon-wide rite catalog, `tier` 1..3 sets AP cost and the award row;
  tier 3 is a Ceremony), `WorshipRite` (#3777: a being's own instantiation, flavor + `check_type`
  + one of the being's `BeingResonance` rows; unique per being+name), `WorshipRiteTierAward`
  (#3777: `resonance_amount`/`favor_amount` per (tier, `CheckOutcome`); every pair seeded, a
  missing row raises), `WorshipRitePerformance` (#3777: the audit row, the `ResonanceGrant`
  WORSHIP_RITE source and the weekly favor cap; nullable `scene`, OneToOne `ceremony` for tier
  3), `Relic` (#3777: OneToOne to a specific `ItemInstance` sacred to a being),
  `ShrineDetails` (#3778: the room-level site, OneToOne sidecar on a SHRINE-strategy
  `RoomFeatureInstance`; `being`, `founder_character_sheet`, `consecration_points`),
  `TempleDedication` (#3778: the building-level site, FK `Building`, one active per building
  via `dissolved_at`; one shared `consecration_points` for every room under the building's
  area node), `Prayer` (#3779: a character's freeform words to a being, a plain log;
  `devotion_granted` (the favor a holy-site prayer's AP earned) and `ap_spent` (#4349),
  `dire_straits` + OneToOne `intervention` when a miracle answered), `Vision` (#3779: GM-sent prose from a being, `reveal_source`,
  optional `prayer` / CODEX `clue` / `episode`, OneToOne `message` → the VISIONS
  `NarrativeMessage` that delivered it), `ConsecrationTier` (#3778: authored `min_points` → `bonus_percent` ladder per
  scope SHRINE/TEMPLE), `WorshipGrant` (audit ledger),
  `DevotionStanding` (unique sheet+being, `favor`/`lifetime_favor`), `WorshipDeclaration`
  (OneToOne sheet; `public_being` + `secret_being` + minted `secret` FK; `public_is_sincere`
  BooleanField default True, #2361 — the heart-vs-lip-service inward truth, private,
  owner/staff-only in the sheet identity serializer).
- **Favor with beings** (#4333 slice 1, ADR-4333-A): `DevotionConfig` (singleton: default
  `invocation_check_type`, `base_difficulty`, favor ease thresholds/points,
  `invocations_per_week`, `prayer_ap_per_favor`, `prayer_weekly_ap_cap`), `FavorOutcomeAward`
  (kind INVOCATION / CLOSING / SACRIFICE / OFFICIANT / CHOSEN_ANIMA / INTERVENTION_SPEND /
  INTERVENTION_DEBT / INTERVENTION_WAIT_HOURS × `CheckOutcome` → amount), `FavorInvocation` (the weekly counter and log; `player_line`; scene / mission /
  scene-action links), `WorshippedBeing.invocation_check_type`, `ModifierTarget.target_being`
  with the `favor_invocation`/`favor_earning` categories. The Chosen bonuses (#4341,
  ADR-4341): `ChosenFavorConfig.chosen_distinction` (the distinction every Chosen holds; its
  effects on the patron targets `ModifierTarget.targets_patron` are the Chosen earning bonus
  and invocation ease; replaced `earn_bonus_percent`/`invocation_ease_points`),
  `favor_services.chosen_patronage_of`/`chosen_patronages_for`/`chosen_standing_q` (Chosen =
  valence set and not PACT), `patron_modifier_total`, `general_favor_modifier_total`,
  `ensure_patron_modifier_targets`, `services.grant_chosen_distinction`/
  `grant_chosen_distinction_to_chosen`. Services: `favor_services.
  ensure_being_modifier_targets`, `favor_modifier_total`, `earning_rate` (scales every
  `bump_devotion`, which now returns `DevotionBump(standing, credited)`);
  `invocation_services.invocation_difficulty`, `invocation_refusal`, `invoke_favor`
  (returns the FAVOR `ModifierContribution`), `invocation_options`. Wired into mission option
  checks, scene self-checks and scene action requests; `GET /api/worship/beings/
  invocation-options/`; telnet `invoke` and `invoke=<being> [line=<line>]`.
- **Pledges and sacrifices** (#4333 slice 2, ADR-4362): `Pledge` (a being's pledge type:
  favor target, span in game weeks, a tier 1 or 2 closing rite; credited content),
  `PledgeDetails` (the PLEDGE `Project`'s sidecar: sheet, pledge, prayer, closing
  performance, close attempts), `PledgeCredit` (one favor credit with base, earning rate,
  credited and its deed / sacrifice / rite), `DevotionConfig` deed percents, weekly deed cap
  and the sacrifice-by-meaning numbers (#4500: carry gate, ease per point, sacrifices per
  week), `CeremonyOffering.being`/`pledge_details`/`facet` (a sacrifice outside a ceremony)
  with `outcome_tier`/`game_week`/`counted` and its `OfferingSignal` rows. Services (`worship/pledge_services.py`): `take_pledge`,
  `record_pledge_credit` (from `bump_devotion`: progress is favor), `credit_pledge_deed`
  (from `grant_resonance`; passive sources skipped via `PASSIVE_DEED_SOURCES`), `close_pledge` (one retry after a failed first close; atomic
  RESOLVING + `resolve_project`), `resolve_pledge_project` (CLOSING award, or on a lapse the
  Partial Success award at half the target), `service_terms`, `pledge_card`,
  `holy_sites_here`; `ceremonies.services.sacrifice_items` / `give_up_item` / `read_item`
  and `worship/sacrifice_services.py` (the sacrifice check, award and weekly limit; items
  never pay by price, ADR-4462);
  **What she wears** (#4520, slice 3 of #4462): `BeingFacet.invocation_ease_points` /
  `earning_bonus_percent`, `DevotionConfig` `worn_item_max_points` / `worn_items_counted` /
  `resonance_fed_per_point` / `resonance_fed_max_points` / `invocation_meaning_ease_max`,
  `FavorInvocation.worn_ease` with `InvocationPiece` and `InvocationPieceSignal` (the GM's
  invocation detail), `MeaningSignalKind.RESONANCE_FED`; `worship/worn_services.worn_meaning`
  (worn pieces ease `invocation_difficulty` and raise `earning_rate`), the staff Favor
  invocation page, the Being Service builder's favored-facet rates and supplier panel.
  **Keepsakes, trophies and requests** (#4530, slice 4 of #4462): `RequestedItem` (a pledge's
  or tier 1 or 2 rite's cheap item, template or facet, quantity, points, hint),
  `OfferingSignal.requested_item`, `CeremonyOffering.player_line`, `Relic.invocation_points`, `InvocationPiece.source`,
  `DevotionConfig` `invocation_ease_per_keepsake_point` / `keepsake_*` / `trophy_*` /
  `rite_*` / `requested_item_*`; `worship/request_services.py` (`assign_requests`,
  `request_lines`), `sacrifice_services.lift_botch`, `rite_services.read_rite_gifts` and
  `perform_worship_rite(..., offered_items=, closing_of=)`, `worn_services._carried_pieces`
  (keepsakes of the being and its Relic ease the call), `PledgeCard.requests`; the Being
  Service builder's requested-items table and supplier panel.
  `perform_worship_rite(..., pay_award=False)`. Actions `pledge_take`, `pledge_close`,
  `sacrifice`; API `pledges/`, `pledge-cards/`, `beings/{id}/service-terms/`,
  `beings/holy-site/`; telnet `pledge`, `pledge/close`, `sacrifice`; admin Being Service
  builder (`/admin/_being_service/<being>/`).
- **Answers at the close** (#4333 slice 3, ADR-4333-B): `Answer` (text staff wrote ahead for
  a being, optionally one pledge type, at one outcome tier: delay, answer, fact + fact clue,
  cost + cost pool, follow-up + follow-up clue, onlooker line, conceals source, weight;
  credited content), `AnswerSacrificeLine` (one line per facet), `PendingAnswer` (held until
  the being's pool can pay), `Vision.answer`. Services (`worship/answer_services.py`):
  `draw_answer`, `answer_body`, `deliver_answer`, `deliver_pledge_answer` (from
  `close_pledge`, after the resolution commits), `deliver_held_answers` (daily task
  `worship.held_answers`), `cost_condition_names`; `models.answer_part_errors` (no fact below
  Success, no follow-up clue below Partial Success). API: `VisionSerializer` gains
  `clue_name`, `follow_up_footnote`, `condition_names` (the same footnotes end the narrative message); staff
  `admin/beings/{id}/held-answers/` and overview counts. Admin: the Answer builder
  (`/admin/_being_answers/<being>/`).
- **Stewards** (#4333 slice 4, ADR-4333-C): `BeingSteward` (O2O being, FK `GMTable`: the table
  whose GM answers for the being; refused below Senior and for a being with a god sign),
  `DevotionConfig.steward_answer_days`, `GMPrompt.pledge` and the `BEING_ANSWER` prompt kind and
  group (a decision kind). Services (`worship/steward_services.py`): `god_signs`,
  `steward_refusals`, `stewarded_refusal` (members only: pledge, invoke, pray, sacrifice; a
  member's sacrifice needs no shrine), `route_to_steward` (from `close_pledge`, in place of the
  draw), `answer_options`, `may_write_free_text`, `catalogue_clues`, `send_steward_answer`,
  `dismiss_being_answer`, `expire_steward_prompts` (hourly task `worship.steward_answer_timeout`),
  `stewarded_beings_for`, `may_author`. Action `gm_being_answer` (`AnswerBeingPromptAction`).
  API: `/api/worship/stewarded-beings/`, `steward-pledges/`, `steward-answers/`,
  `steward-sacrifice-lines/`, `steward-prompts/` (+ `answer/`, `dismiss/`); `GMPromptSerializer`
  gains `being_answer_summary`, `being_answer_table`. Telnet `gm prompt answer`. Admin:
  `BeingStewardInline` on the being's change form. Frontend: the table page's Beings tab.
- **Answering live** (#4333 slice 5, completes #3298): `GMPrompt.rite_performance`,
  `GMLevelCap.may_adapt_answers`; `worship/live_services.py` (`route_live_answer`,
  `live_panel`, `send_live_answer`, `dismiss_live_prompt`, `live_limit_reason`,
  `may_adapt_answers`); `answer_services.deliver_live_answer`; `services.miracle_ineligibility`
  (the eligibility check shared with `fire_divine_intervention`). API:
  `/api/worship/live-answers/` (+ `answer/`, `dismiss/`); `GMPromptSerializer.being_answer_live`.
  Telnet `gm prompt answer <id> answer=|miracle=`. Frontend: `LiveAnswerPanel` in the scene GM
  queue.
- **Worship services**: `grant_worship`, `bump_devotion` (+ God's Favorite
  Princess/Prince/Chosen achievement on top-favor reach/tie), `gods_favorite_achievement_for`;
  `mint_worship_secret` (`worship/secrets.py`); `convert_public_worship(sheet, new_being, *,
  is_sincere=True)` (#2361 — the single write path for a post-CG public conversion; get-or-
  creates the declaration, repoints `public_being`, stores `public_is_sincere`; never touches
  `DevotionStanding` or the secret side); `is_birth_favored_by(sheet, being, *, today=None)`
  (#3776 Task 9 — pure query: True iff `sheet.tarot_card` is one of `being.tarot_cards` AND
  `today` is `sheet`'s birthday; `today` defaults to `game_clock.get_ic_now()`, not the wall
  clock; read by #3777's reward calc, grants nothing itself). **Rites** (`worship/rite_services.py`,
  #3777): `perform_worship_rite(sheet, rite, *, scene)` (tier 1-2 scene act: 1 AP per tier +
  social fatigue, the rite's check with the tradition specialization, then `apply_rite_award`),
  `apply_rite_award` (the shared payout: (tier, outcome) row × `reward_multiplier_percent`
  (FAVORED resonance, feast day, birth favor, each ×2 PLACEHOLDER), performance row, resonance
  grant, devotion capped once per rite per `GameWeek` via `favor_capped_this_week`), action
  `PerformWorshipRiteAction` (`worship_rite`), `GET /api/worship/rites/`. **Consecration**
  (`worship/consecration_services.py`, #3778): `shrine_at`, `building_over` (walks `Area.parent`
  to the BUILDING node), `temple_over`, `sites_of(room_profile, being)` → `ConsecrationSites`
  (shrine + temple of that being; `.bonus_percent()` adds the two), `consecration_bonus_percent`
  (the one-call form); `apply_rite_award` multiplies the award by the bonus and calls
  `grow_consecration(sites, rite)` (+`tier` points per site via `F()`), `found_shrine` /
  `dissolve_shrine` (gate: the room's `effective_owner` persona; one feature slot per room),
  `dedicate_temple` / `revoke_temple` (gate: `owner_persona`, the area holder, or its org
  leader), actions `shrine_found`/`shrine_dissolve`/`temple_dedicate`/`temple_revoke`;
  `ConsecrationError` (`SiteNotHeld`, `SiteAlreadyTaken`, `SiteNotFound`). **Prayers**
  (`worship/prayer_services.py`, #3779): `pray(sheet, being, text, *, on_behalf_of=None, ap=0)` (log; holy-site
  favor by the AP spent via `sites_of` + `prayer_ap_left_this_week`, #4349; `dire_straits_for` =
  Soulfray via `get_soulfray_warning` or health ≤ `KNOCKOUT_HEALTH_THRESHOLD` of the one prayed
  for → `intervention_services.fire_divine_intervention` on NEAR_DEATH narrowed to that being), `send_vision(...)` (spends the pool, VISIONS narrative
  message, `acquire_clue` for a CODEX clue, episode needs a `StoryParticipation`), actions
  `pray` / `vision_send` (staff), telnet `pray` / `vision`, `GET /api/worship/prayers/`,
  `GET|POST /api/worship/visions/`; `intervention_services.fire_divine_intervention(praying, *,
  trigger, trigger_event, scene, being, target)` is the one graded roll (#4349: backfire, sign,
  lesser answer, rescue, bigger miracle; spend, owed favor and minimum wait by `FavorOutcomeAward`
  rows; `DevotionStanding.owed_favor` paid first by `bump_devotion`) that a prayer, a prayer for
  another and `maybe_fire_divine_intervention` (divine intercession) all call; `GET
  /api/worship/owed-favor/`; `WorshippedBeing.intervention_pool`, `Miracle.min_outcome_tier`. **Deity Editor**
  (`worship/editor_services.py`, #3780): `BeingPage` + `save_being(page, *, being=None)` (one
  transaction: being, Codex page via `ensure_codex_entry`, quote, `is_public`, the Obscure
  `OrganizationCodexGrant`, satellite sets replaced wholesale), `visibility_of` /
  `obscure_organization_of` (`BeingVisibility`); `WorshippedBeing.gm_notes`; staff API
  `/api/worship/admin/beings/` (`StaffBeingViewSet`: tiles sorted by pool, `StaffBeingFilterSet`
  visibility filter, nickname search, page create/update, `options`, and the dashboard actions
  `overview` / `worship` / `sites` / `prayers` / `visions` / `relics` / `codex`); web
  `frontend/src/pantheon/` at `/staff/pantheon`. CG: `CharacterDraft.public_worship`/
  `secret_worship` → `_create_worship_declaration` at finalization. Seeds: `worship` cluster
  (Rites skill + 4 specs, Ceremony Rites CheckType in the Faith category, Devotion aspect for Path of the Chosen,
  achievements, PLACEHOLDER beings); `secret-investigation` consent category in the consent seed.
- **Ceremony models** (`world/ceremonies`): `CeremonyType`
  (Funeral/Blessing/Sermon/Seance/Wedding/Conversion/Coronation/Rite rows — seeded via the
  `"ceremonies"` cluster, #2393/#2358/#2361/#3777), `Ceremony` (officiant Persona, TRUE
  `being` vs `presented_being` — player surfaces render
  presented ONLY, one-OPEN-per-location constraint, nullable scene/event/title FKs
  — `title` is CORONATION-only, nullable `worship_rite` FK — RITE-only, the TRUE being's tier
  3 rite (#3777), `quality_level`),
  `CeremonyHonoree` (with the face honored, #5403), `CeremonyOffering` (item destroyed; snapshot),
  `CeremonySpeech`,
  `CeremonyConfig` singleton (`get_ceremony_config`, PLACEHOLDER magnitudes),
  `WorshipConversionOffer` (#2361, one per PC-officiated Conversion honoree —
  PENDING/ACCEPTED/DECLINED + `is_sincere`, mirrors `SeanceManifestationOffer`).
- **Ceremony services**: `open_ceremony` (twisted-rite being/presented mapping; validates
  honoree count/liveness per type — CONVERSION needs exactly one, the convert),
  `record_offering` (pool → TRUE being; devotion follows belief; an item counts by its meaning
  points, never its price, within the weekly limit it shares with shrine sacrifices; one
  carrying a facet the TRUE being favors has its points multiplied by
  `CeremonyConfig.offering_favored_facet_multiplier_percent`, #3777, #4500), `record_speech`
  (Performance/Oratory), `finish_ceremony` (Rites + tradition-spec quality roll; a RITE
  ceremony pays its tier 3 rite award off that roll through `apply_rite_award`, #3777; honoree deeds
  via `create_solo_deed` — `_mint_ceremony_deed` takes optional `archetypes`/`scene` kwargs,
  #2361; officiant cut; funeral → `execute_will` NO-OP seam for #1985; WEDDING
  refuses to marry until every `WeddingConsentOffer` is ACCEPTED, then marries the
  honorees — their active Betrothal when one stands, else `kinship.record_marriage` (#4232).
  The marriage or the crowning is recorded before the roll and the honors, so a refused rite
  pays nothing and stays open (#5710);
  CORONATION (open precondition: exactly one honoree holding
  `title`) mints the permanent `Coronation` record; conversion → `convert_public_worship` per
  confirmed honoree, tags the deed with the existing "Treacherous Scandal"
  `PhilosophicalArchetype` when converting away from an already-declared faith so
  `route_deed_reach` (#1464) judges it),
  `abandon_ceremony`, `open_funeral_for` (ghost container); `run_twisted_rite_leak`
  (`ceremonies/leak.py` — consent-gated Search roll → clue on the worship Secret; rolled `leak_detect_difficulty_level` levels above the level of the rite's scene, #5405).
  Exceptions: `CeremonyError` (user_message). `respond_to_conversion_offer` (#2361,
  account-scoped accept/decline, mirrors `respond_to_seance_offer`; accepting records
  the heart-vs-lip-service choice on the offer — the actual repoint happens at finish),
  `pending_conversion_offers_for_account` (PENDING offers whose rite is still OPEN; #3657
  tranche 16, a closed rite's offer had stayed listed while its answer was refused).
  Actions: `conversion_offer_respond`; telnet `ceremony/conversion <convert>[=<being>]`
  opens the rite (tranche 16: the subverb was missing, so telnet could not mint an
  offer) and `accept conversion`/`decline conversion` (offers/accept/decline, telnet accept is always sincere — the
  lip-service choice is web-only); API `/api/ceremonies/conversion-offers/` (list + accept/decline,
  `WorshipConversionOfferSerializer`, `accept` body takes optional `sincere`); frontend
  `ConversionOfferBanner`/`ConversionOfferDialog` (mounted in `Layout.tsx` next to
  `SeanceOfferBanner`; the dialog's Switch carries the heart-vs-lip-service choice).
- **Wedding/Coronation (#2358)**: `WeddingConsentOffer` (one per spouse honoree, minted by
  the officiant's `open_ceremony` call at ceremony START, shares `SeanceOfferStatus`) —
  `respond_to_wedding_consent_offer` (account-scoped, mirrors `respond_to_seance_offer`; a
  DECLINE calls `abandon_ceremony`), `pending_wedding_consent_offers_for_account`. Consent
  replaced the earlier idea of gating at `propose_betrothal`; the union + marriage pact still
  mint only at FINISH via `world.societies.houses.pact_services.solemnize_wedding`.
  `Coronation` (`honoree_sheet` + `title`, `UniqueConstraint` — one-off per (honoree, title),
  a later coronation for a DIFFERENT title still stands) is minted at FINISH, never OPEN, so an
  abandoned attempt never blocks a retry. Neither type mints extra flat prestige beyond the
  shared honoree-renown pass — event grandeur (#2357) is the prestige-influx lever. Actions:
  `wedding_consent_respond`; telnet `ceremony/wedding`, `ceremony/coronation`, `accept wedding`/`decline wedding`
  (offers/accept/decline, mirrors `accept seance`). Divorce (`initiate_divorce`, unilateral, both
  spouses' personal prestige hit, initiator steeper) lives in `docs/systems/houses.md`'s pacts
  section — it is a house-pact concern, not a ceremony.
- **Seance (#2393)**: `SeanceManifestationOffer` (one per honoree, PENDING/ACCEPTED/DECLINED)
  — created by `open_ceremony` for a SEANCE-type ceremony. `respond_to_seance_offer`
  (account-scoped accept/decline; accept moves the honoree's character to the ceremony's
  location), `pending_seance_offers_for_account`, `revoke_seance_manifestations` (called from
  `finish_ceremony`/`abandon_ceremony`, unpuppets any manifested RETIRED honoree). Retired-login
  bypass lives on `Account.can_puppet_for_seance` — deliberately NOT merged into
  `can_puppet_character`/`get_available_characters` (see ADR-0147). Actions:
  `seance_offer_respond`; telnet `accept seance`/`decline seance` (offers/accept/decline); API
  `/api/ceremonies/seance-offers/` (list + accept/decline); frontend `SeanceOfferBanner`.
- **Integration**: `GhostWindowPrerequisite` third container (open funeral, or an open
  ACCEPTED seance, at the ghost's location, #2393); `_dead_owner_trusts` corpse-handler
  exemption (`flows/service_functions/
  inventory.py`); `ceremonies.auto_abandon` hourly cron. Actions `ceremony_open`/`_offering`/
  `_speech`/`_finish`/`_abandon`; telnet `ceremony` family; API `/api/worship/beings/` +
  `/api/ceremonies/ceremonies/` (both paginated read-only); game-view `CeremonyRoomCard`.

### Pacts with beings (#4341)
A character's standing bargain with a being, offered on a pledge and accepted at its closing
rite; the being becomes her patron. Full doc: `docs/systems/pacts.md`; ADR-4341.

- **Models** (`world/pacts`): `PactOffer` (credited content: being, offer/closing/onlooker
  text, `period_weeks`, staged `condition`, `severity_per_miss`), `PactOfferCommitment`
  (`CharacterPactCommitmentKind` FAVOR_EARNED or CUSTOM, `owed_by_holder`, `amount`, `notes`),
  `CharacterPact` (holder, offer, `devotion_standing`, `condition_instance`, `signed_at`,
  `dissolved_at`, `dissolution_reason` `CharacterPactEnding` BREACH/RENOUNCED/PARTY_ENDED; one
  active per standing), `PactPeriodDetails` (sidecar of a `ProjectKind.PACT_PERIOD` project;
  null `commitment` = ease-out period; `resist_outcome`, `severity_change`, `stage_after`),
  `PactCredit` (favor credited to a period by source, `base` counted once against the deed
  cap). `Pledge.pact_offer` FK.
- **Services** (`world/pacts/services.py`): `sign_being_pact` (PACT patronage unless Chosen,
  condition at its first stage, one period per FAVOR_EARNED commitment), `record_pact_credit`
  (from `bump_devotion`), `resolve_pact_period` / `grade_pact_period` (registered in
  `pacts/apps.py`; met eases, short rises after the worse stage's resist roll by tier),
  breach at the last stage (release a PACT patronage, settle pool, closing and onlooker
  lines), `renounce_pact`, ease-out of the cost by `severity_per_miss` per period (the first stage,
  the benefit, is removed at the end, never eased back into), `pact_card` /
  `pact_cards_for`, `pact_offer_summary` / `offered_pact_summary`, `pact_beings_for`,
  `pact_deed_favor_this_week`. Accepted through `close_pledge(..., accept_pact=True)`.
- **Interfaces**: `GET /api/pacts/cards/`; actions `pact_renounce`, `pledge_close`
  (`accept_pact`); telnet `pact`, `pact/renounce <being>`, `pledge/close/accept`; web
  `PactCard` in the sheet's worship section; admin Pacts section on the Being Service builder
  and the pledge's "Pact offered at the close" field.
- **A being leads a Court (#4439):** the avatar sheet is the Court master; stacking with Chosen
  and pact is allowed (ADR-4439-A).
- **Not built** (own issues): follower pacts (#4437), spirit companions (#4438), commitments
  that trigger on their own (#4440).

### Wills & Estate Settlement (#1985)
Death opens a settlement window; the estate executes through the first of three doors —
funeral finish, executor will-reading, or the deadline sweeper (14 real days, PLACEHOLDER)
— never blockable by an idler, never stealing RP (ADR-0133). Full doc:
[estates.md](estates.md).

- **Models** (`world/estates`): `Will` (OneToOne sheet; testament prose; frozen once a
  settlement exists), `WillExecutor` (persona; any one may read), `Bequest` (kind-major
  lines: SPECIFIC_ITEM/COIN_AMOUNT/ALL_COIN/BUILDING/BUSINESS/RESIDUARY/WRITINGS (#3287,
  no target FK — the corpus itself is the asset); typed persona-XOR-org recipient;
  items/businesses/WRITINGS persona-only), `EstateSettlement`
  (PENDING/SETTLED/PARKED + `settled_via`), `EstateClaim` (inherited theft grievance,
  claimant-visible only), `EstateConfig` (singleton window).
- **Services**: `open_settlement` (from `_mark_dead`, which now also stamps
  `Kinsperson.is_deceased` + fires `handle_death_for_pacts`); `execute_settlement` (ONE
  idempotent path: debts → bequests → residuary sweep → contract substitution → tenancy/
  employment end → claims → journal reveal + WRITINGS bequest grant, #3287; PARKED =
  zero-mutation rollback); `resolve_intestate_heir`
  (family-org head → public-record kin; hidden kin never auto-inherit);
  `resolve_escheat_org` (nearest `Domain.owner_org` by parent walk).
- **Ownership/theft**: `OwnershipEventType.INHERITED` (+ `PROVENANCE_EVENT_TYPES`);
  `items/services/provenance.py` hot-item reads; `receiving-stolen-goods` consent
  category (default-deny) gating `give()` + estate delivery via `RecipientConsentDenied`
  (category-generic refusal).
- **Integration**: funeral door via `ceremonies.execute_will` delegation; `will_reading`
  REGISTRY action; `estates.auto_settle` hourly cron; API `/api/estates/`
  (wills/bequests/executors CRUD own-scoped 404-not-filtered; settlements
  executor-scoped; claims claimant-scoped); `AgreementsPanel` sheet tab.
- **Source:** `src/world/estates/`
- **Details:** [estates.md](estates.md)

### Dreams (#2290)
The dream realm — a parallel layer on the room graph for sleeping/unconscious characters.
Dream reflections, mental fatigue dream danger, Dream Peril consequence pool (nightmares/
madness/death, narrated to the player via `character.msg`), thread-gated dreamwalking with
escape lever, and the deep dreaming area.
- **Models (#3003):** `DreamwalkPresence` — persisted dreamwalk anchor keyed on the host
  sheet (see ADR-0198), replacing the process-local `ndb.dreamwalk_destination` stash.
- **Services (#3003):** `dreamspace_for(sheet)` (the single "whose dreamspace does this
  character perceive" resolution point — every viewer-facing caller routes through it),
  `co_dreamers_for`, `start_dreamwalk`/`end_dreamwalk`, `has_dream_bond`,
  `dreamwalk_candidates_for`.
- **Surfaces (#3003):** `GET /api/dreams/<character_id>/` (dream-state payload — co-dreamers,
  dreamwalk host/candidates, descend/ascend availability, wake-blocked flag); FE
  `frontend/src/dreams/` (`DreamspacePanel`, takes over the play view's Room tab while
  dreamside).
- **Source:** `src/world/dreams/`
- **Details:** [dreams.md](dreams.md)

### Vitals
Health, wounds, dying and death, whatever dealt the harm. Main entry points: `take_damage`,
`process_damage_consequences` in `src/world/vitals/`. See [vitals.md](vitals.md).

### Relationships
Ties between characters (#3957, ADR-0308): two directed sides, labels with awareness and
history, one pooled depth, a tier claimed per side by capstone journal entry and XP.

- **A tie is between faces (#5403, ADR-5403-D):** `source_persona` is the face the holder
  wore and `target_persona` the face the other person showed; the sheets are kept beside
  them. A second face starts from nothing. A mechanic counts a side only for the faces it
  names, until the holder has discovered that two of the other's faces are one person:
  every one of them asks `world/relationships/faces.py` (`counting_side`, `sides_that_count`,
  `side_holds_for`, `own_side_toward`, `knows_who_wears`, `face_is_known`). Soul Tether sides
  hold whatever either wears. A removed face keeps its ties under its stored name
  (`release_face`).
- **Models:** `RelationshipType` (the catalogue: `family`, `valence` WARM/HOSTILE/NEUTRAL,
  `counterpart` self-FK null = symmetric, `fuels_escalation_spikes`; `CreditedContent` +
  `NaturalKeyMixin`), `RelationshipTier` (ONE ladder for every tie: `tier_number`,
  `depth_threshold`, `combat_bonus`), `CharacterRelationship` (one side: `target` XOR
  `target_companion` (#3575), `scene_depth`, `invested_depth`, `tier`, `affection`,
  `conflict`, `summary`, `is_active`, the soul-tether fields), `RelationshipLabel`
  (side + type + `awareness` + `declared_by_tenure` + `since`/`clandestine_at`/`public_at`/
  `ended_at` + `replaced` self-FK + `note` + `staff_seeded` (#4229); one open label per
  type per side),
  `RelationshipAllocation` (this week's AP, mirrors `TrainingAllocation`),
  `RelationshipDepthTransaction` (the audit behind the two depth columns),
  `RelationshipGrowthConfig` (pk=1: `scene_base_gain`, `depth_per_ap`, `xp_per_tier`,
  `thread_min_tier`), `RelationshipCapstone` (the advance receipt: `journal_entry` O2O,
  `tier_claimed`, `xp_spent`, or `is_ritual_capstone` + `ritual`), `BondCombatConfig`
  (pk=1: `min_tier`, `soul_tether_multiplier`), `GrievanceOption` (#1429,
  `conflict_points`), `RelationshipCondition` + `TemporaryRelationshipCondition` (#1696/
  #1697), `RelationshipBump` (#1699), `AffectionShift` (#1697/#2540)
- **Key Fields:** `LabelAwareness` PRIVATE → CLANDESTINE → PUBLIC (forward only;
  `KNOWN_AWARENESS` = the last two, what the other side may read and all that counts toward
  mutual); `side.depth` = `scene_depth + invested_depth`, `side.pair_depth()` = both sides'
  (the number every threshold and the magic pull term read); `affection`/`conflict` are
  unsigned and moved only by play; `declared_by_tenure` is read by **consent only** (an
  inherited label opens nothing until the successor re-declares)
- **Visibility (`TieAudience`, decided server-side in `reads.tie_audience`):** OWNER sees
  everything incl. Private labels + both gauges; OTHER_SIDE sees Clandestine/Public labels,
  pair depth, both tiers and the breakdown, never the gauges; THIRD_PARTY sees Public labels
  and the summary line and **no number**, and a side with no open Public label is absent from
  lists and **404s** on retrieve (never 403); STAFF sees everything. Companion sides are
  owner/staff-only. ADR-0117 amended, not repealed.
- **Services (`services.py`; `source` and `target` are `Persona`s here and in
  `register_grievance`, the bump, the shift and the condition):** `get_or_create_side(*,
  source, target=None, target_companion=None)`, `declare_label(*, side, type, awareness=PRIVATE, tenure=None,
  staff_seeded=False)`, `bind_staff_seeded_labels(tenure)` (#4229, run at application
  approval: a waiting staff label binds to the tenure that picks the character up,
  ADR-4229), `staff_set_tier(*, side, tier_number)` (staff fiat, no XP or capstone),
  `shift_label(*, label, new_type, note="")` (old row ends, new row records `replaced`),
  `end_label(*, label)`, `advance_awareness(*, label, to)`, `set_summary`,
  `set_allocation(*, side, ap_amount)` (ties and training share ONE weekly budget —
  `ActionPointConfig.get_weekly_regen()` against this amount + the character's other tie
  allocations + their standing `TrainingAllocation` total, `AllocationTooLargeError` past
  it; `standing_weekly_ap(sheet_id, *, exclude_side_id=None)` is that sum,
  `standing_tie_ap(...)` its tie half — which the TRAINING door reads alongside its own
  total, so the rule is enforced from both sides — and
  `skills.services.total_allocated_training_ap(character_id)` its training half),
  `process_weekly_relationship_allocations()` (idempotent per game week, logs a warning on
  a skip the pool cannot pay), `credit_scene_depth(scene)` (called from `Scene.finish_scene`;
  first scene together per week, both must have taken part — it reads every `Interaction`
  in the scene, so a say counts as surely as a pose), `advance_tier(*, side,
  journal_entry)` (cost `tier_claim_cost(new tier)` = `xp_per_tier × new tier`, sent to the web
  as the tie's `next_tier_cost`, #5839), `move_gauges(*, side, amount)`,
  `register_grievance`, `apply_relationship_bump`, `apply_affection_shift`,
  `mirror_npc_regard_event`, `is_mutual(side, type, *, public_only=False)`,
  `mutual_hostile(a_sheet, b_sheet, *, a_face=None, b_face=None)` +
  `mutual_hostile_expression(viewer_sheet, other_ref)`, `known_label_q(...)`,
  `bond_combat_bonus` / `bond_bonus`, `companion_target_error`;
  `bond_depths(helpers, helped, *, fuels_escalation_only=False, helped_face=None)` /
  `bond_depth(helper, helped)`
  = the one bond measure every kind of help reads (#5354, ADR-5347-F: escalation, treatment,
  Rally and its steadying, the kindling anchor read), `tier_reached_at_depth(depth)`;
  `helpers.get_relationship_tier(a, b, *, face_b=None)` = the lower claimed tier of a mutual TEACHING-family
  tie, read only by training's mentor multiplier (kindled resonances read the tier the tie's
  depth reaches, `thread_anchor_evidence` in `world/magic/services/kindling.py`, #5124, #5354)
- **Reads (`reads.py`):** `build_tie_page(sides, *, viewer_sheet, is_staff,
  force_audience=None, include_allocation=True)` is the batched entry point the tie API and
  the sheet cast share (three extra queries regardless of page size — callers MUST pass the
  labels prefetch: on an idmapper-shared side a missing one serves an earlier request's
  cache rather than falling back to a query); plus `tie_audience`,
  `third_party_can_see` / `has_open_public_label`, `visible_labels`, `label_payload`,
  `depth_breakdown`, `tie_stream(side, viewer_sheet, is_staff, *, account)` (the account is
  the viewer's, and the scene half of the stream goes through
  `Scene.objects.viewable_by(account)`), `labels_by_relationship_id(ids, *,
  open_only=False)` (the batched per-request alternative to a labels prefetch, shared by the
  telnet reads and magic's crossing helper), `entry_id_for`
- **Exceptions:** `TieError` base + `LabelAlreadyDeclaredError`, `LabelEndedError`,
  `AwarenessBackwardError`, `SameTypeShiftError`, `TierNotReachedError`,
  `CapstoneEntryInvalidError`, `AllocationTooLargeError`, `NotYourTieError`;
  `RelationshipBumpError` base + `AlreadyAcknowledgedError` (#1699) — each with
  `user_message` for 400 API responses
- **Seeds:** `relationship_scale` cluster (`world/seeds/relationship_scale.py`) — twenty-three
  PLACEHOLDER `RelationshipType` rows in five families (Heart 5, Company 4, Contest 4,
  Blood and oath 6, Teaching 4; Kin is WARM) with the five asymmetric counterpart pairs
  (Beloved↔Admirer, Ward↔Guardian, Liege↔Vassal, Mentor↔Student, Patron↔Protege), the four
  `RelationshipTier` rungs at 25/100/500/2000 (in production the default-rows button makes them
  under PLACEHOLDER names, #5669), the growth-config singleton, and the starter
  `ReactionEmoji` rows (👍 neutral, ❤️ +1, 😠 −1)
- **Player surface:** both surfaces converge on `actions/definitions/relationships.py`
  (`declare_label`, `shift_label`, `end_label`, `advance_label_awareness`,
  `set_tie_allocation`, `advance_relationship_tier`, `set_tie_summary`,
  `relationship_bump`) through `action.run()` (ADR-0001). Web:
  `CharacterRelationshipViewSet` at `/api/relationships/relationships/` — `list` (own sides,
  OWNER shape), `retrieve` (any pk, audience computed; every row also carries `is_own_side`,
  the flag the frontend branches its owner-only doors on; `ap_pool` rides `is_own_side` and
  is null for everyone else, staff included — it reports the week's budget and what is left
  of it after every standing tie AND training commitment), `GET {id}/stream/` (journal
  entries either side wrote about the other, visibility-filtered row by row, merged with the
  scenes both took part in that the viewer may see — `Scene.objects.viewable_by(account)`,
  so a PRIVATE or EPHEMERAL scene reaches only a participant or staff), and POST `declare` / `shift` / `end` / `awareness` / `allocation` /
  `advance` / `summary`; `RelationshipTypeViewSet` (`/api/relationships/types/`) is the
  picker catalogue. Sheet payload carries `ties` (`_build_ties`, one `TieCardEntry` per
  visible side) and `ties_ap_this_week` (owner/staff only); the cast is the Ties section and
  a card opens `/characters/:id/ties/:tieId`. Telnet: `CmdRelationship`
  (`relationship list | show | plus | neg | declare | shift | end | reveal | ap | advance |
  summary`) — the reads are telnet-only, the tie page and stream are web-only. No consent
  gate on any declaration (ADR-0024).
- **Ambient bumps (#1699):** telnet `relationship plus|neg <name>` backfill-anchors to the
  target's most recent unacknowledged visible pose; web valenced `ReactionEmoji` reactions
  bump the pose's author (`InteractionReactionViewSet.create` side-effect, `bump_applied` in
  the response). `UniqueConstraint(relationship, interaction)` is the whole anti-spam cap.
  Both dispatch `RelationshipBumpAction` (key `"relationship_bump"`, `actions/definitions/
  relationships.py`). +1 adds Affection, -1 adds Conflict; the target is never notified.
- **Automatic affection shifts (#1697, boon mode #2540):** `apply_affection_shift(...)` — a
  successful Flirt (+5) / Seduce (+50, PLACEHOLDER) moves the TARGET's side toward the actor
  (`EffectType.SHIFT_AFFECTION`, `ConsequenceEffect.affection_amount`, handler in
  `world/mechanics/effect_handlers.py`); negative amounts from gated offensive actions and
  boon drains add Conflict instead. Two provenance modes, exactly one per row
  (`affection_shift_has_provenance`): effect-keyed rows keep the
  `UniqueConstraint(relationship, scene, effect)` first-per-scene-per-pair rule; boon-keyed
  rows dedup on the Boon O2O so serial granted boons stack. Seeded in
  `world/seeds/social_actions.py`.
- **Affection-tier difficulty ladder (#1697):** `resolved_difficulty_word`
  (`world/scenes/social_difficulty.py`) picks the difficulty word, which
  `points_against_target` reads at the target's level plus the target's resist relative to that
  level (#5405). It reads its bands off the single `RelationshipTier`
  ladder's `depth_threshold` rungs — one tier easier/harder per band the net affection
  crosses, neutral = Normal (fallback constants when unseeded). Also applies
  `ConditionTemplate.exploitable_tiers` — checks rolled at a Smitten bearer resolve 2 tiers
  easier (PLACEHOLDER); Smitten's other teeth (Melee Defense penalty via
  `ConditionCheckModifier`, Force ×2 damage via `ConditionDamageInteraction` riding #2018)
  + the Attractive distinction's allure grant are seed rows in
  `social_actions`/`social_relationships`.
- **Conditions & modifier gating (#1696/#1697):** `RelationshipCondition.gates_modifiers`
  (M2M to `ModifierTarget`) — "Attracted To" gates the Allure modifier, "Fears" gates
  intimidation. `relationship_gated_contributions(*, perceiver, perceived, perceiver_face=None,
  perceived_face=None)` folds the
  perceived's modifier total in once per gating condition; permanent conditions live on the
  `conditions` M2M, temporary ones on `TemporaryRelationshipCondition` with an `expires_at`,
  pruned hourly by the `relationships.temp_condition_cleanup` game_clock task.
- **Admin:** types (family/valence/counterpart), the tier ladder, both singleton configs,
  grievance options, conditions, `CharacterRelationship` with a `RelationshipLabel` inline;
  allocations, depth transactions and capstones registered through `_AuditReadOnlyAdmin`
  (add, change and delete all refused — the rows are the audit behind the side's columns)
- **Integrates with:** consent (`ConsentMode.RIVALS` → `mutual_hostile`), journals
  (`can_retort`/`annotate_can_retort`, and the capstone IS a `JournalEntry`), combat (bond
  bonus off the claimed tier; the surge engine off `fuels_escalation_spikes` + side depth),
  magic (`Thread.target_relationship`, weaving gated on `thread_min_tier`, pull modulation
  off `pair_depth()` and the gauges, kindled thread-anchor strength off the side's own `tier`), scenes
  (`finish_scene` → `credit_scene_depth`; social difficulty), skills (mentor multiplier),
  progression (`RelationshipRequirement` — it counts qualifying SIDES, not labels, so two
  labels on one side count once; XP spend),
  game_clock (the weekly turn), npc_services (the regard mirror)
- **Source:** `src/world/relationships/`; frontend: `frontend/src/relationships/` +
  `frontend/src/components/character/RelationshipsSection.tsx`
- **Details:** `src/world/relationships/CLAUDE.md` · `docs/roadmap/relationships.md` ·
  ADR-0308

---

## Core Infrastructure

### Actions
Self-contained game actions that own prerequisites, execution, and events.

- **Key Classes:** `Action` (base dataclass), `Prerequisite`, `ActionResult`, `ActionAvailability`
- **Registry:** `get_action(key)`, `get_actions_for_target_type(target_type)`, `ACTIONS_BY_KEY`
- **Target Types:** `SELF`, `SINGLE`, `AREA`, `FILTERED_GROUP`
- **Concrete Actions:** `LookAction`, `InventoryAction`, `SayAction`, `PoseAction`, `WhisperAction`, `GetAction`, `DropAction`, `GiveAction`, `TraverseExitAction`, `HomeAction`, `EquipAction`, `UnequipAction`, `PutInAction`, `TakeOutAction`, `UseItemAction`, `ActivatePermitAction`, `GrantItemAction` (JUNIOR-tier GM narrative item grant, #707/#2117), `GMAwardDistinctionAction` (`registry_key="gm_award_distinction"`, JUNIOR-tier GM distinction award/rank-up, telnet `grant_distinction`, wraps `distinctions.grant_distinction`, #2037), `MoveToPositionAction`, `SetTheStageAction`, `PerformRitualAction` (ritual dispatch — SERVICE/FLOW runs immediately; CEREMONY creates `PendingRitualEffect`), `WeaveThreadAction` (CEREMONY finisher — consumes pending Rite of Weaving effect, calls `weave_thread`), `ImbueThreadAction` (CEREMONY finisher — consumes pending Rite of Imbuing effect, calls `spend_resonance_for_imbuing`), `RestAction` (fatigue rest: spend `FatigueConfig.rest_ap_cost` action points to wipe fatigue, no daily limit, #5381; gated by own home + outside combat, #1491/#1524), `DeclareLabelAction` / `ShiftLabelAction` / `EndLabelAction` / `AdvanceLabelAwarenessAction` / `SetTieAllocationAction` / `AdvanceRelationshipTierAction` / `SetTieSummaryAction` (the tie verbs — name what another character is to yours, change or end that label, move its awareness forward, set this week's AP, claim the next tier with a capstone journal entry and XP, write the summary; shared by telnet `CmdRelationship` and web `CharacterRelationshipViewSet`, #3957), `StagePropAction` / `StagePropertyAction` (`registry_key="stage_prop"`/`"stage_property"`, `actions/definitions/gm_props.py`, #2503) — GM improv: materialize a curated `ItemTemplate` as a physical prop in the room, or tag an existing object with a curated `Property`; gated on the GM of the room's active scene or staff; shared by telnet `CmdStage` (`stage prop <template>` / `stage property <property> [=<target>]`, `commands/gm_props.py`)
- **WORLD_INTERACTION backend (#2503):** a fifth `ActionBackend` (alongside CHALLENGE, COMBAT,
  REGISTRY, SCENE_ADAPTIVE) for bare-object affordances synthesized by `get_available_actions`'s
  second source (see the Mechanics section). `ActionRef` carries `application_id` +
  `target_object_id` instead of `challenge_instance_id`; `dispatch_player_action` re-validates
  the pair, mints a `ChallengeInstance` via `instantiate_challenge`, then resolves through the
  unchanged `resolve_challenge()`. Since #4154, in a fight with the declaration window open
  it is instead declared as the round's action (`_declare_world_interaction`: gets or mints
  the challenge instance and records a `RoundChallengeDeclaration`; returns deferred), and
  `reachable_available_actions` drops object actions beyond one step from the object; a
  combat WORLD_INTERACTION or CHALLENGE dispatch outside DECLARING is refused
  (`ROUND_DECLARATION_CLOSED`).
  A web client is sent `target_persona_id` in place of `target_object_id` for a character
  under another face (`named_by_face`), and dispatch resolves it back (#5403).
  `PlayerAction` gains `target_object_id` and `volatile_object_options`. See
  `docs/architecture/action-template-pipeline.md`.
- **Pattern:** `action.run(actor, **kwargs)` → applies enhancements → emits `EventName.ACTION_INTENT` (cancellable, skipped when `actor is None`) → **enforces prerequisites (hard gate)** → charges AP/fatigue → executes → runs post-effects → emits `EventName.ACTION_RESULT` → returns `ActionResult` (#3418, ADR-0243)
- **Prerequisites:** `get_prerequisites()` is load-bearing; `run()` calls `check_availability()` against post-enhancement kwargs. Prerequisites read action-specific kwargs via `context["kwargs"]`. Shipped: `StaffOnlyPrerequisite`, `MinimumGMLevelPrerequisite` (#2117 — staff bypass + `GMProfile.level` >= a configured `GMLevel` tier, generalizing `world.combat.scaling.validate_stakes_requirement`'s pattern; gates `SetTheStageAction`/`PemitAction` at STARTING and `SetSituationAction`/`GrantItemAction` at JUNIOR), `HoldsItemPrerequisite`, `ItemUsablePrerequisite`, `OnUseTargetPrerequisite`.
- **Two built-in gates run BEFORE `get_prerequisites()`** (`Action.check_availability`, `base.py`): the dead gate (#2287 — a dead actor is refused every action key except `DEAD_ALLOWED_ACTION_KEYS`'s spectator/off-ramp whitelist), then the offscreen-act gate (#3412, ADR-0246 — `actions.offscreen_gate.offscreen_act_state(sheet, action_key)`, consulted only when the dead gate didn't already refuse; a character in a degraded lifecycle state — CAPTURED/unconscious/DEAD/RETIRED/UNKNOWN — gets ROUTED or BLOCKED instead of ALLOWED for the narrow `OFFSCREEN_ACT_KEYS` set of "2.5 acts": journal entries, character goals, persona swaps, proclamations; every other key resolves ALLOWED with zero lifecycle read). Neither is opt-in — both apply to every action automatically.
- **Integrates with:** service functions (direct calls), commands (telnet compatibility), flows (the generic `ACTION_INTENT`/`ACTION_RESULT` pair, #3418 — authored triggers filter on `payload.action_key`)
- **Not Yet Built:** `SyntheticAction` model, `CharacterCapabilities` facade, on-demand availability endpoint
- **Telnet convergence convention (ratified #1337):** the three player-action dispatch
  families and the seam each telnet command must converge on with the web — Family 1
  `dispatch_player_action()`, Family 2 consent services, Family 3 a real `Action` on
  `action.run()`. See [unified-player-action.md §10](../architecture/unified-player-action.md#10-telnet-convergence-convention--three-player-action-families-ratified-1337).
- **Source:** `src/actions/`

### Flows
Database-driven game logic engine for complex branching sequences, plus the reactive layer that powers triggers/scars/wards.

- **Models:** `FlowDefinition`, `FlowStepDefinition`, `FlowStack`, `Event`, `TriggerDefinition`, `Trigger`, `TriggerData`
- **Trigger fields:** `obj` (typeclass owner), `source_condition` (optional, null = system-installed; set when a `ConditionInstance` installed the trigger), `source_stage` (optional stage gate), `additional_filter_condition` (JSON DSL), `priority`. **No `scope` field** - self-vs-target-vs-bystander is expressed via filters
- **Key Classes:** `FlowStack` (with depth cap + cancellation), `FlowExecution`, `FlowEvent`, `SceneDataManager`, `TriggerHandler` (per-owner cached_property; pure provider — its sole public method is `triggers_for(event_name) -> list[Trigger]`)
- **Reactive Entry Points:**
  - `emit_event(event_name, payload, location, *, parent_stack=None)` (`flows/emit.py`) — **single unified dispatch path**. Walks `[location, *location.contents]`, calls `triggers_for(event_name)` on each owner, priority-sorts the combined list globally (descending), dispatches synchronously on one `FlowStack`, stops on `CANCEL_EVENT`. Used by service functions, typeclass hooks, and `EMIT_FLOW_EVENT` flow steps alike
  - `EventName` (`flows/constants.py`, a `TextChoices`) — canonical event-name constants for the
    reactive layer; grows as new domains wire in events (see `docs/systems/flows.md`'s Event
    Catalog for the documented MVP subset)
  - `PAYLOAD_FOR_EVENT` (`flows/events/payloads.py`) — event-name → payload dataclass map; PRE payloads are mutable, POST payloads frozen. AE payloads use `targets: list`
  - `evaluate_filter(spec, payload, *, self_ref)` (`flows/filters/evaluator.py`) — JSON filter DSL: `==`, `!=`, `<`, `<=`, `>`, `>=`, `in`, `contains`, `has_property`, `has_capability`, plus `and`/`or`/`not`. Bare `"self"` (and `self.<attr>`) resolves to the trigger's owner
  - **Filter idioms** (see `docs/systems/flows.md` for details): `{"path": "target", "op": "==", "value": "self"}` = self-only (replaces `scope=SELF`); `{"path": "target", "op": "!=", "value": "self"}` = bystander-only; no target filter = room-wide (replaces `scope=ROOM`/`ANY`)
  - `register_pending_prompt`, `resolve_pending_prompt`, `timeout_pending_prompt` (`flows/execution/prompts.py`) — Twisted Deferred-backed player prompts (no DB rows)
  - `classify_source(obj) -> DamageSource` (`world/combat/damage_source.py`) — discriminated union for damage attribution
- **New Flow Action Steps:** `CANCEL_EVENT`, `MODIFY_PAYLOAD`, `PROMPT_PLAYER`, `EMIT_FLOW_EVENT` (routes through `emit_event()`), `EMIT_FLOW_EVENT_FOR_EACH` (in `FlowActionChoices`). `DEAL_DAMAGE` / `REMOVE_CONDITION` steps are deferred — emit a flow event that calls the relevant service function instead.
- **Typeclass Hooks:** `Character.at_attacked`, `Character/Room/Object.at_pre_move`/`at_post_move` — wired in `typeclasses/` to call `emit_event`. The `trigger_handler` cached property is installed via `ObjectParent` mixin. EXAMINE_PRE/EXAMINED are the one exception — they emit from the action layer (`actions.definitions.examine_extras.gather_examine_extras`, the `LookAction` seam; `GlanceAction` emits EXAMINE_PRE alone through `emit_examine_pre`, so a trigger that cancels examination stops a glance too, #5403), not a typeclass hook; see ADR-0213.
- **Object States:** `BaseState`, `CharacterState`, `RoomState`, `ExitState` — ephemeral wrappers with permission methods (`can_move`, `can_traverse`) and appearance rendering
- **Service Functions:** `send_message(recipient, text, caller=None, target=None, mapping=None, echo_of=None)`, `message_location(caller, text, target=None, mapping=None, location_state=None, echo_of=None)`, `send_room_state`, `move_object`, `check_exit_traversal`, `traverse_exit`, `get_formatted_description`, `show_inventory` — accept `BaseState` directly (no `FlowExecution` dependency). `echo_of` is an `InteractionMode` set by a caller that also records the line as an Interaction (#3933, ADR-0306): the frame then carries `{"type": <mode>, "interaction_echo": True}` so telnet prints the text and the web client drops the duplicate note. A place-scoped pose or emit passes `None`, because its Interaction is receiver-scoped to the Place while the room line is not.
- **Where events are emitted:** `world/combat/services/` (damage/attack/incap/death), `world/conditions/services.py` (apply/stage-change/remove), `world/magic/services.py` (technique pre-cast/cast/affected), and the typeclass move/examine hooks
- **Critical Note:** `FlowDefinition`/`FlowStepDefinition`/`TriggerDefinition` are content-exportable via `NaturalKeyMixin` + `CONTENT_MODELS` (#2663), so the lore repo can author the trigger→flow→step wiring that `ConditionTemplate.reactive_triggers` references. The `ensure_*` palette seeds in `world/magic/effect_palette_content.py` remain test/E2E fixtures only; real content ships as lore-repo fixtures. Flow step parameters use name-based lookups (e.g. `threat_pool_name`) rather than raw PKs so they are identity-stable across environments.
- **Authoring API (#3417):** `flows.catalog` (`STEP_ACTION_SPECS`, `event_catalog()`, `service_function_catalog()`, `FILTER_OPS`) is the hand-declared single source of truth for the step-parameter schemas that only exist implicitly in handler bodies; `flows.step_validation.validate_step_tree` (no DRF import) enforces it against an authored step tree. DRF CRUD mounted at `api/flows/` (`catalog/`, `flows/`, `trigger-definitions/`, `triggers/`) via `FlowDefinitionViewSet`/`TriggerDefinitionViewSet`/`TriggerViewSet`/`DslCatalogViewSet`; reads are `IsGMOrStaff`, writes `IsAdminUser` (staff-only v1). `FlowDefinitionWriteSerializer.steps` does a full-tree replace keyed on author-chosen `client_id`/`parent_client_id` (not DB pks); zero-step drafts and exactly-one-root are the only shape rules. `FlowDefinitionDetailSerializer.interactions` (`flows.interactions.flow_interactions`) cross-references what runs a flow, what it emits and who listens, and what it calls. Staff wire `ConditionTemplate.reactive_triggers` via `PATCH api/conditions/templates/{id}/set_reactive_triggers/`. Frontend: `/staff/flows-builder`. Zero new models. Details: [flows.md](flows.md#authoring-api-3417).
- **Source:** `src/flows/`
- **Details:** [flows.md](flows.md)

### Commands
Thin telnet compatibility layer that delegates to Actions.

- **Key Classes:** `ArxCommand` (base with `action` + `resolve_action_args()`), `FrontendMetadataMixin` (for non-action commands)
- **Pattern:** Telnet text → `command.func()` → `resolve_action_args()` → `action.run()`. Web bypasses commands entirely.
- **Frontend Integration:** `ArxCommand.to_payload()` builds descriptors from action metadata. `serialize_cmdset()` aggregates them into the `commands` frame the server pushes on puppet and on every cmdset change. The web client keeps only the frame's `names` (`Session.commandNames`, read by the composer) and ignores the descriptors: it renders no form for a telnet command (ADR-4034, #4034).
- **Non-action commands:** CmdIC, CmdCharacters, CmdAccount, CmdSheet, CmdPage, builder commands
- **Dispatch families (#1337):** `DispatchCommand` (Family 1 → `dispatch_player_action()`),
  consent commands `ConsentRequestCommand`/`CmdAccept`/`CmdDeny` (Family 2 → consent
  services), `CmdWeaveThread` (Family 3 → `WeaveThreadAction.run()`). See
  [unified-player-action.md §10](../architecture/unified-player-action.md#10-telnet-convergence-convention--three-player-action-families-ratified-1337).
- **Magic ceremony/finisher commands (#1342):** `CmdRitual` (supports SERVICE and CEREMONY
  rituals; CEREMONY creates `PendingRitualEffect`), `CmdWeaveThread` (finisher for Rite of
  Weaving; consumes pending effect, calls `weave_thread`), `CmdImbue` (finisher for Rite of
  Imbuing; consumes pending effect, calls `spend_resonance_for_imbuing`).
- **Combat declaration pull (#1455):** A thread pull is a **modifier on `cast`/`clash`**
  or, since #5066, declared on its own (`combat pull <tier>=<thread>[:<resonance>][,...]`).
  `cast … pull=<thread>[:<resonance>][,…] [tier=<1-3>]` (`:<resonance>` names
  the held resonance paying for that thread, #5123; `resonance=` is refused with the
  `burn=<resonance>:<points>` usage, #5347) and
  `clash … pull=…` parsed by the shared `_CombatCommandMixin` pull parser. Both converge on
  `commit_combat_pull` / `request_technique_cast(cast_pull=…)` via
  `world/combat/pull_helpers.py`. Shared helpers: `build_cast_pull_declaration`,
  `resolve_pull_from_kwargs`, `commit_combat_pull`. Preview remains at
  `POST /api/magic/thread-pull-preview/` (read-only, unchanged).
- **Source:** `src/commands/`
- **Details:** [commands.md](commands.md)
### Behaviors
Database-driven behavior attachment for dynamic object customization.

- **Key Classes:** `BehaviorPackageDefinition`, `BehaviorPackageInstance`
- **Pattern:** Attach behaviors to objects without code changes
- **Integrates with:** typeclasses (objects), flows (behavior triggers)
- **Source:** `src/behaviors/`
- **Details:** [behaviors.md](behaviors.md)
### Typeclasses
Core Evennia object definitions (Character, Room, Exit, Account).

- **Key Classes:** `Character`, `Room`, `Exit`, `Account`, `Object`
- **Pattern:** Inherit from Evennia base classes, add Arx-specific behavior
- **Integrates with:** All systems (typeclasses are the foundation)
- **Source:** `src/typeclasses/`
- **Details:** [typeclasses.md](typeclasses.md)
### Evennia Extensions
Extensions to Evennia models for additional data storage.

- **Key Classes:** `PlayerData`, data handlers, integration adapters
- **Media (#2408):** `Media` (renamed from `PlayerMedia`) unifies player-uploaded
  and staff-authored art in one model — role is derived from `player_data`
  (null ⇒ staff-authored), not a stored flag; staff rows additionally carry a
  nullable, unique `slug` for natural-key addressing from the lore-repo content
  pipeline (see ADR-0146). `PageBackground` (`slot: PageBackgroundSlot` — HOMEPAGE /
  ROSTER / CG_STAGE / GAME_CLIENT, unique — → `art: Media | None`, `SET_NULL`) maps
  a named page slot to a background `Media` row; read via `GET /api/backgrounds/`.
- **Bound player media uploads (#3164):** `Media.file_size_bytes` (nullable
  `PositiveBigIntegerField`) records the upload backend's reported size;
  `PlayerData.media_quota_bytes` (`PositiveBigIntegerField`, default
  `settings.DEFAULT_PLAYER_MEDIA_QUOTA_BYTES` via a module-level callable so the
  migration carries no literal) caps a player's total stored bytes across owned
  `Media` rows. `settings.MAX_PLAYER_MEDIA_FILE_BYTES` is a separate per-file cap.
  `CloudinaryGalleryService.upload_image` enforces both before calling Cloudinary
  (per-file cap first, then the quota check against the sum of the account's
  existing `Media.file_size_bytes`, a null row counting as 0);
  `player_data.account.is_staff` bypasses both. A successful upload sets
  `Media.file_size_bytes` from the upload result's reported byte count.
  `world.roster.serializers.media.MediaUploadSerializer` mirrors the per-file
  check (same fixed message) so `POST /api/roster/media/` rejects an oversized
  file before the service call; `MediaViewSet.create` validates through it and
  maps the service's quota `ValidationError` to a 400 with its fixed message.
- **Pattern:** Extend Evennia models without modifying library code
- **Staff reboot (#4001):** `evennia_extensions.reboot.request_reboot(*, requested_by)`
  writes `<GAME_DIR>/server/reboot.requested`, announces, and calls
  `SESSION_HANDLER.portal_shutdown()`; the root watchdog starts the unit again on a
  fresh request (ADR-0318). Telnet face `@reboot` (`commands/account/reboot.py`), web
  face the staff console's "Restart game" control. `@shutdown` stays a real shutdown.
- **`KeepsPrefetchedLists`** (`core.prefetched_lists`, ADR-5771): every `ArxSharedMemoryModel` drops the
  lists a plain `prefetch_related` keeps, and the parent's side of a one-to-one, when a row in
  them is written or deleted. A list that is simply a parent's rows needs nothing declared. Two
  owners that share a row of a many-to-many both show it (`keep_owners_apart`, ADR-5789), and an
  edit from either side drops the lists on both.
- **`PrunedCachedProperty`** (`evennia_extensions.cached_property`) — the sanctioned
  `to_attr` target for `Prefetch(to_attr=...)` onto an identity-mapped
  (`SharedMemoryModel`) model; see `evennia_extensions/CACHED_PROPERTY_STANDARD.md`
  and ADR-0298. `PoppedCachedProperty` is the same for a value that is not a list of rows (an object's
  `conditions` handler). Both are read again after the write that dropped them is rolled back (#5642).
  `fill_cold_lists(owners, name, load)` fills one kept list on many owners in one query.
  `del parent.name` (or `pop_cached_rows(Model, pk, name)`) drops one, and a read in progress
  on another thread then does not put the old rows back (#5370).
- **Integrates with:** accounts, characters, Evennia core, codex (`CodexEntry.art`),
  character_creation (`StartingArea.crest_art`, `Beginnings.art`)
- **Source:** `src/evennia_extensions/`
- **Details:** [evennia_extensions.md](evennia_extensions.md)

### Dev Seed Orchestrator
Production-callable seed layer for populating sane defaults on a fresh dev install.

- **Entry Point:** `world.seeds.database.seed_dev_database(*, verbose=False) -> SeedReport` — calls every registered cluster seeder in sequence; idempotent (create-if-missing semantics throughout, never overwrites).
- **Config prerequisites (#2724, ADR-0171):** `world.seeds.database.load_content_first()` — the pre-cluster half of `seed_dev_database()`, split out so `test_no_content_slop`'s guard can snapshot row counts *between* the content load and the cluster loop — runs `world.seeds.config_prerequisites.CONFIG_PREREQUISITES` (`dict[str, Callable[[], None]]`, shaped like `CLUSTER_SEEDERS`, 12 entries) BEFORE `core_management.content_fixtures.load_world_content()`. Each entry is a row the code names by string literal (e.g. fatigue's `"fatigue_willpower"` CheckType, the shared "Technique Cast" `ActionTemplate` lore `Technique` fixtures FK by natural key) — declaring the dependency here means a lore fixture always wins over the code default (`load_entries` upserts) and the row never lands inside the seeder-guard's measurement window. Registering a helper here does not remove its existing gameplay call site; both stay idempotent. See `docs/systems/magic.md`'s "Content-vs-config boundary" section and `docs/systems/checks.md`'s "Seeded Compositions" section for the two content-model cases this closes.
- **Cluster registry:** `world.seeds.clusters.CLUSTER_SEEDERS` — `dict[str, Callable]` keyed by cluster name, in seed order: `"checks"` (resolution spine, first), `"magic"`, `"items"`, `"combat"`, `"consent"`, `"character_creation"` (CG-world content, last — after `magic`, which provides the starter-Gift/resonance `finalize_character` picks). Add a new cluster by appending an entry here. `seeded_models()` (flat representative-content list for row-count tracking) and `seeded_models_by_cluster()` (per-cluster inventory for the admin hub) are the two read shapes.
- **Surfaces:**
  - `arx seed dev` — CLI entry point (management command `src/core_management/management/commands/seed.py`; `--verbose` flag prints per-cluster row deltas).
  - Django admin **"Load sane defaults"** button (`src/web/admin/seed_views.py`) — superuser-only; runs `seed_dev_database()` and flashes a success/error message; redirects to the Game Setup hub on success.
  - Django admin **"Game Setup"** hub (`src/web/admin/game_setup_views.py`, `_game_setup/` URL, `admin_game_setup` name) — superuser-only landing page ("Welcome to a new Arx-based instance"): the clone→seed→tweak→export flow, a per-cluster content inventory (via `seeded_models_by_cluster()`) with live row counts, and links to the Big Button, Export/Import, and the World authoring apps. Header link visible to superusers next to the Big Button.
- **Cluster masters:** `src/world/seeds/clusters.py` imports the seed cluster masters (`seed_magic_dev`, `seed_items_dev`, etc.) from `world.seeds.game_content` — relocated there from `integration_tests.game_content` by roadmap task 3.2 (#1220). The `integration_tests.game_content.magic` compatibility facade that kept old test imports working is gone (#2973 Task 4) — every caller imports `world.seeds.game_content.magic` directly. The natively-owned clusters (`checks`, `consent`, `character_creation`) live directly under `src/world/seeds/`.
- **Key modules:** `database.py` (orchestrator), `clusters.py` (per-cluster dispatch + inventory helpers), `checks.py` (`seed_check_resolution_tables()` — the checks spine), `consent.py` (`seed_social_consent_categories()`), `character_creation.py` (`seed_character_creation_dev()` — 12 stat Traits + Rosters unconditionally; Species/Gender/HeightBand/Build/forms/distinctions/Realm/StartingArea/Beginnings/TarotCard/Path all content-repo-owned or gated behind `SEED_SAMPLE_CONTENT`, #2698), `types.py` (`SeedReport` dataclass).
- **Tests:** `src/world/seeds/tests/` — idempotency, non-overwrite, and playable-slice regression (including `TestSeededCharacterCreation` — `finalize_character` runs end-to-end on a seeded-only DB).
- **Source:** `src/world/seeds/`
- **Details:** [seed-and-integration-tests.md](../roadmap/seed-and-integration-tests.md) (Phase 3)

### Game Tuning & Game Ops Dashboards (#1220 / #1221)
Admin-hosted, superuser-only HTMX dashboards for difficulty tuning/simulation and live-game analytics.

- **Game Tuning** (`/admin/_tuning/`, `admin_tuning`) — six HTMX-fragment panels: checks
  probability distributions (`web/admin/tuning/checks_analytics.py` —
  `compute_chart_distributions`, `compute_matchup`), consequence-pool inspector
  (`consequence_analytics.py` — `inspect_pool`, `list_pools`), condition danger ranking
  plus a DE column (`condition_analytics.py` — `compute_condition_danger`;
  `condition_power_analytics.py` — `build_condition_power_panel`, #3390), a Monte Carlo
  party-vs-boss simulation form (`SimulationRunForm` in `web/admin/tuning/views.py`, with an
  optional technique and vow for the party, #4930),
  a technique combat-power league table (#3279: `technique_analytics.py` —
  `build_technique_panel`, over
  `world.magic.services.technique_power_eval.evaluate_all_with_reference(EvalContext) ->
  (list[TechniquePowerReport], ReferenceFrame)`; types in
  `world/magic/types/technique_power.py`; `evaluate_technique` also takes a vow term,
  `vow_effects`/`vow_thread_level`, #4930, read by the vow page's Power preview and the kit
  view's Preview column through `web/admin/authoring/power_preview.py`), plus a starting-kit pricer and a per-pool floor
  scan on that same panel (#3716: `build_starting_kit_report` prices one
  character-creation combination as the picks a new character actually gets, at level 1
  and gift thread level 0, not the panel's own level/thread knobs; `build_pool_scan`
  judges every `PathGiftGrant` starter pool against the same combat floor in one cached
  evaluation), and a capability DE-per-point league table
  (#3390: `capability_power_analytics.py` — `build_capability_power_panel`, over
  `world.magic.services.capability_power_eval.evaluate_all_capabilities_with_reference`).
  The evaluator prices every technique payload family in expected damage-equivalent per
  cast (ADR-0223) with per-valuation provenance
  (FORMULA/PARSED/ESTIMATE/UNPRICED_DISPEL/UNPRICEABLE/INERT_PAYLOAD), a baseline vs
  matched-anchor covenant-role band via the shared pure helpers
  `blend_power_contribution`/`specialty_power_contribution`
  (`world/magic/services/power_terms.py`), and mitigation magnitudes parsed from
  MODIFY_PAYLOAD reactive triggers via `protective_magnitude`
  (`world/magic/services/targeting.py`). #3390 (ADR-0239) extracted the row-independent
  DE formula core into `world/magic/services/de_valuation.py` and its shared
  `compute_reference_frame(EvalContext) -> ReferenceFrame` median-baseline-attack
  bootstrap, so the standalone condition (`world/magic/services/condition_power_eval.py`
  — `evaluate_condition`) and capability
  (`world/magic/services/capability_power_eval.py` — `evaluate_capability`) evaluators
  price against the exact same currency — never a second, drifting implementation.
- **Simulator:** `world.combat.simulation.run_party_vs_boss_simulation(SimulationParams) -> SimulationReport`
  drives the real `world.combat.services.resolve_round` pipeline through synthetic,
  locationless encounters inside nested transaction savepoints that are always rolled
  back (isolation contract in the module docstring) — nothing it does is ever persisted,
  and existing `EncounterScalingConfig` tuning is never overwritten.
- **Game Ops** (`/admin/_ops/`, `admin_ops`) - six panels: progression, economy,
  story/GM, and reports-queue analytics (`web/admin/tuning/metrics.py` —
  `progression_series`, `economy_series`, `story_series`, `reports_snapshot`, etc.), a
  refresh-on-demand Technical Health panel (`tech_health.py` - `collect_tech_health`:
  idmapper RAM, process RSS/CPU, open system errors, deploy SHA), and a required-content
  sentinel panel (`required_content.py`, #3444) - `_declarations()` is the single place
  a new content dependency (a code path's hard dependency on a specific authored
  database row) gets registered, and `collect_required_content()` probes the live
  database for each one, since no repo artifact can answer the question (ADR-0238).
  Each row links to the admin changelist where its rows are authored
  (`links.admin_changelist_url`, #3831); a probe can link each row it names through
  `ProbeResult.flagged` (`FlaggedRow`, #4906). The five missing combat content flags
  (`tuning/combat_role_flags.py`, #4906) have their own page, `admin_combat_content`. See
  `docs/adr/0251-content-dependencies-are-a-live-db-registry.md`.
- **Content-repo load:** `web/admin/content_load_views.py` — superuser upsert of the
  maintainers' private content repository (`CONTENT_REPO_PATH` env var) via
  `core_management.content_fixtures.load_world_content`; linked from the Game Setup
  hub. Domains (`DOMAIN_BUILDERS`, `core_management/content_fixtures.py`): `stats`/
  `skills` → `traits.Trait` (#944); `npc_roles` → `npc_services.NPCRole`, `items` →
  `items.ItemTemplate`, `building_kinds` → `buildings.BuildingKind`, `decoration_kinds` →
  `buildings.DecorationKind` (#2266) — every domain upserts by a DB-unique `name`.
  **#2688 adds four prose domains** whose content is authored as per-entry markdown
  instead of fixture JSON, keyed under `content/` because build-domain and
  reference-canon directory names share one namespace in the content repo:
  `content/codex_entries` → `codex.CodexEntry`, `content/beginnings` →
  `character_creation.Beginnings`, `content/starting_areas` →
  `character_creation.StartingArea`, `content/traditions` → `magic.Tradition`.
  `codex.CodexEntry` is the only multi-prose domain: `## Lore` → `lore_content`
  and `## Mechanics` → `mechanics_content`, with **at least one** required rather
  than all (`CodexEntry.clean()` needs only one, and 25 of 28 authored entries have
  no mechanics content). Every single-prose domain keeps the whole-body-to-one-field
  rule unchanged. `export_to_content_repo` writes these four back **as markdown and
  emits no JSON for them** (`MARKDOWN_EXPORT_DOMAINS`), so each model keeps exactly
  one home — and the export is **field-scoped**: only author-owned fields are
  written, so admin-tuned columns (`share_cost`, `learn_*`, `display_order`,
  `is_public`/`is_featured`) are never round-tripped into frontmatter. An optional
  model field must stay optional in its builder, or export can emit a file the
  builder then rejects (regression-tested: `StartingArea.realm` is nullable, and
  `default_starting_room` round-trips because the fallback-room bootstrap needs it).
  `CONTENT_MODELS` (`core_management/content_export.py`) additionally covers
  `character_creation.startingarea`, `evennia_extensions.roomsizetier`, and
  `weather.climate` (#2436/#2448) now that all three carry `NaturalKeyMixin`, plus
  `character_creation.beginnings` and `character_creation.cgexplanation` (Arx
  beginnings content; canonical prose lives in the lore repo's `beginnings/arx.md`),
  and — #2474 — `magic.resonance`/`magic.gift`/`magic.technique`/
  `magic.pathgiftgrant`/`magic.traditiongiftgrant` (the CG starter-catalog models;
  `Technique`'s natural key is `(gift, name)`, `unique_technique_gift_name`, since
  `name` alone collides across gifts). `core_management.content_fixtures.load_entries`
  gained M2M natural-key resolution and stale-field tolerance (an object referencing
  a field the current model no longer has is skipped with a warning, not a crash) to
  carry this content across schema drift. `world.seeds.database.seed_dev_database()`
  now loads content BEFORE any `CLUSTER_SEEDERS` entry runs (previously content load
  had no home in the dev-seed flow at all) and raises `ContentError` if
  `CONTENT_REPO_PATH` is unset/invalid, before writing anything — no silent skip, no
  synthetic in-repo catalog fallback (ADR-0142). See `docs/systems/magic.md`'s "CG
  Starter Gift/Technique Catalog" section for the full seed-ordering/error-handling
  detail; the retired `seed_starter_gift_catalog()` is replaced by
  `MagicContent.create_starter_gift_catalog()` (test-only factory stand-in) for
  suites without a real content-repo checkout.
  #2486 extends that catalog allowlist further: `Technique`'s payload rows
  (`TechniqueDamageProfile`, `TechniqueAppliedCondition`/`RemovedCondition`,
  `TechniqueCapabilityGrant`/`Requirement`, plus the global `TechniqueOutcomeModifier`,
  keyed on `outcome` alone), `magic.restriction`, `magic.portalanchorkind`, and
  `species.speciesgiftgrant` — see `docs/systems/magic.md`'s "Content pipeline"
  section for the full model list and natural keys. M2M resolution happens BEFORE the
  `update_or_create` write, so an unresolvable M2M target defers or skips the whole
  entry rather than leaving a half-loaded row with an empty M2M set.
- **Content credit (#2980, ADR-0196):** every prose-bearing content model (83 of
  them, `world/migrations/0105_credited_content.py`) inherits the abstract
  `CreditedContent` (`world.contributors.models`), four nullable columns
  (`written_by`/`written_on`/`reviewed_by`/`reviewed_on`) pointing at
  `ContentContributor`, a content model in its own right (natural key `name`,
  registered in `CONTENT_MODELS`). The credit columns round-trip on both
  pipeline paths with no extra plumbing: fixture-JSON rows carry them as
  ordinary `fields`, and the four markdown domains carry them as frontmatter
  keys (`_apply_credit_meta` in `content_fixtures.py`), coercing a
  `yaml.safe_load`-parsed date to an ISO string before `write_fixtures`
  serializes it, since `json.dumps` rejects a bare `datetime.date`. The account
  link lives on `evennia_extensions.PlayerData.contributor` (nullable
  OneToOne), not on `ContentContributor`, per ADR-0010. Which text fields
  count as prose at all is an exhaustive, test-guarded classification in
  `core_management/prose_fields.py`, not a name heuristic, which missed nine
  models on a first pass. `tools/prose_report.py` (`just prose-report`) walks a
  content-repo checkout with no Django and no database and reports the
  writer/reviewer backlog per domain.
- **Load conflicts (#3017, ADR-0201):** a credited row (`written_by` set) whose incoming corpus
  value differs from the DB on any field is frozen rather than overwritten -
  `content_fixtures._upsert_fixture_object` skips the write and reports a one-line diagnostic in
  `result.conflicts`; the admin's Load Conflicts pages (`web/admin/content_conflict_views.py`)
  are the only way back, via a typed-natural-key delete-then-reload, one row at a time, never a
  bulk resolve. The same freeze reaches `grid_import`'s credited `TriggerDefinition` refresh
  branch and `world.weather.seed`'s credited `WeatherEmit` upserts. Separately,
  `world.seeds.sample_content.assert_sampling_allowed()` refuses `SEED_SAMPLE_CONTENT` invention
  once any `CONTENT_MODELS` table already has a row within the same `seed_dev_database()` press.
  See `src/core_management/CLAUDE.md`'s "Load conflicts" section and ADR-0201.
- **Row-level export and content session (#3018):** a superuser-only "Export to content repo"
  button on any change form (`web/templates/admin/change_form.html`, gated by
  `web/admin/templatetags/content_export_tags.py`'s `CONTENT_MODELS`/`MARKDOWN_EXPORT_DOMAINS`
  membership check) writes `core_management.content_export.export_single_row()`'s output onto a
  shared branch (`core_management.content_session.SESSION_BRANCH`), one commit per row behind a
  digest-guarded diff confirm, then bundles the accumulated commits into a single pull request
  via the shared `core_management.github_rest` REST client. See the "Row export and content
  session" section in `src/web/admin/CLAUDE.md` and `src/core_management/CLAUDE.md`.
- **Grid content export/import (#2436/#2448):** rooms/areas are no longer deferred —
  `Area`/`RoomProfile` gained permanent identity keys (`slug`/`fixture_key`) and a
  `GridOrigin` export gate (see the Areas section above). `core_management.grid_export.
  export_grid_bundles()` writes one JSON bundle per `origin=AUTHORED` area to
  `<content_root>/fixtures/grid/<area-slug>.json` (area row + fixture-keyed rooms +
  exits + `authored:`-sourced sidecar rows); `core_management.grid_import.
  load_grid_bundles()` is the inverse — four passes (areas topologically by parent
  slug, rooms by `fixture_key`, exits by `(source fixture_key, key)`, sidecars scoped
  per bundle), report-never-delete for any AUTHORED row absent from the bundles. The
  two pipelines don't run independently: a content fixture (e.g. `StartingArea`) can
  reference a room by natural key before the grid bundle that creates it has loaded,
  so `core_management.content_fixtures.load_world_content(content_root) ->
  WorldLoadResult` sequences (1) content fixtures with `load_entries(...,
  defer_unresolved=True)` — an unresolved natural-key FK is queued, not fatal — (2)
  `load_grid_bundles()`, (3) `_retry_deferred()` (#2486): repeated deferral-on passes
  until a pass resolves nothing new (a fixpoint, not a single retry) — needed because
  catalog fixtures can chain ≥2 levels deep against alphabetical load order (e.g.
  grant→technique→gift→resonance, where a one-shot retry only settles the first
  level) — followed by one final deferral-off pass so a genuine gap still lands in
  `skipped`. Both `tools/build_content_fixtures.py --load` and the admin Load view
  call this driver, not a bare `load_entries`. `core_management.content_repo`
  (`resolve_content_root()`/`load_dotenv_content_path()`) is the one canonical
  content-repo path resolver every export/push/load call site uses. See ADR-0140
  (bundle format + rejected alternatives) and `docs/evennia-quirks.md`'s #946 entry
  (why upsert, not `loaddata`).
  Invariant (#2448 review fix): an AUTHORED room's `area` must itself be AUTHORED (never
  NULL or GM/player-owned) — `export_grid_bundles()` only walks rooms reachable through an
  AUTHORED area, so an unhoused AUTHORED room is silently unexportable otherwise;
  `grid_export.find_unhoused_authored_rooms()` is the one query both the exporter (raises)
  and the `--check`/admin-preview surfaces (warn) share. `world.seeds.character_creation.
  ensure_canonical_fallback_room()` houses the canonical fallback starting room in a
  reserved AUTHORED area (`slug="arx"`) for exactly this reason.
- **Strict-mode health gate (#2501):** `tools/build_content_fixtures.py --load --strict`
  exits `7` if any `world_result.skipped` entry isn't covered by
  `<content_root>/fixtures/KNOWN_DRIFT.txt` (one substring pattern per line, `#`-comment
  and blank lines ignored; absent file = no known drift). `core_management.content_health`
  (`group_skips`, `load_known_drift`, `partition_skips`, `render_health_report`) is the
  pure-python layer this rides — import-safe without Django, same convention as
  `content_fixtures.py`. A health report (per-source skip counts, known-drift count, and
  every unexpected skip verbatim) always prints after the load summary, `--strict` or not,
  so a silent-skip regression (the #2501 root cause — 350 rows dropped with no signal) is
  visible even on a plain `--load`. `--strict` requires `--load`. A credited-row load conflict
  (#3017, ADR-0201) never affects the `--strict` exit code - it is a distinct outcome from a
  skip, reported separately.
  `CONTENT_MODELS` (`core_management/content_export.py`) also gained
  `mechanics.application`, `mechanics.prerequisite`, `mechanics.property`, and
  `mechanics.propertycategory` — the loader was already dynamic (any `NaturalKeyMixin`
  model can be fixture-loaded); this only widens the **export** allowlist to cover the
  Capabilities & Challenges catalog.
- **No-cruft corpus renames (#3162):** the upsert discipline above only creates/updates
  by natural key, so renaming a content row in the lore repo and reloading orphans the
  old-named row rather than renaming it. `core_management.content_fixtures.
  apply_content_renames(content_root)` reads `<content_root>/fixtures/RENAMES.json`
  (shape `{"<app_label.model>": {"Old Name": "New Name", ...}}`, absent file → `[]`)
  and `load_world_content` applies it FIRST, before the content fixtures load. Each
  directive renames a row whose single-field `"name"` natural key matches `Old` to
  `New`, unless a row already named `New` exists (idempotent) or no row named `Old`
  exists (nothing to do); a directive naming a composite-natural-key model raises
  `ContentError` rather than silently skipping. `WorldLoadResult.renames_applied`
  carries every rename actually applied this run; both `tools/build_content_fixtures.py
  --load` and the admin Load view print/flash it.
- **Row-level export filters (#2724, ADR-0171):** `CONTENT_MODELS` is a model-level
  allowlist — some registered models mix staff/lore-authored rows with per-player rows a
  service function synthesizes (a personal anima `magic.Ritual`, the per-character
  `checks.CheckType` `ensure_character_magic_check_type` creates). De-registering the
  model would also stop exporting the staff-authored rows, so
  `core_management.content_export.EXPORT_FILTERS` (`dict[str, dict[str, object]]`)
  applies a row-level predicate on top of the allowlist, via
  `queryset.filter(**kwargs)`: `magic.ritual` → `author_account__isnull=True`,
  `checks.checktype` → `owner_sheet__isnull=True`, `checks.checktypetrait` →
  `check_type__owner_sheet__isnull=True`, `evennia_extensions.media` →
  `slug__isnull=False` (pre-existing behavior). Plain filter-kwargs rather than
  `django.db.models.Q`, deliberately — `content_export.py` promises to import cleanly
  without Django configured, and every predicate here is a single AND-only lookup. See
  `docs/systems/checks.md`'s "Seeded Compositions" section and `docs/systems/magic.md`'s
  "Content pipeline" section for the two cases, and ADR-0171 for why this is a real owner
  column rather than a name-pattern exclusion.
- **Authoring Workbench (#3019):** a superuser-only dashboard (`_authoring/`,
  `admin_authoring`) surfacing a worst-first prose backlog queue across every
  `core.app_domains.credited_content_models()` model, a row editor with a
  guided first-run contributor setup gate, a related-entries/prose-
  mentions pane, and reference search over the database plus opt-in staff-
  docs/Arx I file corpora. #3828 made it a writing pass: the queue opens on
  To write (`DEFAULT_BACKLOG_STATUS`) with a headline count of the filtered
  list, To review means written-and-not-reviewed, filters survive a credit
  (the form re-submits itself) and a reload (`HX-Replace-Url`), the editor
  sits above the queue with prose first and a position-based Next control
  (`_queue_nav`, `?queue=&pos=`). #3890 made the editor's own heading the
  row's name, editable, for any credited model whose identity is a `name`
  column (`identity_field_for`); Save and Save and credit apply a rename
  through the model's own `full_clean()`, refusing an em or en dash outright
  before validation runs, and a successful rename refreshes the queue the
  same way a credit or review stamp does. #4557: the Placeholder and All
  statuses also list rows of uncredited first-party tables whose prose still
  holds the PLACEHOLDER mark (`backlog.uncredited_placeholder_rows`, one
  database-filtered query per table), after the credited rows, linked to
  their admin forms; no marker field, the text is the signal. The queue also marks
  unwritten rows: `authoring_placeholder_marks` (POST, `admin_authoring_placeholder_marks`)
  puts PLACEHOLDER in front of a row's `name` or takes it off, through `plan_marks` and
  `apply_marks` in `web/admin/authoring/placeholder_marks.py`, and leaves out rows found by
  name ([content-authoring.md](content-authoring.md)). See the
  "Authoring Workbench" section in `src/web/admin/CLAUDE.md`.
- **Credit on the stock admin is automatic (#5596):** no stock admin form, inline
  row or list page holds the four credit fields. `web/admin/automatic_credit.py`'s
  `AutomaticCreditMixin`, applied by `ArxAdminSite.register`, credits a new row and
  the first change to an uncredited row to the operator on save, and a row's
  History page shows the credit and links to a "Change credit" page
  (`admin:arxii_<model>_credit`). The `web_admin.E001` system check
  (`web/admin/checks.py`'s `check_credit_fields_off_admin`) fails an admin or
  inline that names a credit field (ADR-5596). Each History entry also lists what
  its save changed, before and after (#5599): `web/admin/change_values.py`'s
  `RecordsChangedValuesMixin` stores the values in Django's own change record
  (ADR-5599) and `templatetags/history_tags.py`'s `before_and_after` reads them
  back. The change form keeps its "Open in
  Authoring Workbench" deep link (`web/admin/templatetags/authoring_tags.py`,
  built from the shared `web/admin/authoring/links.py`'s `workbench_editor_url`).
- **Operator guide:** `docs/systems/content-authoring.md` - the end-to-end staff
  walkthrough (load, find gaps, edit/credit, row export, session PR, conflict
  resolution) across #3017-#3020.
- **Permissions:** every view superuser-only (`web.admin.tuning.views.superuser_required`,
  mirroring `game_setup_views.py`'s gate).
- **Folded forms (#5622):** the eleven most used change forms fold rarely used boxes
  into a closed block "Rarely changed", fold rarely used table columns behind a button,
  and draw an empty table closed (`world/admin_utils.py`: `FoldedFieldsMixin`,
  `FoldedColumnsMixin`, `ClosedWhileEmptyMixin`). A modifier target's form shows the
  boxes its category uses (`world.mechanics.constants.MODIFIER_TARGET_LINK_CATEGORIES`).
  See "Rarely used boxes are folded away" in `src/web/admin/REFERENCE.md`.
- **Page list (#5600):** the admin's front page and sidebar list the pages in use:
  pinned (`AdminPinnedModel`) or saved on by the signed-in account in the last 90 days
  (`web/admin/pages_in_use.py`, read from Django's `LogEntry`). `ArxAdminSite.get_app_list`
  marks each page; "All pages" (`?all=1`) and the search boxes reach the rest. The front
  page's search box is first on the page and lists its matches right under it, above
  every group (#5623). See "The page list shows the pages in use" in
  `src/web/admin/REFERENCE.md`.
- **Scaling settings panel (#5093):** `_tuning/scaling/` (`admin_tuning_scaling`), `web/admin/tuning/scaling_settings.py` `build_scaling_settings_panel()` returns frozen dataclasses (strength table at the path-change levels, worked example, settings, development cost, pools and caps, buff sizes); read-only, one load per table.
- **Source:** `src/web/admin/tuning/`, `src/web/admin/content_load_views.py`,
  `src/core_management/grid_export.py`, `src/core_management/grid_import.py`,
  `src/core_management/content_repo.py`, `src/world/combat/simulation.py`.
- **Details:** [tuning.md](tuning.md)

---

### Refusals a player reads

The web client prints the server's refusal as it is, so every refusal is a sentence in plain
words. `web.api.exceptions.plain_errors` says the REST framework's own sentences ("This field
is required.", 'Invalid pk "5" - object does not exist.') again with the name of the thing
("Title is missing."). The exception handler applies it; a view that answers
`serializer.errors` by hand calls it itself. The client (`frontend/src/lib/errors.ts`) puts no
field name in front, and reads the sentences of a nested body such as `draft_data`.

## Player Submissions & Staff Inbox

Player-to-staff contact surfaces plus the unified staff triage inbox.

- **Models** (`world.player_submissions.models`): `PlayerFeedback`, `BugReport` (optional
  GitHub-issue mirror via `github_issues.py`), `PlayerReport` (conduct), `SystemErrorReport`
  (auto-captured runtime errors, #1164 — deduplicated by `signature`, occurrence-counted),
  `Petition` (#2288 — emergency-only structured staff contact: `PetitionCategory`
  UNFAIR_DEATH / SCENE_CONDUCT_EMERGENCY / STUCK_UNPLAYABLE / OTHER_EMERGENCY, per-category
  required refs, one OPEN petition per account via partial unique constraint),
  `SubmitterStanding` (#2288 — per-account track record: `actioned_count` /
  `dismissed_count` / `ignored_count` + `is_ignored` perma-ignore bit).
- **Services** (`world.player_submissions.services`): `run_safely` / `report_error`
  (the #1164 error-capture boundary — never silent-suppress), `submit_petition`
  (one-open gate + category-ref validation), `resolve_petition` / `record_resolution`
  (stamps `SubmitterStanding`; `PlayerFeedbackViewSet.perform_update` stamps the same
  counters on feedback resolution), `set_ignored`, `kudos_total_for` /
  `sender_context` (kudos + standing columns for triage).
- **Endpoints:** `/api/player-submissions/` — `feedback/`, `bug-reports/`,
  `player-reports/` (creating one names the reported face by `reported_persona_name` or by
  `reported_persona`, the id a look window's Report link carries, #5403), `system-errors/`,
  `petitions/` (create/list/retrieve scoped
  self-or-staff; staff `resolve` action validates REVIEWED/DISMISSED; staff
  `ignore-sender` action flips the silent perma-ignore bit; `sender_context`
  serializes staff-only so the ignore bit never leaks to the sender).
- **Web:** player `/petition` page (`PetitionPage` — category picker with
  per-category refs, one-open notice, own-petition history; linked from the
  Profile menu beside feedback/bug-report); staff `StaffPetitionDetailPage`
  (`/staff/petitions/:id` — resolve with notes, sender track record,
  perma-ignore toggle); `StaffInboxPage` gains the Petitions category, sender
  kudos/standing chips, a sender-kudos sort, and the show-ignored reveal.
  Telnet: `petition` is a pointer + own-status check only
  (`commands/account/staff_contact.py`), never a filing surface.
- **Staff inbox** (`world.staff_inbox`): `get_staff_inbox(categories, include_ignored)`
  aggregates open items from every source into `InboxItem` rows (petition items carry
  `sender_context`; petitions from `is_ignored` senders are silently excluded unless
  `include_ignored=True`), `get_account_submission_history` for per-account drill-down.
  Endpoint `/api/staff-inbox/` (`IsAdminUser`).
- **Source:** `src/world/player_submissions/`, `src/world/staff_inbox/`

---

## Downtime Announcements (#3194)

Players get warned before the game goes down — staff-declared maintenance
windows plus the host's automatic security reboot, derived live from systemd's
scheduled-shutdown file rather than typed twice.

- **Models** (`world.downtime.models`): `DowntimeWindow` (`starts_at`,
  `expected_duration_minutes`, player-facing `message`, `canceled_at`;
  authored in the admin, the `RegistrationConfig` staff-surface pattern).
- **Services** (`world.downtime.services`): `get_next_downtime()` — merges the
  next un-canceled window with the scheduled reboot parsed from
  `settings.SCHEDULED_SHUTDOWN_FILE` (`/run/systemd/shutdown/scheduled`);
  returns the frozen `PlannedDowntime` dataclass or None.
- **Endpoints:** `/api/downtime/next/` (public GET, polled by the banner).
- **Web:** `DowntimeBanner` in `Layout` — 5-minute poll, renders within 24h of
  the window, flips to in-progress copy once it starts.
- **Source:** `src/world/downtime/`
- **Details:** [downtime.md](downtime.md)

## Registration (#3054)

Invitation-gated account registration — closed by default; staff issue per-email
single-use invites or flip a DB-singleton toggle to open registration for early
access, no deploy required.

- **Models** (`world.registration.models`): `RegistrationConfig` (singleton pk=1,
  `registration_open` bool, mirrors `world.scenes.SceneRoundDefaultsConfig`),
  `AccountInvite` (`email`, unique `token` via `secrets.token_urlsafe(32)`,
  `invited_by` PROTECT, `expires_at`, `redeemed_at`/`redeemed_by`, `revoked_at`,
  `note`; derived `status` property — `InviteStatus` PENDING/REDEEMED/REVOKED/
  EXPIRED, never stored), `AccountMailFailure` (#3193 — ledger of failed
  account-mail sends, written by the adapter's `send_mail` catch, read-only
  admin).
- **Services** (`world.registration.services`): `issue_invite` (active-invite
  dedup), `revoke_invite`, `signup_allowed` (the neutral bool predicate — never
  distinguishes *why* signup is refused), `redeem_invite` (stamps redemption from
  the adapter's `save_user`), `record_mail_failure`, `build_verification_link`
  (#3193 — on-demand allauth HMAC key for an unverified address; raises
  `AlreadyVerifiedError` when there is nothing to verify).
- **Adapter seam:** `evennia_extensions.adapters.ArxAccountAdapter
  .is_open_for_signup` overrides the previously-unused allauth hook, re-parsing
  the already-cached `request.body` JSON to read `email`/`invite_token` (the
  headless `SignupView.post` calls this hook before the validated `SignupInput`
  exists). Proven at the real endpoint by journey tests, not just unit tests.
- **Endpoints:** `/api/registration/status/` (public GET, `{"open": bool}`, no
  invite enumeration); `/api/staff/invites/` (staff `IsAdminUser` — issue/list/
  retrieve + `revoke` action); `/api/staff/verification-link/` (#3193 — staff
  POST `{email}` → verification URL for an unverified account, audit-logged).
- **Mail resilience (#3193):** `ArxAccountAdapter.send_mail` catches every
  provider failure — a mail outage must not 500 signup or login; failures land
  in `AccountMailFailure` and the client tolerates non-JSON error bodies.
- **Web:** `RegisterPage` (invite field auto-filled from `?invite=`, invite-only
  notice when closed with no token); `StaffInvitesPage` (`/staff/invites`, linked
  from the Staff Hub) — issue/list/filter/revoke/copy-link + Copy Verification
  Link (#3193).
- **Settings:** `NEW_ACCOUNT_REGISTRATION_ENABLED = False` closes telnet `create`;
  connect-screen copy points telnet users at the website.
- **Adjacent (already built, verified via anti-reinvention pass):** the staff
  manual-verify fallback for a Resend misdelivery already exists —
  `EmailAddressAdmin.mark_as_verified`/`mark_as_unverified` in
  `evennia_extensions/admin.py`.
- **Source:** `src/world/registration/`, `src/evennia_extensions/adapters.py`
- **Account settings (#3591):** `/profile/account` lets a signed-in player change
  email and password and manage two-factor authentication (2FA), all through
  `allauth.headless` endpoints (no home-grown credential views). The one
  first-party field is `PlayerData.block_telnet_login_with_2fa` (opt-in on top of
  opt-in 2FA, read by `Account.authenticate`, written by
  `GET`/`PATCH /api/account/security-settings/`); TOTP secrets and recovery-code
  seeds are encrypted at rest by `MFA_ADAPTER = evennia_extensions.mfa_adapter
  .ArxMFAAdapter` under `MFA_SECRETS_KEY`, checked at startup and by the
  `mfa-secrets-key` required-content probe. See ADR-0266 (telnet block is a
  second opt-in) and ADR-0267 (dedicated encryption key), and registration.md's
  "Account settings" section for endpoints and runbooks.
- **Bans and boot (#5679):** `evennia_extensions/ban_list.py:is_banned` is the one
  check at web sign-in, on signed-in web requests, on the game websocket and on telnet;
  `ServerSessionHandler.end_session` ends a session so that the web client stays out.
- **Checks on what a client sends (#5699):** `evennia_extensions/nicks.py` (nick limits and
  matching), `server/conf/screen_size.py` (screen size range), and the saved sign-in check in
  `server/portal/secure_websocket.py`.
- **Details:** [registration.md](registration.md)

---

## Frontend

### Character Creation UI
React components for the multi-stage character creation flow.

- **Key Components:** `CharacterCreationPage`, stage components (`OriginStage`, `MagicStage`, etc.)
- **Hooks:** `useDraft()`, `useAffinities()`, `useResonances()`, `useGifts()`
- **Source:** `frontend/src/character-creation/`

### Game Client
WebSocket-based game interface for MUD interaction.

- **Key Components:** `GamePage`, `CommandInput`, `OutputDisplay`
- **Hooks:** `useWebSocket()`, `useGameState()`
- **Wire vocabulary (#3933, ADR-0306):** `src/core/wire_options.py` is the home of the
  `text`-frame option keys and type values every layer shares: `TextFrameOption`
  (`console`, `interaction_echo`, `on_entry`), `TextFrameType` (`lifecycle`, `arrive`,
  `look`, `error`, `move` for the logout line #4336, `ooc` for `ooc <message>` #4337) and
  `LifecycleEvent` (`become`, `switch`, `puppet`). It lives in
  `core` because none of it is protocol-specific and `flows` sits below `web`;
  `src/web/webclient/message_types.py` re-exports the names through `__all__` and keeps
  the websocket frame names themselves. `WebsocketMessageType` gained `PUPPET` (the web
  client's puppet handshake, replacing the `@ic` line it used to send on every socket
  open), `CHARACTER_DIED`, `ESTATE_SETTLEMENT_OPENED` and `OOB`.
  `src/web/tests/test_message_type_parity.py` fails when a server type has no case in
  `frontend/src/hooks/types.ts`.
- **A game Server stopped and started alone:** the Portal keeps the web sockets, but no
  character is in the world on them. After a cold start `portal_sessions_sync`
  (`server/conf/sessionhandler.py`) closes each signed-in web socket that holds no
  character, with no reason, so the client connects again and takes its character up.
- **Source:** `frontend/src/game/`

### Roster UI
Character browsing and management interface.

- **Key Components:** `RosterListPage`, `CharacterSheetPage`
- **Source:** `frontend/src/roster/`

---

## Quick Reference: "Can This Character Do X?"

These are the existing patterns for querying character capabilities across all systems.

| Question | System | How to Check |
|----------|--------|-------------|
| What is a capability's value? | conditions | `get_capability_value(target, capability_type)` (0 = effectively blocked) |
| All capability values for a character? | conditions | `get_all_capability_values(target)` → `dict[str, int]` |
| What check modifier from conditions? | conditions | `get_check_modifier(target, check_type).total_modifier` |
| What resistance to damage type? | conditions | `get_resistance_modifier(target, damage_type)` |
| Does character have a condition? | conditions | `has_condition(target, condition_template)` |
| Can character afford AP cost? | action_points | `pool.can_afford(amount)` (atomic: `pool.spend(amount)`) |
| Can character afford XP cost? | progression | `xp_data.can_spend(amount)` |
| Does character meet unlock reqs? | progression | `check_requirements_for_unlock(character, unlock)` → `tuple[bool, list[str]]` |
| What trait/stat value? | traits | `character.traits.get_trait_value(name)` (with modifiers) |
| What is character's check rank? | checks | `perform_check(character, check_type, difficulty)` → `CheckResult` |
| What distinctions does char have? | distinctions | `CharacterDistinction.objects.filter(character=char)` |
| What techniques does char know? | magic | `char.sheet_data.character_techniques.select_related("technique")` |
| What gifts does char have? | magic | `char.sheet_data.character_gifts.select_related("gift")` |
| What's char's anima pool? | magic | `character.anima.current`, `.maximum` |
| Is char in an organization? | societies | `OrganizationMembership.objects.filter(guise=guise, organization=org)` |
| What's char's reputation tier? | societies | `SocietyReputation.objects.get(guise=guise, society=society).get_tier()` |
| What tie counts toward this person? | relationships | `world.relationships.faces.counting_side(sheet_a, sheet_b)` |
| Does relationship have condition? | relationships | `.filter(conditions__name="Trusts").exists()` |
| What modifier from distinctions? | mechanics | `get_modifier_total(sheet, modifier_target)` |
| Full modifier breakdown? | mechanics | `get_modifier_breakdown(sheet, modifier_target)` |
| Is content visible to player? | consent | `content.is_visible_to(tenure)` |
| Resolve a challenge | mechanics | `resolve_challenge(character, instance, approach, source)` |

**Established prerequisite pattern:** `AbstractClassLevelRequirement.is_met_by_character(character) -> tuple[bool, str]` in progression — extend this for new prerequisite types.

**Complete gate example:** `CodexTeachingOffer.can_accept()` in `src/world/codex/models.py` — checks identity, knowledge state, prerequisites, and AP cost in sequence.

## Quick Reference: Common Tasks

| Task | System | Entry Point |
|------|--------|-------------|
| Check character's trait value | traits | `character.traits.get_trait_value(trait_name)` |
| Get character's dominant affinity | magic | `character.aura.dominant_affinity` |
| Check if character has a gift | magic | `CharacterGift.objects.filter(character=char, gift__name=name).exists()` |
| Get character's skills | skills | `CharacterTraitValue.objects.filter(character=sheet, trait__trait_type=TraitType.SKILL)` |
| Get character's distinctions | distinctions | `CharacterDistinction.objects.filter(character=char)` |
| Check mutual exclusion | distinctions | `distinction.get_mutually_exclusive()` |
| Apply a condition | conditions | `apply_condition(target, condition_template, severity=2)` |
| Process round damage | conditions | `process_round_start(target)`, `process_round_end(target)` |
| Get character's goal points | goals | `CharacterGoal.objects.filter(character=char)` |
| Get goal bonus for domain | goals | `get_goal_bonus(character_sheet, "Standing")` |
| Spend action points | action_points | `ActionPointPool.get_or_create_for_character(char).spend(cost)` |
| Check character knowledge | codex | `CharacterCodexKnowledge.objects.filter(character=char, entry__name=name).exists()` |
| Get organization membership | societies | `OrganizationMembership.objects.filter(guise=guise)` |
| Get reputation tier | societies | `SocietyReputation.objects.get(guise=guise, society=society).get_tier()` |
| Get species stat bonuses | species | `species.get_stat_bonuses_dict()` |
| Get character's unlocks | progression | `CharacterUnlock.objects.filter(character=char)` |
| Get available unlocks | progression | `get_available_unlocks_for_character(character)` |
| Sum modifiers for target | mechanics | `get_modifier_total(sheet, modifier_target)` |
| Full modifier breakdown | mechanics | `get_modifier_breakdown(sheet, modifier_target)` |
| Get area ancestry | areas | `get_ancestry(area)` |
| Get rooms in area | areas | `get_rooms_in_area(area)` |
| Spawn instanced room | instances | `spawn_instanced_room(name, desc, owner, return_loc)` |
| Complete instanced room | instances | `complete_instanced_room(room)` |
| Resolve challenge action | mechanics | `resolve_challenge(character, instance, approach, source)` |
| Standalone roll + consequences | checks | `select_consequence(char, check_type, diff, pool)` + `apply_resolution(pending, ctx)` |
| Get runtime properties on object | mechanics | `ObjectProperty.objects.filter(object=obj)` |

---

## Adding New Systems

When adding a new system, create a doc at `docs/systems/<system>.md` following the template in [magic.md](magic.md), then add an entry to this index.
