"""Monte Carlo party-vs-boss combat simulator over the real engine (#1221 Task 5).

Drives ``world.combat.services.resolve_round`` — the exact same production
combat pipeline a live encounter uses — through repeated, fully-synthetic
party-vs-opponent encounters so a GM tuning dashboard can preview a win-rate
distribution for a candidate tier/risk-level/party combination *before*
touching live content. This module never reimplements combat math; every
round is resolved by calling the production services, with real dice
(``perform_check`` via the normal pipeline — never
``world.checks.test_helpers.force_check_outcome``).

Isolation contract (the entire point of this module):

1. The whole batch runs inside one ``transaction.atomic()``; each iteration
   runs inside its own nested savepoint (a second ``transaction.atomic()``)
   that is unwound by raising the internal ``_IterationRollback`` sentinel,
   caught immediately outside that savepoint so the iteration's rows roll
   back while the tally already captured in Python survives. At the very end
   the whole batch is unwound too (``_BatchRollback``) so even
   sequence-consuming outer work rolls back with it. **Nothing this module
   does is ever persisted.**
2. Every synthetic object (encounter, opponent, PCs) is built locationless
   (``room=None``): ``emit_event`` with ``location=None`` gathers zero
   triggers (``flows/emit.py:60-72``), and encounter completion skips its
   ``ENCOUNTER_COMPLETED`` emit when ``room is None`` (``services.py:4735``)
   — so no reactive flow/trigger side effects fire while combat resolves.
3. ``forget_rows_after_rollback()`` (``core.row_caches``) runs in a ``finally``: it
   drops the row lists a surviving object keeps (a character's condition handler),
   flushes the SharedMemoryModel identity map, which otherwise keeps stale
   rolled-back rows cached for the rest of the process, and drops the cached table
   reads (``core.table_cache``). The same ``finally`` clears the result chart cache,
   which none of those reach: it may hold rows the seeder added inside the batch.
4. Only real dice are used through the normal combat pipeline; this module
   never calls ``force_check_outcome`` and never reinvents check/damage math
   — every round is resolved by ``world.combat.services.resolve_round``.
5. Existing scaling tuning is ALWAYS respected: ``seed_scaling_defaults()`` is
   only called when ``EncounterScalingConfig`` has no rows at all (a fresh/
   unseeded dev DB). Once scaling config exists — including a GM's live
   tuning edits — this module never overwrites it. A tuning-preview tool that
   silently reset the very tuning it's supposed to preview would defeat its
   own purpose.

The party's technique and vow (#4930): ``SimulationParams.technique_id`` names a
catalog technique the whole party casts instead of the synthetic basic attack
(fetched once per batch; combat reads no ``CharacterTechnique`` for it, so none is
made). ``covenant_role_id`` gives every party member that vow as a live, engaged
primary membership of one shared synthetic covenant, with its COVENANT_ROLE thread
at ``avg_level`` x 10 (the thread cap is character level x 10, so the
party's level is the honest level), so the cast path fires the vow's added effects
and power terms as it would for a real holder. Both are ids so the params stay
hashable for the dashboard's cache key, and both roll back with everything else.

Real characters (#6060): ``character_id`` makes every party member a copy of that character
(``_copy_fighter``), and ``rival_id`` makes the fight a player duel against a copy of the
rival. The live character is only read: a fight writes health, item wear and skill
development, and the live rows are shared with the running game. A copy attacks with the
first weapon it wields, or bare hands, unless a technique is named. A condition someone
else cast names a stand-in as its caster, who pays for it in place of the live one.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
import random
import statistics
import time
from typing import cast

from django.db import models, transaction
from evennia.objects.models import ObjectDB
from evennia.utils.create import create_object

from actions.factories import ActionTemplateFactory
from core.row_caches import forget_rows_after_rollback
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.checks.models import CheckType
from world.classes.factories import CharacterClassLevelFactory
from world.classes.models import CharacterClassLevel
from world.combat import services
from world.combat.constants import (
    EncounterOutcome,
    EncounterType,
    OpponentStatus,
    OpponentTier,
    RiskLevel,
)
from world.combat.duels import _make_mirror
from world.combat.factories import (
    CombatEncounterFactory,
    ThreatPoolEntryFactory,
    ThreatPoolFactory,
    seed_scaling_defaults,
)
from world.combat.models import (
    CombatEncounter,
    CombatOpponent,
    CombatParticipant,
    CombatRoundAction,
    EncounterScalingConfig,
    ThreatPool,
)
from world.combat.services.declarations.strike import declare_strike, strike_weapon_options
from world.combat.typeclasses.combat_npc import CombatNPC
from world.conditions.models import ConditionInstance
from world.covenants.factories import CovenantFactory, engage_vow_with_thread
from world.covenants.models import Covenant, CovenantRole
from world.items.models import EquippedItem, ItemInstance
from world.magic.constants import TargetKind
from world.magic.factories import CharacterAnimaFactory, TechniqueFactory
from world.magic.models import (
    CharacterTechnique,
    Technique,
    Thread,
    ThreadPerkHolding,
    ThreadResonance,
)
from world.magic.services.perks import sync_thread_perks
from world.mechanics.meters import advance, keys as meter_keys
from world.progression.services.skill_development import get_character_path_level
from world.scenes.constants import RoundStatus
from world.scenes.factories import SceneFactory
from world.seeds.checks import seed_check_resolution_tables
from world.skills.models import CharacterSpecializationValue
from world.traits.models import CharacterTraitValue, ResultChart
from world.vitals.constants import ENDURANCE_CHECK_NAME, SURVIVABILITY_CHECK_CATEGORY
from world.vitals.models import CharacterVitals, VitalsConsequenceConfig
from world.vitals.services import can_act, is_dead

# Ample vitals so a party never starves mid-run for reasons unrelated to the
# boss fight itself (the simulator measures encounter risk, not resource
# attrition). _PC_ANIMA is not sized to outlast round_cap rounds of basic
# attacks (30 / 3 per round = 10 rounds, less than the default round_cap=20)
# — that's fine because resolve_round's path never gates an action on the
# actor's current anima pool; technique.anima_cost only feeds apply_fatigue
# (services.py's per-action fatigue accrual), so a "low" anima pool can never
# hard-block a basic attack. The value just needs to be nonzero/plausible.
_PC_HEALTH = 100
_PC_ANIMA = 30
_BASIC_ATTACK_ANIMA_COST = 3

#: A batch starts no new fight after this long, because the admin page waits for it. The
#: report's ``iterations_run`` says how many fights finished.
_BATCH_SECONDS = 60


class _IterationRollback(Exception):
    """Internal sentinel: unwind one simulated iteration's savepoint.

    Raised after an iteration's outcome has already been tallied in Python;
    caught immediately outside that iteration's ``transaction.atomic()`` so
    the rows the iteration created roll back without aborting the batch.
    """


class _BatchRollback(Exception):
    """Internal sentinel: unwind the whole simulated batch once every
    iteration has been tallied, so even outer setup (seeding calls) rolls back.
    """


@dataclass(frozen=True)
class SimulationParams:
    """Inputs for one Monte Carlo party-vs-boss simulation batch."""

    party_size: int = 4
    #: The enemy's level, the level of a party of stand-ins, and the scene's level, which
    #: knockouts, wounds, deaths and the aftermath are rolled from, in a duel too.
    avg_level: int = 5
    tier: str = OpponentTier.BOSS
    risk_level: str = RiskLevel.MODERATE
    iterations: int = 50
    round_cap: int = 20
    combo_rate: float = 0.0
    #: A catalog technique the party casts; ``None`` is the synthetic basic attack.
    technique_id: int | None = None
    #: A vow every party member holds; ``None`` is no vow.
    covenant_role_id: int | None = None
    #: How many enemies of ``tier`` the party faces.
    opponents: int = 1
    #: The character every party member is a copy of; ``None`` is a stand-in with no stats.
    character_id: int | None = None
    #: The character a single copy duels; ``None`` is a fight against ``opponents``.
    rival_id: int | None = None


@dataclass(frozen=True)
class SimulationReport:
    """Tallied outcome distribution for a completed simulation batch.

    ``opponent_max_health`` is the scaled ``max_health`` used for the opponent
    in the last iteration run (all iterations share the same params, so this
    is deterministic across the batch). It reflects whatever tier tuning was
    live in the DB at run time — see the module docstring's isolation
    contract point 5.
    """

    params: SimulationParams
    iterations_run: int
    victories: int
    defeats: int
    stalemates: int
    win_rate: float
    round_counts: list[int]
    mean_rounds: float
    opponent_max_health: int
    #: Median health the enemies, and the party, lost in a round that cost them any.
    median_damage_dealt: float
    median_damage_taken: float
    #: The share of party members who ended the fight unable to act, and who died.
    down_rate: float
    death_rate: float


@dataclass(frozen=True)
class _FightResult:
    """What one simulated fight came to. ``outcome`` is ``None`` for a stalemate."""

    outcome: str | None
    rounds: int
    opponent_max_health: int
    dealt: list[int]
    taken: list[int]
    down: int
    dead: int


def run_party_vs_boss_simulation(params: SimulationParams) -> SimulationReport:
    """Run ``params.iterations`` independent party-vs-opponent encounters and tally outcomes.

    Every iteration is built from scratch (fresh encounter, party, and
    opponent), driven through the real ``resolve_round`` pipeline until
    either side is wiped or ``params.round_cap`` rounds elapse (a
    stalemate). See the module docstring for the isolation contract; nothing
    this function does is ever persisted.

    Existing scaling tuning rows are ALWAYS respected: defaults are seeded
    only when ``EncounterScalingConfig`` is entirely absent (see the module
    docstring's isolation contract point 5).
    """
    fights: list[_FightResult] = []
    stop_at = time.monotonic() + _BATCH_SECONDS

    try:
        with transaction.atomic():
            # Idempotent production seed helper — safe to call every batch;
            # rolled back with everything else by the _BatchRollback below.
            seed_check_resolution_tables()
            # Scaling config is seeded ONLY when entirely absent (fresh/unseeded
            # dev DB). `seed_scaling_defaults()` uses `update_or_create` at every
            # layer, so calling it unconditionally would RESET any GM's live
            # tuning of OpponentTierTemplate / RiskScalingModifier /
            # EncounterScalingConfig back to hardcoded defaults before this
            # batch's opponents are scaled — silently misrepresenting actual
            # game balance in a tool whose entire purpose is to preview it.
            if not EncounterScalingConfig.objects.exists():
                seed_scaling_defaults()
            loadout = _loadout(params)

            for _ in range(params.iterations):
                if fights and time.monotonic() > stop_at:
                    break
                try:
                    with transaction.atomic():
                        fights.append(_run_one_iteration(params, loadout))
                        raise _IterationRollback
                except _IterationRollback:
                    # SQLite hands the next fight the same ids, and with them this fight's
                    # fatigue, unless its rows are forgotten.
                    forget_rows_after_rollback()

            raise _BatchRollback
    except _BatchRollback:
        pass
    finally:
        forget_rows_after_rollback()
        ResultChart.clear_cache()

    victories = sum(fight.outcome == EncounterOutcome.VICTORY for fight in fights)
    stalemates = sum(fight.outcome is None for fight in fights)
    round_counts = [fight.rounds for fight in fights]
    members = len(fights) * _party_size(params)

    return SimulationReport(
        params=params,
        iterations_run=len(fights),
        victories=victories,
        defeats=len(fights) - victories - stalemates,
        stalemates=stalemates,
        win_rate=victories / len(fights) if fights else 0.0,
        round_counts=round_counts,
        mean_rounds=statistics.fmean(round_counts) if round_counts else 0.0,
        opponent_max_health=fights[-1].opponent_max_health if fights else 0,
        median_damage_dealt=_median([lost for fight in fights for lost in fight.dealt]),
        median_damage_taken=_median([lost for fight in fights for lost in fight.taken]),
        down_rate=sum(fight.down for fight in fights) / members if members else 0.0,
        death_rate=sum(fight.dead for fight in fights) / members if members else 0.0,
    )


def knockouts_possible() -> bool:
    """Whether the rows a knockout reads are authored; without them no character goes down."""
    config = VitalsConsequenceConfig.objects.cached_singleton()
    return (
        config is not None
        and config.knockout_pool_id is not None
        and CheckType.objects.filter(
            name=ENDURANCE_CHECK_NAME, category__name=SURVIVABILITY_CHECK_CATEGORY
        ).exists()
    )


def _median(values: list[int]) -> float:
    return statistics.median(values) if values else 0.0


def _party_size(params: SimulationParams) -> int:
    """How many fight on the party's side: one in a duel."""
    return 1 if params.rival_id is not None else params.party_size


@dataclass(frozen=True)
class _Loadout:
    """The batch's catalog technique, vow and characters, read once; ``None`` for the defaults."""

    technique: Technique | None
    role: CovenantRole | None
    character: CharacterSheet | None
    rival: CharacterSheet | None


def _loadout(params: SimulationParams) -> _Loadout:
    """Fetch the params' technique, vow and characters once per batch (#4930)."""
    technique = (
        Technique.objects.get(pk=params.technique_id) if params.technique_id is not None else None
    )
    role = (
        CovenantRole.objects.get(pk=params.covenant_role_id)
        if params.covenant_role_id is not None
        else None
    )
    character, rival = (
        CharacterSheet.objects.get(pk=pk) if pk is not None else None
        for pk in (params.character_id, params.rival_id)
    )
    return _Loadout(technique=technique, role=role, character=character, rival=rival)


def _run_one_iteration(params: SimulationParams, loadout: _Loadout) -> _FightResult:
    """Run a single simulated combat to completion or the round cap.

    Its health readings are taken before the iteration's savepoint rolls back.
    """
    # FactoryBoy calls return model instances at runtime; ty sees the factory
    # class (factories.py is ty-excluded), hence the casts here and below.
    encounter = cast(
        "CombatEncounter",
        CombatEncounterFactory(
            room=None,
            # Knockouts, wounds, deaths and the aftermath are rolled from the scene's level.
            scene=SceneFactory(level=params.avg_level),
            encounter_type=(
                EncounterType.DUEL if loadout.rival is not None else EncounterType.PARTY_COMBAT
            ),
            risk_level=params.risk_level,
            status=RoundStatus.DECLARING,
            round_number=1,
        ),
    )
    party, rival = _seat_fighters(encounter, params, loadout)
    if rival is not None:
        # A duelist is struck, and loses health, through the mirror that stands for her body.
        enemies = [_make_mirror(encounter, rival)]
        bodies: list[CombatOpponent] | list[CharacterVitals] = [_make_mirror(encounter, party[0])]
    else:
        enemies = _build_opponents(encounter, params)
        bodies = [member.character_sheet.vitals for member in party]
    technique = loadout.technique
    if technique is None and loadout.character is None:
        technique = _build_basic_attack_technique()

    dealt: list[int] = []
    taken: list[int] = []
    outcome: str | None = None
    rounds_used = 0
    for round_index in range(params.round_cap):
        if round_index > 0:
            # begin_declaration_phase is the real round-advance seam (DoT
            # tick, engagement-ensure, pull expiry, etc.) — not a bare status
            # flip. Round 1 skips it: the encounter starts in DECLARING already.
            services.begin_declaration_phase(encounter)
            encounter.refresh_from_db()
        rounds_used = encounter.round_number

        target = next(enemy for enemy in enemies if enemy.status == OpponentStatus.ACTIVE)
        for participant in party:
            _declare_attack(participant, target, technique)
        _declare_other_side(encounter, rival, bodies)

        _resolve_and_measure(encounter, ((bodies, taken), (enemies, dealt)))

        _land_combo(target, params.combo_rate)

        encounter.refresh_from_db()
        if encounter.status == RoundStatus.COMPLETED:
            outcome = _party_outcome(encounter, party)
            break

    lost_duel = rival is not None and outcome == EncounterOutcome.DEFEAT
    return _FightResult(
        outcome=outcome,
        rounds=rounds_used,
        opponent_max_health=enemies[0].max_health,
        dealt=dealt,
        taken=taken,
        down=sum(lost_duel or not can_act(member.character_sheet) for member in party),
        dead=sum(is_dead(member.character_sheet) for member in party),
    )


def _declare_other_side(
    encounter: CombatEncounter,
    rival: CombatParticipant | None,
    bodies: Sequence[CombatOpponent | CharacterVitals],
) -> None:
    """Declare the round's attacks against the party: the rival's Strike and the NPCs' actions."""
    if rival is not None:
        _declare_attack(rival, cast("CombatOpponent", bodies[0]), None)
    # select_npc_actions is the production-grade opponent-AI selection
    # service (weighted random pick from the threat pool) and the only
    # creator of CombatOpponentAction rows; live-encounter wiring for it
    # has not been demonstrated. A passive opponent would make every run
    # an automatic victory and defeat the point of a win-rate simulator.
    services.select_npc_actions(encounter)


def _resolve_and_measure(
    encounter: CombatEncounter,
    sides: Sequence[tuple[Sequence[CombatOpponent | CharacterVitals], list[int]]],
) -> None:
    """Resolve the round, adding what each side lost to its list when it lost anything."""
    before = [_health(bodies) for bodies, _losses in sides]
    services.resolve_round(encounter)
    for health, (bodies, losses) in zip(before, sides, strict=True):
        if (lost := health - _health(bodies)) > 0:
            losses.append(lost)


def _party_outcome(encounter: CombatEncounter, party: list[CombatParticipant]) -> str:
    """How the finished fight went for the party: a duel is a victory for either winner."""
    lost_duel = (
        encounter.encounter_type == EncounterType.DUEL
        and encounter.duel_winner_id != party[0].character_sheet_id
    )
    return EncounterOutcome.DEFEAT if lost_duel else encounter.outcome


def _land_combo(target: CombatOpponent, combo_rate: float) -> None:
    """Move a boss's break bar as a landed combo would, ``combo_rate`` of the time.

    The party can't combo: it uses one attack.
    """
    if (
        target.break_bar_threshold <= 0
        or target.vulnerability_rounds_remaining
        or random.random() >= combo_rate  # noqa: S311
    ):
        return
    change = advance(
        target,
        "boss_break",
        "simulate",
        target.break_bar_current,
        facts={"maximum": target.break_bar_threshold},
    )
    target.break_bar_current = change.value
    if meter_keys.VULNERABILITY in change.effects:
        target.vulnerability_rounds_remaining = target.vulnerability_rounds
    target.save(update_fields=["break_bar_current", "vulnerability_rounds_remaining"])


def _health(bodies: Sequence[CombatOpponent | CharacterVitals]) -> int:
    """The health a side has left, read fresh."""
    for body in bodies:
        body.refresh_from_db()
    return sum(body.health for body in bodies)


def _declare_attack(
    participant: CombatParticipant, target: CombatOpponent, technique: Technique | None
) -> None:
    """Cast ``technique`` at ``target``, or Strike with the first weapon wielded."""
    if technique is not None:
        CombatRoundAction.objects.create(
            participant=participant,
            round_number=participant.encounter.round_number,
            focused_action=technique,
            focused_opponent_target=target,
        )
        return
    sheet = participant.character_sheet
    if can_act(sheet):
        declare_strike(participant, target, strike_weapon_options(sheet.character)[0].item_instance)


def _build_party(
    encounter: CombatEncounter, params: SimulationParams, loadout: _Loadout
) -> list[CombatParticipant]:
    """Create the party's locationless PC participants for *encounter*.

    With a vow, each member holds it as an engaged primary vow of one shared
    covenant, its thread at the member's level x 10, the level cap (#4930).
    """
    role = loadout.role
    covenant = (
        cast("Covenant", CovenantFactory(covenant_type=role.covenant_type))
        if role is not None
        else None
    )
    party: list[CombatParticipant] = []
    for _ in range(_party_size(params)):
        sheet = (
            _copy_fighter(loadout.character)
            if loadout.character is not None
            else _stand_in(params.avg_level)
        )
        if role is not None and covenant is not None:
            level = get_character_path_level(sheet.character)
            engage_vow_with_thread(sheet, role, covenant=covenant, thread_level=level * 10)
        party.append(_seat(encounter, sheet))
    return party


def _seat_fighters(
    encounter: CombatEncounter, params: SimulationParams, loadout: _Loadout
) -> tuple[list[CombatParticipant], CombatParticipant | None]:
    """The party, and the rival in a duel.

    Equal speeds act in the order seated, so a coin decides which duelist is seated first.
    """
    if loadout.rival is None:
        return _build_party(encounter, params, loadout), None
    if random.random() < 0.5:  # noqa: PLR2004, S311
        rival = _seat(encounter, _copy_fighter(loadout.rival))
        return _build_party(encounter, params, loadout), rival
    party = _build_party(encounter, params, loadout)
    return party, _seat(encounter, _copy_fighter(loadout.rival))


def _seat(encounter: CombatEncounter, sheet: CharacterSheet) -> CombatParticipant:
    """``sheet`` seated as a live fight seats a fighter, with the anima one needs."""
    CharacterAnimaFactory(character=sheet, current=_PC_ANIMA, maximum=_PC_ANIMA)
    return services.add_participant(encounter, sheet)


def _make_vitals(sheet: CharacterSheet, health: int) -> None:
    CharacterVitals.objects.create(
        character_sheet=sheet, health=health, max_health=health, base_max_health=health
    )


def _stand_in(level: int) -> CharacterSheet:
    """A character of ``level`` with no stats, skills or gear."""
    sheet = cast("CharacterSheet", CharacterSheetFactory())
    CharacterClassLevelFactory(character=sheet, level=level, is_primary=True)
    _make_vitals(sheet, _PC_HEALTH)
    return sheet


def _copy_fighter(source: CharacterSheet) -> CharacterSheet:
    """A fresh character with ``source``'s stats, skills, level, Path, style, worn gear,
    techniques, threads and conditions, at full health.

    What is attached to an item is not copied, nor anything a real covenant gives.
    """
    sheet = cast("CharacterSheet", CharacterSheetFactory(combat_style=source.combat_style))
    vitals = source.vitals_or_none
    _make_vitals(sheet, vitals.max_health if vitals is not None else _PC_HEALTH)
    for model in (CharacterTraitValue, CharacterSpecializationValue, CharacterClassLevel):
        for row in model.objects.filter(character=source):
            _copy_row(row, character=sheet)
    # Only the current Path: a copied row is dated now, so a past one could become the latest.
    current = source.path_history.order_by("-selected_at").first()
    if current is not None:
        _copy_row(current, character=sheet)
    # An item worn on two body regions has two rows, and stays one item.
    items: dict[int, ItemInstance] = {}
    for worn in EquippedItem.objects.filter(character=source).select_related("item_instance"):
        if worn.item_instance_id not in items:
            items[worn.item_instance_id] = _copy_row(
                worn.item_instance, holder_character_sheet=sheet, game_object=None
            )
        _copy_row(worn, character=sheet, item_instance=items[worn.item_instance_id])
    _copy_magic(source, sheet)
    # The game gives the copy the conditions of the perks on its own threads.
    from_perks = set(
        ThreadPerkHolding.objects.filter(thread__owner=source).values_list(
            "perk__condition_template", flat=True
        )
    )
    sync_thread_perks(sheet)
    for condition in source.character.conditions.active():
        if condition.condition_id in from_perks:
            continue
        _copy_row(
            condition,
            target=sheet.character,
            source_character=_caster_of(condition, source, sheet),
            source_item=items.get(condition.source_item_id),
        )
    return sheet


def _caster_of(
    condition: ConditionInstance, source: CharacterSheet, sheet: CharacterSheet
) -> ObjectDB | None:
    """Who cast ``condition`` on the copy ``sheet``: she did, a stand-in did, or nobody.

    Whoever cast it pays its upkeep, so a stand-in with anima pays for what someone else cast.
    """
    if condition.source_character_id is None:
        return None
    if condition.source_character_id == source.pk:
        return sheet.character
    caster = _stand_in(get_character_path_level(sheet.character))
    CharacterAnimaFactory(character=caster, current=_PC_ANIMA, maximum=_PC_ANIMA)
    return caster.character


def _copy_magic(source: CharacterSheet, sheet: CharacterSheet) -> None:
    """Give ``sheet`` the techniques and threads ``source`` has, without a real covenant's.

    The vow picked for the simulation makes its own thread.
    """
    for known in CharacterTechnique.objects.filter(character=source, role_source__isnull=True):
        _copy_row(known, character=sheet)
    threads = Thread.objects.filter(owner=source, retired_at__isnull=True).exclude(
        target_kind=TargetKind.COVENANT_ROLE
    )
    copies = {thread.pk: _copy_row(thread, owner=sheet) for thread in threads}
    for model in (ThreadResonance, ThreadPerkHolding):
        for row in model.objects.filter(thread_id__in=copies):
            _copy_row(row, thread=copies[row.thread_id])


def _copy_row[RowT: models.Model](row: RowT, **changes: object) -> RowT:
    """A new saved row with ``row``'s values, except its key and ``changes``."""
    values = {
        field.name: getattr(row, field.name)
        for field in row._meta.concrete_fields  # noqa: SLF001 - Django's documented field API
        if not field.primary_key
    }
    copy = type(row)(**(values | changes))
    copy.save()
    return copy


def _build_opponents(encounter: CombatEncounter, params: SimulationParams) -> list[CombatOpponent]:
    """Add ``params.opponents`` enemies as a live fight does, scaled to the seated party."""
    pool = cast("ThreatPool", ThreatPoolFactory())
    ThreatPoolEntryFactory(pool=pool)
    return [
        services.add_opponent(
            encounter,
            name=f"Enemy {number}",
            tier=params.tier,
            threat_pool=pool,
            level=params.avg_level,
            # With no room the service has nowhere to make a body, so it is handed one.
            existing_objectdb=create_object(CombatNPC, key=f"Enemy {number}", nohome=True),
        )
        for number in range(1, params.opponents + 1)
    ]


def _build_basic_attack_technique() -> Technique:
    """Create a minimal combat-ready technique for the party's basic attack.

    Mirrors the minimal recipe in ``test_clash_round_integration.py``: a bare
    ``ActionTemplate`` (auto-creates its own ``CheckType``) plus a Technique
    with an auto-seeded damage profile (from ``EffectType.base_power``) — real
    dice, real damage math, nothing hand-rolled.
    """
    return cast(
        "Technique",
        TechniqueFactory(
            anima_cost=_BASIC_ATTACK_ANIMA_COST,
            action_template=ActionTemplateFactory(),
        ),
    )
