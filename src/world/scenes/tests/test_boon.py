"""Boon slice 2 (#2540): ask validation, NPC cost band, resolver fulfillment, affection.

The E2E class drives the real consent pipeline (``create_action_request`` →
NPC auto-accept → the registered ``boon`` resolver) with only the check roll mocked,
mirroring ``test_action_services``' pattern.
"""

from unittest.mock import MagicMock, patch

from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings, tag

from actions.constants import ResolutionPhase
from actions.types import PendingActionResolution, StepResult
from evennia_extensions.factories import AccountFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.test_helpers import make_check_double_recordable
from world.currency.services import get_or_create_purse
from world.relationships.models import AffectionShift
from world.scenes.action_constants import BoonKind, BoonSumTier
from world.scenes.action_models import SceneActionRequest
from world.scenes.action_services import create_action_request
from world.scenes.boon_models import Boon
from world.scenes.boon_services import (
    BOON_AFFECTION_COST,
    BOON_NO_POINTER_TEXT,
    BoonAsk,
    _rank_gap_shift,
    boon_sum_values,
    fulfill_boon,
    npc_boon_tier_shift,
)
from world.scenes.factories import PersonaFactory, SceneActionRequestFactory, SceneFactory


def _fund(sheet, amount: int) -> None:
    purse = get_or_create_purse(sheet)
    purse.balance = amount
    purse.save(update_fields=["balance"])


def _balance(sheet) -> int:
    purse = get_or_create_purse(sheet)
    purse.refresh_from_db()
    return purse.balance


def _pilot(persona) -> None:
    """Attach an account so the persona reads as a PC."""
    character = persona.character_sheet.character
    character.db_account = AccountFactory()
    character.save(update_fields=["db_account"])


def _set_rank(sheet, rank: int) -> None:
    """Pin ``social_rank`` (the factory randomizes it) for deterministic gap math."""
    sheet.social_rank = rank
    sheet.save(update_fields=["social_rank"])


def _success_resolution(success: bool = True) -> PendingActionResolution:
    check_result = MagicMock()
    check_result.success_level = 1 if success else -1
    check_result.outcome = None
    check_result.outcome_name = "Success" if success else "Failure"
    make_check_double_recordable(check_result)
    return PendingActionResolution(
        template_id=1,
        character_id=1,
        target_difficulty=45,
        resolution_context_data={"character_id": 1, "challenge_instance_id": None},
        current_phase=ResolutionPhase.COMPLETE,
        main_result=StepResult(step_label="main", check_result=check_result, consequence_id=None),
    )


class FulfillBoonTests(TestCase):
    def setUp(self) -> None:
        self.request = SceneActionRequestFactory()
        self.asker_sheet = self.request.initiator_persona.character_sheet
        self.target_sheet = self.request.target_persona.character_sheet

    def test_money_boon_moves_coppers_target_to_asker(self) -> None:
        _fund(self.target_sheet, 500)
        boon = Boon.objects.create(action_request=self.request, kind=BoonKind.MONEY, amount=200)
        self.assertTrue(fulfill_boon(boon))
        self.assertEqual(_balance(self.target_sheet), 300)
        self.assertEqual(_balance(self.asker_sheet), 200)
        boon.refresh_from_db()
        self.assertIsNotNone(boon.fulfilled_at)

    def test_fulfillment_is_idempotent(self) -> None:
        _fund(self.target_sheet, 500)
        boon = Boon.objects.create(action_request=self.request, kind=BoonKind.MONEY, amount=200)
        self.assertTrue(fulfill_boon(boon))  # this call fulfilled it
        self.assertFalse(fulfill_boon(boon))  # second call is a no-op
        self.assertEqual(_balance(self.asker_sheet), 200)  # not doubled

    def test_deed_boon_fulfills_without_moving_value(self) -> None:
        boon = Boon.objects.create(
            action_request=self.request, kind=BoonKind.DEED, deed_text="Guard the gate"
        )
        self.assertTrue(fulfill_boon(boon))  # newly fulfilled (RP-only)
        self.assertEqual(_balance(self.asker_sheet), 0)  # nothing moved
        boon.refresh_from_db()
        self.assertIsNotNone(boon.fulfilled_at)

    def test_targetless_request_is_rejected(self) -> None:
        request = SceneActionRequestFactory(target_persona=None)
        boon = Boon.objects.create(action_request=request, kind=BoonKind.MONEY, amount=100)
        with self.assertRaises(ValidationError):
            fulfill_boon(boon)
        boon.refresh_from_db()
        self.assertIsNone(boon.fulfilled_at)  # never claimed as fulfilled


