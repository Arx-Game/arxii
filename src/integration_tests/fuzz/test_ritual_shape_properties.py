"""Fuzz: the shapes ``ritual`` finds its rituals, picks and answers with (#5350).

The rules, from the spec's shape list: a ritual performed alone is found by its name in any
case, and a personal anima ritual is found only by the character who knows it
(``PerformableRitual``); ``none`` in any case or spacing is the empty pick and any other word
is found as a resonance is (``ResonanceOrNone``); a tradition staff retired is never found
(``TRADITION``); a session is found by its number only by someone who leads it or is invited
to it (``ANY_SESSION``, ``LED_SESSION``); a catalog check is found only among the staff checks and
the actor's own (``CatalogCheck``).
"""

from __future__ import annotations

from datetime import timedelta

from django.utils import timezone
from evennia.objects.models import ObjectDB
from hypothesis import given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from actions.definitions.ritual_inputs import (
    ANY_RESONANCE,
    ANY_SESSION,
    LED_SESSION,
    PERFORMABLE_RITUAL,
    TRADITION,
    NoPick,
    ResonanceOrNone,
)
from actions.definitions.scene_check_inputs import CatalogCheck
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.magic.constants import RitualExecutionKind
from world.magic.factories import (
    RenewTheOathRitualFactory,
    ResonanceFactory,
    RitualFactory,
    TraditionFactory,
)
from world.magic.models.sessions import RitualSession
from world.magic.services.sessions import draft_session

EVERY_WORD = st.text(max_size=12)


