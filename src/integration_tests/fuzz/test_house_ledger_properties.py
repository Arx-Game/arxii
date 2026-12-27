"""Fuzz: a house's books, from the week's pools to its members' purses (#5697).

The rules come from ``world.currency.services``, the comments in ``world.currency.constants``
and the Income lever row of ``docs/systems/mechanics.md``:

    Accrual (ADR-0081): "income never lands passively"; it amasses in the pool with no cap.
    Collection: the pools zero "the moment the attempt happens". The bands land 110 percent on
        a critical, 100 clean, 85 skimmed, 35 waylaid; below that is catastrophe, where
        "nothing lands, the pool is gone". Graft leaks its percent off the collected amount.
        Each stream's share of the net is declared.
    The run's difficulty: Normal, moved by crime less order, "each point a tenth of a level, held
        between Trivial and Harrowing"; "the run is as hard as its worst stop".
    Debt: arrears are withheld at the source, "oldest debt first", "capped at the income
        available ... never seizure". ``diverting`` debts are skipped and their arrears grow.
        Nothing mechanical sets ``in_default``. Interest is 50 basis points a month, a quarter of
        it each week.
    Obligations take a percent of what was DECLARED, once for each declaration.
    Distribution: 13 percent of gross to debt principal, oldest first, then 50 percent of what
        is left of the landed coin to the members played within 8 days, one share a character.
        "The pool stays the ceiling and it is the bonus that bends to it, never a plain share:
        every member is paid up to their split first, then what the split left on the table tops
        up the members whose lever asked for more, in membership order, until the pool is spent."
        Half of the landed materials are split the same way with no lever.
    Auto-sale: stock over 5,000 sells its excess at the house's asking price (40 percent when
        never set), and an excess worth less than a copper is left alone.
    Graft never goes below 1 percent.
    Contracts: a notarized one costs its proposer 1,000 and needs a notary; two missed cycles in
        a row default it, and then its lien takes its percent of the stream's gross from the
        pool. "Handshake contracts are never settled."
"""

from __future__ import annotations

from datetime import timedelta

from django.core.exceptions import ValidationError
from django.utils import timezone
from evennia.utils.idmapper.models import flush_cache
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import AccountFactory
from world.areas.factories import AreaFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.checks.gm_words import gm_word_difficulty
from world.checks.test_helpers import force_check_outcome
from world.currency.constants import ContractFormality, ContractStatus, IncomeStreamKind
from world.currency.models import (
    CharacterPurse,
    Contract,
    ContractTerm,
    ContributionRecord,
    CurrencyTransfer,
    DebtInstrument,
    IncomeDeclaration,
    OrganizationTreasury,
    OrgEconomicsProfile,
    OrgIncomeStream,
    OrgObligation,
)
from world.currency.services import (
    accrue_monthly_interest,
    auto_sell_excess_materials,
    collect_and_distribute,
    collect_org_income,
    distribute_allowance,
    distribute_material_allowance,
    extend_loan,
    get_or_create_economics,
    get_or_create_purse,
    get_or_create_treasury,
    improve_org_domain,
    process_income_stream,
    record_contribution,
    repay_principal,
    run_weekly_economy,
    settle_contract_cycle,
    sign_contract,
    transfer,
    treat_servants,
)
from world.items.constants import OrgMaterialLedgerKind
from world.items.factories import MaterialCategoryFactory
from world.items.gems.buckets import material_value
from world.items.materials_models import (
    OrgMaterialLedgerEntry,
    OrgMaterialStock,
    StreamMaterialPool,
)
from world.locations.constants import KeyType, LocationParentType, StatKey
from world.locations.models import LocationValueModifier
from world.mechanics.constants import INCOME_CATEGORY_NAME, INCOME_TARGET_NAME
from world.mechanics.test_helpers import grant_lever
from world.scenes.action_constants import DifficultyChoice
from world.scenes.factories import PersonaFactory
from world.societies.factories import OrganizationFactory, OrganizationMembershipFactory
from world.stories.tests.played_by import play_as
from world.traits.factories import CheckOutcomeFactory, ensure_level_ladder

#: The least success level of each band, best first, and the percent of the pool it lands.
BANDS = ((2, 110), (1, 100), (0, 85), (-1, 35))

NOTARIZED, HANDSHAKE = ContractFormality.NOTARIZED, ContractFormality.HANDSHAKE
PLAYED, LAPSED, UNPLAYED, LEFT, EXILED = "played", "lapsed", "unplayed", "left", "exiled"


def _percent_landed(rolled: int) -> int | None:
    return next((percent for floor, percent in BANDS if rolled >= floor), None)


def _treasury_of(organization: object) -> int:
    rows = OrganizationTreasury.objects.filter(organization=organization)
    held = rows.values_list("balance").first()
    return held[0] if held else 0


