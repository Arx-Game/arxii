"""Journeys for a disguise's own face (#4889, #4033).

Ysmay's character wears an owl mask. A stranger, Hobb, in the same room:

- reads the mask's own description in ``look`` and on the sheet, never her real one, until
  he sees through the mask;
- sees the mask's portrait (a private copy of a picture she picked, or a new upload), or one
  placeholder when it has none, and never the real face;
- finds nothing in any payload, URL or storage path that ties the mask to her or her player.

Expected values come from the spec and its rulings: the one upload limit holds for a pick and
an upload alike, only her own pictures can be picked, and she can write only her own faces.
Cloudinary is the one thing doubled; its replies carry the sizes the spec's caps are measured
against. The two-uploads-at-once lock needs Postgres row locks and is proved by hand.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import PropertyMock, patch

import cloudinary
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import tag
from django.urls import reverse
from evennia.utils.ansi import strip_ansi

from evennia_extensions.factories import AccountFactory, MediaFactory, RoomProfileFactory
from evennia_extensions.models import Media
from integration_tests.harness import AdminJourneyCase, JourneyCase
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.types import LifecycleState
from world.checks.test_helpers import SeededLevelLadderMixin
from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
)
from world.conditions.capability_content import AT_WILL_SHIFTING
from world.conditions.factories import CapabilityTypeFactory
from world.conditions.thumbnail_services import BUILTIN_FACE_PLACEHOLDER_URL
from world.forms.factories import (
    ActiveAlternateSelfFactory,
    AlternateSelfFactory,
    CharacterFormFactory,
    CharacterFormStateFactory,
)
from world.forms.models import ConcealmentLevel, DisguiseKind, FormType
from world.forms.services import apply_disguise, remove_disguise
from world.gm.constants import GMLevel
from world.gm.factories import GMProfileFactory, seed_default_gm_level_caps
from world.items.factories import EquippedItemFactory
from world.mechanics.factories import ModifierCategoryFactory, ModifierSourceFactory
from world.mechanics.models import CharacterModifier, ModifierTarget
from world.roster.factories import TenureMediaFactory
from world.roster.models import RosterEntry
from world.roster.services.gallery import look_url, media_usage, set_look, wear_look
from world.roster.services.gallery_services import media_bytes_used
from world.scenes.constants import PersonaType
from world.scenes.factories import PersonaFactory, SceneFactory, SceneParticipationFactory
from world.scenes.models import (
    FacePlaceholderConfig,
    Persona,
    Scene,
    get_face_placeholder_config,
)
from world.scenes.services import record_persona_discovery

SET_DESCRIPTION = "/api/personas/set-description/"
SET_PORTRAIT = "/api/personas/set-portrait/"
CHOICES = "/api/personas/portrait-choices/"
REAL_DESCRIPTION = "Tall, with a scar through one brow."
MASK_DESCRIPTION = "Slim and straight-backed, in a grey wool cloak pinned with a bronze leaf."
NOT_YOURS = "That is not one of your identities."
QUOTA_MESSAGE = "This upload would exceed your media quota."
FILE_MESSAGE = "This file is larger than the per-file limit."
MIB = 1024 * 1024


class CloudinaryDouble:
    """Stands in for ``cloudinary.uploader``: reports the size of what it was handed."""

    def __init__(self, *, remote_sizes: dict[str, int] | None = None) -> None:
        self.remote_sizes = remote_sizes or {}
        self.calls: list[dict[str, Any]] = []
        self.destroyed: list[str] = []

    def upload(self, file: object, **kwargs: Any) -> dict[str, Any]:
        size = file.size if hasattr(file, "size") else self.remote_sizes.get(str(file), 1000)
        self.calls.append({"file": file, **kwargs})
        public_id = kwargs["public_id"]
        return {
            "public_id": public_id,
            "secure_url": (
                f"https://res.cloudinary.com/test/image/upload/v17000{len(self.calls):05d}"
                f"/{public_id}.png"
            ),
            "bytes": size,
            "width": 800,
            "height": 1000,
        }

    def destroy(self, public_id: str) -> dict[str, str]:
        self.destroyed.append(public_id)
        return {"result": "ok"}


class DisguiseFaceCase(SeededLevelLadderMixin, JourneyCase):
    """Ysmay's owl mask, Hobb who looks at her, and a doubled Cloudinary."""

    def setUp(self) -> None:
        super().setUp()
        # Cloudinary has a cloud name, as on a configured server; the upload calls are doubled.
        cloud_name = patch.object(cloudinary.config(), "cloud_name", "test_cloud")
        cloud_name.start()
        self.addCleanup(cloud_name.stop)
        self.lantern = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.lantern)
        self.hobb = self.make_player("Hobb", room=self.lantern)
        self.sheet = self.ysmay.sheet_data
        self.sheet.additional_desc = REAL_DESCRIPTION
        self.sheet.save(update_fields=["additional_desc"])
        self.player = self.account_of(self.ysmay).player_data
        self.telnet(self.ysmay, "persona mask Owl Mask")
        self.mask = Persona.objects.get(character_sheet=self.sheet, name="Owl Mask")
        self.cloudinary = CloudinaryDouble()
        self.start_double(self.cloudinary)

    def start_double(self, double: CloudinaryDouble) -> None:
        for name, replacement in (("upload", double.upload), ("destroy", double.destroy)):
            patcher = patch(f"cloudinary.uploader.{name}", side_effect=replacement)
            patcher.start()
            self.addCleanup(patcher.stop)

    def ysmay_api(self) -> Any:
        return self.api(self.account_of(self.ysmay))

    def hobb_api(self) -> Any:
        return self.api(self.account_of(self.hobb))

    def her_picture(self, *, size: int = 1000, **kwargs: Any) -> Media:
        """A picture in her own gallery, stored under her player's folder."""
        account_pk = self.account_of(self.ysmay).pk
        return MediaFactory(
            player_data=self.player,
            cloudinary_public_id=f"player_{account_pk}/abc{size}",
            file_size_bytes=size,
            **kwargs,
        )

    def hobb_reads_sheet(self) -> dict[str, Any]:
        response = self.hobb_api().get(f"/api/character-sheets/{self.sheet.pk}/")
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def hobb_looks(self) -> str:
        return strip_ansi(self.telnet(self.hobb, "look Owl Mask"))

    def start_scene(self) -> None:
        self.telnet(self.ysmay, "scene start")

    def feed_pictures(self) -> tuple[set[str], Any]:
        """The portrait each pose in the scene carries for Hobb, and the whole payload."""
        scene = Scene.objects.get()
        feed = self.hobb_api().get(f"/api/interactions/?scene={scene.pk}").json()
        rows = feed["results"] if isinstance(feed, dict) else feed
        return {row["persona"]["thumbnail_url"] for row in rows}, feed

    def give_her_a_real_look(self) -> str:
        """The look her real face wears; returns its URL as every surface shows it."""
        entry = self.sheet.roster_entry
        link = TenureMediaFactory(
            tenure=entry.current_tenure,
            media=MediaFactory(
                player_data=self.player, cloudinary_public_id="real_look", width=1000, height=1500
            ),
        )
        set_look(link, x=0, y=0, width=400, mood=None)
        wear_look(entry, link)
        return look_url(link) or ""


