"""
Constants for the traits system.

Defines enums and constant values used throughout the traits system.
"""

from typing import NamedTuple

from django.db import models

# STAT_POINT_VALUE (#5091, ADR-5091): how many stored points one stat point moves a
# stat. Every trait shows its stored value; nothing divides for display. Canonical
# definition lives in world.traits.models (this module imports models, so it can't
# be defined here); re-exported for the spend and allocation paths.
from world.traits.models import (  # noqa: F401
    STAT_POINT_VALUE,
    TraitCategory,
    TraitChangeSource,
    TraitType,
    whole_stat_points,
)


class PrimaryStat(models.TextChoices):
    """
    Primary character statistics.

    These are the 12 core stats used in character creation and gameplay,
    organized into 4 categories.

    Categories:
    - Physical: Strength, Agility, Stamina
    - Social: Charm, Presence, Composure
    - Mental: Intellect, Wits, Stability
    - Meta: Luck, Perception, Willpower
    """

    STRENGTH = "strength", "Strength"
    AGILITY = "agility", "Agility"
    STAMINA = "stamina", "Stamina"
    CHARM = "charm", "Charm"
    PRESENCE = "presence", "Presence"
    COMPOSURE = "composure", "Composure"
    INTELLECT = "intellect", "Intellect"
    WITS = "wits", "Wits"
    STABILITY = "stability", "Stability"
    LUCK = "luck", "Luck"
    PERCEPTION = "perception", "Perception"
    WILLPOWER = "willpower", "Willpower"

    @classmethod
    def get_all_stat_names(cls) -> list[str]:
        """Return list of all primary stat names (lowercase values)."""
        return [stat.value for stat in cls]

    @classmethod
    def get_stat_metadata(cls) -> list[tuple[str, str, str]]:
        """
        Return metadata for all primary stats for use in migrations.

        Returns:
            List of tuples: (name, category, description)
        """
        return [
            ("strength", "physical", "Raw physical power and muscle."),
            ("agility", "physical", "Speed, reflexes, and coordination."),
            ("stamina", "physical", "Endurance and resistance to harm."),
            ("charm", "social", "Likability and social magnetism."),
            ("presence", "social", "Force of personality and leadership."),
            (
                "composure",
                "social",
                "Social endurance. Poise under social pressure and resistance to embarrassment.",
            ),
            ("intellect", "mental", "Reasoning and learned knowledge."),
            ("wits", "mental", "Quick thinking and situational awareness."),
            (
                "stability",
                "mental",
                "Mental endurance. Sustained focus and resistance to mental strain.",
            ),
            ("luck", "meta", "Fortune and happenstance. The universe's favor."),
            ("perception", "meta", "Awareness and reading of people and situations."),
            ("willpower", "meta", "Mental fortitude and determination."),
        ]


class TraitDefault(NamedTuple):
    """Code default for a STAT Trait a config prerequisite (#2724) may need to create."""

    trait_type: str
    category: str
    description: str


# The canonical check-outcome tiers and their success levels (#4378). Code across the game
# reads ``CheckOutcome.success_level`` (> 0 succeeded, < 0 failed), never the name, so
# these numbers carry meaning: the sign is the verdict. The checks seed
# (``world.seeds.checks``) and every other seed that needs a tier go through
# ``world.traits.services.ensure_canonical_check_outcome``, which creates a missing row
# at these levels and corrects a drifted one. Never create a tier with
# ``CheckOutcomeFactory`` outside tests: its ``success_level`` is a random integer.
CANONICAL_OUTCOME_LEVELS: dict[str, int] = {
    "Critical Failure": -2,
    "Failure": -1,
    "Partial Success": 0,
    "Success": 1,
    "Critical Success": 2,
}

# The two tiers above Critical Success (#5381 ruling 37; the names are the owner's). No
# seeded chart rolls them: a result reaches one when a reverie lifts it a tier
# (``perform_check``'s ``outcome_lift``), or on a chart staff write rows for. They reach a
# database the way the five do, through ``ensure_canonical_check_outcome`` and the checks
# seed, and on production staff add the two rows (the Required content row
# ``lifted-outcome-tiers`` reports them missing).
#
# They are kept out of ``CANONICAL_OUTCOME_LEVELS`` on purpose. That dict is what a table
# keyed on a tier iterates to hold "a row for every result", and such a table needs no row
# here: a tier above Critical Success with no row of its own reads the nearest lower
# success tier that has one (``world.checks.outcome_tiers.nearest_tier_row``).
LIFTED_OUTCOME_LEVELS: dict[str, int] = {
    "Spectacular Success": 3,
    "Inhumanly Successful": 4,
}

#: The highest tier there is. A lift stops here.
TOP_OUTCOME_LEVEL = max(LIFTED_OUTCOME_LEVELS.values())

# Code defaults for the STAT Traits multiple config-prerequisite paths roll checks on
# (fatigue's willpower/endurance checks, dreams' Dream Peril Resolve — see
# world.seeds.config_prerequisites) before the content load populates the `traits.trait`
# fixtures. `Trait.category` has no model default and is a required column
# (world/traits/models.py) — a get_or_create that omits it silently stores "". These
# values match the authored rows in arx2/fixtures/traits/trait.json exactly, so the
# later content-fixture upsert (`load_entries`) is a no-op when the lore repo already
# carries the row. Byte-identical to what was previously the private
# world.fatigue.constants.FATIGUE_TRAIT_DEFAULTS (#2724) — this is now the only copy;
# do not fork a second one.
STAT_TRAIT_DEFAULTS: dict[str, TraitDefault] = {
    "willpower": TraitDefault(
        TraitType.STAT, TraitCategory.META, "Mental fortitude and determination."
    ),
    "stamina": TraitDefault(
        TraitType.STAT, TraitCategory.PHYSICAL, "Endurance and resistance to harm."
    ),
    "composure": TraitDefault(
        TraitType.STAT,
        TraitCategory.SOCIAL,
        "Social endurance. Poise under social pressure and resistance to embarrassment.",
    ),
    "stability": TraitDefault(
        TraitType.STAT,
        TraitCategory.MENTAL,
        "Mental endurance. Sustained focus and resistance to mental strain.",
    ),
}
