"""Journeys through ``relationship`` (#3657, tranche 10).

Ysmay records her own side of a tie with Hobb and reads it back. Each journey
types what a player types through the command handler and asserts what she was
told and what the rows hold. No consent gate: a tie describes her side only
(ADR-0024).
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from evennia.utils.create import create_object

from integration_tests.harness import JourneyCase
from typeclasses.companions import CompanionObject
from world.action_points.models import ActionPointPool
from world.character_sheets.factories import CharacterSheetFactory
from world.companions.factories import CompanionFactory
from world.journals.factories import JournalEntryFactory, PraiseFactory
from world.progression.factories import ExperiencePointsDataFactory
from world.relationships.constants import DepthSource, LabelAwareness
from world.relationships.factories import (
    RelationshipConditionFactory,
    RelationshipTierFactory,
    RelationshipTypeFactory,
)
from world.relationships.models import (
    CharacterRelationship,
    RelationshipBump,
    RelationshipDepthTransaction,
    RelationshipLabel,
    TemporaryRelationshipCondition,
)
from world.relationships.services import (
    add_relationship_condition,
    get_or_create_side,
    process_weekly_relationship_allocations,
)
from world.scenes.constants import ReactionValence
from world.scenes.models import Interaction, ReactionEmoji
from world.seeds.social_relationships import VERY_ATTRACTED_CONDITION_NAME

TIES = "/api/relationships/relationships/"


class KeepingTies(JourneyCase):
    """Ysmay names what Hobb is to her, changes her mind, and tells the world (or not)."""

    def setUp(self) -> None:
        super().setUp()
        self.lantern = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.lantern)
        self.hobb = self.make_player("Hobb", room=self.lantern)
        self.friend = RelationshipTypeFactory(name="Friend")
        self.lover = RelationshipTypeFactory(name="Lover")

    def her_side(self) -> CharacterRelationship:
        return CharacterRelationship.objects.get(
            source=self.ysmay.sheet_data, target=self.hobb.sheet_data
        )

    def open_labels(self) -> list[RelationshipLabel]:
        return list(RelationshipLabel.objects.filter(ended_at__isnull=True).order_by("pk"))

    def test_a_label_is_declared_shifted_revealed_and_ended(self) -> None:
        self.assertIn(
            "You have recorded no relationships.", self.telnet(self.ysmay, "relationship")
        )
        self.assertIn(
            "Friend declared toward Hobb.", self.telnet(self.ysmay, "rel declare Hobb=Friend")
        )
        (label,) = self.open_labels()
        self.assertEqual(label.awareness, LabelAwareness.PRIVATE)
        self.assertEqual(label.relationship.source_id, self.ysmay.sheet_data.pk)
        self.assertEqual(label.relationship.target_id, self.hobb.sheet_data.pk)

        # The list and the detail read her side back; the detail adds the gauges.
        listed = self.telnet(self.ysmay, "relationship list")
        self.assertIn("Hobb: Friend (private) | depth", listed)
        self.assertIn("| tier", listed)
        shown = self.telnet(self.ysmay, "relationship show Hobb")
        self.assertIn("Hobb: Friend (private)", shown)
        self.assertIn("ap this week 0", shown)
        self.assertIn("Hobb:", self.telnet(self.ysmay, f"relationship show #{self.her_side().pk}"))
        self.assertIn("relationship show <who>", self.telnet(self.ysmay, "relationship show"))
        self.make_player("Bram", room=self.lantern)
        self.assertIn(
            "No relationship with 'Bram' found.", self.telnet(self.ysmay, "relationship show Bram")
        )

        # Made known, never hidden again.
        self.assertIn(
            "Friend is now public.",
            self.telnet(self.ysmay, "relationship reveal Hobb=Friend awareness=public"),
        )
        self.assertIn(
            "A label can be made known, never hidden again.",
            self.telnet(self.ysmay, "relationship reveal Hobb=Friend awareness=private"),
        )
        self.assertIn("Hobb: Friend | depth", self.telnet(self.ysmay, "relationship"))

        self.assertIn(
            "That label is already declared.",
            self.telnet(self.ysmay, "relationship declare Hobb=Friend"),
        )
        self.assertIn(
            "Choose a different label to change to.",
            self.telnet(self.ysmay, "relationship shift Hobb=Friend to=Friend"),
        )
        # A shift ends the old label and opens the new one, as well known as the old one was,
        # with the note kept.
        self.assertIn(
            "Friend becomes Lover.",
            self.telnet(self.ysmay, "relationship shift Hobb=Friend to=Lover note=at the gate"),
        )
        (label,) = self.open_labels()
        self.assertEqual(label.type_id, self.lover.pk)
        self.assertEqual(label.note, "at the gate")
        self.assertEqual(label.awareness, LabelAwareness.PUBLIC)
        self.assertEqual(label.replaced.type_id, self.friend.pk)
        self.assertFalse(RelationshipLabel.objects.filter(ended_at__isnull=True, type=self.friend))
        self.assertIn(
            "You have not declared Friend toward them.",
            self.telnet(self.ysmay, "relationship shift Hobb=Friend to=Lover"),
        )
        self.assertIn("Lover ended.", self.telnet(self.ysmay, "relationship end Hobb=Lover"))
        self.assertEqual(self.open_labels(), [])
        self.assertIn("Lover (former)", self.telnet(self.ysmay, "relationship"))

    def web_write(self, verb: str, **body: Any) -> Any:
        """Ysmay's tie panel posts one change."""
        return self.api(self.account_of(self.ysmay)).post(f"{TIES}{verb}/", body, format="json")

    def assert_web_refuses(self, message: str, verb: str, **body: Any) -> None:
        refused = self.web_write(verb, **body)
        self.assertEqual(refused.status_code, 400, refused.data)
        self.assertEqual(refused.data, {"success": False, "message": message, "data": {}})

    def test_an_ended_label_is_past_changing(self) -> None:
        """The typed line no longer finds it. The web still names it by its number."""
        self.telnet(self.ysmay, "relationship declare Hobb=Lover")
        self.telnet(self.ysmay, "relationship end Hobb=Lover")
        ended = RelationshipLabel.objects.get()
        self.assertTrue(ended.is_former)
        self.assertEqual(ended.awareness, LabelAwareness.PRIVATE)
        for line in (
            "end Hobb=Lover",
            "shift Hobb=Lover to=Friend",
            "reveal Hobb=Lover awareness=public",
        ):
            self.assertIn(
                "You have not declared Lover toward them.",
                self.telnet(self.ysmay, f"relationship {line}"),
            )

        before = list(RelationshipLabel.objects.values())
        gone = "That label has ended."
        for verb, change in (
            ("shift", {"new_type_id": self.friend.pk}),
            ("awareness", {"awareness": "public"}),
            ("end", {}),
        ):
            with self.subTest(verb):
                self.assert_web_refuses(gone, verb, label_id=ended.pk, **change)
                self.assertEqual(list(RelationshipLabel.objects.values()), before)

    def test_the_web_answers_a_malformed_change_in_one_line(self) -> None:
        self.assert_web_refuses(
            "Provide exactly one of target_persona_id or target_companion_id.",
            "declare",
            type_id=self.lover.pk,
            awareness="public",
        )
        self.assertFalse(RelationshipLabel.objects.exists())

    def test_the_lines_that_go_nowhere(self) -> None:
        usage = "relationship declare <who>=<type>"
        self.assertIn(usage, self.telnet(self.ysmay, "relationship declare =Friend"))
        self.assertIn(usage, self.telnet(self.ysmay, "relationship declare Hobb"))
        self.assertIn(
            "'Nemesis' not found.",
            self.telnet(self.ysmay, "relationship declare Hobb=Nemesis"),
        )
        # Once, not twice: the loud search had said it first.
        self.assertEqual(
            "'Nobody' not found.",
            self.telnet(self.ysmay, "relationship declare Nobody=Friend").strip(),
        )
        self.assertIn("relationship show <who>", self.telnet(self.ysmay, "relationship frobnicate"))
        self.assertIn("relationship plus <who>", self.telnet(self.ysmay, "relationship plus"))
        self.assertIn(
            "Choose a target first.", self.telnet(self.ysmay, "relationship shift Hobb=Friend")
        )
        self.assertIn(
            "'awareness' must be one of: private, clandestine, public.",
            self.telnet(self.ysmay, "relationship reveal Hobb=Friend"),
        )
        self.assertIn(
            "relationship end <who>=<type>", self.telnet(self.ysmay, "relationship end Hobb")
        )
        self.assertIn(
            "relationship end <who>=<type>", self.telnet(self.ysmay, "relationship end Hobb")
        )
        self.assertIn(
            "'awareness' must be one of: private, clandestine, public.",
            self.telnet(self.ysmay, "relationship declare Hobb=Friend awareness=loud"),
        )
        self.assertEqual(RelationshipLabel.objects.count(), 0)
        self.assertIn(
            "You cannot record a relationship with yourself.",
            self.telnet(self.ysmay, "relationship declare Ysmay=Friend"),
        )

    def test_ap_a_summary_and_a_tier_she_has_not_earned(self) -> None:
        pool = ActionPointPool.get_or_create_for_character(self.ysmay)
        pool.current = 40
        pool.save(update_fields=["current"])
        self.assertIn(
            "9 AP this week toward Hobb.", self.telnet(self.ysmay, "relationship ap Hobb=9")
        )
        self.assertEqual(self.her_side().allocation.ap_amount, 9)
        self.assertIn("ap this week 9", self.telnet(self.ysmay, "relationship show Hobb"))
        self.assertIn(
            "'ap' must be a whole number of 0 or more.",
            self.telnet(self.ysmay, "relationship ap Hobb=nine"),
        )
        self.assertIn("relationship ap <who>=<ap>", self.telnet(self.ysmay, "relationship ap Hobb"))

        self.assertIn(
            "Summary saved.", self.telnet(self.ysmay, "relationship summary Hobb=A throat I owe.")
        )
        self.assertEqual(self.her_side().summary, "A throat I owe.")
        self.assertIn("A throat I owe.", self.telnet(self.ysmay, "relationship show Hobb"))

        entry = JournalEntryFactory(author=self.ysmay.sheet_data, about=self.hobb.sheet_data)
        self.assertIn(
            "The relationship is not deep enough for the next tier.",
            self.telnet(self.ysmay, f"relationship advance Hobb={entry.pk}"),
        )
        theirs = JournalEntryFactory(author=self.hobb.sheet_data, about=self.ysmay.sheet_data)
        self.assertIn(
            f"'{theirs.pk}' not found.",
            self.telnet(self.ysmay, f"relationship advance Hobb={theirs.pk}"),
        )
        self.assertIn(
            "'the one about the gate' not found.",
            self.telnet(self.ysmay, "relationship advance Hobb=the one about the gate"),
        )

    def test_a_pose_in_a_scene_may_warm_or_cool_her_regard_once(self) -> None:
        self.telnet(self.ysmay, "scene start")
        self.telnet(self.hobb, "pose tips his hat.")
        self.assertIn(
            "Your regard for Hobb warms.", self.telnet(self.ysmay, "relationship plus Hobb")
        )
        bump = RelationshipBump.objects.get()
        self.assertEqual(bump.valence, 1)
        self.assertEqual(self.her_side().affection, 1)
        self.assertIn(
            "You've already acknowledged everything they've done this scene.",
            self.telnet(self.ysmay, "relationship plus Hobb"),
        )
        # The switch spelling reaches the same verb.
        self.telnet(self.hobb, "pose turns his back.")
        self.assertIn("Your regard for Hobb cools.", self.telnet(self.ysmay, "rel/neg Hobb"))
        self.assertEqual(RelationshipBump.objects.filter(valence=-1).count(), 1)
        # A pose answered one way cannot be answered the other way too.
        self.assertIn(
            "You've already acknowledged everything they've done this scene.",
            self.telnet(self.ysmay, "relationship plus Hobb"),
        )
        side = self.her_side()
        self.assertEqual((side.affection, side.conflict), (1, 1))
        # The same pose is Bram's to answer as well.
        bram = self.make_player("Bram", room=self.lantern)
        self.assertIn("Your regard for Hobb warms.", self.telnet(bram, "relationship plus Hobb"))
        self.assertIn(
            "You cannot record a relationship with yourself.",
            self.telnet(self.ysmay, "relationship plus Ysmay"),
        )
        self.assertFalse(
            CharacterRelationship.objects.filter(target=self.ysmay.sheet_data).exists()
        )

    def test_a_pose_she_has_answered_cannot_be_answered_again_on_the_web(self) -> None:
        """A typed line looks for a pose she has not answered; a reaction names the pose."""
        emoji = {
            valence: ReactionEmoji.objects.create(emoji=face, valence=valence).emoji
            for face, valence in (
                ("\u2764", ReactionValence.POSITIVE),
                ("\U0001f620", ReactionValence.NEGATIVE),
            )
        }
        self.telnet(self.ysmay, "scene start")
        self.telnet(self.hobb, "pose tips his hat.")
        pose = Interaction.objects.get(persona=self.hobb.sheet_data.primary_persona)
        self.telnet(self.ysmay, "relationship plus Hobb")
        for valence, face in emoji.items():
            with self.subTest(valence):
                reaction = self.api(self.account_of(self.ysmay)).post(
                    "/api/interaction-reactions/",
                    {"interaction": pose.pk, "emoji": face},
                    format="json",
                )
                self.assertEqual(reaction.status_code, 201, reaction.data)
                self.assertFalse(reaction.data["bump_applied"])
                self.assertEqual(RelationshipBump.objects.get().valence, 1)
                side = self.her_side()
                side.refresh_from_db()
                self.assertEqual((side.affection, side.conflict), (1, 0))

    def test_a_bonded_companion_may_be_named_too(self) -> None:
        ash = CompanionFactory(owner=self.ysmay.sheet_data, name="Ash")
        ash_obj = create_object(CompanionObject, key="Ash", location=self.lantern)
        ash.objectdb = ash_obj
        ash.save(update_fields=["objectdb"])
        RelationshipTypeFactory(name="Loyalty")
        self.assertIn(
            "Loyalty declared toward Ash.",
            self.telnet(self.ysmay, "relationship declare Ash=Loyalty"),
        )
        side = CharacterRelationship.objects.get(source=self.ysmay.sheet_data, target_companion=ash)
        self.assertEqual(RelationshipLabel.objects.filter(relationship=side).count(), 1)
        self.assertIn("Ash: Loyalty (private)", self.telnet(self.ysmay, "relationship"))
        self.assertIn("Ash: Loyalty (private)", self.telnet(self.ysmay, "relationship show Ash"))
        entry = JournalEntryFactory(author=self.ysmay.sheet_data, about=self.hobb.sheet_data)
        self.assertIn(
            "A relationship tier can only be advanced with a character.",
            self.telnet(self.ysmay, f"relationship advance Ash={entry.pk}"),
        )

    def test_a_scene_together_deepens_each_side_once_a_week(self) -> None:
        """Those who took part, and not whoever only stood there. A frozen side earns nothing.
        The scene's end also lets go of a passing infatuation."""
        wat = self.make_player("Wat", room=self.lantern)
        maud = self.make_player("Maud", room=self.lantern)
        sheets = {who.key: who.sheet_data for who in (self.ysmay, self.hobb, wat, maud)}
        frozen = get_or_create_side(
            source=sheets["Hobb"].primary_persona, target=sheets["Wat"].primary_persona
        )
        frozen.is_active = False
        frozen.save(update_fields=["is_active"])
        very_attracted = RelationshipConditionFactory(name=VERY_ATTRACTED_CONDITION_NAME)
        away = [CharacterSheetFactory(), CharacterSheetFactory()]
        for smitten, by in ((sheets["Hobb"], sheets["Ysmay"]), away):
            add_relationship_condition(
                source=smitten.primary_persona,
                target=by.primary_persona,
                condition=very_attracted,
                duration=timedelta(hours=16),
            )

        for _ in range(2):  # the second scene of the week adds nothing
            self.telnet(self.ysmay, "scene start")
            for who in (self.ysmay, self.hobb, wat):
                self.telnet(who, "pose raises a cup.")
            self.telnet(self.ysmay, "scene finish")

        sides = CharacterRelationship.objects.filter(source__in=sheets.values())
        depths = {
            (side.source.character.key, side.target.character.key): side.scene_depth
            for side in sides
        }
        took_part = ("Ysmay", "Hobb", "Wat")
        self.assertEqual(
            depths,
            {
                (one, other): 0 if (one, other) == ("Hobb", "Wat") else 10
                for one in took_part
                for other in took_part
                if one != other
            },
        )
        # The scene's end also lets go of a passing infatuation, for those who were in it.
        self.assertEqual(
            list(
                TemporaryRelationshipCondition.objects.values_list(
                    "relationship__source_id", flat=True
                )
            ),
            [away[0].pk],
        )

    def test_the_weeks_ap_becomes_depth_once(self) -> None:
        pool = ActionPointPool.get_or_create_for_character(self.ysmay)
        pool.current = 40
        pool.save(update_fields=["current"])
        self.telnet(self.ysmay, "relationship ap Hobb=9")
        for _ in range(2):  # the week turns once, however often it is asked to
            process_weekly_relationship_allocations()
        self.assertEqual(self.her_side().invested_depth, 45)
        entry = RelationshipDepthTransaction.objects.get(relationship=self.her_side())
        self.assertEqual((entry.source, entry.amount), (DepthSource.ALLOCATION, 45))
        pool.refresh_from_db()
        self.assertEqual(pool.current, 31)
        self.assertIn("depth 45", self.telnet(self.ysmay, "relationship show Hobb"))

    def test_a_tier_costs_xp_and_a_journal_entry_that_has_claimed_none(self) -> None:
        """A tier costs 10 XP times its number, and one journal entry of hers about them."""
        for number, threshold in ((1, 25), (2, 60), (3, 500)):
            RelationshipTierFactory(tier_number=number, depth_threshold=threshold)
        self.telnet(self.ysmay, "relationship declare Hobb=Friend")
        side = self.her_side()
        side.invested_depth = 65
        side.save(update_fields=["invested_depth"])
        hers, his = self.ysmay.sheet_data, self.hobb.sheet_data
        first, second, third = (JournalEntryFactory(author=hers, about=his) for _ in range(3))

        def advance(entry) -> str:
            return self.telnet(self.ysmay, f"relationship advance Hobb={entry.pk}")

        points = ExperiencePointsDataFactory(
            account=self.account_of(self.ysmay), total_earned=9, total_spent=0
        )
        self.assertIn("Not enough XP: 10 needed, 9 available.", advance(first))
        self.assertEqual(self.her_side().tier, 0)
        points.total_earned = 30
        points.save(update_fields=["total_earned"])
        self.assertIn("You reach tier 1 with Hobb. You spend 10 XP.", advance(first))
        self.assertEqual(self.her_side().tier, 1)
        points.refresh_from_db()
        self.assertEqual(points.current_available, 20)

        reply = PraiseFactory(author=hers, about=his, parent=third)
        about_wat = JournalEntryFactory(author=hers, about=CharacterSheetFactory())
        for refused in (first, reply, about_wat):
            self.assertIn("Pick one of your own journal entries about them.", advance(refused))
            self.assertEqual(self.her_side().tier, 1)
        # The typed line finds only her own entries; the web names any entry by its number.
        by_wat = JournalEntryFactory(author=CharacterSheetFactory(), about=his)
        self.assert_web_refuses(
            "Pick one of your own journal entries about them.",
            "advance",
            relationship_id=side.pk,
            journal_entry_id=by_wat.pk,
        )
        self.assertEqual(self.her_side().tier, 1)
        advance(second)
        self.assertEqual(self.her_side().tier, 2)
        points.refresh_from_db()
        self.assertEqual(points.current_available, 0)
        self.assertIn("The relationship is not deep enough for the next tier.", advance(third))
