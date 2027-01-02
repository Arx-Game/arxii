"""Journeys for the Ritual of the Durance, from the readiness page to the level gained.

``DuranceCase`` holds the one situation: Wren, a level-2 Duelist on the Path of Reeds, stands in
the Durance Hall with Maren, who may lead the rite, with Hobb, who watches, and with Tamsin, the
hall's trainer. Her next level asks for legend and for an unlock bought with XP. Each test changes
one piece. The rules are docs/systems/progression.md ("Class-Level Advancement", "Site-Convened
Sessions", "Durance Readiness Hub") and the ADR that XP unlocks and never grants (#2116). No gate
is patched open: the legend is real. The officiant and Path rules over every tree of Paths are
``fuzz/test_durance_path_properties``.
"""

from __future__ import annotations

from typing import cast

from django.utils import timezone
from evennia.accounts.models import AccountDB
from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache

from evennia_extensions.factories import AccountFactory
from integration_tests.harness import JourneyCase
from world.character_sheets.factories import CharacterSheetFactory
from world.classes.factories import CharacterClassFactory, CharacterClassLevelFactory, PathFactory
from world.classes.models import CharacterClass, CharacterClassLevel, Path, PathStage
from world.classes.services import ensure_class_stage_health_rates, set_primary_class_level
from world.magic.constants import ParticipantState, ParticipationRule
from world.magic.factories import (
    GiftFactory,
    PathGiftGrantFactory,
    ResonanceFactory,
    RitualFactory,
    RitualOfTheDuranceFactory,
    TechniqueFactory,
    ensure_audere_majora_threshold,
)
from world.magic.models import CharacterGift, CharacterTechnique
from world.magic.models.sessions import RitualSession
from world.progression.factories import (
    CharacterPathHistoryFactory,
    DuranceTrainingSiteFactory,
    ExperiencePointsDataFactory,
)
from world.progression.models import (
    CharacterUnlock,
    ClassLevelAdvancement,
    ClassLevelUnlock,
    ClassXPCost,
    DuranceTrainingSite,
    LegendRequirement,
    XPCostChart,
    XPCostEntry,
)
from world.progression.models.durance_cohort import CohortEnrollment, DuranceCohort
from world.progression.seeds import seed_durance_officiants
from world.progression.selectors import current_path_for_character
from world.progression.services.advancement import _DURANCE_REGISTRATION_SERVICE_PATH
from world.scenes.factories import SceneFactory
from world.scenes.models import Interaction
from world.seeds.character_creation import (
    ensure_canonical_fallback_room,
    ensure_durance_registration_ritual,
)
from world.societies.factories import LegendEntryFactory, OrganizationFactory
from world.societies.models import LegendEntry
from world.stories.constants import BeatOutcome, BeatPredicateType, StoryOwner
from world.stories.factories import BeatFactory, EpisodeFactory, StoryProgressFactory
from world.stories.models import Beat, BeatCompletion, Story
from world.vitals.factories import CharacterVitalsFactory
from world.vitals.models import CharacterVitals

STATUS = "/api/progression/durance/status/"
CONVENE = "/api/progression/durance/convene/"
ORATION = "I have stood in the crucible."
OPENING_CALL = "One stands before us in Durance. Speak thy name and testament."
NOT_BOUGHT = "You have not purchased the unlock for Duelist level 3 (cost 50 XP)."


