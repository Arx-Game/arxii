"""The text form of a check, for telnet: one head, then a short sentence or two."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from world.checks.display import CheckCard
    from world.checks.outcome_models import ConsequenceOutcome
    from world.checks.types import CheckResult

_SENTENCE_END = (".", "!", "?")


#: What a player reads for each label the code's own seeds write. ``Consequence.label`` is a
#: lookup key too, so the stored label stays and only the reading changes. An empty string
#: shows nothing.
#:
#: Several pools share a row, and it is read before its effects land. So each sentence is true
#: of all of them: "recover" is said of somebody bleeding out and of a surrounded fighter who
#: is unhurt, and somebody who drew "die" can still be spared.
_SEEDED_OUTCOME_WORDS = {
    "no_effect": "",
    "shrug_it_off": "They stay conscious.",
    "knocked_out": "They are knocked out.",
    "knocked_out_cold": "They are knocked out cold.",
    "defiant_survival": "They refuse to die.",
    "grievous_but_stable": "They are badly hurt but alive.",
    "mortal_blow": "They take a wound that could kill them.",
    "shaken_off": "They shake the wound off.",
    "lasting_ache": "They are left with a lasting ache.",
    "lasting_scar": "They are left with a crippling wound.",
    "captured_alive": "They are taken alive.",
    "recover": "They pull through.",
    "stay_incapacitated": "They only just pull through.",
    "die": "Their strength gives out.",
    "<placeholder> death": "Their strength gives out.",
    "surrounded": "They are surrounded.",
    "wake_shaken": "They wake up shaken.",
    "nightmares": "Bad dreams follow them after they wake.",
    "madness": "Something breaks in their mind.",
    "companion_recover": "The companion recovers.",
    "companion_stay_incapacitated": "The companion stays down.",
    "companion_die": "The companion dies.",
    "<placeholder> coma": "They fall into a coma.",
}


def outcome_words(label: str) -> str:
    """A consequence's label as a reader sees it (#5994).

    A place that shows a ``Consequence.label`` to a player should read it through here. The card
    before a roll, the soulfray warning, a cast's mishap, crafting, worship and allegiance
    endings do not yet. A label staff wrote is returned as written.
    """
    return _SEEDED_OUTCOME_WORDS.get(label, label)


def wheel_words(label: str) -> str:
    """``outcome_words`` for the wheel, which names every outcome, one without effect too."""
    return outcome_words(label) or ("Nothing happens." if label else "")


#: The sign of a negative gap in text: a plain hyphen (the web card draws a true minus).
MINUS_SIGN = "-"


def format_gap(rank_gap: int) -> str:
    """A rank gap as a player reads it in text: "+1", "0" or "-1". Zero carries no sign."""
    if rank_gap == 0:
        return "0"
    return f"+{rank_gap}" if rank_gap > 0 else f"{MINUS_SIGN}{abs(rank_gap)}"


def head_label(check_name: str, difficulty_word: str | None, rank_gap: int | None) -> str:
    """The head with no brackets: "Athletics · Hard (-1)", or "Athletics" with no word."""
    if difficulty_word is None or rank_gap is None:
        return check_name
    return f"{check_name} · {difficulty_word} ({format_gap(rank_gap)})"


def check_head(check_name: str, difficulty_word: str | None, rank_gap: int | None) -> str:
    """The bracketed head: "[Athletics · Hard (-1)]", or "[Athletics]" with no word."""
    return f"[{head_label(check_name, difficulty_word, rank_gap)}]"


def result_head_parts(result: CheckResult | None) -> tuple[str, str | None, int | None]:
    """The check's public name, difficulty word and rank gap for a rolled check.

    The word is the name of the chart for the roll's rank gap (``difficulty_word``), the same
    word the stored line reads. A roll that was read on no chart has no word and no gap; no
    roll at all gives an empty name.
    """
    from world.checks.display import difficulty_word  # noqa: PLC0415

    if result is None:
        return "", None, None
    name = result.check_type.public_name if result.check_type is not None else ""
    if result.chart is None:
        return name, None, None
    return name, difficulty_word(result.rank_difference), result.rank_difference


def result_head(result: CheckResult) -> str:
    """The bracketed head of a rolled check: "[Athletics · Hard (-1)]"."""
    return check_head(*result_head_parts(result))


def card_text(card: CheckCard, *, title: str = "") -> str:
    """A card as one line: "[Athletics · Hard (-1)] <title>. A Critical Failure can kill."

    Adds one "A <level name> can kill." sentence per level that can kill, worst level first.
    """
    parts = [check_head(card.check_name, card.difficulty_word, card.rank_gap)]
    title = title.strip()
    if title:
        parts.append(title if title.endswith(_SENTENCE_END) else f"{title}.")
    parts.extend(
        f"A {result.name} can kill."
        for result in sorted(card.results, key=lambda result: result.success_level)
        if result.can_kill
    )
    return " ".join(parts)


def result_text(result: CheckResult, *, who: str, outcome_label: str = "") -> str:
    """A rolled check as one line: "[Athletics · Hard (-1)] <who>: Partial Success. <label>".

    The word is the name of the chart for the roll's rank gap; with no chart there is no word.
    """
    text = f"{result_head(result)} {who}: {result.outcome_name}."
    return f"{text} {outcome_label}" if outcome_label else text


def recorded_roll_text(row: ConsequenceOutcome, *, who: str = "") -> str:
    """A recorded roll as one line, the same line ``result_text`` gave when it was rolled.

    "[Athletics · Hard (-1)] <who>: Partial Success. <label>". The word is the name of the
    chart for the stored rank gap, as the feed's check line reads it. An empty ``who`` leaves
    the name out; a roll with no stored outcome has no line and gives an empty string.
    """
    from world.checks.display import difficulty_word  # noqa: PLC0415

    if row.outcome is None:
        return ""
    word = None if row.rank_gap is None else difficulty_word(row.rank_gap)
    head = check_head(row.check_type.public_name, word, row.rank_gap)
    text = f"{head} {who}: {row.outcome.name}." if who else f"{head} {row.outcome.name}."
    selected = row.selected_consequence
    label = "" if selected is None else outcome_words(selected.label)
    return f"{text} {label}" if label else text


def check_line_text(line: Mapping[str, Any], *, who: str) -> str:
    """A check line payload as one line: "[Athletics · Hard (-1)] You: Partial Success. <label>".

    The telnet form of a line the web draws from ``CheckLineSerializer``: the same head, the
    result's name and, when the line has one, the outcome's label. ``who`` names the roller.
    """
    head = check_head(line["check_name"], line["difficulty_word"], line["rank_gap"])
    text = f"{head} {who}: {line['success_level_name']}."
    label = line["outcome_label"]
    return f"{text} {label}" if label else text


def call_text(
    check_name: str,
    difficulty_word: str | None,
    rank_gap: int | None,
    *,
    caller: str,
    targets: Sequence[str] = (),
) -> str:
    """A called check as one line: "[Perception · Normal (+1)] <caller> calls for a check."

    ``targets`` names who was called: "[Perception] <caller> calls for a check from
    <names>." The room's line passes them with no word, since each target has their own.
    """
    called = f" from {', '.join(targets)}" if targets else ""
    return (
        f"{check_head(check_name, difficulty_word, rank_gap)} {caller} calls for a check{called}."
    )
