"""A command names a masked character the way the one typing it knows them (#5403).

Rook wears a mask called the Stag in the Lantern. Wren and Ash have not seen through it, so
nothing the game tells either of them may say "Rook": not a command's own reply to a line
that named the Stag, not a line the whole room hears, and not the Stag's own mutter.
"""

from datetime import timedelta

from django.test import override_settings, tag
from django.utils import timezone
from evennia.objects.models import ObjectDB
from evennia.utils.ansi import strip_ansi

from evennia_extensions.factories import AccountFactory, ObjectDBFactory
from evennia_extensions.models import RoomProfile
from integration_tests.test_look_and_glance_journeys import _LookCase
from world.achievements.factories import AchievementFactory
from world.achievements.services import grant_achievement
from world.assets.factories import NPCAssetFactory
from world.assets.models import NPCAsset
from world.ceremonies.constants import CeremonyTypeKey
from world.ceremonies.factories import CeremonyTypeFactory
from world.ceremonies.models import Ceremony
from world.ceremonies.services import (
    finish_ceremony,
    open_ceremony,
    respond_to_wedding_consent_offer,
)
from world.character_sheets.types import ProfileTextField
from world.conditions.constants import DurationType, ReactiveMoment
from world.conditions.control_loss import condition_source_name
from world.conditions.factories import (
    ConditionDamageOverTimeFactory,
    ConditionStageFactory,
    ConditionTemplateFactory,
)
from world.conditions.models import ConditionInstance, ConditionStageOnEntry
from world.conditions.reactive_narration import narrate_reactive_moment
from world.conditions.services import (
    advance_condition_severity,
    apply_condition,
    process_round_end,
)
from world.consent.factories import SocialConsentCategoryFactory
from world.covenants.constants import BattleBinding, CovenantType
from world.covenants.factories import (
    CharacterCovenantRoleFactory,
    CovenantFactory,
    CovenantManagerRankFactory,
    CovenantRankFactory,
    CovenantRoleFactory,
)
from world.covenants.models import CharacterCovenantRole
from world.events.constants import EventStatus
from world.events.services import create_event
from world.gm.constants import GMLevel
from world.gm.factories import GMProfileFactory, GMTableFactory, GMTableMembershipFactory
from world.gm.services import submit_profile_text_request
from world.items.constants import OrgMaterialLedgerKind
from world.items.factories import (
    FashionPresentationFactory,
    ItemInstanceFactory,
    ItemTemplateFactory,
    MaterialCategoryFactory,
)
from world.items.materials_models import OrgMaterialLedgerEntry
from world.items.models import Keepsake
from world.justice.constants import EvidenceState
from world.justice.factories import CrimeEvidenceFactory
from world.locations.factories import LocationOwnershipFactory
from world.magic.constants import TargetKind
from world.magic.factories import (
    AffinityFactory,
    CharacterAuraFactory,
    CharacterResonanceFactory,
    CharacterThreadWeavingUnlockFactory,
    KindledDeedAwardFactory,
    ResonanceFactory,
    ResonanceGrantFactory,
    SceneEntryEndorsementFactory,
    ThreadWeavingUnlockFactory,
    wire_soul_tether_content,
)
from world.magic.models import PoseEndorsement, RecordedAct, StylePresentationEndorsement
from world.magic.models.sessions import RitualSession
from world.magic.models.soul_tether import PendingStageAdvanceOffer
from world.magic.services.kindling import award_scene_act
from world.magic.tests.test_style_presentation import _make_worn_style_setup
from world.messengers.factories import TransmissionMethodFactory
from world.messengers.models import Missive
from world.npc_services.factories import NPCRoleFactory
from world.relationships.factories import CharacterRelationshipFactory, RelationshipTypeFactory
from world.relationships.models import CharacterRelationship
from world.room_features.constants import RoomFeatureServiceStrategy
from world.room_features.factories import RoomFeatureInstanceFactory, RoomFeatureKindFactory
from world.room_features.models import VaultDetails
from world.roster.constants import MembershipBasis
from world.roster.factories import KinspersonFactory, UnionKindFactory
from world.roster.models import FamilyMembership
from world.scenes.constants import PersonaType, PoseKind
from world.scenes.factories import (
    InteractionFactory,
    PersonaFactory,
    SceneFactory,
    SceneParticipationFactory,
)
from world.scenes.models import Interaction
from world.scenes.services import (
    active_persona_for_sheet,
    create_mask,
    create_persona,
    set_active_persona,
)
from world.scenes.speaker_queue_models import SpeakerQueueEntry
from world.societies.factories import OrganizationFactory, OrganizationMembershipFactory
from world.societies.houses.pact_services import propose_betrothal
from world.societies.tests.test_pacts import _house
from world.tasking.models import ListenerPost
from world.vitals.constants import CharacterLifeState
from world.vitals.factories import CharacterVitalsFactory
from world.worship.factories import WorshippedBeingFactory
from world.worship.models import WorshipDeclaration


class _StagCase(_LookCase):
    """The shared scene: Rook is the Stag, Wren types, Ash watches."""

    def setUp(self) -> None:
        super().setUp()
        self.stag = create_mask(self.rook_sheet, name="Stag")
        self.ash = self.make_player("Ash", room=self.room)
        self.watch(self.ash)
        self.watch(self.wren)

    def assertNamesOnlyTheMask(self, told: str, line: str) -> None:  # noqa: N802
        self.assertTrue(told.strip(), line)
        self.assertNotIn("Could not find", told, line)
        self.assertNotIn("Rook", told, line)


