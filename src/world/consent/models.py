"""
OOC Consent system models.

Simple player-controlled visibility groups for sharing content.
Separate from IC mechanical relationships.

Uses RosterTenure instead of ObjectDB because characters can change hands
between players - consent belongs to the player's tenure, not the character.
"""

from typing import ClassVar

from django.db import models

from core.models import ArxSharedMemoryModel as SharedMemoryModel
from core.natural_keys import NaturalKeyManager, NaturalKeyMixin
from evennia_extensions.cached_property import PopsParentRowsMixin
from world.consent.constants import ConsentMode
from world.roster.models import RosterTenure


class ConsentGroup(SharedMemoryModel):
    """
    A custom group created by a player for consent/visibility purposes.

    Examples: "My Trusted Circle", "Scene Partners", "Guild Members"
    """

    owner = models.ForeignKey(
        RosterTenure,
        on_delete=models.CASCADE,
        related_name="consent_groups",
        help_text="Tenure (player-character instance) that owns this group.",
    )
    name = models.CharField(
        max_length=100,
        help_text="Name of this consent group.",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ["owner", "name"]
        verbose_name = "Consent Group"
        verbose_name_plural = "Consent Groups"

    def __str__(self) -> str:
        return f"{self.owner}: {self.name}"


class ConsentGroupMember(SharedMemoryModel):
    """Membership in a consent group."""

    group = models.ForeignKey(
        ConsentGroup,
        on_delete=models.CASCADE,
        related_name="members",
    )
    tenure = models.ForeignKey(
        RosterTenure,
        on_delete=models.CASCADE,
        related_name="consent_memberships",
        help_text="Tenure (player-character instance) that is a member.",
    )
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ["group", "tenure"]
        verbose_name = "Consent Group Member"
        verbose_name_plural = "Consent Group Members"

    def __str__(self) -> str:
        return f"{self.tenure} in {self.group.name}"


class VisibilityMixin(models.Model):
    """
    Mixin for models that need OOC visibility control.

    Usage:
        class MyModel(VisibilityMixin, models.Model):
            # Your fields...
            pass

        # Check visibility:
        if my_instance.is_visible_to(viewer_tenure):
            # show content
    """

    class VisibilityMode(models.TextChoices):
        PUBLIC = "public", "Public"
        PRIVATE = "private", "Private"
        CHARACTERS = "characters", "Specific Characters"
        GROUPS = "groups", "Consent Groups"

    visibility_mode = models.CharField(
        max_length=20,
        choices=VisibilityMode.choices,
        default=VisibilityMode.PRIVATE,
        help_text="Who can see this content.",
    )
    visible_to_tenures = models.ManyToManyField(
        RosterTenure,
        blank=True,
        related_name="%(class)s_visible",
        help_text="Tenures who can see this (if mode is 'characters').",
    )
    visible_to_groups = models.ManyToManyField(
        ConsentGroup,
        blank=True,
        related_name="%(class)s_visible",
        help_text="Consent groups who can see this (if mode is 'groups').",
    )
    excluded_tenures = models.ManyToManyField(
        RosterTenure,
        blank=True,
        related_name="%(class)s_excluded",
        help_text="Tenures explicitly excluded even if otherwise visible.",
    )

    class Meta:
        abstract = True

    def is_visible_to(self, viewer: RosterTenure) -> bool:
        """
        Check if viewer can see this content.

        Visibility rules:
        - Excluded tenures are always blocked
        - PUBLIC: Everyone can see
        - PRIVATE: No one can see (except owner, handled by caller)
        - CHARACTERS: Only specified tenures
        - GROUPS: Only members of specified groups
        """
        # Exclusion always takes priority
        if self.excluded_tenures.filter(pk=viewer.pk).exists():
            return False

        if self.visibility_mode == self.VisibilityMode.PUBLIC:
            return True

        if self.visibility_mode == self.VisibilityMode.PRIVATE:
            return False

        if self.visibility_mode == self.VisibilityMode.CHARACTERS:
            return self.visible_to_tenures.filter(pk=viewer.pk).exists()

        if self.visibility_mode == self.VisibilityMode.GROUPS:
            return self.visible_to_groups.filter(members__tenure=viewer).exists()

        return False


class SocialConsentCategory(NaturalKeyMixin, SharedMemoryModel):
    """A data-driven kind of social action for consent purposes (#1141).

    Seeded rows (Romantic, Hostile, Manipulative, General). Staff add more
    without code changes. ActionTemplates are tagged with a category; players
    set per-category consent rules.
    """

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["key"]

    key = models.SlugField(
        max_length=50,
        unique=True,
        help_text="Stable slug (e.g. 'romantic', 'hostile').",
    )
    name = models.CharField(max_length=100, help_text="Player-facing label.")
    description = models.TextField(blank=True, help_text="What this category covers.")
    display_order = models.PositiveIntegerField(
        default=0, help_text="Sort order in the consent UI."
    )
    parent = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="children",
        help_text=(
            "Parent category in the consent tree (#2170); None = a root group. A player rule "
            "on a group, or on any group above it, applies to it: the nearest rule wins. "
            "Lets a player set one node (e.g. 'All Antagonism') and have every category "
            "beneath it follow, overriding only where they want an exception. When the "
            "player has set no rule anywhere up the chain, the group's own default mode "
            "applies."
        ),
    )
    default_mode = models.CharField(
        max_length=20,
        choices=ConsentMode.choices,
        default=ConsentMode.EVERYONE,
        help_text=(
            "Targeting mode for a player who has set no rule on this group or on any group "
            "above it. A group under a parent uses its own default here, not its parent's: "
            "set it to open one group beneath a closed parent, or to close one beneath an "
            "open parent. EVERYONE is default-allow, and ALL_BUT_BLACKLIST reads the same because "
            "a blacklist row refuses in every mode; FRIENDS_WHITELIST/RIVALS/ALLOWLIST make "
            "it opt-in."
        ),
    )
    asks_before_acting = models.BooleanField(
        default=False,
        help_text=(
            "The actor's deed waits for the target's answer (a makeover, #4187). Offers the "
            "Ask me / Always allow / Never choices instead of the social-action modes, and "
            "its whitelist skips the ask while its blacklist refuses, whatever the mode."
        ),
    )
    refusable_from_npcs = models.BooleanField(
        default=False,
        help_text=(
            "A player may refuse this kind of action from a played major NPC "
            "(romantic, for instance). Tick it for the categories a player can say no to."
        ),
    )

    class Meta:
        ordering = ["display_order", "name"]
        verbose_name = "Social Consent Category"
        verbose_name_plural = "Social Consent Categories"

    def __str__(self) -> str:
        return self.name

    def ancestor_chain(self) -> list["SocialConsentCategory"]:
        """This category then each parent up to the root — ``[leaf, …, root]`` (#2170).

        The order consulted by the consent walk-up: the first node (starting at this
        category) that has a player rule wins; if none do, the category's own
        ``default_mode`` governs, which is the first node of the chain (#5412). Cycle-guarded
        so a mis-seeded loop can't hang the resolver.
        """
        chain: list[SocialConsentCategory] = []
        seen: set[int] = set()
        node: SocialConsentCategory | None = self
        while node is not None and node.pk not in seen:
            chain.append(node)
            seen.add(node.pk)
            node = node.parent
        return chain

    def is_refusable_from_npcs(self) -> bool:
        """True when this category or any ancestor is flagged ``refusable_from_npcs`` (#4418).

        The flag is inherited down the tree, like the consent rules: a child of
        ``romantic`` is as refusable as ``romantic`` itself.
        """
        return any(node.refusable_from_npcs for node in self.ancestor_chain())


