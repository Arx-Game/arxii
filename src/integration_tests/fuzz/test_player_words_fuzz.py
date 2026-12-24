"""Fuzz: what a player writes is what everyone reads (#5759).

The rule is the issue's: braces and every other mark of a message template are ordinary
characters in a player's text, saved and shown exactly as written. A pose's name and a
whisper's emote form are placed by ``render_line``, the formatter the web feed is drawn with.
"""

from __future__ import annotations

from string import printable
import unittest

from django.test import tag
from evennia.utils import funcparser
from hypothesis import assume, example, given, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from core.message_text import as_written
from integration_tests.harness import JourneyCase
from world.scenes.constants import InteractionMode
from world.scenes.factories import SceneFactory
from world.scenes.interaction_services import invalidate_active_scene_cache
from world.scenes.line_rendering import render_line
from world.scenes.models import Interaction
from world.scenes.services import active_persona_for_sheet

#: Any text at all, and text thick with the characters a template reads.
anything = st.text(alphabet=st.characters(exclude_categories=()), max_size=60)
TEMPLATE_MARKS = ("{", "}", "$", "\\", "(", ")", '"', "=", ",", "!", ":", "{caller}", "$You()", " ")
template_marks = st.lists(st.sampled_from(TEMPLATE_MARKS), max_size=14).map("".join)
written = st.one_of(anything, template_marks, st.text(alphabet=printable, max_size=40))


class EscapedTextIsReadBack(unittest.TestCase):
    """``as_written`` against the two readers a message goes through, in their order."""

    parser = funcparser.FuncParser(funcparser.ACTOR_STANCE_CALLABLES)

    def shown(self, template: str) -> str:
        return self.parser.parse(template, return_string=True).format_map({"caller": "Ysmay"})

    @given(written)
    @example("\\")
    @example("\\\\$")
    @example("$$")
    @tag("regression")
    def test_a_line_shows_as_it_was_written(self, text: str) -> None:
        """Regression for #5759. The whole of any text survives both readers."""
        self.assertEqual(self.shown(as_written(text)), text)

    @given(written)
    @tag("regression")
    def test_only_the_marker_outside_the_players_words_is_filled(self, text: str) -> None:
        """Regression for #5759. A marker beside the text is filled; one inside it is text."""
        self.assertEqual(
            self.shown(f'{{caller}} says "{as_written(text)}"'), f'Ysmay says "{text}"'
        )


class WhatAPlayerSendsIsReadBackUnchanged(HypothesisTestCase, JourneyCase):
    """The web's own sends, into a running scene, heard by the person beside her."""

    def two_people_in_a_scene(self) -> None:
        """Built for each example: Hypothesis rolls each one back on its own."""
        room = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=room)
        self.hobb = self.make_player("Hobb", room=room)
        SceneFactory(room=room, name="Supper at the Lantern")
        invalidate_active_scene_cache(room)
        self.hobb_face = active_persona_for_sheet(self.hobb.sheet_data).pk

    @given(
        written,
        st.sampled_from(
            [
                InteractionMode.POSE,
                InteractionMode.SAY,
                InteractionMode.EMIT,
                InteractionMode.WHISPER,
            ]
        ),
    )
    @tag("regression")
    def test_saved_and_heard_as_written_or_refused_in_words(
        self, text: str, mode: InteractionMode
    ) -> None:
        """Regression for #5759. Either the line is saved and heard as written, or the writer
        is told why not and nobody hears anything."""
        assume(text.strip())
        self.two_people_in_a_scene()
        target = {"target_persona_id": self.hobb_face} if mode == InteractionMode.WHISPER else {}
        newest = Interaction.objects.order_by("-pk").values_list("pk", flat=True).first() or 0
        heard = len(self.mailbox(self.hobb).lines)

        result = self.web(self.ysmay, mode.value, text=text, **target)

        saved = list(Interaction.objects.filter(pk__gt=newest).values_list("mode", "content"))
        lines = self.mailbox(self.hobb).lines[heard:]
        if not result.detail.success:
            self.assertTrue(result.detail.message)
            self.assertEqual((saved, lines), ([], []))
            return
        self.assertEqual(saved, [(mode.value, text)])
        # The room's say line has no comma, unlike the feed's.
        said = f'Ysmay says "{text}"'
        expected = said if mode == InteractionMode.SAY else render_line("Ysmay", mode, text)
        self.assertEqual(lines, [expected])
