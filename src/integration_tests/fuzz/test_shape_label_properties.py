"""Fuzz: a numbered list names a masked person by the face worn, never by the real name (#5350).

The rule, from the privacy ruling "payloads carry real identity only for cleared viewers" and
the approved spec's "a list prints the name a player types": whatever shape finds people, the
label a numbered list prints for a row is the face that person wears, so a viewer who is not
cleared for a masked character's real name never reads it in "More than one match for ...".

The scene is one fight: the actor, two allies who wear the same mask (a face name is unique
per character only), and an opponent called by the same name.
"""

from __future__ import annotations

from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache
from hypothesis import given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from actions.definitions.fight_shapes import ActiveAlly
from actions.definitions.maneuver_inputs import AnyFighter
from actions.definitions.tether_inputs import SinnerWaiting
from actions.errors import RefusalReason
from actions.inputs.binding import _numbered_list
from actions.inputs.shapes import label_of
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
)
from world.combat.models import CombatParticipant
from world.scenes.constants import PersonaType, RoundStatus
from world.scenes.factories import PersonaFactory

MASK = "Hooded Stranger"
REAL_KEYS = ("Aldous Realname", "Beryl Realname")


class MaskedLabelProperties(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        encounter = CombatEncounterFactory(status=RoundStatus.DECLARING)
        room = encounter.room
        cls.sheet_pks: dict[str, int] = {}
        for key in ("Actor Realname", *REAL_KEYS):
            sheet = CharacterSheetFactory(character__db_key=key)
            sheet.character.location = room
            sheet.character.save()
            CombatParticipantFactory(encounter=encounter, character_sheet=sheet)
            cls.sheet_pks[key] = sheet.pk
        for key in REAL_KEYS:
            sheet = CharacterSheet.objects.get(pk=cls.sheet_pks[key])
            mask = PersonaFactory(
                character_sheet=sheet,
                name=MASK,
                persona_type=PersonaType.TEMPORARY,
                is_fake_name=True,
            )
            sheet.active_persona = mask
            sheet.save(update_fields=["active_persona"])
        CombatOpponentFactory(encounter=encounter, name=MASK)
        flush_cache()

    def actor(self) -> ObjectDB:
        return CharacterSheet.objects.get(pk=self.sheet_pks["Actor Realname"]).character

    def masked_sheets(self) -> list[CharacterSheet]:
        return [CharacterSheet.objects.get(pk=self.sheet_pks[key]) for key in REAL_KEYS]

    def shapes(self) -> list[object]:
        pks = [self.sheet_pks[key] for key in REAL_KEYS]
        return [
            ActiveAlly(),
            AnyFighter(),
            SinnerWaiting(
                lambda _actor: list(CharacterSheet.objects.filter(pk__in=pks).order_by("pk")),
                RefusalReason.NO_PENDING_OFFER,
            ),
        ]

    @given(which=st.integers(0, 2), letters=st.integers(1, len(MASK)), upper=st.booleans())
    @settings(max_examples=30, deadline=None)
    def test_no_numbered_list_prints_the_real_name_of_a_masked_person(
        self, which: int, letters: int, upper: bool
    ) -> None:
        actor = self.actor()
        shape = self.shapes()[which]
        # An ally and an opponent answer to the whole name; a Sinner answers to a prefix.
        typed = MASK[:letters] if which == 2 else MASK
        typed = typed.upper() if upper else typed
        found = shape.named(actor, typed, {})
        self.assertGreaterEqual(len(found), 2)

        printed = _numbered_list(shape, typed, found)

        for key in REAL_KEYS:
            self.assertNotIn(key, printed)
            self.assertNotIn(key.split()[0], printed)

    @given(which=st.integers(0, 1))
    @settings(max_examples=10, deadline=None)
    def test_a_row_of_a_masked_person_is_labelled_by_the_face_worn(self, which: int) -> None:
        sheet = self.masked_sheets()[which]
        participant = CombatParticipant.objects.get(character_sheet=sheet)

        self.assertEqual(label_of(sheet), MASK)
        self.assertEqual(label_of(participant), MASK)
