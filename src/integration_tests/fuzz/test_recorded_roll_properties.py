"""Fuzz: what a recorded roll keeps (#5697).

From the docstring of ``record_consequence_outcome`` and #4594: "Exactly one of
``combat_interaction`` / ``challenge_record`` / ``action_interaction`` must be provided;
ValueError is raised before any DB write", the Interaction's own timestamp is stored beside
it, and "each row records what its contribution counted for after the light taper, so the
rows sum exactly to modifier_total".
"""

from __future__ import annotations

from decimal import Decimal

from evennia.utils.idmapper.models import flush_cache
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import ObjectDBFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.checks.constants import ModifierSourceKind
from world.checks.factories import CheckTypeFactory, ConsequenceFactory
from world.checks.models import CheckType, Consequence
from world.checks.outcome_models import ConsequenceOutcome
from world.checks.services import record_consequence_outcome
from world.checks.types import ModifierBreakdown, ModifierContribution, TaperRule
from world.mechanics.factories import ChallengeApproachFactory, ChallengeTemplateFactory
from world.mechanics.models import ChallengeInstance, CharacterChallengeRecord
from world.scenes.factories import InteractionFactory
from world.scenes.models import Interaction

CONDITION = ModifierSourceKind.CONDITION
#: The light taper (#4594): each further buff counts 7/8 of the last, never under 2/3.
LIGHT = {CONDITION: TaperRule(ratio=Decimal("0.875"), floor=Decimal("0.6667"))}

SOURCES = ("combat_interaction", "challenge_record", "action_interaction")

TEN_BUFFS = [(CONDITION, "<Inspired>", 10)] * 10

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
        sheet = CharacterSheetFactory()
        check_type, consequence = CheckTypeFactory(), ConsequenceFactory()
        room = ObjectDBFactory(db_key="<a quarry>")
        template = ChallengeTemplateFactory()
        sources = {
            "combat_interaction": InteractionFactory(),
            "action_interaction": InteractionFactory(),
            "challenge_record": CharacterChallengeRecord.objects.create(
                character=sheet,
                challenge_instance=ChallengeInstance.objects.create(
                    template=template, location=room, target_object=room
                ),
                approach=ChallengeApproachFactory(challenge_template=template),
            ),
        }
        cls.sheet_pk, cls.check_type_pk = sheet.pk, check_type.pk
        cls.consequence_pk = consequence.pk
        cls.source_pks = {name: (type(row), row.pk) for name, row in sources.items()}
        flush_cache()

    def source(self, name: str) -> Interaction | CharacterChallengeRecord:
        model, pk = self.source_pks[name]
        return model.objects.get(pk=pk)

    @settings(max_examples=30)
    @given(named=st.sets(st.sampled_from(SOURCES)), rows=contributions)
    @example(named={"action_interaction"}, rows=TEN_BUFFS)
    @example(named={"action_interaction"}, rows=[])
    @example(
        named={"combat_interaction"},
        rows=[(ModifierSourceKind.ROLLMOD, "Roll modifier", 2), (CONDITION, "<Inspired>", 3)],
    )
    @example(
        named={"combat_interaction"},
        rows=[
            (ModifierSourceKind.EFFORT, "Effort", 3),
            (ModifierSourceKind.BOTCH_IMMUNITY, "Cannot botch: <Born in the Saddle>", 0),
        ],
    )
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
            ],
            tapers=LIGHT,
        )

        def record() -> ConsequenceOutcome:
            return record_consequence_outcome(
                CharacterSheet.objects.get(pk=self.sheet_pk),
                CheckType.objects.get(pk=self.check_type_pk),
                None,
                Consequence.objects.get(pk=self.consequence_pk),
                breakdown,
                summary="<what happened>",
                **{name: self.source(name) for name in named},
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
            expected = self.source(name).pk if name == source else None
            assert getattr(stored, f"{name}_id") == expected
        for name in ("combat_interaction", "action_interaction"):
            expected = self.source(name).timestamp if name == source else None
            assert getattr(stored, f"{name}_timestamp") == expected
        assert (stored.character_id, stored.check_type_id) == (self.sheet_pk, self.check_type_pk)
        assert stored.selected_consequence_id == self.consequence_pk
        assert stored.summary == "<what happened>"

        kept = list(stored.modifiers.order_by("pk"))
        assert [(row.source_kind, row.source_label) for row in kept] == [
            (kind, label) for kind, label, _ in rows
        ]
        assert sum(row.value for row in kept) == stored.modifier_total
        if sum(kind == CONDITION for kind, _, _ in rows) <= 1:
            # With nothing to taper against, every contribution counts in full.
            assert [row.value for row in kept] == [value for _, _, value in rows]
            assert stored.modifier_total == sum(value for _, _, value in rows)
        if rows == TEN_BUFFS:
            # 10 x (1 + 0.875 + 0.765625 + 0.669921875 + 6 x 0.6667) = 73.1 (#4594).
            assert stored.modifier_total == 73
