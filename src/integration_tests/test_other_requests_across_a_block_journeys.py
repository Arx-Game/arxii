"""Journeys for a block closing the other requests one player makes and another answers (#5846).

Ysmay asks; Corvin, or whoever a row names, has blocked her. Every row of the table is one
request: how it is made, whether it was written, and whether the one asked is shown it.

Expected values come from issue #5846: a request across a block is not written and not sent,
the sender reads "<name> is not receptive." where the request answers her at all, and one that
was waiting when the block was set is no longer shown to the player who set it.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any

from django.db import connection
from django.test import tag
from django.test.utils import CaptureQueriesContext
from evennia.utils.idmapper.models import flush_cache

from actions.constants import ActionTargetType, TargetKind as ActionTargetKind
from actions.factories import ActionTemplateFactory
from commands import pending_actions
from evennia_extensions.factories import ObjectDBFactory, RoomProfileFactory
from integration_tests.test_sineating_journeys import ENTREAT, OPTIONS, SineatingJourneyCase
from world.action_points.models import ActionPointConfig
from world.ceremonies.constants import CeremonyTypeKey
from world.ceremonies.factories import CeremonyTypeFactory
from world.ceremonies.models import (
    Ceremony,
    SeanceManifestationOffer,
    WeddingConsentOffer,
    WorshipConversionOffer,
)
from world.ceremonies.services import CeremonyError, open_ceremony
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import force_every_check_outcome
from world.combat.test_helpers import make_fight
from world.conditions.constants import DurationType
from world.conditions.factories import ConditionCategoryFactory, ConditionTemplateFactory
from world.conditions.models import ConditionInstance, ConditionStage
from world.conditions.types import AdvancementResistFailureKind
from world.consent.constants import ConsentMode
from world.consent.factories import SocialConsentCategoryFactory
from world.consent.models import SocialConsentCategory
from world.forms.factories import (
    CharacterFormFactory,
    CharacterFormValueFactory,
    FormTraitFactory,
    FormTraitOptionFactory,
)
from world.items.factories import ItemInstanceFactory, ItemTemplateFactory
from world.items.makeover_models import MakeoverConsentRequest
from world.items.models import ItemTemplateAppearanceEffect
from world.magic.constants import TargetKind
from world.magic.factories import (
    BinaryEffectTypeFactory,
    CharacterAnimaFactory,
    ResonanceFactory,
    TechniqueAppliedConditionFactory,
    TechniqueFactory,
)
from world.magic.models import PoseEndorsement, Thread
from world.magic.models.soul_tether import PendingStageAdvanceOffer, SineatingPendingOffer
from world.magic.models.techniques import ConditionTargetKind
from world.magic.services.corruption import accrue_corruption
from world.magic.types.corruption import CorruptionSource
from world.roster.factories import KinspersonFactory
from world.scenes.block_services import create_block
from world.scenes.constants import PersonaType
from world.scenes.factories import PersonaFactory, SceneParticipationFactory
from world.scenes.models import Block, BlockContactFlag, Interaction, PrecaptureConsentRequest
from world.scenes.mute_services import set_mute
from world.scenes.services import set_active_persona
from world.scenes.tests.cast_test_helpers import grant_technique
from world.skills.factories import SkillFactory
from world.skills.models import TrainingAllocation
from world.societies.factories import OrganizationFactory, OrganizationMembershipFactory
from world.societies.houses.models import OrgPact, PactKind
from world.societies.houses.pact_services import propose_betrothal
from world.societies.models import Organization, OrganizationMembershipOffer, OrgAppeal
from world.vitals.constants import CharacterLifeState
from world.vitals.models import CharacterVitals
from world.worship.factories import WorshipDeclarationFactory, WorshippedBeingFactory

HALL_OFFERS = "/api/societies/offers/"
PACT_LINE = "pact propose The Lantern Guild to The Moth Club kind=Alliance"


def face(character: Any) -> Any:
    return character.sheet_data.primary_persona


@dataclass(frozen=True)
class Row:
    """One kind of request. ``ask`` returns what Ysmay was told; ``shown`` whether the one
    asked is shown it; ``refusal`` is the name in her refusal, or None where she is told
    nothing about the request either way, so ``ask`` then returns every line she read."""

    ask: Callable[[], str]
    written: Callable[[], bool]
    shown: Callable[[], bool] | None
    asked: Any
    refusal: str | None = "Corvin"
    flags: bool = True


@tag("regression")
class TheOtherRequestsAcrossABlock(SineatingJourneyCase):
    """Regression for #5846."""

    def setUp(self) -> None:
        super().setUp()
        pending_actions._LAST_ACTED.clear()
        self.connect_telnet(self.gideon)

    def web_of(self, character: Any) -> Any:
        return self.api(self.account_of(character))

    # -- one builder per row ------------------------------------------------------------

    def makeover(self) -> Row:
        SocialConsentCategory.objects.filter(key="makeover").delete()
        SocialConsentCategoryFactory(
            key="makeover", default_mode=ConsentMode.ASK, asks_before_acting=True
        )
        trait = FormTraitFactory(is_cosmetic=True, composite_option=None, display_name="hair")
        old = FormTraitOptionFactory(trait=trait, requires_teaching=False)
        new = FormTraitOptionFactory(trait=trait, requires_teaching=False)
        template = ItemTemplateFactory(
            name="Dye Kit",
            on_use_pool=None,
            is_consumable=True,
            max_charges=8,
            requires_attunement=False,
            on_use_target_kind=ActionTargetKind.CHARACTER,
        )
        ItemTemplateAppearanceEffect.objects.create(
            item_template=template, trait=trait, target_option=new
        )
        ItemInstanceFactory(
            template=template,
            charges=8,
            quality_tier=None,
            holder_character_sheet=self.ysmay.sheet_data,
            contained_in=None,
            game_object=ObjectDBFactory(
                db_key="Dye Kit",
                db_typeclass_path="typeclasses.objects.Object",
                location=self.ysmay,
            ),
        )
        form = CharacterFormFactory(character=self.corvin.sheet_data)
        CharacterFormValueFactory(form=form, trait=trait, option=old)
        return Row(
            ask=lambda: self.telnet(self.ysmay, "use Dye Kit on Corvin"),
            written=MakeoverConsentRequest.objects.exists,
            shown=lambda: bool(
                self.web_of(self.corvin).get("/api/items/makeover-requests/").json()
            ),
            asked=self.corvin,
        )

    def mentoring(self) -> Row:
        ActionPointConfig.objects.get_or_create(defaults={"weekly_regen": 80})
        skill = SkillFactory()

        def ask() -> str:
            response = self.web_of(self.ysmay).post(
                "/api/skills/training-allocations/",
                {"skill_id": skill.pk, "ap_amount": 20, "mentor_persona_id": face(self.corvin).pk},
                format="json",
            )
            return str(response.json())

        return Row(
            ask=ask,
            written=TrainingAllocation.objects.exists,
            shown=lambda: bool(
                self.web_of(self.corvin)
                .get("/api/skills/training-allocations/mentoring/")
                .json()["requests"]
            ),
            asked=self.corvin,
        )

    def sineating_plea(self) -> Row:
        return Row(
            ask=self.entreat,
            written=SineatingPendingOffer.objects.exists,
            shown=lambda: "Pending pleas" in self.telnet(self.corvin, "sineater pleas"),
            asked=self.corvin,
        )

    def stage_advance_offer(self) -> Row:
        self.hollow_of_five()
        # Her next stage is resisted, which is when her Sineater is offered the chance.
        resist = CheckTypeFactory()
        for stage in ConditionStage.objects.filter(condition__corruption_resonance=self.ruin):
            stage.resist_check_type = resist
            stage.advancement_resist_failure_kind = AdvancementResistFailureKind.HOLD_OVERFLOW
            stage.save(update_fields=["resist_check_type", "advancement_resist_failure_kind"])

        def ask() -> str:
            with (
                force_every_check_outcome(self.outcomes["Success"]),
                self.captureOnCommitCallbacks(execute=True),
            ):
                accrue_corruption(
                    character_sheet=self.ysmay.sheet_data,
                    resonance=self.ruin,
                    amount=400,
                    source=CorruptionSource.TECHNIQUE_USE,
                )
            return self.said(self.ysmay)

        return Row(
            ask=ask,
            written=PendingStageAdvanceOffer.objects.exists,
            shown=lambda: bool(
                self.web_of(self.corvin)
                .get("/api/magic/soul-tether/stage-advance/pending/")
                .json()["results"]
            ),
            asked=self.corvin,
            refusal=None,
            flags=False,
        )

    def hollow_of_five(self) -> None:
        thread = Thread.objects.get(
            owner=self.ysmay.sheet_data,
            target_kind=TargetKind.RELATIONSHIP_CAPSTONE,
            retired_at__isnull=True,
        )
        thread.hollow_current = 5
        thread.save(update_fields=["hollow_current"])

    def _officiate(self) -> None:
        RoomProfileFactory(objectdb=self.lantern)
        WorshipDeclarationFactory(
            character_sheet=self.ysmay.sheet_data,
            public_being=WorshippedBeingFactory(name="The Shepherd"),
        )

    def _ceremony(self, key: str, line: str, model: Any, who: Any, verb: str) -> Row:
        self._officiate()
        CeremonyTypeFactory(key=key, name=verb.title())
        return Row(
            ask=lambda: self.telnet(self.ysmay, line),
            written=lambda: Ceremony.objects.exists() or model.objects.exists(),
            shown=lambda: "offers:" in self.telnet(who, f"accept {verb}"),
            asked=who,
            refusal=who.key,
        )

    def conversion_consent(self) -> Row:
        return self._ceremony(
            CeremonyTypeKey.CONVERSION,
            "ceremony/conversion Corvin",
            WorshipConversionOffer,
            self.corvin,
            "conversion",
        )

    def seance_consent(self) -> Row:
        CharacterVitals.objects.update_or_create(
            character_sheet=self.gideon.sheet_data,
            defaults={"life_state": CharacterLifeState.DEAD},
        )
        self._officiate()
        CeremonyTypeFactory(key=CeremonyTypeKey.SEANCE, name="Seance")

        def ask() -> str:
            # No typed or clicked opening names a seance yet, so its one service is called.
            try:
                open_ceremony(
                    type_key=CeremonyTypeKey.SEANCE,
                    officiant_persona=face(self.ysmay),
                    honoree_sheets=[self.gideon.sheet_data],
                    location_profile=self.lantern.room_profile,
                )
            except CeremonyError as exc:
                return exc.user_message
            return ""

        return Row(
            ask=ask,
            written=lambda: Ceremony.objects.exists() or SeanceManifestationOffer.objects.exists(),
            shown=lambda: "offers:" in self.telnet(self.gideon, "accept seance"),
            asked=self.gideon,
            refusal="Gideon",
        )

    def wedding_consent(self) -> Row:
        senior, junior = OrganizationFactory(), OrganizationFactory()
        OrganizationMembershipFactory(organization=senior, persona=face(self.ysmay), rank=1)
        propose_betrothal(
            proposer=face(self.ysmay),
            kinsperson_a=KinspersonFactory(sheet=self.corvin.sheet_data),
            kinsperson_b=KinspersonFactory(sheet=self.hobb.sheet_data),
            senior_house=senior,
            junior_house=junior,
        )
        return self._ceremony(
            CeremonyTypeKey.WEDDING,
            "ceremony/wedding Corvin,Hobb",
            WeddingConsentOffer,
            self.corvin,
            "wedding",
        )

    def scene_capture_consent(self) -> Row:
        porch = self.make_room("The Porch")
        RoomProfileFactory(objectdb=porch)
        self.corvin.location = porch
        self.telnet(self.corvin, "pose waits on the porch.")
        self.corvin.location = self.lantern
        self.ysmay.location = porch
        return Row(
            ask=lambda: self.telnet(self.ysmay, "scene start The Porch"),
            written=PrecaptureConsentRequest.objects.exists,
            # The row stores no asker, so one already waiting is still listed.
            shown=None,
            asked=self.corvin,
            refusal=None,
        )

    def proposed_resonance(self) -> Row:
        for who in (self.ysmay, self.corvin):
            SceneParticipationFactory(scene=self.scene, account=self.account_of(who))
        self.telnet(self.corvin, "pose waits by the fire.")
        pose = Interaction.objects.get(persona=face(self.corvin))

        def ask() -> str:
            response = self.web_of(self.ysmay).post(
                "/api/magic/pose-endorsements/",
                {"interaction": pose.pk, "resonance": self.primal.pk},
                format="json",
            )
            return str(response.json())

        def shown() -> bool:
            rows = self.web_of(self.corvin).get(f"/api/interactions/?scene={self.scene.pk}").json()
            return any(row["pending_picks"] for row in rows["results"])

        return Row(ask=ask, written=PoseEndorsement.objects.exists, shown=shown, asked=self.corvin)

    def held_nudge(self, *, aimed: bool = False) -> Row:
        """A cast that sways Corvin's heart. It names nobody, so a block leaves the cast itself
        alone; ``aimed`` names him, which a block allows only in a fight both are in."""
        category = ConditionCategoryFactory(name="Sways the heart", alters_behavior=True)
        charmed = ConditionTemplateFactory(
            name="Charmed", category=category, default_duration_type=DurationType.UNTIL_CURED
        )
        technique = TechniqueFactory(
            name="Honeyed Words",
            anima_cost=1,
            effect_type=BinaryEffectTypeFactory(),
            damage_profile=False,
            action_template=ActionTemplateFactory(check_type=CheckTypeFactory()),
            target_type=ActionTargetType.SINGLE if aimed else ActionTargetType.AREA,
        )
        TechniqueAppliedConditionFactory(
            technique=technique,
            condition=charmed,
            target_kind=ConditionTargetKind.ALLY,
            minimum_success_level=0,
        )
        grant_technique(face(self.ysmay), technique)
        CharacterAnimaFactory(character=self.ysmay.sheet_data, current=20, maximum=30)

        def ask() -> str:
            pending_actions._LAST_ACTED.clear()
            with (
                force_every_check_outcome(self.outcomes["Success"]),
                self.captureOnCommitCallbacks(execute=True),
            ):
                result = self.web(
                    self.ysmay,
                    "cast_technique",
                    technique_id=technique.pk,
                    **({"target_persona_id": face(self.corvin).pk} if aimed else {}),
                )
            self.assertTrue(result.detail.success, result.detail.message)
            return f"{result.detail.message}\n{self.said(self.ysmay)}"

        return Row(
            ask=ask,
            written=ConditionInstance.objects.filter(
                target=self.corvin, condition=charmed, resolved_at__isnull=True
            ).exists,
            shown=lambda: "- Charmed" in self.telnet(self.corvin, "nudge"),
            asked=self.corvin,
            refusal=None,
        )

    def pact_proposal(self) -> Row:
        lantern = OrganizationFactory(name="The Lantern Guild")
        moth = OrganizationFactory(name="The Moth Club")
        OrganizationMembershipFactory(organization=lantern, persona=face(self.ysmay), rank=1)
        OrganizationMembershipFactory(organization=moth, persona=face(self.corvin), rank=1)
        PactKind.objects.create(name="Alliance", allied_share_pct=0)
        return Row(
            ask=lambda: self.telnet(self.ysmay, PACT_LINE),
            written=OrgPact.objects.exists,
            shown=lambda: "awaiting ratification" in self.telnet(self.corvin, "pact"),
            asked=self.corvin,
            refusal="The Moth Club",
        )

    def organization_invitation(self) -> Row:
        lantern = OrganizationFactory(name="The Lantern Guild")
        OrganizationMembershipFactory(organization=lantern, persona=face(self.ysmay), rank=1)

        def shown() -> bool:
            on_the_web = self.web_of(self.corvin).get(HALL_OFFERS).json()["results"]
            typed = "invitation to join" in self.telnet(self.corvin, "accept")
            self.assertEqual(bool(on_the_web), typed)
            return typed

        return Row(
            ask=lambda: self.telnet(self.ysmay, "org invite Corvin in The Lantern Guild"),
            written=OrganizationMembershipOffer.objects.exists,
            shown=shown,
            asked=self.corvin,
        )

    # -- what must hold, for each row ---------------------------------------------------

    def block(self, row: Row) -> None:
        create_block(
            blocker_account=self.account_of(row.asked),
            blocker_persona=face(row.asked),
            blocked_persona=face(self.ysmay),
            reason="journey",
            account_level=True,
        )

    def is_not_asked(self, row: Row) -> None:
        self.watch(self.ysmay)
        self.block(row)
        told = row.ask()
        self.assertFalse(row.written())
        if row.refusal is not None:
            self.assertIn(f"{row.refusal} is not receptive.", told)
        else:
            self.assertNotRegex(told, r"(?i)receptive|block|mute")
        # Staff are told that she reached somebody who blocked her, unless she asked nothing.
        self.assertEqual(BlockContactFlag.objects.exists(), row.flags)

    def waiting_one_leaves_the_list(self, row: Row) -> None:
        told = row.ask()
        self.assertTrue(row.written(), told)
        self.assertTrue(row.shown(), told)
        self.block(row)
        self.assertFalse(row.shown())
        self.assertTrue(row.written())

    def test_a_hidden_invitation_does_not_stop_another_members(self) -> None:
        """Regression for #5846: Hobb was refused because of an invitation Corvin cannot see."""
        row = self.organization_invitation()
        guild = Organization.objects.get(name="The Lantern Guild")
        OrganizationMembershipFactory(organization=guild, persona=face(self.hobb), rank=1)
        invite = "org invite Corvin in The Lantern Guild"
        row.ask()
        self.assertIn("pending", self.telnet(self.hobb, invite))
        self.block(row)
        self.assertIn("You invite Corvin", self.telnet(self.hobb, invite))
        self.assertTrue(row.shown())
        waiting = OrganizationMembershipOffer.objects.get(status="pending")
        self.assertEqual(waiting.from_persona, face(self.hobb))

    def test_a_pick_is_not_changed_across_a_block(self) -> None:
        """Regression for #5846: a changed pick waited for a poser who had blocked the witness."""
        row = self.proposed_resonance()
        row.ask()
        pick = PoseEndorsement.objects.get()
        other = ResonanceFactory(name="Gravitas")
        self.block(row)
        answer = self.web_of(self.ysmay).post(
            f"/api/magic/pose-endorsements/{pick.pk}/change/",
            {"resonance": other.pk},
            format="json",
        )
        self.assertEqual(answer.status_code, 400, answer.content)
        self.assertIn("Corvin is not receptive.", str(answer.json()))
        typed = self.telnet(self.ysmay, "endorse pose Corvin pose=1 resonance=Gravitas")
        self.assertIn("Corvin is not receptive.", typed)
        pick.refresh_from_db()
        self.assertEqual(pick.resonance_id, self.primal.pk)
        self.assertTrue(BlockContactFlag.objects.exists())

    def test_a_page_of_poses_reads_the_blocks_once(self) -> None:
        """Regression for #5846: the feed read the blocks again for each pose with a pick."""
        self.proposed_resonance()
        for number in (2, 3):
            self.telnet(self.corvin, f"pose waits, {number}.")
        poses = list(Interaction.objects.filter(persona=face(self.corvin)))
        corvin = self.web_of(self.corvin)

        def blocks_read() -> int:
            flush_cache()
            with CaptureQueriesContext(connection) as ran:
                rows = corvin.get(f"/api/interactions/?scene={self.scene.pk}").json()["results"]
            self.assertTrue(any(row["pending_picks"] for row in rows))
            return sum(Block._meta.db_table in each["sql"] for each in ran.captured_queries)

        counts = []
        for pose in poses:
            self.web_of(self.ysmay).post(
                "/api/magic/pose-endorsements/",
                {"interaction": pose.pk, "resonance": self.primal.pk},
                format="json",
            )
            counts.append(blocks_read())
        self.assertEqual(len(set(counts)), 1, counts)

    def test_the_composer_offers_no_plea_to_a_closed_sineater(self) -> None:
        """Regression for #5846: the composer offered a plea that the pose then refused."""
        row = self.sineating_plea()

        def offered() -> list[str]:
            sheet = self.ysmay.sheet_data.pk
            answer = self.web_of(self.ysmay).get(f"{OPTIONS}?character_sheet={sheet}")
            return [each["role"] for each in answer.json()["results"]]

        self.assertEqual(offered(), ["entreat"])
        self.block(row)
        self.assertEqual(offered(), [])
        self.assertFalse(BlockContactFlag.objects.exists())

    def test_a_refused_plea_posts_no_pose(self) -> None:
        """Regression for #5846: the room read the pose, and then she was refused."""
        row = self.sineating_plea()
        self.block(row)
        on_the_web = self.web_pose(
            self.web_of(self.ysmay),
            self.ysmay,
            ENTREAT,
            sineating_role="entreat",
            sineating_partner_id=self.corvin.pk,
            sineating_units=2,
        )
        for told in (row.ask(), str(on_the_web.json())):
            self.assertIn("Corvin is not receptive.", told)
        self.assertFalse(Interaction.objects.filter(content=ENTREAT).exists())

    def test_a_bare_answer_never_picks_a_nudge_that_is_not_listed(self) -> None:
        """Regression for #5846: ``nudge accept`` let the charm of a blocked player take hold."""
        row = self.held_nudge()
        row.ask()
        self.block(row)
        told = self.telnet(self.corvin, "nudge accept")
        self.assertNotIn("Charmed", told)
        charmed = ConditionInstance.objects.get(target=self.corvin, condition__name="Charmed")
        self.assertTrue(charmed.awaiting_consent)

    def test_a_nudge_from_before_the_block_can_still_be_accepted_by_name(self) -> None:
        row = self.held_nudge()
        row.ask()
        self.block(row)
        self.telnet(self.corvin, "nudge accept Charmed")
        charmed = ConditionInstance.objects.get(target=self.corvin, condition__name="Charmed")
        self.assertFalse(charmed.awaiting_consent)

    def under_a_mask(self, *, blocked: str) -> None:
        """Corvin puts a mask on. Ysmay blocks one of his faces: the ``mask`` or the ``known``
        one that her requests name. She does not know that the two are one person."""
        mask = PersonaFactory(
            character_sheet=self.corvin.sheet_data,
            persona_type=PersonaType.ESTABLISHED,
            name="The Moth",
        )
        set_active_persona(self.corvin.sheet_data, mask)
        create_block(
            blocker_account=self.account_of(self.ysmay),
            blocker_persona=face(self.ysmay),
            blocked_persona=mask if blocked == "mask" else face(self.corvin),
            reason="journey",
        )

    def is_asked_by_the_face_she_names(self, row: Row) -> None:
        self.under_a_mask(blocked="mask")
        told = row.ask()
        self.assertNotIn("not receptive", told)
        self.assertTrue(row.written(), told)

    def is_not_asked_by_the_face_she_blocked(self, row: Row) -> None:
        self.under_a_mask(blocked="known")
        told = row.ask()
        self.assertFalse(row.written(), told)

    def one_sineater_is_closed(self, closed: Any, other: Any) -> None:
        row = self.stage_advance_offer()
        self.tether(self.ysmay, self.hobb)
        self.block(replace(row, asked=closed))
        row.ask()
        self.assertEqual(PendingStageAdvanceOffer.objects.get().sineater_sheet_id, other.pk)

    def test_the_alert_names_a_command_that_answers_it(self) -> None:
        """Regression for the Soul Tether alert, which named a command the game does not have."""
        self.stage_advance_offer().ask()
        self.assertIn("sineater brace Ysmay sins=", self.said(self.corvin))
        self.assertIn("You decline", self.telnet(self.corvin, "sineater brace Ysmay sins=0"))

    def test_the_second_sineater_is_asked_when_the_first_is_closed(self) -> None:
        """Regression for #5846. A block on one Sineater kept the chance from the other."""
        self.one_sineater_is_closed(self.corvin, self.hobb)

    def test_the_first_sineater_is_asked_when_the_second_is_closed(self) -> None:
        """Regression for #5846."""
        self.one_sineater_is_closed(self.hobb, self.corvin)

    def test_a_nudge_in_a_fight_both_are_in_waits_for_his_answer(self) -> None:
        """Regression for #5846. A fight both are in goes on across a block, so what the cast
        did there is not taken away, and he is shown it."""
        make_fight(
            pcs=[self.ysmay.sheet_data, self.corvin.sheet_data],
            opponents=0,
            scene=self.scene,
            room=self.lantern,
        )
        row = self.held_nudge(aimed=True)
        self.block(row)
        row.ask()
        self.assertTrue(row.written())
        self.assertTrue(row.shown())
        self.assertFalse(BlockContactFlag.objects.exists())

    def test_a_pact_from_before_the_block_can_still_be_ratified_by_number(self) -> None:
        row = self.pact_proposal()
        row.ask()
        self.block(row)
        pact = OrgPact.objects.get()
        told = self.telnet(self.corvin, f"pact ratify {pact.pk}")
        pact.refresh_from_db()
        self.assertIsNotNone(pact.ratified_at, told)

    def appeal_to_two_leaders(self, close: Callable[[], object]) -> None:
        """Corvin and Hobb both lead the guild. ``close`` sets Corvin's block or mute."""
        guild = OrganizationFactory(name="The Lantern Guild")
        for leader in (self.corvin, self.hobb):
            OrganizationMembershipFactory(organization=guild, persona=face(leader), rank=1)
        appeals = "/api/societies/appeals/"

        def listed(who: Any) -> tuple[bool, bool]:
            rows = self.web_of(who).get(appeals).json()["results"]
            typed = self.telnet(who, "appeal list The Lantern Guild")
            return any(row["title"] == "Aid needed" for row in rows), "Aid needed" in typed

        close()
        self.watch(self.hobb)
        told = self.telnet(
            self.ysmay, "appeal The Lantern Guild title=Aid needed body=Bandits on the road."
        )
        # It is made to the organization, so it stands and she is told what anybody is told.
        self.assertIn("You lodge an appeal with The Lantern Guild: Aid needed", told)
        # Lodging it tells no leader, so nobody has to be left out of a notice.
        self.assertNotIn("Aid needed", self.said(self.hobb))
        appeal = OrgAppeal.objects.get(organization=guild)
        self.assertEqual(listed(self.corvin), (False, False))
        self.assertEqual(listed(self.hobb), (True, True))
        self.assertEqual(listed(self.ysmay), (True, True))
        told = self.telnet(
            self.hobb, f"appeal resolve {appeal.pk} verdict=grant answer=Guards are on the way."
        )
        self.assertIn("You grant the appeal 'Aid needed'.", told)
        appeal.refresh_from_db()
        self.assertEqual(appeal.resolution_text, "Guards are on the way.")
        # Answered, it asks him nothing any more, so he reads it like every other member.
        self.assertEqual(listed(self.corvin), (True, True))

    def test_an_appeal_across_a_block_waits_for_the_other_leaders(self) -> None:
        """Regression for #5846. The leader who set the block was shown the appeal."""
        self.appeal_to_two_leaders(
            lambda: create_block(
                blocker_account=self.account_of(self.corvin),
                blocker_persona=face(self.corvin),
                blocked_persona=face(self.ysmay),
                reason="journey",
                account_level=True,
            )
        )

    def test_an_appeal_across_a_mute_waits_for_the_other_leaders(self) -> None:
        """Regression for #5846. The leader who set the mute was shown the appeal."""
        self.appeal_to_two_leaders(
            lambda: set_mute(
                owner=self.account_of(self.corvin).player_data,
                muted_persona=face(self.ysmay),
            )
        )

    def test_an_application_across_a_block_waits_for_the_other_leaders(self) -> None:
        """Regression for #5846. The leader who set the block was shown the application."""
        guild = OrganizationFactory(name="The Lantern Guild")
        for leader in (self.corvin, self.hobb):
            OrganizationMembershipFactory(organization=guild, persona=face(leader), rank=1)
        create_block(
            blocker_account=self.account_of(self.corvin),
            blocker_persona=face(self.corvin),
            blocked_persona=face(self.ysmay),
            reason="journey",
            account_level=True,
        )
        self.telnet(self.ysmay, "org apply The Lantern Guild")
        listed = {
            who.key: len(self.web_of(who).get(HALL_OFFERS).json()["results"])
            for who in (self.corvin, self.hobb, self.ysmay)
        }
        self.assertEqual(listed, {"Corvin": 0, "Hobb": 1, "Ysmay": 1})

    def test_a_refused_mentor_change_leaves_the_training_as_it_was(self) -> None:
        """Regression for #5846."""
        row = self.mentoring()
        url = "/api/skills/training-allocations/"
        skill = SkillFactory()
        made = self.web_of(self.ysmay).post(
            url, {"skill_id": skill.pk, "ap_amount": 20}, format="json"
        )
        self.assertEqual(made.status_code, 201, made.content)
        self.block(row)
        response = self.web_of(self.ysmay).patch(
            f"{url}{made.json()['id']}/",
            {"ap_amount": 30, "mentor_persona_id": face(self.corvin).pk},
            format="json",
        )
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(TrainingAllocation.objects.get().ap_amount, 20)

    def test_a_block_on_one_of_a_players_characters_keeps_their_lines_out(self) -> None:
        """Regression for #5846. Accepting would attach every line of the player's."""
        row = self.scene_capture_consent()
        porch = self.ysmay.location
        other = self.make_player("Ferryman", room=porch)
        player = self.account_of(self.corvin).player_data
        tenure = other.sheet_data.roster_entry.current_tenure
        tenure.player_data = player
        tenure.save(update_fields=["player_data"])
        other.db_account = self.account_of(self.corvin)
        other.save()
        create_block(
            blocker_account=self.account_of(self.corvin),
            blocker_persona=face(other),
            blocked_persona=face(self.ysmay),
            reason="journey",
        )
        # Corvin wrote on the porch before and after the Ferryman did.
        for writer in (other, self.corvin, other, self.corvin):
            writer.location = porch
            self.connect_telnet(writer)
            self.telnet(writer, "pose lingers.")
        for writer in (other, self.corvin):
            writer.location = self.lantern
        row.ask()
        self.assertFalse(row.written())


