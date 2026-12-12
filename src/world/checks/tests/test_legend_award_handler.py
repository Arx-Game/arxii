"""Tests for the _legend_award effect handler.

The handler builds a claim from where the effect fired and the one Legend seam prices it
(#4599); the authored ``legend_base_value`` is a ceiling, never a payout. An effect that
fires with nothing to price it against (no open contract, no fight, no mission) mints
nothing. The pricing rules themselves live in
``integration_tests/fuzz/test_legend_settlement_properties.py``.
"""

from unittest.mock import patch

from django.test import TestCase, tag

from evennia_extensions.factories import ObjectDBFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.constants import EffectType
from world.checks.factories import ConsequenceEffectFactory, ConsequenceFactory
from world.checks.types import ResolutionContext
from world.classes.factories import CharacterClassFactory, CharacterClassLevelFactory
from world.combat.factories import CombatEncounterFactory, CombatOpponentFactory
from world.covenants.factories import make_engaged_member
from world.mechanics.effect_handlers import apply_all_effects, apply_effect
from world.societies.exceptions import LegendAwardParticipantMissingError
from world.societies.factories import LegendSourceTypeFactory
from world.societies.models import CovenantLegendCredit, LegendEntry, LegendEvent
from world.societies.services import create_legend_event
from world.stories.factories import BeatFactory
from world.traits.factories import CheckOutcomeFactory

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

    def test_creates_legend_event_and_entries(self) -> None:
        """Handler creates 1 LegendEvent and 1 LegendEntry per participant, under the ceiling."""
        consequence = ConsequenceFactory()
        effect = _make_legend_effect(consequence, self.source_type, template="The battle was won.")
        context = self._make_context(participants=[self.persona_a, self.persona_b])

        result = apply_effect(effect, context)

        assert result.applied is True
        assert result.effect_type == EffectType.LEGEND_AWARD
        assert isinstance(result.created_instance, LegendEvent)

        event = result.created_instance
        assert 0 < event.base_value <= 10
        assert event.source_type == self.source_type
        assert LegendEntry.objects.filter(event=event).count() == 2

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

    def test_applied_effect_description_contains_participant_count(self) -> None:
        """Applied description mentions participant count."""
        consequence = ConsequenceFactory()
        effect = _make_legend_effect(consequence, self.source_type, template="Deed done.")

        result = apply_effect(effect, self._make_context(participants=[self.persona_a]))

        assert "1 participant" in result.description

    def test_stealth_approach_threads_concealed_into_the_deed(self) -> None:
        """#1824 — a Stealth mission approach is the 'do it sneakily' declaration."""
        from world.checks.factories import CheckTypeFactory
        from world.mechanics.factories import ChallengeApproachFactory

        stealth_approach = ChallengeApproachFactory(check_type=CheckTypeFactory(name="Stealth"))
        loud_approach = ChallengeApproachFactory(check_type=CheckTypeFactory(name="Oratory"))
        consequence = ConsequenceFactory()
        effect = _make_legend_effect(consequence, self.source_type, template="Done quietly.")

        for approach, expected in ((stealth_approach, True), (loud_approach, False), (None, False)):
            with patch(
                "world.societies.services.create_legend_event", wraps=create_legend_event
            ) as spy:
                apply_effect(
                    effect,
                    self._make_context(participants=[self.persona_a], chosen_approach=approach),
                )
            self.assertEqual(spy.call_args.kwargs.get("concealed"), expected)

    def test_routes_via_apply_all_effects(self) -> None:
        """apply_all_effects routes LEGEND_AWARD through the handler."""
        consequence = ConsequenceFactory()
        _make_legend_effect(consequence, self.source_type, template="Deed via pool.")

        results = apply_all_effects(consequence, self._make_context(participants=[self.persona_a]))

        assert len(results) == 1
        assert results[0].applied is True
        assert results[0].effect_type == EffectType.LEGEND_AWARD

    def test_a_better_roll_never_pays_less(self) -> None:
        """The outcome degree scales the deed up, never down."""
        consequence = ConsequenceFactory()
        effect = _make_legend_effect(consequence, self.source_type, value=100000)
        values = []
        for level in (0, 1, 3, 6):
            tier = CheckOutcomeFactory(name=f"Degree {level}", success_level=level)
            result = apply_effect(
                effect,
                self._make_context(participants=[self.persona_a], outcome_tier=tier),
            )
            values.append(result.created_instance.base_value)
        assert values == sorted(values)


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

    def test_a_beat_with_no_contract_mints_nothing(self) -> None:
        """A beat that never locked a stakes contract has nothing priced against it."""
        consequence = ConsequenceFactory()
        effect = _make_legend_effect(consequence, self.source_type)
        context = ResolutionContext(
            character=self.character, participants=[self.persona], beat=BeatFactory()
        )

        assert apply_effect(effect, context).applied is False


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


