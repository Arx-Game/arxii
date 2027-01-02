"""
Type definitions for character sheets app.
"""

from __future__ import annotations

from decimal import Decimal
from typing import TypedDict

from django.db import models

from world.covenants.style_profile import GearKindLabel, VowLabel
from world.magic.types.aura_picture import AuraPictureData
from world.magic.types.technique_effects import (
    TechniqueEffectPayload,
    TechniqueFormPayload,
    TechniqueNextPerkPayload,
    TechniquePerkPayload,
    TechniquePricePayload,
)

# --- API response shape TypedDicts ---


class IdNameRef(TypedDict):
    """A minimal {id, name} reference to a related model instance."""

    id: int
    name: str


class PronounsData(TypedDict):
    """Pronoun set for a character."""

    subject: str
    object: str
    possessive: str


class VacancyRef(TypedDict):
    """The character's held vacancy, as the identity section presents it (#3648).

    ``importance`` (the family's real reckoning) is owner/staff only, mirroring
    the age-axes leak-table pattern; ``presumed_importance`` (what outsiders
    assume) is always shown.
    """

    name: str
    presumed_importance: int
    importance: int | None


class IdentitySection(TypedDict):
    """The identity section of the character sheet API response."""

    name: str
    fullname: str
    concept: str
    quote: str
    age: int | None
    birthday: str | None
    # Age axes (#2756): populated only for the owner/staff; always None for
    # other viewers (leak table). chronological_age is None for a Sleeper even
    # on their own sheet — unknowable, rendered "Unknown".
    chronological_age: int | None
    biological_age: int | None
    withered_years: int | None
    gender: IdNameRef | None
    pronouns: PronounsData
    species: IdNameRef | None
    heritage: IdNameRef | None
    # #3898 — every Beginnings this character holds (#3775): what the sheet calls their
    # "Beginning". NOT the same as ``origin``, which is the realm they are from.
    beginnings: list[IdNameRef]
    family: IdNameRef | None
    tarot_card: IdNameRef | None
    origin: IdNameRef | None
    path: IdNameRef | None
    worship: IdNameRef | None
    # #2361 — the heart-vs-lip-service inward truth (WorshipDeclaration.public_is_sincere).
    # Owner/staff only, always None for other viewers — the public record shows only
    # the public act (Ratified amendment #2); mirrors the mood's leak-table pattern.
    worship_sincere: bool | None
    # Her mood: the word of every feeling she carries, deepest first (#2994, #5614). Owner
    # and staff only, always empty for other viewers (never rendered to observers).
    mood: list[str]
    # #3648 - the character's held vacancy, if any active membership carries one.
    vacancy: VacancyRef | None


class FormTraitEntry(TypedDict):
    """A single form trait (e.g. hair color, eye color) from the TRUE form.

    ``plain`` (#6286) is the value with none of the player's own words in it, which the
    sentence at the head of the sheet is built from.

    ``colors`` and ``pattern`` (#5611) are the feature's natural colors as ``#rrggbb``
    and where the second one sits, for the swatch the sheet draws beside the words.
    ``colors`` is empty for a feature with a plain pick and for one whose natural
    coloring is not what shows. ``eye`` says the swatch is drawn as an eye.
    """

    trait: str
    value: str
    plain: str
    pattern: str
    colors: list[str]
    eye: bool


class UnknownLineEntry(TypedDict):
    """One details line the face leaves unfilled, which look reads as unknown (#5403).

    ``key`` is ``species``, ``gender``, ``age``, ``height`` or ``trait:<id>``.
    """

    key: str
    label: str
    value: str


class StrikingFeatureEntry(TypedDict):
    """One striking feature (#5283): the feature and its quality words.

    ``Eye Color`` with ``["Alluring", "Menacing"]``. The player's description of the
    feature is not repeated here; it follows the feature's value in ``form_traits``.
    """

    feature: str
    qualities: list[str]


class AppearanceSection(TypedDict):
    """The appearance section of the character sheet API response.

    ``height_inches`` is the exact height, exposed only to the owner / staff (#1325);
    every other observer sees ``None`` there and reads the coarse ``height_band`` label
    instead, so two faces of one character can't be correlated by an identical height.
    ``description`` (the free-text ``additional_desc``) is shown only when the presented
    identity is revealed; a viewer of a mask reads the mask's own description (#4033),
    or nothing, never the real prose. ``striking_features`` (#5283) lists the features
    that are alluring, menacing or majestic; it is empty for a viewer who is shown a
    mask or a disguise, because the features are the real body's.
    """

    height_inches: int | None
    height_band: str | None
    build: IdNameRef | None
    description: str
    form_traits: list[FormTraitEntry]
    striking_features: list[StrikingFeatureEntry]
    unknown_lines: list[UnknownLineEntry]