class ThePortraitsOwnRows(DisguiseFaceCase):
    """What the writes store, and what Hobb can read of it."""

    def pick(self, media: Media, persona: Persona | None = None) -> Any:
        return self.ysmay_api().post(
            SET_PORTRAIT,
            {"persona_id": (persona or self.mask).pk, "media_id": media.pk},
            format="json",
        )

    def test_a_picked_portrait_is_a_private_copy_that_counts_against_her_storage(self) -> None:
        original = self.her_picture(size=3 * MIB)
        self.cloudinary.remote_sizes[original.cloudinary_url] = 3 * MIB
        before = media_bytes_used(self.player)

        response = self.pick(original)

        self.assertEqual(response.status_code, 200, response.content)
        self.mask.refresh_from_db()
        copy = self.mask.thumbnail
        self.assertNotEqual(copy.pk, original.pk)
        self.assertEqual(self.mask.thumbnail_url, copy.cloudinary_url)
        self.assertEqual(copy.player_data, self.player)
        self.assertEqual((copy.title, copy.description, copy.created_by), ("", "", None))
        self.assertEqual(media_bytes_used(self.player), before + 3 * MIB)
        # The copy is a new file in the opaque folder: nothing in its path is hers.
        self.assertTrue(copy.cloudinary_public_id.startswith("faces/"), copy.cloudinary_public_id)
        for folder in ("player_", "char_"):
            self.assertNotIn(folder, copy.cloudinary_url)
        self.assertNotEqual(copy.cloudinary_url, original.cloudinary_url)
        self.assertEqual(self.cloudinary.calls[0]["file"], original.cloudinary_url)

    def test_hobb_meets_the_mask_portrait_in_the_feed_and_her_roster_page_does_not_change(
        self,
    ) -> None:
        real_url = self.give_her_a_real_look()
        self.sheet.current_residence = RoomProfileFactory(objectdb=self.lantern)
        self.sheet.save(update_fields=["current_residence"])
        original = self.her_picture()
        self.start_scene()
        self.assertEqual(self.pick(original).status_code, 200)
        self.telnet(self.ysmay, "pose sets a coin on the stall.")
        copy_url = Persona.objects.get(pk=self.mask.pk).thumbnail.cloudinary_url

        sheet = self.hobb_reads_sheet()
        poses, feed = self.feed_pictures()

        self.assertEqual(sheet["profile_picture"], real_url)
        self.assertEqual(sheet["current_residence"]["name"], "The Lantern")
        self.assertNotIn(copy_url, str(sheet))
        self.assertNotIn("Owl Mask", str(sheet))
        self.assertIn(copy_url, poses)
        # Nothing in the feed carries her real look, the original, or a media id of hers.
        for forbidden in (real_url, original.cloudinary_url, f"player_{self.player.account_id}"):
            self.assertNotIn(forbidden, str(feed))
        self.assertNotIn("media_id", str(feed))
        # Taking the mask off changes nothing on the page.
        self.telnet(self.ysmay, "persona Ysmay")
        self.assertEqual(self.hobb_reads_sheet(), sheet)

    def test_an_uploaded_portrait_lands_in_the_opaque_folder_and_raises_her_storage(self) -> None:
        before = media_usage(self.player).used_bytes
        image = SimpleUploadedFile("owl.png", b"x" * 2048, content_type="image/png")

        response = self.ysmay_api().post(
            SET_PORTRAIT, {"persona_id": self.mask.pk, "image_file": image}, format="multipart"
        )

        self.assertEqual(response.status_code, 200, response.content)
        self.mask.refresh_from_db()
        self.assertTrue(self.mask.thumbnail.cloudinary_public_id.startswith("faces/"))
        self.assertEqual(self.cloudinary.calls[0]["folder"], "faces")
        self.assertEqual(media_usage(self.player).used_bytes, before + 2048)
        self.assertEqual(self.mask.thumbnail.media_type, "portrait")

    def test_a_replaced_copy_is_deleted_and_a_removed_portrait_returns_the_placeholder(
        self,
    ) -> None:
        picked = self.pick(self.her_picture(size=500))
        self.assertEqual(picked.status_code, 200)
        self.assertTrue(picked.json()["has_portrait"])
        first = Persona.objects.get(pk=self.mask.pk).thumbnail
        self.assertEqual(self.pick(self.her_picture(size=700)).status_code, 200)
        self.assertFalse(Media.objects.filter(pk=first.pk).exists())
        self.assertIn(first.cloudinary_public_id, self.cloudinary.destroyed)

        cleared = self.ysmay_api().post(
            SET_PORTRAIT, {"persona_id": self.mask.pk, "clear": True}, format="json"
        )
        self.assertEqual(cleared.status_code, 200, cleared.content)
        self.assertFalse(cleared.json()["has_portrait"])
        self.mask.refresh_from_db()
        self.assertEqual((self.mask.thumbnail, self.mask.thumbnail_url), (None, ""))

    def test_a_staff_picture_she_replaces_is_never_deleted(self) -> None:
        staff_art = MediaFactory(player_data=None, slug="owl-art", cloudinary_public_id="art/owl")
        self.mask.thumbnail = staff_art
        self.mask.save(update_fields=["thumbnail"])

        self.assertEqual(self.pick(self.her_picture()).status_code, 200)

        self.assertTrue(Media.objects.filter(pk=staff_art.pk).exists())
        self.assertEqual(self.cloudinary.destroyed, [])


