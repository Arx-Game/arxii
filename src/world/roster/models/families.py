"""Kinship graph (#2062): Family container + person-nodes with typed edges.

The person-centric inversion of Arx 1's parentage-line derivation. Facts are
explicit and typed; every relationship readout (sibling, cousin, step-parent,
in-law) is DERIVED by walking edges — nothing like "cousin" is ever stored.

Truth vs public record: edges/unions/incarnations carry ``is_public_record``
and ``is_true``. A public-but-false edge is what the world believes; the
hidden-true edge behind it anchors a ``secrets.Secret`` (consumer→primitive,
ADR-0010) so who-knows/discovery/clues ride the existing secrets machinery.
A hidden fact with NO secret is staff-only. Viewer-aware reads live in
``world.roster.services.kinship``.

Node definition tiers align with the real NPC ladder (name-only →
functionary → standing → sheeted → PC); nodes are promoted up-tier when a
story makes them load-bearing. Reincarnation is modeled as souls with
ordered incarnations, so chains (PC ← Monique ← Covet) are transitively
consistent by construction and knowledge is per-life.
"""

from typing import Any, ClassVar

from django.db import models
from evennia.accounts.models import AccountDB

from core.models import ArxSharedMemoryModel as SharedMemoryModel
from core.natural_keys import NaturalKeyManager, NaturalKeyMixin
from evennia_extensions.cached_property import PopsParentRowsMixin, PrunedCachedProperty
from evennia_extensions.shared_rows import SharedRows
from world.roster.constants import (
    DefinitionTier,
    MembershipBasis,
    MembershipEndReason,
    ParentageKind,
    PowerBand,
)

_SHEET_FK = "arxii.CharacterSheet"
_SECRET_FK = "arxii.Secret"  # noqa: S105 — model path, not a credential
_GENDER_FK = "arxii.Gender"


class FamilyKind(NaturalKeyMixin, SharedMemoryModel):
    """An authored kind of family (#3617): Commoner, Noble, Crime, Humble, Clan...

    Rows, not a code list, so a new kind is a row staff add. ``styles_as_house``
    makes materialized orgs named "House <name>" (``world.societies.houses``);
    nobiliary particles come from ``NobiliaryParticle`` rows authored per realm
    and kind, independent of this flag.
    """

    name = models.CharField(max_length=60, unique=True)
    description = models.TextField(blank=True, help_text="Staff-facing note on the kind.")
    styles_as_house = models.BooleanField(
        default=False,
        help_text="Orgs rooted in this kind are styled 'House <name>' and wear particles.",
    )
    is_active = models.BooleanField(default=True)
    sort_order = models.PositiveSmallIntegerField(default=0)

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["name"]

    class Meta:
        ordering = ["sort_order", "name"]
        verbose_name = "Family Kind"
        verbose_name_plural = "Family Kinds"

    def __str__(self) -> str:
        return self.name


