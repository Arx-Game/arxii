"""Tests for two-sided contract WIN rewards (#1770 PR3).

Covers the E2E win payout (money + resonance to every participant), the
anti-farming gate (no activation / unready / effective NONE pays nothing while
loss consequences keep firing), GROUP-scope machine grading honoring the same
gate with explicit participants, and the StakeRewardLine serializer gates
(lock, ownership, sink shape). #3561 retired the GM constrained pick; every
payout now flows through machine grading.
"""

from unittest import mock

from django.urls import reverse
from evennia.utils.test_resources import EvenniaTestCase
from rest_framework import status
from rest_framework.test import APITestCase

from actions.factories import ConsequencePoolEntryFactory, ConsequencePoolFactory
from evennia_extensions.factories import AccountFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.constants import EffectType
from world.checks.factories import ConsequenceEffectFactory, ConsequenceFactory
from world.classes.factories import CharacterClassFactory, CharacterClassLevelFactory
from world.clues.constants import ClueTargetKind
from world.clues.factories import ClueFactory
from world.codex.constants import CodexKnowledgeStatus
from world.codex.factories import CodexEntryFactory
from world.codex.models import CharacterCodexKnowledge
from world.currency.models import CurrencyTransfer
from world.currency.services import get_or_create_purse
from world.gm.constants import GMLevel
from world.gm.factories import GMProfileFactory, GMTableFactory, seed_default_gm_level_caps
from world.items.factories import ItemTemplateFactory
from world.items.models import ItemInstance
from world.magic.constants import GainSource
from world.magic.factories import ResonanceFactory
from world.magic.models import CharacterResonance, ResonanceGrant
from world.roster.factories import RosterEntryFactory
from world.secrets.factories import SecretFactory
from world.societies.constants import RenownRisk, StakeSeverity
from world.societies.factories import LegendSourceTypeFactory
from world.societies.models import LegendEvent
from world.stories.constants import (
    BeatOutcome,
    BeatPredicateType,
    StakeResolutionColumn,
    StakeRewardSink,
    StoryMaturity,
    StoryScope,
)
from world.stories.factories import (
    BeatFactory,
    ChapterFactory,
    EpisodeFactory,
    GroupStoryProgressFactory,
    StakeFactory,
    StakeResolutionFactory,
    StakeRewardLineFactory,
    StoryFactory,
    StoryProgressFactory,
    TransitionFactory,
    seed_default_risk_calibrations,
)
from world.stories.models import StakeContractActivation, StakeOutcome, TransitionRequiredOutcome
from world.stories.services.beats import record_outcome_tier_completion
from world.stories.services.stakes import activate_stakes_contract
from world.traits.factories import CheckOutcomeFactory


def _level_sheet(sheet, level):
    """Give ``sheet`` a CharacterClassLevel so _character_level reads ``level``."""
    CharacterClassLevelFactory(
        character=sheet, character_class=CharacterClassFactory(), level=level
    )
    return sheet


def _add_removal_jeopardy(beat):
    """Downstream OUTLINE episode with a REMOVAL stake, one failure hop away."""
    fight_episode = EpisodeFactory(chapter=beat.episode.chapter, maturity=StoryMaturity.OUTLINE)
    transition = TransitionFactory(source_episode=beat.episode, target_episode=fight_episode)
    TransitionRequiredOutcome.objects.create(
        transition=transition, beat=beat, required_outcome=BeatOutcome.FAILURE
    )
    fight_beat = BeatFactory(episode=fight_episode, risk=RenownRisk.EXTREME)
    StakeFactory(beat=fight_beat, severity=StakeSeverity.REMOVAL)


def _character_story_ready_beat(*, target_level=4, money=300, resonance_amount=0, resonance=None):
    """A CHARACTER-scope story whose HIGH beat clears readiness with reward lines.

    Returns (sheet, beat, progress, stake, win_resolution). Reward total must
    stay within HIGH's seeded band (300..1500) for the contract to be ready.
    """
    sheet = CharacterSheetFactory()
    story = StoryFactory(scope=StoryScope.CHARACTER, character_sheet=sheet)
    chapter = ChapterFactory(story=story)
    episode = EpisodeFactory(chapter=chapter)
    beat = BeatFactory(
        episode=episode,
        risk=RenownRisk.HIGH,
        target_level=target_level,
        predicate_type=BeatPredicateType.OUTCOME_TIER,
    )
    progress = StoryProgressFactory(story=story, character_sheet=sheet)
    stake = StakeFactory(beat=beat, severity=StakeSeverity.DIRE)
    win = StakeResolutionFactory(stake=stake, column=StakeResolutionColumn.WIN)
    StakeResolutionFactory(stake=stake, column=StakeResolutionColumn.LOSS)
    if money:
        StakeRewardLineFactory(resolution=win, sink=StakeRewardSink.MONEY, amount=money)
    if resonance_amount:
        StakeRewardLineFactory(
            resolution=win,
            sink=StakeRewardSink.RESONANCE,
            amount=resonance_amount,
            resonance=resonance,
        )
    _add_removal_jeopardy(beat)
    return sheet, beat, progress, stake, win


