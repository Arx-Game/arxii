"""Module tests for the quirk services and the visibility rule they share with goals (#5381).

The journeys (``integration_tests/test_quirks_and_rumors_journeys.py``) run on the
PostgreSQL tier only, so these are what proves the services on the SQLite tier.
"""

from unittest.mock import patch

from django.test import TestCase

from evennia_extensions.factories import RoomProfileFactory
from world.areas.constants import AreaLevel
from world.areas.factories import AreaFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.goals.models import CharacterGoal
from world.goals.services import set_character_goals
from world.goals.types import GoalError
from world.quirks.constants import QuirkKind, QuirkStatus
from world.quirks.models import Quirk
from world.quirks.services import create_quirk, delete_quirk, entry_has_record, update_quirk
from world.quirks.types import QuirkError
from world.roster.factories import RosterEntryFactory
from world.secrets.constants import (
    PLAYER_RUMOR_SEED_HEAT,
    EntryVisibility,
    PublicReach,
    SecretLevel,
    SecretProvenance,
)
from world.secrets.entry_visibility import (
    EntryVisibilityError,
    VisibilityChoice,
    clean_visibility_choice,
    entries_shown_to_others,
    set_entry_visibility,
)
from world.secrets.factories import LeverageFactory
from world.secrets.models import Secret, SecretGossip, SecretKnowledge
from world.secrets.services import grant_secret_knowledge

RUMOR = VisibilityChoice(visibility=EntryVisibility.PUBLIC, public_reach=PublicReach.RUMOR)
WELL_KNOWN = VisibilityChoice(
    visibility=EntryVisibility.PUBLIC, public_reach=PublicReach.WELL_KNOWN
)
PRIVATE = VisibilityChoice()


def rumor_at(level: int) -> VisibilityChoice:
    return VisibilityChoice(
        visibility=EntryVisibility.PUBLIC, public_reach=PublicReach.RUMOR, secret_level=level
    )


class QuirkCase(TestCase):
    """Kathryn stands in a street of a ward; Hobb is another character on the roster."""

    def setUp(self) -> None:
        self.ward = AreaFactory(name="Ward", level=AreaLevel.WARD)
        self.street = AreaFactory(name="Street", level=AreaLevel.NEIGHBORHOOD, parent=self.ward)
        self.sheet = CharacterSheetFactory()
        character = self.sheet.character
        character.location = RoomProfileFactory(area=self.street).objectdb
        character.save()
        self.name = self.sheet.primary_persona.name
        self.hobb = CharacterSheetFactory()
        self.hobb_entry = RosterEntryFactory(character_sheet=self.hobb)


class WritingAQuirk(QuirkCase):
    def test_a_new_quirk_is_private_and_active_with_no_secret(self) -> None:
        quirk = create_quirk(
            character=self.sheet, kind=QuirkKind.LIKE, name="  Being admired  ", description=" x "
        )
        self.assertEqual(
            (quirk.name, quirk.description, quirk.status, quirk.visibility, quirk.public_reach),
            ("Being admired", "x", QuirkStatus.ACTIVE, EntryVisibility.PRIVATE, ""),
        )
        self.assertIsNone(quirk.rumor_secret_id)
        self.assertFalse(Secret.objects.filter(subject_sheet=self.sheet).exists())

    def test_a_name_and_a_kind_are_required(self) -> None:
        with self.assertRaises(QuirkError):
            create_quirk(character=self.sheet, kind=QuirkKind.LIKE, name="   ")
        with self.assertRaises(QuirkError):
            create_quirk(character=self.sheet, kind="struggle", name="Flattery")
        with self.assertRaises(QuirkError):
            create_quirk(character=self.sheet, kind=QuirkKind.HANG_UP, name="x" * 201)
        self.assertFalse(Quirk.objects.exists())

    def test_a_refused_change_leaves_the_quirk_as_it_was(self) -> None:
        quirk = create_quirk(character=self.sheet, kind=QuirkKind.LIKE, name="Flattery")
        with self.assertRaises(QuirkError):
            update_quirk(quirk, name="Praise", status="gone")
        self.assertEqual(quirk.name, "Flattery")
        self.assertEqual(Quirk.objects.get(pk=quirk.pk).name, "Flattery")

    def test_a_quirk_is_hidden_and_taken_up_again(self) -> None:
        quirk = create_quirk(
            character=self.sheet, kind=QuirkKind.HANG_UP, name="Flattery", visibility=WELL_KNOWN
        )
        update_quirk(quirk, status=QuirkStatus.HIDDEN)
        self.assertEqual(quirk.status, QuirkStatus.HIDDEN)
        # It keeps who could see it, for when it is active again.
        self.assertTrue(quirk.is_well_known)
        update_quirk(quirk, status=QuirkStatus.ACTIVE)
        self.assertEqual(Quirk.objects.get(pk=quirk.pk).status, QuirkStatus.ACTIVE)


