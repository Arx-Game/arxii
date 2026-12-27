from __future__ import annotations

import itertools
from typing import TYPE_CHECKING, ClassVar
from uuid import uuid4

from django.conf import settings
from django.core.exceptions import ObjectDoesNotExist, ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone
from django.utils.functional import cached_property

from core.managers import ArxSharedMemoryManager
from core.models import ArxSharedMemoryModel as SharedMemoryModel
from evennia_extensions.cached_property import (
    PopsParentRowsMixin,
    PrunedCachedProperty,
    pop_cached_rows,
)
from evennia_extensions.mixins import CachedPropertiesMixin, RelatedCacheClearingMixin
from world.checks.constants import (
    VOW_ONLY_SIZE_REFUSAL,
    ModifierSize,
    is_vow_only_size,
)
from world.magic.constants import LedgerOp, PowerStage
from world.scenes.action_constants import MAX_CHALLENGE_LEVEL
from world.scenes.constants import (
    DecisiveCheckMarkerStatus,
    InteractionMode,
    InteractionVisibility,
    PersonaType,
    PoseKind,
    ReactionValence,
    RoundStatus,
    SceneClockClosedReason,
    ScenePrivacyMode,
    SceneRoundMode,
    SceneRoundParticipantStatus,
    SceneRoundStartReason,
    SummaryAction,
    SummaryStatus,
)
from world.scenes.exceptions import SceneHoldsLinesError
from world.scenes.fields import CompositeForeignKey
from world.scenes.managers import InteractionManager, SceneManager
from world.scenes.round_models import AbstractRound
from world.societies.constants import FameTier
from world.societies.houses.constants import NameDegree, TitleSuffixMode

if TYPE_CHECKING:
    from datetime import datetime

    from evennia.accounts.models import AccountDB
    from evennia.objects.models import ObjectDB

    from world.checks.outcome_models import ConsequenceOutcome
    from world.combat.models import CombatRoundAction
    from world.forms.models import DetailsBox
    from world.gm.models import GMPromptNarration
    from world.magic.models import Kindling, PoseEndorsement, PoseResonanceReach, RecordedAct
    from world.magic.models.dramatic_moment import DramaticMomentTag
    from world.quirks.models import TaggedCheck
    from world.scenes.legend_murmur_handler import PersonaLegendMurmurHandler
    from world.scenes.persona_handlers import ScenePersonaHandler
    from world.scenes.place_models import InteractionReceiver
    from world.scenes.reaction_models import ReactionWindow

# Lazy model references (Django app_label.ModelName), extracted to satisfy S1192.
CHARACTER_SHEET_MODEL = "arxii.CharacterSheet"
ACCOUNT_MODEL = "accounts.AccountDB"
INTERACTION_MODEL = "arxii.Interaction"
PLAYER_DATA_MODEL = "arxii.PlayerData"
SCENE_ROUND_PARTICIPANT_MODEL = "arxii.SceneRoundParticipant"
ROSTER_TENURE_MODEL = "arxii.RosterTenure"


class Scene(CachedPropertiesMixin, SharedMemoryModel):
    """
    A scene is a recorded roleplay session that captures messages from participants.
    Similar to dominion.RPEvent but focused on message recording and scene management.
    """

    name = models.CharField(max_length=255, db_index=True)
    description = models.TextField(blank=True)
    # The room's profile, not the bare ObjectDB (#4217, off #2608's audit): a
    # scene is held in a room, never in a vase. ``RoomProfile`` shares the
    # room's pk, so ``location_id`` is still the room's id and a caller holding
    # the Evennia object filters with ``location_id=room.pk``; the ``room``
    # property below hands back that object for presence, broadcast and
    # teardown work.
    location = models.ForeignKey(
        "arxii.RoomProfile",
        blank=True,
        null=True,
        related_name="scenes_held",
        on_delete=models.SET_NULL,
        help_text="The room where this scene takes place",
    )
    date_started = models.DateTimeField(auto_now_add=True)
    date_finished = models.DateTimeField(blank=True, null=True)
    is_active = models.BooleanField(default=True, db_index=True)
    privacy_mode = models.CharField(
        max_length=20,
        choices=ScenePrivacyMode.choices,
        default=ScenePrivacyMode.PUBLIC,
        help_text="Privacy floor for all interactions in this scene",
    )
    summary = models.TextField(
        blank=True,
        help_text="Scene summary — required for ephemeral scenes, optional for others",
    )
    summary_status = models.CharField(
        max_length=20,
        choices=SummaryStatus.choices,
        default=SummaryStatus.DRAFT,
        blank=True,
        help_text="Status of collaborative summary (mainly for ephemeral scenes)",
    )
    event = models.ForeignKey(
        "arxii.Event",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="scenes",
        help_text="The scheduled event that spawned this scene, if any",
    )
    running_beat = models.ForeignKey(
        "arxii.Beat",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="running_scenes",
        help_text=(
            "The Beat this scene is currently running (#3425), set by RunBeatAction "
            "and cleared by finish_scene_full. String FK form (matches "
            "CombatEncounter.story_beat) to avoid a cross-module import."
        ),
    )

    level = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(MAX_CHALLENGE_LEVEL)],
    )

    participants = models.ManyToManyField(
        ACCOUNT_MODEL,
        through="SceneParticipation",
        related_name="participated_scenes",
        help_text="Accounts that have participated in this scene",
    )

    objects = SceneManager()

    class Meta:
        ordering = ["-date_started"]
        constraints = [
            models.UniqueConstraint(
                fields=["event"],
                condition=models.Q(event__isnull=False, is_active=True),
                name="unique_active_scene_per_event",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.date_started})"

    @property
    def is_finished(self) -> bool:
        return self.date_finished is not None

    @property
    def is_public(self) -> bool:
        """Backwards-compatible check — scene is public if privacy mode is PUBLIC."""
        return self.privacy_mode == ScenePrivacyMode.PUBLIC

    @property
    def is_ephemeral(self) -> bool:
        """Whether this scene is ephemeral (content never stored)."""
        return self.privacy_mode == ScenePrivacyMode.EPHEMERAL

    @cached_property
    def participations_cached(self) -> list[SceneParticipation]:
        """Return participations for this scene, cached."""
        return list(self.participations.select_related("account"))

    @PrunedCachedProperty
    def cached_kindlings(self) -> list[Kindling]:
        """The Rally, GM and moment kindlings of this scene, on everyone in it (#5642). Cleared
        by any ``Kindling`` save or delete, and by a rollback that takes one back."""
        from world.magic.models.kindling import read_kindlings_of  # noqa: PLC0415

        return read_kindlings_of(self)

    @property
    def persona_handler(self) -> ScenePersonaHandler:
        """Return a lightweight persona handler for this scene."""
        from world.scenes.persona_handlers import ScenePersonaHandler  # noqa: PLC0415

        return ScenePersonaHandler(self)

    def is_owner(self, account: AccountDB | None) -> bool:
        """Return True if ``account`` owns this scene."""
        if account is None:
            return False
        return any(
            part.account_id == account.id and part.is_owner for part in self.participations_cached
        )

    def has_character_present(self, character_ids: set[int]) -> bool:
        """Check if any of the given characters are at this scene's location.

        Uses the room's contents cache (Evennia identity map) instead of
        querying. No DB hit if the room is already loaded.
        """
        room = self.room
        if room is None:
            return False
        present_ids = {ob.pk for ob in room.contents}
        return bool(present_ids & set(character_ids))

    # ObjectDB on purpose, both ways: this accessor exists to hand callers the
    # Evennia room object (``contents``, ``msg_contents``, teardowns) behind the
    # RoomProfile the FK holds, and to take one back.
    @property
    def room(self) -> ObjectDB | None:  # noqa: OBJECTDB_PARAM
        """The Evennia room this scene is held in, or None.

        ``location`` is the room's ``RoomProfile``; this is the object whose
        ``contents`` are the people present and whose ``msg_contents`` reaches
        them. Setting it takes the room object (``scene.room = room``) and
        records its profile, which every room typeclass creates at birth.
        """
        if self.location_id is None:
            return None
        return self.location.objectdb

    @room.setter
    def room(self, room: ObjectDB | None) -> None:  # noqa: OBJECTDB_PARAM
        if room is None:
            self.location = None
            return
        from world.areas.services import get_room_profile  # noqa: PLC0415

        self.location = get_room_profile(room)

    def is_gm(self, account: AccountDB | None) -> bool:
        """Check if the given account is a GM of this scene.

        Uses participations_cached to avoid a query.
        """
        if account is None:
            return False
        return any(p.account_id == account.pk and p.is_gm for p in self.participations_cached)

    def is_viewable_by(self, account: AccountDB | None) -> bool:
        """Return True if ``account`` may view this scene.

        Mirrors ``Scene.objects.viewable_by`` for a single instance. Uses
        ``participations_cached`` so it costs zero queries when the scene is
        already in the identity map (same approach as ``is_gm``/``is_owner``).
        """
        if self.is_public:
            return True
        if account is None or not account.is_authenticated:
            return False
        if account.is_staff:
            return True
        return any(p.account_id == account.pk for p in self.participations_cached)

    def _validate_privacy_against_room(self) -> None:
        """Enforce the scene privacy<->room-publicness invariant (#1287).

        A publicly-listed room may host only PUBLIC scenes; PRIVATE/EPHEMERAL
        scenes leak in a space anyone can enter. No location, a room with no
        RoomProfile, and non-public rooms are unconstrained. One-directional.
        See docs/systems/scenes.md.
        """
        from evennia_extensions.models import room_is_publicly_listed  # noqa: PLC0415

        room = self.room
        if room is None or self.privacy_mode == ScenePrivacyMode.PUBLIC:
            return
        if room_is_publicly_listed(room):
            raise ValidationError(
                {
                    "privacy_mode": (
                        f"A {self.get_privacy_mode_display()} scene cannot be held "
                        "in a publicly-listed room; only PUBLIC scenes are allowed there."
                    )
                }
            )

    def clean(self) -> None:
        super().clean()
        self._validate_privacy_against_room()

    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(*args, **kwargs)
        # The room this row was loaded in, so a save that moves it clears both rooms.
        self._location_id_loaded = self.__dict__.get("location_id")

    def save(self, *args: object, **kwargs: object) -> None:
        self._validate_privacy_against_room()
        super().save(*args, **kwargs)
        # A scene that starts, ends or moves changes what the room's cached active scene
        # should be, whoever saved it (an admin save included, #5403).
        self._forget_room_scene()

    def delete(self, *args: object, **kwargs: object) -> tuple[int, dict[str, int]]:
        # The queryset's own delete asks the same (#5741).
        if Scene.objects.filter(pk=self.pk).holding_private_lines().exists():
            raise SceneHoldsLinesError
        result = super().delete(*args, **kwargs)
        self._forget_room_scene()
        return result

    def _forget_room_scene(self) -> None:
        from evennia.objects.models import ObjectDB  # noqa: PLC0415

        from world.scenes.interaction_services import (  # noqa: PLC0415
            invalidate_active_scene_cache,
        )

        for room_id in {self.location_id, self._location_id_loaded} - {None}:
            room = ObjectDB.get_cached_instance(room_id)
            if room is not None:
                invalidate_active_scene_cache(room)
        self._location_id_loaded = self.location_id

    def finish_scene(self) -> None:
        """Mark the scene as finished and stop recording new messages.

        Also runs the finish side effects every route needs: the power ledger purge, Very
        Attracted clearing, scene depth credit, NPC loans ending and place stages starting over.
        """
        if not self.is_finished:
            self.date_finished = timezone.now()
            self.is_active = False
            self.save()
            from world.scenes.power_ledger_services import purge_scene_power_ledger  # noqa: PLC0415

            for contest in PersuasionContest.objects.filter(scene=self, closed_at__isnull=True):
                contest.closed_at = self.date_finished
                contest.save(update_fields=["closed_at"])
            purge_scene_power_ledger(self)

            # Very Attracted (the temporary allure double from a flirt/seduce) lasts to end of
            # scene OR ~2 IC days, whichever first (#1697) — clear it for participants now.
            from world.relationships.services import clear_very_attracted  # noqa: PLC0415

            clear_very_attracted(set(self.persona_handler.took_part_sheets()))

            from world.relationships.services import credit_scene_depth  # noqa: PLC0415

            credit_scene_depth(self)

            # #4418: an NPC lent for this scene goes back to its holder. Here, not in
            # one caller, so every way a scene finishes (the GM's finish, an event's
            # completion) ends its loans.
            from world.roster.services.npc_lending import end_scene_loans  # noqa: PLC0415

            end_scene_loans(self)

            # #5018: a GM's "yes, there are shadows here" lasts the scene, however it ends.
            from world.magic.services.substance import (  # noqa: PLC0415
                clear_scene_substance_marks,
            )

            clear_scene_substance_marks(self)

            # #5280: a partner who never answered an anima ritual in this scene can no longer
            # say whether it took hold; the held part lapses. A battle that ends its backing
            # scene writes it directly and lapses it itself; an answer also checks the scene.
            from world.magic.services.anima_ritual_endorsement import (  # noqa: PLC0415
                lapse_pending_endorsements,
            )

            lapse_pending_endorsements(self)

            # #3771: a place condition's stage and Fortified end with the scene, so whoever
            # is still in the room starts over and the remembered stages are deleted.
            from world.magic.services.place_conditions import (  # noqa: PLC0415
                end_scene_place_stages,
            )

            end_scene_place_stages(self)

            # #5423: the findings studied here this scene, the challenges attempted once a
            # scene, the free feelings declared here (#5614) and the failed tries at goals and
            # quirks (#5618) are forgotten (kept in memory).
            self._forget_scene_memory()

    def _forget_scene_memory(self) -> None:
        from evennia.objects.models import ObjectDB  # noqa: PLC0415

        from world.narrative.line_cooldowns import (  # noqa: PLC0415
            CHALLENGE_ATTEMPT,
            FAILED_TRY,
            FREE_FEELING,
            STUDIED_FINDING,
        )

        room = ObjectDB.get_cached_instance(self.location_id) if self.location_id else None
        if room is not None and hasattr(room, "line_cooldowns"):
            room.line_cooldowns.forget_kind(STUDIED_FINDING)
            room.line_cooldowns.forget_kind(CHALLENGE_ATTEMPT)
            # #5614: every feeling ends with the scene, the free ones included.
            room.line_cooldowns.forget_kind(FREE_FEELING)
            # #5618: a try in the next scene is a first try.
            room.line_cooldowns.forget_kind(FAILED_TRY)


