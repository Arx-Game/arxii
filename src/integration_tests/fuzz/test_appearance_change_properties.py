"""Fuzz: dyeing, blending and washing out leave the look the rules describe (#5697).

The rules, from the docstrings of ``world.forms.services`` and ``docs/systems/forms.md``:

- A true form is made once, and "the initial value is also the natural baseline".
- ``change_appearance``: "a real, in-place change"; "only ``is_cosmetic`` traits are
  editable; the natural baseline is preserved, the active persona's descriptor is updated, and
  the change is logged". A descriptor of None is "untouched" and an empty one is cleared.
- "``blend=True`` ADDS the new option to the current look instead of replacing it": the value
  moves to the trait's composite option and its colors are kept in order. "Blending a color
  already in the mix is a no-op", and a color over itself mixes nothing. "A non-blend change
  clears any components." A blend is refused on a trait with no composite option.
- ``reset_trait_to_natural`` restores "its natural (origin) value ... the blend components go
  too".
- A blend reads as "the components joined by hyphens". A described trait reads "Grey (grey as
  a winter sea)", or "the value alone with no description".
"""

from __future__ import annotations

from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from core.testing import flush_test_caches
from world.character_sheets.factories import CharacterSheetFactory
from world.forms.factories import FormTraitFactory, FormTraitOptionFactory
from world.forms.models import (
    AppearanceChangeLog,
    CharacterForm,
    CharacterFormState,
    CharacterFormValue,
    FormType,
    PersonaTraitDescriptor,
)
from world.forms.services import (
    NonCosmeticTraitError,
    TraitNotBlendableError,
    change_appearance,
    create_true_form,
    get_presented_appearance,
    reset_trait_to_natural,
)
from world.forms.types import described_value

COLORS = ("Black", "Red", "Blue")
DYE, BLEND, WASH = "dye", "blend", "wash"

words = st.none() | st.sampled_from(["", "   ", "Robin's-egg", " like embers "])
steps = st.lists(
    st.one_of(
        st.tuples(st.sampled_from([DYE, BLEND]), st.sampled_from(COLORS), words),
        st.just((WASH, "", None)),
    ),
    max_size=6,
)


class HairThroughAnyRunOfDyes(HypothesisTestCase):
    @settings(max_examples=50)
    @given(natural=st.sampled_from(COLORS), steps=steps)
    @example(natural="Black", steps=[(DYE, "Blue", "Robin's-egg"), (WASH, "", None)])
    @example(natural="Black", steps=[(DYE, "Blue", "Robin's-egg"), (DYE, "Blue", "")])
    @example(natural="Black", steps=[(DYE, "Blue", "Robin's-egg"), (DYE, "Red", None)])
    @example(natural="Black", steps=[(BLEND, "Red", None), (BLEND, "Red", None), (WASH, "", None)])
    @example(natural="Black", steps=[(BLEND, "Red", None), (BLEND, "Blue", None)])
    @example(natural="Black", steps=[(BLEND, "Red", None), (DYE, "Blue", None)])
    @example(natural="Black", steps=[(BLEND, "Black", None)])
    def test_the_look_follows_every_step_and_the_natural_color_stays(
        self, natural: str, steps: list[tuple[str, str, str | None]]
    ) -> None:
        flush_test_caches()
        sheet = CharacterSheetFactory()
        character, persona = sheet.character, sheet.primary_persona
        hair = FormTraitFactory(name="hair_color", is_cosmetic=True)
        options = {
            name: FormTraitOptionFactory(trait=hair, name=name.lower(), display_name=name)
            for name in (*COLORS, "Multihued")
        }
        hair.composite_option = options["Multihued"]
        hair.save()
        form = create_true_form(character, {hair: options[natural]})
        self.assertEqual((form.form_type, form.character), (FormType.TRUE, sheet))
        self.assertEqual(CharacterFormState.objects.get(character=sheet).active_form, form)

        mix = [natural]
        text = ""
        for kind, color, said in steps:
            logged = AppearanceChangeLog.objects.count()
            was = CharacterFormValue.objects.get(form=form, trait=hair).option
            if kind == WASH:
                reset_trait_to_natural(character, hair, persona=persona)
                mix = [natural]
                # What becomes of the words when a dye is washed out is written nowhere.
                row = PersonaTraitDescriptor.objects.filter(persona=persona, trait=hair).first()
                text = row.text if row is not None else ""
            else:
                change_appearance(
                    character,
                    hair,
                    options[color],
                    persona=persona,
                    descriptor=said,
                    note="<stylist>",
                    blend=kind == BLEND,
                )
                if kind == DYE:
                    mix = [color]
                elif color not in mix:
                    mix = [*mix, color]
                text_before, text = text, text if said is None else said.strip()
                self.assertEqual(AppearanceChangeLog.objects.count(), logged + 1)
                log = AppearanceChangeLog.objects.latest("pk")
                self.assertEqual((log.from_option, log.to_option), (was, options[color]))
                self.assertEqual((log.from_text, log.to_text), (text_before, text))
                self.assertEqual((log.note, log.actor_persona), ("<stylist>", persona))

            value = CharacterFormValue.objects.get(form=form, trait=hair)
            self.assertEqual(value.natural_option, options[natural])
            self.assertEqual(value.option, options[mix[0] if len(mix) == 1 else "Multihued"])
            (shown,) = get_presented_appearance(character)
            plain = "-".join(mix)
            self.assertEqual((shown.normalized, shown.descriptor), (plain, text))
            self.assertEqual(shown.display, f"{plain} ({text})" if text else plain)

    def test_what_cannot_be_changed_or_blended_is_refused(self) -> None:
        sheet = CharacterSheetFactory()
        fixed = FormTraitFactory(name="height", is_cosmetic=False)
        plain = FormTraitFactory(name="hair_style", is_cosmetic=True)
        tall, short = (FormTraitOptionFactory(trait=fixed, name=n) for n in ("tall", "short"))
        loose, braided = (FormTraitOptionFactory(trait=plain, name=n) for n in ("loose", "braid"))
        form = create_true_form(sheet.character, {fixed: tall, plain: loose})
        persona = sheet.primary_persona

        with self.assertRaises(NonCosmeticTraitError):
            change_appearance(sheet.character, fixed, short, persona=persona)
        with self.assertRaises(TraitNotBlendableError):
            change_appearance(sheet.character, plain, braided, persona=persona, blend=True)
        with self.assertRaises(ValueError):
            change_appearance(sheet.character, plain, short, persona=persona)
        # A second true form is refused, and the first is kept.
        with self.assertRaises(ValueError):
            create_true_form(sheet.character, {plain: braided})

        self.assertEqual(CharacterForm.objects.get(character=sheet), form)
        self.assertEqual({v.option for v in form.values.all()}, {tall, loose})
        self.assertFalse(AppearanceChangeLog.objects.exists())

    @given(value=st.text(min_size=1, max_size=12), said=st.text(max_size=20))
    @example(value="Grey", said="grey as a winter sea")
    @example(value="Grey", said="   ")
    def test_a_description_follows_the_value_in_brackets(self, value: str, said: str) -> None:
        read = described_value(value, said)
        self.assertTrue(read.startswith(value))
        if said.strip():
            self.assertEqual(read.removeprefix(value).replace(said.strip(), "", 1), " ()")
        else:
            self.assertEqual(read, value)
