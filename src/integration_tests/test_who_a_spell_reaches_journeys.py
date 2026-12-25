"""Journeys for who a spell outside a fight reaches (#5774).

Ysmay, Hobb and Bram are in the Taproom, which opens onto the Yard, where Wren stands. Each
test changes one thing. The expected results come from the issue: a spell reaches the people the
picker offers, a pick who has left is refused before the anima is paid, and harm to a whole room
needs a fight.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from django.test import tag
from evennia.objects.models import ObjectDB
from evennia.utils import create as evennia_create
from evennia.utils.idmapper.models import flush_cache

from actions.constants import CANNOT_SEE_THEM_MESSAGE, ActionTargetType
from actions.factories import ActionTemplateFactory
from integration_tests.harness import JourneyCase
from world.checks.test_helpers import force_check_outcome
from world.combat.models import CombatEncounter
from world.conditions.factories import ConditionCategoryFactory, ConditionTemplateFactory
from world.conditions.services import apply_condition, has_condition
from world.magic.factories import (
    BinaryEffectTypeFactory,
    CharacterAnimaFactory,
    CharacterTechniqueFactory,
    TechniqueAppliedConditionFactory,
    TechniqueFactory,
    ThreadFactory,
)
from world.magic.models import CharacterAnima
from world.magic.models.techniques import ConditionTargetKind, Technique
from world.mechanics.constants import PropertyHolder
from world.mechanics.factories import AerialPropertyFactory, PrerequisiteFactory
from world.scenes.models import Persona
from world.scenes.place_services import ensure_scene_for_location
from world.scenes.services import active_persona_for_sheet, create_mask, set_active_persona
from world.traits.factories import CheckSystemSetupFactory
from world.traits.models import CheckOutcome
from world.vitals.models import CharacterVitals

if TYPE_CHECKING:
    from rest_framework.response import Response

    from world.conditions.models import ConditionTemplate

#: Existing refusals, quoted from the services that already say them.
NOT_THIS_TARGET = "Target does not meet this technique's targeting requirement."
NO_PULL_AT_AN_ENEMY = "Pulls cannot be declared on hostile casts."
HARMS_A_WHOLE_ROOM = "A spell that harms everybody in a room can only be cast in a fight."
CAST = "/api/action-requests/cast/"


def face_of(character: ObjectDB) -> Persona:
    """The face ``character`` wears now."""
    return active_persona_for_sheet(character.character_sheet)


class WhoASpellReaches(JourneyCase):
    """Ysmay casts at one person, at several and at the room. Nobody has posed."""

    ANIMA = 20

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        taproom, yard = cls.make_room("The Taproom"), cls.make_room("The Yard")
        for room in (taproom, yard):
            profile = room.room_profile
            profile.is_public = True
            profile.save()
        evennia_create.create_object(
            "typeclasses.exits.Exit", key="out", location=taproom, destination=yard
        )
        cls.taproom_pk = taproom.pk
        cls.ysmay_pk = cls.make_player("Ysmay", room=taproom).pk
        cls.hobb_pk = cls.make_player("Hobb", room=taproom).pk
        cls.bram_pk = cls.make_player("Bram", room=taproom).pk
        cls.wren_pk = cls.make_player("Wren", room=yard).pk
        flush_cache()

    @property
    def ysmay(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.ysmay_pk)

    @property
    def hobb(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.hobb_pk)

    @property
    def bram(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.bram_pk)

    @property
    def wren(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.wren_pk)

    def setUp(self) -> None:
        super().setUp()
        CheckSystemSetupFactory.create()
        self.blessing = ConditionTemplateFactory(name="Blessed")
        for character in (self.ysmay, self.hobb, self.bram):
            CharacterVitals.objects.create(
                character_sheet=character.character_sheet,
                health=50,
                max_health=50,
                base_max_health=50,
            )
        CharacterAnimaFactory(
            character=self.ysmay.character_sheet, current=self.ANIMA, maximum=self.ANIMA
        )
        self.scene = ensure_scene_for_location(ObjectDB.objects.get(pk=self.taproom_pk))

    def blessing_on(self, target_type: str) -> Technique:
        return self.spell(target_type, self.blessing, ConditionTargetKind.ALLY)

    def spell(self, target_type: str, condition: ConditionTemplate, target_kind: str) -> Technique:
        """A spell Ysmay knows that lays ``condition`` on whoever it reaches."""
        technique = TechniqueFactory(
            effect_type=BinaryEffectTypeFactory(),
            damage_profile=False,
            action_template=ActionTemplateFactory(),
            target_type=target_type,
            anima_cost=5,
        )
        TechniqueAppliedConditionFactory(
            technique=technique,
            condition=condition,
            target_kind=target_kind,
            minimum_success_level=0,
        )
        CharacterTechniqueFactory(character=self.ysmay.character_sheet, technique=technique)
        return technique

    def cast(self, technique: Technique, picked: list[int] | None = None) -> Response:
        sent: dict[str, Any] = {
            "scene": self.scene.pk,
            "initiator_persona": face_of(self.ysmay).pk,
            "technique_id": technique.pk,
        }
        if picked is not None:
            sent["target_persona_ids"] = picked
        with force_check_outcome(CheckOutcome.objects.get(name="Success")):
            return self.api(self.account_of(self.ysmay)).post(CAST, sent, format="json")

    def offered(self) -> dict[str, int]:
        """The picker's list, as Ysmay's page reads it: a name and a persona id."""
        people = self.api(self.account_of(self.ysmay)).get(
            f"/api/actions/characters/{self.ysmay_pk}/people-here/"
        )
        return {row["name"]: row["persona_id"] for row in people.json()}

    def blessed(self) -> list[str]:
        everyone = (self.ysmay, self.hobb, self.bram, self.wren)
        return [each.key for each in everyone if has_condition(each, self.blessing)]

    @tag("regression")
    def test_a_spell_that_harms_a_whole_room_is_refused_outside_a_fight(self) -> None:
        """Regression for #5774. It struck everybody in the room with no fight begun."""
        curse = ConditionTemplateFactory(name="Cursed")
        technique = self.spell(ActionTargetType.AREA, curse, ConditionTargetKind.ENEMY)

        cast = self.cast(technique)

        self.assertEqual(cast.status_code, 400, cast.content)
        self.assertEqual(cast.json()["detail"], [HARMS_A_WHOLE_ROOM])
        self.assertIn(HARMS_A_WHOLE_ROOM, self.telnet(self.ysmay, f"cast {technique.name}"))
        self.assertFalse(CombatEncounter.objects.exists())
        self.assertFalse(has_condition(self.hobb, curse))
        self.assertEqual(self.anima_left(), self.ANIMA)

    def cast_at_one(self, technique: Technique, persona_id: int) -> Response:
        sent = {
            "scene": self.scene.pk,
            "initiator_persona": face_of(self.ysmay).pk,
            "technique_id": technique.pk,
            "target_persona": persona_id,
        }
        with force_check_outcome(CheckOutcome.objects.get(name="Success")):
            return self.api(self.account_of(self.ysmay)).post(CAST, sent, format="json")

    @tag("regression")
    def test_a_spell_at_one_person_who_has_left_is_refused(self) -> None:
        """Regression for #5774. A person who had posed and left was still reached."""
        technique = self.blessing_on(ActionTargetType.SINGLE)
        bram = self.offered()["Bram"]
        self.telnet(self.bram, "pose bows.")
        self.telnet(self.bram, "out")

        typed = self.telnet(self.ysmay, f"cast {technique.name} at Bram")
        cast = self.cast_at_one(technique, bram)

        self.assertIn(CANNOT_SEE_THEM_MESSAGE, typed)
        self.assertEqual(cast.status_code, 400, cast.content)
        self.assertIn(CANNOT_SEE_THEM_MESSAGE, str(cast.json()))
        entered = self.web(
            self.ysmay, "entrance", technique_id=technique.pk, target_persona_id=bram
        )
        self.assertEqual(entered.detail.message, CANNOT_SEE_THEM_MESSAGE)
        self.assertEqual((self.blessed(), self.anima_left()), ([], self.ANIMA))

    @tag("regression")
    def test_whether_she_sees_the_target_is_asked_first(self) -> None:
        """Regression for #5774. Bram cannot fly, and the spell reaches only somebody who can.
        Ysmay reads that while he is here, and that she cannot see him once he has left."""
        technique = self.blessing_on(ActionTargetType.SINGLE)
        technique.target_prerequisites.add(
            PrerequisiteFactory(
                property=AerialPropertyFactory(),
                property_holder=PropertyHolder.TARGET,
                minimum_value=1,
            )
        )
        bram = self.offered()["Bram"]
        here = self.cast_at_one(technique, bram)
        self.assertEqual(here.json()["detail"], [NOT_THIS_TARGET])
        self.telnet(self.bram, "out")

        gone = self.cast_at_one(technique, bram)

        self.assertEqual(gone.status_code, 400, gone.content)
        self.assertEqual(gone.json()["detail"], CANNOT_SEE_THEM_MESSAGE)

    @tag("regression")
    def test_a_typed_spell_that_pulls_a_thread_at_an_enemy_is_answered(self) -> None:
        """Regression for #5774. A pull belongs to the fight, and she read no refusal at all."""
        curse = ConditionTemplateFactory(name="Cursed")
        technique = self.spell(ActionTargetType.SINGLE, curse, ConditionTargetKind.ENEMY)
        ThreadFactory(owner=self.ysmay.character_sheet, name="Ember")
        # A typed target is somebody who has posed in the scene.
        self.telnet(self.hobb, "pose nods.")

        told = self.telnet(self.ysmay, f"cast {technique.name} at Hobb pull=Ember")

        self.assertIn(NO_PULL_AT_AN_ENEMY, told)
        self.assertFalse(has_condition(self.hobb, curse))
        self.assertEqual(self.anima_left(), self.ANIMA)

    def anima_left(self) -> int:
        return CharacterAnima.objects.get(character=self.ysmay.character_sheet).current

    @tag("regression")
    def test_a_picked_person_who_has_not_posed_is_reached(self) -> None:
        """Regression for #5774. The anima was paid and the person was dropped."""
        self.assertEqual(sorted(self.offered()), ["Bram", "Hobb", "Ysmay"])

        cast = self.cast(
            self.blessing_on(ActionTargetType.FILTERED_GROUP), [self.offered()["Hobb"]]
        )

        self.assertEqual(cast.status_code, 201, cast.content)
        self.assertEqual(self.blessed(), ["Hobb"])

    @tag("regression")
    def test_a_caster_who_picks_herself_is_reached(self) -> None:
        """Regression for #5774. The picker offers the caster, and the spell passed her by."""
        offered = self.offered()
        technique = self.blessing_on(ActionTargetType.FILTERED_GROUP)
        self.assertEqual(self.cast(technique, [offered["Ysmay"], offered["Bram"]]).status_code, 201)
        self.assertEqual(self.blessed(), ["Ysmay", "Bram"])

    @tag("regression")
    def test_a_spell_on_the_room_reaches_who_is_in_it_now(self) -> None:
        """Regression for #5774. It reached who had posed: gone people, and not quiet ones."""
        self.telnet(self.bram, "pose bows.")
        self.telnet(self.bram, "out")

        cast = self.cast(self.blessing_on(ActionTargetType.AREA))

        self.assertEqual(cast.status_code, 201, cast.content)
        self.assertEqual(self.blessed(), ["Hobb"])

    @tag("regression")
    def test_a_picked_person_who_has_left_is_refused_before_the_anima_is_paid(self) -> None:
        """Regression for #5774. The cast went ahead and the anima was spent."""
        picked = self.offered()
        self.telnet(self.bram, "pose bows.")
        self.telnet(self.bram, "out")

        cast = self.cast(
            self.blessing_on(ActionTargetType.FILTERED_GROUP), [picked["Hobb"], picked["Bram"]]
        )

        self.assertEqual(cast.status_code, 400, cast.content)
        self.assertIn(CANNOT_SEE_THEM_MESSAGE, str(cast.json()))
        self.assertEqual((self.blessed(), self.anima_left()), ([], self.ANIMA))

    @tag("regression")
    def test_a_hidden_person_is_neither_offered_nor_reached(self) -> None:
        """Regression for #5774. Somebody who posed and then hid was still reached."""
        self.telnet(self.bram, "pose bows.")
        veil = ConditionTemplateFactory(
            name="Veil",
            category=ConditionCategoryFactory(name="Veiled", conceals_from_perception=True),
        )
        apply_condition(self.bram, veil)

        self.assertEqual(sorted(self.offered()), ["Hobb", "Ysmay"])
        cast = self.cast(self.blessing_on(ActionTargetType.AREA))

        self.assertEqual(cast.status_code, 201, cast.content)
        self.assertEqual(self.blessed(), ["Hobb"])
        self.assertNotIn("Bram", cast.content.decode())

    @tag("regression")
    def test_a_masked_person_is_reached_and_stays_masked(self) -> None:
        """Regression for #5774. A mask put on after the last pose was not reached."""
        create_mask(self.bram.character_sheet, name="The Heron")
        offered = self.offered()
        self.assertEqual(sorted(offered), ["Hobb", "The Heron", "Ysmay"])

        cast = self.cast(self.blessing_on(ActionTargetType.FILTERED_GROUP), [offered["The Heron"]])

        self.assertEqual(cast.status_code, 201, cast.content)
        self.assertEqual(self.blessed(), ["Bram"])
        self.assertNotIn("Bram", cast.content.decode())
        # The mask comes off: the old face is no longer somebody she can pick.
        set_active_persona(self.bram.character_sheet, self.bram.character_sheet.primary_persona)
        again = self.cast(self.blessing_on(ActionTargetType.FILTERED_GROUP), [offered["The Heron"]])
        self.assertEqual(again.status_code, 400)
        self.assertNotIn("Bram", again.content.decode())
