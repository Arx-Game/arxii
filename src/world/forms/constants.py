"""Forms-app-owned constants: check-type names and body-marking choices.

Check names mirror the sibling-app convention (``secrets.constants.GOSSIP_CHECK_TYPE_NAME``,
``items.constants.FASHION_PRESENTATION_CHECK_TYPE_NAME``): the app that owns a check's
domain owns the ``CheckType`` name constant, imported by its seed + its service module.
"""

from django.db import models

# The "recognize the person under the mask" check (#1107 slice 5) — intellect + Investigation.
# Seeded in ``world.seeds.investigation_checks.ensure_identification_check``. Deliberately NOT
# the "Search" CheckType (perception + Investigation, #1705) — wrong stat pairing per Apostate's
# 2026-07-03 ruling.
IDENTIFICATION_CHECK_TYPE_NAME = "Identification"

# What a details box line reads when the face never filled it in (#5403).
UNKNOWN_VALUE = "???"

# The pronouns of a persona or kit that names none (#5403, call 72): subject, object,
# possessive, as CharacterSheet's own pronoun columns default.
DEFAULT_PRONOUNS = ("they", "them", "their")

# The form traits every details box lists after Height, as (FormTrait.name, line label).
BOX_TRAIT_LABELS = (("eye_color", "Eyes"), ("hair_color", "Hair"), ("skin_tone", "Skin"))


class BoxField(models.TextChoices):
    """The details box lines that are not form traits. The value is the line's detail key."""

    SPECIES = "species", "Species"
    GENDER = "gender", "Gender"
    AGE = "age", "Age"
    HEIGHT = "height", "Height"


class ColorShade(models.TextChoices):
    """How a color sits beside the listed color it is named for (#5611).

    The label is the word a player reads after the color's name: "Auburn, deep". A color
    with no shade is the listed color as it is.
    """

    PALE = "pale", "pale"
    LIGHT = "light", "light"
    DEEP = "deep", "deep"
    DARK = "dark", "dark"


class ColorPattern(models.TextChoices):
    """Where the second color of a feature sits (#5611).

    A feature with a pattern has two natural colors: the base and the second. The label
    is the choice a player reads in character creation. The words each pattern gives a
    feature are written in ``world.forms.colors.coloring_words``.
    """

    STREAKS = "streaks", "Streaks"
    TIPS = "tips", "Tips"
    ROOTS = "roots", "Roots"
    TWO_TONE = "two_tone", "Two-tone"
    EACH_EYE = "each_eye", "Heterochromatic Irises"
    RING = "ring", "Colored Pupil Rings"
    FLECKS = "flecks", "Colored Flecks"


# The patterns each feature offers (#5611), by ``FormTrait.name``, and the name of the
# choice that is no pattern. A feature that is not listed takes one color. Each pattern
# names the place of the base color and the place of the second, which the page prints
# above each row of swatches. Skin tone has no pattern: freckles and the like are markings.
COLOR_PATTERNS_BY_TRAIT: dict[str, tuple[str, tuple[tuple[ColorPattern, str, str], ...]]] = {
    "hair_color": (
        "Single Colored",
        (
            (ColorPattern.STREAKS, "Hair", "Streaks"),
            (ColorPattern.TIPS, "Hair", "Tips"),
            (ColorPattern.ROOTS, "Hair", "Roots"),
            (ColorPattern.TWO_TONE, "Top", "Underneath"),
        ),
    ),
    "eye_color": (
        "Standard Eyes",
        (
            (ColorPattern.EACH_EYE, "Left eye", "Right eye"),
            (ColorPattern.RING, "Eye", "Ring"),
            (ColorPattern.FLECKS, "Eye", "Flecks"),
        ),
    ),
}

# The features the page and the sheet draw as an eye, with a pupil (#5611), by
# ``FormTrait.name``.
EYE_TRAIT_NAMES: frozenset[str] = frozenset({"eye_color"})

# The gray text the description box of an Uncanny color shows while it is empty
# (#5611, owner wording 2026-12-21), by
# ``FormTrait.name``, and the one any other color feature shows.
COLOR_DESCRIBE_HINTS: dict[str, str] = {
    "hair_color": "Hair color:",
    "eye_color": "Eye Color:",
    "skin_tone": "Skin Tone:",
}
COLOR_DESCRIBE_HINT_DEFAULT = "Coloring:"

# The longest description a player may give one color ("sea-glass").
COLOR_DESCRIPTION_MAX_LENGTH = 60

# A color as it is stored and sent: ``#rrggbb``.
HEX_COLOR_PATTERN = r"^#[0-9a-fA-F]{6}$"

# The name of a color's own shade among its five, on the Customize panel's buttons.
# Pressing it prints the color with no shade word: "Auburn".
COLOR_UNSHADED_LABEL = "Neutral (unshaded)"