@tag("regression")
class MaskedTargetNamingJourneyTests(_StagCase):
    """Regression for #5403. A line typed at the Stag is answered about the Stag."""

    def test_ties_friends_and_consent_name_the_mask(self) -> None:
        SocialConsentCategoryFactory(key="hugging", name="Hugging")
        for line in (
            "friend Stag",
            "unfriend Stag",
            "consent whitelist add Stag to hugging",
            "consent whitelist remove Stag from hugging",
            "consent blacklist add Stag to hugging",
            "consent blacklist remove Stag from hugging",
            "relationship ap Stag=1",
            "carry Stag",
            "tether dissolve Stag",
            "sineater brace Stag",
        ):
            self.assertNamesOnlyTheMask(self.told(line), line)

    def test_a_friend_a_list_row_and_a_journal_stay_the_masks(self) -> None:
        SocialConsentCategoryFactory(key="hugging", name="Hugging")
        self.told("friend Stag")
        self.told("consent blacklist add Stag to hugging")
        self.web(
            self.wren,
            "create_journal_entry",
            title="Antlers",
            body="At the door.",
            is_public=True,
            about_persona_id=self.stag.pk,
        )
        # The mask comes off: what Wren recorded still names the face Wren saw.
        self.web(self.rook, "set_active_persona", persona_id=self.rook_sheet.primary_persona.pk)

        for line in ("friends", "consent blacklist list"):
            told = self.told(line)
            self.assertIn("Stag", told, line)
            self.assertNotIn("Rook", told, line)
        [entry] = self.api(self.account_of(self.wren)).get("/api/journals/entries/").data["results"]
        self.assertEqual((entry["about_name"], entry["about"]), ("Stag", None))

    def test_poses_bumps_and_a_mutter_name_the_mask(self) -> None:
        SceneFactory(room=self.room)
        self.telnet(self.rook, "pose waves.")
        self.telnet(self.rook, "pose waves again.")
        for line in (
            "endorse poses Stag",
            "relationship plus Stag",
            "relationship neg Stag",
            "mutter Stag=over here",
        ):
            self.assertNamesOnlyTheMask(self.told(line), line)

    def test_a_rally_and_a_duel_challenge_name_the_mask(self) -> None:
        self.assertNamesOnlyTheMask(self.told("rally Stag"), "rally")
        self.assertNamesOnlyTheMask(self.told("duel challenge Stag"), "duel challenge")
        self.assertNamesOnlyTheMask(self.told("duel"), "duel")

    def test_a_block_and_a_mute_keep_the_face_that_was_seen(self) -> None:
        self.assertNamesOnlyTheMask(self.told("block Stag=too loud"), "block")
        self.assertNamesOnlyTheMask(self.told("block list"), "block list")
        # The mask comes off: the row made against it is still lifted by its name.
        own = self.rook_sheet.primary_persona
        self.web(self.rook, "set_active_persona", persona_id=own.pk)
        self.assertNamesOnlyTheMask(self.told("block lift Stag"), "block lift")

    def test_an_introduction_names_the_mask(self) -> None:
        owner = active_persona_for_sheet(self.wren.sheet_data)
        NPCAssetFactory(promoter_persona=owner, asset_persona=PersonaFactory(name="Fingers"))
        self.assertNamesOnlyTheMask(self.told("asset introduce Fingers=Stag"), "asset introduce")

    def test_the_mask_mutters_and_speaks_under_its_own_name(self) -> None:
        self.telnet(self.rook, "mutter Wren=over here")
        for listener in (self.wren, self.ash):
            heard = strip_ansi(self.said(listener))
            self.assertIn("Stag", heard, listener.key)
            self.assertNotIn("Rook", heard, listener.key)


@tag("regression")
@override_settings(SEED_SAMPLE_CONTENT=True)
class BearingTheMasksBurdenJourneyTests(_StagCase):
    """Regression for #5403. What a Sineater typed at the Stag is told names the Stag."""

    def test_the_bond_and_the_brace_name_the_mask(self) -> None:
        wren = self.wren.sheet_data
        for sheet, shares in ((self.rook_sheet, (10, 10, 80)), (wren, (10, 80, 10))):
            CharacterAuraFactory(
                character=sheet, celestial=shares[0], primal=shares[1], abyssal=shares[2]
            )
        wire_soul_tether_content()
        resonance = ResonanceFactory(name="Hunger", affinity=AffinityFactory(name="Abyssal"))
        CharacterResonanceFactory(character_sheet=self.rook_sheet, resonance=resonance)
        CharacterThreadWeavingUnlockFactory(
            character=self.rook_sheet,
            unlock=ThreadWeavingUnlockFactory(
                target_kind=TargetKind.RELATIONSHIP_TRACK,
                unlock_type=RelationshipTypeFactory(),
                unlock_trait=None,
            ),
        )
        CharacterRelationshipFactory(source=self.rook_sheet, target=wren)
        CharacterRelationshipFactory(source=wren, target=self.rook_sheet)
        scene = SceneFactory(room=self.room)

        # A tether binds two who know each other: none forms with a face she cannot place.
        self.assertNamesOnlyTheMask(
            self.told("tether bear Stag resonance=Hunger"), "tether bear, a stranger"
        )
        pk = RitualSession.objects.latest("pk").pk
        self.telnet(self.rook, f"ritual join {pk} role=sinner")
        refused = self.told(f"ritual fire {pk}")
        self.assertIn("Soul Tether formation failed.", refused)
        self.assertNamesOnlyTheMask(refused, "ritual fire, a stranger")
        # They bind while he is barefaced, and he puts the mask on again.
        self.web(self.rook, "set_active_persona", persona_id=self.rook_sheet.primary_persona.pk)
        self.told("tether bear Rook resonance=Hunger")
        pk = RitualSession.objects.latest("pk").pk
        self.telnet(self.rook, f"ritual join {pk} role=sinner")
        self.assertIn("has been fired", self.told(f"ritual fire {pk}"))
        self.web(self.rook, "set_active_persona", persona_id=self.stag.pk)

        PendingStageAdvanceOffer.objects.create(
            sinner_sheet=self.rook_sheet,
            sineater_sheet=wren,
            relationship=CharacterRelationship.objects.get(source=self.rook_sheet, target=wren),
            scene=scene,
            resonance=resonance,
            sinner_corruption_stage=2,
            commit_units_max=5,
            strain_cost_per_unit=1,
            expires_at=timezone.now() + timedelta(minutes=5),
        )
        self.assertNamesOnlyTheMask(self.told("sineater brace Stag sins=0"), "brace/decline")


