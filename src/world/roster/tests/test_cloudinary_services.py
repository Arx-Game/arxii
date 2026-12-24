"""
Tests for roster CloudinaryGalleryService.
"""

from unittest.mock import patch

import cloudinary
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, tag

from world.roster.factories import (
    CharacterFactory,
    RosterEntryFactory,
    RosterFactory,
    RosterTenureFactory,
    TenureMediaFactory,
)
from world.roster.models import RosterType, TenureMedia
from world.roster.services import CloudinaryGalleryService


class TestCloudinaryGalleryService(TestCase):
    """Tests for CloudinaryGalleryService."""

    def setUp(self):
        """Set up test data."""
        self.character = CharacterFactory()
        self.roster = RosterFactory(roster_type=RosterType.ACTIVE, is_active=True)
        self.roster_entry = RosterEntryFactory(
            character_sheet__character=self.character,
            roster=self.roster,
        )
        self.tenure = RosterTenureFactory(
            roster_entry=self.roster_entry,
            player_number=1,
        )

    def test_generate_tenure_folder_existing_folder(self):
        """Test that existing folder is returned."""
        self.tenure.photo_folder = "existing/folder"
        self.tenure.save()

        folder = CloudinaryGalleryService.generate_tenure_folder(self.tenure)

        assert folder == "existing/folder"

    @patch("uuid.uuid4")
    def test_generate_tenure_folder_creates_new_folder(self, mock_uuid):
        """The new folder is saved and names nobody (#5403)."""
        mock_uuid.return_value.hex = "abcd1234abcd1234"  # Full hex string

        folder = CloudinaryGalleryService.generate_tenure_folder(self.tenure)

        expected = "gallery/abcd1234abcd1234"
        assert folder == expected

        # Verify it was saved to the tenure
        self.tenure.refresh_from_db()
        assert self.tenure.photo_folder == expected

    @tag("regression")
    @patch.object(cloudinary.config(), "cloud_name", "test_cloud")
    @patch("uuid.uuid4")
    @patch("cloudinary.uploader.upload")
    def test_a_picture_with_no_character_does_not_name_its_player(self, mock_upload, mock_uuid):
        """Regression for #5403. The picture's address held the player's account number."""
        mock_uuid.return_value.hex = "feedfacefeedface"
        mock_upload.return_value = {"public_id": "p", "secure_url": "https://example.test/p.jpg"}
        image_file = SimpleUploadedFile("test.jpg", b"fake", content_type="image/jpeg")

        CloudinaryGalleryService.upload_image(
            player_data=self.tenure.player_data, image_file=image_file
        )

        sent = mock_upload.call_args[1]
        assert (sent["folder"], sent["public_id"]) == ("gallery", "gallery/feedfacefeedface")

    @patch.object(cloudinary.config(), "cloud_name", "test_cloud")
    def test_upload_image_valid_file_types(self):
        """Test that valid file types are accepted."""
        valid_types = ["image/jpeg", "image/png", "image/gif", "image/webp"]

        with patch("cloudinary.uploader.upload") as mock_upload:
            mock_upload.return_value = {
                "public_id": "test/image",
                "secure_url": "https://test.url",
            }

            for content_type in valid_types:
                image_file = SimpleUploadedFile(
                    "test.jpg",
                    b"fake content",
                    content_type=content_type,
                )

                # Should not raise ValidationError
                try:
                    CloudinaryGalleryService.upload_image(
                        player_data=self.tenure.player_data,
                        image_file=image_file,
                    )
                except ValidationError:
                    self.fail(f"Valid content type {content_type} was rejected")

    def test_update_media_order_success(self):
        """Test successful media reordering."""
        media1 = TenureMediaFactory(tenure=self.tenure, sort_order=0)
        media2 = TenureMediaFactory(tenure=self.tenure, sort_order=1)
        media3 = TenureMediaFactory(tenure=self.tenure, sort_order=2)

        # Reorder: media3, media1, media2
        result = CloudinaryGalleryService.update_media_order(
            self.tenure,
            [media3.id, media1.id, media2.id],
        )

        assert result is True

        # Flush identity mapper cache so refresh_from_db picks up .update() changes
        TenureMedia.flush_instance_cache()
        media1.refresh_from_db()
        media2.refresh_from_db()
        media3.refresh_from_db()

        assert media3.sort_order == 0
        assert media1.sort_order == 1
        assert media2.sort_order == 2

    def test_update_media_order_filters_by_tenure(self):
        """Test that reordering only affects media for the specified tenure."""
        other_tenure = RosterTenureFactory(
            roster_entry=self.roster_entry,
            player_number=2,
        )

        media1 = TenureMediaFactory(tenure=self.tenure, sort_order=0)
        other_media = TenureMediaFactory(tenure=other_tenure, sort_order=0)

        # Try to reorder including media from different tenure
        result = CloudinaryGalleryService.update_media_order(
            self.tenure,
            [other_media.id, media1.id],
        )

        assert result is True

        # Flush identity mapper cache so refresh_from_db picks up .update() changes
        TenureMedia.flush_instance_cache()

        # Other tenure's media should be unchanged
        other_media.refresh_from_db()
        assert other_media.sort_order == 0

        # Only our tenure's media should be reordered
        media1.refresh_from_db()
        assert media1.sort_order == 1  # Only media1 gets updated to position 1
