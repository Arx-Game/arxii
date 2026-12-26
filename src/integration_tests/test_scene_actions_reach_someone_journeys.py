"""Journeys for a scene action, a cast and a capability reaching somebody (#5777).

The Lantern Hall, with a scene running. Maren acts. Tobin is a player character, and Orrin is
an NPC nobody plays. Maren can force things open, and the hall holds two shutters she could
use that on. She knows Ash Ward (a protection for one ally), Cinder Lash (an attack), and
Silver Tongue, which boosts her Intimidate. She may wear a mask.

Each journey types what a telnet player types or sends what the web client sends. The expected
lines come from the issue and from the words the game already used elsewhere: the dead
character's line is the one telnet gives, and the refused cast's line is the shared one for a
capability somebody lacks.
"""

from __future__ import annotations

from decimal import Decimal

from django.test import tag
from django.utils import timezone
from evennia import create_object
from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache
from rest_framework import status

from actions.definitions.conditions import TreatConditionAction
from actions.errors import TARGET_MISSING_MESSAGE
from actions.factories import ActionEnhancementFactory, ActionTemplateFactory
from actions.models import ActionTemplate
from commands import pending_actions
from evennia_extensions.factories import CharacterFactory
from integration_tests.harness import ComesAndGoes, JourneyCase
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import force_every_check_outcome
from world.classes.factories import (
    CharacterClassFactory,
    CharacterClassLevelFactory,
    PathFactory,
)
from world.combat.constants import RiskLevel
from world.combat.models import CombatEncounter
from world.combat.test_helpers import make_fight
from world.conditions.constants import DurationType
from world.conditions.factories import (
    CapabilityTypeFactory,
    ConditionCapabilityEffectFactory,
    ConditionTemplateFactory,
)
from world.conditions.services import apply_condition, has_condition
from world.magic.factories import (
    BinaryEffectTypeFactory,
    CharacterAnimaFactory,
    StyleCapabilityRequirementFactory,
    TechniqueAppliedConditionFactory,
    TechniqueFactory,
    TechniqueStyleFactory,
)
from world.magic.models import CharacterAnima, Technique
from world.magic.models.techniques import ConditionTargetKind
from world.magic.services.anima_ritual_action import ANIMA_RITUAL_ACTION_KEY
from world.mechanics.factories import (
    ApplicationFactory,
    ChallengeApproachFactory,
    ChallengeTemplateFactory,
    PrerequisiteFactory,
    PropertyFactory,
    TraitCapabilityDerivationFactory,
)
from world.mechanics.models import ObjectProperty
from world.progression.factories import CharacterPathHistoryFactory
from world.roster.factories import RosterFactory
from world.roster.models.choices import RosterType
from world.scenes.action_constants import ActionRequestStatus
from world.scenes.action_models import SceneActionRequest
from world.scenes.constants import InteractionMode
from world.scenes.factories import PlaceFactory, SceneFactory
from world.scenes.models import Interaction, Mute, Scene
from world.scenes.services import create_mask
from world.scenes.tests.cast_test_helpers import grant_technique
from world.seeds.checks import seed_check_resolution_tables
from world.seeds.consent import seed_social_consent_categories
from world.seeds.social_actions import ensure_social_action_templates
from world.traits.factories import StatTraitFactory
from world.traits.models import CharacterTraitValue, CheckOutcome, ResultChart
from world.vitals.constants import CharacterLifeState
from world.vitals.models import CharacterVitals

REQUESTS = "/api/action-requests/"
CAST = "/api/action-requests/cast/"
THE_DEAD = "The dead cannot do that."
NEEDS_A_VOICE = "You are not able to do that. Speaking needs a voice."
ANIMA = 20
SOCIAL_CHECKS = ("Seduction", "Intimidation", "Persuasion", "Deceive", "Performance")


def persona_of(character):
    return character.sheet_data.primary_persona


