"""Tests for @target parsing."""

from __future__ import annotations

from django.test import TestCase, tag

from commands.parsing import parse_targets_from_text
from evennia_extensions.factories import CharacterFactory, ObjectDBFactory
from world.conditions.factories import (
    ConditionCategoryFactory,
    ConditionInstanceFactory,
    ConditionTemplateFactory,
)


class TestParseTargetsFromText(TestCase):
    def setUp(self) -> None:
        self.room = ObjectDBFactory(
            db_key="Hall",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        self.bob = CharacterFactory(db_key="Bob", location=self.room)
        self.carol = CharacterFactory(db_key="Carol", location=self.room)

    def test_single_target(self) -> None:
        remaining, targets = parse_targets_from_text(
            "@Bob waves hello", self.room, viewer=self.carol
        )
        assert remaining == "waves hello"
        assert len(targets) == 1
        assert targets[0].pk == self.bob.pk

    def test_multiple_targets(self) -> None:
        remaining, targets = parse_targets_from_text(
            "@Bob,@Carol waves", self.room, viewer=self.carol
        )
        assert remaining == "waves"
        assert len(targets) == 2
        target_pks = {t.pk for t in targets}
        assert self.bob.pk in target_pks
        assert self.carol.pk in target_pks

    def test_no_target_prefix(self) -> None:
        remaining, targets = parse_targets_from_text("waves hello", self.room, viewer=self.carol)
        assert remaining == "waves hello"
        assert targets == []

    def test_target_not_in_room(self) -> None:
        remaining, targets = parse_targets_from_text("@Nobody waves", self.room, viewer=self.carol)
        assert remaining == "waves"
        assert targets == []

    def test_case_insensitive(self) -> None:
        remaining, targets = parse_targets_from_text("@bob waves", self.room, viewer=self.carol)
        assert remaining == "waves"
        assert len(targets) == 1
        assert targets[0].pk == self.bob.pk

    def test_mixed_valid_and_invalid_targets(self) -> None:
        remaining, targets = parse_targets_from_text(
            "@Bob,@Nobody waves", self.room, viewer=self.carol
        )
        assert remaining == "waves"
        assert len(targets) == 1
        assert targets[0].pk == self.bob.pk

    def test_at_sign_only_no_space(self) -> None:
        """@name with no remaining text returns original text."""
        remaining, targets = parse_targets_from_text("@Bob", self.room, viewer=self.carol)
        # No space after target means no match on the regex — returns original
        assert remaining == "@Bob"
        assert targets == []

    def test_doubled_at_sign_is_a_literal_at(self) -> None:
        """`@@` escapes the target list (#4346): one `@` is kept, and nobody is targeted."""
        remaining, targets = parse_targets_from_text(
            "@@everyone gets a drink", self.room, viewer=self.carol
        )
        assert remaining == "@everyone gets a drink"
        assert targets == []

    def test_doubled_at_sign_before_a_present_name_still_targets_nobody(self) -> None:
        remaining, targets = parse_targets_from_text(
            "@@Bob is my handle", self.room, viewer=self.carol
        )
        assert remaining == "@Bob is my handle"
        assert targets == []


@tag("regression")
class FullNameTargetTests(TestCase):
    """Regression for #5703. ``@Ser Aldric nods.`` was read as ``@Ser``, who is nobody."""

    def setUp(self) -> None:
        self.room = ObjectDBFactory(db_key="Hall", db_typeclass_path="typeclasses.rooms.Room")
        self.aldric = CharacterFactory(db_key="Ser Aldric", location=self.room)
        self.vane = CharacterFactory(db_key="Ser Aldric Vane", location=self.room)
        self.nyx = CharacterFactory(db_key="Nyx", location=self.room)

    def read(self, text: str) -> tuple[str, list[str]]:
        remaining, targets = parse_targets_from_text(text, self.room, viewer=self.nyx)
        return remaining, [target.key for target in targets]

    def test_the_longest_full_name_that_fits_is_the_target(self) -> None:
        self.assertEqual(self.read("@Ser Aldric nods."), ("nods.", ["Ser Aldric"]))
        self.assertEqual(self.read("@ser aldric vane nods."), ("nods.", ["Ser Aldric Vane"]))
        # A name ends where the word does: "Vanes" is not Vane.
        self.assertEqual(self.read("@Ser Aldric Vanes"), ("Vanes", ["Ser Aldric"]))
        self.assertEqual(self.read("@Ser Aldric, @Nyx nod."), ("nod.", ["Ser Aldric", "Nyx"]))

    def test_someone_unseen_reads_as_nobody(self) -> None:
        self.aldric.location = None
        nobody_here = self.read("@Ser Aldric nods.")
        self.aldric.location = self.room
        hidden = ConditionTemplateFactory(
            category=ConditionCategoryFactory(conceals_from_perception=True)
        )
        ConditionInstanceFactory(target=self.aldric, condition=hidden)
        self.assertEqual(self.read("@Ser Aldric nods."), nobody_here)
