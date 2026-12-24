"""Fuzz: marriage, a child's species and how a player is numbered.

The rules, from ``world.roster.services.kinship``, ``world.roster.services.heredity``,
``RosterTenure`` and the rulings on #4232 and #2815:

    "Married (an open union with a partner the viewer sees alive) over Widowed (an open union
        whose every partner the viewer sees dead) over Divorced (an ended union) over Single."
        "Only a union whose kind ``confers_wedlock`` is a marriage." Staff read the truth;
        anybody else also reads a believed death as a death.
    "A marriage ends by death or by dissolution, and only then may either party marry again."
        "Death is the truth, not the belief." The ended union "stays on the record".
    "A union between two or more people; a marriage between exactly two."
    "A child is the mother's species unless the father's power band strictly exceeds hers, and
        a chimeric child is possible only when both parents are Grand+" and differ. "Every
        band below PUISSANT is one dominance tier."
    "Players are identified only as '1st player', '2nd player'."
    An application is answered once: approved, denied or withdrawn only while it is pending.
"""

from __future__ import annotations

from evennia.utils.idmapper.models import flush_cache
from hypothesis import example, given, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase
import pytest

from world.roster.constants import MaritalStatus, PowerBand
from world.roster.factories import (
    PlayerDataFactory,
    RosterApplicationFactory,
    RosterEntryFactory,
    RosterTenureFactory,
    UnionKindFactory,
)
from world.roster.models import Kinsperson
from world.roster.models.choices import ApplicationStatus
from world.roster.services import kinship
from world.roster.services.heredity import ParentLine, derivable_species
from world.roster.services.kinship import OMNISCIENT
from world.species.factories import SpeciesFactory

ALIVE, DEAD, BELIEVED_DEAD = "alive", "dead", "believed dead"

unions = st.lists(
    st.tuples(
        st.booleans(),  # a marriage, not a paramour
        st.booleans(),  # ended
        st.sampled_from([ALIVE, DEAD, BELIEVED_DEAD]),  # the partner
    ),
    max_size=4,
)


def person(name: str, state: str = ALIVE) -> Kinsperson:
    made = kinship.create_person(name=name, is_deceased=state == DEAD)
    if state == BELIEVED_DEAD:
        made.believed_deceased = True
        made.save(update_fields=["believed_deceased"])
    return made


class AMarriedLife(HypothesisTestCase):
    def _history(self, past: list[tuple[bool, bool, str]]) -> Kinsperson:
        flush_cache()  # an earlier example's rows were rolled back; forget them
        marriage = UnionKindFactory(name="Marriage")
        paramour = UnionKindFactory(name="Paramour", confers_wedlock=False)
        wren = person("Wren")
        for number, (wed, ended, state) in enumerate(past):
            union = kinship.record_union(
                kind=marriage if wed else paramour, members=[wren, person(f"P{number}", state)]
            )
            if ended:
                kinship.end_union(union)
                first = union.ended_at
                kinship.end_union(union)
                assert union.ended_at == first, "ending it twice keeps the first date"
        return wren

    @given(past=unions)
    @example(past=[(True, True, ALIVE), (True, False, DEAD), (True, False, ALIVE)])
    @example(past=[(True, False, BELIEVED_DEAD)])
    @example(past=[(False, False, ALIVE)])
    def test_what_a_reader_sees_it_as(self, past: list[tuple[bool, bool, str]]) -> None:
        wren = self._history(past)
        for viewer, reads_as_dead in ((OMNISCIENT, {DEAD}), (None, {DEAD, BELIEVED_DEAD})):
            marriages = [(ended, state) for wed, ended, state in past if wed]
            if any(not ended and state not in reads_as_dead for ended, state in marriages):
                expected = MaritalStatus.MARRIED
            elif any(not ended for ended, _state in marriages):
                expected = MaritalStatus.WIDOWED
            elif marriages:
                expected = MaritalStatus.DIVORCED
            else:
                expected = MaritalStatus.SINGLE

            assert kinship.marital_status_of(wren, viewer) == expected
        assert kinship.marital_status_of(None, OMNISCIENT) == MaritalStatus.SINGLE

    @given(past=unions)
    @example(past=[(True, False, ALIVE)])
    @example(past=[(True, True, ALIVE)])
    @example(past=[(True, False, DEAD)])
    @example(past=[(True, False, BELIEVED_DEAD)])
    @example(past=[(False, False, ALIVE)])
    def test_when_they_may_marry_again(self, past: list[tuple[bool, bool, str]]) -> None:
        wren = self._history(past)
        before = set(wren.unions.all())
        still_open = {union for union in before if union.ended_at is None}
        bound = any(wed and not ended and state != DEAD for wed, ended, state in past)
        cade = person("Cade")

        for members in ([wren, cade], [cade, wren]):
            if bound:
                with pytest.raises(kinship.KinshipServiceError) as caught:
                    kinship.record_marriage(members)
                expected = "Wren is already married; that marriage must end first."
                assert caught.value.user_message == expected
                assert set(wren.unions.all()) == before
            else:
                # Marrying the same person twice records nothing new.
                wedding = kinship.record_marriage(members)
                assert set(wedding.members.all()) == {wren, cade}
                assert set(wren.unions.all()) == before | {wedding}
                assert kinship.binding_marriage_of(wren) == wedding
                # The record keeps what was there: marrying again ends nothing by itself.
                assert {u for u in before if u.ended_at is None} == still_open
        if not bound:
            # Two who part and wed again have a new marriage, not the old one back.
            kinship.end_union(wedding)
            assert kinship.record_marriage([wren, cade]) != wedding

    @given(size=st.integers(0, 5), wedlock=st.booleans())
    def test_a_marriage_is_two_people_and_another_bond_two_or_more(
        self, size: int, wedlock: bool
    ) -> None:
        flush_cache()
        kind = UnionKindFactory(name="Bond", confers_wedlock=wedlock)
        members = [person(f"P{number}") for number in range(size)]

        if size == 2 or (size > 2 and not wedlock):
            assert kinship.record_union(kind=kind, members=members).members.count() == size
            return
        with pytest.raises(kinship.KinshipServiceError) as caught:
            kinship.record_union(kind=kind, members=members)
        expected = (
            "A union needs at least two members."
            if size < 2
            else "A marriage is between two people."
        )
        assert caught.value.user_message == expected


