"""Tests for the ``originated_as_entrance`` marker threaded through the standalone-cast

pipeline (#2183). The first tests verify the flag is stamped onto the PENDING
``SceneActionRequest`` row a risk-gated hostile cast creates (#777), and that it defaults to
False when the caller doesn't pass it. The last verifies the deferred hooks fire when
``resolve_accepted_cast`` resolves an entrance-originated PENDING request. A benign cast
never waits for its target (#5347), so only a hostile one reaches the accept.
"""

from unittest.mock import MagicMock

from django.test import override_settings

from actions.factories import ActionTemplateFactory
from world.combat.constants import RiskLevel
from world.combat.factories import CombatEncounterFactory
from world.combat.models import CombatParticipant, CombatRoundAction
from world.gm.models import GMPrompt
from world.magic.entry_flourish import PendingEntryFlourishOffer
from world.magic.factories import (
    CharacterResonanceFactory,
    ResonanceFactory,
    ensure_dramatic_entrance_content,
)
from world.scenes.action_constants import ActionRequestStatus
from world.scenes.cast_services import request_technique_cast, resolve_accepted_cast
from world.scenes.constants import RoundStatus
from world.scenes.tests.cast_test_helpers import (
    CastScenarioMixin,
    grant_technique,
    make_hostile_castable_technique,
)


def _make_check_mock(success_level: int) -> MagicMock:
    return MagicMock(
        success_level=success_level,
        outcome=None,
        outcome_name="Success" if success_level > 0 else "Failure",
    )


class TestEntranceCastThreading(CastScenarioMixin):
    """originated_as_entrance is threaded from request_technique_cast to the PENDING request."""

    def _risk_gated_cast(self, **kwargs):
        """A hostile cast into a lethal fight its target has not acknowledged: PENDING (#777)."""
        CombatEncounterFactory(
            scene=self.scene,
            room=self.scene.room,
            status=RoundStatus.BETWEEN_ROUNDS,
            risk_level=RiskLevel.LETHAL,
            round_number=1,
        )
        technique = make_hostile_castable_technique()
        grant_technique(self.caster, technique)
        return request_technique_cast(
            scene=self.scene,
            initiator_persona=self.caster,
            target_persona=self.target,
            technique=technique,
            **kwargs,
        )

    def test_risk_gated_pending_request_stamped(self) -> None:
        """A risk-gated hostile cast called with originated_as_entrance=True stamps it."""
        cast = self._risk_gated_cast(originated_as_entrance=True)

        self.assertEqual(cast.request.status, ActionRequestStatus.PENDING)
        self.assertTrue(cast.request.originated_as_entrance)

    def test_default_is_false(self) -> None:
        """Without the kwarg, originated_as_entrance defaults to False."""
        cast = self._risk_gated_cast()

        self.assertEqual(cast.request.status, ActionRequestStatus.PENDING)
        self.assertFalse(cast.request.originated_as_entrance)


@override_settings(SEED_SAMPLE_CONTENT=True)
class TestAcceptedEntranceCastHooks(CastScenarioMixin):
    """resolve_accepted_cast fires the deferred entrance hooks (#2183 Task 5).

    A risk-gated hostile entrance resolves into combat on accept, and its flourish fires
    then. The DramaticMomentType is content-repo-owned (#2698); ``SEED_SAMPLE_CONTENT``
    opts this suite into the sample-seeding path.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        ActionTemplateFactory(name="Entrance", grants_entry_flourish=True)
        # "Grand Entrance" carries no resonance of its own since #2967, and
        # suggestion eligibility no longer filters on a claimed one -- the
        # resonance is resolved at confirm time from the entrance technique.
        cls.moment_type = ensure_dramatic_entrance_content()
        # A claimed resonance, needed for the entry-flourish offer (which skips a
        # character with none). It is deliberately NOT the moment type's: "Grand
        # Entrance" carries no resonance of its own since #2967, and suggestion
        # eligibility no longer filters on a claimed one.
        CharacterResonanceFactory(
            character_sheet=cls.caster.character_sheet,
            resonance=ResonanceFactory(),
        )

    def test_accepted_hostile_entrance_declaration_marked_from_entrance(self) -> None:
        """A #777-gated hostile entrance accept stamps from_entrance on the declaration."""
        encounter = CombatEncounterFactory(
            scene=self.scene,
            room=self.scene.room,
            status=RoundStatus.BETWEEN_ROUNDS,
            risk_level=RiskLevel.LETHAL,
            round_number=1,
        )

        technique = make_hostile_castable_technique()
        grant_technique(self.caster, technique)

        cast = request_technique_cast(
            scene=self.scene,
            initiator_persona=self.caster,
            target_persona=self.target,
            technique=technique,
            originated_as_entrance=True,
        )
        self.assertEqual(cast.request.status, ActionRequestStatus.PENDING)

        result = resolve_accepted_cast(cast.request)

        self.assertIsNone(result)
        caster_participant = CombatParticipant.objects.get(
            encounter=encounter, character_sheet=self.caster.character_sheet
        )
        action = CombatRoundAction.objects.get(
            participant=caster_participant, round_number=encounter.round_number
        )
        self.assertTrue(action.from_entrance)
        self.assertTrue(
            PendingEntryFlourishOffer.objects.filter(
                character_sheet=self.caster.character_sheet
            ).exists()
        )
        self.assertFalse(
            GMPrompt.objects.filter(character_sheet=self.caster.character_sheet).exists()
        )