class DuranceCase(JourneyCase):
    """Wren at level 2, with the legend her next level asks and the XP to buy its unlock."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        hall = cls.make_room("The Durance Hall")
        cls.scene_pk = SceneFactory(room=hall, is_active=True).pk
        reeds = PathFactory(name="Path of Reeds", stage=PathStage.PROSPECT)
        ford = PathFactory(name="Path of the Ford", stage=PathStage.POTENTIAL)
        ford.parent_paths.add(reeds)
        river = GiftFactory(name="River Tongue")
        river.resonances.add(ResonanceFactory())
        PathGiftGrantFactory(path=ford, gift=river).starter_techniques.add(
            TechniqueFactory(name="Ford Word", gift=river)
        )
        duelist = CharacterClassFactory(name="Duelist")
        unlock = ClassLevelUnlock.objects.create(character_class=duelist, target_level=3)
        chart = XPCostChart.objects.create(name="Standard")
        XPCostEntry.objects.create(chart=chart, level=3, xp_cost=50)
        ClassXPCost.objects.create(character_class=duelist, cost_chart=chart)
        LegendRequirement.objects.create(class_level_unlock=unlock, minimum_legend=12)
        RitualOfTheDuranceFactory()

        maren = cls.make_player("Maren", room=hall)
        hobb = cls.make_player("Hobb", room=hall)
        tamsin = CharacterSheetFactory(character__db_key="Tamsin")
        for sheet in (maren.sheet_data, tamsin):
            CharacterClassLevelFactory(
                character=sheet, character_class=CharacterClassFactory(), level=10, is_primary=True
            )
            CharacterPathHistoryFactory(character=sheet, path=reeds)
        tamsin.character.location = hall
        tamsin.character.save()
        site = DuranceTrainingSiteFactory(room_profile=hall.room_profile, officiant=tamsin)

        cls.hall_pk, cls.duelist_pk, cls.unlock_pk = hall.pk, duelist.pk, unlock.pk
        cls.reeds_pk, cls.ford_pk = reeds.pk, ford.pk
        cls.maren_pk, cls.hobb_pk = maren.pk, hobb.pk
        cls.tamsin_pk, cls.site_pk = tamsin.pk, site.pk
        cls.wren_pk = cls.make_candidate("Wren").pk
        flush_cache()

    @classmethod
    def make_candidate(cls, name: str) -> ObjectDB:
        """A level-2 Duelist on the Path of Reeds, with the legend asked and 80 XP."""
        character = cls.make_player(name, room=ObjectDB.objects.get(pk=cls.hall_pk))
        sheet = character.sheet_data
        sheet.durance_entered_at = timezone.now()
        sheet.save()
        CharacterClassLevelFactory(
            character=sheet,
            character_class=CharacterClass.objects.get(pk=cls.duelist_pk),
            level=2,
            is_primary=True,
        )
        CharacterPathHistoryFactory(character=sheet, path=Path.objects.get(pk=cls.reeds_pk))
        # Won at station 2, so 6 counts twice: the 12 her next level asks (#3463).
        LegendEntryFactory(persona=sheet.primary_persona, base_value=6, earned_at_level=2)
        ExperiencePointsDataFactory(
            account=cls.account_of(character), total_earned=80, total_spent=0
        )
        return character

    @property
    def wren(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.wren_pk)

    @property
    def maren(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.maren_pk)

    @property
    def hobb(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.hobb_pk)

    def level_of(self, character: ObjectDB) -> int:
        return CharacterClassLevel.objects.get(character_id=character.pk).level

    def buy(self, character: ObjectDB) -> None:
        self.assertIn(
            "Successfully unlocked Duelist Level 3",
            self.telnet(character, f"progression unlock class {self.unlock_pk}"),
        )

    def draft(self, *candidates: str) -> int:
        """Maren drafts the rite and invites the candidates; the session's number."""
        invited = ",".join(candidates)
        told = self.telnet(self.maren, f"ritual draft Ritual of the Durance invite={invited}")
        session = RitualSession.objects.get()
        self.assertIn(f"Use 'ritual fire {session.pk}' once all have joined.", told)
        return session.pk

    def assert_still_level_two(self) -> None:
        self.assertEqual(self.level_of(self.wren), 2)
        self.assertFalse(ClassLevelAdvancement.objects.exists())


