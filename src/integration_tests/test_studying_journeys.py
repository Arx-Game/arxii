"""Journeys for studying people and things with magical sight (#5423).

Mira knows a placeholder sight technique whose condition gives her aura sight and true sight.
Sable, a stranger, wears a placeholder charm whose worn condition is a ward; the ward's
category names aura sight as what reveals it. Hobb has nothing hidden. A riding coat lies on
the floor, made by Hobb for Mira.

The rules are the spec's: a look reads the scene's one roll against a face, and a sense that
is up lists what it finds there as numbered lines; a study reads the same roll; the target may
notice a look that read something, and a study of something worked on her, once each; credits
are shown only to the people they name, and anyone else learns them by studying the piece.

The situation is built once in ``setUpTestData``. The class keeps only primary keys, the last
line of ``setUpTestData`` flushes the idmapper, and every accessor fetches by key, so each test
changes one piece inside its own savepoint.
"""

from __future__ import annotations

from decimal import Decimal

from django.test import override_settings, tag
from evennia.objects.models import ObjectDB
from evennia.utils.ansi import strip_ansi
from evennia.utils.idmapper.models import flush_cache

from actions.factories import ActionTemplateFactory
from commands import pending_actions
from evennia_extensions.factories import ObjectDBFactory, RoomProfileFactory
from integration_tests.harness import JourneyCase
from world.action_points.models import ActionPointPool
from world.checks.factories import CheckTypeFactory, CheckTypeTraitFactory
from world.checks.gm_words import gm_word_difficulty
from world.checks.perception_constants import PERCEPTION_CHECK_TYPE_NAME
from world.checks.test_helpers import force_check_outcome, force_every_check_outcome
from world.clues.factories import ClueFactory, RoomClueFactory
from world.clues.models import CharacterClue
from world.combat.constants import ParticipantStatus
from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
)
from world.combat.models import CombatEncounter, ConsiderReading
from world.combat.services import resolve_round
from world.conditions.constants import (
    SIGHT_CAPABILITY_NAMES,
    DurationType,
    SightCapability,
)
from world.conditions.factories import (
    CapabilityTypeFactory,
    ConditionCapabilityEffectFactory,
    ConditionCategoryFactory,
    ConditionTemplateFactory,
)
from world.conditions.models import CapabilityType, ConditionInstance, ConditionTemplate
from world.conditions.services import apply_condition
from world.conditions.sight import sight_values
from world.forms.models import LookResult
from world.items.constants import BodyRegion, EquipmentLayer
from world.items.factories import (
    ItemInstanceFactory,
    ItemTemplateFactory,
    ItemWornConditionFactory,
    TemplateSlotFactory,
)
from world.items.models import ItemInstance
from world.items.services.equip import equip_item
from world.magic.factories import (
    BinaryEffectTypeFactory,
    CharacterAnimaFactory,
    CharacterAuraFactory,
    GiftFactory,
    TechniqueAppliedConditionFactory,
    TechniqueFactory,
)
from world.magic.models import Technique
from world.magic.models.techniques import ConditionTargetKind
from world.mechanics.constants import (
    STUDY_CATEGORY_NAME,
    STUDY_DISCREET_TARGET_NAME,
    STUDY_SENSE_TARGET_NAME,
)
from world.mechanics.test_helpers import grant_lever
from world.progression.services.skill_development import get_character_path_level
from world.scenes.action_constants import DifficultyChoice
from world.scenes.constants import RoundStatus
from world.scenes.factories import (
    SceneFactory,
    SceneRoundFactory,
    SceneRoundParticipantFactory,
)
from world.scenes.models import Persona, PersonaDiscovery, SceneRound
from world.scenes.tests.cast_test_helpers import grant_technique
from world.seeds.investigation_checks import seed_investigation_check_content
from world.traits.factories import (
    CheckOutcomeFactory,
    CheckSystemSetupFactory,
    StatTraitFactory,
    ensure_level_ladder,
)
from world.traits.models import CheckOutcome
from world.vitals.models import CharacterVitals

