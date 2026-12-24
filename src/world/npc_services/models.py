"""Unified NPC service framework models.

`NPCServiceOffer` is the single offer surface across every kind of "ask NPC
for thing" interaction — permits today; missions, loans, training, favors,
etc. as their per-kind details models + effect handlers register.

`NPCStanding` is the per-(PC persona, NPC persona) durable disposition row,
shared across every kind of NPC service. Relocated here from
`world.missions` (was `MissionGiverStanding`) — missions imports it back for
mission-availability gates.

Per-kind 1:1 details models (e.g., `PermitOfferDetails`) mirror the
`ItemFacet` composition pattern. Plan 3 (#668) fills in the permit-specific
fields + the real effect handler body.
"""

from __future__ import annotations

from typing import ClassVar

from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from core.descriptors import ReverseOneToOneOrNone
from core.managers import ArxSharedMemoryManager
from core.mixins import DiscriminatorMixin
from core.models import ArxSharedMemoryModel as SharedMemoryModel
from core.natural_keys import NaturalKeyManager, NaturalKeyMixin
from evennia_extensions.cached_property import PopsParentRowsMixin
from evennia_extensions.shared_rows import SharedRows
from world.contributors.models import CreditedContent
from world.npc_services.constants import (
    DrawMode,
    NpcRegardEventReason,
    OfferKind,
    ReactionMetric,
    RecordedProfileStatus,
    RegardTargetType,
    SummonsStatus,
)

# Cross-app FK string for the Persona model, referenced by several fields below.
# Centralized to avoid the duplicated-literal SonarCloud smell (python:S1192).
_PERSONA_FK = "arxii.Persona"
_ORG_MODEL_PATH = "arxii.Organization"
_ROOM_PROFILE_FK = "arxii.RoomProfile"
_NPC_OFFER_DETAILS_HELP_TEXT = "The NPCServiceOffer row this details model decorates."
_REGARD_EVENT_CONFIG_LABEL = "Regard Event Config"


class NPCStanding(SharedMemoryModel):
    """Per-(PC persona, NPC persona) durable disposition.

    Used by every kind of NPC service to gate offers on standing /
    affection. Class-1 nameless functionary interactions do NOT create
    rows; class-2+ named NPCs do. Standing and cooldown are deliberately
    orthogonal — cooldown lives on :class:`OfferCooldown` (per-offer per-
    persona) so it works for every offer kind, not just NPC-rooted ones.
    """

    persona = models.ForeignKey(
        _PERSONA_FK,
        on_delete=models.PROTECT,
        related_name="npc_standings",
        help_text="The PC's persona that holds this standing.",
    )
    npc_persona = models.ForeignKey(
        _PERSONA_FK,
        on_delete=models.PROTECT,
        related_name="standings_held_by",
        help_text="The NPC's persona the standing is with.",
    )
    affection = models.IntegerField(
        default=0,
        help_text=(
            "Per-persona-pair standing / affection. Predicate gate "
            "`min_npc_standing` reads this. Negative values mean disliked. "
            "Movement mechanic (flirt/seduce/cultivation checks) is adjacent "
            "gameplay work that mutates this value; the model just carries it."
        ),
    )
    last_interaction_summary = models.TextField(
        blank=True,
        help_text=(
            "Free-text summary of the last interaction; used by both mission "
            "and functionary contexts to surface 'why we left off where we did'."
        ),
    )
    debt = models.PositiveSmallIntegerField(
        default=0,
        help_text=(
            "Outstanding debt owed to this NPC from over-ceiling emergency draws "
            "(#1718). Generic: any future petition-style NPC feature may reuse this "
            "field, not just Court grant negotiation."
        ),
    )
    debt_baseline_affection = models.IntegerField(
        default=0,
        help_text=(
            "Snapshot of `affection` at the moment `debt` was last incurred. Debt "
            "repays on read as affection grows past this baseline (#1718)."
        ),
    )
    debt_baseline_missions_completed = models.PositiveSmallIntegerField(
        default=0,
        help_text=(
            "Snapshot of the caller-supplied completed-mission count at the moment "
            "`debt` was last incurred. Debt repays on read as that count grows past "
            "this baseline (#1718)."
        ),
    )
    consecutive_failed_petitions = models.PositiveSmallIntegerField(
        default=0,
        help_text=(
            "Consecutive failed/botched petition-style checks against this NPC "
            "(#1718). Increments on failure, resets to 0 on success. Mirrors "
            "`Contract.consecutive_missed` (world.currency)."
        ),
    )
    consecutive_refused_summons = models.PositiveSmallIntegerField(
        default=0,
        help_text=(
            "Consecutive refused/expired summonses from this NPC (#2050). "
            "Increments on decline/expire, resets to 0 on acceptance. Mirrors "
            "`consecutive_failed_petitions` — generic per ADR-0085."
        ),
    )
    last_changed_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["persona", "npc_persona"],
                name="unique_npcstanding_persona_npc",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.persona} ↔ {self.npc_persona} (affection={self.affection})"


class NPCRole(NaturalKeyMixin, CreditedContent, SharedMemoryModel):
    """A kind of NPC role — a bundle of `NPCServiceOffer` rows.

    One role can be instantiated across the world as multiple class-1 NPCs
    (every Builders Guild Clerk in every guild hall) or attached to a
    specific class-2+ named NPC. Offers are authored on the role; per-NPC
    overrides are a follow-up.

    Carries `NaturalKeyMixin` (#2266 review fix) so the content pipeline's
    emitted fixture JSON (natural-key format, no "pk" key) resolves an
    existing same-name row on `loaddata` instead of blind-INSERTing into it
    and raising `IntegrityError` on the unique `name` constraint. Per #946,
    `loaddata` on a `SharedMemoryModel` can INSERT via a natural key but
    cannot UPDATE — the identity map returns the cached instance before the
    new field values land. `core_management.content_fixtures.load_entries`
    (`update_or_create`) remains the only update-safe path; the emitted
    fixture JSON is fresh-DB/insert-or-resolve only.
    """

    name = models.CharField(
        max_length=200,
        unique=True,
        help_text="Display name; e.g., 'Builders Guild Clerk', 'Town Guard'.",
    )
    description = models.TextField(
        blank=True,
        help_text="Admin-editable flavor; what this role does in the world.",
    )
    default_description_template = models.TextField(
        blank=True,
        help_text=(
            "Fallback flavor description rendered when a class-1 nameless NPC "
            "of this role is presented to the player. Class-2+ NPCs use their "
            "persona's description instead."
        ),
    )
    default_rapport_starting_value = models.IntegerField(
        default=0,
        help_text=(
            "Initial in-interaction rapport for class-1 interactions. "
            "Class-2/3/4 interactions start at `default + NPCStanding.affection`."
        ),
    )
    faction_affiliation = models.ForeignKey(
        _ORG_MODEL_PATH,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="npc_roles",
        help_text=(
            "Optional org this role fronts for (e.g., Builders Guild Clerk → "
            "Builders Guild Organization). Used by org-scoped permission filters."
        ),
    )
    teaches_tradition = models.ForeignKey(
        "arxii.Tradition",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="teaching_npc_roles",
        help_text=(
            "Optional: the Tradition this role's trainer teaches signature "
            "techniques for (#2440). Gates TRAIN-offer signature-technique "
            "availability to learners who belong to the same Tradition "
            "(CharacterTradition membership). Blank = the role only trains "
            "shared (Path × Gift) pool techniques, no tradition signatures. "
            "A skill course this role offers is taught in this Tradition's manner, so a "
            "student whose Major Gift, or whose Gift resonance's affinity, it favors "
            "finds the course sessions easier. A role with no Tradition cannot offer a "
            "course in Reflection, Heroism, Villainy or a fighting style's skill, and its "
            "other courses are neutral for every student."
        ),
    )
    is_active = models.BooleanField(
        default=True,
        help_text=(
            "Master on/off switch for the role (#686). When False, no offer on "
            "this role is eligible in available_offers, regardless of per-offer "
            "state. Staff use this to disable a role without deleting it; "
            "migrated value from the legacy `MissionGiver.is_active`."
        ),
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["name"]

    def __str__(self) -> str:
        return self.name


class Functionary(PopsParentRowsMixin, SharedMemoryModel):
    """A **class-1** NPC placed in a room — the abstracted, non-piloted anchor for a room's
    gameplay loops: mission-giving, permit approval, mission-reporting, and future services
    (#1766).

    A Functionary is a *placement* of an :class:`NPCRole` in a specific room. Because it has
    no ObjectDB and no ``scenes.Persona`` (those are the class-2 **Standing NPC** / class-3-4
    **Story NPC** rungs), it carries its own ``room`` FK so the world knows where it stands —
    where a player must be to interact with it. One role has many Functionary placements (a
    Builders Guild Clerk in every guild hall). Promotion of a Functionary into a named, owned
    **asset** (class-1 → class-2) is the Asset/Companion system's job (#672); a Functionary is
    the rung-1 base that promotion stands on, and it deliberately carries no owner here.
    """

    # The list its room keeps (``world.room_features.row_lists``, #5557).
    parent_cached_rows: ClassVar[list[tuple[str, str]]] = [("room", "cached_functionaries")]

    role = models.ForeignKey(
        NPCRole,
        on_delete=models.CASCADE,
        related_name="functionaries",
        help_text="The NPC role this placement fronts (its offers, faction, rapport default).",
    )
    room = models.ForeignKey(
        _ROOM_PROFILE_FK,
        on_delete=models.CASCADE,
        related_name="functionaries",
        help_text="The room this Functionary serves — where a player must be to interact.",
    )
    name_override = models.CharField(
        max_length=200,
        blank=True,
        help_text=(
            "Optional placement-specific name shown instead of the role name (e.g. "
            "'Old Marta' for a Barkeep role). Blank → the role's name."
        ),
    )
    description_override = models.TextField(
        blank=True,
        help_text=(
            "Optional placement-specific flavor shown instead of the role's "
            "default_description_template. Blank → the role default."
        ),
    )
    is_active = models.BooleanField(
        default=True,
        help_text="Whether this placement is currently present. False hides it without deleting.",
    )
    persona = models.ForeignKey(
        _PERSONA_FK,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="functionary_placements",
        help_text=(
            "The materialized identity behind this placement (#2827 tier 1). NULL = "
            "still a faceless slot; set when a player engagement (or staff) makes "
            "them real. The persona survives the placement — extraction/standing "
            "promotion clears this link, never the identity."
        ),
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["role", "room"],
                name="unique_functionary_role_room",
            ),
        ]
        verbose_name = "Functionary"
        verbose_name_plural = "Functionaries"

    @property
    def display_name(self) -> str:
        """The name shown to players — the placement override, else the role name."""
        return self.name_override or self.role.name

    def __str__(self) -> str:
        return f"{self.display_name} @ room {self.room_id}"