class WinRewardE2ETests(EvenniaTestCase):
    """Staked ready beat, activated at level, SUCCESS -> the contract pays."""

    @classmethod
    def setUpTestData(cls):
        seed_default_risk_calibrations()
        cls.win_tier = CheckOutcomeFactory(name="Reward Triumph", success_level=3)
        cls.fail_tier = CheckOutcomeFactory(name="Reward Rout", success_level=-2)

    def test_win_pays_money_and_resonance_to_participant(self):
        resonance = ResonanceFactory()
        sheet, beat, progress, stake, _win = _character_story_ready_beat(
            money=300, resonance_amount=100, resonance=resonance
        )
        _level_sheet(sheet, 4)
        activation = activate_stakes_contract(beat, [sheet])
        self.assertTrue(activation.is_ready)
        # #4599: the failure leads to an Extreme beat, so the contract locks at Extreme.
        self.assertEqual(activation.effective_risk, RenownRisk.EXTREME)

        record_outcome_tier_completion(progress=progress, beat=beat, outcome_tier=self.win_tier)

        outcome = StakeOutcome.objects.get(stake=stake)
        self.assertEqual(outcome.column, StakeResolutionColumn.WIN)
        purse = get_or_create_purse(sheet)
        purse.refresh_from_db()
        self.assertEqual(purse.balance, 300)
        # Ledger honesty (#1770 PR3 review): the reason names a stake reward,
        # not a mission reward.
        ledger_row = CurrencyTransfer.objects.get(to_purse=purse)
        self.assertEqual(ledger_row.reason, f"stake reward: stake:{stake.pk}")
        cr = CharacterResonance.objects.get(character_sheet=sheet, resonance=resonance)
        self.assertEqual(cr.balance, 100)
        grant = ResonanceGrant.objects.get(character_sheet=sheet)
        self.assertEqual(grant.source, GainSource.STAKE_REWARD)
        self.assertEqual(grant.amount, 100)

    def test_loss_pays_nothing(self):
        sheet, beat, progress, stake, _win = _character_story_ready_beat(money=300)
        _level_sheet(sheet, 4)
        activate_stakes_contract(beat, [sheet])

        record_outcome_tier_completion(progress=progress, beat=beat, outcome_tier=self.fail_tier)

        self.assertEqual(StakeOutcome.objects.get(stake=stake).column, StakeResolutionColumn.LOSS)
        purse = get_or_create_purse(sheet)
        purse.refresh_from_db()
        self.assertEqual(purse.balance, 0)


