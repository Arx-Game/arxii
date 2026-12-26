"""Journeys for a character's pictures: looks, the one worn, staff art, storage (#4151).

Ysmay's player fills her gallery, cuts pictures into looks and wears one. Whatever takes
the worn look away, the next one that may be shown is worn in its place. Staff art belongs
to the character: her player can hide it for their own time and never delete it, and her
next player sees it again. No picture reaches Cloudinary; the store's answer is given.
"""

from __future__ import annotations

from unittest.mock import patch

import cloudinary
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.utils import timezone
from evennia.accounts.models import AccountDB
from rest_framework.response import Response

from evennia_extensions.factories import AccountFactory
from evennia_extensions.models import Media
from integration_tests.harness import JourneyCase
from world.roster.factories import ArtistFactory, PlayerDataFactory, RosterTenureFactory
from world.roster.models import TenureMedia

GALLERY = "/api/roster/tenure-media/"
FILES = "/api/roster/media/"
FRAME = {"x": 0, "y": 0, "width": 200}
STORE = "cloudinary.uploader.upload"
DESTROY = "cloudinary.uploader.destroy"


def stored(*_args: object, **options: object) -> dict:
    """What Cloudinary answers for a 1000 by 1500 picture of 100 bytes."""
    name = options["public_id"]
    return {
        "public_id": name,
        "secure_url": f"https://res.cloudinary.com/arx/image/upload/v1/{name}.png",
        "bytes": 100,
        "width": 1000,
        "height": 1500,
    }


class GalleryCase(JourneyCase):
    def setUp(self) -> None:
        super().setUp()
        room = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=room)
        self.hobb = self.make_player("Hobb", room=room)
        self.player = self.account_of(self.ysmay)
        self.hobbs_player = self.account_of(self.hobb)
        self.entry = self.ysmay.sheet_data.roster_entry
        self.wren = PlayerDataFactory(account=AccountFactory(is_staff=True)).account
        for patcher in (patch.object(cloudinary.config(), "cloud_name", "arx"),):
            patcher.start()
            self.addCleanup(patcher.stop)
        upload = patch(STORE, side_effect=stored)
        self.uploaded = upload.start()
        self.addCleanup(upload.stop)
        destroy = patch(DESTROY)
        self.destroyed = destroy.start()
        self.addCleanup(destroy.stop)

    def _add(self, count: int = 1, *, by: AccountDB | None = None, to=None) -> list[int]:
        images = [SimpleUploadedFile(f"{n}.png", b"x", "image/png") for n in range(count)]
        response = self.api(by or self.player).post(
            GALLERY, {"roster_entry": (to or self.entry).pk, "images": images}, format="multipart"
        )
        self.assertEqual(response.status_code, 201, response.content)
        return [row["id"] for row in response.json()]

    def _change(self, picture: int, *, by: AccountDB | None = None, **change: object) -> Response:
        return self.api(by or self.player).patch(f"{GALLERY}{picture}/", change, format="json")

    def _look(self, picture: int, *, by: AccountDB | None = None, wear: bool = False) -> None:
        response = self._change(picture, by=by, crop=FRAME, wear=wear)
        self.assertEqual(response.status_code, 200, response.content)

    def _seen_by(self, account: AccountDB) -> list[int]:
        rows = self.api(account).get(GALLERY, {"roster_entry": self.entry.pk}).json()["results"]
        return [row["id"] for row in rows]

    def _worn(self) -> int | None:
        rows = self.api(self.player).get(GALLERY, {"roster_entry": self.entry.pk}).json()
        return next((row["id"] for row in rows["results"] if row["is_worn"]), None)

    def _portrait(self) -> str | None:
        """The face everybody else sees on her roster page."""
        page = self.api(self.hobbs_player).get(f"/api/roster/entries/{self.entry.pk}/")
        return page.json()["profile_picture_url"]

    def _new_player(self) -> AccountDB:
        """Ysmay passes to somebody else."""
        tenure = self.entry.current_tenure
        tenure.end_date = timezone.now()
        tenure.save()
        return RosterTenureFactory(
            roster_entry=self.entry, player_number=tenure.player_number + 1
        ).player_data.account