@tag("regression")
class ShowingTheMaskOutJourneyTests(_StagCase):
    """Regression for #5403. Expel and its lift read the face, and so does the room."""

    def setUp(self) -> None:
        super().setUp()
        LocationOwnershipFactory(
            on_room=True,
            room_profile=RoomProfile.objects.get_or_create(objectdb=self.room)[0],
            holder_persona=active_persona_for_sheet(self.wren.sheet_data),
        )
        self.alley = self.make_room("The Alley")
        ObjectDBFactory(
            db_key="door",
            db_typeclass_path="typeclasses.exits.Exit",
            location=self.room,
            destination=self.alley,
        )

    def test_the_room_hears_the_mask_shown_out(self) -> None:
        told = self.told("expel Stag")
        self.assertNamesOnlyTheMask(told, "expel")
        self.assertIn("Stag", strip_ansi(self.said(self.ash)))
        self.assertNotIn("Rook", strip_ansi(self.said(self.ash)))

    def test_the_bar_is_lifted_by_the_face_and_not_by_the_real_name(self) -> None:
        self.told("expel Stag")
        self.assertEqual(self.told("expel/lift Rook"), "'Rook' not found.")
        self.assertNamesOnlyTheMask(self.told("expel/lift Stag"), "expel/lift")

    def test_lifting_the_bar_of_someone_gone_offline_names_the_mask(self) -> None:
        self.told("expel Stag")
        self.rook.location = None
        told = self.told("expel/lift Stag")
        self.assertNamesOnlyTheMask(told, "expel/lift")
        self.assertIn("lifted", told)

    def test_the_bar_keeps_the_face_it_was_made_against_once_the_mask_is_off(self) -> None:
        self.told("expel Stag")
        self.web(self.rook, "set_active_persona", persona_id=self.rook_sheet.primary_persona.pk)
        # Wren has not seen through the Stag: the real name must not reach that bar.
        self.assertEqual(self.told("expel/lift Rook"), "'Rook' not found.")
        self.assertEqual(self.told("expel/lift Stag"), "The bar on Stag has been lifted.")

    def test_a_bar_with_no_stored_face_reads_the_face_worn_now(self) -> None:
        self.told("expel Stag")
        self.web(self.rook, "set_active_persona", persona_id=self.rook_sheet.primary_persona.pk)
        # The barred face is deleted: the delete goes through and the bar can still be lifted.
        self.stag.delete()
        self.assertEqual(self.told("expel/lift Rook"), "The bar on Rook has been lifted.")


@tag("regression")
class TypedRealNameJourneyTests(_StagCase):
    """Regression for #5403. Typing "Rook" at the Stag does what typing nobody's name does."""

    def setUp(self) -> None:
        super().setUp()
        self.scene = SceneFactory(room=self.room)

    def targets_of_last_row(self) -> list[str]:
        row = self.scene.interactions.order_by("pk").last()
        return [persona.name for persona in row.target_personas.all()]

    def test_addressing_the_mask_before_its_first_pose_names_only_the_mask(self) -> None:
        told = self.told("say @Stag hello.")
        self.assertIn("Stag has not joined the scene yet.", told)
        self.assertNotIn("Rook", told)

    def test_an_at_mention_tags_the_face_and_never_the_real_name(self) -> None:
        self.telnet(self.rook, "pose waves.")
        for verb in ("say", "pose"):
            self.told(f"{verb} @Rook hello.")
            self.assertEqual(self.targets_of_last_row(), [], verb)
            self.told(f"{verb} @Stag hello again.")
            self.assertEqual(self.targets_of_last_row(), ["Stag"], verb)

    def test_a_whisper_at_the_mask_is_addressed_to_the_mask(self) -> None:
        self.told("whisper Stag=over here")
        self.assertEqual(self.targets_of_last_row(), ["Stag"])
        self.telnet(self.rook, "whisper Wren=yes")
        self.assertEqual(self.scene.interactions.order_by("pk").last().persona, self.stag)

    def test_a_real_name_reaches_the_primary_face_and_never_the_mask(self) -> None:
        NPCRoleFactory(name="Broker")
        hired = self.told("hire Broker as Rook")
        self.assertIn("You begin speaking with Rook.", hired)
        self.assertNotIn("Stag", hired)
        own = self.rook_sheet.primary_persona
        for item, name, face in (("Locket", "Rook", own), ("Ribbon", "Stag", self.stag)):
            _give(self.wren, item)
            self.told(f"keepsake {item} kind=person subject={name} text=words")
            self.assertEqual(Keepsake.objects.latest("pk").subject_persona, face, name)

    def test_no_list_or_letter_shows_the_mask_while_it_is_worn(self) -> None:
        TransmissionMethodFactory(name="Courier", ic_delay_minutes=0)
        self.assertEqual(self.told("missive/send Stag body=Who are you?"), "'Stag' not found.")
        self.web(self.wren, "send_missive", recipient_persona_id=self.stag.pk, body="Who?")
        self.assertFalse(Missive.objects.exists())
        self.assertIn("is on its way.", self.told("missive/send Rook body=Who are you?"))

        def listed(character: ObjectDB, url: str) -> set[str]:
            data = self.api(character.db_account).get(url).json()
            return {row["name"] for row in (data if isinstance(data, list) else data["results"])}

        self.assertNotIn("Stag", listed(self.wren, "/api/missives/addressees/?search=Sta"))
        self.assertNotIn("Stag", listed(self.wren, "/api/personas/?search=Sta"))
        self.assertIn("Stag", listed(self.rook, "/api/personas/?search=Sta"))

        # The host types the mask's full name; only a host reads it off the guest list.
        event = create_event(
            name="Feast",
            location_id=RoomProfile.objects.get_or_create(objectdb=self.room)[0].pk,
            scheduled_real_time=timezone.now() + timedelta(days=7),
            host_persona=self.wren.sheet_data.primary_persona,
            status=EventStatus.SCHEDULED,
        )
        self.told(f"event invite {event.pk} persona=Stag")
        for character, shown in ((self.wren, True), (self.ash, False)):
            page = self.api(character.db_account).get(f"/api/events/{event.pk}/").json()
            names = [row["target_name"] for row in page["invitations"]]
            self.assertEqual("Stag" in names, shown, character.key)
            told = self.telnet(character, f"event show {event.pk}")
            self.assertEqual("Stag" in told, shown, character.key)

    def test_a_frame_job_is_aimed_at_the_face_that_was_named(self) -> None:
        item = ItemInstanceFactory(holder_character_sheet=self.wren.sheet_data)
        CrimeEvidenceFactory(state=EvidenceState.GATHERED, item_instance=item)
        for name in ("Rook", "Stag"):
            told = self.told(f"frame {name} = no-such-crime : a lie")
            self.assertEqual(told, "'no-such-crime' not found.", name)

    def test_the_speaker_line_is_cleared_of_the_mask(self) -> None:
        """Regression for #5403. The Stag joined the line, and the Stag is who is skipped."""
        self.telnet(self.wren, "queue open")
        self.telnet(self.rook, "queue join")
        self.assertNamesOnlyTheMask(self.told("queue skip Stag"), "queue skip")
        self.assertFalse(SpeakerQueueEntry.objects.filter(persona=self.stag).exists())

    def test_a_gm_command_answers_a_non_gm_as_for_nobody(self) -> None:
        SceneParticipationFactory(scene=self.scene, account=self.wren.db_account, is_owner=True)
        for line in (
            "scene gm {}",
            "gm check {} for Perception=normal",
            "gm award {} xp=1",
            "gm condition {} condition=tester",
            "gm dramatic {} reason=tester",
            "check call Perception={}",
        ):
            masked = self.told(line.format("Rook"))
            nobody = self.told(line.format("Zed"))
            self.assertEqual(masked.replace("Rook", "Zed"), nobody, line)

    def test_a_gm_still_finds_the_real_name(self) -> None:
        account = self.wren.db_account
        GMProfileFactory(account=account, level=GMLevel.SENIOR)
        SceneParticipationFactory(scene=self.scene, account=account, is_gm=True)
        told = self.told("gm award Rook xp=1")
        self.assertIn("Awarded 1 XP", told)