class MakingARumor(QuirkCase):
    def _rumor(self, level: int = SecretLevel.UNCOMMON_KNOWLEDGE) -> Quirk:
        return create_quirk(
            character=self.sheet,
            kind=QuirkKind.HANG_UP,
            name="Taking the bait",
            description="She never refuses a dare.",
            visibility=rumor_at(level),
        )

    def test_a_rumor_is_a_secret_about_the_character_heard_from_the_first_day(self) -> None:
        quirk = self._rumor()
        secret = Secret.objects.get(subject_sheet=self.sheet)
        self.assertEqual(quirk.rumor_secret_id, secret.pk)
        self.assertEqual(
            (secret.level, secret.provenance, secret.subject_aware),
            (SecretLevel.UNCOMMON_KNOWLEDGE, SecretProvenance.PERSONAL_ENTRY, True),
        )
        self.assertEqual(secret.author_persona, self.sheet.primary_persona)
        self.assertEqual(secret.content, f"{self.name}: Taking the bait. She never refuses a dare.")
        # Seeded at her street like a Whispers line, and its heat carries it to the ward.
        row = SecretGossip.objects.get(secret=secret)
        self.assertEqual((row.area, row.heat), (self.ward, PLAYER_RUMOR_SEED_HEAT))

    def test_the_player_picks_the_level_and_only_level_one_is_gossiped(self) -> None:
        quirk = self._rumor(SecretLevel.CAREFULLY_KEPT)
        secret = Secret.objects.get(pk=quirk.rumor_secret_id)
        self.assertEqual(secret.level, SecretLevel.CAREFULLY_KEPT)
        self.assertFalse(SecretGossip.objects.filter(secret=secret).exists())

        # Lowered to level 1 it is gossiped; raised again it is not, and those who
        # learned it still know it, because the secret is the same row.
        grant_secret_knowledge(roster_entry=self.hobb_entry, secret=secret)
        update_quirk(quirk, visibility=rumor_at(SecretLevel.UNCOMMON_KNOWLEDGE))
        self.assertEqual(quirk.rumor_secret_id, secret.pk)
        self.assertTrue(SecretGossip.objects.filter(secret=secret).exists())
        update_quirk(quirk, visibility=rumor_at(SecretLevel.DANGEROUS))
        self.assertFalse(SecretGossip.objects.filter(secret=secret).exists())
        self.assertEqual(Secret.objects.get(pk=secret.pk).level, SecretLevel.DANGEROUS)
        self.assertTrue(
            SecretKnowledge.objects.filter(roster_entry=self.hobb_entry, secret=secret).exists()
        )

    def test_an_edit_rewrites_the_rumor(self) -> None:
        quirk = self._rumor()
        update_quirk(quirk, name="Rising to a dare", description="")
        secret = Secret.objects.get(pk=quirk.rumor_secret_id)
        self.assertEqual(secret.content, f"{self.name}: Rising to a dare")

    def test_private_or_well_known_lets_go_of_the_secret(self) -> None:
        for choice in (PRIVATE, WELL_KNOWN):
            with self.subTest(choice=choice):
                quirk = self._rumor()
                secret_id = quirk.rumor_secret_id
                grant_secret_knowledge(
                    roster_entry=self.hobb_entry, secret=Secret.objects.get(pk=secret_id)
                )
                update_quirk(quirk, visibility=choice)
                self.assertIsNone(Quirk.objects.get(pk=quirk.pk).rumor_secret_id)
                self.assertFalse(Secret.objects.filter(pk=secret_id).exists())
                self.assertFalse(SecretKnowledge.objects.filter(secret_id=secret_id).exists())

    def test_a_secret_someone_holds_leverage_on_is_kept(self) -> None:
        quirk = self._rumor()
        secret = Secret.objects.get(pk=quirk.rumor_secret_id)
        LeverageFactory(holder_sheet=self.hobb, subject_sheet=self.sheet, founded_on=secret)
        update_quirk(quirk, visibility=PRIVATE)
        self.assertIsNone(Quirk.objects.get(pk=quirk.pk).rumor_secret_id)
        self.assertTrue(Secret.objects.filter(pk=secret.pk).exists())

    def test_a_public_entry_is_never_shareable(self) -> None:
        quirk = create_quirk(
            character=self.sheet,
            kind=QuirkKind.LIKE,
            name="Being admired",
            visibility=VisibilityChoice(is_shareable=True),
        )
        self.assertTrue(quirk.is_shareable)
        update_quirk(
            quirk,
            visibility=clean_visibility_choice(
                {"visibility": "public", "public_reach": "well_known", "is_shareable": True}
            ),
        )
        self.assertFalse(Quirk.objects.get(pk=quirk.pk).is_shareable)


