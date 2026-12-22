"""Situation + perk vocabulary for per-vow situational perks (#2536).

Code-defined labels with precise, testable semantics (ruling 5): adding a
situation later is a one-line enum value + a registered evaluator
(``perks.evaluators``, Task 2); attaching situations to perks, tuning
magnitudes, and authoring perk rows are data edits forever after.
"""

from __future__ import annotations

from dataclasses import dataclass

from django.db import models

from world.magic.constants import TechniqueFunction


class Situation(models.TextChoices):
    """Code-defined situation library for per-vow situational perks (#2536).

    Slice 1 shipped 9 values; ``CHAMPION_DUEL`` is slice 3's Battle-wiring
    addition (#2536 Task 3); ``COMBAT_OPENED_FROM_PARLEY`` and
    ``AMBUSH_UNDERWAY`` are slice 3's origin-marker addition (#2536 Task 4);
    ``ALLY_INTERCEPTED_FOR_ME`` is slice 3's declared-guard addition (#2536
    Task 5); ``ATTACKER_AFFINITY`` (renamed from its original Abyssal-only
    v1 spelling, #2623) is slice 3's defense-side seam addition (#2536 Task
    6); ``ON_CHOSEN_GROUND`` is #2646's whole-encounter chosen-ground
    addition; ``ENEMY_WINDUP_UNDERWAY`` and ``ENEMY_WINDUP_CALLED_OUT`` are the
    telegraphed-enemy-wind-up addition (#2637); ``ALLY_SENT_FLYING`` is the
    sent-flying consequence addition (#2638) — the enum ships no other
    inert entries; every value here has a
    registered evaluator with signature ``(ctx: SituationContext, params:
    SituationParams) -> bool`` (params parameterization landed #2623 Task 3 —
    see ``SITUATION_PARAM_SPECS`` below for which situations read which
    columns).
    ``SituationContext`` (``perks.context``) carries four required fields plus
    slice-3 scoping/defense fields: ``holder`` (the perk-owning vow-holder),
    ``subject`` (the acting character whose cast/check is resolving — equals
    ``holder`` for SELF perks), ``target`` (the action's target sheet,
    ``None`` when the action has none), ``resolution`` (the live
    resolution context — ``CombatRoundContext`` in combat, the check's
    context otherwise, ``None`` when absent), and ``attacker`` (the attacking
    entity on a defense-side resolution, ``None`` on every offense-side one —
    see ``ATTACKER_AFFINITY`` below). An evaluator whose required field is
    missing/``None`` returns False (a combat-positioning situation simply
    never holds outside combat; a DB-state situation like
    ``TARGET_DISTRACTED`` evaluates anywhere).

    - ``AT_RANGE`` — the SUBJECT's engagement distance profile this round is
      ranged (has at least one actively-engaged enemy, none of them sharing
      the subject's ``Position``). ``resolution`` is always the subject's
      round context (see ``SituationContext`` docstring) — corrected from an
      earlier "holder's" wording, since the same ``resolution`` object is
      reused across every candidate holder for one subject resolution. Reads
      ``resolution``; False outside combat or when unpositioned.
    - ``IN_MELEE`` — the SUBJECT's engagement distance profile this round is
      melee (at least one actively-engaged enemy shares the subject's
      ``Position``). Reads ``resolution``; False outside combat or when
      unpositioned.
    - ``SURROUNDED`` — the subject is engaged by at least a module-constant
      threshold of active ``EngagementLock`` rows this round (adjacency
      approximated via lock count, not the position graph — see
      ``perks.evaluators`` for why). Reads ``subject`` + ``resolution``;
      False outside combat.
    - ``TARGET_DISTRACTED`` — the target carries an applied condition whose
      template links a ``distraction``/``charm`` ``TechniqueFunction`` tag
      (or, absent technique->condition provenance, a name/category match —
      Task 2 verifies and documents which). Reads ``target``, or in combat
      the subject's declared NPC opponent (#5020); DB-state, evaluates
      anywhere (False when there is neither).
    - ``TARGET_SWAYED_BY_ALLY`` — the same distraction/charm condition as
      above, but applied by the holder or one of the holder's covenant-mates
      (the vow-holder's own self-created situation — worked-example
      calibration, spec §"Worked examples"). Reads ``holder`` + ``target``
      (or the declared NPC opponent, as above); DB-state, evaluates anywhere.
    - ``TARGET_FOCUSED_ELSEWHERE`` — the target is busy with someone other
      than the subject this round. For a declared NPC opponent (#5020): its
      attack this round has targets and the subject is not among them, or,
      with no attack, it is winding up on another participant. For an ally
      target: the ally's declared action targets someone else. Reads
      ``subject`` + ``target`` + ``resolution``; False outside combat.
    - ``ALLY_LOW_HEALTH`` — at least one of the holder's co-present
      covenant-mates (mate's own engagement irrelevant, Tehom's 2026-07-20
      reversal) is below a module-constant health fraction (the "Last
      Bulwark" rung-1 calibration from the worked examples). Reads
      ``holder`` + ``resolution`` (group roster); False outside a resolvable
      group context.
    - ``DURING_NEGOTIATION`` — the subject's active scene is a social/parley
      context, not tactical combat. Reads ``subject``; DB-state, evaluates
      anywhere.
    - ``TARGET_FAVORABLY_DISPOSED`` — the target's disposition/regard toward
      the holder is favorable, set by a landed charm/flirt/social success
      (distinct from ``TARGET_SWAYED_BY_ALLY``, which reads applied
      conditions rather than disposition state). Reads ``holder`` +
      ``target``; DB-state, evaluates anywhere.
    - ``CHAMPION_DUEL`` — the SUBJECT is a participant in a Champion-duel
      combat encounter (#2536 slice 3 Battle wiring). The flag is stamped
      exclusively by ``world.battles.services.open_champion_duel`` on the
      ``CombatEncounter`` it creates — every other DUEL creation path,
      including the siege-engine skirmish opened by
      ``open_siege_engine_encounter`` (same ``create_lethal_duel`` helper,
      no Champion-role requirement), leaves ``is_champion_duel`` False.
      Combat checks/casts already thread ``resolution`` (a
      ``CombatRoundContext``) into every ``SituationContext``, so no new
      threading was needed for this situation. Reads ``resolution``; False
      outside combat.
    - ``COMBAT_OPENED_FROM_PARLEY`` — the SUBJECT's combat encounter was
      CREATED (never fed) by ``world.combat.cast_seed.
      seed_or_feed_encounter_from_cast`` while its seeding Scene was an
      active, non-Battle-backed Scene — "this fight started as a
      conversation that turned hostile" (#2536 slice 3, Task 4). v1
      approximation (PR-body judgment call): holds for the encounter's
      ENTIRE lifetime once stamped, not just its opening moment. Reads
      ``resolution``; False outside combat.
    - ``AMBUSH_UNDERWAY`` — v1 semantics (documented approximation): holds
      only during ROUND 1 of an encounter that opened as a surprise —
      either ``opened_from_parley=True`` OR a round-1 ``from_entrance=True``
      ``CombatRoundAction`` exists (a dramatic technique-entrance opener,
      #2183) — and is False from round 2 on. Reads ``resolution``; False
      outside combat.
    - ``ALLY_INTERCEPTED_FOR_ME`` — a covenant-mate of the HOLDER, co-present
      in the SUBJECT's encounter, has an armed (``is_ready=True``) INTERPOSE
      declaration THIS round whose ``focused_ally_target`` is the SUBJECT's
      participant or ``None`` (guard-anyone) (#2536 slice 3, Task 5).
      Ratified v1 judgment call: DECLARED-guard semantics — declared cover
      counts as soon as it is armed; the situation does not wait for the
      interpose to actually intercept damage. Reads ``holder`` + ``resolution``;
      False outside combat.
    - ``ATTACKER_AFFINITY`` — the attacking entity on a DEFENSE resolution is
      typed to an authored affinity axis (#2536 slice 3 Task 6; renamed +
      parameterized #2623, see ``SITUATION_PARAM_SPECS`` below — required
      param ``affinity``, optional ``threshold_percent``): a ``CombatOpponent``
      with a non-empty authored ``affinity`` matching the row's ``affinity``
      is definitional (threshold ignored); otherwise falls back to a
      reachable ObjectDB's ``CharacterAura`` — with ``threshold_percent`` set,
      that axis's percentage must be >= the threshold; unset, the aura's
      ``dominant_affinity`` must equal the axis. Reads ``attacker``; False
      when ``attacker`` is ``None`` (every offense-side resolution) or
      carries no affinity/aura data. ``world.combat.services.
      resolve_npc_attack`` is the only defense-check site that threads
      ``attacker`` in v1. Task 3 wires the evaluator itself to the params
      contract; the enum rename lands here (#2623).
    - ``ON_CHOSEN_GROUND`` — the SUBJECT's combat encounter was created on ground
      the caster's side prepared ahead of time (#2646) — "the fight was won
      yesterday." The flag is stamped exclusively at encounter-CREATE time by
      ``world.combat.chosen_ground.compute_on_chosen_ground``, called from the
      three PC-vs-NPC encounter-creation seams (``world.combat.cast_seed.
      seed_or_feed_encounter_from_cast``, ``world.combat.duels.
      create_lethal_duel``, ``world.battles.services.open_place_encounter``);
      ``world.combat.duels.create_pvp_duel`` never stamps it (PvP is never
      lethal). False outside combat, mirroring ``CHAMPION_DUEL``'s shape — a
      whole-encounter stamp that holds every round once set, never re-derived
      mid-fight. Reads ``resolution``.
    - ``ENEMY_WINDUP_UNDERWAY`` — the SUBJECT's encounter has at least one
      not-yet-matured ``PendingOpponentAttack`` (``resolves_round`` >= the
      encounter's current round_number, #2637). Mirrors
      ``ally_intercepted_for_me``'s "declared is the situation" v1 shape: it
      holds the instant a wind-up is telegraphed, regardless of whose
      opponent it is or who it targets. Reads ``resolution``; False outside
      combat.
    - ``ENEMY_WINDUP_CALLED_OUT`` — same as ``ENEMY_WINDUP_UNDERWAY``, plus
      the pending row's ``called_out`` flag is True (#2637 design 6, the
      flagged-role auto-callout). Reads ``resolution``; False outside combat.
    - ``ALLY_SENT_FLYING`` — a covenant-mate of the HOLDER, co-present in the
      SUBJECT's encounter, currently carries the seeded "Sent Flying" marker
      condition (#2638). Mirrors ``ally_intercepted_for_me``'s mate-scoping
      exactly: a candidate mate counts if they hold a non-departed
      (``CharacterCovenantRole.left_at__isnull=True``) role in a covenant the
      HOLDER is also actively engaged in, restricted to ACTIVE participants in
      the subject's encounter roster (the mate's own engagement is
      irrelevant). Reads ``holder`` + ``resolution``; False outside combat.
    - ``TARGET_IS_BOSS`` - the opponent the SUBJECT declared as this round's
      focused target is a BOSS-tier ``CombatOpponent`` (#4581: a vow added
      effect scoped to "when I strike a boss"). Elite and Hero Killer tiers
      do not count. Reads ``resolution``; False outside combat or when the
      subject declared no opponent target. No params.
    - ``TARGET_HAS_CONDITION_PROPERTY`` - the target carries an active condition
      whose template or current stage has the row's ``condition_property``
      (#4759, e.g. any condition with the Indulgence property), whoever laid it.
      Required param ``condition_property``; optional ``count_threshold`` (the
      minimum effective severity of that condition).
    - ``ENEMIES_WITH_CONDITION_PROPERTY_NEARBY`` - enemies near the subject carry
      an active condition with the row's ``condition_property`` (#4759). Required
      param ``condition_property``; optional ``count_threshold`` (how many such
      enemies, default 1).
    - ``TARGET_LOW_HEALTH`` - the target's health is below a fraction (#4759; the
      target-side mirror of ``ALLY_LOW_HEALTH``). Optional ``threshold_percent``.

    The next six are the kindling situations (#5124). They also work as vow perk
    situations. Each reads ``SituationContext.act`` only when one is given: with no act
    it answers "does this hold now", with an act it answers "does this act feed it".
    The shared reads live in ``world.magic.services.kindling``.

    - ``THREAD_ANCHOR_PRESENT`` - a person or organization one of the holder's threads is
      tied to is in the scene; with ``enemies_only`` set, is an opponent in the fight. The
      act that feeds it is aimed at that person (an attack, a defense, a technique).
    - ``OWN_FEELING`` - the holder bears a condition carrying the feeling (the resonance's
      ``feeling``, or the row's ``condition_property``). Any act feeds it.
    - ``SHARED_FEELING`` - someone else present bears a condition with the feeling. A
      condition the holder laid that carries ``KindlingConfig.harm_property`` does not
      count. Any act feeds it.
    - ``TARGET_IN_STATE_THEY_CAUSED`` - the target bears a condition with the feeling that
      the holder laid (``ConditionInstance.source_character``). An act on that target
      feeds it.
    - ``SOMEONE_IN_TROUBLE`` - someone present is in peril, badly hurt or held. An act that
      aids (cover, interpose, succor, a heal, freeing them) feeds it.
    - ``MISSION_THEME`` - the current mission carries the row's ``mission_theme``. Taking a
      mission option that carries the theme feeds it.
    - ``THREAD_TIE_IN_DANGER`` - someone the holder has a thread to is in peril, badly hurt
      or held here (#5347). It kindles the resonances of that thread.
    - ``COVENANT_IN_BAD_SHAPE`` - the covenant members present have a combined health below
      the row's ``threshold_percent`` (#5347). It kindles the resonance of her covenant
      thread.
    - ``TARGET_AFFINITY`` - the target's affinity is the row's ``affinity`` (#5347),
      optionally at or above ``threshold_percent`` of its aura.
    - ``WOUND_SOURCE_AFFINITY`` - the wound being healed was caused by the row's
      ``affinity`` (#5347).
    - ``PLACE_CHARGED`` - the place the holder stands in is charged with the row's affinity
      (#3771).
    - ``ROLL_AT_LONG_ODDS`` - a roll the holder made had a chance of success at or under the
      row's ``threshold_percent`` (#5614). Kindling only, and read as the roll lands
      (``kindle_situation``), never by an evaluator, so it holds nowhere else.

    The rest are the other clear moments (#5618). Each is kindling only and read as the moment
    happens (``kindle_situation``), never by an evaluator. ``MOMENT_SITUATIONS`` lists them
    with ``ROLL_AT_LONG_ODDS``.

    - ``WEAKNESS_FOUND`` - an enemy's weakness was found.
    - ``INSIGHT_IN_FIGHT`` - an Insight came in a fight.
    - ``FOE_SIZED_UP`` - a vow sized up a foe.
    - ``GROUP_READ`` - a group was read in a standoff.
    - ``HIDDEN_CONDITION_FOUND`` - a hidden condition was found.
    - ``MASKED_FACE_NAMED`` - a masked face was given a name.
    - ``CLUE_FOUND`` - a clue was found.
    - ``SECRET_LEARNED`` - a secret or a codex entry was learned.
    - ``GREAT_DISPLAY`` - a great display.
    - ``EXTREME_BOTCH`` - an extreme botch.
    - ``UNLIKELY_CRITICAL`` - a critical success whose chance was at or under the row's
      ``threshold_percent``.
    - ``MAGIC_GOT_AWAY`` - magic got away from its caster.
    - ``SOMEONE_SENT_FLYING`` - someone was sent flying.
    - ``VISION_CAME`` - a vision came.
    - ``GOAL_ROLL`` - a roll about a goal.
    - ``GOAL_COMPLETED`` - a goal was completed.
    - ``LIKE_SUCCEEDED`` - success at something liked.
    - ``TRIED_AGAIN`` - another try after a failure.
    - ``DUG_DEEP`` - digging deep.
    """

    AT_RANGE = "at_range", "At Range"
    IN_MELEE = "in_melee", "In Melee"
    SURROUNDED = "surrounded", "Surrounded"
    TARGET_DISTRACTED = "target_distracted", "Target Distracted"
    TARGET_SWAYED_BY_ALLY = "target_swayed_by_ally", "Target Swayed by Ally"
    TARGET_FOCUSED_ELSEWHERE = "target_focused_elsewhere", "Target Focused Elsewhere"
    ALLY_LOW_HEALTH = "ally_low_health", "Ally Low Health"
    DURING_NEGOTIATION = "during_negotiation", "During Negotiation"
    TARGET_FAVORABLY_DISPOSED = "target_favorably_disposed", "Target Favorably Disposed"
    CHAMPION_DUEL = "champion_duel", "Champion Duel"
    COMBAT_OPENED_FROM_PARLEY = "combat_opened_from_parley", "Combat Opened From Parley"
    AMBUSH_UNDERWAY = "ambush_underway", "Ambush Underway"
    ALLY_INTERCEPTED_FOR_ME = "ally_intercepted_for_me", "Ally Intercepted for Me"
    ATTACKER_AFFINITY = "attacker_affinity", "Attacker Affinity"
    ON_CHOSEN_GROUND = "on_chosen_ground", "On Chosen Ground"
    ENEMY_WINDUP_UNDERWAY = "enemy_windup_underway", "Enemy Wind-Up Underway"
    ENEMY_WINDUP_CALLED_OUT = "enemy_windup_called_out", "Enemy Wind-Up Called Out"
    ALLY_SENT_FLYING = "ally_sent_flying", "Ally Sent Flying"
    ENEMY_HELD_BY_ALLY = "enemy_held_by_ally", "Enemy Held by Ally"
    BARRIER_CONTESTED = "barrier_contested", "Barrier Contested"
    SHIELDED_BY_ALLY = "shielded_by_ally", "Shielded by Ally"
    TARGET_IS_MARKED_BY_ALLY = "target_is_marked_by_ally", "Target Is Marked by Ally"
    TARGET_IS_BOSS = "target_is_boss", "Target Is a Boss"
    TARGET_HAS_CONDITION_PROPERTY = (
        "target_has_condition_property",
        "Target Has a Condition With a Property",
    )
    ENEMIES_WITH_CONDITION_PROPERTY_NEARBY = (
        "enemies_with_condition_property_nearby",
        "Enemies With a Condition Property Nearby",
    )
    TARGET_LOW_HEALTH = "target_low_health", "Target Low Health"
    THREAD_ANCHOR_PRESENT = "thread_anchor_present", "Someone a thread is tied to"
    OWN_FEELING = "own_feeling", "Their own feeling"
    SHARED_FEELING = "shared_feeling", "A feeling held in common"
    TARGET_IN_STATE_THEY_CAUSED = (
        "target_in_state_they_caused",
        "Someone in a state they caused",
    )
    SOMEONE_IN_TROUBLE = "someone_in_trouble", "Someone in trouble they help"
    MISSION_THEME = "mission_theme", "What the scene is about"
    THREAD_TIE_IN_DANGER = (
        "thread_tie_in_danger",
        "Someone she has a thread to is in danger here",
    )
    COVENANT_IN_BAD_SHAPE = (
        "covenant_in_bad_shape",
        "Covenant members present are in bad shape together",
    )
    TARGET_AFFINITY = "target_affinity", "The target's affinity is"
    WOUND_SOURCE_AFFINITY = "wound_source_affinity", "The wound's source affinity is"
    PLACE_CHARGED = "place_charged", "A place charged with it"
    ROLL_AT_LONG_ODDS = "roll_at_long_odds", "A roll at long odds"
    WEAKNESS_FOUND = "weakness_found", "An enemy's weakness was found"
    INSIGHT_IN_FIGHT = "insight_in_fight", "An Insight came in a fight"
    FOE_SIZED_UP = "foe_sized_up", "A foe was sized up by a vow"
    GROUP_READ = "group_read", "A group was read in a standoff"
    HIDDEN_CONDITION_FOUND = "hidden_condition_found", "A hidden condition was found"
    MASKED_FACE_NAMED = "masked_face_named", "A masked face was given a name"
    CLUE_FOUND = "clue_found", "A clue was found"
    SECRET_LEARNED = "secret_learned", "A secret or a codex entry was learned"
    GREAT_DISPLAY = "great_display", "A great display"
    EXTREME_BOTCH = "extreme_botch", "An extreme botch"
    UNLIKELY_CRITICAL = "unlikely_critical", "A critical success against the odds"
    MAGIC_GOT_AWAY = "magic_got_away", "Magic got away from its caster"
    SOMEONE_SENT_FLYING = "someone_sent_flying", "Someone was sent flying"
    VISION_CAME = "vision_came", "A vision came"
    GOAL_ROLL = "goal_roll", "A roll about a goal"
    GOAL_COMPLETED = "goal_completed", "A goal was completed"
    LIKE_SUCCEEDED = "like_succeeded", "Success at something liked"
    TRIED_AGAIN = "tried_again", "Another try after a failure"
    DUG_DEEP = "dug_deep", "Digging deep"