class SceneClock(SharedMemoryModel):
    """An authored countdown on the beat a scene is running (#3567).

    Opened by ``RunBeatAction`` when ``beat.clock_size > 0``; ticked by
    ``clock_services.tick_scene_clock`` (combat round starts and the GM's
    ``advance_clock`` gesture); closed when it fills (the beat then completes
    EXPIRED), when the beat completes by any other route, or when the scene
    that opened it ends. One open clock per beat: ``scene`` records where it
    was opened, ``beat`` is the key (a staged battle's private scene runs the
    same beat and reads the same clock). Play state: resettable.
    """

    scene = models.ForeignKey(Scene, on_delete=models.CASCADE, related_name="clocks")
    beat = models.ForeignKey("arxii.Beat", on_delete=models.CASCADE, related_name="scene_clocks")
    size = models.PositiveSmallIntegerField()
    filled = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    closed_reason = models.CharField(
        max_length=20, choices=SceneClockClosedReason.choices, blank=True, default=""
    )

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["beat"],
                condition=models.Q(closed_at__isnull=True),
                name="unique_open_clock_per_beat",
            )
        ]

    def __str__(self) -> str:
        return f"Clock {self.filled}/{self.size} on beat {self.beat_id}"

    @property
    def is_open(self) -> bool:
        return self.closed_at is None


class SceneParticipation(RelatedCacheClearingMixin, SharedMemoryModel):
    """
    Links accounts to scenes they participate in
    """

    scene = models.ForeignKey(
        Scene,
        on_delete=models.CASCADE,
        related_name="participations",
    )
    account = models.ForeignKey(
        ACCOUNT_MODEL,
        on_delete=models.CASCADE,
        related_name="scene_participations",
    )
    is_gm = models.BooleanField(default=False)
    is_owner = models.BooleanField(default=False)
    joined_at = models.DateTimeField(auto_now_add=True)
    left_at = models.DateTimeField(blank=True, null=True)

    related_cache_fields = ["scene"]

    class Meta:
        unique_together = ["scene", "account"]


def _pop_sheet_payload_personas(sheet_id: int | None) -> None:
    """A new face or a changed portrait reaches the sheet's next payload (#4784)."""
    from world.character_sheets.models import CharacterSheet  # noqa: PLC0415

    pop_cached_rows(CharacterSheet, sheet_id, "cached_payload_personas")


