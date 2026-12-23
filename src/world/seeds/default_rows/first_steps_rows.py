"""The stub missions that carry a new character from arrival to their anima ritual.

Two missions, because a step that waits for the ritual may only be the first step of a mission
(``MissionOption._durable_act_entry_node_error``): the first walks home and then to the Academy,
and the Academy's ritual teacher offers the second once the first is complete.

Every text is ``[PLACEHOLDER]`` and nothing else. Nothing changes in play until staff do the
part that depends on the grid: pick the rooms of the first mission's steps, set it as a
Beginning's prelude mission, and place the teacher. Until its rooms are picked a step is live
nowhere (``NodeLocationMode.ROOMS``), so it cannot be clicked through from the wrong place.
"""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING

from world.missions.constants import (
    ArcScope,
    ConflictMode,
    ExternalAct,
    MissionVisibility,
    NodeLocationMode,
    OptionKind,
    OptionSource,
)
from world.missions.models import MissionNode, MissionOption, MissionOptionRoute, MissionTemplate
from world.npc_services.constants import DrawMode, OfferKind
from world.npc_services.models import MissionOfferDetails, NPCRole, NPCServiceOffer
from world.seeds.default_rows.facts import Facts
from world.seeds.default_rows.specs import PLACEHOLDER, DefaultSpec, Relation, RowSpec

if TYPE_CHECKING:
    from django.db import models

    from core.identity_map import CacheGuard

GROUP = "First steps missions"
#: What a player or an author reads where words are still owed.
STUB = f"[{PLACEHOLDER}]"
FIRST_MISSION = f"{STUB} first steps: home, then the Academy"
RITUAL_MISSION = f"{STUB} first steps: learn the anima ritual"
#: The steps of the first mission, in order: node key, and what the step is for.
FIRST_MISSION_STEPS = ("go-home", "use-your-room", "go-to-the-academy")
RITUAL_STEP = "learn-the-ritual"


def _template(name: str, **extra: object) -> RowSpec:
    lookup = {"name": name}
    return RowSpec(
        group=GROUP,
        label=f"{name} (mission)",
        model=MissionTemplate,
        lookup=lookup,
        fields={
            **lookup,
            "summary": STUB,
            "epilogue": STUB,
            "level_band_min": 1,
            "level_band_max": 3,
            "risk_tier": 1,
            "arc_scope": ArcScope.GLOBAL,
            "cooldown": timedelta(0),
            "visibility": MissionVisibility.RESTRICTED,
        },
        **extra,
    )


def _node(mission: str, key: str, *, is_entry: bool, location_mode: NodeLocationMode) -> RowSpec:
    return RowSpec(
        group=GROUP,
        label=f"{mission}: step {key}",
        model=MissionNode,
        lookup={"template__name": mission, "key": key},
        fields={
            "key": key,
            # Left to the column default when false, so a row only claims what it sets.
            **({"is_entry": True} if is_entry else {}),
            "conflict_mode": ConflictMode.GROUP_VOTE,
            "flavor_text": STUB,
            "location_mode": location_mode,
        },
        relations=(Relation("template", MissionTemplate, {"name": mission}),),
    )


def _option(mission: str, key: str, **fields: object) -> RowSpec:
    """The one choice of the step ``key``, which has the step's own key."""
    return RowSpec(
        group=GROUP,
        label=f"{mission}: the choice at {key}",
        model=MissionOption,
        lookup={"node__template__name": mission, "node__key": key, "key": key},
        fields={
            "key": key,
            "order": 1,
            "source_kind": OptionSource.AUTHORED,
            "authored_ic_framing": STUB,
            **fields,
        },
        relations=(Relation("node", MissionNode, {"template__name": mission, "key": key}),),
    )