class SkillRef(TypedDict):
    """Reference to a skill with its category."""

    id: int
    name: str
    category: str


class SpecializationEntry(TypedDict):
    """A single specialization within a skill."""

    id: int
    name: str
    value: int


class SkillEntry(TypedDict):
    """A skill with its value and nested specializations.

    ``value`` is the number a roll on the skill uses: the stored rating plus
    ``modifier``, the distinction, equipment and condition bonuses on it (#4820).
    ``at_boundary`` reads the stored rating alone, since a bonus never moves an XP gate.
    """

    skill: SkillRef
    value: int
    modifier: int
    at_boundary: bool
    specializations: list[SpecializationEntry]


class BonusSourceEntry(TypedDict):
    """One thing that gives part of a bonus total (#5206): a card, a home's comfort."""

    label: str
    value: int


class BonusRowEntry(TypedDict):
    """One thing the character's bonuses add to, with its total and sources (#5206).

    ``label`` and ``definition`` are the term as a card prints it and its hover text.
    ``immune`` is set when a source grants immunity to negative values on the target.
    ``reads_as`` (#5337) is "number", "percent" (the total and shares read with a percent
    sign) or "yes_or_no" (the label says the whole effect and no number is shown).
    """

    target: str
    label: str
    definition: str
    total: int
    immune: bool
    reads_as: str
    sources: list[BonusSourceEntry]


class BonusGroupEntry(TypedDict):
    """One kind of bonus (a modifier category) and its rows, for the Bonuses band."""

    category: str
    heading: str
    rows: list[BonusRowEntry]


class PathHistoryEntry(TypedDict):
    """A single entry in the character's path progression history."""

    path: str
    stage: int
    tier: str
    date: str


class PathDetailSection(TypedDict):
    """The detailed path section of the character sheet API response."""

    id: int
    name: str
    stage: int
    tier: str
    history: list[PathHistoryEntry]


class DistinctionEntry(TypedDict):
    """A single distinction held by the character."""

    id: int
    name: str
    rank: int
    notes: str
    # Whether this distinction has been relocated into a Secret (#1334). Non-owners never receive
    # secret entries at all — they're shown the public list only; the flag lets the owner / staff
    # see which of their distinctions are currently gated.
    is_secret: bool
    # Whether this distinction was born from the character's Glimpse (#2427) —
    # CharacterDistinction.from_glimpse is set. Drives the own-character sheet's
    # Glimpse editor "linked distinction" chip state (id here is the
    # CharacterDistinction pk, matching the aura endpoints' character_distinction_id).
    is_from_glimpse: bool
    # A cover story (#4872): the answer the character claims on a beat whose real
    # answer is a Secret. A stranger's list shows it like any held card, which is the
    # point; the owner and staff see it flagged. It grants nothing.
    is_cover: bool


class TechniqueEntry(TypedDict):
    """A single magic technique within a gift."""

    #: The owner's own name for the technique, or the catalog's (#4099).
    name: str
    #: The catalog ``Technique.name`` — the only lookup key, shown so the owner
    #: can tell their own name apart from what everyone else calls it (#4099).
    catalog_name: str
    level: int
    style: str
    #: The owner's own description, or the catalog's (#4099).
    description: str
    #: What the technique actually does (#2898) — the same block CG, the magic
    #: API, and the in-scene cast list carry, so the sheet can't drift from them.
    effect_summary: TechniqueEffectPayload
    #: Which forms of it this caster can work (#2901): the base form, each
    #: unlocked resonance-specialized variant, and one step ahead. Always at
    #: least one entry. The sheet describes, so it carries the full catalogue;
    #: the in-scene cast list carries only a compact affordance.
    forms: list[TechniqueFormPayload]
    #: Every active thread perk held on this technique's thread, staff text beside the
    #: player's own (#4458). Empty when it holds none. Additive, never a sibling form
    #: (ADR-0072), so it sits beside the form list.
    perks: list[TechniquePerkPayload]
    #: The price the owner pays to cast this technique, or ``None`` (#4099).
    price: TechniquePricePayload | None
    #: The next perk this technique's thread will reach, or ``None`` when the owner
    #: holds no active thread on it (#4099).
    next_perk: TechniqueNextPerkPayload | None


class GiftEntry(TypedDict):
    """A magic gift with its resonances and techniques."""

    name: str
    description: str
    resonances: list[str]
    techniques: list[TechniqueEntry]


class MotifResonanceEntry(TypedDict):
    """A resonance within a character's motif, with assigned facets and bound styles."""

    name: str
    facets: list[str]
    styles: list[str]


class MotifSection(TypedDict):
    """The motif sub-section of magic."""

    description: str
    resonances: list[MotifResonanceEntry]


class AnimaRitualSection(TypedDict):
    """The anima ritual sub-section of magic."""

    stat: str
    skill: str
    primal_resonance: str
    outward_resonance: str
    description: str


