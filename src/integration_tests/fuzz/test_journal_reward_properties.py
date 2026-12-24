"""Fuzz: what a week of journals pays, and who may answer in anger, as properties.

The schedule is the table in ``world/journals/CLAUDE.md`` ("XP Schedule (weekly reset)"):
the first, second and third post of a week pay 5, 2 and 1 and later ones nothing; the first
praise given pays 2 and the first received 1; the first retort given pays 1 and the first
received 3; a condemnation pays as a retort and shares its weekly budget. A private entry is
a post like any other, and an entry written for the Rite of Honors is not one (#3466). The
player of the character is paid, puppeted or not (#4132).

Who may answer in anger is ADR-0307: anyone when the writer says so, otherwise only where each
of the two holds a known hostile label toward the other (#3957). Never one's own entry.
"""

from __future__ import annotations

from collections import Counter

from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import AccountFactory
from world.achievements.factories import StatDefinitionFactory
from world.achievements.models import StatTracker
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.character_sheets.types import RetortConsent
from world.game_clock.week_services import advance_game_week
from world.journals.constants import ResponseType
from world.journals.factories import JournalEntryFactory
from world.journals.services import (
    annotate_can_retort,
    base_entries_queryset,
    can_retort,
    create_journal_entry,
    create_journal_response,
    set_retort_consent,
)
from world.journals.types import JournalError
from world.progression.models import CharacterXP, ExperiencePointsData
from world.relationships.constants import LabelAwareness, TypeValence
from world.relationships.factories import RelationshipTypeFactory
from world.relationships.models import RelationshipType
from world.relationships.services import declare_label, get_or_create_side
from world.roster.factories import grant_test_tenure
from world.roster.models import RosterTenure
from world.stories.tests.played_by import play_as

POST_PAY = (5, 2, 1)
GIVEN = {ResponseType.PRAISE: 2, ResponseType.RETORT: 1, ResponseType.CONDEMN: 1}
RECEIVED = {ResponseType.PRAISE: 1, ResponseType.RETORT: 3, ResponseType.CONDEMN: 3}
STATS = (
    "journals.total_written",
    "journals.total_public",
    "journals.praises_given",
    "journals.praises_received",
    "journals.retorts_given",
    "journals.retorts_received",
)

WRITE, WRITE_PRIVATELY, HONOR, NEW_WEEK = "public", "private", "honor", "week"
#: (which of the two characters acts, what they do)
steps = st.lists(
    st.tuples(
        st.sampled_from([0, 1]),
        st.sampled_from([WRITE, WRITE_PRIVATELY, HONOR, NEW_WEEK, *GIVEN]),
    ),
    max_size=12,
)