class PreferenceValence(models.TextChoices):
    """How an NPC feels about a personality trait's subject (#2827 phase 4)."""

    LIKES = "likes", "Likes"
    DISLIKES = "dislikes", "Dislikes"


class PersonalityTrait(NaturalKeyMixin, SharedMemoryModel):
    """An authored like/dislike axis for instantiated NPCs (#2827 phase 4).

    Aligned with ADR-0058's durable tier: preferences hang on personas.
    `eased_check` is the mechanical tooth — approaching an NPC through what
    they love eases that check against them ("loves flattery" eases
    Persuasion); a DISLIKE hardens it by the same magnitude.
    """

    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True, default="")
    eased_check = models.ForeignKey(
        "arxii.CheckType",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        help_text="The check a LIKE of this trait eases (a DISLIKE hardens). NULL = flavor only.",
    )
    ease_magnitude = models.PositiveIntegerField(
        default=5,
        help_text="Points of check modifier a LIKE grants (a DISLIKE costs).",
    )
    is_active = models.BooleanField(default=True)

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["name"]

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class NpcPreference(SharedMemoryModel):
    """One instantiated NPC's stance on one trait — their thin personality."""

    persona = models.ForeignKey(
        _PERSONA_FK,
        on_delete=models.CASCADE,
        related_name="npc_preferences",
    )
    trait = models.ForeignKey(
        PersonalityTrait,
        on_delete=models.CASCADE,
        related_name="holders",
    )
    valence = models.CharField(max_length=10, choices=PreferenceValence.choices)

    class Meta:
        ordering = ["persona", "trait__name"]
        constraints = [
            models.UniqueConstraint(
                fields=["persona", "trait"],
                name="unique_npc_preference_per_trait",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.persona_id} {self.valence} {self.trait.name}"


class NamePart(models.TextChoices):
    """Which slot of a generated name an entry fills (#2827 phase 2)."""

    GIVEN = "given", "Given name"
    SURNAME = "surname", "Surname"
    PLACE = "place", "Place name"


class NameCulture(NaturalKeyMixin, SharedMemoryModel):
    """A pool of names reinforcing a region's (or society's) theme (#2827).

    Resolution walks the room's area ancestor chain (nearest authored
    culture wins), falling back to the global default (area and society
    both NULL). Family surnames come from `roster.Family.name` directly —
    generating one of the faceless nobility of a named house needs no
    culture entry for the surname.
    """

    name = models.CharField(max_length=100, unique=True)
    area = models.ForeignKey(
        "arxii.Area",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="name_cultures",
        help_text="Rooms under this area use this culture (nearest ancestor wins).",
    )
    society = models.ForeignKey(
        "arxii.Society",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="name_cultures",
        help_text="Authoring hint for society-flavored pools. NULL+NULL area = global default.",
    )
    realm = models.ForeignKey(
        "arxii.Realm",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="name_cultures",
        help_text="The realm whose places and people this culture names (#4983).",
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["name"]

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class NameCultureEntry(SharedMemoryModel):
    """One name in a culture's pool, weighted for random draw."""

    culture = models.ForeignKey(
        NameCulture,
        on_delete=models.CASCADE,
        related_name="entries",
    )
    part = models.CharField(max_length=10, choices=NamePart.choices)
    value = models.CharField(max_length=100)
    weight = models.PositiveIntegerField(default=1)

    class Meta:
        ordering = ["culture", "part", "value"]
        constraints = [
            models.UniqueConstraint(
                fields=["culture", "part", "value"],
                name="unique_name_culture_entry",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.culture.name}/{self.part}: {self.value}"


class StaffingProfile(SharedMemoryModel):
    """Default staffing for buildings of a kind (#2827 phase 1).

    "This is an inn, so there are workers here" as data: one profile per
    `BuildingKind`, applied automatically when a building of that kind
    activates (and re-ensured by the weekly refill sweep). Staff never
    hand-place the baseline crew; they curate exceptions.
    """

    building_kind = models.OneToOneField(
        "arxii.BuildingKind",
        on_delete=models.CASCADE,
        related_name="staffing_profile",
        help_text="Buildings of this kind auto-staff from this profile on activation.",
    )

    class Meta:
        verbose_name = "Staffing Profile"
        verbose_name_plural = "Staffing Profiles"

    def __str__(self) -> str:
        return f"Staffing for {self.building_kind.name}"


class StaffingProfileLine(SharedMemoryModel):
    """One role the venue keeps staffed.

    One active placement per (role, room) — the Functionary unique
    constraint — so a line is a *slot*, not a headcount. Want two distinct
    servers in the common room? Author two roles.
    """

    profile = models.ForeignKey(
        StaffingProfile,
        on_delete=models.CASCADE,
        related_name="lines",
    )
    role = models.ForeignKey(
        NPCRole,
        on_delete=models.PROTECT,
        related_name="staffing_lines",
    )

    class Meta:
        ordering = ["profile", "role__name"]
        constraints = [
            models.UniqueConstraint(
                fields=["profile", "role"],
                name="unique_staffing_line_per_role",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.profile.building_kind.name}: {self.role.name}"


class NPCServiceOffer(NaturalKeyMixin, SharedMemoryModel):
    """One offerable thing on an NPC role, of a specific kind.

    The unified offer model. Kind discriminator routes to a per-kind 1:1
    details model (e.g., `PermitOfferDetails`) for kind-specific parameters
    and to a registered effect handler (see `world.npc_services.effects`)
    that produces the downstream object when the offer is granted.

    `eligibility_rule` is THE predicate gate — visibility and selectability
    are the same concept. If the predicate fails, the offer doesn't appear.
    Progressive disclosure happens through how staff author predicates, not
    through a separate visibility layer.

    Carries ``NaturalKeyMixin`` (#3056): ``(role, label)`` mirrors the
    ``unique_offer_role_label`` constraint so MISSION-kind offers can travel
    through the content export/load pipeline (they are referenced by
    ``MissionOptionRouteReward.followon_offer`` and ``MissionOfferDetails``).
    """

    # Reverse-OneToOne safe accessor (#2386): missing row -> None.
    permit_offer_details_or_none = ReverseOneToOneOrNone("permit_offer_details")
    anima_ritual_offer_details_or_none = ReverseOneToOneOrNone("anima_ritual_offer_details")

    role = models.ForeignKey(
        NPCRole,
        on_delete=models.CASCADE,
        related_name="offers",
    )
    kind = models.CharField(
        max_length=32,
        choices=OfferKind.choices,
        help_text=(
            "Discriminator: routes to per-kind details model + effect handler "
            "registered in `world.npc_services.effects.OFFER_EFFECT_HANDLERS`."
        ),
    )
    label = models.CharField(
        max_length=200,
        help_text="UI display text for the menu option.",
    )
    draw_mode = models.CharField(
        max_length=8,
        choices=DrawMode.choices,
        default=DrawMode.MENU,
        help_text=(
            "MENU = deterministic option always shown if eligible. POOL = NPC "
            "draws from a pool per visit (mission-style; #686)."
        ),
    )
    eligibility_rule = models.JSONField(
        default=dict,
        blank=True,
        help_text=(
            "Predicate JSON evaluated via `world.missions.predicates.evaluate`. "
            "Empty dict = no gate. Drives both visibility and selectability — "
            "if it fails, the offer doesn't appear in the menu."
        ),
    )
    rapport_requirement = models.IntegerField(
        default=0,
        help_text=(
            "Minimum in-interaction rapport to see/select this option. Separate "
            "from durable eligibility; 0 = no rapport gate."
        ),
    )
    is_final = models.BooleanField(
        default=True,
        help_text=(
            "Final actions resolve + end the interaction. Non-final actions "
            "adjust rapport and re-render the menu (e.g., flattery/negotiation)."
        ),
    )
    rapport_delta_success = models.IntegerField(
        default=0,
        help_text="Rapport delta on success of a non-final check-based action.",
    )
    rapport_delta_failure = models.IntegerField(
        default=0,
        help_text="Rapport delta on failure of a non-final check-based action.",
    )
    cooldown = models.DurationField(
        null=True,
        blank=True,
        help_text=(
            "Per-(offer, persona) throttle applied after a final-action grant. "
            "When set, `OfferCooldown.available_at = now + cooldown` blocks "
            "re-selection until it elapses. Null = no cooldown."
        ),
    )
    ap_cost = models.PositiveSmallIntegerField(
        default=0,
        help_text=(
            "Action points charged to the resolving character before the effect "
            "dispatches (#930 — collection/improvement dispatches cost AP; the "
            "generic knob is available to every kind). 0 = free. Must stay 0 on "
            "TRAIN and Skill Course offers; they charge their own AP. Must stay 0 on "
            "Anima Ritual offers; the lesson is free."
        ),
    )
    check_type = models.ForeignKey(
        "arxii.CheckType",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        help_text=(
            "Optional: if set, non-final actions roll `perform_check` against "
            "this check type and `check_difficulty_level`. Success → "
            "`rapport_delta_success`; failure → `rapport_delta_failure`. "
            "Final actions ignore this — the effect IS the payoff."
        ),
    )
    check_difficulty_level = models.PositiveSmallIntegerField(
        default=0,
        help_text=(
            "Target difficulty passed to `perform_check` when `check_type` is set. "
            "Meaningless when `check_type` is null, except on an Anima Ritual offer, which "
            "rolls the new ritual's own check at this level. Authored as a level (0 = no "
            "difficulty): the roll meets that level's baseline."
        ),
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["role", "label"]
        dependencies = ["arxii.NPCRole"]

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["role", "label"],
                name="unique_offer_role_label",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.role.name}: {self.label} [{self.kind}]"

    def clean(self) -> None:
        """An Anima Ritual offer is free and open to whoever the sheet sends to it (#5603)."""
        from world.npc_services.anima_ritual_teaching import (  # noqa: PLC0415
            anima_ritual_offer_problems,
        )

        super().clean()
        if self.kind == OfferKind.ANIMA_RITUAL and self.role_id is not None:
            problems = anima_ritual_offer_problems(self)
            if problems:
                raise ValidationError(problems)


class OfferCooldown(SharedMemoryModel):
    """Per-(offer, persona) cooldown row.

    Written by ``services.resolve_offer`` when a final-action grant
    consumes an offer whose ``cooldown`` is set. ``services.available_offers``
    filters offers whose cooldown row has ``available_at > now``.

    Persona-keyed because every PC who can take an offer has a persona;
    cooldown is meaningfully per-PC-per-offer.
    """

    offer = models.ForeignKey(
        NPCServiceOffer,
        on_delete=models.CASCADE,
        related_name="cooldowns",
    )
    persona = models.ForeignKey(
        _PERSONA_FK,
        on_delete=models.PROTECT,
        related_name="offer_cooldowns",
    )
    available_at = models.DateTimeField(
        help_text="Earliest time `persona` can select this offer again.",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["offer", "persona"],
                name="unique_offercooldown_offer_persona",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.offer} cooldown for {self.persona} until {self.available_at:%Y-%m-%d %H:%M}"


class NPCRoleCooldown(SharedMemoryModel):
    """Per-(role, persona) cooldown row (#686).

    Distinct from ``OfferCooldown`` (per-offer): a role-level cooldown blocks
    EVERY offer on the role for the persona until ``available_at``. The MISSION
    effect handler writes both an ``OfferCooldown`` (so the same mission can't
    be immediately re-rolled by the same persona) AND an ``NPCRoleCooldown``
    (so OTHER missions on the role are also gated). Other offer kinds
    (permits, training, favors) typically only write ``OfferCooldown`` — their
    semantics are per-offer, not per-role.

    The duration is sourced per-offer via ``MissionOfferDetails.role_cooldown_duration``
    (defaults to ``MissionTemplate.cooldown``).
    """

    role = models.ForeignKey(
        NPCRole,
        on_delete=models.CASCADE,
        related_name="role_cooldowns",
    )
    persona = models.ForeignKey(
        _PERSONA_FK,
        on_delete=models.PROTECT,
        related_name="role_cooldowns",
    )
    available_at = models.DateTimeField(
        help_text="Earliest time `persona` can take ANY offer on this role again.",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["role", "persona"],
                name="unique_rolecooldown_role_persona",
            ),
        ]

    def __str__(self) -> str:
        return (
            f"{self.role.name} cooldown for {self.persona} until {self.available_at:%Y-%m-%d %H:%M}"
        )


class MissionOfferDetails(NaturalKeyMixin, SharedMemoryModel):
    """Per-kind details for `NPCServiceOffer` rows of kind=MISSION (#686).

    Captures the mission-specific knobs that don't fit on the unified
    ``NPCServiceOffer`` itself: which template this offer wraps, an optional
    per-offer weight override, an additional eligibility predicate
    AND-composed with the offer's own ``eligibility_rule``, and the duration
    written into ``NPCRoleCooldown`` on accept.

    Catalog uniqueness: at most one MissionOfferDetails row per
    ``(NPCServiceOffer.role, mission_template)`` — a role offers any given
    template at most once. **This is a catalog-row constraint, NOT a
    gameplay one-shot.** One template fuels many ``MissionInstance`` rows
    over time; each acceptance spawns a fresh instance with auto-generated
    per-instance details.

    Carries ``NaturalKeyMixin`` (#3056): the O2O ``offer`` is the identity, so
    the row exports/loads alongside its offer; ``save()`` re-derives the
    denormalized ``role`` mirror on load.
    """

    offer = models.OneToOneField(
        NPCServiceOffer,
        on_delete=models.CASCADE,
        related_name="mission_offer_details",
    )
    # Denormalized mirror of ``offer.role`` so the catalog uniqueness can be
    # enforced as a native DB constraint on ``(role, mission_template)``. The
    # save() override below keeps this in sync from ``offer.role`` on every
    # write; clean() validates it for direct ORM/admin edits.
    role = models.ForeignKey(
        NPCRole,
        on_delete=models.CASCADE,
        related_name="+",
        help_text=(
            "Denormalized from offer.role to enforce (role, mission_template) "
            "catalog uniqueness. Kept in sync via save()."
        ),
    )
    mission_template = models.ForeignKey(
        "arxii.MissionTemplate",
        on_delete=models.CASCADE,
        related_name="offer_details",
    )
    source_beat = models.ForeignKey(
        "arxii.Beat",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        help_text=(
            "Optional: the staked Beat this offer resolves. When set, accepting "
            "the offer copies it onto MissionInstance.source_beat, arming the "
            "#1770-PR4 stakes gate + contract activation. Independent of "
            "Beat.required_mission (ADR-0010). SET_NULL on Beat delete."
        ),
    )
    target_project = models.ForeignKey(
        "arxii.Project",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        help_text=(
            "Optional: the live Project this offer's missions advance (#2045). "
            "When set, accepting the offer copies it onto MissionInstance."
            "target_project at issuance — exactly how source_beat works. "
            "SET_NULL on Project delete (a cancelled project unbinds the offer; "
            "issuing then refuses)."
        ),
    )
    weight = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text=(
            "Per-offer weight override for POOL draw. Null falls back to "
            "MissionTemplate.base_weight."
        ),
    )
    requirements_override = models.JSONField(
        default=dict,
        blank=True,
        help_text=(
            "Predicate JSON AND-composed with MissionTemplate.availability_rule "
            "and NPCServiceOffer.eligibility_rule at evaluation time. Empty "
            "dict = no additional gate."
        ),
    )
    role_cooldown_duration = models.DurationField(
        null=True,
        blank=True,
        help_text=(
            "Duration written into NPCRoleCooldown on accept (blocks OTHER "
            "missions on the role for this persona). Null falls back to "
            "MissionTemplate.cooldown."
        ),
    )
    draw_priority = models.PositiveSmallIntegerField(
        default=0,
        help_text=(
            "POOL-draw priority tier (#726). The highest tier present is drawn "
            "first with guaranteed inclusion (up to the pool count); lower tiers "
            "fill any remaining slots via the weighted draw. Give chain-unlock / "
            "high-stakes follow-up missions a positive value so they surface "
            "ahead of the general pool. 0 = general pool."
        ),
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["offer"]
        dependencies = ["arxii.NPCServiceOffer"]

    class Meta:
        verbose_name_plural = "Mission offer details"
        constraints = [
            # Catalog uniqueness per spec AD#6: a role offers any given
            # template at most once. Enforced via the denormalized ``role``
            # FK above; ``save()``/``clean()`` keep that mirror tight.
            models.UniqueConstraint(
                fields=["role", "mission_template"],
                name="unique_mod_role_template",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        if self.offer_id is not None and self.role_id != self.offer.role_id:
            raise ValidationError(
                {"role": "MissionOfferDetails.role must equal offer.role."},
            )

    def save(self, *args: object, **kwargs: object) -> None:
        if self.offer_id is not None:
            # Mirror offer.role onto the denormalized field on every write so
            # the unique-constraint promise holds even when callers forget to
            # set it explicitly.
            self.role_id = self.offer.role_id
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"MissionOffer: {self.offer.label} → {self.mission_template_id}"


class PermitOfferDetails(SharedMemoryModel):
    """Per-kind details for `NPCServiceOffer` rows of kind=PERMIT.

    Filled in Plan 3 (#668). Defines which BuildingKind this offer
    authorizes, which wards the issued permit defaults to, and the size
    cap. The PERMIT effect handler in ``effects.py`` reads these fields
    to construct the BuildingPermit ItemInstance + BuildingPermitDetails
    row at grant time.
    """

    offer = models.OneToOneField(
        NPCServiceOffer,
        on_delete=models.CASCADE,
        related_name="permit_offer_details",
        help_text=_NPC_OFFER_DETAILS_HELP_TEXT,
    )
    building_kind = models.ForeignKey(
        "arxii.BuildingKind",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="offered_by",
        help_text=(
            "Which BuildingKind this offer issues permits for. Required "
            "for kind=PERMIT offers in Plan 3 (nullable in the schema so "
            "existing rows can migrate; runtime issuance asserts non-null)."
        ),
    )
    default_approved_wards = models.ManyToManyField(
        "arxii.Area",
        related_name="default_permits_offered",
        blank=True,
        help_text=(
            "Default set of wards the issued permit is valid in. Snapshotted "
            "onto BuildingPermitDetails.approved_wards at issuance time."
        ),
    )
    cached_default_approved_wards = SharedRows("default_approved_wards")
    default_max_target_size = models.PositiveSmallIntegerField(
        default=10,
        help_text=(
            "Default cap on ``target_size`` for buildings constructed under "
            "permits from this offer."
        ),
    )
    permit_cost_currency = models.PositiveIntegerField(
        default=0,
        help_text=(
            "Currency cost of the permit (approval fee — distinct from "
            "construction cost). Charged to the PC's account at grant time."
        ),
    )

    def __str__(self) -> str:
        return f"PermitOfferDetails for {self.offer}"


class LoanOfferDetails(SharedMemoryModel):
    """Per-kind details for ``NPCServiceOffer`` rows of kind=LOAN (#930).

    The Blighton-representative loop: a summoned creditor rep offers fixed
    terms; accepting extends a fiat loan (``currency.extend_loan``) to the
    organization whose books the PC keeps. Negotiated terms (charm with
    backfire chances) await the specialized-check foundation — these rows
    are the menu of fixed offers until then.
    """

    offer = models.OneToOneField(
        NPCServiceOffer,
        on_delete=models.CASCADE,
        related_name="loan_offer_details",
        help_text=_NPC_OFFER_DETAILS_HELP_TEXT,
    )
    principal = models.PositiveBigIntegerField(
        help_text="Coppers lent on acceptance. PLACEHOLDER magnitudes."
    )
    interest_bps_monthly = models.PositiveSmallIntegerField(
        default=50,
        help_text="Monthly interest in basis points. PLACEHOLDER magnitudes.",
    )
    creditor_organization = models.ForeignKey(
        _ORG_MODEL_PATH,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="loan_offers",
        help_text=(
            "The lender. Blank falls back to the role's faction_affiliation "
            "(the org the representative works for)."
        ),
    )

    def __str__(self) -> str:
        return f"LoanOffer: {self.offer.label} ({self.principal} @ {self.interest_bps_monthly}bps)"


class TrainOfferDetails(SharedMemoryModel):
    """Per-kind details for ``NPCServiceOffer`` rows of kind=TRAIN (#2440).

    One offer row per teachable technique — the smallest shape consistent
    with the existing MENU/POOL selection modes: a role's Academy trainer
    authors one TRAIN offer (mirroring how MISSION/PERMIT rows enumerate one
    row per template/kind) for each technique they can teach, and
    ``available_offers``' normal eligibility-rule filtering already handles
    per-learner availability (whether the technique is in that character's
    (Path × Gift) pool or their Tradition's signature list — see
    ``world.npc_services.effects.run_train_offer``). No richer per-offer
    parameterization (a picker of several techniques on one offer) is
    needed: MENU-mode already surfaces every eligible offer as its own menu
    line, one per technique, which reads naturally as "the trainer's
    curriculum."

    ``learn_ap_cost``/``gold_cost`` mirror ``TechniqueTeachingOffer``'s
    fields — the same shared ``charge_and_learn`` seam
    (``world.magic.services.gift_acquisition``) consumes both.
    ``learn_ap_cost`` is the base of the ``TechniqueProgress`` meter that seam
    opens, multiplied by the first-technique, major-gift and cross-path
    multipliers: no AP is charged at acceptance, and the learner pays it per
    session afterwards (``contribute_to_technique_progress``). Unlike the
    teaching-offer path, TRAIN also always charges exactly one unredeemed
    Golden Hare (``currency.FavorTokenDetails``) issued by the Academy —
    the venue, per the #2428 ruling that Hares are Academy-specific
    regardless of the trainer's own taught Tradition. Deliberately does
    NOT use ``NPCServiceOffer.ap_cost`` (the generic pre-dispatch AP charge
    used by COLLECTION/IMPROVEMENT, applied unconditionally by
    ``services._charge_offer_ap`` before the handler runs) — the
    has-gift/major-gift AP multiplier logic in ``charge_and_learn`` would
    double-charge against that flat knob, so TRAIN offers are authored with
    ``NPCServiceOffer.ap_cost=0`` (``clean()`` below enforces it; see also
    ``world.npc_services.effects.AcademyOfferApCostError``, the
    runtime backstop for authoring paths that skip ``full_clean()``).
    """

    offer = models.OneToOneField(
        NPCServiceOffer,
        on_delete=models.CASCADE,
        related_name="train_offer_details",
        help_text=_NPC_OFFER_DETAILS_HELP_TEXT,
    )
    technique = models.ForeignKey(
        "arxii.Technique",
        on_delete=models.PROTECT,
        related_name="train_offers",
        help_text="The technique this trainer teaches on this offer.",
    )
    learn_ap_cost = models.PositiveIntegerField(
        default=5,
        help_text=(
            "Base of the training meter's AP total, multiplied by the first-technique, "
            "major-gift and cross-path multipliers. No AP is charged when the offer is "
            "accepted; the learner pays it session by session afterwards (mirrors "
            "TechniqueTeachingOffer.learn_ap_cost)."
        ),
    )
    gold_cost = models.PositiveIntegerField(
        default=0,
        help_text="Coin charged to the learner's purse, credited to the Academy's treasury.",
    )
    instruction_bonus = models.PositiveSmallIntegerField(
        default=0,
        help_text=(
            "Check points the trainer's instruction adds to every training session on the "
            "meter this offer opens (#2741). The trainer is never present at a session, so "
            "the bonus is copied onto the meter when the offer is accepted and later edits "
            "here do not change meters already open. Paying for instruction also lifts the "
            "self-study penalty, whatever this is set to. 0 adds nothing."
        ),
    )

    def clean(self) -> None:
        """Reject a nonzero ``offer.ap_cost`` — see the class docstring."""
        if self.offer_id is not None and self.offer.ap_cost != 0:
            msg = (
                "TRAIN offers must author NPCServiceOffer.ap_cost=0 — the AP charge "
                "flows entirely through learn_ap_cost via charge_and_learn; a nonzero "
                "ap_cost would double-charge the learner."
            )
            raise ValidationError({"offer": msg})

    def __str__(self) -> str:
        return f"TrainOffer: {self.offer.label} teaches {self.technique.name}"


class SkillCourseOfferDetails(SharedMemoryModel):
    """Per-kind details for ``NPCServiceOffer`` rows of kind=SKILL_COURSE (#4457).

    One offer row per teachable skill course at an Academy teacher. Taking the
    course enrolls the learner (:class:`SkillCourseEnrollment`) for
    ``total_development`` points of development in ``skill``, and the coin
    (``coin_cost`` coppers) and one Golden Hare are paid once, when enrolling.
    Each session (the ``run_skill_course_offer`` handler in ``effects.py``)
    costs ``session_ap_cost`` AP and rolls ``check_type`` at
    ``check_difficulty_level``; the training roll's outcome scales
    ``session_development`` (through ``TrainingOutcomeAward``) to the points the
    session adds. The session AP is charged by the handler, not by
    ``NPCServiceOffer.ap_cost`` (the generic pre-dispatch charge), so
    ``clean()`` requires that field to be 0, as ``TrainOfferDetails`` does.
    No field has a default: every course is authored deliberately.
    """

    offer = models.OneToOneField(
        NPCServiceOffer,
        on_delete=models.CASCADE,
        related_name="skill_course_offer_details",
        help_text=_NPC_OFFER_DETAILS_HELP_TEXT,
    )
    skill = models.ForeignKey(
        "arxii.Skill",
        on_delete=models.PROTECT,
        related_name="course_offers",
        help_text="The skill this course develops.",
    )
    total_development = models.PositiveIntegerField(
        help_text="Development points the whole course grants when finished.",
    )
    session_development = models.PositiveIntegerField(
        help_text="Development points a session adds, scaled by the training roll's outcome.",
    )
    session_ap_cost = models.PositiveSmallIntegerField(
        verbose_name="Session AP cost",
        help_text="Action points the learner pays for each session.",
    )
    coin_cost = models.PositiveIntegerField(
        verbose_name="Coin cost (coppers)",
        help_text="Coppers the learner pays once, when enrolling, credited to the teacher's house.",
    )
    check_type = models.ForeignKey(
        "arxii.CheckType",
        on_delete=models.PROTECT,
        related_name="+",
        help_text="The check rolled each session.",
    )
    check_difficulty_level = models.PositiveSmallIntegerField(
        help_text=(
            "Target difficulty of the session check. Authored as a level (0 = no "
            "difficulty): the roll meets that level's baseline."
        ),
    )

    class Meta:
        verbose_name = "Skill Course Offer Details"
        verbose_name_plural = "Skill Course Offer Details"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(session_development__lte=models.F("total_development")),
                name="course_session_within_total",
            ),
            models.CheckConstraint(
                condition=models.Q(total_development__gt=0),
                name="course_total_development_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(session_development__gt=0),
                name="course_session_development_positive",
            ),
        ]

    def clean(self) -> None:
        """Reject a nonzero ``offer.ap_cost`` (see the class docstring), and a course in a
        skill a Tradition governs on a trainer role whose Tradition does not teach it (#5326).
        """
        if self.offer_id is None:
            return
        if self.offer.ap_cost != 0:
            msg = (
                "SKILL_COURSE offers must author NPCServiceOffer.ap_cost=0 - the AP "
                "charge flows entirely through session_ap_cost in the session handler; "
                "a nonzero ap_cost would double-charge the learner."
            )
            raise ValidationError({"offer": msg})
        if self.skill_id is not None:
            self._clean_skill_is_taught()

    def _clean_skill_is_taught(self) -> None:
        """Refuse a governed skill the offer's role cannot teach, on the Skill field."""
        from world.magic.services.tradition_teaching import (  # noqa: PLC0415
            is_tradition_governed,
            tradition_teaches,
        )

        if not is_tradition_governed(self.skill):
            return
        tradition = self.offer.role.teaches_tradition
        if tradition is None:
            msg = (
                f"This role names no Tradition, so it cannot offer a course in "
                f"{self.skill.name}. Set Teaches tradition on the role first."
            )
            raise ValidationError({"skill": msg})
        if not tradition_teaches(tradition, self.skill):
            msg = (
                f"{tradition.name} does not teach {self.skill.name}. Choose a skill it "
                "teaches, or give this role a Tradition that teaches it."
            )
            raise ValidationError({"skill": msg})

    def __str__(self) -> str:
        return f"SkillCourse: {self.offer.label} develops {self.skill}"


class SkillCourseEnrollment(SharedMemoryModel):
    """A character's place in one skill course (#4457).

    Opened when she takes the course and carried across sessions:
    ``development_remaining`` counts down as sessions succeed, and
    ``last_session_week`` records the game week of the latest session so the
    handler can hold the course to one session a week. ``completed_at`` is
    stamped when the course finishes; the history row stays, and she may
    enroll again afterwards (only one *open* enrollment per course).
    """

    character_sheet = models.ForeignKey(
        "arxii.CharacterSheet",
        on_delete=models.CASCADE,
        related_name="skill_course_enrollments",
        help_text="The character taking the course.",
    )
    course = models.ForeignKey(
        SkillCourseOfferDetails,
        on_delete=models.PROTECT,
        related_name="enrollments",
        help_text="The course she is taking.",
    )
    development_remaining = models.PositiveIntegerField(
        help_text="Development points the course still has to grant her.",
    )
    last_session_week = models.ForeignKey(
        "arxii.GameWeek",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="The game week of her latest session; null before the first.",
    )
    enrolled_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="When the course finished; null while it is still open.",
    )

    class Meta:
        ordering = ["-enrolled_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["character_sheet", "course"],
                condition=models.Q(completed_at__isnull=True),
                name="one_open_enrollment_per_course",
            ),
        ]

    def __str__(self) -> str:
        return f"SkillCourseEnrollment({self.character_sheet_id} in course {self.course_id})"


REGARD_MIN = -1000
REGARD_MAX = 1000
regard_validators = [MinValueValidator(REGARD_MIN), MaxValueValidator(REGARD_MAX)]


class NpcRegard(PopsParentRowsMixin, DiscriminatorMixin, SharedMemoryModel):
    """A notable NPC's signed opinion of a persona, an Organization, or a Society.

    General opinion axis — positive is favor, negative is hostility. There is
    no separate "enemy" flag; a strongly negative row IS the enemy declaration.
    Deliberately kept separate from NPCStanding (PC-target-only, offer-eligibility
    gating value with different callers) — see ADR-0085.

    Historical rows (``ended_at IS NOT NULL``) are kept as audit trail, mirroring
    ``LocationOwnership``/``CourtPact``. Uses three separate partial-unique
    constraints (one per target column) rather than one compound constraint,
    because Postgres never treats ``NULL = NULL`` as a match — a single
    constraint across all three nullable columns would let duplicates through.
    """

    # The holder's ``cached_active_regards_held`` list (#2731).
    parent_cached_rows: ClassVar[list[tuple[str, str]]] = [
        ("holder_persona", "cached_active_regards_held")
    ]

    DISCRIMINATOR_FIELD = "target_type"
    DISCRIMINATOR_MAP = {
        RegardTargetType.PERSONA: "target_persona",
        RegardTargetType.ORGANIZATION: "target_organization",
        RegardTargetType.SOCIETY: "target_society",
    }

    holder_persona = models.ForeignKey(
        _PERSONA_FK,
        on_delete=models.PROTECT,
        related_name="regards_held",
        help_text="The notable NPC's persona whose opinion this is.",
    )
    target_type = models.CharField(
        max_length=12,
        choices=RegardTargetType.choices,
        help_text="Selects which target FK (persona, organization, society) is active.",
    )
    target_persona = models.ForeignKey(
        _PERSONA_FK,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="regards_as_target",
        help_text="Any persona (PC or NPC) this opinion is about. Set iff target_type=PERSONA.",
    )
    target_organization = models.ForeignKey(
        _ORG_MODEL_PATH,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="regards_as_target",
        help_text="Set iff target_type=ORGANIZATION.",
    )
    target_society = models.ForeignKey(
        "arxii.Society",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="regards_as_target",
        help_text="Set iff target_type=SOCIETY.",
    )
    value = models.IntegerField(
        default=0,
        validators=regard_validators,
        help_text=f"Signed opinion ({REGARD_MIN} to {REGARD_MAX}). Negative = hostile.",
    )
    reason = models.TextField(
        blank=True,
        help_text="Narrative/GM-facing flavor for why this opinion exists.",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    ended_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="When this opinion was resolved/retracted. NULL = currently active.",
    )

    class Meta:
        verbose_name = "NPC Regard"
        verbose_name_plural = "NPC Regards"
        constraints = [
            models.UniqueConstraint(
                fields=["holder_persona", "target_persona"],
                condition=models.Q(target_persona__isnull=False) & models.Q(ended_at__isnull=True),
                name="unique_active_regard_target_persona",
            ),
            models.UniqueConstraint(
                fields=["holder_persona", "target_organization"],
                condition=(
                    models.Q(target_organization__isnull=False) & models.Q(ended_at__isnull=True)
                ),
                name="unique_active_regard_target_organization",
            ),
            models.UniqueConstraint(
                fields=["holder_persona", "target_society"],
                condition=models.Q(target_society__isnull=False) & models.Q(ended_at__isnull=True),
                name="unique_active_regard_target_society",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.holder_persona} -> {self.get_active_target_name()} ({self.value:+d})"


class CourtGrantOfferDetails(SharedMemoryModel):
    """Per-kind details for ``NPCServiceOffer`` rows of kind=COURT_GRANT (#1718).

    Names which Court covenant this petition offer belongs to — the effect
    handler (``world.npc_services.effects.raise_court_grant``) only receives
    ``(offer, persona)``, so the covenant can't be derived from the session's
    ``npc_persona``; it must be explicit here, same shape as
    ``LoanOfferDetails.creditor_organization``.
    """

    offer = models.OneToOneField(
        NPCServiceOffer,
        on_delete=models.CASCADE,
        related_name="court_grant_offer_details",
        help_text=_NPC_OFFER_DETAILS_HELP_TEXT,
    )
    covenant = models.ForeignKey(
        "arxii.Covenant",
        on_delete=models.CASCADE,
        related_name="court_grant_offer_details",
        help_text="The Court covenant this petition raises the servant's grant in.",
    )

    def __str__(self) -> str:
        return f"CourtGrantOfferDetails for {self.offer} ({self.covenant})"


class OfferSummons(SharedMemoryModel):
    """A directed offer — a master's wish aimed at a specific servant (#2050).

    Rides the existing offer rails: accepting delegates to ``resolve_offer``
    → ``issue_mission`` (eligibility + risk-ack intact). Declining or letting
    it lapse is an explicit, recorded act the master remembers: affection
    drops, a refusal streak climbs, and past the threshold the master's
    escalation pool fires.

    Generic per ADR-0010/ADR-0085 — any ``NPCRole`` can direct an offer at a
    persona. The Court layer contributes its escalation config on top.
    """

    offer = models.ForeignKey(
        NPCServiceOffer,
        on_delete=models.CASCADE,
        related_name="summonses",
        help_text="The offer this summons directs at a target.",
    )
    target_persona = models.ForeignKey(
        _PERSONA_FK,
        on_delete=models.CASCADE,
        related_name="summonses_received",
        help_text="The persona this summons is directed at.",
    )
    message = models.TextField(
        blank=True,
        help_text="IC text — what the servant learns of the master's wish.",
    )
    status = models.CharField(
        max_length=10,
        choices=SummonsStatus.choices,
        default=SummonsStatus.PENDING,
        db_index=True,
        help_text="Lifecycle state of this summons.",
    )
    expires_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="When this summons lapses if unanswered. Null = no expiry.",
    )
    created_by = models.ForeignKey(
        "arxii.GMProfile",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="summonses_created",
        help_text="The GM who created this summons. Null for staff-created.",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    resolved_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="When the summons was accepted, declined, or expired.",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["offer", "target_persona"],
                condition=models.Q(status="pending"),
                name="unique_pending_summons_per_offer_persona",
            ),
        ]
        ordering = ["-created_at"]

    def clean(self) -> None:
        """Validate that the offer is MISSION-kind (v1 scope)."""
        if self.offer_id is not None and self.offer.kind != OfferKind.MISSION:
            msg = "Summonses are limited to MISSION-kind offers in v1 (#2050)."
            raise ValidationError({"offer": msg})

    def __str__(self) -> str:
        return f"Summons: {self.target_persona} ← {self.offer} ({self.status})"