class SocialConsentPreference(SharedMemoryModel):
    """Per-tenure opt-out for social action targeting (#544, #1141).

    One row per RosterTenure (unique). Default: all social actions allowed.
    Per-category rules are stored in SocialConsentCategoryRule.
    """

    tenure = models.OneToOneField(
        RosterTenure,
        on_delete=models.CASCADE,
        related_name="social_consent_preference",
        help_text="One preference record per tenure.",
    )
    allow_social_actions = models.BooleanField(
        default=True,
        help_text="If False, this character never appears as a valid social action target.",
    )

    class Meta:
        verbose_name = "Social Consent Preference"
        verbose_name_plural = "Social Consent Preferences"

    def __str__(self) -> str:
        return f"SocialConsentPreference({self.tenure_id})"


class SocialConsentCategoryRule(SharedMemoryModel):
    """Per-category targeting mode for a tenure's consent preference (#1141).

    An absent row means the nearest rule up the category's parent chain applies, and with
    none anywhere up the chain, the category's own ``default_mode`` (#5412).
    """

    preference = models.ForeignKey(
        SocialConsentPreference,
        on_delete=models.CASCADE,
        related_name="category_rules",
    )
    category = models.ForeignKey(
        SocialConsentCategory,
        on_delete=models.CASCADE,
        related_name="rules",
    )
    mode = models.CharField(
        max_length=20,
        choices=ConsentMode.choices,
        default=ConsentMode.EVERYONE,
        help_text=(
            "EVERYONE (anyone), ALL_BUT_BLACKLIST (anyone but this category's "
            "blacklist; a blacklist row refuses in every mode), FRIENDS_WHITELIST (OOC "
            "friends + whitelist), or ALLOWLIST (only whitelisted actors)."
        ),
    )

    class Meta:
        unique_together = ["preference", "category"]
        verbose_name = "Social Consent Category Rule"
        verbose_name_plural = "Social Consent Category Rules"

    def __str__(self) -> str:
        return f"{self.preference.tenure_id}:{self.category.key}={self.mode}"


