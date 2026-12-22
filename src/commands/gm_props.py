"""GM stage-prop improv telnet namespace (#2503) — the ``stage`` command.

Thin sub-verb forms over the GM staging actions (``actions/definitions/gm_props.py``), the same
seam a web "stage a prop" button dispatches through. No business logic lives here — the GM gate,
the curated ItemTemplate/Property name lookups, and the actual staging all live in the actions.
"""

from __future__ import annotations

from actions.definitions.gm_props import (
    KindleResonanceAction,
    MarkSubstanceAbsentAction,
    MarkSubstancePresentAction,
    StagePropAction,
    StagePropertyAction,
)
from commands.command import DispatchCommand
from commands.syntax.forms import Form


class CmdStage(DispatchCommand):
    """GM improv: create a prop, or tag an object with a property, mid-scene.

    stage prop makes a prop from an item template. stage property tags an object, or the room
    when none is named. stage present marks a substance present here for this scene and
    stage absent removes that mark. stage kindle kindles a character's resonance for this scene;
    the strength is its name or rank, the weakest when left out. stage kindle here=<resonance>
    kindles it for everyone here who has it in their aura. stage positions lays a position
    blueprint over the room, and stage situation places authored scenario content in the room.
    """

    key = "stage"
    locks = "cmd:all()"
    forms = (
        Form("<item_template>", StagePropAction, sub_verb="prop"),
        Form("<property>[=<target>]", StagePropertyAction, sub_verb="property"),
        Form("<substance>", MarkSubstancePresentAction, sub_verb="present"),
        Form("<substance>", MarkSubstanceAbsentAction, sub_verb="absent"),
        Form("<target>=<kindle>", KindleResonanceAction, sub_verb="kindle"),
    )
