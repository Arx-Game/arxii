"""Celestial resonance comes slowly in a crowded aura, and the dark self (#5347).

The maintainer's rules (2026-11-29):

* "Everything, I think. Basically everything you can make a heroism check to boost. Redemption
  is probably slowed as well but we'd probably have a floor for this that would be tunable.
  Like maybe 5% or 10% of normal speed is the floor."
* "So I don't want Celestial to dilute out of aura. I -do- want Celetial to be earned -slower-
  based on her aura growing less Celestial, so it's a compounding effect."
* "by design, we want someone who plays sort of a 'ruthless hero' so popular in manhwa or anime
  to be impossible to remain as celestial: it just doesn't work. To be celestial and remain
  celestial, you must be genuinely kind."
* "It'd be the -action- of transforming that is Abyssal: choosing to turn into her Dark Self is
  an Abyssal act - she owns that choice. What the Dark Self -does- may not contaminate her, but
  letting herself transform does."

Numbers staff set here: Celestial's floor is 5 percent of normal speed (Primal and Abyssal stay
at 100, no slowdown). A marked Success is worth 100 at the full share of the lowest strength.
Hand-worked from the spec:

* A gain keeps the larger of her aura's share in that affinity and the floor, in percent. At 10
  percent Celestial a marked Mercy of 100 pays 10; at 0 percent it pays the floor, 5. An Abyssal
  mark pays all 100 whatever she is.
* Wren is wholly Celestial with 100 Mercy behind her. A cruel act marked as Cruelty pays 100, so
  her lifetime resonance is 100 Mercy and 100 Cruelty, an aura of 50 percent Celestial and 50
  percent Abyssal. Her next marked Mercy of 100 pays 50. Nothing was taken from her Mercy.
* Redemption turns Ruin into Dawnlight at the authored 0.5. Her aura is 60 percent Abyssal and
  40 percent Celestial, so the multiplier is 0.5 * 40 / 100 = 0.2 and 100 Ruin becomes 20.
* Ysmay is 70 Mercy and 30 Cruelty of lifetime resonance. Choosing the Ashen Ysmay pays 40
  Cruelty at the Abyss's earn rate of 150 percent, 40 * 150 // 100 = 60, so her lifetime is 70
  Mercy and 90 Cruelty: 43.75 percent Celestial, 56.25 percent Abyssal. A moon that forces the
  same change pays nothing.
"""

from __future__ import annotations

from decimal import Decimal

from django.test import override_settings

from evennia_extensions.factories import RoomProfileFactory
from integration_tests.harness import JourneyCase
from integration_tests.test_acting_aura_journeys import _AShifter
from integration_tests.test_attested_resonance_journeys import _Attested
from integration_tests.test_losing_control_journeys import _ControlLossCase, _night_full_moon
from world.checks.test_helpers import force_check_outcome
from world.classes.factories import CharacterClassLevelFactory
from world.conditions.services import apply_condition
from world.forms.factories import CharacterFormFactory, CharacterFormStateFactory
from world.forms.models import ActiveAlternateSelf, FormType
from world.magic.constants import RitualExecutionKind, TargetKind
from world.magic.factories import (
    CharacterAuraFactory,
    CharacterResonanceFactory,
    GiftFactory,
    ResonanceFactory,
    RitualFactory,
    ThreadFactory,
    ensure_conversion_pairs,
    set_aura_split,
)
from world.magic.models import (
    Affinity,
    AffinityInteraction,
    CharacterResonance,
    CompromiseActType,
    KindledDeedAward,
    ResonanceConversion,
    ResonanceGrant,
)
from world.species.factories import SpeciesFactory, SpeciesGiftGrantFactory
from world.species.moon_provisioning import (
    SEED_LYCAN_GIFT_NAME,
    SEED_LYCAN_SPECIES_NAME,
    ensure_lycan_battle_form,
    ensure_lycan_blood_condition,
    ensure_moon_control_loss_trigger,
)
from world.species.tasks import moon_reconcile_tick

AURAS_URL = "/api/magic/character-auras/"
_FALL_PATH = "world.magic.services.fall_redemption.perform_fall"
MERCY_MARK = "You inspire. Your Mercy grows by {amount}, and you are wearier."
CRUELTY_MARK = "You gloat. Your Cruelty grows by {amount}."


class _ACrowdedAura(_Attested):
    """The Lantern of the marking journeys, with a marked act worth 100 and Celestial's floor
    at 5 percent."""

    def setUp(self) -> None:
        super().setUp()
        award = KindledDeedAward.objects.get(outcome_tier=self.success)
        award.amount = 100
        award.save()
        self.celestial.other_affinity_gain_floor_percent = 5
        self.celestial.save()
        Affinity.objects.clear_cache()

    @staticmethod
    def give_aura(character, *, celestial: str, primal: str, abyssal: str) -> None:
        set_aura_split(
            CharacterAuraFactory(character=character.sheet_data),
            celestial=celestial,
            primal=primal,
            abyssal=abyssal,
        )

    def mark_mercy(self, character, what: str) -> str:
        self.give_capacity(character)
        act = self.take_act(character, None, what)
        return self.mark_by_telnet(character, "mercy", act, "kneels beside the stranger.")

    def shares_of(self, character) -> dict[str, Decimal]:
        """Her aura as her own sheet shows it, by affinity name."""
        response = self.rest(character).get(AURAS_URL, {"character": character.sheet_data.pk})
        self.assertEqual(response.status_code, 200, response.content)
        return {
            row["affinity_name"]: Decimal(row["percent"]) for row in response.json()[0]["shares"]
        }


