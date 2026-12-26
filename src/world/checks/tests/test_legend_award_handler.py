"""Tests for the _legend_award effect handler.

The handler builds a claim from where the effect fired and the one Legend seam prices it
(#4599); the authored ``legend_base_value`` is a ceiling, never a payout. An effect that
fires with nothing to price it against (no open contract, no fight, no mission) mints
nothing. The rest of the handler's rules live in
``integration_tests/fuzz/test_legend_award_effect_properties.py`` and the pricing rules in
``test_legend_settlement_properties.py`` beside it.
"""

from django.test import TestCase, tag

from evennia_extensions.factories import ObjectDBFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.constants import EffectType
from world.checks.factories import ConsequenceEffectFactory, ConsequenceFactory
from world.checks.types import ResolutionContext
from world.classes.factories import CharacterClassFactory, CharacterClassLevelFactory
from world.combat.factories import CombatEncounterFactory, CombatOpponentFactory
from world.covenants.factories import make_engaged_member
from world.mechanics.effect_handlers import apply_effect
from world.societies.exceptions import LegendAwardParticipantMissingError
from world.societies.factories import LegendSourceTypeFactory
from world.societies.models import CovenantLegendCredit, LegendEntry, LegendEvent

HERO_LEVEL = 5


def _make_legend_effect(consequence, source_type, *, template="", value=10):
    """Helper: create a saved LEGEND_AWARD ConsequenceEffect."""
    return ConsequenceEffectFactory(
        consequence=consequence,
        effect_type=EffectType.LEGEND_AWARD,
        legend_base_value=value,
        legend_source_type=source_type,
        legend_description_template=template,
    )


def _hero(sheet=None):
    """A levelled character's primary persona: a character with no level earns no station."""
    sheet = sheet or CharacterSheetFactory()
    CharacterClassLevelFactory(
        character=sheet, character_class=CharacterClassFactory(), level=HERO_LEVEL
    )
    return sheet.primary_persona


def _fight():
    """An encounter the effect can fire inside: one opponent at the heroes' level."""
    encounter = CombatEncounterFactory(risk_level="extreme")
    CombatOpponentFactory(encounter=encounter, level=HERO_LEVEL)
    return encounter


class LegendAwardHandlerCreateEventTests(TestCase):
    """Fired inside a fight, the handler mints one event and one entry per participant."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.character = ObjectDBFactory(db_key="HandlerTestChar")
        cls.source_type = LegendSourceTypeFactory()
        cls.persona_a = _hero()
        cls.persona_b = _hero()
        cls.encounter = _fight()

    def _make_context(self, participants=None, **extra):
        return ResolutionContext(
            character=self.character,
            participants=participants,
            encounter=self.encounter,
            **extra,
        )

    @tag("regression")
    def test_a_ceiling_is_never_a_floor(self) -> None:
        """Regression for #4599: a large authored value does not pay out flat.

        A fight's Personal stake at Extreme risk prices a few Legend; the authored 5000 only
        ever caps it.
        """
        consequence = ConsequenceFactory()
        effect = _make_legend_effect(consequence, self.source_type, value=5000)

        result = apply_effect(effect, self._make_context(participants=[self.persona_a]))

        assert result.created_instance.base_value < 5000


class LegendAwardNothingToPriceTests(TestCase):
    """An effect with no contract, no fight and no mission mints nothing, and says why."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.character = ObjectDBFactory(db_key="NothingToPriceChar")
        cls.source_type = LegendSourceTypeFactory()
        cls.persona = _hero()

    @tag("regression")
    def test_no_context_mints_nothing(self) -> None:
        """Regression for #4599: the flat authored value no longer pays by itself."""
        consequence = ConsequenceFactory()
        effect = _make_legend_effect(consequence, self.source_type, value=500)
        events_before = LegendEvent.objects.count()

        result = apply_effect(
            effect, ResolutionContext(character=self.character, participants=[self.persona])
        )

        assert result.applied is False
        assert result.skip_reason
        assert LegendEvent.objects.count() == events_before


