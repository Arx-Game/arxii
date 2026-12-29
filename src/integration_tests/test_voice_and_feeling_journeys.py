"""Journeys through feeling, speaking out of character and speaking a tongue (#3657, tranche 23).

Ysmay declares a mood nobody sees and Wren reads it with an earned empathy or with aura
sight; Ysmay
steps out of character with ``ooc``; Ysmay speaks a tongue Hobb has and Bram has
not. Each journey types what a player types through the command handler (or sends
the web's own dispatch) and asserts what each of them was told and what the rows
hold.
"""

from __future__ import annotations

from decimal import Decimal
from typing import ClassVar
from uuid import uuid4

from django.test import tag
from evennia.objects.models import ObjectDB
from evennia.utils.ansi import strip_ansi
from evennia.utils.idmapper.models import flush_cache

from actions.constants import ActionCategory
from actions.definitions.communication import OOC_EMPTY
from evennia_extensions.factories import CharacterFactory
from evennia_extensions.models import PlayerData
from integration_tests.harness import JourneyCase
from world.character_sheets.factories import CharacterSheetFactory, MoodOptionFactory
from world.character_sheets.types import SheetVisibility
from world.checks.announce import roll_and_announce
from world.checks.factories import CheckTypeFactory
from world.checks.outcome_models import ConsequenceOutcome
from world.checks.perception_constants import PERCEPTION_CHECK_TYPE_NAME
from world.checks.serializers import ConsequenceOutcomeSerializer
from world.checks.test_helpers import force_check_outcome, force_every_check_outcome
from world.checks.text import recorded_roll_text, wheel_words
from world.conditions.constants import (
    SIGHT_CAPABILITY_NAMES,
    DurationType,
    SightCapability,
    StackBehavior,
)
from world.conditions.factories import (
    CapabilityTypeFactory,
    ConditionCapabilityEffectFactory,
    ConditionInstanceFactory,
    ConditionModifierEffectFactory,
    ConditionStageFactory,
    ConditionTemplateFactory,
    SoulfrayTemplateFactory,
    UnconsciousConditionFactory,
)
from world.conditions.models import CapabilityType, ConditionTemplate
from world.conditions.services import apply_condition, expire_scene_scoped_conditions
from world.covenants.perks.constants import Situation
from world.magic.factories import (
    AffinityFactory,
    CharacterAuraFactory,
    CharacterResonanceFactory,
    KindledStrengthTierFactory,
    KindlingConfigFactory,
    KindlingSituationFactory,
    ResonanceFactory,
    ensure_soulfray_config,
)
from world.magic.models import KindledStrengthTier
from world.magic.services.moods import mood_words
from world.mechanics.factories import PropertyFactory
from world.mechanics.models import ModifierTarget
from world.progression.factories import DevelopmentPointsFactory
from world.progression.models import TraitRatingUnlock
from world.progression.models.rewards import (
    DevelopmentPoints,
    DevelopmentTransaction,
)
from world.progression.services.dev_cost import cumulative_dp_for_level
from world.progression.types import DevelopmentSource
from world.roster.factories import RosterTenureFactory
from world.scenes.block_services import create_block
from world.scenes.constants import InteractionMode, ScenePrivacyMode
from world.scenes.factories import PersonaFactory, SceneFactory, SceneParticipationFactory
from world.scenes.interaction_services import invalidate_active_scene_cache
from world.scenes.models import Interaction, Mute, Persona
from world.scenes.mute_services import set_mute
from world.scenes.scene_admin_services import finish_scene_full
from world.scenes.services import active_persona_for_sheet, record_persona_discovery
from world.seeds.checks import seed_check_resolution_tables
from world.skills.factories import CharacterSpecializationValueFactory, SpecializationFactory
from world.species.factories import (
    LanguageFactory,
    make_language_with_target,
    make_understanding_condition,
)
from world.species.language_progression import get_language_training_config
from world.species.models import LanguageTrainingConfig
from world.traits.factories import CheckSystemSetupFactory, ensure_level_ladder
from world.traits.models import CharacterTraitValue, CheckOutcome, Trait, TraitCategory, TraitType
from world.traits.services import ensure_canonical_check_outcome
from world.vitals.seeds import ensure_knockout_pool, ensure_soulfray_death_failure_pool

NO_SUCH_MOOD = "'{}' not found."
UNKNOWN_TONGUE = "You don't know that tongue."
UNKNOWN_LANGUAGE = "You do not know that language."