class _TheLanternHall(JourneyCase):
    """The hall, the scene, the three people and what Maren can do, built once."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_check_resolution_tables()
        for name in SOCIAL_CHECKS:
            CheckTypeFactory(name=name)
        ensure_social_action_templates()
        seed_social_consent_categories()

        hall = cls.make_room("The Lantern Hall")
        maren = cls.make_player("Maren", room=hall)
        tobin = cls.make_player("Tobin", room=hall)
        orrin = CharacterFactory(db_key="Orrin", location=hall)
        CharacterSheetFactory(character=orrin)
        scene = SceneFactory(room=hall)

        CharacterAnimaFactory(character=maren.sheet_data, current=ANIMA, maximum=ANIMA)
        for person in (maren, tobin, orrin):
            CharacterClassLevelFactory(
                character=person.sheet_data,
                character_class=CharacterClassFactory(),
                level=1,
                is_primary=True,
            )
            CharacterVitals.objects.create(
                character_sheet=person.sheet_data, health=50, max_health=50, base_max_health=50
            )

        warded = ConditionTemplateFactory(
            name="Ash-Warded", default_duration_type=DurationType.SCENE
        )
        ward = cls._technique("Ash Ward", maren)
        TechniqueAppliedConditionFactory(
            technique=ward, condition=warded, target_kind=ConditionTargetKind.ALLY
        )
        lash = cls._technique("Cinder Lash", maren, hostile=True)
        tongue = cls._technique("Silver Tongue", maren)
        ActionEnhancementFactory(base_action_key="intimidate", technique=tongue)

        cls._author_the_shutters(hall, maren)

        # An Incantation needs a voice. Nobody is on that Path until a journey says so.
        speech = CapabilityTypeFactory(name="speech", innate_level_tenths=10)
        incantation = TechniqueStyleFactory(name="Incantation")
        StyleCapabilityRequirementFactory(style=incantation, capability=speech)
        tomes = PathFactory(name="Path of Tomes", style=incantation)
        gag = ConditionTemplateFactory(name="Silenced")
        ConditionCapabilityEffectFactory(condition=gag, capability=speech, level_tenths=-100)

        cls.pks = {
            "hall": hall.pk,
            "maren": maren.pk,
            "tobin": tobin.pk,
            "orrin": orrin.pk,
            "scene": scene.pk,
            "ward": ward.pk,
            "lash": lash.pk,
            "tongue": tongue.pk,
            "tomes": tomes.pk,
            "warded": warded.pk,
            "gag": gag.pk,
        }
        flush_cache()

    @staticmethod
    def _technique(name: str, knower, *, hostile: bool = False) -> Technique:
        effect = {} if hostile else {"effect_type": BinaryEffectTypeFactory()}
        technique = TechniqueFactory(
            name=name,
            damage_profile=hostile,
            action_template=ActionTemplateFactory(check_type=CheckTypeFactory(name=f"{name} cast")),
            **effect,
        )
        grant_technique(persona_of(knower), technique)
        return technique

    @staticmethod
    def _author_the_shutters(hall: ObjectDB, maren: ObjectDB) -> None:
        """Two shutters that a strong character can force open: one capability, two objects."""
        force = CapabilityTypeFactory(name="force", innate_level_tenths=0)
        barred = PropertyFactory(name="barred shutter")
        template = ChallengeTemplateFactory(name="Barred shutter", severity_level=0)
        application = ApplicationFactory(
            name="Force a shutter",
            capability=force,
            target_property=barred,
            default_template=template,
        )
        ChallengeApproachFactory(
            challenge_template=template,
            application=application,
            check_type=CheckTypeFactory(name="Forcing"),
            display_name="Force it open",
        )
        for key in ("East shutter", "West shutter"):
            shutter = create_object("typeclasses.objects.Object", key=key, location=hall)
            ObjectProperty.objects.create(object=shutter, property=barred)
        strength = StatTraitFactory(name="Strength for the shutters")
        TraitCapabilityDerivationFactory(
            trait=strength, capability=force, base_value=0, trait_multiplier=Decimal(1)
        )
        CharacterTraitValue.objects.create(character=maren.sheet_data, trait=strength, value=20)

    def setUp(self) -> None:
        super().setUp()
        ResultChart.clear_cache()
        self.addCleanup(ResultChart.clear_cache)
        # The cooldown between two casts lives in memory, so another test's cast would count.
        pending_actions._LAST_ACTED.clear()
        self.seed_social_engagement()
        self.success = CheckOutcome.objects.get(name="Success")
        self.maren = self.person("maren")
        self.tobin = self.person("tobin")
        self.orrin = self.person("orrin")

    # -- who and what ---------------------------------------------------------------------

    def person(self, key: str) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.pks[key])

    def scene(self) -> Scene:
        return Scene.objects.get(pk=self.pks["scene"])

    def technique(self, key: str) -> Technique:
        return Technique.objects.get(pk=self.pks[key])

    def carries(self, character: ObjectDB, key: str) -> bool:
        from world.conditions.models import ConditionTemplate

        return has_condition(character, ConditionTemplate.objects.get(pk=self.pks[key]))

    def anima(self) -> int:
        return CharacterAnima.objects.get(character=self.maren.sheet_data).current

    def waiting(self) -> int:
        return SceneActionRequest.objects.filter(status=ActionRequestStatus.PENDING).count()

    # -- what Maren does ------------------------------------------------------------------

    def post(self, url: str, **fields):
        body = {"scene": self.pks["scene"], "initiator_persona": persona_of(self.maren).pk}
        with force_every_check_outcome(self.success):
            return self.api(self.account_of(self.maren)).post(url, body | fields, format="json")

    def cast(self, key: str, **fields):
        return self.post(CAST, technique_id=self.pks[key], **fields)

    def silence_maren(self) -> None:
        """Maren walks the Path of Tomes, whose casts are spoken, and cannot speak."""
        from world.classes.models import Path
        from world.conditions.models import ConditionTemplate

        CharacterPathHistoryFactory(
            character=self.maren.sheet_data, path=Path.objects.get(pk=self.pks["tomes"])
        )
        apply_condition(self.maren, ConditionTemplate.objects.get(pk=self.pks["gag"]))

    def kill_maren(self) -> None:
        vitals = CharacterVitals.objects.get(character_sheet=self.maren.sheet_data)
        vitals.life_state = CharacterLifeState.DEAD
        vitals.died_at = timezone.now()
        vitals.save()


@tag("regression")
class NoRequestNamesNobody(_TheLanternHall):
    """What a player sends on the web either reaches somebody or is refused."""

    def test_a_boosted_action_with_no_target_is_refused_and_leaves_nothing(self) -> None:
        """Regression for #5777. The boosted Intimidate was stored for nobody to answer."""
        response = self.post(REQUESTS, action_key="intimidate", technique_id=self.pks["tongue"])

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.data)
        self.assertEqual(response.json(), {"detail": TARGET_MISSING_MESSAGE})
        self.assertEqual(SceneActionRequest.objects.count(), 0)
        self.assertEqual(self.anima(), ANIMA)

    def test_a_boosted_action_with_its_target_reaches_them(self) -> None:
        """Regression for #5777. The technique and the target travel in one request."""
        self.connect_telnet(self.tobin)
        self.watch(self.tobin)
        response = self.post(
            REQUESTS,
            action_key="intimidate",
            technique_id=self.pks["tongue"],
            target_persona=persona_of(self.tobin).pk,
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        self.assertTold(
            self.tobin, "Maren is trying to intimidate Tobin. The technique is Silver Tongue. Type"
        )
        (asked,) = (
            self.api(self.account_of(self.tobin))
            .get(f"{REQUESTS}?status=pending&role=incoming")
            .json()["results"]
        )
        self.assertEqual(asked["initiator_name"], "Maren")
        self.assertEqual(asked["technique_name"], "Silver Tongue")

    def test_a_capability_sent_as_a_social_action_is_refused(self) -> None:
        """Regression for #5777. A use of the shutter was stored as an action named after
        its button."""
        response = self.post(REQUESTS, action_key="Force it open")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.data)
        self.assertEqual(SceneActionRequest.objects.count(), 0)

    def test_a_capability_used_on_one_of_two_shutters_resolves_at_once(self) -> None:
        """Regression for #5777. The list tells the two shutters apart, and the dispatch
        endpoint resolves the one the player picked."""
        client = self.api(self.account_of(self.maren))
        listed = client.get(f"/api/actions/characters/{self.maren.pk}/available/").json()
        uses = [row for row in listed["results"] if row["display_name"] == "Force it open"]
        self.assertEqual(len(uses), 2, uses)
        self.assertEqual({row["ref"]["backend"] for row in uses}, {"world_interaction"})
        self.assertEqual(len({row["ref"]["target_object_id"] for row in uses}), 2)

        with force_every_check_outcome(self.success):
            response = client.post(
                f"/api/actions/characters/{self.maren.pk}/dispatch/",
                {"ref": uses[1]["ref"], "kwargs": {}},
                format="json",
            )

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertFalse(response.json()["deferred"])
        self.assertEqual(SceneActionRequest.objects.count(), 0)

    def test_a_ritual_and_a_treatment_for_nobody_read_as_every_other_action(self) -> None:
        """Regression for #5777. These two had words of their own for a missing target."""
        for key in (ANIMA_RITUAL_ACTION_KEY, TreatConditionAction.key):
            with self.subTest(key=key):
                response = self.post(REQUESTS, action_key=key)

                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.data)
                self.assertEqual(response.json(), {"detail": TARGET_MISSING_MESSAGE})


