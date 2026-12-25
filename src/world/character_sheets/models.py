"""
Character sheet models for storing character demographic and descriptive data.

This replaces Arx I's character data stored in Evennia attributes with proper
Django models for better data integrity, querying, and performance.

Based on Arx I's evennia_extensions/character_extensions/models.py patterns
and the evennia_extensions/object_extensions/models.py display name system.
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any, ClassVar

if TYPE_CHECKING:
    from world.achievements.handlers import StatHandler
    from world.achievements.models import Achievement
    from world.classes.models import CharacterClassLevel
    from world.conditions.models import CapabilityType, ConditionTemplate
    from world.items.handlers import CharacterSheetOutfitsHandler
    from world.journals.models import JournalEntry
    from world.magic.models.affinity import Resonance
    from world.magic.models.aura import CharacterResonance
    from world.mechanics.models import Property
    from world.scenes.models import Persona
    from world.vitals.models import CharacterVitals

from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone
from django.utils.functional import cached_property
from evennia.objects.models import ObjectDB

from actions.constants import ActionCategory
from core.descriptors import ReverseOneToOneOrNone
from core.models import ArxSharedMemoryModel as SharedMemoryModel
from core.natural_keys import NaturalKeyManager, NaturalKeyMixin
from evennia_extensions.cached_property import PrunedCachedProperty
from evennia_extensions.mixins import RelatedCacheClearingMixin
from world.character_creation.constants import OriginStoryState
from world.character_sheets.managers import CharacterSheetManager
from world.character_sheets.types import (
    DECAY_TIER_THRESHOLDS_DAYS,
    ActivityState,
    EnemyDegree,
    EnemyKind,
    EnemyPowerTier,
    EnemyStatus,
    LifecycleState,
    PlateInk,
    PosthumousJournalDisposition,
    ProfileBeginningsSource,
    ProfileTextField,
    RetortConsent,
    SheetVisibility,
)
from world.conditions.constants import DurationType, StackBehavior
from world.contributors.models import CreditedContent

# Max day per month for the celebrated birthday pair (#2756); 29 for February so
# leap-day birthdays are legal (the birthday tick is a range query, so non-leap
# years simply celebrate on the window edge).
DAYS_IN_MONTH = (31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)


class Heritage(NaturalKeyMixin, SharedMemoryModel):
    """
    Canonical heritage types that affect a character's origin story.

    Examples: Sleeper (awakened from magical slumber, unknown origins),
    Misbegotten (born from Tree of Souls, no parents), Normal (standard upbringing).
    """

    name = models.CharField(
        max_length=100,
        unique=True,
        help_text="Heritage name (e.g., 'Sleeper', 'Misbegotten', 'Normal')",
    )
    description = models.TextField(
        blank=True,
        help_text="Description of this heritage type",
    )
    is_special = models.BooleanField(
        default=False,
        help_text="True for special heritages that bypass normal family rules",
    )
    family_known = models.BooleanField(
        default=True,
        help_text="Whether characters with this heritage know their family at creation",
    )
    family_display = models.CharField(
        max_length=100,
        blank=True,
        help_text="What to display for family (e.g., 'Unknown', 'Discoverable in play')",
    )
    chronological_age_unknown = models.BooleanField(
        default=False,
        help_text=(
            "Characters of this heritage cannot know how many years have truly "
            "passed since their birth (e.g. Sleepers); CG leaves ic_birth_year "
            "null and every viewer, including the player, sees 'Unknown' (#2756)."
        ),
    )
    first_appeared_ic = models.DateField(
        null=True,
        blank=True,
        help_text=(
            "IC date the first of this heritage were born. When set, character "
            "generation caps age at the whole IC years elapsed since (floor 18); "
            "the appearance stage shows the year as a world fact (#3663)."
        ),
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["name"]

    class Meta:
        verbose_name = "Heritage"
        verbose_name_plural = "Heritages"
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class MoodOption(NaturalKeyMixin, CreditedContent, SharedMemoryModel):
    """Curated internal-mood states a character can declare via the ``feel`` verb (#2994).

    Mood is INTERNAL and silent by design (ratified amendment 2026-08-15, superseding
    the issue's original outward-facing "Demeanor" draft): setting one never echoes to
    the room and is never rendered into an ordinary look. Others learn a character's mood
    only by earning it on the scene's one look roll (#5423): a study for mood, which needs
    the Empathy specialization, or a look with aura sight up that beats her aura veil (#5617).

    Content-authored (see ``core_management/content_export.py``'s ``CONTENT_MODELS`` —
    registered as ``character_sheets.moodoption``) — the option list ships EMPTY in code;
    seed states (angry, upset, happy, sad, calm, flirty, PLACEHOLDER-extendable) arrive
    via the lore repo's content round trip, not a fixture committed here (fixtures are
    not in VCS).
    """

    name = models.CharField(
        max_length=100,
        unique=True,
        help_text="Mood name (e.g., 'Angry', 'Content', 'Flirty')",
    )
    description = models.TextField(
        blank=True,
        help_text="Flavor text describing this mood (shown only to the declaring player)",
    )
    sort_order = models.PositiveIntegerField(
        default=0,
        help_text="Display order in the mood picker/selector",
    )
    is_active = models.BooleanField(
        default=True,
        help_text="Inactive options are hidden from the picker but preserved for characters "
        "who already declared them",
    )

    condition = models.ForeignKey(
        "arxii.ConditionTemplate",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="mood_options",
        help_text=(
            "The condition this word puts on a character who declares it with a reason. "
            "Leave blank for a plain mood."
        ),
    )
    fatigue_category = models.CharField(
        max_length=10,
        blank=True,
        choices=[
            (ActionCategory.MENTAL.value, ActionCategory.MENTAL.label),
            (ActionCategory.SOCIAL.value, ActionCategory.SOCIAL.label),
        ],
        help_text=(
            "The fatigue pool a declared level of this word charges. "
            "Required with a condition, blank without one."
        ),
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["name"]
        dependencies = ["arxii.ConditionTemplate"]

    class Meta:
        verbose_name = "Mood Option"
        verbose_name_plural = "Mood Options"
        ordering = ["sort_order", "name"]

    def __str__(self) -> str:
        return self.name

    def clean(self) -> None:
        super().clean()
        if self.condition is None:
            if self.fatigue_category:
                raise ValidationError(
                    {"fatigue_category": "Leave the fatigue kind blank when there is no condition."}
                )
            return
        if not self.fatigue_category:
            raise ValidationError({"fatigue_category": "A condition needs a fatigue kind."})
        if self.condition.is_visible_to_others:
            raise ValidationError(
                {"condition": "This condition is visible to others. Pick a hidden one."}
            )
        if self.condition.default_duration_type != DurationType.SCENE:
            raise ValidationError(
                {"condition": "This condition does not end with the scene. Pick one that does."}
            )
        if self.condition.max_stacks > 1 and self.condition.stack_behavior not in (
            StackBehavior.INTENSITY,
            StackBehavior.BOTH,
        ):
            raise ValidationError(
                {"condition": "A stacking condition must raise severity with each stack."}
            )


class Profile(SharedMemoryModel):
    """The bio/narrative surface a persona presents (#1270).

    Sliced out of ``CharacterSheet`` so a cover identity can carry its *own* fabricated
    bio instead of an empty one — the absence of a bio would otherwise immediately out a
    cover. A sheet owns one ``true_profile`` (its real bio, presented by the PRIMARY
    persona); established/cover personas may each own their own ``Profile``.

    Holds the narrative *text* fields (slice 1) and the *lineage* FKs — family, heritage,
    tarot, origin (slice 3). A cover persona may own its own Profile to present a fabricated
    bio + lineage; the sheet's ``true_profile`` is the real one, surfaced through forwarding
    properties on ``CharacterSheet`` so existing ``sheet.<field>`` reads/writes are unchanged.
    """

    #: The CharacterSheet this is the *true* profile of, or None for a cover profile
    #: that no sheet owns as its real bio (reverse of ``CharacterSheet.true_profile``, #3775).
    owning_sheet_or_none = ReverseOneToOneOrNone("owning_sheet")

    concept = models.CharField(
        max_length=255,
        blank=True,
        help_text="Public character concept/archetype",
    )
    real_concept = models.CharField(
        max_length=255,
        blank=True,
        help_text="Hidden/secret character concept (staff field)",
    )
    quote = models.TextField(blank=True, help_text="Character quote/motto")
    background = models.TextField(blank=True, help_text="Character background story")
    obituary = models.TextField(
        blank=True,
        help_text="Death notice if character is deceased",
    )

    # Lineage (#1270 slice 3). Sliced off CharacterSheet so a cover identity can present its
    # OWN (fabricated) lineage. Mechanical reads use the sheet's forwarding properties (always
    # → ``true_profile``, the real lineage); only display reads the *presented* face's profile.
    heritage = models.ForeignKey(
        Heritage,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="profiles",
        help_text="Character's heritage (Normal, Sleeper, Misbegotten, etc.)",
    )
    origin_realm = models.ForeignKey(
        "arxii.Realm",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="profiles",
        help_text="Realm/homeland the character is from",
    )
    family = models.ForeignKey(
        "arxii.Family",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="profiles",
        help_text="Character's family. Null for orphans/unknown lineage.",
    )
    beginnings = models.ManyToManyField(
        "arxii.Beginnings",
        through="arxii.ProfileBeginnings",
        related_name="profiles",
        blank=True,
        help_text="Every origin this character holds; the through row says why (#3775).",
    )
    tarot_card = models.ForeignKey(
        "arxii.TarotCard",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="profiles",
        help_text="Tarot card from naming ritual (for familyless characters).",
    )
    tarot_reversed = models.BooleanField(
        default=False,
        help_text="Whether the tarot card is reversed.",
    )

    class Meta:
        verbose_name = "Profile"
        verbose_name_plural = "Profiles"

    def __str__(self) -> str:
        return self.concept or f"Profile #{self.pk}"


# The fields that live on ``Profile`` and are exposed on ``CharacterSheet`` as forwarding
# properties (→ ``true_profile``). Creation routes these kwargs to the profile; readers/writers
# keep using ``sheet.<field>`` unchanged (#1270). Bio (slice 1) + lineage (slice 3).
_PROFILE_BIO_FIELDS: tuple[str, ...] = (
    "concept",
    "real_concept",
    "quote",
    "background",
    "obituary",
)
_PROFILE_LINEAGE_FIELDS: tuple[str, ...] = (
    "heritage",
    "origin_realm",
    "family",
    "tarot_card",
    "tarot_reversed",
)
_PROFILE_FIELDS: tuple[str, ...] = _PROFILE_BIO_FIELDS + _PROFILE_LINEAGE_FIELDS


class ProfileBeginnings(SharedMemoryModel):
    """One origin a character holds, and why (#3775).

    A character's origins are a set that only grows: the character-creation
    wizard writes the first row as ``CHARACTER_CREATION`` (where play began), and
    staff add a later one when a Sleeper recovers a memory or a reincarnation
    remembers a former life. Adding a row is what grants that Beginnings' codex
    entries to an existing character (``world.codex.services
    .grant_to_current_holders`` run for this one character, from the Profile
    admin). Deleting a row revokes nothing: knowledge belongs to the character.
    """

    profile = models.ForeignKey(
        "arxii.Profile",
        on_delete=models.CASCADE,
        related_name="beginnings_rows",
    )
    beginnings = models.ForeignKey(
        "arxii.Beginnings",
        on_delete=models.CASCADE,
        related_name="profile_rows",
    )
    source = models.CharField(
        max_length=30,
        choices=ProfileBeginningsSource.choices,
        default=ProfileBeginningsSource.CHARACTER_CREATION,
        help_text="Why this character holds this origin.",
    )
    note = models.TextField(
        blank=True,
        help_text="The specific why, in staff's words (e.g. where the memory returned).",
    )
    gained_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ["profile", "beginnings"]
        constraints = [
            models.UniqueConstraint(
                fields=["profile"],
                condition=models.Q(source="character_creation"),
                name="one_character_creation_beginnings_per_profile",
            ),
        ]
        ordering = ["gained_at", "id"]
        verbose_name = "Profile Beginnings"
        verbose_name_plural = "Profile Beginnings"

    def __str__(self) -> str:
        return f"{self.profile} holds {self.beginnings} ({self.get_source_display()})"


class ProfileTextVersion(SharedMemoryModel):
    """One accepted state of a Profile prose field — history is never lost (#2631).

    Every write path to a versioned field (table-request approval, staff/admin
    edit) snapshots through ``services.update_profile_text``; nothing may
    overwrite ``Profile.background`` or another prose field silently. Full text per
    version (not diffs). The first post-CG write also captures the CG-approved
    original as the initial row, so the earliest version is always the CG text.

    Stamped with the IC datetime and active Era (season) at write time so the
    timeline reads as an in-world arc. Visible to owner and staff only by
    default (#2631 ruling) — the API returns an empty list to anyone else.
    Finer narrative context (which story/chapter) derives from the causing
    request via the reverse link on ``gm.ProfileTextRequestDetails.applied_version``.
    """

    profile = models.ForeignKey(
        "arxii.Profile",
        on_delete=models.CASCADE,
        related_name="text_versions",
    )
    field = models.CharField(
        max_length=20,
        choices=ProfileTextField.choices,
        help_text="Which Profile prose field this version belongs to.",
    )
    text = models.TextField(help_text="The full field text as of this version.")
    created_at = models.DateTimeField(auto_now_add=True)
    ic_date = models.DateTimeField(
        null=True,
        blank=True,
        help_text="IC datetime at write time (null if the game clock was unset).",
    )
    era = models.ForeignKey(
        "arxii.Era",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="profile_text_versions",
        help_text="The active Era (season) at write time.",
    )
    edited_by = models.ForeignKey(
        "accounts.AccountDB",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="profile_text_edits",
        help_text="Staff editor for admin-path writes; null for request-driven "
        "and CG-original snapshots.",
    )

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["profile", "field"])]
        verbose_name = "Profile Text Version"
        verbose_name_plural = "Profile Text Versions"

    def __str__(self) -> str:
        return (
            f"{self.get_field_display()} v@{self.created_at:%Y-%m-%d} (profile {self.profile_id})"
        )


class CharacterSheet(SharedMemoryModel):
    """
    Primary character demographic and identity data storage.

    Replaces Arx I's CharacterSheet model and item_data attribute system
    with proper Django model fields for better data integrity and querying.
    """

    # The shared absence vocabulary (#2728 §5) — .active() / .claimable() /
    # .dormant() / .inactive_at_least(tier). Consumers ask these instead of
    # each deriving "is this character absent?" from raw timestamps or flags.
    objects = CharacterSheetManager()

    # noqa: OBJECTDB_FIELD
    # ObjectDB by design (#2608): THE canonical character↔ObjectDB anchor. PK-sharing
    # means sheet.pk == character ObjectDB pk; every character-scoped model FKs this
    # sheet, never ObjectDB directly.
    character = models.OneToOneField(
        ObjectDB,
        on_delete=models.CASCADE,
        related_name="sheet_data",
        primary_key=True,
        help_text="The character this sheet belongs to",
    )

    origin_story_state = models.CharField(
        max_length=20,
        choices=OriginStoryState.choices,
        default=OriginStoryState.NOT_STARTED,
        help_text=(
            "Deferral/progress state of the guided origin story (#2478). "
            "Cache of slot-row truth — maintained by "
            "world.character_creation.services.origin_story, never written directly."
        ),
    )

    # Basic Identity & Demographics — three age axes (#2756).
    # Chronological derives from ic_birth_year vs the game clock; biological =
    # matured + withered; apparent = biological (cosmetic overrides are an
    # appearance-layer concern and deliberately never touch these fields).
    ic_birth_year = models.IntegerField(
        null=True,
        blank=True,
        help_text=(
            "IC year of birth on Arx's timeline; chronological age derives from "
            "this against the game clock. Null = unknowable (Sleeper heritages); "
            "staff hand-set shroud-exception elders."
        ),
    )
    matured_years = models.PositiveSmallIntegerField(
        default=18,
        validators=[MinValueValidator(1), MaxValueValidator(10000)],
        help_text=(
            "Years of aging actually lived forward — the maturation meter. "
            "Advanced by the birthday tick; paused by aging_paused; only true "
            "age-reversal magic reduces it."
        ),
    )
    withered_years = models.PositiveSmallIntegerField(
        default=0,
        validators=[MaxValueValidator(10000)],
        help_text=(
            "Years stacked on by curses/vitality drains. Pure detriment: counts "
            "toward biological age (decline, death, looks) but never earns "
            "maturation milestones; restoration magic may strip it."
        ),
    )
    #: #4124: the matured years the character arrived with. Milestones at or below
    #: it never bank: a new character is experienced through the beats of their
    #: life, not through free stat points; the first milestone they cross at the
    #: table is the first they earn. 0 for every character made before the rule.
    maturation_floor = models.PositiveSmallIntegerField(
        default=0,
        db_default=0,
        validators=[MaxValueValidator(10000)],
        help_text=(
            "Matured years at creation; milestones at or below it are never earned. "
            "0 means the character predates the rule and keeps its banked points."
        ),
    )
    aging_paused = models.BooleanField(
        default=False,
        help_text=(
            "True while magic holds this character's aging in stasis: the "
            "birthday tick skips them (no matured_years advance, no milestones). "
            "Set by future time-magic; admin-editable until then."
        ),
    )

    # Physical Characteristics (Build/Height system)
    true_height_inches = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(12), MaxValueValidator(600)],
        help_text="Character's true height in inches (staff-visible only)",
    )
    build = models.ForeignKey(
        "arxii.Build",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="character_sheets",
        help_text="Character's body type",
    )
    weight_pounds = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        help_text="Calculated weight in pounds (staff-visible only)",
    )

    gender = models.ForeignKey(
        "Gender",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="character_sheets",
        help_text="Character's gender identity",
    )
    pronouns = models.ForeignKey(
        "Pronouns",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="character_sheets",
        help_text="Character's pronoun set",
    )
    # Individual pronoun fields (auto-derived from gender at finalization, editable in-game)
    pronoun_subject = models.CharField(
        max_length=20,
        default="they",
        help_text="Subject pronoun (e.g., 'he', 'she', 'they')",
    )
    pronoun_object = models.CharField(
        max_length=20,
        default="them",
        help_text="Object pronoun (e.g., 'him', 'her', 'them')",
    )
    pronoun_possessive = models.CharField(
        max_length=20,
        default="their",
        help_text="Possessive pronoun (e.g., 'his', 'her', 'their')",
    )

    # Heritage and Origin lineage moved to Profile (#1270 slice 3); read/written through the
    # forwarding properties below (sheet.heritage / sheet.origin_realm → true_profile).

    # Species
    species = models.ForeignKey(
        "arxii.Species",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="character_sheets",
        help_text="Character's species (may have parent for subspecies)",
    )
    #: #5612: the species under a layered species (a Human Vampire's Human).
    base_species = models.ForeignKey(
        "arxii.Species",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        help_text="Life Before Undeath: the species under a layered species, else empty.",
    )
    current_language = models.ForeignKey(
        "arxii.Language",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        help_text="Sticky spoken language; null = the universal default.",
    )
    # How this character was taught to fight with magic (#4759). Sets their defense
    # style and armor share; null means no defense style (the vow's per-role defense
    # profile it replaced was retired in #4975).
    combat_style = models.ForeignKey(
        "arxii.CombatStyle",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="character_sheets",
        help_text=(
            "How this character fights with magic: sets their defense style and how much "
            "of their armor counts, and which weapon and armor kinds and vows their style "
            "bonus works with. Blank means no defense style and all armor counts."
        ),
    )

    # Residence & Trickle
    current_residence = models.ForeignKey(
        "arxii.RoomProfile",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="residents",
        help_text=(
            "Character's declared residence. Narrative declaration; mechanical "
            "resonance trickle fires only if the room has a positive cascade-row "
            "modifier (LocationStatModifier, key_type=resonance) matching one of "
            "the character's claimed resonances. Deliberately separate from "
            "ObjectDB db_home (which is a respawn-location concern)."
        ),
    )

    # Social & Identity
    # #1270 — the real bio surface, sliced out of the sheet into Profile. The PRIMARY
    # persona presents this; the narrative text fields (concept, quote, background, …) are
    # read back through forwarding properties below so existing reads stay unchanged.
    true_profile = models.OneToOneField(
        "arxii.Profile",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="owning_sheet",
        help_text="This character's real bio (presented by the PRIMARY persona).",
    )
    # family / tarot_card / tarot_reversed lineage moved to Profile (#1270 slice 3);
    # read/written through the forwarding properties below.
    vocation = models.CharField(
        max_length=255,
        blank=True,
        help_text="Character profession - will be FK later",
    )
    social_rank = models.PositiveSmallIntegerField(
        default=10,
        validators=[MinValueValidator(1), MaxValueValidator(20)],
        help_text="Social standing/rank (1=highest, 20=lowest)",
    )
    rollmod = models.SmallIntegerField(default=0)

    # Privacy tiers (#1271) — player-controlled visibility for the mechanical sheet
    # sections. Default SELF preserves the #1269 "private by default" behaviour; a player
    # can open a section to FRIENDS (their allow list) or PUBLIC. Bio/story tiers are a
    # follow-up (they interact with the presented-identity gating).
    #
    # ADDING ONE? Nothing else needs changing: ``visibility_field_names()`` below reads
    # them off the model, and ``_viewer_access_level`` asks it rather than listing them.
    # #3923 is why: #3906 added ``standing_visibility`` while the resolver kept its own
    # hand-written four, so the resolver short-circuited before reading the allow list
    # and every friend was resolved as a stranger — failing OPEN, and therefore silent.
    stats_visibility = models.CharField(
        max_length=10,
        choices=SheetVisibility.choices,
        default=SheetVisibility.SELF,
        help_text="Who can see this character's stats.",
    )
    skills_visibility = models.CharField(
        max_length=10,
        choices=SheetVisibility.choices,
        default=SheetVisibility.SELF,
        help_text="Who can see this character's skills.",
    )
    magic_visibility = models.CharField(
        max_length=10,
        choices=SheetVisibility.choices,
        default=SheetVisibility.SELF,
        help_text="Who can see this character's magic.",
    )
    # Goals carry no tier (#4106): they are the owner's and staff's, full stop. Showing a
    # private part of a sheet to a chosen reader is a per-viewer grant still to be
    # designed, not a tier a player opens for everyone at once.
    # #3906 — the only one of these that does NOT default to SELF. Apostate's ruling:
    # standing is friends-by-default with public as the opt-in, because what a house
    # thinks of you is something your friends would know, unlike your stats or goals.
    standing_visibility = models.CharField(
        max_length=10,
        choices=SheetVisibility.choices,
        default=SheetVisibility.FRIENDS,
        help_text=(
            "Who can see this character's organizational standing — which houses they "
            "belong to and what each thinks of them. Friends by default."
        ),
    )

    @classmethod
    def visibility_field_names(cls) -> tuple[str, ...]:
        """Every per-section visibility tier on this model, read off the model (#3923).

        The one source anything gating a section should ask. Derived rather than
        listed so that adding a sixth tier cannot leave a stale copy behind — the
        failure that shape produces is silent, because a resolver that has not heard
        of a tier grants MORE access, not less.
        """
        return tuple(
            field.name
            for field in cls._meta.get_fields()
            if isinstance(field, models.CharField) and field.choices == SheetVisibility.choices
        )

    # #3898 — the ground colour the sheet's plate is printed in. Chrome, not a
    # character trait: the player picks it in settings and it never enters any IC
    # read. Non-null with a default so every sheet renders a finished plate before
    # anyone chooses (render-or-vanish leaves no unstyled state).
    plate_ink = models.CharField(
        max_length=10,
        choices=PlateInk.choices,
        default=PlateInk.EMBER,
        help_text="Ground colour of this character's sheet plate (#3898). OOC chrome.",
    )

    # #981 — the persona (face) this character is currently presenting as. NULL
    # means "on their PRIMARY persona" (the resolver defaults to it), so a fresh
    # sheet writes no row. Mutated ONLY via ``scenes.services.set_active_persona``
    # (an explicit player switch, or an IC act such as a mask being removed →
    # restore the covered face). ``SET_NULL`` so a deleted persona safely reverts
    # to primary, never a dangling/foreign identity.
    active_persona = models.ForeignKey(
        "arxii.Persona",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        help_text=(
            "The face this character is currently presenting as (#981); NULL ⇒ "
            "PRIMARY. Resolve via active_persona_for_sheet; set only via "
            "set_active_persona — never gate IC reads on primary_persona directly."
        ),
    )

    # Temporal & Cultural — the celebrated date (#2756). For Sleeper heritages
    # this is the waking day; whether it is the true birth date is unknowable.
    birthday_month = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(12)],
        help_text="Month (1-12) of the celebrated birthday / waking day.",
    )
    birthday_day = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(31)],
        help_text="Day of month of the celebrated birthday / waking day.",
    )

    # Descriptive Text Fields
    # NOTE: quote / background / obituary moved to Profile
    # (#1270) and are
    # exposed via forwarding properties below. additional_desc stays — it is appearance
    # text (read by _build_appearance), distinct from the narrative bio.
    additional_desc = models.TextField(
        blank=True,
        help_text="Additional character description",
    )

    # Activity & Lifecycle (#671 — inactivity detection)
    # Activity is the OOC axis ("is this character being played"); Lifecycle is
    # the IC axis ("what is their condition in the world"). Orthogonal.
    activity_state = models.CharField(
        max_length=8,
        choices=ActivityState.choices,
        default=ActivityState.ACTIVE,
        help_text=(
            "OOC engagement state. ACTIVE / HIATUS (player-declared, time-bounded)"
            " / INACTIVE (auto-inferred) / FROZEN (OC swap, 30-day cooldown)."
        ),
    )
    activity_state_until = models.DateTimeField(
        null=True,
        blank=True,
        help_text="HIATUS end date OR FROZEN cooldown floor. Null in ACTIVE/INACTIVE.",
    )
    lifecycle_state = models.CharField(
        max_length=8,
        choices=LifecycleState.choices,
        default=LifecycleState.ALIVE,
        help_text=(
            "IC condition. ALIVE / CAPTURED / UNKNOWN / COMA / RETIRED / DEAD."
            " CAPTURED means someone is holding them; UNKNOWN means their"
            " whereabouts are genuinely unknown in-world (#2728). Orthogonal to"
            " activity_state — both must be ALIVE+ACTIVE for the character to count"
            " as 'present and playing' to consumer systems."
        ),
    )
    lifecycle_state_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="When lifecycle_state last changed. Null for default ALIVE.",
    )
    posthumous_journal_disposition = models.CharField(
        max_length=6,
        choices=PosthumousJournalDisposition.choices,
        default=PosthumousJournalDisposition.REVEAL,
        help_text=(
            "Default fate of this character's private journal entries after death (#3287)."
            " REVEAL is the Arx I black-journal precedent; SEAL keeps them buried. A"
            " per-entry JournalEntry.posthumous_override can override this default."
        ),
    )
    retort_consent = models.CharField(
        max_length=6,
        choices=RetortConsent.choices,
        default=RetortConsent.RIVALS,
        help_text=(
            "Who may Retort or Condemn this character's journal entries (#3941):"
            " rivals only (default) or anyone."
        ),
    )
    journals_visited_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text=(
            "When this character last opened World > Journals (#3941). One mark per"
            " character; the stream counts entries newer than it as 'since your last visit'."
        ),
    )

    # Mission cap (#686 — applies to NPC-mediated missions only; trigger-based
    # mission offers from rooms/items explicitly bypass this cap)
    max_active_npc_missions = models.PositiveSmallIntegerField(
        default=3,
        help_text=(
            "OOC cap on simultaneously-active NPC-given missions. NPC mission "
            "givers don't show offers when this PC is at the cap. Trigger-based "
            "mission offers (rooms, items) ignore the cap. Staff-overridable."
        ),
    )

    # Timestamps
    created_date = models.DateTimeField(auto_now_add=True)
    updated_date = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        return f"Sheet for {self.character.key}"

    # --- Bio forwarding (#1270) ------------------------------------------
    # The narrative bio lives on Profile now; these properties forward to the real bio
    # (``true_profile``) so every existing ``sheet.<field>`` read — item_data handler,
    # roster serializers, telnet — and write keeps working transparently against the true
    # profile. Reads on a sheet without a true_profile return empty; writes lazily create
    # one (persisted by the save() cascade below).

    def _ensure_true_profile(self) -> Profile:
        if self.true_profile is None:
            self.true_profile = Profile()
        return self.true_profile

    @property
    def concept(self) -> str:
        return self.true_profile.concept if self.true_profile is not None else ""

    @concept.setter
    def concept(self, value: str) -> None:
        self._ensure_true_profile().concept = value

    @property
    def real_concept(self) -> str:
        return self.true_profile.real_concept if self.true_profile is not None else ""

    @real_concept.setter
    def real_concept(self, value: str) -> None:
        self._ensure_true_profile().real_concept = value

    @property
    def quote(self) -> str:
        return self.true_profile.quote if self.true_profile is not None else ""

    @quote.setter
    def quote(self, value: str) -> None:
        self._ensure_true_profile().quote = value

    @property
    def background(self) -> str:
        return self.true_profile.background if self.true_profile is not None else ""

    @background.setter
    def background(self, value: str) -> None:
        self._ensure_true_profile().background = value

    @property
    def obituary(self) -> str:
        return self.true_profile.obituary if self.true_profile is not None else ""

    @obituary.setter
    def obituary(self, value: str) -> None:
        self._ensure_true_profile().obituary = value

    # --- Lineage forwarding (#1270 slice 3) ------------------------------
    # Lineage FKs live on Profile now; mechanical callers read the REAL lineage through
    # these (always → true_profile). Only the display layer reads a *cover* persona's
    # profile. Reads on a sheet without a true_profile return the field's empty default.

    @property
    def heritage(self) -> Heritage | None:
        return self.true_profile.heritage if self.true_profile is not None else None

    @heritage.setter
    def heritage(self, value: Heritage | None) -> None:
        self._ensure_true_profile().heritage = value

    @property
    def origin_realm(self) -> Any:
        return self.true_profile.origin_realm if self.true_profile is not None else None

    @origin_realm.setter
    def origin_realm(self, value: Any) -> None:
        self._ensure_true_profile().origin_realm = value

    @property
    def family(self) -> Any:
        return self.true_profile.family if self.true_profile is not None else None

    @family.setter
    def family(self, value: Any) -> None:
        self._ensure_true_profile().family = value

    @property
    def beginnings(self) -> Any:
        """Every origin this character holds (#3775); empty without a true profile.

        Read-only: rows are added through ``ProfileBeginnings`` so each carries
        its ``source``. Mechanical readers use this, never a presented profile.
        """
        from world.character_creation.models import Beginnings  # noqa: PLC0415

        if self.true_profile is None:
            return Beginnings.objects.none()
        return self.true_profile.beginnings.all()

    @property
    def tarot_card(self) -> Any:
        return self.true_profile.tarot_card if self.true_profile is not None else None

    @tarot_card.setter
    def tarot_card(self, value: Any) -> None:
        self._ensure_true_profile().tarot_card = value

    @property
    def tarot_reversed(self) -> bool:
        return self.true_profile.tarot_reversed if self.true_profile is not None else False

    @tarot_reversed.setter
    def tarot_reversed(self, value: bool) -> None:
        self._ensure_true_profile().tarot_reversed = value

    def save(self, *args: object, **kwargs: object) -> None:
        # Persist an attached true_profile first so a bio set via the forwarding setters
        # (and any lazily-created profile) is saved and has a pk for the FK (#1270).
        if self.true_profile is not None:
            self.true_profile.save()
        super().save(*args, **kwargs)

    # --- Activity / Lifecycle helpers (#671) -----------------------------

    @property
    def is_dormant(self) -> bool:
        """True when any consumer should treat this character as inactive.

        Returns True if ``activity_state != ACTIVE`` (HIATUS, INACTIVE, FROZEN)
        OR ``lifecycle_state != ALIVE`` (CAPTURED, COMA, RETIRED, DEAD).
        Two simple column comparisons; safe to call in tight loops.
        """
        return (
            self.activity_state != ActivityState.ACTIVE
            or self.lifecycle_state != LifecycleState.ALIVE
        )

    # --- Age axes (#2756) ------------------------------------------------

    @property
    def biological_age(self) -> int:
        """How far the body has traveled toward death: matured + withered years."""
        return self.matured_years + self.withered_years

    @property
    def apparent_age(self) -> int:
        """The age the world reads. Equals biological age; cosmetic overrides
        (glamours, guises) are an appearance-layer concern and deliberately
        free — they never touch the stored axes."""
        return self.biological_age

    @property
    def chronological_age(self) -> int | None:
        """Years since birth on Arx's timeline, or None when unknowable.

        None both for null ``ic_birth_year`` (Sleepers) and for a world with
        no ``GameClock`` row — without a clock there is no IC "now".
        """
        if self.ic_birth_year is None:
            return None
        from world.game_clock.services import get_ic_now  # noqa: PLC0415

        ic_now = get_ic_now()
        if ic_now is None:
            return None
        return ic_now.year - self.ic_birth_year

    @property
    def decay_tier(self) -> str | None:
        """Inactivity tier from days-since-last-signal, or None when fresh.

        Reads the per-character ``roster_entry.activity_requirement`` (#2728 —
        authored, not derived from the shelf) and walks
        ``roster_entry -> current_tenure -> player_data.account.last_login``
        plus ``roster_entry.last_puppeted`` for HIGH-tier rosters. Returns the
        biggest matching tier (DORMANT > LONG_INACTIVE > INACTIVE >
        RECENT_INACTIVE) or None when the most recent signal is < 14 days old.

        Callers iterating many sheets must prefetch that chain or pay a round trip
        per sheet; ``world.roster.services.activity.sweep_activity_states`` is the
        reference — a ``Prefetch`` on ``roster_entry__tenures`` whose queryset
        ``select_related``s ``player_data__account``. Note the shape matters: the
        prefetch is only used if the reader asks for ``.all()``, which is why
        ``RosterEntry.cached_tenures`` no longer restates an ``order_by`` (#2728).
        Single calls amortize cheaply via SharedMemoryModel's identity map.
        """
        last_signal = self._last_activity_signal_at()
        if last_signal is None:
            return None
        days = (timezone.now() - last_signal).days
        for tier, threshold in DECAY_TIER_THRESHOLDS_DAYS.items():
            if days >= threshold:
                return tier
        return None

    def inactive_at_least(self, tier: str) -> bool:
        """Whether this character's newest activity signal is at least ``tier`` old.

        The single-instance counterpart of
        ``CharacterSheet.objects.inactive_at_least(tier)``, for consumers holding one
        sheet (mothballing asks per building). Both derive from the same thresholds;
        this one reuses ``decay_tier`` directly rather than issuing a query, since the
        FK walk is already amortised by the identity map.
        """
        current = self.decay_tier
        if current is None:
            return False
        return DECAY_TIER_THRESHOLDS_DAYS[current] >= DECAY_TIER_THRESHOLDS_DAYS[tier]

    def _last_activity_signal_at(self) -> datetime | None:
        """Return the most recent activity signal for this sheet, or None.

        For HIGH-tier rosters: max of Account.last_login and
        RosterEntry.last_puppeted. For LOW-tier: Account.last_login. For
        NONE-tier and ROSTERED characters (no current tenure): max of any
        available signal (so consumers can still read decay_tier even when
        the cron won't auto-flip activity_state).
        """
        entry = self.roster_entry_or_none
        if entry is None:
            # No roster entry means no holder to read a login from (#3996 retired
            # the sheet-level creator column; provenance lives on the entry).
            return None

        current = entry.current_tenure
        last_login = current.player_data.account.last_login if current is not None else None

        from world.roster.models.choices import ActivityRequirement  # noqa: PLC0415

        requirement = entry.activity_requirement
        if requirement == ActivityRequirement.LOW:
            return last_login

        # HIGH and NONE both fall back to "max of available signals"
        candidates = [s for s in (last_login, entry.last_puppeted) if s is not None]
        return max(candidates) if candidates else None

    @cached_property
    def stats(self) -> StatHandler:
        """Cached stat handler for achievement stat tracking."""
        from world.achievements.handlers import StatHandler  # noqa: PLC0415

        return StatHandler(self)

    # Reverse-OneToOne safe accessors (the *_or_none family, #2386): missing row
    # → None; genuine attribute bugs still raise. Use the raw accessors
    # (``sheet.vitals`` etc.) directly where a missing row is a hard bug —
    # vitals/fatigue are seeded at CG finalization; roster_entry is absent for
    # test/NPC sheets outside the roster flow.
    roster_entry_or_none = ReverseOneToOneOrNone("roster_entry")
    vitals_or_none = ReverseOneToOneOrNone("vitals")
    aura_or_none = ReverseOneToOneOrNone("aura")
    fatigue_or_none = ReverseOneToOneOrNone("fatigue")
    active_alternate_self_or_none = ReverseOneToOneOrNone("active_alternate_self")
    path_intent_or_none = ReverseOneToOneOrNone("path_intent")

    @PrunedCachedProperty
    def cached_distinctions(self) -> list:
        """The distinctions this character holds, each with its card joined (#5292).

        The sheet serializer's prefetch lands on this name. Cleared by any
        ``CharacterDistinction`` save or delete (``_drop_sheet_list``, ADR-0298).
        Until #5292 that prefetch wrote a plain attribute of this name onto the
        identity-mapped sheet and nothing cleared it: the sheet went on listing the
        cards it first loaded, so a card gained in play did not appear and a removed
        one stayed. A writer that skips ``save()`` and ``delete()`` (a queryset delete,
        a bulk create) clears the list itself.
        """
        return list(self.distinctions.select_related("distinction"))

    @PrunedCachedProperty
    def cached_carried_bodies(self) -> list:
        """The bodies this character is carrying, with each carried sheet joined in (#5557).

        At most one, as the database allows one carry per carrier. Every step reads it, to
        weigh the load and to bring the body along. Cleared by any ``CarriedBody`` save,
        delete or bulk create (``PopsParentRowsMixin``).
        """
        from world.vitals.models import CarriedBody  # noqa: PLC0415

        return list(CarriedBody.objects.filter(carrier=self).select_related("carried"))

    @PrunedCachedProperty
    def cached_place_seats(self) -> list:
        """Where this character sits, under any of its faces, each with its place joined in
        (#5774). Every move reads it, to give up a seat in a room she is no longer in.
        Cleared by any ``PlacePresence`` save or delete."""
        from world.scenes.place_models import PlacePresence  # noqa: PLC0415

        return list(
            PlacePresence.objects.filter(persona__character_sheet=self).select_related("place")
        )

    @PrunedCachedProperty
    def cached_primum_conjurings(self) -> list:
        """The Primum this character has conjured, loaded once (#5557). Cleared by any
        ``PrimumConjuring`` save, delete or bulk create (``PopsParentRowsMixin``)."""
        from world.magic.models import PrimumConjuring  # noqa: PLC0415

        return list(PrimumConjuring.objects.filter(caster=self))

    @PrunedCachedProperty
    def cached_primum_sightings(self) -> list:
        """The Primum and charge this character has perceived in places, loaded once (#5557).
        Cleared by any ``PrimumSighting`` save, delete or bulk create."""
        from world.magic.models import PrimumSighting  # noqa: PLC0415

        return list(PrimumSighting.objects.filter(character_sheet=self))

    @PrunedCachedProperty
    def cached_character_gifts(self) -> list:
        """The gifts this character holds, each with its gift joined in (#5557). The sheet
        serializer's prefetch lands on this name. Cleared by any ``CharacterGift`` save,
        delete or bulk create (``PopsParentRowsMixin``)."""
        from world.magic.models import CharacterGift  # noqa: PLC0415

        return list(CharacterGift.objects.filter(character=self).select_related("gift"))

    @PrunedCachedProperty
    def cached_modifiers(self) -> list:
        """Every ``CharacterModifier`` this character holds, with its target joined in, loaded
        once (#5350). Whether a temporary one has run out is read off its own ``expires_at``
        on each read, never cached. Cleared by any ``CharacterModifier`` save, delete, bulk
        create or queryset delete (``PopsParentRowsMixin``)."""
        return list(self.modifiers.select_related("target"))

    @PrunedCachedProperty
    def cached_forms(self) -> list:
        """Every form of this character (true, alternate, disguise), loaded once (#5403).
        Cleared by any ``CharacterForm`` save or delete (``PopsParentRowsMixin``)."""
        return list(self.forms.order_by("pk"))

    @PrunedCachedProperty
    def cached_temporary_form_changes(self) -> list:
        """Every temporary change on this character's body, oldest first, with the trait and
        option joined in (#5403). Whether one has run out is read off its own ``expires_at``
        on each read, never cached. Cleared by any ``TemporaryFormChange`` save or delete."""
        return list(
            self.temporary_form_changes.select_related("trait", "option").order_by(
                "created_at", "pk"
            )
        )

    @PrunedCachedProperty
    def cached_scar_looks(self) -> list:
        """This character's own spot and sight text for each Mage Scar, loaded once (#5403).
        Cleared by any ``CharacterScarLook`` save or delete (``PopsParentRowsMixin``)."""
        return list(self.scar_looks.all())

    @PrunedCachedProperty
    def cached_techniques(self) -> list:
        """The techniques this character knows, with the technique joined in, loaded once
        (#5403). Cleared by any ``CharacterTechnique`` save, delete or bulk create."""
        return list(self.character_techniques.select_related("technique"))

    @PrunedCachedProperty
    def cached_look_results(self) -> list:
        """The look rolls this character has kept that can still answer a look: today's,
        and those in a scene still running (#5403). Cleared by any ``LookResult`` save,
        delete or bulk create, and by a look that finds a row this list missed."""
        from django.db.models import Q  # noqa: PLC0415
        from django.utils import timezone  # noqa: PLC0415

        return list(
            self.look_results.filter(
                Q(day=timezone.localdate()) | Q(scene__is_active=True)
            ).order_by("pk")
        )

    @PrunedCachedProperty
    def cached_persona_discoveries(self) -> list:
        """The faces this character has linked as one person, oldest first, with both faces
        joined in (#5403). Cleared by any ``PersonaDiscovery`` save, delete or bulk create."""
        return list(self.persona_discoveries.select_related("persona", "linked_to").order_by("pk"))

    @PrunedCachedProperty
    def cached_relationship_sides(self) -> list:
        """This character's side of every tie, whichever face holds it, ended ones too, oldest
        first (#5403, #5642). Cleared by any ``CharacterRelationship`` write
        (``PopsParentRowsMixin``)."""
        return list(self.relationships_as_source.order_by("pk"))

    @property
    def soul_tethers(self) -> list:
        """This character's sides of the soul tethers that join them to another (#5403)."""
        return [side for side in self.cached_relationship_sides if side.is_soul_tether]

    @PrunedCachedProperty
    def cached_covenant_role_rows(self) -> list:
        """Every covenant role this character has held, ended ones too, oldest first (#5642):
        the rows the ``covenant_roles`` handler reads. Cleared by any
        ``CharacterCovenantRole`` save or delete (``PopsParentRowsMixin``)."""
        from world.covenants.models import CharacterCovenantRole  # noqa: PLC0415

        return list(
            CharacterCovenantRole.objects.filter(character_sheet=self)
            .select_related("covenant_role", "covenant")
            .order_by("joined_at")
        )

    @PrunedCachedProperty
    def cached_combat_participations(self) -> list:
        """Every combat this character is enlisted in as ACTIVE, with the encounter and its
        scene joined in (#5403). Whether the encounter is still running is read off the
        identity-mapped encounter, so it follows the encounter's own saves. Cleared by any
        ``CombatParticipant`` save or delete (``PopsParentRowsMixin``)."""
        from world.combat.constants import ParticipantStatus  # noqa: PLC0415

        return list(
            self.combat_participations.filter(status=ParticipantStatus.ACTIVE).select_related(
                "encounter__scene"
            )
        )

    @PrunedCachedProperty
    def cached_mission_participations(self) -> list:
        """Every mission this character takes part in, with the run, the NPC offer it came
        from and that offer's role joined in (#2731). Whether the run is still active is read
        off the identity-mapped run, so it follows the run's own saves. Cleared by any
        ``MissionParticipant`` save or delete (``PopsParentRowsMixin``)."""
        from world.missions.models import MissionParticipant  # noqa: PLC0415

        return list(
            MissionParticipant.objects.filter(character=self).select_related(
                "instance__source_offer__role"
            )
        )

    @PrunedCachedProperty
    def cached_story_participations(self) -> list:
        """Every story this character actively takes part in, with the story joined in
        (#2731). Whether the story is active and which organizations it names are read off
        the identity-mapped story. Cleared by any ``StoryParticipation`` save or delete."""
        return list(self.story_participations.filter(is_active=True).select_related("story"))

    @PrunedCachedProperty
    def cached_battle_participations(self) -> list:
        """Every battle this character is enlisted in as ACTIVE, with the battle and its
        scene joined in (#5403). Cleared by any ``BattleParticipant`` save or delete."""
        from world.battles.constants import BattleParticipantStatus  # noqa: PLC0415

        return list(
            self.battle_participations.filter(status=BattleParticipantStatus.ACTIVE).select_related(
                "battle__scene"
            )
        )

    @PrunedCachedProperty
    def cached_scene_round_participations(self) -> list:
        """Every scene round this character takes turns in as ACTIVE, with the round joined
        in (#5403). Cleared by any ``SceneRoundParticipant`` save or delete."""
        from world.scenes.constants import SceneRoundParticipantStatus  # noqa: PLC0415

        return list(
            self.scene_round_participations.filter(
                status=SceneRoundParticipantStatus.ACTIVE
            ).select_related("scene_round")
        )

    @PrunedCachedProperty
    def origin_slot_rows(self) -> list:
        """Every Upbringing answer and beat row on this sheet (#2478, #4124). Cleared by
        any CharacterOriginSlot save or delete through its related_cache_fields."""
        return list(
            self.origin_slots.select_related("slot", "choice", "organization", "beat").order_by(
                "slot__sort_order", "beat__sort_order", "id"
            )
        )

    @PrunedCachedProperty
    def goal_rows(self) -> list:
        """The character's goals in number order (#3621, #5381). Cleared by any
        CharacterGoal save or delete through its related_cache_fields (ADR-0278, #4106)."""
        return list(self.goals.order_by("ordinal"))

    @PrunedCachedProperty
    def quirk_rows(self) -> list:
        """The character's likes and struggles, oldest first within each kind (#5381).
        Cleared by any Quirk save or delete through its related_cache_fields."""
        return list(self.quirks.order_by("kind", "id"))

    @PrunedCachedProperty
    def enemy_rows(self) -> list[CharacterEnemy]:
        """Who wants this character to fail (#3621). Cleared by any
        CharacterEnemy save or delete through its related_cache_fields."""
        return list(self.enemies.select_related("organization", "family").order_by("-price", "id"))

    @PrunedCachedProperty
    def introductions(self) -> list[JournalEntry]:
        """The CG Introductions this character wrote (#3621). Cleared by any
        JournalEntry save or delete through its related_cache_fields."""
        from world.journals.models import JournalEntry, JournalKind  # noqa: PLC0415

        return list(
            JournalEntry.objects.filter(author=self)
            .exclude(kind=JournalKind.ENTRY)
            .order_by("created_at", "id")
        )

    @cached_property
    def primary_persona(self) -> Persona:
        """Return the PRIMARY persona for this character.

        Raises Persona.DoesNotExist if somehow the invariant is violated.
        Every CharacterSheet must have exactly one PRIMARY persona; if it
        does not, that is a loud error state, not a silent None.
        """
        from world.scenes.constants import PersonaType  # noqa: PLC0415

        return self.personas.get(persona_type=PersonaType.PRIMARY)

    def clean(self) -> None:
        """Validate ``active_persona`` is one of this sheet's own faces (#981).

        Defense-in-depth: ``scenes.services.set_active_persona`` is the only
        intended writer and already validates ownership, but this guards
        admin / ``full_clean`` callers from planting a cross-sheet
        (foreign-identity) active persona that the resolver would then serve.
        """
        super().clean()
        if self.active_persona_id is not None and self.active_persona.character_sheet_id != self.pk:
            msg = "Active persona must be one of this character's own personas."
            raise ValidationError({"active_persona": msg})
        self._clean_birthday_pair()

    def _clean_birthday_pair(self) -> None:
        """Both-or-neither, and the pair must name a real Gregorian date (#2756)."""
        if (self.birthday_month is None) != (self.birthday_day is None):
            msg = "Birthday month and day must be set together."
            raise ValidationError({"birthday_day": msg})
        if self.birthday_month is None or self.birthday_day is None:
            return
        max_day = DAYS_IN_MONTH[self.birthday_month - 1]
        if self.birthday_day > max_day:
            msg = f"Month {self.birthday_month} has at most {max_day} days."
            raise ValidationError({"birthday_day": msg})

    @PrunedCachedProperty
    def cached_payload_personas(self) -> list[Persona]:
        """PRIMARY + ESTABLISHED personas, ordered for the account payload.

        Serves as the ``to_attr`` target for::

            Prefetch(
                "character_sheet__personas",
                queryset=Persona.objects.filter(
                    persona_type__in=[PersonaType.PRIMARY, PersonaType.ESTABLISHED]
                ).order_by("-persona_type", "created_at", "id"),
                to_attr="cached_payload_personas",
            )

        PRIMARY first (descending alphabetical: 'p' > 'e'), then ESTABLISHED
        by ``created_at`` with ``id`` as a deterministic tiebreaker.
        TEMPORARY personas are excluded — they are scene-bound and not
        selectable from a portrait grid.

        When prefetched, Django populates this directly. When accessed without
        prefetch, falls back to a fresh query. The fallback ordering MUST
        match the Prefetch ordering exactly, or prefetched vs. non-prefetched
        rows will diverge. ``Persona.save()``/``delete()`` pop it, so the
        identity-mapped sheet never serves a face list from before the write
        (#4784).
        """
        from world.scenes.constants import PersonaType  # noqa: PLC0415

        return list(
            self.personas.filter(
                persona_type__in=[PersonaType.PRIMARY, PersonaType.ESTABLISHED]
            ).order_by("-persona_type", "created_at", "id")
        )

    #: Reverse-OneToOne safe accessors for the sheet-keyed sidecars (#2608).
    form_state_or_none = ReverseOneToOneOrNone("form_state")
    anima_or_none = ReverseOneToOneOrNone("anima")

    @cached_property
    def cached_path_history(self) -> list:
        """CharacterPathHistory rows, newest first — ``to_attr`` target for the
        shared ``path_history`` prefetch; falls back to a fresh query unprefetched
        (the ratified shared-interface cached_property pattern)."""
        return list(self.path_history.select_related("path").order_by("-selected_at"))

    @PrunedCachedProperty
    def cached_character_class_levels(self) -> list[CharacterClassLevel]:
        """All CharacterClassLevel records for this character's ObjectDB.

        Serves as the ``to_attr`` target for::

            Prefetch(
                "character_class_levels",
                queryset=CharacterClassLevel.objects.select_related("character_class"),
                to_attr="cached_character_class_levels",
            )

        When prefetched, Django populates this directly. When accessed without
        prefetch, falls back to a fresh query.

        A ``CharacterClassLevel`` save or delete clears it (``related_cache_fields``). A
        write that calls neither must call::

            sheet.invalidate_class_level_cache()
        """
        from world.classes.models import CharacterClassLevel  # noqa: PLC0415

        return list(
            CharacterClassLevel.objects.filter(character=self).select_related("character_class")
        )

    @property
    def current_level(self) -> int:
        """Character's current level — the highest level across all class assignments.

        Returns 0 if the character has no class assignments (freshly created test
        characters, NPCs without classes).

        Read off ``cached_character_class_levels``, which costs no query once it is kept.
        The number itself is not kept: one worked out from rows read before a level was
        gained would outlive them (#5370).
        """
        levels = [ccl.level for ccl in self.cached_character_class_levels]
        return max(levels) if levels else 0

    def invalidate_class_level_cache(self) -> None:
        """Clear the cached class-level data.

        A ``CharacterClassLevel`` save or delete already clears it
        (``related_cache_fields``). Call this after a write that calls neither (a
        queryset or bulk write), so subsequent reads of ``current_level`` and
        ``cached_character_class_levels`` reflect it.
        """
        del self.cached_character_class_levels

    @cached_property
    def cached_achievements_held(self) -> set[Achievement]:
        """Set of Achievement instances this character has earned.

        Serves as the ``to_attr`` target for::

            Prefetch(
                "achievements__achievement",
                queryset=CharacterAchievement.objects.select_related("achievement"),
                to_attr="cached_achievements_held",
            )

        When prefetched, Django populates this directly. When accessed without
        prefetch, falls back to a fresh query.

        To invalidate after granting or revoking an achievement::

            sheet.invalidate_achievement_cache()
        """

        return {ca.achievement for ca in self.achievements.select_related("achievement").all()}

    def invalidate_achievement_cache(self) -> None:
        """Clear the cached achievement data.

        Call this after any code path that grants or revokes a
        ``CharacterAchievement`` for this sheet.  Achievement services and
        admin actions must call this so subsequent reads of
        ``cached_achievements_held`` reflect the mutation.

        Example::

            CharacterAchievement.objects.create(character_sheet=sheet, ...)
            sheet.invalidate_achievement_cache()
        """
        self.__dict__.pop("cached_achievements_held", None)

    @cached_property
    def cached_active_condition_templates(self) -> set[ConditionTemplate]:
        """Set of ConditionTemplate instances currently active on this character.

        Queries ConditionInstance rows where target == self.character (ObjectDB).
        Only non-suppressed instances are included.

        Serves as the ``to_attr`` target for::

            Prefetch(
                "character__condition_instances",
                queryset=ConditionInstance.objects.filter(
                    is_suppressed=False, resolved_at__isnull=True
                ).select_related("condition"),
                to_attr="cached_active_condition_templates",
            )

        When prefetched, Django populates this directly. When accessed without
        prefetch, falls back to a fresh query.

        To invalidate after applying or removing a condition::

            sheet.invalidate_condition_cache()
        """
        from world.conditions.models import ConditionInstance  # noqa: PLC0415

        return {
            ci.condition
            for ci in ConditionInstance.objects.filter(
                target=self.character,
                is_suppressed=False,
                resolved_at__isnull=True,
            ).select_related("condition")
        }

    def invalidate_condition_cache(self) -> None:
        """Clear the cached active-condition data.

        Call this after any code path that applies, removes, or suppresses
        a ``ConditionInstance`` for this character.

        Example::

            ConditionInstance.objects.filter(target=sheet.character, ...).delete()
            sheet.invalidate_condition_cache()
        """
        self.__dict__.pop("cached_active_condition_templates", None)

    # ==========================================================================
    # Corruption helpers (Scope #7)
    # ==========================================================================

    def get_corruption_stage(self, resonance: Resonance) -> int:
        """Return current Corruption stage for one resonance (0-5).

        0 = no condition exists or no current stage. 1-5 = current_stage.stage_order.
        ``sheet.character`` is the ObjectDB target for ConditionInstance rows.
        """
        from world.conditions.models import ConditionInstance  # noqa: PLC0415

        instance = (
            ConditionInstance.objects.filter(
                target=self.character,
                condition__corruption_resonance=resonance,
            )
            .select_related("current_stage")
            .first()
        )
        if instance is None or instance.current_stage is None:
            return 0
        return instance.current_stage.stage_order

    def get_tether_strain_stage(self) -> int:
        """Return the Sineater's current Tether Strain condition stage (0-5).

        0 = no condition instance exists or no current stage. 1-5 = current_stage.stage_order.
        ``sheet.character`` is the ObjectDB target for ConditionInstance rows.
        """
        from world.conditions.models import ConditionInstance  # noqa: PLC0415

        instance = (
            ConditionInstance.objects.filter(
                target=self.character,
                condition__name="Tether Strain",
            )
            .select_related("current_stage")
            .first()
        )
        if instance is None or instance.current_stage is None:
            return 0
        return instance.current_stage.stage_order

    @cached_property
    def saved_outfits(self) -> CharacterSheetOutfitsHandler:
        """Cached handler for this sheet's saved outfit definitions.

        Named ``saved_outfits`` rather than ``outfits`` because Django's
        reverse RelatedManager from ``Outfit.character_sheet`` already
        occupies the ``outfits`` attribute on this class.
        """
        from world.items.handlers import CharacterSheetOutfitsHandler  # noqa: PLC0415

        return CharacterSheetOutfitsHandler(self)

    @cached_property
    def is_protagonism_locked(self) -> bool:
        """True if the character is mechanically locked from protagonism.

        Today: corruption terminal stage (stage_order=5) is the only source.
        Future: berserker terminal state, possession, etc. extend the OR.
        """
        return self._has_corruption_terminal_stage()

    def _has_corruption_terminal_stage(self) -> bool:
        """Return True if any per-resonance Corruption condition is at stage 5."""
        from world.conditions.models import ConditionInstance  # noqa: PLC0415

        return ConditionInstance.objects.filter(
            target=self.character,
            condition__corruption_resonance__isnull=False,
            current_stage__stage_order=5,
        ).exists()

    @PrunedCachedProperty
    def cached_resonances(self) -> list[CharacterResonance]:
        """This sheet's CharacterResonance rows, fed by the interaction feed's Prefetch
        (see ``world/scenes/interaction_views.py``, ``to_attr`` "cached_resonances")."""
        from world.magic.models import CharacterResonance  # noqa: PLC0415

        return list(
            CharacterResonance.objects.filter(character_sheet=self).select_related(
                "resonance__affinity"
            )
        )

    @PrunedCachedProperty
    def cached_vitals(self) -> list[CharacterVitals]:
        """This character's one health row, or nothing (#5642). Damage and healing fetch the row
        on their own, so a reader that asks often reads it here: any ``CharacterVitals`` save or
        delete drops it, on every copy of this sheet (``PopsParentRowsMixin``)."""
        from world.vitals.models import CharacterVitals  # noqa: PLC0415

        return list(CharacterVitals.objects.filter(character_sheet=self))

    @PrunedCachedProperty
    def cached_primary_persona(self) -> list[Persona]:
        """This sheet's PRIMARY persona, fed by the interaction feed's Prefetch
        (see ``world/scenes/interaction_views.py``, ``to_attr`` "cached_primary_persona")."""
        from world.scenes.constants import PersonaType  # noqa: PLC0415

        return list(self.personas.filter(persona_type=PersonaType.PRIMARY))

    @property
    def in_control(self) -> bool:
        """Whether this character is in control of their own actions.

        Derived from active conditions on each read: False if any active
        condition's category is ``alters_behavior`` (rage/possession/charm/
        mind-control). Reuses the canonical consent signal (ADR-0024) — not a
        stored flag and not a per-status name lookup.

        Deliberately NOT a ``@cached_property``. The active-condition list is
        already cached on the character's ``CharacterConditionHandler``
        (``character.conditions`` — a ``cached_property`` whose ``invalidate()``
        is called by every condition mutation service), so this property reads
        that cache and never issues its own query. Caching the *derived boolean*
        here would create a second, uncoordinated cache that the conditions
        handler cannot invalidate — exactly the stale-control bug that surfaced
        in PR #1605 review, where ``revert_alternate_self`` had to manually
        ``pop`` the cached value to see a freshly-cleared rage condition. As a
        plain property it always reflects the freshest conditions the handler
        knows, and no caller needs to invalidate it.

        A benign shift (bird-to-fly) has no alters_behavior conditions, so this
        stays True and the form is self-revertible anytime.
        """
        # A condition decayed to severity 0 carries resolved_at and no longer holds the
        # character (#4752). The handler's active list has no resolved gate, so skip here.
        return not any(
            inst.condition.category.alters_behavior and inst.resolved_at is None
            for inst in self.character.conditions.active()
        )

    def display_ic(self) -> str:
        """Delegate to primary_persona.display_ic()."""
        return self.primary_persona.display_ic()

    def display_with_history(self) -> str:
        """Delegate to primary_persona.display_with_history()."""
        return self.primary_persona.display_with_history()

    def display_to_staff(self) -> str:
        """Delegate to primary_persona.display_to_staff()."""
        return self.primary_persona.display_to_staff()

    def effective_capability(self, capability: CapabilityType) -> int:
        """Authored magnitude for this character's hold on ``capability``.

        Direct passthrough — get_effective_capability_value already takes a
        CharacterSheet + CapabilityType instance. Exists so CharacterSheet
        conforms to world.mechanics.types.HasCapabilities alongside BattleUnit.
        """
        from world.conditions.services import get_effective_capability_value  # noqa: PLC0415

        return get_effective_capability_value(self, capability)

    def has_property(self, prop: Property) -> bool:
        """True if this character carries ``prop`` by any route the shared reader counts.

        A stored ``ObjectProperty``, a tag on the persona it presents as, or an active
        condition that grants it (``world.mechanics.property_reader``). Exists so
        CharacterSheet conforms to world.mechanics.types.HasProperties alongside BattleUnit.
        """
        from world.mechanics.property_reader import read_property  # noqa: PLC0415

        return read_property(self.character, prop).value > 0

    # Durance intake arc (#2479)
    durance_entered_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="When the character was registered into the Durance arc via the intake rite.",
    )
    durance_cohort = models.ForeignKey(
        "arxii.DuranceCohort",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="members",
        help_text="Cached cohort for cheap reads; canonical membership is CohortEnrollment.",
    )

    class Meta:
        verbose_name = "Character Sheet"
        verbose_name_plural = "Character Sheets"


# CharacterDescription model removed - functionality moved to:
# - evennia_extensions.ObjectDisplayData for basic display info
#   (colored_name, longname, descriptions)
# - world.scenes.Persona for character identities and contextual appearances


# --- Canonical models for gender and pronouns --------------------------------


class Gender(NaturalKeyMixin, SharedMemoryModel):
    """
    Canonical gender identities available across the site.

    Decoupled from pronouns so players can mix gender identity with any pronoun set.
    """

    key = models.CharField(max_length=50, unique=True, help_text="Internal key (e.g., 'male')")
    display_name = models.CharField(max_length=100, help_text="Display label (e.g., 'Male')")

    # Character generation offers only these; a row staff keep for NPCs or
    # disguises (an "Indeterminable", when that slice lands) is authored with
    # this off and never reaches the picker (#4022). A sheet with no gender at
    # all is the unknown case; the old unread ``is_default`` flag is gone.
    is_cg_selectable = models.BooleanField(
        default=True,
        help_text="Offered in character generation. Off for rows staff use for NPCs or disguises.",
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["key"]

    class Meta:
        verbose_name = "Gender"
        verbose_name_plural = "Genders"
        ordering = ["display_name"]

    def __str__(self) -> str:
        return self.display_name


class Pronouns(NaturalKeyMixin, SharedMemoryModel):
    """
    Canonical pronoun sets available across the site.

    Decoupled from gender so players can choose any pronoun combination.
    """

    key = models.CharField(max_length=50, unique=True, help_text="Internal key (e.g., 'he_him')")
    display_name = models.CharField(max_length=100, help_text="Display label (e.g., 'he/him')")

    # Pronoun forms
    subject = models.CharField(max_length=50, help_text="Subject pronoun (e.g., 'he')")
    object = models.CharField(max_length=50, help_text="Object pronoun (e.g., 'him')")
    possessive = models.CharField(max_length=50, help_text="Possessive pronoun (e.g., 'his')")

    is_default = models.BooleanField(
        default=False,
        help_text="Whether this is the default option when none selected",
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["key"]

    class Meta:
        verbose_name = "Pronoun Set"
        verbose_name_plural = "Pronoun Sets"
        ordering = ["display_name"]

    def __str__(self) -> str:
        return self.display_name


class CharacterEnemy(RelatedCacheClearingMixin, SharedMemoryModel):
    """Who wants this character to fail, and what the world paid for it (#3621).

    Written once at character generation from the draft's enemy pick; staff may place a
    free-written one later (linking a real person's group or a real group recomputes the
    price and flips ``status``). A person is priced on ``power_tier``, a group on
    ``reach`` (from its ``OrganizationType``, or the Beginning offer's override); both by
    ``degree``. The row itself is owner, staff and assigned-GM reading; every other viewer
    of the sheet sees ``public_line`` only. ``secret`` holds the private "why" when the
    player made one; ``why`` is then blank on the row.
    """

    #: Saving or deleting a row clears the sheet's cached handlers
    #: (``CharacterSheet.enemy_rows``, ADR-0278).
    related_cache_fields: ClassVar[list[str]] = ["character"]

    character = models.ForeignKey(
        "arxii.CharacterSheet",
        on_delete=models.CASCADE,
        related_name="enemies",
    )
    kind = models.CharField(max_length=8, choices=EnemyKind.choices)
    organization = models.ForeignKey(
        "arxii.Organization",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="enemies_of",
        help_text=(
            "The group, or the group a person belongs to. Null until staff place a "
            "free-written enemy."
        ),
    )
    family = models.ForeignKey(
        "arxii.Family",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="enemies_of",
        help_text="A family target, when the group is a family rather than an organization.",
    )
    figure_name = models.CharField(
        max_length=200,
        blank=True,
        help_text="The person's name (a person), or the free-written group's name until placed.",
    )
    power_tier = models.CharField(
        max_length=10, choices=EnemyPowerTier.choices, blank=True, help_text="A person's power."
    )
    reach = models.CharField(
        max_length=12,
        blank=True,
        help_text="A group's reach (societies.EnemyReach), copied at pricing time.",
    )
    degree = models.CharField(max_length=10, choices=EnemyDegree.choices)
    price = models.PositiveIntegerField(
        default=0, help_text="CG points awarded for carrying this enemy."
    )
    why = models.TextField(
        blank=True, help_text="Why they want it; blank when it lives in a Secret."
    )
    public_line = models.TextField(
        blank=True, help_text="How the character's sheet says it to everyone else."
    )
    secret = models.ForeignKey(
        "arxii.Secret",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="enemy_rows",
        help_text="The private why, when the player made it a Secret.",
    )
    reason = models.ForeignKey(
        "arxii.EnemyReason",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="character_enemies",
        help_text="Why they want it, from the authored list (#3709); ``why`` is the own words.",
    )
    status = models.CharField(max_length=8, choices=EnemyStatus.choices, default=EnemyStatus.PLACED)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Character enemy"
        verbose_name_plural = "Character enemies"
        ordering = ["character_id", "-price", "id"]

    def __str__(self) -> str:
        target = self.target_name
        return f"{self.character}: {target} ({self.get_degree_display()})"

    @property
    def target_name(self) -> str:
        if self.kind == EnemyKind.PERSON:
            return self.figure_name
        if self.organization_id is not None:
            return self.organization.name
        if self.family_id is not None:
            return self.family.name
        return self.figure_name