class Persona(RelatedCacheClearingMixin, SharedMemoryModel):
    """A face the character shows the world.

    Every character has at least one primary persona (their 'real' identity).
    Established personas are persistent alter egos with their own reputation
    and relationships. Temporary personas are throwaway disguises.
    """

    # A new mask or established persona must show up in the playing account's
    # ``cached_persona_ids`` on the next request (#3597).
    related_cache_fields: ClassVar[list[str]] = [
        "character_sheet.roster_entry.current_tenure.player_data.account"
    ]

    character_sheet = models.ForeignKey(
        CHARACTER_SHEET_MODEL,
        on_delete=models.CASCADE,
        related_name="personas",
        help_text="The character sheet this persona belongs to.",
    )
    name = models.CharField(max_length=255, help_text="Display name for this persona")
    believed_deceased = models.BooleanField(
        default=False,
        help_text="The world believes this face dead; the character may live (#3983).",
    )
    colored_name = models.CharField(
        max_length=255,
        blank=True,
        help_text="Name with color formatting codes",
    )
    # #1270 — the bio this face presents. The PRIMARY persona points at the sheet's
    # true_profile (the real bio); an established/cover persona may own its own Profile (a
    # fabricated bio) so it does not out itself with an empty one. Null falls back to the
    # sheet's true_profile.
    profile = models.ForeignKey(
        "arxii.Profile",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="personas",
        help_text="The bio this persona presents (#1270); null ⇒ the sheet's true_profile.",
    )
    thumbnail_url = models.URLField(blank=True, max_length=500)
    thumbnail = models.ForeignKey(
        "arxii.Media",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="persona_thumbnails",
        help_text="Visual representation",
    )
    # #4033: the mask's own prose, written by its player. A previous ``description`` field
    # (the pre-forms #347 identity model) was removed in #2632 because nothing wrote it and the
    # roster page's description chain read it first, so it rendered empty forever. This one
    # has a writer (``world.scenes.face_services.set_persona_description``), exactly two
    # readers (``look`` and the character sheet, through ``persona_display.mask_description``)
    # and a stated precedence: it replaces the real prose only for a viewer who has not seen
    # through the face. The roster page never reads it. The real face's description lives on
    # ``CharacterSheet.additional_desc``; per-persona trait wording on ``PersonaTraitDescriptor``.
    description = models.TextField(
        blank=True,
        help_text="The mask's own prose, shown instead of the real description to a viewer "
        "who has not seen through it.",
    )
    persona_type = models.CharField(
        max_length=20,
        choices=PersonaType.choices,
        default=PersonaType.TEMPORARY,
        help_text="PRIMARY = real identity, ESTABLISHED = persistent alter ego, "
        "TEMPORARY = throwaway disguise, ALTERNATE = an alternate self's persona "
        "(shapeshift/possession/past-life)",
    )
    is_fake_name = models.BooleanField(
        default=False,
        help_text="True when this persona obscures the character's identity",
    )
    is_system = models.BooleanField(
        default=False,
        db_index=True,
        help_text="OOC system/narrator/GM identity. Excluded from the persona "
        "picker (PersonaViewSet filters is_system=False); its authored "
        "interactions still display in the scene log.",
    )
    properties = models.ManyToManyField(
        "arxii.Property",
        related_name="personas",
        blank=True,
        help_text="Neutral descriptive tags on this persona (e.g. masked-identity, "
        "abyssal), used by reactive examine-filters via has_property.",
    )
    # #3261 name-display preferences: the degree this persona LEADS with, and
    # what titles trail it. Formal contexts render full formal regardless.
    name_degree = models.CharField(
        max_length=20,
        choices=NameDegree.choices,
        default=NameDegree.COMMON,
        help_text="Degree of name this persona leads with (#3261).",
    )
    title_suffix = models.CharField(
        max_length=20,
        choices=TitleSuffixMode.choices,
        default=TitleSuffixMode.NONE,
        help_text="Which held titles trail the composed name (#3261).",
    )

    # #676 Phase A: Renown system fields. Five prestige sources (denormalized
    # for cheap read), plus the cached total. Sources are updated event-driven
    # in subsequent phases (B+); Phase A just establishes the schema and the
    # cron decay infrastructure for fame. All fields default to 0; existing
    # personas don't need backfill.
    prestige_from_dwellings = models.BigIntegerField(
        default=0,
        help_text=(
            "Denormalized prestige from owned/tenanted dwellings (Phase D wires "
            "the polish-flow updates). Signed — can drop on decay or scandal."
        ),
    )
    prestige_from_items = models.BigIntegerField(
        default=0,
        help_text=(
            "Denormalized prestige from equipped/displayed items (Phase F wires "
            "the equipment-flow updates). Signed — can drop on item loss."
        ),
    )
    prestige_from_orgs = models.BigIntegerField(
        default=0,
        help_text=(
            "Denormalized prestige from org memberships (Phase C wires the "
            "rank-weighted outflow from each org). Signed."
        ),
    )
    prestige_from_deeds = models.BigIntegerField(
        default=0,
        help_text=(
            "Permanent accumulated prestige from Renown event deeds (Phase B "
            "wires the event-fire awards). Signed — rare scandal awards subtract."
        ),
    )
    prestige_from_fashion = models.BigIntegerField(
        default=0,
        help_text=(
            "Denormalized prestige from fashion presentations at events (#514). "
            "Recomputed from FashionPresentation acclaim. Signed."
        ),
    )
    total_prestige = models.BigIntegerField(
        default=0,
        help_text=(
            "Denormalized sum of the five prestige source fields. Updated "
            "whenever any source field is written. Signed."
        ),
    )
    fame_points = models.BigIntegerField(
        default=0,
        help_text=(
            "Current fame buffer for this persona. Event-augmented (renown "
            "fires + legend spreads) and cron-decayed (5 + 5% per IC day). "
            "Floors at 0. The derived fame_tier field is recomputed on every "
            "write to this field."
        ),
    )
    fame_tier = models.CharField(
        max_length=20,
        choices=FameTier.choices,
        default=FameTier.NORMAL,
        help_text=(
            "Derived display tier — Normal / Talked About / Celebrity / "
            "Household Name / World Famous. Recomputed whenever fame_points "
            "is written; UI reads this directly. Multiplier lookup lives in "
            "societies.constants.FAME_TIER_MULTIPLIERS."
        ),
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["character_sheet", "name"],
                name="unique_persona_name_per_character",
            ),
            models.UniqueConstraint(
                fields=["character_sheet"],
                condition=models.Q(persona_type="primary"),
                name="unique_primary_persona_per_character_sheet",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.get_persona_type_display()})"

    @PrunedCachedProperty
    def cached_properties(self) -> list:
        """The property tags on this face, loaded once (#5350).

        The one property reader asks it for every holder presenting as this face. Every writer
        of ``properties`` drops it through ``forget_listed_properties``
        (``world.mechanics.property_reader``): the admin's ``save_related``. A deleted
        property drops out on read.
        """
        return list(self.properties.all())

    @PrunedCachedProperty
    def cached_trait_descriptors(self) -> list:
        """This face's words and values for appearance traits, with the trait and option
        joined in, loaded once (#5403). Cleared by any ``PersonaTraitDescriptor`` save or
        delete (``PopsParentRowsMixin``) and by this persona's own save."""
        return list(self.trait_descriptors.select_related("trait", "option"))

    @PrunedCachedProperty
    def cached_details_box(self) -> list:
        """This face's details box as a list of none or one, with its claims joined in,
        loaded once (#5403). Cleared by any ``DetailsBox`` save or delete."""
        from world.forms.models import DetailsBox  # noqa: PLC0415

        return list(
            DetailsBox.objects.filter(persona=self).select_related(
                "shown_species", "shown_gender", "shown_pronouns", "shown_height_band"
            )
        )

    @PrunedCachedProperty
    def cached_shown_perks(self) -> list:
        """The held perks switched on for this face, loaded once (#5403). Cleared by any
        ``ThreadPerkShown`` save or delete (``PopsParentRowsMixin``)."""
        return list(self.shown_perks.order_by("pk"))

    @PrunedCachedProperty
    def cached_organization_memberships(self) -> list:
        """The organizations this face belongs to now, loaded once (#5557). A membership
        that was left or ended in exile before the load is left out. Cleared by any
        ``OrganizationMembership`` save or delete (``PopsParentRowsMixin``)."""
        return list(self.organization_memberships.filter(left_at=None, exiled_at=None))

    @PrunedCachedProperty
    def cached_heat_rows(self) -> list:
        """This face's pursuit heat in every area, loaded once (#5557). Cleared by any
        ``PersonaHeat`` save or delete (``PopsParentRowsMixin``)."""
        return list(self.heat_rows.all())

    @PrunedCachedProperty
    def cached_exile_decrees(self) -> list:
        """The exile decrees on this face that have not been lifted, newest first, loaded
        once (#5557). One that ends later is compared with the clock by the reader. Cleared
        by any ``ExileDecree`` save or delete (``PopsParentRowsMixin``)."""
        return list(self.exile_decrees.filter(lifted_at__isnull=True))

    @PrunedCachedProperty
    def cached_organization_reputations(self) -> list:
        """This face's reputation row with each organization, loaded once (#2731). Only a
        primary or established face has any. Cleared by any ``OrganizationReputation`` save
        or delete (``PopsParentRowsMixin``)."""
        return list(self.organization_reputations.all())

    @PrunedCachedProperty
    def cached_active_regards_held(self) -> list:
        """The opinions of other faces this one holds now, loaded once (#2731). Ended rows
        are left out. Cleared by any ``NpcRegard`` save or delete."""
        from world.npc_services.constants import RegardTargetType  # noqa: PLC0415

        return list(
            self.regards_held.filter(target_type=RegardTargetType.PERSONA, ended_at__isnull=True)
        )

    @property
    def details_box_or_none(self) -> DetailsBox | None:
        """This face's details box, or None, from ``cached_details_box``."""
        rows = self.cached_details_box
        return rows[0] if rows else None

    def save(self, *args: object, **kwargs: object) -> None:
        super().save(*args, **kwargs)
        _pop_sheet_payload_personas(self.character_sheet_id)

    def delete(self, *args: object, **kwargs: object) -> tuple[int, dict[str, int]]:
        sheet_id = self.character_sheet_id
        result = super().delete(*args, **kwargs)
        _pop_sheet_payload_personas(sheet_id)
        return result

    @property
    def is_established_or_primary(self) -> bool:
        """Whether this persona can have relationships, reputation, legend."""
        return self.persona_type in (PersonaType.PRIMARY, PersonaType.ESTABLISHED)

    @property
    def first_name(self) -> str:
        """The first word of this name, which a pose may open with alone; "" when it is no name.

        A mask or another form can open with an ordinary word ("Grey Wolf"), and any face can
        be known by an article ("the Stag") (#5994).
        """
        first = self.name.partition(" ")[0]
        if not self.is_established_or_primary or first.lower() in ("a", "an", "the"):
            return ""
        return first

    @cached_property
    def legend_murmur(self) -> PersonaLegendMurmurHandler:
        """Cached handler for this persona's legend-murmur deed data (#2523)."""
        from world.scenes.legend_murmur_handler import PersonaLegendMurmurHandler  # noqa: PLC0415

        return PersonaLegendMurmurHandler(self)

    def display_ic(self) -> str:
        """Persona name only — what IC observers see."""
        return self.name

    def display_with_history(self) -> str:
        """Add tenure disambiguation when useful.

        - No tenure or first tenure: 'Bob'
        - Later tenure (player_number > 1), name differs from character:
          'Bob (Thomas #2)'
        - Later tenure, name matches character: 'Thomas #2' (collapse redundancy)
        """
        sheet = self.character_sheet
        if sheet is None:
            return self.name
        try:
            entry = sheet.roster_entry
        except ObjectDoesNotExist:
            return self.name
        tenure = entry.current_tenure if entry else None
        if tenure is None or tenure.player_number == 1:
            return self.name
        char_name = sheet.character.db_key
        if self.name == char_name:
            return f"{char_name} #{tenure.player_number}"
        return f"{self.name} ({char_name} #{tenure.player_number})"

    def display_to_staff(self) -> str:
        """Full staff context — persona, character, player number, account.

        - First tenure: 'Bob (Thomas, played by Fred)'
        - Later tenure: 'Bob (Thomas #2, played by Fred)'
        - No current player: 'Bob (Thomas — no current player)'
        """
        sheet = self.character_sheet
        if sheet is None:
            return self.name
        try:
            entry = sheet.roster_entry
        except ObjectDoesNotExist:
            return self.name
        if entry is None:
            return self.name
        char_name = sheet.character.db_key
        tenure = entry.current_tenure
        if tenure is None:
            return f"{self.name} ({char_name} — no current player)"
        if tenure.player_data is None or tenure.player_data.account is None:
            return f"{self.name} ({char_name} — no current player)"
        account_name = tenure.player_data.account.username
        if tenure.player_number == 1:
            return f"{self.name} ({char_name}, played by {account_name})"
        return f"{self.name} ({char_name} #{tenure.player_number}, played by {account_name})"


class PersonaDiscovery(PopsParentRowsMixin, SharedMemoryModel):
    """Records that a character discovered two personas are the same person.

    Stores only raw discovery pairs. A service function handles resolution
    logic (what name to display, transitive chains, etc.).
    """

    # The discoverer's ``cached_persona_discoveries`` list (#5403).
    parent_cached_rows: ClassVar[list[tuple[str, str]]] = [
        ("discovered_by", "cached_persona_discoveries")
    ]

    persona = models.ForeignKey(
        Persona,
        on_delete=models.PROTECT,
        related_name="discoveries_as_subject",
        help_text="The persona that was identified/encountered (lower PK for normalization)",
    )
    linked_to = models.ForeignKey(
        Persona,
        on_delete=models.PROTECT,
        related_name="discoveries_as_linked",
        help_text="The persona they were discovered to be the same person as (higher PK)",
    )
    discovered_by = models.ForeignKey(
        CHARACTER_SHEET_MODEL,
        on_delete=models.CASCADE,
        related_name="persona_discoveries",
        help_text="The character who figured out these two personas are the same person",
    )
    discovered_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["persona", "linked_to", "discovered_by"],
                name="unique_persona_discovery",
            ),
            models.CheckConstraint(
                check=models.Q(persona_id__lt=models.F("linked_to_id")),
                name="persona_discovery_normalized_order",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.discovered_by} knows {self.persona.name} = {self.linked_to.name}"

    def clean(self) -> None:
        super().clean()
        if (
            self.persona_id is not None
            and self.linked_to_id is not None
            and self.persona_id > self.linked_to_id
        ):
            self.persona_id, self.linked_to_id = self.linked_to_id, self.persona_id

    def save(self, *args: object, **kwargs: object) -> None:
        if (
            self.persona_id is not None
            and self.linked_to_id is not None
            and self.persona_id > self.linked_to_id
        ):
            self.persona_id, self.linked_to_id = self.linked_to_id, self.persona_id
        super().save(*args, **kwargs)