class FeelingAndSensing(JourneyCase):
    """Ysmay declares a mood in silence; Wren, who has the empathy, reads it."""

    def setUp(self) -> None:
        super().setUp()
        self.lantern = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.lantern)
        self.wren = self.make_player("Wren", room=self.lantern)
        self.hobb = self.make_player("Hobb", room=self.lantern)
        # A feeling needs a scene (#5614): one runs in The Lantern.
        self.supper = SceneFactory(room=self.lantern, name="Supper at the Lantern")
        invalidate_active_scene_cache(self.lantern)
        self.angry = MoodOptionFactory(name="Angry", sort_order=1)
        self.weary = MoodOptionFactory(name="Weary", sort_order=2)
        MoodOptionFactory(name="Retired", is_active=False)

    def mood_of(self, character) -> list[str]:
        """Her mood: the word of every feeling she carries. Nothing stores it."""
        return mood_words(character.sheet_data)

    def give_empathy(self, character) -> None:
        CharacterSpecializationValueFactory(
            character=character.sheet_data,
            specialization=SpecializationFactory(name="Empathy"),
            value=10,
        )

    def test_a_feeling_is_declared_listed_and_cleared_in_silence(self) -> None:
        self.watch(self.hobb)
        Interaction.objects.all().delete()

        self.assertIn("You feel angry.", self.telnet(self.ysmay, "feel Angry"))
        self.assertEqual(self.mood_of(self.ysmay), ["Angry"])
        self.assertIn("You feel angry.", self.telnet(self.ysmay, "feel ANGRY"))
        self.assertEqual(self.mood_of(self.ysmay), ["Angry"])
        # A second feeling replaces nothing, and ``feel`` alone lists what she feels and
        # changes nothing (#5614, owner rulings 2026-12-21).
        self.assertIn("You feel weary.", self.telnet(self.ysmay, "feel Weary"))
        self.assertIn("You feel angry and weary.", self.telnet(self.ysmay, "feel"))
        self.assertEqual(self.mood_of(self.ysmay), ["Angry", "Weary"])
        # ``feel clear`` drops the feelings that have no depth.
        self.assertIn(
            "Feelings with no depth have been removed.", self.telnet(self.ysmay, "feel clear")
        )
        self.assertEqual(self.mood_of(self.ysmay), [])
        self.assertIn("You have not added any feeling.", self.telnet(self.ysmay, "feel"))

        # Nothing is said to the room and no scene row is written, in every outcome.
        self.assertEqual(self.said(self.hobb), "")
        self.assertFalse(Interaction.objects.exists())

    def test_a_feeling_needs_a_scene_and_ends_with_it(self) -> None:
        self.telnet(self.ysmay, "feel Angry")

        with self.captureOnCommitCallbacks(execute=True):
            finish_scene_full(self.supper)

        # The scene took the feeling with it, and with no scene running none can be declared.
        self.assertEqual(self.mood_of(self.ysmay), [])
        refused = self.telnet(self.ysmay, "feel Angry")
        self.assertIn("That cannot be done now. No scene is running here.", refused)
        self.assertEqual(self.mood_of(self.ysmay), [])
        # ``feel`` alone still answers.
        self.assertIn("You have not added any feeling.", self.telnet(self.ysmay, "feel"))

    def test_a_mood_that_is_not_there_is_named_back_with_the_words_that_are(self) -> None:
        # Feeling words come from the staff list only, so the refusal lists them (owner
        # rulings 2026-12-21, #5614). A retired word is neither accepted nor listed.
        self.assertIn(
            NO_SUCH_MOOD.format("nonexistentia") + " Choices: Angry and Weary.",
            self.telnet(self.ysmay, "feel nonexistentia"),
        )
        # A retired mood is no mood at all, and the declared one is kept.
        self.telnet(self.ysmay, "feel Angry")
        self.assertIn(
            NO_SUCH_MOOD.format("Retired") + " Choices: Angry and Weary.",
            self.telnet(self.ysmay, "feel Retired"),
        )
        self.assertEqual(self.mood_of(self.ysmay), ["Angry"])

    def test_the_web_declares_a_feeling_by_id_and_refuses_one_that_is_gone(self) -> None:
        result = self.web(self.ysmay, "set_mood", mood_id=self.angry.pk)
        self.assertTrue(result.detail.success)
        self.assertEqual(result.detail.message, "You feel angry.")
        self.assertEqual(self.mood_of(self.ysmay), ["Angry"])

        retired = MoodOptionFactory(name="Gone", is_active=False)
        for mood_id in (retired.pk, 999999):
            refused = self.web(self.ysmay, "set_mood", mood_id=mood_id)
            self.assertFalse(refused.detail.success)
            self.assertEqual(refused.detail.message, f"'{mood_id}' not found.")
        self.assertEqual(self.mood_of(self.ysmay), ["Angry"])

        listed = self.web(self.ysmay, "list_feelings")
        self.assertEqual(listed.detail.message, "You feel angry.")
        self.assertEqual(self.mood_of(self.ysmay), ["Angry"])
        cleared = self.web(self.ysmay, "clear_mood")
        self.assertEqual(cleared.detail.message, "Feelings with no depth have been removed.")
        self.assertEqual(self.mood_of(self.ysmay), [])

    def test_sensing_a_mood_needs_the_empathy_and_a_check_and_names_its_target(self) -> None:
        self.assertIn("sense[/discreet][/tell] <target>", self.telnet(self.wren, "sense"))
        self.assertIn("'Nobody' not found.", self.telnet(self.wren, "sense Nobody"))
        self.assertIn("You lack the empathy to read others.", self.telnet(self.wren, "sense Ysmay"))

        self.give_empathy(self.wren)
        # With no Perception check authored there is no roll to read a mood on (#5423).
        self.assertIn("You see nothing more.", self.telnet(self.wren, "sense Ysmay"))

        # Someone who is not here is not read.
        elsewhere = self.make_room("The Cellar")
        self.make_player("Bram", room=elsewhere)
        self.assertIn("'Bram' not found.", self.telnet(self.wren, "sense Bram"))

    def test_a_sense_reads_the_mood_on_a_success_and_misses_on_a_failure(self) -> None:
        """A mood is a purpose of study (#5423): it reads the scene's one roll against the
        face, raised by Empathy, and is benign, so the target is never told."""
        seed_check_resolution_tables()
        CheckTypeFactory(name=PERCEPTION_CHECK_TYPE_NAME)
        self.give_empathy(self.wren)
        self.watch(self.ysmay)

        # No declared mood: nothing special reads.
        with force_check_outcome(CheckOutcome.objects.get(name="Success")):
            told = self.telnet(self.wren, "sense Ysmay")
        self.assertIn("You sense nothing special.", told)

        # The roll is kept for the scene: a mood declared since reads on it, no new roll.
        self.telnet(self.ysmay, "feel Angry")
        with force_check_outcome(CheckOutcome.objects.get(name="Failure")):
            told = self.telnet(self.wren, "study Ysmay for mood")
        self.assertIn("You sense that Ysmay feels angry.", told)

        # Her mood is every feeling she carries: a second one is read beside the first.
        self.telnet(self.ysmay, "feel Weary")
        with force_check_outcome(CheckOutcome.objects.get(name="Failure")):
            told = self.telnet(self.wren, "study Ysmay for mood")
        self.assertIn("You sense that Ysmay feels angry and weary.", told)

        # Hobb's Empathy is slight, and his roll fails.
        CharacterSpecializationValueFactory(
            character=self.hobb.sheet_data,
            specialization=SpecializationFactory(name="Empathy"),
            value=1,
        )
        with force_check_outcome(CheckOutcome.objects.get(name="Failure")):
            told = self.telnet(self.hobb, "sense Ysmay")
        self.assertIn("You see nothing more.", told)
        self.assertNotIn("angry", told)

        # Ysmay was never told she was read, in any outcome.
        self.assertNotTold(self.ysmay, "Wren")
        self.assertNotTold(self.ysmay, "Hobb")

    def test_the_web_senses_a_persona_by_id(self) -> None:
        seed_check_resolution_tables()
        CheckTypeFactory(name=PERCEPTION_CHECK_TYPE_NAME)
        self.give_empathy(self.wren)
        self.telnet(self.ysmay, "feel Angry")
        persona = self.ysmay.sheet_data.primary_persona

        with force_check_outcome(CheckOutcome.objects.get(name="Success")):
            result = self.web(self.wren, "study", target_persona_id=persona.pk, purpose="mood")
        self.assertTrue(result.detail.success)
        self.assertEqual(result.detail.message, "You sense that Ysmay feels angry.")

        self.assertEqual(
            self.web(
                self.hobb, "study", target_persona_id=persona.pk, purpose="mood"
            ).detail.message,
            "You lack the empathy to read others.",
        )