class AntiFarmingGateTests(EvenniaTestCase):
    """Pillars 4/7/8: only a ready, effective-risk-bearing activation pays."""

    @classmethod
    def setUpTestData(cls):
        seed_default_risk_calibrations()
        cls.win_tier = CheckOutcomeFactory(name="Farm Triumph", success_level=3)
        cls.fail_tier = CheckOutcomeFactory(name="Farm Rout", success_level=-2)

    def test_unready_activation_win_pays_nothing(self):
        """target_level undeclared -> unready -> effective NONE -> no payout."""
        sheet, beat, progress, stake, _win = _character_story_ready_beat(
            target_level=None, money=300
        )
        _level_sheet(sheet, 4)
        activation = activate_stakes_contract(beat, [sheet])
        self.assertFalse(activation.is_ready)
        self.assertEqual(activation.effective_risk, RenownRisk.NONE)

        record_outcome_tier_completion(progress=progress, beat=beat, outcome_tier=self.win_tier)

        self.assertEqual(StakeOutcome.objects.get(stake=stake).column, StakeResolutionColumn.WIN)
        purse = get_or_create_purse(sheet)
        purse.refresh_from_db()
        self.assertEqual(purse.balance, 0)

    def test_unready_activation_loss_consequences_still_fire(self):
        """The gate only starves the payout (pillar 7).

        The contract is open and unready, so it prices nothing and a LEGEND_AWARD in its
        loss pool stays quiet (#4599); the machine still grades the LOSS column.
        """
        sheet, beat, progress, stake, _win = _character_story_ready_beat(
            target_level=None, money=300
        )
        consequence = ConsequenceFactory(outcome_tier=self.fail_tier)
        ConsequenceEffectFactory(
            consequence=consequence,
            effect_type=EffectType.LEGEND_AWARD,
            legend_base_value=10,
            legend_source_type=LegendSourceTypeFactory(),
            legend_description_template="Unready loss still lands.",
        )
        pool = ConsequencePoolFactory()
        ConsequencePoolEntryFactory(pool=pool, consequence=consequence)
        loss = stake.resolutions.get(column=StakeResolutionColumn.LOSS)
        loss.consequence_pool = pool
        loss.save(update_fields=["consequence_pool"])
        _level_sheet(sheet, 4)
        activate_stakes_contract(beat, [sheet])

        record_outcome_tier_completion(progress=progress, beat=beat, outcome_tier=self.fail_tier)

        self.assertFalse(LegendEvent.objects.exists())
        self.assertEqual(StakeOutcome.objects.get(stake=stake).column, StakeResolutionColumn.LOSS)
        purse = get_or_create_purse(sheet)
        purse.refresh_from_db()
        self.assertEqual(purse.balance, 0)

    def test_overleveled_party_effective_none_pays_nothing(self):
        """Ready contract, but the party out-levels it into effective NONE."""
        sheet, beat, progress, stake, _win = _character_story_ready_beat(money=300)
        _level_sheet(sheet, 12)  # target 4 + 8 over -> -4 tiers -> NONE
        activation = activate_stakes_contract(beat, [sheet])
        self.assertTrue(activation.is_ready)
        self.assertEqual(activation.effective_risk, RenownRisk.NONE)

        record_outcome_tier_completion(progress=progress, beat=beat, outcome_tier=self.win_tier)

        self.assertEqual(StakeOutcome.objects.get(stake=stake).column, StakeResolutionColumn.WIN)
        purse = get_or_create_purse(sheet)
        purse.refresh_from_db()
        self.assertEqual(purse.balance, 0)

    def test_no_activation_pays_nothing(self):
        """A staked beat completed without ever locking the contract pays nothing."""
        sheet, beat, progress, stake, _win = _character_story_ready_beat(money=300)

        record_outcome_tier_completion(progress=progress, beat=beat, outcome_tier=self.win_tier)

        outcome = StakeOutcome.objects.get(stake=stake)
        self.assertEqual(outcome.column, StakeResolutionColumn.WIN)
        self.assertIsNone(outcome.activation)
        purse = get_or_create_purse(sheet)
        purse.refresh_from_db()
        self.assertEqual(purse.balance, 0)


def _group_story_ready_beat():
    """A GROUP-scope story with a ready, activated HIGH beat awaiting completion."""
    story = StoryFactory(scope=StoryScope.GROUP)
    chapter = ChapterFactory(story=story)
    episode = EpisodeFactory(chapter=chapter)
    gm_table = GMTableFactory()
    progress = GroupStoryProgressFactory(story=story, gm_table=gm_table, current_episode=episode)
    beat = BeatFactory(
        episode=episode,
        risk=RenownRisk.HIGH,
        target_level=4,
        predicate_type=BeatPredicateType.OUTCOME_TIER,
    )
    stake = StakeFactory(beat=beat, severity=StakeSeverity.DIRE)
    win = StakeResolutionFactory(stake=stake, column=StakeResolutionColumn.WIN)
    StakeResolutionFactory(stake=stake, column=StakeResolutionColumn.LOSS)
    StakeRewardLineFactory(resolution=win, sink=StakeRewardSink.MONEY, amount=300)
    _add_removal_jeopardy(beat)
    party_sheet = _level_sheet(CharacterSheetFactory(), 4)
    activation = activate_stakes_contract(beat, [party_sheet])
    return beat, progress, stake, activation