class GlimpseTagEntry(TypedDict):
    """One chosen glimpse tag on the character sheet (#2427)."""

    id: int
    axis: str
    name: str
    description: str


class AuraShareEntry(TypedDict):
    """One affinity's share of an aura."""

    affinity_id: int
    affinity_name: str
    percent: Decimal


class AuraData(TypedDict):
    """Full aura data including glimpse story (used in magic section)."""

    id: int
    shares: list[AuraShareEntry]
    dominant_affinity: str
    #: The calm picture whoever reads the sheet (#5642): what is kindled and Soulfray are on
    #: the owner's own aura endpoint alone. None with no resonance to draw.
    picture: AuraPictureData | None
    glimpse_story: str
    glimpse_state: str
    #: ``GlimpseMemory`` as the character holds it (#5292): remembered, blacked out
    #: or no memory.
    glimpse_memory: str
    glimpse_tags: list[GlimpseTagEntry]
    can_finish_glimpse: bool


class AuraThemingData(TypedDict):
    """Aura percentages for frontend styling (no glimpse story)."""

    shares: list[AuraShareEntry]
    dominant_affinity: str


class ResonanceBalanceEntry(TypedDict):
    """A claimed resonance with its spendable balance and lifetime-earned total (#2032)."""

    name: str
    balance: int
    lifetime_earned: int


class KnownUltimateEntry(TypedDict):
    """A discovered ultimate (#4098), shown with its authored category label."""

    name: str
    description: str
    label: str


class MagicCheckSection(TypedDict):
    """What the character's magic check rolls (#5394).

    ``stats`` are the stats of her current Path, in name order, each rolled in full: one
    for a starting Path, none while staff have not set it. ``skill`` is the skill of the
    Path's casting style, or None when the style names no active skill. A technique that
    names its own skill, or a Gift with its own style, rolls that skill in its place.
    """

    stats: list[IdNameRef]
    skill: IdNameRef | None


class MagicSection(TypedDict):
    """The magic section of the character sheet API response.

    ``magic_check`` is None for a character with no Path. ``anima_ritual`` is None until
    the character defines her ritual, which happens after creation (#5394, #5210).
    """

    gifts: list[GiftEntry]
    motif: MotifSection | None
    magic_check: MagicCheckSection | None
    anima_ritual: AnimaRitualSection | None
    aura: AuraData | None
    resonances: list[ResonanceBalanceEntry]
    ultimates: list[KnownUltimateEntry]


class StorySection(TypedDict):
    """The story section of the character sheet API response."""

    background: str
    origin_story_state: str
    origin_slots: list[OriginSlotEntry]


class BeatEntry(TypedDict):
    """A beat of the character's life (#4124), the owner's and staff's only.

    ``answers`` are the names of the character's distinctions that are this beat's
    answers (the beat's offers joined to the held rows, never a string match);
    ``unknown`` is a blank the world may fill; ``line`` is the player's own.
    """

    beat_id: int
    name: str
    life_stage: str
    prompt: str
    unknown: bool
    line: str
    answers: list[str]


class OriginSlotEntry(TypedDict):
    """A character's origin-story slot answer (#2478).

    ``kind``/``connection_kind``/``life_stage`` mirror the prompt (#3660); ``choice_name``/
    ``choice_description`` are the picked choice's own fields. ``organization_id``/
    ``organization_name`` are the resolved anchor (a GROUP question's pick, or the group a
    PERSON question's named figure belongs to). ``figure_name`` is blanked for a non-privileged
    viewer (the foreign-viewer redaction; #3660) - it never leaves the owner/staff.
    """

    slot_id: int
    slot_name: str
    slot_prompt: str
    value: str
    kind: str
    connection_kind: str
    life_stage: str
    choice_name: str
    choice_description: str
    organization_id: int | None
    organization_name: str
    figure_name: str


class GoalEntry(TypedDict):
    """A single goal held by the character, with its number among the character's goals.

    ``status`` is a ``GoalStatus`` value: the list carries the records (completed,
    inactive) beside the active goals, and only active ones count toward goal points.
    """

    id: int
    title: str
    description: str
    ordinal: int
    points: int
    status: str
    # Who can see the goal (#5381): ``EntryVisibility`` and ``PublicReach`` values, and a
    # rumor's ``SecretLevel`` value (None for anything but a rumor that has its secret).
    visibility: str
    is_shareable: bool
    public_reach: str
    secret_level: int | None


class QuirkEntry(TypedDict):
    """A like or a struggle the character holds, as its own player and staff read it (#5381).

    ``kind`` is a ``QuirkKind`` value and ``status`` a ``QuirkStatus`` value: the list
    carries inactive and hidden quirks beside the active ones. The four visibility fields
    are a goal's.
    """

    id: int
    kind: str
    name: str
    description: str
    status: str
    visibility: str
    is_shareable: bool
    public_reach: str
    secret_level: int | None


