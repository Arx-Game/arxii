"""Consent system constants."""

from django.db import models


class ConsentMode(models.TextChoices):
    """Who may target a character with a given social-action category.

    The modes span the permissive→restrictive axis:

    - ``EVERYONE``: anyone may target (default-allow), except a person on this category's
      blacklist, because a blacklist row refuses in every mode (#5412).
    - ``ALL_BUT_BLACKLIST``: the "I'll RP with anyone, but not *that* person" setting
      (#1698). Since a blacklist row refuses in every mode, it decides the same as
      ``EVERYONE``; it stays a separate choice for the players and rows that already use it.
    - ``FRIENDS_WHITELIST`` — only OOC friends (``scenes.Friendship``) plus anyone on
      the explicit per-category whitelist (default-deny, friends auto-pass) (#1698).
    - ``RIVALS`` — only characters you hold a **mutual hostile relationship label**
      with (``world.relationships.services.mutual_hostile``, #3957 — each side must
      have declared the other hostile) plus the per-category whitelist. The "bring it
      on, but only from the characters I've agreed to feud with" setting (#2170).
    - ``ALLOWLIST`` — only actors on the explicit per-category whitelist (strict
      default-deny; friendship/rivalry alone is not enough).
    - ``ASK`` — anyone may offer, and the target answers each time (#4187). Offered only
      by a category whose ``asks_before_acting`` is set (a makeover): every social-action
      category already prompts the target for any permitted actor, so for those ``ASK``
      reads as ``EVERYONE``.
    """

    EVERYONE = "everyone", "Everyone"
    ASK = "ask", "Ask me each time"
    ALL_BUT_BLACKLIST = "all_but_blacklist", "Everyone except my blacklist"
    FRIENDS_WHITELIST = "friends_whitelist", "Friends and my whitelist"
    RIVALS = "rivals", "My declared rivals (and whitelist)"
    ALLOWLIST = "allowlist", "Allowlist only"


# The key of the All Antagonism group, the root every hostile or coercive group hangs under
# (#2170). The gates for framing a character and for declaring disfavor read this row itself,
# not Hostile, so a player's Hostile setting covers Intimidate only (#5412).
ANTAGONISM_CATEGORY_KEY = "antagonism"


# PLACEHOLDER (agent-drafted onboarding/settings copy — Apostate to rewrite, #2170).
# The "explain the pros and cons of each mode" surface: shown alongside the consent-mode
# picker (web settings + telnet `consent`) so a player chooses their antagonism openness
# understanding the trade-off, rather than being silently defaulted. Keyed by ConsentMode value.
CONSENT_MODE_GUIDANCE: dict[str, str] = {
    # PLACEHOLDER (agent-drafted player-facing copy - Apostate to rewrite, #5412).
    ConsentMode.EVERYONE.value: (
        "Wide open: anyone may do this to you, except the specific people you put on this "
        "category's blacklist. Most spontaneous conflict and story."
    ),
    # PLACEHOLDER (agent-drafted player-facing copy — Apostate to rewrite, #4187).
    ConsentMode.ASK.value: (
        "Ask me: anyone may offer, and you answer each time. The default for things done to "
        "your character's appearance."
    ),
    # PLACEHOLDER (agent-drafted player-facing copy - Apostate to rewrite, #5412).
    ConsentMode.ALL_BUT_BLACKLIST.value: (
        "Open, with exceptions: anyone may do this to you except the specific people you list. "
        "Everyone works the same way, because a blacklist row refuses in every mode. Good when "
        "you're happy to be antagonised in general but not by one or two players."
    ),
    ConsentMode.FRIENDS_WHITELIST.value: (
        "Opt-in: only your OOC friends (and anyone you add to this category's allow list) may do "
        "this to you. The safe default — antagonism comes only from players you already trust."
    ),
    ConsentMode.RIVALS.value: (
        "Feuds only: only characters you've each declared a mutual rival (plus your allow list) "
        "may do this to you. Choose this to invite antagonism, but only from partners you've both "
        "agreed to feud with."
    ),
    ConsentMode.ALLOWLIST.value: (
        "Locked down: only the specific people you add to this category's allow list may do this "
        "to you — friendship or rivalry alone is not enough. The strictest setting."
    ),
}


def consent_mode_guidance() -> list[dict[str, str]]:
    """Mode picker rows — ``{value, label, guidance}`` in permissive→restrictive order (#2170).

    The read surface both the web settings page and the telnet ``consent`` help render so a
    player sees what each mode means before choosing. Order matches the ConsentMode axis.
    """
    return [
        {"value": mode.value, "label": mode.label, "guidance": CONSENT_MODE_GUIDANCE[mode.value]}
        for mode in ConsentMode
    ]


class ConsentOutcome(models.TextChoices):
    """What a consent read lets the actor do to the owner (#4187).

    ``consent_outcome`` returns one of these; ``consent_blocks_targeting`` is
    ``REFUSE`` alone. ``ASK`` only ever comes back for a category whose
    ``asks_before_acting`` is set.
    """

    ALLOW = "allow", "Allow"
    ASK = "ask", "Ask the target"
    REFUSE = "refuse", "Refuse"