class GroupRewardMachineGradingTests(EvenniaTestCase):
    """GROUP-scope machine grading honors the same anti-farming gate, threading
    explicit participants the same way the retired GM constrained pick did
    (#1770 PR3; #3561 folded this coverage onto the machine path)."""

    @classmethod
    def setUpTestData(cls):
        seed_default_risk_calibrations()
        cls.win_tier = CheckOutcomeFactory(name="Group Reward Triumph", success_level=3)

    def test_group_win_with_participants_pays(self):
        beat, progress, _stake, activation = _group_story_ready_beat()
        self.assertTrue(activation.is_ready)
        persona = CharacterSheetFactory().primary_persona

        record_outcome_tier_completion(
            progress=progress, beat=beat, outcome_tier=self.win_tier, participants=[persona]
        )

        purse = get_or_create_purse(persona.character_sheet)
        purse.refresh_from_db()
        self.assertEqual(purse.balance, 300)

    def test_group_win_without_participants_skips_payout(self):
        beat, progress, stake, _activation = _group_story_ready_beat()

        record_outcome_tier_completion(progress=progress, beat=beat, outcome_tier=self.win_tier)

        outcome = StakeOutcome.objects.get(stake=stake)
        self.assertEqual(outcome.column, StakeResolutionColumn.WIN)
        # No participants resolved -> the payout is skipped, never a crash.
        self.assertFalse(ResonanceGrant.objects.exists())


class ItemClueCodexRewardDeliveryTests(EvenniaTestCase):
    """ITEM/CLUE/CODEX WIN-reward delivery (#3566), mirroring WinRewardE2ETests'
    money+resonance coverage for the three newer sinks. ITEM has no roster-entry
    dependency (a held ItemInstance is a sheet fact); CLUE/CODEX both grant
    *knowledge*, a roster-entry fact; an NPC participant without one is
    skipped for those two sinks while MONEY/ITEM still pay.
    """

    @classmethod
    def setUpTestData(cls):
        seed_default_risk_calibrations()
        cls.win_tier = CheckOutcomeFactory(name="Item Clue Codex Triumph", success_level=3)

    def test_item_reward_mints_one_instance_held_by_the_participant(self):
        sheet, beat, progress, _stake, win = _character_story_ready_beat(money=0)
        template = ItemTemplateFactory(value=300)
        StakeRewardLineFactory(
            resolution=win, sink=StakeRewardSink.ITEM, item_template=template, amount=300
        )
        _level_sheet(sheet, 4)
        activate_stakes_contract(beat, [sheet])

        record_outcome_tier_completion(progress=progress, beat=beat, outcome_tier=self.win_tier)

        self.assertEqual(
            ItemInstance.objects.filter(template=template, holder_character_sheet=sheet).count(),
            1,
        )

    def test_clue_with_codex_target_grants_the_codex_entry(self):
        sheet, beat, progress, _stake, win = _character_story_ready_beat(money=0)
        roster_entry = RosterEntryFactory(character_sheet=sheet)
        entry = CodexEntryFactory()
        clue = ClueFactory(target_kind=ClueTargetKind.CODEX, target_codex_entry=entry)
        # amount=300 hits the HIGH reward-band floor (#1770 PR3 pillar 6); CLUE
        # delivery itself never reads amount, only the band cares about it.
        StakeRewardLineFactory(resolution=win, sink=StakeRewardSink.CLUE, clue=clue, amount=300)
        _level_sheet(sheet, 4)
        activate_stakes_contract(beat, [sheet])

        record_outcome_tier_completion(progress=progress, beat=beat, outcome_tier=self.win_tier)

        knowledge = CharacterCodexKnowledge.objects.get(roster_entry=roster_entry, entry=entry)
        self.assertEqual(knowledge.status, CodexKnowledgeStatus.KNOWN)

    def test_codex_reward_grants_the_entry(self):
        sheet, beat, progress, _stake, win = _character_story_ready_beat(money=0)
        roster_entry = RosterEntryFactory(character_sheet=sheet)
        entry = CodexEntryFactory()
        StakeRewardLineFactory(  # amount=300 hits the HIGH reward-band floor
            resolution=win, sink=StakeRewardSink.CODEX, codex_entry=entry, amount=300
        )
        _level_sheet(sheet, 4)
        activate_stakes_contract(beat, [sheet])

        record_outcome_tier_completion(progress=progress, beat=beat, outcome_tier=self.win_tier)

        knowledge = CharacterCodexKnowledge.objects.get(roster_entry=roster_entry, entry=entry)
        self.assertEqual(knowledge.status, CodexKnowledgeStatus.KNOWN)

    def test_npc_participant_without_roster_entry_skips_codex_but_money_pays(self):
        """A sheet with no roster entry (NPC-shaped) is skipped for CLUE/CODEX,
        never for MONEY (#3566's knowledge-vs-currency split)."""
        sheet, beat, progress, _stake, win = _character_story_ready_beat(money=300)
        entry = CodexEntryFactory()
        StakeRewardLineFactory(
            resolution=win, sink=StakeRewardSink.CODEX, codex_entry=entry, amount=1
        )
        _level_sheet(sheet, 4)
        activate_stakes_contract(beat, [sheet])

        record_outcome_tier_completion(progress=progress, beat=beat, outcome_tier=self.win_tier)

        self.assertFalse(CharacterCodexKnowledge.objects.filter(entry=entry).exists())
        purse = get_or_create_purse(sheet)
        purse.refresh_from_db()
        self.assertEqual(purse.balance, 300)

    def test_one_raising_line_does_not_stop_the_others(self):
        sheet, beat, progress, _stake, win = _character_story_ready_beat(money=300)
        RosterEntryFactory(character_sheet=sheet)
        entry = CodexEntryFactory()
        StakeRewardLineFactory(
            resolution=win, sink=StakeRewardSink.CODEX, codex_entry=entry, amount=1
        )
        _level_sheet(sheet, 4)
        activate_stakes_contract(beat, [sheet])

        with mock.patch(
            "world.stories.services.stake_resolution.grant_codex_entry",
            side_effect=RuntimeError("boom"),
        ):
            record_outcome_tier_completion(progress=progress, beat=beat, outcome_tier=self.win_tier)

        purse = get_or_create_purse(sheet)
        purse.refresh_from_db()
        self.assertEqual(purse.balance, 300)  # the money line still paid
        self.assertFalse(CharacterCodexKnowledge.objects.filter(entry=entry).exists())

    def test_repeat_codex_delivery_is_idempotent(self):
        sheet, beat, progress, stake, win = _character_story_ready_beat(money=0)
        roster_entry = RosterEntryFactory(character_sheet=sheet)
        entry = CodexEntryFactory()
        StakeRewardLineFactory(  # amount=300 hits the HIGH reward-band floor
            resolution=win, sink=StakeRewardSink.CODEX, codex_entry=entry, amount=300
        )
        _level_sheet(sheet, 4)
        activate_stakes_contract(beat, [sheet])
        record_outcome_tier_completion(progress=progress, beat=beat, outcome_tier=self.win_tier)

        from world.stories.services.stake_resolution import _deliver_reward_line

        line = win.reward_lines.get()
        _deliver_reward_line(line, sheet.primary_persona, stake)  # repeat delivery

        self.assertEqual(
            CharacterCodexKnowledge.objects.filter(roster_entry=roster_entry, entry=entry).count(),
            1,
        )