ROWS = (
    "makeover",
    "mentoring",
    "sineating_plea",
    "stage_advance_offer",
    "conversion_consent",
    "seance_consent",
    "wedding_consent",
    "scene_capture_consent",
    "proposed_resonance",
    "held_nudge",
    "pact_proposal",
    "organization_invitation",
)
# A capture request stores no asker, so there is nothing to judge a waiting one against.
ROWS_WITH_A_FILTERED_LIST = tuple(name for name in ROWS if name != "scene_capture_consent")


# These name a face its character may not be wearing now.
ROWS_THAT_NAME_A_FACE = (
    "mentoring",
    "conversion_consent",
    "scene_capture_consent",
    "proposed_resonance",
    "pact_proposal",
)


def _case(name: str, check: str) -> Callable[[TheOtherRequestsAcrossABlock], None]:
    def test(self: TheOtherRequestsAcrossABlock) -> None:
        getattr(self, check)(getattr(self, name)())

    test.__doc__ = f"Regression for #5846. {name}: {check}."
    return test


for _name in ROWS:
    _test = _case(_name, "is_not_asked")
    setattr(TheOtherRequestsAcrossABlock, f"test_{_name}_is_not_asked", _test)
for _name in ROWS_WITH_A_FILTERED_LIST:
    _test = _case(_name, "waiting_one_leaves_the_list")
    setattr(TheOtherRequestsAcrossABlock, f"test_waiting_{_name}_leaves_the_list", _test)
for _name in ROWS_THAT_NAME_A_FACE:
    for _check in ("is_asked_by_the_face_she_names", "is_not_asked_by_the_face_she_blocked"):
        setattr(TheOtherRequestsAcrossABlock, f"test_{_name}_{_check}", _case(_name, _check))