class TheUploadLimitHolds(DisguiseFaceCase):
    """A pick and an upload both go through the one limit; a refusal stores nothing.

    Two uploads at once need Postgres row locks to be proved, which is done by hand.
    """

    def make_nearly_full(self, free_bytes: int) -> None:
        self.player.media_quota_bytes = media_bytes_used(self.player) + free_bytes
        self.player.save(update_fields=["media_quota_bytes"])

    def assert_nothing_stored(self, refused: Any, message: str) -> None:
        self.assertEqual(refused.status_code, 400, refused.content)
        self.assertIn(message, str(refused.json()))
        self.mask.refresh_from_db()
        self.assertIsNone(self.mask.thumbnail)

    def test_a_pick_and_an_upload_that_pass_the_quota_are_refused_with_the_gallerys_words(
        self,
    ) -> None:
        big = self.her_picture(size=5 * MIB)
        self.make_nearly_full(MIB)
        stored = Media.objects.count()

        picked = self.ysmay_api().post(
            SET_PORTRAIT, {"persona_id": self.mask.pk, "media_id": big.pk}, format="json"
        )
        image = SimpleUploadedFile("owl.png", b"x" * (2 * MIB), content_type="image/png")
        uploaded = self.ysmay_api().post(
            SET_PORTRAIT, {"persona_id": self.mask.pk, "image_file": image}, format="multipart"
        )

        self.assert_nothing_stored(picked, QUOTA_MESSAGE)
        self.assert_nothing_stored(uploaded, QUOTA_MESSAGE)
        self.assertEqual(Media.objects.count(), stored)
        self.assertEqual(self.cloudinary.calls, [])

    def test_a_copy_that_comes_back_bigger_than_its_source_is_refused_and_destroyed(self) -> None:
        source = self.her_picture(size=1000)
        self.cloudinary.remote_sizes[source.cloudinary_url] = 6 * MIB
        self.make_nearly_full(MIB)

        refused = self.ysmay_api().post(
            SET_PORTRAIT, {"persona_id": self.mask.pk, "media_id": source.pk}, format="json"
        )

        self.assert_nothing_stored(refused, QUOTA_MESSAGE)
        self.assertEqual(len(self.cloudinary.destroyed), 1)
        self.assertFalse(Media.objects.filter(cloudinary_public_id__startswith="faces/").exists())

    def test_a_file_over_the_per_file_limit_and_a_pdf_are_refused(self) -> None:
        huge = SimpleUploadedFile("owl.png", b"x" * (11 * MIB), content_type="image/png")
        refused = self.ysmay_api().post(
            SET_PORTRAIT, {"persona_id": self.mask.pk, "image_file": huge}, format="multipart"
        )
        self.assert_nothing_stored(refused, FILE_MESSAGE)

        pdf = SimpleUploadedFile("owl.pdf", b"%PDF", content_type="application/pdf")
        refused = self.ysmay_api().post(
            SET_PORTRAIT, {"persona_id": self.mask.pk, "image_file": pdf}, format="multipart"
        )
        self.assert_nothing_stored(refused, "pdf")
        self.assertEqual(self.cloudinary.calls, [])

    def test_a_gallery_picture_over_the_per_file_limit_is_refused_when_picked(self) -> None:
        """One per-file limit holds for a pick as for an upload, with the same words."""
        huge = self.her_picture(size=11 * MIB)
        stored = Media.objects.count()

        refused = self.ysmay_api().post(
            SET_PORTRAIT, {"persona_id": self.mask.pk, "media_id": huge.pk}, format="json"
        )

        self.assert_nothing_stored(refused, FILE_MESSAGE)
        self.assertEqual(Media.objects.count(), stored)
        self.assertEqual(self.cloudinary.calls, [])

    def test_a_portrait_is_replaced_when_the_new_copy_fits_once_the_old_one_goes(self) -> None:
        """The swap is judged on the total after it, not before it."""
        first = self.her_picture(size=700)
        self.cloudinary.remote_sizes[first.cloudinary_url] = 700
        self.assertEqual(
            self.ysmay_api()
            .post(SET_PORTRAIT, {"persona_id": self.mask.pk, "media_id": first.pk}, format="json")
            .status_code,
            200,
        )
        held = Persona.objects.get(pk=self.mask.pk).thumbnail
        fits = self.her_picture(size=650)
        too_big = self.her_picture(size=5000)
        for picture in (fits, too_big):
            self.cloudinary.remote_sizes[picture.cloudinary_url] = picture.file_size_bytes
        self.make_nearly_full(100)

        swapped = self.ysmay_api().post(
            SET_PORTRAIT, {"persona_id": self.mask.pk, "media_id": fits.pk}, format="json"
        )
        self.assertEqual(swapped.status_code, 200, swapped.content)
        now_held = Persona.objects.get(pk=self.mask.pk).thumbnail
        self.assertNotEqual(now_held.pk, held.pk)
        self.assertFalse(Media.objects.filter(pk=held.pk).exists())

        refused = self.ysmay_api().post(
            SET_PORTRAIT, {"persona_id": self.mask.pk, "media_id": too_big.pk}, format="json"
        )
        self.assertEqual(refused.status_code, 400, refused.content)
        self.assertIn(QUOTA_MESSAGE, str(refused.json()))
        # A refused swap keeps the picture she has.
        self.assertEqual(Persona.objects.get(pk=self.mask.pk).thumbnail.pk, now_held.pk)
        self.assertTrue(Media.objects.filter(pk=now_held.pk).exists())

    def test_staff_are_exempt_from_the_limits_as_the_gallery_exempts_them(self) -> None:
        self.account_of(self.ysmay).is_staff = True
        self.account_of(self.ysmay).save(update_fields=["is_staff"])
        self.make_nearly_full(0)
        big = self.her_picture(size=5 * MIB)

        response = self.ysmay_api().post(
            SET_PORTRAIT, {"persona_id": self.mask.pk, "media_id": big.pk}, format="json"
        )

        self.assertEqual(response.status_code, 200, response.content)
        self.mask.refresh_from_db()
        self.assertIsNotNone(self.mask.thumbnail)