@tag("regression")
class OldMaskNameJourneyTests(_StagCase):
    """Regression for #5403. The Stag has come off, so "Stag" reaches nobody."""

    def setUp(self) -> None:
        super().setUp()
        own = self.rook_sheet.primary_persona
        self.web(self.rook, "set_active_persona", persona_id=own.pk)
        self.owner = active_persona_for_sheet(self.wren.sheet_data)
        self.profile = RoomProfile.objects.get_or_create(objectdb=self.room)[0]
        LocationOwnershipFactory(on_room=True, room_profile=self.profile, holder_persona=self.owner)

    def test_no_contact_reaches_it_and_a_record_still_names_it(self) -> None:
        NPCRoleFactory(name="Broker")
        self.assertEqual(self.told("hire Broker as Stag"), "'Stag' not found.")
        TransmissionMethodFactory(name="Courier", ic_delay_minutes=0)
        self.assertEqual(self.told("missive/send Stag body=Who are you?"), "'Stag' not found.")
        _give(self.wren, "Locket")
        self.told("keepsake Locket kind=person subject=Stag text=words")
        self.assertEqual(Keepsake.objects.latest("pk").subject_persona, self.stag)

    def test_vault_access_and_an_event_invitation_do_not_find_it(self) -> None:
        kind = RoomFeatureKindFactory(service_strategy=RoomFeatureServiceStrategy.VAULT)
        instance = RoomFeatureInstanceFactory(room_profile=self.profile, feature_kind=kind, level=1)
        VaultDetails.objects.create(
            feature_instance=instance, founder_persona=self.owner, max_items=5
        )
        self.assertEqual(self.told("vault access add Stag"), "'Stag' not found.")
        event = create_event(
            name="Feast",
            location_id=self.profile.pk,
            scheduled_real_time=timezone.now() + timedelta(days=7),
            host_persona=self.owner,
        )
        for typed in ("Stag", str(self.stag.pk)):
            told = self.told(f"event invite {event.pk} persona={typed}")
            self.assertEqual(told, f"'{typed}' not found.")


@tag("regression")
class StaffTypedNameJourneyTests(_StagCase):
    """Regression for #5403. Staff find the Stag by either name."""

    def setUp(self) -> None:
        super().setUp()
        account = self.wren.db_account
        account.is_staff = True
        account.save()

    def test_both_names_find_him(self) -> None:
        for line in ("look Stag", "look Rook"):
            self.assertNotIn("Could not find", self.told(line), line)