class SensingHowDeeplySheFeels(JourneyCase):
    """What another character reads of a feeling and its depth (#5617), and of the aura under it
    (#5642).

    Ysmay is seething to a depth of 2 out of 3, with a reason, and weary, with none. Her aura
    holds Devotion, Fury and Malice, and seething kindles her Fury. Wren can put aura sight up
    and Hobb has Empathy. All three stand in The Lantern while a scene runs. Built once; each
    test changes one piece, and the class holds only primary keys.
    """

    WHY = "He struck her in front of the whole room."
    SPLIT = "Primal (most), Abyssal (a fifth)."
    FELT = "You sense that Ysmay feels seething and weary."
    DEPTH = "Seething: depth 2/3."
    #: Primal is 75% of her aura, earned 60 to 15; Abyssal is the other 25%.
    CALM: ClassVar[list[dict]] = [
        {"name": "Devotion", "affinity_name": "Primal", "color_hex": "#AA3366", "percent": 60.0},
        {"name": "Malice", "affinity_name": "Abyssal", "color_hex": "#331144", "percent": 25.0},
        {"name": "Fury", "affinity_name": "Primal", "color_hex": "#CC2200", "percent": 15.0},
    ]

    ysmay_pk: int
    wren_pk: int
    hobb_pk: int
    sight_pk: int

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        CheckSystemSetupFactory.create()
        ensure_level_ladder()
        for name in SIGHT_CAPABILITY_NAMES:
            CapabilityTypeFactory(name=name, innate_level_tenths=0)
        CheckTypeFactory(name=PERCEPTION_CHECK_TYPE_NAME)
        KindlingConfigFactory(mood_fatigue_cost=1)
        seething = ConditionTemplateFactory(
            name="<seething>",
            default_duration_type=DurationType.SCENE,
            max_stacks=3,
            stack_behavior=StackBehavior.INTENSITY,
            is_visible_to_others=False,
        )
        MoodOptionFactory(
            name="Seething",
            sort_order=1,
            condition=seething,
            fatigue_category=ActionCategory.MENTAL,
        )
        MoodOptionFactory(name="Weary", sort_order=2)
        sight = ConditionTemplateFactory(
            name="<aura sight>", default_duration_type=DurationType.SCENE, sight_reads_aura=True
        )

        room = cls.make_room("The Lantern")
        SceneFactory(room=room, name="Supper at the Lantern")
        ysmay = cls.make_player("Ysmay", room=room)
        wren = cls.make_player("Wren", room=room)
        hobb = cls.make_player("Hobb", room=room)
        CharacterAuraFactory(
            character=ysmay.sheet_data,
            celestial=Decimal(0),
            primal=Decimal("75.00"),
            abyssal=Decimal("25.00"),
        )
        cls.fill_her_aura(ysmay, seething)
        CharacterSpecializationValueFactory(
            character=hobb.sheet_data,
            specialization=SpecializationFactory(name="Empathy"),
            value=10,
        )
        cls.ysmay_pk, cls.wren_pk, cls.hobb_pk = ysmay.pk, wren.pk, hobb.pk
        cls.sight_pk = sight.pk
        flush_cache()

    @classmethod
    def fill_her_aura(cls, ysmay: ObjectDB, seething: ConditionTemplate) -> None:
        """Her three resonances, and staff's rows that let seething kindle her Fury."""
        anger = PropertyFactory(name="<anger>")
        seething.properties.add(anger)
        KindledStrengthTier.objects.all().delete()
        for rank, name in ((1, "faint"), (2, "strong"), (3, "blazing")):
            KindledStrengthTierFactory(rank=rank, name=name, min_severity=rank)
        for row, earned in zip(cls.CALM, (60, 25, 15), strict=True):
            resonance = ResonanceFactory(
                name=row["name"],
                affinity=AffinityFactory(name=row["affinity_name"]),
                color_hex=row["color_hex"],
                feeling=anger if row["name"] == "Fury" else None,
            )
            CharacterResonanceFactory(
                character_sheet=ysmay.sheet_data, resonance=resonance, lifetime_earned=earned
            )
            if row["name"] == "Fury":
                KindlingSituationFactory(
                    resonance=resonance, situation=Situation.OWN_FEELING, strength=None
                )

    def setUp(self) -> None:
        super().setUp()
        invalidate_active_scene_cache(self.ysmay.location)
        self.success = CheckOutcome.objects.get(name="Success")

    def colors(self, *, fury: tuple[int, str] = (0, "")) -> list[dict]:
        """Her aura as the web draws it, with Fury at this kindled strength."""
        plain = {"strength": 0, "strength_name": ""}
        glowing = {"strength": fury[0], "strength_name": fury[1]}
        return [{**row, **(glowing if row["name"] == "Fury" else plain)} for row in self.CALM]

    def fray(self, stage: int) -> None:
        """Put Ysmay at this stage of a five-stage Soulfray."""
        template = SoulfrayTemplateFactory()
        ensure_soulfray_config()
        stages = [
            ConditionStageFactory(condition=template, stage_order=order, name=name)
            for order, name in enumerate(
                ("Fraying", "Tearing", "Ripping", "Sundering", "Unravelling"), start=1
            )
        ]
        ConditionInstanceFactory(
            target=self.ysmay, condition=template, current_stage=stages[stage - 1]
        )

    @property
    def ysmay(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.ysmay_pk)

    @property
    def wren(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.wren_pk)

    @property
    def hobb(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.hobb_pk)

    def feels(self) -> None:
        self.telnet(self.ysmay, f"feel Seething depth 2 because {self.WHY}")
        self.telnet(self.ysmay, "feel Weary")

    def sight_up(self, character: ObjectDB) -> None:
        apply_condition(character, ConditionTemplate.objects.get(pk=self.sight_pk))

    def told(self, character: ObjectDB, line: str) -> str:
        with force_every_check_outcome(self.success):
            return strip_ansi(self.telnet(character, line))

    def aura_read_by(self, viewer: ObjectDB, outcome: str = "Success") -> dict | None:
        """The aura in a web look at the face Ysmay wears, with any roll the look makes forced
        to ``outcome``. Her reason is never anywhere in the answer."""
        persona = active_persona_for_sheet(self.ysmay.sheet_data)
        with force_every_check_outcome(CheckOutcome.objects.get(name=outcome)):
            seen = self.web(viewer, "look", target_persona_id=persona.pk).detail
        self.assertTrue(seen.success, seen.message)
        self.assertNotIn(self.WHY, str(seen))
        return seen.data["character_look"]["aura"]

    def test_a_look_with_aura_sight_reads_what_she_feels_and_how_deeply(self) -> None:
        self.feels()
        self.assertIsNone(self.aura_read_by(self.wren))

        self.sight_up(self.wren)
        aura = self.aura_read_by(self.wren)
        self.assertEqual(aura["words"], self.SPLIT)
        self.assertEqual(aura["feelings"], [self.FELT, self.DEPTH])
        self.assertEqual(aura["picture"]["colors"], self.colors(fury=(2, "strong")))
        self.assertEqual(aura["picture"]["strengths"], 3)

        told = self.told(self.wren, "look Ysmay")
        lines = [
            "Aura",
            self.SPLIT,
            "Devotion (Primal)",
            "Malice (Abyssal)",
            "Fury (Primal) - Strong",
            self.FELT,
            self.DEPTH,
        ]
        self.assertIn("\n".join(lines), told)
        self.assertNotIn(self.WHY, told)

        # What she feels since reads on the same roll: a new one would fail and read nothing.
        self.telnet(self.ysmay, f"feel Seething because {self.WHY}")
        deeper = self.aura_read_by(self.wren, outcome="Failure")
        self.assertIn("Seething: depth 3/3.", deeper["feelings"])
        self.assertEqual(deeper["picture"]["colors"], self.colors(fury=(3, "blazing")))

    def test_soulfray_shows_in_her_aura_by_its_stage(self) -> None:
        self.sight_up(self.wren)
        calm = self.aura_read_by(self.wren)["picture"]
        self.assertEqual(calm["colors"], self.colors())
        self.assertEqual((calm["soulfray_stage"], calm["soulfray_name"]), (0, ""))
        self.assertNotIn("Soulfray", self.told(self.wren, "look Ysmay"))

        self.fray(4)
        torn = self.aura_read_by(self.wren)["picture"]
        self.assertEqual(
            (torn["soulfray_stage"], torn["soulfray_stages"], torn["soulfray_name"]),
            (4, 5, "Sundering"),
        )
        self.assertIn("Soulfray: Sundering 4/5.", self.told(self.wren, "look Ysmay"))

    def test_a_mask_hides_none_of_her_aura(self) -> None:
        self.feels()
        self.sight_up(self.wren)
        self.telnet(self.ysmay, "persona mask Grey Fox")
        aura = self.aura_read_by(self.wren)
        self.assertEqual(aura["picture"]["colors"], self.colors(fury=(2, "strong")))
        self.assertNotIn("Ysmay", str(aura))
        self.assertIn("Fury (Primal) - Strong", self.told(self.wren, "look Grey Fox"))

    def test_a_failed_roll_reads_neither_her_aura_nor_what_she_feels(self) -> None:
        self.feels()
        self.fray(2)
        self.sight_up(self.wren)
        self.assertIsNone(self.aura_read_by(self.wren, outcome="Failure"))
        # The scene's one roll stands, so looking again reads no more.
        self.assertIsNone(self.aura_read_by(self.wren))
        told = self.told(self.wren, "look Ysmay")
        for hidden in ("Aura", "Fury", "Soulfray", "Tearing"):
            self.assertNotIn(hidden, told)

    def test_a_veil_hides_what_she_feels_with_the_rest_of_her_aura(self) -> None:
        self.feels()
        self.sight_up(self.wren)
        self.assertIn(self.DEPTH, self.aura_read_by(self.wren)["feelings"])

        veil = ConditionTemplateFactory(name="<veil>", is_visible_to_others=False)
        ConditionCapabilityEffectFactory(
            condition=veil,
            capability=CapabilityType.objects.get(name=SightCapability.AURA_VEIL),
            level_tenths=50,
        )
        apply_condition(self.ysmay, veil)
        self.assertIsNone(self.aura_read_by(self.wren))
        told = self.told(self.wren, "look Ysmay")
        self.assertIn("Ysmay", told)
        for hidden in ("seething", "fury", "devotion"):
            self.assertNotIn(hidden, told.lower())

    def test_her_own_look_leaves_out_what_feel_already_lists(self) -> None:
        self.feels()
        self.sight_up(self.ysmay)
        aura = self.aura_read_by(self.ysmay)
        self.assertEqual((aura["words"], aura["feelings"]), (self.SPLIT, []))
        self.assertEqual(aura["picture"]["colors"], self.colors(fury=(2, "strong")))
        self.assertIn(f"{self.DEPTH} {self.WHY}", self.told(self.ysmay, "feel"))

    def test_only_her_own_player_sees_the_glow_and_the_damage_on_her_sheet(self) -> None:
        self.feels()
        self.fray(3)
        sheet = self.ysmay.sheet_data
        sheet.magic_visibility = SheetVisibility.PUBLIC
        sheet.save(update_fields=["magic_visibility"])
        staff = self.account_of(self.make_player("Warden", room=self.ysmay.location))
        staff.is_staff = True
        staff.save(update_fields=["is_staff"])
        hers, wrens = self.account_of(self.ysmay), self.account_of(self.wren)

        # The sheet is calm for everyone who opens it, her own player included.
        for account in (hers, wrens, staff):
            page = self.api(account).get(f"/api/character-sheets/{sheet.pk}/")
            picture = page.json()["magic"]["aura"]["picture"]
            self.assertEqual(picture["colors"], self.colors())
            self.assertEqual((picture["soulfray_stage"], picture["soulfray_name"]), (0, ""))
            self.assertNotIn("Ripping", str(picture))

        # The live picture is her player's alone.
        url = f"/api/magic/character-auras/?character={sheet.pk}"
        [mine] = self.api(hers).get(url).json()
        self.assertEqual(mine["picture"]["colors"], self.colors(fury=(2, "strong")))
        self.assertEqual(mine["picture"]["soulfray_name"], "Ripping")
        self.assertEqual(self.api(wrens).get(url).json(), [])
        [seen_by_staff] = self.api(staff).get(url).json()
        self.assertIsNone(seen_by_staff["picture"])

    def test_empathy_reads_the_depth_and_never_the_reason(self) -> None:
        self.feels()
        self.watch(self.ysmay)
        whole = f"{self.FELT}\n{self.DEPTH}"
        told = self.told(self.hobb, "sense Ysmay")
        self.assertIn(whole, told)
        self.assertNotIn(self.WHY, told)
        persona = self.ysmay.sheet_data.primary_persona
        studied = self.web(self.hobb, "study", target_persona_id=persona.pk, purpose="mood")
        self.assertEqual(studied.detail.message, whole)
        self.assertNotTold(self.ysmay, "Hobb")


