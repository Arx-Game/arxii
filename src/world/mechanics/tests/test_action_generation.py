"""Tests for action generation service."""

from unittest.mock import patch

from django.test import TestCase

from evennia_extensions.factories import CharacterFactory, ObjectDBFactory
from world.checks.display import CheckCard
from world.conditions.factories import CapabilityTypeFactory
from world.mechanics.constants import CapabilitySourceType
from world.mechanics.factories import (
    ApplicationFactory,
    ChallengeApproachFactory,
    ChallengeTemplateFactory,
    PropertyFactory,
)
from world.mechanics.models import ChallengeInstance
from world.mechanics.services import get_available_actions
from world.mechanics.types import CapabilitySource
from world.scenes.action_constants import DIFFICULTY_BAND_SHIFT_TENTHS
from world.seeds.checks import seed_check_resolution_tables
from world.traits.factories import ensure_level_ladder


def fake_check_card(rank_gap: int) -> CheckCard:
    """A card with only a gap, for tests that stand a card in for the built one."""
    return CheckCard(
        check_name="<Test check>",
        difficulty_word="<Test word>",
        rank_gap=rank_gap,
        can_kill=False,
        results=[],
        modifiers=[],
    )


def _make_source(  # noqa: PLR0913
    capability_name: str = "fire_control",
    capability_id: int = 1,
    value: int = 10,
    source_type: CapabilitySourceType = CapabilitySourceType.TECHNIQUE,
    source_name: str = "Fireball",
    source_id: int = 1,
    effect_property_ids: list[int] | None = None,
) -> CapabilitySource:
    """Helper to build a CapabilitySource for tests."""
    return CapabilitySource(
        capability_name=capability_name,
        capability_id=capability_id,
        value=value,
        source_type=source_type,
        source_name=source_name,
        source_id=source_id,
        effect_property_ids=effect_property_ids or [],
    )