class RegardEventConfig(SharedMemoryModel):
    """Singleton tuning surface (pk=1) for NpcRegardEvent buildup (#2039).

    Access via ``get_regard_event_config()`` — singleton-by-convention, no DB-level
    uniqueness constraint (mirrors ``BondCombatConfig``, ``SoulTetherConfig``).
    """

    objects = ArxSharedMemoryManager()

    max_event_delta = models.PositiveSmallIntegerField(
        default=100,
        help_text="Cap on |amount| for a single NpcRegardEvent — buildup is gradual.",
    )
    combat_defeat_amount = models.SmallIntegerField(
        default=-15,
        help_text="Regard delta when a PC defeats a notable NPC opponent in combat.",
    )
    combat_harm_amount = models.SmallIntegerField(
        default=-15,
        help_text="Regard delta when a notable NPC critically harms a PC in combat.",
    )
    story_vital_threshold = models.PositiveSmallIntegerField(
        default=200,
        help_text="|NpcRegard.value| at or above this marks the bond as story-vital.",
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _REGARD_EVENT_CONFIG_LABEL
        verbose_name_plural = _REGARD_EVENT_CONFIG_LABEL

    def __str__(self) -> str:
        return _REGARD_EVENT_CONFIG_LABEL


class NpcRegardEvent(SharedMemoryModel):
    """One typed, evidence-backed cause event feeding an NpcRegard's buildup (#2039).

    Mirrors justice's HeatSource/PersonaHeat ledger shape. Unlike HeatSource's
    optional LegendEntry citation, a PC-attributed reason here MUST cite a real,
    structured, resolved record — never a freetext claim. clean() enforces the
    citation matrix documented on NpcRegardEventReason.
    """

    regard = models.ForeignKey(
        NpcRegard,
        on_delete=models.CASCADE,
        related_name="events",
        help_text="The NpcRegard row this event moved.",
    )
    reason = models.CharField(
        max_length=20,
        choices=NpcRegardEventReason.choices,
        help_text="Typed cause category — determines which citation field(s) are valid.",
    )
    amount = models.SmallIntegerField(
        help_text=(
            "Signed delta applied to NpcRegard.value. Clamped to "
            "RegardEventConfig.max_event_delta for an event a PC lived through; a "
            "GM-authored event records the net change, uncapped."
        ),
    )
    source_pc_combat_action = models.ForeignKey(
        "arxii.CombatRoundAction",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="npc_regard_events",
        help_text="Set for PC_FOILED_NPC_PLAN: the PC's resolved combat action that caused this.",
    )
    source_npc_combat_action = models.ForeignKey(
        "arxii.CombatOpponentAction",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="npc_regard_events",
        help_text=(
            "Set for NPC_HARMED_PC_INTEREST: the NPC's resolved combat action that caused this."
        ),
    )
    source_scene = models.ForeignKey(
        "arxii.Scene",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="npc_regard_events",
        help_text="Set for SOCIAL_ACTION_RESOLVED: the scene the structured effect resolved in.",
    )
    source_stake_resolution = models.ForeignKey(
        "arxii.StakeResolution",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="npc_regard_events",
        help_text="Set for STAKE_RESOLUTION: the pre-authored branch that fired this.",
    )
    created_date = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "NPC Regard Event"
        verbose_name_plural = "NPC Regard Events"
        ordering = ["-created_date"]
        indexes = [
            models.Index(fields=["regard", "-created_date"]),
        ]

    _CITED_REASONS = {
        NpcRegardEventReason.NPC_HARMED_PC_INTEREST: ("source_npc_combat_action", "source_scene"),
        NpcRegardEventReason.PC_FOILED_NPC_PLAN: ("source_pc_combat_action", "source_scene"),
        NpcRegardEventReason.SOCIAL_ACTION_RESOLVED: ("source_scene",),
        NpcRegardEventReason.STAKE_RESOLUTION: ("source_stake_resolution",),
    }
    _ALL_CITATION_FIELDS = (
        "source_pc_combat_action",
        "source_npc_combat_action",
        "source_scene",
        "source_stake_resolution",
    )

    def clean(self) -> None:
        super().clean()
        set_fields = [f for f in self._ALL_CITATION_FIELDS if getattr(self, f"{f}_id")]
        if self.reason == NpcRegardEventReason.DISTINCTION_SEED:
            if set_fields:
                raise ValidationError(
                    {"reason": "DISTINCTION_SEED events must not cite any source."}
                )
            return
        if self.reason == NpcRegardEventReason.GM_MANUAL_ADJUSTMENT:
            if len(set_fields) > 1:
                raise ValidationError(
                    {"reason": "GM_MANUAL_ADJUSTMENT may cite at most one source."}
                )
            return
        allowed = self._CITED_REASONS[self.reason]
        cited_allowed = [f for f in set_fields if f in allowed]
        cited_disallowed = [f for f in set_fields if f not in allowed]
        if cited_disallowed:
            raise ValidationError(
                {
                    "reason": (
                        f"{self.get_reason_display()} cannot cite {cited_disallowed} — "
                        f"only {list(allowed)} are valid for this reason."
                    )
                }
            )
        if len(cited_allowed) != 1:
            raise ValidationError(
                {"reason": f"{self.get_reason_display()} must cite exactly one of {list(allowed)}."}
            )

    def __str__(self) -> str:
        return (
            f"NpcRegardEvent({self.get_reason_display()}, {self.amount:+d}) "
            f"on regard {self.regard_id}"
        )


class DistinctionRegardSeed(SharedMemoryModel):
    """Lookup sidecar: a Distinction pre-attaches a bond to a specific notable NPC (#2039).

    Mirrors DistinctionResonanceGrant's shape (magic/models/grants.py) and
    placement rationale (ADR-0010): lives in the dependent app npc_services, not
    in distinctions — the general Distinction primitive must not import every
    consumer that references it. Materialized onto a real NpcRegard/NpcRegardEvent
    pair at chargen by reconcile_distinction_regard_seeds().
    """

    distinction = models.ForeignKey(
        "arxii.Distinction",
        on_delete=models.CASCADE,
        related_name="npc_regard_seeds",
    )
    npc_persona = models.ForeignKey(
        _PERSONA_FK,
        on_delete=models.CASCADE,
        related_name="regard_seeds_from_distinctions",
        help_text="The specific notable NPC this distinction pre-attaches a bond to.",
    )
    starting_value = models.SmallIntegerField(
        validators=regard_validators,
        help_text="Initial NpcRegard.value applied at chargen.",
    )
    reason = models.CharField(
        max_length=200,
        blank=True,
        help_text="GM-facing flavor for the seed, e.g. 'Marked by the Choir'.",
    )

    class Meta:
        verbose_name = "Distinction Regard Seed"
        verbose_name_plural = "Distinction Regard Seeds"
        constraints = [
            models.UniqueConstraint(
                fields=["distinction", "npc_persona"], name="unique_distinction_regard_seed"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.distinction} seeds regard with {self.npc_persona}"


class AssignmentRole(models.TextChoices):
    """The role an NPC serves when assigned to a room.

    GUARD is the first implemented behavior (post-arrival detection).
    DOORMAN announces every arrival to the room's owner/occupants (#2989,
    ``doorman_services.announce_arrival``) — deterministic, no check; "turning
    away the unwanted" stays deferred pending a real invitation/guest-list
    primitive (see ``ExpulsionBar`` for the separate, unresistable OOC
    disruption valve that ships instead).
    SERVANT covers both fetch (#2276, ``servant_fetch.py``) and the #2989
    pampering ambience (``servant_ambience.py`` — meal/bath prep).
    LISTENER (#2820 phase 3) is a standing informant post — the buzz/harvest
    loop lives in ``world.tasking`` (ListenerPost sidecar); this app only
    knows the role. One active assignment per (room, role) means prime
    listening posts are contested — rival networks flip the sitting
    listener rather than stacking their own beside it.
    """

    GUARD = "guard", "Guard"
    DOORMAN = "doorman", "Doorman"
    SERVANT = "servant", "Servant"
    LISTENER = "listener", "Listener"


class NPCSourceType(models.TextChoices):
    """Discriminator: which kind of NPC is assigned."""

    FUNCTIONARY = "functionary", "Functionary"
    NPC_ASSET = "npc_asset", "NPC Asset"


class NPCAssignment(PopsParentRowsMixin, SharedMemoryModel, DiscriminatorMixin):
    """An NPC posted to a room in a specific role by an owner persona (#2178).

    A join model with a discriminator FK to either a Functionary (class-1
    placement) or an NPCAsset (promoted/owned NPC). One active GUARD per room
    (partial unique constraint); retired assignments stay as audit history.

    Guard and doorman checks read the room's ``cached_npc_assignments`` list
    (``world.room_features.row_lists``) — no query once read, regardless of NPC
    class.
    """

    # The list its room keeps (``world.room_features.row_lists``, #5557).
    parent_cached_rows: ClassVar[list[tuple[str, str]]] = [("room", "cached_npc_assignments")]

    source_type = models.CharField(
        max_length=20,
        choices=NPCSourceType.choices,
        help_text="Discriminator: which kind of NPC is assigned.",
    )
    functionary = models.ForeignKey(
        Functionary,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="assignments",
        help_text="The class-1 Functionary placement (set when source_type=FUNCTIONARY).",
    )
    npc_asset = models.ForeignKey(
        "arxii.NPCAsset",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="assignments",
        help_text="The promoted NPCAsset (set when source_type=NPC_ASSET).",
    )
    room = models.ForeignKey(
        _ROOM_PROFILE_FK,
        on_delete=models.CASCADE,
        related_name="npc_assignments",
        help_text="The room this NPC is posted to.",
    )
    assignment_role = models.CharField(
        max_length=20,
        choices=AssignmentRole.choices,
        help_text="What role the NPC serves: GUARD, DOORMAN, SERVANT.",
    )
    assigned_by = models.ForeignKey(
        _PERSONA_FK,
        on_delete=models.PROTECT,
        related_name="npc_assignments_made",
        help_text="The persona who made the assignment (audit trail, not a permission gate).",
    )
    is_active = models.BooleanField(
        default=True,
        help_text="Whether this assignment is currently active. False = retired.",
    )
    assigned_at = models.DateTimeField(auto_now_add=True)
    ended_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="When this assignment was retired. Null while active.",
    )

    DISCRIMINATOR_FIELD = "source_type"
    DISCRIMINATOR_MAP = {
        NPCSourceType.FUNCTIONARY: "functionary",
        NPCSourceType.NPC_ASSET: "npc_asset",
    }

    def clean(self) -> None:
        """Validate the source_type discriminator (exactly one FK set)."""
        super().clean()
        errors = self._validate_discriminator(self.DISCRIMINATOR_FIELD, self.DISCRIMINATOR_MAP)
        if errors:
            raise ValidationError(errors)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["room", "assignment_role"],
                condition=models.Q(is_active=True),
                name="unique_active_npc_assignment_per_room_role",
            ),
        ]
        ordering = ["-assigned_at"]

    def __str__(self) -> str:
        target = self.get_active_target_name()
        return f"{target} as {self.assignment_role} @ room {self.room_id}"


