"""REGISTRY Actions for NPCAsset management (#2295)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.base import Action
from actions.inputs.kinds import InputKind, Record, Target
from actions.inputs.shapes import NamedRow, PersonSeen
from actions.types import ActionResult, PersonInput, TargetType

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext


def _assets_of(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> Any:
    """The assets the actor's own persona promotes, with the person each one is."""
    from world.assets.models import NPCAsset  # noqa: PLC0415
    from world.scenes.services import (  # noqa: PLC0415
        MissingPrimaryPersonaError,
        persona_for_character,
    )

    try:
        persona = persona_for_character(actor)
    except (AttributeError, MissingPrimaryPersonaError):
        return NPCAsset.objects.none()
    return NPCAsset.objects.filter(promoter_persona=persona).select_related("asset_persona")


def _own_assets() -> NamedRow:
    from world.assets.models import NPCAsset  # noqa: PLC0415

    return NamedRow(NPCAsset, _assets_of, name_field="asset_persona.name")


@dataclass
class IntroduceAssetAction(Action):
    """Introduce an owned asset to a co-present ally, creating co-ownership (#2295).

    The introducer (actor) owns an ACTIVE NPCAsset. The ally persona must
    be co-present in the introducer's room. On success, creates a new
    NPCAsset row for the ally pointing at the same asset_persona.
    """

    key: str = "introduce_asset"
    name: str = "Introduce Asset"
    icon: str = "handshake"
    category: str = "social"
    target_type: TargetType = TargetType.SINGLE

    # An asset of the actor's, by the name of the person it is; the ally, as any person is.
    # The web sends the asset's number as ``asset_id`` and the ally's face as
    # ``ally_persona_id``.
    inputs: ClassVar[dict[str, InputKind]] = {
        "asset": Record(_own_assets(), kwarg_for_web="asset_id"),
        "ally": Target(PersonSeen(), kwarg_for_web="ally_persona_id"),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.assets.services import IntroductionError, introduce_asset  # noqa: PLC0415
        from world.scenes.services import (  # noqa: PLC0415
            MissingPrimaryPersonaError,
            persona_for_character,
        )

        asset = kwargs.get("asset")
        ally = kwargs.get("ally")
        if asset is None or not isinstance(ally, PersonInput):
            return ActionResult(
                success=False,
                message="You must specify both an asset and an ally.",
            )
        ally_persona = ally.persona

        try:
            introducer_persona = persona_for_character(actor)
        except MissingPrimaryPersonaError:
            return ActionResult(success=False, message="No active character sheet.")

        try:
            new_asset = introduce_asset(
                introducer_persona=introducer_persona,
                ally_persona=ally_persona,
                asset=asset,
            )
        except IntroductionError as exc:
            return ActionResult(success=False, message=exc.user_message)

        return ActionResult(
            success=True,
            message=(
                f"You introduce {asset.asset_persona.name} to "
                f"{ally_persona.character_sheet.character.get_display_name(actor)}."
            ),
            data={"new_asset_pk": new_asset.pk},
        )


# Module-level singleton registered in actions.registry._ALL_ACTIONS.
introduce_asset_action = IntroduceAssetAction()
