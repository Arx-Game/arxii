"""Service functions for social consent writes."""

from __future__ import annotations

from django.db import IntegrityError, transaction

from world.consent.constants import ConsentMode, ConsentOutcome
from world.consent.models import (
    SocialConsentBlacklist,
    SocialConsentCategory,
    SocialConsentCategoryRule,
    SocialConsentPreference,
    SocialConsentWhitelist,
)
from world.roster.models import RosterTenure


def set_social_consent_preference(
    tenure: RosterTenure, allow_social_actions: bool
) -> SocialConsentPreference:
    preference, _ = SocialConsentPreference.objects.get_or_create(tenure=tenure)
    preference.allow_social_actions = allow_social_actions
    preference.save(update_fields=["allow_social_actions"])
    return preference


def set_social_consent_category_rule(
    preference: SocialConsentPreference,
    category: SocialConsentCategory,
    mode: str,
) -> SocialConsentCategoryRule:
    if mode not in ConsentMode.values:
        msg = f"Invalid consent mode '{mode}'."
        raise ValueError(msg)
    rule, _ = SocialConsentCategoryRule.objects.update_or_create(
        preference=preference,
        category=category,
        defaults={"mode": mode},
    )
    return rule


def remove_social_consent_category_rule(
    preference: SocialConsentPreference,
    category: SocialConsentCategory,
) -> bool:
    deleted, _ = SocialConsentCategoryRule.objects.filter(
        preference=preference, category=category
    ).delete()
    return deleted > 0


@transaction.atomic
def add_social_consent_whitelist(
    owner_tenure: RosterTenure,
    allowed_tenure: RosterTenure,
    category: SocialConsentCategory,
) -> SocialConsentWhitelist:
    try:
        entry, _ = SocialConsentWhitelist.objects.get_or_create(
            owner_tenure=owner_tenure,
            allowed_tenure=allowed_tenure,
            category=category,
        )
        return entry
    except IntegrityError:
        return SocialConsentWhitelist.objects.get(
            owner_tenure=owner_tenure,
            allowed_tenure=allowed_tenure,
            category=category,
        )


def remove_social_consent_whitelist(
    owner_tenure: RosterTenure,
    allowed_tenure: RosterTenure,
    category: SocialConsentCategory,
) -> bool:
    deleted, _ = SocialConsentWhitelist.objects.filter(
        owner_tenure=owner_tenure,
        allowed_tenure=allowed_tenure,
        category=category,
    ).delete()
    return deleted > 0


@transaction.atomic
def add_social_consent_blacklist(
    owner_tenure: RosterTenure,
    blocked_tenure: RosterTenure,
    category: SocialConsentCategory,
) -> SocialConsentBlacklist:
    """Bar *blocked_tenure* from targeting *owner_tenure* in *category* (#1698).

    The "I'd rather not be antagonized by this specific person" surface. A row refuses the
    actor in every mode, ahead of the whitelist and friendship (#5412). Weaker than a
    scenes.Block; the blocked party is never told.
    """
    try:
        entry, _ = SocialConsentBlacklist.objects.get_or_create(
            owner_tenure=owner_tenure,
            blocked_tenure=blocked_tenure,
            category=category,
        )
        return entry
    except IntegrityError:
        return SocialConsentBlacklist.objects.get(
            owner_tenure=owner_tenure,
            blocked_tenure=blocked_tenure,
            category=category,
        )


def remove_social_consent_blacklist(
    owner_tenure: RosterTenure,
    blocked_tenure: RosterTenure,
    category: SocialConsentCategory,
) -> bool:
    deleted, _ = SocialConsentBlacklist.objects.filter(
        owner_tenure=owner_tenure,
        blocked_tenure=blocked_tenure,
        category=category,
    ).delete()
    return deleted > 0