class ExpulsionBar(PopsParentRowsMixin, SharedMemoryModel):
    """A re-entry bar on a barred character's sheet for one room (#2989).

    Written by ``expulsion_services.expel_character`` when a room owner shows
    a disruptive character out — the ratified #2989 amendment's OOC soft
    gate: unresistable, no check, no prerequisite bypass, regardless of the
    barred character's power. This is a consent/disruption valve, not a
    combat surface. Authorization is owner-only (``IsRoomOwnerPrerequisite``
    on ``ExpelCharacterAction``) — a posted SERVANT/DOORMAN NPC is narration
    only: when one is on duty, the room echo names them as the one doing the
    physical escorting, but they never independently trigger or authorize an
    expulsion.

    The bar holds the sheet out of the room, whatever face it wears. Showing someone out
    acts against a face (#5403), so ``barred_persona`` keeps the face seen: the owner lifts
    the bar by that face's name and the reply names it. A row with none (older rows, or the
    face since deleted) is matched by the face worn now.

    ``lifted_at`` is null while the bar is active (partial-unique per
    (room, barred_sheet), mirroring ``NPCAssignment``'s active-row pattern).
    Entry enforcement covers every route in: ``flows.service_functions.movement
    .check_exit_traversal`` (walking), ``world.magic.services.portal_travel
    .perform_portal_travel`` (portal fast-path, pre-anima-debit), and
    ``HomeAction`` (direct home recall) — all pre-move, mirroring the
    ward/alarm ``react_to_unauthorized_entry`` precedent but pre- rather
    than post-arrival, since re-entry must never even land the barred
    character in the room.
    """

    # The list its room keeps (``world.room_features.row_lists``, #5557).
    parent_cached_rows: ClassVar[list[tuple[str, str]]] = [("room", "cached_expulsion_bars")]

    room = models.ForeignKey(
        _ROOM_PROFILE_FK,
        on_delete=models.CASCADE,
        related_name="expulsion_bars",
        help_text="The room the barred character may not re-enter.",
    )
    barred_sheet = models.ForeignKey(
        "arxii.CharacterSheet",
        on_delete=models.CASCADE,
        related_name="expulsion_bars",
        help_text="The character sheet barred from re-entry.",
    )
    barred_persona = models.ForeignKey(
        _PERSONA_FK,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="expulsion_bars_against",
        help_text="The face the character wore when shown out; the bar is lifted by its name.",
    )
    imposed_by = models.ForeignKey(
        _PERSONA_FK,
        on_delete=models.PROTECT,
        related_name="expulsion_bars_imposed",
        help_text="The persona who imposed the bar (audit trail, not a permission gate).",
    )
    imposed_at = models.DateTimeField(auto_now_add=True)
    lifted_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="When the bar was lifted. Null while active.",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["room", "barred_sheet"],
                condition=models.Q(lifted_at__isnull=True),
                name="unique_active_expulsion_bar_per_room_sheet",
            ),
        ]
        ordering = ["-imposed_at"]

    def __str__(self) -> str:
        status = "active" if self.lifted_at is None else "lifted"
        return f"ExpulsionBar(sheet {self.barred_sheet_id} @ room {self.room_id}, {status})"