class ActionGenerationTests(TestCase):
    """Tests for get_available_actions."""

    @classmethod
    def setUpTestData(cls) -> None:
        ensure_level_ladder()
        cls.character = ObjectDBFactory(db_key="ActionChar")
        cls.location = ObjectDBFactory(db_key="ActionRoom")

        cls.capability = CapabilityTypeFactory(name="fire_control_ag")
        cls.prop_flammable = PropertyFactory(name="flammable_ag")
        cls.application = ApplicationFactory(
            name="Burn",
            capability=cls.capability,
            target_property=cls.prop_flammable,
        )

        cls.template = ChallengeTemplateFactory(
            name="Wooden Door",
            severity_level=0,
        )
        cls.template.properties.add(cls.prop_flammable)

        cls.approach = ChallengeApproachFactory(
            challenge_template=cls.template,
            application=cls.application,
            display_name="Burn it down",
            custom_description="Set the door on fire",
        )

        cls.challenge_instance = ChallengeInstance.objects.create(
            template=cls.template,
            location=cls.location,
            target_object=cls.location,
            is_active=True,
            is_revealed=True,
        )

    @patch(
        "world.mechanics.services.describe_challenge_check",
        autospec=True,
        return_value=fake_check_card(1),
    )
    def test_matching_action(self, _mock: object) -> None:  # noqa: PT019
        """Character with matching capability sees an Action."""
        source = _make_source(
            capability_name="fire_control_ag",
            capability_id=self.capability.id,
            value=10,
        )
        actions = get_available_actions(self.character, self.location, capability_sources=[source])
        assert len(actions) == 1

        action = actions[0]
        assert action.application_name == "Burn"
        assert action.challenge_name == "Wooden Door"
        assert action.display_name == "Burn it down"
        assert action.challenge_instance_id == self.challenge_instance.id

    def test_the_card_reflects_the_gm_band_shift(self) -> None:
        """The player-facing card reads effective_severity, not template.severity.

        A GM's setback must be visible BEFORE the player commits (#2865) — showing
        the unshifted band and then rolling against the shifted one is a
        risk-transparency lie, and risk transparency is a stated design principle
        of the challenge system.
        """
        seed_check_resolution_tables()
        character = CharacterFactory(db_key="ShiftChar")
        source = _make_source(
            capability_name="fire_control_ag",
            capability_id=self.capability.id,
            value=10,
            source_type=CapabilitySourceType.TRAIT,
        )
        (plain,) = get_available_actions(character, self.location, capability_sources=[source])

        self.challenge_instance.severity_adjustment_tenths = DIFFICULTY_BAND_SHIFT_TENTHS
        self.challenge_instance.adjustment_reason = "braced from the far side"
        self.challenge_instance.save()
        self.addCleanup(self._clear_adjustment)
        (shifted,) = get_available_actions(character, self.location, capability_sources=[source])

        # The template is level 0; the shift is three levels' width, so the card the
        # player reads before committing is harder than the unshifted one.
        assert shifted.check_card.rank_gap < plain.check_card.rank_gap

    def _clear_adjustment(self) -> None:
        self.challenge_instance.severity_adjustment_tenths = 0
        self.challenge_instance.adjustment_reason = ""
        self.challenge_instance.save()

    def test_no_matching_capability(self) -> None:
        """Character without matching capability sees no Actions."""
        source = _make_source(
            capability_name="ice_control",
            capability_id=9999,
            value=10,
        )
        actions = get_available_actions(self.character, self.location, capability_sources=[source])
        assert len(actions) == 0

    @patch(
        "world.mechanics.services.describe_challenge_check",
        autospec=True,
        return_value=fake_check_card(-8),
    )
    def test_impossible_difficulty_listed_and_labelled(self, _mock_diff: object) -> None:  # noqa: PT019
        """Actions at IMPOSSIBLE difficulty stay listed, labelled Impossible (#4593)."""
        source = _make_source(
            capability_name="fire_control_ag",
            capability_id=self.capability.id,
            value=10,
        )
        actions = get_available_actions(self.character, self.location, capability_sources=[source])
        assert len(actions) == 1
        assert actions[0].check_card.rank_gap == -8

    @patch(
        "world.mechanics.services.describe_challenge_check",
        autospec=True,
        return_value=fake_check_card(1),
    )
    def test_unrevealed_challenge_hidden(self, _mock: object) -> None:  # noqa: PT019
        """Unrevealed challenge produces no Actions."""
        hidden_ci = ChallengeInstance.objects.create(
            template=self.template,
            location=self.location,
            target_object=self.location,
            is_active=True,
            is_revealed=False,
        )
        source = _make_source(
            capability_name="fire_control_ag",
            capability_id=self.capability.id,
            value=10,
        )
        actions = get_available_actions(self.character, self.location, capability_sources=[source])
        # Should only match the revealed instance, not the hidden one
        matching = [a for a in actions if a.challenge_instance_id == hidden_ci.id]
        assert len(matching) == 0


