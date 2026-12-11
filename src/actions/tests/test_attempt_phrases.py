"""The phrase that says an action as someone tries it on a target (#5381).

Owner ruling of 2026-12-06: the line reads "<Actor> is trying to <phrase>.", for example
"Tehom is trying to intimidate Ser Aldric." and "Tehom is trying to calm Ser Aldric
down." What is expected here comes from that ruling and from the rules written in
``actions.attempt_phrases``: a phrase is plain text with ``{target}`` and the three
pronoun placeholders and nothing else, and a blank phrase reads as the action's name in
lower case followed by the target.
"""

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase, TestCase

from actions.attempt_phrases import (
    NEUTRAL_PRONOUNS,
    TargetPronouns,
    pronouns_from,
    render_attempt_phrase,
    validate_attempt_phrase,
)
from actions.factories import ActionTemplateFactory


class RenderAttemptPhraseTests(SimpleTestCase):
    def _render(self, phrase: str, **kwargs) -> str:
        return render_attempt_phrase(
            phrase, action_name="Intimidate", target_name="Ser Aldric", **kwargs
        )

    def test_the_target_is_placed_where_the_phrase_says(self) -> None:
        self.assertEqual(self._render("intimidate {target}"), "intimidate Ser Aldric")
        self.assertEqual(self._render("flirt with {target}"), "flirt with Ser Aldric")
        self.assertEqual(self._render("calm {target} down"), "calm Ser Aldric down")
        self.assertEqual(self._render("ask a boon of {target}"), "ask a boon of Ser Aldric")

    def test_a_blank_phrase_is_the_actions_name_in_lower_case_and_the_target(self) -> None:
        self.assertEqual(self._render(""), "intimidate Ser Aldric")
        self.assertEqual(self._render("   "), "intimidate Ser Aldric")
        self.assertEqual(
            render_attempt_phrase("", action_name="Restore to Sense", target_name="Hobb"),
            "restore to sense Hobb",
        )

    def test_the_pronouns_default_to_the_neutral_ones(self) -> None:
        self.assertEqual(
            self._render("talk {target} out of {their} rage"),
            "talk Ser Aldric out of their rage",
        )
        self.assertEqual(self._render("see {target} as {they} are"), "see Ser Aldric as they are")
        self.assertEqual(
            self._render("turn {target} against {them}"), "turn Ser Aldric against them"
        )

    def test_the_targets_own_pronouns_are_used_when_given(self) -> None:
        his = TargetPronouns(they="he", them="him", their="his")
        self.assertEqual(
            self._render("restore {target} to {their} senses", pronouns=his),
            "restore Ser Aldric to his senses",
        )

    def test_a_blank_pronoun_on_a_sheet_falls_back_to_the_neutral_word(self) -> None:
        self.assertEqual(pronouns_from("", "", ""), NEUTRAL_PRONOUNS)
        self.assertEqual(pronouns_from("she", "", " her "), TargetPronouns("she", "them", "her"))

    def test_a_name_that_looks_like_a_placeholder_is_placed_as_text(self) -> None:
        self.assertEqual(
            render_attempt_phrase(
                "intimidate {target}", action_name="Intimidate", target_name="{their} {target}"
            ),
            "intimidate {their} {target}",
        )

    def test_an_unknown_placeholder_is_left_as_written(self) -> None:
        self.assertEqual(
            self._render("intimidate {target} {loudly}"), "intimidate Ser Aldric {loudly}"
        )


class ValidateAttemptPhraseTests(SimpleTestCase):
    def test_a_blank_phrase_is_allowed(self) -> None:
        validate_attempt_phrase("")
        validate_attempt_phrase("   ")

    def test_a_phrase_with_the_target_is_allowed(self) -> None:
        validate_attempt_phrase("calm {target} down")
        validate_attempt_phrase("restore {target} to {their} senses")

    def test_a_phrase_that_does_not_place_the_target_is_refused(self) -> None:
        with self.assertRaises(ValidationError):
            validate_attempt_phrase("calm down")
        with self.assertRaises(ValidationError):
            validate_attempt_phrase("calm {them} down")

    def test_an_unknown_placeholder_is_refused_with_the_valid_keywords(self) -> None:
        """The shared refusal lists the phrase's keywords (owner ruling on #5505)."""
        with self.assertRaises(ValidationError) as caught:
            validate_attempt_phrase("calm {target} {loudly}")
        self.assertEqual(
            caught.exception.messages[0],
            "Braces are reserved for keywords. Valid keywords: {target}, {they}, {them}, {their}",
        )

    def test_a_stray_brace_is_refused(self) -> None:
        for phrase in ("calm {target down", "calm target} down {target}", "calm {{target}}"):
            with self.subTest(phrase=phrase), self.assertRaises(ValidationError):
                validate_attempt_phrase(phrase)

    def test_python_format_syntax_is_refused(self) -> None:
        for phrase in ("calm {target.name}", "calm {target!r}", "calm {0}", "calm {target:>10}"):
            with self.subTest(phrase=phrase), self.assertRaises(ValidationError):
                validate_attempt_phrase(phrase)


class TemplateCleanTests(TestCase):
    """Staff save the phrase in the admin, which runs the model's ``clean``."""

    def test_a_bad_phrase_is_refused_on_its_own_field(self) -> None:
        template = ActionTemplateFactory(name="Intimidate")
        template.attempt_phrase = "intimidate {someone}"
        with self.assertRaises(ValidationError) as caught:
            template.full_clean()
        self.assertIn("attempt_phrase", caught.exception.message_dict)

    def test_a_good_phrase_and_a_blank_one_are_saved(self) -> None:
        template = ActionTemplateFactory(name="Intimidate")
        template.attempt_phrase = "intimidate {target}"
        template.full_clean()
        template.attempt_phrase = ""
        template.full_clean()