class Family(NaturalKeyMixin, SharedMemoryModel):
    """A family/house surname container that Kinsperson nodes claim membership in.

    Kept from the pre-#2062 model (CG drafts and ``Profile.family`` point
    here). Nodes are NOT owned by a family — membership is a claim
    (``FamilyMembership``); ``Kinsperson.family`` denormalizes the current
    primary surname. #1884 attaches house Organizations from the org side.
    """

    name = models.CharField(
        max_length=100,
        unique=True,
        help_text="Family/house name",
    )
    kind = models.ForeignKey(
        FamilyKind,
        on_delete=models.PROTECT,
        related_name="families",
        help_text="Authored kind (#3617): Commoner, Noble, Crime, or any kind staff add.",
    )
    influence = models.PositiveSmallIntegerField(
        default=0,
        help_text=(
            "How much authority this family holds over the world (#3617). 0 = none; "
            "player-named families are always 0. The price base for claim-path "
            "Upbringing choices (cost_per_influence x influence)."
        ),
    )
    description = models.TextField(
        blank=True,
        help_text="Brief description of the family",
    )
    is_playable = models.BooleanField(
        default=True,
        help_text="Whether players can select this family in character creation",
    )
    created_by_cg = models.BooleanField(
        default=False,
        help_text="True if created during character generation (commoner only)",
    )
    created_by = models.ForeignKey(
        AccountDB,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_families",
        help_text="Account that created this family (staff or player-created commoner)",
    )
    origin_realm = models.ForeignKey(
        "arxii.Realm",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="families",
        help_text=(
            "Canonical realm this family is associated with; used to filter in character "
            "creation and (#1884) to resolve the nobiliary particle"
        ),
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["name"]

    class Meta:
        verbose_name = "Family"
        verbose_name_plural = "Families"
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class Kinsperson(SharedMemoryModel):
    """A person-node in the kinship graph (#2062).

    Exists at one of five definition tiers (see ``DefinitionTier``): from a
    bare name that will never be referenced again, up to a PC's sheet.
    Anchors are tier-appropriate and optional; ``name`` is the display
    fallback whenever no sheet is bound. Nodes are never family-owned —
    ``family`` is the denormalized current primary surname, maintained by
    the membership services.
    """

    definition_tier = models.CharField(
        max_length=20,
        choices=DefinitionTier.choices,
        default=DefinitionTier.NAME_ONLY,
        help_text="How defined this person is; services promote up-tier only.",
    )
    name = models.CharField(
        max_length=100,
        blank=True,
        help_text="Display name for unbound nodes (sheet-bound nodes read the sheet).",
    )
    description = models.TextField(
        blank=True,
        help_text="Blurb for described/NPC tiers.",
    )
    age = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="Approximate age, when it matters for slot constraints or flavor.",
    )
    gender = models.ForeignKey(
        _GENDER_FK,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="kinspeople",
        help_text="Gender for unbound nodes (sheet-bound nodes read the sheet).",
    )
    sheet = models.OneToOneField(
        _SHEET_FK,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="kinsperson",
        help_text="Bound CharacterSheet (SHEETED / PC tiers).",
    )
    functionary = models.ForeignKey(
        "arxii.Functionary",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="kinspeople",
        help_text="Functionary anchor (FUNCTIONARY tier): a named, room-referenced NPC.",
    )
    family = models.ForeignKey(
        Family,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="members",
        help_text=(
            "Current primary surname family — a denorm maintained by the membership "
            "services; FamilyMembership rows carry the history and basis."
        ),
    )
    is_deceased = models.BooleanField(default=False)
    believed_deceased = models.BooleanField(
        default=False,
        help_text="What the public record says; is_deceased is the truth (#3983).",
    )
    is_missing = models.BooleanField(
        default=False,
        help_text="Whereabouts unknown; never true together with is_deceased (#4239).",
    )
    obituary = models.TextField(
        blank=True,
        help_text="What the public record says of this person's death, true or not (#4239).",
    )
    gifted_rating = models.PositiveSmallIntegerField(
        default=0,
        help_text=(
            "Staff-rated Gifted weight 0-5 for kin WITHOUT sheets (#3091). "
            "Sparse by design: only significant figures are Gifted; the wider "
            "population stays 0. Sheet-bound kin rate from their sheet instead. "
            "Feeds house stature and the MOST_POWERFUL_GIFTED succession rater."
        ),
    )

    # --- Heredity stub fields (#2815 Parent Dominance) -----------------------
    species = models.ForeignKey(
        "arxii.Species",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="kinspeople",
        help_text=(
            "Null = undeclared. CG approval back-inference pins the dominant-line "
            "parent to the child's species; staff author it directly."
        ),
    )
    #: #5612: Life Before Undeath for a layered species (a vampire parent's Human).
    base_species = models.ForeignKey(
        "arxii.Species",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        help_text="Life Before Undeath when the species is layered (a vampire's Human).",
    )
    power_band = models.CharField(
        max_length=20,
        choices=PowerBand.choices,
        null=True,
        blank=True,
        help_text=(
            "Staff/GM-authored only; null = unspecified (assumed sub-Puissant). "
            "Drives Parent Dominance: species flips and chimeric children require "
            "bands that support them at creation time."
        ),
    )

    # --- Appable-slot fields (#2062 slot mountain) ---------------------------
    is_appable = models.BooleanField(
        default=False,
        help_text="Whether an OC in CG may claim this node (binds their new sheet).",
    )
    name_locked = models.BooleanField(
        default=False,
        help_text="Whether a claimant must keep the pre-authored name.",
    )
    age_min = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="Slot constraint: minimum age for a claimant.",
    )
    age_max = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="Slot constraint: maximum age for a claimant.",
    )
    allowed_genders = models.ManyToManyField(
        _GENDER_FK,
        blank=True,
        related_name="+",
        help_text="Slot constraint: allowed claimant genders. Empty = unconstrained.",
    )
    cached_allowed_genders = SharedRows("allowed_genders")
    deferred_definer = models.ForeignKey(
        _SHEET_FK,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="deferred_kin",
        help_text=(
            "The sheet allowed to define this deliberately-blank position later "
            "(CG deferral). Post-CG definition is review-gated."
        ),
    )

    # --- Provenance -----------------------------------------------------------
    created_by = models.ForeignKey(
        AccountDB,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_kinspeople",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Kinsperson"
        verbose_name_plural = "Kinspeople"
        ordering = ["pk"]
        indexes = [
            models.Index(fields=["family", "is_appable"]),
        ]

    def __str__(self) -> str:
        return f"{self.display_name} ({self.definition_tier})"

    @property
    def display_name(self) -> str:
        if self.sheet is not None:
            # The character's in-game key, not str(sheet) — CharacterSheet's
            # __str__ is the debug form "Sheet for X" (#3261 fix-on-sight).
            return self.sheet.character.key
        return self.name or "Unnamed"


class KinspersonTraitValue(SharedMemoryModel):
    """A pinned appearance value on a kinsperson stub (#2815).

    Written by CG approval back-inference (a child taking an off-palette color
    attributes it to the cross-species parent, who acquires it) or authored by
    staff. Once pinned, the value constrains later siblings' inherited options.
    Unpinned traits stay free — the first child to draw on them defines them.
    """

    kinsperson = models.ForeignKey(
        Kinsperson,
        on_delete=models.CASCADE,
        related_name="trait_values",
    )
    trait = models.ForeignKey(
        "arxii.FormTrait",
        on_delete=models.CASCADE,
        related_name="kinsperson_values",
    )
    option = models.ForeignKey(
        "arxii.FormTraitOption",
        on_delete=models.CASCADE,
        related_name="kinsperson_values",
    )

    class Meta:
        ordering = ["pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["kinsperson", "trait"],
                name="roster_kinsperson_trait_unique",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.kinsperson_id}: {self.trait_id}={self.option_id}"


class FamilyMembership(SharedMemoryModel):
    """A Kinsperson's claim of belonging to a Family, with basis and dates (#2062).

    The history + law input succession queries read (#1884). The node's
    ``family`` denorm mirrors the single active membership marked primary.
    """

    kinsperson = models.ForeignKey(
        Kinsperson,
        on_delete=models.CASCADE,
        related_name="family_memberships",
    )
    family = models.ForeignKey(
        Family,
        on_delete=models.CASCADE,
        related_name="memberships",
    )
    basis = models.CharField(
        max_length=20,
        choices=MembershipBasis.choices,
        help_text="How this person came to belong (born/married-in/adopted/...).",
    )
    is_primary = models.BooleanField(
        default=True,
        help_text="Whether this is the surname-carrying membership.",
    )
    started_at = models.DateTimeField()
    ended_at = models.DateTimeField(null=True, blank=True)
    end_reason = models.CharField(
        max_length=20,
        choices=MembershipEndReason.choices,
        blank=True,
        help_text="Why it ended (disowned/married-out/...). Blank while active.",
    )

    class Meta:
        ordering = ["-started_at"]
        indexes = [
            models.Index(fields=["family", "ended_at"]),
        ]

    def __str__(self) -> str:
        return f"{self.kinsperson_id} in {self.family_id} ({self.basis})"


class UnionKind(NaturalKeyMixin, SharedMemoryModel):
    """Authorable union vocabulary (marriage, consortium, concubinage...) (#2062).

    Rows, not an enum — realms name their unions differently and the law
    reads ``confers_wedlock`` for legitimacy questions.
    """

    name = models.CharField(max_length=80, unique=True)
    realm = models.ForeignKey(
        "arxii.Realm",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="union_kinds",
        help_text="Realm whose law names this union kind. Null = universal.",
    )
    confers_wedlock = models.BooleanField(
        default=True,
        help_text="Whether births within this union count as in-wedlock for law.",
    )
    is_betrothal = models.BooleanField(
        default=False,
        help_text=(
            "A promise of marriage, not yet one (#4870, slice 8 of #4813): the kind a "
            "betrothed seated at character creation is recorded under "
            "(kinship.betrothal_union_kind). Confers no wedlock."
        ),
    )
    # --- Stature weight vocabulary (#3091). Marriage: 100, both ways, no
    # gate. Consort (a legal position the realm officially recognizes): 50,
    # senior's house only, gated on the senior holding a landed Title. A
    # paramour (unofficial lover) is a kind with stature_share_pct=0. Luxen
    # not recognizing consorts = no Luxen consort row exists.
    stature_share_pct = models.PositiveSmallIntegerField(
        default=100,
        help_text="Percent of a partner's renown this union contributes to house stature.",
    )
    contributes_to_origin_house = models.BooleanField(
        default=True,
        help_text=(
            "Marriage counts both spouses to BOTH houses (additive, #3091 "
            "ruling); consort kinds contribute nothing back to the origin house."
        ),
    )
    requires_landed_title = models.BooleanField(
        default=False,
        help_text=(
            "Stature weight only flows while the senior party holds a Title "
            "with a seat (the ruling Grand Princess, not her courtesy-styled spouse)."
        ),
    )
    max_concurrent = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        help_text=(
            "Realm cap on concurrent unions of this kind per senior party "
            "(Inferna consorts: 3; Umbros/Ariwn/Aythirmok: 1). Null = uncapped."
        ),
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["name"]

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class Union(SharedMemoryModel):
    """A union (marriage/partnership) between two or more Kinspeople (#2062).

    Makes in-laws and step-parents derivable and stamps in-wedlock onto
    births. Secret unions exist: same truth/record trio as edges.
    """

    kind = models.ForeignKey(
        UnionKind,
        on_delete=models.PROTECT,
        related_name="unions",
    )
    members = models.ManyToManyField(
        Kinsperson,
        related_name="unions",
        help_text="Two or more members, any composition.",
    )
    started_at = models.DateTimeField(null=True, blank=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    separated_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text=(
            "The union stands in law while the members live apart (#4870): set by "
            "kinship.separate_union, blank while they share a life. Not an end; a divorce "
            "or a death sets ended_at."
        ),
    )
    is_public_record = models.BooleanField(
        default=True,
        help_text="Whether the world knows this union exists.",
    )
    is_true = models.BooleanField(
        default=True,
        help_text="False = a believed-but-sham union (the record lies).",
    )
    secret = models.ForeignKey(
        _SECRET_FK,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="Secret gating a hidden union. Hidden with no secret = staff-only.",
    )
    made_under_faces = models.BooleanField(
        default=False,
        db_default=False,
        help_text=(
            "A wedding named a face that is not its wearer's own (#5403): the union is "
            "read only by the two and by someone who knows every face in `faces`."
        ),
    )

    class Meta:
        ordering = ["pk"]

    def __str__(self) -> str:
        return f"Union<{self.kind.name}>(#{self.pk})"

    @PrunedCachedProperty
    def cached_faces(self) -> list["UnionFace"]:
        """The faces that married, read once per change."""
        return list(self.faces.select_related("persona"))


class UnionFace(PopsParentRowsMixin, SharedMemoryModel):
    """One face a union was made under (#5403). Written only for a wedding under a face."""

    parent_cached_rows: ClassVar[list[tuple[Any, ...]]] = [("union", "cached_faces")]

    union = models.ForeignKey(Union, on_delete=models.CASCADE, related_name="faces")
    persona = models.ForeignKey(
        "arxii.Persona",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="The face that married. A removed face leaves the union unread.",
    )
    face_name = models.CharField(
        max_length=255, help_text="That face's name, kept if it is removed."
    )

    class Meta:
        ordering = ["pk"]
        constraints = [
            models.UniqueConstraint(fields=["union", "persona"], name="unique_union_face"),
        ]

    def __str__(self) -> str:
        return f"{self.face_name} in union #{self.union_id}"


class ParentageEdge(SharedMemoryModel):
    """A typed parent→child link (#2062). N parents per child, any composition.

    ``born_within_union`` stamps wedlock at birth-recording for the law
    layer (#1884). Public-false + hidden-true pairs model "what everyone
    believes is wrong"; the hidden edge's ``secret`` is who-knows.
    """

    child = models.ForeignKey(
        Kinsperson,
        on_delete=models.CASCADE,
        related_name="parentage_up",
        help_text="The child end of the edge.",
    )
    parent = models.ForeignKey(
        Kinsperson,
        on_delete=models.CASCADE,
        related_name="parentage_down",
        help_text="The parent end of the edge.",
    )
    kind = models.CharField(
        max_length=20,
        choices=ParentageKind.choices,
        default=ParentageKind.BIOLOGICAL,
    )
    is_public_record = models.BooleanField(
        default=True,
        help_text="Whether the world believes this edge.",
    )
    is_true = models.BooleanField(
        default=True,
        help_text="False = the official story, contradicted by a hidden-true edge.",
    )
    born_within_union = models.ForeignKey(
        Union,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="births",
        help_text="The union this birth occurred within, if any (legitimacy input).",
    )
    secret = models.ForeignKey(
        _SECRET_FK,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="Secret gating a hidden edge. Hidden with no secret = staff-only.",
    )
    is_ritual_invoker = models.BooleanField(
        default=False,
        help_text=(
            "TREE_OF_SOULS only: this parent invoked the ritual and is the "
            "dominant line regardless of gender (#2815)."
        ),
    )

    class Meta:
        ordering = ["pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["child", "parent", "kind"],
                name="roster_parentage_unique_per_kind",
            ),
            models.UniqueConstraint(
                fields=["child"],
                condition=models.Q(is_ritual_invoker=True),
                name="roster_parentage_one_invoker_per_child",
            ),
            models.CheckConstraint(
                check=~models.Q(child=models.F("parent")),
                name="roster_parentage_no_self_loop",
            ),
        ]
        indexes = [
            models.Index(fields=["child", "is_public_record"]),
            models.Index(fields=["parent", "is_public_record"]),
        ]

    def __str__(self) -> str:
        return f"{self.parent_id} -{self.kind}-> {self.child_id}"


