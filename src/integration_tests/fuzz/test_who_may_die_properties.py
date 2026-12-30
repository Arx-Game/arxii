"""Fuzz: whose death is allowed, how a dying character slips away, and a death put off.

The rules (#1479, #5664, #4098, ADR-0023, ADR-4418), as the peril services state them:

    "Harm with no attacker can kill; a source that is the victim counts as none." Death is
    refused when "there is no attacker and the victim is a player's character whose player is
    not connected"; when "the attacker is a PC AND the victim is PvP-protected", which is
    "a player character and any character with a roster entry that is not a story NPC", while
    "a PC source against a story NPC is permitted, whoever is playing it"; when "the victim
    carries an active death_deferred condition"; and when "the victim is story-critical and
    the attacker is not a participant, or there is no attacker".
    A player counts as one whether or not she is connected: the test is the open tenure.
    Bleeding out: "non-terminal: resist check, advance stage on failure"; at the last stage
    "death is reachable only when death_is_permitted; otherwise the victim stabilises and the
    Bleeding-Out condition is cleared". A victim left behind is resolved the same way.
    A death Soulfray made certain: story protection "means this death never happens at all";
    a deferring condition puts it off "to the encounter's end" and the player is told; it
    lands when "the LAST death_deferred condition on the character ends"; and an abandoned
    encounter means "nobody dies from it".

The oracles are those sentences over the names of the people involved, never over the rows.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from unittest.mock import MagicMock, patch

from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import AccountFactory, CharacterFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.checks.factories import CheckTypeFactory
from world.checks.models import CheckType
from world.checks.test_helpers import force_check_outcome
from world.conditions.factories import (
    BleedingOutConditionFactory,
    ConditionInstanceFactory,
    ConditionStageFactory,
    ConditionTemplateFactory,
)
from world.conditions.models import ConditionInstance, ConditionTemplate
from world.conditions.services import remove_condition
from world.magic.factories import AudereThresholdFactory, wire_audere_power_multipliers
from world.mechanics.factories import DeathDeferredPropertyFactory
from world.roster.factories import RosterEntryFactory, RosterFactory, RosterTenureFactory
from world.roster.models.choices import RosterType
from world.stories.factories import (
    StoryFactory,
    StoryParticipationFactory,
    StoryProtectedSubjectFactory,
)
from world.stories.models import StoryProtectedSubject
from world.stories.types import StoryStatus
from world.traits.factories import CheckOutcomeFactory
from world.vitals.constants import (
    POOL_ABANDONMENT_ENEMY,
    POOL_ABANDONMENT_ENVIRONMENTAL,
    POOL_ABANDONMENT_PVP,
    CharacterLifeState,
)
from world.vitals.factories import (
    CharacterVitalsFactory,
    create_abandonment_pools,
    create_bleed_out_terminal_pool,
)
from world.vitals.models import CharacterVitals
from world.vitals.peril_resolution import death_is_permitted, select_abandonment_pool
from world.vitals.services import (
    _mark_dead,
    advance_bleed_out,
    apply_pending_certain_death,
    clear_pending_certain_death,
    defer_or_apply_certain_death,
    resolve_abandonment,
)

PLAYER_HERE, PLAYER_AWAY = "a player at the keyboard", "a player who is away"
UNHELD = "a roster character nobody plays"
PLAYED_NPC, NPC = "a story NPC a Guide plays", "an NPC"
NOBODY, HERSELF = "nobody", "the victim herself"
CREATURE, DRIVEN_CREATURE = "a creature", "a creature a player drives"

VICTIMS = [PLAYER_HERE, PLAYER_AWAY, UNHELD, PLAYED_NPC, NPC]
ATTACKERS = [
    NOBODY,
    HERSELF,
    PLAYER_HERE,
    PLAYER_AWAY,
    PLAYED_NPC,
    NPC,
    CREATURE,
    DRIVEN_CREATURE,
]
#: A creature has no sheet, so it can take no part in a story.
CREATURES = {CREATURE, DRIVEN_CREATURE}
#: The attackers a player stands behind, and the victims no such attacker may kill.
PLAYERS = {PLAYER_HERE, PLAYER_AWAY, DRIVEN_CREATURE}
SAFE_FROM_PLAYERS = {PLAYER_HERE, PLAYER_AWAY, UNHELD}

#: What can happen around a death Soulfray made certain.
HOLDS = ("Audere", "Majora")
CERTAIN, FIGHT_ABANDONED = "the death is certain", "the fight is abandoned"
STORY_PROTECTS, STORY_ENDS = "a story protects her", "the story is over"
KILLED_OTHERWISE = "something else kills her"


def body_of(kind: str) -> ObjectDB:
    """A character of ``kind``, as the game stores one."""
    character = CharacterFactory()
    if kind == DRIVEN_CREATURE:
        character.db_account = AccountFactory()
        character.save()
    if kind in CREATURES:
        return character
    sheet = CharacterSheetFactory(character=character)
    if kind == NPC:
        return character
    shelf = {PLAYED_NPC: RosterType.NPC, UNHELD: RosterType.AVAILABLE}.get(kind, RosterType.ACTIVE)
    entry = RosterEntryFactory(character_sheet=sheet, roster=RosterFactory(roster_type=shelf))
    if kind != UNHELD:
        tenure = RosterTenureFactory(roster_entry=entry, end_date=None)
        if kind != PLAYER_AWAY:
            # Evennia clears the account from the body when the player disconnects.
            character.db_account = tenure.player_data.account
            character.save()
    return character


def may_die(victim: str, attacker: str, *, deferred: bool, story: str) -> bool:
    """The rule, read off the names."""
    nobody = attacker in {NOBODY, HERSELF}
    if deferred or story == "protects her":
        return False
    if story == "is the attacker's too" and (nobody or attacker in CREATURES):
        return False
    if nobody:
        return victim != PLAYER_AWAY
    return not (attacker in PLAYERS and victim in SAFE_FROM_PLAYERS)


class WhoseDeathIsAllowed(HypothesisTestCase):
    """Every victim against every attacker, and the last roll that follows."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        create_abandonment_pools()
        create_bleed_out_terminal_pool()
        CheckTypeFactory(name="Hold On")
        BleedingOutConditionFactory()
        putting_off = ConditionTemplateFactory(name="Not Yet")
        putting_off.properties.add(DeathDeferredPropertyFactory())
        flush_cache()

    def _dying(self, body: ObjectDB, source: ObjectDB | None, stages: int = 1) -> CharacterSheet:
        """``body`` below 0 health and at the first of ``stages`` stages of bleeding out."""
        sheet = body.sheet_data
        CharacterVitalsFactory(character_sheet=sheet, health=-5, max_health=100)
        condition = BleedingOutConditionFactory()
        rows = [
            ConditionStageFactory(
                condition=condition,
                stage_order=order,
                resist_check_type=CheckType.objects.get(name="Hold On"),
                resist_difficulty_level=1,
                rounds_to_next=None,
            )
            for order in range(1, stages + 1)
        ]
        ConditionInstanceFactory(
            target=body, condition=condition, current_stage=rows[0], source_character=source
        )
        return sheet

    def _peril(self, sheet: CharacterSheet) -> ConditionInstance | None:
        return ConditionInstance.objects.filter(
            target=sheet.character, condition=BleedingOutConditionFactory()
        ).first()

    @staticmethod
    def _dead(sheet: CharacterSheet) -> bool:
        vitals = CharacterVitals.objects.get(character_sheet=sheet)
        vitals.refresh_from_db()
        dead = vitals.life_state == CharacterLifeState.DEAD
        assert (vitals.died_at is not None) == dead
        return dead

    @settings(max_examples=120)
    @given(
        victim=st.sampled_from(VICTIMS),
        attacker=st.sampled_from(ATTACKERS),
        deferred=st.booleans(),
        story=st.sampled_from(["none", "protects her", "is the attacker's too"]),
        left_behind=st.booleans(),
        grade=st.integers(-1, 1),
    )
    @example(PLAYER_HERE, PLAYER_AWAY, False, "none", True, -1)
    @example(PLAYER_HERE, PLAYER_AWAY, False, "none", False, -1)
    @example(PLAYER_HERE, NPC, False, "none", True, -1)
    @example(PLAYER_HERE, NPC, False, "none", False, -1)
    @example(PLAYER_AWAY, NOBODY, False, "none", False, -1)
    @example(PLAYER_HERE, NOBODY, False, "none", False, -1)
    @example(PLAYER_HERE, NOBODY, False, "none", True, -1)
    @example(NPC, PLAYER_HERE, False, "none", False, -1)
    @example(UNHELD, PLAYER_HERE, False, "none", False, -1)
    @example(NPC, NPC, True, "none", False, -1)
    @example(NPC, NPC, False, "protects her", False, -1)
    @example(NPC, NPC, False, "is the attacker's too", False, -1)
    def test_the_last_failed_roll_kills_only_where_death_is_allowed(  # noqa: PLR0913
        self,
        victim: str,
        attacker: str,
        deferred: bool,
        story: str,
        left_behind: bool,
        grade: int,
    ) -> None:
        flush_cache()
        body = body_of(victim)
        if attacker == HERSELF:
            source = body
        else:
            source = None if attacker == NOBODY else body_of(attacker)
        sheet = self._dying(body, source)
        if deferred:
            ConditionInstanceFactory(
                target=body, condition=ConditionTemplate.objects.get(name="Not Yet")
            )
        if story != "none":
            tale = StoryFactory(status=StoryStatus.ACTIVE)
            StoryProtectedSubjectFactory(story=tale, subject_sheet=sheet)
            if story == "is the attacker's too" and attacker not in {NOBODY, *CREATURES}:
                StoryParticipationFactory(story=tale, character=source.sheet_data)
        allowed = may_die(victim, attacker, deferred=deferred, story=story)
        if attacker in PLAYERS and victim in SAFE_FROM_PLAYERS:
            pool = POOL_ABANDONMENT_PVP
        elif attacker in {NOBODY, HERSELF}:
            pool = POOL_ABANDONMENT_ENVIRONMENTAL
        else:
            pool = POOL_ABANDONMENT_ENEMY
        resolve = resolve_abandonment if left_behind else advance_bleed_out
        outcome = CheckOutcomeFactory(name=f"Hold On {grade}", success_level=grade)

        seated = 1 if victim in {PLAYER_HERE, PLAYED_NPC} else 0
        with patch.object(body.sessions, "count", return_value=seated):
            assert death_is_permitted(victim_sheet=sheet, source_character=source) == allowed
            assert select_abandonment_pool(source, victim_sheet=sheet).name == pool
            with force_check_outcome(outcome):
                died = resolve(sheet)

        assert died == (allowed and grade < 0)
        assert self._dead(sheet) == died
        # Dead or saved, she is no longer dying, so the danger round can end. A death that is
        # held off waits: she is still dying when the hold ends.
        assert (self._peril(sheet) is not None) == deferred

    @settings(max_examples=60)
    @given(
        stages=st.integers(1, 4),
        grades=st.lists(st.integers(-1, 1), min_size=1, max_size=8),
    )
    @example(stages=2, grades=[-1, -1])
    @example(stages=2, grades=[1, -1, 0, -1])
    @example(stages=2, grades=[-1, 1, -1])
    def test_each_failed_roll_is_one_stage_and_a_held_one_is_none(
        self, stages: int, grades: list[int]
    ) -> None:
        flush_cache()
        sheet = self._dying(body_of(NPC), body_of(NPC), stages)

        stage, dead = 1, False
        for grade in grades:
            outcome = CheckOutcomeFactory(name=f"Hold On {grade}", success_level=grade)
            with force_check_outcome(outcome):
                died = advance_bleed_out(sheet)

            last_roll = stage == stages
            dead = last_roll and grade < 0
            assert died == dead == self._dead(sheet)
            peril = self._peril(sheet)
            if last_roll:
                assert peril is None
                break
            stage += grade < 0
            assert peril is not None
            peril.refresh_from_db()
            assert peril.current_stage.stage_order == stage

    @settings(max_examples=15)
    @given(stages=st.integers(1, 3), left_behind=st.booleans(), bleeding=st.booleans())
    def test_with_no_peril_or_no_roll_written_for_it_nothing_happens(
        self, stages: int, left_behind: bool, bleeding: bool
    ) -> None:
        """She was rescued first, or staff wrote no check for the stage."""
        flush_cache()
        sheet = self._dying(body_of(NPC), body_of(NPC), stages)
        peril = self._peril(sheet)
        if bleeding:
            peril.current_stage.resist_check_type = None
            peril.current_stage.save()
        else:
            peril.delete()

        assert not (resolve_abandonment if left_behind else advance_bleed_out)(sheet)

        assert not self._dead(sheet)
        held = self._peril(sheet)
        assert (held is not None) == bleeding
        assert held is None or held.current_stage.stage_order == 1


