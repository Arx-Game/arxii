"""Battle lifecycle actions (#1592).

GM verbs (target_type=AREA, costs_turn=False) gate on being the scene GM or staff.
Player verb (target_type=SELF) gates on having an active BattleParticipant.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from evennia.utils.utils import iter_to_str

from actions.base import Action
from actions.definitions import battle_shapes
from actions.definitions.battle_shapes import BattleAimShape, staging_battle
from actions.definitions.beat_routing import resolve_routed_beat
from actions.inputs.kinds import Choice, Flag, IdUnder, InputKind, Number, Record, Target, Text
from actions.inputs.shapes import KnownTechnique, RealPerson
from actions.prerequisites import MinimumGMLevelPrerequisite, Prerequisite
from actions.types import ActionContext, ActionResult, PersonInput, TargetType
from commands.utils.gm_resolution import resolve_account_or_none
from world.battles.constants import BattleSideRole
from world.combat.constants import RiskLevel
from world.gm.constants import GMLevel

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.battles.models import Battle
    from world.stories.models import Beat


_NO_ACTIVE_BATTLE = "There is no active battle here."
_NO_GM_PERMISSION = "Only the battle's GM or staff can do that."
_NO_CHARACTER_SHEET = "You have no character sheet."
_NOT_IN_BATTLE = "You are not an active participant in a battle."
_NO_BATTLE_STAGED = "You have no battle staged."
_NO_BEAT_PERMISSION = "Only that beat's story Lead GM or staff may route a battle onto it."


def _active_battle_in_room(actor: ObjectDB) -> Battle | None:
    """Return the newest non-concluded active Battle in *actor*'s room."""
    from world.battles.constants import BattleOutcome  # noqa: PLC0415
    from world.battles.models import Battle  # noqa: PLC0415

    room = actor.location
    if room is None:
        return None
    return (
        Battle.objects.filter(
            scene__location_id=room.pk,
            scene__is_active=True,
            outcome=BattleOutcome.UNRESOLVED,
        )
        .select_related("scene")
        .order_by("-created_at")
        .first()
    )


def _resolve_optional_routed_beat(
    actor: ObjectDB, kwargs: dict[str, Any]
) -> tuple[Beat | None, ActionResult | None]:
    """Adapt ``resolve_routed_beat`` to the optional-``beat_id``-kwarg convention (#3559).

    Returns ``(beat, None)`` when no ``beat_id`` was given or it resolved and
    the actor may route onto it; returns ``(None, error_result)`` otherwise.
    """
    beat_id = kwargs.get("beat_id")
    if beat_id is None:
        return None, None
    resolved = resolve_routed_beat(actor, beat_id, permission_denied_message=_NO_BEAT_PERMISSION)
    if isinstance(resolved, str):
        return None, ActionResult(success=False, message=resolved)
    return resolved, None


def _actor_may_gm_battle(actor: ObjectDB, battle: Battle) -> bool:
    """True when *actor* is staff or the GM of *battle*'s scene."""
    account = resolve_account_or_none(actor)
    if account is None:
        return False
    if account.is_staff:
        return True
    return battle.scene.is_gm(account)


def _active_battle_for_gm(
    actor: ObjectDB,
) -> tuple[Battle | None, ActionResult | None]:
    """Return the active battle in *actor*'s room with GM permission checked."""
    battle = _active_battle_in_room(actor)
    if battle is None:
        return None, ActionResult(success=False, message=_NO_ACTIVE_BATTLE)
    if not _actor_may_gm_battle(actor, battle):
        return battle, ActionResult(success=False, message=_NO_GM_PERMISSION)
    return battle, None


@dataclass
class BeginBattleRoundAction(Action):
    """Open a new DECLARING round for the active battle (GM only)."""

    key: str = "begin_battle_round"
    name: str = "Begin Battle Round"
    icon: str = "play-circle"
    category: str = "battle"
    target_type: TargetType = TargetType.AREA
    costs_turn: bool = False

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.battles.exceptions import BattleError  # noqa: PLC0415
        from world.battles.services import begin_battle_round  # noqa: PLC0415

        battle, error = _active_battle_for_gm(actor)
        if error:
            return error

        try:
            battle_round = begin_battle_round(battle=battle)
        except BattleError as exc:
            return ActionResult(success=False, message=exc.user_message)

        return ActionResult(
            success=True,
            message=f"Round {battle_round.round_number} begins — declarations are open.",
        )