class DeletingAQuirk(QuirkCase):
    def test_a_quirk_with_no_record_is_deleted_with_its_rumor(self) -> None:
        quirk = create_quirk(
            character=self.sheet, kind=QuirkKind.LIKE, name="Being admired", visibility=RUMOR
        )
        secret_id = quirk.rumor_secret_id
        self.assertFalse(entry_has_record(quirk))
        delete_quirk(quirk)
        self.assertFalse(Quirk.objects.exists())
        self.assertFalse(Secret.objects.filter(pk=secret_id).exists())

    def test_a_quirk_with_a_record_is_refused_and_can_be_hidden(self) -> None:
        quirk = create_quirk(character=self.sheet, kind=QuirkKind.LIKE, name="Being admired")
        with patch("world.quirks.services.entry_has_record", return_value=True):
            with self.assertRaises(QuirkError):
                delete_quirk(quirk)
        self.assertTrue(Quirk.objects.filter(pk=quirk.pk).exists())
        update_quirk(quirk, status=QuirkStatus.INACTIVE)
        self.assertEqual(Quirk.objects.get(pk=quirk.pk).status, QuirkStatus.INACTIVE)


class TheVisibilityChoice(TestCase):
    def test_what_a_choice_may_say(self) -> None:
        self.assertEqual(clean_visibility_choice({}), PRIVATE)
        self.assertEqual(
            clean_visibility_choice({"visibility": "private", "is_shareable": True}),
            VisibilityChoice(is_shareable=True),
        )
        self.assertEqual(
            clean_visibility_choice({"visibility": "public", "public_reach": "well_known"}),
            WELL_KNOWN,
        )
        # A rumor that names no level is Uncommon Knowledge (owner ruling 2026-12-05).
        self.assertEqual(
            clean_visibility_choice({"visibility": "public", "public_reach": "rumor"}),
            rumor_at(SecretLevel.UNCOMMON_KNOWLEDGE),
        )
        self.assertEqual(
            clean_visibility_choice(
                {"visibility": "public", "public_reach": "rumor", "secret_level": 4}
            ),
            rumor_at(SecretLevel.DANGEROUS),
        )

    def test_what_a_choice_may_not_say(self) -> None:
        refused = [
            {"visibility": "everyone"},
            {"visibility": "public"},
            {"visibility": "public", "public_reach": "legendary"},
            {"visibility": "private", "public_reach": "rumor"},
            {"visibility": "public", "public_reach": "rumor", "secret_level": 5},
            {"visibility": "public", "public_reach": "rumor", "secret_level": True},
            {"visibility": "private", "is_shareable": "yes"},
        ]
        for data in refused:
            with self.subTest(data=data), self.assertRaises(EntryVisibilityError):
                clean_visibility_choice(data)


