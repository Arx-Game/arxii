"""Consent seed — default SocialConsentCategory rows + ActionTemplate tagging (#1141/#2170).

Seeds the canonical social consent categories and the **All Antagonism** root group they
hang under, then tags each social ActionTemplate with its category. Idempotent — writes use
``get_or_create`` / ``update_fields``, so re-runs are no-ops and staff edits to existing rows
are preserved. Parents are applied in a second pass so already-seeded rows are adopted too.

Category tree (#2170, #5412: a player's rule on a group or on any group above it applies,
nearest first; with no rule anywhere on the chain, the group's own default applies):
  All Antagonism (root, FRIENDS_WHITELIST; framing and declared disfavor read this row)
    ├─ Hostile        → Intimidate                 (ALL_BUT_BLACKLIST)
    ├─ Taunting       → Taunt                      (ALL_BUT_BLACKLIST)
    ├─ Blackmail      → Blackmail                  (ALL_BUT_BLACKLIST)
    ├─ Manipulative   → Deceive, Persuade          (ALL_BUT_BLACKLIST; a social imperative
    │                                               can force action)
    ├─ Feeding & Draining → Feed, Drain            (ALL_BUT_BLACKLIST)
    ├─ Boon Asks      → Boon and its three flavors (ALL_BUT_BLACKLIST)
    ├─ Theft          → (physical steal gate, #1909)                   (FRIENDS_WHITELIST)
    ├─ Receiving Stolen Goods, Espionage                               (FRIENDS_WHITELIST)
    └─ Embezzlement, Secret Investigation                              (FRIENDS_WHITELIST)
  Romantic     → Flirt, Seduce                    (root, EVERYONE; its own intimacy opt-in axis)
  General      → Perform, Entrance, Calm  (root, EVERYONE)

Every detriment-capable category hangs under All Antagonism (Apostate: anything usable to a
character's detriment is gated antagonism). A group's own default is what a player who set
nothing gets (#5412): the social groups (Hostile, Manipulative, Blackmail, Feeding & Draining,
Boon Asks) open to everyone except the player's blacklist, so a player has to act to close
antagonism, and one All Antagonism setting closes all ten groups beneath it. Theft, receiving
stolen goods, espionage, embezzlement and secret investigation stay friends and whitelist.
The seed sets a default only when it creates a row, so production and every populated
database keep their rows until staff edit them in the admin.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from world.consent.constants import ConsentMode

if TYPE_CHECKING:
    from world.consent.models import SocialConsentCategory

# (key, name, description, display_order, default_mode, asks_before_acting,
#  refusable_from_npcs)
_CATEGORIES: tuple[tuple[str, str, str, int, str, bool, bool], ...] = (
    (
        "antagonism",
        "All Antagonism",
        # PLACEHOLDER (agent-drafted player-facing copy — Apostate to rewrite, #2170):
        "The umbrella for hostile, coercive play against you. Set this one control and every "
        "antagonism category beneath it follows, unless you override a specific one. Defaults "
        "to Friends + whitelist: only your OOC friends (and anyone you allow) may antagonise "
        "you until you widen it.",
        5,
        # Apostate's ratified opt-in default (#2170): friends + whitelist only until the
        # player widens it. Framing and declared disfavor read this row itself (#5412). A
        # group beneath it uses its own default; a player's rule on this row covers them all.
        ConsentMode.FRIENDS_WHITELIST,
        False,
        False,
    ),
    (
        "romantic",
        "Romantic",
        "Flirtatious, romantic, or intimacy-adjacent social actions.",
        10,
        ConsentMode.EVERYONE,
        False,
        # A player may refuse romance from a played major NPC (#4418).
        True,
    ),
    (
        "hostile",
        "Hostile",
        "Threatening, coercive, or aggressive social actions.",
        20,
        # Open until a player closes it. The blacklist refuses in every mode, so this
        # behaves as Everyone does.
        ConsentMode.ALL_BUT_BLACKLIST,
        False,
        False,
    ),
    (
        "taunt",
        "Taunting",
        # PLACEHOLDER (agent-drafted player-facing copy, #5328): the owner rewrites it.
        "Mockery, gloating, and taunts meant to wound or provoke you.",
        21,
        # Open until a player closes it. The blacklist refuses in every mode, so this
        # behaves as Everyone does (owner ruling 2026-12-11: everything on by default for
        # now; playtesting may change it). The same setting covers a taunt in a scene and
        # in a fight.
        ConsentMode.ALL_BUT_BLACKLIST,
        False,
        False,
    ),
    (
        "drain",
        "Feeding & Draining",
        "Being fed upon — blood-drinking or essence drain (#2853).",
        25,
        # Open to everyone except the player's blacklist.
        ConsentMode.ALL_BUT_BLACKLIST,
        False,
        False,
    ),
    (
        "blackmail",
        "Blackmail",
        "Coercion by threat of exposing a secret you hold about the target.",
        25,
        # Open to everyone except the player's blacklist.
        ConsentMode.ALL_BUT_BLACKLIST,
        False,
        False,
    ),
    (
        "boon",
        "Boon Asks",
        # PLACEHOLDER (agent-drafted player-facing copy — Apostate to rewrite, #2540):
        "Whether others may press you for a boon — a structured ask for money, an item, "
        "or a deed, backed by a social roll. The roll to extract is the antagonistic act; "
        "you can always simply be asked, and simply say no.",
        26,
        # Open to everyone except the player's blacklist (mirrors blackmail, #2540).
        ConsentMode.ALL_BUT_BLACKLIST,
        False,
        False,
    ),
    (
        "embezzlement",
        "Embezzlement",
        # PLACEHOLDER (agent-drafted player-facing copy — Apostate to rewrite, #2540):
        "Whether a collector may skim your house's collection on its way to the vault. "
        "Checked against the piloted Head of House; the collecting player must also "
        "deliberately opt in — it never happens by accident.",
        27,
        # Stays friends and whitelist. Dedicated category (not theft), by Apostate's
        # ruling of 2026-07-20.
        ConsentMode.FRIENDS_WHITELIST,
        False,
        False,
    ),
    (
        "secret-investigation",
        "Secret Investigation",
        # PLACEHOLDER (agent-drafted player-facing copy — Apostate to rewrite, #2289):
        "Whether others may uncover your character's secrets through play — twisted "
        "rites, evidence trails, and similar investigation surfaces.",
        27,
        # Stays friends and whitelist (#2289).
        ConsentMode.FRIENDS_WHITELIST,
        False,
        False,
    ),
    (
        "theft",
        "Theft & Antagonism",
        "Stealing from you and your belongings.",
        27,
        # Physical-theft gate (#1909). Friends and whitelist (friends may steal-in-RP by
        # default), the value it has always had in practice through All Antagonism (#2170).
        # The lazy `theft_category()` fallback, made only on an unseeded database, stays
        # strict at ALLOWLIST.
        ConsentMode.FRIENDS_WHITELIST,
        False,
        False,
    ),
    (
        "receiving-stolen-goods",
        "Receiving Stolen Goods",
        # PLACEHOLDER (agent-drafted player-facing copy — Apostate to rewrite, #1985):
        "Whether hot items — stolen and never recovered — may be given, sold, or "
        "bequeathed to you. Opting in acknowledges that reclamation RP may someday "
        "come looking for what you hold; your character stays honestly unaware.",
        28,
        # Friends and whitelist, as through All Antagonism before. The lazy
        # `receiving_stolen_goods_category()` fallback, made only on an unseeded database,
        # stays strict at ALLOWLIST (mirrors theft, #1985).
        ConsentMode.FRIENDS_WHITELIST,
        False,
        False,
    ),
    (
        "manipulative",
        "Manipulative",
        "Deceptive, persuasive, or psychologically influencing social actions "
        "(a social imperative can force a character to act — gated antagonism, #2170).",
        30,
        # Open until a player closes it. The blacklist refuses in every mode, so this
        # behaves as Everyone does.
        ConsentMode.ALL_BUT_BLACKLIST,
        False,
        False,
    ),
    (
        "espionage",
        "Espionage",
        # PLACEHOLDER (agent-drafted player-facing copy — Apostate to rewrite, #2820):
        "Whether your spy network's agents may be targeted — intimidated into "
        "silence, seduced into double allegiance, fed false intelligence. "
        "Defensive moves (sweeping your own rooms for informants) are never "
        "gated; this covers offense against the network you run.",
        32,
        # Friends and whitelist, as through All Antagonism before (mirrors theft).
        ConsentMode.FRIENDS_WHITELIST,
        False,
        False,
    ),
    (
        "general",
        "General",
        "Public-facing social performances and recovery actions with broad audience.",
        40,
        ConsentMode.EVERYONE,
        False,
        False,
    ),
    (
        "makeover",
        "Makeovers & Styling",
        # PLACEHOLDER (agent-drafted player-facing copy — Apostate to rewrite, #4187):
        "Other characters restyling your appearance (dye, cuts, cosmetics). By default "
        "they ask and you answer each time.",
        40,
        # An independent root, not under All Antagonism: a makeover is friendly. Ask me is
        # the default (#4187); the whitelist skips the ask and the blacklist refuses.
        ConsentMode.ASK,
        True,
        False,
    ),
)

# child key → parent key (#2170). Applied after all rows exist so already-seeded rows are
# adopted too. Every detriment-capable category is parented under All Antagonism (Apostate:
# anything usable to a character's detriment is gated antagonism); romantic (its own intimacy
# opt-in axis) and general (public performance) stay independent EVERYONE roots.
_CATEGORY_PARENTS: dict[str, str] = {
    "hostile": "antagonism",
    "taunt": "antagonism",
    "blackmail": "antagonism",
    "drain": "antagonism",
    "boon": "antagonism",
    "embezzlement": "antagonism",
    "manipulative": "antagonism",
    "theft": "antagonism",
    "secret-investigation": "antagonism",
    "receiving-stolen-goods": "antagonism",
    "espionage": "antagonism",
}

# The coded action's registry key → category key. The action finds its own template
# (``Action.resolve_action_template``: by the template's key, so a row staff renamed is
# still tagged, #5381).
_TEMPLATE_CATEGORY_MAP: dict[str, str] = {
    "flirt": "romantic",
    # #5412: Seduce shares Flirt's group, so a player's Romantic setting, whitelist and
    # blacklist apply to it. With no group it skipped them.
    "seduce": "romantic",
    "intimidate": "hostile",
    "taunt": "taunt",
    "blackmail": "blackmail",
    "feed": "drain",
    "drain": "drain",
    "boon": "boon",
    # #2540 slice 3 — the ask flavors share the base Boon's category (same
    # antagonism-parented opt-in covers every flavor of the same structured ask).
    "boon_con": "boon",
    "boon_charm": "boon",
    "boon_menace": "boon",
    "deceive": "manipulative",
    "persuade": "manipulative",
    "perform": "general",
    "entrance": "general",
    # Calm (it was "Restore to Sense").
    "restore_sense": "general",
}


def seed_social_consent_categories() -> None:
    """Seed default SocialConsentCategory rows and tag social ActionTemplates.

    Idempotent — uses ``get_or_create`` on ``key``.  Re-runs add nothing and
    staff edits to ``name`` / ``description`` survive (``key`` is the natural
    key; other fields are ``defaults``).

    ActionTemplate tagging only runs for templates that already exist (created
    by the social seed cluster or tests).  Missing templates are silently
    skipped — this function is safe to call before the social cluster runs.
    """
    from world.consent.models import SocialConsentCategory  # noqa: PLC0415

    categories: dict[str, SocialConsentCategory] = {}
    for key, name, description, display_order, default_mode, asks, refusable in _CATEGORIES:
        cat, _ = SocialConsentCategory.objects.get_or_create(
            key=key,
            defaults={
                "name": name,
                "description": description,
                "display_order": display_order,
                "default_mode": default_mode,
                "asks_before_acting": asks,
                "refusable_from_npcs": refusable,
            },
        )
        # Not a staff-authored field: a row made by hand before the seed ran (or by an
        # older seed) is adopted so the asking category really asks (#4187).
        if cat.asks_before_acting != asks:
            cat.asks_before_acting = asks
            cat.save(update_fields=["asks_before_acting"])
        if cat.refusable_from_npcs != refusable:
            cat.refusable_from_npcs = refusable
            cat.save(update_fields=["refusable_from_npcs"])
        categories[key] = cat

    _apply_category_parents(categories)
    _tag_action_templates(categories)


def _apply_category_parents(categories: dict[str, SocialConsentCategory]) -> None:
    """Point each antagonism leaf at its parent group (#2170), idempotently.

    Runs as a second pass so rows seeded before the tree existed are adopted on re-run.
    Only writes when the parent actually changes (avoids spurious UPDATE statements),
    mirroring ``_tag_action_templates``.
    """
    for child_key, parent_key in _CATEGORY_PARENTS.items():
        child = categories.get(child_key)
        parent = categories.get(parent_key)
        if child is None or parent is None:
            continue
        if child.parent_id != parent.pk:
            child.parent = parent
            child.save(update_fields=["parent"])


def _tag_action_templates(categories: dict[str, SocialConsentCategory]) -> None:
    """Tag existing social ActionTemplates with their consent categories.

    Skips templates that have not yet been seeded (safe to call in any order).
    Does not overwrite a template whose ``consent_category`` is already set
    to the correct value (avoids spurious UPDATE statements).
    """
    from actions.registry import get_action  # noqa: PLC0415

    for action_key, category_key in _TEMPLATE_CATEGORY_MAP.items():
        category = categories.get(category_key)
        action = get_action(action_key)
        if category is None or action is None:
            continue
        template = action.resolve_action_template()
        if template is None:
            continue
        if template.consent_category_id != category.pk:
            template.consent_category = category
            template.save(update_fields=["consent_category"])