class ReadingHowFarSheIs(DuranceCase):
    """``durance`` at telnet and the readiness page on the web say the same thing."""

    def status(self) -> dict:
        response = self.api(self.account_of(self.wren)).get(STATUS)
        self.assertEqual(response.status_code, 200)
        return response.data

    def test_she_reads_what_is_left_and_then_that_she_is_ready(self) -> None:
        told = self.telnet(self.wren, "durance")
        self.assertIn("level 2, seeking 3", told)
        self.assertIn("Not yet ready for level 3:", told)
        self.assertIn("XP unlock: not purchased (cost 50).", told)
        self.assertIn("Eligible paths at this stage: Path of the Ford.", told)
        self.assertIn("No path intent declared.", told)
        self.assertIn("A Durance training site is here.", told)
        page = self.status()
        self.assertEqual((page["level"], page["target_level"]), (2, 3))
        self.assertEqual([path["name"] for path in page["eligible_paths"]], ["Path of the Ford"])
        self.assertTrue(page["site_present"])
        gate = page["unlock_gate"]
        self.assertEqual((gate["requirements_met"], gate["failed_requirements"]), (True, []))
        self.assertEqual((gate["purchased"], gate["xp_cost"], gate["ready"]), (False, 50, False))
        self.assertEqual(gate["class_level_unlock_id"], self.unlock_pk)

        self.buy(self.wren)

        told = self.telnet(self.wren, "durance status")
        self.assertIn("You are ready to advance to level 3.", told)
        self.assertIn("XP unlock: purchased.", told)
        gate = self.status()["unlock_gate"]
        self.assertEqual((gate["purchased"], gate["xp_cost"], gate["ready"]), (True, None, True))

    def test_missing_legend_keeps_her_waiting_with_the_unlock_bought(self) -> None:
        self.buy(self.wren)
        LegendEntry.objects.filter(persona__character_sheet_id=self.wren_pk).delete()
        shortfall = "Legend 0 of 12, from dangerous deeds at level 2 or higher"

        told = self.telnet(self.wren, "durance")
        self.assertIn("Not yet ready for level 3:", told)
        self.assertIn(shortfall, told)
        gate = self.status()["unlock_gate"]
        self.assertEqual(gate["failed_requirements"], [shortfall])
        self.assertEqual((gate["requirements_met"], gate["ready"]), (False, False))

    def test_an_unlock_nobody_has_priced_costs_nothing(self) -> None:
        ClassXPCost.objects.get(character_class_id=self.duelist_pk).delete()
        self.assertIn("XP unlock: not purchased (cost 0).", self.telnet(self.wren, "durance"))
        self.assertEqual(self.status()["unlock_gate"]["xp_cost"], 0)

    def test_an_account_playing_nobody_has_no_rite_to_read_or_open(self) -> None:
        stranger = self.api(cast(AccountDB, AccountFactory()))
        for refused in (stranger.get(STATUS), stranger.post(CONVENE)):
            self.assertEqual(refused.status_code, 400)
            self.assertIn("You must be playing a character", str(refused.data))

    def test_a_level_with_no_authored_step_no_class_or_a_crossing_ahead_says_so(self) -> None:
        with self.subTest("no advancement written for the level"):
            set_primary_class_level(self.wren, CharacterClass.objects.get(pk=self.duelist_pk), 4)
            self.assertIn(
                "No advancement is authored for your next level (5).",
                self.telnet(self.wren, "durance"),
            )
            gate = self.status()["unlock_gate"]
            self.assertEqual(
                (gate["has_class_level"], gate["advancement_authored"], gate["ready"]),
                (True, False, False),
            )
            self.assertIn(
                "No advancement path has been authored for this level.",
                self.telnet(self.wren, "durance convene"),
            )
        with self.subTest("a tier ends here"):
            ensure_audere_majora_threshold(boundary_level=4)
            self.assertIn("that is Audere Majora", self.telnet(self.wren, "durance"))
            page = self.status()
            self.assertTrue(page["is_tier_boundary"])
            self.assertIsNone(page["unlock_gate"])
            self.assertIn(
                "This step crosses a tier boundary", self.telnet(self.wren, "durance convene")
            )
        with self.subTest("no class at all"):
            CharacterClassLevel.objects.get(character_id=self.wren_pk).delete()
            self.assertIn("You have no class level to advance.", self.telnet(self.wren, "durance"))
            page = self.status()
            self.assertEqual((page["level"], page["target_level"]), (0, 1))
            self.assertFalse(page["is_tier_boundary"])
            gate = page["unlock_gate"]
            self.assertEqual((gate["has_class_level"], gate["ready"]), (False, False))
            self.assertIn(
                "This character has no class level to advance.",
                self.telnet(self.wren, "durance convene"),
            )
        self.assertFalse(RitualSession.objects.exists())