class KnownForEntry(TypedDict):
    """One like, struggle or goal a viewer who is neither its player nor staff may read
    (#5381): a well known entry, or a rumor the viewer's own character has learned.

    ``entry_kind`` is an ``EntryKind`` value (``like``, ``struggle`` or ``goal``), ``name``
    is a goal's title, and ``public_reach`` says which of the two it is (``well_known`` or
    ``rumor``). It carries no points, status or shareable flag: those are the player's.
    """

    entry_kind: str
    id: int
    name: str
    description: str
    public_reach: str


class EnemyEntry(TypedDict):
    """The priced enemy row; owner, staff and assigned GM only (#3621)."""

    kind: str
    name: str
    power_tier: str
    reach: str
    degree: str
    price: int
    why: str
    public_line: str
    status: str
    has_secret: bool


class IntroductionEntry(TypedDict):
    """One of the Introductions, a white journal found by its kind (#3621)."""

    id: int
    kind: str
    title: str
    body: str
    created_at: str


class ActorSheetSection(TypedDict):
    """The Actor's Sheet block (#3621): the enemy's public line and the Introductions.
    ``enemy`` is the full row for a privileged viewer, else None. The three answers the
    block once carried were removed by #5381."""

    enemy_public_line: str
    enemy: EnemyEntry | None
    introductions: list[IntroductionEntry]


class PersonaEntry(TypedDict):
    """A single persona (character identity) for the character."""

    id: int
    name: str
    thumbnail: str | None


class ThemingSection(TypedDict):
    """The theming section with aura data for frontend styling."""

    aura: AuraThemingData | None


class LookEntry(TypedDict):
    """One image of the character, tagged with the mood it shows (#3898).

    The sheet's plate shows the look the character currently wears and offers the
    rest as a strip beside it. ``tenure_media_id`` is the id
    ``POST /api/roster/entries/{pk}/set_profile_picture/`` takes, so the owner can
    make any look the worn one from the sheet itself; ``look`` is the
    ``MoodOption`` name the image was tagged with, blank for an untagged image.
    ``is_current`` marks the roster entry's profile picture — exactly one entry
    carries it when a profile picture is set, none when it is not.
    """

    tenure_media_id: int
    url: str
    title: str
    look: str
    is_current: bool


class KeyringEntry(TypedDict):
    """One place this character may enter, and on whose authority (#3902).

    The keyring is the discovery half of the guest-key ruling. A friend hands Player A's
    character a key to their house; a new player picking up that character has nowhere
    to learn the house exists, let alone where it is. This is that page, and a family
    keep reached through an organization is the same row with a different holder, so
    the noble's new player is answered by the same read.

    ``rung`` is the label of the ``LocationRole`` the grant confers, not the raw value.
    ``through`` names the organization when the grant is held by one rather than by the
    persona directly, and is empty for a personal grant. ``granted_by`` names whoever
    handed it over and is empty when the world did (character generation, staff, seeds).
    """

    id: int
    place: str
    where: str
    rung: str
    through: str
    granted_by: str


class OrgDomainEntry(TypedDict):
    """One landholding an organization this character belongs to owns (#3901).

    The discovery line: a player coming onto a roster character may not know their
    house holds a keep, or where it is. A ``Domain`` is org-owned (``owner_org``, the
    #1884/#930 ruling) and a character can never hold one, so this says whose it is
    and where, never that it is theirs.

    ``where`` is the area the domain decorates. Whether the character may walk into it
    is a separate question answered by ``LocationTenancy`` against the land, not by
    this list.
    """

    id: int
    name: str
    organization: str
    where: str


class OrgMembershipEntry(TypedDict):
    """One organization the presented face belongs to, and what it calls them (#3906)."""

    organization_id: int
    organization: str
    title: str
    #: #4106: the house's verdict on a standing member, as its label; "" when in favour.
    favor: str
    favor_note: str


class OrgReputationEntry(TypedDict):
    """What one organization thinks of the presented face (#3906).

    The NAMED TIER only, never the raw value — the standing convention
    ``OrganizationReputationSerializer`` sets and this payload keeps.
    """

    organization_id: int
    organization: str
    tier: str
    reasons: list[str]  # the newest reason lines (#4448); empty for any viewer but owner/staff


class StandingSection(TypedDict):
    """Where the character stands with the organizations of the world (#3906).

    Gated by ``CharacterSheet.standing_visibility``, which is the only one of the
    sheet's visibility tiers that defaults to FRIENDS rather than SELF: what a house
    thinks of you is something your friends would know.

    Read off the PRESENTED persona, which makes it mask-safe for free (#1109) — an alt
    face carries its own memberships or none, so a masked character never leaks the
    real one's house through this.
    """

    memberships: list[OrgMembershipEntry]
    reputations: list[OrgReputationEntry]