SIGHT_TECHNIQUE = "<placeholder sight>"
CHARM = "Ward Charm"
COAT = "Riding Coat"
WARD = "<ward>"
WARD_TEXT = "{name} is warded against harm."
ENCHANTMENT_LINE = "She wears an enchanted item."
NOTHING = "You see nothing more."
LOOK_NOTICED = "Mira watches you closely."
STUDY_NOTICED = "Mira studies your attire."
RESOLVES_LINE = "Your technique resolves."
AURA = "Primal (most), Abyssal (a fifth)."
CANT_PLACE = "You can't place who is underneath."
HOLD = "<hold>"
HOLD_TEXT = "{name} is not wholly her own."
HOLD_LINE = "There's something strange about her."


class StudyingScenario(JourneyCase):
    """Mira, Sable with her ward charm, Hobb, and Hobb's coat, in a scene at the Lantern."""

    room_pk: int
    mira_pk: int
    sable_pk: int
    hobb_pk: int
    sight_pk: int
    technique_pk: int
    coat_pk: int
    aura_sight_pk: int

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        CheckSystemSetupFactory.create()
        ensure_level_ladder()
        for name in SIGHT_CAPABILITY_NAMES:
            CapabilityTypeFactory(name=name, innate_level_tenths=0)
        CheckTypeFactory(name=PERCEPTION_CHECK_TYPE_NAME)
        aura_sight = CapabilityType.objects.get(name=SightCapability.AURA_SIGHT)

        room = cls.make_room("The Lantern")
        RoomProfileFactory(objectdb=room)
        SceneFactory(room=room)
        mira = cls.make_player("Mira", room=room)
        sable = cls.make_player("Sable", room=room)
        hobb = cls.make_player("Hobb", room=room)

        sable_sheet = sable.sheet_data
        sable_sheet.pronoun_subject = "she"
        sable_sheet.pronoun_object = "her"
        sable_sheet.pronoun_possessive = "her"
        sable_sheet.save(update_fields=["pronoun_subject", "pronoun_object", "pronoun_possessive"])
        CharacterAuraFactory(
            character=sable_sheet,
            celestial=Decimal(0),
            primal=Decimal("75.00"),
            abyssal=Decimal("25.00"),
        )

        sight = ConditionTemplateFactory(
            name="<sight condition>",
            default_duration_type=DurationType.SCENE,
            default_duration_value=0,
            sight_reads_aura=True,
            sight_reads_true_nature=True,
        )
        technique = cls._sight_technique(mira, sight)

        ward = ConditionTemplateFactory(
            name=WARD,
            category=ConditionCategoryFactory(name="<wards>", revealed_by=aura_sight),
            is_visible_to_others=False,
            default_duration_type=DurationType.PERMANENT,
            default_duration_value=0,
            sight_text=WARD_TEXT,
        )
        charm_template = ItemTemplateFactory(name=CHARM)
        TemplateSlotFactory(
            template=charm_template,
            body_region=BodyRegion.NECK,
            equipment_layer=EquipmentLayer.ACCESSORY,
        )
        charm = ItemInstanceFactory(
            template=charm_template,
            game_object=ObjectDBFactory(db_key=CHARM, location=sable),
            holder_character_sheet=sable_sheet,
        )
        ItemWornConditionFactory(item_instance=charm, condition=ward)
        equip_item(
            character_sheet=sable_sheet,
            item_instance=charm,
            body_region=BodyRegion.NECK,
            equipment_layer=EquipmentLayer.ACCESSORY,
        )

        coat = ItemInstanceFactory(
            template=ItemTemplateFactory(name=COAT),
            game_object=ObjectDBFactory(db_key=COAT, location=room),
            crafter_character_sheet=hobb.sheet_data,
            dedicated_to_persona=mira.sheet_data.primary_persona,
        )

        cls.room_pk = room.pk
        cls.mira_pk = mira.pk
        cls.sable_pk = sable.pk
        cls.hobb_pk = hobb.pk
        cls.sight_pk = sight.pk
        cls.technique_pk = technique.pk
        cls.coat_pk = coat.pk
        cls.aura_sight_pk = aura_sight.pk
        flush_cache()

    @classmethod
    def _sight_technique(cls, mira: ObjectDB, sight: ConditionTemplate) -> Technique:
        """The placeholder technique that puts Mira's sight up, as staff author one."""
        sheet = mira.sheet_data
        check_type = CheckTypeFactory()
        CheckTypeTraitFactory(check_type=check_type, trait=StatTraitFactory(), weight=1)
        technique = TechniqueFactory(
            name=SIGHT_TECHNIQUE,
            gift=GiftFactory(),
            anima_cost=1,
            effect_type=BinaryEffectTypeFactory(),
            damage_profile=False,
            action_template=ActionTemplateFactory(check_type=check_type),
        )
        TechniqueAppliedConditionFactory(
            technique=technique, condition=sight, target_kind=ConditionTargetKind.SELF
        )
        grant_technique(sheet.primary_persona, technique)
        CharacterAnimaFactory(character=sheet, current=20, maximum=30)
        CharacterVitals.objects.create(
            character_sheet=sheet, health=50, max_health=50, base_max_health=50
        )
        return technique

    def setUp(self) -> None:
        super().setUp()
        self.success = CheckOutcome.objects.get(name="Success")
        self.failure = CheckOutcomeFactory(name="<study miss>", success_level=-1)
        # The scene's anti-spam memory is process-wide and keyed by sheet pk.
        pending_actions._LAST_ACTED.clear()
        self.addCleanup(pending_actions._LAST_ACTED.clear)

    # -- the scenario, fetched by key ----------------------------------------------------

    @property
    def mira(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.mira_pk)

    @property
    def sable(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.sable_pk)

    @property
    def hobb(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.hobb_pk)

    @property
    def coat(self) -> ItemInstance:
        return ItemInstance.objects.get(pk=self.coat_pk)

    def face(self, character: ObjectDB) -> Persona:
        return character.sheet_data.primary_persona

    def sight_up(self) -> None:
        """Mira's sight, up as a cast leaves it."""
        apply_condition(self.mira, ConditionTemplate.objects.get(pk=self.sight_pk))

    def look_on_the_web(self, viewer: ObjectDB, target: ObjectDB) -> dict:
        result = self.web(viewer, "look", target_persona_id=self.face(target).pk).detail
        self.assertTrue(result.success, result.message)
        return result.data

    def told(self, character: ObjectDB, line: str) -> str:
        return strip_ansi(self.telnet(character, line))


