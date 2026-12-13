"""Registry of owned game outputs: one owner seam per output (#4599 follow-on).

Read by ``tools/lint_owned_outputs.py`` (the ``owned-outputs`` pre-commit hook) and by
the ``parallel-decider-reviewer`` agent.

A game output is something the game gives a player or takes from one: Legend, XP,
resonance, money, damage, a condition, a check's outcome. Each has ONE owner, the
service function that decides the amount and records it. #4599 found Legend priced in
five places beside its seam (2026-12), each with its own constant or multiplier. The
owner's rule: "Every Legend award goes through one shared interface that decides its
amount; no system prices Legend itself." That rule holds for every output here.

Each entry names:
- ``owners``: the seam(s), as ``dotted.module.function`` under ``src/``;
- the low-level writers only the owner may use (``calls``, ``managers``,
  ``field_writes``, ``instance_deletes``, ``constructors``, ``check_roll_sites``);
- ``allowed``: modules (a trailing ``/`` means a whole package) that may use them;
- ``zero_value_tags``: modules that call a guarded writer only to record a tag worth
  nothing (a crime deed at value 0), with the reason;
- ``grandfathered``: ``file: count`` of known bypasses. The count may only go down; a
  fix lowers it in the same PR. Paths are relative to ``src/``.

Adding an output: name its owner, list the writers it guards, run
``uv run python tools/lint_owned_outputs.py``, and grandfather what it finds with
exact counts (or fix it). A new output with no entry here is what the
``parallel-decider-reviewer`` agent looks for.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class CallRule:
    """Calls to a function or method by name.

    ``attribute_only`` matches only ``x.name(...)``, for a model method that shares its
    name with the owner service (``xp_tracker.award_xp`` vs ``award_xp``).
    """

    names: tuple[str, ...]
    attribute_only: bool = False


@dataclass(frozen=True)
class ManagerRule:
    """``Model.objects...<method>(...)``: a call chain rooted at the model's name."""

    model: str
    methods: tuple[str, ...]


@dataclass(frozen=True)
class FieldWriteRule:
    """An attribute write (``=``, ``+=``, ``setattr``) or queryset ``.update()``.

    The write counts when the receiver is typed as one of ``models`` in its function,
    or when the receiver's own name matches ``receiver_names`` (a regex, case ignored).
    """

    fields: tuple[str, ...]
    models: tuple[str, ...]
    receiver_names: str = ""


@dataclass(frozen=True)
class OwnedOutput:
    """One game output and the single seam that owns it."""

    name: str
    owners: tuple[str, ...]
    why: str
    allowed: tuple[str, ...]
    calls: tuple[CallRule, ...] = ()
    managers: tuple[ManagerRule, ...] = ()
    field_writes: tuple[FieldWriteRule, ...] = ()
    instance_deletes: tuple[tuple[str, ...], ...] = ()
    constructors: tuple[str, ...] = ()
    check_roll_sites: tuple[str, ...] = ()
    zero_value_tags: dict[str, str] = field(default_factory=dict)
    grandfathered: dict[str, int] = field(default_factory=dict)

    def watched_models(self) -> set[str]:
        """Every model name the lint tracks variable types for."""
        models = {rule.model for rule in self.managers}
        for rule in self.field_writes:
            models.update(rule.models)
        for group in self.instance_deletes:
            models.update(group)
        return models

    def keywords(self) -> set[str]:
        """Words one of which must appear in a module's text for it to hold a hit."""
        words = {rule.model for rule in self.managers}
        for call in self.calls:
            words.update(call.names)
        for rule in self.field_writes:
            words.update(rule.fields)
        for group in self.instance_deletes:
            words.update(group)
        words.update(self.constructors)
        if self.check_roll_sites:
            words.update(("random", "secrets"))
        return words

    def is_allowed(self, rel: str) -> bool:
        """Is the module at ``rel`` (under src/) free to use this output's writers."""
        entries = (*self.allowed, *self.zero_value_tags)
        return any(rel.startswith(e) if e.endswith("/") else rel == e for e in entries)

    def is_check_roll_site(self, rel: str) -> bool:
        """Does a ``random``/``secrets`` call in ``rel`` count as a hand-rolled check."""
        return rel in self.check_roll_sites