class EffectPropertyFilterTests(TestCase):
    """Tests that required_effect_property filtering works correctly."""

    @classmethod
    def setUpTestData(cls) -> None:
        ensure_level_ladder()
        cls.character = ObjectDBFactory(db_key="EffectChar")
        cls.location = ObjectDBFactory(db_key="EffectRoom")

        cls.prop_flammable = PropertyFactory(name="flammable_epf")
        cls.prop_fire = PropertyFactory(name="fire_effect_epf")
        cls.capability = CapabilityTypeFactory(name="elemental_control_epf")

        cls.application = ApplicationFactory(
            name="Fire Blast EPF",
            capability=cls.capability,
            target_property=cls.prop_flammable,
            required_effect_property=cls.prop_fire,
        )

        cls.template = ChallengeTemplateFactory(
            name="Wooden Wall EPF",
            severity_level=0,
        )
        cls.template.properties.add(cls.prop_flammable)

        cls.approach = ChallengeApproachFactory(
            challenge_template=cls.template,
            application=cls.application,
            display_name="Fire Blast EPF",
        )

        cls.challenge_instance = ChallengeInstance.objects.create(
            template=cls.template,
            location=cls.location,
            target_object=cls.location,
            is_active=True,
            is_revealed=True,
        )

    def test_source_without_effect_property_excluded(self) -> None:
        """Source missing required_effect_property produces no action."""
        source = _make_source(
            capability_name="elemental_control_epf",
            capability_id=self.capability.id,
            value=10,
            effect_property_ids=[],
        )
        actions = get_available_actions(self.character, self.location, capability_sources=[source])
        assert len(actions) == 0

    @patch(
        "world.mechanics.services.describe_challenge_check",
        autospec=True,
        return_value=fake_check_card(1),
    )
    def test_source_with_effect_property_included(self, _mock: object) -> None:  # noqa: PT019
        """Source with required_effect_property produces an action."""
        source = _make_source(
            capability_name="elemental_control_epf",
            capability_id=self.capability.id,
            value=10,
            effect_property_ids=[self.prop_fire.id],
        )
        actions = get_available_actions(self.character, self.location, capability_sources=[source])
        assert len(actions) == 1
        assert actions[0].application_name == "Fire Blast EPF"


class ChallengeCheckCardTests(TestCase):
    """Tests for the check card an available action carries."""

    @classmethod
    def setUpTestData(cls) -> None:
        ensure_level_ladder()
        cls.character = ObjectDBFactory(db_key="DiffChar")
        cls.location = ObjectDBFactory(db_key="DiffRoom")

        cls.capability = CapabilityTypeFactory(name="diff_check_cap")
        cls.prop = PropertyFactory(name="diff_check_prop")
        cls.application = ApplicationFactory(
            name="DiffAction",
            capability=cls.capability,
            target_property=cls.prop,
        )
        cls.template = ChallengeTemplateFactory(name="DiffChallenge", severity_level=0)
        cls.template.properties.add(cls.prop)

        cls.approach = ChallengeApproachFactory(
            challenge_template=cls.template,
            application=cls.application,
            display_name="DiffApproach",
        )
        cls.challenge_instance = ChallengeInstance.objects.create(
            template=cls.template,
            location=cls.location,
            target_object=cls.location,
            is_active=True,
            is_revealed=True,
        )

    @patch(
        "world.mechanics.services.describe_challenge_check",
        autospec=True,
        return_value=fake_check_card(-1),
    )
    def test_action_has_difficulty_from_check_pipeline(self, _mock: object) -> None:  # noqa: PT019
        """The check card on actions comes from the check pipeline."""
        source = _make_source(
            capability_name="diff_check_cap",
            capability_id=self.capability.id,
            value=10,
        )
        actions = get_available_actions(self.character, self.location, capability_sources=[source])
        assert len(actions) == 1
        assert actions[0].check_card.rank_gap == -1

    @patch(
        "world.mechanics.services.describe_challenge_check",
        autospec=True,
        return_value=fake_check_card(-8),
    )
    def test_impossible_listed(self, _mock: object) -> None:  # noqa: PT019
        """IMPOSSIBLE difficulty keeps the action in the results, labelled (#4593)."""
        source = _make_source(
            capability_name="diff_check_cap",
            capability_id=self.capability.id,
            value=10,
        )
        actions = get_available_actions(self.character, self.location, capability_sources=[source])
        assert len(actions) == 1
        assert actions[0].check_card.rank_gap == -8


