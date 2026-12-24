"""An ordinary nick does what Evennia's own code makes of it (#5699).

``evennia_extensions.nicks`` replaces the way Evennia matches a nick and fills it in, so that
the time it takes is bounded. The issue asks that ordinary nicks go on working as they did.
Evennia's own two functions say what each nick should do, and ours has to agree.

A nick is ordinary when it is built as ``help nick`` builds one: words, ``$1``, ``?``, ``*`` and
``[...]``, with one space or nothing between them. ``*`` together with a ``$``-marker is left
out. Evennia gives such a ``*`` as much of the line as it can and ours as little, so the two can
put different words in the marker (``* $1``). Both still match the same lines. The
lines have single spaces: a run of spaces is one gap here, where Evennia may let a ``?`` stand
for one of them. A doubled space in an ordinary place is in the examples.
"""

from __future__ import annotations

import re

from django.test import SimpleTestCase
from evennia.typeclasses.attributes import initialize_nick_templates, parse_nick_template
from hypothesis import example, given, strategies as st

from evennia_extensions.nicks import expand

_WORDS = st.sampled_from(["go", "a", "b", "ab", "tell", "Hobb"])
#: What a player types where the nick has a marker: one word, or several with their spaces.
_CAUGHT = st.sampled_from(["go", "a", "b a", "x y", "Hobb go", "meet me; at noon"])


@st.composite
def _nick_and_line(draw: st.DrawFn, kinds: tuple[str, ...]) -> tuple[str, str, str]:
    """A nick, its replacement, and a line that is usually one the nick was written for.

    The line is as the game reads one a player typed: something in it, and no space around it.
    """
    pattern, line, kind, markers = "", "", "", []
    for position in range(draw(st.integers(1, 5))):
        before, kind = kind, draw(st.sampled_from(kinds))
        if position:
            gap = " " if before == kind == "$" else draw(st.sampled_from([" ", " ", ""]))
            pattern += gap
            line += gap
        if kind == "word":
            word = draw(_WORDS)
            pattern += word
            line += draw(st.sampled_from([word, word.upper()]))
        elif kind == "$":
            markers.append(f"${len(markers) + 1}")
            pattern += markers[-1]
            line += draw(_CAUGHT)
        else:
            pattern += kind
            line += draw(st.sampled_from(["a", "go b"] if kind == "*" else ["a", "c", ":"]))
    line = draw(st.sampled_from([line, line, line, f"{line} x", f"go {line}", line[:-1]])).strip()
    return pattern, " then ".join(["say", *markers]), line or "go"


def _evennia(pattern: str, replacement: str, line: str) -> str | None:
    """What Evennia's own code turns the line into, or None when the nick does not match."""
    regex, template = initialize_nick_templates(pattern, replacement)
    matched, out = parse_nick_template(line, re.compile(regex, re.IGNORECASE | re.DOTALL), template)
    return out if matched else None


class OrdinaryNicksKeepWorking(SimpleTestCase):
    @given(_nick_and_line(("word", "word", "$", "$", "?", "[ab]", "[!ab]")))
    @example(("build $1 $2", "create/drop $1;$2", "build a chair\n"))
    @example(("tell $1 $2", "page $1=$2", "Tell Hobb  meet me at noon"))
    @example(("tm?$1", "page tallman=$1", "tm:hello"))
    def test_a_nick_with_markers_agrees_with_evennia(self, case: tuple[str, str, str]) -> None:
        """The same lines match, and the same words land in each marker."""
        self.assertEqual(expand(*case), _evennia(*case))

    @given(_nick_and_line(("word", "word", "*", "?", "[ab]", "[!ab]")))
    @example(("hi*", "say Hello", "hippo"))
    @example(("hi*", "say Hello", "hi"))
    def test_a_nick_with_a_star_agrees_with_evennia(self, case: tuple[str, str, str]) -> None:
        """A ``*`` matches the same lines."""
        self.assertEqual(expand(*case), _evennia(*case))