class OnlyHerOwnFacesAndPictures(DisguiseFaceCase):
    """Writes reach only her own masks, alternate selves and pictures, with one refusal."""

    def test_a_foreign_mask_an_unknown_one_and_her_true_face_are_refused_in_words(self) -> None:
        primary = self.sheet.primary_persona
        refusals = (
            (self.hobb_api(), self.mask.pk, NOT_YOURS),
            (self.hobb_api(), 999999, NOT_YOURS),
            (self.ysmay_api(), primary.pk, "Your true face"),
            (self.api(AccountFactory()), self.mask.pk, "playing a character"),
        )
        for client, persona_id, words in refusals:
            for path, body in (
                (SET_DESCRIPTION, {"description": "Mine now."}),
                (SET_PORTRAIT, {"clear": True}),
            ):
                with self.subTest(persona_id=persona_id, path=path, words=words):
                    response = client.post(path, {"persona_id": persona_id, **body}, format="json")
                    self.assertEqual(response.status_code, 400, response.content)
                    self.assertIn(words, str(response.json()))
        self.mask.refresh_from_db()
        self.assertEqual(self.mask.description, "")

    def test_a_picture_that_is_not_hers_is_refused_like_an_unknown_one(self) -> None:
        theirs = MediaFactory(player_data=self.account_of(self.hobb).player_data)
        responses = [
            self.ysmay_api().post(
                SET_PORTRAIT, {"persona_id": self.mask.pk, "media_id": media_id}, format="json"
            )
            for media_id in (theirs.pk, 999999)
        ]
        self.assertEqual([r.status_code for r in responses], [400, 400])
        self.assertEqual(responses[0].json(), responses[1].json())
        self.assertEqual(responses[0].json(), {"media_id": ["That is not one of your pictures."]})

    def test_the_picker_lists_only_her_plain_pictures_and_refuses_the_rest(self) -> None:
        nsfw = self.her_picture(is_nsfw=True)
        plain = self.her_picture(size=4321)
        MediaFactory(player_data=self.account_of(self.hobb).player_data)

        listed = self.ysmay_api().get(CHOICES)
        self.assertEqual(listed.status_code, 200, listed.content)
        self.assertEqual([row["id"] for row in listed.json()["results"]], [plain.pk])
        refused = self.ysmay_api().post(
            SET_PORTRAIT, {"persona_id": self.mask.pk, "media_id": nsfw.pk}, format="json"
        )
        self.assertEqual(refused.status_code, 400, refused.content)
        self.assertEqual(refused.json(), {"media_id": ["That is not one of your pictures."]})

    def test_a_character_who_cannot_act_cannot_edit_a_face(self) -> None:
        """The state gate a persona swap runs: dead, captured and the rest refuse edits too."""
        for state, words in (
            (LifecycleState.DEAD, "The dead have no further word to send."),
            (LifecycleState.CAPTURED, "captive"),
        ):
            self.sheet.lifecycle_state = state
            self.sheet.save(update_fields=["lifecycle_state"])
            for path, body in (
                (SET_DESCRIPTION, {"description": "Still me."}),
                (SET_PORTRAIT, {"clear": True}),
            ):
                with self.subTest(state=state, path=path):
                    response = self.ysmay_api().post(
                        path, {"persona_id": self.mask.pk, **body}, format="json"
                    )
                    self.assertEqual(response.status_code, 400, response.content)
                    self.assertIn(words, str(response.json()))
        self.mask.refresh_from_db()
        self.assertEqual(self.mask.description, "")

    def test_exactly_one_change_is_required_and_the_description_is_capped(self) -> None:
        one_change = "Choose a picture, upload one, or remove the portrait."
        both = self.ysmay_api().post(
            SET_PORTRAIT,
            {"persona_id": self.mask.pk, "clear": True, "media_id": self.her_picture().pk},
            format="json",
        )
        neither = self.ysmay_api().post(SET_PORTRAIT, {"persona_id": self.mask.pk}, format="json")
        long = self.ysmay_api().post(
            SET_DESCRIPTION, {"persona_id": self.mask.pk, "description": "a" * 4001}, format="json"
        )
        for refused, words in ((both, one_change), (neither, one_change), (long, "4000")):
            self.assertEqual(refused.status_code, 400, refused.content)
            self.assertIn(words, str(refused.json()))


class TheMasksOwnDescription(DisguiseFaceCase):
    """Her description replaces the real prose for a stranger who looks, never on her roster page.

    Seeing through the mask brings the real prose back to `look`.
    """

    def describe(self, text: str) -> Any:
        response = self.ysmay_api().post(
            SET_DESCRIPTION, {"persona_id": self.mask.pk, "description": text}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.content)
        return response

    def test_a_stranger_looking_reads_the_mask_and_the_roster_page_never_does(self) -> None:
        self.assertEqual(
            self.describe("Slim.%rGrey cloak.").json()["description"], "Slim.\nGrey cloak."
        )
        self.describe(MASK_DESCRIPTION)
        EquippedItemFactory(character=self.sheet)
        self.ysmay.equipped_items.invalidate()

        told = self.hobb_looks()
        self.assertIn(MASK_DESCRIPTION, told)
        self.assertNotIn("scar", told)
        # The worn items stay appended beneath the mask's own prose.
        self.assertLess(told.index(MASK_DESCRIPTION), told.index("Wearing"))
        sheet = self.hobb_reads_sheet()
        self.assertEqual(sheet["appearance"]["description"], REAL_DESCRIPTION)
        roster = self.hobb_api().get(f"/api/roster/entries/{self.sheet.roster_entry.pk}/")
        self.assertNotIn(MASK_DESCRIPTION, str(roster.content))
        # Her own look at herself still reads the real description.
        mine = strip_ansi(self.telnet(self.ysmay, "look me"))
        self.assertIn(REAL_DESCRIPTION, mine)
        self.assertNotIn(MASK_DESCRIPTION, mine)

    def test_a_mask_with_no_description_shows_nothing_and_a_blank_clears_one(self) -> None:
        self.assertNotIn("scar", self.hobb_looks())
        self.describe(MASK_DESCRIPTION)
        self.describe("")
        told = self.hobb_looks()
        self.assertNotIn(MASK_DESCRIPTION, told)
        self.assertNotIn("scar", told)

    def test_a_viewer_who_has_seen_through_the_mask_reads_the_real_description_again(self) -> None:
        self.describe(MASK_DESCRIPTION)
        record_persona_discovery(self.mask, self.sheet.primary_persona, self.hobb.sheet_data)

        told = self.hobb_looks()
        self.assertIn(REAL_DESCRIPTION, told)
        self.assertNotIn(MASK_DESCRIPTION, told)
        sheet = self.hobb_reads_sheet()
        self.assertEqual(sheet["appearance"]["description"], REAL_DESCRIPTION)

    @tag("regression")
    def test_a_kit_disguise_over_her_own_face_withholds_her_description_from_the_room(
        self,
    ) -> None:
        """Regression for #5403. A stranger still read her description under the kit."""
        self.telnet(self.ysmay, "persona Ysmay")
        true_form = CharacterFormFactory(character=self.sheet, form_type=FormType.TRUE)
        CharacterFormStateFactory(character=self.sheet, active_form=true_form)
        kit = CharacterFormFactory(character=self.sheet, form_type=FormType.DISGUISE)
        roster_url = f"/api/roster/entries/{self.sheet.roster_entry.pk}/"
        apply_disguise(
            self.ysmay, kit, kind=DisguiseKind.MUNDANE, concealment_level=ConcealmentLevel.FULL
        )

        for command in ("look Ysmay", "glance Ysmay"):
            self.assertNotIn("scar", strip_ansi(self.telnet(self.hobb, command)), command)
        # Her roster page and entry do not change: they are not the room.
        self.assertEqual(self.hobb_reads_sheet()["appearance"]["description"], REAL_DESCRIPTION)
        self.assertEqual(self.hobb_api().get(roster_url).json()["description"], REAL_DESCRIPTION)
        # She still reads it on herself.
        self.assertIn(REAL_DESCRIPTION, strip_ansi(self.telnet(self.ysmay, "look me")))

        remove_disguise(self.ysmay)

        self.assertIn(REAL_DESCRIPTION, strip_ansi(self.telnet(self.hobb, "look Ysmay")))


