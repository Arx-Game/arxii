"""Fuzz: taking on an alternate self and leaving it again (#5697).

The rules, from ``docs/systems/forms.md`` ("Alternate-self services") and the docstrings of
``world.forms.services``:

- Assuming "swaps form and/or persona, creates ... one modifier row per profile effect and one
  technique row per technique, and stores return anchors". It is "not gated by in_control".
- "Permanently-known techniques ... are left untouched"; "never grant an ultimate"; "no empty
  source leaks" when nothing was granted.
- "Idempotent on re-assume of the same alt-self". "Strictly-one-active": a different one is
  refused while one is worn, and grants nothing.
- A stat's value is the effect's own when the tuning is None or 1 and the assumption's
  multiplier is 1.0; otherwise effect x tuning x multiplier / 10, to the nearest whole.
- Reverting restores the form and the face worn before and takes back what was granted, and
  nothing else. The system path is refused while the character is not in control; removing the
  condition unblocks it.
- The player is told which techniques were gained and which were lost, and is told nothing
  when there were none.
"""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction

from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from core.testing import flush_test_caches
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.conditions.factories import ConditionCategoryFactory, ConditionTemplateFactory
from world.conditions.services import apply_condition, remove_condition
from world.forms.constants import TransformationCause
from world.forms.factories import (
    AlternateSelfFactory,
    CharacterFormFactory,
    CharacterFormStateFactory,
    FormCombatProfileEffectFactory,
    FormCombatProfileFactory,
)
from world.forms.models import ActiveAlternateSelf, AlternateSelf, CharacterFormState, FormType
from world.forms.services import (
    AlternateSelfActiveError,
    RevertBlockedError,
    revert_alternate_self,
)
from world.forms.services.transformation import trigger_transformation
from world.magic.factories import (
    CharacterTechniqueFactory,
    TechniqueFactory,
    UltimateTechniqueFactory,
)
from world.magic.models import CharacterTechnique
from world.mechanics.constants import SOURCE_TYPE_FORM
from world.mechanics.models import CharacterModifier, ModifierSource
from world.narrative.constants import NarrativeCategory
from world.narrative.models import NarrativeMessage
from world.scenes.factories import PersonaFactory
from world.scenes.services import active_persona_for_sheet, set_active_persona

NEW, KNOWN, ULTIMATE = "new", "known", "ultimate"


@dataclass(frozen=True)
class Self:
    """What one generated alternate self grants."""

    form: bool
    persona: bool
    effects: tuple[int, ...] | None
    techniques: tuple[str, ...]
    tuning: int | None = None


selves = st.builds(
    Self,
    form=st.booleans(),
    persona=st.booleans(),
    effects=st.none() | st.lists(st.integers(-40, 40), max_size=3).map(tuple),
    techniques=st.lists(st.sampled_from([NEW, KNOWN, ULTIMATE]), max_size=4).map(tuple),
    tuning=st.none() | st.integers(1, 30),
)
WAR_SHAPE = Self(form=True, persona=True, effects=(30, 7), techniques=(NEW, KNOWN, ULTIMATE))


def _held(sheet: CharacterSheet) -> dict[str, object]:
    """What the database holds of a character's shape, face, techniques and bonuses."""
    sheet.refresh_from_db(fields=["active_persona"])
    return {
        "form": CharacterFormState.objects.filter(character=sheet)
        .values_list("active_form", flat=True)
        .first(),
        "face": active_persona_for_sheet(sheet).pk,
        "techniques": set(
            CharacterTechnique.objects.filter(character=sheet).values_list(
                "technique__name", "source"
            )
        ),
        "bonuses": sorted(
            CharacterModifier.objects.filter(character=sheet).values_list("target", "value")
        ),
        "sources": ModifierSource.objects.count(),
    }


def _worn(sheet: CharacterSheet) -> tuple[int | None, int | None, int | None]:
    """The self she wears, and the form and face she goes back to, as the database holds them."""
    return ActiveAlternateSelf.objects.values_list(
        "alternate_self", "return_form", "return_persona"
    ).get(character=sheet)