@tag("regression")
class ACastDoesWhatItSays(_TheLanternHall):
    """Who a cast lands on, and who may make one."""

    def test_a_ward_cast_on_self_protects_the_caster(self) -> None:
        """Regression for #5777. With "Self / Room" the ward cost anima and landed on nobody."""
        response = self.cast("ward", target_persona=None)

        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        self.assertTrue(self.carries(self.maren, "warded"))
        self.assertFalse(self.carries(self.tobin, "warded"))

    def test_a_ward_typed_with_no_name_protects_the_caster(self) -> None:
        """Regression for #5777. The same cast on telnet."""
        with force_every_check_outcome(self.success):
            told = self.telnet(self.maren, "cast Ash Ward")

        self.assertIn("Your technique resolves.", told)
        self.assertTrue(self.carries(self.maren, "warded"))

    def test_a_ward_cast_on_an_ally_still_lands_on_the_ally(self) -> None:
        self.cast("ward", target_persona=persona_of(self.tobin).pk)

        self.assertTrue(self.carries(self.tobin, "warded"))
        self.assertFalse(self.carries(self.maren, "warded"))

    def test_a_ward_she_cannot_wear_is_refused_in_words(self) -> None:
        """Regression for #5777. The ward asks something of whoever it lands on, so cast with
        nobody named it asks it of Maren, and the refusal costs nothing."""
        self.technique("ward").target_prerequisites.add(PrerequisiteFactory(name="Winged"))

        web = self.cast("ward", target_persona=None)
        typed = self.telnet(self.maren, "cast Ash Ward")

        refusal = "Target does not meet this technique's targeting requirement."
        self.assertEqual(web.json(), {"detail": [refusal]})
        self.assertEqual(typed, refusal)
        self.assertEqual(self.anima(), ANIMA)

    def test_an_attack_with_no_target_still_strikes_nobody(self) -> None:
        response = self.cast("lash", target_persona=None)

        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        request = SceneActionRequest.objects.get()
        self.assertIsNone(request.target_persona)
        self.assertFalse(CombatEncounter.objects.exists())

    def test_a_silenced_incantation_says_that_it_needs_a_voice(self) -> None:
        """Regression for #5777. The cast went through, though ADR-0167 says a style gates
        casting. The refusal names what is missing and costs nothing."""
        self.silence_maren()

        web = self.cast("ward", target_persona=None)
        typed = self.telnet(self.maren, "cast Ash Ward")

        self.assertEqual(web.status_code, status.HTTP_400_BAD_REQUEST, web.data)
        self.assertEqual(web.json(), {"detail": NEEDS_A_VOICE})
        self.assertEqual(typed, NEEDS_A_VOICE)
        self.assertEqual(self.anima(), ANIMA)
        self.assertEqual(SceneActionRequest.objects.count(), 0)
        self.assertFalse(self.carries(self.maren, "warded"))

    def test_a_silenced_incantation_at_a_person_starts_no_fight(self) -> None:
        """Regression for #5777. A hostile cast asks the same question before it seeds one."""
        self.silence_maren()

        response = self.cast("lash", target_persona=persona_of(self.tobin).pk)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.data)
        self.assertFalse(CombatEncounter.objects.exists())
        self.assertEqual(SceneActionRequest.objects.count(), 0)

    def test_a_silenced_caster_with_no_path_still_casts(self) -> None:
        """No style and no requirement rows: nothing to refuse."""
        from world.conditions.models import ConditionTemplate

        apply_condition(self.maren, ConditionTemplate.objects.get(pk=self.pks["gag"]))

        response = self.cast("ward", target_persona=None)

        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)


