"""Progression-reward actions (#1348).

Thin ``action.run()`` wrappers around the existing progression service
functions, so telnet ``Cmd*`` commands and the web views converge on one seam
(ADR-0001). Account-level actions resolve the acting account from the actor via
``get_account_for_character``; character-level actions use ``actor.sheet_data``.

The listings (``kudos``, ``nominate``, ``rscene``, ``durance``) are read-only actions, so a
telnet line and a web control reach them the same way.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Any, ClassVar

from actions.base import Action
from actions.inputs.kinds import Choice, InputKind, Number, Record, sent_as
from actions.inputs.shapes import NamedRow
from actions.types import ActionResult, TargetType
from world.classes.models import Path, PathStage
from world.progression.constants import NominationTargetType
from world.progression.models import KudosClaimCategory, RandomSceneTarget

if TYPE_CHECKING:
    from evennia.accounts.models import AccountDB
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext
    from world.character_sheets.models import CharacterSheet

_NO_ACCOUNT = "You have no active character on the roster."
_NO_ACTIVE_CHARACTER = "No active character."
_NO_CHARACTER_SHEET = "You have no character sheet."


class NominatedPiece(StrEnum):
    """What a nomination cites, as a player types it: a ``pose`` is an interaction."""

    POSE = "pose"
    JOURNAL = "journal"
    INTERACTION = "interaction"


# The nomination target each typed word stands for.
_NOMINATION_TARGETS: dict[str, str] = {
    NominatedPiece.POSE: NominationTargetType.INTERACTION,
    NominatedPiece.JOURNAL: NominationTargetType.JOURNAL,
    NominatedPiece.INTERACTION: NominationTargetType.INTERACTION,
}


def _resolve_account(actor: ObjectDB) -> AccountDB | None:
    from world.roster.selectors import get_account_for_character  # noqa: PLC0415

    return get_account_for_character(actor)


def _resolve_sheet(actor: ObjectDB) -> CharacterSheet | None:
    """The actor's sheet, or None for an actor that has none (an NPC puppet, a bare object).

    Used to attribute an account-level earn to the character it was earned as
    (#3748); a missing sheet leaves the earn unattributed rather than failing
    the claim, which is account business either way.
    """
    from world.character_sheets.models import CharacterSheet  # noqa: PLC0415

    try:
        return actor.sheet_data
    except (CharacterSheet.DoesNotExist, AttributeError):
        return None


def _this_weeks_random_scene_targets(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character, as ``Action.run`` takes it
) -> Any:
    """The random-scene slots of the actor's own account for the current game week."""
    from world.game_clock.week_services import get_current_game_week  # noqa: PLC0415

    account = _resolve_account(actor)
    if account is None:
        return RandomSceneTarget.objects.none()
    return RandomSceneTarget.objects.filter(account=account, game_week=get_current_game_week())


# The claim categories that are open and the starting paths: each is a row any character may
# name, so neither reads the actor. The paths a declared intent may name are the actor's own
# next-stage options, so that scope reads the actor.
_OPEN_CLAIM_CATEGORIES = NamedRow(
    KudosClaimCategory, lambda _: KudosClaimCategory.objects.filter(is_active=True)
)


def _next_paths(actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM
    """The paths this character may declare as her next: ``next_path_options``, as a queryset.

    ``actor`` is the acting character, as ``Action.run`` takes it.
    """
    from world.progression.selectors import next_path_options  # noqa: PLC0415

    return Path.objects.filter(pk__in=[path.pk for path in next_path_options(actor)])


_NEXT_PATH = NamedRow(Path, _next_paths)
_STARTING_PATH = NamedRow(
    Path, lambda _: Path.objects.filter(stage=PathStage.PROSPECT, is_active=True)
)


@dataclass
class KudosBalanceAction(Action):
    """Show the account's kudos balance and its claim categories."""

    key: str = "kudos_balance"
    name: str = "Kudos Balance"
    icon: str = "gift"
    category: str = "progression"
    target_type: TargetType = TargetType.SELF

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.progression.models import KudosPointsData  # noqa: PLC0415

        account = _resolve_account(actor)
        if account is None:
            return ActionResult(success=False, message=_NO_ACCOUNT)
        points = KudosPointsData.objects.filter(account=account).first()
        available = points.current_available if points else 0
        lines = [f"Kudos available: {available}", "Claim categories:"]
        lines.extend(
            f"  [{cat.pk}] {cat.display_name} — {cat.kudos_cost} kudos → {cat.reward_amount} XP"
            for cat in KudosClaimCategory.objects.filter(is_active=True).order_by("name")
        )
        return ActionResult(success=True, message="\n".join(lines))


@dataclass
class ClaimKudosAction(Action):
    """Claim kudos and convert to account XP. Wraps ``claim_kudos_for_xp``."""

    # An open claim category by name or number (``claim_category_id`` on the web), and how many
    # kudos to convert.
    inputs: ClassVar[dict[str, InputKind]] = {
        "claim_category": Record(_OPEN_CLAIM_CATEGORIES, label="category"),
        "amount": Number(minimum=1),
    }

    key: str = "claim_kudos"
    name: str = "Claim Kudos"
    icon: str = "gift"
    category: str = "progression"
    target_type: TargetType = TargetType.SELF

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.progression.services.kudos import (  # noqa: PLC0415
            InsufficientKudosError,
            claim_kudos_for_xp,
        )

        account = _resolve_account(actor)
        if account is None:
            return ActionResult(success=False, message=_NO_ACCOUNT)
        try:
            result = claim_kudos_for_xp(
                account=account,
                amount=int(kwargs["amount"]),
                claim_category=kwargs["claim_category"],
                character=_resolve_sheet(actor),
            )
        except InsufficientKudosError:
            return ActionResult(success=False, message="You do not have enough kudos for that.")
        except (ValueError, TypeError):
            return ActionResult(success=False, message="Invalid amount for this conversion rate.")
        return ActionResult(
            success=True,
            message=f"Claimed {kwargs['amount']} kudos for {result.xp_awarded} XP.",
        )


@dataclass
class ListNominationsAction(Action):
    """List this week's nominations by the account (read only)."""

    key: str = "list_nominations"
    name: str = "Nominations"
    icon: str = "award"
    category: str = "progression"
    target_type: TargetType = TargetType.SELF

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.progression.services.nominations import nominations_by_account  # noqa: PLC0415

        account = _resolve_account(actor)
        if account is None:
            return ActionResult(success=False, message=_NO_ACCOUNT)
        lines = ["Your nominations this week (they cannot see these):"]
        lines.extend(
            f"  {row.shown_name}: {row.target_type} #{row.target_id}"
            for row in nominations_by_account(account)
        )
        if len(lines) == 1:
            lines.append("  (none)")
        return ActionResult(success=True, message="\n".join(lines))


def _nominated_type(kwargs: dict[str, Any]) -> str:
    """The ``NominationTargetType`` a typed word or a web value names."""
    return _NOMINATION_TARGETS[str(kwargs["target_type"])]


@dataclass
class NominateAction(Action):
    """Nominate the writer of a pose or journal entry for good RP (#3738).

    An OOC act by the account: one nomination per nominee per week however
    many pieces are cited. Wraps ``nominate``.
    """

    # What the piece is, typed ``pose``, ``journal`` or ``interaction``, and its number.
    inputs: ClassVar[dict[str, InputKind]] = {
        "piece": sent_as("target_type", Choice(NominatedPiece)),
        "entry": sent_as("target_id", Number(minimum=1)),
    }

    key: str = "nominate"
    name: str = "Nominate"
    icon: str = "award"
    category: str = "progression"
    target_type: TargetType = TargetType.SELF

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.progression.services.nominations import nominate  # noqa: PLC0415
        from world.progression.types import ProgressionError  # noqa: PLC0415

        account = _resolve_account(actor)
        if account is None:
            return ActionResult(success=False, message=_NO_ACCOUNT)
        try:
            row = nominate(
                nominator=account,
                target_type=_nominated_type(kwargs),
                target_id=int(kwargs["target_id"]),
            )
        except ProgressionError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=(
                "You made the nomination. They will not learn who nominated them. "
                "It settles at the end of the week."
            ),
            data={"nomination_id": row.pk},
        )


@dataclass
class WithdrawNominationAction(Action):
    """Take back this week's citation of a piece. Wraps ``withdraw_nomination``."""

    inputs: ClassVar[dict[str, InputKind]] = {
        "piece": sent_as("target_type", Choice(NominatedPiece)),
        "entry": sent_as("target_id", Number(minimum=1)),
    }

    key: str = "withdraw_nomination"
    name: str = "Withdraw Nomination"
    icon: str = "award"
    category: str = "progression"
    target_type: TargetType = TargetType.SELF

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.progression.services.nominations import withdraw_nomination  # noqa: PLC0415
        from world.progression.types import ProgressionError  # noqa: PLC0415

        account = _resolve_account(actor)
        if account is None:
            return ActionResult(success=False, message=_NO_ACCOUNT)
        try:
            withdraw_nomination(
                nominator=account,
                target_type=_nominated_type(kwargs),
                target_id=int(kwargs["target_id"]),
            )
        except ProgressionError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(success=True, message="Nomination withdrawn.")


@dataclass
class ListRandomSceneTargetsAction(Action):
    """List the account's random-scene targets for this week (read only)."""

    key: str = "list_random_scene_targets"
    name: str = "Random Scene Targets"
    icon: str = "dice"
    category: str = "progression"
    target_type: TargetType = TargetType.SELF

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        account = _resolve_account(actor)
        if account is None:
            return ActionResult(success=False, message=_NO_ACCOUNT)
        targets = (
            _this_weeks_random_scene_targets(actor)
            .select_related("target_persona")
            .order_by("slot_number")
        )
        if not targets:
            return ActionResult(success=True, message="You have no random-scene targets this week.")
        lines = ["Your random-scene targets this week:"]
        lines.extend(
            f"  [{t.pk}] slot {t.slot_number}: {t.target_persona.name}"
            f" ({'claimed' if t.claimed else 'open'})"
            for t in targets
        )
        return ActionResult(success=True, message="\n".join(lines))


@dataclass
class ClaimRandomSceneAction(Action):
    """Claim a weekly random-scene target, awarding XP. Wraps ``claim_random_scene``."""

    # One of this week's slots, by its number (``target_id`` on the web) or its persona's name.
    inputs: ClassVar[dict[str, InputKind]] = {
        "target": Record(
            NamedRow(RandomSceneTarget, _this_weeks_random_scene_targets, "target_persona.name")
        ),
    }

    key: str = "claim_random_scene"
    name: str = "Claim Random Scene"
    icon: str = "dice"
    category: str = "progression"
    target_type: TargetType = TargetType.SELF

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.progression.services.random_scene import claim_random_scene  # noqa: PLC0415
        from world.progression.types import ProgressionError  # noqa: PLC0415

        account = _resolve_account(actor)
        if account is None:
            return ActionResult(success=False, message=_NO_ACCOUNT)
        try:
            sheet = _resolve_sheet(actor)
            target = claim_random_scene(
                account=account,
                target_id=kwargs["target"].pk,
                claimer_entry=None if sheet is None else sheet.roster_entry_or_none,
            )
        except ProgressionError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True, message=f"Claimed random scene with {target.target_persona.name}."
        )


