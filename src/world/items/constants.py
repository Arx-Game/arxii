"""Constants and TextChoices for the items app."""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING

from django.db import models

if TYPE_CHECKING:
    from world.mechanics.models import ModifierTarget


class BodyRegion(models.TextChoices):
    """Body regions where equipment can be worn."""

    HEAD = "head", "Head"
    FACE = "face", "Face"
    NECK = "neck", "Neck"
    SHOULDERS = "shoulders", "Shoulders"
    TORSO = "torso", "Torso"
    BACK = "back", "Back"
    WAIST = "waist", "Waist"
    LEFT_ARM = "left_arm", "Left Arm"
    RIGHT_ARM = "right_arm", "Right Arm"
    LEFT_HAND = "left_hand", "Left Hand"
    RIGHT_HAND = "right_hand", "Right Hand"
    LEFT_LEG = "left_leg", "Left Leg"
    RIGHT_LEG = "right_leg", "Right Leg"
    FEET = "feet", "Feet"
    LEFT_FINGER = "left_finger", "Left Finger"
    RIGHT_FINGER = "right_finger", "Right Finger"
    LEFT_EAR = "left_ear", "Left Ear"
    RIGHT_EAR = "right_ear", "Right Ear"


class EquipmentLayer(models.TextChoices):
    """Depth layers for equipment at a body region (low to high)."""

    SKIN = "skin", "Skin"
    UNDER = "under", "Under"
    BASE = "base", "Base"
    OVER = "over", "Over"
    OUTER = "outer", "Outer"
    ACCESSORY = "accessory", "Accessory"


class OwnershipEventType(models.TextChoices):
    """Types of ownership transitions tracked in the ledger."""

    CREATED = "created", "Created"
    GIVEN = "given", "Given"
    STOLEN = "stolen", "Stolen"
    TRANSFERRED = "transferred", "Transferred"
    INHERITED = "inherited", "Inherited"  # estate settlement moved it to an heir (#1985)
    ACTIVATED = "activated", "Activated"  # consumable used (e.g. permit redeemed)
    CONSUMED = "consumed", "Consumed"  # item destroyed by use (e.g. permit absorbed into project)
    RECOVERED = "recovered", "Recovered"  # reclamation returned it to the wronged (#2368)


class MeaningSignalKind(models.TextChoices):
    """One fact that makes an item matter to the character holding it (#4500, #4462).

    The signals (carried, gift, heirloom, own work, made by a tie, and the commission
    loop's designed by you, made for, made from and shown, #4512, resonance fed, #4520, and
    trophy, keepsake, keepsake match and requested, #4530) are read from records the game
    already keeps. ``OfferingSignal.kind`` snapshots them when an item is given up. Nothing
    here reads a price, fee or material cost; the one exception is the requested-item value
    ceiling, which only keeps a request cheap and never adds a point.
    """

    CARRIED = "carried", "Carried"
    GIFT = "gift", "Gift"
    HEIRLOOM = "heirloom", "Heirloom"
    OWN_WORK = "own_work", "Own work"
    MADE_BY_TIE = "made_by_tie", "Made by a tie"
    DESIGNED = "designed", "Designed by you"
    MADE_FOR = "made_for", "Made for"
    MADE_FROM = "made_from", "Made from"
    SHOWN = "shown", "Shown"
    RESONANCE_FED = "resonance_fed", "Resonance fed"
    TROPHY = "trophy", "Trophy"
    KEEPSAKE = "keepsake", "Keepsake"
    KEEPSAKE_MATCH = "keepsake_match", "Keepsake match"
    REQUESTED = "requested", "Requested"


class KeepsakeSubject(models.TextChoices):
    """What a player declares an item stands for (#4530, #4462 section 6.4).

    Each kind has one matching field on ``Keepsake``. The game scores the subject, never
    the player's words: a tie by its claimed tier, a deed by its legend, and a being,
    an organization, a person or a place by a flat point.
    """

    TIE = "tie", "A tie"
    DEED = "deed", "One of my deeds"
    BEING = "being", "A being"
    ORGANIZATION = "organization", "An organization"
    PERSON = "person", "A person"
    PLACE = "place", "A place"


