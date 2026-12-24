"""The harms a fight deals to a character, and what answers a blow that reaches her (#5691).

``deal_harm`` owns what every harm does. This module holds what a fight adds: the row its rolls
share, and the reactions that run once health is lowered and before the injuries roll. A
reaction may give her a condition that stops her knockout, so that order decides who stands.
"""

from __future__ import annotations

from collections.abc import Callable
import contextlib
from dataclasses import dataclass
from typing import TYPE_CHECKING

from flows.constants import EventName
from flows.events.payloads import CharacterIncapacitatedPayload, DamageAppliedPayload
from world.combat import services as _svc
from world.combat.models import CombatOpponent, CombatParticipant
from world.combat.services.encounter.death_gate import _emit_death_gate
from world.combat.services.npc.sustained import _apply_sustained_erosion_rider
from world.mechanics.meters import definition, preview
from world.vitals.harm.types import Harm, HarmTaken

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from flows.events.payloads import DamageSource
    from typeclasses.characters import Character
    from world.conditions.models import DamageType
    from world.conditions.types import DamageInteractionResult
    from world.scenes.models import Interaction


@dataclass(frozen=True, kw_only=True)
class FightHarm(Harm):
    """An attack on a fighter, whether or not it reached her.

    One that was evaded, cancelled or stopped whole is a harm of 0: nothing reacts to it, and it
    still rolls the knockout of a character in the knockout band.

    ``row`` returns the attack's one shared Interaction, so every target of an NPC action is
    recorded on the same row (#864). ``record_defense`` writes her defense roll on it, given the
    damage dealt: after what answers the blow and before her injuries, the order they are read in.
    """

    row: Callable[[], Interaction] | None = None
    record_defense: Callable[[int], None] | None = None

    def interaction(self) -> Interaction | None:
        return self.row() if self.row is not None else None

    def landed(self, taken: HarmTaken) -> None:
        if self.record_defense is not None:
            self.record_defense(taken.damage_dealt)


@dataclass(frozen=True, kw_only=True)
class Blow(FightHarm):
    """An attack that reached her, though what soaks it may have left 0. Built by ``blow_at``.

    Emits, in ``room`` (nothing for a character with no location):

    - DAMAGE_APPLIED, then the strike-back wards on her answer (#4584);
    - CHARACTER_INCAPACITATED, only on the way into the knockout band and only when the death
      gate does not also fire;
    - CHARACTER_KILLED, when the blow calls for a death check or ``force_death`` is set.

    ``reported_type`` is the damage type DAMAGE_APPLIED names: a flow that answered
    DAMAGE_PRE_APPLY may have changed it, while her injuries keep the attack's own. ``reacting``
    is entered around the reactions: a blow her dodge or barrier already answered stays answered.
    """

    participant: CombatParticipant
    room: ObjectDB | None
    source: DamageSource
    reported_type: DamageType | None
    health_before: int
    force_death: bool = False
    reacting: Callable[[], contextlib.AbstractContextManager[None]] = contextlib.nullcontext
    damage_interaction: DamageInteractionResult | None = None  # (#2018)

    def landed(self, taken: HarmTaken) -> None:
        with self.reacting():
            if self.room is not None:
                self._emit_reactions(taken, self.room)
            # A sustained action's absorption budget is eroded by the FINAL applied damage,
            # never by damage that did not land (#2705).
            _apply_sustained_erosion_rider(self.participant, taken.damage_dealt)
        super().landed(taken)

    def settled(self, taken: HarmTaken) -> None:
        """Roll the wound triggers a knockout-band blow held back, now her knockout is decided.

        One who passed fights on and rolls; ``fire_wound_triggers`` skips one it left unable to
        act (#4802).
        """
        if self.room is None or not taken.knockout_eligible:
            return
        from world.conditions.services import place_cast_scope  # noqa: PLC0415

        # A blow reflected back during her own cast lands inside that cast's scope; a wound
        # roll is no cast, so it takes no casting penalty from a place condition (#3771).
        with place_cast_scope(self._character.pk, None, frozenset()):
            self._fire_wound_triggers(taken)

    @property
    def _character(self) -> Character:
        return self.participant.character_sheet.character

    def _kills(self, taken: HarmTaken) -> bool:
        return taken.death_eligible or self.force_death

    def _emit_reactions(self, taken: HarmTaken, room: ObjectDB) -> None:
        applied_payload = DamageAppliedPayload(
            target=self._character,
            amount_dealt=taken.damage_dealt,
            damage_type=self.reported_type,
            source=self.source,
            hp_after=taken.health_after,
        )
        _svc.emit_event(EventName.DAMAGE_APPLIED, applied_payload, location=room)
        _answer_with_strike_backs(applied_payload)
        if not taken.knockout_eligible:
            self._fire_wound_triggers(taken)
        if self._kills(taken):
            _emit_death_gate(self._character, room)
        elif taken.knockout_eligible and not self._was_in_knockout_band(taken):
            _svc.emit_event(
                EventName.CHARACTER_INCAPACITATED,
                CharacterIncapacitatedPayload(
                    character=self._character,
                    source_event=EventName.DAMAGE_PRE_APPLY,
                ),
                location=room,
            )

    def _was_in_knockout_band(self, taken: HarmTaken) -> bool:
        vitals = self.participant.character_sheet.vitals
        facts = {
            "maximum": taken.max_health,
            "points": self.health_before,
            "amount": taken.damage_dealt,
        }
        spec = definition(vitals, "health")
        return bool(preview(spec, "knockout", self.health_before, facts=facts).effects)

    def _fire_wound_triggers(self, taken: HarmTaken) -> None:
        """Roll her loss of control for the wounds this blow crossed; a killing blow rolls none."""
        if taken.health_after < 0 or self._kills(taken):
            return
        # Lazy import: world.conditions.control_loss imports checks and magic services.
        from world.conditions.control_loss import fire_wound_triggers  # noqa: PLC0415

        fire_wound_triggers(
            self._character,
            health_before=self.health_before,
            health_after=taken.health_after,
            max_health=taken.max_health,
        )


def _answer_with_strike_backs(applied_payload: DamageAppliedPayload) -> None:
    """Let each strike-back ward on the struck PC answer the blow, oldest first (#4584).

    Read here, where the hit has landed, from the wards' own retaliation fields
    (``retaliating_instances``), not through a seeded flow. ``strike_back`` decides
    whether the blow is answered (an NPC striker, damage dealt, the fee paid).
    A hit from anything but a ``CombatOpponent`` can never be answered (PCs roll,
    NPCs are targets), so it skips the wards query.
    """
    if applied_payload.amount_dealt <= 0:
        return
    if not isinstance(applied_payload.source.ref, CombatOpponent):
        return
    # Lazy imports: magic.services imports combat.services.
    from world.conditions.services import retaliating_instances  # noqa: PLC0415
    from world.magic.services.effect_handlers import strike_back  # noqa: PLC0415

    for instance in retaliating_instances(applied_payload.target):
        strike_back(payload=applied_payload, instance=instance)