class StudyingAPerson(StudyingScenario):
    def test_a_sight_cast_through_the_study_menu_finds_the_charm(self) -> None:
        self.watch(self.sable)
        with force_every_check_outcome(self.success):
            before = self.look_on_the_web(self.mira, self.sable)
        self.assertEqual(before["character_look"]["aura"], None)
        self.assertEqual(before["findings"], [])
        [choice] = before["sights"]
        self.assertEqual(choice["name"], SIGHT_TECHNIQUE)

        with force_every_check_outcome(self.success):
            cast = self.web(
                self.mira,
                "study",
                target_persona_id=self.face(self.sable).pk,
                technique_id=choice["technique_id"],
            ).detail
        self.assertIn(RESOLVES_LINE, cast.message)
        self.assertTrue(cast.data["sight_applied"])
        self.assertIn(f"1. {ENCHANTMENT_LINE}", cast.message)

        seen = self.look_on_the_web(self.mira, self.sable)
        self.assertEqual(seen["character_look"]["aura"]["words"], AURA)
        self.assertEqual(seen["character_look"]["findings"], [ENCHANTMENT_LINE])
        # Telnet numbers the line, so "study Sable for 1" can name it.
        self.assertIn(f"1. {ENCHANTMENT_LINE}", self.told(self.mira, "look Sable"))
        [finding] = seen["findings"]
        self.assertEqual(finding["text"], ENCHANTMENT_LINE)
        # The client names a finding by an opaque handle: no item id, no condition name.
        self.assertEqual(set(finding), {"kind", "handle", "text"})
        self.assertNotIn(WARD, str(finding))
        self.assertRegex(finding["handle"], r"^[0-9a-f]{16}$")
        self.assertEqual(LookResult.objects.filter(viewer=self.mira.sheet_data).count(), 1)

    def test_a_look_that_reads_the_charm_may_be_noticed(self) -> None:
        self.sight_up()
        self.watch(self.sable)
        # Mira's roll succeeds and Sable's notice roll fails: she is told nothing.
        with force_check_outcome(self.success, self.failure):
            data = self.look_on_the_web(self.mira, self.sable)
        self.assertEqual([line["text"] for line in data["findings"]], [ENCHANTMENT_LINE])
        self.assertNotShownRow(self.sable, "closely")

    def test_a_noticed_look_names_the_face_the_looker_wears(self) -> None:
        self.sight_up()
        self.watch(self.sable)
        with force_every_check_outcome(self.success):
            self.look_on_the_web(self.mira, self.sable)
        self.assertShownRow(self.sable, LOOK_NOTICED)
        # Looking again rolls nothing and tells her nothing more.
        with force_every_check_outcome(self.success) as capture:
            self.look_on_the_web(self.mira, self.sable)
        self.assertEqual(capture.calls, [])
        self.assertEqual(len(self.shown_rows(self.sable, LOOK_NOTICED)), 1)

    @tag("regression")
    def test_a_study_takes_her_turn_in_the_scene_round_typed_or_clicked(self) -> None:
        """Regression for #5350. A study costs a turn, so it moves the scene's round on.

        Mira takes turns in a round at the Lantern. Studying Hobb on the web moves the round
        on once, and typing the same study moves it on again.
        """
        rnd = SceneRoundFactory(room=self.mira.location.room_profile)
        SceneRoundParticipantFactory(scene_round=rnd, character_sheet=self.mira.sheet_data)

        def round_number() -> int:
            return SceneRound.objects.filter(pk=rnd.pk).values_list("round_number").get()[0]

        with force_every_check_outcome(self.success):
            self.web(self.mira, "study", target_persona_id=self.face(self.hobb).pk)
        self.assertEqual(round_number(), 1)
        with force_every_check_outcome(self.success):
            self.told(self.mira, "study Hobb")
        self.assertEqual(round_number(), 2)

    def test_a_plain_look_at_someone_with_nothing_hidden_rolls_nothing(self) -> None:
        self.sight_up()
        self.watch(self.hobb)
        with force_every_check_outcome(self.success) as capture:
            data = self.look_on_the_web(self.mira, self.hobb)
        self.assertEqual(capture.calls, [])
        self.assertEqual(data["findings"], [])
        self.assertFalse(LookResult.objects.exists())
        self.assertNotShownRow(self.hobb, "Mira")

    def test_studying_the_line_reads_the_ward_and_rolls_its_notice_once(self) -> None:
        self.sight_up()
        self.watch(self.sable)
        with force_check_outcome(self.success, self.failure):
            [finding] = self.look_on_the_web(self.mira, self.sable)["findings"]

        expected = WARD_TEXT.format(name="Sable")
        with force_every_check_outcome(self.success) as capture:
            studied = self.web(
                self.mira,
                "study",
                target_persona_id=self.face(self.sable).pk,
                purpose=finding["handle"],
            ).detail
        self.assertEqual(studied.message, expected)
        # Only Sable's notice roll: the study read the look's roll.
        self.assertEqual(len(capture.calls), 1)
        self.assertShownRow(self.sable, STUDY_NOTICED)

        with force_every_check_outcome(self.success) as capture:
            again = self.web(
                self.mira,
                "study",
                target_persona_id=self.face(self.sable).pk,
                purpose=finding["handle"],
                discreet=True,
            ).detail
        self.assertEqual(again.message, expected)
        self.assertEqual(capture.calls, [])
        self.assertEqual(len(self.shown_rows(self.sable, STUDY_NOTICED)), 1)

        # Telnet names the line by the piece it is on, and reads the same.
        self.assertIn(expected, self.told(self.mira, "study Sable for charm"))
        self.assertIn(expected, self.told(self.mira, "study/discreet Sable for 1"))

    def test_without_the_sight_the_ward_is_not_found(self) -> None:
        with force_every_check_outcome(self.success):
            data = self.look_on_the_web(self.mira, self.sable)
            told = self.told(self.mira, "study Sable for charm")
        self.assertEqual(data["findings"], [])
        self.assertIn(NOTHING, told)
        self.assertNotIn(WARD, told)

    def test_a_veil_above_her_sight_reads_as_no_sight_at_all(self) -> None:
        veil = ConditionTemplateFactory(name="<veil>", is_visible_to_others=False)
        ConditionCapabilityEffectFactory(
            condition=veil,
            capability=CapabilityType.objects.get(name=SightCapability.AURA_VEIL),
            level_tenths=50,
        )
        CharacterAuraFactory(
            character=self.hobb.sheet_data,
            celestial=Decimal(0),
            primal=Decimal("75.00"),
            abyssal=Decimal("25.00"),
        )
        apply_condition(self.hobb, veil)

        with force_every_check_outcome(self.success):
            plain = self.look_on_the_web(self.mira, self.hobb)
            self.sight_up()
            veiled = self.look_on_the_web(self.mira, self.hobb)
        self.assertEqual(veiled["character_look"]["aura"], None)
        self.assertEqual(veiled["character_look"], plain["character_look"])

    def test_identify_and_a_study_for_identity_read_the_looks_roll(self) -> None:
        # Her aura sight gives Mira's look something to roll for.
        self.sight_up()
        self.watch(self.sable)
        self.telnet(self.sable, "persona mask Grey Fox")
        with force_every_check_outcome(self.failure):
            self.told(self.mira, "look Grey Fox")
        self.assertEqual(LookResult.objects.filter(viewer=self.mira.sheet_data).count(), 1)

        with force_every_check_outcome(self.success) as capture:
            self.assertIn(CANT_PLACE, self.told(self.mira, "identify Grey Fox"))
            self.assertIn(CANT_PLACE, self.told(self.mira, "study Grey Fox for identity"))
        # The one roll made is Sable's, to notice a study of her face; Mira's is the look's.
        self.assertEqual(len(capture.calls), 1)
        self.assertShownRow(self.sable, "Mira studies your face.")
        self.assertEqual(PersonaDiscovery.objects.count(), 0)
        self.assertEqual(LookResult.objects.filter(viewer=self.mira.sheet_data).count(), 1)

        # A guess reads the stored miss: a wrong name still misses, and the right one reads
        # a level higher and places her, with no new roll.
        with force_every_check_outcome(self.success) as capture:
            self.assertIn(CANT_PLACE, self.told(self.mira, "identify Grey Fox=Hobb"))
            self.assertNotIn(CANT_PLACE, self.told(self.mira, "identify Grey Fox=Sable"))
        self.assertEqual(capture.calls, [])
        self.assertEqual(PersonaDiscovery.objects.count(), 1)

        # Nobody by that name is told as ``study`` tells it, with or without a guess.
        for line in ("identify Nobody", "identify Nobody=Hobb", "study Nobody for identity"):
            self.assertEqual("'Nobody' not found.", self.told(self.mira, line))
        self.assertIn(
            "identify[/discreet][/tell] <target>=<guess>", self.told(self.mira, "identify")
        )
        self.assertNotIn("study", self.told(self.mira, "identify"))