# Ownership events that represent the item changing hands — the lore-relevant
# provenance the soft-delete cleanup must never destroy (#1025). Deliberately
# excludes CREATED (origin) and ACTIVATED/CONSUMED (every consumed item has
# these, so counting them would make the purge a no-op).
# Worn-item prestige coefficients (#2878, PLACEHOLDER tuning): a piece adds
# (value × quality multiplier) ÷ divisor + weight × Σ accent rungs + legend
# to the wearer's denormalized prestige_from_items on the equip recompute.
PRESTIGE_VALUE_DIVISOR = 100
ACCENT_PRESTIGE_WEIGHT = 5

PROVENANCE_EVENT_TYPES = frozenset(
    {
        OwnershipEventType.GIVEN,
        OwnershipEventType.STOLEN,
        OwnershipEventType.TRANSFERRED,
        OwnershipEventType.INHERITED,
        OwnershipEventType.RECOVERED,
    }
)


class RecycleRequestStatus(models.TextChoices):
    """Lifecycle of a GM sign-off request to recycle a story-significant item (#2886)."""

    PENDING = "pending", "Pending"
    APPROVED = "approved", "Approved"
    DENIED = "denied", "Denied"


#: Fraction of a crafted item's recipe material quantities returned on recycle
#: (#2886). PLACEHOLDER tuning.
SALVAGE_FRACTION = 0.5


class ContainerAccessPolicy(models.TextChoices):
    """Who may take items out of a container (#1909). Steal bypasses with consequences."""

    OPEN = "open", "Open"
    FRIENDS = "friends", "Friends"
    OWNER_ONLY = "owner_only", "Owner Only"


class StyleAudacity(models.IntegerChoices):
    """How daring a ``Style`` vocabulary word reads (#2029).

    Ordinal tier — not a display-only label. ``AudacityTuning.multiplier_for``
    (``world/items/services/styles.py``) reads the ordinal to look up a
    staff-tunable reward multiplier consumed by both the passive motif-coherence
    bonus (``_compute_motif_coherence_bonus``) and peer style-presentation
    endorsements (``create_style_presentation_endorsement``) — daring styles are
    mechanically, not just narratively, rewarded.
    """

    UNDERSTATED = 1, "Understated"
    EXPRESSIVE = 2, "Expressive"
    BOLD = 3, "Bold"
    OUTRAGEOUS = 4, "Outrageous"


class WearFamily(models.TextChoices):
    """The broad wearable family a Silhouette belongs to (#2907).

    Coarser than ``BodyRegion`` — this is fashion vocabulary, not equip
    plumbing: a crafter-picked silhouette must belong to the same family as
    the template's authored one, and the family selects the prose noun used
    when describing the form ("cut" for garments, "setting" for jewelry,
    "silhouette" otherwise — Apostate's ruling, 2026-08-03).
    """

    FOOTWEAR = "footwear", "Footwear"
    LEGWEAR = "legwear", "Legwear"
    TORSO_GARMENT = "torso_garment", "Torso Garment"
    FULL_GARMENT = "full_garment", "Full Garment"
    OUTERWEAR = "outerwear", "Outerwear"
    HEADWEAR = "headwear", "Headwear"
    HANDWEAR = "handwear", "Handwear"
    JEWELRY = "jewelry", "Jewelry"
    ACCESSORY = "accessory", "Accessory"


# Wear families whose form is described as a "cut" in prose (garments).
_CUT_FAMILIES = {
    WearFamily.LEGWEAR,
    WearFamily.TORSO_GARMENT,
    WearFamily.FULL_GARMENT,
    WearFamily.OUTERWEAR,
}

# Prose nouns for a piece's form, by wear family (#2907).
PROSE_NOUN_CUT = "cut"
PROSE_NOUN_SETTING = "setting"
PROSE_NOUN_SILHOUETTE = "silhouette"


def silhouette_prose_noun(family: str) -> str:
    """The in-prose noun for a silhouette of this family (#2907).

    Garments speak of their "cut", jewelry of its "setting", everything else
    of its "silhouette". The model name stays Silhouette everywhere in code —
    "cut" is reserved for gem cuts when the gem economy lands.
    """
    if family in _CUT_FAMILIES:
        return PROSE_NOUN_CUT
    if family == WearFamily.JEWELRY:
        return PROSE_NOUN_SETTING
    return PROSE_NOUN_SILHOUETTE


class ShowcaseMode(models.TextChoices):
    """What a showcasing character is highlighting (#2907).

    ENSEMBLE: the whole outfit is the statement — acclaim lands on the Outfit
    (pushing the outfit's Style vogue). PIECE: one item is the statement —
    heavy acclaim on that item (pushing its Style AND Silhouette).
    """

    ENSEMBLE = "ensemble", "Ensemble"
    PIECE = "piece", "Piece"