#: The clear moments (#5614, #5618): each is read as it happens and kindles a stored
#: ``Kindling``, never found from the scene. The one list of them.
MOMENT_SITUATIONS: frozenset[str] = frozenset(
    {
        Situation.ROLL_AT_LONG_ODDS,
        Situation.WEAKNESS_FOUND,
        Situation.INSIGHT_IN_FIGHT,
        Situation.FOE_SIZED_UP,
        Situation.GROUP_READ,
        Situation.HIDDEN_CONDITION_FOUND,
        Situation.MASKED_FACE_NAMED,
        Situation.CLUE_FOUND,
        Situation.SECRET_LEARNED,
        Situation.GREAT_DISPLAY,
        Situation.EXTREME_BOTCH,
        Situation.UNLIKELY_CRITICAL,
        Situation.MAGIC_GOT_AWAY,
        Situation.SOMEONE_SENT_FLYING,
        Situation.VISION_CAME,
        Situation.GOAL_ROLL,
        Situation.GOAL_COMPLETED,
        Situation.LIKE_SUCCEEDED,
        Situation.TRIED_AGAIN,
        Situation.DUG_DEEP,
    }
)


class PerkEffectKind(models.TextChoices):
    """What a firing situational perk actually does (#2536 spec §3).

    All four values are live. ``POWER_BONUS``/``CHECK_BONUS`` are wired into
    their resolution seams (Tasks 4-5). ``TIER_FLOOR``/``BOTCH_IMMUNITY``
    (#2536 slice 2) fire in ``perform_check``'s outcome resolution: both are
    absolute (never thread-scaled) and ungated, and announce only when they
    actually alter the resolved outcome.

    - ``POWER_BONUS`` — flat power delta added to a qualifying technique
      cast, scaled by thread level, delivered via a new conditional
      ``PowerTermProvider``.
    - ``CHECK_BONUS`` — flat modifier added to a qualifying check, delivered
      via ``perform_check``'s optional ``situation_ctx`` threading, scoped
      by the perk's ``check_type`` (null = any check).
    - ``TIER_FLOOR`` — result-tier override: the resolved outcome cannot land
      below the perk's authored ``floor_success_level`` (canonical -10..+10
      scale).
    - ``BOTCH_IMMUNITY`` — a botch/critical failure (``success_level`` ≤
      ``world.checks.constants.BOTCH_SUCCESS_LEVEL_MAX``) is downgraded to
      the least-bad non-botch outcome instead.
    """

    POWER_BONUS = "power_bonus", "Power Bonus"
    CHECK_BONUS = "check_bonus", "Check Bonus"
    TIER_FLOOR = "tier_floor", "Tier Floor"
    BOTCH_IMMUNITY = "botch_immunity", "Botch Immunity"