class CovenantRoleEntry(TypedDict):
    """One active covenant role the character holds (#3906).

    PUBLIC, by Apostate's ruling. The covenant-roles endpoint is self-only, so this
    rides the sheet payload rather than widening that endpoint for every caller.
    """

    id: int
    covenant_id: int
    covenant: str
    role: str
    rank: str
    engaged: bool
    # The face the vow was sworn under (#4208), named only when it is not the face
    # the sheet is presenting: a revealed viewer reading an alt's vow on the primary's
    # sheet sees "as <alt>"; a row sworn under the face in front of you says nothing.
    sworn_as: str


class MentorBondEntry(TypedDict):
    """One active Mentor's Vow bond this character holds (#1165), for Ties (#3898).

    ``role`` is what the OTHER party is to this character: the mentor who took them on,
    or the student they took on. The covenant is named because the vow is sworn inside
    one, and a character may hold bonds in more than one.
    """

    id: int
    name: str
    role: str
    covenant: str


class TieLabelEntry(TypedDict):
    """One label on a tie card (#3957). ``awareness`` is ``public`` for an unmarked label.

    ``label_id`` is the ``RelationshipLabel`` row's pk, and it is what the cast keys its
    chips on (#3957 final review): the open-label unique is partial on ``ended_at IS
    NULL``, so declare/end/declare/end leaves two FORMER labels of the same type whose
    type/awareness/former triple is identical, and a key built from those collides.

    ``valence`` is the label TYPE's own warm/hostile/neutral, not a judgement about this
    tie: it is what colours the chip so a reader can tell a lover from an enemy across
    the whole cast at a glance, the way the approved design does. It rides the card
    because the type is already joined for ``type_name`` — no extra query, and no second
    request the cast would have to make before it could paint itself.
    """

    label_id: int
    type_name: str
    awareness: str
    valence: str
    is_former: bool
    is_mutual: bool


class TieCardEntry(TypedDict):
    """One card on the Ties cast (#3957). Numbers are null for a third party."""

    relationship_id: int
    other_name: str
    other_sheet_id: int | None
    other_entry_id: int | None
    other_companion_id: int | None
    labels: list[TieLabelEntry]
    depth: int | None
    tier: int | None
    summary_line: str
    thread: str | None


class WornEntry(TypedDict):
    """One piece the character has on, for the sheet's Physical section (#3898).

    Worn things are visible things, so this rides the sheet payload rather than the
    equipped-items endpoint. That endpoint answers "what am I wearing" for the player
    who owns the character, and ``VisibleWornItemViewSet`` answers "what can I see on
    them" for someone in the same room; a roster visitor is neither, and the ruling is
    that what a character wears shows on their sheet to anyone who opens it.

    ``is_hidden`` marks a piece the layer walk (#2985) says is covered by something
    above it. Those rows are dropped for everyone but the owner and staff, who get them
    with the flag set so the sheet can say the piece is there and unseen.
    """

    id: int
    name: str
    description: str
    is_hidden: bool


class NaturalWeaponEntry(TypedDict):
    """One natural weapon the character holds, for the sheet's Physical section (#4898).

    Claws, a bite or horns a gift gave them (``ItemInstance.natural_weapon_gift``): struck
    on Unarmed, never removable. Owner and staff only, like the rest of the sheet's own
    mechanics. ``from_species`` is True when the gift reached the character as a species
    grant (``CharacterGift.origin``). ``damage`` is the item's effective weapon damage
    (quality applied); ``damage_type`` is its damage type's name, blank when it has none.
    ``facets`` are the attached facets' names; ``facets_used`` counts the crafted ones,
    which are what ``facet_capacity`` limits (inherent facets do not count).
    """

    id: int
    name: str
    gift_name: str
    from_species: bool
    damage: int
    damage_type: str
    facets: list[str]
    facets_used: int
    facet_capacity: int


class CombatStyleSection(TypedDict):
    """The character's combat style, for the sheet (#4921): owner and staff only.

    The same fields the list of styles shows (how the style attacks and defends).
    ``weapon_kinds`` and ``armor_kinds`` are
    ``GearKindLabel`` rows (``world.covenants.style_profile``). ``skill_name`` is the
    style's own skill, blank when it has none; ``skill_value`` is the character's value in
    it, 0 when untrained. ``tradition_name`` is the character's active Tradition when it
    teaches the style, else the first Tradition that does, None when none does; ``vows``
    are the style's ``compatible_roles`` as ``VowLabel`` rows in name order (the sheet, unlike
    character creation, shows them, as the approved demo's screen 6 does).
    """

    id: int
    name: str
    description: str
    defense_style: str
    defense_style_display: str
    armor_share_tenths: int
    hit_stat_name: str | None
    weapon_kinds: list[GearKindLabel]
    armor_kinds: list[GearKindLabel]
    skill_name: str
    skill_value: int
    tradition_name: str | None
    vows: list[VowLabel]


