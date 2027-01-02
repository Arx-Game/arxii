"""
Extensions to Evennia models.
This app extends Evennia's core models rather than replacing them.
"""

from typing import Union

from allauth.account.models import EmailAddress
from django.conf import settings
from django.core.exceptions import ObjectDoesNotExist, ValidationError
from django.db import models
from django.utils import timezone
from django.utils.functional import cached_property
from evennia.accounts.models import AccountDB
from evennia.objects.models import ObjectDB

from core.models import ArxSharedMemoryModel as SharedMemoryModel
from core.natural_keys import NaturalKeyManager, NaturalKeyMixin
from evennia_extensions.cached_property import PrunedCachedProperty
from evennia_extensions.constants import ExitKind, RoomEnclosure
from evennia_extensions.mixins import RelatedCacheClearingMixin
from server.conf.serversession import ServerSession
from world.areas.constants import GridOrigin
from world.contributors.models import CreditedContent
from world.game_clock.constants import Season, TimePhase
from world.locations.row_lists import LocationRowListsMixin
from world.room_features.row_lists import RoomRowListsMixin
from world.roster.models import ApplicationStatus, ApprovalScope, RosterApplication, RosterEntry

# Type for Evennia command callers - can be Account, Session, or ObjectDB instance
CallerType = Union[AccountDB, ObjectDB, ServerSession]

_OBJECTDB_MODEL = "objects.ObjectDB"


class MediaType(models.TextChoices):
    """Media type choices for both player uploads and staff-authored game art."""

    PHOTO = "photo", "Photo"
    PORTRAIT = "portrait", "Character Portrait"
    GALLERY = "gallery", "Gallery Image"
    BACKGROUND = "background", "Background"
    ILLUSTRATION = "illustration", "Illustration"


def default_media_quota_bytes() -> int:
    """Module-level callable default for ``PlayerData.media_quota_bytes``.

    A callable keeps the migration free of the setting's literal value and
    lets an existing row's quota stay put even if the setting changes later
    (#3164): only newly created rows read the current setting.
    """
    return settings.DEFAULT_PLAYER_MEDIA_QUOTA_BYTES


def is_available_roster_entry(entry: RosterEntry) -> bool:
    """Active roster and not retired (#2287): the one definition of "available".

    Shared by ``PlayerData.get_available_roster_entries`` (tenure-scoped, one
    query) and ``Account.get_available_roster_entries`` (identity-mapped,
    zero queries after the first) so the two never drift apart (#3597).
    """
    from world.vitals.services import is_retired  # noqa: PLC0415

    return entry.roster.is_active and not is_retired(entry.character_sheet)


