"""Fuzz: nothing a face changes or hides reaches a viewer who has not passed (#5403).

The rule, from the spec's test seams:

    Property: for any persona, viewer and cover, no output to a viewer who has not passed
    contains a value the persona changed or hid.

A character has real values, each a word nothing else uses. The body may be shapeshifted or
temporarily changed. A generated face (the primary one or a mask, with or without a kit disguise
at any concealment level) claims some details, describes some in its own words, says how it
hides some features, a marking or a Mage Scar, and has clothing over some. The read goes through
the resolver, the web sheet's appearance section, and look and glance (their text and their web
data). Which words must be absent is worked out here from the spec's rules, never by asking the
code under test:

- a mask's box is its own: a line it never filled reads unknown, so the real species, gender,
  age, height, pronouns, eyes, hair and skin never appear;
- a body feature is physical, so a mask shows it unless the mask changes or hides it;
- a kit disguise lays over the persona, so a line it fills replaces the real one;
- a hidden or covered trait shows no value at all, and the strongest concealment shows none;
- a changed body replaces the real value, and a form that says nothing about a trait leaves it;
- a marking or scar the persona says how it hides is not shown, a kit disguise shows its own
  markings in place of the body's, and the strongest concealment hides body scars;
- a reveal never uncovers what only clothing covers, for a viewer with some details or for one
  who knows who is under the mask;
- a mask never gives the character's real name, and only the face being worn is answered when
  a look or glance names a persona;
- a failed look roll reads the same as a look at a character who does not have the hidden
  marking or scar at all.
"""

from __future__ import annotations

from dataclasses import dataclass
import json

from evennia.objects.models import ObjectDB
from hypothesis import given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from actions.definitions.perception import LOOK_NOT_VISIBLE_MESSAGE, GlanceAction, LookAction
from core.testing import flush_test_caches
from evennia_extensions.factories import ObjectDBFactory
from world.character_sheets.factories import CharacterSheetFactory, GenderFactory
from world.character_sheets.models import CharacterSheet
from world.character_sheets.serializers import _build_appearance, get_character_sheet_queryset
from world.checks.factories import CheckTypeFactory
from world.checks.perception_constants import PERCEPTION_CHECK_TYPE_NAME
from world.checks.test_helpers import force_every_check_outcome
from world.conditions.factories import ConditionInstanceFactory, ConditionTemplateFactory
from world.conditions.models import ConditionInstance
from world.forms.constants import MarkingKind
from world.forms.factories import (
    CharacterFormFactory,
    CharacterFormStateFactory,
    CharacterFormValueFactory,
    FormTraitFactory,
    FormTraitOptionFactory,
    HeightBandFactory,
    PersonaTraitDescriptorFactory,
    SpeciesFormTraitFactory,
    TemporaryFormChangeFactory,
)
from world.forms.models import (
    ConcealmentLevel,
    DetailsBox,
    FormMarking,
    FormType,
    HeightBand,
    HiddenFeature,
    LookResult,
    TraitType,
)
from world.forms.services import apply_disguise, get_presented_appearance, switch_form
from world.forms.services.appearance import presented_traits, resolve_appearance, shown_claims
from world.forms.services.markings import grant_marking
from world.forms.types import AppearanceReveal, trait_detail_key
from world.items.constants import BodyRegion, EquipmentLayer
from world.items.factories import (
    EquippedItemFactory,
    ItemInstanceFactory,
    ItemTemplateFactory,
    TemplateSlotFactory,
)
from world.magic.factories import MagicalAlterationTemplateFactory
from world.scenes.factories import PersonaFactory
from world.scenes.services import active_persona_for_sheet
from world.species.factories import SpeciesFactory
from world.traits.factories import CheckSystemSetupFactory, ensure_level_ladder
from world.traits.models import CheckOutcome

REGIONS = {
    "eye_color": BodyRegion.FACE,
    "hair_color": BodyRegion.HEAD,
    "skin_tone": BodyRegion.TORSO,
    "tail": BodyRegion.BACK,
}
FEATURE = "tail"
REAL_AGE = 47
MARKING = "Qmarkingz"
SCAR = "Qscarz"
REAL_NAME = "Qrealnamez"
# Every word that stands for a value of one trait.
VALUE_KINDS = ("real", "claim", "kit", "words", "maskwords", "shift", "temp")