class SpeakingOutOfCharacter(JourneyCase):
    """Ysmay says a thing as herself, not as her character, and the room hears it so."""

    LINE = "I think we need a GM to rule on this."

    def setUp(self) -> None:
        super().setUp()
        self.lantern = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.lantern)
        self.hobb = self.make_player("Hobb", room=self.lantern)
        self.watch(self.hobb)

    def hobbs_player(self) -> PlayerData:
        return PlayerData.objects.get_or_create(account=self.hobb.account)[0]

    def test_the_room_hears_an_ooc_line_and_the_speaker_sees_her_own(self) -> None:
        told = self.telnet(self.ysmay, f"ooc   {self.LINE}  ")
        self.assertIn(f"<OOC> You say: {self.LINE}", told)
        self.assertTold(self.hobb, f"<OOC> Ysmay says: {self.LINE}")
        # Braces are just text.
        self.telnet(self.ysmay, "ooc {name} owes me {5} coins")
        self.assertTold(self.hobb, "<OOC> Ysmay says: {name} owes me {5} coins")

    def test_nothing_to_say_is_refused_and_nobody_hears_it(self) -> None:
        told = self.telnet(self.ysmay, "ooc")
        self.assertIn(OOC_EMPTY, told)
        self.assertEqual(self.said(self.hobb), "")

    def test_an_ooc_mute_silences_the_line_and_an_ic_mute_does_not(self) -> None:
        persona = self.ysmay.sheet_data.primary_persona
        set_mute(owner=self.hobbs_player(), muted_persona=persona, ic=True, ooc=False)
        self.telnet(self.ysmay, "ooc first")
        self.assertTold(self.hobb, "<OOC> Ysmay says: first")

        set_mute(owner=self.hobbs_player(), muted_persona=persona, ic=False, ooc=True)
        told = self.telnet(self.ysmay, "ooc second")
        self.assertIn("<OOC> You say: second", told)
        self.assertNotTold(self.hobb, "second")

    def test_a_mute_hides_the_face_it_names_and_no_other(self) -> None:
        persona = self.ysmay.sheet_data.primary_persona
        set_mute(
            owner=self.hobbs_player(),
            muted_persona=persona,
            ic=False,
            ooc=True,
        )
        self.telnet(self.ysmay, "ooc hidden")
        self.assertNotTold(self.hobb, "hidden")

        # Ysmay's player now wears a different face than the one muted: hiding this line
        # from Hobb alone would tell him who is under it (ADR-6074), so it reaches him.
        Mute.objects.all().delete()
        Mute.objects.create(
            owner=self.hobbs_player(),
            muted_persona=PersonaFactory(character_sheet=self.ysmay.sheet_data),
            mute_ic=False,
            mute_ooc=True,
        )
        self.telnet(self.ysmay, "ooc revealed")
        self.assertTold(self.hobb, "<OOC> Ysmay says: revealed")

    def test_an_unconscious_listener_does_not_hear_the_waking_room(self) -> None:
        ConditionInstanceFactory(target=self.hobb, condition=UnconsciousConditionFactory())
        self.telnet(self.ysmay, "ooc anyone there")
        self.assertNotTold(self.hobb, "anyone there")


class SpeakingWithoutAStanding(JourneyCase):
    """A character the roster never saw, or one with no sheet, still speaks."""

    def setUp(self) -> None:
        super().setUp()
        self.lantern = self.make_room("The Lantern")
        self.hobb = self.make_player("Hobb", room=self.lantern)
        self.watch(self.hobb)

    def test_a_sheet_with_no_roster_entry_speaks_ooc_and_in_character(self) -> None:
        shade = CharacterFactory(db_key="Shade", location=self.lantern)
        CharacterSheetFactory(character=shade)
        self.telnet(shade, "ooc is anyone there")
        self.assertTold(self.hobb, "<OOC> Shade says: is anyone there")
        self.telnet(shade, "say good evening")
        self.assertTold(self.hobb, 'Shade says "good evening"')
        self.telnet(shade, "whisper Hobb=psst")
        self.assertTold(self.hobb, "psst")

        # Hobb can mute a face the roster never seated; the line then stays unheard.
        hobbs_player = PlayerData.objects.get_or_create(account=self.hobb.account)[0]
        set_mute(
            owner=hobbs_player, muted_persona=shade.sheet_data.primary_persona, ic=False, ooc=True
        )
        self.telnet(shade, "ooc muted now")
        self.assertNotTold(self.hobb, "muted now")

    def test_a_character_with_no_sheet_says_a_plain_line(self) -> None:
        shade = CharacterFactory(db_key="Shade", location=self.lantern)
        self.telnet(shade, "say good evening")
        self.assertTold(self.hobb, 'Shade says "good evening"')

    def test_a_blank_ooc_sent_from_the_web_is_refused_in_the_same_words(self) -> None:
        refused = self.web(self.hobb, "ooc", text="   ")
        self.assertFalse(refused.detail.success)
        self.assertEqual(refused.detail.message, OOC_EMPTY)


