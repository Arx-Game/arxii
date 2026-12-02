"""A magic check's thread pulls see the traits the magic check rolls (#4450, #5394).

A TRAIT thread is in a magic check's action when its trait is one the roll uses: the stats
the caster's Path adds, the technique skill, and any trait on the check type rolled. Both the
passive tier-0 list and a declared paid pull read the same trait ids.
"""

from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase

from actions.factories import ActionTemplateFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.checks.types import ExtraTraitTerm
from world.classes.factories import PathFactory
from world.combat.constants import ParticipantStatus
from world.combat.factories import CombatEncounterFactory, CombatParticipantFactory
from world.combat.pull_helpers import commit_combat_pull
from world.magic.constants import GiftKind, TargetKind
from world.magic.factories import (
    GiftFactory,
    ResonanceFactory,
    TechniqueFactory,
    TechniqueStyleFactory,
    ThreadFactory,
)
from world.magic.seeds_cast import get_magic_check_type
from world.magic.services.cast_threads import (
    applicable_threads_for_cast,
    build_cast_applicable_threads,
)
from world.magic.services.magic_skills import resolve_cast_check
from world.magic.services.techniques import _charge_cast_pull
from world.magic.types.magic_skills import CastCheck
from world.magic.types.pull import CastPullDeclaration
from world.progression.factories import CharacterPathHistoryFactory
from world.skills.factories import SkillFactory
from world.traits.factories import StatTraitFactory


class CastThreadTraitsBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.sheet = CharacterSheetFactory()
        cls.resonance = ResonanceFactory()
        cls.stat = StatTraitFactory()
        cls.technique_skill = SkillFactory()
        # The caster's Path gives the magic check its stat and its skill (#5394).
        cls.path = PathFactory(
            style=TechniqueStyleFactory(skill=cls.technique_skill), stats=[cls.stat]
        )
        CharacterPathHistoryFactory(character=cls.sheet, path=cls.path)
        # The technique's template check: a caster with a Path does not roll it.
        cls.check_type = CheckTypeFactory()
        cls.technique = TechniqueFactory(
            gift=GiftFactory(kind=GiftKind.MAJOR),
            action_template=ActionTemplateFactory(check_type=cls.check_type),
        )

    def trait_thread(self, trait):
        return ThreadFactory(
            owner=self.sheet,
            resonance=self.resonance,
            target_kind=TargetKind.TRAIT,
            target_trait=trait,
        )


class ApplicableOnCastTests(CastThreadTraitsBase):
    def test_trait_thread_on_technique_skill_applicable_on_cast(self):
        thread = self.trait_thread(self.technique_skill)
        cast_check = resolve_cast_check(self.sheet.character, self.technique)

        result = applicable_threads_for_cast(
            self.sheet.character, self.technique, cast_check=cast_check
        )

        self.assertEqual([(a.thread.pk, a.pull_tier) for a in result], [(thread.pk, 0)])

    def test_trait_thread_on_path_stat_applicable_on_cast(self):
        thread = self.trait_thread(self.stat)
        cast_check = resolve_cast_check(self.sheet.character, self.technique)
        # Premise: the stat is a term the Path adds, not a row on the check type rolled.
        self.assertEqual(cast_check.check_type, get_magic_check_type())
        self.assertFalse(cast_check.check_type.traits.exists())

        result = applicable_threads_for_cast(
            self.sheet.character, self.technique, cast_check=cast_check
        )

        self.assertEqual([(a.thread.pk, a.pull_tier) for a in result], [(thread.pk, 0)])

    def test_trait_thread_on_a_trait_the_cast_does_not_roll_is_left_out(self):
        self.trait_thread(StatTraitFactory())
        cast_check = resolve_cast_check(self.sheet.character, self.technique)

        result = applicable_threads_for_cast(
            self.sheet.character, self.technique, cast_check=cast_check
        )

        self.assertEqual(result, [])

    def test_without_a_cast_check_trait_threads_stay_out_of_the_cast(self):
        self.trait_thread(self.technique_skill)

        self.assertEqual(build_cast_applicable_threads(self.sheet, self.technique), [])

    def test_declared_pull_on_technique_skill_thread_keeps_its_tier(self):
        thread = self.trait_thread(self.technique_skill)
        pull = CastPullDeclaration(tier=2, threads=(thread,))
        cast_check = CastCheck(
            check_type=self.check_type,
            extra_traits=(ExtraTraitTerm(self.technique_skill, Decimal("1.00")),),
        )

        result = build_cast_applicable_threads(
            self.sheet, self.technique, cast_pull=pull, cast_check=cast_check
        )

        self.assertEqual([(a.thread.pk, a.pull_tier) for a in result], [(thread.pk, 2)])


class PaidPullContextTests(CastThreadTraitsBase):
    def test_paid_pull_context_has_involved_traits(self):
        thread = self.trait_thread(self.technique_skill)
        pull = CastPullDeclaration(tier=1, threads=(thread,))

        with patch("world.magic.services.resonance.spend_resonance_for_pull") as spend:
            spend.return_value.resolved_effects = []
            _charge_cast_pull(
                character=self.sheet.character,
                technique=self.technique,
                cast_pull=pull,
                effective_power=5,
            )

        context = spend.call_args.args[3]
        self.assertEqual(set(context.involved_traits), {self.stat.pk, self.technique_skill.pk})
        self.assertEqual(context.involved_techniques, (self.technique.pk,))

    def test_combat_pull_context_has_involved_traits(self):
        thread = self.trait_thread(self.technique_skill)
        pull = CastPullDeclaration(tier=1, threads=(thread,))
        encounter = CombatEncounterFactory()
        participant = CombatParticipantFactory(
            encounter=encounter, character_sheet=self.sheet, status=ParticipantStatus.ACTIVE
        )

        with patch("world.magic.services.resonance.spend_resonance_for_pull") as spend:
            commit_combat_pull(
                pull,
                participant,
                encounter,
                self.technique.pk,
                cast_check=resolve_cast_check(self.sheet.character, self.technique),
            )

        context = spend.call_args.kwargs["action_context"]
        self.assertEqual(set(context.involved_traits), {self.stat.pk, self.technique_skill.pk})