def _purse_of(sheet: object) -> int:
    held = CharacterPurse.objects.filter(character_sheet=sheet).values_list("balance").first()
    return held[0] if held else 0


def _fund(organization: object, amount: int) -> OrganizationTreasury:
    treasury = get_or_create_treasury(organization)
    treasury.balance = amount
    treasury.save(update_fields=["balance"])
    return treasury


def _graft(organization: object, percent: int) -> None:
    economics = get_or_create_economics(organization)
    economics.graft_pct = percent
    economics.save(update_fields=["graft_pct"])


def _stream(organization: object, gross: int, **fields: object) -> OrgIncomeStream:
    name = f"Stream {OrgIncomeStream.objects.count()}"
    fields = {"kind": IncomeStreamKind.DOMAIN_TAX, "name": name, **fields}
    return OrgIncomeStream.objects.create(organization=organization, gross_amount=gross, **fields)


def _pools(organization: object) -> list[int]:
    streams = OrgIncomeStream.objects.filter(organization=organization).order_by("pk")
    return list(streams.values_list("uncollected_pool", flat=True))


def _outcome(level: int) -> object:
    return CheckOutcomeFactory(name=f"collected at {level}", success_level=level)


def _member(organization: object, standing: str) -> object:
    """A member's sheet: last played 7 days ago, or 9, or by nobody, or gone from the house."""
    persona = PersonaFactory()
    gone = {LEFT: "left_at", EXILED: "exiled_at"}.get(standing)
    OrganizationMembershipFactory(
        persona=persona,
        organization=organization,
        rank=2,
        **({gone: timezone.now()} if gone else {}),
    )
    if standing != UNPLAYED:
        player = AccountFactory()
        player.last_login = timezone.now() - timedelta(days=9 if standing == LAPSED else 7)
        player.save(update_fields=["last_login"])
        play_as(player, persona.character_sheet)
    return persona.character_sheet