class TheFaceWithNoPortrait(DisguiseFaceCase):
    """One placeholder for every portraitless face, never a letter and never the real face."""

    def mask_row_picture(self) -> str:
        listed = self.ysmay_api().get(f"/api/personas/?character_sheet={self.sheet.pk}").json()
        return {row["name"]: row["thumbnail_media_url"] for row in listed["results"]}["Owl Mask"]

    def test_a_mask_with_no_portrait_shows_the_built_in_silhouette_until_staff_choose_one(
        self,
    ) -> None:
        real_url = self.give_her_a_real_look()
        self.assertEqual(self.mask_row_picture(), BUILTIN_FACE_PLACEHOLDER_URL)
        # Her roster page keeps her own look while the mask is worn.
        self.assertEqual(self.hobb_reads_sheet()["profile_picture"], real_url)
        # The address is the frontend's public file, sent to the built bundle's copy rather
        # than answered with the app shell.
        file_reply = self.api().get(BUILTIN_FACE_PLACEHOLDER_URL)
        self.assertEqual(file_reply.status_code, 301)
        self.assertEqual(file_reply["Location"], "/static/dist/placeholder-portrait.svg")

        art = MediaFactory(player_data=None, slug="silhouette", cloudinary_public_id="art/sil")
        config = get_face_placeholder_config()
        config.placeholder = art
        config.save()
        self.assertEqual(self.mask_row_picture(), art.cloudinary_url)

        art.delete()
        self.assertEqual(self.mask_row_picture(), BUILTIN_FACE_PLACEHOLDER_URL)
        self.assertEqual(FacePlaceholderConfig.objects.count(), 1)

    def test_the_pose_and_the_persona_list_read_the_same_silhouette(self) -> None:
        self.start_scene()
        self.telnet(self.ysmay, "pose waits.")
        poses, _feed = self.feed_pictures()
        self.assertEqual(poses, {BUILTIN_FACE_PLACEHOLDER_URL})
        listed = self.ysmay_api().get(f"/api/personas/?character_sheet={self.sheet.pk}").json()
        by_name = {row["name"]: row for row in listed["results"]}
        self.assertEqual(by_name["Owl Mask"]["thumbnail_url"], BUILTIN_FACE_PLACEHOLDER_URL)
        self.assertEqual(by_name["Owl Mask"]["thumbnail_media_url"], BUILTIN_FACE_PLACEHOLDER_URL)
        # The true face keeps the letter avatar the client draws for no picture.
        self.assertEqual(by_name["Ysmay"]["thumbnail_url"], "")


class TheRoomListFollowsTheWornMask(DisguiseFaceCase):
    """A room's states persist across commands, so the list must read the face worn now."""

    def hobb_room_row(self) -> dict[str, Any]:
        """Ysmay's row in the room frame Hobb's client is sent."""
        self.watch(self.hobb)
        with patch.object(type(self.hobb), "has_account", new_callable=PropertyMock) as has:
            has.return_value = True
            self.hobb.send_room_state()
        frames = [
            kwargs["room_state"][1]
            for _args, kwargs in self.mailbox(self.hobb).calls
            if "room_state" in kwargs
        ]
        self.assertTrue(frames, self.mailbox(self.hobb).calls)
        rows = frames[-1]["characters"] + frames[-1]["objects"]
        faces = {face.pk for face in self.ysmay.sheet_data.personas.all()}
        return next(row for row in rows if row["persona_id"] in faces)

    def test_the_room_frame_names_the_mask_now_worn_after_a_switch_back(self) -> None:
        masked = self.hobb_room_row()
        self.assertEqual(masked["persona_id"], self.mask.pk)
        self.assertEqual(masked["thumbnail_url"], BUILTIN_FACE_PLACEHOLDER_URL)

        self.telnet(self.ysmay, "persona Ysmay")

        barefaced = self.hobb_room_row()
        self.assertEqual(barefaced["persona_id"], self.sheet.primary_persona.pk)
        self.assertEqual(barefaced["name"], "Ysmay")


