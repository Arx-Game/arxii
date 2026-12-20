"""Parent Dominance / heredity service (#2815).

Species inheritance is magical and maternal by default: a child is the
mother's species unless the father's power band strictly exceeds hers, and a
chimeric (unique authored halfbreed species) child is possible only when both
parents are Grand+ (level 16+). Roles are derived at computation time, never
stored (ADR-0097 retired mother/father slots): BIOLOGICAL edges derive the
maternal role from parent gender; TREE_OF_SOULS edges carry it via
``ParentageEdge.is_ritual_invoker`` — the invoker is the dominant line
regardless of gender.

Validation built on this service is one-directional and creation-time only:
a flip/chimeric/off-palette outcome requires supporting bands *now*; a GM
later powering-up a parent contradicts nothing (expression is chance).

Named "heredity" deliberately — "lineage" already means the CG Lineage stage,
display-only lineage in appearance docs, and roadmap "lineage powers".
"""

from dataclasses import dataclass

from world.forms.models import FormTrait, FormTraitOption
from world.forms.services import get_cg_form_options
from world.roster.constants import ParentageKind, PowerBand
from world.roster.models import Kinsperson, KinspersonTraitValue, ParentageEdge
from world.species.models import Species

_FEMALE_GENDER_KEY = "female"

# Every band below PUISSANT is one dominance tier — the finer sub-Puissant
# bands (quiescent/prospect/potential) matter for story, never for species.
DOMINANCE_TIER: dict[str | None, int] = {
    None: 0,
    PowerBand.QUIESCENT: 0,
    PowerBand.PROSPECT: 0,
    PowerBand.POTENTIAL: 0,
    PowerBand.PUISSANT: 1,
    PowerBand.TRUE: 2,
    PowerBand.GRAND: 3,
    PowerBand.TRANSCENDENT: 4,
}
CHIMERIC_MIN_TIER = DOMINANCE_TIER[PowerBand.GRAND]

_HEREDITY_KINDS = (ParentageKind.BIOLOGICAL, ParentageKind.TREE_OF_SOULS)


@dataclass(frozen=True)
class ParentLine:
    """One parent's contribution to heredity math.

    ``kinsperson`` is None for a CG-invented parent that has no node yet;
    ``species``/``band`` carry the declared values in that case.
    """

    kinsperson: Kinsperson | None
    species: Species | None
    band: str | None
    is_dominant_role: bool
    #: Life Before Undeath when ``species`` is layered (#5612): a vampire parent's Human.
    base_species: Species | None = None

    @property
    def is_layered(self) -> bool:
        """True for a vampire parent: a layered species with its base recorded."""
        return (
            self.species is not None and self.species.is_layered and self.base_species is not None
        )

    @property
    def living_species(self) -> Species | None:
        """The species this parent passes by blood: a vampire's base, else their own.

        A Human vampire's colors and a flip to their kind both come from Human (#5612).
        """
        return self.base_species if self.is_layered else self.species


@dataclass(frozen=True)
class SpeciesDerivation:
    """Outcome set for a child: maternal always first; flips appended."""

    allowed: list[Species]
    chimeric_possible: bool
    #: #5612: the dominant parent is a vampire, so the child must be a species born
    #: into that layer (``Species.base_from_parent``, a Dhampir) carrying this base.
    born_layered_base: Species | None = None


@dataclass(frozen=True)
class InheritedTraitOptions:
    """Options one parent adds on one trait, tagged with that parent.

    ``recorded`` is True for a color recorded on the parent, and False for one from
    the parent's species list that no child has taken yet. ``parent`` is None for a
    parent invented in character creation that has no node yet.
    """

    trait: FormTrait
    options: list[FormTraitOption]
    source: str
    parent: Kinsperson | None
    recorded: bool


def dominance_tier(band: str | None) -> int:
    """Collapse a PowerBand (or None = unspecified) to its dominance tier."""
    return DOMINANCE_TIER.get(band, 0)


