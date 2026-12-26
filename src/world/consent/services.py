"""Service functions for social consent writes."""

from __future__ import annotations

from typing import TYPE_CHECKING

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
from world.scenes.name_search import worn_persona_of_sheet

if TYPE_CHECKING:
    from world.scenes.models import Persona


def set_social_consent_preference(
    tenure: RosterTenure, allow_social_actions: bool
) -> SocialConsentPreference:
    preference, _ = SocialConsentPreference.objects.get_or_create(tenure=tenure)
    preference.allow_social_actions = allow_social_actions
    preference.save(update_fields=["allow_social_actions"])
    return preference


class ModeNotOfferedError(ValueError):
    """The mode is a real one, but this category does not offer it."""

    user_message = "Ask me is only offered for things done to your character."


def check_mode_offered(category: SocialConsentCategory, mode: str) -> None:
    """Refuse ``ASK`` on a category that does not ask before acting (#4187, #5709).

    Every social-action category already prompts the target; "Ask me" only means something
    where the deed itself waits. Every write goes through
    ``set_social_consent_category_rule``, which asks this. The serializer asks it too, to
    name the field in its answer. A row stored before this check
    still reads as ``EVERYONE``. Raises :class:`ModeNotOfferedError`.
    """
    if mode == ConsentMode.ASK and not category.asks_before_acting:
        raise ModeNotOfferedError


def set_social_consent_category_rule(
    preference: SocialConsentPreference,
    category: SocialConsentCategory,
    mode: str,
) -> SocialConsentCategoryRule:
    if mode not in ConsentMode.values:
        msg = f"Invalid consent mode '{mode}'."
        raise ValueError(msg)
    check_mode_offered(category, mode)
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


def _public_face(tenure: RosterTenure) -> Persona:
    """The face a pick by tenure names: that character's own (the public roster entry)."""
    return tenure.roster_entry.character_sheet.primary_persona


@transaction.atomic
def add_social_consent_whitelist(
    owner_tenure: RosterTenure,
    allowed_tenure: RosterTenure,
    category: SocialConsentCategory,
    *,
    face: Persona | None = None,
) -> SocialConsentWhitelist:
    """Admit ``face`` (default: that character's own) to *category* (#544, #5403)."""
    fields = {
        "owner_tenure": owner_tenure,
        "allowed_tenure": allowed_tenure,
        "allowed_persona": face or _public_face(allowed_tenure),
        "category": category,
    }
    try:
        entry, _ = SocialConsentWhitelist.objects.get_or_create(**fields)
        return entry
    except IntegrityError:
        return SocialConsentWhitelist.objects.get(**fields)


def remove_social_consent_whitelist(
    owner_tenure: RosterTenure,
    allowed_tenure: RosterTenure,
    category: SocialConsentCategory,
    *,
    face: Persona | None = None,
) -> bool:
    face = face or _public_face(allowed_tenure)
    rows = [
        row
        for row in owner_tenure.cached_consent_whitelist
        if row.allowed_tenure_id == allowed_tenure.pk
        and row.allowed_persona_id == face.pk
        and row.category_id == category.pk
    ]
    for row in rows:
        row.delete()
    return bool(rows)


@transaction.atomic
def add_social_consent_blacklist(
    owner_tenure: RosterTenure,
    blocked_tenure: RosterTenure,
    category: SocialConsentCategory,
    *,
    face: Persona | None = None,
) -> SocialConsentBlacklist:
    """Bar ``face`` (default: that character's own), and the player behind it, from targeting
    *owner_tenure* in *category* (#1698, #5403).

    The "I'd rather not be antagonized by this specific person" surface. A row refuses the
    player in every mode, ahead of the whitelist and friendship (#5412). Weaker than a
    scenes.Block; the blocked party is never told.
    """
    fields = {
        "owner_tenure": owner_tenure,
        "blocked_tenure": blocked_tenure,
        "blocked_persona": face or _public_face(blocked_tenure),
        "category": category,
    }
    try:
        entry, _ = SocialConsentBlacklist.objects.get_or_create(**fields)
        return entry
    except IntegrityError:
        return SocialConsentBlacklist.objects.get(**fields)