class AnAlternateSelfComesAndGoes(HypothesisTestCase):
    def _make_self(self, sheet: CharacterSheet, spec: Self) -> AlternateSelf:
        shape = CharacterFormFactory(character=sheet, form_type=FormType.ALTERNATE)
        profile = None
        if spec.effects is not None:
            profile = FormCombatProfileFactory(form=shape)
            for value in spec.effects:
                FormCombatProfileEffectFactory(profile=profile, value=value)
        alt = AlternateSelfFactory(
            character=sheet,
            form=shape if spec.form else None,
            persona=PersonaFactory(character_sheet=sheet) if spec.persona else None,
            combat_profile=profile,
            tuning_value=spec.tuning,
        )
        for number, kind in enumerate(spec.techniques):
            name = f"<{kind} {number} of {alt.pk}>"
            make = UltimateTechniqueFactory if kind == ULTIMATE else TechniqueFactory
            technique = make(name=name)
            alt.techniques.add(technique)
            if kind == KNOWN:
                CharacterTechniqueFactory(character=sheet, technique=technique, source=None)
        return alt

    def _told(self, already: int) -> list[NarrativeMessage]:
        return list(NarrativeMessage.objects.order_by("pk"))[already:]

    @settings(max_examples=30)
    @given(
        spec=selves,
        other=selves,
        multiplier=st.sampled_from([1.0, 1.5, 2.0]),
        wearing=st.sampled_from(["no state", "true form", "another form"]),
        masked=st.booleans(),
        raging=st.booleans(),
    )
    @example(
        spec=WAR_SHAPE,
        other=WAR_SHAPE,
        multiplier=1.0,
        wearing="true form",
        masked=False,
        raging=True,
    )
    @example(  # 30 x 2 / 10 is 6, and 30 x 2 x 1.5 / 10 is 9.
        spec=Self(form=True, persona=False, effects=(30,), techniques=(), tuning=2),
        other=WAR_SHAPE,
        multiplier=1.5,
        wearing="another form",
        masked=True,
        raging=False,
    )
    @example(  # 30 x 2 / 10 is 6, and 30 x 3 / 10 is 9: two tunings of one effect.
        spec=Self(form=False, persona=False, effects=(30,), techniques=(), tuning=2),
        other=WAR_SHAPE,
        multiplier=1.0,
        wearing="true form",
        masked=False,
        raging=False,
    )
    @example(
        spec=Self(form=False, persona=False, effects=(30,), techniques=(), tuning=3),
        other=WAR_SHAPE,
        multiplier=1.0,
        wearing="true form",
        masked=False,
        raging=False,
    )
    @example(  # A face and nothing else grants nothing.
        spec=Self(form=False, persona=True, effects=None, techniques=()),
        other=WAR_SHAPE,
        multiplier=1.0,
        wearing="true form",
        masked=False,
        raging=False,
    )
    @example(  # A technique with no combat profile beside it is taken back all the same.
        spec=Self(form=False, persona=False, effects=None, techniques=(NEW,)),
        other=WAR_SHAPE,
        multiplier=1.0,
        wearing="true form",
        masked=False,
        raging=False,
    )
    @example(  # Every technique known already: nothing is granted and nothing is left behind.
        spec=Self(form=False, persona=False, effects=None, techniques=(KNOWN,)),
        other=WAR_SHAPE,
        multiplier=1.0,
        wearing="no state",
        masked=False,
        raging=False,
    )
    def test_she_takes_on_what_it_grants_and_leaves_as_she_was(  # noqa: PLR0913 - drawn facts
        self,
        spec: Self,
        other: Self,
        multiplier: float,
        wearing: str,
        masked: bool,
        raging: bool,
    ) -> None:
        flush_test_caches()
        sheet = CharacterSheetFactory()
        true_form = CharacterFormFactory(character=sheet, form_type=FormType.TRUE)
        if wearing != "no state":
            worn = (
                true_form
                if wearing == "true form"
                else CharacterFormFactory(character=sheet, form_type=FormType.ALTERNATE)
            )
            CharacterFormStateFactory(character=sheet, active_form=worn)
        if masked:
            set_active_persona(sheet, PersonaFactory(character_sheet=sheet))
        alt, rival = self._make_self(sheet, spec), self._make_self(sheet, other)
        rage = ConditionTemplateFactory(category=ConditionCategoryFactory(alters_behavior=True))
        if raging:
            apply_condition(sheet.character, rage)
            self.assertFalse(sheet.in_control)
        before = _held(sheet)
        anchors = (before["form"] or true_form.pk, sheet.active_persona_id)
        messages = NarrativeMessage.objects.count()

        # Assumed, in control or not.
        trigger_transformation(
            sheet, alt, cause=TransformationCause.TRIGGER, instance_value=multiplier
        )

        after = _held(sheet)
        self.assertEqual(_worn(sheet), (alt.pk, *anchors))
        self.assertEqual(after["form"], alt.form_id if spec.form else before["form"])
        self.assertEqual(after["face"], alt.persona_id if spec.persona else before["face"])
        self._check_bonuses(sheet, alt, spec, multiplier)
        granted = self._check_techniques(alt, before, after)
        gives = spec.effects is not None or bool(granted)
        self.assertEqual(after["sources"], before["sources"] + int(gives))
        self._check_told(messages, granted, "can now use")

        # The same self again changes nothing; a different one is refused and grants nothing.
        messages = NarrativeMessage.objects.count()
        trigger_transformation(sheet, alt, cause=TransformationCause.TRIGGER)
        with self.assertRaises(AlternateSelfActiveError):
            trigger_transformation(sheet, rival, cause=TransformationCause.TRIGGER)
        self.assertEqual(_held(sheet), after)
        self.assertEqual(_worn(sheet), (alt.pk, *anchors))
        self.assertEqual(self._told(messages), [])

        # The system path waits until she is in control of herself.
        if not raging:
            apply_condition(sheet.character, rage)
        messages = NarrativeMessage.objects.count()
        with self.assertRaises(RevertBlockedError):
            revert_alternate_self(sheet)
        self.assertEqual(_held(sheet), after)
        remove_condition(sheet.character, rage)
        self.assertTrue(sheet.in_control)

        revert_alternate_self(sheet)

        if wearing == "no state":
            before["form"] = true_form.pk
        self.assertEqual(_held(sheet), before)
        self.assertEqual(_worn(sheet), (None, None, None))
        self._check_told(messages, granted, "no longer use")

    def _check_bonuses(
        self, sheet: CharacterSheet, alt: AlternateSelf, spec: Self, multiplier: float
    ) -> None:
        written = CharacterModifier.objects.filter(character=sheet)
        rows = {row.target_id: row.value for row in written}
        effects = list(alt.combat_profile.effects.all()) if alt.combat_profile else []
        self.assertEqual(len(written), len(effects))
        self.assertEqual(set(rows), {effect.target_id for effect in effects})
        if alt.combat_profile is not None:
            source = ModifierSource.objects.get(form_combat_profile=alt.combat_profile)
            self.assertEqual(source.source_type, SOURCE_TYPE_FORM)
        neutral = spec.tuning in (None, 1) and multiplier == 1.0
        for effect in effects:
            if neutral:
                self.assertEqual(rows[effect.target_id], effect.value)
                continue
            exact = Fraction(effect.value) * (spec.tuning or 1) * Fraction(multiplier) / 10
            self.assertLessEqual(abs(rows[effect.target_id] - exact), Fraction(1, 2))

    def _check_techniques(self, alt: AlternateSelf, before: dict, after: dict) -> set[str]:
        """What she knows now: all she knew, untouched, and each new technique by a grant."""
        new = {t.name for t in alt.techniques.all() if t.name.startswith(f"<{NEW}")}
        self.assertLessEqual(before["techniques"], after["techniques"])
        gained = after["techniques"] - before["techniques"]
        self.assertEqual({name for name, _source in gained}, new)
        self.assertNotIn(None, {source for _name, source in gained})
        return new

    def _check_told(self, already: int, names: set[str], words: str) -> None:
        told = self._told(already)
        self.assertEqual(len(told), 1 if names else 0)
        for message in told:
            self.assertEqual(message.category, NarrativeCategory.ABILITY)
            self.assertIn(words, message.body)
            self.assertEqual({name for name in names if name in message.body}, names)
            self.assertNotIn(f"<{KNOWN}", message.body)
            self.assertNotIn(f"<{ULTIMATE}", message.body)