@tag("regression")
class NamedAlterEgoPayloadJourneyTests(_StagCase):
    """Regression for #5403. A second named face is not tied to its character by any list."""

    def setUp(self) -> None:
        super().setUp()
        self.vess = create_persona(
            self.rook_sheet, name="Vess", persona_type=PersonaType.ESTABLISHED
        )
        set_active_persona(self.rook_sheet, self.vess)
        self.scene = SceneFactory(room=self.room)
        self.telnet(self.rook, "pose waves.")

    def read(self, character: ObjectDB, url: str) -> dict:
        return self.api(self.account_of(character)).get(url).json()

    def assertHidden(self, viewer: ObjectDB) -> None:  # noqa: N802
        [row] = self.read(viewer, "/api/scenes/")["results"][0]["participants"]
        self.assertEqual((row["name"], row["roster_entry"]), ("Vess", None))
        [face] = self.read(viewer, f"/api/scenes/{self.scene.pk}/")["personas"]
        self.assertEqual((face["character_sheet"], face["roster_entry"]), (None, None))
        listed = self.read(viewer, f"/api/personas/?character_sheet={self.rook_sheet.pk}")
        self.assertEqual([face["name"] for face in listed["results"]], ["Rook"])
        [pose] = self.read(viewer, f"/api/interactions/?scene={self.scene.pk}")["results"]
        self.assertIsNone(pose["endorsee_sheet_id"])

    def test_nobody_else_is_told_whose_face_it_is(self) -> None:
        self.assertHidden(self.wren)

    def test_a_table_roster_does_not_tell_the_other_members(self) -> None:
        table = GMTableFactory()
        seat = GMTableMembershipFactory(table=table, persona=self.vess)
        GMTableMembershipFactory(table=table, persona=self.wren.sheet_data.primary_persona)
        url = f"/api/gm/table-memberships/?table={table.pk}"

        rows = self.read(self.wren, url)["results"]
        sheets = {row["persona_name"]: row["character_sheet"] for row in rows}
        self.assertEqual(sheets, {"Vess": None, "Wren": self.wren.sheet_data.pk})

        # The table's GM is told once Vess's player sends the table a request (#5693).
        def told_to_gm() -> dict[str, int | None]:
            rows = self.api(table.gm.account).get(url).json()["results"]
            return {row["persona_name"]: row["character_sheet"] for row in rows}

        self.assertIsNone(told_to_gm()["Vess"])
        submit_profile_text_request(
            seat,
            field=ProfileTextField.BACKGROUND,
            proposed_text="A quieter past.",
            reasoning="The last scene.",
        )
        self.assertEqual(told_to_gm()["Vess"], self.rook_sheet.pk)

    def test_the_house_ledger_names_the_face_that_is_a_member(self) -> None:
        house = OrganizationFactory()
        OrganizationMembershipFactory(organization=house, persona=self.vess)
        OrganizationMembershipFactory(
            organization=house, persona=self.wren.sheet_data.primary_persona
        )
        OrgMaterialLedgerEntry.objects.create(
            organization=house,
            material_category=MaterialCategoryFactory(),
            kind=OrgMaterialLedgerKind.GRANT,
            value=5,
            counterparty_sheet=self.rook_sheet,
        )

        [row] = self.read(self.wren, f"/api/currency/org-books/{house.pk}/material-ledger/")
        self.assertEqual(row["counterparty_name"], "Vess")

    def test_its_own_player_and_staff_are_told(self) -> None:
        [mine] = self.read(self.rook, "/api/scenes/")["results"][0]["participants"]
        self.assertEqual(mine["roster_entry"]["name"], "Rook")
        staff = AccountFactory(is_staff=True)
        face = self.api(staff).get(f"/api/personas/{self.vess.pk}/").json()
        self.assertEqual(face["character_sheet"], self.rook_sheet.pk)


@tag("regression")
class MaskedRecordPayloadJourneyTests(_StagCase):
    """Regression for #5403. A record about the Stag names no character to a stranger."""

    def test_an_entry_endorsement_and_a_runway_row_stay_the_masks(self) -> None:
        row = SceneEntryEndorsementFactory(
            endorsee_sheet=self.rook_sheet, persona_snapshot=self.stag
        )
        shown = FashionPresentationFactory(presenter=self.rook_sheet, presenter_persona=self.stag)
        wren = self.api(self.account_of(self.wren))

        endorsement = wren.get(f"/api/magic/scene-entry-endorsements/{row.pk}/").json()
        self.assertIsNone(endorsement["endorsee_sheet"])
        runway = "/api/items/fashion-presentations/"
        [listed] = wren.get(f"{runway}?event={shown.event_id}").json()["results"]
        self.assertEqual((listed["presenter"], listed["presenter_name"]), (None, "Stag"))
        by_sheet = wren.get(f"{runway}?presenter={self.rook_sheet.pk}").json()
        self.assertEqual(by_sheet["results"], [])

        rook = self.api(self.account_of(self.rook))
        mine = rook.get(f"{runway}?presenter={self.rook_sheet.pk}").json()["results"]
        self.assertEqual([r["presenter"] for r in mine], [self.rook_sheet.pk])

    def test_a_style_endorsement_of_the_mask_stays_the_masks(self) -> None:
        SceneFactory(room=self.room)
        resonance = ResonanceFactory()
        CharacterResonanceFactory(character_sheet=self.rook_sheet, resonance=resonance)
        _make_worn_style_setup(self.rook_sheet, resonance)
        said = self.told(f"endorse style Stag resonance={resonance.name}")
        self.assertNamesOnlyTheMask(said, "endorse style")
        row = StylePresentationEndorsement.objects.get()

        ash = self.api(self.account_of(self.ash))
        seen = ash.get(f"/api/magic/style-presentation-endorsements/{row.pk}/").json()
        self.assertEqual((seen["endorsee_sheet"], seen["persona_snapshot"]), (None, self.stag.pk))

    def test_a_first_discovery_is_credited_to_the_face_that_made_it(self) -> None:
        found = AchievementFactory(hidden=False)
        grant_achievement(found, [self.rook_sheet])

        wren = self.api(self.account_of(self.wren))
        seen = wren.get(f"/api/achievements/achievements/{found.pk}/").json()
        self.assertEqual(seen["discovery"]["discoverer_names"], ["Stag"])

    def test_a_condition_the_mask_laid_stays_the_masks(self) -> None:
        template = ConditionTemplateFactory()
        apply_condition(self.wren, template, source_character=self.rook)
        own = self.rook_sheet.primary_persona
        self.web(self.rook, "set_active_persona", persona_id=own.pk)

        wren = self.api(self.account_of(self.wren))
        rows = wren.get("/api/conditions/character/", HTTP_X_CHARACTER_ID=str(self.wren.pk)).json()
        # No nudge is waiting, so the row names no source at all (#5664).
        self.assertEqual([row["source_character_name"] for row in rows], [None])

    def test_a_marked_deed_against_the_mask_stays_the_masks(self) -> None:
        scene = SceneFactory(room=self.room)
        self.telnet(self.ash, "pose takes a swing.")
        KindledDeedAwardFactory(outcome_tier=self.success)
        award_scene_act(
            self.ash.sheet_data, self.rook_sheet, None, self.success, action_name="Struck"
        )
        act = RecordedAct.objects.get()
        act.marked_grant = ResonanceGrantFactory(character_sheet=self.ash.sheet_data)
        act.marked_interaction = Interaction.objects.get(scene=scene)
        act.save()
        own = self.rook_sheet.primary_persona
        self.web(self.rook, "set_active_persona", persona_id=own.pk)

        wren = self.api(self.account_of(self.wren))
        [pose] = wren.get(f"/api/interactions/?scene={scene.pk}").json()["results"]
        [mark] = pose["act_marks"]
        self.assertTrue(mark["act_label"].startswith("Struck "), mark)
        self.assertNotIn("Rook", mark["act_label"])

    def test_a_duel_challenge_keeps_the_face_it_was_sent_to(self) -> None:
        self.told("duel challenge Stag")
        own = self.rook_sheet.primary_persona
        self.web(self.rook, "set_active_persona", persona_id=own.pk)

        self.assertNamesOnlyTheMask(self.told("duel"), "duel")
        wren = self.api(self.account_of(self.wren))
        [row] = wren.get("/api/combat/duel-challenges/").json()["results"]
        self.assertEqual(row["challenged"], {"id": None, "name": "Stag"})
        self.assertEqual(row["challenger"]["id"], self.wren.sheet_data.pk)


