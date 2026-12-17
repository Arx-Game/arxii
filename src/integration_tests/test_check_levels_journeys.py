"""Journeys for where a check's level comes from (#5405).

Ravenna, a Junior GM, gives a one-off scene a level and calls checks in it; Ysmay, who started
the scene and is not its GM, reads them.

Expected words, gaps and refusals come from the issue's rules, not from what the code prints:

- A scene's level is the running story beat's target level, else the level a GM set on the
  scene, else 1. The roller's own level never moves it.
- The six words are steps from that level, so a roller as strong as level 1 reads six different
  words in a level 1 scene, each the one that was picked.
- A Junior GM may set a level up to 5. Staff have no limit.
- The seeded ladder gives level N the points 18 + 8 x (N - 1) and rank N, for the low levels
  used here, and the result charts are named by gap.
- An opponent with a typed level has it. Left blank, it takes the named character's own, else
  the creature's, else the scene's, and a later change to the scene's level leaves it alone.
  The same GM rank limit holds on a typed one. An opponent's level stops at 30, so a beat above
  that gives a level 30 opponent.
- A death check follows the scene, so the same blow in a level 3 scene reads harder than in a
  level 1 scene.
- A drink check is Normal at the scene's level, so a level 12 drinker in a scene with no level
  reads it as Trivial.
- Searching for someone who sneaks shows no difficulty word: the hider is undiscovered.
- Gathering, destroying and examining evidence are Normal at the scene's level, which is 1
  with none declared. A forgery adds the forger's work on top of that.
- A mission's checks sit at the bottom of its level range. A check staff mark Hard reads Hard
  to a character at that level and an easier word to a level 6 character; a check nobody
  marked reads Normal.
"""

from __future__ import annotations

from typing import Any

from django.test import override_settings
from rest_framework import status

from evennia_extensions.factories import (
    AccountFactory,
    CharacterFactory,
    ObjectDBFactory,
    RoomProfileFactory,
)
from integration_tests.harness import JourneyCase
from integration_tests.test_minding_your_own_affairs_journeys import fill_action_points
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.display import describe_check
from world.checks.factories import CheckTypeFactory, CheckTypeTraitFactory
from world.checks.models import CheckType
from world.checks.test_helpers import force_check_outcome, force_every_check_outcome
from world.classes.factories import CharacterClassLevelFactory
from world.combat.constants import OpponentTier
from world.combat.factories import (
    CreatureTemplateFactory,
    LethalDuelFactory,
    OpponentTierTemplateFactory,
    ThreatPoolEntryFactory,
    ThreatPoolFactory,
)
from world.combat.models import (
    CombatEncounter,
    CombatOpponent,
    CombatOpponentAction,
    CombatRoundAction,
)
from world.combat.services import acknowledge_encounter_risk, resolve_round
from world.conditions.factories import (
    ConditionCategoryFactory,
    ConditionCheckModifierFactory,
    ConditionInstanceFactory,
    ConditionTemplateFactory,
)
from world.conditions.intoxication_content import ensure_intoxication_content
from world.conditions.models import ConditionTemplate
from world.gm.constants import GMLevel
from world.gm.factories import GMProfileFactory, seed_default_gm_level_caps
from world.items.factories import ItemInstanceFactory
from world.items.models import ItemTemplate
from world.justice.constants import EvidenceState
from world.justice.factories import CrimeKindFactory
from world.justice.models import CrimeEvidence
from world.justice.services import tag_deed_crimes
from world.magic.factories import CharacterAnimaFactory
from world.missions.constants import OptionKind, OptionSource
from world.missions.factories import (
    MissionNodeFactory,
    MissionOptionFactory,
    MissionOptionRouteFactory,
    MissionTemplateFactory,
)
from world.missions.services.run import staff_assign_mission
from world.scenes.factories import SceneFactory
from world.scenes.models import Scene
from world.seeds.checks import seed_check_resolution_tables
from world.seeds.game_content.items import seed_consumable_catalog
from world.seeds.investigation_checks import seed_investigation_check_content
from world.seeds.modifier_values import seed_modifier_value_tables
from world.seeds.security_checks import seed_security_check_content
from world.societies.factories import LegendEntryFactory
from world.stealth.services import is_sneaking
from world.stories.factories import BeatFactory, StoryFactory
from world.traits.factories import (
    CharacterTraitValueFactory,
    CheckOutcomeFactory,
    TraitFactory,
)
from world.traits.models import CheckOutcome, ResultChart, TraitType
from world.vitals.constants import DEATH_CHECK_NAME, CharacterLifeState
from world.vitals.factories import CharacterVitalsFactory
from world.vitals.seeds import seed_survivability_content