class Block(SharedMemoryModel):
    """One player blocking another, persona-scoped by default (#1278).

    The blocker (``owner``) blocks ``blocked_player``. By default the coded block is the exact
    ``blocker_persona`` ↔ ``blocked_persona`` pair; ``account_level=True`` is the blocker's
    conscious opt-in to have *all* of their characters block the target. Keyed on PlayerData
    (account), so the block follows the *person*: a character re-rostered to a different player
    no longer matches, and the original player returning re-activates it.

    **Anti-derivation (#1278):** coded enforcement is for the exact blocked pair (or account-level
    blocker side) only. The blocked player's *other* identities get a separate awareness + staff
    flag layer — never coded effects the blocker could observe and use to derive their alts.

    **Cron-delayed clear:** lifting a block sets ``pending_removal_at`` to a future cron tick; the
    block stays active until then (kills the lift → snipe → re-block pattern), and a cron finalizes
    removal. Slice 1 is the model + resolution; the visibility/interaction wiring, the Mute sibling,
    the awareness/flag layer, and the cron job are follow-up slices.

    Supersedes the unwired account-level ``evennia_extensions.PlayerBlockList`` (removed).
    """

    owner = models.ForeignKey(
        PLAYER_DATA_MODEL,
        on_delete=models.CASCADE,
        related_name="blocks_made",
        help_text="The player who created the block (the blocker).",
    )
    blocked_player = models.ForeignKey(
        PLAYER_DATA_MODEL,
        on_delete=models.CASCADE,
        related_name="blocks_received",
        help_text="The player being blocked.",
    )
    blocker_persona = models.ForeignKey(
        Persona,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="blocks_from",
        help_text="The face the blocker blocked from; null when account_level (all their faces).",
    )
    blocked_persona = models.ForeignKey(
        Persona,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="blocks_against",
        help_text="The face that was blocked (shown on the blocker's block list).",
    )
    account_level = models.BooleanField(
        default=False,
        help_text="Opt-in: all of the blocker's characters block the target.",
    )
    pending_removal_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text=(
            "When a lifted block finalizes (cron). The block stays active until then; "
            "null means it has not been lifted."
        ),
    )
    reason = models.CharField(max_length=200, blank=True, help_text="Optional reason.")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["owner", "blocked_player", "blocker_persona", "blocked_persona"],
                name="unique_block_pair",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.owner} blocks {self.blocked_player}"

    @property
    def is_active(self) -> bool:
        """Active unless a lift grace period has already elapsed."""
        return self.pending_removal_at is None or self.pending_removal_at > timezone.now()


class Friendship(PopsParentRowsMixin, SharedMemoryModel):
    """An OOC friend designation — a trusted-RP-partner list, Block's positive twin (#1727).

    This is an **out-of-character** list (MMO friends-list style: people you like, have chemistry
    with, want to keep playing), **entirely separate from the IC relationship tracker** — a friend
    is NOT "positive affection". It drives login/logoff watch alerts and the ``FRIENDS_WHITELIST``
    consent mode (#1698).

    **Symmetric per-tenure scoping** — a friendship binds *this player's run of character A*
    (``friender_tenure``) to *that player's run of character B* (``friend_tenure``). Tenure on both
    sides makes it **re-roster-safe both ways** (the bond dies when either character is re-rostered
    to a different player) and **alt-private** (friending from character A never marks your other
    characters, and the target is a character, not the person behind it — neither side outs alts).
    "Friend from all my characters" fans out into one row per *your current tenure*, each
    independently removable.

    **The friend end is a face** (#5403, ADR-5403-E): ``friend_persona`` is the face that was
    shown when the friend was added, and ``friend_tenure`` the run of the player behind it.
    Access, alerts and admission follow that face alone.
    """

    # The friender tenure's ``cached_friendships_made`` list (#5403).
    parent_cached_rows: ClassVar[list[tuple[str, str]]] = [
        ("friender_tenure", "cached_friendships_made")
    ]

    friender_tenure = models.ForeignKey(
        ROSTER_TENURE_MODEL,
        on_delete=models.CASCADE,
        related_name="friendships_made",
        help_text="The friender's tenure (this player's run of the character that friended).",
    )
    friend_tenure = models.ForeignKey(
        ROSTER_TENURE_MODEL,
        on_delete=models.CASCADE,
        related_name="friendships_received",
        help_text="The friended character's tenure (a specific player's run of that character).",
    )
    friend_persona = models.ForeignKey(
        "arxii.Persona",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="friendships_naming",
        help_text="The face that was friended.",
    )
    friend_face_name = models.CharField(
        max_length=255,
        blank=True,
        default="",
        db_default="",
        help_text="The friended face's name, still shown if that face is removed.",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["friender_tenure", "friend_tenure", "friend_persona"],
                condition=models.Q(friend_persona__isnull=False),
                name="unique_friendship_face",
            ),
        ]
        indexes = [models.Index(fields=["friend_tenure"])]

    def __str__(self) -> str:
        return f"{self.friender_tenure} → {self.shown_name}"

    def save(self, *args: object, **kwargs: object) -> None:
        if self.friend_persona is not None and not self.friend_face_name:
            self.friend_face_name = self.friend_persona.name
        super().save(*args, **kwargs)

    @property
    def shown_name(self) -> str:
        """The friended face's name; the stored one once the face is removed."""
        if self.friend_persona is not None:
            return self.friend_persona.name
        return self.friend_face_name


class Mute(SharedMemoryModel):
    """One player filtering a persona out of their own view (#1278) — the lighter sibling of Block.

    Unlike Block, Mute is **one-way, persona-scoped by default, and purely cosmetic**: it only
    changes what the muter sees, the muted player is never aware, and there is no interaction ban
    or sheet lockout. The muter chooses whether it hides the persona's IC content, OOC content, or
    both. Fully reversible. No anti-derivation concern — nothing about it is observable to the
    muted party.

    **Account-level (#2996):** ``muted_player`` is the blocked-player counterpart Block already
    had — a nullable ``PlayerData`` FK, snapshotted at creation exactly like ``Block
    .blocked_player`` (stable under re-rostering; never re-derived from ``muted_persona`` at query
    time). ``account_level=True`` opts into filtering *every* character the snapshotted player
    plays, not just the named persona. Nullable because there is no data migration — mutes created
    before #2996 keep ``muted_player=None`` and stay persona-scoped, unaffected.
    """

    owner = models.ForeignKey(
        PLAYER_DATA_MODEL,
        on_delete=models.CASCADE,
        related_name="mutes_made",
        help_text="The player who muted (the muter).",
    )
    muted_persona = models.ForeignKey(
        Persona,
        on_delete=models.CASCADE,
        related_name="muted_by",
        help_text="The face the muter no longer wants to see.",
    )
    muted_player = models.ForeignKey(
        PLAYER_DATA_MODEL,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="mutes_received",
        help_text=(
            "The player behind muted_persona, snapshotted at creation (like "
            "Block.blocked_player) — null for mutes created before #2996. Read by "
            "account_muted() for the account_level path; never re-derived at query time."
        ),
    )
    account_level = models.BooleanField(
        default=False,
        help_text="Opt-in: filter every character the muted player plays, not just this face.",
    )
    mute_ic = models.BooleanField(default=True, help_text="Hide this persona's IC content.")
    mute_ooc = models.BooleanField(default=True, help_text="Hide this persona's OOC content.")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["owner", "muted_persona"], name="unique_mute"),
        ]

    def __str__(self) -> str:
        return f"{self.owner} mutes {self.muted_persona.name}"


class BlockContactFlag(SharedMemoryModel):
    """A blocked player attempted contact with the blocker — flagged for staff (#1278).

    The coded block prevents the *exact* blocked pair; a blocked player using **another identity**
    to reach the blocker is circumvention, which the anti-derivation rule deliberately does NOT
    code-prevent (that would leak the alt). Instead the attempt is recorded here for staff — who
    see real identities — with **zero signal to either player**. Anchored on accounts + the personas
    worn so staff can derive the full identity chain.
    """

    blocker_account = models.ForeignKey(
        ACCOUNT_MODEL,
        on_delete=models.CASCADE,
        related_name="+",
        help_text="The account that did the blocking (the target of the contact attempt).",
    )
    blocked_account = models.ForeignKey(
        ACCOUNT_MODEL,
        on_delete=models.CASCADE,
        related_name="+",
        help_text="The blocked account that attempted contact (the initiator).",
    )
    initiator_persona = models.ForeignKey(
        Persona,
        on_delete=models.CASCADE,
        related_name="+",
        help_text="The face the blocked player used to attempt contact.",
    )
    target_persona = models.ForeignKey(
        Persona,
        on_delete=models.CASCADE,
        related_name="+",
        help_text="The blocker's face they tried to contact.",
    )
    scene = models.ForeignKey(
        Scene,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        help_text="The scene the attempt occurred in, if any.",
    )
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    resolved = models.BooleanField(
        default=False, help_text="Whether staff have reviewed this flag."
    )

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"contact-flag: {self.blocked_account_id} → {self.blocker_account_id}"


class InteractionThread(SharedMemoryModel):
    """One exchange, nested the way a mailing list nests (#3787).

    The answered row is a MEMBER of the thread, and the ANCHOR is simply its
    first member - the pose everything else here is answering. There is no
    anchor column: ``id`` comes from a single sequence
    (``arxii_interaction_id_seq``, owned by the partitioned table, with every
    partition defaulting from it), so it is globally unique and monotonic across
    partitions. That is one unambiguous total order, and ``min(id)`` over the
    members is the anchor, needing no tiebreak and no denormalized copy.

    Answering a row that is NOT already its thread's anchor NESTS a thread: the
    answered row MOVES into the new thread, whose ``parent`` is the thread it came
    from. So provenance survives the move - the parent thread is what the row's old
    membership is replaced by. ``parent`` is the only structural link stored, and
    the only one not derivable from anything else. The top of the tree is a walk up
    it, and the approved spec keeps nesting shallow, so it is derived per page
    rather than copied onto every row where the copy could drift.

    Rendering ONE thread therefore means its own members PLUS the first member of
    each child thread, since that first member is the row that sat here until it
    was answered. A reader grouping a whole exchange by its derived root gets this
    for free, because every thread in the tree shares that root.
    """

    class HolderKind(models.TextChoices):
        SCENE = "scene", "Scene"
        PLACE = "place", "Place"
        WHISPER = "whisper", "Whisper"

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    parent = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="child_threads",
    )
    holder_kind = models.CharField(max_length=20, choices=HolderKind.choices)
    holder_id = models.PositiveBigIntegerField(null=True, blank=True)
    room_id = models.PositiveBigIntegerField(null=True, blank=True)
    scene_id = models.PositiveBigIntegerField(null=True, blank=True)
    party_key = models.TextField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(holder_kind="scene")
                    & Q(holder_id__isnull=False)
                    & Q(scene_id__isnull=False)
                    & Q(room_id__isnull=True)
                    & Q(party_key__isnull=True)
                )
                | (
                    Q(holder_kind="place")
                    & Q(holder_id__isnull=False)
                    & Q(room_id__isnull=False)
                    & Q(party_key__isnull=True)
                )
                | (
                    Q(holder_kind="whisper")
                    & Q(holder_id__isnull=True)
                    & Q(room_id__isnull=True)
                    & Q(scene_id__isnull=True)
                    & Q(party_key__isnull=False)
                ),
                name="interaction_thread_holder_shape",
            )
        ]


_ephemeral_counter = itertools.count()


def ephemeral_interaction_id(sent_at: datetime) -> int:
    """A negative id for content that is pushed live and never stored.

    Built from the send time and a counter, so no two share one and none is a row's.
    """
    counter = next(_ephemeral_counter) % 1000
    return -(int(sent_at.timestamp() * 1000) * 1000 + counter)