LEGEND = OwnedOutput(
    name="Legend",
    owners=("world.societies.legend_settlement.settle_legend_for",),
    why="#4599: Legend was priced in five places beside its seam.",
    calls=(CallRule(("create_legend_event", "create_solo_deed")),),
    managers=(
        ManagerRule("LegendEntry", ("create", "get_or_create", "bulk_create")),
        ManagerRule("LegendEvent", ("create", "get_or_create", "bulk_create")),
    ),
    allowed=("world/societies/legend_settlement.py", "world/societies/services.py"),
    zero_value_tags={
        "actions/definitions/doors.py": "lockpick and break-in crime deeds, base_value=0",
        "flows/service_functions/inventory.py": "theft crime deed at 0",
        "world/ceremonies/services.py": "ceremony deed at 0; Legend comes from stakes",
        "world/magic/services/feeding.py": "feeding-kill crime deed at 0",
        "world/items/crafting/reward.py": "mints only when _working_was_perilous(), always False",
    },
    grandfathered={
        "world/mechanics/effect_handlers.py": 1,
        "world/missions/services/cron.py": 1,
        "world/societies/honors.py": 1,
        "world/societies/renown.py": 1,
        "world/standoffs/services/ending.py": 1,
    },
)

XP = OwnedOutput(
    name="XP",
    owners=(
        "world.progression.services.awards.award_xp",
        "world.progression.services.xp_ledger.spend_xp_for_character",
    ),
    why="ADR-0288: one earn seam and one spend seam for XP.",
    calls=(CallRule(("award_xp", "spend_xp"), attribute_only=True),),
    managers=(
        ManagerRule("XPTransaction", ("create", "get_or_create", "bulk_create")),
        ManagerRule("CharacterXPTransaction", ("create", "get_or_create", "bulk_create")),
    ),
    field_writes=(
        FieldWriteRule(
            ("total_earned", "total_spent"),
            ("ExperiencePointsData", "CharacterXP"),
            receiver_names=r"xp",
        ),
    ),
    allowed=(
        "world/progression/services/awards.py",
        "world/progression/services/xp_ledger.py",
        "world/progression/services/cg_conversion.py",
        # The model methods the seams call; they are the writers, not deciders.
        "world/progression/models/",
    ),
    grandfathered={
        # cross_thread_xp_lock spends XP by writing total_spent by hand.
        "world/magic/services/threads.py": 1,
    },
)

RESONANCE = OwnedOutput(
    name="Resonance",
    owners=("world.magic.services.resonance.grant_resonance",),
    why="One grant seam records every ResonanceGrant row and moves the balance.",
    managers=(ManagerRule("ResonanceGrant", ("create", "get_or_create", "bulk_create")),),
    field_writes=(
        FieldWriteRule(
            ("balance", "lifetime_earned"),
            ("CharacterResonance",),
            receiver_names=r"resonance|^cr$|_cr$|^row$",
        ),
    ),
    allowed=(
        "world/magic/services/resonance.py",
        "world/magic/services/conversion.py",
        "world/magic/services/undo.py",
    ),
    grandfathered={
        # Each spends a resonance cost by writing balance by hand.
        "actions/definitions/room_features.py": 1,
        "world/conditions/services.py": 1,
        "world/magic/services/anima_ritual_attunement.py": 1,
        "world/magic/services/burn.py": 1,
        "world/magic/services/sanctum_rituals.py": 1,
        "world/magic/services/soul_tether.py": 1,
    },
)

