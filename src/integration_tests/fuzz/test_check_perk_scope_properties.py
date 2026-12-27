"""Fuzz: which vow perks raise a check, and by how much (#2536, #5093).

The rules, from ``docs/systems/covenants.md`` and the docstrings of ``perk_scope_matches`` and
``sum_potency_scaled_magnitudes``:

- a perk staff scoped to a check, a kind of mission or a kind of battle action answers only there,
  and one with no scope answers everywhere;
- every perk that answers is worth its authored tenths of one level's width, at the rung of the
  vow thread of whoever holds it. The perks are added up, and a part of a point is dropped once;
- a vow that is not engaged, or a holder with no vow thread worth a rung, adds nothing;
- a perk that answers is announced to the room once, and one that does not is not;
- a perk that helps a covenant mate is sized by its holder's thread and never by the mate's.

The ladder is 18 points at level 1 and 8 more each level, so every rung is 8 points wide.
"""

from __future__ import annotations

from dataclasses import dataclass
from unittest.mock import patch

from evennia import create_object
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import CharacterFactory
from world.battles.constants import BattleActionKind
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.checks.factories import CheckTypeFactory
from world.checks.services import perform_check
from world.covenants.factories import (
    CharacterCovenantRoleFactory,
    CovenantFactory,
    CovenantRoleFactory,
    VowSituationalPerkFactory,
)
from world.covenants.models import CovenantRole
from world.covenants.perks.constants import PerkBeneficiary, PerkEffectKind
from world.covenants.perks.context import SituationContext
from world.magic.factories import ThreadFactory
from world.missions.factories import (
    MissionCategoryFactory,
    MissionInstanceFactory,
    MissionTemplateFactory,
)
from world.scenes.factories import SceneFactory
from world.traits.factories import ensure_level_ladder

#: A character with no class level acts at level 1, which adds half of 18.
LEVEL_ONE_TERM = 9
WIDTH = 8

CHECKS = ("Perception", "Stealth")
KINDS_OF_MISSION = ("heist", "rescue")
BATTLE_ACTIONS = (BattleActionKind.ROUT, BattleActionKind.RALLY)


@dataclass(frozen=True)
class Perk:
    """One perk on the roller's vow: what it is worth and where staff scoped it."""

    tenths: int
    check: str | None = None
    mission: str | None = None
    battle_action: str | None = None


perks = st.lists(
    st.builds(
        Perk,
        tenths=st.integers(min_value=1, max_value=40),
        check=st.sampled_from((None, *CHECKS)),
        mission=st.sampled_from((None, *KINDS_OF_MISSION)),
        battle_action=st.sampled_from((None, *BATTLE_ACTIONS)),
    ),
    max_size=3,
)