class Interaction(SharedMemoryModel):
    """An atomic IC interaction — one writer, one piece of content, one audience.

    Created automatically whenever a character poses, emits, says, whispers,
    shouts, or takes a mechanical action. The universal building block of RP
    recording. Scenes are optional containers; interactions exist independently.
    """

    thread = models.ForeignKey(
        "arxii.InteractionThread",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="interactions",
    )
    persona = models.ForeignKey(
        Persona,
        on_delete=models.PROTECT,
        related_name="interactions_written",
        help_text="How the writer appeared at this moment. Always set — every "
        "interaction has a persona, even if it's just the character's primary persona.",
    )
    writer_account = models.ForeignKey(
        ACCOUNT_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "The account that wrote this, pinned at creation (#1219). Party identity for "
            "private-content log visibility — stable across persona hand-offs, so an "
            "inheriting player is never treated as a party to the prior player's whispers."
        ),
    )
    scene = models.ForeignKey(
        Scene,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="interactions",
        help_text="Scene container if one was active",
    )
    place = models.ForeignKey(
        "arxii.Place",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="interactions",
        help_text="Sub-location where this interaction occurred",
    )
    room = models.ForeignKey(
        "arxii.RoomProfile",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "The room a scene-less line was written in (#5482), so conversations in "
            "different rooms stay apart. Null for a line in a scene (the scene holds it) "
            "and for lines written before this column existed."
        ),
    )
    target_personas = models.ManyToManyField(
        Persona,
        blank=True,
        through="InteractionTargetPersona",
        related_name="interactions_targeted",
        help_text="Explicit IC targets for thread derivation",
    )
    content = models.TextField(
        help_text="The actual written text of the interaction",
    )
    mode = models.CharField(
        max_length=20,
        choices=InteractionMode.choices,
        default=InteractionMode.POSE,
        help_text="The type of IC interaction",
    )
    language = models.ForeignKey(
        "arxii.Language",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        help_text="Spoken language; null = universal/untagged (poses, emits, pre-#2993 rows).",
    )
    visibility = models.CharField(
        max_length=20,
        choices=InteractionVisibility.choices,
        default=InteractionVisibility.DEFAULT,
        help_text="Privacy override — can only escalate, never reduce",
    )
    pose_kind = models.CharField(
        max_length=16,
        choices=PoseKind.choices,
        default=PoseKind.STANDARD,
        db_index=True,
        help_text=(
            "Classifies the pose as standard, entry, or departure. "
            "Set by the +enter command (future) or scene-entry hook. "
            "Spec C reads ENTRY to filter scene-entry-endorsement targets."
        ),
    )
    vote_count = models.PositiveIntegerField(
        default=0,
        help_text=(
            "Retired weekly vote counter. #3738 replaced votes with nominations, which "
            "are invisible and counted from their own rows; nothing writes this any "
            "more. The column stays because the interaction partition DDL "
            "(scenes/sql/partition_interaction_*.sql) pins it."
        ),
    )
    strain_committed = models.PositiveIntegerField(
        default=0,
        help_text=(
            "Canonical post-resolution audit of strain the player actually "
            "committed for this action. Populated for both clash and non-clash."
        ),
    )
    strain_effective = models.PositiveIntegerField(
        default=0,
        help_text="Strain actually paid after non-lethal resource clamping.",
    )
    strain_power_bonus = models.PositiveIntegerField(
        default=0,
        help_text="One-time power bonus derived from effective strain.",
    )
    fury_committed = models.ForeignKey(
        "arxii.FuryTier",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        help_text="Post-resolution audit of the realized Fury tier (clash + non-clash).",
    )
    attributed_companion = models.ForeignKey(
        "arxii.Companion",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        help_text=(
            "Cosmetic pose attribution (#3294): when set, the feed renders this bonded "
            "companion as the visible actor with an owner tell, e.g. a wolfhound's growl "
            "attributed to the wolfhound. Authorship — block/mute/consent/moderation — "
            "stays entirely on `persona`, which is always the companion's OWNER; this "
            "field is never a substitute writer and never affects visibility filtering."
        ),
    )
    timestamp = models.DateTimeField(auto_now_add=True, db_index=True)

    objects = InteractionManager()

    # Who a row that is never stored is told to; a stored row's receivers are rows.
    unstored_receivers: tuple[Persona, ...] = ()

    class Meta:
        # NO ordering — cursor pagination handles it. Default ordering on a
        # partitioned table forces cross-partition merge-sorts on every query.
        indexes = [
            models.Index(fields=["persona", "timestamp"]),
            models.Index(fields=["scene", "timestamp"]),
            # Fast exclusion of very_private for staff queryset
            models.Index(
                fields=["timestamp"],
                name="interaction_very_private_idx",
                condition=models.Q(visibility="very_private"),
            ),
            # Organic grid RP (no scene) queries
            models.Index(
                fields=["timestamp"],
                name="interaction_no_scene_idx",
                condition=models.Q(scene__isnull=True),
            ),
        ]
        constraints = [
            # Mirrors the CHECK (vote_count >= 0) in the partition SQL so
            # makemigrations stays in sync with the raw DDL.
            models.CheckConstraint(
                check=models.Q(vote_count__gte=0),
                name="interaction_vote_count_nonnegative",
            ),
        ]

    def __str__(self) -> str:
        content_preview = str(self.content)[:50]
        return f"{self.persona.name}: {content_preview}..."

    @classmethod
    def unstored(cls, **fields: object) -> Interaction:
        """A row of an ephemeral scene: delivered like any other row, and never written.

        Its id is negative and set after construction, so the identity map never holds it.
        Every cached row list starts empty, so reading one asks the database nothing; its
        targets and rolls are added to those lists, its receivers to ``unstored_receivers``.
        """
        row = cls(**fields)
        row.timestamp = timezone.now()
        row.pk = ephemeral_interaction_id(row.timestamp)
        for name, attribute in vars(cls).items():
            if isinstance(attribute, PrunedCachedProperty):
                setattr(row, name, [])
        return row

    #: The child lists the live feed row reads. Each child model clears its
    #: interaction's cached lists when one of its rows is saved.
    _LISTS_EMPTY_AT_INSERT: ClassVar[tuple[str, ...]] = (
        "cached_reactions",
        "cached_endorsements",
        "cached_reaction_windows",
        "cached_resonance_reaches",
        "cached_dramatic_moment_tags",
        "cached_act_marks",
    )

    def start_without_children(self) -> None:
        """Give a row that was just inserted empty child lists (#5557).

        No reaction, endorsement, reaction window, resonance reach, dramatic-moment tag
        or act mark can point at a row that did not exist a moment ago, so pushing the
        new row to the room asks the database for none of them. A child saved later
        clears the list it belongs in.
        """
        for name in self._LISTS_EMPTY_AT_INSERT:
            setattr(self, name, [])

    @property
    def is_unstored(self) -> bool:
        """Whether this row exists only in memory (see ``unstored``)."""
        return self.pk is not None and self.pk < 0

    @property
    def stored(self) -> Interaction | None:
        """The row a foreign key may point at: None for a row that is never stored."""
        return None if self.is_unstored else self

    def save(self, *args: object, **kwargs: object) -> None:
        """Write the row. A row of an ephemeral scene is never written."""
        if self.is_unstored:
            return
        super().save(*args, **kwargs)

    @PrunedCachedProperty
    def cached_receivers(self) -> list[InteractionReceiver]:
        """Receiver records, fed by Prefetch(to_attr='cached_receivers')."""
        from world.scenes.place_models import InteractionReceiver  # noqa: PLC0415

        return list(InteractionReceiver.objects.filter(interaction=self))

    @PrunedCachedProperty
    def cached_interaction_targets(self) -> list[InteractionTargetPersona]:
        """Target rows with their persona, fed by Prefetch(to_attr='cached_interaction_targets').

        The feed prefetches these rows, never ``target_personas`` itself: Persona is
        identity-mapped, so an m2m prefetch hands back one shared instance for a persona
        two rows on the page both target, and Django files it under whichever row it
        read last. The card and its outcome line both tag the target, so the card lost
        its tag (#4802). A through row exists once, so it files under its own row.
        """
        return list(self.interaction_targets.select_related("persona"))

    @PrunedCachedProperty
    def cached_target_personas(self) -> list[Persona]:
        """Target personas, read off ``cached_interaction_targets`` (no query once fed)."""
        return [row.persona for row in self.cached_interaction_targets]

    @PrunedCachedProperty
    def cached_favorites(self) -> list[InteractionFavorite]:
        """Favorites, fed by Prefetch(to_attr='cached_favorites')."""
        return list(self.favorites.all())

    @PrunedCachedProperty
    def cached_reactions(self) -> list[InteractionReaction]:
        """Reactions, fed by Prefetch(to_attr='cached_reactions')."""
        return list(self.reactions.all())

    @PrunedCachedProperty
    def cached_action_links(self) -> list[InteractionAction]:
        """InteractionAction bridge rows for this POSE, fed by Prefetch(to_attr=)."""
        return list(
            InteractionAction.objects.filter(pose=self).select_related("action_interaction")
        )

    @PrunedCachedProperty
    def cached_endorsements(self) -> list[PoseEndorsement]:
        """Endorsements on this pose, fed by the interaction feed's Prefetch
        (see ``world/scenes/interaction_views.py``, ``to_attr`` "cached_endorsements")."""
        return list(
            self.endorsements.select_related(
                "endorser_sheet",
                "endorser_persona__character_sheet__active_alternate_self__alternate_self",
                "endorser_persona__character_sheet__form_state__active_fake_overlay",
                "resonance",
            )
        )

    @PrunedCachedProperty
    def cached_resonance_reaches(self) -> list[PoseResonanceReach]:
        """The resonance this pose reached for (#5308), a list of at most one row.

        Fed by the interaction feed's ``Prefetch`` (``to_attr`` "cached_resonance_reaches"),
        and a live query on first read otherwise. A list so it works as a ``to_attr`` target.
        """
        return list(self.resonance_reaches.select_related("resonance"))

    @PrunedCachedProperty
    def cached_act_marks(self) -> list[RecordedAct]:
        """The acts this pose marked (#5327), each with the grant it paid and its resonance.

        A pose carries at most one mark. Fed by the interaction feed's ``Prefetch`` (``to_attr``
        "cached_act_marks"), and a live query on first read otherwise. A list so it works as a
        ``to_attr`` target. A mark and an undo clear it (``RecordedAct`` is a
        ``RelatedCacheClearingMixin`` on its pose; ``undo_resonance_grant`` clears it too).
        """
        return list(
            self.marked_acts.select_related("marked_grant__resonance", "marked_grant__nullified_by")
        )

    @PrunedCachedProperty
    def cached_tagged_checks(self) -> list[TaggedCheck]:
        """The tagged checks recorded on this row (#5381), each with its goal and quirk.

        What its writer said the row, or a roll on it, is about, and whether a reverie was
        spent. Fed by the interaction feed's ``Prefetch`` (``to_attr``
        "cached_tagged_checks"), and a live query on first read otherwise. A tagged check's
        save and delete clear it. Never serialized as it stands: who may read which part is
        decided by ``world.quirks.readers.check_context_payload``.
        """
        return list(self.tagged_checks.select_related("goal", "quirk").order_by("pk"))

    @property
    def cached_resonance_reach(self) -> PoseResonanceReach | None:
        """The one reach this pose carries, or None when it named no resonance (#5308)."""
        return next(iter(self.cached_resonance_reaches), None)

    @PrunedCachedProperty
    def cached_reaction_windows(self) -> list[ReactionWindow]:
        """Reaction windows on this interaction, fed by Prefetch(to_attr=)."""
        from world.scenes.reaction_models import ReactionWindow  # noqa: PLC0415

        return list(ReactionWindow.objects.filter(interaction=self))

    @PrunedCachedProperty
    def cached_dramatic_moment_tags(self) -> list[DramaticMomentTag]:
        """GM dramatic-moment tags, fed by the ``to_attr``
        "cached_dramatic_moment_tags" Prefetch."""
        from world.magic.models.dramatic_moment import DramaticMomentTag  # noqa: PLC0415

        return list(
            DramaticMomentTag.objects.filter(interaction=self).select_related("moment_type")
        )

    @PrunedCachedProperty
    def cached_combat_check_outcomes(self) -> list[ConsequenceOutcome]:
        """Recorded rolls linked to this row as combat outcomes, by pk.

        Fed by the interaction feed's ``Prefetch`` (``to_attr`` "cached_combat_check_outcomes");
        a live query on first read otherwise. A recorded roll's save and delete clear it.
        """
        return list(
            self.consequence_outcomes.select_related(
                "check_type", "outcome", "selected_consequence"
            ).order_by("pk")
        )

    @PrunedCachedProperty
    def cached_action_check_outcomes(self) -> list[ConsequenceOutcome]:
        """Recorded rolls linked to this row as scene action outcomes, by pk.

        Fed by the interaction feed's ``Prefetch`` (``to_attr`` "cached_action_check_outcomes");
        a live query on first read otherwise. A recorded roll's save and delete clear it.
        """
        return list(
            self.action_consequence_outcomes.select_related(
                "check_type", "outcome", "selected_consequence"
            ).order_by("pk")
        )

    @PrunedCachedProperty
    def cached_prompt_narrations(self) -> list[GMPromptNarration]:
        """GM-prompt narration links for this row (#4101), fed by a ``to_attr``-targeted Prefetch.

        ``link_prompt_narration`` (``world.gm.prompt_services``) seeds this
        cache directly on a just-created row, so the live push's
        ``narrated_event_payload`` peek never queries. A row read back later
        (REST, a re-fetch) relies on the caller's own ``to_attr``-targeted Prefetch.
        """
        from world.gm.models import GMPromptNarration  # noqa: PLC0415

        return list(
            GMPromptNarration.objects.filter(interaction=self).select_related(
                "prompt__character_sheet"
            )
        )

    @PrunedCachedProperty
    def cached_round_actions(self) -> list[CombatRoundAction]:
        """This ACTION interaction's CombatRoundAction rows, fed by the ``to_attr``
        "cached_round_actions" Prefetch (``world/scenes/interaction_views.py``).

        Unlike this file's other cached properties, ``related_cache_fields`` on
        ``CombatRoundAction`` is the PRIMARY invalidation mechanism here, not a
        fallback behind direct write-site mutation — combat resolution has 16
        scattered write sites, too many to mutate individually (#3816 Decision 5).
        """
        from world.combat.models import CombatRoundAction  # noqa: PLC0415

        return list(
            CombatRoundAction.objects.filter(interaction=self).select_related(
                "focused_opponent_target"
            )
        )


