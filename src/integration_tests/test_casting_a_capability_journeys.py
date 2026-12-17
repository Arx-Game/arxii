"""Journeys for casting a capability (#5503, ADR-5503).

Knowing a technique gives none of its capabilities. A capability a technique grants comes
only from casting it: a power used once per cast is cast each time it is used, and a power
that lasts is a cast that leaves a condition on the caster for a while. A capability every
member of a species has is the species grant's benefit condition, on from character
creation.

The riverbank has a deep pool, whose Swim approach needs swimming, and a glyph on the
wall, whose Read approach needs mage sight. Ravenna runs the scene.

- Nerissa is Sireni. Her species' benefit condition, Gills, carries breathes-water 5: she
  breathes water with no cast and no anima spent.
- Nerissa knows Waterlung, whose grant is swimming 5. Her action list names the Swim
  approach with its cast's cost, "<Swim> (2 anima)". Taking it from the web pays 2 anima
  and rolls with the grant's 5.
- Nerissa casts Undertow Surge. It leaves Undertow on her, which raises swimming for the
  scene.
- Ilse knows Mage Sight and has not cast it: her mage sight is 0 and the glyph is not
  offered. She casts it, pays 2 anima, and holds the sight: mage sight 5 and the glyph is
  offered. When the scene finishes the sight goes, the value is 0 again, and the glyph is
  no longer offered.
- In a quiet social scene (Ilse not engaged in anything) her control makes the same cast
  free: her anima is unchanged and the sight still goes up.
- On a mission whose option is the deep pool, Nerissa's Swim is a cast of Waterlung too:
  `mission resolve` pays 2 anima, and the check type's link to swimming counts the cast's 5.

The riverbank is built once, in ``setUpTestData``; the class keeps only primary keys, flushes
the identity map on its last line, and each test re-fetches what it uses.

Expected values are the rows built here: Gills' 5, Waterlung's 5 with no sensitivity to
power, Undertow's 3, Mage Sight's 5, each technique's anima cost of 2 at intensity and
control 1 (multiplier 1 at a gap of 0 on the seeded table), and an unengaged caster's
social safety bonus of 10 control, which the seeded table prices at 0.
"""

from __future__ import annotations

from decimal import Decimal
from unittest.mock import patch

from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache

from actions.constants import ActionBackend
from actions.factories import ActionTemplateFactory
from actions.player_interface import dispatch_player_action, get_player_actions
from actions.types import ActionRef
from evennia_extensions.factories import ObjectDBFactory
from integration_tests.harness import JourneyCase
from world.checks import services as check_services
from world.checks.factories import CheckTypeCapabilityModifierFactory, CheckTypeFactory
from world.checks.outcome_models import ConsequenceOutcome
from world.checks.test_helpers import force_check_outcome
from world.classes.factories import CharacterClassFactory, CharacterClassLevelFactory
from world.conditions.constants import DurationType
from world.conditions.factories import (
    CapabilityTypeFactory,
    ConditionCapabilityEffectFactory,
    ConditionTemplateFactory,
)
from world.conditions.models import CapabilityType
from world.conditions.services import get_effective_capability_value
from world.magic.constants import GiftKind
from world.magic.factories import (
    BinaryEffectTypeFactory,
    CharacterAnimaFactory,
    GiftFactory,
    ResonanceFactory,
    TechniqueAppliedConditionFactory,
    TechniqueCapabilityGrantFactory,
    TechniqueFactory,
)
from world.magic.models import CharacterAnima, Technique
from world.magic.models.techniques import ConditionTargetKind
from world.mechanics.factories import (
    ApplicationFactory,
    ChallengeApproachFactory,
    ChallengeTemplateFactory,
    CharacterEngagementFactory,
    PropertyFactory,
)
from world.mechanics.models import ChallengeApproach, ChallengeInstance, ChallengeTemplate
from world.missions.constants import OptionKind, OptionSource
from world.missions.factories import (
    MissionNodeFactory,
    MissionOptionFactory,
    MissionOptionRouteFactory,
    MissionTemplateFactory,
)
from world.missions.services.run import staff_assign_mission
from world.scenes.tests.cast_test_helpers import grant_technique
from world.seeds.checks import seed_check_resolution_tables
from world.species.factories import SpeciesFactory, SpeciesGiftGrantFactory
from world.species.services import provision_species_gifts
from world.traits.models import CheckOutcome, ResultChart
from world.vitals.models import CharacterVitals