class StakeRewardLineSerializerTests(APITestCase):
    """Lock refusal, ownership walk, and sink/resonance shape (#1770 PR3)."""

    @classmethod
    def setUpTestData(cls):
        cls.staff = AccountFactory(is_staff=True)
        cls.owner = AccountFactory(is_staff=False)
        cls.outsider = AccountFactory(is_staff=False)
        story = StoryFactory(owners=[cls.owner])
        chapter = ChapterFactory(story=story)
        episode = EpisodeFactory(chapter=chapter)
        cls.beat = BeatFactory(episode=episode)
        stake = StakeFactory(beat=cls.beat)
        cls.win = StakeResolutionFactory(stake=stake, column=StakeResolutionColumn.WIN)

    def _post_line(self, user, **extra):
        self.client.force_authenticate(user=user)
        payload = {
            "resolution": self.win.pk,
            "sink": StakeRewardSink.MONEY,
            "amount": 100,
            **extra,
        }
        return self.client.post(reverse("stakerewardline-list"), payload, format="json")

    def test_owner_creates_money_line(self):
        resp = self._post_line(self.owner)
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED)
        self.assertEqual(resp.data["sink"], StakeRewardSink.MONEY)

    def test_outsider_rejected(self):
        resp = self._post_line(self.outsider)
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("permission", str(resp.data))

    def test_locked_beat_refuses_writes(self):
        StakeContractActivation.objects.create(
            beat=self.beat,
            party_average_level=4,
            declared_target_level=4,
            declared_risk=RenownRisk.HIGH,
            effective_risk=RenownRisk.HIGH,
            is_ready=True,
        )
        resp = self._post_line(self.staff)
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("locked", str(resp.data))

    def test_resonance_sink_requires_resonance(self):
        resp = self._post_line(self.staff, sink=StakeRewardSink.RESONANCE)
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("resonance", str(resp.data))

    def test_money_sink_forbids_resonance(self):
        resonance = ResonanceFactory()
        resp = self._post_line(self.staff, resonance=resonance.pk)
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("Only allowed", str(resp.data))

    def test_amount_must_be_positive(self):
        resp = self._post_line(self.staff, amount=0)
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("amount", str(resp.data))

    def test_non_win_resolution_rejected(self):
        """WIN-column only (#1770 PR3 review) — a LOSS consolation line is refused."""
        loss = StakeResolutionFactory(stake=self.win.stake, column=StakeResolutionColumn.LOSS)
        resp = self._post_line(self.staff, resolution=loss.pk)
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("WIN-column", str(resp.data))

    def test_model_clean_rejects_non_win_resolution(self):
        from django.core.exceptions import ValidationError

        from world.stories.models import StakeRewardLine

        loss = StakeResolutionFactory(stake=self.win.stake, column=StakeResolutionColumn.WITHDRAWAL)
        line = StakeRewardLine(resolution=loss, sink=StakeRewardSink.MONEY, amount=10)
        with self.assertRaises(ValidationError):
            line.clean()


