"""Fuzz: what the "is trying to" line says, and who is sent it (#5381).

Owner rulings of 2026-12-05 and 2026-12-06. While a scene action waits for its target's
answer the scene reads only that the character is trying it: "'Tehom is trying to
intimidate Ser Aldric' would be correct", with the player's short aim after it
("into leaving with her"). "Whether the check shows at all does depend on whether the pose
is public- like if a seduce is attached to a whisper, only the target is gonna see that."

Two properties, each stated from those rulings and not from the builder's own output:

1. **The line is the act, the target and the aim, and nothing else of the request.**
   Whatever phrase staff wrote and whatever aim the player wrote, a request that also
   carries an effort, a difficulty the target is yet to choose, a result delivery, a goal,
   a like or a struggle and a reverie reads exactly as the same request with none of them.
   The expected sentence is written out here from the four parts a reader may see.
2. **A viewer who cannot see the interaction is never sent the line.** The readers of each
   kind of interaction are a table written here from the ruling: a pose or a say is the
   room's; a whisper is its writer's and its target's; table talk is the table's. A reader
   outside that table is sent neither the row nor, on any row, the line.

The scene, the characters and the template live once in ``setUpTestData`` (a Hypothesis
test's own ``setUp`` runs outside any transaction, so it would leak rows between
examples); each example writes its own interaction and request, rolled back with it.
"""

from __future__ import annotations

from django.urls import reverse
from hypothesis import given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase
from rest_framework.test import APIClient

from actions.factories import ActionTemplateFactory
from evennia_extensions.factories import AccountFactory
from world.fatigue.constants import EffortLevel
from world.goals.factories import CharacterGoalFactory
from world.quirks.constants import QuirkKind
from world.quirks.factories import QuirkFactory
from world.quirks.types import CheckContext
from world.scenes.action_constants import (
    ACTION_AIM_MAX_LENGTH,
    ActionDelivery,
    DifficultyChoice,
)
from world.scenes.action_services import create_action_request
from world.scenes.constants import InteractionMode, ScenePrivacyMode
from world.scenes.factories import PlaceFactory, PlacePresenceFactory, SceneFactory
from world.scenes.interaction_services import create_interaction
from world.scenes.tests.test_persona_display import _played_character

#: Names no generated aim or phrase can spell: the letters below are never drawn.
GOAL_TITLE = "goaltitlezq7"
QUIRK_NAME = "quirknamezq7"

#: Text a player or staff might type: letters, digits, spaces and common marks, on one
#: line. ``z``, ``q`` and ``7`` are left out so the goal's and the quirk's names, and the
#: braces so a placeholder is only ever one this test writes.
_ALPHABET = "abcdefghijklmnoprstuvwxy ABCDEFG,'-;:!?."
plain_text = st.text(alphabet=_ALPHABET, max_size=40)

#: An aim as the player writes it: any one line up to the limit.
aims = st.text(alphabet=_ALPHABET, max_size=ACTION_AIM_MAX_LENGTH).map(str.strip)

#: A phrase as staff write it: words around the target, or blank for the fallback.
phrases = st.one_of(
    st.just(""),
    st.tuples(plain_text, plain_text).map(lambda parts: f"{parts[0]}{{target}}{parts[1]}"),
)

POSE, SAY, WHISPER, TABLE_TALK = "pose", "say", "whisper", "table talk"
ACTOR, TARGET, TABLEMATE, BYSTANDER, NOBODY = "actor", "target", "tablemate", "bystander", "nobody"

#: Who can see each kind of interaction, from the ruling. Everyone named here is signed in;
#: a reader who is not signed in is sent no line whatever they can read.
READERS = {
    POSE: {ACTOR, TARGET, TABLEMATE, BYSTANDER},
    SAY: {ACTOR, TARGET, TABLEMATE, BYSTANDER},
    WHISPER: {ACTOR, TARGET},
    TABLE_TALK: {ACTOR, TARGET, TABLEMATE},
}