class StylingOfferDetails(SharedMemoryModel):
    """Per-kind details for ``NPCServiceOffer`` rows of kind=STYLING (#2632).

    Menu-driven NPC styling: one offer row per (trait, option) — "Dye hair
    crimson", "Braid hair" — because the interaction machinery has no free
    input channel, and a menu of concrete services reads naturally anyway.
    The same ``change_appearance`` seam PC stylists use applies the change;
    only ``is_cosmetic`` traits validate (the offer IS the gate, mirroring
    ``ItemTemplateAppearanceEffect``).
    """

    offer = models.OneToOneField(
        NPCServiceOffer,
        on_delete=models.CASCADE,
        related_name="styling_offer_details",
        help_text=_NPC_OFFER_DETAILS_HELP_TEXT,
    )
    trait = models.ForeignKey(
        "arxii.FormTrait",
        on_delete=models.PROTECT,
        related_name="styling_offers",
        help_text="The cosmetic trait this service restyles.",
    )
    target_option = models.ForeignKey(
        "arxii.FormTraitOption",
        on_delete=models.PROTECT,
        related_name="styling_offers",
        help_text="The value the trait is set to.",
    )
    price_coppers = models.PositiveBigIntegerField(
        help_text="Coppers charged from the PC's purse. PLACEHOLDER magnitudes."
    )

    class Meta:
        verbose_name = "Styling Offer Details"
        verbose_name_plural = "Styling Offer Details"

    def __str__(self) -> str:
        return f"StylingOfferDetails({self.trait_id}->{self.target_option_id}, o{self.offer_id})"

    def clean(self) -> None:
        """Option must belong to the trait; the trait must be cosmetic."""
        super().clean()
        if self.target_option_id is not None and self.target_option.trait_id != self.trait_id:
            raise ValidationError({"target_option": "Option does not belong to this trait."})
        if self.trait_id is not None and not self.trait.is_cosmetic:
            raise ValidationError({"trait": "Only cosmetic traits can be restyled."})