@dataclass
class ResolveBattleRoundAction(Action):
    """Resolve the current round of the active battle (GM only)."""

    key: str = "resolve_battle_round"
    name: str = "Resolve Battle Round"
    icon: str = "fast-forward"
    category: str = "battle"
    target_type: TargetType = TargetType.AREA
    costs_turn: bool = False

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.battles.exceptions import BattleError  # noqa: PLC0415
        from world.battles.resolution import resolve_battle_round  # noqa: PLC0415
        from world.battles.services import check_victory, conclude_battle  # noqa: PLC0415

        battle, error = _active_battle_for_gm(actor)
        if error:
            return error

        battle_round = battle.current_round
        if battle_round is None:
            return ActionResult(
                success=False,
                message="There is no active round to resolve.",
            )

        try:
            resolve_battle_round(battle_round=battle_round)
        except BattleError as exc:
            return ActionResult(success=False, message=exc.user_message)

        # Refresh and check victory after resolution.
        battle.refresh_from_db()
        outcome = check_victory(battle=battle)
        if outcome is not None:
            conclude_battle(battle=battle, outcome=outcome)
            return ActionResult(
                success=True,
                message=f"The round resolves. The battle concludes: {outcome}.",
            )

        return ActionResult(success=True, message="The round resolves.")


@dataclass
class ConcludeBattleAction(Action):
    """Force-conclude the active battle (GM only).

    Derives the outcome from the natural win condition first, then the timer
    rule, then defaults to DEFENDER_MARGINAL when neither applies.

    Note: When neither condition fires ("defenders hold" fallback), the outcome
    is DEFENDER_MARGINAL regardless of VP totals — check VP via check_victory first
    if a more precise outcome is needed before calling this action.
    """

    key: str = "conclude_battle"
    name: str = "Conclude Battle"
    icon: str = "stop-circle"
    category: str = "battle"
    target_type: TargetType = TargetType.AREA
    costs_turn: bool = False

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.battles.constants import BattleOutcome  # noqa: PLC0415
        from world.battles.services import (  # noqa: PLC0415
            check_victory,
            conclude_battle,
            maybe_conclude_on_timer,
        )

        battle, error = _active_battle_for_gm(actor)
        if error:
            return error

        # 1. Natural win condition.
        outcome = check_victory(battle=battle)
        if outcome is not None:
            conclude_battle(battle=battle, outcome=outcome)
        else:
            # 2. Timer rule (also calls conclude_battle internally if it fires).
            outcome = maybe_conclude_on_timer(battle=battle)
            if outcome is None:
                # 3. GM force: defenders hold by default.
                outcome = BattleOutcome.DEFENDER_MARGINAL
                conclude_battle(battle=battle, outcome=outcome)

        return ActionResult(
            success=True,
            message=f"The battle concludes: {outcome}.",
        )