class InteractionFavorite(RelatedCacheClearingMixin, SharedMemoryModel):
    """Private bookmark for a cherished RP moment.

    Purely private — no other player sees what you bookmarked. Social feedback
    (kudos, pose voting, reactions) is handled by separate systems.
    """

    related_cache_fields: ClassVar[list[str]] = ["interaction"]

    interaction = models.ForeignKey(
        Interaction,
        on_delete=models.CASCADE,
        related_name="favorites",
        db_constraint=False,
        help_text="The bookmarked interaction",
    )
    timestamp = models.DateTimeField(
        help_text="Denormalized from interaction — required for composite FK "
        "with partitioned table",
    )
    roster_entry = models.ForeignKey(
        "arxii.RosterEntry",
        on_delete=models.CASCADE,
        related_name="favorited_interactions",
        help_text="The player who bookmarked this",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["interaction", "roster_entry"],
                name="unique_favorite_per_interaction",
            ),
        ]

    def __str__(self) -> str:
        return f"Favorite: interaction {self.interaction_id} by {self.roster_entry}"


class InteractionReaction(RelatedCacheClearingMixin, SharedMemoryModel):
    """Emoji reaction on an interaction.

    Originally intended as a temporary bridge model, but now fully integrated
    with the API layer (viewset, serializer, filters), frontend components,
    admin, factories, and tests. #2161 resolved the "will this get merged into
    kudos/voting?" question raised in this docstring's earlier revisions:
    reactions stay their own axis (see ADR-0115) — expression + an ambient
    relationship bump (``ReactionEmoji.valence``) — distinct from kudos
    (graciousness, ``award_kudos``) and nominations (popularity/ranking,
    ``Nomination``, #3738). No migration is planned; this model is the permanent
    home for emoji reactions, not a bridge.
    """

    related_cache_fields: ClassVar[list[str]] = ["interaction"]

    interaction = models.ForeignKey(
        Interaction,
        on_delete=models.CASCADE,
        related_name="reactions",
        db_constraint=False,
        help_text="The interaction being reacted to",
    )
    timestamp = models.DateTimeField(
        help_text="Denormalized from interaction for composite FK with partitioned table",
    )
    account = models.ForeignKey(
        ACCOUNT_MODEL,
        on_delete=models.CASCADE,
        related_name="interaction_reactions",
    )
    emoji = models.CharField(max_length=32)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["interaction", "account", "emoji"],
                name="unique_interaction_reaction",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.account} reacted {self.emoji} to interaction {self.interaction_id}"


class InteractionReadReceipt(SharedMemoryModel):
    """Private, cross-device record that an account has read a pose.

    The partitioned Interaction table has the candidate key `(id, timestamp)`.
    Django does not support a ForeignKey to that composite key, so this model
    stores the two columns explicitly. Database integrity is enforced by the
    PostgreSQL composite FK migration; never serialize this row to any viewer
    other than the reading account (#3759 Decision 7).
    """

    interaction_id = models.BigIntegerField(help_text="The pose marked read")
    interaction = CompositeForeignKey(
        Interaction,
        from_fields=("interaction_id", "timestamp"),
        to_fields=("id", "timestamp"),
        related_name="read_receipts",
    )
    timestamp = models.DateTimeField(
        help_text="Denormalized from interaction — required for composite FK "
        "with partitioned table",
    )
    account = models.ForeignKey(
        ACCOUNT_MODEL,
        on_delete=models.CASCADE,
        related_name="interaction_read_receipts",
    )
    seen_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["interaction_id", "timestamp", "account"],
                name="unique_read_receipt_per_account",
            ),
        ]

    def resolve_interaction(self) -> Interaction | None:
        """Resolve the referenced interaction by its complete partition key."""
        try:
            interaction = Interaction.objects.get(id=self.interaction_id, timestamp=self.timestamp)
        except Interaction.DoesNotExist:
            return None
        # Evennia's identity map is keyed by scalar id. Refuse a cached row
        # from another timestamp rather than silently misresolving a pair.
        return interaction if interaction.timestamp == self.timestamp else None

    def __str__(self) -> str:
        return f"{self.account} read interaction {self.interaction_id}"


class ReactionEmoji(SharedMemoryModel):
    """Staff-editable catalog of reaction emoji and their relationship valence (#1699).

    Valence NEUTRAL = cosmetic only (the pre-#1699 behavior). Nonzero valence
    additionally fires an ambient relationship bump at the pose's author.
    Playtest decides which emoji survive — that's a data edit here, not a
    deploy.
    """

    emoji = models.CharField(max_length=32, unique=True)
    valence = models.SmallIntegerField(
        choices=ReactionValence.choices,
        default=ReactionValence.NEUTRAL,
        help_text="+1 fires a positive relationship bump, -1 negative, 0 cosmetic only",
    )
    is_active = models.BooleanField(
        default=True,
        help_text="Inactive emoji disappear from the web picker without deleting history",
    )
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "emoji"]

    def __str__(self) -> str:
        return f"{self.emoji} ({self.get_valence_display()})"


class InteractionTargetPersona(RelatedCacheClearingMixin, SharedMemoryModel):
    """Explicit through model for interaction target personas.

    Needed for composite FK compatibility with partitioned Interaction table.
    """

    related_cache_fields: ClassVar[list[str]] = ["interaction"]

    interaction = models.ForeignKey(
        Interaction,
        on_delete=models.CASCADE,
        related_name="interaction_targets",
        db_constraint=False,
    )
    timestamp = models.DateTimeField(
        help_text="Denormalized from interaction for partitioned table FK",
    )
    persona = models.ForeignKey(
        Persona,
        on_delete=models.CASCADE,
        related_name="targeted_in_interactions",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["interaction", "persona"],
                name="unique_target_per_interaction",
            ),
        ]


class InteractionAction(RelatedCacheClearingMixin, SharedMemoryModel):
    """Links a POSE Interaction to the ACTION Interaction(s) it elaborates.

    Pattern A from the unified-combat-ui spec: the bridge points at the
    ACTION-mode Interaction (not the underlying CombatRoundAction /
    ClashContribution directly). The ACTION Interaction is the polymorphic
    join point — different mechanical action types still reach a uniform
    bridge target without contenttypes.
    """

    # Its parent-Interaction FK is named "pose", not "interaction" (#3816) — the
    # generic name would collide with `action_interaction`, the OTHER Interaction
    # FK this bridge row carries.
    related_cache_fields: ClassVar[list[str]] = ["pose"]

    pose = models.ForeignKey(
        INTERACTION_MODEL,
        on_delete=models.CASCADE,
        related_name="action_links",
        db_constraint=False,
        help_text="The POSE Interaction that elaborates the action(s).",
    )
    action_interaction = models.ForeignKey(
        INTERACTION_MODEL,
        on_delete=models.CASCADE,
        related_name="pose_links",
        db_constraint=False,
        help_text="The ACTION Interaction being elaborated.",
    )
    ordering = models.PositiveSmallIntegerField(
        default=0,
        help_text="Display order within the pose (low values render first).",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["pose", "action_interaction"],
                name="unique_action_link_per_pose",
            ),
        ]
        indexes = [
            models.Index(fields=["pose", "ordering"]),
            models.Index(fields=["action_interaction"]),
        ]

    def __str__(self) -> str:
        return f"{self.pose_id} ↔ {self.action_interaction_id}"

    def clean(self) -> None:
        super().clean()
        # NOTE: Django does not call clean() on save(). Callers (e.g. the
        # Phase 2 auto-link service) must invoke full_clean() before save()
        # to enforce these mode invariants.
        if self.pose_id is not None and self.pose.mode != InteractionMode.POSE:
            raise ValidationError({"pose": "Bridge pose must be a POSE-mode Interaction."})
        if (
            self.action_interaction_id is not None
            and self.action_interaction.mode != InteractionMode.ACTION
        ):
            raise ValidationError(
                {"action_interaction": "Linked target must be an ACTION-mode Interaction."}
            )