#: The bands that differ for a species, weakest first; anything under Puissant is one step.
RANKED = (PowerBand.PUISSANT, PowerBand.TRUE, PowerBand.GRAND, PowerBand.TRANSCENDENT)
bands = st.none() | st.sampled_from(PowerBand.values)


def rank(band: str | None) -> int:
    return RANKED.index(band) + 1 if band in RANKED else 0


class AChildsSpecies(HypothesisTestCase):
    @given(
        mother=st.none() | st.sampled_from(["Khati", "Human"]),
        father=st.none() | st.sampled_from(["Khati", "Human"]),
        mothers_band=bands,
        fathers_band=bands,
    )
    @example("Khati", "Human", None, None)
    @example("Khati", "Human", PowerBand.QUIESCENT, PowerBand.POTENTIAL)
    @example("Khati", "Human", None, PowerBand.PUISSANT)
    @example("Khati", "Human", PowerBand.GRAND, PowerBand.PUISSANT)
    @example("Khati", "Human", PowerBand.GRAND, PowerBand.TRANSCENDENT)
    @example("Khati", "Khati", PowerBand.GRAND, PowerBand.GRAND)
    @example(None, "Human", None, None)
    def test_the_mothers_unless_the_father_is_stronger(
        self,
        mother: str | None,
        father: str | None,
        mothers_band: str | None,
        fathers_band: str | None,
    ) -> None:
        flush_cache()
        species = {name: SpeciesFactory(name=name) for name in ("Khati", "Human")}
        chosen = species["Khati"]  # what the child says it is, when the mother is not declared
        lines = [
            ParentLine(None, species.get(mother), mothers_band, is_dominant_role=True),
            ParentLine(None, species.get(father), fathers_band, is_dominant_role=False),
        ]
        hers = species.get(mother, chosen)
        differs = father is not None and species[father] != hers

        result = derivable_species(lines, fallback_maternal=chosen)

        stronger = rank(fathers_band) > rank(mothers_band)
        assert result.allowed == ([hers, species[father]] if differs and stronger else [hers])
        grand = rank(PowerBand.GRAND)
        both_grand = min(rank(mothers_band), rank(fathers_band)) >= grand
        assert result.chimeric_possible is (differs and both_grand)


class APlayersNumber(HypothesisTestCase):
    @given(number=st.integers(1, 5000))
    @example(number=1)
    @example(number=2)
    @example(number=3)
    @example(number=4)
    @example(number=11)
    @example(number=13)
    @example(number=21)
    @example(number=22)
    @example(number=112)
    def test_it_reads_as_english(self, number: int) -> None:
        flush_cache()
        entry = RosterEntryFactory()
        name = entry.character_sheet.character.key
        tenure = RosterTenureFactory.build(
            player_data=PlayerDataFactory(), roster_entry=entry, player_number=number
        )
        last = str(number)[-1]
        teen = str(number)[-2:] in {"11", "12", "13"}
        ending = {"1": "st", "2": "nd", "3": "rd"}.get(last, "th") if not teen else "th"

        assert tenure.display_name == f"{number}{ending} player of {name}"


class AnApplicationsAnswer(HypothesisTestCase):
    @given(
        status=st.sampled_from(ApplicationStatus.values),
        answer=st.sampled_from(["approve", "deny", "withdraw"]),
    )
    def test_only_a_pending_one_can_be_answered(self, status: str, answer: str) -> None:
        from world.roster.seeds import ensure_rosters

        flush_cache()
        ensure_rosters()
        application = RosterApplicationFactory(status=status)
        RosterEntryFactory(character_sheet=application.character)
        staff = PlayerDataFactory(account__is_staff=True)

        given_answer = {
            "approve": lambda: application.approve(staff),
            "deny": lambda: application.deny(staff, "Not enough detail"),
            "withdraw": application.withdraw,
        }[answer]()

        application.refresh_from_db()
        if status != ApplicationStatus.PENDING:
            assert not given_answer
            assert application.status == status
            return
        assert given_answer
        outcome = {"approve": "approved", "deny": "denied", "withdraw": "withdrawn"}[answer]
        assert application.status == outcome
        assert application.reviewed_date is not None
        # Withdrawing is the player's own act, so nobody reviewed it.
        assert application.reviewed_by == (None if answer == "withdraw" else staff)
