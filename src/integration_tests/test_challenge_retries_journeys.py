"""Journeys through trying a challenge again (#5350, step 15).

Ysmay and Hobb climb the same face of the Old Quarry. A challenge may be attempted again unless
staff flag its template: "once per scene" refuses a second attempt by the same character in
the same scene, and "once ever" refuses every later one. The limit is each character's own, so
Hobb's first attempt is allowed whatever Ysmay did. A failure on a roll made with a carried
tool can wear the tool (a "wear item" effect), and the tool loses that durability each time.

The scene's "already attempted" state is kept in the room's memory, like a cooldown (owner
ruling on #5350, 2026-12-15); it is forgotten when the scene finishes. Expected values come from
the spec's rulings, never from what the code returns.
"""

from __future__ import annotations

from evennia_extensions.factories import ObjectDBFactory
from integration_tests.test_the_wheel_journeys import _TheQuarryFace
from world.checks.constants import EffectType
from world.checks.factories import ConsequenceEffectFactory
from world.checks.test_helpers import force_check_outcome
from world.conditions.factories import CapabilityTypeFactory
from world.items.factories import (
    ItemCapabilityGrantFactory,
    ItemInstanceFactory,
    ItemTemplateFactory,
)
from world.magic.factories import CharacterAnimaFactory
from world.magic.models import CharacterAnima
from world.mechanics.factories import (
    ApplicationFactory,
    ChallengeApproachFactory,
    ChallengeTemplateFactory,
    PropertyFactory,
)
from world.mechanics.models import (
    ChallengeInstance,
    ChallengeTemplateConsequence,
    CharacterChallengeRecord,
)
from world.narrative.line_cooldowns import CHALLENGE_ATTEMPT

#: What a failed pry wears off the crowbar.
WEAR = 1
#: The crowbar's durability before the first pry: two failed pries break it.
SOUND = 2


