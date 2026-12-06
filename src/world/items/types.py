"""Type definitions for the items app."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from world.checks.types import CheckResult
    from world.forms.models import FormTrait, FormTraitOption
    from world.items.models import ItemFacet, ItemInstance, ItemStyle, QualityTier
    from world.mechanics.types import AppliedEffect
    from world.traits.models import CheckOutcome


@dataclass(frozen=True)
class FacetCraftResult:
    """Outcome of a facet-crafting attempt."""

    attached: bool
    outcome: CheckOutcome | None
    item_facet: ItemFacet | None
    quality_tier: QualityTier | None
    consumed: dict | None = None
    consequence_label: str | None = None


@dataclass(frozen=True)
class StyleCraftResult:
    """Outcome of a style-crafting attempt."""

    attached: bool
    outcome: CheckOutcome | None
    item_style: ItemStyle | None
    quality_tier: QualityTier | None
    consumed: dict | None = None
    consequence_label: str | None = None


@dataclass(frozen=True)
class ItemCreateResult:
    """Outcome of an item-creation crafting attempt."""

    created: bool
    outcome: CheckOutcome | None
    item_instance: ItemInstance | None
    quality_tier: QualityTier | None
    consumed: dict | None = None
    consequence_label: str | None = None
    # ItemAccent rows that realized (#2878); () when none requested/realized.
    accents: tuple = ()
    # ItemStyle rows that took at making (#2985); () when none requested/took.
    styles: tuple = ()


@dataclass(frozen=True)
class UseItemResult:
    """Outcome of using an item: effects applied, charges left, destruction.

    ``check_line`` is the on-use roll's line when no row holds it (the user is in neither a
    fight nor a scene); the use returns it to the user in its own response.
    ``wears_kit_disguise`` says this use put on a kit disguise worn as a persona, whose editor
    the web opens.
    """

    applied_effects: list[AppliedEffect] = field(default_factory=list)
    charges_remaining: int = 0
    destroyed: bool = False
    soft_deleted: bool = False
    check_result: CheckResult | None = None
    check_line: str = ""
    appearance_changes: list[tuple[FormTrait, FormTraitOption]] = field(default_factory=list)
    wears_kit_disguise: bool = False


@dataclass(frozen=True)
class MeaningSignal:
    """One fact that makes an item matter to a holder, worth ``points`` (#4500)."""

    kind: str  # MeaningSignalKind
    points: int
    detail: str


@dataclass(frozen=True)
class ItemMeaning:
    """What an item means to one holder: its signals, and their sum as meaning points."""

    signals: tuple[MeaningSignal, ...] = ()

    @property
    def points(self) -> int:
        return sum(signal.points for signal in self.signals)
