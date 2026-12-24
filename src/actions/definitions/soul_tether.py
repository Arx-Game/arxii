"""Soul Tether bond lifecycle (#1343): forming, dissolving, and the Sineater's answers.

Thin over ``world.magic.services``; the web APIViews call the same services. A tether is never
formed from one side (#5479): ``BurdenTetherAction`` and ``BearTetherAction`` draft the
``accept_soul_tether`` ritual session and invite the partner, who joins it. Sineating itself is
a pose (``pose/entreat``, ``pose/sineat``, #5177) and lives in ``sineating.py``.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING, Any, ClassVar

from django.utils import timezone

from actions.base import Action
from actions.definitions.state_refusals import cannot_now
from actions.definitions.tether_inputs import SinnerWaiting
from actions.errors import NOT_ABLE_MESSAGE, TARGET_MISSING_MESSAGE, RefusalReason
from actions.inputs.kinds import InputKind, Number, Record, Target
from actions.inputs.shapes import NamedRow, PersonSeen
from actions.prerequisites import HasCharacterSheetPrerequisite, Prerequisite
from actions.types import ActionResult, PersonInput, TargetType

if TYPE_CHECKING:
    from django.db.models import QuerySet
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext
    from world.character_sheets.models import CharacterSheet
    from world.magic.models import Resonance
    from world.relationships.models import CharacterRelationship

_TETHER_RITUAL = "accept_soul_tether"
_ROLE_KEY = "soul_tether_role"
_SINEATER_RESONANCE_KEY = "sineater_resonance_id"


def _resonances(
    _actor: ObjectDB,  # noqa: OBJECTDB_PARAM - a scope takes the actor
) -> QuerySet[Resonance]:
    from world.magic.models import Resonance  # noqa: PLC0415

    return Resonance.objects.all()


def _resonance_rows() -> NamedRow:
    from world.magic.models import Resonance  # noqa: PLC0415

    return NamedRow(Resonance, _resonances, name_field="name")


def _sinners_with_plea(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> list[CharacterSheet]:
    from world.magic.models.soul_tether import SineatingPendingOffer  # noqa: PLC0415

    sheet = actor.character_sheet
    if sheet is None:
        return []
    offers = SineatingPendingOffer.objects.filter(sineater_sheet=sheet)
    return [offer.sinner_sheet for offer in offers.select_related("sinner_sheet__character")]


def _sinners_with_offer(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> list[CharacterSheet]:
    from world.magic.models.soul_tether import PendingStageAdvanceOffer  # noqa: PLC0415

    sheet = actor.character_sheet
    if sheet is None:
        return []
    offers = PendingStageAdvanceOffer.objects.filter(sineater_sheet=sheet)
    return [offer.sinner_sheet for offer in offers.select_related("sinner_sheet__character")]


def _sinners_bound(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> list[CharacterSheet]:
    from world.magic.constants import SoulTetherRole  # noqa: PLC0415
    from world.relationships.models import CharacterRelationship  # noqa: PLC0415

    sheet = actor.character_sheet
    if sheet is None:
        return []
    bonds = CharacterRelationship.objects.filter(
        target=sheet, is_soul_tether=True, soul_tether_role=SoulTetherRole.SINNER
    )
    return [bond.source for bond in bonds.select_related("source__character")]


# The Sinner who has a plea waiting, an offer waiting, or a bond with the actor as Sineater.
PLEAING_SINNER = SinnerWaiting(_sinners_with_plea, RefusalReason.NO_PENDING_OFFER)
OFFERING_SINNER = SinnerWaiting(_sinners_with_offer, RefusalReason.NO_PENDING_OFFER)
BOUND_SINNER = SinnerWaiting(_sinners_bound, RefusalReason.NO_SOUL_TETHER)


@dataclass
class _InviteToTetherAction(Action):
    """Draft the tether ritual and invite the partner: the shared core of burden and bear."""

    category: str = "magic"
    icon: str = "link"
    target_type: TargetType = TargetType.SINGLE
    # The role the actor takes in the bond, read by the ritual's fire handler.
    role: ClassVar[str] = ""

    inputs: ClassVar[dict[str, InputKind]] = {
        "partner": Target(PersonSeen(not_self=True)),
        "resonance": Record(_resonance_rows()),
        "channel": Record(_resonance_rows(), optional=True),
    }

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.magic.constants import ParticipationRule, RitualExecutionKind  # noqa: PLC0415
        from world.magic.exceptions import RitualSessionError  # noqa: PLC0415
        from world.magic.models import Ritual  # noqa: PLC0415
        from world.magic.services.sessions import draft_session  # noqa: PLC0415
        from world.magic.services.soul_tether import SINNER_RESONANCE_KEY  # noqa: PLC0415
        from world.magic.types.soul_tether import SoulTetherRole  # noqa: PLC0415
        from world.scenes.name_search import worn_persona  # noqa: PLC0415

        person: PersonInput = kwargs["partner"]
        ritual = Ritual.objects.filter(
            name__iexact=_TETHER_RITUAL,
            execution_kind__in=[RitualExecutionKind.SERVICE, RitualExecutionKind.FLOW],
            participation_rule__in=[
                ParticipationRule.FORMATION,
                ParticipationRule.INDUCTION,
                ParticipationRule.BILATERAL,
            ],
        ).first()
        if ritual is None:
            return ActionResult(success=False, message=NOT_ABLE_MESSAGE)
        # ``resonance=`` is always the Sinner's half, whoever begins, and ``channel=`` the other.
        begun_by_sinner = self.role == SoulTetherRole.SINNER
        session_kwargs: dict[str, Any] = {
            "resonance_id" if begun_by_sinner else SINNER_RESONANCE_KEY: kwargs["resonance"].pk
        }
        if kwargs.get("channel") is not None:
            session_kwargs[_SINEATER_RESONANCE_KEY] = kwargs["channel"].pk
        try:
            session = draft_session(
                ritual=ritual,
                initiator=actor.sheet_data,
                proposed_terms="",
                session_kwargs=session_kwargs,
                invitee_sheets=[],
                invitee_faces=[person.persona],
                session_references=[],
                initiator_participant_kwargs={_ROLE_KEY: self.role},
                initiator_references=[],
                expires_at=timezone.now() + timedelta(hours=24),
            )
        except RitualSessionError as exc:
            return ActionResult(success=False, message=exc.user_message)
        invited = (
            person.character.get_display_name(actor)
            if person.persona == worn_persona(person.character)
            else person.persona.name
        )
        return ActionResult(
            success=True,
            message=(
                f"Ritual session #{session.pk} drafted: {ritual.name}. Invited: {invited}. "
                f"Use 'ritual fire {session.pk}' once all have joined."
            ),
        )


@dataclass
class BurdenTetherAction(_InviteToTetherAction):
    """Ask a partner to form the tether, as the Sinner: the partner becomes the Sineater."""

    key: str = "tether_burden"
    name: str = "Burden a Partner"
    role: ClassVar[str] = "SINNER"


@dataclass
class BearTetherAction(_InviteToTetherAction):
    """Ask a partner to form the tether, as the Sineater: the partner is the Sinner."""

    key: str = "tether_bear"
    name: str = "Bear a Partner"
    role: ClassVar[str] = "SINEATER"


def _bonds_of(sheet: CharacterSheet, partner: CharacterSheet | None) -> list[CharacterRelationship]:
    """The tether rows the actor's sheet is on, the actor's own side first, or with one partner."""
    from world.relationships.models import CharacterRelationship  # noqa: PLC0415

    own = CharacterRelationship.objects.filter(source=sheet, is_soul_tether=True)
    other = CharacterRelationship.objects.filter(target=sheet, is_soul_tether=True)
    if partner is not None:
        own, other = own.filter(target=partner), other.filter(source=partner)
    return list(own) or list(other)


@dataclass
class DissolveTetherAction(Action):
    """Sever the Soul Tether bond: with the named partner, or the one bond the actor has."""

    key: str = "tether_dissolve"
    name: str = "Dissolve Tether"
    icon: str = "link-2-off"
    category: str = "magic"
    target_type: TargetType = TargetType.SINGLE

    inputs: ClassVar[dict[str, InputKind]] = {
        "partner": Target(PersonSeen(not_self=True), optional=True),
    }

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.magic.exceptions import SoulTetherError  # noqa: PLC0415
        from world.magic.services.soul_tether import dissolve_soul_tether  # noqa: PLC0415

        sheet = actor.sheet_data
        person: PersonInput | None = kwargs.get("partner")
        bonds = _bonds_of(sheet, None if person is None else person.character.sheet_data)
        if not bonds:
            return cannot_now(RefusalReason.NO_SOUL_TETHER)
        if len(bonds) > 1:
            return ActionResult(success=False, message=TARGET_MISSING_MESSAGE)
        try:
            dissolve_soul_tether(bonds[0].pk, sheet)
        except SoulTetherError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(success=True, message="The tether dissolves. The bond is severed.")


@dataclass
class ListPleasAction(Action):
    """List the pleas awaiting the Sineater's answer, and what they carry for each Sinner."""

    key: str = "sineater_pleas"
    name: str = "Pleas"
    icon: str = "list"
    category: str = "magic"
    target_type: TargetType = TargetType.SELF

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.magic.models.soul_tether import SineatingPendingOffer  # noqa: PLC0415
        from world.magic.services.mire import mire_carried_by  # noqa: PLC0415

        sheet = actor.sheet_data
        offers = SineatingPendingOffer.objects.filter(sineater_sheet=sheet).select_related(
            "sinner_sheet__character", "resonance"
        )
        carried = mire_carried_by(sheet)
        lines = []
        if offers:
            lines.append("Pending pleas (answer with pose/sineat <name>:<units>=<text>):")
            lines.extend(
                f"  {offer.sinner_sheet.character.key} - {offer.units_offered} sins in "
                f"{offer.resonance.name}."
                for offer in offers
            )
        if carried:
            lines.append("You carry:")
            lines.extend(
                f"  {row.amount} of {row.sinner_name}'s corruption in {row.resonance_name} "
                f"({row.label})."
                for row in carried
            )
        message = "\n".join(lines) if lines else "No pleas await you, and you carry nothing."
        return ActionResult(success=True, message=message)