class StudyingAThing(StudyingScenario):
    def test_only_the_people_a_credit_names_read_it_and_a_study_reads_it(self) -> None:
        self.assertNotIn("Made by", self.told(self.sable, f"look {COAT}"))
        self.assertIn("Made by Hobb", self.told(self.hobb, f"look {COAT}"))
        self.assertIn("Made by Hobb", self.told(self.mira, f"look {COAT}"))

        with force_every_check_outcome(self.success):
            told = self.told(self.sable, f"study {COAT} for credits")
        self.assertIn("Made by Hobb", told)

        # The web's item panel sends the same study, and the same answer comes back.
        with force_every_check_outcome(self.success) as capture:
            result = self.web(
                self.sable,
                "study_item",
                menu_target={"kind": "items", "target_id": self.coat.pk},
                purpose="credits",
            ).detail
        self.assertIn("Made by Hobb", result.message)
        self.assertEqual(capture.calls, [])


class AHoldOnHer(StudyingScenario):
    """Sable also carries a hold nobody else can see, in a category aura sight reveals and
    that alters behaviour, so telling her of it makes her aware of it."""

    def setUp(self) -> None:
        super().setUp()
        hold = ConditionTemplateFactory(
            name=HOLD,
            category=ConditionCategoryFactory(
                name="<holds>",
                alters_behavior=True,
                revealed_by=CapabilityType.objects.get(pk=self.aura_sight_pk),
            ),
            is_visible_to_others=False,
            default_duration_type=DurationType.PERMANENT,
            default_duration_value=0,
            sight_text=HOLD_TEXT,
        )
        apply_condition(self.sable, hold)
        # A hold she has not noticed on herself.
        instance = ConditionInstance.objects.get(condition=hold)
        instance.is_aware = False
        instance.save(update_fields=["is_aware"])
        self.hold_pk = hold.pk

    def hold_instance(self) -> ConditionInstance:
        return ConditionInstance.objects.get(condition_id=self.hold_pk)

    def findings(self) -> dict[str, dict]:
        """The look's findings by line, with Sable's notice of the look forced to miss."""
        with force_check_outcome(self.success, self.failure):
            data = self.look_on_the_web(self.mira, self.sable)
        return {finding["text"]: finding for finding in data["findings"]}

    def study_line(self, finding: dict, **kwargs) -> tuple[str, list]:
        with force_every_check_outcome(self.success) as capture:
            result = self.web(
                self.mira,
                "study",
                target_persona_id=self.face(self.sable).pk,
                purpose=finding["handle"],
                **kwargs,
            ).detail
        return result.message, capture.calls

    def test_the_sight_finds_the_hold_and_tell_makes_her_aware_of_it(self) -> None:
        with force_every_check_outcome(self.success):
            self.assertNotIn(HOLD_LINE, str(self.look_on_the_web(self.mira, self.sable)))
        self.sight_up()
        found = self.findings()
        self.assertIn(HOLD_LINE, found)
        self.assertFalse(self.hold_instance().is_aware)

        message, _calls = self.study_line(found[HOLD_LINE], tell=True)
        reading = HOLD_TEXT.format(name="Sable")
        self.assertEqual(message, f"{reading}\nYou tell Sable what you see.")
        # Sable is made aware of the hold and gets no line of her own.
        self.assertNotTold(self.sable, "what you see")
        self.assertTrue(self.hold_instance().is_aware)
        # Telnet's switch names the line by its number, as the look numbered it.
        number = list(found).index(HOLD_LINE) + 1
        self.assertIn(reading, self.told(self.mira, f"study/tell Sable for {number}"))

    def test_threat_reads_her_band_outside_a_fight_on_the_looks_roll(self) -> None:
        """A threat reads anyone present (owner ruling, PR #5508), in consider's bands."""
        self.watch(self.sable)
        with force_every_check_outcome(self.success):
            told = self.told(self.mira, "study Sable for threat")
        self.assertIn("Sable is an even match.", told)
        on_the_web = self.web(
            self.mira, "study", target_persona_id=self.face(self.sable).pk, purpose="threat"
        ).detail
        self.assertEqual(on_the_web.message, "Sable is an even match.")
        # Benign: Sable is never told she was read.
        self.assertNotTold(self.sable, "Mira")

        # A miss reads a confidently wrong band, the same one each time the roll is read.
        with force_every_check_outcome(self.failure):
            wrong = self.told(self.hobb, "study Sable for threat")
        self.assertTrue("Sable is below you." in wrong or "Sable is above you." in wrong, wrong)
        self.assertIn(wrong.strip(), self.told(self.hobb, "study Sable for threat"))

        # A mask reads under the face she wears, never her name.
        self.telnet(self.sable, "persona mask Grey Fox")
        with force_every_check_outcome(self.success):
            masked = self.told(self.hobb, "study Grey Fox for threat")
        self.assertIn("Grey Fox is an even match.", masked)
        self.assertNotIn("Sable", masked)

    def word_at_her_level(self, word: str) -> int:
        return gm_word_difficulty(word, get_character_path_level(self.mira.sheet_data))

    def test_a_discreet_study_asks_her_notice_roll_at_hard(self) -> None:
        self.sight_up()
        found = self.findings()
        _message, plain = self.study_line(found[HOLD_LINE])
        _message, discreet = self.study_line(found[ENCHANTMENT_LINE], discreet=True)
        self.assertEqual(
            [plain[0].target_difficulty, discreet[0].target_difficulty],
            [
                self.word_at_her_level(DifficultyChoice.NORMAL),
                self.word_at_her_level(DifficultyChoice.HARD),
            ],
        )
        self.assertEqual((len(plain), len(discreet)), (1, 1))

    def test_each_study_lever_moves_her_notice_roll(self) -> None:
        normal = self.word_at_her_level(DifficultyChoice.NORMAL)
        self.sight_up()
        found = self.findings()
        # Sable's lever alone eases her notice by its value.
        grant_lever(self.sable.sheet_data, STUDY_CATEGORY_NAME, STUDY_SENSE_TARGET_NAME, 1)
        _message, sensing = self.study_line(found[HOLD_LINE])
        # Mira's lever, added to it, hardens the next notice by its own value.
        grant_lever(self.mira.sheet_data, STUDY_CATEGORY_NAME, STUDY_DISCREET_TARGET_NAME, 4)
        _message, both = self.study_line(found[ENCHANTMENT_LINE])
        self.assertEqual(
            [sensing[0].target_difficulty, both[0].target_difficulty], [normal - 1, normal + 3]
        )