class PerkRollKind(models.TextChoices):
    """Which kind of roll a ``CHECK_BONUS`` perk applies to (#5092): the "Applies to"
    scope, between "any check" and one check type.

    - ``ANY`` (blank) - every roll its other scopes allow; the default.
    - ``ATTACK`` - only an attack on an opponent, boosted once per attack: a plain
      Strike's hit roll, an attack technique's roll (a cast at an opponent, a joust
      pass), and an enchanted Strike's technique roll (not also its hit roll, ADR-5026's
      counted-once table). Never a dodge or defense roll, a cast at oneself or an ally,
      a clash contribution, a penetration roll, or a check outside an attack. The roll's
      caller says which kind it is (``SituationContext.roll_kind``), from
      ``is_attack_on_opponent`` in combat.
    """

    ANY = "", "Any roll"
    ATTACK = "attack", "Attack rolls"


#: The placeholders a perk's announce line may use (#5092). ``holder``/``subject`` always
#: fill; ``target`` is the foe the firing is about and ``ally`` the covenant-mate whose
#: action made a held situation true, each with a plain-words fallback at render time.
ANNOUNCE_PLACEHOLDERS = ("holder", "subject", "target", "ally")


def announce_placeholder_error(template: str) -> str | None:
    """Why an announce line cannot be used as written, or None (#5092): a placeholder
    other than the four above, or braces that do not make a placeholder."""
    from string import Formatter  # noqa: PLC0415

    from world.conditions.line_filler import unknown_keyword_problem  # noqa: PLC0415

    try:
        names = [
            name for _text, name, _spec, _conv in Formatter().parse(template) if name is not None
        ]
    except ValueError:
        names = [""]  # a stray brace is braces around no keyword
    if any(name not in ANNOUNCE_PLACEHOLDERS for name in names):
        return unknown_keyword_problem(ANNOUNCE_PLACEHOLDERS)
    return None