# Level 1's strength is 18 points. A level 1 character brings 9 of her own to a check with no
# traits, so a condition adds the other 9.
TOP_UP_TO_LEVEL_ONE = 9

# The six words a GM picks from: each word's chart name and the one rank gap it stands for.
GM_WORDS = {
    "trivial": ("Trivial", 5),
    "easy": ("Easy", 3),
    "normal": ("Normal", 1),
    "hard": ("Hard", -1),
    "daunting": ("Daunting", -3),
    "harrowing": ("Harrowing", -5),
}


class ASceneHasALevel(JourneyCase):
    """Ysmay starts a scene and Ravenna, a Junior GM, runs it."""

    def setUp(self) -> None:
        super().setUp()
        seed_check_resolution_tables()
        seed_modifier_value_tables()
        ResultChart.clear_cache()
        seed_default_gm_level_caps()
        self.check = CheckTypeFactory(name="<Test check>", description="<Test check text>")
        self.room = self.make_room("The Test Room")
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.ravenna = self.make_player("Ravenna", room=self.room)
        template = ConditionTemplateFactory(name="<Test condition>")
        ConditionCheckModifierFactory(
            condition=template,
            check_type=self.check,
            check_category=None,
            modifier_value=TOP_UP_TO_LEVEL_ONE,
        )
        ConditionInstanceFactory(target=self.ysmay, condition=template)
        self.gm_account = self.account_of(self.ravenna)
        GMProfileFactory(account=self.gm_account, level=GMLevel.JUNIOR)
        self.telnet(self.ysmay, "scene start")
        self.scene = Scene.objects.active_for_room(self.room).first()
        self.assertIsNotNone(self.scene)
        self.telnet(self.ysmay, "scene gm Ravenna")
        self.assertTrue(self.scene.is_gm(self.gm_account))

    # -- acting -----------------------------------------------------------------

    def set_level(self, account: Any, level: int | None) -> Any:
        return self.api(account).patch(
            f"/api/scenes/{self.scene.pk}/", {"level": level}, format="json"
        )

    def assert_level_set(self, account: Any, level: int) -> None:
        response = self.set_level(account, level)
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        self.assertEqual(response.json()["level"], level)

    def read_called_check(self, word: str) -> tuple[str, int]:
        """Ravenna calls for the check at ``word``; Ysmay reads her prompt's word and gap."""
        result = self.web(
            self.ravenna,
            "call_for_check",
            check_type_ref=self.check.pk,
            difficulty=word,
            targets=[self.ysmay.pk],
        )
        self.assertTrue(result.detail.success, result.detail.message)
        response = self.api(self.account_of(self.ysmay)).get("/api/checks/check-call-targets/")
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        data = response.json()
        rows = data["results"] if isinstance(data, dict) else data
        newest = max(rows, key=lambda row: row["call_id"])
        card = newest["check_card"]
        return card["difficulty_word"], card["rank_gap"]

    def call_preview(self) -> dict[str, Any]:
        response = self.api(self.gm_account).get(
            "/api/checks/call-preview/",
            {
                "check_type": self.check.pk,
                "difficulty": "normal",
                "scene": self.scene.pk,
                "targets": [self.ysmay.sheet_data.pk],
            },
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        return response.json()

    def start_fight(self) -> None:
        """Ravenna opens a fight in the scene, with a pool for her opponents to act from."""
        OpponentTierTemplateFactory(tier=OpponentTier.MOOK)
        self.pool = ThreatPoolFactory(name="Brawlers")
        self.telnet(self.ravenna, "encounter create timed")
        self.encounter = CombatEncounter.objects.get(scene=self.scene)

    def shown_levels(self) -> dict[str, int]:
        """Each opponent's level as the fight's own page reports it."""
        response = self.api(self.gm_account).get(f"/api/combat/{self.encounter.pk}/")
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        return {row["name"]: row["level"] for row in response.json()["opponents"]}

    def blank_level(self, account: Any, **query: int) -> int:
        """The grey number the Add Opponent dialog shows in its empty Level field."""
        response = self.api(account).get(
            f"/api/combat/{self.encounter.pk}/opponent-defaults/",
            {"tier": OpponentTier.MOOK, **query},
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        return response.json()["blank_level"]

    def rest_add_opponent(self, account: Any, **fields: Any) -> Any:
        return self.api(account).post(
            f"/api/combat/{self.encounter.pk}/add_opponent/",
            {"tier": OpponentTier.MOOK, "threat_pool_id": self.pool.pk, **fields},
            format="json",
        )

    # -- the journeys -----------------------------------------------------------

    def test_a_level_one_roller_reads_six_different_words_in_a_level_one_scene(self) -> None:
        self.assert_level_set(self.gm_account, 1)

        read = {word: self.read_called_check(word) for word in GM_WORDS}

        self.assertEqual(read, GM_WORDS)

    def test_a_higher_scene_level_makes_the_same_word_harder(self) -> None:
        self.assert_level_set(self.gm_account, 3)

        # Two levels above hers, so every gap is two ranks lower.
        self.assertEqual(self.read_called_check("normal"), ("Hard", -1))
        self.assertEqual(self.read_called_check("trivial"), ("Easy", 3))
        self.assertEqual(self.call_preview()["story_level"], 3)

    def test_with_no_level_declared_the_level_is_one(self) -> None:
        self.assertEqual(self.read_called_check("normal"), GM_WORDS["normal"])
        self.assertEqual(self.call_preview()["story_level"], 1)

    def test_a_beats_level_applies_until_the_gm_types_one(self) -> None:
        beat = BeatFactory(episode__chapter__story=StoryFactory(), target_level=4)
        self.scene.running_beat = beat
        self.scene.save(update_fields=["running_beat"])

        self.assertEqual(self.call_preview()["story_level"], 4)
        self.assertEqual(self.read_called_check("normal"), ("Daunting", -2))
        detail = self.api(self.gm_account).get(f"/api/scenes/{self.scene.pk}/").json()
        self.assertEqual(
            (detail["level"], detail["beat_level"], detail["viewer_can_set_level"]),
            (None, 4, True),
        )

        self.assert_level_set(self.gm_account, 2)
        self.assertEqual(self.call_preview()["story_level"], 2)

        cleared = self.set_level(self.gm_account, None)
        self.assertEqual(cleared.status_code, status.HTTP_200_OK, cleared.content)
        self.assertEqual(self.call_preview()["story_level"], 4)

    def test_a_junior_gm_is_held_to_her_ranks_limit_and_staff_are_not(self) -> None:
        refused = self.set_level(self.gm_account, 8)

        self.assertEqual(refused.status_code, status.HTTP_400_BAD_REQUEST, refused.content)
        self.assertEqual(
            refused.json(), {"level": ["Level 8 is above the limit of 5 for this GM rank."]}
        )
        self.assert_level_set(self.gm_account, 5)
        self.assert_level_set(AccountFactory(is_staff=True), 20)

    def test_the_scenes_starter_who_is_not_a_gm_cannot_set_a_level(self) -> None:
        starter = self.account_of(self.ysmay)
        self.assert_level_set(self.gm_account, 2)

        refused = self.set_level(starter, 3)

        self.assertEqual(refused.status_code, status.HTTP_400_BAD_REQUEST, refused.content)
        self.assertEqual(refused.json(), {"level": ["Only a GM or staff can set a scene's level."]})
        detail = self.api(starter).get(f"/api/scenes/{self.scene.pk}/").json()
        self.assertFalse(detail["viewer_can_set_level"])
        self.assertIsNone(detail["level"])

    def test_the_same_limit_holds_on_a_story_beats_level(self) -> None:
        beat = BeatFactory(episode__chapter__story=StoryFactory(owners=[self.gm_account]))

        refused = self.api(self.gm_account).patch(
            f"/api/beats/{beat.pk}/", {"target_level": 8}, format="json"
        )

        self.assertEqual(refused.status_code, status.HTTP_400_BAD_REQUEST, refused.content)
        self.assertEqual(
            refused.json(),
            {"target_level": ["Level 8 is above the limit of 5 for this GM rank."]},
        )

    def test_a_blank_opponent_takes_the_scenes_level_and_keeps_it(self) -> None:
        self.assert_level_set(self.gm_account, 4)
        self.start_fight()
        self.assertEqual(self.blank_level(self.gm_account), 4)

        told = self.telnet(self.ravenna, f"encounter add tier=mook pool={self.pool.pk} Brute")

        self.assertIn("Opponent 'Brute' added to the encounter.", told)
        self.assertEqual(self.shown_levels(), {"Brute": 4})
        self.assert_level_set(AccountFactory(is_staff=True), 6)
        self.assertEqual(self.shown_levels(), {"Brute": 4})
        self.assertEqual(self.blank_level(self.gm_account), 6)

        # With the typed level cleared, the beat's applies. It has no limit, and an opponent's
        # stops at 30.
        self.set_level(AccountFactory(is_staff=True), None)
        beat = BeatFactory(episode__chapter__story=StoryFactory(), target_level=40)
        self.scene.running_beat = beat
        self.scene.save(update_fields=["running_beat"])
        self.assertEqual(self.blank_level(self.gm_account), 30)
        self.telnet(self.ravenna, f"encounter add tier=mook pool={self.pool.pk} Giant")
        self.assertEqual(self.shown_levels(), {"Brute": 4, "Giant": 30})

    def test_a_named_character_keeps_their_own_level(self) -> None:
        self.assert_level_set(self.gm_account, 4)
        self.start_fight()
        sheet = CharacterSheetFactory(character=CharacterFactory(db_key="Odo", location=self.room))
        CharacterClassLevelFactory(character=sheet, level=7, is_primary=True)
        persona = sheet.primary_persona
        staff = AccountFactory(is_staff=True)

        self.assertEqual(self.blank_level(staff, persona_id=persona.pk), 7)
        # Ravenna's scene has no story that uses Odo, so the number does not give Odo away.
        self.assertEqual(self.blank_level(self.gm_account, persona_id=persona.pk), 4)
        response = self.rest_add_opponent(staff, persona_id=persona.pk)

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        self.assertEqual(self.shown_levels(), {persona.name: 7})

    def test_a_creature_brings_its_own_level_and_a_blank_one_takes_the_scenes(self) -> None:
        self.assert_level_set(self.gm_account, 4)
        self.start_fight()
        wolf = CreatureTemplateFactory(name="<Test wolf>", tier=OpponentTier.MOOK, level=2)
        rat = CreatureTemplateFactory(name="<Test rat>", tier=OpponentTier.MOOK)
        self.assertEqual(self.blank_level(self.gm_account, creature_template_id=wolf.pk), 2)
        self.assertEqual(self.blank_level(self.gm_account, creature_template_id=rat.pk), 4)

        for template in (wolf, rat):
            result = self.web(self.ravenna, "spawn_creature", template=template.pk)
            self.assertTrue(result.detail.success, result.detail.message)

        self.assertEqual(self.shown_levels(), {"<Test wolf>": 2, "<Test rat>": 4})

    def test_a_typed_level_is_held_to_the_gms_rank_limit(self) -> None:
        self.start_fight()
        refusal = "Level 8 is above the limit of 5 for this GM rank."
        wolf = CreatureTemplateFactory(name="<Test wolf>", tier=OpponentTier.MOOK)

        told = self.telnet(
            self.ravenna, f"encounter add tier=mook pool={self.pool.pk} level=8 Brute"
        )
        spawned = self.web(self.ravenna, "spawn_creature", template=wolf.pk, level=8)
        posted = self.rest_add_opponent(self.gm_account, name="Brute", level=8)
        nonsense = self.telnet(
            self.ravenna, f"encounter add tier=mook pool={self.pool.pk} level=high Brute"
        )

        self.assertIn(refusal, told)
        self.assertEqual((spawned.detail.success, spawned.detail.message), (False, refusal))
        self.assertEqual(posted.status_code, status.HTTP_400_BAD_REQUEST, posted.content)
        self.assertEqual(posted.json(), {"level": [refusal]})
        self.assertIn("'level' must be a whole number of 1 or more.", nonsense)
        self.assertFalse(CombatOpponent.objects.filter(encounter=self.encounter).exists())

    def test_a_typed_level_wins_over_the_scenes(self) -> None:
        self.assert_level_set(self.gm_account, 4)
        self.start_fight()

        told = self.telnet(
            self.ravenna, f"encounter add tier=mook pool={self.pool.pk} level=3 Brute"
        )

        self.assertIn("Opponent 'Brute' added to the encounter.", told)
        self.assertEqual(self.shown_levels(), {"Brute": 3})
        # Ysmay fights in it and is not its GM, so the page gives her no level.
        self.telnet(self.ysmay, "combat join")
        self.assertTrue(self.encounter.participants.filter(character_sheet=self.ysmay.sheet_data))
        response = self.api(self.account_of(self.ysmay)).get(f"/api/combat/{self.encounter.pk}/")
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        self.assertEqual(
            [(row["name"], row["level"]) for row in response.json()["opponents"]],
            [("Brute", None)],
        )


@override_settings(SEED_SAMPLE_CONTENT=True)
class ThingsThatHappenInAScene(JourneyCase):
    """Checks nobody picks a word for: dying, holding her drink and spotting a sneak."""

    def setUp(self) -> None:
        super().setUp()
        seed_check_resolution_tables()
        seed_modifier_value_tables()
        ResultChart.clear_cache()
        self.addCleanup(ResultChart.clear_cache)

    def death_check_read_in_a_scene_of(self, name: str, level: int | None) -> dict[str, Any]:
        """A captain's blow takes ``name`` to just below zero; the death line she reads.

        She stands at 1 health of 10000, so any blow that lands takes her below zero by less
        than one percent, and the death check carries no depth scaling: only the scene's level
        moves it.
        """
        room = self.make_room(f"The Test Yard of {name}")
        player = self.make_player(name, room=room)
        sheet = player.sheet_data
        pool = ThreatPoolFactory(name=f"<Test blows at {name}>")
        blow = ThreatPoolEntryFactory(pool=pool, name="<Test blow>")
        encounter = LethalDuelFactory.create(
            pc_sheet=sheet,
            room=room,
            tier=OpponentTier.ELITE,
            opponent_kwargs={"name": "<Test captain>", "max_health": 200, "threat_pool": pool},
        )
        encounter.scene.level = level
        encounter.scene.save(update_fields=["level"])
        CharacterVitalsFactory(
            character_sheet=sheet,
            health=1,
            max_health=10000,
            life_state=CharacterLifeState.ALIVE,
        )
        CharacterAnimaFactory(character=sheet, current=20, maximum=20)
        participant = encounter.participants.get()
        action = CombatOpponentAction.objects.create(
            opponent=encounter.opponents.get(), round_number=1, threat_entry=blow
        )
        action.targets.add(participant)
        CombatRoundAction.objects.create(
            participant=participant, round_number=1, focused_action=None, focused_category=None
        )
        acknowledge_encounter_risk(encounter, sheet)
        self.watch(player)
        success = CheckOutcome.objects.get(name="Success")

        with self.captureOnCommitCallbacks(execute=True), force_every_check_outcome(success):
            resolve_round(encounter)

        lines = [
            line
            for _args, kwargs in self.mailbox(player).calls
            if "interaction" in kwargs
            for line in kwargs["interaction"][1]["check_lines"]
        ]
        death_check = CheckType.objects.get(name=DEATH_CHECK_NAME)
        return next(line for line in lines if line["check_name"] == death_check.public_name)

    def test_the_same_blow_is_a_harder_death_check_in_a_higher_scene(self) -> None:
        seed_survivability_content()

        low = self.death_check_read_in_a_scene_of("Ysmay", None)
        high = self.death_check_read_in_a_scene_of("Tomas", 3)

        self.assertLess(high["rank_gap"], low["rank_gap"])

    def test_a_level_twelve_drinker_reads_the_drink_check_as_trivial(self) -> None:
        ensure_intoxication_content()
        seed_consumable_catalog()
        room = self.make_room("The Test Tavern")
        kell = self.make_player("Kell", room=room)
        CharacterClassLevelFactory(character=kell.sheet_data, level=12, is_primary=True)
        self.telnet(kell, "scene start")
        # Strong Ale is two more on a ladder that rolls from seven.
        ConditionInstanceFactory(
            target=kell,
            condition=ConditionTemplate.objects.get(name="Intoxicated"),
            severity=5,
        )
        ale = ObjectDBFactory(db_key="Strong Ale", location=kell)
        ItemInstanceFactory(
            template=ItemTemplate.objects.get(name="Strong Ale"),
            game_object=ale,
            holder_character_sheet=kell.sheet_data,
            charges=1,
        )
        success = CheckOutcome.objects.get(name="Success")

        with force_check_outcome(success) as roll:
            told = self.telnet(kell, "use Strong Ale")

        self.assertIn("You use Strong Ale.", told)
        self.assertEqual(roll.check_type.name, "fatigue_endurance_physical")
        card = describe_check(kell, roll.check_type, roll.target_difficulty)
        self.assertEqual(card.difficulty_word, "Trivial")

    def test_searching_for_a_sneak_shows_no_difficulty_word(self) -> None:
        seed_investigation_check_content()
        CheckTypeFactory(name="Stealth")
        category = ConditionCategoryFactory(name="Concealed", conceals_from_perception=True)
        ConditionTemplateFactory(name="Concealed", category=category)
        room = self.make_room("The Test Gallery")
        RoomProfileFactory(objectdb=room)
        ysmay = self.make_player("Ysmay", room=room)
        hobb = self.make_player("Hobb", room=room)
        fill_action_points(ysmay)
        with force_check_outcome(CheckOutcomeFactory(name="<Hidden>", success_level=1)):
            self.telnet(hobb, "sneak")
        self.assertTrue(is_sneaking(hobb))
        self.watch(ysmay, hobb)

        with (
            self.captureOnCommitCallbacks(execute=True),
            force_check_outcome(CheckOutcomeFactory(name="<Missed>", success_level=-1)) as roll,
        ):
            told = self.telnet(ysmay, "search")

        self.assertEqual(roll.check_type.name, "Search")
        self.assertIn("You search but turn up nothing.", told)
        shown = told + self.said(ysmay) + self.said(hobb)
        for word, _gap in GM_WORDS.values():
            self.assertNotIn(word, shown)
        for player in (ysmay, hobb):
            for _args, kwargs in self.mailbox(player).calls:
                self.assertNotIn("roulette_result", kwargs)
                self.assertNotIn("interaction", kwargs)


@override_settings(SEED_SAMPLE_CONTENT=True)
class EvidenceIsHandledAtTheScenesLevel(JourneyCase):
    """Ysmay gathers, examines and destroys what a theft of hers left in the alley."""

    def setUp(self) -> None:
        super().setUp()
        seed_check_resolution_tables()
        seed_security_check_content()
        self.alley = self.make_room("The Test Alley")
        profile = RoomProfileFactory(objectdb=self.alley)
        self.ysmay = self.make_player("Ysmay", room=self.alley)
        fill_action_points(self.ysmay)
        self.telnet(self.ysmay, "scene start")
        self.scene = Scene.objects.active_for_room(self.alley).first()
        theft = CrimeKindFactory(slug="theft", name="Theft")
        deed = LegendEntryFactory(
            persona=self.ysmay.sheet_data.primary_persona,
            scene=SceneFactory(location=profile, is_active=False),
        )
        tag_deed_crimes(deed, [theft])
        self.evidence = CrimeEvidence.objects.get(deed=deed)

    def rolled(self, line: str) -> int:
        """The difficulty Ysmay's command rolls against."""
        with force_check_outcome(CheckOutcome.objects.get(name="Success")) as roll:
            self.telnet(self.ysmay, line)
        return roll.target_difficulty

    def set_scene_level(self, level: int) -> None:
        self.scene.level = level
        self.scene.save(update_fields=["level"])

    def test_gathering_and_destroying_follow_the_scenes_level(self) -> None:
        # Normal is one rank below the level's own: 0 points at level 1, level 2's 26 at 3.
        self.assertEqual(self.rolled(f"evidence gather {self.evidence.pk}"), 0)
        self.set_scene_level(3)
        self.assertEqual(self.rolled(f"evidence dispose {self.evidence.pk}"), 26)

    def test_a_forgery_adds_only_the_forgers_work(self) -> None:
        self.set_scene_level(3)
        self.assertEqual(self.rolled(f"evidence gather {self.evidence.pk}"), 26)
        evidence = CrimeEvidence.objects.get(pk=self.evidence.pk)
        evidence.state = EvidenceState.PRODUCED
        evidence.tamper_quality = 15
        evidence.save(update_fields=["state", "tamper_quality"])

        self.assertEqual(self.rolled(f"evidence examine {evidence.pk}"), 26 + 15)


class AMissionCheckIsReadFromItsMissionsLevel(JourneyCase):
    """A mission open to levels 1 to 5. Staff mark its climb Hard and leave its swim unmarked."""

    def setUp(self) -> None:
        super().setUp()
        seed_check_resolution_tables()
        seed_modifier_value_tables()
        ResultChart.clear_cache()
        self.addCleanup(ResultChart.clear_cache)
        room = self.make_room("The Quarry")
        self.ysmay = self.make_player("Ysmay", room=room)
        self.hobb = self.make_player("Hobb", room=room)
        CharacterClassLevelFactory(character=self.hobb.sheet_data, level=6, is_primary=True)
        self.template = MissionTemplateFactory(
            name="<Test mission>", level_band_min=1, level_band_max=5
        )
        entry = MissionNodeFactory(template=self.template, key="entry", is_entry=True)
        outcomes = list(CheckOutcome.objects.all())
        self.options = []
        for order, name in enumerate(("<Climb>", "<Swim>")):
            check = CheckTypeFactory(name=name)
            option = MissionOptionFactory(
                node=entry,
                order=order,
                key=f"option-{order}",
                option_kind=OptionKind.CHECK,
                source_kind=OptionSource.AUTHORED,
                authored_check_type=check,
            )
            for outcome in outcomes:
                MissionOptionRouteFactory(option=option, outcome_tier=outcome, target_node=None)
            self.options.append(option)
            # A mission roll gathers no condition modifiers, so each has the other 9 points
            # of level 1's strength from a stat. Hobb's six levels bring more of their own.
            stat = TraitFactory(name=f"<Test stat {order}>", trait_type=TraitType.STAT)
            CheckTypeTraitFactory(check_type=check, trait=stat)
            for player in (self.ysmay, self.hobb):
                CharacterTraitValueFactory(
                    character=player.sheet_data, trait=stat, value=TOP_UP_TO_LEVEL_ONE
                )
        climb = self.options[0]
        marked = self.api(AccountFactory(is_staff=True)).patch(
            f"/api/missions/options/{climb.pk}/", {"difficulty_word": "hard"}, format="json"
        )
        self.assertEqual(marked.status_code, status.HTTP_200_OK, marked.content)
        self.assertEqual(marked.json()["difficulty_word"], "hard")
        self.runs = {
            player.key: staff_assign_mission(self.template, player)
            for player in (self.ysmay, self.hobb)
        }

    def words_read(self, player: Any) -> list[tuple[str, int]]:
        """The word and gap on the climb's card and then on the swim's."""
        response = self.api(self.account_of(player)).get(
            f"/api/missions/journal/{self.runs[player.key].pk}/beat/"
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        cards = {row["option_id"]: row["check_card"] for row in response.json()["options"]}
        return [
            (cards[option.pk]["difficulty_word"], cards[option.pk]["rank_gap"])
            for option in self.options
        ]

    def test_a_marked_check_reads_its_word_at_the_missions_level(self) -> None:
        self.assertEqual(self.words_read(self.ysmay), [GM_WORDS["hard"], GM_WORDS["normal"]])

    def test_a_stronger_character_reads_an_easier_word(self) -> None:
        (climb_word, climb_gap), _swim = self.words_read(self.hobb)

        self.assertNotEqual(climb_word, GM_WORDS["hard"][0])
        self.assertGreater(climb_gap, GM_WORDS["hard"][1])

    def test_the_roll_reads_the_same_word_as_the_card(self) -> None:
        response = self.api(self.account_of(self.ysmay)).post(
            f"/api/missions/journal/{self.runs[self.ysmay.key].pk}/resolve/",
            {"option_id": self.options[0].pk},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        line = response.json()["check_line"]
        self.assertEqual((line["difficulty_word"], line["rank_gap"]), GM_WORDS["hard"])