class PlayerData(RelatedCacheClearingMixin, SharedMemoryModel):
    """
    Extends Evennia's AccountDB with additional player data.
    Uses evennia_extensions pattern instead of replacing Account entirely.
    Replaces all ArxI attribute usage with proper model fields.
    """

    lethal_consequences_opt_in = models.BooleanField(
        default=False,
        help_text=(
            "OOC opt-in to lethal justice outcomes (#2378, ADR-0023). Without "
            "it, a PC's sentence caps below execution regardless of the case."
        ),
    )

    # Staff-granted read access to the Arx I historical archive (#3320,
    # ADR-0232). Default False on purpose: the archive holds black journals,
    # secrets, clues and GM notes, so registering for an Arx II account is not
    # itself grounds to read it. Staff and anyone holding a GMProfile are
    # admitted without this flag - see web.api.views.arx1_archive_views.
    arx1_archive_access = models.BooleanField(
        default=False,
        db_index=True,
        help_text=(
            "Staff grant: this account may read the Arx I archive at "
            "/arxmush-archive/. Staff and GMs are admitted without it."
        ),
    )

    account = models.OneToOneField(
        AccountDB,
        on_delete=models.CASCADE,
        related_name="player_data",
        primary_key=True,
    )

    # Clear account's cached properties when player data changes
    related_cache_fields = ["account"]

    # Player preferences (replaces attributes like db.hide_from_watch)
    display_name = models.CharField(
        max_length=100,
        blank=True,
        help_text="How they appear to others",
    )
    karma = models.PositiveIntegerField(default=0)
    rollmod = models.SmallIntegerField(default=0)
    hide_from_watch = models.BooleanField(default=False)
    private_mode = models.BooleanField(default=False)

    # Opt-in telnet block (#3591, ADR-0266). Two-factor authentication is itself
    # opt-in and never required; this second switch is the player's choice to
    # refuse password-only telnet sign-in while 2FA is enrolled, because telnet
    # cannot take a second factor. Read by Account.authenticate; inert while the
    # account has no authenticator. Written only by the account's own
    # /api/account/security-settings/ PATCH.
    block_telnet_login_with_2fa = models.BooleanField(
        default=False,
        help_text=(
            "When on and two-factor authentication is enrolled, password sign-in over "
            "telnet is refused with a message pointing at the web client."
        ),
    )

    # Looking-for-table flag (#2431) — persistent profile flag a player sets
    # so GMs browsing for players can find them. Auto-clears on GMTable join.
    looking_for_table = models.BooleanField(
        default=False,
        db_index=True,
        help_text="Player is looking for a GM table to join.",
    )

    # Character slots granted beyond settings.CHARACTER_SLOTS_BASELINE (#3996).
    # Staff set it in the admin; a future purchase path adds to it. Read only
    # by world.roster.services.slots.character_slots.
    extra_character_slots = models.PositiveSmallIntegerField(
        default=0,
        help_text="Character slots granted beyond the baseline every account has.",
    )
    looking_for_table_set_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="When the player set the looking-for-table flag (for GM browse sorting).",
    )

    # Staff data
    gm_notes = models.TextField(blank=True, help_text="Staff notes about player")

    # Session tracking (replaces attributes)
    last_login_ip = models.GenericIPAddressField(null=True, blank=True)

    # Media settings
    profile_picture = models.ForeignKey(
        "Media",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="profile_for_players",
        help_text="Profile picture for this account",
    )
    media_quota_bytes = models.PositiveBigIntegerField(
        default=default_media_quota_bytes,
        help_text="Total bytes this player may store across all owned Media rows "
        "(#3164). Seeded from settings.DEFAULT_PLAYER_MEDIA_QUOTA_BYTES at creation; "
        "editable per-account afterward without touching that setting.",
    )

    contributor = models.OneToOneField(
        "arxii.ContentContributor",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="player_data",
        help_text="Content-credit identity for this account, if they author "
        "content. The link lives here rather than on ContentContributor so the "
        "exported corpus never carries a username (ADR-0010, ADR-0196).",
    )

    # State 2.5 substrate (#3412): the character this account has taken up
    # offscreen. Selection is NOT presence — setting/clearing it triggers zero
    # lifecycle/session/puppeting side effects; it is a durable fact the web
    # client reads to know "who am I browsing as" before any presence step.
    # The sole mutator is world.roster.services.selection.set_selected_entry.
    selected_entry = models.ForeignKey(
        "arxii.RosterEntry",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        help_text="The character this account has taken up offscreen (state "
        "2.5). Selection is not presence (#3412).",
    )

    # Timestamps
    created_date = models.DateTimeField(auto_now_add=True)
    updated_date = models.DateTimeField(auto_now=True)

    @property
    def avatar_url(self):
        if not self.profile_picture:
            return None
        return self.profile_picture.cloudinary_url

    @cached_property
    def cached_tenures(self):
        """Cached list of all tenures for this player. Use with prefetch_related."""
        return list(self.tenures.all())

    @property
    def cached_active_tenures(self):
        """List of currently active tenures for this player (uses cached data)."""
        return [tenure for tenure in self.cached_tenures if tenure.is_current]

    @cached_property
    def cached_npc_loans(self) -> list:
        """ACTIVE NPC loans this player borrows or has lent out (#4418).

        One query, then free until cleared. The loan services in
        ``world.roster.services.npc_lending`` clear it (and the account's caches)
        on every loan change; a tenure save clears it with the tenures.
        """
        from world.roster.services.npc_lending import active_loans_touching  # noqa: PLC0415

        entry_ids = [tenure.roster_entry_id for tenure in self.cached_active_tenures]
        return active_loans_touching(self.account, entry_ids)

    def get_available_roster_entries(self):
        """Roster entries this player is actively playing, using cached tenures.

        #2287: retired (released) dead characters are excluded; the ghost
        interlude ends at retire, and the character can never be logged into
        again. Dead-but-unretired characters stay available (spectator ghost).

        #4418: an NPC lent to someone else drops out, and an NPC lent to this
        player joins (``npc_lending.playable_entries``).
        """
        from world.roster.services.npc_lending import playable_entries  # noqa: PLC0415

        tenure_entries = [tenure.roster_entry for tenure in self.cached_active_tenures]
        entries = playable_entries(self.account, tenure_entries, self.cached_npc_loans)
        return [entry for entry in entries if is_available_roster_entry(entry)]

    def get_available_characters(self):
        """Return characters this player is actively playing using cached data."""
        return [entry.character_sheet.character for entry in self.get_available_roster_entries()]

    def get_seance_manifestable_characters(self):
        """Retired characters this player can manifest via an accepted, open seance (#2393).

        Disjoint from get_available_characters() — retired characters are
        always excluded there. This is the narrow companion list CmdIC also
        searches so `@ic <name>` can reach a retired honoree once their
        seance offer is accepted.
        """
        from world.ceremonies.constants import CeremonyStatus, SeanceOfferStatus  # noqa: PLC0415
        from world.ceremonies.models import SeanceManifestationOffer  # noqa: PLC0415
        from world.vitals.services import is_retired  # noqa: PLC0415

        result = []
        for tenure in self.cached_active_tenures:
            if not tenure.roster_entry.roster.is_active:
                continue
            sheet = tenure.roster_entry.character_sheet
            if not is_retired(sheet):
                continue
            has_accepted_open_offer = SeanceManifestationOffer.objects.filter(
                ceremony_honoree__honoree_sheet=sheet,
                status=SeanceOfferStatus.ACCEPTED,
                ceremony_honoree__ceremony__status=CeremonyStatus.OPEN,
            ).exists()
            if has_accepted_open_offer:
                result.append(sheet.character)
        return result

    def get_pending_applications(self):
        """Get all pending applications for this player"""
        return RosterApplication.objects.filter(
            player_data=self,
            status=ApplicationStatus.PENDING,
        )

    def can_approve_applications(self):
        """Check if this player has any application approval permissions"""
        # This will integrate with the trust system when implemented
        # For now, just check if they're staff
        return self.account.is_staff

    def get_approval_scope(self):
        """Get the scope of applications this player can approve"""
        # This will return specific character types, houses, etc. when trust system
        # is implemented
        # For now, return all if staff, none otherwise
        if self.account.is_staff:
            return ApprovalScope.ALL
        return ApprovalScope.NONE

    def can_apply_for_characters(self):
        """
        Check if this player can apply for characters (requires email verification).
        """
        # Use allauth's email verification system
        try:
            email_address = EmailAddress.objects.get(
                user=self.account,
                email=self.account.email,
                primary=True,
            )
            return email_address.verified
        except EmailAddress.DoesNotExist:
            return False

    def __str__(self):
        return f"PlayerData for {self.account.username}"

    class Meta:
        app_label = "arxii"
        verbose_name = "Player Data"
        verbose_name_plural = "Player Data"


