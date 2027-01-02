from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import TYPE_CHECKING

from world.species.layers import layered_display_name

if TYPE_CHECKING:
    from world.character_sheets.models import Gender
    from world.character_sheets.types import PronounsData
    from world.forms.models import FormMarking, FormTrait, FormTraitOption, HeightBand
    from world.scenes.models import PersonaDiscovery
    from world.species.models import Species


@dataclass(frozen=True)
class PresentedTrait:
    """One appearance trait as presented to a viewer.

    ``normalized`` is the value in words: the option's display value, or the words of a
    customized natural coloring ("Auburn, deep, with light blonde streaks"); ``descriptor``
    is the active persona's free-text flavor (empty when none); ``display`` is what
    prose shows: the normalized value, then the descriptor in brackets when there is one
    (``described_value``).
    """

    trait_name: str
    trait_display: str
    normalized: str
    descriptor: str
    display: str
    # The value with none of the player's own words in it (#6286), a described color's included.
    plain: str = ""
    # The feature's natural colors as ``#rrggbb`` and where the second one sits (#5611),
    # for the swatch the sheet draws. Empty unless the natural coloring is what shows.
    pattern: str = ""
    colors: tuple[str, ...] = ()
    # Whether the swatch is drawn as an eye, with a pupil.
    eye: bool = False


@dataclass(frozen=True)
class ColorPart:
    """One color of a feature's coloring, ready to be put into words (#5611).

    ``name`` is the listed color's name, or the color band's for a color the species
    does not normally have. ``shade`` is a ``ColorShade`` value or blank. ``description``
    is the player's own words for the color, kept only for an uncanny one. ``color_hex``
    is the exact color, blank for an option that has no single color.
    """

    name: str
    shade: str = ""
    description: str = ""
    color_hex: str = ""
    uncanny: bool = False


@dataclass(frozen=True)
class NamedColor:
    """An exact color resolved to the option it is stored under (#5611).

    ``color_hex`` is blank when the color is the option's own. ``shade`` is a
    ``ColorShade`` value or blank.
    """

    option: FormTraitOption
    color_hex: str
    shade: str


@dataclass(frozen=True)
class TraitColoring:
    """The natural coloring of one feature, ready to be written (#5611).

    ``colors`` is each color with the player's description of it, the base first; a
    pattern has two. ``world.forms.services.coloring.set_natural_coloring`` writes it.
    """

    trait: FormTrait
    colors: tuple[tuple[NamedColor, str], ...]
    pattern: str = ""


@dataclass(frozen=True)
class ValueLook:
    """How one trait value reads (#5611).

    ``plain`` leaves out the player's own words for a color and ``described`` carries
    them. They are the same text for a value with no such words. ``pattern`` and
    ``colors`` are set only while the natural coloring is what shows. ``eye`` says the
    feature is drawn as an eye, with a pupil.
    """

    plain: str
    described: str
    pattern: str = ""
    colors: tuple[str, ...] = ()
    eye: bool = False


def described_value(value: str, description: str) -> str:
    """A trait's value with the player's description after it in brackets (#5283).

    ``Grey (grey as a winter sea)``; the value alone when there is no description.
    Owner ruling 2026-11-22: the description is an optional addition and never replaces
    the mechanical value. The sheet, the look and the waiting sheet all compose a
    described trait through this.
    """
    description = description.strip()
    return f"{value} ({description})" if description else value


def trait_detail_key(trait_id: int) -> str:
    """The detail key of one form trait. The fixed lines use ``BoxField`` values."""
    return f"trait:{trait_id}"


@dataclass(frozen=True)
class AppearanceReveal:
    """What one viewer has turned up about one face (#5403).

    ``keys`` are detail keys (``BoxField`` values and ``trait_detail_key``). A key reveals a
    value the face changed, or a feature its persona or kit says is hidden. It never reveals
    what only clothing covers. ``everything`` is the owner's and staff's read: every key,
    clothing included.
    """

    keys: frozenset[str] = frozenset()
    everything: bool = False

    def shows(self, key: str) -> bool:
        return self.everything or key in self.keys


NOTHING_REVEALED = AppearanceReveal()


@dataclass(frozen=True)
class ShownPronouns:
    """The pronoun forms a face goes by, as the sheet or the ``Pronouns`` row stores them."""

    subject: str
    object: str
    possessive: str

    def for_lines(self) -> PronounsData:
        """The shape ``fill_persona_line`` reads."""
        return {"subject": self.subject, "object": self.object, "possessive": self.possessive}