class LegendAwardHandlerParticipantMissingTests(TestCase):
    """Handler raises LegendAwardParticipantMissingError when context.participants is absent."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.character = ObjectDBFactory(db_key="MissingParticipantChar")
        cls.source_type = LegendSourceTypeFactory()

    def test_none_participants_raises_error(self) -> None:
        """context.participants=None raises LegendAwardParticipantMissingError."""
        consequence = ConsequenceFactory()
        effect = _make_legend_effect(consequence, self.source_type)
        context = ResolutionContext(character=self.character, participants=None)

        with self.assertRaises(LegendAwardParticipantMissingError):
            apply_effect(effect, context)

    def test_empty_participants_raises_error(self) -> None:
        """context.participants=[] raises LegendAwardParticipantMissingError."""
        consequence = ConsequenceFactory()
        effect = _make_legend_effect(consequence, self.source_type)
        context = ResolutionContext(character=self.character, participants=[])

        with self.assertRaises(LegendAwardParticipantMissingError):
            apply_effect(effect, context)


@tag("postgres")
class LegendAwardHandlerCovenantFanOutTests(TestCase):
    """Covenant fan-out: create_legend_event credits engaged covenant memberships.

    PG-only: queries ``societies_covenantlegendsummary`` (a materialized view).
    On the SQLite inner-loop tier the view doesn't exist; this class is skipped.
    """

    def test_covenant_credit_fans_out_for_engaged_member(self) -> None:
        """A persona with an engaged covenant membership gets a CovenantLegendCredit row."""
        # make_engaged_member creates CharacterSheet + Covenant + engaged CCR in one call.
        membership = make_engaged_member()
        sheet = membership.character_sheet
        persona = _hero(sheet)

        character = ObjectDBFactory(db_key="FanOutChar")
        source_type = LegendSourceTypeFactory()
        consequence = ConsequenceFactory()
        effect = _make_legend_effect(consequence, source_type, template="Fan-out deed.")
        context = ResolutionContext(
            character=character,
            participants=[persona],
            encounter=_fight(),
        )

        apply_effect(effect, context)

        # The LegendEntry for this persona should have a credit for the engaged covenant.
        entry = LegendEntry.objects.filter(persona=persona).first()
        assert entry is not None, "LegendEntry was not created for the participant"
        credit_count = CovenantLegendCredit.objects.filter(
            entry=entry, covenant=membership.covenant
        ).count()
        assert credit_count == 1, (
            f"Expected 1 CovenantLegendCredit for the engaged covenant, got {credit_count}"
        )


class LegendAwardHandlerWitnessWindowTests(TestCase):
    """#2987 fix round 1: context.interaction threads through _legend_award into

    create_legend_event, and a public, crime-tagged, interaction-anchored deed
    opens a WITNESS reaction window. This is the real production seam combat
    wires: world.combat.services._apply_aftermath_rules sets
    ResolutionContext.interaction to the encounter's OUTCOME interaction before
    apply_resolution dispatches into this same handler.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        cls.character = ObjectDBFactory(db_key="WitnessWindowChar")
        cls.source_type = LegendSourceTypeFactory()
        cls.persona = _hero()
        cls.encounter = _fight()

    def _public_scene(self):
        from evennia_extensions.factories import RoomProfileFactory
        from world.areas.constants import AreaLevel
        from world.areas.factories import AreaFactory
        from world.scenes.factories import SceneFactory

        area = AreaFactory(level=AreaLevel.KINGDOM)
        profile = RoomProfileFactory(area=area, is_public=True)
        return SceneFactory(location=profile)

    def test_no_interaction_opens_no_window(self) -> None:
        """Same public, crime-tagged award, but context.interaction=None: no window."""
        from world.justice.factories import CrimeKindFactory
        from world.scenes.reaction_models import ReactionWindow

        scene = self._public_scene()
        consequence = ConsequenceFactory()
        effect = _make_legend_effect(consequence, self.source_type, template="No interaction.")
        effect.crime_kinds.add(CrimeKindFactory(slug="handler-no-interaction", name="Theft"))
        context = ResolutionContext(
            character=self.character,
            participants=[self.persona],
            scene=scene,
            interaction=None,
            encounter=self.encounter,
        )

        apply_effect(effect, context)

        self.assertFalse(ReactionWindow.objects.exists())