def _route(mission: str, key: str, target: str | None) -> RowSpec:
    """Where the choice at ``key`` leads; the mission ends there when ``target`` is ``None``."""
    option = {"node__template__name": mission, "node__key": key, "key": key}
    relations = [Relation("option", MissionOption, option)]
    if target is not None:
        relations.append(
            Relation("target_node", MissionNode, {"template__name": mission, "key": target})
        )
    return RowSpec(
        group=GROUP,
        label=f"{mission}: after {key}, " + (f"go on to {target}" if target else "the end"),
        model=MissionOptionRoute,
        lookup={f"option__{name}": value for name, value in option.items()},
        fields={"outcome_text": STUB},
        relations=tuple(relations),
    )


def _wait_for_the_first_mission(
    ritual_mission: models.Model, _credit: dict[str, object], _guard: CacheGuard
) -> list[models.Model]:
    """Open the ritual mission only to a character who finished the first one.

    The gate is the mission's own ``availability_rule``: a RESTRICTED mission with an empty one
    admits no player, whatever its offer says. It names the first mission by id, which the list
    cannot know before that is made, and finds it by its first step, since staff may have
    renamed it.
    """
    first = MissionTemplate.objects.get(nodes__key=FIRST_MISSION_STEPS[0], nodes__is_entry=True)
    ritual_mission.availability_rule = {
        "leaf": "has_completed_mission",
        "params": {"template_id": first.pk},
    }
    ritual_mission.save(update_fields=["availability_rule"])
    return []


def first_steps_rows(facts: Facts) -> list[DefaultSpec]:
    """The two stub missions, their steps, and the teacher's offer of the second."""
    ends = (*FIRST_MISSION_STEPS[1:], None)
    specs: list[DefaultSpec] = [_template(FIRST_MISSION)]
    specs += [
        _node(FIRST_MISSION, key, is_entry=index == 0, location_mode=NodeLocationMode.ROOMS)
        for index, key in enumerate(FIRST_MISSION_STEPS)
    ]
    for key, target in zip(FIRST_MISSION_STEPS, ends, strict=True):
        specs += [
            _option(FIRST_MISSION, key, option_kind=OptionKind.BRANCH),
            _route(FIRST_MISSION, key, target),
        ]
    first_step = {"template__name": FIRST_MISSION, "key": FIRST_MISSION_STEPS[0]}
    specs += [
        _template(
            RITUAL_MISSION,
            needs=(Relation("template", MissionNode, first_step),),
            after_create=_wait_for_the_first_mission,
        ),
        _node(
            RITUAL_MISSION,
            RITUAL_STEP,
            is_entry=True,
            location_mode=NodeLocationMode.ANYWHERE,
        ),
        _option(
            RITUAL_MISSION,
            RITUAL_STEP,
            option_kind=OptionKind.EXTERNAL_ACT,
            required_act=ExternalAct.ANIMA_RITUAL_LEARNED,
        ),
        _route(RITUAL_MISSION, RITUAL_STEP, None),
    ]
    teacher: dict[str, object] = (
        {"pk": facts.ritual_teacher_role}
        if facts.ritual_teacher_role is not None
        else {"name": f"{PLACEHOLDER} anima ritual teacher"}
    )
    offer = {
        **{f"role__{name}": value for name, value in teacher.items()},
        "label": f"{STUB} take the ritual mission",
    }
    specs += [
        RowSpec(
            group=GROUP,
            label="The ritual teacher offers the second mission",
            model=NPCServiceOffer,
            lookup=offer,
            fields={
                "label": offer["label"],
                "kind": OfferKind.MISSION,
                "draw_mode": DrawMode.MENU,
            },
            relations=(Relation("role", NPCRole, teacher),),
            needs=(Relation("mission_template", MissionTemplate, {"name": RITUAL_MISSION}),),
        ),
        RowSpec(
            group=GROUP,
            label="The offer gives the second mission",
            model=MissionOfferDetails,
            lookup={"mission_template__name": RITUAL_MISSION},
            fields={"role_cooldown_duration": timedelta(0)},
            relations=(
                Relation("offer", NPCServiceOffer, offer),
                Relation("role", NPCRole, teacher),
                Relation("mission_template", MissionTemplate, {"name": RITUAL_MISSION}),
            ),
        ),
    ]
    return specs