class WearingALook(GalleryCase):
    def test_the_next_look_is_worn_when_the_worn_one_goes(self) -> None:
        first, second, third, fourth, plain = self._add(5)
        for picture in (second, third, fourth):
            self._look(picture)
        self._look(first, wear=True)
        self.assertEqual(self._worn(), first)
        self.assertIn("c_crop,x_0,y_0,w_200,h_250", self._portrait())
        # Her player's own menu shows the same face.
        mine = self.api(self.player).get("/api/roster/entries/mine/").json()[0]
        self.assertEqual(mine["profile_picture_url"], self._portrait())

        # Un-cropping it, flagging it and deleting it each pass the face on, in order.
        self.assertFalse(self._change(first, crop=None).json()["is_look"])
        self.assertEqual(self._worn(), second)
        self.assertFalse(self._change(second, is_nsfw=True).json()["is_look"])
        self.assertEqual(self._worn(), third)
        self.api(self.player).delete(f"{GALLERY}{third}/")
        self.assertEqual(self._worn(), fourth)
        # With no look left she shows no face, whatever plain pictures she has.
        self._change(fourth, crop=None)
        self.assertIsNone(self._worn())
        self.assertIsNone(self._portrait())
        self.assertEqual(self._seen_by(self.player), [first, second, fourth, plain])

    def test_what_cannot_be_worn(self) -> None:
        plain = self._add()[0]
        theirs = self._add(by=self.hobbs_player, to=self.hobb.sheet_data.roster_entry)[0]
        self._look(theirs, by=self.hobbs_player)
        url = f"/api/roster/entries/{self.entry.pk}/set_profile_picture/"
        for picture in (plain, theirs):
            refused = self.api(self.player).post(url, {"tenure_media_id": picture}, format="json")
            self.assertEqual(refused.status_code, 400)
            self.assertIn("That picture can't be worn as a look.", refused.content.decode())
        small = self._change(plain, crop={**FRAME, "width": 10})
        self.assertEqual(small.status_code, 400)
        self.assertEqual(small.json()["detail"], "That frame is too small to show a face.")
        self.assertIsNone(self._worn())

        self._look(plain)
        worn = self.api(self.player).post(url, {"tenure_media_id": plain}, format="json")
        self.assertEqual(worn.status_code, 204)
        self.assertEqual(self._worn(), plain)

    def test_a_new_player_never_wears_the_last_ones_picture(self) -> None:
        picture = self._add()[0]
        self._look(picture, wear=True)
        self.assertIsNotNone(self._portrait())
        successor = self._new_player()
        self.assertIsNone(self._portrait())
        mine = self.api(successor).get("/api/roster/entries/mine/").json()[0]
        self.assertIsNone(mine["profile_picture_url"])
        self.assertEqual(self._seen_by(successor), [])

        # What the entry still points at is nobody's face: the next change wears her own look.
        first, second = self._add(2, by=successor)
        self._look(first, by=successor)
        self._look(second, by=successor)
        self._change(first, by=successor, crop=None)
        self.assertEqual(self._worn(), second)
        self.assertIn("c_crop,x_0,y_0,w_200,h_250", self._portrait())


class ACharactersOwnArt(GalleryCase):
    def test_staffs_picture_is_the_characters_and_staffs_to_delete(self) -> None:
        own = self._add()[0]
        art = self._add(by=self.wren)[0]
        link = TenureMedia.objects.get(pk=art)
        self.assertEqual((link.is_character_art, link.roster_entry), (True, self.entry))
        self.assertFalse(TenureMedia.objects.get(pk=own).is_character_art)
        self.assertEqual(self._seen_by(self.hobbs_player), [own, art])

        refused = self.api(self.player).delete(f"{GALLERY}{art}/")
        self.assertEqual(refused.status_code, 403)
        self.assertEqual(refused.json()["detail"], "You can't delete that picture.")
        self.assertEqual(self._seen_by(self.hobbs_player), [own, art])

        file = link.media.cloudinary_public_id
        gone = self.api(self.wren).delete(f"{GALLERY}{art}/")
        self.assertEqual(gone.json(), {"outcome": "deleted"})
        self.destroyed.assert_called_once_with(file)
        self.assertEqual(self._seen_by(self.hobbs_player), [own])

    def test_her_player_hides_it_and_her_next_player_sees_it_again(self) -> None:
        own = self._add()[0]
        art = self._add(by=self.wren)[0]
        self._look(art, by=self.wren, wear=True)
        self.assertEqual(self._worn(), art)

        # Hidden, it comes off her face and out of everybody else's sight.
        self.api(self.player).post(f"{GALLERY}{art}/hide/")
        self.assertIsNone(self._worn())
        self.assertEqual(self._seen_by(self.hobbs_player), [own])
        self.assertEqual(self._seen_by(self.player), [own, art])
        url = f"/api/roster/entries/{self.entry.pk}/set_profile_picture/"
        refused = self.api(self.player).post(url, {"tenure_media_id": art}, format="json")
        self.assertEqual(refused.status_code, 400)
        self.assertIn("That picture can't be worn as a look.", refused.content.decode())
        self.api(self.player).post(f"{GALLERY}{art}/show/")
        self.assertEqual(self._seen_by(self.hobbs_player), [own, art])

        # The hide was hers alone; the art stays with the character, her upload does not.
        self.api(self.player).post(f"{GALLERY}{art}/hide/")
        successor = self._new_player()
        self.assertEqual(self._seen_by(self.hobbs_player), [art])
        self.assertEqual(self._seen_by(successor), [art])