@dataclass
class DeclareBattleActionAction(Action):
    """Declare a battle action (any BattleActionKind) for the current round.

    Typed, the kind and its target are one phrase (``aim``: ``strike side``, ``repel place
    North Gate``, ``move Pike Guard to Ridge``). The web names the kind and each target with
    ``action_kind``, ``scope`` and the ``target_*`` kwargs, and sends the technique's id.
    """

    key: str = "declare_battle_action"
    name: str = "Declare Battle Action"
    icon: str = "sword"
    category: str = "battle"
    target_type: TargetType = TargetType.SELF
    costs_turn: bool = False

    inputs: ClassVar[dict[str, InputKind]] = {
        "aim": Record(BattleAimShape(), optional=True),
        "technique": Record(
            KnownTechnique(), kwarg_for_web="technique_id", wire=IdUnder("technique_id")
        ),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

        from world.battles.constants import (  # noqa: PLC0415
            BattleActionKind,
            BattleActionScope,
            BattleParticipantStatus,
        )
        from world.battles.exceptions import BattleError  # noqa: PLC0415
        from world.battles.models import BattleParticipant  # noqa: PLC0415
        from world.battles.services import declare_battle_action  # noqa: PLC0415
        from world.magic.models import Technique  # noqa: PLC0415

        # Resolve the actor's CharacterSheet via the reverse OneToOne accessor.
        try:
            sheet = actor.sheet_data
        except ObjectDoesNotExist:
            return ActionResult(success=False, message=_NO_CHARACTER_SHEET)

        # Find the character's active BattleParticipant.
        participant = (
            BattleParticipant.objects.filter(
                character_sheet=sheet,
                status=BattleParticipantStatus.ACTIVE,
                battle__scene__is_active=True,
            )
            .select_related("battle")
            .order_by("-battle__created_at")
            .first()
        )
        if participant is None:
            return ActionResult(success=False, message=_NOT_IN_BATTLE)

        technique_id = kwargs.get("technique_id")
        try:
            technique = Technique.objects.get(pk=technique_id)
        except Technique.DoesNotExist:
            return ActionResult(success=False, message="Technique not found.")

        aim = kwargs.get("aim")
        if isinstance(aim, battle_shapes.BattleAim):
            kwargs = {**kwargs, **aim.kwargs()}
        action_kind = kwargs.get("action_kind", BattleActionKind.STRIKE)
        target_unit = kwargs.get("target_unit")
        target_ally = kwargs.get("target_ally")
        scope = kwargs.get("scope", BattleActionScope.UNIT)
        target_place = kwargs.get("target_place")
        target_side = kwargs.get("target_side")
        target_fortification = kwargs.get("target_fortification")
        reposition_dx = kwargs.get("reposition_dx")
        reposition_dy = kwargs.get("reposition_dy")

        try:
            decl = declare_battle_action(
                participant=participant,
                action_kind=action_kind,
                technique=technique,
                target_unit=target_unit,
                target_ally=target_ally,
                scope=scope,
                target_place=target_place,
                target_side=target_side,
                target_fortification=target_fortification,
                reposition_dx=reposition_dx,
                reposition_dy=reposition_dy,
            )
        except BattleError as exc:
            return ActionResult(success=False, message=exc.user_message)

        kind_label = dict(BattleActionKind.choices).get(action_kind, action_kind)
        return ActionResult(
            success=True,
            message=f"You declare: {kind_label} ({technique.name}).",
            data={"declaration_id": decl.pk},
        )


@dataclass
class ChallengeChampionDuelAction(Action):
    """Issue a Champion duel at a BattlePlace against a named boss (#1710).

    The request names the front, the boss and the boss's threat pool. The boss's numbers are
    the game's own (``open_champion_duel``, #5729).
    """

    # Typed, ``duel <front> vs <boss name> pool=<threat pool>``; the web sends the same ``boss``
    # and the pool's id. A boss with no pool has no attack, so the body refuses that and names
    # the pools, which a typed line cannot see otherwise.
    inputs: ClassVar[dict[str, InputKind]] = {
        "place": Record(
            battle_shapes.my_front(),
            kwarg_for_web="battle_place_id",
            wire=IdUnder("battle_place_id"),
        ),
        "boss": Text(optional=True),
        "pool": Record(
            battle_shapes.threat_pool(),
            optional=True,
            kwarg_for_web="threat_pool_id",
            wire=IdUnder("threat_pool_id"),
        ),
    }

    key: str = "challenge_champion_duel"
    name: str = "Challenge Champion Duel"
    icon: str = "shield-alt"
    category: str = "battle"
    target_type: TargetType = TargetType.AREA
    costs_turn: bool = False

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

        from world.battles.exceptions import BattleError  # noqa: PLC0415
        from world.battles.models import BattleParticipant, BattlePlace  # noqa: PLC0415
        from world.battles.services import open_champion_duel  # noqa: PLC0415
        from world.combat.models import OpponentTierTemplate, ThreatPool  # noqa: PLC0415

        try:
            sheet = actor.sheet_data
        except ObjectDoesNotExist:
            return ActionResult(success=False, message=_NO_CHARACTER_SHEET)

        battle_place_id = kwargs.get("battle_place_id")
        try:
            battle_place = BattlePlace.objects.select_related("battle__scene").get(
                pk=battle_place_id
            )
        except BattlePlace.DoesNotExist:
            return ActionResult(success=False, message="No such battle front.")

        participant = BattleParticipant.objects.filter(
            battle=battle_place.battle, character_sheet=sheet
        ).first()
        if participant is None:
            return ActionResult(success=False, message=_NOT_IN_BATTLE)

        boss = str(kwargs.get("boss") or "").strip()
        if not boss:
            return ActionResult(success=False, message="Name the enemy to challenge.")
        # A pool that staff have not given an attack yet is as good as none.
        armed = ThreatPool.objects.filter(entries__isnull=False).distinct()
        threat_pool = armed.filter(pk=kwargs.get("threat_pool_id")).first()
        if threat_pool is None:
            pools = iter_to_str(
                armed.order_by("name").values_list("name", flat=True), endsep=", and"
            )
            return ActionResult(
                success=False,
                message=f"Name what the enemy fights with. Threat pools: {pools or 'none'}.",
            )

        try:
            enc = open_champion_duel(
                battle_place=battle_place,
                challenger_participant=participant,
                opponent_name=boss,
                threat_pool=threat_pool,
            )
        except BattleError as exc:
            return ActionResult(success=False, message=exc.user_message)
        except (OpponentTierTemplate.DoesNotExist, ValueError):
            # No authored numbers for the tier, or no room to stand the enemy in.
            return ActionResult(
                success=False,
                message="The duel could not be opened. Tell staff this battle needs setup.",
            )

        return ActionResult(
            success=True,
            message=f"You challenge the boss of {battle_place.name} to single combat!",
            data={"encounter_id": enc.pk},
        )


@dataclass
class OpenPlaceEncounterAction(Action):
    """Open a general party encounter at a BattlePlace (#2008).

    GM verb, battle-scoped — re-verifies ``_actor_may_gm_battle`` (mirrors
    ``EnlistBattleParticipantAction``). Thin wrapper over
    ``world.battles.services.open_place_encounter``.
    """

    inputs: ClassVar[dict[str, InputKind]] = {
        "place": Record(
            battle_shapes.run_front(),
            kwarg_for_web="battle_place_id",
            wire=IdUnder("battle_place_id"),
        ),
    }

    key: str = "open_place_encounter"
    name: str = "Open Front Encounter"
    icon: str = "swords"
    category: str = "battle"
    target_type: TargetType = TargetType.AREA
    costs_turn: bool = False

    def get_prerequisites(self) -> list[Prerequisite]:
        return [MinimumGMLevelPrerequisite(GMLevel.JUNIOR)]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.battles.exceptions import BattleError  # noqa: PLC0415
        from world.battles.models import BattlePlace  # noqa: PLC0415
        from world.battles.services import open_place_encounter  # noqa: PLC0415

        battle_place_id = kwargs.get("battle_place_id")
        try:
            battle_place = BattlePlace.objects.select_related("battle__scene").get(
                pk=battle_place_id
            )
        except (BattlePlace.DoesNotExist, TypeError, ValueError):
            return ActionResult(success=False, message=_NO_SUCH_PLACE)

        if not _actor_may_gm_battle(actor, battle_place.battle):
            return ActionResult(success=False, message=_NO_GM_PERMISSION)

        try:
            enc = open_place_encounter(battle_place=battle_place)
        except BattleError as exc:
            return ActionResult(success=False, message=exc.user_message)

        return ActionResult(
            success=True,
            message=f"You open a fight at {battle_place.name}!",
            data={"encounter_id": enc.pk},
        )


@dataclass
class JoinPlaceEncounterAction(Action):
    """Join a party encounter open at a stationed BattlePlace (#2008).

    Player verb (unlike the GM-gated ``OpenPlaceEncounterAction``). Enforces that
    the actor's ``BattleParticipant`` is actually stationed at the target place —
    ``world.combat.services.join_encounter`` has no such check (ADR-0010: battles
    depends on combat, never the reverse, so the stationing check can't live
    there).
    """

    inputs: ClassVar[dict[str, InputKind]] = {
        "place": Record(
            battle_shapes.my_front(),
            kwarg_for_web="battle_place_id",
            wire=IdUnder("battle_place_id"),
        ),
    }

    key: str = "join_place_encounter"
    name: str = "Join Front Encounter"
    icon: str = "swords"
    category: str = "battle"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

        from world.battles.constants import BattleParticipantStatus  # noqa: PLC0415
        from world.battles.models import BattleParticipant, BattlePlace  # noqa: PLC0415
        from world.combat.beat_wiring import activate_stakes_for_scene  # noqa: PLC0415
        from world.combat.constants import EncounterType  # noqa: PLC0415
        from world.combat.services import join_encounter  # noqa: PLC0415

        try:
            sheet = actor.sheet_data
        except ObjectDoesNotExist:
            return ActionResult(success=False, message=_NO_CHARACTER_SHEET)

        battle_place_id = kwargs.get("battle_place_id")
        try:
            battle_place = BattlePlace.objects.select_related("battle", "combat_encounter").get(
                pk=battle_place_id
            )
        except (BattlePlace.DoesNotExist, TypeError, ValueError):
            return ActionResult(success=False, message=_NO_SUCH_PLACE)

        if battle_place.combat_encounter_id is None:
            return ActionResult(success=False, message="No encounter is open at that front.")
        if battle_place.combat_encounter.encounter_type != EncounterType.PARTY_COMBAT:
            return ActionResult(
                success=False, message="The fight at this front is not open for others to join."
            )

        participant = BattleParticipant.objects.filter(
            battle=battle_place.battle,
            character_sheet=sheet,
            status=BattleParticipantStatus.ACTIVE,
        ).first()
        if participant is None:
            return ActionResult(success=False, message=_NOT_IN_BATTLE)
        if participant.place_id != battle_place.id:
            return ActionResult(success=False, message="You aren't stationed at that front.")

        encounter = battle_place.combat_encounter
        try:
            join_encounter(encounter, sheet)
        except ValueError as exc:
            return ActionResult(success=False, message=str(exc))

        activate_stakes_for_scene(encounter.scene, [sheet])

        return ActionResult(
            success=True,
            message=f"You join the fight at {battle_place.name}!",
            data={"encounter_id": encounter.pk},
        )


# ---------------------------------------------------------------------------
# #2010 — GM battle staging: JUNIOR-gated REGISTRY actions turning a catalog
# pick (BattleMapBlueprint/BattleUnitTemplate) into a live Battle. Unlike the
# room-scoped GM verbs above (target_type=AREA, "the active battle here"),
# these five are target_type=SELF and kwargs-driven on explicit ids -- a GM
# builds a battle via kwargs rather than by standing over it. Battles remain
# location-less at the service layer by default (ADR-0081); CreateBattleAction
# binds the new battle's backing Scene to the staging GM's current room
# (``stage_battle(location=actor.location)``) so it is immediately reachable
# by the room-scoped verbs above via ``_active_battle_in_room``.
# ---------------------------------------------------------------------------

_NO_SUCH_BATTLE = "No such battle."


def _battle_id(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
    kwargs: dict[str, Any],
) -> object | None:
    """The battle a staging verb acts on: the one the web names, else the battle the actor
    staged last (typed lines never name it)."""
    if kwargs.get("battle_id") is not None:
        return kwargs["battle_id"]
    staged = staging_battle(actor)
    return None if staged is None else staged.pk


_NO_SUCH_BLUEPRINT = "No such active battle-map blueprint."
_NO_SUCH_STORY = "No such story."
_NO_SUCH_REGION = "No such region."


def _resolve_optional_fk(model, pk, missing_message: str, **filters):
    """Resolve an optional FK by pk, returning ``(instance, error)`` with exactly one set.

    A missing pk is not an error: the caller simply gets ``(None, None)``. TypeError and
    ValueError are folded in with DoesNotExist because the pk arrives off a payload and
    may not even be an integer.
    """
    if pk is None:
        return None, None
    try:
        return model.objects.get(pk=pk, **filters), None
    except (model.DoesNotExist, TypeError, ValueError):
        return None, ActionResult(success=False, message=missing_message)


_NO_SUCH_TEMPLATE = "No such active battle-unit template."
_NO_SUCH_SIDE = "No such side on this battle."
_NO_SUCH_PLACE = "No such place on this battle."


def _format_catalog_row(pk: int, name: str, description: str) -> str:
    snippet = (description or "").strip()
    row = f"[{pk}] {name}"
    return f"{row} -- {snippet}" if snippet else row


@dataclass
class CreateBattleAction(Action):
    """Create a new Battle, optionally staged from a catalog blueprint (#2010).

    JUNIOR-trust GM verb -- the entry point of the staging pipeline. Wraps
    ``world.battles.staging.stage_battle``; when ``blueprint_id`` is given, the
    blueprint's places/fortifications are cloned onto the new battle in the same
    call. Also grants the creating account ``is_gm`` on the battle's backing
    Scene (unrelated to a room -- see the module-level note above) so the later
    battle-scoped actions' ``_actor_may_gm_battle`` recognizes this GM as the
    battle's own, not merely staff.

    ``blueprint_id``, when given, is resolved against ``is_active=True`` only --
    mirroring ``InvokeCatalogCheckAction``'s ``CheckType`` resolution
    (``gm_adjudication.py``): a catalog row retired from the browsing surface
    stays unreachable by id too, not just hidden from search.
    """

    # ``map`` is the blueprint to stage at creation; the web sends its id as ``blueprint_id``.
    inputs: ClassVar[dict[str, InputKind]] = {
        "name": Text(),
        "risk_level": Choice(RiskLevel, optional=True, label="risk"),
        "map": Record(
            battle_shapes.blueprint(),
            optional=True,
            kwarg_for_web="blueprint_id",
            wire=IdUnder("blueprint_id"),
        ),
    }

    key: str = "create_battle"
    name: str = "Create Battle"
    icon: str = "flag"
    category: str = "battle"
    target_type: TargetType = TargetType.SELF

    def get_prerequisites(self) -> list[Prerequisite]:
        return [MinimumGMLevelPrerequisite(GMLevel.JUNIOR)]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from django.db import transaction  # noqa: PLC0415

        from world.areas.models import Area  # noqa: PLC0415
        from world.battles.exceptions import BattleStagingError  # noqa: PLC0415
        from world.battles.models import BattleMapBlueprint  # noqa: PLC0415
        from world.battles.staging import stage_battle  # noqa: PLC0415
        from world.scenes.models import SceneParticipation  # noqa: PLC0415
        from world.stories.models import Story  # noqa: PLC0415

        name = str(kwargs.get("name") or "").strip()
        if not name:
            return ActionResult(success=False, message="Name the battle.")

        risk_level = kwargs.get("risk_level") or RiskLevel.LOW
        if risk_level not in RiskLevel.values:
            return ActionResult(
                success=False,
                message="Pick a risk level: " + ", ".join(RiskLevel.values) + ".",
            )

        blueprint, error = _resolve_optional_fk(
            BattleMapBlueprint, kwargs.get("blueprint_id"), _NO_SUCH_BLUEPRINT, is_active=True
        )
        if error is not None:
            return error

        campaign_story, error = _resolve_optional_fk(
            Story, kwargs.get("campaign_story_id"), _NO_SUCH_STORY
        )
        if error is not None:
            return error

        region, error = _resolve_optional_fk(Area, kwargs.get("region_id"), _NO_SUCH_REGION)
        if error is not None:
            return error

        beat, beat_error = _resolve_optional_routed_beat(actor, kwargs)
        if beat_error is not None:
            return beat_error

        try:
            with transaction.atomic():
                battle = stage_battle(
                    name=name,
                    risk_level=risk_level,
                    blueprint=blueprint,
                    campaign_story=campaign_story,
                    region=region,
                    location=actor.location,
                )
                if beat is not None:
                    battle.story_beat = beat
                    battle.save(update_fields=["story_beat"])

                account = resolve_account_or_none(actor)
                if account is not None:
                    SceneParticipation.objects.update_or_create(
                        scene=battle.scene,
                        account=account,
                        defaults={"is_gm": True},
                    )
        except BattleStagingError as exc:
            return ActionResult(success=False, message=exc.user_message)

        return ActionResult(
            success=True,
            message=f"Battle '{battle.name}' created.",
            data={"battle_id": battle.pk, "scene_id": battle.scene_id},
        )


@dataclass
class StageBattleMapAction(Action):
    """Clone a catalog BattleMapBlueprint's places/fortifications onto a Battle (#2010).

    JUNIOR-trust GM verb, battle-scoped -- re-verifies ``_actor_may_gm_battle``
    in ``execute`` since ``MinimumGMLevelPrerequisite`` alone only proves
    general JUNIOR+ trust, not standing over *this* battle. A JUNIOR GM who
    isn't staff and isn't this battle's own GM must not restage someone else's
    battle. Wraps ``world.battles.staging.instantiate_battle_blueprint``.
    """

    inputs: ClassVar[dict[str, InputKind]] = {
        "blueprint": Record(
            battle_shapes.blueprint(), kwarg_for_web="blueprint_id", wire=IdUnder("blueprint_id")
        ),
        "replace": Flag(),
    }

    key: str = "stage_battle_map"
    name: str = "Stage Battle Map"
    icon: str = "map"
    category: str = "battle"
    target_type: TargetType = TargetType.SELF

    def get_prerequisites(self) -> list[Prerequisite]:
        return [MinimumGMLevelPrerequisite(GMLevel.JUNIOR)]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.battles.exceptions import BattleStagingError  # noqa: PLC0415
        from world.battles.models import Battle, BattleMapBlueprint  # noqa: PLC0415
        from world.battles.staging import instantiate_battle_blueprint  # noqa: PLC0415

        battle_id = _battle_id(actor, kwargs)
        if battle_id is None:
            return ActionResult(success=False, message=_NO_BATTLE_STAGED)
        try:
            battle = Battle.objects.select_related("scene").get(pk=battle_id)
        except (Battle.DoesNotExist, TypeError, ValueError):
            return ActionResult(success=False, message=_NO_SUCH_BATTLE)

        if not _actor_may_gm_battle(actor, battle):
            return ActionResult(success=False, message=_NO_GM_PERMISSION)

        blueprint_id = kwargs.get("blueprint_id")
        try:
            blueprint = BattleMapBlueprint.objects.get(pk=blueprint_id, is_active=True)
        except (BattleMapBlueprint.DoesNotExist, TypeError, ValueError):
            return ActionResult(success=False, message=_NO_SUCH_BLUEPRINT)

        replace = bool(kwargs.get("replace", False))

        try:
            places = instantiate_battle_blueprint(blueprint, battle, replace=replace)
        except BattleStagingError as exc:
            return ActionResult(success=False, message=exc.user_message)

        return ActionResult(
            success=True,
            message=f"Staged {len(places)} place(s) from '{blueprint.name}'.",
            data={"place_ids": [place.pk for place in places]},
        )


@dataclass
class SpawnBattleUnitsAction(Action):
    """Spawn one or more BattleUnits from a catalog BattleUnitTemplate (#2010).

    JUNIOR-trust GM verb, battle-scoped -- re-verifies ``_actor_may_gm_battle``
    (see ``StageBattleMapAction``). Wraps
    ``world.battles.staging.spawn_units_from_template``; ``count`` is clamped
    server-side to ``MAX_TEMPLATE_SPAWN`` by that service.
    """

    # The side is typed as its role (``side=attacker``) in the staging battle; the web sends
    # ``side_id``.
    inputs: ClassVar[dict[str, InputKind]] = {
        "template": Record(
            battle_shapes.template(), kwarg_for_web="template_id", wire=IdUnder("template_id")
        ),
        "place": Record(
            battle_shapes.run_front(),
            optional=True,
            kwarg_for_web="place_id",
            wire=IdUnder("place_id"),
        ),
        "side": Choice(BattleSideRole, optional=True),
        "count": Number(minimum=1, optional=True),
    }

    key: str = "spawn_battle_units"
    name: str = "Spawn Battle Units"
    icon: str = "users"
    category: str = "battle"
    target_type: TargetType = TargetType.SELF

    def get_prerequisites(self) -> list[Prerequisite]:
        return [MinimumGMLevelPrerequisite(GMLevel.JUNIOR)]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.battles.models import (  # noqa: PLC0415
            Battle,
            BattlePlace,
            BattleSide,
            BattleUnitTemplate,
        )
        from world.battles.staging import spawn_units_from_template  # noqa: PLC0415

        battle_id = _battle_id(actor, kwargs)
        if battle_id is None:
            return ActionResult(success=False, message=_NO_BATTLE_STAGED)
        try:
            battle = Battle.objects.select_related("scene").get(pk=battle_id)
        except (Battle.DoesNotExist, TypeError, ValueError):
            return ActionResult(success=False, message=_NO_SUCH_BATTLE)

        if not _actor_may_gm_battle(actor, battle):
            return ActionResult(success=False, message=_NO_GM_PERMISSION)

        template_id = kwargs.get("template_id")
        try:
            template = BattleUnitTemplate.objects.get(pk=template_id, is_active=True)
        except (BattleUnitTemplate.DoesNotExist, TypeError, ValueError):
            return ActionResult(success=False, message=_NO_SUCH_TEMPLATE)

        side_id = kwargs.get("side_id")
        side_filter = {"pk": side_id} if side_id is not None else {"role": kwargs.get("side")}
        try:
            side = BattleSide.objects.get(battle=battle, **side_filter)
        except (BattleSide.DoesNotExist, TypeError, ValueError):
            return ActionResult(success=False, message=_NO_SUCH_SIDE)

        place = None
        place_id = kwargs.get("place_id")
        if place_id is not None:
            try:
                place = BattlePlace.objects.get(pk=place_id, battle=battle)
            except (BattlePlace.DoesNotExist, TypeError, ValueError):
                return ActionResult(success=False, message=_NO_SUCH_PLACE)

        try:
            count = int(kwargs.get("count") or 1)
        except (TypeError, ValueError):
            return ActionResult(success=False, message="Give a valid count.")

        units = spawn_units_from_template(
            template, battle=battle, side=side, place=place, count=count
        )

        return ActionResult(
            success=True,
            message=f"Spawned {len(units)} unit(s) from '{template.name}'.",
            data={"unit_ids": [unit.pk for unit in units]},
        )


@dataclass
class EnlistBattleParticipantAction(Action):
    """Enlist a player character in a Battle on one side (#2010).

    JUNIOR-trust GM verb, battle-scoped -- re-verifies ``_actor_may_gm_battle``
    (see ``StageBattleMapAction``). Thin wrapper over
    ``world.battles.services.enlist_participant``; pre-checks for an existing
    ``BattleParticipant`` row rather than surfacing the
    ``unique_battle_participant`` constraint's IntegrityError.
    """

    # Typed, ``enlist <character>=<side>[, <front>]``: the character as a GM tool names one, the
    # side by its role. The web sends ``character_sheet_id``, ``side_id`` and ``place_id``.
    inputs: ClassVar[dict[str, InputKind]] = {
        "character": Target(RealPerson(GMLevel.JUNIOR), optional=True),
        "side": Choice(BattleSideRole, optional=True),
        "place": Record(
            battle_shapes.run_front(),
            optional=True,
            kwarg_for_web="place_id",
            wire=IdUnder("place_id"),
        ),
    }

    key: str = "enlist_battle_participant"
    name: str = "Enlist Battle Participant"
    icon: str = "user-plus"
    category: str = "battle"
    target_type: TargetType = TargetType.SELF

    def get_prerequisites(self) -> list[Prerequisite]:
        return [MinimumGMLevelPrerequisite(GMLevel.JUNIOR)]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.battles.models import (  # noqa: PLC0415
            Battle,
            BattleParticipant,
            BattlePlace,
            BattleSide,
        )
        from world.battles.services import enlist_participant  # noqa: PLC0415
        from world.character_sheets.models import CharacterSheet  # noqa: PLC0415

        battle_id = _battle_id(actor, kwargs)
        if battle_id is None:
            return ActionResult(success=False, message=_NO_BATTLE_STAGED)
        try:
            battle = Battle.objects.select_related("scene").get(pk=battle_id)
        except (Battle.DoesNotExist, TypeError, ValueError):
            return ActionResult(success=False, message=_NO_SUCH_BATTLE)

        if not _actor_may_gm_battle(actor, battle):
            return ActionResult(success=False, message=_NO_GM_PERMISSION)

        person = kwargs.get("character")
        character_sheet_id = (
            person.character.pk
            if isinstance(person, PersonInput)
            else kwargs.get("character_sheet_id")
        )
        try:
            character_sheet = CharacterSheet.objects.get(pk=character_sheet_id)
        except (CharacterSheet.DoesNotExist, TypeError, ValueError):
            return ActionResult(success=False, message="No such character sheet.")

        side_id = kwargs.get("side_id")
        side_filter = {"pk": side_id} if side_id is not None else {"role": kwargs.get("side")}
        try:
            side = BattleSide.objects.get(battle=battle, **side_filter)
        except (BattleSide.DoesNotExist, TypeError, ValueError):
            return ActionResult(success=False, message=_NO_SUCH_SIDE)

        place = None
        place_id = kwargs.get("place_id")
        if place_id is not None:
            try:
                place = BattlePlace.objects.get(pk=place_id, battle=battle)
            except (BattlePlace.DoesNotExist, TypeError, ValueError):
                return ActionResult(success=False, message=_NO_SUCH_PLACE)

        if BattleParticipant.objects.filter(
            battle=battle, character_sheet=character_sheet
        ).exists():
            return ActionResult(
                success=False,
                message=f"{character_sheet} is already enlisted in this battle.",
            )

        participant = enlist_participant(
            battle=battle, character_sheet=character_sheet, side=side, place=place
        )

        return ActionResult(
            success=True,
            message=f"{character_sheet} enlisted on {side.get_role_display()}.",
            data={"participant_id": participant.pk},
        )


@dataclass
class BrowseBattleCatalogAction(Action):
    """Search the BattleMapBlueprint/BattleUnitTemplate catalogs by name (#2010).

    JUNIOR-trust GM verb, read-only, not battle-scoped -- never selects,
    composes, or writes any catalog id; a GM discovers a blueprint/template's
    id here, then passes it to ``create_battle``/``stage_battle_map``/
    ``spawn_battle_units``. Both catalogs are filtered ``is_active=True`` --
    the one surface this feature's visibility rule is actually enforced on,
    since the staging services underneath (Task 2) deliberately do not check
    it themselves.
    """

    inputs: ClassVar[dict[str, InputKind]] = {"term": Text(optional=True)}

    key: str = "browse_battle_catalog"
    name: str = "Browse Battle Catalog"
    icon: str = "search"
    category: str = "battle"
    target_type: TargetType = TargetType.SELF

    def get_prerequisites(self) -> list[Prerequisite]:
        return [MinimumGMLevelPrerequisite(GMLevel.JUNIOR)]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from django.db.models import Q  # noqa: PLC0415

        from world.battles.models import BattleMapBlueprint, BattleUnitTemplate  # noqa: PLC0415

        term = str(kwargs.get("term") or "").strip()

        blueprints = BattleMapBlueprint.objects.filter(is_active=True)
        templates = BattleUnitTemplate.objects.filter(is_active=True)
        if term:
            blueprints = blueprints.filter(Q(name__icontains=term) | Q(description__icontains=term))
            templates = templates.filter(Q(name__icontains=term) | Q(descriptor__icontains=term))

        lines: list[str] = []
        if blueprints.exists():
            lines.append("Battle-map blueprints:")
            lines.extend(_format_catalog_row(bp.pk, bp.name, bp.description) for bp in blueprints)
        if templates.exists():
            if lines:
                lines.append("")
            lines.append("Battle-unit templates:")
            lines.extend(
                _format_catalog_row(tmpl.pk, tmpl.name, tmpl.descriptor) for tmpl in templates
            )

        if not lines:
            message = f"No catalog entries matched {term!r}." if term else "The catalog is empty."
            return ActionResult(success=True, message=message)

        return ActionResult(success=True, message="\n".join(lines))


@dataclass
class BattleStatusAction(Action):
    """Show the battle the actor fights in: side, victory points, front and round."""

    key: str = "battle_status"
    name: str = "Battle Status"
    icon: str = "flag"
    category: str = "battle"
    target_type: TargetType = TargetType.SELF
    costs_turn: bool = False

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        participant = battle_shapes.participant_of(actor)
        if participant is None:
            return ActionResult(
                success=True, message="You are not currently enlisted in any active battle."
            )
        battle = participant.battle
        current_round = battle.current_round
        lines = [
            f"Battle: {battle.name}",
            f"Side: {participant.side.get_role_display()}",
            "Victory points: "
            f"{participant.side.victory_points} / {participant.side.victory_threshold}",
        ]
        if participant.place:
            lines.append(f"Front: {participant.place.name}")
        if current_round is not None:
            lines.append(
                f"Round {current_round.round_number}: {current_round.get_status_display()}"
            )
        else:
            lines.append("No active round.")
        if battle.is_paused:
            from world.battles.services import battle_pause_line  # noqa: PLC0415

            lines.append(battle_pause_line(battle))
        return ActionResult(success=True, message="\n".join(lines))


@dataclass
class ListPlaceEncountersAction(Action):
    """List the fronts of the actor's battle that have a fight open, with its status."""

    key: str = "list_place_encounters"
    name: str = "List Front Encounters"
    icon: str = "swords"
    category: str = "battle"
    target_type: TargetType = TargetType.SELF
    costs_turn: bool = False

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.battles.models import BattlePlace  # noqa: PLC0415

        participant = battle_shapes.participant_of(actor)
        if participant is None:
            return ActionResult(success=False, message=_NOT_IN_BATTLE)
        # A duel has a scene of its own, which the web battle map asks about too (#5700). A
        # front's open fight takes place in the battle's scene, and its fighters may join it.
        # The battle's GM sees every front. Everybody else learns only that it is taken.
        places = (
            BattlePlace.objects.filter(battle=participant.battle, combat_encounter__isnull=False)
            .select_related("combat_encounter__scene")
            .order_by("name")
        )
        if not places:
            return ActionResult(
                success=True, message="No encounters are open at any front in this battle."
            )
        lines = ["Open encounters:"]
        for place in places:
            enc = place.combat_encounter
            if not (
                enc.scene_id == participant.battle.scene_id
                or enc.scene.is_viewable_by(actor.active_account)
                or participant.battle.scene.is_gm(actor.active_account)
            ):
                lines.append(f"  {place.name}: taken")
                continue
            lines.append(
                f"  {place.name}: {enc.get_status_display()}"
                f" ({enc.participants.count()} participants)"
            )
        return ActionResult(success=True, message="\n".join(lines))