# --- Cachet + weekly showcase settlement (#2907; PLACEHOLDER tuning) ---------
# Cachet is REQUIRED to gain prestige from showcasing; it auto-spends when the
# character makes an entrance in an outfit or showing a chosen piece. Cost
# scales with the venue: a random scene stakes 1; a proper event stakes more
# (an authored per-event degree ladder is an open design question — flat
# event cost is the v1 guess).
SHOWCASE_STAKE_SCENE = 1
SHOWCASE_STAKE_EVENT = 10
CACHET_STARTING_BALANCE = 3
# Given back each week to a wallet that holds less than the starting balance.
CACHET_WEEKLY_RESTORED = 1
# Settlement ladder (Apostate's spec numbers, verbatim): a good roll refunds
# the stake; real player engagement pays +1; overwhelming engagement +1 more.
SETTLEMENT_ENGAGEMENT_BONUS = 1
SETTLEMENT_OVERWHELMING_THRESHOLD = 3
SETTLEMENT_MAX_PAYOUT_SCENE = 3
# Vogue momentum gained by the statement's style/silhouette per settled payout
# point, and the weekly decay multiplier (seasonal-slow — mirrors the facet
# momentum pattern; guess flagged on #2907).
VOGUE_PUSH_PER_PAYOUT = 1
# --- Outfit acclaim (#6160) ---------------------------------------------------
# What acclaim adds to every accent on the outfit, highest step first (ApostateCD's numbers).
OUTFIT_ACCENT_BONUS_STEPS = ((200, 5), (100, 4), (45, 3), (15, 2), (5, 1))
# Prestige for each point of acclaim while the outfit is worn. PLACEHOLDER tuning.
OUTFIT_ACCLAIM_PRESTIGE = 2
VOGUE_WEEKLY_DECAY = 0.85


class StyleEra(models.TextChoices):
    """When a Style's fashion language comes from (#2907).

    CURRENT styles circulate in living regional cultures; ANCIENT ones are
    dead languages — not in any starting knowledge, rediscovered through
    investigation (Arx holds a wide spread of them).
    """

    CURRENT = "current", "Current"
    ANCIENT = "ancient", "Ancient"


class GearArchetype(models.TextChoices):
    """Gear categorization for covenant role compatibility.

    Final list TBD via playtest; this is the starting set per Spec D §4.1.
    """

    LIGHT_ARMOR = "light_armor", "Light Armor"
    MEDIUM_ARMOR = "medium_armor", "Medium Armor"
    HEAVY_ARMOR = "heavy_armor", "Heavy Armor"
    ROBE = "robe", "Robe"
    # Daggers, knives and other light blades, apart from a longsword (#5961).
    MELEE_SMALL = "melee_small", "Small Melee"
    MELEE_ONE_HAND = "melee_one_hand", "One-Handed Melee"
    MELEE_TWO_HAND = "melee_two_hand", "Two-Handed Melee"
    RANGED = "ranged", "Ranged"
    THROWN = "thrown", "Thrown"
    SHIELD = "shield", "Shield"
    LANCE = "lance", "Lance"
    # Fists, wraps and natural weapons (#4858). Bare hands are the Unarmed weapon with the
    # lowest damage and need no item.
    UNARMED = "unarmed", "Unarmed"
    JEWELRY = "jewelry", "Jewelry"
    CLOTHING = "clothing", "Clothing"
    OTHER = "other", "Other"


# Archetype groupings for combat-stat gating (issue #508). SHIELD appears in
# both: a shield can soak and (rarely) bash. LANCE (#1843) is a mounted-combat
# weapon archetype: off-mount attacks take LANCE_UNMOUNTED_PENALTY. UNARMED (#4858) is
# the Strike's Unarmed kind: wraps, gauntlets and natural weapons.
WEAPON_ARCHETYPES = frozenset(
    {
        GearArchetype.MELEE_SMALL,
        GearArchetype.MELEE_ONE_HAND,
        GearArchetype.MELEE_TWO_HAND,
        GearArchetype.RANGED,
        GearArchetype.THROWN,
        GearArchetype.SHIELD,
        GearArchetype.LANCE,
        GearArchetype.UNARMED,
    }
)
ARMOR_ARCHETYPES = frozenset(
    {
        GearArchetype.LIGHT_ARMOR,
        GearArchetype.MEDIUM_ARMOR,
        GearArchetype.HEAVY_ARMOR,
        GearArchetype.ROBE,
        GearArchetype.SHIELD,
    }
)