class ImpossibleApproachListedTests(TestCase):
    """A real seven-rank gap is listed labelled Impossible, not dropped (#4593)."""

    @classmethod
    def setUpTestData(cls) -> None:
        ensure_level_ladder()
        seed_check_resolution_tables()
        cls.character = CharacterFactory(db_key="GapChar")
        cls.location = ObjectDBFactory(db_key="GapRoom")
        cls.capability = CapabilityTypeFactory(name="gap_cap")
        cls.sources = [
            _make_source(
                capability_name="gap_cap",
                capability_id=cls.capability.id,
                value=10,
                source_type=CapabilitySourceType.TRAIT,
            )
        ]
        # Severity is a level read as its baseline; the character carries none, so level 24
        # (202 points) is far up the ladder and level 30 (250) farther, and level 2 (26) is two
        # ranks up.
        for severity in (2, 24, 30):
            prop = PropertyFactory(name=f"gap_prop_{severity}")
            app = ApplicationFactory(
                name=f"Gap {severity}", capability=cls.capability, target_property=prop
            )
            template = ChallengeTemplateFactory(
                name=f"Gap door {severity}", severity_level=severity
            )
            template.properties.add(prop)
            ChallengeApproachFactory(challenge_template=template, application=app)
            ChallengeInstance.objects.create(
                template=template,
                location=cls.location,
                target_object=cls.location,
                is_active=True,
                is_revealed=True,
            )

    def test_deep_gaps_are_listed_labelled_impossible(self) -> None:
        actions = get_available_actions(
            self.character, self.location, capability_sources=self.sources
        )
        gaps = {a.challenge_name: a.check_card.rank_gap for a in actions}
        assert gaps == {"Gap door 2": -1, "Gap door 24": -8, "Gap door 30": -8}


class TechniqueMarksReachApproachTests(TestCase):
    """A technique reaches an approach that needs a mark by its own marks only (#5066)."""

    @classmethod
    def setUpTestData(cls) -> None:
        from world.character_sheets.factories import CharacterSheetFactory
        from world.magic.factories import (
            CharacterTechniqueFactory,
            GiftFactory,
            ResonanceFactory,
            TechniqueCapabilityGrantFactory,
            TechniqueFactory,
        )

        cls.sheet = CharacterSheetFactory()
        cls.location = ObjectDBFactory(db_key="MarksRoom")
        cls.prop_flammable = PropertyFactory(name="flammable_marks")
        cls.prop_fire = PropertyFactory(name="fire_marks")
        cls.capability = CapabilityTypeFactory(name="elemental_control_marks")
        application = ApplicationFactory(
            name="Fire Blast Marks",
            capability=cls.capability,
            target_property=cls.prop_flammable,
            required_effect_property=cls.prop_fire,
        )
        template = ChallengeTemplateFactory(name="Wooden Wall Marks", severity_level=0)
        template.properties.add(cls.prop_flammable)
        ChallengeApproachFactory(
            challenge_template=template, application=application, display_name="Burn it"
        )
        ChallengeInstance.objects.create(
            template=template,
            location=cls.location,
            target_object=cls.location,
            is_active=True,
            is_revealed=True,
        )
        # The gift's resonance carries fire; the technique itself is not marked.
        resonance = ResonanceFactory()
        resonance.properties.add(cls.prop_fire)
        gift = GiftFactory()
        gift.resonances.add(resonance)
        cls.technique = TechniqueFactory(gift=gift, intensity=5)
        TechniqueCapabilityGrantFactory(
            technique=cls.technique, capability=cls.capability, base_value=10
        )
        CharacterTechniqueFactory(character=cls.sheet, technique=cls.technique)

    @patch(
        "world.mechanics.services.describe_challenge_check",
        autospec=True,
        return_value=fake_check_card(1),
    )
    def test_resonance_mark_is_not_enough_and_own_mark_is(self, _mock: object) -> None:  # noqa: PT019
        character = self.sheet.character
        assert get_available_actions(character, self.location) == []
        self.technique.properties.add(self.prop_fire)
        actions = get_available_actions(character, self.location)
        assert [a.application_name for a in actions] == ["Fire Blast Marks"]
