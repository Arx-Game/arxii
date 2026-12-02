"""End-to-end thread perk cast journey test (#1582, #4458).

Full journey: give the character a Motif facet, weave a TECHNIQUE thread, hold a thread perk
on it, cast via request_technique_cast and assert:

  (a) the perk's cosmetic snippet appears in the cast pose Interaction;
  (b) the perk's mechanical effect applies: flat_intensity_delta folds into the cast, and the
      perk's condition lands on the caster (PG-only; @tag("postgres")).

SQLite fast tier: (a), (b-intensity). @tag("postgres"): (b-condition), because
get_active_conditions uses DISTINCT ON.
"""

from unittest.mock import MagicMock, patch

from django.test.utils import tag

from actions.constants import ResolutionPhase
from actions.types import PendingActionResolution, StepResult
from world.conditions.factories import ConditionTemplateFactory
from world.conditions.services import get_active_conditions
from world.magic.constants import TargetKind
from world.magic.factories import (
    FacetFactory,
    MotifFactory,
    MotifResonanceAssociationFactory,
    MotifResonanceFactory,
    ResonanceFactory,
    ThreadPerkAppliedConditionFactory,
    ThreadPerkFactory,
    ThreadPerkHoldingFactory,
)
from world.magic.models import Thread
from world.magic.models.techniques import ConditionTargetKind
from world.scenes.cast_services import request_technique_cast
from world.scenes.tests.cast_test_helpers import (
    CastScenarioMixin,
    grant_technique,
    make_benign_castable_technique,
)

# ---------------------------------------------------------------------------
# Helper: deterministic cast-resolution mock
# ---------------------------------------------------------------------------


def _deterministic_success() -> PendingActionResolution:
    """Build a PendingActionResolution with success_level=1 for cast mocking.

    Mirrors the helper in test_perk_cast.py so the PG condition-landing test
    drives through a confirmed successful resolution.
    """
    check_result = MagicMock()
    check_result.success_level = 1
    check_result.outcome_name = "Success"
    check_result.outcome = None
    main_result = StepResult(step_label="main", check_result=check_result, consequence_id=None)
    return PendingActionResolution(
        template_id=1,
        character_id=1,
        target_difficulty=10,
        resolution_context_data={"character_id": 1, "challenge_instance_id": None},
        current_phase=ResolutionPhase.COMPLETE,
        main_result=main_result,
    )


# ---------------------------------------------------------------------------
# Shared base: fixture builder
# ---------------------------------------------------------------------------


class _PerkCastE2EBase(CastScenarioMixin):
    """Fixture infrastructure shared across the E2E test classes.

    Each test method calls ``_build_perk_fixture()`` to create the full Motif +
    TECHNIQUE-thread + held-perk graph from scratch.
    """

    def _build_perk_fixture(
        self,
        *,
        narrative_snippet: str = "silver threads shimmer through the strike",
        flat_intensity_delta: int = 5,
        add_condition: bool = True,
    ):
        """Create the full technique-with-a-held-perk fixture.

        Sets up (in order):
          1. A benign castable technique, granted to the caster.
          2. A Motif on the caster's CharacterSheet with one Resonance, one
             Facet, and a MotifResonanceAssociation binding them.
          3. A TECHNIQUE-kind Thread for the technique.
          4. A thread perk gated on that Facet, held on the thread, with an optional
             SELF-targeting applied condition.

        Args:
            narrative_snippet: Prose appended to the cast-outcome narration.
            flat_intensity_delta: Power bonus forwarded as power_intensity_bonus.
            add_condition: When True, attaches a SELF-targeting applied condition.

        Returns:
            (technique, thread, perk, condition_or_None, facet, resonance)
        """
        technique = make_benign_castable_technique()
        grant_technique(self.caster, technique)
        sheet = self.caster.character_sheet

        motif = MotifFactory(character=sheet)
        resonance = ResonanceFactory()
        facet = FacetFactory(name="MotifE2EFacet")
        motif_res = MotifResonanceFactory(motif=motif, resonance=resonance)
        MotifResonanceAssociationFactory(motif_resonance=motif_res, facet=facet)

        thread = Thread.objects.create(
            owner=sheet,
            resonance=resonance,
            target_kind=TargetKind.TECHNIQUE,
            target_technique=technique,
            level=30,
        )
        perk = ThreadPerkFactory(
            name="E2E Cast Perk",
            required_facet=facet,
            flat_intensity_delta=flat_intensity_delta,
            narrative_snippet=narrative_snippet,
        )

        condition = None
        if add_condition:
            condition = ConditionTemplateFactory(name="PerkE2EMark", can_be_dispelled=True)
            ThreadPerkAppliedConditionFactory(
                perk=perk,
                condition=condition,
                target_kind=ConditionTargetKind.SELF,
                minimum_success_level=0,
                base_severity=1,
                stack_count=1,
            )
        ThreadPerkHoldingFactory(thread=thread, perk=perk)
        sheet.character.threads.invalidate()
        return technique, thread, perk, condition, facet, resonance


