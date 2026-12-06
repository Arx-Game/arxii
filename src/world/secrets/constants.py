"""Choices for the Character Secrets system (#1334).

Level names are PLACEHOLDER — a player-facing flavor pass for Apostate (spec §10 open fork:
the names + the 4-vs-5 call). The *values* (the 1–4 ordinal) are structural and load-bearing
(they drive the default share-scope and the anchor-scales-with-level rule); only the display
labels are provisional.
"""

from dataclasses import dataclass

from django.db import models

from world.areas.constants import AreaLevel

# --- What a like, a struggle and a goal are called (#5381). ---

# The letters a name starts with when its article is "an".
_VOWELS = "aeiou"


@dataclass(frozen=True)
class EntryNames:
    """What people read for one kind of entry: its name for one and for several.

    The three rows below this class are the only place the server spells these names.
    Every sentence, label, heading, help text and telnet word that names a kind is put
    together from them, so giving a kind another name for players is a change to its one
    row here. The stored value of a kind (``QuirkKind``, ``EntryKind`` in
    ``world.quirks.constants``) is a separate thing and does not follow the name.

    They live in this module because every package that names a kind can already read
    it: quirks and goals build on ``world.secrets.entry_visibility``, and the general
    ones (the lever readings in ``world.mechanics.levers``, the labels in
    ``world.progression.types``, ``SecretProvenance`` below) must not import the quirks
    package.
    """

    singular: str
    plural: str

    @property
    def lower(self) -> str:
        """The name inside a sentence: "struggle"."""
        return self.singular.lower()

    @property
    def plural_lower(self) -> str:
        """The plural inside a sentence: "struggles"."""
        return self.plural.lower()

    @property
    def with_article(self) -> str:
        """The name with its article, inside a sentence: "a struggle"."""
        article = "an" if self.lower[:1] in _VOWELS else "a"
        return f"{article} {self.lower}"

    @property
    def typed_word(self) -> str:
        """The word a telnet player types for the kind: the name's letters, in small
        letters, with nothing between them."""
        return "".join(letter for letter in self.lower if letter.isalnum())

    @property
    def typed_plural(self) -> str:
        """The plural a telnet player may type instead of ``typed_word``."""
        return "".join(letter for letter in self.plural_lower if letter.isalnum())


LIKE_ENTRY_NAMES = EntryNames("Like", "Likes")
# The negative quirk. "Struggle" here is the quirk's name and nothing else. A character
# fighting off a condition's hold is another thing, and people read "Break Free" for it
# since 2026-12-06 (``world.conditions.constants.BREAK_FREE_WORDS``); only the conditions
# code names still say ``struggle``.
STRUGGLE_ENTRY_NAMES = EntryNames("Struggle", "Struggles")
GOAL_ENTRY_NAMES = EntryNames("Goal", "Goals")


def one_of_entries(*kinds: EntryNames) -> str:
    """One of several kinds, inside a sentence: "a like, a struggle or a goal"."""
    *first, last = (kind.with_article for kind in kinds)
    return f"{', '.join(first)} or {last}" if first else last


def either_entry_name(*kinds: EntryNames) -> str:
    """The bare names of several kinds, inside a sentence: "like or struggle"."""
    *first, last = (kind.lower for kind in kinds)
    return f"{', '.join(first)} or {last}" if first else last


def all_of_entries(*kinds: EntryNames) -> str:
    """Several kinds together, inside a sentence: "likes, struggles and goals"."""
    *first, last = (kind.plural_lower for kind in kinds)
    return f"{', '.join(first)} and {last}" if first else last