class AnAlternateSelfsPortrait(DisguiseFaceCase):
    """A form gets its own portrait; one with no picture never shows the real face."""

    def setUp(self) -> None:
        super().setUp()
        self.real_url = self.give_her_a_real_look()
        form_persona = PersonaFactory(
            character_sheet=self.sheet, name="Ashen Wolf", persona_type=PersonaType.ALTERNATE
        )
        self.with_persona = AlternateSelfFactory(
            character=self.sheet, display_name="Battle Form", persona=form_persona
        )
        self.bare = AlternateSelfFactory(character=self.sheet, display_name="Hollow Form")
        # Shifting at will is a capability she holds, as in the form-shifting journey.
        capability = CapabilityTypeFactory(name=AT_WILL_SHIFTING, innate_level_tenths=0)
        target = ModifierTarget.objects.create(
            name=f"capability_{capability.pk}",
            category=ModifierCategoryFactory(name="capability"),
            target_capability=capability,
        )
        CharacterModifier.objects.create(
            character=self.sheet, target=target, source=ModifierSourceFactory(), value=1
        )

    def set_portrait(self, alt_self: Any, **body: Any) -> Any:
        return self.ysmay_api().post(
            f"/api/forms/alternate-selves/{alt_self.pk}/set-portrait/", body, format="json"
        )

    def wear(self, alt_self: Any) -> None:
        shifted = self.ysmay_api().post(
            "/api/forms/alternate-selves/shift/", {"alternate_self_id": alt_self.pk}, format="json"
        )
        self.assertEqual(shifted.status_code, 200, shifted.content)
        self.sheet.refresh_from_db()

    def test_a_form_with_a_persona_sets_its_own_and_its_personas_picture(self) -> None:
        response = self.set_portrait(self.with_persona, media_id=self.her_picture().pk)

        self.assertEqual(response.status_code, 200, response.content)
        self.with_persona.refresh_from_db()
        persona = Persona.objects.get(pk=self.with_persona.persona_id)
        self.assertEqual(self.with_persona.thumbnail, persona.thumbnail)
        self.assertEqual(persona.thumbnail_url, self.with_persona.thumbnail.cloudinary_url)
        self.assertIn("/faces/", response.json()["thumbnail_url"])
        self.assertEqual(response.json()["persona_id"], persona.pk)

    def test_replacing_a_forms_portrait_twice_deletes_its_one_copy_once(self) -> None:
        """The form and its persona share one picture; replacing it must not delete it twice."""
        first_pick = self.set_portrait(self.with_persona, media_id=self.her_picture(size=5).pk)
        self.assertEqual(first_pick.status_code, 200)
        first = Persona.objects.get(pk=self.with_persona.persona_id).thumbnail

        again = self.set_portrait(self.with_persona, media_id=self.her_picture(size=6).pk)

        self.assertEqual(again.status_code, 200, again.content)
        self.assertFalse(Media.objects.filter(pk=first.pk).exists())
        self.assertEqual(self.cloudinary.destroyed, [first.cloudinary_public_id])

    def test_a_forms_picture_is_read_only_on_the_face_that_is_presented(self) -> None:
        """A hidden face of the same character must not read the form's picture too."""
        self.set_portrait(self.bare, media_id=self.her_picture().pk)
        self.bare.refresh_from_db()
        self.wear(self.bare)

        listed = self.ysmay_api().get(f"/api/personas/?character_sheet={self.sheet.pk}").json()
        by_name = {row["name"]: row["thumbnail_media_url"] for row in listed["results"]}

        self.assertEqual(by_name["Owl Mask"], self.bare.thumbnail.cloudinary_url)
        self.assertNotEqual(by_name["Ysmay"], self.bare.thumbnail.cloudinary_url)
        self.assertNotEqual(by_name["Ashen Wolf"], self.bare.thumbnail.cloudinary_url)

    def test_a_worn_form_with_no_persona_shows_its_picture_in_poses_never_the_real_face(
        self,
    ) -> None:
        self.set_portrait(self.bare, media_id=self.her_picture().pk)
        self.bare.refresh_from_db()
        # Her barefaced face is the one presented, with the real look copied onto it.
        self.sheet.primary_persona.thumbnail_url = self.real_url
        self.sheet.primary_persona.save(update_fields=["thumbnail_url"])
        self.telnet(self.ysmay, "persona Ysmay")
        self.start_scene()
        self.wear(self.bare)
        self.telnet(self.ysmay, "pose bares her teeth.")

        poses, feed = self.feed_pictures()

        self.assertEqual(poses, {self.bare.thumbnail.cloudinary_url})
        self.assertNotIn(self.real_url, str(feed))

    def test_a_player_character_in_a_worn_form_shows_its_picture_in_poses_and_never_a_letter(
        self,
    ) -> None:
        """A player character's true face holds no picture copy: her look is in her gallery."""
        self.assertEqual(self.sheet.primary_persona.thumbnail_url, "")
        self.set_portrait(self.bare, media_id=self.her_picture().pk)
        self.bare.refresh_from_db()
        self.telnet(self.ysmay, "persona Ysmay")
        self.start_scene()
        self.wear(self.bare)
        self.telnet(self.ysmay, "pose bares her teeth.")

        poses, feed = self.feed_pictures()

        self.assertEqual(poses, {self.bare.thumbnail.cloudinary_url})
        self.assertNotIn(self.real_url, str(feed))

    def test_a_form_tied_to_another_mask_keeps_its_picture_off_this_one(self) -> None:
        """Her worn form belongs to Ashen Wolf, so the barefaced face never reads its picture."""
        self.set_portrait(self.with_persona, media_id=self.her_picture().pk)
        self.with_persona.refresh_from_db()
        self.wear(self.with_persona)
        self.telnet(self.ysmay, "persona Ysmay")

        listed = self.ysmay_api().get(f"/api/personas/?character_sheet={self.sheet.pk}").json()
        by_name = {row["name"]: row["thumbnail_media_url"] for row in listed["results"]}
        sheet = self.hobb_reads_sheet()

        self.assertEqual(by_name["Ashen Wolf"], self.with_persona.thumbnail.cloudinary_url)
        self.assertNotEqual(by_name["Ysmay"], self.with_persona.thumbnail.cloudinary_url)
        self.assertEqual(sheet["profile_picture"], self.real_url)

    def test_a_worn_form_with_no_persona_shows_the_silhouette_then_her_pick_over_staffs(
        self,
    ) -> None:
        def listed() -> dict[str, str]:
            rows = self.ysmay_api().get(f"/api/personas/?character_sheet={self.sheet.pk}").json()
            return {row["name"]: row["thumbnail_media_url"] for row in rows["results"]}

        self.wear(self.bare)
        self.assertEqual(listed()["Owl Mask"], BUILTIN_FACE_PLACEHOLDER_URL)
        # Her roster page is not the room: it keeps her own look while a form is worn.
        sheet = self.hobb_reads_sheet()
        self.assertEqual(sheet["profile_picture"], self.real_url)
        # Her true face's own picture is the real one: it is skipped while a form is worn.
        primary = self.sheet.primary_persona
        primary.thumbnail = MediaFactory(player_data=self.player, cloudinary_public_id="real_face")
        primary.save(update_fields=["thumbnail"])
        self.assertEqual(listed()["Ysmay"], BUILTIN_FACE_PLACEHOLDER_URL)

        staff_art = MediaFactory(player_data=None, slug="wolf-art", cloudinary_public_id="art/wolf")
        self.bare.thumbnail = staff_art
        self.bare.save(update_fields=["thumbnail"])
        self.assertEqual(listed()["Owl Mask"], staff_art.cloudinary_url)

        replaced = self.set_portrait(self.bare, media_id=self.her_picture().pk)

        self.assertEqual(replaced.status_code, 200, replaced.content)
        self.assertIsNone(replaced.json()["persona_id"])
        self.bare.refresh_from_db()
        self.assertEqual(listed()["Owl Mask"], self.bare.thumbnail.cloudinary_url)
        self.assertEqual(self.hobb_reads_sheet()["profile_picture"], self.real_url)
        # Staff's picture stays in Media, so the admin can restore it.
        self.assertTrue(Media.objects.filter(pk=staff_art.pk).exists())

    def test_another_players_form_and_an_unknown_one_are_a_404(self) -> None:
        stranger_self = AlternateSelfFactory(
            character=self.hobb.sheet_data, display_name="Hobbs Form"
        )
        refused = self.set_portrait(stranger_self, clear=True)
        self.assertEqual(refused.status_code, 404, refused.content)
        unknown = self.ysmay_api().post(
            "/api/forms/alternate-selves/999999/set-portrait/", {"clear": True}, format="json"
        )
        self.assertEqual(unknown.status_code, 404)