class WhatTheCollectorBringsHome(HypothesisTestCase):
    @settings(max_examples=25)
    @given(
        grosses=st.lists(st.integers(0, 900), min_size=1, max_size=3),
        weeks=st.integers(1, 3),
        graft=st.integers(1, 75),
        rolled=st.integers(-3, 4),
    )
    @example(grosses=[600, 400], weeks=1, graft=10, rolled=2)
    @example(grosses=[600, 400], weeks=1, graft=10, rolled=1)
    @example(grosses=[600, 400], weeks=1, graft=10, rolled=0)
    @example(grosses=[600, 400], weeks=1, graft=10, rolled=-1)
    @example(grosses=[600, 400], weeks=1, graft=10, rolled=-2)
    @example(grosses=[0], weeks=2, graft=10, rolled=1)
    def test_a_roll_lands_its_band_less_graft_and_empties_the_pools(
        self, grosses: list[int], weeks: int, graft: int, rolled: int
    ) -> None:
        flush_cache()
        house, liege = OrganizationFactory(), OrganizationFactory()
        CheckTypeFactory(name="Tax Collection")
        collector = CharacterSheetFactory().character
        _graft(house, graft)
        for gross in grosses:
            _stream(house, gross)
        OrgObligation.objects.create(
            from_organization=house, to_organization=liege, name="Crown taxes", percent=20
        )
        _fund(house, 10_000)  # it could pay a tax, if it owed one
        for _ in range(weeks):
            run_weekly_economy()
        # The pools fill and nothing else moves: no coin lands, so no tax is owed.
        assert _pools(house) == [gross * weeks for gross in grosses]
        assert (_treasury_of(house), _treasury_of(liege)) == (10_000, 0)

        gathered = weeks * sum(grosses)
        if gathered == 0:
            with self.assertRaises(ValidationError):
                collect_org_income(organization=house, character=collector)
            return
        with force_check_outcome(_outcome(rolled)):
            result = collect_org_income(organization=house, character=collector)

        percent = _percent_landed(rolled)
        reached = gathered * (percent or 0) // 100
        landed = reached - reached * graft // 100
        assert (result.gathered, result.landed) == (gathered, landed)
        assert result.graft_leak == reached - landed
        assert result.stolen == max(0, gathered - reached)  # "some stolen en route"
        assert result.catastrophe == (percent is None)
        assert _pools(house) == [0] * len(grosses)
        assert _treasury_of(house) == 10_000 + landed
        declared = dict(IncomeDeclaration.objects.values_list("stream__name", "actual_amount"))
        assert sum(declared.values()) == landed
        assert bool(declared) == (percent is not None)
        if percent is not None:
            for index, gross in enumerate(grosses):
                share = declared.get(f"Stream {index}", 0)
                # A share is its pool's part of the net, give or take the rounded coppers.
                assert abs(share * gathered - landed * gross * weeks) <= len(grosses) * gathered
                if all(landed * each * weeks % gathered == 0 for each in grosses):
                    assert share == landed * gross * weeks // gathered
        with self.assertRaises(ValidationError):
            collect_org_income(organization=house, character=collector)

    @settings(max_examples=25)
    @given(stops=st.lists(st.none() | st.integers(-9, 9), min_size=1, max_size=3))
    @example(stops=[None, None])
    @example(stops=[1, 0])
    @example(stops=[2])
    @example(stops=[-9])
    @example(stops=[-1, 9])
    @example(stops=[-1, None])
    def test_the_run_is_as_hard_as_its_worst_stop(self, stops: list[int | None]) -> None:
        """A stop is crime less order in tens of points, which is that many levels' width."""
        flush_cache()
        ensure_level_ladder()  # level 1 is 18 points and each level is 8 wide
        house = OrganizationFactory()
        CheckTypeFactory(name="Tax Collection")
        collector = CharacterSheetFactory().character
        for stop in stops:
            area = None if stop is None else AreaFactory()
            for stat, value in ((StatKey.CRIME, 40 + 10 * (stop or 0)), (StatKey.ORDER, 40)):
                if area is not None:
                    LocationValueModifier.objects.create(
                        parent_type=LocationParentType.AREA,
                        area=area,
                        key_type=KeyType.STAT,
                        stat_key=stat,
                        value=value,
                        change_per_day=0,
                    )
            _stream(house, 100, area=area)
        run_weekly_economy()

        with force_check_outcome(_outcome(1)) as rolled:
            collect_org_income(organization=house, character=collector)

        trivial, normal, harrowing = (
            gm_word_difficulty(word, 1)
            for word in (
                DifficultyChoice.TRIVIAL,
                DifficultyChoice.NORMAL,
                DifficultyChoice.HARROWING,
            )
        )
        assert trivial < normal < harrowing
        # A stream with no place adds no stop; a run with no stop at all is a quiet one.
        worst = max((stop for stop in stops if stop is not None), default=0)
        assert rolled.target_difficulty == max(trivial, min(harrowing, normal + 8 * worst))

        # A run already graded elsewhere is not rolled again.
        run_weekly_economy()
        with force_check_outcome(_outcome(-2)) as rolled:
            graded = collect_org_income(
                organization=house, character=collector, success_level_override=3
            )
        assert (rolled.calls, graded.success_level) == ([], 3)

    @settings(max_examples=25)
    @given(
        grosses=st.lists(st.integers(0, 2_000), min_size=1, max_size=3),
        graft=st.integers(1, 75),
        rolled=st.integers(-2, 3),
        cut=st.integers(-2, 80),
    )
    @example(grosses=[1_000], graft=10, rolled=1, cut=10)
    @example(grosses=[1_000], graft=10, rolled=0, cut=0)
    @example(grosses=[1_000], graft=10, rolled=-1, cut=5)
    @example(grosses=[1_000], graft=1, rolled=0, cut=1)
    def test_investment_raises_income_and_servants_well_treated_steal_less(
        self, grosses: list[int], graft: int, rolled: int, cut: int
    ) -> None:
        flush_cache()
        house = OrganizationFactory()
        CheckTypeFactory(name="Domain Investment")
        steward = CharacterSheetFactory().character
        _graft(house, graft)
        for gross in grosses:
            _stream(house, gross)

        with force_check_outcome(_outcome(rolled)):
            result = improve_org_domain(organization=house, character=steward)

        # A success raises each income by 5 percent and takes a point off the graft; a partial
        # only does the second; a failure does neither.
        graft_after = max(1, graft - 1) if rolled >= 0 else graft
        raised = [gross + (gross * 5 // 100 if rolled >= 1 else 0) for gross in grosses]
        streams = OrgIncomeStream.objects.filter(organization=house).order_by("pk")
        assert list(streams.values_list("gross_amount", flat=True)) == raised
        assert result.new_graft_pct == graft_after
        assert result.graft_cracked == (graft_after != graft)
        assert result.gross_raised == (raised != grosses)

        _fund(house, 1_000)
        if cut <= 0:
            with self.assertRaises(ValidationError):
                treat_servants(house, payment=400, graft_reduction=cut)
        else:
            treat_servants(house, payment=400, graft_reduction=cut)
        spent, less = (400, cut) if cut > 0 else (0, 0)
        assert _treasury_of(house) == 1_000 - spent
        profile = OrgEconomicsProfile.objects.filter(organization=house).values_list("graft_pct")
        assert profile.get() == (max(1, graft_after - less),)


debts = st.lists(st.tuples(st.integers(0, 600), st.booleans()), max_size=3)


class DebtTakesItsCutAtTheSource(HypothesisTestCase):
    def _owing(self, house: object, bank: object, arrears: list[tuple[int, bool]]) -> list[int]:
        """The house's debts, oldest first, as (arrears, diverting)."""
        pks = []
        for age, (owed, diverting) in enumerate(reversed(arrears)):
            # The newest is created first, so the order of creation is not the order of age.
            debt = DebtInstrument.objects.create(
                debtor_organization=house,
                creditor_organization=bank,
                principal=10,
                arrears=owed,
                diverting=diverting,
            )
            debt.created_at = timezone.now() - timedelta(days=age)
            debt.save(update_fields=["created_at"])
            pks.insert(0, debt.pk)
        return pks

    @settings(max_examples=25)
    @given(
        income=st.integers(1, 1_000),
        arrears=debts,
        in_the_pool=st.booleans(),
        declared=st.none() | st.integers(0, 1_000),
        percent=st.integers(1, 60),
    )
    @example(income=900, arrears=[(500, False)], in_the_pool=False, declared=None, percent=20)
    @example(income=900, arrears=[], in_the_pool=False, declared=500, percent=20)
    @example(income=900, arrears=[], in_the_pool=False, declared=None, percent=20)
    @example(
        income=900, arrears=[(500, False), (700, False)], in_the_pool=False, declared=0, percent=20
    )
    @example(income=900, arrears=[(50_000, False)], in_the_pool=False, declared=None, percent=20)
    @example(income=900, arrears=[(500, True)], in_the_pool=False, declared=300, percent=20)
    @example(income=1_000, arrears=[(125, False)], in_the_pool=True, declared=None, percent=20)
    @example(income=100, arrears=[(250, False)], in_the_pool=True, declared=None, percent=20)
    @example(income=1_000, arrears=[(125, True)], in_the_pool=True, declared=None, percent=20)
    @example(
        income=300, arrears=[(200, False), (200, False)], in_the_pool=True, declared=500, percent=20
    )
    def test_arrears_are_paid_oldest_first_and_never_past_the_income(
        self,
        income: int,
        arrears: list[tuple[int, bool]],
        in_the_pool: bool,
        declared: int | None,
        percent: int,
    ) -> None:
        flush_cache()
        house, bank, liege = (OrganizationFactory() for _ in range(3))
        pks = self._owing(house, bank, arrears)
        OrgObligation.objects.create(
            from_organization=house, to_organization=liege, name="Crown taxes", percent=percent
        )
        stream = _stream(house, income)

        left, owed_after = income, []
        for owed, diverting in arrears:
            paid = 0 if diverting else min(owed, left)
            left -= paid
            owed_after.append(owed - paid)

        if in_the_pool:
            # The weekly pass takes it before the house lifts a finger.
            run_weekly_economy()
            assert (_pools(house), _treasury_of(house)) == ([left], 0)
        else:
            entry = process_income_stream(stream, income, declared_amount=declared)
            assert _treasury_of(house) == left
            assert entry.actual_amount == income
            says = income if declared is None else declared
            assert (entry.declared_amount, entry.underdeclared) == (says, says < income)

        assert _treasury_of(bank) == income - left
        rows = DebtInstrument.objects.filter(pk__in=pks)
        after = {
            pk: (owed, bad) for pk, owed, bad in rows.values_list("pk", "arrears", "in_default")
        }
        assert [after[pk] for pk in pks] == [(owed, False) for owed in owed_after]
        if in_the_pool:
            return

        # A house with coin pays its own tax, whether or not this one can.
        neighbour, their_liege = OrganizationFactory(), OrganizationFactory()
        OrgObligation.objects.create(
            from_organization=neighbour, to_organization=their_liege, name="Tithe", percent=20
        )
        process_income_stream(_stream(neighbour, 1_000), 1_000)

        # What was declared is taxed at the next rollover, once, if the house can pay it.
        tax = says * percent // 100
        paid = tax if tax <= left else 0
        for _ in range(2):
            run_weekly_economy()
            assert (_treasury_of(liege), _treasury_of(house)) == (paid, left - paid)
            assert (_treasury_of(their_liege), _treasury_of(neighbour)) == (200, 800)
        settled = IncomeDeclaration.objects.filter(pk=entry.pk).values_list("settled", flat=True)
        if tax:
            assert settled.get() == (tax <= left)
        stream.active = False
        stream.save(update_fields=["active"])
        with self.assertRaises(ValidationError):
            process_income_stream(stream, 100)

    @settings(max_examples=25)
    @given(
        principal=st.integers(1, 10**7),
        points=st.integers(0, 400),
        lender_pays=st.booleans(),
        repaid=st.integers(-5, 10**7 + 5),
    )
    @example(principal=100_000, points=50, lender_pays=False, repaid=40_000)
    @example(principal=100_000, points=50, lender_pays=True, repaid=100_000)
    @example(principal=100_000, points=50, lender_pays=False, repaid=100_001)
    @example(principal=100_000, points=50, lender_pays=False, repaid=0)
    def test_a_loan_moves_its_principal_and_only_its_interest_grows(
        self, principal: int, points: int, lender_pays: bool, repaid: int
    ) -> None:
        flush_cache()
        house, bank = OrganizationFactory(), OrganizationFactory()
        _fund(bank, principal)
        debt = extend_loan(
            creditor=bank,
            debtor=house,
            principal=principal,
            interest_bps_monthly=points,
            fiat=not lender_pays,
        )
        lent_from = 0 if lender_pays else principal
        assert (_treasury_of(house), _treasury_of(bank)) == (principal, lent_from)

        a_month = principal * points // 10_000
        assert accrue_monthly_interest(house) == a_month
        run_weekly_economy()
        owed = DebtInstrument.objects.filter(pk=debt.pk).values_list("arrears", flat=True).get()
        assert owed == a_month + a_month // 4
        assert (_treasury_of(house), _treasury_of(bank)) == (principal, lent_from)

        if 0 < repaid <= principal:
            repay_principal(debt, repaid)
        else:
            with self.assertRaises(ValidationError):
                repay_principal(debt, repaid)
            repaid = 0
        assert (_treasury_of(house), _treasury_of(bank)) == (principal - repaid, lent_from + repaid)
        row = DebtInstrument.objects.filter(pk=debt.pk).values_list("principal", "active").get()
        assert row == (principal - repaid, repaid < principal)

    @settings(max_examples=25)
    @given(purse=st.integers(0, 500), given_in=st.integers(1, 600))
    @example(purse=500, given_in=200)
    @example(purse=100, given_in=101)
    def test_a_members_contribution_is_on_the_books(self, purse: int, given_in: int) -> None:
        flush_cache()
        house, member = OrganizationFactory(), PersonaFactory()
        holder = get_or_create_purse(member.character_sheet)
        holder.balance = purse
        holder.save(update_fields=["balance"])

        def contribute() -> ContributionRecord:
            return record_contribution(
                persona=member, organization=house, amount=given_in, reason="war chest"
            )

        if given_in > purse:
            with self.assertRaises(ValidationError):
                contribute()
            assert (_purse_of(member.character_sheet), _treasury_of(house)) == (purse, 0)
            assert not ContributionRecord.objects.exists()
            return
        entry = contribute()
        assert (_purse_of(member.character_sheet), _treasury_of(house)) == (
            purse - given_in,
            given_in,
        )
        assert ContributionRecord.objects.get(organization=house) == entry
        assert (entry.persona, entry.amount, entry.reason) == (member, given_in, "war chest")
        assert entry.transfer.amount == given_in


standings = st.sampled_from([PLAYED, PLAYED, LAPSED, UNPLAYED, LEFT, EXILED])


class TheHouseSharesWhatItCollects(HypothesisTestCase):
    @settings(max_examples=25)
    @given(
        surplus=st.integers(-10, 2_000),
        held=st.integers(0, 1_500),
        members=st.lists(st.tuples(standings, st.integers(-120, 120)), max_size=4),
        second_face=st.booleans(),
    )
    @example(
        surplus=1_000,
        held=1_000,
        members=[(PLAYED, 0), (LAPSED, 0), (UNPLAYED, 0), (LEFT, 0), (EXILED, 0)],
        second_face=True,
    )
    @example(surplus=1_000, held=1_000, members=[(PLAYED, 0), (PLAYED, 0)], second_face=False)
    @example(surplus=1_000, held=80, members=[(PLAYED, 0)], second_face=False)
    @example(surplus=0, held=1_000, members=[(PLAYED, 0)], second_face=False)
    @example(surplus=1_000, held=1_000, members=[(PLAYED, -20)], second_face=False)
    @example(surplus=1_000, held=1_000, members=[(PLAYED, -20), (PLAYED, 50)], second_face=False)
    @example(surplus=1_000, held=500, members=[(PLAYED, 0), (PLAYED, 50)], second_face=False)
    @example(
        surplus=1_000,
        held=1_000,
        members=[(PLAYED, -20), (PLAYED, 50), (PLAYED, 50)],
        second_face=False,
    )
    def test_coin_is_split_evenly_and_only_a_bonus_bends(
        self, surplus: int, held: int, members: list[tuple[str, int]], second_face: bool
    ) -> None:
        flush_cache()
        house = OrganizationFactory()
        _fund(house, held)
        sheets = []
        for standing, lever in members:
            sheet = _member(house, standing)
            if lever:
                grant_lever(sheet, INCOME_CATEGORY_NAME, INCOME_TARGET_NAME, lever)
            sheets.append(sheet)
        if second_face and sheets:
            # One character known to the house by two faces is still one member.
            face = PersonaFactory(character_sheet=sheets[0])
            OrganizationMembershipFactory(persona=face, organization=house, rank=3)

        result = distribute_allowance(organization=house, surplus=surplus)

        # The second face is a serving one, so a character who left under the first still counts.
        serving = [PLAYED, *([LEFT, EXILED] if second_face else [])]
        paid = {
            index: lever
            for index, (standing, lever) in enumerate(members)
            if standing == PLAYED or (index == 0 and standing in serving)
        }
        pool = min(max(0, surplus) * 50 // 100, held)
        split = pool // len(paid) if paid else 0
        got = [_purse_of(sheet) for sheet in sheets]
        asked = {index: max(0, split * (100 + lever) // 100) for index, lever in paid.items()}
        assert sum(got) == result.total_distributed == min(pool, sum(asked.values()))
        assert _treasury_of(house) == held - sum(got)
        for index, coins in enumerate(got):
            if index not in paid:
                assert coins == 0
                continue
            assert min(split, asked[index]) <= coins <= asked[index]
        # Once the coin runs out for one member, nobody after them got more than the split.
        faces = house.memberships.values_list("persona__character_sheet_id", flat=True)
        order = [index for pk in faces for index in paid if sheets[index].pk == pk]
        ran_out = [index for index in order if got[index] < asked[index]]
        if ran_out and not second_face:
            assert all(got[index] <= split for index in order[order.index(ran_out[0]) + 1 :])
        assert result.per_member == split
        if pool:
            assert result.member_count == len(paid)

    @settings(max_examples=25)
    @given(
        landed=st.lists(st.integers(0, 1_200), max_size=2),
        stocks=st.lists(st.none() | st.integers(0, 1_500), min_size=2, max_size=2),
        members=st.lists(standings, max_size=4),
        second_face=st.booleans(),
    )
    @example(
        landed=[1_000], stocks=[1_000, None], members=[PLAYED, LAPSED, UNPLAYED], second_face=True
    )
    @example(landed=[0], stocks=[1_000, None], members=[PLAYED], second_face=False)
    @example(landed=[], stocks=[1_000, None], members=[PLAYED], second_face=False)
    @example(landed=[302], stocks=[1_000, None], members=[PLAYED, PLAYED], second_face=False)
    @example(landed=[1_000], stocks=[1_000, None], members=[LAPSED], second_face=False)
    @example(landed=[1_000], stocks=[10, None], members=[PLAYED], second_face=False)
    @example(landed=[1_000, 1_000], stocks=[None, 1_000], members=[PLAYED], second_face=False)
    @example(landed=[1_000, 400], stocks=[1_000, 1_500], members=[PLAYED], second_face=False)
    def test_materials_are_split_in_whole_parts_and_the_rest_stays_in_stock(
        self,
        landed: list[int],
        stocks: list[int | None],
        members: list[str],
        second_face: bool,
    ) -> None:
        flush_cache()
        house = OrganizationFactory()
        categories = [MaterialCategoryFactory(name=name) for name in ("Timber", "Iron Ore")]
        for category, value in zip(categories, stocks, strict=True):
            if value is not None:
                OrgMaterialStock.objects.create(
                    organization=house, material_category=category, value=value
                )
        sheets = [_member(house, standing) for standing in members]
        if second_face and PLAYED in members:
            face = PersonaFactory(character_sheet=sheets[members.index(PLAYED)])
            OrganizationMembershipFactory(persona=face, organization=house, rank=3)

        result = distribute_material_allowance(
            organization=house, landed_by_category=list(zip(categories, landed, strict=False))
        )

        played = members.count(PLAYED)
        assert result.member_count == (played if landed else 0)
        shared = []
        for index, category in enumerate(categories):
            stock = stocks[index]
            each = 0
            if played and stock is not None and index < len(landed):
                each = min(landed[index] * 50 // 100 // played, stock // played)
            for standing, sheet in zip(members, sheets, strict=True):
                assert material_value(sheet, category) == (each if standing == PLAYED else 0)
            row = OrgMaterialStock.objects.filter(organization=house, material_category=category)
            kept = row.values_list("value", flat=True).first()
            assert kept == (None if stock is None else stock - each * played)
            if each:
                shared.append((category, each * played))
        assert result.total_by_category == shared

    @settings(max_examples=25)
    @given(
        stocks=st.lists(
            st.tuples(st.integers(4_990, 7_000), st.none() | st.integers(0, 100)),
            min_size=2,
            max_size=2,
        )
    )
    @example(stocks=[(5_000, None), (4_999, None)])
    @example(stocks=[(6_000, None), (7_000, None)])
    @example(stocks=[(5_001, None), (6_000, None)])  # a worthless excess blocks nothing
    @example(stocks=[(6_000, 80), (6_000, 10)])
    @example(stocks=[(6_000, 0), (5_000, None)])
    def test_only_the_excess_over_the_threshold_is_sold_at_the_houses_price(
        self, stocks: list[tuple[int, int | None]]
    ) -> None:
        flush_cache()
        house, neighbour = OrganizationFactory(), OrganizationFactory()
        assert auto_sell_excess_materials(organization=house) == 0  # its stores are bare
        categories = [MaterialCategoryFactory(name=name) for name in ("Timber", "Iron Ore")]
        for category, (value, price) in zip(categories, stocks, strict=True):
            priced = {} if price is None else {"asking_price_pct": price}
            for owner in (house, neighbour):
                OrgMaterialStock.objects.create(
                    organization=owner, material_category=category, value=value, **priced
                )

        coins = auto_sell_excess_materials(organization=house)

        sales = {}
        for category, (value, price) in zip(categories, stocks, strict=True):
            excess = max(0, value - 5_000)
            fetched = excess * (40 if price is None else price) // 100
            if fetched:
                sales[category.pk] = (excess, fetched)
            left = OrgMaterialStock.objects.filter(material_category=category)
            assert left.get(organization=house).value == value - (excess if fetched else 0)
            assert left.get(organization=neighbour).value == value
        assert coins == _treasury_of(house) == sum(fetched for _, fetched in sales.values())
        ledger = OrgMaterialLedgerEntry.objects.filter(organization=house)
        assert {row.material_category_id: row.value for row in ledger} == {
            pk: excess for pk, (excess, _) in sales.items()
        }
        assert len(ledger) == len(sales)
        for row in ledger:
            assert (row.kind, row.counterparty_sheet) == (OrgMaterialLedgerKind.SALE, None)

    @settings(max_examples=25)
    @given(
        gross=st.integers(10, 2_000),
        owed=st.lists(st.tuples(st.integers(1, 400), st.booleans()), max_size=3),
        rolled=st.integers(-3, 3),
        ore=st.integers(0, 16_000),
        played=st.booleans(),
    )
    @example(gross=1_000, owed=[(500, False)], rolled=1, ore=0, played=True)
    @example(gross=1_000, owed=[(50, False)], rolled=1, ore=0, played=True)
    @example(gross=1_000, owed=[(100, False), (500, False)], rolled=1, ore=100, played=True)
    @example(gross=1_000, owed=[(500, True)], rolled=1, ore=1_000, played=True)
    @example(gross=1_000, owed=[], rolled=1, ore=15_000, played=True)
    @example(gross=1_000, owed=[(500, False)], rolled=-2, ore=1_000, played=True)
    def test_the_creditor_is_paid_first_then_the_members_then_the_surplus_sells(
        self, gross: int, owed: list[tuple[int, bool]], rolled: int, ore: int, played: bool
    ) -> None:
        flush_cache()
        house, bank = OrganizationFactory(), OrganizationFactory()
        CheckTypeFactory(name="Tax Collection")
        _graft(house, 10)
        _fund(house, 400)  # coin from before, which this collection has no claim on
        member = _member(house, PLAYED if played else UNPLAYED)
        debts = [
            DebtInstrument.objects.create(
                debtor_organization=house,
                creditor_organization=bank,
                principal=principal,
                diverting=diverting,
            )
            for principal, diverting in owed
        ]
        stream = _stream(house, gross, uncollected_pool=gross)
        iron = MaterialCategoryFactory(name="Iron Ore")
        StreamMaterialPool.objects.create(
            income_stream=stream, material_category=iron, uncollected_value=ore
        )

        with force_check_outcome(_outcome(rolled)):
            result = collect_and_distribute(
                organization=house, character=CharacterSheetFactory().character
            )

        percent = _percent_landed(rolled) or 0

        def home(gathered: int) -> int:
            reached = gathered * percent // 100
            return reached - reached * 10 // 100

        landed = home(gross)
        due = min(gross * 13 // 100, landed) if percent else 0
        after = []
        for principal, diverting in owed:
            paid = 0 if diverting else min(principal, due)
            due -= paid
            after.append((principal - paid, principal > paid))
        to_bank = sum(principal for principal, _ in owed) - sum(left for left, _ in after)
        assert result.debt_principal_paid == _treasury_of(bank) == to_bank
        rows = [DebtInstrument.objects.get(pk=debt.pk) for debt in debts]
        assert [(row.principal, row.active) for row in rows] == after

        allowance = (landed - to_bank) * 50 // 100 if played else 0
        assert _purse_of(member) == allowance
        drawn = home(ore) * 50 // 100 if played else 0
        assert material_value(member, iron) == drawn
        # Only what the members left behind is sold.
        stock = home(ore) - drawn
        sold = max(0, stock - 5_000) * 40 // 100
        assert result.auto_sold == sold
        held = OrgMaterialStock.objects.filter(organization=house).values_list("value", flat=True)
        assert (held.first() or 0) == (5_000 if sold else stock)
        assert _treasury_of(house) == 400 + landed - to_bank - allowance + sold
        sales = CurrencyTransfer.objects.filter(reason="auto-sold surplus: Iron Ore")
        assert list(sales.values_list("amount", flat=True)) == ([sold] if sold else [])
        if not percent:
            assert not CurrencyTransfer.objects.exists()


class AContractIsKeptOrDefaults(HypothesisTestCase):
    @settings(max_examples=25)
    @given(
        # Mostly a deal that can be signed, by a house often short of coin afterward.
        purse=st.sampled_from([1_000, 1_000, 1_000, 999]) | st.integers(1_000, 3_000),
        formality=st.sampled_from([NOTARIZED, NOTARIZED, NOTARIZED, NOTARIZED, HANDSHAKE]),
        notary=st.sampled_from([True, True, True, True, False]),
        term=st.tuples(st.integers(1, 1_500), st.booleans()),
        income=st.lists(st.sampled_from([0, 0]) | st.integers(0, 1_500), min_size=1, max_size=4),
        lien=st.integers(0, 100),
    )
    @example(
        purse=1_200, formality=NOTARIZED, notary=True, term=(100, True), income=[0, 0], lien=50
    )
    @example(purse=3_000, formality=NOTARIZED, notary=True, term=(2_000, False), income=[0], lien=0)
    @example(
        purse=1_000, formality=NOTARIZED, notary=True, term=(1_500, True), income=[0, 0], lien=50
    )
    @example(
        purse=1_000,
        formality=NOTARIZED,
        notary=True,
        term=(900, True),
        income=[0, 900, 0],
        lien=50,
    )
    @example(purse=5_000, formality=NOTARIZED, notary=False, term=(100, True), income=[0], lien=0)
    @example(purse=0, formality=HANDSHAKE, notary=False, term=(100, True), income=[0], lien=0)
    def test_every_cycle_pays_or_is_missed_and_two_misses_default(  # noqa: PLR0913 - one drawn value each
        self,
        purse: int,
        formality: str,
        notary: bool,
        term: tuple[int, bool],
        income: list[int],
        lien: int,
    ) -> None:
        flush_cache()
        house, payee = OrganizationFactory(), PersonaFactory()
        _fund(house, purse)
        stream = _stream(house, 1_000)
        contract = Contract.objects.create(
            proposer_organization=house,
            counterparty_persona=payee,
            title="Stipend",
            terms="Paid each cycle, garnish on default",
            formality=formality,
            notary_organization=OrganizationFactory() if notary else None,
            garnish_stream=stream,
            garnish_percent=lien,
        )
        amount, recurring = term
        ContractTerm.objects.create(
            contract=contract, payer_is_proposer=True, amount=amount, recurring=recurring
        )

        notarized = formality == NOTARIZED
        if notarized and (not notary or purse < 1_000):
            with self.assertRaises(ValidationError):
                sign_contract(contract)
            assert _treasury_of(house) == purse
            assert Contract.objects.get(pk=contract.pk).signed_at is None
            return
        sign_contract(contract)
        held = purse - (1_000 if notarized else 0)
        assert _treasury_of(house) == held
        assert (contract.status, contract.signed_at is None) == (ContractStatus.ACTIVE, False)
        if not notarized:
            with self.assertRaises(ValidationError):
                settle_contract_cycle(contract)
            assert _treasury_of(house) == held
            return

        status, missed, paid = ContractStatus.ACTIVE, 0, 0
        for coins in income:
            if coins:
                transfer(amount=coins, reason="income", to_treasury=get_or_create_treasury(house))
            held += coins
            if status != ContractStatus.ACTIVE:
                with self.assertRaises(ValidationError):
                    settle_contract_cycle(contract)
                continue
            settle_contract_cycle(contract)
            if held >= amount:
                held, paid, missed = held - amount, paid + amount, 0
                status = ContractStatus.ACTIVE if recurring else ContractStatus.COMPLETED
            else:
                missed += 1
                status = ContractStatus.DEFAULTED if missed == 2 else ContractStatus.ACTIVE
            row = Contract.objects.get(pk=contract.pk)
            assert (row.status, row.consecutive_missed) == (status, missed)
            assert (_treasury_of(house), _purse_of(payee.character_sheet)) == (held, paid)

        # The agreed lien bites only after a default, before the house can touch the pool. The
        # rollover then settles a contract still running.
        run_weekly_economy()
        taken = 10 * lien if status == ContractStatus.DEFAULTED else 0
        assert _pools(house) == [1_000 - taken]
        if status == ContractStatus.ACTIVE and held >= amount:
            paid += amount
        assert _purse_of(payee.character_sheet) == paid + taken
