"""End-to-end test: a thread perk's damage profile lands in combat (#1728, #4458).

Proves the ``CombatTechniqueResolver._apply_damage`` seam folds the active perks'
``ThreadPerkDamageProfile`` rows on a technique's thread in alongside the technique's
own ``TechniqueDamageProfile`` rows — differential assertion: the same combat cast
resolved once with a perk held on the technique's thread and once without must deal
strictly more opponent damage when the perk is held.
"""

from decimal import Decimal
from unittest.mock import MagicMock, patch

from django.test import TestCase

from actions.factories import ActionTemplateFactory
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import make_check_result
from world.combat.constants import ActionCategory
from world.combat.services import resolve_combat_technique
from world.combat.test_helpers import seed_damage_levels
from world.combat.tests.test_combat_magic_integration import _setup_pc_attacking_mook
from world.conditions.factories import DamageSuccessLevelMultiplierFactory
from world.magic.constants import TargetKind
from world.magic.factories import (
    CharacterTechniqueFactory,
    ResonanceFactory,
    ThreadPerkDamageProfileFactory,
    ThreadPerkFactory,
    ThreadPerkHoldingFactory,
)
from world.magic.models import Thread
from world.magic.types import CastCheck
from world.scenes.constants import InteractionMode
from world.scenes.models import Interaction


class PerkCombatDamageE2ETests(TestCase):
    """Differential: a technique with a held perk deals strictly more combat damage (#1728)."""

    @classmethod
    def setUpTestData(cls) -> None:
        seed_damage_levels()
        DamageSuccessLevelMultiplierFactory(
            min_success_level=2, multiplier=Decimal("1.00"), label="Full"
        )

    def _resolve_total_damage(self, *, hold_perk: bool) -> int:
        """Build a fresh combat-cast fixture and return total opponent damage dealt.

        The technique carries its own TechniqueDamageProfile (base_damage=20, via
        the EffectType base_power auto-seed). When ``hold_perk`` is True the
        caster's technique Thread holds a perk carrying its own ThreadPerkDamageProfile
        (base_damage=50) — the resolver should combine both profiles against the opponent.
        """
        participant, action, opponent, _anima, technique, _room = _setup_pc_attacking_mook(
            technique_intensity=5,
            technique_control=10,
            technique_anima_cost=2,
            base_power=20,
            opponent_health=999,
        )
        sheet = participant.character_sheet
        CharacterTechniqueFactory(character=sheet, technique=technique)

        if hold_perk:
            perk = ThreadPerkFactory(name="Combat Damage Perk")
            ThreadPerkDamageProfileFactory(perk=perk, base_damage=50, minimum_success_level=1)
            thread = Thread.objects.create(
                owner=sheet,
                resonance=ResonanceFactory(),
                target_kind=TargetKind.TECHNIQUE,
                target_technique=technique,
                level=30,
            )
            ThreadPerkHoldingFactory(thread=thread, perk=perk)
            sheet.character.threads.invalidate()

        with patch("world.combat.services.perform_check") as mock_perform:
            mock_perform.return_value = MagicMock(success_level=2, outcome=None)
            result = resolve_combat_technique(
                participant=participant,
                action=action,
                fatigue_category=ActionCategory.PHYSICAL,
                cast_check=CastCheck(check_type=MagicMock(), extra_traits=()),
                offense_check_fn=None,
            )

        opponent.refresh_from_db()
        return sum(r.damage_dealt for r in result.damage_results)

    def test_held_perk_deals_its_damage_profile_in_combat(self) -> None:
        """A held perk's ThreadPerkDamageProfile adds to combat damage."""
        bare_damage = self._resolve_total_damage(hold_perk=False)
        perk_damage = self._resolve_total_damage(hold_perk=True)

        self.assertGreater(
            perk_damage,
            bare_damage,
            f"Expected damage with the perk ({perk_damage}) > damage without it "
            f"({bare_damage}) — the perk's damage profile must "
            "land alongside the technique's own.",
        )


class PerkCombatNarrationE2ETests(TestCase):
    """The combat OUTCOME narration surfaces a held perk's cosmetic clause.

    #1728, Task 3.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        seed_damage_levels()
        DamageSuccessLevelMultiplierFactory(
            min_success_level=2, multiplier=Decimal("1.00"), label="Full"
        )

    def test_held_perk_appends_its_clause_to_combat_narration(self) -> None:
        """A cast with a held perk has a combat OUTCOME broadcast that ends with "— <snippet>"."""
        from world.combat.services import _resolve_pc_action

        participant, action, opponent, _anima, technique, _room = _setup_pc_attacking_mook(
            technique_intensity=5,
            technique_control=10,
            technique_anima_cost=2,
            base_power=20,
            opponent_health=999,
        )
        technique.action_template = ActionTemplateFactory(check_type=CheckTypeFactory())
        technique.save()

        sheet = participant.character_sheet
        CharacterTechniqueFactory(character=sheet, technique=technique)

        perk = ThreadPerkFactory(
            name="Combat Narration Perk", narrative_snippet="webs of shimmering silk unfurl"
        )
        thread = Thread.objects.create(
            owner=sheet,
            resonance=ResonanceFactory(),
            target_kind=TargetKind.TECHNIQUE,
            target_technique=technique,
            level=30,
        )
        ThreadPerkHoldingFactory(thread=thread, perk=perk)
        sheet.character.threads.invalidate()

        with patch("world.combat.services.perform_check") as mock_perform:
            mock_perform.return_value = make_check_result(2)
            _resolve_pc_action(participant=participant, action=action, offense_check_fn=None)

        opponent.refresh_from_db()
        narration = Interaction.objects.filter(
            persona__name="Narrator", mode=InteractionMode.OUTCOME
        ).latest("timestamp")

        self.assertIn(
            "— webs of shimmering silk unfurl",
            narration.content,
            "Combat OUTCOME narration must surface the perk's cosmetic snippet, "
            f"got: {narration.content!r}",
        )