class SpeakingATongue(JourneyCase):
    """Ysmay and Hobb share Khatic; Bram, who has none, hears the shape of it only."""

    TEXT = "the caravan leaves at dawn through the salt gate"

    def setUp(self) -> None:
        super().setUp()
        ModifierTarget.clear_trait_cache()
        CharacterTraitValue.flush_instance_cache()
        DevelopmentPoints.flush_instance_cache()
        LanguageTrainingConfig.objects.flush_singleton_cache()
        self.trait = Trait.objects.create(
            name="Khatic", trait_type=TraitType.LANGUAGE, category=TraitCategory.GENERAL
        )
        self.khatic = LanguageFactory(name="Khatic", trait=self.trait)
        self.lantern = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.lantern)
        self.hobb = self.make_player("Hobb", room=self.lantern)
        self.bram = self.make_player("Bram", room=self.lantern)
        self.know(self.ysmay, 100)
        self.know(self.hobb, 100)
        self.watch(self.hobb, self.bram)

    def know(self, character, fluency: int, trait: Trait | None = None) -> None:
        CharacterTraitValue.objects.update_or_create(
            character=character.sheet_data,
            trait=trait or self.trait,
            defaults={"value": fluency},
        )

    def spoken(self) -> Interaction:
        return Interaction.objects.get(content=self.TEXT)

    def test_a_tagged_say_is_heard_in_full_by_the_fluent_and_garbled_by_the_rest(self) -> None:
        told = self.telnet(self.ysmay, f"say (Khatic) {self.TEXT}")
        self.assertIn(f'You say in Khatic, "{self.TEXT}"', told)
        self.assertTold(self.hobb, f'Ysmay says in Khatic, "{self.TEXT}"')
        heard = self.said(self.bram)
        self.assertIn("Ysmay says in Khatic,", heard)
        self.assertNotIn(self.TEXT, heard)
        self.assertIn("...", heard)
        self.assertEqual(self.spoken().language_id, self.khatic.pk)

    def test_a_blocked_listener_hears_no_tagged_say_or_mutter(self) -> None:
        create_block(
            blocker_account=self.account_of(self.hobb),
            blocker_persona=self.hobb.sheet_data.primary_persona,
            blocked_persona=self.ysmay.sheet_data.primary_persona,
            reason="Threats.",
            account_level=True,
        )
        self.telnet(self.ysmay, f"say (Khatic) {self.TEXT}")
        self.assertTold(self.bram, "Ysmay says in Khatic,")
        self.telnet(self.ysmay, "mutter Hobb=the plan is set")
        self.telnet(self.ysmay, "mutter Bram=the plan is set")
        self.assertNotTold(self.hobb, "Ysmay")

    def test_a_tongue_the_speaker_lacks_or_that_is_not_one_is_refused(self) -> None:
        told = self.telnet(self.ysmay, "say (Nonexistentia) hello there")
        self.assertIn("'Nonexistentia' not found.", told)
        # Only an input that lists its choices names them; a tongue does not (#5614).
        self.assertNotIn("Choices:", told)
        told = self.telnet(self.bram, f"say (Khatic) {self.TEXT}")
        self.assertIn(UNKNOWN_TONGUE, told)
        self.assertFalse(Interaction.objects.filter(content=self.TEXT).exists())
        self.assertNotTold(self.hobb, self.TEXT)

    def test_speak_sets_a_default_tongue_a_tag_beats_it_and_a_bare_speak_resets_it(self) -> None:
        other_trait = Trait.objects.create(
            name="Lowspeech", trait_type=TraitType.LANGUAGE, category=TraitCategory.GENERAL
        )
        other = LanguageFactory(name="Lowspeech", trait=other_trait)
        self.know(self.ysmay, 100, other_trait)

        self.assertIn("You will now speak Khatic.", self.telnet(self.ysmay, "speak khatic"))
        self.ysmay.sheet_data.refresh_from_db()
        self.assertEqual(self.ysmay.sheet_data.current_language_id, self.khatic.pk)
        self.telnet(self.ysmay, f"say {self.TEXT}")
        self.assertEqual(self.spoken().language_id, self.khatic.pk)

        Interaction.objects.filter(content=self.TEXT).delete()
        self.telnet(self.ysmay, f"say (Lowspeech) {self.TEXT}")
        self.assertEqual(self.spoken().language_id, other.pk)

        self.assertIn("You will now speak the universal tongue.", self.telnet(self.ysmay, "speak"))
        self.ysmay.sheet_data.refresh_from_db()
        self.assertIsNone(self.ysmay.sheet_data.current_language_id)

        self.assertIn("'Nope' not found.", self.telnet(self.ysmay, "speak Nope"))
        self.assertIn(UNKNOWN_LANGUAGE, self.telnet(self.bram, "speak Khatic"))
        self.bram.sheet_data.refresh_from_db()
        self.assertIsNone(self.bram.sheet_data.current_language_id)

    def test_the_web_sets_the_tongue_by_id(self) -> None:
        result = self.web(self.ysmay, "set_language", language_id=self.khatic.pk)
        self.assertEqual(result.detail.message, "You will now speak Khatic.")
        for who, language_id, line in (
            (self.bram, self.khatic.pk, UNKNOWN_LANGUAGE),
            (self.ysmay, 999999, "'999999' not found."),
        ):
            refused = self.web(who, "set_language", language_id=language_id)
            self.assertFalse(refused.detail.success)
            self.assertEqual(refused.detail.message, line)

    def test_a_universal_tongue_is_the_untagged_say(self) -> None:
        universal_trait = Trait.objects.create(
            name="Common", trait_type=TraitType.LANGUAGE, category=TraitCategory.GENERAL
        )
        LanguageFactory(name="Common", trait=universal_trait, is_universal=True)
        # No fluency needed, and the row says nothing of a tongue.
        self.telnet(self.bram, f"say (Common) {self.TEXT}")
        self.assertIsNone(self.spoken().language_id)
        self.assertTold(self.hobb, f'Bram says "{self.TEXT}"')

    def test_a_whisper_and_a_mutter_keep_the_tongue_on_the_full_text_only(self) -> None:
        self.telnet(self.ysmay, "speak Khatic")
        self.telnet(self.ysmay, "whisper Hobb=secret")
        self.assertTold(self.hobb, "secret")
        self.assertEqual(Interaction.objects.get(content="secret").language_id, self.khatic.pk)

        self.telnet(self.ysmay, "mutter Hobb=the plan is set")
        full, fragment = Interaction.objects.filter(mode=InteractionMode.MUTTER).order_by("pk")
        self.assertEqual(full.content, "the plan is set")
        self.assertEqual(full.language_id, self.khatic.pk)
        self.assertIsNone(fragment.language_id)

        # A speaker without the tongue cannot whisper or mutter in it.
        self.bram.sheet_data.current_language = self.khatic
        self.bram.sheet_data.save(update_fields=["current_language"])
        self.assertIn(UNKNOWN_TONGUE, self.telnet(self.bram, "whisper Hobb=hush"))
        self.assertIn(UNKNOWN_TONGUE, self.telnet(self.bram, "mutter Hobb=the plan is set"))

    def test_poses_and_emits_are_never_in_a_tongue(self) -> None:
        self.telnet(self.ysmay, "speak Khatic")
        self.telnet(self.ysmay, "pose sets both hands flat on the table.")
        self.telnet(self.ysmay, "emit A bell tolls somewhere below.")
        for content in ("sets both hands flat on the table.", "A bell tolls somewhere below."):
            self.assertIsNone(Interaction.objects.get(content__contains=content).language_id)
        self.assertTold(self.bram, "A bell tolls somewhere below.")

    def test_an_unconscious_listener_does_not_overhear_a_tongue(self) -> None:
        ConditionInstanceFactory(target=self.hobb, condition=UnconsciousConditionFactory())
        self.telnet(self.ysmay, f"say (Khatic) {self.TEXT}")
        self.assertNotTold(self.hobb, "Khatic")
        self.assertTold(self.bram, "Ysmay says in Khatic,")

    def test_the_viewer_sees_the_same_row_the_telnet_line_describes(self) -> None:
        self.telnet(self.ysmay, f"say (Khatic) {self.TEXT}")
        self.assertShownRow(self.hobb, self.TEXT)

    @tag("regression")
    def test_a_listener_who_wrote_nothing_reads_the_line_again_as_it_was_heard(self) -> None:
        """Regression for #5992. Hobb is fluent and only listened, so the page read "..." where
        the live line had been clear. Bram has no Khatic and reads no more than before."""
        for in_a_scene in (False, True):
            with self.subTest(in_a_scene=in_a_scene):
                scene_id = SceneFactory(room=self.lantern).pk if in_a_scene else None
                invalidate_active_scene_cache(self.lantern)
                Interaction.objects.all().delete()
                self.telnet(self.ysmay, f"say (Khatic) {self.TEXT}")
                self.assertEqual(self.spoken().scene_id, scene_id)

                self.assertEqual(self.reread(self.hobb), self.TEXT)
                self.assertEqual(self.reread(self.bram), "...")

    def test_a_silent_listener_with_a_second_character_reads_as_the_one_played(self) -> None:
        """The account plays fluent Hobb and Runa, who has no Khatic. Hobb's knowledge never
        gives Runa the words."""
        second = self.make_player("Runa", room=self.make_room("The Mill"))
        RosterTenureFactory(
            player_data=PlayerData.objects.get(account=self.account_of(self.hobb)),
            roster_entry=second.sheet_data.roster_entry,
            player_number=2,
        )
        self.telnet(self.ysmay, f"say (Khatic) {self.TEXT}")

        self.assertEqual(self.reread(self.hobb), self.TEXT)
        self.assertEqual(self.reread(self.hobb, playing=second), "...")

    def test_someone_who_was_not_there_reads_a_public_line_in_a_tongue_she_knows(self) -> None:
        """Anyone may open the line, and the language hides it only from those without it."""
        mill = self.make_room("The Mill")
        for in_a_scene, name in ((False, "Sella"), (True, "Tamsin")):
            with self.subTest(in_a_scene=in_a_scene):
                away = self.make_player(name, room=mill)
                if in_a_scene:
                    SceneFactory(room=self.lantern)
                invalidate_active_scene_cache(self.lantern)
                Interaction.objects.all().delete()
                self.telnet(self.ysmay, f"say (Khatic) {self.TEXT}")

                self.assertEqual(self.reread(away), "...")
                self.know(away, 100)
                self.assertEqual(self.reread(away), self.TEXT)

    def test_a_private_line_is_not_translated_by_a_character_who_was_not_there(self) -> None:
        """Bram, who has no Khatic, listened in a private scene. His player also plays fluent
        Sella, who was elsewhere."""
        away = self.make_player("Sella", room=self.make_room("The Mill"))
        self.know(away, 100)
        RosterTenureFactory(
            player_data=PlayerData.objects.get(account=self.account_of(self.bram)),
            roster_entry=away.sheet_data.roster_entry,
            player_number=2,
        )
        self.lantern.room_profile.is_public = False
        self.lantern.room_profile.save()
        scene = SceneFactory(room=self.lantern, privacy_mode=ScenePrivacyMode.PRIVATE)
        SceneParticipationFactory(scene=scene, account=self.account_of(self.bram))
        invalidate_active_scene_cache(self.lantern)
        self.telnet(self.ysmay, f"say (Khatic) {self.TEXT}")
        self.assertEqual(self.spoken().scene_id, scene.pk)

        self.assertEqual(self.reread(self.bram), "...")
        self.assertEqual(self.reread(self.bram, playing=away), "...")

    def test_a_whisper_is_not_translated_for_the_one_who_runs_the_scene(self) -> None:
        """Hobb is fluent and may open the row, but the whisper was not told to him."""
        scene = SceneFactory(room=self.lantern)
        SceneParticipationFactory(scene=scene, account=self.account_of(self.hobb), is_gm=True)
        invalidate_active_scene_cache(self.lantern)
        self.telnet(self.ysmay, "speak Khatic")
        self.telnet(self.ysmay, f"whisper Bram={self.TEXT}")
        self.assertEqual(self.spoken().scene_id, scene.pk)

        self.assertEqual(self.reread(self.hobb), "...")
        self.assertEqual(self.reread(self.bram), self.TEXT)

    def reread(self, character, *, playing=None) -> str:
        """What the page of ``character``'s account shows for the line when it loads it again."""
        page = self.api(self.account_of(character)).get(
            f"/api/interactions/{self.spoken().pk}/",
            headers={"X-Character-ID": str((playing or character).pk)},
        )
        self.assertEqual(page.status_code, 200, page.content)
        return page.json()["content"]