@dataclass
class BraceStageAdvanceAction(Action):
    """Answer a Sinner's stage-advance bonus offer: pledge against their darkening.

    ``sins`` is how many sins to take on (0 declines); left out, all the offer allows.
    """

    key: str = "brace_stage_advance"
    name: str = "Brace Against Darkening"
    icon: str = "shield"
    category: str = "magic"
    target_type: TargetType = TargetType.SINGLE

    inputs: ClassVar[dict[str, InputKind]] = {
        "sinner": Record(OFFERING_SINNER),
        "sins": Number(minimum=0, optional=True),
    }

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.magic.exceptions import SoulTetherError  # noqa: PLC0415
        from world.magic.models.soul_tether import PendingStageAdvanceOffer  # noqa: PLC0415
        from world.magic.services.soul_tether import (  # noqa: PLC0415
            resolve_stage_advance_prompt_from_db,
        )

        sinner: CharacterSheet = kwargs["sinner"]
        sheet = actor.sheet_data
        units = kwargs.get("sins")
        if units is None:
            pending = PendingStageAdvanceOffer.objects.filter(
                sinner_sheet=sinner, sineater_sheet=sheet
            ).first()
            if pending is None:
                return cannot_now(RefusalReason.NO_PENDING_OFFER)
            units = pending.commit_units_max
        try:
            result = resolve_stage_advance_prompt_from_db(
                sinner_sheet=sinner, sineater_sheet=sheet, units_committed=units
            )
        except SoulTetherError as exc:
            return ActionResult(success=False, message=exc.user_message)
        name = sinner.character.get_display_name(actor)
        if result.declined:
            return ActionResult(
                success=True, message=f"You decline the stage-advance pledge for {name}."
            )
        return ActionResult(
            success=True,
            message=(
                f"You pledge against {name}'s darkening. "
                f"{result.hollow_drained} sins consumed, "
                f"{result.strain_severity_added} strain borne."
            ),
        )


