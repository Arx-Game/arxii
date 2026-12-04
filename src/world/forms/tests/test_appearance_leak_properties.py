"""Fuzz: nothing a face changes or hides reaches a viewer who has not passed (#5403).

The rule, from the spec's test seams:

    Property: for any persona, viewer and cover, no output to a viewer who has not passed
    contains a value the persona changed or hid.

A character has real values, each a word nothing else uses. A generated face (the primary one
or a mask, with or without a kit disguise at any concealment level) claims some details, says
how it hides some features and has clothing over some. Which real words must be absent is
worked out here from the spec's rules, never by asking the code under test:

- a mask's box is its own: a line it never filled reads unknown, so the real species, gender,
  age, height, pronouns, eyes, hair and skin never appear;
- a body feature is physical, so a mask shows it unless the mask changes or hides it;
- a kit disguise lays over the persona, so a line it fills replaces the real one;
- a hidden or covered trait shows no value at all, and the strongest concealment shows none.
"""

from __future__ import annotations

from dataclasses import dataclass

from hypothesis import given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from core.testing import flush_test_caches
from world.character_sheets.factories import CharacterSheetFactory, GenderFactory
from world.forms.factories import (
    CharacterFormFactory,
    CharacterFormStateFactory,
    CharacterFormValueFactory,
    FormTraitFactory,
    FormTraitOptionFactory,
    HeightBandFactory,
    PersonaTraitDescriptorFactory,
    SpeciesFormTraitFactory,
)
from world.forms.models import (
    ConcealmentLevel,
    DetailsBox,
    FormType,
    HeightBand,
    HiddenFeature,
    TraitType,
)
from world.forms.services import apply_disguise, get_presented_appearance
from world.forms.services.appearance import presented_traits, resolve_appearance, shown_claims
from world.items.constants import BodyRegion, EquipmentLayer
from world.items.factories import (
    EquippedItemFactory,
    ItemInstanceFactory,
    ItemTemplateFactory,
    TemplateSlotFactory,
)
from world.scenes.factories import PersonaFactory
from world.species.factories import SpeciesFactory

REGIONS = {
    "eye_color": BodyRegion.FACE,
    "hair_color": BodyRegion.HEAD,
    "skin_tone": BodyRegion.TORSO,
    "tail": BodyRegion.BACK,
}
FEATURE = "tail"
REAL_AGE = 47

trait_faces = st.fixed_dictionaries(
    {
        "persona": st.sampled_from(["blank", "claimed", "hidden", "claimed_hidden"]),
        "kit": st.sampled_from(["blank", "filled", "hidden"]),
        "covered": st.booleans(),
    }
)
faces = st.fixed_dictionaries(
    {
        "masked": st.booleans(),
        "disguise": st.sampled_from([None, *ConcealmentLevel.values]),
        "persona_lines": st.booleans(),
        "kit_lines": st.booleans(),
        **dict.fromkeys(REGIONS, trait_faces),
    }
)


def _token(kind: str, trait: str) -> str:
    return f"Q{kind}{trait.replace('_', '')}z"


@dataclass(frozen=True)
class _Rows:
    """The rows one example authored, by trait name and by whose value they are."""

    traits: dict
    options: dict
    species: dict
    genders: dict
    bands: dict