trait_faces = st.fixed_dictionaries(
    {
        "persona": st.sampled_from(
            ["blank", "claimed", "claimed_words", "words", "hidden", "claimed_hidden"]
        ),
        "kit": st.sampled_from(["blank", "filled", "hidden"]),
        "covered": st.booleans(),
        "shifted": st.booleans(),
        "temporary": st.booleans(),
    }
)
faces = st.fixed_dictionaries(
    {
        "masked": st.booleans(),
        "disguise": st.sampled_from([None, *ConcealmentLevel.values]),
        "persona_lines": st.booleans(),
        "kit_lines": st.booleans(),
        # A shapeshift whose form may say nothing about some or all of the traits.
        "shapeshifted": st.booleans(),
        # Whether the mask says how it hides the body's marking, and its Mage Scar.
        "hides_marking": st.booleans(),
        "hides_scar": st.booleans(),
        # The traits whose real value one viewer has turned up.
        "revealed": st.sets(st.sampled_from(list(REGIONS))),
        **dict.fromkeys(REGIONS, trait_faces),
    }
)


def _token(kind: str, trait: str) -> str:
    return f"Q{kind}{trait.replace('_', '')}z"


def _body_kind(face: dict, name: str) -> str:
    """Which word the body itself carries for a trait."""
    if face[name]["temporary"]:
        return "temp"
    if face["shapeshifted"] and face[name]["shifted"]:
        return "shift"
    return "real"


def _hidden(face: dict, name: str) -> bool:
    """Whether the face says it hides the trait. A part the kit fills is the kit's part."""
    kit = face[name]["kit"] if face["disguise"] is not None else "blank"
    persona = face[name]["persona"] if face["masked"] else "blank"
    return kit == "hidden" or (persona.endswith("hidden") and kit != "filled")