class SecretLevel(models.IntegerChoices):
    """How deep/dangerous a secret is — narrative weight + default share-scope.

    Four levels (the spec's 4-vs-5 call landed on 4 + decoupled: the level *defaults* the
    share-scope but does not dictate it, so "unshareable" is just an empty share-list rather
    than a distinct top tier). PLACEHOLDER display names — workshop with Apostate.
    """

    UNCOMMON_KNOWLEDGE = 1, "Uncommon Knowledge"  # PLACEHOLDER name
    WHISPERS = 2, "Whispers"  # PLACEHOLDER name
    CAREFULLY_KEPT = 3, "Carefully Kept"  # PLACEHOLDER name
    DANGEROUS = 4, "Dangerous Secret"  # PLACEHOLDER name


# PLACEHOLDER magnitudes — the default direct standing hit a victim takes when a secret of a
# given level is exposed (used when a SecretVictim sets no explicit severity). Values are
# load-bearing only in relative ordering; tune in a later balance pass (#1429). Scaled against
# the -1000..+1000 reputation range so a Dangerous secret roughly reaches "Reviled".
DEFAULT_VICTIM_SEVERITY_BY_LEVEL: dict[int, int] = {
    1: 150,
    2: 350,
    3: 600,
    4: 1000,
}


class SecretProvenance(models.TextChoices):
    """Where a secret came from — drives the anchor-scales-with-level rule and OOC attribution.

    Read as a canonicity spectrum: GM-authored (canon) → action-anchored (true because it
    happened) → player-flavor (unverified, no mechanical stakes). Free player authoring is
    capped at ``PLAYER_FLAVOR`` + Level 1; anything heavier must be ``GM_AUTHORED`` or
    ``ACTION_ANCHORED`` so it cannot masquerade as canon.

    ``ACCUSATION`` (#1825) is the deliberate exception: a **player-authored false scandal about
    someone else** that is meant to carry real weight — it mints heat/reputation exactly like a
    true scandal until disproven, which is the gameplay. It is therefore **exempt** from the
    ``PLAYER_FLAVOR`` caps (may be any level, may anchor to an *alleged* deed). Its abuse guard is
    not the model but the **consent gate at the mint action** (a target must have opted into the
    ``hostile`` antagonism category), and its falsity stays **emergent** (divergence between the
    alleged deed and truth — never a stored flag).

    ``PERSONAL_ENTRY`` (#5381) is the second exception: the rumor of a like, a struggle or a
    goal its own player made public (``world.secrets.entry_visibility``). The player picks
    which of the four levels the rumor is (owner ruling 2026-12-05, call 94), so it is
    **exempt** from the ``PLAYER_FLAVOR`` level cap. It is about the player's own character
    and names no victim and no archetype, so exposing it moves no reputation. Whether a
    self-rated Dangerous rumor carries consequences is deferred by the owner.
    """

    GM_AUTHORED = "gm", "GM/Staff authored (canon)"
    ACTION_ANCHORED = "action", "Action-anchored (minted by play)"
    PLAYER_FLAVOR = "flavor", "Player flavor (unverified)"
    ACCUSATION = "accusation", "Accusation (player-authored, consent-gated, weight-bearing)"
    PERSONAL_ENTRY = (
        "entry",
        "Personal entry ("
        f"{one_of_entries(LIKE_ENTRY_NAMES, STRUGGLE_ENTRY_NAMES, GOAL_ENTRY_NAMES)})",
    )


# PLACEHOLDER magnitude (#1825 — Apostate tunes later): the heaviest level a player-minted
# ACCUSATION may reach. The model permits any level for ACCUSATION (the clean() exemption); this
# is the *gameplay* cap the mint service enforces, so a player can't one-shot a Dangerous frame.
# The consent gate is the real abuse guard; this just keeps unverified frames off the top tier.
ACCUSATION_MAX_LEVEL = SecretLevel.CAREFULLY_KEPT