class PoseSubmission(SharedMemoryModel):
    """Idempotency ledger: (persona, client_request_id) -> the Interaction it produced.

    The interaction reference carries its denormalized timestamp because the
    partitioned Interaction table is identified by ``(id, timestamp)``. Both
    reference columns are null for an accepted ephemeral pose, which has no
    durable Interaction row. Written only on acceptance, inside the same
    transaction as the Interaction it points to (see
    `idempotent_record_interaction` in interaction_services.py).
    Rejections are never recorded here - they are re-validated fresh on every
    attempt. Pruned after 24h by scenes.tasks.pose_submission_cleanup_task; this
    table's steady-state size tracks recent web-submission volume only, never
    total historical Interaction volume.
    """

    persona = models.ForeignKey(
        Persona,
        on_delete=models.CASCADE,
        related_name="pose_submissions",
    )
    client_request_id = models.UUIDField(
        help_text="Client-minted id, reused verbatim on retry of the same attempt.",
    )
    interaction_id = models.BigIntegerField(
        null=True,
        blank=True,
        help_text="The Interaction id this submission produced.",
    )
    interaction = CompositeForeignKey(
        Interaction,
        from_fields=("interaction_id", "timestamp"),
        to_fields=("id", "timestamp"),
        related_name="pose_submissions",
    )
    timestamp = models.DateTimeField(
        null=True,
        blank=True,
        help_text=(
            "Denormalized from interaction; required with interaction for the "
            "partitioned table composite reference. Both are null for ephemeral submissions."
        ),
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["persona", "client_request_id"],
                name="unique_submission_per_persona",
            ),
            models.CheckConstraint(
                check=(
                    models.Q(interaction_id__isnull=True, timestamp__isnull=True)
                    | models.Q(interaction_id__isnull=False, timestamp__isnull=False)
                ),
                name="pose_submission_interaction_timestamp_pair",
            ),
        ]
        indexes = [
            models.Index(fields=["created_at"]),
            models.Index(fields=["interaction_id", "timestamp"], name="posesub_interaction_ts_idx"),
        ]

    def resolve_interaction(self) -> Interaction | None:
        """Resolve the durable interaction by its complete partition key."""
        if self.interaction_id is None or self.timestamp is None:
            return None
        try:
            interaction = Interaction.objects.get(id=self.interaction_id, timestamp=self.timestamp)
        except Interaction.DoesNotExist:
            return None
        # Evennia's identity map is keyed by scalar id. Refuse a cached row
        # from another timestamp rather than silently misresolving a pair.
        return interaction if interaction.timestamp == self.timestamp else None

    def __str__(self) -> str:
        return f"PoseSubmission({self.persona_id}, {self.client_request_id})"


class InteractionPowerLedgerEntry(SharedMemoryModel):
    """One persisted stage entry of a cast's power ledger.

    Child of the ACTION-mode Interaction the cast/action resolved into. The
    transient ``world.magic.types.power_ledger.PowerLedger`` is copied here at
    resolution time so the per-stage breakdown is re-viewable from the log.
    FK uses ``db_constraint=False`` because ``arxii_interaction`` is partitioned.
    """

    interaction = models.ForeignKey(
        INTERACTION_MODEL,
        on_delete=models.CASCADE,
        related_name="power_ledger_entries",
        db_constraint=False,
        help_text="The ACTION-mode Interaction this ledger entry belongs to.",
    )
    ordering = models.PositiveSmallIntegerField(
        default=0,
        help_text="0-based index preserving the ledger's stage order.",
    )
    stage = models.CharField(max_length=20, choices=PowerStage.choices)
    source_label = models.CharField(max_length=120)
    op = models.CharField(max_length=12, choices=LedgerOp.choices)
    amount = models.IntegerField(
        help_text="Signed delta (add) | whole percent (multiply) | target value (set).",
    )
    running_total = models.IntegerField(help_text="Cumulative power after this entry.")

    class Meta:
        ordering = ["ordering"]
        indexes = [models.Index(fields=["interaction", "ordering"])]

    def __str__(self) -> str:
        return f"{self.interaction_id} [{self.ordering}] {self.stage}={self.running_total}"


class InteractionPowerPart(SharedMemoryModel):
    """One row of a cast's power as the player reads it (#5347): "Technique 18", "Pull +4".

    Child of the ACTION-mode Interaction the cast resolved into, saved beside its ledger
    entries so the combat log and a scene's action detail show the same rows the scene cast
    panel does. The first row is the technique's own, which is the rest of the total. Play
    state: purged with the ledger when the scene finishes. The FK uses ``db_constraint=False``
    because ``arxii_interaction`` is partitioned.
    """

    interaction = models.ForeignKey(
        INTERACTION_MODEL,
        on_delete=models.CASCADE,
        related_name="power_parts",
        db_constraint=False,
        help_text="The ACTION-mode Interaction this power row belongs to.",
    )
    ordering = models.PositiveSmallIntegerField(
        default=0, help_text="0-based index; the technique's own row is 0."
    )
    label = models.CharField(max_length=120, help_text="What the part is called.")
    value = models.IntegerField(help_text="The power the part adds (the first: the rest).")

    class Meta:
        ordering = ["ordering"]
        indexes = [models.Index(fields=["interaction", "ordering"])]

    def __str__(self) -> str:
        return f"{self.interaction_id} [{self.ordering}] {self.label}={self.value}"


class SceneSummaryRevision(SharedMemoryModel):
    """A revision in the collaborative summary editing flow for ephemeral scenes.

    All author references use Persona (IC identity), never Account. Players
    editing a summary see 'Revised by The Masked Baron', not 'Revised by steve_2847'.
    """

    scene = models.ForeignKey(
        Scene,
        on_delete=models.CASCADE,
        related_name="summary_revisions",
        help_text="The ephemeral scene this revision belongs to",
    )
    persona = models.ForeignKey(
        Persona,
        on_delete=models.PROTECT,
        related_name="summary_revisions",
        help_text="Who submitted this revision (IC identity, never account)",
    )
    content = models.TextField(
        help_text="The summary text for this revision",
    )
    action = models.CharField(
        max_length=20,
        choices=SummaryAction.choices,
        help_text="Whether this is a submission, edit, or agreement",
    )
    timestamp = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return f"{self.persona.name} {self.action} summary for {self.scene.name}"


class SceneCheckModifier(SharedMemoryModel):
    """
    Defines how a scene's surroundings modify a specific check type.

    Authors use this to express environmental fiction mechanically — a dark
    dungeon imposes a -10 Perception penalty; sacred ground grants +5 to Faith
    checks.  One row per (scene, check_type) pair; multiple check types on the
    same scene each get their own row.

    Surface choice: FK to Scene (not ObjectDB/location) because:
    - Scene is the encapsulating roleplay session already passed by
      combat/scene callers via collect_check_modifiers(scene=...).
    - Location (ObjectDB) is too broad — any game object, not just rooms.
    - A scene represents the active *context* in which a check happens,
      which is exactly what surroundings modifiers should attach to.

    Mirrors ConditionCheckModifier: FK check_type, IntegerField modifier_value,
    UniqueConstraint per (scene, check_type).
    """

    scene = models.ForeignKey(
        Scene,
        on_delete=models.CASCADE,
        related_name="check_modifiers",
        help_text="The scene whose surroundings this modifier describes",
    )
    check_type = models.ForeignKey(
        "arxii.CheckType",
        on_delete=models.CASCADE,
        related_name="scene_check_modifiers",
        help_text="The check type this modifier applies to",
    )
    modifier_value = models.IntegerField(
        help_text="Flat modifier (positive = bonus, negative = penalty)",
    )
    modifier_level = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(1)],
        help_text=(
            "The level these surroundings count at (#4638). With a size it reads the "
            "modifier value table; nothing about the character rolling is read. Blank "
            "keeps the flat value."
        ),
    )
    modifier_size = models.PositiveSmallIntegerField(
        choices=ModifierSize.choices,
        null=True,
        blank=True,
        help_text=(
            "How big this bonus or penalty is for its level (#4638). The flat value's "
            "sign says bonus or penalty. Blank keeps the flat value. Sizes above Major are reached "
            "only through a vow and cannot be authored here."
        ),
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["scene", "check_type"],
                name="scene_check_modifier_unique_scene_check_type",
            ),
        ]

    def __str__(self) -> str:
        sign = "+" if self.modifier_value >= 0 else ""
        return f"{self.scene.name}: {sign}{self.modifier_value} to {self.check_type.name}"

    def clean(self) -> None:
        """Refuse a size above Major, and a level or a size without the other (#4638)."""
        super().clean()
        if is_vow_only_size(self.modifier_size):
            raise ValidationError({"modifier_size": VOW_ONLY_SIZE_REFUSAL})
        if (self.modifier_level is None) != (self.modifier_size is None):
            msg = (
                "Surroundings need both a level and a size to read the value table; "
                "leave both blank to keep the flat value."
            )
            raise ValidationError({"modifier_size": msg})


class SceneRound(AbstractRound):
    """A non-combat round/turn structure anchored to a room.

    Mirrors CombatEncounter's lifecycle without coupling to combat. One active
    (non-completed) round per room.
    """

    room = models.ForeignKey(
        "arxii.RoomProfile",
        on_delete=models.PROTECT,
        related_name="scene_rounds",
        help_text="Room the round takes place in (mirrors CombatEncounter.room).",
    )
    scene = models.ForeignKey(
        "arxii.Scene",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="scene_rounds",
    )
    start_reason = models.CharField(
        max_length=20,
        choices=SceneRoundStartReason.choices,
        default=SceneRoundStartReason.OPT_IN,
    )
    mode = models.CharField(
        max_length=20, choices=SceneRoundMode.choices, default=SceneRoundMode.POSE_ORDER
    )
    advance_quorum_pct = models.PositiveSmallIntegerField(default=60)
    max_actions_per_round = models.PositiveSmallIntegerField(default=1)
    per_target_repeat_lock = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["room"],
                condition=models.Q(
                    status__in=[
                        RoundStatus.DECLARING,
                        RoundStatus.RESOLVING,
                        RoundStatus.BETWEEN_ROUNDS,
                    ]
                ),
                name="one_active_scene_round_per_room",
            ),
        ]

    def __str__(self) -> str:
        return f"SceneRound(room={self.room_id}, round={self.round_number}, {self.status})"


class SceneRoundDefaultsConfig(SharedMemoryModel):
    """Singleton (pk=1) staff-tunable defaults for new scene rounds."""

    objects = ArxSharedMemoryManager()

    default_mode = models.CharField(
        max_length=20, choices=SceneRoundMode.choices, default=SceneRoundMode.POSE_ORDER
    )
    advance_quorum_pct = models.PositiveSmallIntegerField(default=60)
    max_actions_per_round = models.PositiveSmallIntegerField(default=1)
    per_target_repeat_lock = models.BooleanField(default=False)
    anti_spam_seconds = models.PositiveSmallIntegerField(default=5)
    abandonment_grace_rounds = models.PositiveIntegerField(
        default=2,
        help_text=(
            "N action-driven beats an abandoned downed victim waits for rescue before"
            " their fate resolves."
        ),
    )
    sudden_harm_interpose_threshold = models.PositiveIntegerField(
        default=10,
        help_text=(
            "Minimum out-of-combat sudden-harm amount that justifies holding for a"
            " reactive Interpose beat (#1316); below this, harm applies immediately."
        ),
    )
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(
        ACCOUNT_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="scene_round_defaults_updates",
    )

    def __str__(self) -> str:
        return f"SceneRoundDefaultsConfig(pk={self.pk})"