def _listed_face_label(
    face: object, stored_name: str, tenure: RosterTenure, public_label: str
) -> str:
    """What a consent list row shows (#5403): ``public_label`` for a character's own face,
    else that face's name."""
    if face is None:
        return stored_name
    if face.pk == tenure.roster_entry.character_sheet.primary_persona.pk:
        return public_label
    return face.name


class SocialConsentWhitelist(PopsParentRowsMixin, SharedMemoryModel):
    """Explicit whitelist entry: allowed_tenure may target owner_tenure socially (#544, #1141).

    Scoped per category; admits the actor under ALLOWLIST and under the friends modes, and a
    blacklist row on the same group still refuses them (#5412). The row names the face that
    was shown (``allowed_persona``) and admits that face alone (#5403, ADR-5403-E).
    """

    # The owner tenure's ``cached_consent_whitelist`` list (#5403).
    parent_cached_rows: ClassVar[list[tuple[str, str]]] = [
        ("owner_tenure", "cached_consent_whitelist")
    ]

    owner_tenure = models.ForeignKey(
        RosterTenure,
        on_delete=models.CASCADE,
        related_name="social_consent_whitelist_owned",
        help_text="Tenure that owns the preference (receives social actions).",
    )
    allowed_tenure = models.ForeignKey(
        RosterTenure,
        on_delete=models.CASCADE,
        related_name="social_consent_whitelist_allowed",
        help_text="Tenure permitted to target owner_tenure with social actions.",
    )
    allowed_persona = models.ForeignKey(
        "arxii.Persona",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="consent_whitelisted",
        help_text="The face that is admitted.",
    )
    allowed_face_name = models.CharField(
        max_length=255,
        blank=True,
        default="",
        db_default="",
        help_text="The admitted face's name, still shown if that face is removed.",
    )
    category = models.ForeignKey(
        SocialConsentCategory,
        on_delete=models.CASCADE,
        related_name="whitelist_entries",
        help_text="Allowlist is scoped per category.",
    )
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["owner_tenure", "allowed_tenure", "allowed_persona", "category"],
                condition=models.Q(allowed_persona__isnull=False),
                name="unique_consent_whitelist_face",
            ),
        ]
        verbose_name = "Social Consent Whitelist Entry"
        verbose_name_plural = "Social Consent Whitelist Entries"

    def __str__(self) -> str:
        return (
            f"SocialConsentWhitelist({self.owner_tenure_id} ← "
            f"{self.allowed_tenure_id} [{self.category_id}])"
        )

    def save(self, *args: object, **kwargs: object) -> None:
        if self.allowed_persona is not None and not self.allowed_face_name:
            self.allowed_face_name = self.allowed_persona.name
        super().save(*args, **kwargs)

    def shown_as(self, public_label: str) -> str:
        """The listed face: ``public_label`` for a character's own face."""
        return _listed_face_label(
            self.allowed_persona, self.allowed_face_name, self.allowed_tenure, public_label
        )