class OwnSecretEntry(TypedDict):
    """One of the character's own secrets, as the sheet shows them to its own player (#5206).

    Shaped like a ``/api/secrets/known/`` row (``KnownSecretSerializer``) so the Secrets tab
    draws it, read in full: the owner knows their own secret's category and consequences.
    Built by ``world.secrets.own.own_secret_entry`` for the in-game sheet and the
    character-creation waiting sheet alike; on the waiting sheet ``id`` is below zero, since
    the Secret is made at approval.
    """

    id: int
    level: str
    content: str
    provenance: str
    found_at: str | None
    can_grieve: bool
    subject: str
    category: str
    consequences: str
    author: str
    anchored_to: list[dict[str, str]]


class ProfileTextField(models.TextChoices):
    """Prose fields covered by version history (#2631, widened to every prose field in #3988).

    Values are Profile attribute names — services setattr() by this value, so a
    new member must match its Profile field name exactly. The one exception is
    ``DESCRIPTION``, the physical description, which lives on the sheet that owns
    the profile (``CharacterSheet.additional_desc``); ``update_profile_text`` routes
    it there. Table update requests still offer only the one the player may ask
    to change (``PLAYER_REQUESTABLE_TEXT_FIELDS``).
    """

    BACKGROUND = "background", "Background"
    CONCEPT = "concept", "Concept"
    REAL_CONCEPT = "real_concept", "Real concept"
    QUOTE = "quote", "Quote"
    OBITUARY = "obituary", "Obituary"
    DESCRIPTION = "description", "Physical description"
    # The Glimpse (#4224): lives on the character's aura, versioned like the rest.
    GLIMPSE = "glimpse", "Glimpse"


#: The prose fields a player may ask to change through a table update request (#2631);
#: the rest are staff's to edit in place (#3988).
PLAYER_REQUESTABLE_TEXT_FIELDS: frozenset[str] = frozenset({ProfileTextField.BACKGROUND})


class EnemyKind(models.TextChoices):
    """Who wants the character to fail: one person, or a group (#3621)."""

    PERSON = "person", "A person"
    GROUP = "group", "A group"


class EnemyPowerTier(models.TextChoices):
    """A person's power on the Path ladder, with Quiescent for someone with no Gift (#3621).

    Mirrors ``classes.PathStage`` above Quiescent; kept as its own choice set so an enemy
    who is not a PC needs no Path row.
    """

    QUIESCENT = "quiescent", "Quiescent"
    PROSPECT = "prospect", "Prospect"
    POTENTIAL = "potential", "Potential"
    PUISSANT = "puissant", "Puissant"
    TRUE = "true", "True"
    GRAND = "grand", "Grand"


class EnemyDegree(models.TextChoices):
    """How badly the enemy wants it (#3621). Death is not a tier: ruined includes it."""

    ANNOYED = "annoyed", "They want you annoyed"
    THWARTED = "thwarted", "They want you thwarted"
    RUINED = "ruined", "They want you ruined"
    DESTROY = "destroy", "They will relentlessly try to destroy you"


class EnemyStatus(models.TextChoices):
    """Whether the enemy is linked to a real person or group the world can send (#3621)."""

    PLACED = "placed", "Placed"
    PENDING = "pending", "Pending staff placement"


class PosthumousJournalDisposition(models.TextChoices):
    """Author-controlled default for what happens to private journal entries after death (#3287).

    REVEAL is the default — the Arx I black-journal precedent (a private journal became the
    historical record once its author died). SEAL keeps everything private buried forever. A
    per-entry ``JournalEntry.posthumous_override`` (INHERIT/REVEAL/SEAL) can override this
    default for individual entries; INHERIT falls through to this field.
    """

    REVEAL = "reveal", "Reveal after death (default)"
    SEAL = "seal", "Seal forever"


class RetortConsent(models.TextChoices):
    """Who may Retort or Condemn this character's journal entries (#3941, ADR-0307).

    RIVALS (default): only a character with an active relationship on a negative-sign
    track, either direction. ANYONE: the writer has opened the door. Praise and Nominate
    are never gated by this.
    """

    RIVALS = "rivals", "Rivals only"
    ANYONE = "anyone", "Anyone"


