"""Journeys: winning an NPC over, working them, sharing them and losing them (#5697).

Ysmay cultivates Marta, who keeps the Lantern. Hobb is her ally and Maud a stranger. The
tavern is built once and each test changes one piece of it.

The expected values come from:

    ADR-0091 and ``world.assets.effects``: cultivation is an offer behind a rapport and a
        trait; "recruitment is in-place by default ... The NPC keeps working the venue";
        a failed roll leaves nothing, and the same NPC is not cultivated twice.
    ``extract_asset``: "retires every active placement carrying the asset's persona", leaves
        "sheet, persona, asset rows" alone, and is "gated to the asset's own promoter".
    ``run_asset_intel_task`` and ``CluePool``: "draws a clue from the pool (excluding clues
        the promoter already holds)", "resolved on the spot when AUTOMATIC"; "When all clues
        are held, the offer becomes ineligible (hidden from the interaction menu)".
    ``collect_asset_income``: "zeros the pool", lands the net in the collector's purse, and
        "Catastrophe loses the entire pool". The offer shows only while money waits.
    ADR-0133: co-owners hold independent rows; "Compromising one owner's row does NOT affect
        co-owners. Only NPC death fans out to all co-owners." The ally must be in the room.
        Coercion is blocked only by coercion.
    ``coerce_into_asset`` and ``charm_into_asset``: leverage or the charmer's own charm is
        the gate, one asset of each kind per NPC, and "Charm is NOT consumed".
"""

from __future__ import annotations

from django.test import override_settings
from evennia.objects.models import ObjectDB
from evennia.utils.ansi import strip_ansi
from evennia.utils.idmapper.models import flush_cache

from evennia_extensions.factories import CharacterFactory, RoomProfileFactory
from evennia_extensions.models import RoomProfile
from integration_tests.harness import JourneyCase
from world.assets.constants import AssetAcquisitionSource, AssetRoleContext, AssetStatus
from world.assets.content import ensure_asset_promotion_content
from world.assets.factories import CluePoolEntryFactory, CluePoolFactory, NPCAssetFactory
from world.assets.models import AssetTaskIntelDetails, CluePool, NPCAsset
from world.assets.services import (
    transition_asset_status,
    transition_assets_for_dead_character,
)
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import force_check_outcome
from world.clues.constants import ClueResolution
from world.clues.factories import ClueFactory
from world.clues.models import CharacterClue, Clue
from world.codex.constants import CodexKnowledgeStatus
from world.codex.factories import CodexEntryFactory
from world.codex.models import CharacterCodexKnowledge
from world.conditions.constants import Allegiance
from world.conditions.factories import ConditionTemplateFactory
from world.conditions.services import apply_condition, has_condition
from world.currency.services import get_or_create_purse
from world.npc_services.constants import OfferKind
from world.npc_services.factories import FunctionaryFactory, NPCServiceOfferFactory
from world.npc_services.functionaries import remove_functionary
from world.npc_services.models import Functionary, NPCRole, NPCServiceOffer, NPCStanding
from world.scenes.factories import PersonaFactory
from world.scenes.models import Persona
from world.secrets.factories import LeverageFactory, SecretFactory
from world.traits.factories import CheckOutcomeFactory
from world.traits.models import CharacterTraitValue, Trait

ASSETS = "/api/assets/"
NOT_READY = "They're not ready to commit to you yet."
GONE = "They're no longer here."
#: What each cultivation offer makes of the NPC.
ROLES = {
    OfferKind.INFORMANT: AssetRoleContext.INFORMANT,
    OfferKind.CONTACT: AssetRoleContext.CONTACT,
    OfferKind.PERSONAL_FAVOR: AssetRoleContext.PERSONAL_FAVOR,
    OfferKind.GUARD: AssetRoleContext.GUARD,
    OfferKind.FAN: AssetRoleContext.FAN,
    OfferKind.MINOR_ALLY: AssetRoleContext.MINOR_ALLY,
}


