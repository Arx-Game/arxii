"""Journey for the "Your resonances" panel (#5124): what is kindled, how strongly and why.

The scene sidebar and the combat rail read it through the API; telnet ``resonance kindled`` prints
the same list. A condition the character bears that matches a resonance's feeling kindles it.
Kindling only strengthens her magic and suggests a resonance beside an act she took (#5327):
the panel lists no amount and nothing here pays.

Two situations kindle the resonances of a thread she holds (#5347). The maintainer's rules
(2026-11-29): "I do think 'someone I love is in danger' is a pretty major one we need to have"
and "I want it to be the resonances of the thread, to make that more meaningful"; and "if your
covenant is in really bad shape (say the aggregate health of covenant members present is below
a threshold), that should be another situation and can kindle the resonance of your covenant
thread". A person is in danger below half health (``someone_in_trouble``'s own read). Numbers
stay hidden: the panel names a strength word and a reason, never an amount.
"""

from __future__ import annotations

from integration_tests.harness import JourneyCase
from world.character_sheets.factories import CharacterSheetFactory
from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
)
from world.conditions.factories import ConditionInstanceFactory, ConditionTemplateFactory
from world.covenants.factories import (
    CharacterCovenantRoleFactory,
    CovenantFactory,
    CovenantRoleFactory,
)
from world.covenants.perks.constants import Situation
from world.magic.constants import TargetKind
from world.magic.factories import (
    AffinityFactory,
    CharacterResonanceFactory,
    KindledStrengthTierFactory,
    KindlingSituationFactory,
    ResonanceFactory,
    ThreadFactory,
    TrickleAccrualFactory,
)
from world.magic.models import KindledStrengthTier
from world.magic.services.thread_rows import add_to_resonance_row
from world.mechanics.factories import PropertyFactory
from world.missions.factories import (
    MissionInstanceFactory,
    MissionParticipantFactory,
    MissionThemeFactory,
)
from world.relationships.factories import deepen_side_to_tier
from world.vitals.models import CharacterVitals

URL = "/api/magic/kindled-resonances/"


class SeeingWhatIsKindled(JourneyCase):
    def setUp(self) -> None:
        super().setUp()
        KindledStrengthTier.objects.all().delete()
        for rank, severity, name in ((1, 1, "Faint"), (2, 3, "Strong"), (3, 5, "Blazing")):
            KindledStrengthTierFactory(rank=rank, name=name, min_severity=severity)
        self.room = self.make_room("The Hollow")
        self.mira = self.make_player("Mira", room=self.room)
        self.sheet = self.mira.sheet_data
        feeling = PropertyFactory()
        self.fury = ResonanceFactory(
            name="Fury", affinity=AffinityFactory(name="Primal"), feeling=feeling
        )
        self.wonder = ResonanceFactory(name="Wonder", affinity=self.fury.affinity)
        for resonance in (self.fury, self.wonder):
            CharacterResonanceFactory(character_sheet=self.sheet, resonance=resonance)
        KindlingSituationFactory(
            resonance=self.fury, situation=Situation.OWN_FEELING, strength=None
        )
        rage = ConditionTemplateFactory(name="Rage")
        rage.properties.add(feeling)
        ConditionInstanceFactory(target=self.mira, condition=rage, severity=5)

    def test_the_api_lists_each_resonance_with_its_strength_word_and_reasons(self) -> None:
        response = self.api(self.account_of(self.mira)).get(URL, {"character_sheet": self.sheet.pk})
        self.assertEqual(response.status_code, 200)
        rows = {row["name"]: row for row in response.json()["results"]}
        self.assertEqual(set(rows), {"Fury", "Wonder"})
        self.assertEqual(
            rows["Fury"],
            {
                "id": self.fury.pk,
                "name": "Fury",
                "affinity_name": "Primal",
                "kindled": True,
                "strength_name": "Blazing",
                "reasons": ["You carry Rage"],
                "waiting_trickle": 0,
            },
        )
        self.assertFalse(rows["Wonder"]["kindled"])
        self.assertIsNone(rows["Wonder"]["strength_name"])
        self.assertEqual(rows["Wonder"]["reasons"], [])

    def test_telnet_resonances_prints_the_same_list(self) -> None:
        # #5308: what her days piled up waits for her anima ritual, on both surfaces.
        TrickleAccrualFactory(character_sheet=self.sheet, resonance=self.wonder, amount=3)
        TrickleAccrualFactory(character_sheet=self.sheet, resonance=self.wonder, amount=4)
        told = self.telnet(self.mira, "resonance kindled")
        self.assertEqual(
            told.splitlines(),
            [
                "|wFury|n (Primal) - Blazing",
                "  You carry Rage",
                "|wWonder|n (Primal) - Not kindled",
                "  7 waiting for your anima ritual",
            ],
        )
        response = self.api(self.account_of(self.mira)).get(URL, {"character_sheet": self.sheet.pk})
        rows = {row["name"]: row for row in response.json()["results"]}
        self.assertEqual(rows["Wonder"]["waiting_trickle"], 7)
        self.assertEqual(rows["Fury"]["waiting_trickle"], 0)

    def test_the_api_shows_her_resonances_to_her_and_no_one_else(self) -> None:
        other = self.make_player("Hobb", room=self.room)
        response = self.api(self.account_of(other)).get(URL, {"character_sheet": self.sheet.pk})
        self.assertEqual(response.json()["results"], [])
        self.assertEqual(self.api(self.account_of(self.mira)).get(URL).status_code, 400)


