"""Fuzz: who perceives the dream side in place of the room she lies in (#2287, #5381).

The owner's rules: "A sleeper enters the dream world only with a gift for it or a magical
condition that lets them in" (ruling 58), and "A sleeping character perceives the dream side
only while they hold a condition marked as opening it. A gift or a magical effect gives that
condition. An unconscious character is unchanged" (call 100). ``perceives_dreamside`` adds
that "the dead do NOT ... so death always wins", and that the mark counts on "an active
condition whose template, or the stage it is at" carries it.

The oracle is those sentences, one line each. A room's speech is checked against the same
truth: the room is not heard by the ones who dream, and by nobody else is it missed.
"""

from __future__ import annotations

from django.utils import timezone
from evennia.utils import create
from evennia.utils.idmapper.models import flush_cache
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from flows.service_functions.communication import _dreamside_occupants
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.conditions.constants import UNCONSCIOUS_CONDITION_NAME
from world.conditions.factories import (
    ConditionInstanceFactory,
    ConditionStageFactory,
    ConditionTemplateFactory,
)
from world.conditions.models import ConditionStage, ConditionTemplate
from world.conditions.services import remove_condition
from world.mechanics.factories import OpensDreamsidePropertyFactory
from world.vitals.constants import SLEEPING_CONDITION_NAME, CharacterLifeState
from world.vitals.factories import CharacterVitalsFactory
from world.vitals.services import perceives_dreamside

#: What she holds besides sleep. Only the first two let a sleeper in.
OPENING = {"marked": True, "marked at this stage": True}
CLOSED = ["marked at a later stage", "plain", "marked but suppressed", "marked but ended"]


class WhoDreams(HypothesisTestCase):
    """Every mix of sleep, unconsciousness, death and the conditions that open the way."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        opens = OpensDreamsidePropertyFactory()
        ConditionTemplateFactory(name=UNCONSCIOUS_CONDITION_NAME)
        ConditionTemplateFactory(name=SLEEPING_CONDITION_NAME)
        ConditionTemplateFactory(name="Dreaming plain")
        ConditionTemplateFactory(name="Dreaming marked").properties.add(opens)
        staged = ConditionTemplateFactory(name="Dreaming staged")
        ConditionStageFactory(condition=staged, stage_order=1)
        ConditionStageFactory(condition=staged, stage_order=2).properties.add(opens)
        flush_cache()

    def _hold(self, sheet: CharacterSheet, what: str) -> None:
        name = {"plain": "Dreaming plain"}.get(what, "Dreaming marked")
        if what in {"marked at this stage", "marked at a later stage"}:
            stage = ConditionStage.objects.get(
                condition__name="Dreaming staged", stage_order=2 if "this" in what else 1
            )
            ConditionInstanceFactory(
                target=sheet.character, condition=stage.condition, current_stage=stage
            )
            return
        template = ConditionTemplate.objects.get(name=name)
        ConditionInstanceFactory(
            target=sheet.character, condition=template, is_suppressed="suppressed" in what
        )
        if "ended" in what:
            remove_condition(sheet.character, template)

    @settings(max_examples=80)
    @given(
        asleep=st.booleans(),
        unconscious=st.booleans(),
        dead=st.booleans(),
        holds=st.sampled_from([None, *OPENING, *CLOSED]),
    )
    @example(asleep=True, unconscious=False, dead=False, holds="marked")
    @example(asleep=True, unconscious=False, dead=False, holds="marked at this stage")
    @example(asleep=True, unconscious=False, dead=False, holds="marked at a later stage")
    @example(asleep=True, unconscious=False, dead=False, holds="marked but suppressed")
    @example(asleep=True, unconscious=False, dead=False, holds="marked but ended")
    @example(asleep=True, unconscious=False, dead=False, holds="plain")
    @example(asleep=False, unconscious=False, dead=False, holds="marked")
    @example(asleep=False, unconscious=True, dead=False, holds=None)
    @example(asleep=False, unconscious=True, dead=True, holds=None)
    @example(asleep=True, unconscious=False, dead=True, holds="marked")
    def test_the_living_dream_unconscious_or_asleep_with_a_way_in(
        self, asleep: bool, unconscious: bool, dead: bool, holds: str | None
    ) -> None:
        flush_cache()
        room = create.create_object("typeclasses.rooms.Room", key="Dormitory", nohome=True)
        sheet = CharacterSheetFactory()
        CharacterVitalsFactory(
            character_sheet=sheet,
            life_state=CharacterLifeState.DEAD if dead else CharacterLifeState.ALIVE,
            died_at=timezone.now() if dead else None,
        )
        waking = CharacterSheetFactory()
        CharacterVitalsFactory(character_sheet=waking)
        for body in (sheet.character, waking.character):
            body.location = room
        for lying, name in (
            (asleep, SLEEPING_CONDITION_NAME),
            (unconscious, UNCONSCIOUS_CONDITION_NAME),
        ):
            if lying:
                ConditionInstanceFactory(
                    target=sheet.character, condition=ConditionTemplate.objects.get(name=name)
                )
        if holds is not None:
            self._hold(sheet, holds)

        if dead:
            dreams = False
        elif unconscious:
            dreams = True
        else:
            dreams = asleep and holds in OPENING

        assert perceives_dreamside(sheet) == dreams
        assert not perceives_dreamside(waking)
        assert [body.pk for body in _dreamside_occupants(room)] == [sheet.character.pk] * dreams
