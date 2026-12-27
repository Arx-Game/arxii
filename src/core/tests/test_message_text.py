"""What a message template may do with the text in it."""

from django.test import SimpleTestCase, tag

from core.message_text import fill_template


class ATemplateNamesPeopleAndNothingElse(SimpleTestCase):
    @tag("regression")
    def test_a_text_tool_is_ordinary_text(self) -> None:
        """Regression for #5859. A name that no ``as_written`` had escaped could still call one of
        Evennia's text tools in the line that held it."""
        for text in ("$space(3)", "$pad(x, 9)", "$eval(1 + 1)", "$random(9)"):
            with self.subTest(text=text):
                line = f"The mask of {text} nods."
                self.assertEqual(fill_template(line, caller=None, receiver=None, mapping={}), line)