class PerkBeneficiary(models.TextChoices):
    """Who benefits when a ``VowSituationalPerk`` fires (#2536 spec §2).

    Evaluated at the ACTING character's resolution moment, never on the
    perk-holder's own timer — see ``perks.services.applicable_perks``
    (Task 3).

    - ``SELF`` — fires only for the perk-owning vow-holder's own actions.
    - ``COVENANT_ALLIES`` — fires for a co-present covenant-mate's action
      (membership + co-presence — the mate's OWN engagement is irrelevant,
      Tehom's 2026-07-20 reversal); excludes the holder's own actions.
    - ``WHOLE_GROUP`` — fires for anyone in the group, including the holder.
    """

    SELF = "self", "Self"
    COVENANT_ALLIES = "covenant_allies", "Covenant Allies"
    WHOLE_GROUP = "whole_group", "Whole Group"


class SituationOriginSide(models.TextChoices):
    """Which side sprang a directed combat-origin situation (#2623).

    Read against ``CombatEncounter.initiated_by_pc_side``; v1 side model: the
    subject is always a PC, so the PC side is "ours".
    """

    OURS = "ours", "Our Side Sprang It"
    THEIRS = "theirs", "Their Side Sprang It"


@dataclass(frozen=True)
class SituationParamSpec:
    """Which parameter columns a situation reads (#2623 spec §2)."""

    allowed: frozenset[str]
    required: frozenset[str] = frozenset()