class PerformableRitualProperties(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.knower_pk = CharacterSheetFactory().character.pk
        cls.stranger_pk = CharacterSheetFactory().character.pk
        cls.rite = RitualFactory(name="Rite of Quiet Hours")
        cls.personal = RitualFactory(
            name="Moonlit Vigil",
            execution_kind=RitualExecutionKind.SCENE_ACTION,
            service_function_path="",
            flow=None,
            known_by=ObjectDB.objects.get(pk=cls.knower_pk).sheet_data,
        )

    @given(typed=st.sampled_from(["Rite of Quiet Hours", "rite of quiet hours", "RITE OF QUIET"]))
    @settings(max_examples=10, deadline=None)
    def test_a_rite_is_found_by_its_name_in_any_case(self, typed: str) -> None:
        actor = ObjectDB.objects.get(pk=self.stranger_pk)
        found = {each.pk for each in PERFORMABLE_RITUAL.named(actor, typed, {})}
        self.assertEqual(found, {self.rite.pk})

    @given(typed=st.sampled_from(["Moonlit Vigil", "moonlit vigil"]) | EVERY_WORD)
    @settings(max_examples=40, deadline=None)
    def test_a_personal_ritual_is_never_found_by_somebody_who_does_not_know_it(
        self, typed: str
    ) -> None:
        stranger = ObjectDB.objects.get(pk=self.stranger_pk)
        found = {each.pk for each in PERFORMABLE_RITUAL.named(stranger, typed, {})}
        self.assertNotIn(self.personal.pk, found)

    @given(typed=st.sampled_from(["Moonlit Vigil", "moonlit vigil"]))
    @settings(max_examples=10, deadline=None)
    def test_a_personal_ritual_is_found_by_the_character_who_knows_it(self, typed: str) -> None:
        knower = ObjectDB.objects.get(pk=self.knower_pk)
        found = {each.pk for each in PERFORMABLE_RITUAL.named(knower, typed, {})}
        self.assertEqual(found, {self.personal.pk})
        self.assertTrue(PERFORMABLE_RITUAL.admits(knower, self.personal, {}))
        self.assertFalse(
            PERFORMABLE_RITUAL.admits(ObjectDB.objects.get(pk=self.stranger_pk), self.personal, {})
        )


class ResonanceOrNoneProperties(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.actor_pk = CharacterSheetFactory().character.pk
        cls.marrow = ResonanceFactory(name="Marrow")

    @given(
        typed=st.sampled_from(["none", "None", "NONE", " none ", "nOnE"]),
    )
    @settings(max_examples=10, deadline=None)
    def test_none_in_any_case_is_the_empty_pick(self, typed: str) -> None:
        actor = ObjectDB.objects.get(pk=self.actor_pk)
        found = ResonanceOrNone().named(actor, typed, {})
        self.assertEqual(len(found), 1)
        self.assertIsInstance(found[0], NoPick)
        self.assertIsNone(found[0].pk)

    @given(typed=EVERY_WORD)
    @settings(max_examples=40, deadline=None)
    def test_any_other_word_is_found_as_a_resonance_is(self, typed: str) -> None:
        actor = ObjectDB.objects.get(pk=self.actor_pk)
        if typed.strip().lower() == "none":
            return
        self.assertEqual(
            ResonanceOrNone().named(actor, typed, {}), ANY_RESONANCE.named(actor, typed, {})
        )

    def test_a_pick_is_admitted_only_as_a_resonance_or_none(self) -> None:
        actor = ObjectDB.objects.get(pk=self.actor_pk)
        self.assertTrue(ResonanceOrNone().admits(actor, self.marrow, {}))
        self.assertTrue(ResonanceOrNone().admits(actor, NoPick(), {}))
        self.assertFalse(ResonanceOrNone().admits(actor, "Marrow", {}))


class TraditionProperties(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.actor_pk = CharacterSheetFactory().character.pk
        cls.live = TraditionFactory(name="Hearthkeepers")
        cls.retired = TraditionFactory(name="Forgotten Choir", is_active=False)

    @given(typed=st.sampled_from(["Forgotten Choir", "forgotten choir", "Forgotten"]) | EVERY_WORD)
    @settings(max_examples=40, deadline=None)
    def test_a_retired_tradition_is_never_found(self, typed: str) -> None:
        actor = ObjectDB.objects.get(pk=self.actor_pk)
        found = {each.pk for each in TRADITION.named(actor, typed, {})}
        self.assertNotIn(self.retired.pk, found)

    @given(number=st.integers(-3, 10**6))
    @settings(max_examples=40, deadline=None)
    def test_a_number_finds_only_a_live_tradition(self, number: int) -> None:
        actor = ObjectDB.objects.get(pk=self.actor_pk)
        found = [each.pk for each in TRADITION.named(actor, str(number), {})]
        self.assertEqual(found, [self.live.pk] if number == self.live.pk else [])


class SessionProperties(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.leader_sheet = CharacterSheetFactory()
        cls.guest_sheet = CharacterSheetFactory()
        cls.outsider_pk = CharacterSheetFactory().character.pk
        cls.session = draft_session(
            ritual=RenewTheOathRitualFactory(),
            initiator=cls.leader_sheet,
            proposed_terms="",
            session_kwargs={},
            invitee_sheets=[cls.guest_sheet],
            session_references=[],
            initiator_participant_kwargs={},
            initiator_references=[],
            expires_at=timezone.now() + timedelta(hours=1),
        )

    @given(number=st.integers(-3, 10**6))
    @settings(max_examples=40, deadline=None)
    def test_a_stranger_never_finds_a_session_by_its_number(self, number: int) -> None:
        stranger = ObjectDB.objects.get(pk=self.outsider_pk)
        self.assertEqual(ANY_SESSION.named(stranger, str(number), {}), [])
        self.assertEqual(LED_SESSION.named(stranger, str(number), {}), [])

    def test_the_leader_finds_it_to_lead_and_a_guest_only_to_answer(self) -> None:
        leader = self.leader_sheet.character
        guest = self.guest_sheet.character
        number = str(self.session.pk)
        self.assertEqual(
            [each.pk for each in ANY_SESSION.named(leader, number, {})], [self.session.pk]
        )
        self.assertEqual(
            [each.pk for each in LED_SESSION.named(leader, number, {})], [self.session.pk]
        )
        self.assertEqual(
            [each.pk for each in ANY_SESSION.named(guest, number, {})], [self.session.pk]
        )
        self.assertEqual(LED_SESSION.named(guest, number, {}), [])
        self.assertTrue(RitualSession.objects.filter(pk=self.session.pk).exists())


class CatalogCheckProperties(HypothesisTestCase):
    """``check``'s catalog shape: staff checks and the actor's own magic check, nothing else."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.sheet = CharacterSheetFactory()
        cls.other_sheet = CharacterSheetFactory()
        cls.public = CheckTypeFactory(name="Lift the Gate")
        cls.retired = CheckTypeFactory(name="Old Trial", is_active=False)
        cls.mine = CheckTypeFactory(name="My Own Pulse", owner_sheet=cls.sheet)
        cls.theirs = CheckTypeFactory(name="Their Pulse", owner_sheet=cls.other_sheet)

    @given(typed=st.sampled_from(["Old Trial", "old trial", "Their Pulse", "their pulse"]))
    @settings(max_examples=10, deadline=None)
    def test_a_retired_or_another_characters_check_is_never_found_by_name(self, typed: str) -> None:
        found = {each.pk for each in CatalogCheck().named(self.sheet.character, typed, {})}
        self.assertFalse(found & {self.retired.pk, self.theirs.pk})

    @given(number=st.integers(-3, 10**6))
    @settings(max_examples=40, deadline=None)
    def test_a_number_finds_only_a_check_she_may_name(self, number: int) -> None:
        actor = self.sheet.character
        found = {each.pk for each in CatalogCheck().named(actor, str(number), {})}
        self.assertLessEqual(found, {self.public.pk, self.mine.pk})
        self.assertEqual(found, {number} & {self.public.pk, self.mine.pk})

    def test_a_gms_call_never_names_a_characters_own_check(self) -> None:
        actor = self.sheet.character
        self.assertEqual(CatalogCheck(own=False).named(actor, "My Own Pulse", {}), [])
        self.assertEqual(CatalogCheck(own=False).named(actor, str(self.mine.pk), {}), [])
        self.assertEqual(
            [each.pk for each in CatalogCheck(own=True).named(actor, "my own pulse", {})],
            [self.mine.pk],
        )
