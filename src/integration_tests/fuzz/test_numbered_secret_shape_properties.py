"""Fuzz: a numbered secret is found only by the number its list shows (#5350).

The rule, from the spec's shape list (the same one the board posting follows): a number in the
list finds that secret and no other; any other typed text finds nothing, so no half-read line
reaches the action. The web finds a secret by its own id, and a secret nobody has is not found.
"""

from __future__ import annotations

from evennia.objects.models import ObjectDB
from hypothesis import given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from actions.definitions.secret_shapes import NumberedSecret
from world.character_sheets.factories import CharacterSheetFactory
from world.secrets.factories import SecretFactory
from world.secrets.models import Secret

LISTED = 3


class NumberedSecretProperties(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.actor_pk = CharacterSheetFactory().character.pk
        cls.secret_pks = [SecretFactory().pk for _ in range(LISTED)]

    def _shape(self) -> NumberedSecret:
        return NumberedSecret(lambda _actor: [Secret.objects.get(pk=pk) for pk in self.secret_pks])

    @given(number=st.integers(-5, 12))
    @settings(max_examples=40, deadline=None)
    def test_a_number_finds_the_secret_it_numbers_and_no_other(self, number: int) -> None:
        actor = ObjectDB.objects.get(pk=self.actor_pk)
        found = self._shape().named(actor, str(number), {})
        if 1 <= number <= LISTED:
            self.assertEqual([secret.pk for secret in found], [self.secret_pks[number - 1]])
        else:
            self.assertEqual(found, [])

    @given(typed=st.text(max_size=12).filter(lambda text: not text.strip().isdigit()))
    @settings(max_examples=40, deadline=None)
    def test_text_that_is_no_number_finds_no_secret(self, typed: str) -> None:
        actor = ObjectDB.objects.get(pk=self.actor_pk)
        self.assertEqual(self._shape().named(actor, typed, {}), [])

    @given(raw_id=st.one_of(st.integers(1, 10**6), st.text(max_size=6)))
    @settings(max_examples=40, deadline=None)
    def test_a_web_id_finds_only_a_secret_that_exists(self, raw_id: object) -> None:
        actor = ObjectDB.objects.get(pk=self.actor_pk)
        found = self._shape().lookup_id(actor, raw_id)
        if found is not None:
            self.assertEqual(str(found.pk), str(raw_id).strip())
