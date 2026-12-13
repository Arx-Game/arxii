"""Journeys for what reads the perks a thread holds (#4458).

Two readers move from the older picks and signatures to the perks a thread holds:

* The cast. Ysmay's technique thread holds two perks and Hobb's holds none. Each casts the
  same technique on themself through the web cast endpoint. Ysmay's cast adds up both perks'
  intensity (3 and 4, so her cast opens 7 above Hobb's) and lands both perks' conditions on
  her. Neither pose carries any perk text.
* What a sight reads of a cast (#5403). Wren casts a sight that reads perks; Hobb casts none.
  Ysmay has switched one of her two perks on for the persona she shows. When she casts, Wren
  alone is privately told that perk's staff name and sight text, and the sight stays up, so
  the next cast tells Wren again. A telnet client reads the same line. A concealed cast tells
  Wren only when Wren's roll names the caster. A sight holder who blocked or IC-muted Ysmay
  is told nothing. In a fight, a combat cast tells a sight holder in the room the same way.
* A vow's added effect. Ysmay and Hobb hold one Durance vow with a base row that dazes a held
  enemy and a row on the perk "Binding Grip" that also slows it. The row on the perk applies
  only while Ysmay's thread holds Binding Grip and it is active: the row is off while the
  perk it requires is not held, on once that perk is held, and off again once Binding Grip
  is refunded. The base row always applies.

Every expected number is worked by hand from the perks below. These journeys run on the
Postgres tier, so CI runs them.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
import logging

from actions.factories import ActionTemplateFactory
from evennia_extensions.models import PlayerData
from integration_tests.harness import JourneyCase
from integration_tests.test_vow_added_effects_in_combat_journeys import every_check_succeeds
from integration_tests.test_vow_focus_picks_in_combat_journeys import VowHoldFixture
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import force_check_outcome, force_every_check_outcome
from world.combat.constants import ParticipantStatus
from world.combat.models import CombatParticipant
from world.combat.services import resolve_round
from world.conditions.factories import ConditionTemplateFactory
from world.conditions.services import apply_condition, get_active_conditions
from world.magic.constants import DETECT_CAST_CHECK_NAME, TargetKind
from world.magic.factories import (
    BinaryEffectTypeFactory,
    CharacterAnimaFactory,
    CharacterAuraFactory,
    CharacterResonanceFactory,
    GiftFactory,
    ResonanceFactory,
    TechniqueAppliedConditionFactory,
    TechniqueFactory,
    TechniqueStyleFactory,
    ThreadFactory,
    ThreadPerkAppliedConditionFactory,
    ThreadPerkFactory,
    ThreadPerkHoldingFactory,
    ensure_canonical_affinities,
)
from world.magic.models import Affinity
from world.magic.models.perks import ThreadPerkConfig
from world.magic.models.techniques import ConditionTargetKind
from world.scenes.block_services import create_block
from world.scenes.constants import InteractionVisibility
from world.scenes.factories import SceneFactory
from world.scenes.models import Interaction
from world.scenes.mute_services import set_mute
from world.scenes.tests.cast_test_helpers import grant_technique
from world.traits.factories import CheckSystemSetupFactory
from world.traits.models import CheckOutcome
from world.vitals.models import CharacterVitals

CAST_URL = "/api/action-requests/cast/"
BASE_LEDGER_LINE = "channeled intensity"


@contextmanager
def server_tracebacks() -> Iterator[list[str]]:
    """The tracebacks of the errors the API turned into a 500 inside the block.

    The test settings silence ``web.api.exceptions``, so a 500 reaches a journey as a bare
    "Internal server error". A failed assertion carries these instead (#5513).
    """
    log = logging.getLogger("web.api.exceptions")
    seen: list[str] = []

    class _Keep(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            seen.append(logging.Formatter().format(record))

    keep = _Keep(level=logging.ERROR)
    level = log.level
    log.setLevel(logging.ERROR)
    log.addHandler(keep)
    try:
        yield seen
    finally:
        log.removeHandler(keep)
        log.setLevel(level)


class TwoPerksOnOneTechniqueThreadEachReachACast(JourneyCase):
    """Ysmay's technique thread holds two perks; Hobb's holds none."""

    def setUp(self) -> None:
        super().setUp()
        CheckSystemSetupFactory.create()
        Affinity.objects.clear_cache()
        _celestial, primal, _abyssal = ensure_canonical_affinities()
        self.warmth = ResonanceFactory(name="Warmth", affinity=primal)
        self.room = self.make_room("The Lantern")
        self.scene = SceneFactory(room=self.room)
        self.technique = TechniqueFactory(
            gift=GiftFactory(),
            intensity=20,
            control=40,
            anima_cost=1,
            effect_type=BinaryEffectTypeFactory(),
            damage_profile=False,
            action_template=ActionTemplateFactory(),
        )
        self.ysmay = self.caster("Ysmay")
        self.hobb = self.caster("Hobb")

        self.mark_a = ConditionTemplateFactory(name="<mark a>", can_be_dispelled=True)
        self.mark_b = ConditionTemplateFactory(name="<mark b>", can_be_dispelled=True)
        thread = ThreadFactory(
            owner=self.ysmay.sheet_data,
            resonance=self.warmth,
            target_kind=TargetKind.TECHNIQUE,
            target_trait=None,
            target_technique=self.technique,
            level=10,
            name="Strand",
        )
        costly = self.perk("<costly perk>", delta=3, sight="<costly sight>", mark=self.mark_a)
        cheap = self.perk("<cheap perk>", delta=4, sight="<cheap sight>", mark=self.mark_b)
        self.costly_holding = ThreadPerkHoldingFactory(
            thread=thread,
            perk=costly,
            points_spent=5,
            custom_name="<her own name>",
            custom_description="<her own words>",
        )
        ThreadPerkHoldingFactory(thread=thread, perk=cheap, points_spent=2)
        self.ysmay.threads.invalidate()

    def caster(self, name: str):
        """A player who knows the technique, with anima and a true Primal aura."""
        character = self.make_player(name, room=self.room)
        sheet = character.sheet_data
        CharacterAnimaFactory(character=sheet, current=50, maximum=50)
        CharacterVitals.objects.create(
            character_sheet=sheet, health=50, max_health=50, base_max_health=50
        )
        CharacterAuraFactory(character=sheet, celestial="0", primal="100", abyssal="0")
        CharacterResonanceFactory(character_sheet=sheet, resonance=self.warmth, balance=10)
        grant_technique(sheet.primary_persona, self.technique)
        return character

    @staticmethod
    def perk(name: str, *, delta: int, sight: str, mark):
        perk = ThreadPerkFactory(name=name, flat_intensity_delta=delta, sight_text=sight)
        ThreadPerkAppliedConditionFactory(
            perk=perk,
            condition=mark,
            target_kind=ConditionTargetKind.SELF,
            minimum_success_level=0,
            base_severity=1,
            stack_count=1,
        )
        return perk

    def post_cast(self, character, technique) -> dict:
        with server_tracebacks() as tracebacks:
            response = self.api(self.account_of(character)).post(
                CAST_URL,
                {
                    "scene": self.scene.pk,
                    "initiator_persona": character.sheet_data.primary_persona.pk,
                    "technique_id": technique.pk,
                },
                format="json",
            )
        self.assertEqual(response.status_code, 201, "\n".join(tracebacks) or response.data)
        return response.json()

    def cast(self, character, technique=None) -> dict:
        with (
            force_check_outcome(CheckOutcome.objects.get(name="Success")),
            self.captureOnCommitCallbacks(execute=True),
        ):
            return self.post_cast(character, technique or self.technique)

    def test_both_perks_add_their_intensity_to_her_cast(self) -> None:
        shown = self.cast(self.ysmay)["result"]["power_ledger"]["entries"][0]
        unperked = self.cast(self.hobb)["result"]["power_ledger"]["entries"][0]

        self.assertEqual(shown["source_label"], BASE_LEDGER_LINE)
        self.assertEqual(unperked["source_label"], BASE_LEDGER_LINE)
        # The same technique worked by two casters: the perks' 3 and 4 are the whole gap.
        self.assertEqual(shown["amount"] - unperked["amount"], 3 + 4)

    def test_both_perks_land_their_condition_on_her(self) -> None:
        self.cast(self.ysmay)

        for mark in (self.mark_a, self.mark_b):
            self.assertTrue(
                get_active_conditions(self.ysmay, condition=mark).exists(),
                f"{mark.name} did not land on Ysmay",
            )
        self.cast(self.hobb)
        for mark in (self.mark_a, self.mark_b):
            self.assertFalse(get_active_conditions(self.hobb, condition=mark).exists())

    def test_the_pose_carries_no_perk_text(self) -> None:
        cast = self.cast(self.ysmay)
        pose = Interaction.objects.get(pk=cast["outcome_interaction"]).content

        for hidden in ("sight>", "perk>", "<her own words>", "<her own name>"):
            self.assertNotIn(hidden, pose)

    def sight_technique(self):
        """A technique that puts a sight reading perks on its caster."""
        sight = TechniqueFactory(
            gift=GiftFactory(),
            intensity=20,
            control=40,
            anima_cost=1,
            effect_type=BinaryEffectTypeFactory(),
            damage_profile=False,
            action_template=ActionTemplateFactory(),
        )
        TechniqueAppliedConditionFactory(
            technique=sight,
            condition=ConditionTemplateFactory(name="<perk sight>", sight_reads_perks=True),
            target_kind=ConditionTargetKind.SELF,
            minimum_success_level=0,
        )
        return sight

    def sight_holders(self, *names: str) -> list:
        """A player per name, each of whom has cast the sight."""
        sight = self.sight_technique()
        holders = []
        for name in names:
            holder = self.caster(name)
            grant_technique(holder.sheet_data.primary_persona, sight)
            self.cast(holder, sight)
            holders.append(holder)
        return holders

    def told(self) -> str:
        """The private line, worked by hand: persona, staff perk name, sight text."""
        name = self.ysmay.sheet_data.primary_persona.name
        return f"{name}\n<costly perk>\nSight text: <costly sight>"

    def conceal_the_technique(self) -> None:
        gift = self.technique.gift
        gift.style = TechniqueStyleFactory(name="<veiled>", cast_concealment=3)
        gift.save(update_fields=["style"])

    def switch_the_costly_perk_on(self) -> None:
        result = self.web(
            self.ysmay,
            "show_thread_perk",
            holding_id=self.costly_holding.pk,
            persona_id=self.ysmay.sheet_data.primary_persona.pk,
            shown=True,
        ).detail
        self.assertTrue(result.success, result.message)

    def test_a_perk_sight_reads_the_switched_on_perk_in_private_each_cast(self) -> None:
        (wren,) = self.sight_holders("Wren")
        self.switch_the_costly_perk_on()
        self.watch(wren, self.hobb, self.ysmay)
        told = self.told()

        self.cast(self.ysmay)
        self.assertEqual(self.shown_rows(wren, "<costly perk>"), [told])
        for other in (self.hobb, self.ysmay):
            self.assertNotShownRow(other, "<costly sight>")
        for hidden in ("<cheap", "<her own"):
            self.assertNotShownRow(wren, hidden)

        # Reading the cast does not use the sight up.
        self.cast(self.ysmay)
        self.assertEqual(self.shown_rows(wren, "<costly perk>"), [told, told])

    def test_a_telnet_client_reads_the_same_line(self) -> None:
        (wren,) = self.sight_holders("Wren")
        self.switch_the_costly_perk_on()
        self.connect_telnet(wren)
        self.watch(wren)

        self.cast(self.ysmay)

        self.assertIn(self.told(), self.mailbox(wren).lines)

    def test_a_cast_the_sight_holder_cannot_attribute_tells_nothing(self) -> None:
        (wren,) = self.sight_holders("Wren")
        self.switch_the_costly_perk_on()
        # A concealing style and no detection check authored: nobody can name the caster.
        self.conceal_the_technique()
        self.watch(wren)

        self.cast(self.ysmay)

        self.assertNotShownRow(wren, "<costly")

    def test_a_concealed_cast_the_sight_holder_does_attribute_tells_them(self) -> None:
        (wren,) = self.sight_holders("Wren")
        self.switch_the_costly_perk_on()
        self.conceal_the_technique()
        CheckTypeFactory(name=DETECT_CAST_CHECK_NAME)
        self.watch(wren)

        # A critical success on every roll, so Wren's roll names the caster.
        with (
            force_every_check_outcome(CheckOutcome.objects.get(name="Critical Success")),
            self.captureOnCommitCallbacks(execute=True),
        ):
            response = self.post_cast(self.ysmay, self.technique)

        pose = Interaction.objects.get(pk=response["outcome_interaction"])
        self.assertEqual(pose.visibility, InteractionVisibility.PERCEIVED_ONLY)
        self.assertEqual(self.shown_rows(wren, "<costly perk>"), [self.told()])

    def assert_told_only_to_the_one_who_does_not_hide_her(self, hider, other) -> None:
        self.watch(hider, other)

        self.cast(self.ysmay)

        self.assertNotShownRow(hider, "<costly")
        self.assertEqual(self.shown_rows(other, "<costly perk>"), [self.told()])

    def test_a_sight_holder_who_blocked_the_caster_is_told_nothing(self) -> None:
        wren, mira = self.sight_holders("Wren", "Mira")
        self.switch_the_costly_perk_on()
        create_block(
            blocker_account=self.account_of(wren),
            blocker_persona=wren.sheet_data.primary_persona,
            blocked_persona=self.ysmay.sheet_data.primary_persona,
            reason="<test>",
        )

        self.assert_told_only_to_the_one_who_does_not_hide_her(wren, mira)

    def test_a_sight_holder_who_ic_muted_the_caster_is_told_nothing(self) -> None:
        wren, mira = self.sight_holders("Wren", "Mira")
        self.switch_the_costly_perk_on()
        set_mute(
            owner=PlayerData.objects.get(account=self.account_of(wren)),
            muted_persona=self.ysmay.sheet_data.primary_persona,
            ooc=False,
        )

        self.assert_told_only_to_the_one_who_does_not_hide_her(wren, mira)


class ASightReadsAPerkOnACombatCast(VowHoldFixture):
    """Ysmay casts Hold in a fight; Wren stands in the yard with a sight that reads perks."""

    def test_the_sight_holder_alone_is_told_after_the_round_resolves(self) -> None:
        sheet = self.ysmay.sheet_data
        thread = ThreadFactory(
            owner=sheet,
            resonance=ResonanceFactory(),
            target_kind=TargetKind.TECHNIQUE,
            target_trait=None,
            target_technique=self.hold,
            level=10,
            name="Strand",
        )
        holding = ThreadPerkHoldingFactory(
            thread=thread,
            perk=ThreadPerkFactory(name="<held perk>", sight_text="<held sight>"),
        )
        self.ysmay.threads.invalidate()
        switched = self.web(
            self.ysmay,
            "show_thread_perk",
            holding_id=holding.pk,
            persona_id=sheet.primary_persona.pk,
            shown=True,
        ).detail
        self.assertTrue(switched.success, switched.message)
        wren = self.make_player("Wren", room=self.yard)
        apply_condition(wren, ConditionTemplateFactory(name="<sight>", sight_reads_perks=True))
        self.watch(wren, self.hobb)

        self.declare_hold(self.ysmay, self.ysmays_bandit)
        with every_check_succeeds(), self.captureOnCommitCallbacks(execute=True):
            resolve_round(self.encounter)

        told = f"{sheet.primary_persona.name}\n<held perk>\nSight text: <held sight>"
        self.assertEqual(self.shown_rows(wren, "<held perk>"), [told])
        self.assertNotShownRow(self.hobb, "<held sight>")


class AVowEffectRowAppliesOnlyWhileItsPerkIsActive(VowHoldFixture):
    """Ysmay's Hold slows her bandit only while Binding Grip is held and active."""

    def setUp(self) -> None:
        super().setUp()
        self.bracing = ThreadPerkFactory(name="<bracing>")
        self.grip.requires = self.bracing
        self.grip.save()

    def hold_round(self) -> None:
        self.declare_hold(self.ysmay, self.ysmays_bandit)
        with every_check_succeeds():
            resolve_round(self.encounter)

    def test_the_row_is_off_while_the_perk_it_requires_is_not_held(self) -> None:
        self.hold_round()

        self.assertEqual(self.conditions_on(self.ysmays_bandit), {"Dazed"})

    def test_the_row_is_on_once_the_required_perk_is_held(self) -> None:
        ThreadPerkHoldingFactory(thread=self.ysmays_holding.thread, perk=self.bracing)

        self.hold_round()

        self.assertEqual(self.conditions_on(self.ysmays_bandit), {"Dazed", "Slowed"})

    def test_the_row_is_off_again_once_the_perk_is_refunded(self) -> None:
        ThreadPerkHoldingFactory(thread=self.ysmays_holding.thread, perk=self.bracing)
        ThreadPerkConfig.objects.update_or_create(pk=1, defaults={"refund_ap_cost": 0})
        # A refund is refused while she is in a fight or in a room where a scene runs, so
        # she steps out of the fight and the yard, refunds the way a player does, and comes
        # back for the round.
        fighter = CombatParticipant.objects.get(
            encounter=self.encounter, character_sheet=self.ysmay.sheet_data
        )
        fighter.status = ParticipantStatus.REMOVED
        fighter.save()
        self.ysmay.location = self.make_room("The Lane")
        refunded = self.web(
            self.ysmay, "refund_thread_perk", holding_id=self.ysmays_holding.pk
        ).detail
        self.assertTrue(refunded.success, refunded.message)
        self.ysmay.location = self.yard
        fighter.status = ParticipantStatus.ACTIVE
        fighter.save()

        self.hold_round()

        self.assertEqual(self.conditions_on(self.ysmays_bandit), {"Dazed"})