#: A moment that counts only for a roll whose chance was at or under a percent.
_ODDS_PARAM_SPEC = SituationParamSpec(
    allowed=frozenset({"threshold_percent"}),
    required=frozenset({"threshold_percent"}),
)


#: Per-situation parameter contract. A situation absent here reads NO params;
#: clean() rejects any authored param it does not read, both directions.
SITUATION_PARAM_SPECS: dict[str, SituationParamSpec] = {
    Situation.ATTACKER_AFFINITY: SituationParamSpec(
        allowed=frozenset({"affinity", "threshold_percent"}),
        required=frozenset({"affinity"}),
    ),
    Situation.ALLY_LOW_HEALTH: SituationParamSpec(allowed=frozenset({"threshold_percent"})),
    Situation.SURROUNDED: SituationParamSpec(allowed=frozenset({"count_threshold"})),
    Situation.TARGET_FAVORABLY_DISPOSED: SituationParamSpec(allowed=frozenset({"count_threshold"})),
    Situation.AMBUSH_UNDERWAY: SituationParamSpec(allowed=frozenset({"origin_side"})),
    Situation.COMBAT_OPENED_FROM_PARLEY: SituationParamSpec(allowed=frozenset({"origin_side"})),
    Situation.TARGET_HAS_CONDITION_PROPERTY: SituationParamSpec(
        allowed=frozenset({"condition_property", "count_threshold"}),
        required=frozenset({"condition_property"}),
    ),
    Situation.ENEMIES_WITH_CONDITION_PROPERTY_NEARBY: SituationParamSpec(
        allowed=frozenset({"condition_property", "count_threshold"}),
        required=frozenset({"condition_property"}),
    ),
    Situation.TARGET_LOW_HEALTH: SituationParamSpec(allowed=frozenset({"threshold_percent"})),
    Situation.THREAD_ANCHOR_PRESENT: SituationParamSpec(allowed=frozenset({"enemies_only"})),
    Situation.OWN_FEELING: SituationParamSpec(
        allowed=frozenset({"condition_property", "count_threshold"})
    ),
    Situation.SHARED_FEELING: SituationParamSpec(
        allowed=frozenset({"condition_property", "count_threshold"})
    ),
    Situation.TARGET_IN_STATE_THEY_CAUSED: SituationParamSpec(
        allowed=frozenset({"condition_property", "count_threshold"})
    ),
    Situation.MISSION_THEME: SituationParamSpec(
        allowed=frozenset({"mission_theme"}), required=frozenset({"mission_theme"})
    ),
    Situation.COVENANT_IN_BAD_SHAPE: SituationParamSpec(
        allowed=frozenset({"threshold_percent"}),
        required=frozenset({"threshold_percent"}),
    ),
    Situation.TARGET_AFFINITY: SituationParamSpec(
        allowed=frozenset({"affinity", "threshold_percent"}),
        required=frozenset({"affinity"}),
    ),
    Situation.WOUND_SOURCE_AFFINITY: SituationParamSpec(
        allowed=frozenset({"affinity"}), required=frozenset({"affinity"})
    ),
    # The affinity comes from the resonance being kindled, so no row authors one (#3771).
    Situation.PLACE_CHARGED: SituationParamSpec(allowed=frozenset()),
    # A moment reads no params (#5618), except the two that count only at small odds.
    **{moment: SituationParamSpec(allowed=frozenset()) for moment in MOMENT_SITUATIONS},
    # The chance of success at or under which a roll counts (#5614).
    Situation.ROLL_AT_LONG_ODDS: _ODDS_PARAM_SPEC,
    # The chance of a critical success at or under which one counts (#5618).
    Situation.UNLIKELY_CRITICAL: _ODDS_PARAM_SPEC,
}