def decide_consent_block(  # noqa: PLR0913 — keyword-only signal flags, one per consent input
    rule_mode: str | None,
    *,
    actor_present: bool,
    whitelisted: bool,
    blacklisted: bool,
    is_friend: bool,
    is_rival: bool,
) -> bool:
    """Per-category consent decision, given a pref exists with the master switch on.

    Shared by the public :func:`consent_blocks_targeting` and the batched
    ``actions.player_interface._consent_excluded_persona_ids`` so the mode logic lives
    in one place (#1909 — moved here from ``actions/player_interface.py``). Returns
    ``True`` when the actor is *blocked* from targeting the owner in this category.

    - ``None`` / ``EVERYONE`` → never blocked (default allow).
    - ``ALL_BUT_BLACKLIST`` → blocked only when the actor is on the blacklist; an unknown
      actor (general-visibility probe) is allowed. :func:`consent_outcome` refuses a
      blacklisted actor in every mode before this decision runs (#5412), so there the
      ``blacklisted`` flag is always false; the batched picker sweep still passes it.
    - ``FRIENDS_WHITELIST`` → allowed only for an OOC friend or a whitelisted actor;
      everyone else — including an unknown actor — is blocked.
    - ``RIVALS`` → allowed only for a declared *mutual* rival or a whitelisted actor;
      everyone else blocked (#2170).
    - ``ALLOWLIST`` → allowed only for a whitelisted actor; everyone else blocked.
    """
    if rule_mode is None or rule_mode in (ConsentMode.EVERYONE, ConsentMode.ASK):
        return False
    if rule_mode == ConsentMode.ALL_BUT_BLACKLIST:
        return actor_present and blacklisted
    if rule_mode == ConsentMode.FRIENDS_WHITELIST:
        return not (actor_present and (is_friend or whitelisted))
    if rule_mode == ConsentMode.RIVALS:
        # Only a declared *mutual* rival (or a whitelisted actor) may target here (#2170).
        return not (actor_present and (is_rival or whitelisted))
    # ALLOWLIST — strict default-deny; friendship/rivalry alone is not enough.
    return not (actor_present and whitelisted)


# Alias for internal callers pre-dating the public rename (cross-module use is public).
_decide_consent_block = decide_consent_block


def _effective_mode_from_chain(
    pref: SocialConsentPreference | None,
    chain: list[SocialConsentCategory],
) -> str:
    """Resolve the effective ConsentMode for a category's ancestor *chain* (#2170, #5412).

    *chain* is ``[leaf, …, root]`` (from :meth:`SocialConsentCategory.ancestor_chain`).
    The first node carrying a player rule for *pref* wins; if *pref* is ``None`` or no node
    on the chain has a rule, the category's own ``default_mode`` governs (the first node of
    the chain), so staff can open one group beneath a closed parent by editing its row. This
    is the single inheritance rule both the per-tenure gate and the batched picker resolve
    through.
    """
    if pref is not None:
        rule_modes = {
            rule.category_id: rule.mode
            for rule in SocialConsentCategoryRule.objects.filter(
                preference=pref, category__in=chain
            )
        }
        for node in chain:
            mode = rule_modes.get(node.pk)
            if mode is not None:
                return mode
    return chain[0].default_mode


def effective_consent_mode(
    pref: SocialConsentPreference | None,
    category: SocialConsentCategory,
) -> str:
    """The ConsentMode governing *(pref, category)* after tree inheritance (#2170, #5412).

    Public helper for read surfaces (serializer / telnet summary) that need to show a
    player their *resolved* mode per category, not just their explicit rules. Delegates
    to :func:`_effective_mode_from_chain` over the category's ancestor chain: the nearest
    player rule, else the category's own ``default_mode``.
    """
    return _effective_mode_from_chain(pref, category.ancestor_chain())