class ItemAndClueRewardGateTests(APITestCase):
    """ITEM/CLUE sink authoring gates (#3566).

    ITEM is cap-gated (``GMLevelCap.allow_item_rewards``, seeded True for
    EXPERIENCED/SENIOR and False below) and pins ``amount`` to the template's
    value. CLUE is refused for a non-resolvable target kind and gated by the
    same clue-authoring policy ``AuthorClueAction`` uses
    (``clue_target_kind_allowed``: SENIOR+ only, SECRET stays staff-only).
    CODEX carries neither gate.
    """

    @classmethod
    def setUpTestData(cls):
        cls.caps = seed_default_gm_level_caps()
        cls.staff = AccountFactory(is_staff=True)
        cls.gm_account = AccountFactory(is_staff=False)  # GM: allow_item_rewards=False
        GMProfileFactory(account=cls.gm_account, level=GMLevel.GM)
        cls.experienced_account = AccountFactory(is_staff=False)  # allow_item_rewards=True
        GMProfileFactory(account=cls.experienced_account, level=GMLevel.EXPERIENCED)
        cls.senior_account = AccountFactory(is_staff=False)  # SENIOR: clue-authoring eligible
        GMProfileFactory(account=cls.senior_account, level=GMLevel.SENIOR)
        story = StoryFactory(
            owners=[cls.staff, cls.gm_account, cls.experienced_account, cls.senior_account]
        )
        chapter = ChapterFactory(story=story)
        episode = EpisodeFactory(chapter=chapter)
        beat = BeatFactory(episode=episode)
        stake = StakeFactory(beat=beat)
        cls.win = StakeResolutionFactory(stake=stake, column=StakeResolutionColumn.WIN)

    def _post_line(self, user, **extra):
        self.client.force_authenticate(user=user)
        payload = {"resolution": self.win.pk, **extra}
        return self.client.post(reverse("stakerewardline-list"), payload, format="json")

    def test_item_reward_gm_without_flag_rejected(self):
        template = ItemTemplateFactory(value=100)
        resp = self._post_line(
            self.gm_account, sink=StakeRewardSink.ITEM, item_template=template.pk
        )
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("item_template", resp.data)
        self.assertIn("GM level", str(resp.data))

    def test_item_reward_gm_with_flag_pins_amount_from_template_even_if_omitted(self):
        template = ItemTemplateFactory(value=150)
        resp = self._post_line(
            self.experienced_account, sink=StakeRewardSink.ITEM, item_template=template.pk
        )
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED, resp.data)
        self.assertEqual(resp.data["amount"], 150)
        self.assertEqual(resp.data["item_template_name"], template.name)

    def test_item_reward_differing_supplied_amount_rejected(self):
        template = ItemTemplateFactory(value=150)
        resp = self._post_line(
            self.experienced_account,
            sink=StakeRewardSink.ITEM,
            item_template=template.pk,
            amount=999,
        )
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("amount", resp.data)

    def test_item_reward_zero_value_template_rejected(self):
        template = ItemTemplateFactory(value=0)
        resp = self._post_line(
            self.experienced_account, sink=StakeRewardSink.ITEM, item_template=template.pk
        )
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("item_template", resp.data)

    def test_item_reward_staff_without_flag_allowed(self):
        template = ItemTemplateFactory(value=75)
        resp = self._post_line(self.staff, sink=StakeRewardSink.ITEM, item_template=template.pk)
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED, resp.data)

    def test_clue_reward_secret_target_by_senior_non_staff_rejected(self):
        secret = SecretFactory()
        clue = ClueFactory(
            target_kind=ClueTargetKind.SECRET, target_codex_entry=None, target_secret=secret
        )
        resp = self._post_line(
            self.senior_account, sink=StakeRewardSink.CLUE, clue=clue.pk, amount=1
        )
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("clue", resp.data)

    def test_clue_reward_item_target_kind_rejected(self):
        template = ItemTemplateFactory()
        clue = ClueFactory(
            target_kind=ClueTargetKind.ITEM,
            target_codex_entry=None,
            target_item_template=template,
        )
        resp = self._post_line(
            self.senior_account, sink=StakeRewardSink.CLUE, clue=clue.pk, amount=1
        )
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("clue", resp.data)
        self.assertIn("codex entry, rescue, secret or persona link", str(resp.data))

    def test_clue_reward_below_senior_rejected(self):
        clue = ClueFactory()  # default: resolvable CODEX target
        resp = self._post_line(self.gm_account, sink=StakeRewardSink.CLUE, clue=clue.pk, amount=1)
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("clue", resp.data)

    def test_codex_reward_by_any_owner_allowed(self):
        entry = CodexEntryFactory()
        resp = self._post_line(
            self.gm_account, sink=StakeRewardSink.CODEX, codex_entry=entry.pk, amount=1
        )
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED, resp.data)
        self.assertEqual(resp.data["codex_entry_name"], entry.name)


