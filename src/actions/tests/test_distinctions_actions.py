"""Tests for GMAwardDistinctionAction (#2037, #2628) — the JUNIOR-tier GM distinction award.

#2628 update: the action now goes through the SheetUpdateRequest framework
and charges XP on the sign-based model. Tests give the target an XP tracker
and mock the advancement gate.
"""

from __future__ import annotations

from unittest.mock import patch

from django.test import TestCase, tag

from actions.definitions.distinctions import (
    GMAwardDistinctionAction,
    ReviewSheetUpdateRequestAction,
)
from actions.types import PersonInput
from evennia_extensions.factories import AccountFactory, CharacterFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.distinctions.factories import (
    CharacterDistinctionFactory,
    DistinctionFactory,
    SheetUpdateRequestFactory,
)
from world.distinctions.models import CharacterDistinction
from world.distinctions.types import DistinctionOrigin, SheetUpdateRequestStatus
from world.gm.constants import GMLevel
from world.gm.factories import GMProfileFactory, GMTableFactory, GMTableMembershipFactory
from world.narrative.models import NarrativeMessage
from world.progression.models.rewards import ExperiencePointsData
from world.roster.factories import RosterEntryFactory, RosterTenureFactory, grant_test_tenure


class GMAwardDistinctionActionTests(TestCase):
    def _gm_actor(self, level: str, *, db_key: str = "AwardDistinctionGM") -> object:
        actor = CharacterFactory(db_key=db_key)
        CharacterSheetFactory(character=actor)
        entry = RosterEntryFactory(character_sheet__character=actor)
        tenure = RosterTenureFactory(roster_entry=entry, end_date=None)
        GMProfileFactory(account=tenure.player_data.account, level=level)
        return actor

    def _staff_actor(self, *, db_key: str = "AwardDistinctionStaff") -> object:
        account = AccountFactory(username=f"account_{db_key}", is_staff=True)
        actor = CharacterFactory(db_key=db_key)
        actor.db_account = account
        actor.save()
        return actor

    def setUp(self) -> None:
        self.target = CharacterFactory(db_key="AwardDistinctionTarget")
        self.target_sheet = CharacterSheetFactory(character=self.target)
        self.target_account = AccountFactory(username="award_target_acct")
        self.target.account = self.target_account
        self.target.save()
        grant_test_tenure(self.target_sheet, self.target_account)
        ExperiencePointsData.objects.get_or_create(
            account=self.target_account,
            defaults={"total_earned": 100, "total_spent": 0},
        )
        self.distinction = DistinctionFactory(
            name="Silver Tongue", slug="silver-tongue", cost_per_rank=10, max_rank=3
        )
        self._patcher = patch("world.magic.services.alterations.enforce_advancement_gate")
        self._patcher.start()

    def tearDown(self) -> None:
        self._patcher.stop()

    def _run(self, actor, **kwargs):
        defaults = {
            "target": PersonInput(self.target, self.target_sheet.primary_persona),
            "distinction": self.distinction,
        }
        defaults.update(kwargs)
        return GMAwardDistinctionAction().run(actor, **defaults)

    def test_junior_gm_awards_distinction(self) -> None:
        actor = self._gm_actor(GMLevel.JUNIOR)
        result = self._run(actor)

        assert result.success is True
        cd = CharacterDistinction.objects.get(
            character=self.target.sheet_data, distinction=self.distinction
        )
        assert cd.rank == 1
        assert cd.origin == DistinctionOrigin.GM_AWARD
        # Narration fired: the grant seam creates a NarrativeMessage for the target.
        assert NarrativeMessage.objects.filter(
            deliveries__recipient_character_sheet=self.target_sheet
        ).exists()

    def test_starting_gm_below_junior_tier_is_blocked(self) -> None:
        actor = self._gm_actor(GMLevel.STARTING)
        result = self._run(actor)

        assert result.success is False
        assert "Junior GM" in result.message
        assert not CharacterDistinction.objects.filter(character=self.target.sheet_data).exists()

    def test_missing_gm_profile_is_blocked(self) -> None:
        actor = CharacterFactory(db_key="AwardDistinctionNoProfile")
        actor.db_account = AccountFactory(username="award_distinction_no_profile", is_staff=False)
        actor.save()
        result = self._run(actor)

        assert result.success is False
        assert result.message == "GM trust required."
        assert not CharacterDistinction.objects.filter(character=self.target.sheet_data).exists()

    def test_staff_bypass_without_gm_profile_awards(self) -> None:
        actor = self._staff_actor()
        result = self._run(actor)

        assert result.success is True
        assert CharacterDistinction.objects.filter(
            character=self.target.sheet_data, distinction=self.distinction
        ).exists()

    @tag("regression")
    def test_a_gm_out_of_the_game_awards_nothing_to_a_character_they_play(self) -> None:
        """Regression for #5034. The web acts for a character nobody has puppeted, whose own
        account is empty, and the rule about a GM's own character then asked nobody."""
        actor = self._gm_actor(GMLevel.JUNIOR, db_key="AwardDistinctionAway")
        assert actor.account is None

        for remove in (False, True):
            own = self._run(
                actor, target=PersonInput(actor, actor.sheet_data.primary_persona), remove=remove
            )
            assert own.success is False
            assert "your own character" in own.message
        assert not CharacterDistinction.objects.filter(character=actor.sheet_data).exists()

        other = self._run(actor)
        assert other.success is True, other.message

    def test_re_award_ranks_up(self) -> None:
        CharacterDistinctionFactory(
            character=self.target.sheet_data,
            distinction=self.distinction,
            rank=1,
            origin=DistinctionOrigin.CHARACTER_CREATION,
        )
        actor = self._staff_actor(db_key="AwardDistinctionStaffRankUp")
        result = self._run(actor)

        assert result.success is True
        cd = CharacterDistinction.objects.get(
            character=self.target.sheet_data, distinction=self.distinction
        )
        assert cd.rank == 2
        # Rank-up never rewrites the original acquisition origin (seam behavior,
        # ratified in the Task 1 tests).
        assert cd.origin == DistinctionOrigin.CHARACTER_CREATION

    def test_explicit_rank_validated_but_grant_advances_one_step(self) -> None:
        # #2628: the request framework calls grant_distinction with rank=None
        # (advance one step). An explicit rank is validated against max_rank
        # but the actual rank comes from grant_distinction's advance-one-step.
        actor = self._staff_actor(db_key="AwardDistinctionStaffRank3")
        result = self._run(actor, rank=3)

        assert result.success is True
        cd = CharacterDistinction.objects.get(
            character=self.target.sheet_data, distinction=self.distinction
        )
        # New grant at rank 1 (advance one step from nothing).
        assert cd.rank == 1

    def test_rank_above_max_rank_is_rejected_naming_max(self) -> None:
        actor = self._staff_actor(db_key="AwardDistinctionStaffRank9")
        result = self._run(actor, rank=9)

        assert result.success is False
        assert "maximum rank of 3" in result.message
        assert not CharacterDistinction.objects.filter(character=self.target.sheet_data).exists()

    def test_exclusion_violation_surfaces_user_message(self) -> None:
        rival = DistinctionFactory(name="Rival Trait", slug="rival-trait")
        self.distinction.mutually_exclusive_with.add(rival)
        CharacterDistinctionFactory(character=self.target.sheet_data, distinction=rival, rank=1)

        actor = self._staff_actor(db_key="AwardDistinctionStaffExcl")
        result = self._run(actor)

        assert result.success is False
        # The one lock pattern (#4979): the player could swap the blocking pick.
        assert "Unavailable because mutually exclusive with" in result.message
        assert not CharacterDistinction.objects.filter(
            character=self.target.sheet_data, distinction=self.distinction
        ).exists()