class ProfileRecordingOfferDetails(SharedMemoryModel):
    """Per-kind details for kind=PROFILE_RECORDING (#2632) — an Archive sitting.

    Paying resolves the offer into a COMMISSIONED ``RecordedProfile``; the
    player completes the write-up afterwards (the scholar "delivers" it),
    which sets the character's description and archives the text forever.
    """

    offer = models.OneToOneField(
        NPCServiceOffer,
        on_delete=models.CASCADE,
        related_name="profile_recording_offer_details",
        help_text=_NPC_OFFER_DETAILS_HELP_TEXT,
    )
    price_coppers = models.PositiveBigIntegerField(
        help_text="Coppers charged from the PC's purse. PLACEHOLDER magnitudes."
    )

    class Meta:
        verbose_name = "Profile Recording Offer Details"
        verbose_name_plural = "Profile Recording Offer Details"

    def __str__(self) -> str:
        return f"ProfileRecordingOfferDetails(offer {self.offer_id})"


class ClueRevealOfferDetails(SharedMemoryModel):
    """Per-kind details for `NPCServiceOffer` rows of kind=CLUE_REVEAL (#3428).

    Staff attaches a pre-authored ``Clue`` (minted via #3432's SENIOR-gated
    ``author_clue``) to an NPCRole offer. The CLUE_REVEAL effect handler
    (``run_clue_reveal_offer`` in ``effects.py``) grants the clue's target on
    resolve — the same ``grant_clue_target`` chokepoint room search/research
    use. ``PROTECT`` on delete: an authored clue still pointed at by a live
    offer must not silently vanish out from under it.
    """

    offer = models.OneToOneField(
        NPCServiceOffer,
        on_delete=models.CASCADE,
        related_name="clue_reveal_offer_details",
        help_text=_NPC_OFFER_DETAILS_HELP_TEXT,
    )
    clue = models.ForeignKey(
        "arxii.Clue",
        on_delete=models.PROTECT,
        related_name="npc_reveal_offers",
        help_text="The clue this offer reveals when the offer resolves successfully.",
    )

    class Meta:
        verbose_name = "Clue Reveal Offer Details"
        verbose_name_plural = "Clue Reveal Offer Details"

    def __str__(self) -> str:
        return f"ClueRevealOfferDetails({self.clue_id} -> offer {self.offer_id})"