class LanternCase(JourneyCase):
    """Ysmay, Hobb and Maud at the Lantern, where Marta can be cultivated."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        with override_settings(SEED_SAMPLE_CONTENT=True):
            role = ensure_asset_promotion_content()
        room = cls.make_room("The Lantern")
        profile = RoomProfileFactory(objectdb=room)
        ysmay = cls.make_player("Ysmay", room=room)
        cls.hobb_pk = cls.make_player("Hobb", room=room).pk
        cls.maud_pk = cls.make_player("Maud", room=room).pk
        for name in ("Stealth", "Leadership", "Persuasion", "Scholarship"):
            CharacterTraitValue.objects.create(
                character=ysmay.sheet_data, trait=Trait.objects.get(name=name), value=3
            )
        FunctionaryFactory(role=role, room=profile, name_override="Marta")
        cls.room_pk = room.pk
        cls.ysmay_pk = ysmay.pk
        cls.role_pk = role.pk
        flush_cache()

    def room(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.room_pk)

    def ysmay(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.ysmay_pk)

    def hobb(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.hobb_pk)

    def maud(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.maud_pk)

    @staticmethod
    def face(character: ObjectDB) -> Persona:
        return character.sheet_data.primary_persona

    def role(self) -> NPCRole:
        return NPCRole.objects.get(pk=self.role_pk)

    def offer(self, kind: str) -> NPCServiceOffer:
        return NPCServiceOffer.objects.get(role=self.role(), kind=kind)

    def placement(self) -> Functionary:
        return Functionary.objects.get(role=self.role(), room__objectdb=self.room())

    def warm_to_her(self, rapport: int = 20) -> None:
        """The people of this role start a conversation at ``rapport``."""
        role = self.role()
        role.default_rapport_starting_value = rapport
        role.save(update_fields=["default_rapport_starting_value"])

    def talk(self) -> str:
        """She starts a conversation with Marta; returns what it lists."""
        return strip_ansi(self.telnet(self.ysmay(), "hire Marta"))

    def take(self, offer: NPCServiceOffer, *, success_level: int = 1) -> str:
        """She takes ``offer`` in the open conversation, on a roll of ``success_level``."""
        outcome = CheckOutcomeFactory(name=f"Rolled {success_level}", success_level=success_level)
        with force_check_outcome(outcome):
            return self.telnet(self.ysmay(), f"hire offer {offer.pk}")

    def won_over(self, name: str = "Wren", **fields: object) -> NPCAsset:
        """An agent Ysmay already has."""
        return NPCAssetFactory(
            promoter_persona=self.face(self.ysmay()),
            asset_persona=PersonaFactory(name=name),
            **fields,
        )


class CultivatingMarta(LanternCase):
    def test_rapport_and_a_trait_open_the_offer(self) -> None:
        self.warm_to_her(19)
        told = self.talk()
        self.assertNotIn("Cultivate as Informant", told)
        self.assertNotIn("Cultivate as Guard", told)
        self.telnet(self.ysmay(), "hire end")
        self.warm_to_her(20)
        told = self.talk()
        self.assertIn("Cultivate as Informant", told)
        self.assertIn("Cultivate as Guard", told)
        self.telnet(self.ysmay(), "hire end")
        stealth = CharacterTraitValue.objects.get(
            character=self.ysmay().sheet_data, trait__name="Stealth"
        )
        stealth.value = 2
        stealth.save(update_fields=["value"])
        self.ysmay().traits.clear_cache()
        told = self.talk()
        self.assertNotIn("Cultivate as Informant", told)
        self.assertIn("Cultivate as Guard", told)

    def test_marta_agrees_and_keeps_her_place(self) -> None:
        self.warm_to_her()
        self.talk()
        told = self.take(self.offer(OfferKind.INFORMANT))
        self.assertIn("agrees to work for you.", told)
        asset = NPCAsset.objects.get(promoter_persona=self.face(self.ysmay()))
        self.assertEqual(asset.role_context, AssetRoleContext.INFORMANT)
        self.assertEqual(asset.status, AssetStatus.ACTIVE)
        self.assertEqual(asset.source_functionary_id, self.placement().pk)
        self.assertEqual(asset.acquisition_source, AssetAcquisitionSource.PROMOTION)
        # She works on at the Lantern, now as somebody.
        self.assertTrue(self.placement().is_active)
        self.assertEqual(self.placement().persona_id, asset.asset_persona_id)
        self.assertIn("Marta", strip_ansi(self.telnet(self.hobb(), "hire")))

        # One claim on her is all there is to have.
        self.talk()
        self.assertIn(
            "You've already cultivated this one.", self.take(self.offer(OfferKind.INFORMANT))
        )
        self.assertEqual(NPCAsset.objects.count(), 1)

        # Rapport from here on is kept between the two of them. An offer that is not final
        # leaves the conversation open and moves it.
        warmth = NPCStanding.objects.filter(
            persona=self.face(self.ysmay()), npc_persona=asset.asset_persona
        ).values_list("affection", flat=True)
        before = warmth.get()
        chat = NPCServiceOfferFactory(
            role=self.role(),
            kind=OfferKind.INFORMANT,
            label="Pass the time",
            is_final=False,
            rapport_delta_success=5,
        )
        self.talk()
        self.take(chat)
        self.telnet(self.ysmay(), "hire end")
        self.assertEqual(warmth.get(), before + 5)

    def test_each_offer_makes_its_own_kind_of_agent(self) -> None:
        self.warm_to_her()
        for kind, role_context in ROLES.items():
            with self.subTest(kind=kind):
                NPCAsset.objects.all().delete()
                self.talk()
                self.assertIn("agrees to work for you.", self.take(self.offer(kind)))
                self.assertEqual(NPCAsset.objects.get().role_context, role_context)

    def test_a_roll_that_does_not_succeed_wins_nobody(self) -> None:
        self.warm_to_her()
        for success_level in (0, -1):
            with self.subTest(success_level=success_level):
                self.talk()
                told = self.take(self.offer(OfferKind.INFORMANT), success_level=success_level)
                self.assertIn(NOT_READY, told)
        self.assertFalse(NPCAsset.objects.exists())

    def test_marta_has_to_be_there(self) -> None:
        self.warm_to_her()
        self.talk()
        remove_functionary(role=self.role(), room=RoomProfile.objects.get(objectdb=self.room()))
        self.assertIn(GONE, self.take(self.offer(OfferKind.INFORMANT)))
        self.assertFalse(NPCAsset.objects.exists())

    def test_she_cannot_be_won_from_a_room_she_never_worked(self) -> None:
        self.warm_to_her()
        self.talk()
        self.ysmay().move_to(self.make_room("The Lane"), quiet=True)
        self.assertIn(GONE, self.take(self.offer(OfferKind.INFORMANT)))
        self.assertFalse(NPCAsset.objects.exists())

    def test_calling_marta_away_from_her_job(self) -> None:
        self.warm_to_her()
        self.talk()
        self.take(self.offer(OfferKind.INFORMANT))
        asset = NPCAsset.objects.get()
        persona_pk = asset.asset_persona_id
        url = f"{ASSETS}{asset.pk}/extract/"

        refused = self.api(self.account_of(self.maud())).post(url)
        self.assertEqual(
            (refused.status_code, refused.data["detail"]),
            (400, "That is not your agent to extract."),
        )
        self.assertTrue(self.placement().is_active)

        reply = self.api(self.account_of(self.ysmay())).post(url)
        self.assertEqual((reply.status_code, reply.data["vacated"]), (200, 1), reply.data)
        self.assertIn("quits their post and answers to you alone.", reply.data["detail"])
        flush_cache()
        self.assertFalse(self.placement().is_active)
        self.assertEqual(self.placement().persona_id, persona_pk)
        self.assertEqual(NPCAsset.objects.get().status, AssetStatus.ACTIVE)
        self.assertNotIn("Marta", strip_ansi(self.telnet(self.ysmay(), "hire")))


class SendingAnAgentToWork(LanternCase):
    """Wren is Ysmay's already; the errands are asked for at the Lantern."""

    def setUp(self) -> None:
        super().setUp()
        self.wren = self.won_over(weekly_income=1000, uncollected_pool=1000)
        self.collect = self.offer(OfferKind.ASSET_TASK_COLLECT)
        self.intel = NPCServiceOfferFactory(
            role=self.role(), kind=OfferKind.ASSET_TASK_INTEL, label="Gather Intel"
        )
        AssetTaskIntelDetails.objects.create(offer=self.intel, clue_pool=CluePoolFactory())

    def purse(self) -> int:
        purse = get_or_create_purse(self.ysmay().sheet_data)
        purse.refresh_from_db()
        return purse.balance

    def add_clue(self, **fields: object) -> Clue:
        clue = ClueFactory(**fields)
        CluePoolEntryFactory(
            pool=CluePool.objects.get(intel_task_offers__offer=self.intel), clue=clue
        )
        return clue

    def holds(self, clue: Clue) -> bool:
        return CharacterClue.objects.filter(
            roster_entry=self.ysmay().sheet_data.roster_entry, clue=clue
        ).exists()

    def test_what_wren_earned_reaches_her_purse(self) -> None:
        self.assertIn("Collect Income", self.talk())
        self.assertIn("The collection went smoothly", self.take(self.collect, success_level=1))
        self.assertEqual(self.purse(), 1000)
        self.wren.refresh_from_db()
        self.assertEqual(self.wren.uncollected_pool, 0)
        # Nothing more waits, so nothing more is offered.
        self.assertNotIn("Collect Income", self.talk())

    def test_a_catastrophe_loses_all_of_it(self) -> None:
        self.talk()
        self.assertIn("the take is gone", self.take(self.collect, success_level=-2))
        self.assertEqual(self.purse(), 0)
        self.wren.refresh_from_db()
        self.assertEqual(self.wren.uncollected_pool, 0)

    def test_an_agent_found_out_runs_no_errands(self) -> None:
        self.add_clue()
        transition_asset_status(self.wren, AssetStatus.COMPROMISED)
        told = self.talk()
        self.assertNotIn("Collect Income", told)
        self.assertIn(
            "This asset is not available for tasking.", self.take(self.intel, success_level=1)
        )
        self.assertFalse(CharacterClue.objects.exists())

    def test_wren_brings_back_each_clue_once(self) -> None:
        clues = [self.add_clue(name="A torn letter"), self.add_clue(name="A muddy boot")]
        for held in (1, 2):
            self.assertIn("Gather Intel", self.talk())
            self.assertIn("Your asset brings back word: ", self.take(self.intel))
            self.assertEqual(sum(self.holds(clue) for clue in clues), held)
        self.assertNotIn("Gather Intel", self.talk())

    def test_a_plain_clue_is_understood_at_once_and_a_hard_one_is_only_held(self) -> None:
        for mode, known in (
            (ClueResolution.AUTOMATIC, [CodexKnowledgeStatus.KNOWN]),
            (ClueResolution.RESEARCH, []),
        ):
            with self.subTest(mode=mode):
                entry = CodexEntryFactory(learn_threshold=5)
                clue = self.add_clue(target_codex_entry=entry, resolution_mode=mode)
                self.talk()
                self.assertIn(f"Your asset brings back word: {clue.name}.", self.take(self.intel))
                self.assertTrue(self.holds(clue))
                self.assertEqual(
                    list(
                        CharacterCodexKnowledge.objects.filter(
                            roster_entry=self.ysmay().sheet_data.roster_entry, entry=entry
                        ).values_list("status", flat=True)
                    ),
                    known,
                )


