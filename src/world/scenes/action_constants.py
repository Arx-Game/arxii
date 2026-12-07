"""Constants for scene action requests."""

from django.db import models

#: The longest aim a player may write on an action ("into leaving with her", #5381).
ACTION_AIM_MAX_LENGTH = 120


class ActionRequestStatus(models.TextChoices):
    """Status of a scene action request."""

    PENDING = "pending", "Pending"
    ACCEPTED = "accepted", "Accepted"
    DENIED = "denied", "Denied"
    RESOLVED = "resolved", "Resolved"
    EXPIRED = "expired", "Expired"


class DifficultyChoice(models.TextChoices):
    """Difficulty level for scene action checks."""

    TRIVIAL = "trivial", "Trivial"
    EASY = "easy", "Easy"
    NORMAL = "normal", "Normal"
    HARD = "hard", "Hard"
    DAUNTING = "daunting", "Daunting"
    HARROWING = "harrowing", "Harrowing"


class ConsentDecision(models.TextChoices):
    """Player consent decision for an action targeting them."""

    ACCEPT = "accept", "Accept"
    DENY = "deny", "Deny"


class ActionDelivery(models.TextChoices):
    """Audience routing for a scene action's result echo (#903).

    NOT a fork of InteractionMode: delivery is a routing strategy that maps
    onto (mode, receivers, place) at interaction-creation time. TABLE_TALK
    has no mode of its own — it is place-scoping. MUTTER (#905) is the
    partial echo: receivers get the full text, the room gets a random-word
    fragment (two interactions — the fragment is public BECAUSE it is what
    the room heard). EMIT (pemit GM surface) lives on the staff action.
    """

    POSE = "pose", "Pose (whole room)"
    WHISPER = "whisper", "Whisper (target only)"
    TABLE_TALK = "table_talk", "Table talk (your place)"
    MUTTER = "mutter", "Mutter (partial echo)"


#: The rank gap each GM word stands for (#5373): how many ranks the check sits below (positive)
#: or above (negative) the level it is measured from. A positive gap is an easier check.
GM_WORD_RANK_GAPS: dict[str, int] = {
    DifficultyChoice.TRIVIAL: 5,
    DifficultyChoice.EASY: 3,
    DifficultyChoice.NORMAL: 1,
    DifficultyChoice.HARD: -1,
    DifficultyChoice.DAUNTING: -3,
    DifficultyChoice.HARROWING: -5,
}

#: Points one band-sized shift is worth (#2865): standoff regard and drives, standoff terms,
#: and an NPC pressing a player character. A literal since #5405 removed the fixed point table
#: it was derived from. A difficulty word is not turned into points here:
#: ``world.checks.gm_words.gm_word_difficulty`` does that from a level.
DIFFICULTY_BAND_STEP: int = 15

#: One band as a GM shift on a placed challenge (#5093), in tenths of one level's width. A
#: database constraint on ``ChallengeInstance`` holds this value, so a change needs a migration.
DIFFICULTY_BAND_SHIFT_TENTHS: int = 30

#: The top authored level a placed challenge may be shifted up to (#5093).
MAX_CHALLENGE_LEVEL: int = 30


class CastPullTier(models.IntegerChoices):
    """Paid pull tiers declarable alongside a standalone cast (#854)."""

    TIER_1 = 1, "Tier 1"
    TIER_2 = 2, "Tier 2"
    TIER_3 = 3, "Tier 3"


CAST_ACTION_KEY = "cast"  # sentinel marking a standalone cast request

# Base social-fatigue cost charged to a defender who actively resists a social action.
# The actual cost is scaled by the resist_effort multiplier in apply_fatigue — tunable.
RESIST_FATIGUE_BASE = 1

# Authored difficulty bands keyed by technique intensity ceiling. Single source
# of truth (no inline magic numbers in logic). Raw points on the check ladder, not
# a level and a word: what a cast touches belongs to #5424.
CAST_DIFFICULTY_BANDS: tuple[tuple[int, int], ...] = (
    (2, 15),
    (4, 30),
    (6, 45),
    (8, 60),
    (9999, 75),
)


class BoonKind(models.TextChoices):
    """What a Boon asks for (#2540). All five kinds fulfill (see boon_services.py)."""

    MONEY = "money", "Money"
    HELD_ITEM = "held_item", "A held item"  # a named item the target currently carries
    VAULT_ITEM = "vault_item", "A vault item"  # from the org vault, via its audited withdraw
    DEED = "deed", "A deed"  # do a thing — RP, no mechanical transfer
    MATERIAL = "material", "Material"  # a bulk material bucket (#2540 slice 3)


class BoonSumTier(models.TextChoices):
    """How big a MONEY boon is *to the target* (#2540 ruling 2026-07-20).

    Money asks never name raw coppers — the asker picks a relative sum and the
    concrete value derives from the target's purse at ask time (displayed to the
    asker; the OOC reveal is accepted). Kills the purse-probe vector at the root:
    there is no arbitrary amount to binary-search with.
    """

    MINOR = "minor", "A minor sum"
    FAIR = "fair", "A fair sum"
    GREAT = "great", "A great sum"