@dataclass
class Fate:
    """What the rules say became of her, step by step, told without a database."""

    holding: set[str] = field(default_factory=set)
    protected: bool = False
    owed: bool = False
    dead: bool = False
    told: bool = False

    def after(self, step: str) -> bool:
        """Move on by ``step``; True when a certain death was put off or an owed one cancelled."""
        if step in HOLDS:
            self.holding.add(step)
        elif step.removesuffix(" ends") in HOLDS:
            self._let_go(step.removesuffix(" ends"))
        elif step in {STORY_PROTECTS, STORY_ENDS}:
            self.protected = step == STORY_PROTECTS
        elif step == KILLED_OTHERWISE:
            self.dead = True
        elif step == FIGHT_ABANDONED:
            was_owed, self.owed = self.owed, False
            return was_owed
        elif not self.dead:
            self.owed = bool(self.holding) and not self.protected
            self.dead = not self.holding and not self.protected
            self.told = self.told or self.owed
            return self.owed
        return False

    def _let_go(self, hold: str) -> None:
        held = hold in self.holding
        self.holding.discard(hold)
        if held and self.owed and not self.holding:
            self.owed = False
            self.dead = self.dead or not self.protected


class ADeathMadeCertain(HypothesisTestCase):
    """Soulfray took her; Audere holds it off until the fight is over."""

    LINE = "The candle is already out."

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        audere, majora = wire_audere_power_multipliers()
        AudereThresholdFactory(deferred_death_text=cls.LINE)
        cls.hold_pks = dict(zip(HOLDS, (audere.pk, majora.pk), strict=True))
        flush_cache()

    def _play(self, step: str, sheet: CharacterSheet) -> bool:
        """The same step in the game; the answer its service gave, or False."""
        hold = step.removesuffix(" ends")
        if hold in HOLDS:
            template = ConditionTemplate.objects.get(pk=self.hold_pks[hold])
            held = ConditionInstance.objects.filter(target=sheet.character, condition=template)
            if step == hold and not held.exists():
                ConditionInstanceFactory(target=sheet.character, condition=template)
            elif step != hold and held.exists():
                remove_condition(sheet.character, template)
        elif step in {STORY_PROTECTS, STORY_ENDS}:
            protection = StoryProtectedSubject.objects.get(subject_sheet=sheet)
            protection.is_active = step == STORY_PROTECTS
            protection.save()
        elif step == KILLED_OTHERWISE:
            _mark_dead(sheet)
        elif step == FIGHT_ABANDONED:
            return clear_pending_certain_death(sheet)
        else:
            return defer_or_apply_certain_death(sheet)
        return False

    @settings(max_examples=100)
    @given(
        steps=st.lists(
            st.sampled_from(
                [
                    *HOLDS,
                    *(f"{hold} ends" for hold in HOLDS),
                    CERTAIN,
                    STORY_PROTECTS,
                    STORY_ENDS,
                    FIGHT_ABANDONED,
                    KILLED_OTHERWISE,
                ]
            ),
            min_size=1,
            max_size=9,
        )
    )
    @example(steps=[CERTAIN])
    @example(steps=["Audere", CERTAIN, "Audere ends"])
    @example(steps=["Audere", "Majora", CERTAIN, "Audere ends", "Majora ends"])
    @example(steps=[STORY_PROTECTS, CERTAIN])
    @example(steps=["Audere", STORY_PROTECTS, CERTAIN, STORY_ENDS, "Audere ends"])
    @example(steps=["Audere", CERTAIN, STORY_PROTECTS, "Audere ends", STORY_ENDS])
    @example(steps=["Audere", CERTAIN, FIGHT_ABANDONED, "Audere ends"])
    @example(steps=["Audere", CERTAIN, KILLED_OTHERWISE, "Audere ends"])
    @example(steps=[FIGHT_ABANDONED])
    def test_it_lands_when_nothing_holds_it_off_and_never_on_the_protected(
        self, steps: list[str]
    ) -> None:
        flush_cache()
        sheet = CharacterSheetFactory()
        sheet.character.msg = MagicMock()
        CharacterVitalsFactory(character_sheet=sheet)
        StoryProtectedSubjectFactory(
            story=StoryFactory(status=StoryStatus.ACTIVE), subject_sheet=sheet, is_active=False
        )

        fate = Fate()
        for step in steps:
            expected = fate.after(step)

            assert self._play(step, sheet) == expected

            vitals = CharacterVitals.objects.get(character_sheet=sheet)
            vitals.refresh_from_db()
            assert (vitals.life_state == CharacterLifeState.DEAD) == fate.dead
            assert vitals.death_certain_pending == fate.owed
            # Asked while something holds it off, or with none owed, it kills nobody.
            if not fate.owed or fate.holding:
                assert not apply_pending_certain_death(sheet)

        lines = [call.args[0] for call in sheet.character.msg.call_args_list if call.args]
        assert (self.LINE in lines) == fate.told