class Soul(SharedMemoryModel):
    """A soul with an ordered chain of incarnations (#2062).

    First-class so reincarnation chains are transitively consistent by
    construction, and so the Tree of Souls / future soul-magic have a real
    anchor. Usually unnamed — staff notes only.
    """

    notes = models.TextField(
        blank=True,
        help_text="Staff notes (never player-facing).",
    )

    class Meta:
        ordering = ["pk"]

    def __str__(self) -> str:
        return f"Soul(#{self.pk})"


class SoulIncarnation(SharedMemoryModel):
    """One life of a soul (#2062). Knowledge is per-membership.

    Learning your own membership makes you the famous ancestor's
    reincarnation the moment THEIR membership is public — while an
    intermediate life stays its own undiscovered fact. ``is_true=False``
    models falsely-believed reincarnations.
    """

    soul = models.ForeignKey(
        Soul,
        on_delete=models.CASCADE,
        related_name="incarnations",
    )
    kinsperson = models.ForeignKey(
        Kinsperson,
        on_delete=models.CASCADE,
        related_name="incarnations",
    )
    sequence = models.PositiveIntegerField(
        help_text="Order within the soul's chain (1 = earliest known life).",
    )
    is_public_record = models.BooleanField(default=False)
    is_true = models.BooleanField(default=True)
    secret = models.ForeignKey(
        _SECRET_FK,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="Secret gating a hidden membership. Hidden with no secret = staff-only.",
    )

    class Meta:
        ordering = ["soul", "sequence"]
        constraints = [
            models.UniqueConstraint(
                fields=["soul", "kinsperson"],
                name="roster_soul_incarnation_unique",
            ),
        ]

    def __str__(self) -> str:
        return f"Soul {self.soul_id} life {self.sequence}: {self.kinsperson_id}"