class ReviewSheetUpdateRequestActionTableAccessTests(TestCase):
    """The #2631 table-access gate on ``ReviewSheetUpdateRequestAction`` (fix round 1).

    Exercises ``_reviewer_has_table_access`` (now ``account_is_table_gm_for_sheet``)
    through the actual action, not just a unit test of the extracted function —
    nothing previously covered this call site. ``decision="deny"`` is used
    throughout: it has no XP/advancement-gate preconditions, so these tests stay
    focused on the gate itself.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        cls.sheet = CharacterSheetFactory()
        cls.table_gm = GMProfileFactory(level=GMLevel.JUNIOR)
        table = GMTableFactory(gm=cls.table_gm)
        GMTableMembershipFactory(table=table, persona=cls.sheet.primary_persona)
        cls.stranger_gm = GMProfileFactory(level=GMLevel.JUNIOR)

    def _actor_for_account(self, account: object, *, db_key: str) -> object:
        """A character wired so BOTH ``.account`` (plain Evennia FK) and
        ``.active_account`` (the roster-tenure walk ``MinimumGMLevelPrerequisite``
        reads) resolve to ``account``. ``account`` must already carry whatever
        ``GMProfile``/staff standing the test needs — this helper does not create one.
        """
        actor = CharacterFactory(db_key=db_key)
        CharacterSheetFactory(character=actor)
        entry = RosterEntryFactory(character_sheet__character=actor)
        RosterTenureFactory(roster_entry=entry, player_data__account=account, end_date=None)
        actor.db_account = account
        actor.save()
        return actor

    def _run(self, actor: object, req) -> object:
        return ReviewSheetUpdateRequestAction().run(actor, request_id=req.pk, decision="deny")

    def test_table_gm_may_review(self) -> None:
        req = SheetUpdateRequestFactory(character_sheet=self.sheet)
        actor = self._actor_for_account(self.table_gm.account, db_key="TableGMReviewer")

        result = self._run(actor, req)

        assert result.success is True, result.message
        req.refresh_from_db()
        assert req.status == SheetUpdateRequestStatus.DENIED

    def test_unrelated_gm_may_not_review(self) -> None:
        req = SheetUpdateRequestFactory(character_sheet=self.sheet)
        actor = self._actor_for_account(self.stranger_gm.account, db_key="StrangerGMReviewer")

        result = self._run(actor, req)

        assert result.success is False
        assert "your own tables" in result.message
        req.refresh_from_db()
        assert req.status == SheetUpdateRequestStatus.PENDING

    @tag("regression")
    def test_a_gm_may_not_review_their_own_characters_request(self) -> None:
        """Regression for #5034. A GM's character at the GM's own table was theirs to approve."""
        actor = self._actor_for_account(self.table_gm.account, db_key="OwnCharacterReviewer")
        GMTableMembershipFactory(
            table=GMTableFactory(gm=self.table_gm), persona=actor.sheet_data.primary_persona
        )
        req = SheetUpdateRequestFactory(character_sheet=actor.sheet_data)

        result = self._run(actor, req)

        assert result.success is False
        assert "your own character" in result.message
        req.refresh_from_db()
        assert req.status == SheetUpdateRequestStatus.PENDING

    @tag("regression")
    def test_the_rules_hold_for_a_gm_who_is_not_in_the_game(self) -> None:
        """Regression for #5034. With no puppet the request had no reviewer to check, and
        anyone passed."""
        own = self._actor_for_account(self.table_gm.account, db_key="AwayTableGM")
        stranger = self._actor_for_account(self.stranger_gm.account, db_key="AwayStrangerGM")
        for actor in (own, stranger):
            actor.db_account = None
            actor.save()
        GMTableMembershipFactory(
            table=GMTableFactory(gm=self.table_gm), persona=own.sheet_data.primary_persona
        )
        theirs = SheetUpdateRequestFactory(character_sheet=self.sheet)
        its_own = SheetUpdateRequestFactory(character_sheet=own.sheet_data)

        assert "your own character" in self._run(own, its_own).message
        assert "your own tables" in self._run(stranger, theirs).message
        for req in (theirs, its_own):
            req.refresh_from_db()
            assert req.status == SheetUpdateRequestStatus.PENDING

        assert self._run(own, theirs).success is True
        theirs.refresh_from_db()
        assert theirs.reviewed_by == self.table_gm.account

    def test_staff_may_review(self) -> None:
        req = SheetUpdateRequestFactory(character_sheet=self.sheet)
        staff_account = AccountFactory(username="distinction_review_staff", is_staff=True)
        actor = CharacterFactory(db_key="DistinctionReviewStaff")
        actor.db_account = staff_account
        actor.save()

        result = self._run(actor, req)

        assert result.success is True, result.message
        req.refresh_from_db()
        assert req.status == SheetUpdateRequestStatus.DENIED