class SeeingWhatTheSituationKindles(JourneyCase):
    """What only a live fight or mission kindles reads the same on the web and on telnet."""

    def setUp(self) -> None:
        super().setUp()
        KindledStrengthTier.objects.all().delete()
        for rank, name in ((1, "Faint"), (2, "Strong"), (3, "Blazing")):
            KindledStrengthTierFactory(rank=rank, name=name, min_bond_tier=rank)
        self.room = self.make_room("The Hollow")
        self.mira = self.make_player("Mira", room=self.room)
        self.sheet = self.mira.sheet_data
        self.fury = ResonanceFactory(name="Fury", affinity=AffinityFactory(name="Primal"))
        CharacterResonanceFactory(character_sheet=self.sheet, resonance=self.fury)

    def _both(self) -> tuple[dict, list[str]]:
        response = self.api(self.account_of(self.mira)).get(URL, {"character_sheet": self.sheet.pk})
        rows = {row["name"]: row for row in response.json()["results"]}
        return rows, self.telnet(self.mira, "resonance kindled").splitlines()

    def test_an_opponent_her_thread_is_tied_to_kindles_it_only_in_the_fight(self) -> None:
        overseer = CharacterSheetFactory()
        thread = ThreadFactory(owner=self.sheet, resonance=self.fury, as_track_thread=True)
        side = thread.target_relationship
        side.target = overseer
        side.target_persona = overseer.primary_persona
        side.save()
        # The bond is read by its depth (#5354): the depth that reaches tier 2.
        deepen_side_to_tier(side, 2)
        KindlingSituationFactory(
            resonance=self.fury,
            situation=Situation.THREAD_ANCHOR_PRESENT,
            enemies_only=True,
            strength=None,
        )
        rows, lines = self._both()
        self.assertFalse(rows["Fury"]["kindled"])
        self.assertEqual(lines, ["|wFury|n (Primal) - Not kindled"])

        encounter = CombatEncounterFactory()
        CombatParticipantFactory(encounter=encounter, character_sheet=self.sheet)
        CombatOpponentFactory(encounter=encounter, persona=overseer.primary_persona)
        reason = f"{overseer.character.db_key} stands against you here"
        rows, lines = self._both()
        self.assertEqual(rows["Fury"]["strength_name"], "Strong")
        self.assertEqual(rows["Fury"]["reasons"], [reason])
        self.assertEqual(lines, ["|wFury|n (Primal) - Strong", f"  {reason}"])

    def test_her_active_mission_kindles_by_its_theme(self) -> None:
        theme = MissionThemeFactory(player_text="This mission is about people held captive.")
        KindlingSituationFactory(
            resonance=self.fury, situation=Situation.MISSION_THEME, mission_theme=theme, strength=1
        )
        mission = MissionInstanceFactory()
        mission.template.themes.add(theme)
        MissionParticipantFactory(instance=mission, character=self.sheet)
        rows, lines = self._both()
        self.assertEqual(rows["Fury"]["strength_name"], "Faint")
        self.assertEqual(
            lines,
            [
                "|wFury|n (Primal) - Faint",
                "  This mission is about people held captive.",
            ],
        )