class SocialConsentBlacklist(PopsParentRowsMixin, SharedMemoryModel):
    """Explicit antagonism blacklist: blocked_tenure may NOT target owner_tenure (#1698).

    Scoped per category (and the categories beneath it); a row refuses the person in every
    mode, ahead of the whitelist and friendship (#5412). This is the "I'd rather not be
    antagonized by this specific person" surface, deliberately weaker than a scenes.Block
    (which severs all interaction): a blacklist only excludes the person from *this
    category's* social targeting, and the blocked party is never told.

    The row names the face that was shown (``blocked_persona``) and also refuses the player
    behind it, under any character and any face, without ever showing the link (#5403,
    ADR-5403-E).
    """

    # The owner tenure's ``cached_consent_blacklist`` list (#5403).
    parent_cached_rows: ClassVar[list[tuple[str, str]]] = [
        ("owner_tenure", "cached_consent_blacklist")
    ]

    owner_tenure = models.ForeignKey(
        RosterTenure,
        on_delete=models.CASCADE,
        related_name="social_consent_blacklist_owned",
        help_text="Tenure that owns the preference (does NOT want these actions).",
    )
    blocked_tenure = models.ForeignKey(
        RosterTenure,
        on_delete=models.CASCADE,
        related_name="social_consent_blacklist_blocked",
        help_text="Tenure barred from targeting owner_tenure in this category.",
    )
    blocked_persona = models.ForeignKey(
        "arxii.Persona",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="consent_blacklisted",
        help_text="The face that was refused.",
    )
    blocked_face_name = models.CharField(
        max_length=255,
        blank=True,
        default="",
        db_default="",
        help_text="The refused face's name, still shown if that face is removed.",
    )
    category = models.ForeignKey(
        SocialConsentCategory,
        on_delete=models.CASCADE,
        related_name="blacklist_entries",
        help_text="Blacklist is scoped per category.",
    )
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["owner_tenure", "blocked_tenure", "blocked_persona", "category"],
                condition=models.Q(blocked_persona__isnull=False),
                name="unique_consent_blacklist_face",
            ),
        ]
        verbose_name = "Social Consent Blacklist Entry"
        verbose_name_plural = "Social Consent Blacklist Entries"

    def __str__(self) -> str:
        return (
            f"SocialConsentBlacklist({self.owner_tenure_id} ⊘ "
            f"{self.blocked_tenure_id} [{self.category_id}])"
        )

    def save(self, *args: object, **kwargs: object) -> None:
        if self.blocked_persona is not None and not self.blocked_face_name:
            self.blocked_face_name = self.blocked_persona.name
        super().save(*args, **kwargs)

    def shown_as(self, public_label: str) -> str:
        """The listed face: ``public_label`` for a character's own face."""
        return _listed_face_label(
            self.blocked_persona, self.blocked_face_name, self.blocked_tenure, public_label
        )