class LegendAwardDescriptionFallbackTests(TestCase):
    """Handler selects description via template → beat text → generic fallback chain."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.character = ObjectDBFactory(db_key="DescFallbackChar")
        cls.source_type = LegendSourceTypeFactory()
        cls.persona = _hero()
        cls.encounter = _fight()

    def _make_context(self, beat=None):
        return ResolutionContext(
            character=self.character,
            participants=[self.persona],
            beat=beat,
            encounter=self.encounter,
        )

    def test_explicit_template_wins_over_beat(self) -> None:
        """Non-blank legend_description_template is used as description."""
        consequence = ConsequenceFactory()
        effect = _make_legend_effect(
            consequence, self.source_type, template="She slew the dragon with one blow."
        )
        beat = BeatFactory(player_resolution_text="different text")

        apply_effect(effect, self._make_context(beat=beat))

        event = LegendEvent.objects.order_by("-pk").first()
        assert event is not None
        assert "She slew the dragon with one blow." in event.description

    def test_description_falls_back_to_beat_player_resolution_text(self) -> None:
        """Blank template → use beat.player_resolution_text."""
        consequence = ConsequenceFactory()
        effect = _make_legend_effect(consequence, self.source_type, template="")
        beat = BeatFactory(player_resolution_text="The hero strikes down the dragon.")

        apply_effect(effect, self._make_context(beat=beat))

        event = LegendEvent.objects.order_by("-pk").first()
        assert event is not None
        assert "The hero strikes down the dragon." in event.description

    def test_description_falls_back_to_generic_when_no_beat(self) -> None:
        """Blank template AND beat=None → description = 'Legendary deed'."""
        consequence = ConsequenceFactory()
        effect = _make_legend_effect(consequence, self.source_type, template="")

        apply_effect(effect, self._make_context(beat=None))

        event = LegendEvent.objects.order_by("-pk").first()
        assert event is not None
        assert "Legendary deed" in event.description

    def test_beat_with_blank_resolution_text_falls_back_to_generic(self) -> None:
        """beat present but player_resolution_text is blank → 'Legendary deed'."""
        consequence = ConsequenceFactory()
        effect = _make_legend_effect(consequence, self.source_type, template="")
        beat = BeatFactory(player_resolution_text="")

        apply_effect(effect, self._make_context(beat=beat))

        event = LegendEvent.objects.order_by("-pk").first()
        assert event is not None
        assert "Legendary deed" in event.description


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

    def test_interaction_is_forwarded_to_the_deed(self) -> None:
        """context.interaction reaches the deed: an anchored, public deed carries it."""
        from world.scenes.factories import InteractionFactory

        scene = self._public_scene()
        interaction = InteractionFactory(scene=scene, persona=self.persona)
        consequence = ConsequenceFactory()
        effect = _make_legend_effect(consequence, self.source_type, template="Deed done.")
        context = ResolutionContext(
            character=self.character,
            participants=[self.persona],
            scene=scene,
            interaction=interaction,
            encounter=self.encounter,
        )

        result = apply_effect(effect, context)

        assert result.applied is True
        assert LegendEntry.objects.filter(event=result.created_instance).exists()

    def test_public_crime_tagged_deed_opens_witness_window_through_the_pipeline(self) -> None:
        """The real create_legend_event / _maybe_open_witness_window chain, unmocked,

        opens a WITNESS window when the awarded deed is public, crime-tagged, and
        interaction-anchored. The crime tag comes from the authored seam,
        ConsequenceEffect.crime_kinds (#2987 Task 6): _legend_award passes the
        effect's kinds through the seam, so the deed is born tagged.
        """
        from world.justice.factories import CrimeKindFactory
        from world.justice.models import DeedCrimeTag, WitnessReactionTarget
        from world.scenes.constants import ReactionWindowKind
        from world.scenes.factories import InteractionFactory
        from world.scenes.reaction_models import ReactionWindow

        scene = self._public_scene()
        interaction = InteractionFactory(scene=scene, persona=self.persona)
        consequence = ConsequenceFactory()
        effect = _make_legend_effect(consequence, self.source_type, template="A public crime.")
        theft = CrimeKindFactory(slug="handler-theft", name="Theft")
        effect.crime_kinds.add(theft)
        context = ResolutionContext(
            character=self.character,
            participants=[self.persona],
            scene=scene,
            interaction=interaction,
            encounter=self.encounter,
        )

        result = apply_effect(effect, context)

        entry = LegendEntry.objects.get(event=result.created_instance)
        self.assertTrue(DeedCrimeTag.objects.filter(deed=entry, crime_kind=theft).exists())
        window = ReactionWindow.objects.get(
            interaction=interaction, kind=ReactionWindowKind.WITNESS
        )
        target = WitnessReactionTarget.objects.get(window=window)
        self.assertEqual(target.legend_entry_id, entry.pk)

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