class JournalRewardProperties(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        for key in STATS:
            StatDefinitionFactory(key=key, name=key)
        sheets = [CharacterSheetFactory(retort_consent=RetortConsent.ANYONE) for _ in range(2)]
        cls.sheet_ids = [sheet.pk for sheet in sheets]
        cls.account_ids = []
        for sheet in sheets:
            account = AccountFactory()
            play_as(account, sheet)
            cls.account_ids.append(account.pk)
            JournalEntryFactory(author=sheet, title=f"An older entry {sheet.pk}", is_public=True)

    @settings(max_examples=30)
    @given(steps=steps)
    @example(steps=[(0, WRITE), (0, WRITE), (0, WRITE), (0, WRITE)])
    @example(steps=[(0, WRITE_PRIVATELY), (0, WRITE), (0, NEW_WEEK), (0, WRITE)])
    @example(steps=[(0, HONOR), (0, WRITE)])
    @example(steps=[(0, ResponseType.CONDEMN)])
    @example(
        steps=[
            (0, ResponseType.RETORT),
            (0, NEW_WEEK),
            (0, WRITE),
            (0, WRITE),
            (0, ResponseType.RETORT),
        ]
    )
    @example(steps=[(0, ResponseType.PRAISE), (0, ResponseType.PRAISE)])
    @example(steps=[(0, ResponseType.RETORT), (0, ResponseType.RETORT)])
    @example(steps=[(0, ResponseType.RETORT), (0, ResponseType.CONDEMN)])
    @example(steps=[(0, ResponseType.PRAISE), (0, NEW_WEEK), (0, ResponseType.PRAISE)])
    def test_a_week_pays_by_the_schedule(self, steps) -> None:
        sheets = [CharacterSheet.objects.get(pk=pk) for pk in self.sheet_ids]
        older = [sheet.journal_entries.get() for sheet in sheets]
        earned, counted = [0, 0], [Counter(), Counter()]
        posts, spent = [0, 0], set()

        for who, what in steps:
            other = 1 - who
            if what == NEW_WEEK:
                advance_game_week()
                posts, spent = [0, 0], set()
            elif what in GIVEN:
                answer = create_journal_response(
                    author=sheets[who],
                    parent=older[other],
                    response_type=what,
                    title="An answer",
                    body="Said in public.",
                )
                self.assertTrue(answer.is_public)
                budget = "praise" if what == ResponseType.PRAISE else "retort"
                for side, role, pay in (
                    (who, "given", GIVEN[what]),
                    (other, "received", RECEIVED[what]),
                ):
                    counted[side][f"journals.{budget}s_{role}"] += 1
                    if (side, budget, role) not in spent:
                        spent.add((side, budget, role))
                        earned[side] += pay
            else:
                create_journal_entry(
                    author=sheets[who],
                    title="A day",
                    body="Something happened.",
                    is_public=what != WRITE_PRIVATELY,
                    award_weekly_xp=what != HONOR,
                )
                counted[who]["journals.total_written"] += 1
                counted[who]["journals.total_public"] += what != WRITE_PRIVATELY
                if what != HONOR:
                    earned[who] += POST_PAY[posts[who]] if posts[who] < len(POST_PAY) else 0
                    posts[who] += 1

        for side, sheet in enumerate(sheets):
            points = ExperiencePointsData.objects.filter(account_id=self.account_ids[side]).first()
            self.assertEqual(points.total_earned if points else 0, earned[side])
            # The account holds the balance and the character the record of earning it (#3748).
            record = CharacterXP.objects.filter(character=sheet, transferable=True).first()
            self.assertEqual(record.total_earned if record else 0, earned[side])
            tracked = dict(
                StatTracker.objects.filter(character_sheet=sheet).values_list("stat__key", "value")
            )
            self.assertEqual(
                {key: tracked.get(key, 0) for key in STATS},
                {key: counted[side][key] for key in STATS},
            )


#: What one side says of the other: nothing, or a label of one valence, known or kept private.
labels = st.none() | st.tuples(
    st.sampled_from([TypeValence.HOSTILE, TypeValence.WARM]), st.sampled_from(LabelAwareness.values)
)
HOSTILE_KNOWN = (TypeValence.HOSTILE, LabelAwareness.PUBLIC)


class AngryAnswerProperties(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.sheet_ids, cls.tenure_ids = [], []
        for _ in range(2):
            sheet = CharacterSheetFactory()
            cls.sheet_ids.append(sheet.pk)
            cls.tenure_ids.append(grant_test_tenure(sheet).pk)
        cls.type_ids = {
            valence: RelationshipTypeFactory(name=f"Label {valence}", valence=valence).pk
            for valence in (TypeValence.HOSTILE, TypeValence.WARM)
        }

    @settings(max_examples=30)
    @given(said=st.tuples(labels, labels), consent=st.sampled_from(RetortConsent.values))
    @example(said=(None, None), consent=RetortConsent.RIVALS)
    @example(said=(None, None), consent=RetortConsent.ANYONE)
    @example(said=(HOSTILE_KNOWN, HOSTILE_KNOWN), consent=RetortConsent.RIVALS)
    @example(said=(HOSTILE_KNOWN, None), consent=RetortConsent.RIVALS)
    @example(
        said=(
            (TypeValence.WARM, LabelAwareness.PUBLIC),
            (TypeValence.WARM, LabelAwareness.PUBLIC),
        ),
        consent=RetortConsent.RIVALS,
    )
    @example(
        said=(HOSTILE_KNOWN, (TypeValence.HOSTILE, LabelAwareness.PRIVATE)),
        consent=RetortConsent.RIVALS,
    )
    def test_only_a_known_enemy_answers_unless_the_writer_lets_anyone(self, said, consent) -> None:
        writer, reader = (CharacterSheet.objects.get(pk=pk) for pk in self.sheet_ids)
        writer.retort_consent = consent
        writer.save()
        for source, target, tenure_id, label in (
            (writer, reader, self.tenure_ids[0], said[0]),
            (reader, writer, self.tenure_ids[1], said[1]),
        ):
            if label is None:
                continue
            valence, awareness = label
            declare_label(
                side=get_or_create_side(
                    source=source.primary_persona, target=target.primary_persona
                ),
                type=RelationshipType.objects.get(pk=self.type_ids[valence]),
                awareness=awareness,
                tenure=RosterTenure.objects.get(pk=tenure_id),
            )
        enemies = all(
            label is not None
            and label[0] == TypeValence.HOSTILE
            and label[1] != LabelAwareness.PRIVATE
            for label in said
        )
        expected = consent == RetortConsent.ANYONE or enemies
        entry = JournalEntryFactory(author=writer, is_public=True)
        for viewer, allowed in ((reader, expected), (writer, False), (None, False)):
            self.assertEqual(can_retort(viewer_sheet=viewer, author=writer), allowed)
            row = annotate_can_retort(base_entries_queryset(), viewer).get(pk=entry.pk)
            self.assertEqual(bool(row.viewer_can_retort), allowed)

    def test_consent_is_one_of_the_choices(self) -> None:
        """The web form and the action refuse a nonsense value before this rule is asked."""
        writer = CharacterSheet.objects.get(pk=self.sheet_ids[0])
        with self.assertRaises(JournalError) as refused:
            set_retort_consent(sheet=writer, consent="everyone")
        self.assertEqual(refused.exception.user_message, "That is not a valid retort consent.")