def derive_lines_for_child(child: Kinsperson) -> list[ParentLine]:
    """Build ParentLines from a child's true heredity edges, kind-aware.

    Dominant role: a TREE_OF_SOULS invoker wins outright; otherwise the
    single female-gendered biological parent; otherwise the first edge's
    parent (ambiguous authored data — GM cleanup territory, not a crash).
    """
    edges = list(
        ParentageEdge.objects.filter(
            child=child, is_true=True, kind__in=_HEREDITY_KINDS
        ).select_related("parent__gender", "parent__species", "parent__base_species")
    )
    if not edges:
        return []

    dominant_edge = next((edge for edge in edges if edge.is_ritual_invoker), None)
    if dominant_edge is None:
        female_edges = [
            edge
            for edge in edges
            if edge.parent.gender is not None and edge.parent.gender.key == _FEMALE_GENDER_KEY
        ]
        dominant_edge = female_edges[0] if len(female_edges) == 1 else edges[0]

    return [
        ParentLine(
            kinsperson=edge.parent,
            species=edge.parent.species,
            band=edge.parent.power_band,
            is_dominant_role=edge is dominant_edge,
            base_species=edge.parent.base_species,
        )
        for edge in edges
    ]


def derivable_species(lines: list[ParentLine], *, fallback_maternal: Species) -> SpeciesDerivation:
    """Species a child of these parents may legally be, per Parent Dominance.

    The dominant (maternal/invoker) line's species is always allowed — falling
    back to ``fallback_maternal`` (the child's chosen species) when that
    parent is undeclared, per back-inference. A non-dominant parent's species
    is additionally allowed when their tier strictly exceeds the dominant
    parent's. Chimeric is possible when both sides are Grand+ and differ.

    Layered parents (#5612) are matched by the species they pass by blood
    (``ParentLine.living_species``), so ``allowed`` holds living species and a
    vampire child is matched by its base species. A dominant vampire parent also
    sets ``born_layered_base``: the child is a dhampir carrying that base.
    """
    dominant = next((line for line in lines if line.is_dominant_role), None)
    maternal_species = (
        dominant.living_species
        if dominant is not None and dominant.living_species is not None
        else fallback_maternal
    )
    maternal_tier = dominance_tier(dominant.band) if dominant is not None else 0

    allowed: list[Species] = [maternal_species]
    chimeric_possible = False
    for species, line_tier in _competing_lines(lines, maternal_species):
        if line_tier > maternal_tier and species not in allowed:
            allowed.append(species)
        if line_tier >= CHIMERIC_MIN_TIER and maternal_tier >= CHIMERIC_MIN_TIER:
            chimeric_possible = True
    return SpeciesDerivation(
        allowed=allowed,
        chimeric_possible=chimeric_possible,
        born_layered_base=(
            dominant.base_species if dominant is not None and dominant.is_layered else None
        ),
    )


def _competing_lines(
    lines: list[ParentLine], maternal_species: Species
) -> list[tuple[Species, int]]:
    """(species, dominance tier) per non-dominant line that could widen the allowed set.

    Only a line with a *declared* species differing from the maternal line's
    can add a species or open the chimeric door; the dominant line and
    undeclared parents contribute nothing.
    """
    competing: list[tuple[Species, int]] = []
    for line in lines:
        species = line.living_species
        if line.is_dominant_role or species is None or species == maternal_species:
            continue
        competing.append((species, dominance_tier(line.band)))
    return competing


def _line_pins(line: ParentLine) -> dict[int, FormTraitOption]:
    """A parent line's pinned values by trait pk (empty for undefined parents)."""
    if line.kinsperson is None:
        return {}
    return {
        pin.trait_id: pin.option
        for pin in KinspersonTraitValue.objects.filter(kinsperson=line.kinsperson).select_related(
            "option__trait"
        )
    }