class StudyingInAFight(StudyingScenario):
    """Mira fights a bandit captain at the Lantern."""

    def setUp(self) -> None:
        super().setUp()
        encounter = CombatEncounterFactory(
            status=RoundStatus.DECLARING, round_number=1, room=self.mira.location
        )
        CombatParticipantFactory(
            encounter=encounter,
            character_sheet=self.mira.sheet_data,
            status=ParticipantStatus.ACTIVE,
        )
        self.captain_pk = CombatOpponentFactory(encounter=encounter, name="Bandit Captain").pk
        self.encounter_pk = encounter.pk

    def test_a_study_for_threat_reads_the_captain_once(self) -> None:
        with force_every_check_outcome(self.success):
            read = self.web(self.mira, "study", purpose="threat", opponent_id=self.captain_pk)
            again = self.web(self.mira, "study", purpose="threat", opponent_id=self.captain_pk)
        self.assertTrue(read.detail.success, read.detail.message)
        self.assertTrue(read.detail.message)
        # One reading per fighter and opponent: the second study tells it again.
        self.assertEqual(read.detail.message, again.detail.message)
        self.assertEqual(ConsiderReading.objects.filter(opponent_id=self.captain_pk).count(), 1)

    def test_casting_a_sight_to_study_in_a_fight_reads_in_the_same_round(self) -> None:
        """Owner ruling on PR #5508: the cast and the study are one action in one round."""
        self.watch(self.mira)
        result = self.web(
            self.mira,
            "study",
            target_persona_id=self.face(self.sable).pk,
            technique_id=self.technique_pk,
        ).detail
        self.assertTrue(result.success, result.message)
        self.assertEqual(result.message, "You ready your action for this round.")
        # The sight goes up with the round, not before it.
        self.assertEqual(sight_values(self.mira.sheet_data).aura_sight, 0)

        with (
            force_every_check_outcome(self.success),
            self.captureOnCommitCallbacks(execute=True),
        ):
            resolve_round(CombatEncounter.objects.get(pk=self.encounter_pk))
        # The round put the sight up and read the study on it: nothing to study again.
        self.assertTold(self.mira, f"1. {ENCHANTMENT_LINE}")


