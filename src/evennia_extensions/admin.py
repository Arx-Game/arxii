"""
Django admin configuration for evennia_extensions models.
"""

import contextlib
import logging
from typing import ClassVar

from allauth.account.models import EmailAddress, EmailConfirmation
from allauth.mfa.models import Authenticator
from django import forms
from django.contrib import admin, messages
from django.utils import timezone
from django.utils.html import format_html

from evennia_extensions.models import (
    Artist,
    ExitProfile,
    Media,
    ObjectDisplayData,
    PageBackground,
    PlayerAllowList,
    PlayerData,
    RoomDescVariant,
    RoomProfile,
    RoomSizeTier,
)
from world.admin_utils import OneRowPerFormSet
from world.magic.models import PlacePrimum

logger = logging.getLogger(__name__)


@admin.register(PlayerData)
class PlayerDataAdmin(admin.ModelAdmin):
    autocomplete_fields = ["account", "selected_entry"]
    list_display: ClassVar[list[str]] = [
        "account",
        "display_name",
        "karma",
        "arx1_archive_access",
        "extra_character_slots",
        "created_date",
        "profile_picture",
        "media_quota_bytes",
    ]
    list_filter: ClassVar[list[str]] = [
        "hide_from_watch",
        "private_mode",
        "arx1_archive_access",
        "created_date",
    ]
    search_fields: ClassVar[list[str]] = ["account__username", "display_name"]
    readonly_fields: ClassVar[list[str]] = ["created_date", "updated_date"]

    fieldsets = (
        ("Account Info", {"fields": ("account", "display_name")}),
        (
            "Character Selection",
            {
                "fields": ("selected_entry",),
                "description": (
                    "The character this account has taken up offscreen (state "
                    "2.5, #3412). Selection is not presence — no lifecycle/"
                    "session/puppeting state hangs off this."
                ),
            },
        ),
        ("Preferences", {"fields": ("karma", "hide_from_watch", "private_mode")}),
        (
            "Character Slots",
            {
                "fields": ("extra_character_slots",),
                "description": (
                    "Slots beyond the baseline every account has "
                    "(settings.CHARACTER_SLOTS_BASELINE). Staff accounts are exempt "
                    "from the cap regardless (#3996)."
                ),
            },
        ),
        (
            "Media Settings",
            {"fields": ("profile_picture", "media_quota_bytes")},
        ),
        ("Session Info", {"fields": ("last_login_ip",)}),
        (
            "Arx I Archive",
            {
                "fields": ("arx1_archive_access",),
                "description": (
                    "Grants this account read access to the Arx I archive. Staff "
                    "and accounts holding a GMProfile already have it without "
                    "this box ticked (#3320, ADR-0232)."
                ),
            },
        ),
        ("Staff Notes", {"fields": ("gm_notes",), "classes": ("collapse",)}),
        (
            "Timestamps",
            {"fields": ("created_date", "updated_date"), "classes": ("collapse",)},
        ),
    )


@admin.register(PlayerAllowList)
class PlayerAllowListAdmin(admin.ModelAdmin):
    autocomplete_fields = ["allowed_player", "owner"]
    list_display: ClassVar[list[str]] = [
        "owner",
        "allowed_player",
        "added_date",
        "notes",
    ]
    list_filter: ClassVar[list[str]] = ["added_date"]
    search_fields: ClassVar[list[str]] = [
        "owner__account__username",
        "allowed_player__account__username",
    ]
    readonly_fields: ClassVar[list[str]] = ["added_date"]


@admin.register(Media)
class MediaAdmin(admin.ModelAdmin):
    autocomplete_fields = ["player_data"]
    list_display: ClassVar[list[str]] = [
        "player_data",
        "media_type",
        "title",
        "created_by",
        "uploaded_date",
    ]
    list_filter: ClassVar[list[str]] = ["media_type", "uploaded_date"]
    search_fields: ClassVar[list[str]] = ["player_data__account__username", "title"]
    readonly_fields: ClassVar[list[str]] = ["uploaded_date", "updated_date"]


@admin.register(PageBackground)
class PageBackgroundAdmin(admin.ModelAdmin):
    autocomplete_fields = ["art"]
    list_display: ClassVar[list[str]] = ["slot", "art"]