class ConveningAtTheTrainingSite(DuranceCase):
    """No officiant need be playing: the hall's trainer leads, and joining completes the rite."""

    def test_the_trainer_opens_the_rite_for_her_once_the_unlock_is_bought(self) -> None:
        self.assertIn(NOT_BOUGHT, self.telnet(self.wren, "durance convene"))
        self.assertFalse(RitualSession.objects.exists())
        self.buy(self.wren)

        told = self.telnet(self.wren, "durance convene")

        session = RitualSession.objects.get()
        self.assertIn(f"ritual join {session.pk}", told)
        self.assertEqual(session.initiator_id, self.tamsin_pk)
        self.assertEqual(session.ritual.name, "Ritual of the Durance")
        invited = session.participants.filter(state=ParticipantState.INVITED)
        self.assertEqual([row.character_sheet_id for row in invited], [self.wren_pk])

    def test_she_speaks_her_testament_and_rises_onto_her_path(self) -> None:
        self.buy(self.wren)
        self.telnet(self.hobb, "pose bows his head.")
        self.telnet(self.wren, "durance convene")
        session = RitualSession.objects.get()
        told = self.telnet(
            self.wren, f"ritual join {session.pk} path=path of the ford testament={ORATION}"
        )

        self.assertIn("The rite is complete", told)
        # The trainer opened the rite aloud, and the scene keeps the line.
        called = Interaction.objects.get(scene_id=self.scene_pk, content=OPENING_CALL)
        self.assertEqual(called.persona.character_sheet_id, self.tamsin_pk)
        # Her testament is a pose of the scene, under her own name. Hobb's page is not pushed it
        # as she speaks it: he reads it when the scene is read back.
        spoken = Interaction.objects.get(scene_id=self.scene_pk, content__startswith=ORATION)
        self.assertEqual(spoken.persona_id, self.wren.sheet_data.primary_persona.pk)
        self.assertEqual(self.level_of(self.wren), 3)
        self.assertEqual(current_path_for_character(self.wren).pk, self.ford_pk)
        receipt = ClassLevelAdvancement.objects.get()
        self.assertEqual((receipt.level_before, receipt.level_after), (2, 3))
        self.assertEqual(receipt.officiant_id, self.tamsin_pk)
        self.assertEqual(
            (receipt.character_class.name, receipt.ritual.name),
            ("Duelist", "Ritual of the Durance"),
        )
        # Hobb stood by and posed; Wren posed too, and is no witness of her own rite.
        self.assertEqual(
            [witness.character_sheet_id for witness in receipt.witnesses.all()], [self.hobb_pk]
        )
        self.assertFalse(RitualSession.objects.exists())

    def test_the_web_takes_the_same_road(self) -> None:
        client = self.api(self.account_of(self.wren))
        refused = client.post(CONVENE)
        self.assertEqual(refused.status_code, 400)
        self.assertIn(NOT_BOUGHT, refused.data["detail"])
        self.buy(self.wren)

        convened = client.post(CONVENE)
        self.assertEqual(convened.status_code, 200)
        spoken = client.post(
            f"/api/magic/rituals/sessions/{convened.data['session_id']}/accept/",
            {"participant_kwargs": {"testament": ORATION}},
            format="json",
        )

        self.assertEqual(spoken.status_code, 200)
        self.assertEqual(spoken.data["detail"], "The rite is complete.")
        self.assertEqual(self.level_of(self.wren), 3)
        self.assertFalse(RitualSession.objects.exists())

    def test_convening_twice_opens_one_rite(self) -> None:
        self.buy(self.wren)
        self.telnet(self.wren, "durance convene")
        session = RitualSession.objects.get()

        self.assertIn(f"ritual join {session.pk}", self.telnet(self.wren, "durance convene"))

        self.assertEqual(RitualSession.objects.count(), 1)
        self.assertEqual(Interaction.objects.filter(content=OPENING_CALL).count(), 1)

    def test_a_testament_spoken_elsewhere_leaves_the_rite_waiting(self) -> None:
        """A refused rite takes the answer back, so they can return and speak it here."""
        self.buy(self.wren)
        self.telnet(self.wren, "durance convene")
        session = RitualSession.objects.get()
        wren = self.wren
        hall, wren.location = wren.location, self.make_room("The Ford")
        wren.save()
        join = f"ritual join {session.pk} testament={ORATION}"
        client = self.api(self.account_of(self.wren))
        url = f"/api/magic/rituals/sessions/{session.pk}/"
        refusal = "Wren must be in the same room as Tamsin."
        self.assertIn(refusal, self.telnet(self.wren, join))
        answer = {"participant_kwargs": {"testament": ORATION}}
        refused = client.post(f"{url}accept/", answer, format="json")
        self.assertEqual((refused.status_code, refused.data["detail"]), (400, refusal))
        self.assert_still_level_two()
        # The page still reads her as invited, which is what offers her the answer again.
        states = {
            row["character_sheet_id"]: row["state"] for row in client.get(url).data["participants"]
        }
        self.assertEqual(states[self.wren_pk], ParticipantState.INVITED)
        wren.location = hall
        wren.save()

        spoken = client.post(f"{url}accept/", answer, format="json")

        self.assertEqual(
            (spoken.status_code, spoken.data["detail"]), (200, "The rite is complete.")
        )
        self.assertEqual(self.level_of(self.wren), 3)

    def test_unmet_legend_refuses_before_a_session_opens(self) -> None:
        shortfall = "Legend 0 of 12, from dangerous deeds at level 2 or higher"
        with self.subTest("no legend and the unlock not bought: the legend is named first"):
            deed = LegendEntry.objects.get(persona__character_sheet_id=self.wren_pk)
            deed.is_active = False
            deed.save()
            told = self.telnet(self.wren, "durance convene")
            self.assertIn(shortfall, told)
            self.assertNotIn(NOT_BOUGHT, told)
            deed.is_active = True
            deed.save()
        self.buy(self.wren)
        client = self.api(self.account_of(self.wren))
        with self.subTest("no legend"):
            deed = LegendEntry.objects.get(persona__character_sheet_id=self.wren_pk)
            deed.is_active = False
            deed.save()
            self.assertIn(shortfall, self.telnet(self.wren, "durance convene"))
            refused = client.post(CONVENE)
            self.assertEqual(refused.status_code, 400)
            self.assertIn("does not yet meet the requirements", refused.data["detail"])
        self.assertFalse(RitualSession.objects.exists())

    def test_with_no_trainer_here_to_lead_no_session_opens(self) -> None:
        self.buy(self.wren)
        client = self.api(self.account_of(self.wren))
        no_trainer = "There is no Durance training site with an eligible trainer here."
        with self.subTest("the trainer stands no higher than the step"):
            rank = CharacterClassLevel.objects.get(character_id=self.tamsin_pk)
            rank.level = 3
            rank.save()
            self.assertIn(no_trainer, self.telnet(self.wren, "durance convene"))
            rank.level = 10
            rank.save()
        with self.subTest("the trainer no longer teaches here"):
            site = DuranceTrainingSite.objects.get(pk=self.site_pk)
            site.is_active = False
            site.save()
            self.assertIn(no_trainer, self.telnet(self.wren, "durance convene"))
            site.is_active = True
            site.save()
        with self.subTest("the trainer is out of the room"):
            tamsin = ObjectDB.objects.get(pk=self.tamsin_pk)
            hall, tamsin.location = tamsin.location, self.make_room("The Stair")
            tamsin.save()
            self.assertIn("No training site here.", self.telnet(self.wren, "durance"))
            self.assertFalse(client.get(STATUS).data["site_present"])
            self.assertIn(no_trainer, self.telnet(self.wren, "durance convene"))
            tamsin.location = hall
            tamsin.save()
        with self.subTest("no trainer in the room: she has left the hall"):
            wren = self.wren
            wren.location = self.make_room("The Ford")
            wren.save()
            self.assertIn("No training site here.", self.telnet(self.wren, "durance"))
            self.assertFalse(client.get(STATUS).data["site_present"])
            self.assertIn(no_trainer, self.telnet(self.wren, "durance convene"))
            refused = client.post(CONVENE)
            self.assertEqual((refused.status_code, refused.data["detail"]), (400, no_trainer))
        with self.subTest("nowhere at all"):
            wren = self.wren
            wren.location = None
            wren.save()
            refused = client.post(CONVENE)
            self.assertEqual(refused.status_code, 400)
            self.assertEqual(refused.data["detail"], "You must be in a room to do that.")
        self.assertFalse(RitualSession.objects.exists())