class UnderstandingATongue(JourneyCase):
    """A condition Wren carries lifts her comprehension of a tongue she has none of."""

    TEXT = "the north gate opens at the second bell so bring the lamp oil"

    def setUp(self) -> None:
        super().setUp()
        ModifierTarget.clear_trait_cache()
        CharacterTraitValue.flush_instance_cache()
        self.language, self.target = make_language_with_target("LiveCompTongue")
        self.condition = make_understanding_condition("Placeholder Live Understanding", self.target)
        self.lantern = self.make_room("The Lantern")
        self.envoy = self.make_player("Envoy", room=self.lantern)
        CharacterTraitValue.objects.create(
            character=self.envoy.sheet_data, trait=self.language.trait, value=100
        )
        self.wren = self.make_player("Wren", room=self.lantern)
        self.watch(self.wren)

    def heard(self) -> str:
        start = len(self.mailbox(self.wren).lines)
        self.telnet(self.envoy, f"say (LiveCompTongue) {self.TEXT}")
        return "\n".join(self.mailbox(self.wren).lines[start:])

    def test_without_the_condition_wren_hears_only_the_shape(self) -> None:
        self.assertIn(f'Envoy says in {self.language.name}, "..."', self.heard())

    def test_a_strong_condition_reads_clear_and_a_weak_one_partly(self) -> None:
        instance = ConditionInstanceFactory(target=self.wren, condition=self.condition, severity=4)
        self.assertIn(f'Envoy says in {self.language.name}, "{self.TEXT}"', self.heard())

        instance.severity = 2
        instance.save(update_fields=["severity"])
        heard = self.heard()
        prefix = f'Envoy says in {self.language.name}, "'
        self.assertIn(prefix, heard)
        words = set(heard.split(prefix, 1)[1].split('"', 1)[0].split())
        self.assertTrue(words & set(self.TEXT.split()))
        self.assertIn("...", words)

    def test_understanding_does_not_let_wren_speak_it(self) -> None:
        ConditionInstanceFactory(target=self.wren, condition=self.condition, severity=4)
        self.assertIn(UNKNOWN_TONGUE, self.telnet(self.wren, "say (LiveCompTongue) hello"))

    def test_a_condition_on_the_speaker_does_not_lift_the_speakers_band(self) -> None:
        trained = CharacterTraitValue.objects.get(
            character=self.envoy.sheet_data, trait=self.language.trait
        )
        trained.value = 20
        trained.save(update_fields=["value"])
        ConditionInstanceFactory(target=self.envoy, condition=self.condition, severity=4)
        CharacterTraitValue.objects.create(
            character=self.wren.sheet_data, trait=self.language.trait, value=100
        )
        heard = self.heard()
        self.assertIn("...", heard)
        self.assertNotIn(self.TEXT, heard)

    def test_a_scene_sweep_ends_the_effect(self) -> None:
        scene_condition = ConditionTemplateFactory(
            name="Placeholder Scene Understanding", default_duration_type=DurationType.SCENE
        )
        ConditionModifierEffectFactory(
            condition=scene_condition, modifier_target=self.target, value=80
        )
        ConditionInstanceFactory(target=self.wren, condition=scene_condition)
        self.assertIn(self.TEXT, self.heard())
        expire_scene_scoped_conditions([self.wren])
        self.assertNotIn(self.TEXT, self.heard())