class CompletedBeatEditRefusalTests(APITestCase):
    """#1770 PR3 review finding 1a: contract editing ends when the beat completes.

    The open-activation lock alone leaves a hole: every stake resolves
    synchronously inside the same atomic completion tail that closes the
    activation (there is no pending-decision window), but without the
    completed-beat check reward-line (and resolution) editing could reopen
    right after that tail runs, on a contract that already ran.
    """

    @classmethod
    def setUpTestData(cls):
        cls.staff = AccountFactory(is_staff=True)
        story = StoryFactory(owners=[cls.staff])
        chapter = ChapterFactory(story=story)
        episode = EpisodeFactory(chapter=chapter)
        cls.beat = BeatFactory(episode=episode)
        cls.stake = StakeFactory(beat=cls.beat)
        cls.win = StakeResolutionFactory(stake=cls.stake, column=StakeResolutionColumn.WIN)
        cls.line = StakeRewardLineFactory(resolution=cls.win, amount=100)

    def _complete_beat(self):
        # Mutate the canonical ORM instance, not the per-test TestData copy —
        # the serializer walks the idmapper-cached Beat, which a copy's
        # .save() would leave stale.
        from world.stories.models import Beat

        beat = Beat.objects.get(pk=self.beat.pk)
        beat.outcome = BeatOutcome.FAILURE
        beat.save(update_fields=["outcome"])

    def test_reward_line_create_refused_after_completion(self):
        self._complete_beat()
        self.client.force_authenticate(user=self.staff)
        resp = self.client.post(
            reverse("stakerewardline-list"),
            {"resolution": self.win.pk, "sink": StakeRewardSink.MONEY, "amount": 100},
            format="json",
        )
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("completed", str(resp.data))

    def test_reward_line_update_refused_after_completion(self):
        self._complete_beat()
        self.client.force_authenticate(user=self.staff)
        resp = self.client.patch(
            reverse("stakerewardline-detail", kwargs={"pk": self.line.pk}),
            {"amount": 99999},
            format="json",
        )
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("completed", str(resp.data))

    def test_resolution_write_refused_after_completion(self):
        """Same hole on StakeResolution: no re-authoring branches post-completion."""
        self._complete_beat()
        self.client.force_authenticate(user=self.staff)
        resp = self.client.post(
            reverse("stakeresolution-list"),
            {"stake": self.stake.pk, "column": StakeResolutionColumn.WITHDRAWAL},
            format="json",
        )
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("completed", str(resp.data))