@tag("regression")
class MaskedCauseJourneyTests(_StagCase):
    """Regression for #5664. What the Stag's harm leads to stays the Stag's once it is off."""

    def setUp(self) -> None:
        super().setUp()
        self.drowning = ConditionTemplateFactory(
            name="Drowning", is_negative=True, spent_narration="{source}'s water fills {bearer}."
        )
        ConditionDamageOverTimeFactory(condition=self.drowning, base_damage=1)

    def unmask(self) -> None:
        own = self.rook_sheet.primary_persona
        self.web(self.rook, "set_active_persona", persona_id=own.pk)

    def assertStillTheStags(self) -> None:  # noqa: N802
        row = ConditionInstance.objects.get(target_id=self.wren.pk, condition=self.drowning)
        self.assertEqual(row.source_character_id, self.rook.pk)
        self.assertEqual(condition_source_name(row), "Stag")
        with self.captureOnCommitCallbacks(execute=True):
            narrate_reactive_moment(row, ReactiveMoment.SPENT)
        self.assertShownRow(self.wren, "Stag's water fills")
        self.assertNotShownRow(self.wren, "Rook")

    def test_a_breath_that_runs_out_after_the_mask_is_off(self) -> None:
        held = ConditionTemplateFactory(
            name="Held Under",
            holds_breath=True,
            default_duration_type=DurationType.ROUNDS,
            default_duration_value=1,
            breath_runs_out_condition=self.drowning,
        )
        apply_condition(self.wren, held, source_character=self.rook)
        self.unmask()

        for _ in range(10):
            if ConditionInstance.objects.filter(
                target_id=self.wren.pk, condition=self.drowning
            ).exists():
                break
            process_round_end(self.wren)

        self.assertStillTheStags()

    def stage_that_floods(self) -> ConditionInstance:
        """The Stag lays a condition whose second stage lays the drowning."""
        flood = ConditionTemplateFactory(name="Rising Water")
        ConditionStageFactory(condition=flood, stage_order=1, severity_threshold=1)
        second = ConditionStageFactory(condition=flood, stage_order=2, severity_threshold=2)
        ConditionStageOnEntry.objects.create(stage=second, condition=self.drowning, severity=3)
        apply_condition(self.wren, flood, source_character=self.rook)
        self.unmask()
        return ConditionInstance.objects.get(target_id=self.wren.pk, condition=flood)

    def test_a_stage_reached_after_the_mask_is_off(self) -> None:
        flood = self.stage_that_floods()

        advance_condition_severity(flood, 1)

        self.assertStillTheStags()

    def test_a_stage_that_adds_to_water_nobody_laid(self) -> None:
        apply_condition(self.wren, self.drowning)
        flood = self.stage_that_floods()

        advance_condition_severity(flood, 1)

        self.assertStillTheStags()


@tag("regression")
class MaskedWeddingJourneyTests(_StagCase):
    """Regression for #5403. The Stag's wedding says nothing about who wears the Stag."""

    def setUp(self) -> None:
        super().setUp()
        CeremonyTypeFactory(key=CeremonyTypeKey.WEDDING, name="Wedding")
        UnionKindFactory(name="Marriage")
        being = WorshippedBeingFactory()
        WorshipDeclaration.objects.create(character_sheet=self.ash.sheet_data, public_being=being)
        self.bram = self.make_player("Bram", room=self.room)
        self.ceremony = open_ceremony(
            officiant_persona=self.ash.sheet_data.primary_persona,
            type_key=CeremonyTypeKey.WEDDING,
            honoree_faces=[self.stag, self.wren.sheet_data.primary_persona],
            location_profile=RoomProfile.objects.get_or_create(objectdb=self.room)[0],
        )
        for honoree in self.ceremony.honorees.all():
            offer = honoree.wedding_consent_offer
            account = self.account_of(honoree.honoree_sheet.character)
            respond_to_wedding_consent_offer(offer, account=account, accept=True)
        finish_ceremony(ceremony=self.ceremony)

    def read(self, character: ObjectDB, url: str) -> dict:
        return self.api(self.account_of(character)).get(url).json()

    def spouses(self, viewer, whose) -> int:
        tree = self.read(viewer, f"/api/roster/kin/tree/{whose.pk}/")
        return len(tree["unions"])

    def test_the_rite_names_the_faces_and_no_stranger_reads_a_marriage(self) -> None:
        seen = self.read(self.bram, f"/api/ceremonies/ceremonies/{self.ceremony.pk}/")
        self.assertEqual(sorted(row["honoree_name"] for row in seen["honorees"]), ["Stag", "Wren"])
        self.assertEqual(self.spouses(self.bram, self.rook), 0)
        self.assertEqual(self.spouses(self.bram, self.wren), 0)

    def test_the_couple_read_their_own_marriage(self) -> None:
        self.assertEqual(self.spouses(self.rook, self.rook), 1)
        self.assertEqual(self.spouses(self.wren, self.wren), 1)