class Artist(SharedMemoryModel):
    """Represents a player offering art commissions."""

    player_data = models.OneToOneField(
        PlayerData,
        on_delete=models.CASCADE,
        related_name="artist_profile",
    )
    name = models.CharField(max_length=100)
    description = models.TextField(blank=True)
    commission_notes = models.TextField(blank=True)
    accepting_commissions = models.BooleanField(default=False)

    def __str__(self):
        return self.name

    class Meta:
        app_label = "arxii"
        verbose_name = "Artist"
        verbose_name_plural = "Artists"


class Media(NaturalKeyMixin, CreditedContent, SharedMemoryModel):
    """Cloudinary-backed image: player-uploaded media or staff-authored game art.

    Player-owned rows set ``player_data`` and leave ``slug`` null (created live
    via the player upload endpoint). Staff-authored rows leave ``player_data``
    null and set ``slug`` — addressed by natural key from the lore-repo content
    pipeline (#2408). "Owned by a player" is derived from ``player_data_id is
    not None``; there is deliberately no separate boolean/type flag for it.
    """

    player_data = models.ForeignKey(
        PlayerData,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="media",
        help_text="Owning player, for player-uploaded rows. Null for staff-authored art.",
    )
    slug = models.CharField(
        max_length=255,
        unique=True,
        null=True,
        blank=True,
        help_text="Natural-key identifier for staff-authored, content-pipeline-sourced rows. "
        "Null for player-uploaded media (never addressed by natural key).",
    )
    cloudinary_public_id = models.CharField(
        max_length=255,
        help_text="Cloudinary public ID for this media",
    )
    cloudinary_url = models.URLField(help_text="Full Cloudinary URL")
    file_size_bytes = models.PositiveBigIntegerField(
        null=True,
        blank=True,
        help_text="Bytes as reported by the upload backend; null for rows created "
        "before #3164 or pasted by staff.",
    )
    media_type = models.CharField(
        max_length=20,
        choices=MediaType.choices,
        default=MediaType.PHOTO,
    )
    title = models.CharField(max_length=200, blank=True)
    description = models.TextField(blank=True)
    # #4151: set by the owner. Veils the picture for viewers who are not their friend, and
    # keeps it from ever being a look. MediaScanService is the hook that will also set it.
    is_nsfw = models.BooleanField(
        default=False,
        help_text="Blurred for non-friends until clicked; never a look (#4151).",
    )
    # #4151: the file's pixel size, from Cloudinary's upload response, so a look's crop can
    # be checked against the image. Null for rows uploaded before this was recorded.
    width = models.PositiveIntegerField(null=True, blank=True)
    height = models.PositiveIntegerField(null=True, blank=True)
    created_by = models.ForeignKey(
        Artist,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="created_media",
        help_text="Artist who created this media",
    )
    uploaded_date = models.DateTimeField(auto_now_add=True)
    updated_date = models.DateTimeField(auto_now=True)

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["slug"]

    def __str__(self) -> str:
        title = self.title or "Untitled"
        owner = self.player_data.account.username if self.player_data_id else "staff"
        return f"{self.media_type} for {owner} ({title})"

    class Meta:
        app_label = "arxii"
        ordering = ["-uploaded_date"]
        indexes = [models.Index(fields=["player_data", "media_type"])]