# ---------------------------------------------------------------------------
# (a) + (b-intensity): cast narration + intensity delta — SQLite fast tier
# ---------------------------------------------------------------------------


class PerkCastE2ECastTests(_PerkCastE2EBase):
    """Cast-path journey: snippet in pose, intensity delta folds in — SQLite fast tier (#1582)."""

    def test_perk_cast_includes_narrative_snippet_in_outcome_pose(self):
        """(a) The cast outcome pose contains the perk's narrative_snippet."""
        technique, _thread, _perk, _cond, _facet, _res = self._build_perk_fixture(
            narrative_snippet="silver threads shimmer through the strike",
            add_condition=False,
        )

        cast = request_technique_cast(
            scene=self.scene,
            initiator_persona=self.caster,
            technique=technique,
        )

        self.assertIsNotNone(cast.outcome_interaction, "The cast must produce an outcome pose.")
        self.assertIn(
            "silver threads shimmer through the strike",
            cast.outcome_interaction.content,
            "The held perk's narrative_snippet must appear in the outcome pose.",
        )

    def test_cast_without_a_perk_has_no_perk_snippet_in_outcome_pose(self):
        """A cast with no held perk does not include a perk snippet in the outcome pose."""
        technique = make_benign_castable_technique()
        grant_technique(self.caster, technique)

        cast = request_technique_cast(
            scene=self.scene,
            initiator_persona=self.caster,
            technique=technique,
        )

        self.assertIsNotNone(cast.outcome_interaction)
        self.assertNotIn(
            "silver threads shimmer through the strike",
            cast.outcome_interaction.content,
            "A cast with no held perk must not contain a perk snippet.",
        )

    def test_perk_cast_flat_intensity_delta_folds_into_power_intensity_bonus(self):
        """(b) The perk's flat_intensity_delta is forwarded as power_intensity_bonus."""
        technique, _thread, _perk, _cond, _facet, _res = self._build_perk_fixture(
            flat_intensity_delta=7,
            add_condition=False,
        )

        with patch("world.magic.services.use_technique") as mock_use:
            # Returning confirmed=False halts the cast before resolution — enough to
            # capture the call kwargs without needing a full resolution pipeline.
            mock_use.return_value = MagicMock(confirmed=False, resolution_result=None)
            request_technique_cast(
                scene=self.scene,
                initiator_persona=self.caster,
                technique=technique,
            )

        self.assertTrue(mock_use.called, "use_technique must be called during the cast.")
        self.assertEqual(
            mock_use.call_args.kwargs["power_intensity_bonus"],
            7,
            "The perk's flat_intensity_delta must be forwarded as power_intensity_bonus=7.",
        )


# ---------------------------------------------------------------------------
# (b-condition): condition lands on cast — @tag("postgres")
# ---------------------------------------------------------------------------


@tag("postgres")
class PerkCastE2EConditionLandingTests(_PerkCastE2EBase):
    """(b) The held perk's applied condition lands on the caster after a successful cast.

    @tag("postgres"): get_active_conditions uses DISTINCT ON, which is PG-only.
    The 29 DISTINCT-ON failures in magic/vitals/mechanics (pre-existing) are unrelated.
    """

    @patch("world.scenes.cast_services.start_action_resolution")
    def test_perk_condition_lands_on_cast(self, mock_resolve):
        """The SELF-targeting condition row lands on the caster after a forced-success cast."""
        mock_resolve.return_value = _deterministic_success()

        technique, _thread, _perk, condition, _facet, _res = self._build_perk_fixture()

        caster_obj = self.caster.character_sheet.character
        self.assertFalse(
            get_active_conditions(caster_obj, condition=condition).exists(),
            "Precondition: the caster must not carry the perk condition before casting.",
        )

        cast = request_technique_cast(
            scene=self.scene,
            initiator_persona=self.caster,
            technique=technique,
        )

        self.assertIsNotNone(cast.outcome_interaction, "The cast must produce an outcome pose.")
        self.assertTrue(
            get_active_conditions(caster_obj, condition=condition).exists(),
            "The perk's SELF condition must land on the caster after a successful cast.",
        )