@tag("regression")
class TheDeadDoNotAct(_TheLanternHall):
    """The web answers for a dead character with the words that telnet uses."""

    def test_an_action_and_a_cast_are_refused_in_telnets_words(self) -> None:
        """Regression for #5777. The web let a dead character act and cast."""
        self.kill_maren()
        self.assertIn(THE_DEAD, self.telnet(self.maren, "flirt Tobin"))
        self.assertIn(THE_DEAD, self.telnet(self.maren, "cast Ash Ward"))

        acted = self.post(REQUESTS, action_key="flirt", target_persona=persona_of(self.tobin).pk)
        cast = self.cast("ward", target_persona=None)

        for response in (acted, cast):
            self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.data)
            self.assertEqual(response.json(), {"detail": THE_DEAD})
        self.assertEqual(SceneActionRequest.objects.count(), 0)
        self.assertEqual(self.anima(), ANIMA)


@tag("regression")
class ATelnetPlayerIsAsked(_TheLanternHall):
    """A waiting action tells the player it waits for, and says what to type."""

    def tobin_plays_on_telnet(self) -> None:
        self.connect_telnet(self.tobin)
        self.watch(self.tobin)

    def ask(self, line: str = "flirt Tobin") -> int:
        told = self.telnet(self.maren, line)
        self.assertIn("Awaiting their response", told)
        return SceneActionRequest.objects.get(status=ActionRequestStatus.PENDING).pk

    def test_a_flirt_is_announced_with_the_words_to_type(self) -> None:
        """Regression for #5777. Tobin read nothing, though the help for ``accept`` says that
        the game tells him what to type."""
        self.tobin_plays_on_telnet()

        pk = self.ask()

        self.assertTold(self.tobin, "Maren is trying to flirt with Tobin.")
        self.assertTold(self.tobin, f"accept {pk}")
        self.assertTold(self.tobin, f"deny {pk}")
        self.assertIn("You deny the action", self.telnet(self.tobin, f"deny {pk}"))

    def test_a_flirt_sent_from_the_web_is_announced_too(self) -> None:
        """Regression for #5777. The same line, whichever client Maren uses."""
        self.tobin_plays_on_telnet()

        self.post(REQUESTS, action_key="flirt", target_persona=persona_of(self.tobin).pk)

        self.assertTold(self.tobin, "Maren is trying to flirt with Tobin.")

    def test_a_player_with_the_web_page_open_is_told_nothing_twice(self) -> None:
        """The page shows its own prompt, so no line goes to it."""
        self.watch(self.tobin)

        self.ask()

        self.assertNotTold(self.tobin, "is trying to flirt")

    def test_a_masked_flirt_names_the_mask(self) -> None:
        """Regression for #5777. The line names the face Maren wears and never Maren."""
        create_mask(self.maren.sheet_data, name="Crow Mask")
        self.tobin_plays_on_telnet()

        self.ask()

        self.assertRegex(self.said(self.tobin), r"^A .+ is trying to flirt with Tobin\.")
        self.assertNotTold(self.tobin, "Maren")

    def test_accepting_a_second_persuasion_too_soon_reads_as_a_sentence(self) -> None:
        """Regression for #5777. The second accept showed an error report."""
        self.telnet(self.maren, "persuade Tobin")
        with force_every_check_outcome(self.success):
            self.assertIn("You accept", self.telnet(self.tobin, "accept"))
        self.tobin_plays_on_telnet()
        self.telnet(self.maren, "persuade Tobin")

        with force_every_check_outcome(self.success):
            told = self.telnet(self.tobin, "accept")

        self.assertIn("Wait before trying persuasion again.", told)
        self.assertNotIn("You accept", told)
        self.assertEqual(self.waiting(), 1, "the offer stays open")
        self.assertTold(self.tobin, "Maren is trying to persuade Tobin.")

    def a_deadly_fight_is_under_way(self) -> None:
        make_fight(
            pcs=[self.orrin.sheet_data],
            pc_health=None,
            opponents=0,
            scene=self.scene(),
            room=self.person("hall"),
            risk_level=RiskLevel.LETHAL,
        )

    def test_a_cast_that_would_pull_him_into_a_deadly_fight_says_so(self) -> None:
        """Regression for #5777. The cast waits for Tobin to accept the risk, and he was told
        nothing of either."""
        self.a_deadly_fight_is_under_way()
        self.tobin_plays_on_telnet()

        response = self.cast("lash", target_persona=persona_of(self.tobin).pk)

        self.assertEqual(response.json()["status"], ActionRequestStatus.PENDING)
        self.assertTold(self.tobin, "Maren wants to cast Cinder Lash on you.")
        self.assertTold(self.tobin, "you join a fight whose risk is lethal.")
        self.assertTold(self.tobin, f"accept {response.json()['id']}")

    def test_a_player_who_has_muted_her_reads_nothing_of_it(self) -> None:
        """Regression for #5777. The same cast wrote to a player who had muted Maren.
        Since #5846 the cast is refused before it is sent."""
        Mute.objects.create(
            owner=self.account_of(self.tobin).player_data,
            muted_persona=persona_of(self.maren),
            mute_ic=True,
        )
        self.a_deadly_fight_is_under_way()
        self.tobin_plays_on_telnet()

        response = self.cast("lash", target_persona=persona_of(self.tobin).pk)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.data)
        self.assertIn("Tobin is not receptive.", str(response.json()))
        self.assertEqual(self.waiting(), 0)
        self.assertNotTold(self.tobin, "Maren")

    def test_an_npcs_action_he_may_only_resist_offers_no_refusal(self) -> None:
        """Regression for #5777. ``deny`` would be refused, so the line does not offer it."""
        vael = self.make_player("Vael", room=self.person("hall"))
        vael.sheet_data.roster_entry.move_to_roster(RosterFactory(roster_type=RosterType.NPC))
        template = ActionTemplate.objects.get(name="Intimidate")
        template.resist_check_type = CheckTypeFactory(name="Composure")
        template.save()
        self.tobin_plays_on_telnet()

        self.assertIn("Awaiting their response", self.telnet(vael, "intimidate Tobin"))

        self.assertTold(self.tobin, "Vael is trying to intimidate Tobin.")
        self.assertTold(self.tobin, "You can resist this but not refuse it.")
        self.assertNotTold(self.tobin, "deny")