class SeeingWhatThePeopleSheLovesKindle(JourneyCase):
    """Mira's thread is tied to Brann, and holds Devotion and Grief. Wonder is hers too, but
    not on the thread. Someone she has a thread to in danger here kindles exactly Devotion and
    Grief, at the strength staff set for the row (3, Blazing)."""

    def setUp(self) -> None:
        super().setUp()
        KindledStrengthTier.objects.all().delete()
        for rank, name in ((1, "Faint"), (2, "Strong"), (3, "Blazing")):
            KindledStrengthTierFactory(rank=rank, name=name)
        self.room = self.make_room("The Hollow")
        self.mira = self.make_player("Mira", room=self.room)
        self.brann = self.make_player("Brann", room=self.room)
        self.sheet = self.mira.sheet_data
        primal = AffinityFactory(name="Primal")
        self.devotion = ResonanceFactory(name="Devotion", affinity=primal)
        self.grief = ResonanceFactory(name="Grief", affinity=primal)
        self.wonder = ResonanceFactory(name="Wonder", affinity=primal)
        for resonance in (self.devotion, self.grief, self.wonder):
            CharacterResonanceFactory(character_sheet=self.sheet, resonance=resonance)
        thread = ThreadFactory(owner=self.sheet, resonance=self.devotion, as_track_thread=True)
        add_to_resonance_row(thread, self.grief, 5)
        side = thread.target_relationship
        side.target = self.brann.sheet_data
        side.target_persona = self.brann.sheet_data.primary_persona
        side.save()
        # The bond is read by its depth (#5354): the depth that reaches tier 2.
        deepen_side_to_tier(side, 2)
        self.mira.threads.invalidate()
        self.vitals = CharacterVitals.objects.create(
            character_sheet=self.brann.sheet_data, health=100, max_health=100, base_max_health=100
        )
        KindlingSituationFactory(
            resonance=None, situation=Situation.THREAD_TIE_IN_DANGER, strength=3
        )

    def _both(self) -> tuple[dict, list[str]]:
        response = self.api(self.account_of(self.mira)).get(URL, {"character_sheet": self.sheet.pk})
        self.assertEqual(response.status_code, 200, response.content)
        rows = {row["name"]: row for row in response.json()["results"]}
        return rows, self.telnet(self.mira, "resonance kindled").splitlines()

    def test_a_loved_one_in_danger_kindles_the_resonances_of_the_thread_and_no_other(self) -> None:
        rows, lines = self._both()
        self.assertFalse(rows["Devotion"]["kindled"])
        self.assertIn("|wDevotion|n (Primal) - Not kindled", lines)

        self.vitals.health = 10
        self.vitals.save()
        reason = "Someone you have a thread to is in danger here."
        rows, lines = self._both()

        for name in ("Devotion", "Grief"):
            self.assertTrue(rows[name]["kindled"], name)
            self.assertEqual(rows[name]["strength_name"], "Blazing")
            self.assertEqual(rows[name]["reasons"], [reason])
            self.assertIn(f"|w{name}|n (Primal) - Blazing", lines)
        self.assertFalse(rows["Wonder"]["kindled"])
        self.assertEqual(rows["Wonder"]["reasons"], [])
        self.assertIn("|wWonder|n (Primal) - Not kindled", lines)
        self.assertIn(f"  {reason}", lines)


class SeeingWhatACovenantInBadShapeKindles(JourneyCase):
    """Mira and Corin hold one covenant. Staff set the row's share at 60 percent: below it, the
    covenant members here are in bad shape together, and Mira's covenant thread's resonance,
    Fellowship, is kindled at the row's strength (2, Strong). Wonder is not on that thread."""

    def setUp(self) -> None:
        super().setUp()
        KindledStrengthTier.objects.all().delete()
        for rank, name in ((1, "Faint"), (2, "Strong"), (3, "Blazing")):
            KindledStrengthTierFactory(rank=rank, name=name)
        self.room = self.make_room("The Hollow")
        self.mira = self.make_player("Mira", room=self.room)
        self.corin = self.make_player("Corin", room=self.room)
        self.sheet = self.mira.sheet_data
        celestial = AffinityFactory(name="Celestial")
        self.fellowship = ResonanceFactory(name="Fellowship", affinity=celestial)
        self.wonder = ResonanceFactory(name="Wonder", affinity=celestial)
        for resonance in (self.fellowship, self.wonder):
            CharacterResonanceFactory(character_sheet=self.sheet, resonance=resonance)
        covenant = CovenantFactory()
        role = CovenantRoleFactory(covenant_type=covenant.covenant_type)
        for member in (self.mira, self.corin):
            CharacterCovenantRoleFactory(
                character_sheet=member.sheet_data, covenant=covenant, covenant_role=role
            )
        ThreadFactory(
            owner=self.sheet,
            resonance=self.fellowship,
            target_kind=TargetKind.COVENANT_ROLE,
            target_trait=None,
            target_covenant_role=role,
            level=10,
        )
        self.mira.threads.invalidate()
        self.vitals = [
            CharacterVitals.objects.create(
                character_sheet=member.sheet_data, health=100, max_health=100, base_max_health=100
            )
            for member in (self.mira, self.corin)
        ]
        KindlingSituationFactory(
            resonance=None,
            situation=Situation.COVENANT_IN_BAD_SHAPE,
            strength=2,
            threshold_percent=60,
        )

    def _both(self) -> tuple[dict, list[str]]:
        response = self.api(self.account_of(self.mira)).get(URL, {"character_sheet": self.sheet.pk})
        self.assertEqual(response.status_code, 200, response.content)
        rows = {row["name"]: row for row in response.json()["results"]}
        return rows, self.telnet(self.mira, "resonance kindled").splitlines()

    def test_their_combined_health_below_the_share_kindles_the_covenant_threads_resonance(
        self,
    ) -> None:
        # 200 of 200 together is not below 60 percent.
        rows, _lines = self._both()
        self.assertFalse(rows["Fellowship"]["kindled"])

        # 20 and 30 of 200 together is 25 percent, below the 60 percent staff set.
        for vitals, health in zip(self.vitals, (20, 30), strict=True):
            vitals.health = health
            vitals.save()
        reason = "The covenant members here are in bad shape together."
        rows, lines = self._both()

        self.assertTrue(rows["Fellowship"]["kindled"])
        self.assertEqual(rows["Fellowship"]["strength_name"], "Strong")
        self.assertEqual(rows["Fellowship"]["reasons"], [reason])
        self.assertIn("|wFellowship|n (Celestial) - Strong", lines)
        self.assertIn(f"  {reason}", lines)
        self.assertFalse(rows["Wonder"]["kindled"])