# A condition's capability effect is tenths of a level (#5350), and the value a character reads
# is that level on the seeded CHECK ladder (level 1 is 18 points, so a tenth of the first step
# is 1.8). Hand-worked: one level reads 18, half a level reads 9.
GILLS_TENTHS = 10
GILLS = 18
WATERLUNG = 5
UNDERTOW_TENTHS = 5
UNDERTOW = 9
MAGE_SIGHT_TENTHS = 10
MAGE_SIGHT = 18
CAST_COST = 2
ANIMA = 20


class _TheRiverbank(JourneyCase):
    """Nerissa the Sireni, Ilse the mage, a deep pool, a glyph, and Ravenna's scene."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_check_resolution_tables()
        room = cls.make_room("<The Riverbank>")
        nerissa = cls.make_player("Nerissa", room=room)
        ilse = cls.make_player("Ilse", room=room)
        ravenna = cls.make_player("Ravenna", room=room)

        breathes_water = CapabilityTypeFactory(name="<breathes water>")
        swimming = CapabilityTypeFactory(name="<swimming>")
        mage_sight = CapabilityTypeFactory(name="<mage sight>")

        cls._make_sireni(nerissa, breathes_water)
        for caster in (nerissa, ilse):
            cls._ready_to_cast(caster)

        waterlung = cls._technique("<Waterlung>")
        TechniqueCapabilityGrantFactory(
            technique=waterlung,
            capability=swimming,
            base_value=WATERLUNG,
            intensity_multiplier=Decimal(0),
        )
        grant_technique(nerissa.sheet_data.primary_persona, waterlung)

        undertow = ConditionTemplateFactory(
            name="<Undertow>", default_duration_type=DurationType.SCENE
        )
        ConditionCapabilityEffectFactory(
            condition=undertow, capability=swimming, level_tenths=UNDERTOW_TENTHS
        )
        surge = cls._technique("<Undertow Surge>", condition=undertow)
        grant_technique(nerissa.sheet_data.primary_persona, surge)

        sight = ConditionTemplateFactory(name="<Sight>", default_duration_type=DurationType.SCENE)
        ConditionCapabilityEffectFactory(
            condition=sight, capability=mage_sight, level_tenths=MAGE_SIGHT_TENTHS
        )
        sight_technique = cls._technique("<Mage Sight>", condition=sight)
        grant_technique(ilse.sheet_data.primary_persona, sight_technique)

        swim, pool = cls._challenge(room, "<Deep Pool>", "<Swim>", swimming)
        read, _glyph = cls._challenge(room, "<Glyph>", "<Read the glyph>", mage_sight)

        cls.pks = {
            "nerissa": nerissa.pk,
            "ilse": ilse.pk,
            "ravenna": ravenna.pk,
            "breathes_water": breathes_water.pk,
            "swimming": swimming.pk,
            "mage_sight": mage_sight.pk,
            "surge": surge.pk,
            "sight_technique": sight_technique.pk,
            "swim": swim.pk,
            "pool": pool.pk,
            "read": read.pk,
        }
        flush_cache()

    def setUp(self) -> None:
        super().setUp()
        ResultChart.clear_cache()
        self.addCleanup(ResultChart.clear_cache)
        self.success = CheckOutcome.objects.get(name="Success")
        self.nerissa = ObjectDB.objects.get(pk=self.pks["nerissa"])
        self.ilse = ObjectDB.objects.get(pk=self.pks["ilse"])
        self.ravenna = ObjectDB.objects.get(pk=self.pks["ravenna"])
        self.breathes_water = CapabilityType.objects.get(pk=self.pks["breathes_water"])
        self.swimming = CapabilityType.objects.get(pk=self.pks["swimming"])
        self.mage_sight = CapabilityType.objects.get(pk=self.pks["mage_sight"])
        self.surge = Technique.objects.get(pk=self.pks["surge"])
        self.sight_technique = Technique.objects.get(pk=self.pks["sight_technique"])
        self.swim = ChallengeApproach.objects.get(pk=self.pks["swim"])
        self.pool = ChallengeInstance.objects.get(pk=self.pks["pool"])
        self.read = ChallengeApproach.objects.get(pk=self.pks["read"])
        self.telnet(self.ravenna, "scene start")

    # -- building the riverbank ---------------------------------------------------

    @staticmethod
    def _make_sireni(character, breathes_water) -> None:
        """Sireni: a species grant whose benefit condition, Gills, carries breathes-water."""
        gills = ConditionTemplateFactory(
            name="<Gills>", default_duration_type=DurationType.PERMANENT
        )
        ConditionCapabilityEffectFactory(
            condition=gills, capability=breathes_water, level_tenths=GILLS_TENTHS
        )
        resonance = ResonanceFactory()
        gift = GiftFactory(name="<Sireni Gift>", kind=GiftKind.MINOR)
        gift.resonances.add(resonance)
        sireni = SpeciesFactory(name="<Sireni>")
        SpeciesGiftGrantFactory(species=sireni, gift=gift, benefit_condition=gills)
        sheet = character.sheet_data
        sheet.species = sireni
        sheet.save(update_fields=["species"])
        # Character creation's finalize provisions the species gifts this way.
        provision_species_gifts(sheet, resonances=[resonance])

    @staticmethod
    def _ready_to_cast(character) -> None:
        sheet = character.sheet_data
        CharacterClassLevelFactory(
            character=sheet, character_class=CharacterClassFactory(), level=1, is_primary=True
        )
        CharacterAnimaFactory(character=sheet, current=ANIMA, maximum=ANIMA)
        CharacterVitals.objects.create(
            character_sheet=sheet, health=50, max_health=50, base_max_health=50
        )

    @staticmethod
    def _technique(name: str, *, condition=None):
        technique = TechniqueFactory(
            name=name,
            gift=GiftFactory(),
            intensity=1,
            control=1,
            anima_cost=CAST_COST,
            effect_type=BinaryEffectTypeFactory(),
            damage_profile=False,
            action_template=ActionTemplateFactory(check_type=CheckTypeFactory(name=f"{name}cast")),
        )
        if condition is not None:
            TechniqueAppliedConditionFactory(
                technique=technique,
                condition=condition,
                target_kind=ConditionTargetKind.SELF,
                minimum_success_level=1,
            )
        return technique

    @staticmethod
    def _challenge(room, name: str, approach_name: str, capability):
        template = ChallengeTemplateFactory(name=name, severity_level=1)
        prop = PropertyFactory(name=f"{name} mark")
        template.properties.add(prop)
        approach = ChallengeApproachFactory(
            challenge_template=template,
            application=ApplicationFactory(
                name=f"{approach_name} way", capability=capability, target_property=prop
            ),
            check_type=CheckTypeFactory(name=f"{approach_name} check"),
            display_name=approach_name,
            action_template=None,
        )
        instance = ChallengeInstance.objects.create(
            template=template,
            location=room,
            target_object=ObjectDBFactory(db_key=name, location=room),
            is_active=True,
            is_revealed=True,
        )
        return approach, instance

    # -- what she does and sees ---------------------------------------------------

    def anima(self, character) -> int:
        return CharacterAnima.objects.get(character=character.sheet_data).current

    def offered(self, character, approach) -> list[str]:
        return [
            action.display_name
            for action in get_player_actions(character)
            if action.ref.backend == ActionBackend.CHALLENGE
            and action.ref.approach_id == approach.pk
        ]

    def cast(self, character, technique) -> None:
        with force_check_outcome(self.success):
            result = self.web(character, "cast_technique", technique_id=technique.pk)
        self.assertTrue(result.detail.success, result.detail.message)
        self.assertTrue(result.detail.message.startswith("Your technique resolves."))

    def value(self, character, capability) -> int:
        character.conditions.invalidate()
        return get_effective_capability_value(character.sheet_data, capability)


class ASpeciesBaselineNeedsNoCast(_TheRiverbank):
    def test_nerissa_breathes_water_with_no_cast(self) -> None:
        self.assertEqual(self.value(self.nerissa, self.breathes_water), GILLS)
        self.assertEqual(self.anima(self.nerissa), ANIMA)


class ACastPerUse(_TheRiverbank):
    def test_swimming_by_waterlung_names_its_cost_and_pays_it(self) -> None:
        CharacterEngagementFactory(character=self.nerissa.sheet_data)
        self.assertEqual(self.value(self.nerissa, self.swimming), 0)

        self.assertEqual(self.offered(self.nerissa, self.swim), [f"<Swim> ({CAST_COST} anima)"])
        with force_check_outcome(self.success, self.success):
            result = dispatch_player_action(
                self.nerissa,
                ActionRef(
                    backend=ActionBackend.CHALLENGE,
                    challenge_instance_id=self.pool.pk,
                    approach_id=self.swim.pk,
                ),
                {},
            )

        self.assertIn("Nerissa: Success.", result.detail.roll_line)
        self.assertEqual(self.anima(self.nerissa), ANIMA - CAST_COST)
        outcome = ConsequenceOutcome.objects.get(character=self.nerissa.sheet_data)
        # The cast opened the approach. No check link is authored for it, so nothing of its
        # value reaches the roll and no capability line is recorded (#5350).
        self.assertFalse(outcome.modifiers.filter(source_kind="capability").exists())


class ALastingCast(_TheRiverbank):
    def test_undertow_surge_raises_her_swimming_for_the_scene(self) -> None:
        self.assertEqual(self.value(self.nerissa, self.swimming), 0)

        self.cast(self.nerissa, self.surge)

        self.assertEqual(self.value(self.nerissa, self.swimming), UNDERTOW)

    def test_ilse_casts_her_sight_holds_it_and_loses_it_when_the_scene_ends(self) -> None:
        CharacterEngagementFactory(character=self.ilse.sheet_data)
        self.telnet(self.ilse, "say Let me look.")
        self.assertEqual(self.value(self.ilse, self.mage_sight), 0)
        self.assertEqual(self.offered(self.ilse, self.read), [])

        self.cast(self.ilse, self.sight_technique)

        self.assertEqual(self.anima(self.ilse), ANIMA - CAST_COST)
        self.assertEqual(self.value(self.ilse, self.mage_sight), MAGE_SIGHT)
        self.assertEqual(self.offered(self.ilse, self.read), ["<Read the glyph>"])

        self.assertIn("The scene comes to a close.", self.telnet(self.ravenna, "scene finish"))

        self.assertEqual(self.value(self.ilse, self.mage_sight), 0)
        self.assertEqual(self.offered(self.ilse, self.read), [])


class KnowingIsNotCasting(_TheRiverbank):
    def test_ilse_knows_mage_sight_and_has_not_cast_it(self) -> None:
        self.assertEqual(self.value(self.ilse, self.mage_sight), 0)
        self.assertEqual(self.offered(self.ilse, self.read), [])


class AQuietSceneMakesItFree(_TheRiverbank):
    def test_her_control_makes_the_sight_free_and_it_still_goes_up(self) -> None:
        self.cast(self.ilse, self.sight_technique)

        self.assertEqual(self.anima(self.ilse), ANIMA)
        self.assertEqual(self.value(self.ilse, self.mage_sight), MAGE_SIGHT)


class AMissionSwimIsACast(_TheRiverbank):
    """Nerissa's mission beat offers the deep pool; her Swim there is a cast of Waterlung."""

    def setUp(self) -> None:
        super().setUp()
        CharacterEngagementFactory(character=self.nerissa.sheet_data)
        # Staff linked the Swim check to swimming: a standing swimming would count there.
        CheckTypeCapabilityModifierFactory(
            check_type=self.swim.check_type, capability=self.swimming
        )
        template = MissionTemplateFactory(name="<The Drowned Bell>")
        entry = MissionNodeFactory(template=template, key="entry", is_entry=True)
        dest = MissionNodeFactory(template=template, key="dest")
        option = MissionOptionFactory(
            node=entry,
            order=0,
            option_kind=OptionKind.CHECK,
            source_kind=OptionSource.CHALLENGE,
            challenge=ChallengeTemplate.objects.get(pk=self.pool.template_id),
        )
        for outcome in CheckOutcome.objects.all():
            MissionOptionRouteFactory(option=option, outcome_tier=outcome, target_node=dest)
        self.instance = staff_assign_mission(template, self.nerissa)

    def test_her_swim_pays_the_cast_and_the_link_counts_its_value(self) -> None:
        real = check_services.perform_check
        swims: list[int] = []

        def spy(character, check_type, *args, **kwargs):
            if check_type.pk == self.swim.check_type_id:
                swims.append(kwargs.get("extra_modifiers", 0))
            return real(character, check_type, *args, **kwargs)

        beat = self.telnet(self.nerissa, f"mission beat {self.instance.pk}")
        self.assertIn("<Swim>", beat)
        with patch("world.missions.services.resolution.perform_check", side_effect=spy):
            self.telnet(self.nerissa, f"mission resolve {self.instance.pk} option=1")

        self.assertEqual(self.anima(self.nerissa), ANIMA - CAST_COST)
        self.assertEqual(swims, [WATERLUNG])
