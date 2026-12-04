"""Journeys for a Mage Scar's spot on the body and sight text (#5403).

Ysmay resolves a pending scar with a spot and a sight text, changes both afterwards, and
cannot change a scar another character also bears.
"""

from __future__ import annotations

from integration_tests.harness import JourneyCase
from world.conditions.factories import ConditionInstanceFactory
from world.magic.constants import MIN_ALTERATION_DESCRIPTION_LENGTH, AlterationTier
from world.magic.factories import (
    AffinityFactory,
    MagicalAlterationTemplateFactory,
    PendingAlterationFactory,
    ResonanceFactory,
)
from world.magic.models import MagicalAlterationTemplate

SCARS_URL = "/api/magic/mage-scars/"
PENDING_URL = "/api/magic/pending-alterations/"
NOT_CHANGEABLE_LINE = "That Mage Scar cannot be changed."


class MageScarLookJourneyTests(JourneyCase):
    def setUp(self) -> None:
        super().setUp()
        self.room = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.sheet = self.ysmay.sheet_data
        affinity = AffinityFactory(name="Abyssal")
        self.pending = PendingAlterationFactory(
            character=self.sheet,
            tier=AlterationTier.MARKED,
            origin_affinity=affinity,
            origin_resonance=ResonanceFactory(name="Shadow", affinity=affinity),
        )

    def resolve(self, **extra):
        body = {
            "name": "<scar name>",
            "player_description": "A" * MIN_ALTERATION_DESCRIPTION_LENGTH,
            "observer_description": "B" * MIN_ALTERATION_DESCRIPTION_LENGTH,
            **extra,
        }
        return self.api(self.account_of(self.ysmay)).post(
            f"{PENDING_URL}{self.pending.pk}/resolve/", body, format="json"
        )

    def listed(self, character) -> list[dict]:
        response = self.api(self.account_of(character)).get(SCARS_URL)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["results"]

    def test_she_places_a_scar_when_she_resolves_it_and_moves_it_later(self) -> None:
        refused = self.resolve(sight_text="{name.__class__}")
        self.assertEqual(refused.status_code, 400, refused.content)

        resolved = self.resolve(body_region="neck", sight_text="{name} <sight>.")
        self.assertEqual(resolved.status_code, 200, resolved.content)

        [scar] = self.listed(self.ysmay)
        self.assertEqual(scar["name"], "<scar name>")
        self.assertEqual(scar["body_region"], "neck")
        self.assertEqual(scar["sight_text"], "{name} <sight>.")

        client = self.api(self.account_of(self.ysmay))
        moved = client.post(
            f"{SCARS_URL}{scar['id']}/look/", {"body_region": "face"}, format="json"
        )
        self.assertEqual(moved.status_code, 200, moved.content)
        # A field left out is kept.
        self.assertEqual(moved.json()["body_region"], "face")
        self.assertEqual(moved.json()["sight_text"], "{name} <sight>.")

        stranger = self.make_player("Hobb", room=self.room)
        self.assertEqual(self.listed(stranger), [])
        theirs = self.web(stranger, "set_scar_look", scar_id=scar["id"], sight_text="").detail
        self.assertFalse(theirs.success)
        self.assertEqual(theirs.message, NOT_CHANGEABLE_LINE)

    def test_a_scar_another_character_also_bears_is_not_hers_to_change(self) -> None:
        shared = MagicalAlterationTemplateFactory(authored_by=self.account_of(self.ysmay))
        mine = ConditionInstanceFactory(target=self.ysmay, condition=shared.condition_template)
        other = self.make_player("Hobb", room=self.room)
        ConditionInstanceFactory(target=other, condition=shared.condition_template)

        self.assertEqual(self.listed(self.ysmay), [])
        refused = self.web(self.ysmay, "set_scar_look", scar_id=mine.pk, body_region="face").detail
        self.assertFalse(refused.success)
        self.assertEqual(refused.message, NOT_CHANGEABLE_LINE)

    def test_the_typed_line_takes_a_spot(self) -> None:
        told = self.telnet(
            self.ysmay,
            f"magescar resolve {self.pending.pk} name=Veins player={'a' * 40} "
            f"observer={'b' * 40} spot=neck",
        )

        self.assertIn("You resolve the Mage Scar 'Veins'.", told)
        template = MagicalAlterationTemplate.objects.get(condition_template__name="Veins")
        self.assertEqual(template.body_region, "neck")