class LedByAnotherPlayer(DuranceCase):
    """Maren drafts, the inductees join, and nothing happens until she fires the rite."""

    def test_two_are_raised_in_one_rite(self) -> None:
        ysmay = self.make_candidate("Ysmay")
        self.buy(self.wren)
        self.buy(ysmay)
        session = self.draft("Wren", "Ysmay")
        self.assertIn(
            f"You have joined ritual session #{session}.",
            self.telnet(self.wren, f"ritual join {session} testament={ORATION}"),
        )
        joined = self.api(self.account_of(ysmay)).post(
            f"/api/magic/rituals/sessions/{session}/accept/",
            {"participant_kwargs": {"testament": "I too."}},
            format="json",
        )
        self.assertEqual(joined.status_code, 200)
        self.assertNotIn("fired", joined.data)
        self.assertTrue(RitualSession.objects.filter(pk=session).exists())
        self.assert_still_level_two()

        self.assertIn("is complete.", self.telnet(self.maren, f"ritual fire {session}"))

        for risen in (self.wren, ysmay):
            self.assertIn("level 3, seeking 4", self.telnet(risen, "durance"))
        receipts = ClassLevelAdvancement.objects.all()
        self.assertEqual({row.character_sheet_id for row in receipts}, {self.wren_pk, ysmay.pk})
        self.assertEqual({row.officiant_id for row in receipts}, {self.maren_pk})
        self.assertEqual(len({row.scene_id for row in receipts}), 1)
        # Neither named a Path, so both rise and stay on the one they walk, with nothing granted.
        self.assertEqual(current_path_for_character(self.wren).pk, self.reeds_pk)
        self.assertFalse(CharacterGift.objects.exists())
        self.assertFalse(CharacterTechnique.objects.exists())

    def test_the_path_she_declared_beforehand_is_the_one_she_takes(self) -> None:
        self.buy(self.wren)
        self.assertIn(
            "You intend to walk the Path of the Ford.",
            self.telnet(self.wren, "durance intent Path of the Ford"),
        )
        self.assertIn("Declared intent: Path of the Ford.", self.telnet(self.wren, "durance"))
        session = self.draft("Wren")
        self.telnet(self.wren, f"ritual join {session} testament={ORATION}")
        self.assertIn("is complete.", self.telnet(self.maren, f"ritual fire {session}"))

        self.assertIn("level 3, seeking 4", self.telnet(self.wren, "durance"))
        self.assertEqual(current_path_for_character(self.wren).pk, self.ford_pk)
        # The Path's magic comes with it.
        gifts = CharacterGift.objects.filter(character_id=self.wren_pk)
        self.assertEqual([row.gift.name for row in gifts], ["River Tongue"])
        known = CharacterTechnique.objects.filter(character_id=self.wren_pk)
        self.assertEqual([row.technique.name for row in known], ["Ford Word"])

    def _joined(self) -> int:
        session = self.draft("Wren")
        self.telnet(self.wren, f"ritual join {session} testament={ORATION}")
        return session

    def _refused(self, session: int, line: str) -> None:
        """Maren fires the rite and reads why not; the session waits and nobody rises."""
        self.assertIn(line, self.telnet(self.maren, f"ritual fire {session}"))
        self.assertTrue(RitualSession.objects.filter(pk=session).exists())
        self.assertFalse(ClassLevelAdvancement.objects.exists())

    def test_everyone_must_be_with_the_officiant(self) -> None:
        self.buy(self.wren)
        session = self._joined()
        for mover in (self.wren, self.maren):
            with self.subTest(mover.key):
                hall, mover.location = mover.location, self.make_room("The Ford")
                mover.save()
                self._refused(session, "Wren must be in the same room as Maren.")
                mover.location = hall
                mover.save()

        self.assertIn("is complete.", self.telnet(self.maren, f"ritual fire {session}"))

    def test_the_legend_is_asked_for_first_and_then_the_unlock(self) -> None:
        """Both are needed: XP unlocks and never grants (#2116)."""
        session = self._joined()
        deed = LegendEntry.objects.get(persona__character_sheet_id=self.wren_pk)
        shortfall = "Legend 10 of 12, from dangerous deeds at level 2 or higher"
        deed.base_value = 5
        deed.save()
        with self.subTest("legend unmet, and the unlock not bought either"):
            self._refused(session, shortfall)
            self.assert_still_level_two()
        with self.subTest("legend unmet, with the unlock bought"):
            CharacterUnlock.objects.create(
                character=self.wren.sheet_data,
                character_class_id=self.duelist_pk,
                target_level=3,
            )
            self._refused(session, shortfall)
            CharacterUnlock.objects.get().delete()
        deed.base_value = 6
        deed.save()
        with self.subTest("the legend won, the unlock not bought"):
            self._refused(session, NOT_BOUGHT)
            self.assert_still_level_two()
        self.buy(self.wren)
        self.assertIn("is complete.", self.telnet(self.maren, f"ritual fire {session}"))
        self.assertEqual(self.level_of(self.wren), 3)

    def test_the_officiant_and_the_step_itself_can_refuse_the_rite(self) -> None:
        self.buy(self.wren)
        session = self._joined()
        rank = CharacterClassLevel.objects.get(character_id=self.maren_pk)
        duelist = CharacterClassLevel.objects.get(character_id=self.wren_pk)
        with self.subTest("an officiant no higher than the step"):
            rank.level = 3
            rank.save()
            self._refused(session, "You are not eligible to officiate this advancement.")
            self.assert_still_level_two()
            rank.level = 10
            rank.save()
        with self.subTest("a level nobody has written a step for"):
            duelist.level = 4
            duelist.save()
            self._refused(session, "No advancement path has been authored for this level.")
        with self.subTest("a tier ends here"):
            ensure_audere_majora_threshold(boundary_level=4)
            self._refused(session, "This step crosses a tier boundary")
        with self.subTest("no class at all"):
            duelist.delete()
            self._refused(session, "This character has no class level to advance.")

    def test_a_new_level_brings_health_and_moves_a_story_that_waited_for_it(self) -> None:
        ensure_class_stage_health_rates()  # nine health a level
        CharacterVitalsFactory(
            character_sheet=self.wren.sheet_data, base_max_health=None, health=1, max_health=18
        )
        episode = EpisodeFactory()
        story = Story.objects.get(pk=episode.chapter.story.pk)
        story.owner, story.character_sheet = StoryOwner.CHARACTER, self.wren.sheet_data
        story.save()
        StoryProgressFactory(
            character_sheet=self.wren.sheet_data, story=story, current_episode=episode
        )
        beat = BeatFactory(
            episode=episode,
            predicate_type=BeatPredicateType.CHARACTER_LEVEL_AT_LEAST,
            required_level=3,
            outcome=BeatOutcome.UNSATISFIED,
        )
        self.buy(self.wren)
        session = self.draft("Wren")
        self.telnet(self.wren, f"ritual join {session} testament={ORATION}")
        self.assertIn("is complete.", self.telnet(self.maren, f"ritual fire {session}"))

        self.assertIn("level 3, seeking 4", self.telnet(self.wren, "durance"))
        vitals = CharacterVitals.objects.get(character_sheet_id=self.wren_pk)
        self.assertEqual((vitals.max_health, vitals.health), (27, 1))  # room to heal, no healing
        self.assertEqual(Beat.objects.get(pk=beat.pk).outcome, BeatOutcome.SUCCESS)
        completion = BeatCompletion.objects.get(beat=beat)
        self.assertEqual(completion.character_sheet_id, self.wren_pk)


