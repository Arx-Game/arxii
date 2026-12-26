"""Journeys: what a staff member writes in a day reaches the players (play before the alpha).

Ysmay writes the game while players already wait for it:

- Wren picked a Beginning that had no Upbringing. Ysmay writes one on the Upbringing Builder,
  and Wren's draft has it: the page told her to tell staff, and staff did their part.
- Ysmay asks Wren for a concept and reads the answer on the page she approves from.
- A technique Ysmay wrote lands in a fight, and the room reads that it landed. The help text
  of the two lines says that the game adds the damage after the written words.
"""

from __future__ import annotations

from django.test import tag
from django.urls import reverse

from actions.constants import ActionBackend, ActionTargetType
from actions.factories import ActionTemplateFactory
from actions.player_interface import dispatch_player_action
from actions.types import ActionRef
from evennia_extensions.factories import AccountFactory
from evennia_extensions.models import PlayerData
from integration_tests.harness import JourneyCase
from world.character_creation.factories import BeginningsFactory, CharacterDraftFactory
from world.character_creation.models import CharacterDraft, DraftApplication, OriginTemplate
from world.checks.factories import CheckTypeFactory, CheckTypeTraitFactory
from world.checks.test_helpers import force_every_check_outcome
from world.combat.constants import ActionCategory, ParticipantStatus
from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
)
from world.combat.models import CombatOpponent
from world.combat.services import resolve_round
from world.combat.test_helpers import seed_damage_levels
from world.conditions.factories import ConditionTemplateFactory
from world.contributors.factories import ContentContributorFactory
from world.fatigue.constants import EffortLevel
from world.magic.factories import (
    CharacterAnimaFactory,
    CharacterTechniqueFactory,
    EffectTypeFactory,
    GiftFactory,
    TechniqueAppliedConditionFactory,
    TechniqueDamageProfileFactory,
    TechniqueFactory,
    TechniqueStyleFactory,
)
from world.magic.models import Technique
from world.magic.models.techniques import ConditionTargetKind
from world.scenes.constants import InteractionMode, RoundStatus
from world.scenes.models import Interaction
from world.traits.factories import CheckSystemSetupFactory, StatTraitFactory
from world.traits.models import CheckOutcome
from world.vitals.models import CharacterVitals

NO_ROUTE = "The family paths for this beginning are not set up yet"


class WritingWhilePlayersWait(JourneyCase):
    def setUp(self) -> None:
        super().setUp()
        self.staff = AccountFactory(username="ysmay_staff", is_staff=True, is_superuser=True)
        PlayerData.objects.update_or_create(
            account=self.staff, defaults={"contributor": ContentContributorFactory(name="Ysmay")}
        )
        self.account = AccountFactory(username="wren_waits")

    def _write_upbringing(self, beginning) -> OriginTemplate:
        self.client.force_login(self.staff)
        response = self.client.post(
            f"{reverse('admin_upbringing_builder_new')}?beginning={beginning.pk}",
            {
                "beginning": beginning.pk,
                "name": "Harbor child",
                "frame_narrative": "Raised by the water.",
                "cg_point_cost": 0,
                "parentage": "known",
                "allows_no_family": "on",
                "is_active": "on",
                "sort_order": 0,
                "q-TOTAL_FORMS": 0,
                "q-INITIAL_FORMS": 0,
            },
        )
        self.assertEqual(response.status_code, 302, response.content[:2000])
        return OriginTemplate.objects.get(beginning=beginning)

    def _lineage_errors(self, draft: CharacterDraft) -> list[str]:
        payload = self.api(self.account).get(f"/api/character-creation/drafts/{draft.pk}/").json()
        return payload["stage_errors"][str(CharacterDraft.Stage.LINEAGE)]

    @tag("regression")
    def test_a_draft_that_waited_gets_the_upbringing_staff_write(self) -> None:
        """Regression for a draft that kept "Tell staff" after staff had written the Upbringing."""
        beginning = BeginningsFactory(name="Harbor Folk")
        waiting = CharacterDraftFactory(account=self.account, selected_beginnings=beginning)
        elsewhere = CharacterDraftFactory(selected_beginnings=BeginningsFactory(name="Hill Folk"))
        self.assertIn(NO_ROUTE, self._lineage_errors(waiting))

        upbringing = self._write_upbringing(beginning)

        self.assertNotIn(NO_ROUTE, self._lineage_errors(waiting))
        waiting.refresh_from_db()
        elsewhere.refresh_from_db()
        self.assertEqual(waiting.selected_origin_template, upbringing)
        self.assertIsNone(elsewhere.selected_origin_template)

    @tag("regression")
    def test_staff_read_the_concept_and_quote_they_review(self) -> None:
        """Regression for a review page that left out the concept and the quote."""
        draft = CharacterDraftFactory(
            account=self.account,
            draft_data={"first_name": "Wren", "concept": "A harbor witch.", "quote": "Salt."},
        )
        application = DraftApplication.objects.create(draft=draft)

        summary = (
            self.api(self.staff)
            .get(f"/api/character-creation/applications/{application.pk}/")
            .json()["draft_summary"]
        )

        self.assertEqual(summary["concept"], "A harbor witch.")
        self.assertEqual(summary["quote"], "Salt.")


