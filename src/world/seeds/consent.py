"""Consent seed — default SocialConsentCategory rows + ActionTemplate tagging (#1141/#2170).

Seeds the canonical social consent categories and the **All Antagonism** root group they
hang under, then tags each social ActionTemplate with its category. Idempotent — writes use
``get_or_create`` / ``update_fields``, so re-runs are no-ops and staff edits to existing rows
are preserved. Parents are applied in a second pass so already-seeded rows are adopted too.

Category tree (#2170 — a leaf with no rule inherits its parent, up to the root's default):
  All Antagonism (root, default FRIENDS_WHITELIST — antagonism is opt-in)
    ├─ Hostile        → Intimidate
    ├─ Blackmail      → Blackmail
    ├─ Manipulative   → Deceive, Persuade        (a social imperative can force action)
    └─ Theft          → (physical steal gate, #1909)
  Romantic     → Flirt                            (root, EVERYONE — own intimacy opt-in axis)
  General      → Perform, Entrance, Restore to Sense  (root, EVERYONE)

Every detriment-capable category hangs under All Antagonism (Apostate: anything usable to a
character's detriment is gated antagonism). `theft` moves under it too — its effective default
becomes the root's FRIENDS_WHITELIST (its own ALLOWLIST is kept only for the unseeded
``services.theft_category`` fallback + the orphaned-row case).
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
        # Apostate's ratified opt-in default (#2170): antagonism is opt-in — friends +
        # whitelist only until the player widens it. This root value cascades to every
        # antagonism category that has no rule of its own.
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
        # Own default is moot while parented under All Antagonism — it inherits the root
        # (FRIENDS_WHITELIST). Left EVERYONE so an orphaned row (root deleted) is legible.
        ConsentMode.EVERYONE,
        False,
        False,
    ),
    (
        "drain",
        "Feeding & Draining",
        "Being fed upon — blood-drinking or essence drain (#2853).",
        25,
        # Inherits All Antagonism (FRIENDS_WHITELIST); own value kept opt-in so an
        # orphaned row never reverts to EVERYONE.
        ConsentMode.FRIENDS_WHITELIST,
        False,
        False,
    ),
    (
        "blackmail",
        "Blackmail",
        "Coercion by threat of exposing a secret you hold about the target.",
        25,
        # Inherits All Antagonism (FRIENDS_WHITELIST); own value kept as the #1680 default
        # so an orphaned row stays opt-in rather than reverting to EVERYONE.
        ConsentMode.FRIENDS_WHITELIST,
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
        # Inherits All Antagonism (FRIENDS_WHITELIST); own value kept opt-in so an
        # orphaned row stays gated (mirrors blackmail, #2540).
        ConsentMode.FRIENDS_WHITELIST,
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
        # Inherits All Antagonism (FRIENDS_WHITELIST); own value kept opt-in so an
        # orphaned row stays gated. Dedicated category (not theft) — Apostate's
        # ruling 2026-07-20.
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
        # Inherits All Antagonism (FRIENDS_WHITELIST); own value kept opt-in so an
        # orphaned row stays gated (mirrors blackmail, #2289).
        ConsentMode.FRIENDS_WHITELIST,
        False,
        False,
    ),
    (
        "theft",
        "Theft & Antagonism",
        "Stealing from you and your belongings.",
        27,
        # Physical-theft gate (#1909). Now parented under All Antagonism, so its effective
        # default is the root's FRIENDS_WHITELIST (friends may steal-in-RP by default) —
        # Apostate's "no floors, fully inherit" call (#2170). Own value kept at ALLOWLIST so
        # the lazy `theft_category()` fallback (unseeded) and any orphaned row stay strict.
        ConsentMode.ALLOWLIST,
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
        # Inherits All Antagonism (FRIENDS_WHITELIST); own value kept at ALLOWLIST so the
        # lazy `receiving_stolen_goods_category()` fallback (unseeded) and any orphaned
        # row stay strict (mirrors theft, #1985).
        ConsentMode.ALLOWLIST,
        False,
        False,
    ),
    (
        "manipulative",
        "Manipulative",
        "Deceptive, persuasive, or psychologically influencing social actions "
        "(a social imperative can force a character to act — gated antagonism, #2170).",
        30,
        # Inherits All Antagonism (FRIENDS_WHITELIST); own value moot while parented.
        ConsentMode.EVERYONE,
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
        # Inherits All Antagonism (FRIENDS_WHITELIST); own value kept strict for
        # the unseeded/orphaned-row fallback (mirrors theft).
        ConsentMode.ALLOWLIST,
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
    "intimidate": "hostile",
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