@override_settings(SEED_SAMPLE_CONTENT=True)
class SightGatedClues(StudyingScenario):
    def test_a_clue_gated_on_aura_sight_at_five_is_found_only_with_it_up(self) -> None:
        seed_investigation_check_content()
        pool = ActionPointPool.get_or_create_for_character(self.mira)
        pool.current = 200
        pool.save()
        clue = ClueFactory(name="<a sigil under the paint>", description="<a ward-mark>")
        RoomClueFactory(
            room_profile=self.mira.location.room_profile,
            clue=clue,
            detect_difficulty_level=1,
            eligibility_rule={
                "leaf": "min_capability",
                "params": {"name": SightCapability.AURA_SIGHT, "value": 5},
            },
        )

        def held() -> bool:
            return CharacterClue.objects.filter(
                roster_entry=self.mira.sheet_data.roster_entry, clue=clue
            ).exists()

        with force_every_check_outcome(self.success):
            self.told(self.mira, "search")
        self.assertFalse(held())

        self.sight_up()
        with force_every_check_outcome(self.success):
            self.assertIn("<a sigil under the paint>", self.told(self.mira, "search"))
        self.assertTrue(held())


class StudyingWithOneSyntax(StudyingScenario):
    """``study`` reads its words in either order, and the web study acts the same (#5350).

    Mira studies Sable through a sight technique she knows. The typed lines ``with`` then
    ``for``, ``for`` then ``with``, and the web's study each cast the sight, read the scene's
    one roll, and move the scene's round on by one. How the line is read is a property in
    ``integration_tests/fuzz/test_input_shape_properties.py``.
    """

    def _round(self) -> SceneRound:
        rnd = SceneRoundFactory(room=self.mira.location.room_profile)
        SceneRoundParticipantFactory(scene_round=rnd, character_sheet=self.mira.sheet_data)
        return rnd

    @staticmethod
    def _round_number(rnd: SceneRound) -> int:
        return SceneRound.objects.filter(pk=rnd.pk).values_list("round_number").get()[0]

    def test_with_casts_the_sight_and_moves_the_round_the_same_typed_or_clicked(self) -> None:
        rnd = self._round()
        with force_every_check_outcome(self.success):
            typed = self.told(self.mira, f"study Sable with {SIGHT_TECHNIQUE}")
        self.assertIn(RESOLVES_LINE, typed)
        typed_turns = self._round_number(rnd)
        self.assertGreater(typed_turns, 0)
        # The same study from the study menu, with the sight down again.
        ConditionInstance.objects.filter(target=self.mira).delete()
        pending_actions._LAST_ACTED.clear()
        with force_every_check_outcome(self.success):
            clicked = self.web(
                self.mira,
                "study",
                target_persona_id=self.face(self.sable).pk,
                technique_id=self.technique_pk,
            ).detail
        self.assertIn(RESOLVES_LINE, clicked.message)
        self.assertEqual(self._round_number(rnd) - typed_turns, typed_turns)

    def test_with_and_for_read_in_either_order_and_the_web_reads_the_same(self) -> None:
        """A question the sight cannot answer is refused in the same words by all three."""
        rnd = self._round()
        lines = {}
        for name, line in {
            "with then for": f"study Sable with {SIGHT_TECHNIQUE} for identity",
            "for then with": f"study Sable for identity with {SIGHT_TECHNIQUE}",
        }.items():
            ConditionInstance.objects.filter(target=self.mira).delete()
            pending_actions._LAST_ACTED.clear()
            with force_every_check_outcome(self.success):
                lines[name] = self.told(self.mira, line).strip()
        ConditionInstance.objects.filter(target=self.mira).delete()
        pending_actions._LAST_ACTED.clear()
        with force_every_check_outcome(self.success):
            lines["web"] = self.web(
                self.mira,
                "study",
                target_persona_id=self.face(self.sable).pk,
                technique_id=self.technique_pk,
                purpose="identity",
            ).detail.message.strip()
        self.assertEqual(1, len(set(lines.values())), lines)
        self.assertEqual(self._round_number(rnd), 3)

    def test_a_sight_that_is_not_known_is_not_found_on_both(self) -> None:
        typed = self.told(self.mira, "study Sable with Nonsense Sight").strip()
        self.assertEqual("'Nonsense Sight' not found.", typed)
        web = self.web(
            self.mira,
            "study",
            target_persona_id=self.face(self.sable).pk,
            technique_id=987654321,
            labels={"technique_id": "Nonsense Sight"},
        ).detail
        self.assertFalse(web.success)
        self.assertEqual(typed, web.message)

    def test_a_purpose_that_is_no_question_is_not_found(self) -> None:
        """``study Sable for moood`` is told as not found, as it is on the web."""
        told = self.told(self.mira, "study Sable for moood").strip()
        self.assertEqual("'moood' not found.", told)