class SharingAnAgent(LanternCase):
    def test_hobb_is_introduced_and_each_keeps_their_own_claim(self) -> None:
        wren = self.won_over(role_context=AssetRoleContext.CONTACT)
        told = self.telnet(self.ysmay(), "asset introduce Wren=Hobb")
        self.assertIn("You introduce Wren to Hobb.", told)
        his = NPCAsset.objects.get(promoter_persona=self.face(self.hobb()))
        self.assertEqual(his.asset_persona_id, wren.asset_persona_id)
        self.assertEqual(his.role_context, AssetRoleContext.CONTACT)
        self.assertEqual(his.acquisition_source, AssetAcquisitionSource.INTRODUCTION)
        self.assertEqual(his.status, AssetStatus.ACTIVE)
        self.assertIn(
            "They already have access to this asset.",
            self.telnet(self.ysmay(), "asset introduce Wren=Hobb"),
        )

        transition_asset_status(wren, AssetStatus.COMPROMISED)
        his.refresh_from_db()
        self.assertEqual(his.status, AssetStatus.ACTIVE)
        self.assertIn(
            "That asset is not available.",
            self.telnet(self.ysmay(), "asset introduce Wren=Maud"),
        )

        # Her death is the one thing they share. Nothing in the repository's own code calls this
        # rule yet, so it is called here directly.
        transition_asset_status(wren, AssetStatus.ACTIVE)
        transition_assets_for_dead_character(wren.asset_persona.character_sheet.character)
        for asset in (wren, his):
            asset.refresh_from_db()
            self.assertEqual(asset.status, AssetStatus.LOST)

    def test_who_can_be_introduced_and_by_whom(self) -> None:
        wren = self.won_over()
        self.assertIn("'Wren' not found.", self.telnet(self.maud(), "asset introduce Wren=Hobb"))
        self.hobb().move_to(self.make_room("The Lane"), quiet=True)
        self.assertIn("'Hobb' not found.", self.telnet(self.ysmay(), "asset introduce Wren=Hobb"))
        self.assertEqual(NPCAsset.objects.filter(asset_persona=wren.asset_persona).count(), 1)

    def test_the_web_introduces_for_the_character_she_is_on(self) -> None:
        wren = self.won_over()
        body = {"asset_id": wren.pk, "ally_persona_id": self.face(self.hobb()).pk}
        refused = self.api(self.account_of(self.maud())).post(
            f"{ASSETS}introduce/", body, format="json"
        )
        self.assertEqual(refused.status_code, 400)
        reply = self.api(self.account_of(self.ysmay())).post(
            f"{ASSETS}introduce/", body, format="json"
        )
        self.assertEqual(
            (reply.status_code, reply.data["detail"]), (200, "You introduce Wren to Hobb.")
        )
        self.assertTrue(
            NPCAsset.objects.filter(
                promoter_persona=self.face(self.hobb()), asset_persona=wren.asset_persona
            ).exists()
        )