# --- Gossip (#1572, #4085): Level-1-secret spread "heat", climbing the area ladder. ---
# PLACEHOLDER magnitudes (Apostate's tuning pass later — build the mechanism, defer the numbers).
GOSSIP_CHECK_TYPE_NAME = "Gossip"  # the seeded charm + Persuasion + Gossip-spec check
GOSSIP_DECAY_FLOOR = 1  # heat decays toward this; once gossiped it lingers findable. Suppress → 0.
GOSSIP_PUBLIC_THRESHOLD = 40  # heat ≥ this → public (ambient echo + the reach's society exposure)
# The heat a rumor needs to climb onto each area level (#4085). A rumor starts at the hub
# room's own area and moves to the parent once its heat reaches the parent's entry; a
# level missing here can never be climbed onto. Keyed by AreaLevel value so skipped rungs
# in a tree do not matter. Building and Neighborhood are starting rungs, never climbed to.
GOSSIP_CLIMB_THRESHOLDS: dict[int, int] = {
    AreaLevel.BUILDING: 0,
    AreaLevel.NEIGHBORHOOD: 0,
    AreaLevel.WARD: 4,
    AreaLevel.BARONY: 8,
    AreaLevel.COUNTY: 14,
    AreaLevel.DUCHY: 22,
    AreaLevel.KINGDOM: 32,
    AreaLevel.EMPIRE: 44,
    AreaLevel.CONTINENT: 58,
    AreaLevel.WORLD: 74,
    AreaLevel.PLANE: 92,
}
GOSSIP_SPECIAL_SUCCESS_LEVEL = 2  # CheckOutcome.success_level ≥ this counts as a "special" success
GOSSIP_PLANT_REGULAR = 1  # heat added by a regular-success plant
GOSSIP_PLANT_SPECIAL = 2  # heat added by a special-success plant (spec counts double)
GOSSIP_SUPPRESS_REGULAR = 1  # heat removed by a regular-success suppress
GOSSIP_SUPPRESS_SPECIAL = 2  # heat removed by a special-success suppress

# --- Refutation (#1825) — PLACEHOLDER magnitudes. ---
# Difficulty of attacking an accusation's credibility scales with its level, and a
# successful rebuttal compensates this fraction of the exposure's reputation damage
# (nullification via investigation is the full clear).
REFUTE_BASE_DIFFICULTY = 10
REFUTE_DIFFICULTY_PER_LEVEL = 5
REFUTE_REVERSAL_NUMERATOR = 1
REFUTE_REVERSAL_DENOMINATOR = 2

# --- Smear counter-clue seeding (#1825) — PLACEHOLDER magnitudes. ---
# The smear roll sets how well-hidden the trail is: counter-clue detect difficulty =
# base + success_level * per-level (the "cost to mint ↔ difficulty to disprove" dial).
SMEAR_CLUE_BASE_DIFFICULTY = 10
SMEAR_CLUE_DIFFICULTY_PER_LEVEL = 5


# --- Who can see a like, a struggle or a goal (#5381, rulings 17 to 21). ---


class EntryVisibility(models.TextChoices):
    """Whether a like, a struggle or a goal is its player's alone or public (#5381)."""

    PRIVATE = "private", "Private"
    PUBLIC = "public", "Public"


class PublicReach(models.TextChoices):
    """How far a public entry has travelled (#5381). Not ``SecretGossip.area``, which the
    glossary calls a rumor's Reach: this is the player's choice between the two public
    kinds. A rumor is found by digging (its ``Secret``); a well known entry shows on the
    sheet. Legendary, a third kind above well known, is ruled and not built (ruling 20)."""

    RUMOR = "rumor", "Rumor"
    WELL_KNOWN = "well_known", "Well known"


# Gossip heat a rumor its own player starts is seeded with at the character's own area: a
# Whispers line from character creation, and a like, a struggle or a goal made a level 1
# rumor. Findable at a hub from the first day (GOSSIP_DECAY_FLOOR is 1; public at 40).
PLAYER_RUMOR_SEED_HEAT = 5


class GossipAction(models.TextChoices):
    """The web gossip verbs (the #1572 web face of the telnet ``gossip`` subcommands)."""

    PLANT = "plant", "Plant"
    SEEK = "seek", "Seek"
    SUPPRESS = "suppress", "Suppress"