def get_scene_round_defaults_config() -> SceneRoundDefaultsConfig:
    obj = SceneRoundDefaultsConfig.objects.cached_singleton()
    if obj is None:
        obj, _ = SceneRoundDefaultsConfig.objects.get_or_create(pk=1)
    return obj


class FacePlaceholderConfig(SharedMemoryModel):
    """Singleton (pk=1): the one picture a face with no portrait shows (#4889).

    A mask or alternate self a player has not given a portrait shows this image to every
    viewer, so it says nothing about who wears it. Staff choose it in the admin; until they
    do, ``world.conditions.thumbnail_services`` shows the built-in grey silhouette.
    """

    objects = ArxSharedMemoryManager()

    placeholder = models.ForeignKey(
        "arxii.Media",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="face_placeholder_configs",
        limit_choices_to={"player_data__isnull": True},
        help_text="The one picture a face shows when it has no portrait. "
        "Until one is chosen, a plain grey silhouette is shown.",
    )
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(
        ACCOUNT_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="face_placeholder_updates",
    )

    def __str__(self) -> str:
        return "Face placeholder config"


def get_face_placeholder_config() -> FacePlaceholderConfig:
    obj = FacePlaceholderConfig.objects.cached_singleton()
    if obj is None:
        obj, _ = FacePlaceholderConfig.objects.get_or_create(pk=1)
    return obj


class SceneRoundParticipant(PopsParentRowsMixin, SharedMemoryModel):
    """A character taking turns in a SceneRound."""

    # The sheet's ``cached_scene_round_participations`` list (#5403).
    parent_cached_rows: ClassVar[list[tuple[str, str]]] = [
        ("character_sheet", "cached_scene_round_participations")
    ]

    scene_round = models.ForeignKey(
        SceneRound, on_delete=models.CASCADE, related_name="participants"
    )
    character_sheet = models.ForeignKey(
        CHARACTER_SHEET_MODEL,
        on_delete=models.CASCADE,
        related_name="scene_round_participations",
    )
    initiative_order = models.PositiveIntegerField(default=0)
    status = models.CharField(
        max_length=20,
        choices=SceneRoundParticipantStatus.choices,
        default=SceneRoundParticipantStatus.ACTIVE,
    )

    class Meta:
        ordering = ["initiative_order", "pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["scene_round", "character_sheet"],
                name="unique_scene_round_participant",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.character_sheet} in {self.scene_round_id}"


class SceneActionDeclaration(SharedMemoryModel):
    """Consumer-owned bridge: a participant's declared action (or explicit pass) for a
    social scene round. Mirrors combat's ``RoundChallengeDeclaration`` (no polymorphic FK).

    ``is_pass=True`` with null challenge FKs is an explicit pass. A CHALLENGE declaration
    stores ``(challenge_instance, challenge_approach)`` and is re-validated/resolved at
    round resolution via ``get_available_actions`` (mirrors combat's post-pass).
    """

    scene_round = models.ForeignKey(
        "arxii.SceneRound", on_delete=models.CASCADE, related_name="action_declarations"
    )
    round_number = models.PositiveIntegerField()
    participant = models.ForeignKey(
        SCENE_ROUND_PARTICIPANT_MODEL,
        on_delete=models.CASCADE,
        related_name="action_declarations",
    )
    challenge_instance = models.ForeignKey(
        "arxii.ChallengeInstance",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="scene_declarations",
    )
    challenge_approach = models.ForeignKey(
        "arxii.ChallengeApproach",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="scene_declarations",
    )
    target_persona = models.ForeignKey(
        "arxii.Persona",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="targeted_scene_declarations",
    )
    succor_target = models.ForeignKey(
        SCENE_ROUND_PARTICIPANT_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="succor_declarations",
        help_text="The participant this declaration shelters, when maneuver is Succor (#1744).",
    )
    succor_resolution = models.FloatField(
        null=True,
        blank=True,
        help_text="Cached graded outcome of this round's Succor resolution (#1744).",
    )
    interpose_target = models.ForeignKey(
        SCENE_ROUND_PARTICIPANT_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="interpose_declarations",
        help_text="The participant this declaration guards, when maneuver is Interpose (#1316).",
    )
    is_immediate = models.BooleanField(
        default=False,
        help_text=(
            "True for a resolved POSE_ORDER/OPEN action; False for a deferred STRICT declaration."
        ),
    )
    is_pass = models.BooleanField(default=False)
    is_rally = models.BooleanField(
        default=False,
        db_default=False,
        help_text="True for the record that this participant used a Rally this round (#3771).",
    )
    declared_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["participant__initiative_order", "declared_at", "pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["scene_round", "round_number", "participant"],
                condition=models.Q(is_rally=True),
                name="scene_declaration_one_rally_per_round",
            ),
        ]

    def __str__(self) -> str:
        kind = "pass" if self.is_pass else "challenge"
        return f"SceneActionDeclaration({self.participant_id}, r{self.round_number}, {kind})"


class PendingSuddenHarm(SharedMemoryModel):
    """A one-shot out-of-combat damage payload held pending a reactive Interpose beat (#1316).

    Created by ``world.scenes.sudden_harm.arm_or_apply_sudden_harm`` when a bystander is
    present and the harm clears ``SceneRoundDefaultsConfig.sudden_harm_interpose_threshold``.
    Resolved (and deleted) by ``world.scenes.sudden_harm.resolve_pending_interpose_harm`` at
    the bound round's resolution. Multiple unresolved rows may exist per target at once (e.g.
    a single Consequence with two DEAL_DAMAGE effects against the same target) — resolution
    iterates and resolves each independently.
    """

    target_sheet = models.ForeignKey(
        CHARACTER_SHEET_MODEL,
        on_delete=models.CASCADE,
        related_name="pending_sudden_harm",
        help_text="The character this pending harm targets; multiple unresolved rows may exist.",
    )
    scene_round = models.ForeignKey(
        "arxii.SceneRound",
        on_delete=models.CASCADE,
        related_name="pending_sudden_harms",
        help_text="The round bound to resolve this harm.",
    )
    amount = models.PositiveIntegerField(
        help_text="The raw pending damage amount, before any interpose mitigation.",
    )
    damage_type = models.ForeignKey(
        "arxii.DamageType",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="pending_sudden_harm_entries",
        help_text="The damage type, if typed (null = untyped).",
    )
    source_description = models.CharField(
        max_length=200,
        blank=True,
        help_text="Freeform narration of what caused the harm.",
    )
    source_sheet = models.ForeignKey(
        CHARACTER_SHEET_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="Who caused the harm; blank for a cause with no character sheet.",
    )
    created_at = models.DateTimeField(
        auto_now_add=True,
        help_text="When this pending harm was created.",
    )

    def __str__(self) -> str:
        return f"PendingSuddenHarm({self.amount} on {self.target_sheet_id})"


class DecisiveCheckMarker(SharedMemoryModel):
    """GM-declared marker: the next graded check in this scene resolves this beat.

    Created before the decisive check resolves (pre-declared, #1748). When the
    next social-template action or benign cast produces a CheckOutcome, the hook
    in decisive_check_services calls record_outcome_tier_completion and marks
    this RESOLVED.

    Marker creation also activates stakes contracts on the scene's staked beats
    (the freeform-scene equivalent of encounter creation or mission acceptance),
    since scenes have no encounter-start/mission-issue seam to hang activation on.
    """

    scene = models.ForeignKey(
        "arxii.Scene",
        on_delete=models.CASCADE,
        related_name="decisive_markers",
    )
    beat = models.ForeignKey(
        "arxii.Beat",
        on_delete=models.CASCADE,
        related_name="decisive_markers",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    status = models.CharField(
        max_length=10,
        choices=DecisiveCheckMarkerStatus.choices,
        default=DecisiveCheckMarkerStatus.PENDING,
        db_index=True,
    )
    resolved_outcome_tier = models.ForeignKey(
        "arxii.CheckOutcome",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="The CheckOutcome that resolved this marker (audit).",
    )
    created_at = models.DateTimeField(default=timezone.now)
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["scene"],
                condition=Q(status="pending"),
                name="one_pending_decisive_marker_per_scene",
            ),
        ]
        indexes = [models.Index(fields=["scene", "status"])]

    def __str__(self) -> str:
        return f"DecisiveCheckMarker(scene={self.scene_id}, beat={self.beat_id}, {self.status})"


class DistinctionPersonaGrant(SharedMemoryModel):
    """Config: a distinction that starts its holder with a second face (#4856, slice 6 of #4813).

    The maintainer's ruling of 2026-11-01: Presumed Dead and Shady Alter Ego are the price of
    starting with another persona. ``worn`` tells them apart. Worn (Presumed Dead): the card
    opens the Officially dead door (#4396), the face the world meets while the true one is
    believed dead, and the door shows only to a draft holding such a card. Not worn (Shady
    Alter Ego): a second ESTABLISHED face with its own guise that the character is not
    wearing, named at Final Touches. Same sidecar pattern as ``currency.DistinctionStartingGrant``
    (ADR-0010: the consumer holds the FK pointing at the primitive); written once, by character
    creation's finalize, through ``create_persona``.
    """

    distinction = models.OneToOneField(
        "arxii.Distinction",
        on_delete=models.CASCADE,
        related_name="persona_grant",
        help_text="The distinction whose new holders start with a second face.",
    )
    worn = models.BooleanField(
        default=False,
        help_text=(
            "On: the face is worn from the first day and the true one is believed dead (the "
            "Officially dead door; Presumed Dead). Off: a second face the character is not "
            "wearing (Shady Alter Ego)."
        ),
    )

    related_cache_fields: ClassVar[list[str]] = ["distinction"]

    class Meta:
        verbose_name = "Distinction Persona Grant"
        verbose_name_plural = "Distinction Persona Grants"

    def __str__(self) -> str:
        return f"PersonaGrant({self.distinction_id}: {'worn' if self.worn else 'hidden'})"


# Import place_models, action_models, and reaction_models for Django model discovery
from world.scenes.action_models import PersuasionContest, SceneActionRequest  # noqa: E402, F401
from world.scenes.boon_models import Boon  # noqa: E402, F401
from world.scenes.place_models import InteractionReceiver, Place, PlacePresence  # noqa: E402, F401
from world.scenes.precapture_models import PrecaptureConsentRequest  # noqa: E402, F401
from world.scenes.reaction_models import ReactionWindow, WindowReaction  # noqa: E402, F401
from world.scenes.speaker_queue_models import SpeakerQueue, SpeakerQueueEntry  # noqa: E402, F401