@dataclass
class RerollRandomSceneAction(Action):
    """Reroll a random-scene target slot (one per week). Wraps ``reroll_random_scene_target``."""

    inputs: ClassVar[dict[str, InputKind]] = {
        "target": Record(
            NamedRow(RandomSceneTarget, _this_weeks_random_scene_targets, "target_persona.name")
        ),
    }

    key: str = "reroll_random_scene"
    name: str = "Reroll Random Scene"
    icon: str = "rotate"
    category: str = "progression"
    target_type: TargetType = TargetType.SELF

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.game_clock.week_services import get_current_game_week  # noqa: PLC0415
        from world.progression.services.random_scene import (  # noqa: PLC0415
            reroll_random_scene_target,
        )
        from world.progression.types import ProgressionError  # noqa: PLC0415

        account = _resolve_account(actor)
        if account is None:
            return ActionResult(success=False, message=_NO_ACCOUNT)
        try:
            updated = reroll_random_scene_target(
                account=account,
                slot_number=kwargs["target"].slot_number,
                game_week=get_current_game_week(),
            )
        except ProgressionError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(success=True, message=f"Rerolled to {updated.target_persona.name}.")


@dataclass
class SetPathIntentAction(Action):
    """Declare the character's intended next path. Wraps ``set_path_intent``."""

    # One of the character's next-stage paths, by its name or number (``path_id`` on the web).
    inputs: ClassVar[dict[str, InputKind]] = {"path": Record(_NEXT_PATH)}

    key: str = "set_path_intent"
    name: str = "Declare Path Intent"
    icon: str = "compass"
    category: str = "progression"
    target_type: TargetType = TargetType.SELF

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

        from world.progression.services.path_intent import set_path_intent  # noqa: PLC0415

        try:
            sheet = actor.sheet_data
        except (AttributeError, ObjectDoesNotExist):
            return ActionResult(success=False, message=_NO_ACTIVE_CHARACTER)
        path = kwargs["path"]
        set_path_intent(sheet, path)
        # Many Paths are named "Path of ...": the word is said once.
        named = path.name if path.name.startswith("Path of ") else f"path of {path.name}"
        return ActionResult(success=True, message=f"You intend to walk the {named}.")


