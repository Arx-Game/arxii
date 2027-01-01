"""Fuzz: a body's height, weight and choices follow the authored rows (#5697).

The rules, from ``docs/systems/forms.md``, the model help texts and the service docstrings:

- A height band runs from its minimum to its maximum height, both inclusive; a height no band
  covers has no band. "midpoint: (min_inches + max_inches) // 2".
- "Weight = height_inches x build.weight_factor, clamped by band bounds", in pounds.
- "Apparent height ... includes trait modifiers", and the band is read at that height.
- A gender's height shift is "inches added to both ends of every height band for this gender".
- On a mask the height word is the one for the gender the mask shows, and a look can turn up
  what the face "hides" when the body's word for that gender is another.
- The apparent build is "None if no build set or if height band hides build".
- Character creation offers the bands and builds marked selectable, and no others.
- "The body as it is now: the active form plus temporary changes." A real-time change ends at
  its expiry; one that lasts until removed does not.
- A form option's color is blank or ``#rrggbb``.
- The options of character creation: a trait is offered when a species in the line has it
  available. "The nearest species in the chain that lists options decides"; "only a trait no
  species in the chain lists offers every option"; the trait's ``unnatural_option`` "is never
  in the CG palette, whatever ``allowed_options`` says"; for a layered species "the base
  species comes first in the chain". No two species in a generated line list the same option:
  when two do, the options are handed to the wrong species today (a game bug, reported in the
  pull request for #5697), and the lists are made to overlap here once that is fixed.
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
import string

from django.core.exceptions import ValidationError
from django.utils import timezone
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from core.testing import flush_test_caches
from world.character_sheets.factories import CharacterSheetFactory, GenderFactory
from world.forms.constants import BoxField
from world.forms.factories import (
    BuildFactory,
    CharacterFormFactory,
    CharacterFormStateFactory,
    CharacterFormValueFactory,
    FormTraitFactory,
    FormTraitOptionFactory,
    HeightBandFactory,
    SpeciesFormTraitFactory,
    TemporaryFormChangeFactory,
)
from world.forms.models import (
    Build,
    DetailsBox,
    DurationType,
    FormTraitOption,
    HeightBand,
    TemporaryFormChange,
)
from world.forms.services import (
    calculate_weight,
    get_apparent_build,
    get_apparent_form,
    get_apparent_height,
    get_cg_builds,
    get_cg_form_options,
    get_cg_height_bands,
    get_height_band,
)
from world.forms.services.appearance import revealable_detail_keys
from world.scenes.factories import PersonaFactory
from world.species.factories import SpeciesFactory

# Two bands that meet, and room on each side that no band covers.
LOW, HIGH = (60, 69), (70, 80)
heights = st.integers(55, 85)
bounds = st.none() | st.integers(100, 260)
factors = st.integers(10, 60).map(lambda tenths: Decimal(tenths) / 10)


def _bands(**high) -> tuple[HeightBand, HeightBand]:
    HeightBand.objects.all().delete()
    Build.objects.all().delete()
    low_band = HeightBandFactory(name="low", min_inches=LOW[0], max_inches=LOW[1])
    high_band = HeightBandFactory(name="high", min_inches=HIGH[0], max_inches=HIGH[1], **high)
    return low_band, high_band


def _band_at(height: int, low: HeightBand, high: HeightBand) -> HeightBand | None:
    if height in range(LOW[0], LOW[1] + 1):
        return low
    return high if height in range(HIGH[0], HIGH[1] + 1) else None


class ABodysMeasure(HypothesisTestCase):
    @settings(max_examples=30)
    @given(height=heights, factor=factors, least=bounds, most=bounds)
    @example(height=59, factor=Decimal("2.5"), least=None, most=None)
    @example(height=60, factor=Decimal("2.5"), least=None, most=None)
    @example(height=69, factor=Decimal("2.5"), least=None, most=None)
    @example(height=65, factor=Decimal("2.5"), least=None, most=None)
    @example(height=70, factor=Decimal("2.5"), least=None, most=None)
    @example(height=80, factor=Decimal("2.0"), least=None, most=150)
    @example(height=80, factor=Decimal("1.0"), least=200, most=None)
    @example(height=81, factor=Decimal("1.0"), least=200, most=None)
    def test_weight_is_height_times_build_inside_the_bands_bounds(
        self, height: int, factor: Decimal, least: int | None, most: int | None
    ) -> None:
        flush_test_caches()
        if least is not None and most is not None:
            least, most = sorted((least, most))
        low, high = _bands(weight_min=least, weight_max=most)
        band = _band_at(height, low, high)
        self.assertEqual(get_height_band(height), band)

        weight = calculate_weight(height, BuildFactory(weight_factor=factor))

        product = height * factor
        if band == high and most is not None and product >= most:
            self.assertEqual(weight, most)
        elif band == high and least is not None and product <= least:
            self.assertEqual(weight, least)
        else:
            # Whole pounds. Which way a half pound goes is written nowhere.
            self.assertLess(abs(weight - product), 1)

    @given(low=st.integers(1, 300), span=st.integers(0, 100))
    @example(low=60, span=5)  # 60 to 65 is 62.
    @example(low=68, span=3)  # 68 to 71 is 69.
    def test_the_midpoint_is_halfway_and_whole(self, low: int, span: int) -> None:
        band = HeightBand(min_inches=low, max_inches=low + span)
        self.assertEqual(band.midpoint - low, span // 2)

    @settings(max_examples=30)
    @given(
        height=heights,
        # What each trait of her form adds; None for a character with no form at all.
        moves=st.none() | st.lists(st.none() | st.integers(-6, 6), max_size=3),
        hides=st.booleans(),
        built=st.booleans(),
        shift=st.integers(-8, 8),
    )
    @example(height=69, moves=[4], hides=True, built=True, shift=0)
    @example(height=74, moves=[None, -6], hides=True, built=True, shift=0)
    @example(height=74, moves=[], hides=False, built=True, shift=0)
    @example(height=69, moves=[None], hides=False, built=True, shift=0)
    @example(height=69, moves=None, hides=False, built=True, shift=0)
    @example(height=69, moves=None, hides=False, built=False, shift=0)
    @example(height=54, moves=None, hides=False, built=True, shift=-6)
    @example(height=63, moves=None, hides=False, built=True, shift=-6)
    @example(height=64, moves=None, hides=True, built=True, shift=-6)
    def test_horns_add_to_the_height_a_person_sees(
        self, height: int, moves: list[int | None] | None, hides: bool, built: bool, shift: int
    ) -> None:
        flush_test_caches()
        low, high = _bands(hide_build=hides)
        build = BuildFactory(name="athletic") if built else None
        sheet = CharacterSheetFactory(
            true_height_inches=height,
            build=build,
            gender=GenderFactory(key="shifted", height_shift_inches=shift),
        )
        if moves is not None:
            form = CharacterFormFactory(character=sheet)
            CharacterFormStateFactory(character=sheet, active_form=form)
        for move in moves or []:
            trait = FormTraitFactory()
            option = FormTraitOptionFactory(trait=trait, height_modifier_inches=move)
            CharacterFormValueFactory(form=form, trait=trait, option=option)

        seen = height + sum(move for move in moves or [] if move is not None)
        band = _band_at(seen - shift, low, high)
        self.assertEqual(get_apparent_height(sheet.character), (seen, band))
        hidden = hides and band == high
        self.assertEqual(get_apparent_build(sheet.character), None if hidden else build)

    @settings(max_examples=30)
    @given(
        height=st.integers(50, 85),
        own=st.sampled_from([0, -6]),
        shown=st.none() | st.sampled_from([0, -6]),
        claims_tall=st.booleans(),
    )
    # A woman of 64 inches is average and passes for an average man, who would be 70.
    @example(height=54, own=-6, shown=0, claims_tall=False)
    @example(height=64, own=-6, shown=0, claims_tall=True)
    # The mask tells the truth, so a look finds nothing.
    @example(height=64, own=-6, shown=-6, claims_tall=True)
    @example(height=64, own=-6, shown=None, claims_tall=True)
    def test_a_look_finds_a_masks_height_when_it_is_untrue_of_the_gender_shown(
        self, height: int, own: int, shown: int | None, claims_tall: bool
    ) -> None:
        flush_test_caches()
        low, high = _bands()
        sheet = CharacterSheetFactory(
            true_height_inches=height, gender=GenderFactory(key="own", height_shift_inches=own)
        )
        mask = PersonaFactory(character_sheet=sheet, name="Mask", is_fake_name=True)
        claimed = high if claims_tall else low
        DetailsBox.objects.create(
            persona=mask,
            shown_gender=None
            if shown is None
            else GenderFactory(key="shown", height_shift_inches=shown),
            shown_height_band=claimed,
        )

        true_band = _band_at(height - (own if shown is None else shown), low, high)

        self.assertEqual(
            BoxField.HEIGHT.value in revealable_detail_keys(sheet, persona=mask),
            true_band not in (None, claimed),
        )

    @settings(max_examples=20)
    @given(open_to_players=st.lists(st.booleans(), max_size=4))
    @example(open_to_players=[True, False])
    def test_creation_offers_only_what_is_marked_selectable(
        self, open_to_players: list[bool]
    ) -> None:
        flush_test_caches()
        HeightBand.objects.all().delete()
        Build.objects.all().delete()
        bands, builds = set(), set()
        for selectable in open_to_players:
            band = HeightBandFactory(is_cg_selectable=selectable)
            build = BuildFactory(is_cg_selectable=selectable)
            if selectable:
                bands.add(band.pk)
                builds.add(build.pk)
        self.assertEqual(set(get_cg_height_bands().values_list("pk", flat=True)), bands)
        self.assertEqual(set(get_cg_builds().values_list("pk", flat=True)), builds)

    @settings(max_examples=30)
    @given(minutes=st.none() | st.integers(-600, 600).filter(bool))
    @example(minutes=None)
    @example(minutes=60)
    @example(minutes=-60)
    def test_a_temporary_change_shows_until_it_ends(self, minutes: int | None) -> None:
        flush_test_caches()
        sheet = CharacterSheetFactory()
        hair = FormTraitFactory(name="hair_color")
        black, blonde = (FormTraitOptionFactory(trait=hair, name=n) for n in ("black", "blonde"))
        form = CharacterFormFactory(character=sheet)
        CharacterFormValueFactory(form=form, trait=hair, option=black)
        CharacterFormStateFactory(character=sheet, active_form=form)
        if minutes is None:
            lasts = {"duration_type": DurationType.UNTIL_REMOVED}
        else:
            lasts = {
                "duration_type": DurationType.REAL_TIME,
                "expires_at": timezone.now() + timedelta(minutes=minutes),
            }
        change = TemporaryFormChangeFactory(character=sheet, trait=hair, option=blonde, **lasts)

        ended = minutes is not None and minutes < 0
        self.assertEqual(change.is_expired(), ended)
        self.assertEqual(list(TemporaryFormChange.objects.active()), [] if ended else [change])
        self.assertEqual(get_apparent_form(sheet.character), {hair: black if ended else blonde})


colors = st.one_of(
    st.text(alphabet=string.hexdigits, min_size=6, max_size=6).map(lambda digits: f"#{digits}"),
    st.text(alphabet="#" + string.hexdigits + "gz; ", max_size=9),
)


class AnOptionsColor(HypothesisTestCase):
    @given(color=colors)
    @example(color="")
    @example(color="#7a3220")
    @example(color="red")
    @example(color="#abc")
    @example(color="7a3220")
    @example(color="#7a322g")
    @example(color="#7a3220;")
    def test_a_color_is_blank_or_a_hash_and_six_hex_digits(self, color: str) -> None:
        option = FormTraitOption(name="auburn", display_name="Auburn", color_hex=color)
        well_formed = color == "" or (
            len(color) == 7 and color[0] == "#" and set(color[1:]) <= set(string.hexdigits)
        )
        refused: set[str] = set()
        try:
            option.clean_fields(exclude=["trait"])
        except ValidationError as error:
            refused = set(error.message_dict)
        self.assertEqual(refused, set() if well_formed else {"color_hex"})


NAMES = ("black", "red", "gray", "uncanny")
# What one species in the line says of the trait: nothing at all, or the options it lists.
listings = st.none() | st.sets(st.sampled_from(NAMES))


def _with_no_option_listed_twice(
    line: list[set[str] | None], base: list[set[str] | None] | None
) -> tuple[list[set[str] | None], list[set[str] | None] | None]:
    """The same species with each option left on the first of them that lists it."""
    used: set[str] = set()
    kept: list[set[str] | None] = []
    for listing in [*line, *(base or [])]:
        kept.append(None if listing is None else listing - used)
        used |= listing or set()
    return kept[: len(line)], kept[len(line) :] if base is not None else None


class WhatCreationOffersASpecies(HypothesisTestCase):
    @settings(max_examples=30)
    @given(
        line=st.lists(listings, min_size=1, max_size=3),
        base=st.none() | listings.map(lambda listing: [listing]),
        available=st.booleans(),
    )
    # One species that lists nothing offers every option, unless it is not for creation.
    @example(line=[set()], base=None, available=True)
    @example(line=[set()], base=None, available=False)
    # Where parent and child both list some, the child's are offered.
    @example(line=[{"black"}, {"red"}], base=None, available=True)
    # A subspecies that lists its own narrows a parent that lists nothing.
    @example(line=[{"black"}, set()], base=None, available=True)
    # One that lists nothing keeps its parent's list.
    @example(line=[set(), {"red", "gray"}], base=None, available=True)
    # A trait only the parent has reaches the subspecies, unless it is not for creation.
    @example(line=[None, set()], base=None, available=True)
    @example(line=[None, set()], base=None, available=False)
    # A layered species takes its base species' colors.
    @example(line=[{"black"}], base=[{"red"}], available=True)
    @example(line=[{"uncanny", "red"}], base=None, available=True)
    def test_the_nearest_species_that_lists_options_decides(
        self,
        line: list[set[str] | None],
        base: list[set[str] | None] | None,
        available: bool,
    ) -> None:
        flush_test_caches()
        line, base = _with_no_option_listed_twice(line, base)
        trait = FormTraitFactory(name="hair_color")
        options = {name: FormTraitOptionFactory(trait=trait, name=name) for name in NAMES}
        trait.unnatural_option = options["uncanny"]
        trait.save()

        def make(listings_nearest_first: list[set[str] | None], *, layered: bool):
            parent = None
            for depth, listing in reversed(list(enumerate(listings_nearest_first))):
                parent = SpeciesFactory(parent=parent, is_layered=layered and depth == 0)
                if listing is not None:
                    row = SpeciesFormTraitFactory(
                        species=parent, trait=trait, is_available_in_cg=available
                    )
                    row.set_allowed_options([options[name] for name in listing])
            return parent

        species = make(line, layered=base is not None)
        # A trait of the species' own is offered beside whatever its parents have.
        tail = FormTraitFactory(name="tail")
        tufted = FormTraitOptionFactory(trait=tail, name="tufted")
        SpeciesFormTraitFactory(species=species, trait=tail)
        base_species = make(base, layered=False) if base is not None else None

        offered = get_cg_form_options(species, base_species)

        self.assertEqual(offered.pop(tail), [tufted])
        nearest_first = [*(base or []), *line]
        if not available or all(listing is None for listing in nearest_first):
            self.assertEqual(offered, {})
            return
        names = next((listing for listing in nearest_first if listing), set(NAMES))
        self.assertCountEqual(
            [option.name for option in offered[trait]], sorted(names - {"uncanny"})
        )