class ColorBand(models.TextChoices):
    """The sixteen words that name a color close to no listed color (#5611).

    Worked out from the color itself (``world.forms.colors.band_of``); staff author
    none of them. The value is the word a player reads.
    """

    BLACK = "Black", "Black"
    GRAY = "Gray", "Gray"
    WHITE = "White", "White"
    RED = "Red", "Red"
    AUBURN = "Auburn", "Auburn"
    PINK = "Pink", "Pink"
    BROWN = "Brown", "Brown"
    COPPER = "Copper", "Copper"
    BLONDE = "Blonde", "Blonde"
    HAZEL = "Hazel", "Hazel"
    AMBER = "Amber", "Amber"
    GREEN = "Green", "Green"
    TEAL = "Teal", "Teal"
    BLUE = "Blue", "Blue"
    VIOLET = "Violet", "Violet"
    MAGENTA = "Magenta", "Magenta"


class TransformationCause(models.TextChoices):
    """Why a transformation happened, passed to ``trigger_transformation`` (#5347).

    The voluntary causes are her own choice; choosing to become her dark self pays what the
    self's ``assumption_act`` names. A change forced on her (the moon, a flow's reaction)
    never pays.
    """

    COMMAND = "command", "Command"
    TECHNIQUE = "technique", "Technique"
    AUDERE = "audere", "Audere"
    MOON = "moon", "Moon"
    TRIGGER = "trigger", "Flow trigger"


#: The causes that are her own choice, so the transformation pays its assumption act.
VOLUNTARY_TRANSFORMATION_CAUSES: frozenset[str] = frozenset(
    {
        TransformationCause.COMMAND,
        TransformationCause.TECHNIQUE,
        TransformationCause.AUDERE,
    }
)


class MarkingKind(models.TextChoices):
    """Body-marking varieties (#2985).

    RUNE = magical inscription (resonance-touched, not mundane craft) — Apostate's
    2026-08-05 ruling replacing RITUAL_MARK: a ritual brand is a BRAND, a
    ceremonial tattoo a TATTOO; the distinguishing axis is magic.
    """

    TATTOO = "tattoo", "Tattoo"
    SCAR = "scar", "Scar"
    BRAND = "brand", "Brand"
    BIRTHMARK = "birthmark", "Birthmark"
    RUNE = "rune", "Rune"


class StrikingQuality(models.TextChoices):
    """The three qualities a striking feature can have (#5283).

    Each value is the name of the ``ModifierTarget`` the quality adds to, and each label
    is the word a player reads (owner ruling 2026-11-22: "We just go with descriptive
    adjectives there- alluring, menacing, majestic"). A striking feature is stored as a
    ``CharacterModifier`` on that target, so nothing is authored to stand for a quality
    (owner ruling 2026-11-21). The target is found by name without regard to case,
    because staff capitalise authored names (production holds "Majesty" beside "allure"
    and "menace"); ``world.forms.services.striking.quality_targets`` does the lookup.
    Renaming one of the three targets hides its quality until this follows.
    """

    ALLURING = "allure", "Alluring"
    MENACING = "menace", "Menacing"
    MAJESTIC = "majesty", "Majestic"


#: What one striking feature adds to its quality's target (#5283). The size of one rank
#: of the Attractive card, which the sample seed marks as a placeholder; the owner may
#: change it. The value is written onto the modifier when the row is made, so a later
#: change here does not rewrite a character who already has one (play state is
#: resettable in alpha).
STRIKING_FEATURE_VALUE = 2


class MarkingSource(models.TextChoices):
    """Provenance of a body marking (#2985) — the future combat/soulfray scar
    writers land as SYSTEM through the same ``grant_marking`` seam."""

    CHARGEN = "chargen", "Character Creation"
    GM_GRANT = "gm_grant", "GM Grant"
    SYSTEM = "system", "System"


class AlternateSelfRevertKind(models.TextChoices):
    """How an Audere-emergent alternate self ends (#4731)."""

    AUTOMATIC = "automatic", "Reverts when Audere ends"
    TALKED_DOWN = "talked_down", "Must be talked down"


class StudyKind(models.TextChoices):
    """What one finding on a face or a thing is (#5423).

    A look with an active sense shows the first four whole. A category line in a look names
    a hidden condition or an enchantment; studying it reads its details. Identity, mood and
    credits are questions a study asks by name.
    """

    AURA = "aura", "Aura"
    SCARS = "scars", "Scar detail"
    PERKS = "perks", "Perks"
    TRUE_NATURE = "true_nature", "True nature"
    HIDDEN_CONDITION = "hidden_condition", "Hidden condition"
    ENCHANTMENT = "enchantment", "Enchantment"
    IDENTITY = "identity", "Identity"
    MOOD = "mood", "Mood"
    CREDITS = "credits", "Credits"
    THREAT = "threat", "Threat"