@dataclass
class RescueSinnerAction(Action):
    """Perform the stage-3+ corruption rescue ritual for a Sinner the actor is tethered to."""

    key: str = "rescue_sinner"
    name: str = "Rescue a Sinner"
    icon: str = "life-buoy"
    category: str = "magic"
    target_type: TargetType = TargetType.SINGLE

    inputs: ClassVar[dict[str, InputKind]] = {"sinner": Record(BOUND_SINNER)}

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.magic.constants import SoulTetherRole, TargetKind  # noqa: PLC0415
        from world.magic.exceptions import SoulTetherError  # noqa: PLC0415
        from world.magic.models import Thread  # noqa: PLC0415
        from world.magic.services.soul_tether import perform_soul_tether_rescue  # noqa: PLC0415
        from world.relationships.models import CharacterRelationship  # noqa: PLC0415
        from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415

        sinner: CharacterSheet = kwargs["sinner"]
        sheet = actor.sheet_data
        scene = get_active_scene(actor.location)
        if scene is None:
            return cannot_now(RefusalReason.NO_SCENE)
        bond = CharacterRelationship.objects.filter(
            source=sinner,
            target=sheet,
            is_soul_tether=True,
            soul_tether_role=SoulTetherRole.SINNER,
        ).first()
        capstone = None if bond is None else bond.capstones.filter(is_ritual_capstone=True).first()
        if capstone is None:
            return ActionResult(success=False, message="Soul Tether bond is not fully formed.")
        thread = Thread.objects.filter(
            owner=sinner,
            target_kind=TargetKind.RELATIONSHIP_CAPSTONE,
            target_capstone=capstone,
            retired_at__isnull=True,
        ).first()
        if thread is None:
            return ActionResult(
                success=False, message="Soul Tether bond is missing its resonance thread."
            )
        try:
            result = perform_soul_tether_rescue(
                sineater_sheet=sheet,
                sinner_sheet=sinner,
                resonance=thread.resonance,
                components=[],
                scene=scene,
            )
        except SoulTetherError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=(
                f"You pull {sinner.character.get_display_name(actor)} back from the edge. "
                f"Corruption severity reduced by {result.severity_reduced}. "
                f"The strain on the tether takes {result.sineater_strain_taken} of your resolve."
            ),
        )