# Item template families (#5041): each family has its own admin authoring page that
# offers only these gear archetypes, in declaration order. Shield counts as both weapon
# and armor, so it is a family of its own; Other stays on the all-kinds page only.
WEAPON_TEMPLATE_KINDS: tuple[GearArchetype, ...] = tuple(
    kind for kind in GearArchetype if kind in WEAPON_ARCHETYPES and kind not in ARMOR_ARCHETYPES
)
ARMOR_TEMPLATE_KINDS: tuple[GearArchetype, ...] = tuple(
    kind for kind in GearArchetype if kind in ARMOR_ARCHETYPES and kind not in WEAPON_ARCHETYPES
)
SHIELD_TEMPLATE_KINDS: tuple[GearArchetype, ...] = (GearArchetype.SHIELD,)
WORN_TEMPLATE_KINDS: tuple[GearArchetype, ...] = (
    GearArchetype.CLOTHING,
    GearArchetype.JEWELRY,
)


# Base points contributed per worn in-vogue facet match, before quality and
# the FashionStyleBonus.weight multiplier are applied (Outfits Phase B, #513).
FASHION_MATCH_BASE = 1


# Fashion presentation (#514). The CheckType and ModifierTarget are authored
# rows fetched by name (no slug fields, no data migration); tests author them
# via factories. The endorsement weight is deliberately large so peer judging
# dominates the graded check floor.
# Combat stat ModifierTarget names (#985). Used by item_mundane_stat_for_target
# to identify which stat an equipped item contributes to.
WEAPON_DAMAGE_TARGET_NAME = "weapon_damage"
ARMOR_SOAK_TARGET_NAME = "armor_soak"

FASHION_PRESENTATION_CHECK_TYPE_NAME = "Fashion Presentation"
FASHION_PRESENTATION_MODIFIER_TARGET_NAME = "Fashion Presentation"
FASHION_PRESENTATION_ENDORSEMENT_WEIGHT = 5  # peer endorsements dominate acclaim
# Tenths of a level's width each in-vogue facet adds to a presentation (#5405).
FASHION_PRESENTATION_TENTHS_PER_FACET = 1


# Vogue momentum (#514)
FASHION_VOGUE_MOMENTUM_STEP = 1  # momentum added to each worn facet per peer judgment
FASHION_VOGUE_DECAY_FLAT = 1  # flat momentum lost per decay tick
FASHION_VOGUE_DECAY_RATE = 0.05  # proportional momentum lost per decay tick (floored at 0)


# Seasonal trendsetter ceremony (#514)
FASHION_TREND_FACET_COUNT = 3  # how many top facets define the new vogue
FASHION_LIVING_STYLE_NAME_TEMPLATE = "{society} - Current Vogue"
FASHION_SEASON_INTERVAL = timedelta(days=30)  # seasonal ceremony cadence (real time)
FASHION_VOGUE_DECAY_INTERVAL = timedelta(hours=8)  # momentum decay cadence (matches renown decay)


def get_fashion_modifier_target() -> ModifierTarget:
    """Return the authored ``ModifierTarget`` for fashion presentation.

    Fetched by name from the mechanics registry. Raises
    ``ModifierTarget.DoesNotExist`` if the row has not been authored — that is
    a loud configuration error, not a silent fallback.
    """
    from world.mechanics.models import ModifierTarget  # noqa: PLC0415

    return ModifierTarget.objects.get(name=FASHION_PRESENTATION_MODIFIER_TARGET_NAME)


# --- Theft reclamation (#2368) — PLACEHOLDER magnitudes ---
TRACE_CHECK_TYPE_NAME = "Provenance Tracing"
TRACE_BOTCH_LEVEL = -2
TRACE_CHILL_HOURS = 24
RECEIVING_STOLEN_CRIME_SLUG = "receiving-stolen-goods"
RECEIVING_STOLEN_CRIME_SCALE = 2


class ClaimOrigin(models.TextChoices):
    VICTIM_REPORT = "victim_report", "Victim Report"
    ESTATE_SETTLEMENT = "estate_settlement", "Estate Settlement"