class BoonAskValidationTests(TestCase):
    """Dial 1 — ask-time eligibility: ineligible asks never create a request."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.scene = SceneFactory()
        cls.asker = PersonaFactory()
        cls.target = PersonaFactory()

    def _ask(self, **kwargs) -> SceneActionRequest:
        return create_action_request(
            scene=self.scene,
            initiator_persona=self.asker,
            target_persona=self.target,
            action_key="boon",
            boon=BoonAsk(**kwargs),
        )

    def test_penniless_target_presents_no_money_option(self) -> None:
        # #2540 ruling: impossible asks never exist — and no orphan request either.
        with self.assertRaises(ValidationError):
            self._ask(kind=BoonKind.MONEY, sum_tier=BoonSumTier.FAIR)
        self.assertFalse(SceneActionRequest.objects.exists())  # no orphan row
        self.assertEqual(boon_sum_values(self.target.character_sheet), {})  # UI hides it

    def test_money_ask_names_a_tier_never_a_raw_amount(self) -> None:
        _fund(self.target.character_sheet, 500)
        with self.assertRaises(ValidationError):
            self._ask(kind=BoonKind.MONEY, sum_tier="")  # no tier → no ask

    def test_sum_tier_freezes_concrete_coppers_at_ask_time(self) -> None:
        _fund(self.target.character_sheet, 500)
        request = self._ask(kind=BoonKind.MONEY, sum_tier=BoonSumTier.FAIR)
        self.assertEqual(request.boon.sum_tier, BoonSumTier.FAIR)
        self.assertEqual(request.boon.amount, 100)  # 20% of 500, shown pre-consent
        # The display seam the ask UI uses: tier → coppers, relative to THIS target.
        self.assertEqual(
            boon_sum_values(self.target.character_sheet),
            {BoonSumTier.MINOR: 25, BoonSumTier.FAIR: 100, BoonSumTier.GREAT: 250},
        )

    def test_held_item_ask_requires_the_target_to_hold_it(self) -> None:
        with self.assertRaises(ValidationError):
            self._ask(kind=BoonKind.HELD_ITEM, item_instance_id=999999)

    def test_held_item_ask_rejected_without_asker_pointer(self) -> None:
        """2026-08-27 exact-pointer ruling: a valid, target-held item id still fails
        without prior asker knowledge — the API cannot be curled around the UI."""
        from world.items.factories import ItemInstanceFactory

        item = ItemInstanceFactory(holder_character_sheet=self.target.character_sheet)
        with self.assertRaises(ValidationError):
            self._ask(kind=BoonKind.HELD_ITEM, item_instance_id=item.pk)

    def test_held_item_ask_accepted_with_asker_pointer(self) -> None:
        from world.clues.constants import ClueTargetKind
        from world.clues.factories import CharacterClueFactory, ClueFactory
        from world.items.factories import ItemInstanceFactory
        from world.roster.factories import RosterEntryFactory

        item = ItemInstanceFactory(holder_character_sheet=self.target.character_sheet)
        roster_entry = RosterEntryFactory(character_sheet=self.asker.character_sheet)
        clue = ClueFactory(
            target_kind=ClueTargetKind.ITEM,
            target_codex_entry=None,
            target_item_template=item.template,
            target_item_instance=item,
        )
        CharacterClueFactory(roster_entry=roster_entry, clue=clue)
        request = self._ask(kind=BoonKind.HELD_ITEM, item_instance_id=item.pk)
        self.assertEqual(request.boon.item_instance_id, item.pk)

    def test_vault_ask_requires_target_withdraw_authority(self) -> None:
        # No vaulted item / no authority — ineligible.
        with self.assertRaises(ValidationError):
            self._ask(kind=BoonKind.VAULT_ITEM, item_instance_id=999999)

    def test_vault_ask_rejected_without_asker_pointer(self) -> None:
        """2026-08-27 exact-pointer ruling: authority alone is not enough — the asker
        also needs a pointer to the specific vaulted item."""
        from world.items.factories import ItemInstanceFactory
        from world.items.services.org_vault import deposit_item_to_vault
        from world.societies.factories import OrganizationFactory, OrganizationMembershipFactory

        org = OrganizationFactory()
        OrganizationMembershipFactory(persona=self.target, organization=org, rank=1)
        item = ItemInstanceFactory(holder_character_sheet=self.target.character_sheet)
        deposit_item_to_vault(organization=org, persona=self.target, item_instance=item)
        with self.assertRaises(ValidationError):
            self._ask(kind=BoonKind.VAULT_ITEM, item_instance_id=item.pk)

    def test_vault_ask_accepted_with_asker_pointer(self) -> None:
        from world.clues.constants import ClueTargetKind
        from world.clues.factories import CharacterClueFactory, ClueFactory
        from world.items.factories import ItemInstanceFactory
        from world.items.services.org_vault import deposit_item_to_vault
        from world.roster.factories import RosterEntryFactory
        from world.societies.factories import OrganizationFactory, OrganizationMembershipFactory

        org = OrganizationFactory()
        OrganizationMembershipFactory(persona=self.target, organization=org, rank=1)
        item = ItemInstanceFactory(holder_character_sheet=self.target.character_sheet)
        deposit_item_to_vault(organization=org, persona=self.target, item_instance=item)
        roster_entry = RosterEntryFactory(character_sheet=self.asker.character_sheet)
        clue = ClueFactory(
            target_kind=ClueTargetKind.ITEM,
            target_codex_entry=None,
            target_item_template=item.template,
            target_item_instance=item,
        )
        CharacterClueFactory(roster_entry=roster_entry, clue=clue)
        request = self._ask(kind=BoonKind.VAULT_ITEM, item_instance_id=item.pk)
        self.assertEqual(request.boon.item_instance_id, item.pk)

    def test_held_item_ask_error_text_is_identical_across_all_non_pointer_cases(self) -> None:
        """2026-08-27 fix round 1 (oracle-leak fix): a pointer-less asker must not be
        able to distinguish "no such item" from "not held by them" from "held by
        someone else" by probing ids — all three fail with the SAME neutral text,
        checked BEFORE the target-holds check ever runs."""
        from world.items.factories import ItemInstanceFactory

        third_party = PersonaFactory()
        held_by_target = ItemInstanceFactory(holder_character_sheet=self.target.character_sheet)
        held_by_third_party = ItemInstanceFactory(
            holder_character_sheet=third_party.character_sheet
        )

        messages = []
        for item_id in (999999, held_by_target.pk, held_by_third_party.pk):
            with self.assertRaises(ValidationError) as ctx:
                self._ask(kind=BoonKind.HELD_ITEM, item_instance_id=item_id)
            messages.append(str(ctx.exception.messages[0]))

        self.assertEqual(messages, [BOON_NO_POINTER_TEXT] * 3)

    def test_vault_ask_error_text_is_identical_across_all_non_pointer_cases(self) -> None:
        """Same oracle-leak fix, vault side: a nonexistent id, a real (unvaulted) item
        held by the target, and a real item held by a third party must all fail with
        the same neutral text before vault-authority is ever consulted."""
        from world.items.factories import ItemInstanceFactory

        third_party = PersonaFactory()
        held_by_target = ItemInstanceFactory(holder_character_sheet=self.target.character_sheet)
        held_by_third_party = ItemInstanceFactory(
            holder_character_sheet=third_party.character_sheet
        )

        messages = []
        for item_id in (999999, held_by_target.pk, held_by_third_party.pk):
            with self.assertRaises(ValidationError) as ctx:
                self._ask(kind=BoonKind.VAULT_ITEM, item_instance_id=item_id)
            messages.append(str(ctx.exception.messages[0]))

        self.assertEqual(messages, [BOON_NO_POINTER_TEXT] * 3)

    def test_deed_ask_requires_text(self) -> None:
        with self.assertRaises(ValidationError):
            self._ask(kind=BoonKind.DEED, deed_text="  ")

    def test_targetless_boon_ask_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            create_action_request(
                scene=self.scene,
                initiator_persona=self.asker,
                target_persona=None,
                action_key="boon",
                boon=BoonAsk(kind=BoonKind.DEED, deed_text="x"),
            )

    def test_payload_less_boon_request_is_rejected(self) -> None:
        """#2540 fold-in: a boon request with no boon payload has nothing to ask
        for — every entry path (API, telnet) converges on create_action_request,
        so the guard belongs there, not duplicated per caller."""
        with self.assertRaises(ValidationError):
            create_action_request(
                scene=self.scene,
                initiator_persona=self.asker,
                target_persona=self.target,
                action_key="boon",
            )
        self.assertFalse(SceneActionRequest.objects.exists())  # no orphan row

    def test_boon_payload_on_a_non_boon_action_key_is_rejected(self) -> None:
        """Final-review fix (#2540): a boon payload must not ride a non-boon action
        key (e.g. "flirt") — it would attach to that action's own consent category,
        phantom-shift NPC difficulty via npc_boon_tier_shift, and strand an
        unfulfillable Boon row (only the registered ``boon`` resolver ever calls
        fulfill_boon)."""
        with self.assertRaises(ValidationError):
            create_action_request(
                scene=self.scene,
                initiator_persona=self.asker,
                target_persona=self.target,
                action_key="flirt",
                boon=BoonAsk(kind=BoonKind.DEED, deed_text="Guard the gate"),
            )
        self.assertFalse(SceneActionRequest.objects.exists())  # no orphan row
        self.assertFalse(Boon.objects.exists())

    def test_all_boon_action_keys_still_accept_a_boon_payload(self) -> None:
        """The new mirror guard only rejects a MISMATCHED action key — every real
        boon-ask flavor (BOON_ACTION_KEYS: boon/boon_con/boon_charm/boon_menace)
        still accepts a well-formed payload."""
        from world.scenes.boon_services import BOON_ACTION_KEYS

        for action_key in BOON_ACTION_KEYS:
            with self.subTest(action_key=action_key):
                request = create_action_request(
                    scene=self.scene,
                    initiator_persona=self.asker,
                    target_persona=self.target,
                    action_key=action_key,
                    boon=BoonAsk(kind=BoonKind.DEED, deed_text="Guard the gate"),
                )
                self.assertIsNotNone(request.boon)

    def test_payload_less_request_is_rejected_for_every_ask_flavor(self) -> None:
        """#2540 slice 3: the payload guard is keyed on BOON_ACTION_KEYS membership,
        not a literal "boon" comparison — it must fire for every ask flavor."""
        for key in ("boon_con", "boon_charm", "boon_menace"):
            with self.assertRaises(ValidationError):
                create_action_request(
                    scene=self.scene,
                    initiator_persona=self.asker,
                    target_persona=self.target,
                    action_key=key,
                )
        self.assertFalse(SceneActionRequest.objects.exists())  # no orphan row


class NpcBoonBandTests(TestCase):
    """Dial 2 — the mandatory NPC-side relative-cost band; piloted targets unshifted."""

    def _request_with_money_boon(self, *, sum_tier: str) -> SceneActionRequest:
        request = SceneActionRequestFactory(action_key="boon")
        # Pin equal social_rank on both sides (the factory randomizes it) — these tests
        # assert the cost band in isolation; the standing-gap shift has its own tests
        # below (RankGapShiftTests). Equal rank => gap 0 => no rank-gap contribution.
        _set_rank(request.initiator_persona.character_sheet, 10)
        _set_rank(request.target_persona.character_sheet, 10)
        _fund(request.target_persona.character_sheet, 1000)
        Boon.objects.create(action_request=request, kind=BoonKind.MONEY, sum_tier=sum_tier)
        return request

    def test_minor_sum_adds_no_tiers(self) -> None:
        request = self._request_with_money_boon(sum_tier=BoonSumTier.MINOR)
        self.assertEqual(npc_boon_tier_shift(request), 0)

    def test_fair_sum_adds_a_tier(self) -> None:
        request = self._request_with_money_boon(sum_tier=BoonSumTier.FAIR)
        self.assertEqual(npc_boon_tier_shift(request), 1)

    def test_great_sum_adds_the_top_band(self) -> None:
        request = self._request_with_money_boon(sum_tier=BoonSumTier.GREAT)
        self.assertEqual(npc_boon_tier_shift(request), 2)

    def test_piloted_target_is_never_band_shifted(self) -> None:
        request = self._request_with_money_boon(sum_tier=BoonSumTier.GREAT)
        _pilot(request.target_persona)  # their difficulty choice rules
        self.assertEqual(npc_boon_tier_shift(request), 0)

    def test_non_boon_request_is_unshifted(self) -> None:
        request = SceneActionRequestFactory(action_key="persuade")
        self.assertEqual(npc_boon_tier_shift(request), 0)


class RankGapShiftTests(TestCase):
    """#2540 slice 3 — the standing-gap audacity shift, additive with dial 2's cost band.

    ``social_rank`` is INVERTED (1=highest, default 10): gap = asker - target, positive
    meaning the target outranks the asker.
    """

    def _request_with_ranks(self, *, asker_rank: int, target_rank: int) -> SceneActionRequest:
        request = SceneActionRequestFactory(action_key="boon")
        _set_rank(request.initiator_persona.character_sheet, asker_rank)
        _set_rank(request.target_persona.character_sheet, target_rank)
        _fund(request.target_persona.character_sheet, 1000)
        Boon.objects.create(action_request=request, kind=BoonKind.MONEY, sum_tier=BoonSumTier.MINOR)
        return request

    def test_gap_below_the_first_band_adds_nothing(self) -> None:
        # asker rank 14, target rank 10 -> gap 4 (below the 5 threshold)
        asker_sheet = CharacterSheetFactory(social_rank=14)
        target_sheet = CharacterSheetFactory(social_rank=10)
        self.assertEqual(_rank_gap_shift(asker_sheet, target_sheet), 0)

    def test_gap_at_the_first_band_edge_adds_one_tier(self) -> None:
        # gap exactly 5 -> crosses the first band
        asker_sheet = CharacterSheetFactory(social_rank=15)
        target_sheet = CharacterSheetFactory(social_rank=10)
        self.assertEqual(_rank_gap_shift(asker_sheet, target_sheet), 1)

    def test_gap_just_below_the_second_band_stays_at_one_tier(self) -> None:
        # gap 9 -> still only the first band
        asker_sheet = CharacterSheetFactory(social_rank=19)
        target_sheet = CharacterSheetFactory(social_rank=10)
        self.assertEqual(_rank_gap_shift(asker_sheet, target_sheet), 1)

    def test_gap_at_the_second_band_edge_adds_two_tiers(self) -> None:
        # gap exactly 10 -> crosses the second band
        asker_sheet = CharacterSheetFactory(social_rank=20)
        target_sheet = CharacterSheetFactory(social_rank=10)
        self.assertEqual(_rank_gap_shift(asker_sheet, target_sheet), 2)

    def test_punching_down_is_never_harder(self) -> None:
        # asker rank 1 (highest), target rank 20 (lowest) -> gap -19, clamped to 0
        asker_sheet = CharacterSheetFactory(social_rank=1)
        target_sheet = CharacterSheetFactory(social_rank=20)
        self.assertEqual(_rank_gap_shift(asker_sheet, target_sheet), 0)

    def test_default_rank_sheets_are_unshifted(self) -> None:
        # both sheets at the model's default rank (10; the factory itself randomizes
        # it, so pin explicitly rather than relying on CharacterSheetFactory()'s draw)
        asker_sheet = CharacterSheetFactory(social_rank=10)
        target_sheet = CharacterSheetFactory(social_rank=10)
        self.assertEqual(_rank_gap_shift(asker_sheet, target_sheet), 0)

    def test_npc_target_below_first_band_is_unshifted(self) -> None:
        request = self._request_with_ranks(asker_rank=14, target_rank=10)
        self.assertEqual(npc_boon_tier_shift(request), 0)

    def test_npc_target_gap_shifts_the_npc_band(self) -> None:
        request = self._request_with_ranks(asker_rank=20, target_rank=10)
        self.assertEqual(npc_boon_tier_shift(request), 2)

    def test_piloted_target_ignores_the_rank_gap(self) -> None:
        request = self._request_with_ranks(asker_rank=20, target_rank=10)
        _pilot(request.target_persona)  # their difficulty choice rules, gap or no gap
        self.assertEqual(npc_boon_tier_shift(request), 0)

    def test_rank_gap_stacks_additively_with_the_cost_band(self) -> None:
        request = SceneActionRequestFactory(action_key="boon")
        _set_rank(request.initiator_persona.character_sheet, 20)  # gap 10 -> +2
        _set_rank(request.target_persona.character_sheet, 10)
        _fund(request.target_persona.character_sheet, 1000)
        Boon.objects.create(
            action_request=request,
            kind=BoonKind.MONEY,
            sum_tier=BoonSumTier.GREAT,  # cost band +2
        )
        self.assertEqual(npc_boon_tier_shift(request), 4)  # 2 (cost band) + 2 (rank gap)


@override_settings(SEED_SAMPLE_CONTENT=True)  # RelationshipType catalogue gates on #3957
class BoonResolverE2ETests(TestCase):
    """The full consent path: dispatch → NPC auto-accept → resolver fulfills + charges."""

    @classmethod
    def setUpTestData(cls) -> None:
        from world.seeds.checks import seed_check_resolution_tables
        from world.seeds.relationship_scale import seed_relationship_scale_content
        from world.seeds.social_actions import seed_social_action_content
        from world.seeds.social_checks import seed_social_check_content
        from world.seeds.social_relationships import seed_social_relationship_content

        seed_check_resolution_tables()
        seed_social_check_content()
        seed_social_relationship_content()
        seed_social_action_content()  # seeds the "Boon" ActionTemplate
        seed_relationship_scale_content()  # tie-type catalogue, tier ladder, growth config
        cls.scene = SceneFactory()

    def setUp(self) -> None:
        self.asker = PersonaFactory()
        self.npc_target = PersonaFactory()  # no db_account → NPC, auto-accepts
        _fund(self.npc_target.character_sheet, 1000)
        self.accrue_patcher = patch("world.scenes.action_services.accrue")
        self.accrue_patcher.start()
        self.addCleanup(self.accrue_patcher.stop)

    def _grant_item_pointer(self, item) -> None:
        """2026-08-27 exact-pointer ruling: a named-item ask needs asker knowledge."""
        from world.clues.constants import ClueTargetKind
        from world.clues.factories import CharacterClueFactory, ClueFactory
        from world.roster.factories import RosterEntryFactory

        roster_entry = RosterEntryFactory(character_sheet=self.asker.character_sheet)
        clue = ClueFactory(
            target_kind=ClueTargetKind.ITEM,
            target_codex_entry=None,
            target_item_template=item.template,
            target_item_instance=item,
        )
        CharacterClueFactory(roster_entry=roster_entry, clue=clue)

    def _dispatch(self, *, success: bool, sum_tier: str = BoonSumTier.FAIR) -> SceneActionRequest:
        with patch(
            "world.scenes.action_services.start_action_resolution",
            return_value=_success_resolution(success=success),
        ):
            return create_action_request(
                scene=self.scene,
                initiator_persona=self.asker,
                target_persona=self.npc_target,
                action_key="boon",
                boon=BoonAsk(kind=BoonKind.MONEY, sum_tier=sum_tier),
            )

    def test_granted_boon_fulfills_and_charges_affection(self) -> None:
        request = self._dispatch(success=True)  # fair sum of 1000 = 200 coppers
        self.assertEqual(_balance(self.asker.character_sheet), 200)
        self.assertEqual(_balance(self.npc_target.character_sheet), 800)
        request.boon.refresh_from_db()
        self.assertIsNotNone(request.boon.fulfilled_at)
        shift = AffectionShift.objects.get(boon=request.boon)
        self.assertEqual(shift.amount, -BOON_AFFECTION_COST)
        self.assertEqual(
            shift.relationship.source_id, self.npc_target.character_sheet_id
        )  # the granter's regard for the asker is what drops
        # move_gauges: a negative shift lands on Conflict, never a negative Affection.
        self.assertEqual(shift.relationship.conflict, BOON_AFFECTION_COST)
        self.assertEqual(shift.relationship.affection, 0)

    def test_deleting_granted_boon_cascades_the_affection_shift(self) -> None:
        """#2540 fold-in: AffectionShift.boon was SET_NULL, but
        affection_shift_has_provenance requires effect-or-boon non-null — deleting
        a granted Boon's SceneActionRequest used to IntegrityError. CASCADE means
        the shift's provenance dies with the boon, matching the constraint."""
        request = self._dispatch(success=True)
        shift = AffectionShift.objects.get(boon=request.boon)
        request.delete()  # cascades: SceneActionRequest -> Boon -> AffectionShift
        self.assertFalse(AffectionShift.objects.filter(pk=shift.pk).exists())

    def test_failed_roll_moves_nothing(self) -> None:
        request = self._dispatch(success=False)
        self.assertEqual(_balance(self.asker.character_sheet), 0)
        request.boon.refresh_from_db()
        self.assertIsNone(request.boon.fulfilled_at)
        self.assertFalse(AffectionShift.objects.exists())

    def test_serial_boons_in_one_scene_stack_the_affection_cost(self) -> None:
        self._dispatch(success=True, sum_tier=BoonSumTier.MINOR)  # 5% of 1000 = 50
        self._dispatch(success=True, sum_tier=BoonSumTier.MINOR)  # 5% of 950 = 47
        self.assertEqual(_balance(self.asker.character_sheet), 97)  # tiers re-derive per ask
        self.assertEqual(AffectionShift.objects.count(), 2)  # per-Boon dedup — both landed

    def test_granted_vault_boon_withdraws_to_the_asker(self) -> None:
        from world.items.factories import ItemInstanceFactory
        from world.items.org_vault_models import VaultHolding
        from world.items.services.org_vault import deposit_item_to_vault
        from world.societies.factories import OrganizationFactory, OrganizationMembershipFactory

        org = OrganizationFactory()
        OrganizationMembershipFactory(persona=self.npc_target, organization=org, rank=1)
        item = ItemInstanceFactory(holder_character_sheet=self.npc_target.character_sheet)
        deposit_item_to_vault(organization=org, persona=self.npc_target, item_instance=item)
        self._grant_item_pointer(item)

        with patch(
            "world.scenes.action_services.start_action_resolution",
            return_value=_success_resolution(success=True),
        ):
            request = create_action_request(
                scene=self.scene,
                initiator_persona=self.asker,
                target_persona=self.npc_target,
                action_key="boon",
                boon=BoonAsk(kind=BoonKind.VAULT_ITEM, item_instance_id=item.pk),
            )
        item.refresh_from_db()
        self.assertEqual(item.holder_character_sheet, self.asker.character_sheet)
        self.assertFalse(VaultHolding.objects.exists())  # left the vault, audited
        request.boon.refresh_from_db()
        self.assertIsNotNone(request.boon.fulfilled_at)

    def test_granted_held_item_boon_hands_the_item_over(self) -> None:
        from world.items.constants import OwnershipEventType
        from world.items.factories import ItemInstanceFactory
        from world.items.models import OwnershipEvent

        item = ItemInstanceFactory(holder_character_sheet=self.npc_target.character_sheet)
        self._grant_item_pointer(item)
        with patch(
            "world.scenes.action_services.start_action_resolution",
            return_value=_success_resolution(success=True),
        ):
            request = create_action_request(
                scene=self.scene,
                initiator_persona=self.asker,
                target_persona=self.npc_target,
                action_key="boon",
                boon=BoonAsk(kind=BoonKind.HELD_ITEM, item_instance_id=item.pk),
            )
        item.refresh_from_db()
        self.assertEqual(item.holder_character_sheet, self.asker.character_sheet)
        event = OwnershipEvent.objects.get(event_type=OwnershipEventType.TRANSFERRED)
        self.assertEqual(event.notes, "boon")
        self.assertEqual(event.from_persona_display, self.npc_target)  # the presented faces
        self.assertEqual(event.to_persona_display, self.asker)
        request.boon.refresh_from_db()
        self.assertIsNotNone(request.boon.fulfilled_at)

    @tag("regression")
    def test_a_granted_item_moves_from_one_pack_to_the_other(self) -> None:
        """Regression for #5757. Both inventories kept the list they had before the grant."""
        from world.items.factories import ItemTemplateFactory
        from world.magic.tests.price_cost_helpers import carry
        from world.scenes.boon_services import fulfill_boon

        giver, asker = self.npc_target.character_sheet, self.asker.character_sheet
        item = carry(giver.character, ItemTemplateFactory())
        item.holder_character_sheet = giver
        item.save(update_fields=["holder_character_sheet"])
        self.assertEqual(giver.character.carried_items.all(), [item])
        self.assertEqual(asker.character.carried_items.all(), [])
        request = SceneActionRequestFactory(
            scene=self.scene,
            initiator_persona=self.asker,
            target_persona=self.npc_target,
            action_key="boon",
        )
        boon = Boon.objects.create(
            action_request=request, kind=BoonKind.HELD_ITEM, item_instance=item
        )
        fulfill_boon(boon)
        self.assertEqual(giver.character.carried_items.all(), [])
        self.assertEqual(asker.character.carried_items.all(), [item])

    def test_held_item_gone_by_accept_leaves_boon_unfulfilled(self) -> None:
        from world.items.factories import ItemInstanceFactory
        from world.scenes.boon_services import fulfill_boon

        item = ItemInstanceFactory(holder_character_sheet=self.npc_target.character_sheet)
        request = SceneActionRequestFactory(
            scene=self.scene,
            initiator_persona=self.asker,
            target_persona=self.npc_target,
            action_key="boon",
        )
        boon = Boon.objects.create(
            action_request=request, kind=BoonKind.HELD_ITEM, item_instance=item
        )
        item.holder_character_sheet = None  # it left their hands between ask and accept
        item.save(update_fields=["holder_character_sheet"])
        with self.assertRaises(ValidationError):
            fulfill_boon(boon)
        boon.refresh_from_db()
        self.assertIsNone(boon.fulfilled_at)

    def test_a_held_item_whose_object_cannot_move_keeps_its_row(self) -> None:
        """#4474: when the object will not move to the asker, only the object goes; the
        item row (custody is the row) survives and changes hands, with a new object in the
        asker's inventory (#5757)."""
        from evennia.objects.models import ObjectDB

        from world.items.factories import ItemTemplateFactory
        from world.items.models import ItemInstance
        from world.magic.tests.price_cost_helpers import carry
        from world.scenes.boon_services import fulfill_boon

        item = carry(self.npc_target.character_sheet.character, ItemTemplateFactory())
        item.holder_character_sheet = self.npc_target.character_sheet
        item.save(update_fields=["holder_character_sheet"])
        game_object_pk = item.game_object_id
        request = SceneActionRequestFactory(
            scene=self.scene,
            initiator_persona=self.asker,
            target_persona=self.npc_target,
            action_key="boon",
        )
        boon = Boon.objects.create(
            action_request=request, kind=BoonKind.HELD_ITEM, item_instance=item
        )
        with patch.object(type(item.game_object), "move_to", return_value=False):
            fulfill_boon(boon)
        kept = ItemInstance.objects.get(pk=item.pk)
        self.assertEqual(kept.holder_character_sheet, self.asker.character_sheet)
        self.assertEqual(kept.game_object.location, self.asker.character_sheet.character)
        self.assertFalse(ObjectDB.objects.filter(pk=game_object_pk).exists())

    def test_a_fenced_item_cannot_be_granted_as_a_boon(self) -> None:
        """#4099: an item fenced (soft-deleted) between ask and accept is held by nobody,
        so the held-item boon cannot hand it over."""
        from world.items.constants import OwnershipEventType
        from world.items.factories import ItemInstanceFactory
        from world.items.models import OwnershipEvent
        from world.items.services.usage import destroy_consumed_item_instance
        from world.scenes.boon_services import fulfill_boon

        item = ItemInstanceFactory(holder_character_sheet=self.npc_target.character_sheet)
        OwnershipEvent.objects.create(
            item_instance=item,
            event_type=OwnershipEventType.GIVEN,
            to_character_sheet=self.npc_target.character_sheet,
        )
        request = SceneActionRequestFactory(
            scene=self.scene,
            initiator_persona=self.asker,
            target_persona=self.npc_target,
            action_key="boon",
        )
        boon = Boon.objects.create(
            action_request=request, kind=BoonKind.HELD_ITEM, item_instance=item
        )
        destroy_consumed_item_instance(
            item, note="Sold to a fence.", event_type=OwnershipEventType.TRANSFERRED
        )
        with self.assertRaises(ValidationError):
            fulfill_boon(boon)
        item.refresh_from_db()
        self.assertIsNone(item.holder_character_sheet_id)


@override_settings(SEED_SAMPLE_CONTENT=True)  # seed_social_check_content gates on #2698
class BoonSeedTests(TestCase):
    """The Boon template + consent category seed and wire together."""

    def test_boon_template_seeded_with_boon_consent_category(self) -> None:
        from actions.models import ActionTemplate
        from world.seeds.checks import seed_check_resolution_tables
        from world.seeds.consent import seed_social_consent_categories
        from world.seeds.social_actions import seed_social_action_content
        from world.seeds.social_checks import seed_social_check_content
        from world.seeds.social_relationships import seed_social_relationship_content

        seed_check_resolution_tables()
        seed_social_check_content()
        seed_social_relationship_content()
        seed_social_action_content()
        seed_social_consent_categories()

        template = ActionTemplate.objects.get(name="Boon")
        self.assertEqual(template.consent_category.key, "boon")
        self.assertEqual(template.consent_category.parent.key, "antagonism")

    def test_ask_flavor_templates_share_the_boon_consent_category(self) -> None:
        """#2540 slice 3: one opt-in (the shared "boon" antagonism-parented category)
        covers every ask flavor, not just the base template."""
        from actions.models import ActionTemplate
        from world.seeds.checks import seed_check_resolution_tables
        from world.seeds.consent import seed_social_consent_categories
        from world.seeds.social_actions import seed_social_action_content
        from world.seeds.social_checks import seed_social_check_content
        from world.seeds.social_relationships import seed_social_relationship_content

        seed_check_resolution_tables()
        seed_social_check_content()
        seed_social_relationship_content()
        seed_social_action_content()
        seed_social_consent_categories()

        for name in ("Con a Boon", "Charm a Boon", "Menace a Boon"):
            template = ActionTemplate.objects.get(name=name)
            self.assertEqual(template.consent_category.key, "boon", name)
            self.assertEqual(template.consent_category.parent.key, "antagonism", name)


@override_settings(SEED_SAMPLE_CONTENT=True)
class BoonAskFlavorResolverE2ETests(TestCase):
    """#2540 slice 3: the resolver registered under BOON_ACTION_KEYS also fires for
    an ask-flavor sibling key, not just the base "boon" key."""

    @classmethod
    def setUpTestData(cls) -> None:
        from world.seeds.checks import seed_check_resolution_tables
        from world.seeds.relationship_scale import seed_relationship_scale_content
        from world.seeds.social_actions import seed_social_action_content
        from world.seeds.social_checks import seed_social_check_content
        from world.seeds.social_relationships import seed_social_relationship_content

        seed_check_resolution_tables()
        seed_social_check_content()
        seed_social_relationship_content()
        seed_social_action_content()
        seed_relationship_scale_content()
        cls.scene = SceneFactory()

    def setUp(self) -> None:
        self.asker = PersonaFactory()
        self.npc_target = PersonaFactory()  # no db_account → NPC, auto-accepts
        _fund(self.npc_target.character_sheet, 1000)
        self.accrue_patcher = patch("world.scenes.action_services.accrue")
        self.accrue_patcher.start()
        self.addCleanup(self.accrue_patcher.stop)

    def test_con_a_boon_success_fulfills_and_charges_affection(self) -> None:
        with patch(
            "world.scenes.action_services.start_action_resolution",
            return_value=_success_resolution(success=True),
        ):
            request = create_action_request(
                scene=self.scene,
                initiator_persona=self.asker,
                target_persona=self.npc_target,
                action_key="boon_con",
                boon=BoonAsk(kind=BoonKind.MONEY, sum_tier=BoonSumTier.FAIR),
            )
        self.assertEqual(_balance(self.asker.character_sheet), 200)  # fair sum of 1000
        self.assertEqual(_balance(self.npc_target.character_sheet), 800)
        request.boon.refresh_from_db()
        self.assertIsNotNone(request.boon.fulfilled_at)
        shift = AffectionShift.objects.get(boon=request.boon)
        self.assertEqual(shift.amount, -BOON_AFFECTION_COST)
        self.assertEqual(shift.relationship.conflict, BOON_AFFECTION_COST)