class PendingActionLineProperties(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.scene = SceneFactory(privacy_mode=ScenePrivacyMode.PUBLIC)
        cls.template = ActionTemplateFactory(name="Intimidate")
        cls.accounts = {}
        cls.personas = {}
        for who in (ACTOR, TARGET, TABLEMATE, BYSTANDER):
            account = AccountFactory()
            cls.accounts[who] = account
            cls.personas[who] = _played_character(account).character_sheet.primary_persona
        cls.accounts[NOBODY] = None
        actor_sheet = cls.personas[ACTOR].character_sheet
        cls.goal = CharacterGoalFactory(character=actor_sheet, title=GOAL_TITLE)
        cls.quirk = QuirkFactory(character=actor_sheet, kind=QuirkKind.LIKE, name=QUIRK_NAME)
        cls.place = PlaceFactory()
        for who in (ACTOR, TARGET, TABLEMATE):
            PlacePresenceFactory(place=cls.place, persona=cls.personas[who])

    def _write(self, kind: str):
        """The actor's interaction of ``kind``, written the way that kind is recorded."""
        actor, target = self.personas[ACTOR], self.personas[TARGET]
        if kind == WHISPER:
            return create_interaction(  # noqa: UNDELIVERED - a test row, read from the feed
                persona=actor,
                content="a whisper",
                mode=InteractionMode.WHISPER,
                scene=self.scene,
                receivers=[target],
            )
        if kind == TABLE_TALK:
            return create_interaction(  # noqa: UNDELIVERED - a test row, read from the feed
                persona=actor,
                content="table talk",
                mode=InteractionMode.POSE,
                scene=self.scene,
                place=self.place,
            )
        mode = InteractionMode.SAY if kind == SAY else InteractionMode.POSE
        return create_interaction(  # noqa: UNDELIVERED - a test row, read from the feed
            persona=actor, content="a line", mode=mode, scene=self.scene
        )

    def _rows(self, who: str) -> list[dict]:
        client = APIClient()
        client.force_authenticate(user=self.accounts[who])
        return client.get(reverse("interaction-list")).data["results"]

    def _set_phrase(self, phrase: str) -> None:
        self.template.attempt_phrase = phrase
        self.template.save(update_fields=["attempt_phrase"])

    def _expected_line(self, phrase: str, aim: str) -> str:
        """The sentence, written from the four parts a reader may see and nothing else."""
        actor, target = self.personas[ACTOR].name, self.personas[TARGET].name
        act = phrase.replace("{target}", target) if phrase.strip() else f"intimidate {target}"
        body = f"{actor} is trying to {act}"
        if aim:
            body = f"{body} {aim}"
        return body if body.endswith((".", "!", "?")) else f"{body}."

    @settings(max_examples=40, deadline=None)
    @given(
        phrase=phrases,
        aim=aims,
        effort=st.sampled_from([level.value for level in EffortLevel]),
        difficulty=st.sampled_from([choice.value for choice in DifficultyChoice]),
        delivery=st.sampled_from(["", *(choice.value for choice in ActionDelivery)]),
        with_goal=st.booleans(),
        with_quirk=st.booleans(),
        spend_reverie=st.booleans(),
    )
    def test_the_line_carries_the_act_the_target_and_the_aim_and_nothing_else(  # noqa: PLR0913
        self, phrase, aim, effort, difficulty, delivery, with_goal, with_quirk, spend_reverie
    ) -> None:
        self._set_phrase(phrase)
        pose = self._write(POSE)
        context = CheckContext(
            goal=self.goal if with_goal else None,
            quirk=self.quirk if with_quirk else None,
            spend_reverie=spend_reverie,
        )
        # A table-talk result needs the initiator at a place, which the actor is.
        request = create_action_request(
            scene=self.scene,
            initiator_persona=self.personas[ACTOR],
            target_persona=self.personas[TARGET],
            action_key="intimidate",
            effort_level=effort,
            delivery=delivery,
            check_context=context,
            aim=aim,
            source_interaction=pose,
        )
        request.difficulty_choice = difficulty
        request.save(update_fields=["difficulty_choice"])

        row = next(row for row in self._rows(BYSTANDER) if row["id"] == pose.pk)
        (entry,) = row["pending_actions"]
        self.assertEqual(set(entry), {"action_name", "target_name", "line"})
        self.assertEqual(entry["line"], self._expected_line(phrase, aim))
        for hidden in (GOAL_TITLE, QUIRK_NAME):
            self.assertNotIn(hidden, str(entry))

    @settings(max_examples=30, deadline=None)
    @given(
        kind=st.sampled_from([POSE, SAY, WHISPER, TABLE_TALK]),
        phrase=phrases,
        aim=aims,
        delivery=st.sampled_from(["", *(choice.value for choice in ActionDelivery)]),
    )
    def test_a_viewer_who_cannot_see_the_interaction_is_never_sent_the_line(
        self, kind, phrase, aim, delivery
    ) -> None:
        self._set_phrase(phrase)
        other_pose = self._write(POSE)
        interaction = self._write(kind)
        create_action_request(
            scene=self.scene,
            initiator_persona=self.personas[ACTOR],
            target_persona=self.personas[TARGET],
            action_key="intimidate",
            delivery=delivery,
            aim=aim,
            source_interaction=interaction,
        )
        expected = self._expected_line(phrase, aim)

        for who in (ACTOR, TARGET, TABLEMATE, BYSTANDER, NOBODY):
            rows = self._rows(who)
            lines_by_row = {
                row["id"]: [entry["line"] for entry in row["pending_actions"]] for row in rows
            }
            with self.subTest(kind=kind, reader=who):
                if who in READERS[kind]:
                    self.assertEqual(lines_by_row.get(interaction.pk), [expected])
                else:
                    # No row of theirs carries it: not the interaction's, which a reader
                    # outside its audience is never sent, and not any other row.
                    self.assertEqual(lines_by_row.get(interaction.pk, []), [])
                # The line rides the interaction it was sent with and no other row.
                self.assertEqual(lines_by_row.get(other_pose.pk, []), [])
                for row_id, lines in lines_by_row.items():
                    if row_id != interaction.pk:
                        self.assertEqual(lines, [])