class PlateInk(models.TextChoices):
    """The ground colour a character's sheet plate is printed in (#3898).

    The sheet reads as the reference sheet an artist makes for a character, and the
    plate behind the art is the one thing about it the player chooses. Four inks
    only: a wide palette would make the roster read as a set of unrelated pages,
    and the page below the plate stays on Arx paper whichever is picked (the CG
    ruling of 2026-09-03 — a realm is an ink, never a different page).

    Picked in account settings rather than on the sheet: the sheet describes the
    character, and its own chrome is never one of the character's fields.
    """

    EMBER = "ember", "Ember"
    VERDIGRIS = "verdigris", "Verdigris"
    ROSE = "rose", "Rose"
    NIGHT = "night", "Night"


class SheetVisibility(models.TextChoices):
    """Player-controlled visibility tier for a character-sheet section (#1271).

    Ordered openness: SELF (owner + staff only) → FRIENDS (also the owner's allow list) →
    PUBLIC (anyone). A viewer sees a section when their access level meets its tier.
    """

    SELF = "self", "Self & staff only"
    FRIENDS = "friends", "Friends / allow list"
    PUBLIC = "public", "Public"


# Openness rank for SheetVisibility — higher = more open. A viewer with access >= the
# section's required rank may see it. Kept here so the model default and the serializer
# resolver agree (#1271).
SHEET_VISIBILITY_RANK: dict[str, int] = {
    SheetVisibility.SELF: 2,
    SheetVisibility.FRIENDS: 1,
    SheetVisibility.PUBLIC: 0,
}


class Gender(models.TextChoices):
    """Gender choices for characters."""

    MALE = "male", "Male"
    FEMALE = "female", "Female"
    NON_BINARY = "non_binary", "Non-Binary"
    OTHER = "other", "Other"


class ActivityState(models.TextChoices):
    """OOC engagement state for a CharacterSheet (#671).

    Orthogonal to LifecycleState. Consumer systems treat any non-ACTIVE state
    as "Dormant" via CharacterSheet.is_dormant.
    """

    ACTIVE = "ACTIVE", "Active"
    HIATUS = "HIATUS", "Hiatus (player-declared)"
    INACTIVE = "INACTIVE", "Inactive (auto-inferred)"
    FROZEN = "FROZEN", "Frozen (OC swap, time-bounded)"


class ProfileBeginningsSource(models.TextChoices):
    """Why a character holds a Beginnings (#3775).

    ``CHARACTER_CREATION`` is where play began, written by the wizard once per
    character (the partial unique constraint on ``ProfileBeginnings`` enforces
    once). The others are origins a character came to know later, added by staff:
    a Sleeper remembering the homeland they were taken from, a reincarnation
    remembering a former life. The value ``character_creation`` is the spelling
    ``DistinctionOrigin`` and ``AcquisitionOrigin`` already use for the same fact.
    """

    CHARACTER_CREATION = "character_creation", "Where play began"
    RECOVERED_MEMORY = "recovered_memory", "A memory recovered"
    PAST_LIFE = "past_life", "A past life remembered"


class LifecycleState(models.TextChoices):
    """IC condition for a CharacterSheet (#671).

    Orthogonal to ActivityState. Consumer systems treat any non-ALIVE state
    as "Dormant" via CharacterSheet.is_dormant.
    """

    ALIVE = "ALIVE", "Alive"
    CAPTURED = "CAPTURED", "Captured"
    # Split from CAPTURED (#2728 §2). "Captured" means someone is holding them —
    # the captivity system drives it. "Unknown" means their whereabouts are
    # genuinely unknown in-world, which is a mystery investigation can resolve.
    # Smashing the two together made the state unusable for anyone searching.
    UNKNOWN = "UNKNOWN", "Whereabouts unknown"
    COMA = "COMA", "Coma"
    RETIRED = "RETIRED", "Retired"
    DEAD = "DEAD", "Dead"


class DecayTier(models.TextChoices):
    """Graduated inactivity vocabulary returned by CharacterSheet.decay_tier (#671).

    Computed from days-since-last-signal. Returned as a TextChoices value (string)
    so consumers can ``if sheet.decay_tier == DecayTier.LONG_INACTIVE`` without
    string-typo risk. Returns None when the character is still within the
    RECENT_INACTIVE-or-better window.
    """

    RECENT_INACTIVE = "RECENT_INACTIVE", "Recently inactive (14+ days)"
    # Named SHORT_INACTIVE, not INACTIVE (#2728 §3): a bare ``INACTIVE`` here
    # collides with ActivityState.INACTIVE, and the two mean different things —
    # this is a day-count tier, that is the flag a sweep sets.
    SHORT_INACTIVE = "SHORT_INACTIVE", "Short inactive (30+ days)"
    LONG_INACTIVE = "LONG_INACTIVE", "Long inactive (90+ days)"
    DORMANT = "DORMANT", "Dormant (365+ days)"