class PayTimeBandRecheckTests(EvenniaTestCase):
    """#1770 PR3 review finding 1b: the payout re-verifies the reward band.

    The activation's frozen is_ready verdict can go stale between activation
    and completion; an out-of-band live total skips the payout.
    """

    @classmethod
    def setUpTestData(cls):
        seed_default_risk_calibrations()
        cls.win_tier = CheckOutcomeFactory(name="Band Recheck Triumph", success_level=3)

    def test_out_of_band_at_pay_time_skips_payout(self):
        sheet, beat, progress, stake, win = _character_story_ready_beat(money=300)
        _level_sheet(sheet, 4)
        activation = activate_stakes_contract(beat, [sheet])
        self.assertTrue(activation.is_ready)

        # Simulate the bypass: the line changes after the contract ran
        # (e.g. via admin or a pre-fix API); HIGH's ceiling is 1500.
        line = win.reward_lines.get()
        line.amount = 5000
        line.save(update_fields=["amount"])

        record_outcome_tier_completion(progress=progress, beat=beat, outcome_tier=self.win_tier)

        outcome = StakeOutcome.objects.get(stake=stake)
        self.assertEqual(outcome.column, StakeResolutionColumn.WIN)
        purse = get_or_create_purse(sheet)
        purse.refresh_from_db()
        self.assertEqual(purse.balance, 0)


class ClaimBeforePayTests(EvenniaTestCase):
    """#1770 PR3 review finding 2: the StakeOutcome claim precedes any firing.

    A losing concurrent create must return the winner's row WITHOUT firing
    pool/writers/rewards again — the purse holds one payout, never two.
    """

    @classmethod
    def setUpTestData(cls):
        seed_default_risk_calibrations()

    def test_double_fire_pays_once(self):
        from world.stories.constants import StakeOutcomeMethod
        from world.stories.services.stake_resolution import _fire_branch_and_record

        sheet, beat, _progress, stake, win = _character_story_ready_beat(money=300)
        _level_sheet(sheet, 4)
        activation = activate_stakes_contract(beat, [sheet])
        persona = sheet.primary_persona

        def fire():
            return _fire_branch_and_record(
                stake=stake,
                resolution=win,
                column=StakeResolutionColumn.WIN,
                method=StakeOutcomeMethod.MACHINE,
                activation=activation,
                progress=None,
                scope=StoryScope.CHARACTER,
                participants=[persona],
            )

        first = fire()
        second = fire()  # simulates the loser whose .exists() pre-check missed

        self.assertEqual(second.pk, first.pk)
        self.assertEqual(StakeOutcome.objects.filter(stake=stake).count(), 1)
        purse = get_or_create_purse(sheet)
        purse.refresh_from_db()
        self.assertEqual(purse.balance, 300)  # paid once, not 600


class WinItemTrophyTests(EvenniaTestCase):
    """An item a won stake grants is a trophy of the deed the same completion settled
    (#4530): linked once the deed exists, never for a lost stake."""

    @classmethod
    def setUpTestData(cls):
        seed_default_risk_calibrations()
        cls.win_tier = CheckOutcomeFactory(name="Trophy Triumph", success_level=3)
        cls.fail_tier = CheckOutcomeFactory(name="Trophy Rout", success_level=-2)

    def _staked_beat_with_item(self):
        sheet, beat, progress, _stake, win = _character_story_ready_beat(money=300)
        template = ItemTemplateFactory(value=5)
        StakeRewardLineFactory(
            resolution=win, sink=StakeRewardSink.ITEM, item_template=template, amount=5
        )
        _level_sheet(sheet, 4)
        activate_stakes_contract(beat, [sheet])
        return sheet, beat, progress, template

    def test_a_won_stake_links_its_item_to_the_deed_it_settled(self):
        from world.societies.models import LegendEntry

        sheet, beat, progress, template = self._staked_beat_with_item()

        record_outcome_tier_completion(progress=progress, beat=beat, outcome_tier=self.win_tier)

        item = ItemInstance.objects.get(template=template, holder_character_sheet=sheet)
        deeds = list(item.legend_deeds.all())
        minted = list(LegendEntry.objects.filter(persona=sheet.primary_persona))
        self.assertTrue(minted, "the won stake settled a deed for the winner")
        self.assertEqual({d.pk for d in deeds}, {d.pk for d in minted})
        item.refresh_from_db()
        self.assertIsNotNone(item.game_object)

    def test_a_lost_stake_grants_and_links_nothing(self):
        _sheet, beat, progress, template = self._staked_beat_with_item()

        record_outcome_tier_completion(progress=progress, beat=beat, outcome_tier=self.fail_tier)

        self.assertFalse(ItemInstance.objects.filter(template=template).exists())