class WhoIsShownAnEntry(QuirkCase):
    def test_private_never_well_known_always_a_rumor_to_a_knower(self) -> None:
        private = create_quirk(
            character=self.sheet,
            kind=QuirkKind.LIKE,
            name="Private",
            visibility=VisibilityChoice(is_shareable=True),
        )
        known = create_quirk(
            character=self.sheet, kind=QuirkKind.LIKE, name="Known", visibility=WELL_KNOWN
        )
        rumor = create_quirk(
            character=self.sheet, kind=QuirkKind.HANG_UP, name="Rumor", visibility=RUMOR
        )
        entries = [private, known, rumor]

        self.assertEqual(entries_shown_to_others(entries, viewer_sheet=None), [known])
        self.assertEqual(entries_shown_to_others(entries, viewer_sheet=self.hobb), [known])

        grant_secret_knowledge(roster_entry=self.hobb_entry, secret=rumor.rumor_secret)
        self.assertEqual(entries_shown_to_others(entries, viewer_sheet=self.hobb), [known, rumor])
        # Another character who has not learned it still sees the well known entry only.
        stranger = CharacterSheetFactory()
        RosterEntryFactory(character_sheet=stranger)
        self.assertEqual(entries_shown_to_others(entries, viewer_sheet=stranger), [known])


class AGoalsVisibility(QuirkCase):
    def _goals(self, **extra: object) -> list[CharacterGoal]:
        held = CharacterGoal.objects.filter(character=self.sheet).first()
        row: dict = {"title": "Keep the door", "points": 5, **extra}
        if held is not None:
            row["id"] = held.pk
        return set_character_goals(character=self.sheet, goals=[row])

    def test_a_goal_is_private_until_its_player_says_otherwise(self) -> None:
        (goal,) = self._goals()
        self.assertEqual(goal.visibility, EntryVisibility.PRIVATE)

        (goal,) = self._goals(visibility="public", public_reach="rumor", secret_level=2)
        secret = Secret.objects.get(pk=goal.rumor_secret_id)
        self.assertEqual(secret.level, SecretLevel.WHISPERS)
        self.assertEqual(secret.content, f"{self.name}: Keep the door")

        # A save that says nothing about visibility keeps it, and an edit rewrites the rumor.
        (goal,) = self._goals(description="Nobody passes unannounced.")
        self.assertTrue(goal.is_rumor)
        self.assertEqual(
            Secret.objects.get(pk=secret.pk).content,
            f"{self.name}: Keep the door. Nobody passes unannounced.",
        )

        (goal,) = self._goals(visibility="public", public_reach="well_known")
        self.assertTrue(goal.is_well_known)
        self.assertFalse(Secret.objects.filter(pk=secret.pk).exists())

    def test_a_refused_visibility_saves_nothing(self) -> None:
        with self.assertRaises(GoalError):
            self._goals(visibility="public")
        self.assertFalse(CharacterGoal.objects.exists())

    def test_a_dropped_goal_takes_its_rumor_with_it(self) -> None:
        (goal,) = self._goals(visibility="public", public_reach="rumor")
        secret_id = goal.rumor_secret_id
        set_character_goals(character=self.sheet, goals=[])
        self.assertFalse(CharacterGoal.objects.exists())
        self.assertFalse(Secret.objects.filter(pk=secret_id).exists())

    def test_the_writer_refuses_nothing_the_cleaner_passed(self) -> None:
        (goal,) = self._goals()
        set_entry_visibility(goal, rumor_at(SecretLevel.DANGEROUS))
        self.assertEqual(Secret.objects.get(pk=goal.rumor_secret_id).level, SecretLevel.DANGEROUS)