def _trait_words(entries: list) -> str:
    return "\n".join(f"{entry['trait']}|{entry['value']}" for entry in entries)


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
        sheet.character.db_key = REAL_NAME
        sheet.character.save()
        primary = sheet.primary_persona
        primary.name = REAL_NAME
        primary.save(update_fields=["name"])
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
                for kind in ("real", "claim", "kit", "shift", "temp")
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
        marking = grant_marking(
            sheet, body_region=BodyRegion.NECK, kind=MarkingKind.values[0], name=MARKING
        )
        scar = MagicalAlterationTemplateFactory(
            condition_template=ConditionTemplateFactory(
                name="<scar>", is_visible_to_others=True, observer_description=SCAR
            )
        )
        ConditionInstanceFactory(target=sheet.character, condition=scar.condition_template)
        self._change_body(sheet, face, rows)
        if face["masked"]:
            mask = self._wear_mask(sheet, face, rows)
            if face["hides_marking"]:
                HiddenFeature.objects.create(box=mask, marking=marking, how="how")
            if face["hides_scar"]:
                HiddenFeature.objects.create(box=mask, scar_template=scar, how="how")
        if face["disguise"] is not None:
            self._wear_kit(sheet, face, rows)
        return sheet, rows

    def _change_body(self, sheet, face: dict, rows: _Rows) -> None:
        if face["shapeshifted"]:
            form = CharacterFormFactory(character=sheet, form_type=FormType.ALTERNATE)
            for name, trait in rows.traits.items():
                if face[name]["shifted"]:
                    CharacterFormValueFactory(
                        form=form, trait=trait, option=rows.options[name]["shift"]
                    )
            switch_form(sheet.character, form)
        for name, trait in rows.traits.items():
            if face[name]["temporary"]:
                TemporaryFormChangeFactory(
                    character=sheet, trait=trait, option=rows.options[name]["temp"]
                )

    def _wear_mask(self, sheet, face: dict, rows: _Rows) -> DetailsBox:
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
            option = rows.options[name]["claim"] if choice.startswith("claimed") else None
            text = _token("maskwords", name) if choice.endswith("words") else ""
            if option is not None or text:
                PersonaTraitDescriptorFactory(
                    persona=persona, trait=trait, option=option, text=text
                )
            if choice.endswith("hidden"):
                HiddenFeature.objects.create(box=box, trait=trait, how="how")
        return box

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

    def _forbidden_fields(self, face: dict) -> list[str]:
        """The claims the spec says this face keeps from a viewer who has not passed."""
        disguised = face["disguise"] is not None
        full = face["disguise"] == ConcealmentLevel.FULL
        words: list[str] = []
        if face["masked"] or full or (disguised and face["kit_lines"]):
            words += ["Qrealspeciesz", "Qrealgenderz", f"age:{REAL_AGE}", f"|{REAL_AGE}|"]
            words.append("Qrealbandz")
        if face["masked"] or full:
            words += ["qzesubject", "qzeobject", "qzepossessive"]
        return words

    def _forbidden_trait(self, face: dict, name: str) -> list[str]:
        """The words for one trait that must not reach a viewer who has not passed."""
        state = face[name]
        full = face["disguise"] == ConcealmentLevel.FULL
        if full or _hidden(face, name) or state["covered"]:
            return [_token(kind, name) for kind in (*VALUE_KINDS, "oddity")]
        kit_filled = face["disguise"] is not None and state["kit"] == "filled"
        claimed = face["masked"] and state["persona"].startswith("claimed")
        described = face["masked"] and state["persona"].endswith("words")
        body = _body_kind(face, name)
        kinds: set[str] = set()
        if kit_filled or claimed or body != "real":
            kinds.add("real")
        if face["masked"] and name != FEATURE:
            kinds.add("real")
        # A claim or the kit replaces the body, changed or not.
        if kit_filled or claimed:
            kinds |= {"shift", "temp"}
        kinds |= {"shift", "temp"} - {body}
        # The real face's words belong to the real face and to the value they describe.
        descriptor_hidden = face["disguise"] == ConcealmentLevel.DESCRIPTOR
        if face["masked"] or kit_filled or body != "real" or descriptor_hidden:
            kinds.add("words")
        if not described or kit_filled or descriptor_hidden:
            kinds.add("maskwords")
        return [_token(kind, name) for kind in sorted(kinds)]

    def _in_a_room(self, character):
        room = ObjectDBFactory(db_key="Hall", db_typeclass_path="typeclasses.rooms.Room")
        character.location = room
        character.save()
        return room

    def _stranger_in(self, room):
        viewer = CharacterSheetFactory().character
        viewer.location = room
        viewer.save()
        return viewer

    def _sent_by_look_and_glance(self, viewer, **target) -> str:
        """Everything look and glance send ``viewer`` about the target named by ``target``."""
        sent: list[str] = []
        for action in (LookAction(), GlanceAction()):
            result = action.run(viewer, **target)
            self.assertTrue(result.success, result.message)
            sent += [result.message, json.dumps(result.data)]
            sent += [
                f"{line['label']}|{line['value']}|{line['real']}|"
                for line in result.data["character_look"]["box"]
            ]
        return "\n".join(sent)

    def _check_look_and_glance(self, sheet, face: dict) -> None:
        """What a stranger in the room, who has passed no roll, is sent by look and glance."""
        room = self._in_a_room(sheet.character)
        viewer = self._stranger_in(room)
        worn = active_persona_for_sheet(sheet)
        sent = "\n".join(
            [
                self._sent_by_look_and_glance(viewer, target=sheet.character),
                self._sent_by_look_and_glance(viewer, target_persona_id=worn.pk),
            ]
        )
        # With no Perception check set up, nothing was rolled, so nothing was passed.
        self.assertFalse(LookResult.objects.exists())

        forbidden = self._forbidden_fields(face)
        if f"|{REAL_AGE}|" in forbidden:
            forbidden += [f"Age: {REAL_AGE}", f"({REAL_AGE})"]
        for name in REGIONS:
            forbidden += self._forbidden_trait(face, name)
        if face["masked"]:
            forbidden.append(REAL_NAME)
        if self._marking_kept_from_a_stranger(face):
            forbidden.append(MARKING)
        if self._scar_kept_from_a_stranger(face):
            forbidden.append(SCAR)
        for word in forbidden:
            self.assertNotIn(word, sent)
        # An untouched face shows its marking and its scar.
        if not face["masked"] and face["disguise"] is None:
            self.assertIn(MARKING, sent)
            self.assertIn(SCAR, sent)

        self._check_other_faces_are_refused(viewer, sheet, face)
        self._check_a_failed_roll_tells_nothing(room, sheet, face)

    def _marking_kept_from_a_stranger(self, face: dict) -> bool:
        return face["disguise"] is not None or (face["masked"] and face["hides_marking"])

    def _scar_kept_from_a_stranger(self, face: dict) -> bool:
        full = face["disguise"] == ConcealmentLevel.FULL
        return full or (face["masked"] and face["hides_scar"])

    def _check_other_faces_are_refused(self, viewer, sheet, face: dict) -> None:
        """A face of the character that is not the one worn gets nothing."""
        other = (
            sheet.primary_persona
            if face["masked"]
            else PersonaFactory(character_sheet=sheet, name="Old mask", is_fake_name=True)
        )
        for action in (LookAction(), GlanceAction()):
            result = action.run(viewer, target_persona_id=other.pk)
            self.assertEqual((result.success, result.message), (False, LOOK_NOT_VISIBLE_MESSAGE))
            self.assertFalse(result.data)

    def _check_a_failed_roll_tells_nothing(self, room, sheet, face: dict) -> None:
        """A failed roll reads the same with the hidden marking and scar as without them."""
        CheckSystemSetupFactory.create()
        ensure_level_ladder()
        CheckTypeFactory(name=PERCEPTION_CHECK_TYPE_NAME)
        failure = CheckOutcome.objects.get(name="Failure")
        with force_every_check_outcome(failure):
            with_them = self._sent_by_look_and_glance(
                self._stranger_in(room), target=sheet.character
            )

        if self._marking_kept_from_a_stranger(face):
            marking = FormMarking.objects.get(form__character=sheet, name=MARKING)
            HiddenFeature.objects.filter(marking=marking).delete()
            marking.delete()
        if self._scar_kept_from_a_stranger(face):
            HiddenFeature.objects.filter(scar_template__isnull=False).delete()
            for instance in ConditionInstance.objects.filter(target_id=sheet.pk):
                instance.delete()
        flush_test_caches()
        character = CharacterSheet.objects.get(pk=sheet.pk).character
        viewer = self._stranger_in(ObjectDB.objects.get(pk=room.pk))
        with force_every_check_outcome(failure):
            without_them = self._sent_by_look_and_glance(viewer, target=character)

        self.assertEqual(with_them, without_them)

    @settings(max_examples=60, deadline=None)
    @given(faces)
    def test_a_viewer_who_has_not_passed_reads_nothing_changed_or_hidden(self, face) -> None:
        flush_test_caches()
        sheet, rows = self._build(face)
        page = get_character_sheet_queryset().get(pk=sheet.pk)
        stranger = _build_appearance(page, reveal_identity=not face["masked"], privileged=False)

        sent = "\n".join([self._everything_sent(sheet), _trait_words(stranger["form_traits"])])

        for word in self._forbidden_fields(face):
            self.assertNotIn(word, sent)
        for name in REGIONS:
            for word in self._forbidden_trait(face, name):
                self.assertNotIn(word, sent)
        # The property is not met by sending nothing: an untouched face shows the body.
        untouched = not face["masked"] and face["disguise"] is None
        for name in REGIONS:
            if untouched and not face[name]["covered"]:
                self.assertIn(_token(_body_kind(face, name), name), sent)

        self._check_partial_reveal(sheet, rows, face)
        if face["masked"] and face["disguise"] is None:
            self._check_seen_through(page, face)
        self._check_look_and_glance(sheet, face)

    def _check_partial_reveal(self, sheet, rows: _Rows, face: dict) -> None:
        """A key opens its own detail only, and never what only clothing covers."""
        keys = frozenset(trait_detail_key(rows.traits[name].pk) for name in face["revealed"])
        appearance = resolve_appearance(sheet, reveal=AppearanceReveal(keys=keys))
        words = [f"{line.label}|{line.value}|{line.real}" for line in appearance.box]
        words += [line.text for line in appearance.oddities]
        words += [f"{t.normalized}|{t.descriptor}|{t.display}" for t in appearance.traits]
        sent = "\n".join(words)

        for word in self._forbidden_fields(face):
            self.assertNotIn(word, sent)
        for name in REGIONS:
            if name not in face["revealed"]:
                forbidden = self._forbidden_trait(face, name)
            elif face[name]["covered"] and not _hidden(face, name):
                forbidden = [_token(kind, name) for kind in VALUE_KINDS]
            else:
                continue
            for word in forbidden:
                self.assertNotIn(word, sent)

    def _check_seen_through(self, page, face: dict) -> None:
        """Knowing who is under a mask does not see through clothing."""
        section = _build_appearance(page, reveal_identity=True, privileged=False)
        sent = _trait_words(section["form_traits"])
        for name in REGIONS:
            if face[name]["covered"]:
                for kind in VALUE_KINDS:
                    self.assertNotIn(_token(kind, name), sent)
            else:
                self.assertIn(_token(_body_kind(face, name), name), sent)