class AVowPerkAnswersWhereStaffScopedIt(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        ensure_level_ladder()

    @staticmethod
    def _vow(sheet: CharacterSheet, *, thread_level: int, engaged: bool = True) -> CovenantRole:
        role = CovenantRoleFactory()
        CharacterCovenantRoleFactory(
            character_sheet=sheet, covenant=CovenantFactory(), covenant_role=role, engaged=engaged
        )
        ThreadFactory(owner=sheet, level=thread_level, as_covenant_role_thread=role)
        return role

    @settings(max_examples=25)
    @given(
        authored=perks,
        rolled=st.sampled_from(CHECKS),
        on_a=st.sampled_from((None, *KINDS_OF_MISSION)),
        battle_action=st.sampled_from((None, *BATTLE_ACTIONS)),
        engaged=st.booleans(),
        thread_level=st.sampled_from((5, 10, 110)),
    )
    @example([Perk(15)], "Stealth", None, None, True, 110)
    @example([Perk(15)], "Perception", None, None, True, 110)
    @example([Perk(50)], "Perception", None, None, True, 110)
    @example([Perk(10, check="Perception")], "Perception", None, None, True, 110)
    @example([Perk(20, check="Perception")], "Perception", None, None, True, 110)
    @example([Perk(20, check="Perception")], "Stealth", None, None, True, 110)
    @example([Perk(10, mission="heist")], "Perception", None, None, True, 110)
    @example([Perk(10, mission="heist")], "Perception", "heist", None, True, 110)
    @example([Perk(10, mission="heist")], "Perception", "rescue", None, True, 110)
    @example(
        [Perk(10, battle_action=BattleActionKind.ROUT)],
        "Perception",
        None,
        BattleActionKind.ROUT,
        True,
        110,
    )
    @example(
        [Perk(10, battle_action=BattleActionKind.ROUT)],
        "Perception",
        None,
        BattleActionKind.RALLY,
        True,
        110,
    )
    @example([Perk(10, battle_action=BattleActionKind.ROUT)], "Perception", None, None, True, 110)
    # Two parts of a point make one: 0.8 and 0.8 are 1.6.
    @example([Perk(1), Perk(1)], "Perception", None, None, True, 110)
    @example([Perk(10)], "Perception", None, None, False, 110)
    @example([Perk(10)], "Perception", None, None, True, 5)
    def test_the_perks_that_answer_are_worth_their_tenths_of_a_level(  # noqa: PLR0913
        self,
        authored: list[Perk],
        rolled: str,
        on_a: str | None,
        battle_action: str | None,
        engaged: bool,
        thread_level: int,
    ) -> None:
        character = CharacterFactory()
        sheet = CharacterSheetFactory(character=character)
        checks = {name: CheckTypeFactory(name=name) for name in CHECKS}
        kinds = {name: MissionCategoryFactory(name=name) for name in KINDS_OF_MISSION}
        role = self._vow(sheet, thread_level=thread_level, engaged=engaged)
        for perk in authored:
            VowSituationalPerkFactory(
                covenant_role=role,
                beneficiary=PerkBeneficiary.SELF,
                effect_kind=PerkEffectKind.CHECK_BONUS,
                magnitude_tenths=perk.tenths,
                check_type=checks.get(perk.check),
                mission_category=kinds.get(perk.mission),
                battle_action_kind=perk.battle_action or "",
            )
        mission = None
        if on_a is not None:
            template = MissionTemplateFactory()
            template.categories.add(kinds[on_a])
            mission = MissionInstanceFactory(template=template)
        situation = SituationContext(
            holder=sheet,
            subject=sheet,
            target=None,
            resolution=None,
            mission=mission,
            battle_action_kind=battle_action,
        )

        answering = [
            perk.tenths
            for perk in authored
            if perk.check in (None, rolled)
            and perk.mission in (None, on_a)
            and perk.battle_action in (None, battle_action)
        ]
        worth = sum(answering) * WIDTH // 10 if engaged and thread_level >= 10 else 0
        self.assertEqual(
            perform_check(character, checks[rolled], situation_ctx=situation).total_points,
            LEVEL_ONE_TERM + worth,
        )
        # A roll nobody described a situation for hears from no perk.
        self.assertEqual(perform_check(character, checks[rolled]).total_points, LEVEL_ONE_TERM)

    @settings(max_examples=25)
    @given(
        scopes=st.lists(st.sampled_from((None, *CHECKS)), max_size=3),
        rolled=st.sampled_from(CHECKS),
    )
    @example(scopes=["Perception"], rolled="Perception")
    @example(scopes=["Perception", "Stealth", None], rolled="Perception")
    @example(scopes=["Stealth"], rolled="Perception")
    def test_each_perk_that_answers_is_announced_once_and_no_other_is(
        self, scopes: list[str | None], rolled: str
    ) -> None:
        checks = {name: CheckTypeFactory(name=name) for name in CHECKS}
        character = CharacterFactory(
            location=create_object("typeclasses.rooms.Room", key="<the hall>", nohome=True)
        )
        sheet = CharacterSheetFactory(character=character)
        role = self._vow(sheet, thread_level=110)
        named = [
            VowSituationalPerkFactory(
                covenant_role=role,
                beneficiary=PerkBeneficiary.SELF,
                effect_kind=PerkEffectKind.CHECK_BONUS,
                magnitude_tenths=10,
                check_type=checks.get(scope),
            ).name
            for scope in scopes
        ]
        situation = SituationContext(holder=sheet, subject=sheet, target=None, resolution=None)

        with patch.object(character, "msg") as told:
            perform_check(character, checks[rolled], situation_ctx=situation)

        # She stands in the room the lines are told to, so her terminal shows them all.
        lines = [call.kwargs["text"][0] for call in told.call_args_list if "text" in call.kwargs]
        answering = [
            name for name, scope in zip(named, scopes, strict=True) if scope in (None, rolled)
        ]
        self.assertEqual(sorted(line.split(":")[0] for line in lines), sorted(answering))

    @settings(max_examples=25)
    @given(
        tenths=st.integers(min_value=1, max_value=40),
        holders_thread=st.sampled_from((5, 110)),
        her_thread=st.sampled_from((5, 110)),
        in_the_room=st.booleans(),
    )
    @example(tenths=10, holders_thread=110, her_thread=110, in_the_room=True)
    @example(tenths=10, holders_thread=5, her_thread=110, in_the_room=True)
    @example(tenths=10, holders_thread=110, her_thread=5, in_the_room=True)
    def test_a_covenant_mates_perk_is_sized_by_the_mates_own_thread(
        self, tenths: int, holders_thread: int, her_thread: int, in_the_room: bool
    ) -> None:
        room = create_object("typeclasses.rooms.Room", key="<the hall>", nohome=True)
        away = create_object("typeclasses.rooms.Room", key="<elsewhere>", nohome=True)
        SceneFactory(room=room)
        covenant = CovenantFactory()
        sheets = []
        for level, place in ((her_thread, room), (holders_thread, room if in_the_room else away)):
            character = CharacterFactory(location=place)
            sheet = CharacterSheetFactory(character=character)
            role = CovenantRoleFactory(covenant_type=covenant.covenant_type)
            CharacterCovenantRoleFactory(
                character_sheet=sheet, covenant=covenant, covenant_role=role, engaged=True
            )
            ThreadFactory(owner=sheet, level=level, as_covenant_role_thread=role)
            sheets.append(sheet)
        her = sheets[0]
        VowSituationalPerkFactory(
            covenant_role=role,
            beneficiary=PerkBeneficiary.COVENANT_ALLIES,
            effect_kind=PerkEffectKind.CHECK_BONUS,
            magnitude_tenths=tenths,
            check_type=None,
        )

        situation = SituationContext(holder=her, subject=her, target=None, resolution=None)
        total = perform_check(
            her.character, CheckTypeFactory(name="Perception"), situation_ctx=situation
        ).total_points

        helped = in_the_room and holders_thread >= 10
        self.assertEqual(total, LEVEL_ONE_TERM + (tenths * WIDTH // 10 if helped else 0))