@dataclass(frozen=True)
class FaceClaims:
    """The species, gender, age, height and pronouns one face presents. None is unfilled.

    ``base_species`` is the species under a layered one (#5612): Human for a Human Vampire.
    It is None for a species a persona's box claims, since a box names one species.
    """

    species: Species | None
    gender: Gender | None
    age: int | None
    height_band: HeightBand | None
    pronouns: ShownPronouns
    base_species: Species | None = None

    @property
    def species_name(self) -> str:
        """The species as a viewer reads it ("Human Vampire"), empty when unfilled."""
        return layered_display_name(self.species, self.base_species)


@dataclass(frozen=True)
class FaceKind:
    """The species and gender one face presents (#5403). None is unfilled."""

    species: Species | None
    gender: Gender | None


@dataclass(frozen=True)
class FaceReading:
    """The claims and the visible traits of one read of a body or a face (#5403)."""

    claims: FaceClaims
    traits: list[PresentedTrait]


@dataclass(frozen=True)
class BoxLine:
    """One line of the details box.

    ``value`` is what the face shows (``???`` when unfilled or hidden). It is empty only on a
    line that exists because of the viewer's reveal. ``real`` is the real value to draw beside
    it, empty unless this viewer revealed it and it differs.
    """

    key: str
    label: str
    value: str
    real: str = ""


@dataclass(frozen=True)
class OddityLine:
    """One line under Oddities, or one marking on a look's Markings line.

    ``revealed`` marks a line only this viewer's reveal shows.
    """

    key: str
    text: str
    revealed: bool = False


@dataclass(frozen=True)
class Appearance:
    """What one viewer reads of one character.

    ``traits`` is every form trait the face visibly shows (the sheet and telnet list). It never
    carries a revealed value; those are on ``box`` and ``oddities`` alone.
    """

    box: list[BoxLine]
    oddities: list[OddityLine]
    traits: list[PresentedTrait]
    claims: FaceClaims


@dataclass(frozen=True)
class StrikingFeatureLine:
    """One striking feature as the sheet lists it (#5283): the feature and its quality
    words, ``Eye Color`` with ``["Alluring", "Menacing"]``."""

    feature: str
    qualities: list[str]


@dataclass(frozen=True)
class IdentificationOdds:
    """The Identification check's target difficulty for one viewer/target pair (#1107 slice 5).

    ``applicable`` is False when the target presents no fake overlay and no fake-name persona —
    there's nothing to identify, and the caller should surface a clean "nothing to identify"
    outcome rather than roll. When applicable:

    - ``baseline`` is the raw difficulty from what the target is presenting (overlay
      kind/concealment, or the flat "mask floor" for a name-only mask).
    - ``familiarity_ease`` is how much the viewer's relationship to / the target's fame reduces
      that baseline (already subtracted into ``difficulty``).
    - ``guess_ease`` is the ease a *correct* named guess would apply — exposed but NOT subtracted
      into ``difficulty`` here, since this service doesn't know the guess; the caller
      (``attempt_identification``) subtracts it only when the guess matches.
    - ``sight_ease`` is the viewer's sight through the presented kind of disguise (#5337), her
      total on that kind's ``disguise_sight`` target (already subtracted into ``difficulty``).
    - ``difficulty`` is ``baseline - familiarity_ease - sight_ease`` — the
      ``perform_check`` ``target_difficulty`` before any guess ease. A magical disguise's is
      floored at 0; a mundane one's may be below 0 at a low level (#5405).
    - ``auto_fail`` is True when the pre-clamp gap is so vast (Decision 4) that no roll can
      close it — the caller should short-circuit without calling ``perform_check`` at all.
    """

    applicable: bool
    difficulty: int
    auto_fail: bool
    baseline: int
    familiarity_ease: int
    guess_ease: int
    kit_quality_bonus: int
    sight_ease: int


class IdentificationOutcome(Enum):
    """How an ``attempt_identification`` call resolved (#1107 slice 5 Task 2).

    Plain runtime enum (not ``TextChoices``) — this never backs a model field, it's a return-value
    discriminator, matching the ``ReputationTier`` precedent (``world.societies.types``).
    """

    SUCCESS = "success"
    FAILURE = "failure"
    BOTCH_FAKE_ID = "botch_fake_id"
    ALREADY_KNOWN = "already_known"
    AUTO_FAIL = "auto_fail"


