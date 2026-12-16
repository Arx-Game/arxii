"""Fuzz: the shared refusal lines read the same wherever they are raised (#5350).

A not-found refusal quotes exactly what was typed and never adds a reason. A reason, when
there is one, follows the line and fills its template from the values it was given.
"""

from __future__ import annotations

import math
from string import Formatter

from django.test import SimpleTestCase
from hypothesis import given, settings, strategies as st

from actions.errors import (
    REASON_TEMPLATES,
    TARGET_UNAVAILABLE_MESSAGE,
    InputRefused,
    RefusalReason,
    cooldown_refusal,
    not_found,
)

typed_text = st.text(min_size=1, max_size=40)
reasons = st.sampled_from(list(RefusalReason))


def _fields(template: str) -> list[str]:
    return [name for _, name, _, _ in Formatter().parse(template) if name]


class SharedRefusalLineProperties(SimpleTestCase):
    @given(typed=typed_text)
    @settings(max_examples=50, deadline=None)
    def test_not_found_quotes_only_what_was_typed(self, typed: str) -> None:
        refusal = not_found(typed)
        self.assertEqual(refusal.user_message, f"'{typed}' not found.")
        self.assertIsNone(refusal.reason)

    @given(reason=reasons, data=st.data())
    @settings(max_examples=50, deadline=None)
    def test_reason_follows_line(self, reason: RefusalReason, data: st.DataObject) -> None:
        template = REASON_TEMPLATES[reason]
        values = {name: data.draw(typed_text) for name in _fields(template)}
        message = InputRefused(TARGET_UNAVAILABLE_MESSAGE, reason, values).user_message
        self.assertTrue(message.startswith("That cannot be done now. "))
        self.assertTrue(message.endswith(template.format(**values)))

    def test_every_reason_has_a_template(self) -> None:
        self.assertEqual(set(REASON_TEMPLATES), set(RefusalReason))

    def test_cooldown_wording(self) -> None:
        refusal = InputRefused(
            TARGET_UNAVAILABLE_MESSAGE,
            RefusalReason.COOLDOWN,
            {"name": "Bob", "seconds": "30"},
        )
        self.assertEqual(
            refusal.user_message,
            "That cannot be done now. Bob is still on cooldown for 30 seconds.",
        )

    @given(left=st.floats(min_value=0.001, max_value=100000, allow_nan=False))
    @settings(max_examples=50, deadline=None)
    def test_a_cooldown_names_the_seconds_left_rounded_up(self, left: float) -> None:
        refusal = cooldown_refusal("Rally", left)
        self.assertEqual(
            refusal.user_message,
            f"That cannot be done now. Rally is still on cooldown for {math.ceil(left)} seconds.",
        )