@tag("regression")
class MaskedBetrothedWeddingJourneyTests(_StagCase):
    """Regression for #5403. A promised pair wed under a mask still read as promised."""

    def test_the_houses_read_the_promise_as_standing(self) -> None:
        CeremonyTypeFactory(key=CeremonyTypeKey.WEDDING, name="Wedding")
        UnionKindFactory(name="Marriage")
        WorshipDeclaration.objects.create(
            character_sheet=self.ash.sheet_data, public_being=WorshippedBeingFactory()
        )
        senior, leader = _house("Antler")
        junior, _ = _house("Guest")
        bride = KinspersonFactory(family=senior.family, sheet=self.rook_sheet)
        groom = KinspersonFactory(family=junior.family, sheet=self.wren.sheet_data)
        FamilyMembership.objects.create(
            kinsperson=bride,
            family=senior.family,
            basis=MembershipBasis.BORN,
            started_at="2020-01-01T00:00:00Z",
        )
        propose_betrothal(
            proposer=leader,
            kinsperson_a=bride,
            kinsperson_b=groom,
            senior_house=senior,
            junior_house=junior,
        )
        bram = self.make_player("Bram", room=self.room)
        url = f"/api/societies/organizations/{senior.pk}/dossier/"
        promised = self.api(self.account_of(bram)).get(url).json()
        listed = self.telnet(bram, "pact list")
        ceremony = open_ceremony(
            officiant_persona=self.ash.sheet_data.primary_persona,
            type_key=CeremonyTypeKey.WEDDING,
            honoree_faces=[self.stag, self.wren.sheet_data.primary_persona],
            location_profile=RoomProfile.objects.get_or_create(objectdb=self.room)[0],
        )
        for honoree in ceremony.honorees.all():
            account = self.account_of(honoree.honoree_sheet.character)
            respond_to_wedding_consent_offer(
                honoree.wedding_consent_offer, account=account, accept=True
            )
        finish_ceremony(ceremony=ceremony)

        after = self.api(self.account_of(bram)).get(url).json()
        self.assertEqual(after["betrothals"], promised["betrothals"])
        self.assertEqual(after["pacts"], [])
        self.assertEqual(self.telnet(bram, "pact list"), listed)
        own = self.api(self.account_of(self.rook)).get(url).json()
        self.assertEqual((own["betrothals"], len(own["pacts"])), ([], 1))


@tag("regression")
class MaskedFuneralJourneyTests(_StagCase):
    """Regression for #5403. A funeral for the Stag says nothing about who wears the Stag."""

    def test_a_dead_wearer_and_a_living_one_are_refused_alike(self) -> None:
        CeremonyTypeFactory(key=CeremonyTypeKey.FUNERAL, name="Funeral")
        WorshipDeclaration.objects.create(
            character_sheet=self.ash.sheet_data, public_being=WorshippedBeingFactory()
        )
        living = self.telnet(self.ash, "ceremony/funeral Stag")
        vitals = CharacterVitalsFactory(character_sheet=self.rook_sheet)
        vitals.life_state = CharacterLifeState.DEAD
        vitals.save()
        dead = self.telnet(self.ash, "ceremony/funeral Stag")

        self.assertIn("Stag still lives", living)
        self.assertEqual(dead, living)
        self.assertFalse(Ceremony.objects.exists())


def _give(holder, name: str) -> None:
    """An item called ``name`` in ``holder``'s hands."""
    obj = ObjectDBFactory(db_key=name, db_typeclass_path="typeclasses.objects.Object")
    obj.db_location = holder
    obj.save(update_fields=["db_location"])
    ItemInstanceFactory(
        template=ItemTemplateFactory(name=name),
        game_object=obj,
        holder_character_sheet=holder.sheet_data,
    )
    holder.carried_items.invalidate()