class TheMaskedFaceInFightsAndCastLists(DisguiseFaceCase):
    """Where a fight or the GM's cast list shows a face, a disguised one shows the placeholder."""

    def setUp(self) -> None:
        super().setUp()
        self.real_url = self.give_her_a_real_look()
        primary = self.sheet.primary_persona
        primary.thumbnail_url = self.real_url
        primary.save(update_fields=["thumbnail_url"])
        self.scene = SceneFactory(room=self.lantern)

    def test_a_masked_fighter_and_masked_opponents_show_the_placeholder_in_the_fight(self) -> None:
        encounter = CombatEncounterFactory(scene=self.scene, room=self.lantern)
        CombatParticipantFactory(encounter=encounter, character_sheet=self.sheet)
        CombatParticipantFactory(encounter=encounter, character_sheet=self.hobb.sheet_data)
        villain_real = "https://res.cloudinary.com/test/image/upload/villain_real.png"
        villain, shapeshifter = CharacterSheetFactory(), CharacterSheetFactory()
        for sheet in (villain, shapeshifter):
            sheet.primary_persona.thumbnail_url = villain_real
            sheet.primary_persona.save(update_fields=["thumbnail_url"])
        hood = PersonaFactory(
            character_sheet=villain,
            persona_type=PersonaType.TEMPORARY,
            name="a hooded man",
            thumbnail_url="",
        )
        hooded = CombatOpponentFactory(encounter=encounter, persona=hood, name="a hooded man")
        wolf_self = AlternateSelfFactory(character=shapeshifter, display_name="Wolf Shape")
        ActiveAlternateSelfFactory(character=shapeshifter, alternate_self=wolf_self)
        shifted = CombatOpponentFactory(
            encounter=encounter, persona=shapeshifter.primary_persona, name="Wolf Shape"
        )

        response = self.hobb_api().get(f"/api/combat/{encounter.pk}/")

        self.assertEqual(response.status_code, 200, response.content)
        payload = response.json()
        fighters = {row["id"]: row for row in payload["participants"]}
        ysmay_row = next(row for row in fighters.values() if row["persona_id"] == self.mask.pk)
        self.assertEqual(ysmay_row["thumbnail_url"], BUILTIN_FACE_PLACEHOLDER_URL)
        opponents = {row["id"]: row for row in payload["opponents"]}
        for opponent in (hooded, shifted):
            self.assertEqual(
                opponents[opponent.pk]["thumbnail_url"], BUILTIN_FACE_PLACEHOLDER_URL, opponent
            )
        for real in (self.real_url, villain_real):
            self.assertNotIn(real, str(payload))

    @tag("regression")
    def test_a_kit_disguise_over_her_own_face_keeps_the_real_picture_out_of_the_scene(
        self,
    ) -> None:
        """Regression for #5403. The poses and the fight still sent her real picture."""
        self.telnet(self.ysmay, "persona Ysmay")
        self.telnet(self.ysmay, "pose waits.")
        encounter = CombatEncounterFactory(scene=self.scene, room=self.lantern)
        CombatParticipantFactory(encounter=encounter, character_sheet=self.sheet)
        CombatParticipantFactory(encounter=encounter, character_sheet=self.hobb.sheet_data)
        face = self.sheet.primary_persona
        face.thumbnail = MediaFactory(player_data=self.player, cloudinary_public_id="own_face")
        face.save(update_fields=["thumbnail"])
        real = (self.real_url, face.thumbnail.cloudinary_url)
        page_before = self.hobb_reads_sheet()
        self.assertIn(face.thumbnail.cloudinary_url, str(page_before["personas"]))
        true_form = CharacterFormFactory(character=self.sheet, form_type=FormType.TRUE)
        CharacterFormStateFactory(character=self.sheet, active_form=true_form)
        kit = CharacterFormFactory(character=self.sheet, form_type=FormType.DISGUISE)

        apply_disguise(
            self.ysmay, kit, kind=DisguiseKind.MUNDANE, concealment_level=ConcealmentLevel.FULL
        )

        # Her roster page does not change; what the room shows of her does.
        self.assertEqual(self.hobb_reads_sheet()["profile_picture"], page_before["profile_picture"])
        sent = {
            "poses": self.feed_pictures()[1],
            "fight": self.hobb_api().get(f"/api/combat/{encounter.pk}/").json(),
        }
        for where, payload in sent.items():
            for url in real:
                self.assertNotIn(url, str(payload), where)

    def test_a_story_npc_in_a_worn_form_shows_the_placeholder_in_the_cast_list(self) -> None:
        seed_default_gm_level_caps()
        warden = self.make_player("Ravenna", room=self.lantern)
        gm = self.account_of(warden)
        GMProfileFactory(account=gm, level=GMLevel.JUNIOR)
        SceneParticipationFactory(scene=self.scene, account=gm, is_gm=True, is_owner=True)
        minted = self.web(warden, "mint_story_npc", name="Captain Vael", description="An officer.")
        self.assertTrue(minted.detail.success, minted.detail.message)
        entry = RosterEntry.objects.get(pk=minted.detail.data["roster_entry_id"])
        vael = entry.character_sheet.character
        vael.location = self.lantern
        vael.save()
        npc_real = "https://res.cloudinary.com/test/image/upload/vael_real.png"
        primary = entry.character_sheet.primary_persona
        primary.thumbnail_url = npc_real
        primary.save(update_fields=["thumbnail_url"])
        url = f"/api/scenes/{self.scene.pk}/cast-list/"

        def vael_row() -> dict[str, Any]:
            rows = self.api(gm).get(url).json()
            return next(row for row in rows if row["name"] == "Captain Vael")

        self.assertEqual(vael_row()["thumbnail_url"], npc_real)
        wolf_self = AlternateSelfFactory(character=entry.character_sheet, display_name="Wolf")
        ActiveAlternateSelfFactory(character=entry.character_sheet, alternate_self=wolf_self)
        entry.character_sheet.refresh_from_db()

        self.assertEqual(vael_row()["thumbnail_url"], BUILTIN_FACE_PLACEHOLDER_URL)
        art = MediaFactory(player_data=None, slug="wolf-art", cloudinary_public_id="art/wolf")
        wolf_self.thumbnail = art
        wolf_self.save(update_fields=["thumbnail"])
        self.assertEqual(vael_row()["thumbnail_url"], art.cloudinary_url)


