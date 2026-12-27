"""The Soulfray ladder that the tests about its stages share (#4089).

Call ``build_ladder``/``stock``/``shared_pool`` only from ``setUpTestData``:
``stock`` re-points a stage's pool, and a row re-pointed inside a test method
is an identity-mapped instance whose Python attribute outlives the rollback.
"""

from __future__ import annotations

from dataclasses import dataclass

from actions.factories import ConsequencePoolEntryFactory, ConsequencePoolFactory
from actions.models import ConsequencePool
from world.checks.factories import ConsequenceFactory
from world.conditions.factories import (
    ConditionStageFactory,
    SoulfrayTemplateFactory,
)
from world.conditions.models import ConditionStage, ConditionTemplate
from world.magic.factories import ensure_soulfray_config
from world.traits.factories import CheckOutcomeFactory
from world.traits.models import CheckOutcome

STAGE_SPECS = (
    ("Fraying", 1),
    ("Tearing", 6),
    ("Ripping", 16),
    ("Sundering", 36),
    ("Unravelling", 66),
)
OUTCOME_SPECS = (
    ("Critical Failure", -3),
    ("Failure", -1),
    ("Partial Success", 0),
    ("Success", 1),
    ("Critical Success", 3),
)


@dataclass
class Ladder:
    template: ConditionTemplate
    stages: list[ConditionStage]
    outcomes: dict[str, CheckOutcome]

    def stage(self, name: str) -> ConditionStage:
        return next(stage for stage in self.stages if stage.name == name)

    @property
    def outcome_list(self) -> list[CheckOutcome]:
        return sorted(self.outcomes.values(), key=lambda outcome: outcome.success_level)


def build_ladder() -> Ladder:
    template = SoulfrayTemplateFactory()
    ensure_soulfray_config()
    stages = [
        ConditionStageFactory(
            condition=template,
            stage_order=order,
            name=name,
            severity_threshold=threshold,
            rounds_to_next=None,
            description="PLACEHOLDER stage warning",
        )
        for order, (name, threshold) in enumerate(STAGE_SPECS, start=1)
    ]
    outcomes = {
        name: CheckOutcomeFactory(name=name, success_level=level) for name, level in OUTCOME_SPECS
    }
    return Ladder(template=template, stages=stages, outcomes=outcomes)


def stock(  # noqa: PLR0913 - every knob is a scenario the tests name explicitly
    stage: ConditionStage,
    ladder: Ladder,
    *,
    tiers: tuple[str, ...] | None = None,
    weight: int = 3,
    lethal_tier: str | None = None,
    lethal_weight: int = 1,
    parent: ConsequencePool | None = None,
) -> ConsequencePool:
    """Give ``stage`` its own pool: one row per tier labelled "<stage> <tier>", plus a lethal
    row."""
    pool = ConsequencePoolFactory(name=f"Soulfray - {stage.name}", parent=parent)
    for name in tiers if tiers is not None else tuple(ladder.outcomes):
        ConsequencePoolEntryFactory(
            pool=pool,
            consequence=ConsequenceFactory(
                outcome_tier=ladder.outcomes[name], label=f"{stage.name} {name}", weight=weight
            ),
        )
    if lethal_tier is not None:
        ConsequencePoolEntryFactory(
            pool=pool,
            consequence=ConsequenceFactory(
                outcome_tier=ladder.outcomes[lethal_tier],
                label=f"{stage.name} death",
                weight=lethal_weight,
                character_loss=True,
            ),
        )
    stage.consequence_pool = pool
    stage.save(update_fields=["consequence_pool"])
    return pool


def shared_pool(
    ladder: Ladder, tiers: tuple[str, ...], name: str = "Soulfray - common"
) -> ConsequencePool:
    """A parentless pool no stage uses, with one row per tier labelled "common <tier>"."""
    pool = ConsequencePoolFactory(name=name)
    for tier in tiers:
        ConsequencePoolEntryFactory(
            pool=pool,
            consequence=ConsequenceFactory(
                outcome_tier=ladder.outcomes[tier], label=f"common {tier}", weight=1
            ),
        )
    return pool