class AnimaRitualOfferDetails(SharedMemoryModel):
    """Per-kind details for kind=ANIMA_RITUAL (#5603): what learning the ritual can add.

    The NPC teaches a character their first anima ritual, which the player designs. The
    ritual is made whatever the roll; the roll only draws from ``consequence_pool`` by its
    result. How hard the roll is sits on the offer (``check_difficulty_level``).
    """

    offer = models.OneToOneField(
        NPCServiceOffer,
        on_delete=models.CASCADE,
        related_name="anima_ritual_offer_details",
        help_text=_NPC_OFFER_DETAILS_HELP_TEXT,
    )
    consequence_pool = models.ForeignKey(
        "arxii.ConsequencePool",
        on_delete=models.PROTECT,
        related_name="anima_ritual_offers",
        help_text=(
            "What the roll can add, by result: side effects on a bad one and bonuses on a "
            "critical one. The ritual itself never changes with the roll. No outcome here "
            "may kill, and a Mage Scar must be cosmetic."
        ),
    )

    class Meta:
        verbose_name = "Anima Ritual Offer Details"
        verbose_name_plural = "Anima Ritual Offer Details"

    def __str__(self) -> str:
        return f"AnimaRitualOfferDetails(offer {self.offer_id})"

    def clean(self) -> None:
        """The offer passes its own rules, and its pool holds nothing worse than a cosmetic
        side effect."""
        from world.npc_services.anima_ritual_teaching import (  # noqa: PLC0415
            anima_ritual_offer_problems,
            anima_ritual_pool_problems,
        )

        super().clean()
        errors: dict[str, list[str]] = {}
        if self.offer_id is not None:
            problems = anima_ritual_offer_problems(self.offer)
            if self.offer.kind != OfferKind.ANIMA_RITUAL:
                problems.insert(0, "The offer's kind must be Anima Ritual.")
            if problems:
                errors["offer"] = problems
        if self.consequence_pool_id is not None:
            problems = anima_ritual_pool_problems(self.consequence_pool)
            if problems:
                errors["consequence_pool"] = problems
        if errors:
            raise ValidationError(errors)


