"""The fame-gain lever (#5381): one helper at the four places fame is added.

The card table's row for Center of Attention: "The character gets 5 allure and 5 majesty
and accumulates fame half again faster."

U-keep: module tests of one helper and of each of its four call sites; awards, spreading,
mission reports and fame displays have their own journeys.
"""

from types import SimpleNamespace

from django.test import TestCase

from world.currency.services import fund_fame_display, get_or_create_purse, transfer
from world.mechanics.constants import FAME_GAIN_CATEGORY_NAME, FAME_GAIN_TARGET_NAME
from world.mechanics.test_helpers import grant_lever
from world.missions.services.report import _apply_fame_prestige
from world.societies.constants import MAGNITUDE_FAME_AWARDS, RenownMagnitude
from world.societies.renown import (
    apply_persona_fame_decay,
    apply_spread_fame_bump,
    fame_gain_for,
    fire_renown_award,
    set_persona_fame,
)
from world.societies.tests.test_renown_phase_b import _make_primary_persona

CENTER_OF_ATTENTION = 50


def _card(persona: object, percent: int = CENTER_OF_ATTENTION) -> None:
    grant_lever(persona.character_sheet, FAME_GAIN_CATEGORY_NAME, FAME_GAIN_TARGET_NAME, percent)


class FameGainForTests(TestCase):
    def setUp(self) -> None:
        self.persona = _make_primary_persona()

    def test_without_a_lever_the_gain_is_whole(self) -> None:
        assert fame_gain_for(self.persona, 10) == 10

    def test_a_lever_at_zero_changes_nothing(self) -> None:
        _card(self.persona, 0)

        assert fame_gain_for(self.persona, 10) == 10

    def test_half_again_more_with_part_points_dropped(self) -> None:
        _card(self.persona)

        assert fame_gain_for(self.persona, 10) == 15
        assert fame_gain_for(self.persona, 3) == 4

    def test_a_loss_is_never_scaled_and_costs_no_query(self) -> None:
        _card(self.persona)

        with self.assertNumQueries(0):
            assert fame_gain_for(self.persona, -10) == -10
            assert fame_gain_for(self.persona, 0) == 0

    def test_a_gain_never_becomes_a_loss(self) -> None:
        _card(self.persona, -300)

        assert fame_gain_for(self.persona, 10) == 0


class FameGainCallSiteTests(TestCase):
    """Each place that adds fame adds half again more for the card's holder."""

    def setUp(self) -> None:
        self.persona = _make_primary_persona()
        _card(self.persona)

    def _fame(self) -> int:
        self.persona.refresh_from_db()
        return self.persona.fame_points

    def test_a_renown_award(self) -> None:
        deed_fame = MAGNITUDE_FAME_AWARDS["moderate"]

        result = fire_renown_award(persona=self.persona, magnitude=RenownMagnitude.MODERATE)

        assert self._fame() == deed_fame * 150 // 100
        # The award still reports the deed's own fame.
        assert result.fame_awarded == deed_fame

    def test_a_spread_deed(self) -> None:
        deed = SimpleNamespace(persona=self.persona, persona_id=self.persona.pk)

        apply_spread_fame_bump(deed, npc_audience=10, success_level=1)

        assert self._fame() == 15

    def test_a_mission_report_gain_and_its_unscaled_loss(self) -> None:
        reporter = SimpleNamespace(character_sheet=self.persona.character_sheet)

        _apply_fame_prestige(reporter, 10)
        assert self._fame() == 15

        _apply_fame_prestige(reporter, -10)
        assert self._fame() == 5

    def test_a_paid_fame_display(self) -> None:
        purse = get_or_create_purse(self.persona.character_sheet)
        transfer(amount=1_000, reason="seed", to_purse=purse)

        gained = fund_fame_display(self.persona, amount=500)

        # 500 coppers buy 50 points, and half again more is 75.
        assert gained == 75
        assert self._fame() == 75
        purse.refresh_from_db()
        assert purse.balance == 500

    def test_decay_is_never_scaled(self) -> None:
        plain = _make_primary_persona()
        set_persona_fame(self.persona, 1000)
        set_persona_fame(plain, 1000)

        apply_persona_fame_decay(self.persona)
        apply_persona_fame_decay(plain)

        plain.refresh_from_db()
        assert self._fame() == plain.fame_points
