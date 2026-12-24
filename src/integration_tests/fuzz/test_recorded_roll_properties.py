"""Fuzz: what a recorded roll keeps (#5697).

From the docstring of ``record_consequence_outcome`` and #4594: "Exactly one of
``combat_interaction`` / ``challenge_record`` / ``action_interaction`` must be provided;
ValueError is raised before any DB write", the Interaction's own timestamp is stored beside
it, and "each row records what its contribution counted for after the light taper, so the
rows sum exactly to modifier_total".
"""

from __future__ import annotations

from hypothesis import example, given, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import ObjectDBFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.constants import ModifierSourceKind
from world.checks.factories import CheckTypeFactory, ConsequenceFactory
from world.checks.outcome_models import ConsequenceOutcome
from world.checks.services import record_consequence_outcome
from world.checks.types import ModifierBreakdown, ModifierContribution
from world.mechanics.factories import ChallengeApproachFactory, ChallengeTemplateFactory
from world.mechanics.models import ChallengeInstance, CharacterChallengeRecord
from world.scenes.factories import InteractionFactory

SOURCES = ("combat_interaction", "challenge_record", "action_interaction")

#: A contribution: its kind, its label and its points. Condition rows taper when they pile up.
contributions = st.lists(
    st.tuples(
        st.sampled_from(list(ModifierSourceKind)),
        st.sampled_from(["<Inspired>", "<Shaken>", "<Lucky boots>"]),
        st.integers(-30, 30),
    ),
    max_size=8,
)


class WhatARecordedRollKeeps(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.sheet = CharacterSheetFactory()
        cls.check_type = CheckTypeFactory()
        cls.consequence = ConsequenceFactory()
        room = ObjectDBFactory(db_key="<a quarry>")
        template = ChallengeTemplateFactory()
        cls.sources = {
            "combat_interaction": InteractionFactory(),
            "action_interaction": InteractionFactory(),
            "challenge_record": CharacterChallengeRecord.objects.create(
                character=cls.sheet,
                challenge_instance=ChallengeInstance.objects.create(
                    template=template, location=room, target_object=room
                ),
                approach=ChallengeApproachFactory(challenge_template=template),
            ),
        }

    @given(named=st.sets(st.sampled_from(SOURCES)), rows=contributions)
    @example(named=set(), rows=[])
    @example(named={"combat_interaction", "challenge_record"}, rows=[])
    @example(named=set(SOURCES), rows=[])
    @example(
        named={"combat_interaction"},
        rows=[
            (ModifierSourceKind.ROLLMOD, "<Inspired>", 2),
            (ModifierSourceKind.CONDITION, "<Shaken>", -5),
            (ModifierSourceKind.BOTCH_IMMUNITY, "<Lucky boots>", 0),
        ],
    )
    def test_one_source_is_kept_and_its_rows_add_up_to_the_total(
        self, named: set[str], rows: list[tuple[str, str, int]]
    ) -> None:
        breakdown = ModifierBreakdown(
            contributions=[
                ModifierContribution(source_kind=kind, source_label=label, value=value)
                for kind, label, value in rows
            ]
        )

        def record() -> ConsequenceOutcome:
            return record_consequence_outcome(
                self.sheet,
                self.check_type,
                None,
                self.consequence,
                breakdown,
                summary="<what happened>",
                **{name: self.sources[name] for name in named},
            )

        if len(named) != 1:
            with self.assertRaises(ValueError):
                record()
            assert not ConsequenceOutcome.objects.exists()
            return

        pk = record().pk
        ConsequenceOutcome.flush_instance_cache()
        stored = ConsequenceOutcome.objects.get(pk=pk)

        (source,) = named
        for name in SOURCES:
            expected = self.sources[name].pk if name == source else None
            assert getattr(stored, f"{name}_id") == expected
        for name in ("combat_interaction", "action_interaction"):
            expected = self.sources[name].timestamp if name == source else None
            assert getattr(stored, f"{name}_timestamp") == expected
        assert (stored.character, stored.check_type) == (self.sheet, self.check_type)
        assert stored.selected_consequence == self.consequence
        assert stored.summary == "<what happened>"

        kept = list(stored.modifiers.order_by("pk"))
        assert [(row.source_kind, row.source_label) for row in kept] == [
            (kind, label) for kind, label, _ in rows
        ]
        assert sum(row.value for row in kept) == stored.modifier_total
        if len(rows) == 1:
            # One contribution has nothing to taper against, so it counts in full.
            assert stored.modifier_total == rows[0][2]