class ACelestialGainSlowsAsItsShareFalls(_ACrowdedAura):
    """Verification 5: the larger of her share and the floor is the speed of a Celestial gain."""

    def test_a_marked_act_pays_her_share_of_celestial_and_at_none_the_floor(self) -> None:
        self.give_aura(self.wren, celestial="10", primal="0", abyssal="90")
        self.give_aura(self.brannoc, celestial="0", primal="0", abyssal="100")

        at_ten = self.mark_mercy(self.wren, "Tended the stranger")
        at_none = self.mark_mercy(self.brannoc, "Sat with the dying")

        self.assertIn(MERCY_MARK.format(amount=10), at_ten)
        self.assertEqual(self.balance(self.wren, self.mercy), 10)
        self.assertIn(MERCY_MARK.format(amount=5), at_none)
        self.assertEqual(self.balance(self.brannoc, self.mercy), 5)

    def test_primal_and_abyssal_gain_never_slows(self) -> None:
        self.give_aura(self.daven, celestial="90", primal="0", abyssal="10")
        act = self.take_act(self.daven, None, "Frightened the grave-wight")

        told = self.mark_by_telnet(self.daven, "cruelty", act, "snarls.")

        self.assertIn(CRUELTY_MARK.format(amount=100), told)
        self.assertEqual(self.balance(self.daven, self.cruelty), 100)

    def test_a_cruel_act_by_a_celestial_grows_the_abyss_and_slows_her_next_mercy(self) -> None:
        sheet = self.wren.sheet_data
        self.give_aura(self.wren, celestial="100", primal="0", abyssal="0")
        CharacterResonanceFactory(
            character_sheet=sheet, resonance=self.mercy, balance=100, lifetime_earned=100
        )
        self.assertEqual(self.shares_of(self.wren), {"Celestial": Decimal(100)})

        cruel = self.take_act(self.wren, None, "Struck the bound prisoner")
        told = self.mark_by_telnet(self.wren, "cruelty", cruel, "strikes the bound man again.")

        self.assertIn(CRUELTY_MARK.format(amount=100), told)
        self.assertEqual(
            self.shares_of(self.wren), {"Celestial": Decimal(50), "Abyssal": Decimal(50)}
        )

        kind = self.mark_mercy(self.wren, "Bound the prisoner's wound")

        # Her Celestial share is 50 percent now, so the same act pays half. Nothing was taken
        # from her Mercy: 100 and the 50 it earned.
        self.assertIn(MERCY_MARK.format(amount=50), kind)
        self.assertEqual(self.balance(self.wren, self.mercy), 150)


class RedemptionIsSlowedToo(JourneyCase):
    """Verification 5: Redemption's multiplier shrinks by the share of Celestial she holds."""

    def setUp(self) -> None:
        super().setUp()
        self.celestial, _primal, self.abyssal = ensure_conversion_pairs()
        self.celestial.other_affinity_gain_floor_percent = 5
        self.celestial.save()
        Affinity.objects.clear_cache()
        AffinityInteraction.objects.clear_cache()
        self.ruin = ResonanceFactory(name="Ruin", affinity=self.abyssal)
        self.dawnlight = ResonanceFactory(name="Dawnlight", affinity=self.celestial)
        ResonanceConversion.objects.create(
            source_resonance=self.ruin,
            target_affinity=self.celestial,
            target_resonance=self.dawnlight,
        )
        RitualFactory(
            name="Ritual of Falling",
            execution_kind=RitualExecutionKind.SERVICE,
            service_function_path=_FALL_PATH,
        )
        room = self.make_room("The Threshold")
        self.ysmay = self.make_player("Ysmay", room=room)
        self.sheet = self.ysmay.sheet_data
        set_aura_split(
            CharacterAuraFactory(character=self.sheet),
            celestial="40",
            primal="0",
            abyssal="60",
        )
        CharacterResonanceFactory(
            character_sheet=self.sheet, resonance=self.ruin, balance=100, lifetime_earned=100
        )

    def test_a_redemption_at_forty_percent_celestial_turns_a_fifth(self) -> None:
        told = self.telnet(
            self.ysmay, f"ritual Ritual of Falling target_affinity={self.celestial.pk}"
        )

        # The rite's only line is this one: the game does not tell her how much turned, so the
        # amount is read from what she holds.
        self.assertIn("You perform Ritual of Falling.", told)
        dawnlight = CharacterResonance.objects.get(
            character_sheet=self.sheet, resonance=self.dawnlight
        )
        # 0.5 * 40 / 100 = 0.2 of the 100 Ruin, where a full-speed Redemption gives 50.
        self.assertEqual(dawnlight.balance, 20)