@admin.register(ObjectDisplayData)
class ObjectDisplayDataAdmin(admin.ModelAdmin):
    autocomplete_fields = ["object"]
    list_display: ClassVar[list[str]] = [
        "object",
        "longname",
        "colored_name",
        "has_thumbnail",
    ]
    search_fields: ClassVar[list[str]] = ["object__db_key", "longname"]
    readonly_fields: ClassVar[list[str]] = ["created_date", "updated_date"]

    def has_thumbnail(self, obj):
        return bool(obj.thumbnail)

    has_thumbnail.boolean = True
    has_thumbnail.short_description = "Has Thumbnail"


@admin.register(Artist)
class ArtistAdmin(admin.ModelAdmin):
    autocomplete_fields = ["player_data"]
    list_display: ClassVar[list[str]] = ["name", "player_data", "accepting_commissions"]
    list_filter: ClassVar[list[str]] = ["accepting_commissions"]
    search_fields: ClassVar[list[str]] = ["name", "player_data__account__username"]


# Custom admin for allauth EmailAddress model
# Unregister the default allauth admin if it exists
with contextlib.suppress(admin.sites.NotRegistered):
    admin.site.unregister(EmailAddress)


@admin.register(EmailAddress)
class EmailAddressAdmin(admin.ModelAdmin):
    autocomplete_fields = ["user"]
    list_display = [
        "email",
        "user",
        "verified",
        "primary",
        "has_pending_confirmation",
        "verification_link",
    ]
    list_filter = ["verified", "primary"]
    search_fields = ["email", "user__username"]
    actions = ["resend_verification_email", "mark_as_verified", "mark_as_unverified"]

    def has_pending_confirmation(self, obj):
        """Check if email has pending confirmation."""
        return EmailConfirmation.objects.filter(email_address=obj).exists()

    has_pending_confirmation.boolean = True
    has_pending_confirmation.short_description = "Has Pending Confirmation"

    def verification_link(self, obj):
        """Show verification link if unverified."""
        if not obj.verified:
            confirmation = EmailConfirmation.objects.filter(email_address=obj).first()
            if confirmation:
                from django.conf import settings

                try:
                    frontend_url = settings.FRONTEND_URL
                except AttributeError:
                    frontend_url = "http://localhost:3000"
                verify_url = f"{frontend_url}/verify-email/{confirmation.key}"
                return format_html('<a href="{}" target="_blank">Verification Link</a>', verify_url)
        return "—"

    verification_link.short_description = "Verification Link"

    def resend_verification_email(self, request, queryset):
        """Admin action to resend verification emails."""
        sent_count = 0
        error_count = 0

        for email_address in queryset:
            if email_address.verified:
                continue  # Skip already verified emails

            try:
                # Remove any existing confirmations first
                EmailConfirmation.objects.filter(email_address=email_address).delete()

                # Create new confirmation
                confirmation = EmailConfirmation.create(email_address)

                # Set sent timestamp to avoid the None issue
                from django.utils import timezone

                confirmation.sent = timezone.now()
                confirmation.save()

                # Send the email
                confirmation.send()
                sent_count += 1

            except Exception as e:
                logger.exception("Verification email send failed for %s", email_address.email)
                error_count += 1
                self.message_user(
                    request,
                    f"Failed to send verification to {email_address.email}: {e!s}",
                    level=messages.ERROR,
                )

        if sent_count > 0:
            self.message_user(
                request,
                f"Successfully sent {sent_count} verification email(s).",
                level=messages.SUCCESS,
            )

        if error_count > 0:
            self.message_user(
                request,
                f"Failed to send {error_count} verification email(s). Check error messages above.",
                level=messages.WARNING,
            )

    resend_verification_email.short_description = "Resend verification email to selected addresses"

    def mark_as_verified(self, request, queryset):
        """Admin action to manually mark emails as verified."""
        updated = queryset.update(verified=True)
        # Clean up any confirmation records
        for email_address in queryset:
            EmailConfirmation.objects.filter(email_address=email_address).delete()

        self.message_user(
            request,
            f"Successfully verified {updated} email address(es).",
            level=messages.SUCCESS,
        )

    mark_as_verified.short_description = "Mark selected email addresses as verified"

    def mark_as_unverified(self, request, queryset):
        """Admin action to manually mark emails as unverified."""
        updated = queryset.update(verified=False)
        self.message_user(
            request,
            f"Successfully marked {updated} email address(es) as unverified.",
            level=messages.SUCCESS,
        )

    mark_as_unverified.short_description = "Mark selected email addresses as unverified"