class ClaimStatus(models.TextChoices):
    OPEN = "open", "Open"
    RECOVERED_LAWFUL = "recovered_lawful", "Recovered (Lawful)"
    RECOVERED_TAKEN = "recovered_taken", "Recovered (Taken Back)"
    RELEASED = "released", "Released"


class OrgVaultEventKind(models.TextChoices):
    """Org-vault audit event kinds (#2540 Layer 4)."""

    DEPOSIT = "deposit", "Deposit"
    WITHDRAW = "withdraw", "Withdraw"


class VaultTransitResolution(models.TextChoices):
    """How an in-transit collection item resolved (#2540 gems return leg)."""

    DEPOSITED = "deposited", "Deposited"
    KEPT = "kept", "Kept"  # embezzled — consent-double-gated; staff-side record only


class MaterialSourceKind(models.TextChoices):
    """How a ``HoldingMaterialSource`` produces value (#2540 slice 2).

    A gem mine rolls rare finds (individuated stones) alongside flat common bulk
    value; every other bulk yield (farms, quarries, etc.) produces flat value only.
    """

    BULK = "bulk", "Bulk Yield"
    GEM_MINE = "gem_mine", "Gem Mine"


# Common-bulk value produced per point of quality per weekly cycle for a BULK
# ``HoldingMaterialSource`` (#2540 slice 2). PLACEHOLDER magnitude, admin/caller-tunable
# — mirrors ``COMMON_VALUE_PER_QUALITY`` (`world.items.gems.constants`), the GEM_MINE
# analogue.
BULK_YIELD_PER_QUALITY = 100


# The default per-category asking price for an org's material stock (#696 gap 6).
# PLACEHOLDER magnitude: the fixed ``MATERIAL_SALE_RATE_PCT`` (40%,
# ``world.items.market.services``) the auto-sell used before the asking price
# existed becomes this default, so a house that never sets a price liquidates
# exactly as before.
DEFAULT_ASKING_PRICE_PCT = 40

# Upper bound for ``set_asking_price`` (#696 gap 6). PLACEHOLDER: 100% means "sell
# at full material value"; no premium-above-value pricing until a demand curve
# exists to justify one.
MAX_ASKING_PRICE_PCT = 100


class OrgMaterialLedgerKind(models.TextChoices):
    """Kinds of ``OrgMaterialLedgerEntry`` audit rows (#696 gap 6)."""

    GRANT = "grant", "Grant"
    SALE = "sale", "Sale"


#: The ``SocialConsentCategory.key`` the makeover gate reads (#2632, #4187). The row is
#: the setting: seeded, and named by the staff dashboard's required-content sentinel.
MAKEOVER_CONSENT_CATEGORY_KEY = "makeover"


class MakeoverRemember(models.TextChoices):
    """The one-motion shortcut on a makeover answer (#4187).

    ``ALWAYS`` whitelists the stylist for the makeover category (no more asks);
    ``NEVER`` blacklists them (always refused, never told).
    """

    ALWAYS = "always", "Always let them"
    NEVER = "never", "Never from them"


# ---------------------------------------------------------------------------
# The yearly Fashion Review (#6166)
# ---------------------------------------------------------------------------

#: The check a vote rolls: Persuasion, with Propaganda for those who have it.
FASHION_REVIEW_CHECK_TYPE_NAME = "Fashion Review"
#: What a nomination costs, and what a vote costs. It leaves the game.
FASHION_REVIEW_FEE_GOLD = 100
FASHION_REVIEW_NOMINATION_MONTH = 11
FASHION_REVIEW_VOTING_MONTH = 12
#: A donation adds 1 to the roll for each full step, up to the limit.
FASHION_REVIEW_DONATION_STEP_GOLD = 500
FASHION_REVIEW_MAX_DONATION_BONUS = 100
#: The level a vote rolls against, by the voter's standing (0 to 3).
FASHION_REVIEW_TARGET_LEVEL_BY_STANDING = (7, 4, 3, 2)
#: Acclaim for a success, a critical, a spectacular and an inhuman one.
FASHION_REVIEW_ACCLAIM_BY_TIER = (1, 2, 4, 10)
#: At the count, first place gains this much more and the other places gain less.
FASHION_REVIEW_FIRST_PLACE_AWARD = 2
FASHION_REVIEW_PLACE_AWARD = 1
FASHION_REVIEW_PLACES = 10
