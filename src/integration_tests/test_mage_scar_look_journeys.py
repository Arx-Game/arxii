"""Journeys for a Mage Scar's spot on the body and sight text (#5403).

Ysmay resolves a pending scar with a spot and a sight text and changes both afterwards. On
a scar another character also bears, what she writes stays hers. Removing the scar keeps
her text, and staff correct a reported one in the admin.
"""

from __future__ import annotations

from django.urls import reverse

from integration_tests.harness import AdminJourneyCase, JourneyCase
from world.conditions.factories import ConditionInstanceFactory
from world.conditions.services import apply_condition, remove_condition
from world.items.constants import BodyRegion
from world.magic.constants import MIN_ALTERATION_DESCRIPTION_LENGTH, AlterationTier
from world.magic.factories import (
    AffinityFactory,
    MagicalAlterationTemplateFactory,
    PendingAlterationFactory,
    ResonanceFactory,
)
from world.magic.models import CharacterScarLook

SCARS_URL = "/api/magic/mage-scars/"
PENDING_URL = "/api/magic/pending-alterations/"
NOT_CHANGEABLE_LINE = "That Mage Scar cannot be changed."
BRACES_LINE = (
    "Braces are reserved for keywords. Valid keywords: {name}, {they}, {them}, {their}, "
    "a verb such as {touches}"
)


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
        self.assertEqual(refused.json(), {"sight_text": [BRACES_LINE]})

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

    def test_what_she_writes_on_a_shared_scar_stays_hers(self) -> None:
        shared = MagicalAlterationTemplateFactory(body_region=BodyRegion.NECK)
        condition = shared.condition_template
        condition.sight_text = "<library sight>"
        condition.save(update_fields=["sight_text"])
        mine = ConditionInstanceFactory(target=self.ysmay, condition=condition)
        other = self.make_player("Hobb", room=self.room)
        ConditionInstanceFactory(target=other, condition=condition)
        client = self.api(self.account_of(self.ysmay))
        look_url = f"{SCARS_URL}{mine.pk}/look/"

        refused = client.post(look_url, {"sight_text": "{name.__class__}"}, format="json")
        self.assertEqual(refused.status_code, 400, refused.content)
        self.assertEqual(refused.json(), {"sight_text": [BRACES_LINE]})
        changed = client.post(
            look_url, {"body_region": "face", "sight_text": "<her sight>"}, format="json"
        )
        self.assertEqual(changed.status_code, 200, changed.content)

        # The condition landing again refreshes her row and leaves her words.
        self.assertTrue(apply_condition(self.ysmay, condition).success)
        [hers] = self.listed(self.ysmay)
        self.assertEqual((hers["body_region"], hers["sight_text"]), ("face", "<her sight>"))
        [theirs] = self.listed(other)
        self.assertEqual((theirs["body_region"], theirs["sight_text"]), ("neck", "<library sight>"))

        # A blank goes back to what the scar itself says.
        cleared = client.post(look_url, {"body_region": "", "sight_text": ""}, format="json")
        self.assertEqual(
            (cleared.json()["body_region"], cleared.json()["sight_text"]),
            ("neck", "<library sight>"),
        )

    def test_what_she_wrote_comes_back_when_the_scar_does(self) -> None:
        condition = MagicalAlterationTemplateFactory().condition_template
        mine = ConditionInstanceFactory(target=self.ysmay, condition=condition)
        saved = self.web(
            self.ysmay, "set_scar_look", scar_id=mine.pk, sight_text="<her sight>"
        ).detail
        self.assertTrue(saved.success)

        self.assertTrue(remove_condition(self.ysmay, condition))
        self.assertEqual(self.listed(self.ysmay), [])
        self.assertTrue(apply_condition(self.ysmay, condition).success)

        [hers] = self.listed(self.ysmay)
        self.assertEqual(hers["sight_text"], "<her sight>")

    def test_the_typed_line_takes_a_spot(self) -> None:
        told = self.telnet(
            self.ysmay,
            f"magescar resolve {self.pending.pk} name=Veins player={'a' * 40} "
            f"observer={'b' * 40} spot=neck",
        )

        self.assertIn("You resolve the Mage Scar 'Veins'.", told)
        [scar] = self.listed(self.ysmay)
        self.assertEqual(scar["body_region"], "neck")


class StaffCorrectAScarTextTests(AdminJourneyCase):
    """Staff correct a reported sight text on its admin page, and cannot add one there."""

    def test_the_corrected_text_is_what_the_player_reads(self) -> None:
        room = self.make_room("The Lantern")
        ysmay = self.make_player("Ysmay", room=room)
        condition = MagicalAlterationTemplateFactory().condition_template
        mine = ConditionInstanceFactory(target=ysmay, condition=condition)
        self.web(ysmay, "set_scar_look", scar_id=mine.pk, sight_text="<reported text>")
        row = CharacterScarLook.objects.get(character=ysmay.sheet_data)
        url = reverse("admin:arxii_characterscarlook_change", args=[row.pk])
        posted = self.change_post(url)

        posted["sight_text"] = "{name.__class__}"
        refused = self.client.post(url, posted)
        self.assertEqual(refused.status_code, 200)
        self.assertEqual(refused.context["adminform"].form.errors["sight_text"], [BRACES_LINE])
        self.assertContains(refused, BRACES_LINE)
        posted["sight_text"] = "<corrected text>"
        self.assertEqual(self.client.post(url, posted).status_code, 302)

        listed = self.api(self.account_of(ysmay)).get(SCARS_URL).json()["results"]
        self.assertEqual([scar["sight_text"] for scar in listed], ["<corrected text>"])
        add_url = reverse("admin:arxii_characterscarlook_add")
        self.assertEqual(self.client.get(add_url).status_code, 403)