class RecordedProfile(SharedMemoryModel):
    """A profile recorded at the Great Archive (or a similar institution) (#2632).

    The diegetic description archive: an NPC scholar "writes" the character's
    profile (the player authors the prose and pays for the privilege), the
    text becomes the character's current description, and every recorded
    profile persists forever — desc history, in-world. Persona-scoped (never
    account): a cover face sits for its own profile.
    """

    persona = models.ForeignKey(
        "arxii.Persona",
        on_delete=models.PROTECT,
        related_name="recorded_profiles",
        help_text="The persona whose profile was recorded.",
    )
    status = models.CharField(
        max_length=20,
        choices=RecordedProfileStatus.choices,
        default=RecordedProfileStatus.COMMISSIONED,
        db_index=True,
    )
    text = models.TextField(
        blank=True,
        default="",
        help_text="The recorded profile prose (player-written, diegetically NPC-authored).",
    )
    recorded_by_label = models.CharField(
        max_length=200,
        help_text="Display name of the recording scholar/institution.",
    )
    price_paid = models.PositiveBigIntegerField(help_text="Coppers paid for the sitting.")
    created_at = models.DateTimeField(auto_now_add=True)
    recorded_at = models.DateTimeField(null=True, blank=True)
    ic_date = models.DateTimeField(
        null=True,
        blank=True,
        help_text="IC datetime when the write-up was finalized.",
    )
    era = models.ForeignKey(
        "arxii.Era",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="recorded_profiles",
        help_text="The active Era (season) at recording time.",
    )

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Recorded Profile"
        verbose_name_plural = "Recorded Profiles"

    def __str__(self) -> str:
        return f"RecordedProfile({self.persona_id}, {self.status}, #{self.pk})"


class NPCReactionLine(SharedMemoryModel):
    """A banded, data-authored NPC reaction ("Alphonso sees to <name>…", #2632).

    Authored per ROLE (every placement of the role inherits) with optional
    per-FUNCTIONARY override rows — a functionary with ANY lines for a metric
    replaces the role's set for that metric wholesale. Band selection is the
    highest ``band_floor`` <= the character's metric value (the affection→
    pool-count walk); ``<name>`` in the template is replaced with the served
    character's presented name. No custom code per NPC, ever — builders add
    rows.
    """

    role = models.ForeignKey(
        NPCRole,
        on_delete=models.CASCADE,
        related_name="reaction_lines",
        help_text="The role these lines belong to.",
    )
    functionary = models.ForeignKey(
        Functionary,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="reaction_lines",
        help_text="Set for a specific placement's personal lines (e.g. Alphonso's); "
        "null = the role's shared defaults.",
    )
    metric = models.CharField(
        max_length=30,
        choices=ReactionMetric.choices,
        help_text="Which number of the served character the band reads.",
    )
    band_floor = models.IntegerField(
        help_text="Line applies from this value up (highest floor <= value wins). "
        "May be negative for a 'bottom' band.",
    )
    template = models.TextField(
        help_text="The reaction text; <name> is replaced with the served "
        "character's presented name.",
    )

    class Meta:
        ordering = ["metric", "-band_floor"]
        verbose_name = "NPC Reaction Line"
        verbose_name_plural = "NPC Reaction Lines"

    def __str__(self) -> str:
        anchor = f"functionary {self.functionary_id}" if self.functionary_id else "role"
        return f"ReactionLine({self.role_id}/{anchor}, {self.metric}>={self.band_floor})"