@dataclass(frozen=True)
class IdentificationResult:
    """The outcome of one ``attempt_identification`` call (#1107 slice 5 Task 2).

    - ``revealed_name`` is the target's TRUE (PRIMARY) persona name on ``SUCCESS``/
      ``ALREADY_KNOWN``, the fake-IDed ``Functionary.display_name`` on ``BOTCH_FAKE_ID``
      (never a PC name — the spec's oracle rule), and empty on ``FAILURE``/``AUTO_FAIL``.
    - ``persona_discovery`` is the written/pre-existing row on ``SUCCESS``/``ALREADY_KNOWN``
      (``None`` when the presented/true persona pair was degenerate — nothing to link — or on
      any other outcome).
    - ``player_message`` is the safe, player-facing line. **``FAILURE`` and ``AUTO_FAIL`` always
      share the identical string** — the oracle rule (a player must not be able to distinguish
      "you rolled and missed" from "this was never rollable") — verified by a dedicated test
      rather than left to eyeballing call sites.
    """

    outcome: IdentificationOutcome
    revealed_name: str = ""
    persona_discovery: PersonaDiscovery | None = None
    player_message: str = ""


@dataclass(frozen=True)
class TraitEdit:
    """What a face is to show for one trait (#5403).

    ``sends_option`` False keeps the option; ``text`` None keeps the description.
    """

    trait_id: int
    option_id: int | None = None
    text: str | None = None
    sends_option: bool = False


@dataclass(frozen=True)
class HiddenEdit:
    """How a face hides one thing. Exactly one target.

    Blank ``how`` stops hiding it; None changes nothing.
    """

    how: str | None
    trait_id: int | None = None
    marking_id: int | None = None
    scar_template_id: int | None = None
    corruption_condition_id: int | None = None


@dataclass(frozen=True)
class DetailsChoice:
    id: int
    name: str


@dataclass(frozen=True)
class DetailsTraitRow:
    trait_id: int
    label: str
    option_id: int | None
    text: str
    options: list[DetailsChoice]


@dataclass(frozen=True)
class DetailsFeatureRow:
    """One part of the body. ``species_ids`` are the species that have such a part."""

    trait_id: int
    label: str
    how: str
    species_ids: list[int]


@dataclass(frozen=True)
class DetailsScarRow:
    """One marking, Mage Scar or corruption condition; exactly one of the three ids is set."""

    marking_id: int | None
    scar_template_id: int | None
    label: str
    how: str
    corruption_condition_id: int | None = None


@dataclass(frozen=True)
class DetailsEditorState:
    """What the editor of one persona holds, and what it offers.

    ``kit_instance_id`` is the item that put the worn kit on, when the editor was opened for
    the persona a worn kit disguise is worn as.
    """

    persona_id: int
    persona_name: str
    kit_instance_id: int | None
    species_id: int | None
    gender_id: int | None
    pronouns_id: int | None
    age: int | None
    height_band_id: int | None
    species: list[DetailsChoice]
    genders: list[DetailsChoice]
    pronouns: list[DetailsChoice]
    height_bands: list[DetailsChoice]
    traits: list[DetailsTraitRow]
    features: list[DetailsFeatureRow]
    scars: list[DetailsScarRow]


@dataclass(frozen=True)
class FaceMarkings:
    """The markings one face puts on show, read once per render (#5403).

    ``shown`` are the presented form's, ``beneath`` the true form's that a worn kit covers,
    and ``said_hidden`` the ids of those the face says how it hides.
    """

    shown: list[FormMarking]
    beneath: list[FormMarking]
    said_hidden: frozenset[int]


@dataclass(frozen=True)
class FindingLine:
    """One hidden thing a sense caught, as the viewer's client gets it (#5423).

    ``kind`` is a ``StudyKind`` value. ``handle`` is opaque: it names the finding to a
    study and says nothing of which condition, item or row it is. ``text`` is the category
    line, such as "She wears an enchanted item."
    """

    kind: str
    handle: str
    text: str


@dataclass(frozen=True)
class StudyResult:
    """What one study tells the studier (#5423).

    ``findings`` are the category lines a general study turned up, each a further study.
    ``success`` is False when nothing came clear, which reads the same as a failed roll.
    """

    success: bool
    message: str
    findings: list[FindingLine] = field(default_factory=list)