class StudyingATongue(JourneyCase):
    """Ysmay studies Khatic once a week, alone or beside Hobb who is fluent."""

    def setUp(self) -> None:
        super().setUp()
        DevelopmentPoints.flush_instance_cache()
        CharacterTraitValue.flush_instance_cache()
        LanguageTrainingConfig.objects.flush_singleton_cache()
        self.trait = Trait.objects.create(
            name="Khatic", trait_type=TraitType.LANGUAGE, category=TraitCategory.GENERAL
        )
        self.khatic = LanguageFactory(name="Khatic", trait=self.trait)
        self.lantern = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.lantern)
        self.hobb = self.make_player("Hobb", room=self.lantern)
        CharacterTraitValue.objects.create(
            character=self.hobb.sheet_data, trait=self.trait, value=100
        )

    def earned(self) -> int:
        return DevelopmentPoints.objects.get(
            character_sheet=self.ysmay.sheet_data, trait=self.trait
        ).total_earned

    def test_self_study_earns_the_practice_rate_once_a_week(self) -> None:
        config = get_language_training_config()
        told = self.telnet(self.ysmay, "train language Khatic")
        self.assertIn("through self-study", told)
        self.assertEqual(self.earned(), config.self_study_dp_per_session)
        txn = DevelopmentTransaction.objects.get(
            character_sheet=self.ysmay.sheet_data, trait=self.trait
        )
        self.assertEqual(txn.source, DevelopmentSource.PRACTICE)

        # PRACTICE and TRAINING share one weekly slot.
        for line in ("train language Khatic", "train language Khatic=Hobb"):
            self.assertIn("You've already studied Khatic this week.", self.telnet(self.ysmay, line))
        self.assertEqual(self.earned(), config.self_study_dp_per_session)

    def test_a_fluent_teacher_here_earns_the_training_rate(self) -> None:
        config = get_language_training_config()
        told = self.telnet(self.ysmay, "train language Khatic=Hobb")
        self.assertIn("with a teacher", told)
        self.assertEqual(self.earned(), config.teacher_dp_per_session)
        txn = DevelopmentTransaction.objects.get(
            character_sheet=self.ysmay.sheet_data, trait=self.trait
        )
        self.assertEqual(txn.source, DevelopmentSource.TRAINING)

    def test_a_teacher_who_is_not_fluent_is_only_self_study(self) -> None:
        config = get_language_training_config()
        hobbs = CharacterTraitValue.objects.get(character=self.hobb.sheet_data, trait=self.trait)
        hobbs.value = 10
        hobbs.save(update_fields=["value"])
        self.assertIn("through self-study", self.telnet(self.ysmay, "train language Khatic=Hobb"))
        self.assertEqual(self.earned(), config.self_study_dp_per_session)

    def test_a_teacher_in_another_room_is_only_self_study(self) -> None:
        elsewhere = self.make_room("The Cellar")
        self.hobb.location = elsewhere
        self.hobb.save()
        self.assertIn("'Hobb' not found.", self.telnet(self.ysmay, "train language Khatic=Hobb"))
        # Sent by face, a teacher who has left the room is not found either.
        face = self.hobb.sheet_data.primary_persona.pk
        result = self.web(
            self.ysmay, "train_language", language_id=self.khatic.pk, teacher_persona_id=face
        )
        self.assertEqual(result.detail.message, f"'{face}' not found.")

    def test_usage_and_an_unknown_tongue_are_named_back(self) -> None:
        self.assertIn(
            "train language <language> [=<teacher>]",
            self.telnet(self.ysmay, "train language"),
        )
        self.assertIn("'Nope' not found.", self.telnet(self.ysmay, "train language Nope"))
        refused = self.web(self.ysmay, "train_language", language_id=999999)
        self.assertEqual(refused.detail.message, "'999999' not found.")

    def test_the_admin_edited_rates_are_the_rates(self) -> None:
        LanguageTrainingConfig.objects.create(
            pk=1, teacher_dp_per_session=40, self_study_dp_per_session=21
        )
        self.telnet(self.ysmay, "train language Khatic")
        self.assertEqual(self.earned(), 21)

    def test_a_session_that_crosses_a_threshold_raises_the_fluency(self) -> None:
        # 3 + the default teacher rate (15) = 18: past level 11 (10), short of level 12 (20).
        DevelopmentPoints.objects.create(
            character_sheet=self.ysmay.sheet_data, trait=self.trait, total_earned=3
        )
        result = self.web(
            self.ysmay, "train_language", language_id=self.khatic.pk, teacher_id=self.hobb.pk
        )
        self.assertEqual(result.detail.data["level_ups"], [(10, 11)])
        self.assertIn("fluency deepens to 11", result.detail.message)
        value = CharacterTraitValue.objects.get(
            character=self.ysmay.sheet_data, trait=self.trait
        ).value
        self.assertEqual(value, 11)

    def test_a_session_parked_at_a_lock_says_so_and_gains_nothing(self) -> None:
        sheet = self.ysmay.sheet_data
        CharacterTraitValue.objects.create(character=sheet, trait=self.trait, value=19)
        DevelopmentPointsFactory(
            character_sheet=sheet, trait=self.trait, total_earned=cumulative_dp_for_level(19)
        )
        TraitRatingUnlock.objects.create(trait=self.trait, target_rating=20)

        result = self.web(self.ysmay, "train_language", language_id=self.khatic.pk)
        self.assertEqual(result.detail.data["breakthrough_rating"], 20)
        self.assertEqual(result.detail.data["level_ups"], [])
        self.assertIn("breakthrough", result.detail.message)
        self.assertIn("Training keeps it there", result.detail.message)
        self.assertNotIn("development points", result.detail.message)
        self.assertEqual(self.earned(), cumulative_dp_for_level(19))
        self.assertEqual(
            CharacterTraitValue.objects.get(character=sheet, trait=self.trait).value, 19
        )

    def test_a_restricted_tongue_cannot_be_puzzled_out_alone(self) -> None:
        trait = Trait.objects.create(
            name="Sealed", trait_type=TraitType.LANGUAGE, category=TraitCategory.GENERAL
        )
        LanguageFactory(name="Sealed", trait=trait, restricted=True)
        told = self.telnet(self.ysmay, "train language Sealed")
        self.assertIn(
            "No one can teach you Sealed, and it is not a tongue you can puzzle out alone.", told
        )
        CharacterTraitValue.objects.create(character=self.hobb.sheet_data, trait=trait, value=100)
        self.assertIn("with a teacher", self.telnet(self.ysmay, "train language Sealed=Hobb"))

    def test_a_restricted_tongue_already_begun_can_be_studied_alone(self) -> None:
        trait = Trait.objects.create(
            name="Sealed", trait_type=TraitType.LANGUAGE, category=TraitCategory.GENERAL
        )
        LanguageFactory(name="Sealed", trait=trait, restricted=True)
        CharacterTraitValue.objects.create(character=self.ysmay.sheet_data, trait=trait, value=1)
        self.assertIn("through self-study", self.telnet(self.ysmay, "train language Sealed"))