class RetryingAChallenge(_TheQuarryFace):
    """The sheer face, climbed again and again by two characters."""

    def setUp(self) -> None:
        super().setUp()
        self.hobb = self.make_player("Hobb", room=self.room)
        self.watch(self.hobb)
        # Spider Step is cast to climb, and Hobb casts it as Ysmay does.
        from world.magic.models import Technique
        from world.scenes.tests.cast_test_helpers import grant_technique

        grant_technique(self.hobb.sheet_data.primary_persona, Technique.objects.get())
        CharacterAnimaFactory(character=self.hobb.sheet_data, current=200, maximum=200)
        # A try that fails leaves the face standing for whoever tries next.
        for link in ChallengeTemplateConsequence.objects.filter(
            challenge_template=self.sheer_face.template
        ):
            link.resolution_type = "personal"
            link.save(update_fields=["resolution_type"])
        ysmay_anima = CharacterAnima.objects.get(character=self.ysmay.sheet_data)
        ysmay_anima.current = ysmay_anima.maximum = 200
        ysmay_anima.save(update_fields=["current", "maximum"])

    def flag(self, **flags: bool) -> None:
        """Staff flag the sheer face's template."""
        template = self.sheer_face.template
        for name, value in flags.items():
            setattr(template, name, value)
        template.save(update_fields=list(flags))

    def attempt(self, character, outcome=None) -> dict:
        """``character`` takes the climb on the very face, the success level forced."""
        outcome = outcome or self.failure
        with self.captureOnCommitCallbacks(execute=True), force_check_outcome(outcome):
            response = self.api(self.account_of(character)).post(
                f"/api/actions/characters/{character.pk}/dispatch/",
                {
                    "ref": {
                        "backend": "challenge",
                        "challenge_instance_id": self.sheer_face.pk,
                        "approach_id": self.sheer_approach.pk,
                    },
                    "kwargs": {},
                },
                format="json",
            )
        return {"status": response.status_code, "body": response.content.decode()}

    def records(self, character) -> int:
        return CharacterChallengeRecord.objects.filter(
            character=character.sheet_data, challenge_instance=self.sheer_face
        ).count()

    def test_with_both_flags_off_a_character_tries_again(self) -> None:
        self.attempt(self.ysmay)
        second = self.attempt(self.ysmay)

        self.assertEqual(second["status"], 200, second["body"])
        self.assertEqual(self.records(self.ysmay), 2)

    def test_once_per_scene_refuses_a_second_attempt_and_the_next_scene_allows_one(self) -> None:
        self.flag(once_per_scene=True)
        self.attempt(self.ysmay)

        second = self.attempt(self.ysmay)

        self.assertNotEqual(second["status"], 200)
        self.assertEqual(self.records(self.ysmay), 1)

        self.scene.finish_scene()

        third = self.attempt(self.ysmay)
        self.assertEqual(third["status"], 200, third["body"])
        self.assertEqual(self.records(self.ysmay), 2)

    def test_once_ever_refuses_every_later_attempt_even_after_the_scene(self) -> None:
        self.flag(once_ever=True)
        self.attempt(self.ysmay)
        self.scene.finish_scene()

        later = self.attempt(self.ysmay)

        self.assertNotEqual(later["status"], 200)
        self.assertEqual(self.records(self.ysmay), 1)

    def test_a_second_character_s_first_attempt_is_allowed_under_each_flag(self) -> None:
        for flags in ({}, {"once_per_scene": True}, {"once_ever": True}):
            with self.subTest(flags=flags):
                CharacterChallengeRecord.objects.all().delete()
                self.room.line_cooldowns.forget_kind(CHALLENGE_ATTEMPT)
                self.flag(**{"once_per_scene": False, "once_ever": False, **flags})
                self.attempt(self.ysmay)

                told = self.attempt(self.hobb)

                self.assertEqual(told["status"], 200, told["body"])
                self.assertEqual(self.records(self.hobb), 1)

    def test_a_failure_wears_the_tool_it_was_made_with(self) -> None:
        prying = CapabilityTypeFactory(name="<Prying>", innate_level_tenths=0)
        crowbar_kind = ItemTemplateFactory(name="<Crowbar>")
        ItemCapabilityGrantFactory(item_template=crowbar_kind, capability=prying, value=5)
        crowbar = ItemInstanceFactory(
            template=crowbar_kind,
            game_object=ObjectDBFactory(db_key="<Crowbar>", location=self.ysmay),
            holder_character_sheet=self.ysmay.sheet_data,
            durability=SOUND,
        )
        template = ChallengeTemplateFactory(name="<Stuck gate>", severity_level=1)
        prop = PropertyFactory(name="<Stuck gate> wood")
        template.properties.add(prop)
        application = ApplicationFactory(
            name="<Pry gate> way", capability=prying, target_property=prop
        )
        row = self.sheer_face.template.challenge_consequences.get(
            consequence__outcome_tier=self.failure
        ).consequence
        wearing = type(row).objects.create(
            outcome_tier=self.failure, label="<Bent bar>", weight=1, character_loss=False
        )
        ConsequenceEffectFactory(
            consequence=wearing,
            effect_type=EffectType.WEAR_ITEM,
            damage_amount=WEAR,
            target="self",
        )
        from world.mechanics.factories import ChallengeTemplateConsequenceFactory

        ChallengeTemplateConsequenceFactory(
            challenge_template=template, consequence=wearing, resolution_type="personal"
        )
        approach = ChallengeApproachFactory(
            challenge_template=template,
            application=application,
            check_type=self.climbing,
            display_name="<Pry the gate>",
            action_template=None,
        )
        gate = ChallengeInstance.objects.create(
            template=template,
            location=self.room,
            target_object=ObjectDBFactory(db_key="<the gate>", location=self.room),
            is_active=True,
            is_revealed=True,
        )

        def pry() -> int:
            with self.captureOnCommitCallbacks(execute=True), force_check_outcome(self.failure):
                return (
                    self.api(self.account_of(self.ysmay))
                    .post(
                        f"/api/actions/characters/{self.ysmay.pk}/dispatch/",
                        {
                            "ref": {
                                "backend": "challenge",
                                "challenge_instance_id": gate.pk,
                                "approach_id": approach.pk,
                            },
                            "kwargs": {},
                        },
                        format="json",
                    )
                    .status_code
                )

        self.assertEqual(pry(), 200)
        crowbar.refresh_from_db()
        self.assertEqual(crowbar.durability, SOUND - WEAR)
        self.assertEqual(pry(), 200)
        crowbar.refresh_from_db()
        self.assertEqual(crowbar.durability, SOUND - 2 * WEAR)
        # Worn to nothing it is still hers, and it opens no approach.
        self.assertIsNone(crowbar.destroyed_at)
        self.assertEqual(crowbar.game_object.location, self.ysmay)
        self.assertEqual(pry(), 400)
