"""Rows the worship properties share (#5697).

One character at a being's shrine, in a live scene, with the outcome tiers and the example
award rows that ``docs/systems/worship.md`` states. Everything returned is a primary key: each
Hypothesis example fetches its own rows after ``forget_rows``, because an earlier example's
rollback takes its writes away and leaves the identity-mapped instances behind.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import timedelta
from itertools import product

from django.utils import timezone
from evennia.utils.idmapper.models import flush_cache
from hypothesis import Phase, example, given, settings, strategies as st

from evennia_extensions.factories import ObjectDBFactory, RoomProfileFactory
from world.action_points.factories import ActionPointPoolFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.checks.factories import CheckTypeFactory
from world.items.factories import ItemFacetFactory, ItemInstanceFactory
from world.items.models import ItemInstance
from world.roster.factories import grant_test_tenure
from world.scenes.factories import SceneFactory, SceneParticipationFactory
from world.traits.constants import CANONICAL_OUTCOME_LEVELS
from world.traits.factories import CheckOutcomeFactory
from world.traits.models import CheckOutcome
from world.worship.constants import BeingResonanceTier, FavorAwardKind, RiteTier
from world.worship.factories import (
    BeingFacetFactory,
    BeingResonanceFactory,
    FavorOutcomeAwardFactory,
    PledgeFactory,
    RiteKindFactory,
    ShrineDetailsFactory,
    WorshippedBeingFactory,
    WorshipRiteFactory,
    WorshipRiteTierAwardFactory,
    make_chosen,
)
from world.worship.invocation_services import get_devotion_config

#: Every outcome tier by name, and its success level.
LEVELS = CANONICAL_OUTCOME_LEVELS
TIERS = tuple(LEVELS)
#: The seeded closing awards 8 / 5 / 3 / 2 / 0 and sacrifice awards 6 / 4 / 2 / 0 / 0.
CLOSING_AWARD = {
    "Critical Success": 8,
    "Success": 5,
    "Partial Success": 3,
    "Failure": 2,
    "Critical Failure": 0,
}
SACRIFICE_AWARD = {
    "Critical Success": 6,
    "Success": 4,
    "Partial Success": 2,
    "Failure": 0,
    "Critical Failure": 0,
}


def forget_rows() -> None:
    """Drop every cached row, so an example reads the database and not an earlier example."""
    flush_cache()


def every_case(**axes: Sequence) -> Callable:
    """Run a property on every combination of ``axes`` and draw none: the cases are few, so they
    are listed. Each one still rolls back on its own, as any Hypothesis example does."""

    def wrap(test: Callable) -> Callable:
        for values in product(*axes.values()):
            test = example(**dict(zip(axes, values, strict=True)))(test)
        drawn = given(**{name: st.sampled_from(list(values)) for name, values in axes.items()})
        return settings(phases=[Phase.explicit], report_multiple_bugs=False)(drawn(test))

    return wrap


def make_tiers() -> None:
    for name, level in LEVELS.items():
        CheckOutcomeFactory(name=name, success_level=level)


def tier(name: str) -> CheckOutcome:
    return CheckOutcome.objects.get(name=name)


@dataclass(frozen=True)
class ShrineRows:
    """The keys of one character's service to one being."""

    sheet: int
    room: int
    scene: int
    being: int
    favored: int
    associated: int
    silk: int
    rite: int
    pledge: int


def make_shrine(*, chosen: bool = True) -> ShrineRows:
    """A character at Ombrin's shrine in a live scene, by default Ombrin's Chosen.

    Ombrin favors the Silk facet, one resonance as FAVORED and one as ASSOCIATED, and offers a
    pledge of 20 favor in two weeks, closed by a tier 1 rite.
    """
    make_tiers()
    config = get_devotion_config()
    for kind, amounts in (
        (FavorAwardKind.CLOSING, CLOSING_AWARD),
        (FavorAwardKind.SACRIFICE, SACRIFICE_AWARD),
    ):
        for name, amount in amounts.items():
            FavorOutcomeAwardFactory(
                config=config, kind=kind, outcome_tier=tier(name), amount=amount
            )
    config.invocation_check_type = CheckTypeFactory(name="Invocation")
    config.save(update_fields=["invocation_check_type"])
    for name in TIERS:
        WorshipRiteTierAwardFactory(tier=RiteTier.DEVOTIONAL, outcome_tier=tier(name))

    sheet = CharacterSheetFactory()
    tenure = grant_test_tenure(sheet)
    room = ObjectDBFactory(db_key="Shrine Room", db_typeclass_path="typeclasses.rooms.Room")
    profile = RoomProfileFactory(objectdb=room)
    sheet.character.db_location = room
    sheet.character.save(update_fields=["db_location"])
    scene = SceneFactory(location=profile, is_active=True)
    SceneParticipationFactory(scene=scene, account=tenure.player_data.account)
    ActionPointPoolFactory(character=sheet, current=100, maximum=100)

    being = WorshippedBeingFactory(name="Ombrin", resonance_pool=1000)
    favored = BeingResonanceFactory(being=being, tier=BeingResonanceTier.FAVORED)
    associated = BeingResonanceFactory(being=being, tier=BeingResonanceTier.ASSOCIATED)
    silk = BeingFacetFactory(being=being, facet__name="Silk").facet
    rite = WorshipRiteFactory(
        being=being,
        kind=RiteKindFactory(name="Vigil", tier=RiteTier.DEVOTIONAL),
        name="Ombrin's rite",
        resonance=associated,
    )
    ShrineDetailsFactory(feature_instance__room_profile=profile, being=being)
    if chosen:
        make_chosen(sheet, being)
    pledge = PledgeFactory(being=being, favor_target=20, span_weeks=2, closing_rite=rite)
    return ShrineRows(
        sheet=sheet.pk,
        room=room.pk,
        scene=scene.pk,
        being=being.pk,
        favored=favored.resonance_id,
        associated=associated.resonance_id,
        silk=silk.pk,
        rite=rite.pk,
        pledge=pledge.pk,
    )


def carried_item(sheet: CharacterSheet, *, made: bool, facet=None, **kwargs) -> ItemInstance:
    """An item in the character's hands. ``made``: her own work held 30 days, so 1 meaning point
    for the work and 1 for carrying it. Otherwise bought off a stall, which means nothing."""
    obj = ObjectDBFactory(db_key="offering", db_typeclass_path="typeclasses.objects.Object")
    obj.db_location = sheet.character
    obj.save(update_fields=["db_location"])
    item = ItemInstanceFactory(
        game_object=obj,
        holder_character_sheet=sheet,
        crafter_character_sheet=sheet if made else None,
        held_since=timezone.now() - timedelta(days=30),
        **kwargs,
    )
    if facet is not None:
        ItemFacetFactory(item_instance=item, facet=facet)
    return item