@tag("regression")
class PlainLinesJourneys(JourneyCase):
    """Regression for #5994."""

    def setUp(self) -> None:
        super().setUp()
        self.room = self.make_room("The Long Hall")
        self.scene = SceneFactory(location=self.room.room_profile, is_active=True)
        self.brenna = self.make_player("Brenna Fatui", room=self.room)
        self.other = self.make_player("Corin Vale", room=self.room)

    def _roll_knockout(self, outcome_name: str):
        pool = ensure_knockout_pool()
        outcome = ensure_canonical_check_outcome(outcome_name)
        with force_check_outcome(outcome):
            return roll_and_announce(
                self.brenna,
                CheckTypeFactory(),
                0,
                list(pool.cached_consequences),
                pool=pool,
            )

    def test_a_knockout_reads_as_words(self) -> None:
        """Regression for #5994. Players read ``knocked_out_cold``."""
        _pending, announced = self._roll_knockout("Failure")
        row = ConsequenceOutcome.objects.get(action_interaction_id=announced.interaction.pk)
        read = [
            announced.line,
            recorded_roll_text(row),
            ConsequenceOutcomeSerializer(row).data["outcome_label"],
        ]
        for line in read:
            self.assertIn("They are knocked out cold.", line)
            self.assertNotIn("_", line)
        self.assertEqual(row.selected_consequence.label, "knocked_out_cold")

    def test_a_soulfray_death_check_reads_as_words(self) -> None:
        """Regression for #5994. The wheel read "<placeholder> coma"."""
        labels = {row.label for row in ensure_soulfray_death_failure_pool().cached_consequences}
        self.assertEqual(
            {wheel_words(label) for label in labels},
            {"They fall into a coma.", "Their strength gives out."},
        )

    def test_a_pose_that_opens_with_the_first_name_names_the_actor_once(self) -> None:
        """Regression for #5994. The room read "Brenna Fatui Brenna leans"."""
        self.watch(self.other)
        self.telnet(self.brenna, "pose Brenna leans on the bar.")
        self.assertIn("Brenna leans on the bar.", self.mailbox(self.other).text)
        self.assertNotIn("Brenna Fatui Brenna", self.mailbox(self.other).text)
        self.assertEqual(self._history(), ["Brenna leans on the bar."])

    def _history(self) -> list[str]:
        response = self.api_as(self.other).get(f"/api/interactions/?scene={self.scene.pk}")
        return [row["line"] for row in response.json()["results"]]

    def test_a_masked_pose_keeps_the_name_each_reader_knows(self) -> None:
        """Regression for #5994. The page could not find who a masked figure's pose was by."""
        self.telnet(self.brenna, "persona mask Grey Wolf")
        self.telnet(self.brenna, "pose Grey Wolf nods.")
        self.assertEqual(self._history(), ["a person wearing a Grey Wolf nods."])

        mask = Persona.objects.get(name="Grey Wolf")
        face = self.brenna.sheet_data.primary_persona
        record_persona_discovery(mask, face, self.other.sheet_data)
        self.assertEqual(self._history(), ["Grey Wolf (Brenna Fatui) nods."])

    def test_a_masked_pose_keeps_a_first_word_that_is_no_name(self) -> None:
        """Regression for #5994. The history left out a word the player typed."""
        self.telnet(self.brenna, "persona mask Grey Wolf")
        self.telnet(self.brenna, "pose Grey light fills the hall.")
        self.assertEqual(
            self._history(), ["a person wearing a Grey Wolf Grey light fills the hall."]
        )

    def test_a_first_word_that_names_nobody_keeps_the_author(self) -> None:
        """Regression for #5994. A room could not tell who had posed such a line."""
        self.telnet(self.brenna, "persona mask Grey Wolf")
        lord = self.make_player("Lord Varro", room=self.room)
        self.watch(self.other)
        for poser, typed in (
            (self.brenna, "Grey light fills the hall."),
            (lord, "Lord Harth bows."),
        ):
            with self.subTest(typed=typed):
                self.telnet(poser, f"pose {typed}")
                author = "Grey Wolf" if poser is self.brenna else "Lord Varro"
                self.assertIn(f"{author} {typed}", self.mailbox(self.other).text)
                self.assertIn(f"{author} {typed}", self.pushed_lines(self.other))

    def pushed_lines(self, reader) -> list[str]:
        """The line of each row pushed to ``reader``'s open page."""
        return [
            kwargs["interaction"][1]["line"]
            for _args, kwargs in self.mailbox(reader).calls
            if "interaction" in kwargs
        ]

    def test_an_article_is_no_first_name(self) -> None:
        """Regression for #5994. A pose that opens with "a" still gets the name in front."""
        self.telnet(self.brenna, "persona mask a masked dancer")
        self.telnet(self.brenna, "pose a smile crosses the room.")
        [line] = self._history()
        self.assertEqual(line, "a person wearing a masked dancer a smile crosses the room.")

    def test_the_web_pose_reads_the_same(self) -> None:
        """Regression for #5994. The same first name through the web composer."""
        self.watch(self.other)
        self.web(
            self.brenna,
            "pose",
            text="Brenna nods.",
            client_request_id=str(uuid4()),
        )
        self.assertNotIn("Brenna Fatui Brenna", self.mailbox(self.other).text)

    def test_speak_lists_the_languages_the_character_knows(self) -> None:
        """Regression for #5994. The answer was "That is not a valid target."."""
        known = make_language_with_target("Oldtongue")[0]
        CharacterTraitValue.objects.create(
            character=self.brenna.sheet_data, trait=known.trait, value=100
        )
        make_language_with_target("Deepspeech")
        told = self.telnet(self.brenna, "speak Deepspeech")
        self.assertIn("You do not know that language. Choices: Oldtongue.", told)

    def test_the_status_line_ends_with_one_full_stop(self) -> None:
        """Regression for #5994. A condition's own full stop was followed by another."""
        for words in ("looks pale.", "is bleeding."):
            ConditionInstanceFactory(
                target=self.brenna,
                condition=ConditionTemplateFactory(
                    observer_description=f"Brenna {words}", is_visible_to_others=True
                ),
            )
        told = self.telnet(self.other, "look Brenna Fatui")
        status = next(line for line in told.splitlines() if "Status:" in line)
        self.assertTrue(status.endswith("."), status)
        self.assertNotIn("..", status)
        self.assertNotIn(".,", status)