@dataclass
class ClearPathIntentAction(Action):
    """Clear the character's declared path intent. Wraps ``clear_path_intent``."""

    key: str = "clear_path_intent"
    name: str = "Clear Path Intent"
    icon: str = "compass"
    category: str = "progression"
    target_type: TargetType = TargetType.SELF

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

        from world.progression.services.path_intent import clear_path_intent  # noqa: PLC0415

        try:
            sheet = actor.sheet_data
        except (AttributeError, ObjectDoesNotExist):
            return ActionResult(success=False, message=_NO_ACTIVE_CHARACTER)
        clear_path_intent(sheet)
        return ActionResult(success=True, message="Path intent cleared.")


@dataclass
class SelectPathAction(Action):
    """Late-selection recovery: pick a Path when CG never set one (#2121).

    For characters created via a CG-bypassing path (GM-finalize quickstart,
    NPCAsset -> PC promotion) with no ``CharacterPathHistory`` row at all —
    see ``select_initial_path``. Gated on
    ``current_path_for_character(actor) is None``; a character with a path
    already on record must use path advancement/crossing instead, not this
    recovery surface. Only the 5 CG-selectable PROSPECT paths are offered —
    this mirrors the initial CG choice, not a jump to an advanced stage.
    """

    # A starting path, by its name or number (``path_id`` on the web).
    inputs: ClassVar[dict[str, InputKind]] = {"path": Record(_STARTING_PATH)}

    key: str = "select_path"
    name: str = "Select Path"
    icon: str = "compass"
    category: str = "progression"
    target_type: TargetType = TargetType.SELF

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.progression.exceptions import PathAlreadySelectedError  # noqa: PLC0415
        from world.progression.services.advancement import select_initial_path  # noqa: PLC0415

        if actor.character_sheet is None:
            return ActionResult(success=False, message=_NO_ACTIVE_CHARACTER)
        path = kwargs["path"]
        try:
            select_initial_path(actor, path)
        except PathAlreadySelectedError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(success=True, message=f"You have chosen to walk {path.name}.")