class KeepingTheFiles(GalleryCase):
    def _usage(self) -> dict[str, int]:
        return self.api(self.player).get(f"{GALLERY}usage/").json()

    def test_a_file_two_characters_use_outlives_one_of_them(self) -> None:
        self.player.player_data.media_quota_bytes = 1000
        self.player.player_data.save()
        shared, alone, orphaned = self._add(3)
        media = TenureMedia.objects.get(pk=shared).media
        second = RosterTenureFactory(player_data=self.player.player_data)
        elsewhere = TenureMedia.objects.create(tenure=second, media=media)
        self._add(by=self.hobbs_player, to=self.hobb.sheet_data.roster_entry)
        # Another player's file is not counted.
        self.assertEqual(self._usage(), {"used_bytes": 300, "quota_bytes": 1000})

        client = self.api(self.player)
        alone_file = TenureMedia.objects.get(pk=alone).media.cloudinary_public_id
        self.assertEqual(client.delete(f"{GALLERY}{shared}/").json(), {"outcome": "unlinked"})
        # What the store is told to destroy is the file's fate, so the call is the outcome.
        self.destroyed.assert_not_called()
        self.assertTrue(TenureMedia.objects.filter(pk=elsewhere.pk).exists())
        self.assertEqual(self._seen_by(self.player), [alone, orphaned])
        self.assertEqual(self._usage()["used_bytes"], 300)
        # A file only she uses goes, and its storage comes back.
        self.assertEqual(client.delete(f"{GALLERY}{alone}/").json(), {"outcome": "deleted"})
        self.destroyed.assert_called_once_with(alone_file)
        self.assertEqual(self._usage()["used_bytes"], 200)
        # The store losing its answer does not bring the picture back.
        self.destroyed.side_effect = Exception("Cloudinary is down")
        self.assertEqual(client.delete(f"{GALLERY}{orphaned}/").json(), {"outcome": "deleted"})
        self.assertEqual(self._usage()["used_bytes"], 100)
        self.assertEqual(self._seen_by(self.player), [])

    def test_only_who_uploaded_a_file_may_delete_it(self) -> None:
        picture = self._add()[0]
        media = TenureMedia.objects.get(pk=picture).media
        # A stranger to the gallery, then the player of a gallery the same file hangs in.
        stranger = self.api(self.hobbs_player).delete(f"{GALLERY}{picture}/")
        self.assertEqual(stranger.status_code, 403)
        hobbs = self.hobb.sheet_data.roster_entry
        lent = TenureMedia.objects.create(tenure=hobbs.current_tenure, media=media)
        refused = self.api(self.hobbs_player).delete(f"{GALLERY}{lent.pk}/")
        self.assertEqual(refused.status_code, 403)
        self.assertEqual(refused.json()["detail"], "You can't delete that picture.")
        self.destroyed.assert_not_called()
        self.assertEqual(TenureMedia.objects.filter(media=media).count(), 2)

    def test_the_order_is_the_players_and_has_to_name_every_picture(self) -> None:
        first, second, third = self._add(3)
        theirs = self._add(by=self.hobbs_player, to=self.hobb.sheet_data.roster_entry)[0]

        def reorder(ids: list[int]) -> Response:
            return self.api(self.player).post(
                f"{GALLERY}reorder/", {"roster_entry": self.entry.pk, "ids": ids}, format="json"
            )

        self.assertEqual(reorder([third, first, second]).status_code, 204)
        self.assertEqual(self._seen_by(self.player), [third, first, second])
        for wrong in ([first, second], [first, second, third, theirs]):
            refused = reorder(wrong)
            self.assertEqual(refused.status_code, 400)
            self.assertEqual(refused.json()["detail"], "The gallery changed; reload and try again.")
        # A new upload goes to the end.
        fourth = self._add()[0]
        self.assertEqual(self._seen_by(self.player), [third, first, second, fourth])

    def _upload(self, *, by: AccountDB | None = None, name="a.png", size=1, **extra) -> Response:
        kind = "text/plain" if name.endswith(".txt") else "image/png"
        file = SimpleUploadedFile(name, b"x" * size, extra.pop("kind", kind))
        return self.api(by or self.player).post(
            FILES, {"media_type": "photo", "image_file": file, **extra}, format="multipart"
        )

    def test_a_stored_file_keeps_its_words_its_artist_and_its_size(self) -> None:
        artist = ArtistFactory()
        kept = self._upload(title="At the ball", created_by=artist.pk)
        self.assertEqual(kept.status_code, 201, kept.content)
        self.assertEqual(kept.json()["created_by"]["id"], artist.pk)
        media = Media.objects.get(pk=kept.json()["id"])
        self.assertEqual(media.player_data, self.player.player_data)
        self.assertEqual((media.title, media.file_size_bytes), ("At the ball", 100))
        self.assertEqual((media.width, media.height), (1000, 1500))

    def _assert_refused(self, response: Response, why: str) -> None:
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(response.json()["image_file"], [why])

    def _to_gallery(self, size: int) -> Response:
        """The Gallery page's own upload, whose only size check is the store's."""
        image = SimpleUploadedFile("a.png", b"x" * size, "image/png")
        body = {"roster_entry": self.entry.pk, "images": [image]}
        return self.api(self.player).post(GALLERY, body, format="multipart")

    def test_what_is_not_a_picture_is_refused(self) -> None:
        none = self.api(self.player).post(FILES, {"media_type": "photo"}, format="multipart")
        self._assert_refused(none, "Image file is missing.")
        # A picture's kind is checked by its name, and by what it says it is.
        named = self._upload(name="a.txt")
        self.assertEqual(named.status_code, 400)
        self.assertIn("File extension", named.json()["image_file"][0])
        self._assert_refused(self._upload(kind="text/plain"), "Unsupported file type.")
        self.uploaded.assert_not_called()

    def test_a_file_too_large_or_past_the_players_storage_is_refused(self) -> None:
        large = "This file is larger than the per-file limit."
        with override_settings(MAX_PLAYER_MEDIA_FILE_BYTES=1000):
            self._assert_refused(self._upload(size=1001), large)
            on_page = self._to_gallery(1001)
        self.assertEqual(on_page.status_code, 400, on_page.content)
        self.assertEqual(on_page.json()["detail"], large)
        self.uploaded.assert_not_called()

        # The store said the first file took 100 bytes, so 50 of the 150 are left.
        self.player.player_data.media_quota_bytes = 150
        self.player.player_data.save()
        self.assertEqual(self._upload(size=1).status_code, 201)
        full = "This upload would exceed your media quota."
        self._assert_refused(self._upload(size=51), full)
        self.uploaded.assert_called_once()
        self.assertEqual(self._upload(size=50).status_code, 201)

    def test_staff_upload_past_both_limits(self) -> None:
        self.wren.player_data.media_quota_bytes = 1
        self.wren.player_data.save()
        with override_settings(MAX_PLAYER_MEDIA_FILE_BYTES=1000):
            kept = self._upload(by=self.wren, size=2000)
        self.assertEqual(kept.status_code, 201, kept.content)
        self.assertEqual(Media.objects.get(pk=kept.json()["id"]).file_size_bytes, 100)

    def test_a_store_that_cannot_answer_says_so(self) -> None:
        with patch(STORE, side_effect=Exception("Cloudinary is down")):
            self._assert_refused(self._upload(), "Failed to upload image.")
        with patch.object(cloudinary.config(), "cloud_name", ""):
            self._assert_refused(self._upload(), "Cloudinary is not configured")
        self.assertFalse(Media.objects.filter(player_data=self.player.player_data).exists())

    def test_the_gallery_page_says_why_an_upload_was_refused(self) -> None:
        self.player.player_data.media_quota_bytes = 0
        self.player.player_data.save()
        refused = self._to_gallery(1)
        self.assertEqual(refused.status_code, 400)
        self.assertEqual(refused.json()["detail"], "This upload would exceed your media quota.")
