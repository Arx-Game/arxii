"""A pull declared in a scene raises damage and toughness outside a fight (#5350, step 12).

A fight reads a character's committed pulls from its encounter. Outside one, the pull she
declared and paid in the scene is what counts, so a strike at a door in a scene is stronger for
it. The level terms a pull gives are the points its flat bonus paid, at her level's width.

The CHECK ladder is the placeholder one (level 1 is 18 points, each level 8 wider), so a pull
worth 8 points at level 1 is one whole level.
"""

from __future__ import annotations

from decimal import Decimal

from django.utils import timezone

from integration_tests.harness import JourneyCase
from world.checks.constants import LevelTarget
from world.mechanics.level_terms import LevelTermContext, collect_level_terms
from world.scenes.action_models import SceneActionPullDeclaration
from world.scenes.factories import SceneActionRequestFactory, SceneFactory
from world.traits.factories import ensure_level_ladder

#: The points the pull's flat bonus paid when it was charged: one level's width at level 1.
PULL_POINTS = 8


class AScenePullRaisesAStrike(JourneyCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        ensure_level_ladder()
        room = cls.make_room("The Gatehouse")
        cls.character_pk = cls.make_player("Pulling Hand", room=room).pk
        cls.scene_pk = SceneFactory().pk

    def sheet(self):
        from evennia.objects.models import ObjectDB

        return ObjectDB.objects.get(pk=self.character_pk).sheet_data

    def declare(self, *, charged: bool = True):
        from world.scenes.models import Scene

        scene = Scene.objects.get(pk=self.scene_pk)
        request = SceneActionRequestFactory(
            scene=scene, initiator_persona=self.sheet().primary_persona
        )
        return SceneActionPullDeclaration.objects.create(
            request=request,
            tier=1,
            charged_at=timezone.now() if charged else None,
            charged_flat_bonus=PULL_POINTS if charged else None,
        )

    def terms(self, target: str):
        from world.scenes.models import Scene

        context = LevelTermContext(scene=Scene.objects.get(pk=self.scene_pk))
        return collect_level_terms(self.sheet(), target=target, context=context)

    def test_a_paid_pull_reaches_damage_and_toughness(self) -> None:
        self.declare()

        for target in (LevelTarget.DAMAGE, LevelTarget.TOUGHNESS):
            terms = self.terms(target)
            self.assertEqual(len(terms), 1, target)
            self.assertEqual(terms[0].levels, Decimal(1), target)

    def test_no_declared_pull_adds_nothing(self) -> None:
        self.assertEqual(self.terms(LevelTarget.DAMAGE), [])

    def test_a_pull_still_waiting_for_its_answer_adds_nothing_yet(self) -> None:
        self.declare(charged=False)

        self.assertEqual(self.terms(LevelTarget.DAMAGE), [])

    def test_a_pull_declared_in_another_scene_adds_nothing(self) -> None:
        self.declare()
        from world.scenes.models import Scene

        other = SceneFactory()
        context = LevelTermContext(scene=other)
        self.assertNotEqual(other.pk, Scene.objects.get(pk=self.scene_pk).pk)

        self.assertEqual(
            collect_level_terms(self.sheet(), target=LevelTarget.DAMAGE, context=context), []
        )

    def test_inside_a_fight_the_scene_pull_is_not_read(self) -> None:
        from world.combat.factories import CombatEncounterFactory
        from world.scenes.models import Scene

        self.declare()
        context = LevelTermContext(
            encounter=CombatEncounterFactory(), scene=Scene.objects.get(pk=self.scene_pk)
        )

        self.assertEqual(
            collect_level_terms(self.sheet(), target=LevelTarget.DAMAGE, context=context), []
        )

    def test_the_points_that_rode_a_roll_are_not_counted_on_the_roll_again(self) -> None:
        self.declare()

        for target in (LevelTarget.ATTACK, LevelTarget.DEFENSE, LevelTarget.HEALING):
            self.assertEqual(self.terms(target), [], target)