#: Situations only a kindling row can use (#3771). ``PLACE_CHARGED`` takes its affinity from
#: the resonance being kindled, so on a vow perk, rung or added effect it never holds, and
#: those admin forms do not offer it. A moment (``MOMENT_SITUATIONS``) is read as it happens,
#: so it holds nowhere else.
KINDLING_ONLY_SITUATIONS: frozenset[str] = MOMENT_SITUATIONS | {Situation.PLACE_CHARGED}


#: Which ``TechniqueFunction`` casts can CREATE each DB-state ``Situation`` (#2640,
#: the Sphinx of Black Quartz) — the ``target_swayed_by_ally``/``target_distracted``
#: provenance mapping (``perks.evaluators``, which reads applied-condition rows for
#: LIVE resolution) run in REVERSE as a static report: "which of my kit's function
#: tags could plausibly have produced this DB-state situation in the first place."
#: A situation absent from this dict demands nothing from a kit — it is a
#: positional/encounter state (``AT_RANGE``, ``SURROUNDED``, ``CHAMPION_DUEL``, ...)
#: with no single-cast provenance, not an oversight. Extending this mapping (a new
#: row, or a new function added to an existing set) is a deliberate one-line change
#: — see ``world.covenants.sphinx`` for the only reader.
SITUATION_CREATOR_FUNCTIONS: dict[str, frozenset[str]] = {
    Situation.TARGET_SWAYED_BY_ALLY: frozenset(
        {TechniqueFunction.CHARM, TechniqueFunction.DISTRACTION}
    ),
    Situation.TARGET_DISTRACTED: frozenset(
        {TechniqueFunction.CHARM, TechniqueFunction.DISTRACTION}
    ),
    Situation.TARGET_FAVORABLY_DISPOSED: frozenset({TechniqueFunction.CHARM}),
    Situation.SHIELDED_BY_ALLY: frozenset({TechniqueFunction.DEFENSE_BUFF}),
}