def consent_outcome(
    *,
    owner_tenure: RosterTenure,
    category: SocialConsentCategory | None,
    actor_tenure: RosterTenure | None,
) -> ConsentOutcome:
    """ALLOW / ASK / REFUSE for *actor_tenure* acting on *owner_tenure* in *category* (#4187).

    The single-tenure gate decision — moved here from
    ``actions.player_interface._tenure_blocks_actor`` so later gates (e.g. the steal
    gate) call one public helper instead of reaching into the dispatch layer.

    Resolution is hierarchical (#2170): the effective mode walks the category's ancestor
    chain (nearest rule wins, else the category's own ``default_mode``), so a player who set
    only "All Antagonism" has every category beneath it follow, and a player who set nothing
    gets each group's own default (#5412). Whitelist/blacklist entries are consulted anywhere
    on the chain (a whitelist on a parent admits the actor for its children too);
    friendship/rivalry are category-independent. An absent preference row is NOT auto-allow:
    it still resolves to the category's default (only the ``allow_social_actions`` master
    switch is unique to the preference row). The scene-wide picker sweep batches the same
    decision in ``actions.player_interface._consent_excluded_persona_ids``.

    A known actor with a blacklist row on the chain is refused first, in every mode, ahead of
    the whitelist and friendship (#5412). An unknown actor (no tenure) is never on a list, so
    only the mode decides.

    A category that asks before acting (``asks_before_acting``, a makeover) resolves in
    :func:`_asking_outcome`: the whitelist allows whatever the mode, then ``ASK`` asks,
    ``EVERYONE`` allows and ``ALLOWLIST`` refuses. Every other category keeps the yes/no
    decision of :func:`_ordinary_block` (``ASK`` on one of those reads as ``EVERYONE``);
    :func:`consent_blocks_targeting` is ``REFUSE`` alone.
    """
    # Reverse OneToOne accessor (cached on the tenure instance) rather than a fresh filter,
    # so a warmed caller doesn't pay a query for the common has-a-preference-row path.
    try:
        pref: SocialConsentPreference | None = owner_tenure.social_consent_preference
    except SocialConsentPreference.DoesNotExist:
        pref = None
    if pref is not None and not pref.allow_social_actions:
        return ConsentOutcome.REFUSE

    if category is None:
        return ConsentOutcome.ALLOW  # uncategorized → master switch only

    chain = category.ancestor_chain()
    if (
        actor_tenure is not None
        and SocialConsentBlacklist.objects.filter(
            owner_tenure=owner_tenure, blocked_tenure=actor_tenure, category__in=chain
        ).exists()
    ):
        return ConsentOutcome.REFUSE
    rule_mode = _effective_mode_from_chain(pref, chain)
    if category.asks_before_acting:
        return _asking_outcome(owner_tenure, actor_tenure, chain, rule_mode)
    if rule_mode == ConsentMode.ASK:
        rule_mode = ConsentMode.EVERYONE
    if _ordinary_block(owner_tenure, actor_tenure, chain, rule_mode):
        return ConsentOutcome.REFUSE
    return ConsentOutcome.ALLOW


def consent_blocks_targeting(
    *,
    owner_tenure: RosterTenure,
    category: SocialConsentCategory | None,
    actor_tenure: RosterTenure | None,
) -> bool:
    """True if *owner_tenure*'s consent excludes *actor_tenure* for *category* (#1909/#2170).

    The yes/no face of :func:`consent_outcome`: ``REFUSE`` alone blocks; an ``ASK``
    outcome is not a block (the asking gate handles it itself).
    """
    return (
        consent_outcome(owner_tenure=owner_tenure, category=category, actor_tenure=actor_tenure)
        == ConsentOutcome.REFUSE
    )


def _asking_outcome(
    owner_tenure: RosterTenure,
    actor_tenure: RosterTenure | None,
    chain: list[SocialConsentCategory],
    rule_mode: str | None,
) -> ConsentOutcome:
    """The decision for a category that asks before acting (#4187).

    :func:`consent_outcome` has already refused a blacklisted actor. The whitelist comes
    first here, whatever the mode: a whitelisted actor skips the ask even under "Never". An
    unknown actor (no tenure: a staff puppet) is never on a list, so the mode decides and
    ``ASK`` still asks — the target gets to answer.
    """
    if (
        actor_tenure is not None
        and SocialConsentWhitelist.objects.filter(
            owner_tenure=owner_tenure, allowed_tenure=actor_tenure, category__in=chain
        ).exists()
    ):
        return ConsentOutcome.ALLOW
    if rule_mode == ConsentMode.ASK:
        return ConsentOutcome.ASK
    if rule_mode is None or rule_mode == ConsentMode.EVERYONE:
        return ConsentOutcome.ALLOW
    if rule_mode == ConsentMode.ALLOWLIST:
        return ConsentOutcome.REFUSE
    if _ordinary_block(owner_tenure, actor_tenure, chain, rule_mode):
        return ConsentOutcome.REFUSE
    return ConsentOutcome.ALLOW


