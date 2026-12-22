"""Journeys for creating a first anima ritual from the sheet (#5210).

Wren was approved with no anima ritual: character creation makes none (#5394), and while no NPC
teaches it (#5603, ``test_learning_the_anima_ritual_journeys``) the sheet's Magic tab creates it,
for free, once. Her aura holds Hollow (Primal) and Ruin (Abyssal). The web dialog posts to ``POST
/api/magic/anima-ritual/define/``; the picker reads ``GET /api/magic/anima-ritual/resonances/``,
which answers before a ritual exists.

Owner rulings (TehomCD, 2026-12-19, on #5210): the sheet creates the ritual "so it should be
costless", the player designs "an animal ritual they're happy about", and the sheet route has
no roll ("Just create it").
"""

from __future__ import annotations

from rest_framework import status

from integration_tests.harness import JourneyCase
from world.magic.factories import (
    CharacterResonanceFactory,
    ResonanceFactory,
    ensure_conversion_pairs,
)
from world.magic.models import Ritual
from world.magic.services.anima import (
    ALREADY_HAS_ANIMA_RITUAL,
    MAGIC_SKILL_REFUSAL,
    get_character_anima_ritual,
)
from world.skills.factories import MagicSkillFactory, SkillFactory
from world.traits.factories import StatTraitFactory

DEFINE = "/api/magic/anima-ritual/define/"
RESONANCES = "/api/magic/anima-ritual/resonances/"


class CreatingTheAnimaRitualFromTheSheet(JourneyCase):
    """Wren has no anima ritual and creates one through the web."""

    def setUp(self) -> None:
        super().setUp()
        celestial, primal, abyssal = ensure_conversion_pairs()
        self.hollow = ResonanceFactory(name="Hollow", affinity=primal)
        self.ruin = ResonanceFactory(name="Ruin", affinity=abyssal)
        self.dawn = ResonanceFactory(name="Dawn", affinity=celestial)
        room = self.make_room("The Lantern")
        self.wren = self.make_player("Wren", room=room)
        self.sheet = self.wren.sheet_data
        for held in (self.hollow, self.ruin):
            CharacterResonanceFactory(character_sheet=self.sheet, resonance=held)
        self.willpower = StatTraitFactory(name="willpower")
        self.ritualism = SkillFactory(name="Ritualism")
        self.weaving = MagicSkillFactory(name="Weaving the Weft")
        self.client = self.api(self.account_of(self.wren))

    def about_wren(self, url: str) -> str:
        """The sheet page names the character it is about, whoever the tab plays (#5593)."""
        return f"{url}?character_sheet={self.sheet.pk}"

    def body(self, **changes) -> dict:
        body = {
            "name": "The Lantern Vigil",
            "description": "Wren keeps a candle lit through the night and speaks her losses to it.",
            "stat_id": self.willpower.pk,
            "skill_id": self.ritualism.pk,
            "primal_resonance_id": self.hollow.pk,
            "outward_resonance_id": self.ruin.pk,
        }
        body.update(changes)
        return body

    def sheet_ritual(self) -> dict | None:
        answer = self.client.get(f"/api/character-sheets/{self.sheet.pk}/")
        self.assertEqual(answer.status_code, status.HTTP_200_OK, answer.data)
        return (answer.data.get("magic") or {}).get("anima_ritual")

    def test_a_character_with_no_ritual_creates_one_for_free(self) -> None:
        self.assertIsNone(self.sheet_ritual())
        choices = self.client.get(self.about_wren(RESONANCES))
        self.assertEqual(choices.status_code, status.HTTP_200_OK, choices.data)
        self.assertEqual([row["name"] for row in choices.data["primal"]], ["Hollow"])
        self.assertEqual([row["name"] for row in choices.data["outward"]], ["Ruin"])
        self.assertFalse(choices.data["locked"])

        answer = self.client.post(self.about_wren(DEFINE), self.body(), format="json")

        self.assertEqual(answer.status_code, status.HTTP_201_CREATED, answer.data)
        self.assertEqual(answer.data["name"], "The Lantern Vigil")
        self.assertEqual(
            self.sheet_ritual(),
            {
                "stat": "willpower",
                "skill": "Ritualism",
                "primal_resonance": "Hollow",
                "outward_resonance": "Ruin",
                "description": (
                    "Wren keeps a candle lit through the night and speaks her losses to it."
                ),
            },
        )
        locked = self.client.get(self.about_wren(RESONANCES))
        self.assertTrue(locked.data["locked"])

    def test_the_resonances_can_wait_for_the_free_setup(self) -> None:
        answer = self.client.post(
            self.about_wren(DEFINE),
            self.body(primal_resonance_id=None, outward_resonance_id=None),
            format="json",
        )

        self.assertEqual(answer.status_code, status.HTTP_201_CREATED, answer.data)
        setup = self.client.post(
            self.about_wren("/api/magic/anima-ritual/set-up/"),
            {"primal_resonance_id": self.hollow.pk},
            format="json",
        )
        self.assertEqual(setup.status_code, status.HTTP_200_OK, setup.data)
        self.assertEqual(self.sheet_ritual()["primal_resonance"], "Hollow")

    def test_a_second_ritual_is_refused_and_the_first_is_kept(self) -> None:
        self.client.post(self.about_wren(DEFINE), self.body(), format="json")
        first = get_character_anima_ritual(self.wren)

        again = self.client.post(
            self.about_wren(DEFINE), self.body(name="Another Rite"), format="json"
        )

        self.assertEqual(again.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(again.data["detail"], ALREADY_HAS_ANIMA_RITUAL)
        self.assertEqual(get_character_anima_ritual(self.wren).pk, first.pk)
        self.assertFalse(Ritual.objects.filter(name="Another Rite").exists())

    def test_refused_picks_create_nothing(self) -> None:
        refusals = {
            "a Magic skill": (self.body(skill_id=self.weaving.pk), MAGIC_SKILL_REFUSAL),
            "a resonance she does not hold": (
                self.body(outward_resonance_id=self.dawn.pk),
                "Dawn is not a resonance you hold.",
            ),
            "a Primal pick that is not Primal": (
                self.body(primal_resonance_id=self.ruin.pk, outward_resonance_id=None),
                "Ruin is not a Primal resonance.",
            ),
            "a blank description": (self.body(description="   "), None),
        }
        for case, (body, sentence) in refusals.items():
            with self.subTest(case):
                answer = self.client.post(self.about_wren(DEFINE), body, format="json")
                self.assertEqual(answer.status_code, status.HTTP_400_BAD_REQUEST, answer.data)
                if sentence is not None:
                    self.assertEqual(answer.data["detail"], sentence)
                self.assertIsNone(get_character_anima_ritual(self.wren))

    def test_someone_elses_character_is_not_found(self) -> None:
        stranger = self.make_player("Hobb", room=self.wren.location)

        answer = self.api(self.account_of(stranger)).post(
            self.about_wren(DEFINE), self.body(), format="json"
        )

        self.assertEqual(answer.status_code, status.HTTP_404_NOT_FOUND)
        self.assertIsNone(get_character_anima_ritual(self.wren))
