"""Per-viewer persona display resolution (#1109): sdesc, discovery reveal, self-ownership."""

from django.db import connection
from django.test import TestCase, tag
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from rest_framework.test import APITestCase

from evennia_extensions.factories import AccountFactory
from evennia_extensions.models import PlayerData
from world.character_sheets.models import Gender, Pronouns
from world.forms.factories import CharacterFormFactory, CharacterFormStateFactory
from world.forms.models import DetailsBox, FormType
from world.forms.services.appearance import face_kinds
from world.magic.services.perks import persona_pronouns
from world.roster.factories import RosterEntryFactory, RosterTenureFactory
from world.roster.services.selection import set_selected_entry
from world.scenes.constants import InteractionMode, ScenePrivacyMode
from world.scenes.factories import (
    InteractionFactory,
    PersonaDiscoveryFactory,
    PersonaFactory,
    SceneFactory,
)
from world.scenes.persona_display import compose_sdesc


def _gender(key):
    return Gender.objects.get_or_create(key=key, defaults={"display_name": key.title()})[0]


def _played_character(account, *, gender_key="male", selected=True):
    """A character the account plays and, by default, is on (its durable selection).

    The reveal rule's viewer is the selected character (#4413), the way login and ``@ic``
    leave it; ``selected=False`` adds a second character the account is not on.
    """
    roster_entry = RosterEntryFactory()
    player_data, _ = PlayerData.objects.get_or_create(account=account)
    RosterTenureFactory(player_data=player_data, roster_entry=roster_entry)
    sheet = roster_entry.character_sheet
    sheet.gender = _gender(gender_key)
    sheet.save(update_fields=["gender"])
    if selected:
        set_selected_entry(player_data, roster_entry)
    return roster_entry


def _claim_gender(mask, key):
    """The gender the mask presents (#5403); a mask that claims none reads "person"."""
    DetailsBox.objects.update_or_create(persona=mask, defaults={"shown_gender": _gender(key)})


class ComposeSdescTests(TestCase):
    def test_gender_noun_mapping(self) -> None:
        roster_entry = RosterEntryFactory()
        sheet = roster_entry.character_sheet
        mask = PersonaFactory(character_sheet=sheet, is_fake_name=True, name="stag mask")

        sheet.gender = _gender("male")
        sheet.save(update_fields=["gender"])
        assert compose_sdesc(mask) == "a person wearing a stag mask"

        _claim_gender(mask, "male")
        assert compose_sdesc(mask) == "a man wearing a stag mask"

        _claim_gender(mask, "female")
        assert compose_sdesc(mask) == "a woman wearing a stag mask"

        _claim_gender(mask, "nonbinary")
        assert compose_sdesc(mask) == "a person wearing a stag mask"