class TheFirstRiteWithNobodyAbove(JourneyCase):
    """#2121: the seeded trainers let the first characters rise with no higher player about."""

    def test_a_new_character_reaches_level_two_with_a_seeded_trainer(self) -> None:
        starting = ("Steel", "Whispers", "the Voice", "the Chosen", "Tomes")
        paths = [PathFactory(name=f"Path of {name}", stage=PathStage.PROSPECT) for name in starting]
        RitualOfTheDuranceFactory()
        ensure_durance_registration_ritual()
        OrganizationFactory(name="Shroudwatch Academy")
        sites = seed_durance_officiants()
        self.assertEqual({site.training_path_id for site in sites}, {path.pk for path in paths})
        seed_durance_officiants()
        self.assertEqual(DuranceTrainingSite.objects.count(), len(paths))

        wren = self.make_player("Wren", room=ensure_canonical_fallback_room())
        duelist = CharacterClassFactory(name="Duelist")
        CharacterClassLevelFactory(
            character=wren.sheet_data, character_class=duelist, level=1, is_primary=True
        )
        CharacterPathHistoryFactory(character=wren.sheet_data, path=paths[2])
        ClassLevelUnlock.objects.create(character_class=duelist, target_level=2)
        CharacterUnlock.objects.create(
            character=wren.sheet_data, character_class=duelist, target_level=2
        )

        # The first rite a trainer leads for her is the registration, whatever their Path.
        self.watch(wren)
        with self.captureOnCommitCallbacks(execute=True):
            self.assertIn("ritual join", self.telnet(wren, "durance convene"))
        self.assertShownRow(wren, OPENING_CALL)
        session = RitualSession.objects.get()
        self.assertEqual(session.ritual.name, "Ritual of the Durance: Registration")
        with self.captureOnCommitCallbacks(execute=True):
            self.assertIn(
                "The rite is complete",
                self.telnet(wren, f"ritual join {session.pk} testament={ORATION}"),
            )
        self.assertShownRow(wren, ORATION)
        self.assertIsNotNone(wren.sheet_data.durance_entered_at)
        self.assertEqual(CharacterClassLevel.objects.get(character_id=wren.pk).level, 1)

        self.assertIn("ritual join", self.telnet(wren, "durance convene"))
        session = RitualSession.objects.get()
        self.assertEqual(session.initiator.character.key, "Path of the Voice Trainer")
        self.assertEqual(session.ritual.name, "Ritual of the Durance")
        self.assertIn(
            "The rite is complete",
            self.telnet(wren, f"ritual join {session.pk} testament={ORATION}"),
        )
        self.assertEqual(CharacterClassLevel.objects.get(character_id=wren.pk).level, 2)