MONEY = OwnedOutput(
    name="Money",
    owners=("world.currency.services.transfer",),
    why="transfer() moves coin between holders and writes the CurrencyTransfer ledger row.",
    managers=(ManagerRule("CurrencyTransfer", ("create", "get_or_create", "bulk_create")),),
    field_writes=(
        FieldWriteRule(
            ("balance",),
            ("CharacterPurse", "OrganizationTreasury"),
            receiver_names=r"purse|treasury",
        ),
    ),
    allowed=("world/currency/services.py",),
    grandfathered={
        "world/justice/lifecycle.py": 1,
        "world/justice/pipeline.py": 1,
        "world/justice/sentences.py": 1,
        "world/societies/houses/crisis_services.py": 2,
        "world/societies/proclamations.py": 1,
    },
)

DAMAGE = OwnedOutput(
    name="Damage",
    owners=(
        "world.combat.services.damage.damage.apply_damage_to_participant",
        "world.vitals.services.process_damage_consequences",
    ),
    why="Damage runs soak, wounds, thresholds and knockout in one pipeline.",
    managers=(ManagerRule("Wound", ("create", "get_or_create", "bulk_create")),),
    field_writes=(
        FieldWriteRule(
            ("health",),
            ("CharacterVitals", "CombatOpponent"),
            receiver_names=r"vitals|opponent",
        ),
    ),
    allowed=(
        "world/vitals/services.py",
        "world/vitals/wounds.py",
        "world/combat/services/damage/damage.py",
        "world/combat/services/damage/interception.py",
        "world/mechanics/effect_handlers.py",
        "world/character_creation/sheet_writers.py",
        "world/combat/services/boss/opponent.py",
        "world/combat/scaling.py",
        "world/stories/flee_services.py",
    ),
    grandfathered={
        "world/areas/positioning/plummet.py": 1,
        "world/battles/resolution.py": 1,
        "world/battles/services.py": 1,
        "world/fatigue/services.py": 1,
    },
)

CONDITIONS = OwnedOutput(
    name="Conditions",
    owners=(
        "world.conditions.services.apply_condition",
        "world.conditions.services.remove_condition",
    ),
    why="Applying, staging and removing a condition fires its triggers and cache clears.",
    managers=(
        ManagerRule(
            "ConditionInstance",
            ("create", "get_or_create", "update_or_create", "bulk_create", "delete"),
        ),
    ),
    field_writes=(
        FieldWriteRule(
            ("severity", "current_stage", "stacks", "expires_at", "rounds_remaining"),
            ("ConditionInstance",),
            receiver_names=r"condition|^instance$",
        ),
    ),
    instance_deletes=(("ConditionInstance",),),
    allowed=("world/conditions/",),
    grandfathered={
        "world/areas/positioning/plummet.py": 2,
        "world/combat/services/upkeep/upkeep.py": 2,
        "world/game_clock/tasks.py": 1,
        "world/magic/services/corruption.py": 1,
        "world/magic/services/effect_handlers.py": 1,
        "world/magic/services/resonance_environment.py": 2,
        "world/magic/services/soul_tether.py": 3,
        "world/vitals/aging.py": 1,
        "world/vitals/services.py": 2,
    },
)

CHECK_ROLLS = OwnedOutput(
    name="Check rolls",
    owners=("world.checks.services.perform_check",),
    why="A check's modifiers and outcome come from perform_check and its modifier seam.",
    constructors=("CheckResult",),
    check_roll_sites=(
        "world/companions/services.py",
        "world/magic/services/ritual_pool.py",
    ),
    allowed=("world/checks/",),
    grandfathered={
        "world/companions/services.py": 1,
        "world/magic/services/ritual_pool.py": 1,
        # _auto_success_result builds a top-tier CheckResult with no roll.
        "world/missions/services/resolution.py": 1,
    },
)

OUTPUTS: tuple[OwnedOutput, ...] = (
    LEGEND,
    XP,
    RESONANCE,
    MONEY,
    DAMAGE,
    CONDITIONS,
    CHECK_ROLLS,
)