class AWrittenTechniqueInAFight(JourneyCase):
    """Hobb faces the Hound with techniques staff wrote. Every roll is a Success."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    def setUp(self) -> None:
        super().setUp()
        CheckSystemSetupFactory.create()
        yard = self.make_room("The Yard")
        self.hobb = self.make_player("Hobb", room=yard)
        sheet = self.hobb.sheet_data
        CharacterVitals.objects.create(
            character_sheet=sheet, health=100, max_health=100, base_max_health=100
        )
        CharacterAnimaFactory(character=sheet, current=20, maximum=30)
        self.check_type = CheckTypeFactory()
        CheckTypeTraitFactory(check_type=self.check_type, trait=StatTraitFactory(), weight=1)
        self.encounter = CombatEncounterFactory(
            status=RoundStatus.DECLARING, round_number=1, room=yard
        )
        CombatParticipantFactory(
            encounter=self.encounter, character_sheet=sheet, status=ParticipantStatus.ACTIVE
        )
        self.hound = CombatOpponentFactory(
            encounter=self.encounter, name="Hound", health=200, max_health=200
        )

    def _technique(self, name: str, *, style=None, **fields) -> Technique:
        technique = TechniqueFactory(
            gift=GiftFactory(name="Tide", style=style),
            name=name,
            target_type=ActionTargetType.SINGLE,
            anima_cost=1,
            effect_type=EffectTypeFactory(base_power=10),
            damage_profile=False,
            action_category=ActionCategory.PHYSICAL,
            action_template=ActionTemplateFactory(check_type=self.check_type),
            **fields,
        )
        CharacterTechniqueFactory(character=self.hobb.sheet_data, technique=technique)
        return technique

    def _line(self, technique: Technique, outcome: str = "Success") -> str:
        """Hobb casts at the Hound, the round resolves, and the room reads one line."""
        declared = dispatch_player_action(
            self.hobb,
            ActionRef(
                backend=ActionBackend.COMBAT, technique_id=technique.pk, action_slot="focused"
            ),
            {
                "effort_level": EffortLevel.MEDIUM,
                "focused_opponent_target_id": self.hound.pk,
            },
        )
        self.assertTrue(declared.deferred, declared)
        with force_every_check_outcome(CheckOutcome.objects.get(name=outcome)):
            resolve_round(self.encounter)
        return (
            Interaction.objects.filter(mode=InteractionMode.OUTCOME, content__contains="Hobb")
            .order_by("-pk")
            .first()
            .content
        )

    def _holding_technique(self, **fields) -> Technique:
        technique = self._technique("Undertow", **fields)
        TechniqueAppliedConditionFactory(
            technique=technique,
            condition=ConditionTemplateFactory(name="Brinebound"),
            target_kind=ConditionTargetKind.ENEMY,
        )
        return technique

    @tag("regression")
    def test_a_technique_that_deals_no_damage_lands(self) -> None:
        """Regression for a successful cast that laid its condition and read as a miss."""
        line = self._line(self._holding_technique())

        self.assertEqual(line, "Hobb’s Undertow lands on Hound.")

    @tag("regression")
    def test_whoever_cannot_tell_who_cast_does_not_read_a_miss(self) -> None:
        """Regression for the line of a hidden caster, which told the same success as a miss."""
        self.make_player("Mira", room=self.encounter.room)
        technique = self._holding_technique(
            style=TechniqueStyleFactory(name="Veiled", cast_concealment=3)
        )

        self._line(technique)

        lines = Interaction.objects.filter(mode=InteractionMode.OUTCOME)
        self.assertCountEqual(
            lines.values_list("content", flat=True),
            ["Hobb’s Undertow lands on Hound.", "Something takes hold of Hound."],
        )

    def test_a_technique_that_deals_no_damage_can_still_miss(self) -> None:
        line = self._line(self._holding_technique(), outcome="Failure")

        self.assertEqual(line, "Hobb’s Undertow misses Hound.")

    @tag("regression")
    def test_a_written_line_that_ends_in_a_full_stop_reads_as_one_sentence(self) -> None:
        """Regression for "breaks a wave over Hound. for 12 damage"."""
        technique = self._technique(
            "Breaker",
            hit_narration="{actor} breaks a wave over {target}.",
            miss_narration="The wave {actor} calls falls short of {target}.",
        )
        TechniqueDamageProfileFactory(
            technique=technique, damage_type=None, minimum_success_level=1
        )

        line = self._line(technique)

        lost = 200 - CombatOpponent.objects.get(pk=self.hound.pk).health
        self.assertGreater(lost, 0)
        self.assertEqual(line, f"Hobb breaks a wave over Hound for {lost} damage.")