@dataclass
class DuranceStatusAction(Action):
    """Show the Durance readiness hub: level, unlock gate, eligible paths, intent, site."""

    key: str = "durance_status"
    name: str = "Durance Status"
    icon: str = "compass"
    category: str = "progression"
    target_type: TargetType = TargetType.SELF

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.magic.audere_majora import AudereMajoraThreshold  # noqa: PLC0415
        from world.progression.selectors import eligible_advanced_paths_for  # noqa: PLC0415

        sheet = actor.character_sheet
        if sheet is None:
            return ActionResult(success=False, message=_NO_CHARACTER_SHEET)

        level = sheet.current_level
        target = level + 1
        lines = [f"|wDurance Readiness|n: level {level}, seeking {target}"]

        # Tier-boundary check: Audere Majora, not Durance.
        if AudereMajoraThreshold.objects.filter(boundary_level=level).exists():
            lines.append(
                "Your next step crosses a tier: that is Audere Majora, the Crossing, "
                "not the Durance."
            )
            lines.extend(self._intent_line(sheet))
            return ActionResult(success=True, message="\n".join(lines))

        # Authored unlock + requirements.
        lines.extend(self._unlock_readiness_lines(sheet, target))

        eligible = eligible_advanced_paths_for(sheet)
        if eligible:
            names = ", ".join(p.name for p in eligible)
            lines.append(f"Eligible paths at this stage: {names}.")
        else:
            lines.append("No eligible advanced paths at this stage.")

        lines.extend(self._intent_line(sheet))
        lines.extend(self._site_lines(actor))
        return ActionResult(success=True, message="\n".join(lines))

    @staticmethod
    def _unlock_readiness_lines(sheet: CharacterSheet, target: int) -> list[str]:
        """Return lines for the ClassLevelUnlock gate + unmet requirements."""
        from world.progression.models import CharacterUnlock, ClassLevelUnlock  # noqa: PLC0415
        from world.progression.services.advancement import primary_class_level  # noqa: PLC0415
        from world.progression.services.spends import check_requirements_for_unlock  # noqa: PLC0415

        cl = primary_class_level(sheet.character)
        if cl is None:
            return ["You have no class level to advance."]

        try:
            unlock = ClassLevelUnlock.objects.get(
                character_class=cl.character_class, target_level=target
            )
        except ClassLevelUnlock.DoesNotExist:
            return [f"No advancement is authored for your next level ({target})."]

        met, failed = check_requirements_for_unlock(sheet.character, unlock)
        purchased = CharacterUnlock.objects.filter(
            character=sheet,
            character_class=unlock.character_class,
            target_level=unlock.target_level,
        ).exists()
        if purchased:
            unlock_line = "XP unlock: purchased."
        else:
            cost = unlock.get_xp_cost_for_character(sheet.character)
            unlock_line = f"XP unlock: not purchased (cost {cost})."

        if met and purchased:
            return [f"You are ready to advance to level {target}.", unlock_line]
        lines = [f"Not yet ready for level {target}:"]
        if not met:
            lines.extend(f"  — {r}" for r in failed)
        lines.append(unlock_line)
        return lines

    @staticmethod
    def _intent_line(sheet: CharacterSheet) -> list[str]:
        """Return a line showing the declared PathIntent, or none if unset."""
        from world.progression.models import PathIntent  # noqa: PLC0415

        intent = PathIntent.objects.filter(character_sheet=sheet).first()
        if intent is not None:
            return [f"Declared intent: {intent.intended_path.name}."]
        return ["No path intent declared."]

    @staticmethod
    def _site_lines(actor: ObjectDB) -> list[str]:
        """Return a line noting whether a Durance training site is in the actor's room."""
        from actions.errors import NOT_IN_ROOM_MESSAGE  # noqa: PLC0415

        if actor.location is None:
            return [NOT_IN_ROOM_MESSAGE]

        from world.areas.services import get_room_profile  # noqa: PLC0415
        from world.progression.models import DuranceTrainingSite  # noqa: PLC0415

        profile = get_room_profile(actor.location)
        if DuranceTrainingSite.objects.filter(room_profile=profile, is_active=True).exists():
            return ["A Durance training site is here."]
        return ["No training site here."]


@dataclass
class ConveneDuranceAction(Action):
    """Open a site-convened Durance session at the actor's room (#1700)."""

    key: str = "convene_durance"
    name: str = "Convene Durance"
    icon: str = "compass"
    category: str = "progression"
    target_type: TargetType = TargetType.SELF

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.progression.exceptions import (  # noqa: PLC0415
            AdvancementRequirementsNotMet,
            ClassLevelAdvancementError,
        )
        from world.progression.services.advancement import convene_durance_at_site  # noqa: PLC0415

        sheet = actor.character_sheet
        if sheet is None:
            return ActionResult(success=False, message=_NO_CHARACTER_SHEET)
        try:
            # Registration takes no Path.
            path = " path=<name>" if sheet.durance_entered_at else ""
            session = convene_durance_at_site(inductee_sheet=sheet, room=actor.location)
        except ClassLevelAdvancementError as exc:
            if isinstance(exc, AdvancementRequirementsNotMet) and exc.failed:
                return ActionResult(success=False, message="; ".join(exc.failed))
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=(
                f"Speak your testament with: ritual join {session.pk} testament=<oration>{path}"
            ),
        )