class PressingSomeoneIntoService(LanternCase):
    """Leverage or a charm in place of rapport. Tolly is nobody's yet, and nobody plays him."""

    def setUp(self) -> None:
        super().setUp()
        body = CharacterFactory(db_key="Tolly", location=self.room())
        self.tolly = CharacterSheetFactory(character=body).primary_persona
        self.charm = ConditionTemplateFactory(
            name="Moonstruck",
            sets_allegiance=Allegiance.ALLY_OF_CASTER,
            allegiance_break_check_type=CheckTypeFactory(name="Moonstruck Break"),
        )

    def press(self, who: ObjectDB, verb: str, role_context: str) -> tuple[bool, str]:
        detail = self.web(
            who, verb, target_persona_id=self.tolly.pk, role_context=role_context
        ).detail
        return detail.success, detail.message

    def give_leverage(self, holder: ObjectDB) -> None:
        sheet = self.tolly.character_sheet
        LeverageFactory(
            holder_sheet=holder.sheet_data,
            subject_sheet=sheet,
            founded_on=SecretFactory(subject_sheet=sheet, subject_persona=self.tolly),
        )

    def claims(self, source: str) -> list[NPCAsset]:
        return list(NPCAsset.objects.filter(asset_persona=self.tolly, acquisition_source=source))

    def test_leverage_makes_one_coerced_agent(self) -> None:
        ysmay = self.ysmay()
        self.assertEqual(
            self.press(ysmay, "coerce", AssetRoleContext.CONTACT),
            (False, "You hold no leverage over them."),
        )
        self.assertFalse(NPCAsset.objects.exists())

        # Somebody else's willing agent can still be coerced.
        NPCAssetFactory(
            promoter_persona=self.face(self.maud()),
            asset_persona=self.tolly,
            acquisition_source=AssetAcquisitionSource.PROMOTION,
        )
        self.give_leverage(ysmay)
        made, told = self.press(ysmay, "coerce", AssetRoleContext.CONTACT)
        self.assertTrue(made, told)
        self.assertEqual(told, "You now hold Tolly as a coerced contact.")
        (claim,) = self.claims(AssetAcquisitionSource.COERCION)
        self.assertEqual(claim.promoter_persona_id, self.face(ysmay).pk)
        self.assertEqual(claim.role_context, AssetRoleContext.CONTACT)
        self.assertIsNone(claim.source_functionary_id)

        taken = (False, "They already answer to someone under coercion.")
        self.assertEqual(self.press(ysmay, "coerce", AssetRoleContext.INFORMANT), taken)
        self.give_leverage(self.hobb())
        self.assertEqual(self.press(self.hobb(), "coerce", AssetRoleContext.INFORMANT), taken)
        self.assertEqual(len(self.claims(AssetAcquisitionSource.COERCION)), 1)

    def test_only_the_charmer_takes_the_charmed_and_the_charm_stays(self) -> None:
        ysmay = self.ysmay()
        body = self.tolly.character_sheet.character
        refused = (False, "They are not charmed by you.")
        self.assertEqual(self.press(ysmay, "charm_asset", AssetRoleContext.INFORMANT), refused)
        apply_condition(body, self.charm, source_character=ysmay)
        self.assertEqual(
            self.press(self.hobb(), "charm_asset", AssetRoleContext.INFORMANT), refused
        )
        self.assertFalse(NPCAsset.objects.exists())

        made, told = self.press(ysmay, "charm_asset", AssetRoleContext.INFORMANT)
        self.assertTrue(made, told)
        (claim,) = self.claims(AssetAcquisitionSource.CHARM)
        self.assertEqual(claim.promoter_persona_id, self.face(ysmay).pk)
        self.assertEqual(claim.role_context, AssetRoleContext.INFORMANT)
        self.assertTrue(has_condition(body, self.charm))

        self.assertEqual(
            self.press(ysmay, "charm_asset", AssetRoleContext.CONTACT),
            (False, "They already answer to someone under charm."),
        )
        self.assertEqual(len(self.claims(AssetAcquisitionSource.CHARM)), 1)