class EnteringTheDurance(JourneyCase):
    """The intake rite (#2479): registration at the Academy, once for each character."""

    def test_with_no_academy_the_rite_is_refused(self) -> None:
        """Nobody is told they registered when there is nothing to register with."""
        room = self.make_room("The Intake Hall")
        ensure_durance_registration_ritual()
        maren = self.make_player("Maren", room=room)
        wren = self.make_player("Wren", room=room)
        self.telnet(maren, "ritual draft Ritual of the Durance: Registration invite=Wren")
        session = RitualSession.objects.get()
        self.telnet(wren, f"ritual join {session.pk}")

        told = self.telnet(maren, f"ritual fire {session.pk}")

        self.assertIn("Registration is closed because there is no Academy.", told)
        self.assertTrue(RitualSession.objects.exists())

    def test_newcomers_join_one_open_cohort_and_only_once(self) -> None:
        room = self.make_room("The Intake Hall")
        SceneFactory(room=room, is_active=True)
        academy = OrganizationFactory(name="Shroudwatch Academy")
        RitualFactory(
            name="Ritual of the Durance: Registration",
            service_function_path=_DURANCE_REGISTRATION_SERVICE_PATH,
            participation_rule=ParticipationRule.INDUCTION,
            min_participants=2,
        )
        maren = self.make_player("Maren", room=room)
        wren = self.make_player("Wren", room=room)
        ysmay = self.make_player("Ysmay", room=room)
        self.watch(wren)

        for newcomer in (wren, ysmay):
            self.telnet(
                maren, f"ritual draft Ritual of the Durance: Registration invite={newcomer.key}"
            )
            session = RitualSession.objects.get()
            self.telnet(newcomer, f"ritual join {session.pk} testament=I am here to begin.")
            told = self.telnet(maren, f"ritual fire {session.pk}")
            self.assertIn("is complete.", told)

        self.telnet(maren, "ritual draft Ritual of the Durance: Registration invite=Wren")
        session = RitualSession.objects.get()
        self.telnet(wren, f"ritual join {session.pk} testament=I am here to begin.")
        told = self.telnet(maren, f"ritual fire {session.pk}")
        self.assertIn("Wren is already registered for the Durance.", told)

        cohort = DuranceCohort.objects.get()
        self.assertEqual(cohort.organization_id, academy.pk)
        enrolled = CohortEnrollment.objects.filter(cohort=cohort)
        self.assertEqual(
            sorted(row.persona.character_sheet_id for row in enrolled), sorted([wren.pk, ysmay.pk])
        )
        for newcomer in (wren, ysmay):
            sheet = newcomer.sheet_data
            sheet.refresh_from_db()
            self.assertIsNotNone(sheet.durance_entered_at)
            self.assertEqual(sheet.durance_cohort_id, cohort.pk)
        self.assertNotIn("durance_antiphon", self.said(wren))