class PersonaDisplayApiTests(APITestCase):
    def _persona_name(self, response, interaction_pk):
        for row in response.data["results"]:
            if row["id"] == interaction_pk:
                return row["persona"]["name"]
        return None

    def _public_pose_by(self, persona):
        scene = SceneFactory(privacy_mode=ScenePrivacyMode.PUBLIC)
        return InteractionFactory(persona=persona, mode=InteractionMode.POSE, scene=scene)

    def test_non_owner_sees_an_anonymous_face_as_an_sdesc(self) -> None:
        owner = AccountFactory()
        roster_entry = _played_character(owner, gender_key="male")
        mask = PersonaFactory(
            character_sheet=roster_entry.character_sheet, is_fake_name=True, name="stag mask"
        )
        _claim_gender(mask, "male")
        pose = self._public_pose_by(mask)

        viewer = AccountFactory()
        _played_character(viewer)
        self.client.force_authenticate(user=viewer)
        response = self.client.get(reverse("interaction-list"))
        assert self._persona_name(response, pose.pk) == "a man wearing a stag mask"

    def test_owner_is_never_restricted_from_their_own_face(self) -> None:
        owner = AccountFactory()
        roster_entry = _played_character(owner)
        mask = PersonaFactory(
            character_sheet=roster_entry.character_sheet, is_fake_name=True, name="stag mask"
        )
        pose = self._public_pose_by(mask)

        self.client.force_authenticate(user=owner)
        response = self.client.get(reverse("interaction-list"))
        # The owning player sees the real persona name, never the anonymized sdesc.
        assert self._persona_name(response, pose.pk) == "stag mask"

    def test_a_viewer_who_discovered_the_link_sees_the_reveal(self) -> None:
        owner = AccountFactory()
        roster_entry = _played_character(owner)
        sheet = roster_entry.character_sheet
        mask = PersonaFactory(character_sheet=sheet, is_fake_name=True, name="stag mask")
        pose = self._public_pose_by(mask)

        viewer = AccountFactory()
        viewer_entry = _played_character(viewer)
        PersonaDiscoveryFactory(
            persona=mask,
            linked_to=sheet.primary_persona,
            discovered_by=viewer_entry.character_sheet,
        )

        self.client.force_authenticate(user=viewer)
        response = self.client.get(reverse("interaction-list"))
        assert self._persona_name(response, pose.pk) == (
            f"stag mask ({sheet.primary_persona.name})"
        )

    def test_a_discovery_belongs_to_the_character_who_made_it_not_the_account(self) -> None:
        """On Hobb, a player meets the stranger Maud unmasked (#4413): the reveal is the
        active character's, a reminder that Hobb does not know."""
        owner = AccountFactory()
        sheet = _played_character(owner).character_sheet
        mask = PersonaFactory(character_sheet=sheet, is_fake_name=True, name="stag mask")
        _claim_gender(mask, "male")
        pose = self._public_pose_by(mask)

        player = AccountFactory()
        _played_character(player)  # Hobb, the one the player is on
        maud = _played_character(player, selected=False)
        PersonaDiscoveryFactory(
            persona=mask, linked_to=sheet.primary_persona, discovered_by=maud.character_sheet
        )

        self.client.force_authenticate(user=player)
        response = self.client.get(reverse("interaction-list"))
        assert self._persona_name(response, pose.pk) == "a man wearing a stag mask"

        set_selected_entry(PlayerData.objects.get(account=player), maud)
        response = self.client.get(reverse("interaction-list"))
        assert self._persona_name(response, pose.pk) == f"stag mask ({sheet.primary_persona.name})"

    def test_your_other_character_s_face_is_a_stranger_s_while_you_play_this_one(self) -> None:
        player = AccountFactory()
        _played_character(player)  # Hobb, the one the player is on
        maud = _played_character(player, selected=False, gender_key="female")
        mask = PersonaFactory(
            character_sheet=maud.character_sheet, is_fake_name=True, name="stag mask"
        )
        _claim_gender(mask, "female")
        pose = self._public_pose_by(mask)

        self.client.force_authenticate(user=player)
        response = self.client.get(reverse("interaction-list"))
        assert self._persona_name(response, pose.pk) == "a woman wearing a stag mask"

        set_selected_entry(PlayerData.objects.get(account=player), maud)
        response = self.client.get(reverse("interaction-list"))
        assert self._persona_name(response, pose.pk) == "stag mask"

    def test_a_named_public_face_renders_by_name_to_everyone(self) -> None:
        owner = AccountFactory()
        roster_entry = _played_character(owner)
        named = roster_entry.character_sheet.primary_persona  # not fake
        pose = self._public_pose_by(named)

        viewer = AccountFactory()
        _played_character(viewer)
        self.client.force_authenticate(user=viewer)
        response = self.client.get(reverse("interaction-list"))
        assert self._persona_name(response, pose.pk) == named.name

    def test_display_resolution_is_batched_not_n_plus_one(self) -> None:
        """The per-viewer resolution adds ONE discovery query for the whole page, and reads the
        gender each mask presents in one query, never per anonymous persona."""
        viewer = AccountFactory()
        _played_character(viewer)
        for i in range(8):
            owner = AccountFactory()
            entry = _played_character(owner)
            mask = PersonaFactory(
                character_sheet=entry.character_sheet, is_fake_name=True, name=f"mask {i}"
            )
            self._public_pose_by(mask)

        self.client.force_authenticate(user=viewer)
        with CaptureQueriesContext(connection) as ctx:
            response = self.client.get(reverse("interaction-list"))
        assert response.status_code == 200

        sql = [q["sql"].lower() for q in ctx.captured_queries]
        discovery_queries = [s for s in sql if "personadiscovery" in s]
        # Table name derived (not hardcoded): a stale string here would go
        # silently vacuous (never matching any real table) rather than catching
        # a per-row N+1 — see #2906.
        gender_table = Gender._meta.db_table.lower()
        gender_queries = [s for s in sql if gender_table in s]
        # One discovery query and one details box query for all 8 masks; neither grows per
        # anonymous persona (8 masks must not mean 8 of either).
        assert len(discovery_queries) <= 1, f"discovery not batched: {len(discovery_queries)}"
        assert len(gender_queries) <= 1, f"gender resolved per-row (N+1): {len(gender_queries)}"


@tag("regression")
class KitOnlyOnTheWornFaceTests(TestCase):
    """Regression for #5403. A worn kit disguise laid over every face asked about.

    Every earlier mask in a scene log changed its noun the moment a kit went on, which also
    linked the masks to each other.
    """

    def test_a_kit_changes_only_the_face_worn_now(self) -> None:
        sheet = RosterEntryFactory().character_sheet
        earlier = PersonaFactory(character_sheet=sheet, is_fake_name=True, name="stag mask")
        worn = PersonaFactory(character_sheet=sheet, is_fake_name=True, name="owl mask")
        _claim_gender(earlier, "male")
        _claim_gender(worn, "male")
        sheet.active_persona = worn
        sheet.save(update_fields=["active_persona"])
        kit = CharacterFormFactory(character=sheet, form_type=FormType.DISGUISE)
        CharacterFormStateFactory(character=sheet, active_fake_overlay=kit)
        pronouns = Pronouns.objects.create(
            key="kit", display_name="Kit", subject="ze", object="zir", possessive="zirs"
        )
        DetailsBox.objects.create(
            disguise_form=kit, shown_gender=_gender("female"), shown_pronouns=pronouns
        )
        primary = sheet.primary_persona

        assert compose_sdesc(earlier) == "a man wearing a stag mask"
        assert compose_sdesc(worn) == "a woman wearing an owl mask"
        assert persona_pronouns(earlier)["subject"] == "they"
        assert persona_pronouns(worn)["subject"] == "ze"
        assert persona_pronouns(primary)["subject"] != "ze"
        assert face_kinds([primary])[primary.pk].gender == sheet.gender