class NothingChangedOrHiddenIsShown(HypothesisTestCase):
    def _build(self, face: dict):
        HeightBand.objects.all().delete()
        bands = {
            name: HeightBandFactory(
                name=f"q{name}band",
                display_name=f"Q{name}bandz",
                min_inches=low,
                max_inches=low + 9,
            )
            for name, low in (("real", 60), ("claim", 100), ("kit", 140))
        }
        species = {n: SpeciesFactory(name=f"Q{n}speciesz") for n in ("real", "claim", "kit")}
        genders = {
            n: GenderFactory(key=f"q{n}gender", display_name=f"Q{n}genderz")
            for n in ("real", "claim", "kit")
        }
        sheet = CharacterSheetFactory(
            species=species["real"],
            gender=genders["real"],
            matured_years=REAL_AGE,
            withered_years=0,
            true_height_inches=65,
            pronoun_subject="qzesubject",
            pronoun_object="qzeobject",
            pronoun_possessive="qzepossessive",
        )
        true_form = CharacterFormFactory(character=sheet, form_type=FormType.TRUE)
        CharacterFormStateFactory(character=sheet, active_form=true_form)

        traits, options = {}, {}
        for name, region in REGIONS.items():
            trait = FormTraitFactory(
                name=name,
                display_name=_token("label", name),
                trait_type=TraitType.FEATURE if name == FEATURE else TraitType.COLOR,
                body_region=region if face[name]["covered"] else "",
                oddity_line=_token("oddity", name) if name == FEATURE else "",
            )
            traits[name] = trait
            options[name] = {
                kind: FormTraitOptionFactory(
                    trait=trait, name=f"{kind}_{name}", display_name=_token(kind, name)
                )
                for kind in ("real", "claim", "kit")
            }
            CharacterFormValueFactory(form=true_form, trait=trait, option=options[name]["real"])
            SpeciesFormTraitFactory(species=species["real"], trait=trait)
            if name != FEATURE:
                SpeciesFormTraitFactory(species=species["claim"], trait=trait)
            PersonaTraitDescriptorFactory(
                persona=sheet.primary_persona, trait=trait, text=_token("words", name)
            )
            if face[name]["covered"]:
                template = ItemTemplateFactory(is_revealing=False)
                TemplateSlotFactory(
                    template=template, body_region=region, equipment_layer=EquipmentLayer.BASE
                )
                EquippedItemFactory(
                    character=sheet,
                    item_instance=ItemInstanceFactory(
                        template=template, holder_character_sheet=sheet
                    ),
                    body_region=region,
                    equipment_layer=EquipmentLayer.BASE,
                )
        sheet.character.equipped_items.invalidate()

        rows = _Rows(traits, options, species, genders, bands)
        if face["masked"]:
            self._wear_mask(sheet, face, rows)
        if face["disguise"] is not None:
            self._wear_kit(sheet, face, rows)
        return sheet

    def _wear_mask(self, sheet, face: dict, rows: _Rows) -> None:
        persona = PersonaFactory(character_sheet=sheet, name="Mask", is_fake_name=True)
        sheet.active_persona = persona
        sheet.save(update_fields=["active_persona"])
        claims = (
            {
                "shown_species": rows.species["claim"],
                "shown_gender": rows.genders["claim"],
                "shown_age": 23,
                "shown_height_band": rows.bands["claim"],
            }
            if face["persona_lines"]
            else {}
        )
        box = DetailsBox.objects.create(persona=persona, **claims)
        for name, trait in rows.traits.items():
            choice = face[name]["persona"]
            if choice.startswith("claimed"):
                PersonaTraitDescriptorFactory(
                    persona=persona, trait=trait, option=rows.options[name]["claim"], text=""
                )
            if choice.endswith("hidden"):
                HiddenFeature.objects.create(box=box, trait=trait, how="how")

    def _wear_kit(self, sheet, face: dict, rows: _Rows) -> None:
        kit = CharacterFormFactory(character=sheet, form_type=FormType.DISGUISE)
        claims = (
            {
                "shown_species": rows.species["kit"],
                "shown_gender": rows.genders["kit"],
                "shown_age": 31,
                "shown_height_band": rows.bands["kit"],
            }
            if face["kit_lines"]
            else {}
        )
        box = DetailsBox.objects.create(disguise_form=kit, **claims)
        for name, trait in rows.traits.items():
            if face[name]["kit"] == "filled":
                CharacterFormValueFactory(form=kit, trait=trait, option=rows.options[name]["kit"])
            elif face[name]["kit"] == "hidden":
                HiddenFeature.objects.create(box=box, trait=trait, how="how")
        apply_disguise(sheet.character, kit, concealment_level=face["disguise"])

    def _everything_sent(self, sheet) -> str:
        """Every string a viewer who has passed nothing can be given."""
        appearance = resolve_appearance(sheet)
        words = [f"{line.label}|{line.value}|{line.real}" for line in appearance.box]
        words += [line.text for line in appearance.oddities]
        for traits in (
            appearance.traits,
            presented_traits(sheet),
            get_presented_appearance(sheet.character),
        ):
            words += [f"{t.normalized}|{t.descriptor}|{t.display}" for t in traits]
        for claims in (appearance.claims, shown_claims(sheet)):
            words += [
                claims.species.name if claims.species else "",
                claims.gender.display_name if claims.gender else "",
                f"age:{claims.age}",
                claims.height_band.display_name if claims.height_band else "",
                claims.pronouns.subject,
                claims.pronouns.object,
                claims.pronouns.possessive,
            ]
        return "\n".join(words)

    def _forbidden(self, face: dict) -> list[str]:
        """The words the spec says this face keeps from a viewer who has not passed."""
        disguised = face["disguise"] is not None
        full = face["disguise"] == ConcealmentLevel.FULL
        words: list[str] = []
        if face["masked"] or full or (disguised and face["kit_lines"]):
            words += ["Qrealspeciesz", "Qrealgenderz", f"age:{REAL_AGE}", f"|{REAL_AGE}|"]
            words.append("Qrealbandz")
        if face["masked"] or full:
            words += ["qzesubject", "qzeobject", "qzepossessive"]
        for name in REGIONS:
            state = face[name]
            kit = state["kit"] if disguised else "blank"
            persona = state["persona"] if face["masked"] else "blank"
            hidden = kit == "hidden" or (persona.endswith("hidden") and kit != "filled")
            nothing_shows = full or hidden or state["covered"]
            if nothing_shows:
                words += [_token(kind, name) for kind in ("real", "claim", "kit", "words")]
                words.append(_token("oddity", name))
                continue
            changed = kit == "filled" or persona.startswith("claimed")
            if changed or (face["masked"] and name != FEATURE):
                words.append(_token("real", name))
            # The real face's words belong to the real face and to the value they describe.
            if face["masked"] or kit == "filled":
                words.append(_token("words", name))
            if face["disguise"] == ConcealmentLevel.DESCRIPTOR:
                words.append(_token("words", name))
        return words

    @settings(max_examples=60, deadline=None)
    @given(faces)
    def test_a_viewer_who_has_not_passed_reads_nothing_changed_or_hidden(self, face) -> None:
        flush_test_caches()
        sheet = self._build(face)

        sent = self._everything_sent(sheet)

        for word in self._forbidden(face):
            self.assertNotIn(word, sent)
        # The property is not met by sending nothing: an untouched face shows the real body.
        untouched = not face["masked"] and face["disguise"] is None
        for name in REGIONS:
            if untouched and not face[name]["covered"] and name != FEATURE:
                self.assertIn(_token("real", name), sent)