class KinSlotPool(SharedMemoryModel):
    """Fuzzy appable capacity: "N children available among these parents" (#2062).

    Claiming from the pool mints a Kinsperson with pre-authored parentage
    edges to the pool's parents, then binds the claimant's sheet at CG
    finalization. Explicit appable nodes cover defined positions; pools
    cover the loose remainder staff don't want to pre-place.
    """

    family = models.ForeignKey(
        Family,
        on_delete=models.CASCADE,
        related_name="kin_slot_pools",
    )
    description = models.CharField(
        max_length=200,
        blank=True,
        help_text='Player-facing pool blurb, e.g. "children of the current nobles".',
    )
    parents = models.ManyToManyField(
        Kinsperson,
        related_name="kin_slot_pools",
        help_text="The parent-set minted children link to.",
    )
    cached_parents = SharedRows("parents")
    count_remaining = models.PositiveIntegerField(
        help_text="Slots left in this pool; claiming decrements.",
    )
    allowed_genders = models.ManyToManyField(
        _GENDER_FK,
        blank=True,
        related_name="+",
        help_text="Constraint on minted claimants. Empty = unconstrained.",
    )
    cached_allowed_genders = SharedRows("allowed_genders")
    age_min = models.PositiveIntegerField(null=True, blank=True)
    age_max = models.PositiveIntegerField(null=True, blank=True)

    class Meta:
        ordering = ["family", "pk"]

    def __str__(self) -> str:
        return f"{self.family.name} pool: {self.description or 'kin'} ({self.count_remaining})"