def _ordinary_block(
    owner_tenure: RosterTenure,
    actor_tenure: RosterTenure | None,
    chain: list[SocialConsentCategory],
    rule_mode: str | None,
) -> bool:
    """The social-action yes/no decision for a resolved *rule_mode* (#1909/#2170).

    The blacklist is not read here: :func:`consent_outcome` refuses a blacklisted actor in
    every mode before this decision runs (#5412).
    """
    from world.relationships.services import mutual_hostile  # noqa: PLC0415
    from world.scenes.friend_services import is_friend as _is_friend  # noqa: PLC0415

    if actor_tenure is None or rule_mode is None or rule_mode == ConsentMode.EVERYONE:
        # No actor, or default-allow: no relational signal is consulted.
        return _decide_consent_block(
            rule_mode,
            actor_present=actor_tenure is not None,
            whitelisted=False,
            blacklisted=False,
            is_friend=False,
            is_rival=False,
        )

    # Compute ONLY the signals the resolved mode consults. This gate is hot — the steal check
    # runs it per item — so a default-deny mode costs one relational query (the whitelist), not
    # four. The whitelist is chain-scoped (a parent entry admits for children). The blacklist
    # query now runs once, in consent_outcome, for every mode.
    whitelisted = friended = rivaled = False
    if rule_mode != ConsentMode.ALL_BUT_BLACKLIST:
        # FRIENDS_WHITELIST / RIVALS / ALLOWLIST all consult the whitelist first.
        whitelisted = SocialConsentWhitelist.objects.filter(
            owner_tenure=owner_tenure, allowed_tenure=actor_tenure, category__in=chain
        ).exists()
        if not whitelisted and rule_mode == ConsentMode.FRIENDS_WHITELIST:
            friended = _is_friend(owner_tenure=owner_tenure, friend_tenure=actor_tenure)
        elif not whitelisted and rule_mode == ConsentMode.RIVALS:
            rivaled = mutual_hostile(
                owner_tenure.roster_entry.character_sheet,
                actor_tenure.roster_entry.character_sheet,
            )
    return _decide_consent_block(
        rule_mode,
        actor_present=True,
        whitelisted=whitelisted,
        blacklisted=False,
        is_friend=friended,
        is_rival=rivaled,
    )


def theft_category() -> SocialConsentCategory:
    """Lazy seeded row for the theft/antagonism gate (#1909) — default-deny."""
    category, _ = SocialConsentCategory.objects.get_or_create(
        key="theft",
        defaults={
            "name": "Theft & Antagonism",
            "description": "Stealing from you and your belongings.",
            "default_mode": ConsentMode.ALLOWLIST,
        },
    )
    return category


def body_handling_category() -> SocialConsentCategory:
    """Lazy seeded row for the body-handling gate (#2852) — default-deny.

    Another character picking up and carrying your unconscious body is the
    strongest body-autonomy call there is, so it defaults to allowlist even
    when the intent is rescue — you opt your stretcher-bearers in. Robbing an
    unconscious body stays under the existing ``theft`` category.
    """
    category, _ = SocialConsentCategory.objects.get_or_create(
        key="body-handling",
        defaults={
            "name": "Body Handling",
            "description": "Carrying or moving your unconscious character's body.",
            "default_mode": ConsentMode.ALLOWLIST,
        },
    )
    return category


def receiving_stolen_goods_category() -> SocialConsentCategory:
    """Lazy seeded row for the hot-goods receipt gate (#1985) — default-deny.

    Gates whether hot-provenance items (stolen, never recovered) may be given,
    sold, or bequeathed to the owner. Opting in is the OOC acknowledgement that
    reclamation RP may follow; the character stays honestly unaware.
    """
    category, _ = SocialConsentCategory.objects.get_or_create(
        key="receiving-stolen-goods",
        defaults={
            "name": "Receiving Stolen Goods",
            "description": "Whether hot items may be given, sold, or bequeathed to you.",
            "default_mode": ConsentMode.ALLOWLIST,
        },
    )
    return category


def get_social_consent_summary(tenure: RosterTenure) -> dict:
    preference = SocialConsentPreference.objects.filter(tenure=tenure).first()
    rules = SocialConsentCategoryRule.objects.filter(
        preference__tenure=tenure,
    ).select_related("category")
    whitelist = SocialConsentWhitelist.objects.filter(
        owner_tenure=tenure,
    ).select_related("allowed_tenure", "category")
    blacklist = SocialConsentBlacklist.objects.filter(
        owner_tenure=tenure,
    ).select_related("blocked_tenure", "category")
    return {
        "preference": preference,
        "rules": list(rules),
        "whitelist": list(whitelist),
        "blacklist": list(blacklist),
    }