def remove_social_consent_blacklist(
    owner_tenure: RosterTenure,
    blocked_tenure: RosterTenure,
    category: SocialConsentCategory,
    *,
    face: Persona | None = None,
) -> bool:
    face = face or _public_face(blocked_tenure)
    rows = [
        row
        for row in owner_tenure.cached_consent_blacklist
        if row.blocked_tenure_id == blocked_tenure.pk
        and row.blocked_persona_id == face.pk
        and row.category_id == category.pk
    ]
    for row in rows:
        row.delete()
    return bool(rows)


def decide_consent_block(
    rule_mode: str | None,
    *,
    actor_present: bool,
    whitelisted: bool,
    is_friend: bool,
    is_rival: bool,
) -> bool:
    """Per-category consent decision, given a pref exists with the master switch on.

    The mode logic of the public :func:`consent_blocks_targeting`, kept in one place
    (#1909; moved here from ``actions/player_interface.py``). Returns
    ``True`` when the actor is *blocked* from targeting the owner in this category.

    - ``None`` / ``EVERYONE`` / ``ALL_BUT_BLACKLIST`` → never blocked here. The blacklist is
      not read by this decision: :func:`consent_outcome` refuses a blacklisted actor in
      every mode before it runs (#5412), so these modes have nothing left to refuse.
    - ``FRIENDS_WHITELIST`` → allowed only for an OOC friend or a whitelisted actor;
      everyone else — including an unknown actor — is blocked.
    - ``RIVALS`` → allowed only for a declared *mutual* rival or a whitelisted actor;
      everyone else blocked (#2170).
    - ``ALLOWLIST`` → allowed only for a whitelisted actor; everyone else blocked.
    """
    if rule_mode is None or rule_mode in (
        ConsentMode.EVERYONE,
        ConsentMode.ALL_BUT_BLACKLIST,
        ConsentMode.ASK,
    ):
        return False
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
    is the single inheritance rule the consent decision and every read surface resolve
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
    actor_persona: Persona | None = None,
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
    switch is unique to the preference row). The social-action refusal, the action's
    prerequisite and the persona menu ask it through
    ``world.scenes.action_services.social_actions_closed_to_sender`` (#5412).

    A known actor whose PLAYER has a blacklist row on the chain is refused first, in every
    mode, ahead of the whitelist and friendship (#5412, #5403): the row names one face and
    binds the player behind it. The whitelist and friendship admit only the face they name,
    ``actor_persona`` (default: the face the actor wears now). An unknown actor (no tenure) is
    never on a list, so only the mode decides.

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
    if actor_tenure is not None:
        if _blacklisted(owner_tenure, actor_tenure, chain):
            return ConsentOutcome.REFUSE
        actor_persona = actor_persona or worn_persona_of_sheet(
            actor_tenure.roster_entry.character_sheet
        )
    actor = (actor_tenure, actor_persona)
    rule_mode = _effective_mode_from_chain(pref, chain)
    if category.asks_before_acting:
        return _asking_outcome(owner_tenure, actor, chain, rule_mode)
    if rule_mode == ConsentMode.ASK:
        rule_mode = ConsentMode.EVERYONE
    if _ordinary_block(owner_tenure, actor, chain, rule_mode):
        return ConsentOutcome.REFUSE
    return ConsentOutcome.ALLOW


def consent_blocks_targeting(
    *,
    owner_tenure: RosterTenure,
    category: SocialConsentCategory | None,
    actor_tenure: RosterTenure | None,
    actor_persona: Persona | None = None,
) -> bool:
    """True if *owner_tenure*'s consent excludes *actor_tenure* for *category* (#1909/#2170).

    The yes/no face of :func:`consent_outcome`: ``REFUSE`` alone blocks; an ``ASK``
    outcome is not a block (the asking gate handles it itself).
    """
    return (
        consent_outcome(
            owner_tenure=owner_tenure,
            category=category,
            actor_tenure=actor_tenure,
            actor_persona=actor_persona,
        )
        == ConsentOutcome.REFUSE
    )


def _blacklisted(
    owner_tenure: RosterTenure,
    actor_tenure: RosterTenure,
    chain: list[SocialConsentCategory],
) -> bool:
    """Whether any blacklist row on the chain names a face of the actor's player (#5403)."""
    categories = {node.pk for node in chain}
    return any(
        row.category_id in categories
        and row.blocked_tenure.player_data_id == actor_tenure.player_data_id
        for row in owner_tenure.cached_consent_blacklist
    )


def _whitelisted(
    owner_tenure: RosterTenure,
    actor: tuple[RosterTenure | None, Persona | None],
    chain: list[SocialConsentCategory],
) -> bool:
    """Whether the whitelist on the chain names the face the actor shows (#5403)."""
    tenure, face = actor
    if tenure is None or face is None:
        return False
    categories = {node.pk for node in chain}
    return any(
        row.category_id in categories
        and row.allowed_tenure_id == tenure.pk
        and row.allowed_persona_id == face.pk
        for row in owner_tenure.cached_consent_whitelist
    )


def _asking_outcome(
    owner_tenure: RosterTenure,
    actor: tuple[RosterTenure | None, Persona | None],
    chain: list[SocialConsentCategory],
    rule_mode: str | None,
) -> ConsentOutcome:
    """The decision for a category that asks before acting (#4187).

    :func:`consent_outcome` has already refused a blacklisted actor. The whitelist comes
    first here, whatever the mode: a whitelisted actor skips the ask even under "Never". An
    unknown actor (no tenure: a staff puppet) is never on a list, so the mode decides and
    ``ASK`` still asks — the target gets to answer.
    """
    if _whitelisted(owner_tenure, actor, chain):
        return ConsentOutcome.ALLOW
    if rule_mode == ConsentMode.ASK:
        return ConsentOutcome.ASK
    if rule_mode is None or rule_mode == ConsentMode.EVERYONE:
        return ConsentOutcome.ALLOW
    if rule_mode == ConsentMode.ALLOWLIST:
        return ConsentOutcome.REFUSE
    if _ordinary_block(owner_tenure, actor, chain, rule_mode):
        return ConsentOutcome.REFUSE
    return ConsentOutcome.ALLOW


def _ordinary_block(
    owner_tenure: RosterTenure,
    actor: tuple[RosterTenure | None, Persona | None],
    chain: list[SocialConsentCategory],
    rule_mode: str | None,
) -> bool:
    """The social-action yes/no decision for a resolved *rule_mode* (#1909/#2170).

    The blacklist is not read here: :func:`consent_outcome` refuses a blacklisted actor in
    every mode before this decision runs (#5412).
    """
    from world.relationships.services import mutual_hostile  # noqa: PLC0415
    from world.scenes.friend_services import is_friend as _is_friend  # noqa: PLC0415

    actor_tenure, actor_face = actor
    if (
        actor_tenure is None
        or rule_mode is None
        or rule_mode in (ConsentMode.EVERYONE, ConsentMode.ALL_BUT_BLACKLIST)
    ):
        # No actor, or a mode that admits everyone the blacklist did not already refuse:
        # no relational signal is consulted.
        return _decide_consent_block(
            rule_mode,
            actor_present=actor_tenure is not None,
            whitelisted=False,
            is_friend=False,
            is_rival=False,
        )

    # Compute ONLY the signals the resolved mode consults. This gate is hot: the steal check
    # runs it per item, and the lists are cached on the owner's tenure. The whitelist is
    # chain-scoped (a parent entry admits for children).
    # FRIENDS_WHITELIST / RIVALS / ALLOWLIST all consult the whitelist first.
    whitelisted = _whitelisted(owner_tenure, actor, chain)
    friended = rivaled = False
    if not whitelisted and rule_mode == ConsentMode.FRIENDS_WHITELIST:
        friended = _is_friend(
            owner_tenure=owner_tenure, friend_tenure=actor_tenure, face=actor_face
        )
    elif not whitelisted and rule_mode == ConsentMode.RIVALS:
        rivaled = mutual_hostile(
            owner_tenure.roster_entry.character_sheet,
            actor_tenure.roster_entry.character_sheet,
            b_face=actor_face,
        )
    return _decide_consent_block(
        rule_mode,
        actor_present=True,
        whitelisted=whitelisted,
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
    whitelist = tenure.cached_consent_whitelist
    blacklist = tenure.cached_consent_blacklist
    return {
        "preference": preference,
        "rules": list(rules),
        "whitelist": list(whitelist),
        "blacklist": list(blacklist),
    }