# allauth's stock AuthenticatorAdmin shows Authenticator.data on the change form:
# the TOTP secret and recovery-code seed (ciphertext since ADR-0267, but still
# nothing staff should ever see). Re-registered read-only: the only staff action
# is delete, which is the lockout reset (#3591, decision 12).
with contextlib.suppress(admin.sites.NotRegistered):
    admin.site.unregister(Authenticator)


@admin.register(Authenticator)
class AuthenticatorAdmin(admin.ModelAdmin):
    raw_id_fields = ("user",)
    list_display = ("user", "type", "created_at", "last_used_at")
    list_filter = ("type", "created_at", "last_used_at")
    search_fields = ("user__username",)
    exclude = ("data",)
    readonly_fields = ("user", "type", "created_at", "last_used_at")

    def has_add_permission(self, request):
        del request
        return False

    def has_change_permission(self, request, obj=None):
        del request, obj
        return False


class RoomDescVariantInline(admin.TabularInline):
    """Season/time-of-day description variants authored for a room (#3291)."""

    model = RoomDescVariant
    formset = OneRowPerFormSet
    extra = 1
    fields: ClassVar[list[str]] = ["season", "phase", "description"]


class PlacePrimumForm(forms.ModelForm):
    """A lair's Primum row. Editing its stock or refill starts the refill count again."""

    #: The fields whose change restarts the refill clock.
    CLOCK_FIELDS: ClassVar[frozenset[str]] = frozenset(
        {"stored_amount", "capacity", "refill_per_day", "is_finite"}
    )

    class Meta:
        model = PlacePrimum
        fields = ["substance", "capacity", "stored_amount", "refill_per_day", "is_finite"]

    def save(self, commit: bool = True) -> PlacePrimum:
        row = super().save(commit=False)
        if self.CLOCK_FIELDS & set(self.changed_data):
            row.stamped_at = timezone.now()
        if commit:
            row.save()
        return row


class PlacePrimumInline(admin.TabularInline):
    """The Primum a lair holds, one row per substance (#5125)."""

    model = PlacePrimum
    form = PlacePrimumForm
    formset = OneRowPerFormSet
    extra = 0
    verbose_name = "Primum held here"
    verbose_name_plural = "Primum held here"
    autocomplete_fields: ClassVar[list[str]] = ["substance"]
    fields: ClassVar[list[str]] = [
        "substance",
        "capacity",
        "stored_amount",
        "refill_per_day",
        "is_finite",
    ]


@admin.register(RoomProfile)
class RoomProfileAdmin(admin.ModelAdmin):
    list_display: ClassVar[list[str]] = ["objectdb", "area", "size", "is_outdoor", "is_public"]
    list_filter: ClassVar[list[str]] = ["area__level", "is_outdoor", "is_public", "size"]
    search_fields: ClassVar[list[str]] = ["objectdb__db_key"]
    autocomplete_fields: ClassVar[list[str]] = ["area", "objectdb"]
    inlines: ClassVar[list[type[admin.TabularInline]]] = [
        RoomDescVariantInline,
        PlacePrimumInline,
    ]

    def get_search_results(self, request, queryset, search_term):
        """A room picker leaves out apartment halls and bedrooms (#5819); this page keeps them."""
        found, duplicates = super().get_search_results(request, queryset, search_term)
        if request.path.endswith("/autocomplete/"):
            from world.apartments.doors import without_apartments

            found = without_apartments(found)
        return found, duplicates


@admin.register(ExitProfile)
class ExitProfileAdmin(admin.ModelAdmin):
    """Staff set an exit's kind, its lock, and whether it is secret and who has found it."""

    list_display: ClassVar[list[str]] = [
        "objectdb",
        "exit_kind",
        "is_open",
        "is_locked",
        "lock_level",
        "search_level",
    ]
    list_filter: ClassVar[list[str]] = ["exit_kind", "is_open", "is_locked"]
    search_fields: ClassVar[list[str]] = ["objectdb__db_key"]
    autocomplete_fields: ClassVar[list[str]] = ["objectdb", "found_by"]


@admin.register(RoomSizeTier)
class RoomSizeTierAdmin(admin.ModelAdmin):
    list_display: ClassVar[list[str]] = ["name", "units"]
    ordering: ClassVar[list[str]] = ["units"]