class AStaffPictureOnAFormReachesThePoseToo(AdminJourneyCase):
    """Staff set a form's Thumbnail on its stock admin page and the pose shows it too."""

    def test_staff_setting_a_forms_picture_sets_its_personas_pose_picture(self) -> None:
        sheet = CharacterSheetFactory()
        form_persona = PersonaFactory(
            character_sheet=sheet, name="Ashen Wolf", persona_type=PersonaType.ALTERNATE
        )
        wolf = AlternateSelfFactory(character=sheet, persona=form_persona)
        art = MediaFactory(player_data=None, slug="wolf-art", cloudinary_public_id="art/wolf")
        url = reverse("admin:arxii_alternateself_change", args=[wolf.pk])
        data = self.change_post(url)
        data["thumbnail"] = str(art.pk)

        saved = self.client.post(url, data)

        self.assertEqual(saved.status_code, 302, saved.content[:2000])
        persona = Persona.objects.get(pk=form_persona.pk)
        self.assertEqual((persona.thumbnail, persona.thumbnail_url), (art, art.cloudinary_url))


class AStaffReplacementDeletesHerPrivateCopy(DisguiseFaceCase, AdminJourneyCase):
    """Staff replace or clear a face's Thumbnail in the admin: the player's copy goes with it.

    The spec: a replaced or removed portrait deletes its copy, so it stops counting against
    her storage. A staff-authored picture staff replace is never deleted.
    """

    def setUp(self) -> None:
        super().setUp()
        self.staff_art = MediaFactory(
            player_data=None, slug="owl-art", cloudinary_public_id="art/owl"
        )

    def she_picks_a_portrait(self) -> Media:
        picked = self.ysmay_api().post(
            SET_PORTRAIT,
            {"persona_id": self.mask.pk, "media_id": self.her_picture(size=700).pk},
            format="json",
        )
        self.assertEqual(picked.status_code, 200, picked.content)
        return Persona.objects.get(pk=self.mask.pk).thumbnail

    def staff_save_persona(self, thumbnail: str) -> None:
        url = reverse("admin:arxii_persona_change", args=[self.mask.pk])
        data = self.change_post(url)
        data["thumbnail"] = thumbnail
        saved = self.client.post(url, data)
        self.assertEqual(saved.status_code, 302, saved.content[:2000])

    def test_a_staff_picture_replacing_her_copy_deletes_it_and_frees_her_storage(self) -> None:
        copy = self.she_picks_a_portrait()
        before = media_bytes_used(self.player)

        self.staff_save_persona(str(self.staff_art.pk))

        self.assertFalse(Media.objects.filter(pk=copy.pk).exists())
        self.assertEqual(self.cloudinary.destroyed, [copy.cloudinary_public_id])
        self.assertEqual(media_bytes_used(self.player), before - copy.file_size_bytes)
        mask = Persona.objects.get(pk=self.mask.pk)
        self.assertEqual(
            (mask.thumbnail, mask.thumbnail_url), (self.staff_art, self.staff_art.cloudinary_url)
        )

    def test_a_staff_save_that_removes_the_thumbnail_deletes_her_copy_too(self) -> None:
        copy = self.she_picks_a_portrait()

        self.staff_save_persona("")

        self.assertFalse(Media.objects.filter(pk=copy.pk).exists())
        self.assertEqual(self.cloudinary.destroyed, [copy.cloudinary_public_id])
        mask = Persona.objects.get(pk=self.mask.pk)
        self.assertEqual((mask.thumbnail, mask.thumbnail_url), (None, ""))

    def test_staff_replacing_staff_art_deletes_nothing(self) -> None:
        self.mask.thumbnail = self.staff_art
        self.mask.thumbnail_url = self.staff_art.cloudinary_url
        self.mask.save(update_fields=["thumbnail", "thumbnail_url"])
        other = MediaFactory(player_data=None, slug="owl-art-2", cloudinary_public_id="art/owl2")

        self.staff_save_persona(str(other.pk))

        self.assertTrue(Media.objects.filter(pk=self.staff_art.pk).exists())
        self.assertEqual(self.cloudinary.destroyed, [])

    def test_a_staff_picture_on_her_form_deletes_the_copy_the_form_and_its_persona_shared(
        self,
    ) -> None:
        form_persona = PersonaFactory(
            character_sheet=self.sheet, name="Ashen Wolf", persona_type=PersonaType.ALTERNATE
        )
        wolf = AlternateSelfFactory(character=self.sheet, persona=form_persona)
        picked = self.ysmay_api().post(
            f"/api/forms/alternate-selves/{wolf.pk}/set-portrait/",
            {"media_id": self.her_picture(size=700).pk},
            format="json",
        )
        self.assertEqual(picked.status_code, 200, picked.content)
        copy = Persona.objects.get(pk=form_persona.pk).thumbnail
        url = reverse("admin:arxii_alternateself_change", args=[wolf.pk])
        data = self.change_post(url)
        data["thumbnail"] = str(self.staff_art.pk)

        saved = self.client.post(url, data)

        self.assertEqual(saved.status_code, 302, saved.content[:2000])
        self.assertFalse(Media.objects.filter(pk=copy.pk).exists())
        self.assertEqual(self.cloudinary.destroyed, [copy.cloudinary_public_id])
        persona = Persona.objects.get(pk=form_persona.pk)
        self.assertEqual(persona.thumbnail, self.staff_art)
