"""The reputation-loss lever (#5381): a loss is scaled exactly once, wherever it comes from.

The card table's row for Shameless: "Every loss of renown the character takes is twice as
big." And the note under it: "Only reputation with a society or an organization goes down
today, so that is the loss that doubles."

U-keep: module tests of one lever at every door a loss comes through; the deeds, secrets
and stakes that cause a loss have their own journeys.
"""

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from world.character_creation.estate_writer import set_organization_reputation
from world.character_creation.factories import RealmFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.mechanics.constants import (
    REPUTATION_GAIN_CATEGORY_NAME,
    REPUTATION_GAIN_TARGET_NAME,
    REPUTATION_LOSS_CATEGORY_NAME,
    REPUTATION_LOSS_TARGET_NAME,
)
from world.mechanics.test_helpers import grant_lever
from world.societies.constants import OrganizationReputationCause, RenownReach
from world.societies.factories import (
    OrganizationFactory,
    OrganizationRelationFactory,
    SocietyFactory,
)
from world.societies.models import OrganizationReputation, SocietyReputation
from world.societies.renown import (
    apply_archetype_society_reputation,
    bump_organization_reputation,
    bump_society_reputation,
    fire_renown_award,
    scale_reputation_loss,
)
from world.societies.tests.test_renown_phase_b import _make_archetype, _make_primary_persona

SHAMELESS = 100


def _shameless(sheet: object, percent: int = SHAMELESS) -> None:
    grant_lever(sheet, REPUTATION_LOSS_CATEGORY_NAME, REPUTATION_LOSS_TARGET_NAME, percent)


class ScaleReputationLossTests(TestCase):
    def test_a_loss_grows_by_the_percent_and_drops_part_points(self) -> None:
        assert scale_reputation_loss(-3, 100) == -6
        assert scale_reputation_loss(-3, 50) == -4
        assert scale_reputation_loss(-40, -50) == -20

    def test_zero_leaves_it_and_a_gain_is_never_touched(self) -> None:
        assert scale_reputation_loss(-40, 0) == -40
        assert scale_reputation_loss(40, 100) == 40
        assert scale_reputation_loss(0, 100) == 0

    def test_a_loss_never_becomes_a_gain(self) -> None:
        assert scale_reputation_loss(-40, -100) == 0
        assert scale_reputation_loss(-40, -300) == 0


class ReputationLossLeverTests(TestCase):
    """A raw loss reaching either bump function is scaled there."""

    def setUp(self) -> None:
        self.sheet = CharacterSheetFactory()
        self.persona = self.sheet.primary_persona
        self.society = SocietyFactory()
        self.organization = OrganizationFactory()

    def _org_loss(self, delta: int, **kwargs: object) -> int | None:
        return bump_organization_reputation(
            self.persona,
            self.organization,
            delta,
            cause=OrganizationReputationCause.STAFF_ADJUSTMENT,
            **kwargs,
        )

    def test_without_a_lever_the_loss_lands_whole(self) -> None:
        assert bump_society_reputation(self.persona, self.society, -40) == -40
        assert self._org_loss(-40) == -40

    def test_a_lever_at_zero_changes_nothing(self) -> None:
        _shameless(self.sheet, 0)

        assert bump_society_reputation(self.persona, self.society, -40) == -40
        assert self._org_loss(-40) == -40

    def test_shameless_loses_twice_as_much_with_both(self) -> None:
        _shameless(self.sheet)

        assert bump_society_reputation(self.persona, self.society, -40) == -80
        assert self._org_loss(-40) == -80

    def test_a_gain_is_never_scaled_by_the_loss_lever(self) -> None:
        _shameless(self.sheet)

        assert bump_society_reputation(self.persona, self.society, 40) == 40
        assert self._org_loss(40) == 40

    def test_the_gain_lever_still_leaves_a_loss_alone(self) -> None:
        grant_lever(self.sheet, REPUTATION_GAIN_CATEGORY_NAME, REPUTATION_GAIN_TARGET_NAME, 50)
        _shameless(self.sheet)

        assert bump_society_reputation(self.persona, self.society, -40) == -80

    def test_a_write_may_opt_out_of_the_lever(self) -> None:
        _shameless(self.sheet)

        assert bump_society_reputation(self.persona, self.society, -40, scale_gain=False) == -40
        assert self._org_loss(-40, scale_gain=False) == -40

    def test_a_loss_scaled_to_nothing_writes_nothing(self) -> None:
        _shameless(self.sheet, -100)

        assert bump_society_reputation(self.persona, self.society, -40) is None
        assert self._org_loss(-40) is None
        assert not SocietyReputation.objects.filter(persona=self.persona).exists()

    def test_a_ripple_follows_the_doubled_loss_and_is_not_doubled_again(self) -> None:
        _shameless(self.sheet)
        ally = OrganizationRelationFactory(toward=self.organization, share_percent=25)

        bump_organization_reputation(
            self.persona,
            self.organization,
            -40,
            cause=OrganizationReputationCause.GANG_TURF,
        )

        assert self._value(self.organization) == -80
        # A quarter of the 80 that was lost, once: 20, never 40.
        assert self._value(ally.organization) == -20

    def test_a_staff_edit_lands_on_the_value_named(self) -> None:
        _shameless(self.sheet)
        self._org_loss(100, scale_gain=False)

        set_organization_reputation(self.sheet, self.organization, -50)

        assert self._value(self.organization) == -50

    def _value(self, organization: object) -> int:
        return OrganizationReputation.objects.get(
            persona=self.persona, organization=organization
        ).value


class ReputationLossRecordedTests(TestCase):
    """An award loop scales a loss itself, once, and records what moved."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.realm = RealmFactory(name="Loss Lever Realm")
        cls.honor = SocietyFactory(
            name="Honor Loss Lever",
            realm=cls.realm,
            mercy=2,
            method=3,
            status=0,
            change=0,
            allegiance=0,
            power=0,
        )

    def test_the_deed_records_the_doubled_loss_once(self) -> None:
        heroic = _make_archetype(mercy_delta=2, method_delta=2)
        persona = _make_primary_persona()
        _shameless(persona.character_sheet)

        result = fire_renown_award(
            persona=persona,
            archetypes=[heroic],
            reach=RenownReach.WORLD,
            society_overrides={self.honor: -100},
        )

        assert result.reputation_deltas[self.honor.pk] == -200
        assert SocietyReputation.objects.get(persona=persona, society=self.honor).value == -200

    def test_a_secret_that_reads_badly_costs_twice_as_much_once(self) -> None:
        # mercy -2 against a society of mercy 2 and method -1 against method 3: -4 - 3 = -7.
        craven = _make_archetype(mercy_delta=-2, method_delta=-1)
        persona = _make_primary_persona()
        _shameless(persona.character_sheet)

        applied = apply_archetype_society_reputation(persona, [self.honor], [craven])

        assert applied == {self.honor.pk: -14}
        assert SocietyReputation.objects.get(persona=persona, society=self.honor).value == -14

    def test_an_award_with_no_loss_reads_no_loss_lever(self) -> None:
        heroic = _make_archetype(mercy_delta=2, method_delta=2)
        with_card = _make_primary_persona()
        without = _make_primary_persona()
        _shameless(with_card.character_sheet)

        counts = []
        for persona in (without, with_card):
            with CaptureQueriesContext(connection) as captured:
                apply_archetype_society_reputation(persona, [self.honor], [heroic])
            counts.append(len(captured))

        assert counts[0] == counts[1]