class PageBackgroundSlot(models.TextChoices):
    """Named page/area that can carry a staff-set background image."""

    HOMEPAGE = "homepage", "Homepage"
    ROSTER = "roster", "Roster"
    CG_STAGE = "cg_stage", "Character Creation"
    GAME_CLIENT = "game_client", "Game Client"


class PageBackground(NaturalKeyMixin, SharedMemoryModel):
    """Maps a named page slot to a background Media row (#2408).

    One row per slot; ``art`` is null-safe everywhere it's read (missing art
    falls back to the existing gradient-placeholder convention on the frontend).
    """

    slot = models.CharField(
        max_length=20,
        choices=PageBackgroundSlot.choices,
        unique=True,
    )
    art = models.ForeignKey(
        "Media",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="page_backgrounds",
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["slot"]

    def __str__(self) -> str:
        return f"PageBackground({self.slot})"

    class Meta:
        app_label = "arxii"
        verbose_name = "Page Background"
        verbose_name_plural = "Page Backgrounds"


class ObjectDisplayData(SharedMemoryModel):
    """
    Generic display data for any Evennia object.

    Provides customizable names, descriptions, and thumbnails that can be used
    by any object in the game (characters, rooms, items, etc.). This replaces
    the need for object-specific display models and allows unified handling
    of object presentation.
    """

    # noqa: OBJECTDB_FIELD
    # ObjectDB by design (#2608): unified display data spans characters, rooms,
    # items, and exits alike — the one case where "any object" is the contract.
    object = models.OneToOneField(
        _OBJECTDB_MODEL,
        on_delete=models.CASCADE,
        related_name="display_data",
        primary_key=True,
        help_text="The object this display data belongs to",
    )

    # Display names
    colored_name = models.CharField(
        max_length=255,
        blank=True,
        help_text="Name with color formatting codes",
    )
    longname = models.CharField(
        max_length=255,
        blank=True,
        help_text="Full object name with titles/descriptions",
    )

    # Descriptions
    permanent_description = models.TextField(
        blank=True,
        help_text="Object's permanent description",
    )
    temporary_description = models.TextField(
        blank=True,
        help_text="Temporary description (masks, illusions, etc.)",
    )

    # Visual representation
    thumbnail = models.ForeignKey(
        Media,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="thumbnailed_objects",
        help_text="Visual representation for this object",
    )

    # Timestamps
    created_date = models.DateTimeField(auto_now_add=True)
    updated_date = models.DateTimeField(auto_now=True)

    def get_display_description(self):
        """Get the appropriate description, with temporary overriding permanent."""
        return self.temporary_description or self.permanent_description or ""

    def get_display_name(self, include_colored=True):
        """
        Get the appropriate display name with fallback hierarchy.

        Args:
            include_colored (bool): Whether to include colored names

        Returns:
            str: The most appropriate display name
        """
        if include_colored and self.colored_name:
            return self.colored_name
        if self.longname:
            return self.longname
        return self.object.key

    def __str__(self):
        return f"Display data for {self.object.key}"

    class Meta:
        app_label = "arxii"
        verbose_name = "Object Display Data"
        verbose_name_plural = "Object Display Data"


class PlayerAllowList(SharedMemoryModel):
    """
    Players this account allows to contact them (friends/allowlist).
    """

    owner = models.ForeignKey(
        PlayerData,
        on_delete=models.CASCADE,
        related_name="allow_list",
    )
    allowed_player = models.ForeignKey(
        PlayerData,
        on_delete=models.CASCADE,
        related_name="allowed_by",
    )
    added_date = models.DateTimeField(auto_now_add=True)
    notes = models.CharField(
        max_length=200,
        blank=True,
        help_text="Optional note about this player",
    )

    def __str__(self):
        owner_name = self.owner.account.username
        allowed_name = self.allowed_player.account.username
        return f"{owner_name} allows {allowed_name}"

    class Meta:
        app_label = "arxii"
        unique_together = ["owner", "allowed_player"]
        verbose_name = "Player Allow List Entry"
        verbose_name_plural = "Player Allow List Entries"


# NOTE: the old account-level ``PlayerBlockList`` was removed (#1278) — it was unwired and is
# superseded by the persona-aware ``world.scenes.Block`` (block resolution lives there with the
# Persona FKs it needs). ``PlayerAllowList`` (above) stays — it's the allow/friends list, now wired
# by the #1271 privacy tiers.


class RoomSizeTier(NaturalKeyMixin, SharedMemoryModel):
    """A rung on the shared room-size unit ladder (#670; PLACEHOLDER magnitudes).

    Rooms spend these units from their building's space budget. The unit
    ladder is also the shared contract for the future creature-size stat
    (entry gating, combat range) — coordinate changes with that work.
    """

    name = models.CharField(max_length=40, unique=True)
    units = models.PositiveIntegerField(unique=True)

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["name"]

    class Meta:
        app_label = "arxii"
        ordering = ["units"]

    def __str__(self) -> str:
        return f"{self.name} ({self.units} units)"


def room_is_publicly_listed(room: ObjectDB) -> bool:  # noqa: OBJECTDB_PARAM - a room with no profile yet
    """Whether a room appears in public listings. Missing RoomProfile -> not public.

    Takes the Evennia room, not a RoomProfile: callers hold the object, and "there
    is no profile yet" is one of the answers this function exists to give.

    Single source of truth for the scene privacy<->room-publicness invariant:
    consumed by Scene validation, ensure_scene_for_location, and combat duels.
    Story-area rooms are never publicly listed regardless of the ``is_public``
    flag — GM-authored areas (GridOrigin.STORY) are staff scaffolding, not
    content meant to surface in the global room listing.
    """
    try:
        profile = room.room_profile
    except ObjectDoesNotExist:
        return False
    if profile.area_id is not None and profile.area.origin == GridOrigin.STORY:
        return False
    return profile.is_public


class RoomProfile(RoomRowListsMixin, LocationRowListsMixin, NaturalKeyMixin, SharedMemoryModel):
    """Links an Evennia room to the spatial hierarchy.

    Thin extension model — only area FK for now. Future game systems
    (resonances, ownership, defenses) get their own models.
    """

    location_parent_field = "room_profile"

    @PrunedCachedProperty
    def cached_active_speaker_queues(self) -> list:
        """The speaker queue open in this room, loaded once (#5557). At most one is open
        (``one_active_speaker_queue_per_room``). Opening or closing a queue saves it,
        which drops this list (``PopsParentRowsMixin``)."""
        return list(
            self.speaker_queues.filter(is_active=True)
            .select_related("opened_by", "scene")
            .order_by("pk")
        )

    # noqa: OBJECTDB_FIELD
    # ObjectDB by design (#2608): the canonical room↔ObjectDB extension bridge (room
    # analogue of CharacterSheet.character) — rooms have no concrete model besides
    # ObjectDB. Auto-created in Room.at_object_creation; room-valued FKs elsewhere
    # should target THIS model, not ObjectDB.
    objectdb = models.OneToOneField(
        _OBJECTDB_MODEL,
        on_delete=models.CASCADE,
        primary_key=True,
        related_name="room_profile",
    )
    area = models.ForeignKey(
        "arxii.Area",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="rooms",
    )
    is_public = models.BooleanField(
        default=True,
        help_text="Whether this room appears in public room listings",
    )
    is_social_hub = models.BooleanField(
        default=False,
        help_text=(
            "Whether this room is a social hub where gossip is planted/sought (#1572). "
            "Staff- or owner-designated; the foundation for the owner-upgradeable amplifier "
            "layer (#1694)."
        ),
    )
    is_outdoor = models.BooleanField(
        default=False,
        help_text=(
            "Whether this room is exposed to outdoor environment "
            "(weather, sky, etc.). Most rooms are indoor."
        ),
    )
    size = models.ForeignKey(
        "arxii.RoomSizeTier",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="rooms",
        help_text=(
            "Mechanical room size on the shared unit ladder (#670); spends from the "
            "building's space budget. NULL = unsized (wilderness / rooms outside the "
            "budget system)."
        ),
    )
    grid_x = models.SmallIntegerField(
        null=True,
        blank=True,
        help_text=(
            "Map column (#670): on the building's own map for a room in a building, on its "
            "city's shared map for any other (#6002). Cosmetic layout only — never gates "
            "creation or movement. NULL (with grid_y) = unplaced on the map."
        ),
    )
    grid_y = models.SmallIntegerField(
        null=True,
        blank=True,
        help_text="Map row (#670). See grid_x; north renders as +y.",
    )
    floor = models.SmallIntegerField(
        default=0,
        help_text="Vertical level within the building (#670); 0 = ground, negative = below.",
    )
    enclosure = models.CharField(
        max_length=20,
        choices=RoomEnclosure.choices,
        default=RoomEnclosure.WALLED,
        help_text=(
            "How enclosed the room is (#1514). Gates which outdoor weather (rain/snow, wind) "
            "reaches inhabitants for comfort; temperature seeps regardless. Default WALLED = a "
            "normal indoor room; set OPEN_AIR/ROOFED for verandas and open courts."
        ),
    )
    # NOTE (#670): the old #676 ``tenant_persona`` pointer was removed —
    # ``locations.LocationTenancy`` is the one tenancy model (with
    # ``is_primary_home`` driving prestige_from_dwellings).
    default_blueprint = models.ForeignKey(
        "arxii.PositionBlueprint",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="rooms_defaulting",
        help_text="Default terrain layout applied when this room initialises a position grid.",
    )
    fixture_key = models.CharField(
        max_length=255,
        unique=True,
        null=True,
        blank=True,
        help_text=(
            "Permanent stable identifier for authored (exported) rooms, e.g. "
            "'arx-city/golden-hart-taproom' (#2448). Required when origin=AUTHORED; "
            "NULL for player/instance rooms."
        ),
    )
    origin = models.CharField(
        max_length=16,
        choices=GridOrigin.choices,
        default=GridOrigin.PLAYER,
        db_index=True,
        help_text="Who authored this room — only AUTHORED rooms export (#2448).",
    )
    exported_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text=(
            "Stamped by grid_export when this room last shipped in a bundle (#3269). "
            "Null = never exported. Canvas deletion gates on THIS, not fixture_key — "
            "a keyed-but-unexported room is still a recoverable mistake."
        ),
    )
    published_at = models.DateTimeField(
        null=True,
        blank=True,
        db_index=True,
        default=timezone.now,
        help_text=(
            "Stamped by staff_publish_room when this room is live in the world "
            "(#3477); defaults to now() so an ordinary room is live the moment it "
            "exists. Null = unpublished/WIP — not enterable and its exits hidden "
            "except to a story-runner (GM/Staff). Two paths override this default "
            "explicitly, in opposite directions: world.areas.grid_services."
            "create_room's origin=AUTHORED branch (the staff world-builder canvas "
            "dig) sets it to None — a canvas-dug room is born unpublished until "
            "staff reviews it and calls staff_publish_room, which just refreshes "
            "the stamp on a re-call (idempotent; no separate 'done' flag) — while "
            "core_management.grid_import._upsert_single_room's new-room branch "
            "stamps now() explicitly: a grid_import is a restore of previously-live "
            "world content (the content repo is downstream/bootstrap-only, "
            "ADR-0238), not a canvas dig awaiting review, so it is born published."
        ),
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["fixture_key"]

    class Meta:
        app_label = "arxii"
        verbose_name = "Room Profile"
        verbose_name_plural = "Room Profiles"

    def __str__(self):
        area_name = self.area.name if self.area else "unplaced"
        return f"RoomProfile for {self.objectdb.db_key} ({area_name})"


class RoomDescVariant(SharedMemoryModel):
    """An optional season/phase-specific description variant for a room (#3291).

    Rows, not sparse nullable columns (ADR-0007 spirit): a builder authors as
    many or as few variants as they want, season-only, phase-only, or both,
    and ``resolve_room_description`` (``evennia_extensions.services.room_desc_variants``)
    picks the most specific match for the current IC season/phase, falling back
    to the room's base ``ObjectDisplayData.permanent_description`` when nothing
    matches (including when the game clock is unset, e.g. pre-launch).

    Enclosure-aware by author choice, not by mechanical gate (#3291 Decision 3):
    a fully interior room can still carry night/day variants, a tavern reads
    differently at midnight than at noon even with no windows.
    """

    room_profile = models.ForeignKey(
        RoomProfile,
        on_delete=models.CASCADE,
        related_name="desc_variants",
    )
    season = models.CharField(
        max_length=10,
        choices=Season.choices,
        null=True,
        blank=True,
        help_text="IC season this variant applies to, or blank for any season.",
    )
    phase = models.CharField(
        max_length=10,
        choices=TimePhase.choices,
        null=True,
        blank=True,
        help_text="Time-of-day phase this variant applies to, or blank for any phase.",
    )
    description = models.TextField(
        help_text="Description text shown when this variant is the most specific match.",
    )

    class Meta:
        app_label = "arxii"
        verbose_name = "Room Description Variant"
        verbose_name_plural = "Room Description Variants"
        constraints = [
            models.UniqueConstraint(
                fields=["room_profile", "season", "phase"],
                name="unique_room_desc_variant",
            ),
        ]
        ordering = ["room_profile_id", "season", "phase"]

    def clean(self) -> None:
        super().clean()
        if self.season is None and self.phase is None:
            msg = (
                "A description variant needs at least a season or a phase - "
                "leaving both blank would just duplicate the base description."
            )
            raise ValidationError(msg)

    def __str__(self) -> str:
        season_label = self.get_season_display() if self.season else "any season"
        phase_label = self.get_phase_display() if self.phase else "any phase"
        return f"{self.room_profile} ({season_label}, {phase_label})"


class ExitProfile(SharedMemoryModel):
    """Typed state for an Evennia Exit object.

    Mirrors ``RoomProfile``: a OneToOne Django model that adds queryable fields
    to an Evennia object without replacing the core typeclass. The first kind is
    ``WINDOW``, which can be opened/closed to affect traversal and room comfort.
    """

    # noqa: OBJECTDB_FIELD
    # ObjectDB by design (#2608): exit↔ObjectDB extension bridge — Evennia exits
    # have no concrete model besides ObjectDB.
    objectdb = models.OneToOneField(
        _OBJECTDB_MODEL,
        on_delete=models.CASCADE,
        primary_key=True,
        related_name="exit_profile",
    )
    exit_kind = models.CharField(
        max_length=20,
        choices=ExitKind.choices,
        default=ExitKind.DOOR,
        help_text="What kind of exit this is.",
    )
    is_open = models.BooleanField(
        default=False,
        help_text="For WINDOW kinds: whether the window is open.",
    )
    # A database default as well as a Python one: the release running while the migration
    # lands makes profiles that do not know these columns.
    is_locked = models.BooleanField(
        default=False,
        db_default=False,
        help_text="Whether the exit is locked: only the room's owner and tenants pass.",
    )
    lock_level = models.PositiveSmallIntegerField(
        default=1,
        db_default=1,
        help_text=(
            "The level of the exit's lock; picking it is a check at that level's difficulty. "
            "Unlocking leaves it as it was."
        ),
    )
    search_level = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        help_text=(
            "Blank for an ordinary exit. With a level, the exit is secret: only a character who "
            "has found it sees it, and a room search finds it at that level's difficulty."
        ),
    )
    found_by = models.ManyToManyField(
        "arxii.CharacterSheet",
        blank=True,
        related_name="found_secret_exits",
        help_text="The characters who have found this exit, for as long as it is secret.",
    )

    class Meta:
        app_label = "arxii"
        verbose_name = "Exit Profile"
        verbose_name_plural = "Exit Profiles"

    def __str__(self):
        return f"ExitProfile for {self.objectdb.db_key} ({self.exit_kind})"

    @classmethod
    def get_or_create_for_exit(cls, exit_obj):
        """Return the ExitProfile for an exit, creating one of the kind it already reads as."""
        from evennia_extensions.services.exits import default_exit_kind  # noqa: PLC0415

        return cls.objects.get_or_create(
            objectdb=exit_obj, defaults={"exit_kind": lambda: default_exit_kind(exit_obj)}
        )[0]