@tag("regression")
class AnNpcAnswersAtOnce(_TheLanternHall):
    """Nobody plays Orrin, so an action on him has its result when the line is typed."""

    def type_at_orrin(self, verb: str) -> None:
        self.connect_telnet(self.maren)
        with (
            force_every_check_outcome(self.success),
            self.captureOnCommitCallbacks(execute=True),
        ):
            self.telnet(self.maren, f"{verb} Orrin")

    def test_persuading_him_reads_as_answered(self) -> None:
        """Regression for #5777. The line said "Awaiting their response"."""
        self.type_at_orrin("persuade")

        self.assertNotTold(self.maren, "Awaiting their response")
        self.assertTold(self.maren, "Maren attempts to persuade Orrin: Success")
        self.assertEqual(self.waiting(), 0)

    def test_flirting_with_him_says_what_it_did_to_his_regard(self) -> None:
        """Regression for #5777. The web said how his regard changed, and telnet did not."""
        self.type_at_orrin("flirt")

        self.assertNotTold(self.maren, "Awaiting their response")
        self.assertTold(self.maren, "You try to flirt with Orrin. Orrin's regard for you warms")


class TableTalkFromSomebodyWhoLeft(ComesAndGoes, _TheLanternHall):
    """A result for a table stays at the table when the person who tried it has logged out."""

    @tag("regression")
    def test_an_answer_after_the_logout_stays_at_the_table(self) -> None:
        """Regression for a table-talk action accepted after its initiator logged out: the
        result was posted to the whole scene. Orrin stands in the hall and sits nowhere."""
        table = PlaceFactory(room=self.maren.location.room_profile, name="The Long Table")
        for person in (self.maren, self.tobin):
            self.telnet(person, "places join The Long Table")
        orrin = ObjectDB.objects.get(pk=self.pks["orrin"])
        self.arrive(self.maren)
        asked = self.post(
            REQUESTS,
            action_key="flirt",
            target_persona=persona_of(self.tobin).pk,
            delivery="table_talk",
        )
        self.assertEqual(asked.status_code, status.HTTP_201_CREATED, asked.data)
        self.leave(self.maren)
        self.assertIsNone(self.maren.location)
        self.watch(self.tobin, orrin)

        with force_every_check_outcome(self.success), self.captureOnCommitCallbacks(execute=True):
            self.assertIn("You accept", self.telnet(self.tobin, "accept"))

        result = Interaction.objects.get(mode=InteractionMode.ACTION)
        self.assertEqual(result.place_id, table.pk)
        self.assertShownRow(self.tobin, result.content)
        self.assertNotShownRow(orrin, result.content)