class ChoosingTheDarkSelfPaysTheAbyss(_AShifter):
    """Verification 10: her own choice to become the Ashen Ysmay is an Abyssal act."""

    def setUp(self) -> None:
        super().setUp()
        self.abyssal.earn_rate_percent = 150
        self.abyssal.save()
        Affinity.objects.clear_cache()
        self.mercy = ResonanceFactory(name="Mercy", affinity=self.celestial)
        self.cruelty = ResonanceFactory(name="Cruelty", affinity=self.abyssal)
        self.ysmay, self.sheet, self.alt = self.make_shifter(
            "Ysmay", room=self.room, mask_affinity=self.abyssal,
            celestial="70", primal="0", abyssal="30",
        )  # fmt: skip
        CharacterResonanceFactory(
            character_sheet=self.sheet, resonance=self.mercy, balance=0, lifetime_earned=70
        )
        CharacterResonanceFactory(
            character_sheet=self.sheet, resonance=self.cruelty, balance=0, lifetime_earned=30
        )
        self.alt.assumption_act = CompromiseActType.objects.create(
            name="Giving in to the Ashen Ysmay",
            target_resonance=self.cruelty,
            amount=40,
            is_cruelty=True,
        )
        self.alt.save()

    def test_typing_form_shift_pays_the_abyss_at_its_earn_rate_and_lowers_her_celestial(
        self,
    ) -> None:
        self.shift(self.ysmay)

        cruelty = CharacterResonance.objects.get(character_sheet=self.sheet, resonance=self.cruelty)
        self.assertEqual(cruelty.balance, 60)  # 40 * 150 // 100
        mercy = CharacterResonance.objects.get(character_sheet=self.sheet, resonance=self.mercy)
        self.assertEqual(mercy.lifetime_earned, 70)  # nothing is taken from the Celestial
        response = self.api(self.account_of(self.ysmay)).get(
            AURAS_URL, {"character": self.sheet.pk}
        )
        shares = {
            row["affinity_name"]: Decimal(row["percent"]) for row in response.json()[0]["shares"]
        }
        self.assertEqual(shares, {"Celestial": Decimal("43.75"), "Abyssal": Decimal("56.25")})


@override_settings(SEED_SAMPLE_CONTENT=True)
class AMoonThatForcesTheChangePaysNothing(_ControlLossCase):
    """Verification 10: a change forced on her is not her choice, so it pays nothing."""

    def setUp(self) -> None:
        super().setUp()
        _celestial, _primal, abyssal = ensure_conversion_pairs()
        Affinity.objects.clear_cache()
        self.cruelty = ResonanceFactory(name="Cruelty", affinity=abyssal)
        species = SpeciesFactory(name=SEED_LYCAN_SPECIES_NAME)
        gift = GiftFactory(name=SEED_LYCAN_GIFT_NAME)
        grant = SpeciesGiftGrantFactory(species=species, gift=gift)
        grant.drawback_condition = ensure_lycan_blood_condition()
        grant.save(update_fields=["drawback_condition"])
        self.trigger = ensure_moon_control_loss_trigger()
        hill = RoomProfileFactory(is_outdoor=True).objectdb
        self.wynn = self.make_player("Wynn", room=hill)
        self.sheet = self.wynn.sheet_data
        CharacterClassLevelFactory(character=self.sheet, level=1)
        self.sheet.invalidate_class_level_cache()
        ThreadFactory(
            owner=self.sheet,
            target_kind=TargetKind.GIFT,
            target_gift=gift,
            target_trait=None,
            level=2,
        )
        apply_condition(self.wynn, self.trigger.vulnerability)
        true_form = CharacterFormFactory(character=self.sheet, name="True", form_type=FormType.TRUE)
        CharacterFormStateFactory(character=self.sheet, active_form=true_form)
        self.battle_form = ensure_lycan_battle_form(self.sheet)
        self.battle_form.assumption_act = CompromiseActType.objects.create(
            name="Giving in to the wolf",
            target_resonance=self.cruelty,
            amount=40,
            is_cruelty=True,
        )
        self.battle_form.save()

    def test_the_moon_changes_her_and_she_is_paid_nothing(self) -> None:
        self.watch(self.wynn)
        with (
            self.captureOnCommitCallbacks(execute=True),
            _night_full_moon(),
            force_check_outcome(self.failure),
        ):
            moon_reconcile_tick()

        self.assertTrue(
            ActiveAlternateSelf.objects.filter(
                character=self.sheet, alternate_self=self.battle_form
            ).exists()
        )
        self.assertFalse(
            CharacterResonance.objects.filter(
                character_sheet=self.sheet, resonance=self.cruelty
            ).exists()
        )
        self.assertFalse(ResonanceGrant.objects.filter(character_sheet=self.sheet).exists())
        # The game announces no payment, so there is no line to read: she is told of no gain.
        self.assertNotTold(self.wynn, "resonance")