@tag("regression")
class OneFacesPosesJourneyTests(_StagCase):
    """Regression for #5403. A name lists and endorses only the poses that face made."""

    def setUp(self) -> None:
        super().setUp()
        self.scene = SceneFactory(room=self.room)
        for player in (self.wren, self.rook):
            SceneParticipationFactory(scene=self.scene, account=self.account_of(player))
        self.sorrow = ResonanceFactory(name="Sorrow")
        CharacterResonanceFactory(character_sheet=self.rook_sheet, resonance=self.sorrow)
        self.bare()
        self.telnet(self.rook, "pose waves barefaced.")
        self.wear_the_stag()
        self.telnet(self.rook, "pose nods antlered.")

    def bare(self) -> None:
        own = self.rook_sheet.primary_persona
        self.web(self.rook, "set_active_persona", persona_id=own.pk)

    def wear_the_stag(self) -> None:
        self.web(self.rook, "set_active_persona", persona_id=self.stag.pk)

    def test_the_masks_name_reaches_only_the_masks_poses(self) -> None:
        listed = self.told("endorse poses Stag")
        self.assertIn("#1: nods antlered.", listed)
        self.assertNotIn("barefaced", listed)
        self.assertNotIn("#2", listed)
        self.assertNotIn("Rook", listed)

        self.assertEqual(
            self.told("endorse pose Stag resonance=Sorrow"),
            "You endorse Stag's pose #1 with Sorrow. It pays only if Stag accepts.",
        )
        self.assertEqual(
            self.told("endorse withdraw Stag"),
            "You withdraw your Sorrow endorsement of Stag's pose #1.",
        )
        self.assertEqual(
            self.told("react favorite Stag pose=2"), "No visible pose #2 from Stag. Available: #1"
        )

    def test_the_real_name_reaches_only_the_bare_faces_poses(self) -> None:
        self.bare()
        listed = self.told("endorse poses Rook")
        self.assertIn("#1: waves barefaced.", listed)
        self.assertNotIn("antlered", listed)
        self.assertNotIn("Stag", listed)

        self.assertEqual(
            self.told("endorse pose Rook pose=2 resonance=Sorrow"),
            "No visible pose #2 from Rook. Available: #1",
        )
        self.assertEqual(
            self.told("endorse pose Rook resonance=Sorrow"),
            "You endorse Rook's pose #1 with Sorrow. It pays only if Rook accepts.",
        )

    def test_the_bare_faces_entrance_is_not_endorsed_under_the_mask(self) -> None:
        InteractionFactory(
            scene=self.scene, persona=self.rook_sheet.primary_persona, pose_kind=PoseKind.ENTRY
        )
        self.assertEqual(
            self.told("endorse entry Stag resonance=Sorrow"),
            "Endorsee has no entry pose in this scene",
        )

    def test_a_pick_made_under_a_mask_is_not_answered_by_the_real_name(self) -> None:
        self.telnet(self.wren, "persona mask Owl")
        self.told("endorse pose Stag resonance=Sorrow")
        self.telnet(self.wren, "persona Wren")

        answered = strip_ansi(self.telnet(self.rook, "endorse accept Wren pose=1"))

        self.assertEqual(answered, "Wren has no proposal waiting on that pose of yours.")
        self.assertTrue(PoseEndorsement.objects.filter(awaiting_acceptance=True).exists())


@tag("regression")
class CovenantByAFaceJourneyTests(_StagCase):
    """Regression for #5403. A covenant verb acts only on the vow the named face swore."""

    def setUp(self) -> None:
        super().setUp()
        banner = CovenantFactory(
            name="Iron Banner",
            covenant_type=CovenantType.BATTLE,
            battle_binding=BattleBinding.STANDING,
        )
        role = CovenantRoleFactory(covenant_type=CovenantType.BATTLE)
        CharacterCovenantRoleFactory(
            character_sheet=self.wren.sheet_data,
            covenant=banner,
            covenant_role=role,
            rank=CovenantManagerRankFactory(covenant=banner, name="Commander", tier=1),
        )
        self.soldier = CovenantRankFactory(covenant=banner, name="Soldier", tier=3)
        self.veteran = CovenantRankFactory(covenant=banner, name="Veteran", tier=2)
        self.vow = CharacterCovenantRoleFactory(
            character_sheet=self.rook_sheet,
            covenant=banner,
            covenant_role=role,
            rank=self.soldier,
        )

    def vow_row(self) -> tuple[int, bool]:
        rank_id, left_at = CharacterCovenantRole.objects.filter(pk=self.vow.pk).values_list(
            "rank_id", "left_at"
        )[0]
        return rank_id, left_at is None

    def test_the_mask_is_not_a_member_for_rank_kick_or_transfer(self) -> None:
        for line in (
            "covenant rank Stag=Veteran",
            "covenant kick Stag",
            "covenant transfer Stag",
        ):
            self.assertEqual(self.told(line), "'Stag' not found.", line)
        self.assertEqual(self.vow_row(), (self.soldier.pk, True))
        self.assertNotIn("Rook", strip_ansi(self.said(self.wren) + self.said(self.ash)))

    def test_the_face_that_swore_is_ranked_by_its_name(self) -> None:
        self.web(self.rook, "set_active_persona", persona_id=self.rook_sheet.primary_persona.pk)
        self.assertEqual(self.told("covenant rank Rook=Veteran"), "Rank assigned.")
        self.assertEqual(self.vow_row(), (self.veteran.pk, True))


@tag("regression")
class RecordsTypedAtTheMaskJourneyTests(_StagCase):
    """Regression for #5403. A record made by naming the Stag is the Stag's."""

    def test_an_introduction_goes_to_the_face_that_was_named(self) -> None:
        owner = active_persona_for_sheet(self.wren.sheet_data)
        NPCAssetFactory(promoter_persona=owner, asset_persona=PersonaFactory(name="Fingers"))
        self.told("asset introduce Fingers=Stag")
        introduced = NPCAsset.objects.exclude(promoter_persona=owner).get()
        self.assertEqual(introduced.promoter_persona_id, self.stag.pk)

    def test_a_planted_lie_is_about_the_face_that_was_named(self) -> None:
        RoomProfile.objects.get_or_create(objectdb=self.room)
        NPCAssetFactory(
            promoter_persona=self.ash.sheet_data.primary_persona,
            asset_persona=PersonaFactory(name="Magpie"),
        )
        self.telnet(self.ash, "network post Magpie")
        post = ListenerPost.objects.get()
        post.flipped_controller = self.wren.sheet_data.primary_persona
        post.save(update_fields=["flipped_controller"])

        told = self.told(f"network plant {post.pk} about Stag = The Stag sold the key.")

        self.assertIn("The lie is seeded.", told)
        secret = ListenerPost.objects.get(pk=post.pk).pending_plant.target_secret
        self.assertEqual(secret.subject_persona_id, self.stag.pk)