DECAY_TIER_THRESHOLDS_DAYS = {
    DecayTier.DORMANT: 365,
    DecayTier.LONG_INACTIVE: 90,
    DecayTier.SHORT_INACTIVE: 30,
    DecayTier.RECENT_INACTIVE: 14,
}
"""Tier → minimum days-since-signal. Walked in descending-threshold order so the
biggest matching tier wins. Tuneable; the values match the #671 spec."""


class StaffHeldDistinction(TypedDict):
    """A held distinction as staff edit mode edits it (#4221)."""

    id: int
    distinction: int
    name: str
    rank: int
    max_rank: int


class StaffMarking(TypedDict):
    id: int
    name: str
    body_region: str
    kind: str


class StaffOptionRow(TypedDict):
    """A row staff edit mode shows by id and name (#4226)."""

    id: int
    name: str


class StaffReputationRow(TypedDict):
    """An organization's opinion of the character (#4226)."""

    organization: int
    name: str
    value: int


class StaffTieDirection(models.TextChoices):
    """Which side of a tie staff edit (#4229): this character's, or the other's."""

    TOWARD = "toward", "This character toward the other"
    FROM = "from", "The other toward this character"


class StaffPersonaRow(TypedDict):
    """A face of the character other than their own, with its cover bio (#4229)."""

    id: int
    name: str
    persona_type: str
    guise: dict[str, str]


class StaffTitleRow(TypedDict):
    """A title one of the character's faces holds (#4229)."""

    id: int
    name: str
    persona: int
    persona_name: str


class StaffTieLabelRow(TypedDict):
    """One open label on a side (#4229); ``waiting`` is staff-seeded, not yet bound."""

    id: int
    type: int
    name: str
    awareness: str
    waiting: bool


class StaffTieSideRow(TypedDict):
    """One side of a tie: its claimed tier, summary and open labels (#4229)."""

    id: int
    tier: int
    summary: str
    labels: list[StaffTieLabelRow]


class StaffTieRow(TypedDict):
    """A tie between this character and another, both sides (#4229)."""

    other: int
    other_name: str
    toward: StaffTieSideRow | None
    back: StaffTieSideRow | None


class StaffCovenantRoleRow(TypedDict):
    """An active covenant membership (#4229)."""

    id: int
    covenant: int
    covenant_name: str
    role: int
    role_name: str
    rank: int
    rank_name: str
    standing: str
    engaged: bool
    is_secondary: bool


class StaffMentorBondRow(TypedDict):
    """An active mentor bond (#4229); ``as_mentor`` says which party this character is,
    ``warning`` why the pair breaks the level band, if it does (staff may bond it anyway)."""

    id: int
    covenant_name: str
    other_name: str
    as_mentor: bool
    warning: str


class StaffEditRows(TypedDict):
    """The CG rows a sheet holds, by id, for staff edit mode's editors (#4221).

    ``stats`` is the stored value by trait id; ``form`` is option id by form trait id.
    """

    stats: dict[int, int]
    skills: dict[int, int]
    specializations: dict[int, int]
    distinctions: list[StaffHeldDistinction]
    form: dict[int, int]
    markings: list[StaffMarking]
    beginnings: int | None
    path: int | None
    class_level: int | None
    public_being: int | None
    secret_being: int | None
    has_vitals: bool
    # #4224 — Grant magic is offered to a giftless sheet; the Glimpse needs an aura.
    has_gift: bool
    has_aura: bool
    # #4226 — kinship, estate and reputation, for piece D's editors.
    kin_node: StaffOptionRow | None
    residences: list[StaffOptionRow]
    properties: list[StaffOptionRow]
    reputations: list[StaffReputationRow]
    # #4229 — group fit: faces, titles, ties, covenant roles and mentor bonds.
    personas: list[StaffPersonaRow]
    titles: list[StaffTitleRow]
    noble_titles: list[StaffOptionRow]
    ties: list[StaffTieRow]
    covenant_roles: list[StaffCovenantRoleRow]
    mentor_bonds: list[StaffMentorBondRow]


class StaffEditFields(TypedDict):
    """What staff edit mode edits, as stored (#3988); in the payload for staff only.

    The rest of the payload is shaped for the viewer (the presented face's bio, a
    height band, pronoun strings); edit mode needs the true values behind them,
    including the ones no reader is shown (the real concept, the obituary, the
    exact height and weight, the social rank). ``prose`` maps each
    ``ProfileTextField`` value to the true profile's current text.
    """

    prose: dict[str, str]
    name: str
    ic_birth_year: int | None
    true_height_inches: int | None
    weight_pounds: int | None
    vocation: str
    social_rank: int
    build: int | None
    gender: int | None
    pronouns: int | None
    species: int | None
    heritage: int | None
    origin_realm: int | None
    family: int | None
    tarot_card: int | None
    tarot_reversed: bool
    # #4221 — the CG rows behind the sheet, for the row editors.
    rows: StaffEditRows