def _source_label(line: ParentLine) -> str:
    """The name the page lists a parent's colors under: the parent's own name when
    they have one, else "<Species> parent"."""
    kinsperson = line.kinsperson
    if kinsperson is not None and (kinsperson.name or kinsperson.sheet_id):
        return kinsperson.display_name
    if line.species is None:
        return "Parent"  # noqa: STRING_LITERAL - the label shown, not an identifier
    from world.species.layers import layered_display_name  # noqa: PLC0415

    return f"{layered_display_name(line.species, line.base_species)} parent"


def _line_offers(
    line: ParentLine, child_species: Species
) -> list[tuple[FormTrait, list[FormTraitOption], bool]]:
    """What one parent line offers a child, per trait: (trait, options, recorded).

    A parent's recorded color passes down whatever the parent's species, magical
    ones included (#5605). For a trait the parent has no recorded color on, a parent
    of another species offers that species' list for the trait; the first child to
    take one records it on the parent at approval (ADR-0173). A parent of the
    child's own species with nothing recorded adds nothing the child lacks.

    A vampire parent offers what a living parent of their base species would
    (#5612): ``child_species`` is the species whose list the child already has, the
    base species for a vampire or dhampir child.
    """
    pins = _line_pins(line)
    offers: list[tuple[FormTrait, list[FormTraitOption], bool]] = [
        (option.trait, [option], True) for option in pins.values()
    ]
    living = line.living_species
    if living is not None and living != child_species:
        for trait, options in get_cg_form_options(living).items():
            if trait.pk not in pins:
                offers.append((trait, list(options), False))
    return offers


@dataclass(frozen=True)
class TraitOptions:
    """Every color a child may pick, by where it comes from (#5605).

    ``own`` is the child's species list per trait. ``inherited`` holds the options a
    parent adds that the species list lacks, one entry per parent and trait.
    """

    own: dict[FormTrait, list[FormTraitOption]]
    inherited: list[InheritedTraitOptions]

    def legal_option_ids(self) -> dict[int, set[int]]:
        """Every allowed option id, keyed by trait id."""
        legal: dict[int, set[int]] = {
            trait.pk: {opt.pk for opt in options} for trait, options in self.own.items()
        }
        for entry in self.inherited:
            legal.setdefault(entry.trait.pk, set()).update(opt.pk for opt in entry.options)
        return legal


def allowed_trait_options(
    child_species: Species,
    lines: list[ParentLine],
    child_base_species: Species | None = None,
) -> TraitOptions:
    """The colors a child of ``child_species`` with these parents may pick (#5605).

    The one place the rule lives: the child's species list, plus every color a
    parent has recorded, plus a parent of another species' list on a trait that
    parent has nothing recorded on. The form options page, the draft check, the
    clearing of a pick that is no longer allowed and the approval-time pinning all
    read it. A parent option already in the species list, or already offered by an
    earlier parent, is not repeated.

    A vampire or dhampir child (#5612) has its base species' list as its own, plus
    any trait only the layered species lists; parents are compared to the base.
    """
    own = get_cg_form_options(child_species, child_base_species)
    if child_base_species is not None and child_species.is_layered:
        child_species = child_base_species
    seen: dict[int, set[int]] = {
        trait.pk: {opt.pk for opt in options} for trait, options in own.items()
    }
    inherited: list[InheritedTraitOptions] = []
    for line in lines:
        source = _source_label(line)
        for trait, options, recorded in _line_offers(line, child_species):
            taken = seen.setdefault(trait.pk, set())
            novel = [opt for opt in options if opt.pk not in taken]
            if not novel:
                continue
            taken.update(opt.pk for opt in novel)
            inherited.append(
                InheritedTraitOptions(
                    trait=trait,
                    options=novel,
                    source=source,
                    parent=line.kinsperson,
                    recorded=recorded,
                )
            )
    return TraitOptions(own=own, inherited=inherited)
