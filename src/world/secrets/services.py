"""Service functions for authoring Character Secrets (#1334).

Slice 1 covers authoring (the content surface). The held/partial-knowledge record, the
clue-target discovery wiring, evidence-as-sharing, and the action-anchored minting (blackmail/
murder/affair/crime → Secret + Evidence) are later slices.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from django.core.exceptions import ValidationError

from world.secrets.constants import (
    ACCUSATION_MAX_LEVEL,
    DEFAULT_VICTIM_SEVERITY_BY_LEVEL,
    SecretLevel,
    SecretProvenance,
)
from world.secrets.models import Leverage, Secret, SecretKnowledge, SecretVictim

if TYPE_CHECKING:
    from collections.abc import Iterable

    from django.db.models import Q, QuerySet
    from django.db.models.functions import Coalesce

    from world.character_sheets.models import CharacterSheet
    from world.missions.models import MissionDeedRecord
    from world.relationships.models import CharacterRelationship, GrievanceOption
    from world.roster.models import RosterEntry
    from world.scenes.models import Persona, Scene
    from world.secrets.models import SecretCategory
    from world.societies.models import LegendEntry, Organization, Society


class SecretError(Exception):
    """A secret could not be authored as requested (carries a user-facing message)."""

    def __init__(self, message: str, *, user_message: str | None = None) -> None:
        super().__init__(message)
        self.user_message = user_message or message


def author_secret(  # noqa: PLR0913 — keyword-only; each arg is a distinct secret field
    *,
    subject_sheet: CharacterSheet,
    provenance: str,
    level: int = SecretLevel.UNCOMMON_KNOWLEDGE,
    content: str = "",
    category: SecretCategory | None = None,
    consequences: str = "",
    subject_aware: bool = True,
    author_persona: Persona | None = None,
    legend_deed: LegendEntry | None = None,
    mission_deed: MissionDeedRecord | None = None,
    scene: Scene | None = None,
    hook: Secret | None = None,
    subject_persona: Persona | None = None,
) -> Secret:
    """Author a secret about ``subject_sheet``, enforcing the anchor-scales-with-level rule.

    ``subject_persona`` names the face the secret is about when it was aimed at one (#5403):
    an accusation of the Grey Fox is about the Grey Fox. Left out, it is the subject's own face.

    Raises ``SecretError`` if the request violates an invariant (e.g. a player-flavor secret
    above Level 1, or a player-flavor secret carrying an act anchor). The model's ``clean`` is
    the single source of truth for those rules; this surface just translates its
    ``ValidationError`` into a typed, user-facing error.

    The optional ``legend_deed`` / ``mission_deed`` / ``scene`` anchor the secret to the recorded
    act it is the hidden truth behind (#1573) — one act, surfaced through several records. Pass
    whichever records exist; action-anchored minting sets them here at creation.
    """
    secret = Secret(
        subject_sheet=subject_sheet,
        provenance=provenance,
        level=level,
        content=content,
        category=category,
        consequences=consequences,
        subject_aware=subject_aware,
        author_persona=author_persona,
        legend_deed=legend_deed,
        mission_deed=mission_deed,
        scene=scene,
        hook=hook,
        subject_persona=subject_persona,
    )
    try:
        secret.full_clean()
    except ValidationError as exc:
        msg = "; ".join(exc.messages)
        raise SecretError(msg, user_message=msg) from exc
    secret.save()
    return secret


def add_secret_victim(
    secret: Secret,
    *,
    organization: Organization | None = None,
    persona: Persona | None = None,
    severity: int | None = None,
) -> SecretVictim:
    """Name a victim of ``secret``'s underlying fact: an organization or a persona (#4448).

    On the secret's first exposure an organization victim's reputation of the subject drops by
    the secret's level default, and a persona victim is told and decides their own reaction.
    The level decides the size unless ``severity`` is given, which only a named-organization
    act sets (its reaction was already sized when the act was authored). Naming the same
    victim twice returns the existing row. Raises ``SecretError`` unless exactly one of
    ``organization`` / ``persona`` is given.
    """
    if (organization is None) == (persona is None):
        msg = "A secret's victim is exactly one of an organization or a persona."
        raise SecretError(msg, user_message=msg)
    victim, _ = SecretVictim.objects.get_or_create(
        secret=secret,
        organization=organization,
        persona=persona,
        defaults={"severity": severity},
    )
    return victim


def author_truth(
    hook: Secret,
    *,
    content: str,
    level: int = SecretLevel.UNCOMMON_KNOWLEDGE,
    category: SecretCategory | None = None,
    consequences: str = "",
) -> Secret:
    """Write the truth under a hook, unknown to its subject until revealed (#4397).

    A GM-authored, subject-unaware secret about the hook's own subject, pointing at the hook.
    The player keeps reading the hook ("dreams that tell"); the truth ("the naga schemer")
    reaches them only through a ``SecretKnowledge`` grant, like any subject-unaware secret.
    """
    return author_secret(
        subject_sheet=hook.subject_sheet,
        provenance=SecretProvenance.GM_AUTHORED,
        level=level,
        content=content,
        category=category,
        consequences=consequences,
        subject_aware=False,
        hook=hook,
    )


def hooks_for_subject(sheet: CharacterSheet) -> QuerySet[Secret]:
    """Every hook a character carries, for the GM at their table (#4397).

    A hook is any top-level secret about the subject, aware or not: a creation pick's secret
    (a distinction minted into one), a staff-written secret, a line the player left. The
    truths under them come from ``truths_by_hook`` (one query, never a prefetch cached on
    the shared rows); the caller gates who may read this, since it shows what the subject
    does not know.
    """
    return (
        Secret.objects.filter(subject_sheet=sheet, hook__isnull=True)
        .select_related("category", "author_persona")
        .order_by("created_date", "pk")
    )


def truths_by_hook(sheet: CharacterSheet) -> dict[int, list[Secret]]:
    """The truths under each of a character's hooks, keyed by the hook's pk (#4397)."""
    grouped: dict[int, list[Secret]] = {}
    for truth in (
        Secret.objects.filter(subject_sheet=sheet, hook__isnull=False)
        .select_related("category")
        .order_by("created_date", "pk")
    ):
        grouped.setdefault(truth.hook_id, []).append(truth)
    return grouped


def set_secret_act_anchor(
    secret: Secret,
    *,
    legend_deed: LegendEntry | None = None,
    mission_deed: MissionDeedRecord | None = None,
    scene: Scene | None = None,
) -> Secret:
    """Set (or clear) the recorded act a secret is the hidden truth behind (#1573).

    The sole mutator for the act anchor. One secret = one act; the act may surface through a
    mission deed, its public legend telling, and/or the scene it happened in — pass whichever
    records apply. This sets the **complete** anchor state: a record not passed is cleared (so
    re-anchoring is explicit, never an accidental partial merge). All-None clears the anchor.
    Validates via the model's ``clean`` (an anchored secret cannot be player-flavor); raises
    ``SecretError`` on violation.
    """
    secret.legend_deed = legend_deed
    secret.mission_deed = mission_deed
    secret.scene = scene
    try:
        secret.full_clean()
    except ValidationError as exc:
        msg = "; ".join(exc.messages)
        raise SecretError(msg, user_message=msg) from exc
    secret.save()
    return secret


def author_player_flavor_secret(
    *,
    subject_sheet: CharacterSheet,
    author_persona: Persona,
    content: str,
    category: SecretCategory | None = None,
) -> Secret:
    """Author a Level-1 player-flavor secret (the only tier a player may free-write).

    Capped at Level 1 by construction — flavor has no mechanical effect, so its truth is moot
    and it can never be mistaken for canon (the OOC author attribution rides on
    ``author_persona``).
    """
    return author_secret(
        subject_sheet=subject_sheet,
        provenance=SecretProvenance.PLAYER_FLAVOR,
        level=SecretLevel.UNCOMMON_KNOWLEDGE,
        content=content,
        category=category,
        author_persona=author_persona,
    )


def mint_accusation(  # noqa: PLR0913 — keyword-only; each arg is a distinct secret field
    *,
    accuser_persona: Persona,
    subject_persona: Persona,
    content: str,
    level: int = SecretLevel.UNCOMMON_KNOWLEDGE,
    category: SecretCategory | None = None,
    legend_deed: LegendEntry | None = None,
    mission_deed: MissionDeedRecord | None = None,
    scene: Scene | None = None,
) -> Secret:
    """Mint a player-authored ACCUSATION — a false scandal about *someone else* (#1825).

    The player-facing frame-job author path. Thin over :func:`author_secret` with
    ``provenance=ACCUSATION`` (so it may carry weight + anchor to an *alleged* deed, unlike
    player-flavor). Falsity stays emergent — divergence between the alleged deed and truth, never
    a stored flag; a leaked accusation mints heat/reputation like a true scandal until disproven.

    This is the FIRST mint path where the subject is **not** the actor: an accusation is about a
    target, so ``subject_persona`` must not be one of the accuser's own faces (no self-framing).
    The accusation is about the face named (#5403): its subject is that persona's character, and
    every reader sees the persona's name (``Secret.subject_name``), never the character behind it.
    ``level`` is clamped to ``ACCUSATION_MAX_LEVEL`` (PLACEHOLDER cap). **The consent gate is NOT
    enforced here** — the caller (``MintAccusationAction``) checks ``consent_blocks_targeting``
    against the target's ``hostile`` antagonism category before minting.
    """
    subject_sheet = subject_persona.character_sheet
    if accuser_persona.character_sheet_id == subject_sheet.pk:
        msg = "An accusation must be about someone else, not yourself."
        raise SecretError(msg, user_message=msg)
    if level > ACCUSATION_MAX_LEVEL:
        msg = "That accusation is too grave to mint without evidence."
        raise SecretError(msg, user_message=msg)
    secret = author_secret(
        subject_sheet=subject_sheet,
        subject_persona=subject_persona,
        provenance=SecretProvenance.ACCUSATION,
        level=level,
        content=content,
        category=category,
        author_persona=accuser_persona,
        legend_deed=legend_deed,
        mission_deed=mission_deed,
        scene=scene,
    )
    # The author knows their own accusation — so a Level-1 smear is immediately gossipable by
    # its framer (`gossip plant`, #1572), the light-tier spread of the counter-play (#1825).
    # Best-effort: an author with no roster entry (an edge case) simply gets no knowledge row.
    from world.roster.models import RosterEntry  # noqa: PLC0415

    author_entry = RosterEntry.objects.filter(
        character_sheet=accuser_persona.character_sheet
    ).first()
    if author_entry is not None:
        grant_secret_knowledge(roster_entry=author_entry, secret=secret)
    return secret


def accusation_permitted(*, framer_sheet: CharacterSheet, target_sheet: CharacterSheet) -> bool:
    """Target-side consent gate for a frame-job (#1825) — may *framer* accuse *target*?

    Mirrors the theft gate (``steal_permitted``): a tenure-less subject (NPC/org) is always
    frameable; a played target must have opted into being antagonised via their All Antagonism
    consent group (#2170, #5412), which defaults to Friends and whitelist. The Hostile group is
    not read: it carries its own open default for Intimidate, so a player's Hostile setting
    never moves framing. Returns True when minting is allowed. The mint action re-checks this.
    """
    from world.consent.constants import ANTAGONISM_CATEGORY_KEY  # noqa: PLC0415
    from world.consent.models import SocialConsentCategory  # noqa: PLC0415
    from world.consent.services import consent_blocks_targeting  # noqa: PLC0415
    from world.roster.models import RosterTenure  # noqa: PLC0415

    def _active_tenure(sheet: CharacterSheet) -> RosterTenure | None:
        return RosterTenure.objects.filter(
            roster_entry__character_sheet=sheet, end_date__isnull=True
        ).first()

    target_tenure = _active_tenure(target_sheet)
    if target_tenure is None:
        return True  # NPC/tenure-less subject — antagonism-allowed by default (mirrors theft)
    try:
        antagonism = SocialConsentCategory.objects.get_by_natural_key(ANTAGONISM_CATEGORY_KEY)
    except SocialConsentCategory.DoesNotExist:
        return True  # category not seeded (bare test DB) — no gate to apply
    return not consent_blocks_targeting(
        owner_tenure=target_tenure,
        category=antagonism,
        actor_tenure=_active_tenure(framer_sheet),
    )


def grant_secret_knowledge(
    *,
    roster_entry: RosterEntry,
    secret: Secret,
    knows_category: bool = False,
    knows_consequences: bool = False,
) -> SecretKnowledge:
    """Record that a character knows a secret, unlocking the given layers (idempotent).

    Holding the row is the **fact** layer; ``knows_category`` / ``knows_consequences`` unlock the
    extra layers. Monotonic — re-granting only ever unlocks more, never re-hides. This is the
    single entry point discovery surfaces (clue acquisition, evidence-sharing, GM grant) call.
    """
    held, created = SecretKnowledge.objects.get_or_create(roster_entry=roster_entry, secret=secret)
    updates: list[str] = []
    if knows_category and not held.knows_category:
        held.knows_category = True
        updates.append("knows_category")
    if knows_consequences and not held.knows_consequences:
        held.knows_consequences = True
        updates.append("knows_consequences")
    if updates:
        held.save(update_fields=updates)
    if created:
        # First time this character learns the fact — if they are the *victim* of it and a
        # player runs them, prompt them so they can decide a relationship effect (#1429).
        _notify_secret_victim_on_learn(secret, roster_entry)
        _resolve_beat_on_learn(secret, roster_entry)
    return held


def _resolve_beat_on_learn(secret: Secret, roster_entry: RosterEntry) -> None:
    """A secret that names a beat of its subject's own life fills it in (#4124).

    Called by ``grant_secret_knowledge`` the first time a character learns a
    secret. Only the subject learning their own past resolves the beat; anyone
    else learning it changes nothing on the sheet.
    """
    beat_row = secret.resolves_beat
    if beat_row is None or roster_entry.character_sheet_id != secret.subject_sheet_id:
        return
    if beat_row.sheet_id != secret.subject_sheet_id or not beat_row.unknown:
        return
    beat_row.unknown = False
    beat_row.save(update_fields=["unknown"])


# Authored by Dan (2026-06-23) — the framing line shown after the now-known secret's text. (Not
# PLACEHOLDER: dictated wording.) The telnet "+grievance" pointer is telnet-specific; the web
# routes to the grievance widget instead — see the bridge note (FE follow-up).
_VICTIM_LEARN_PROMPT = (
    "A now public secret implies you have been wronged. "
    "If you would like to respond, use +grievance"
)


def _notify_secret_victim_on_learn(secret: Secret, roster_entry: RosterEntry) -> None:
    """Notify a learner who is this secret's victim, so they may register a grudge (#1429).

    The persona-victim *effect* is **decided by the victim**, never auto-applied: the
    relationship system is consent-gated and player-driven, so we only *prompt* — the victim then
    uses the normal relationship flow toward the perpetrator at their discretion. Fires only when
    the learner is a registered ``SecretVictim`` of this secret **and** the character is run by an
    account (``get_account_for_character``); NPC victims have no one to decide, so nothing fires.
    """
    from world.narrative.constants import NarrativeCategory  # noqa: PLC0415
    from world.narrative.services import send_narrative_message  # noqa: PLC0415
    from world.roster.selectors import get_account_for_character  # noqa: PLC0415
    from world.secrets.models import SecretVictim  # noqa: PLC0415

    sheet = roster_entry.character_sheet
    is_victim = SecretVictim.objects.filter(secret=secret, persona__character_sheet=sheet).exists()
    if not is_victim or get_account_for_character(sheet.character) is None:
        return
    # Send the now-known secret's own text, then the prompt to respond.
    body = f"{secret.content}\n\n{_VICTIM_LEARN_PROMPT}" if secret.content else _VICTIM_LEARN_PROMPT
    send_narrative_message(recipients=[sheet], body=body, category=NarrativeCategory.SYSTEM)


def secret_known_to(secret: Secret, roster_entry: RosterEntry) -> bool:
    """Whether this character already holds the fact of this secret (#1334)."""
    return SecretKnowledge.objects.filter(secret=secret, roster_entry=roster_entry).exists()


def register_secret_grievance(
    *,
    roster_entry: RosterEntry,
    secret: Secret,
    option: GrievanceOption | None = None,
    custom_points: int | None = None,
) -> CharacterRelationship:
    """A secret's victim registers a grievance against its subject (#1429).

    The shared seam both the web endpoint and the telnet ``+grievance`` command call. The viewing
    character must be a registered ``SecretVictim`` of ``secret`` **and** already hold the fact —
    you can't grudge a wrong you haven't learned. Source is the face that was wronged, target the
    face the secret is about (#5403); the chosen swing is applied via
    ``relationships.register_grievance``,
    which returns the victim's own side of the tie. Raises ``SecretError`` if the caller isn't an
    entitled victim.
    """
    from world.relationships.services import register_grievance  # noqa: PLC0415 — avoid cycle
    from world.secrets.models import SecretGrievance, SecretVictim  # noqa: PLC0415

    sheet = roster_entry.character_sheet
    victim = (
        SecretVictim.objects.filter(secret=secret, persona__character_sheet=sheet)
        .select_related("persona")
        .first()
    )
    if victim is None:
        msg = "You are not a wronged party to this secret."
        raise SecretError(msg, user_message=msg)
    if not secret_known_to(secret, roster_entry):
        msg = "You have not learned this secret."
        raise SecretError(msg, user_message=msg)
    # One grievance per secret per victim — answering is a one-time choice; no stacking grudges.
    if SecretGrievance.objects.filter(secret=secret, victim_sheet=sheet).exists():
        msg = "You have already answered this secret."
        raise SecretError(msg, user_message=msg)
    side = register_grievance(
        source=victim.persona,
        target=secret.subject_face,
        option=option,
        custom_points=custom_points,
    )
    SecretGrievance.objects.create(secret=secret, victim_sheet=sheet)
    return side


# --- Reputation bridge (#1429) ------------------------------------------------------------


@dataclass(frozen=True)
class SecretExposureResult:
    """What a secret's exposure did to reputation (#1429).

    ``society_reputation_deltas`` is the **diffuse** channel (archetype · each society's
    principles); ``organization_victim_deltas`` is the **relational** channel (direct hits to
    victim orgs, independent of their philosophy). ``notified_persona_victim_ids`` are PC victims
    who, on the secret going public, were granted the knowledge and prompted to decide a
    relationship effect of their own (never auto-applied — the relationship flow is player-driven).
    """

    newly_exposed_society_ids: tuple[int, ...] = ()
    society_reputation_deltas: dict[int, int] = field(default_factory=dict)
    organization_victim_deltas: dict[int, int] = field(default_factory=dict)
    notified_persona_victim_ids: tuple[int, ...] = ()


def _apply_relational_exposure(
    secret: Secret, persona: Persona
) -> tuple[dict[int, int], list[int]]:
    """Apply the first-exposure **relational** channel (direct victim hits) (#1429).

    Returns ``(organization_victim_deltas, notified_persona_victim_ids)``. Organization victims
    take an ``OrganizationReputation`` delta independent of philosophy; persona victims are granted
    the knowledge (prompting a player-driven relationship decision) and recorded. Helper for
    ``expose_secret`` — only called on the first exposure of a secret.
    """
    from world.roster.models import RosterEntry  # noqa: PLC0415 — cross-app, avoid cycle at load
    from world.societies.constants import OrganizationReputationCause  # noqa: PLC0415
    from world.societies.renown import (  # noqa: PLC0415 — cross-app, avoid import cycle at load
        bump_organization_reputation,
    )

    org_deltas: dict[int, int] = {}
    notified_persona_ids: list[int] = []
    default_severity = DEFAULT_VICTIM_SEVERITY_BY_LEVEL.get(secret.level, 0)
    for victim in secret.victims.select_related("organization", "persona__character_sheet"):
        if victim.organization_id:
            severity = victim.severity if victim.severity is not None else default_severity
            new_value = bump_organization_reputation(
                persona,
                victim.organization,
                -severity,
                cause=OrganizationReputationCause.SECRET_EXPOSED,
                secret=secret,
            )
            if new_value is not None:
                org_deltas[victim.organization_id] = new_value
        elif victim.persona_id:
            # Going public reaches the victim too: grant a PC victim the knowledge, which
            # prompts them (via grant_secret_knowledge) to decide a relationship effect.
            victim_entry = RosterEntry.objects.filter(
                character_sheet=victim.persona.character_sheet
            ).first()
            if victim_entry is not None:
                grant_secret_knowledge(roster_entry=victim_entry, secret=secret)
                notified_persona_ids.append(victim.persona_id)
    return org_deltas, notified_persona_ids


def expose_secret(secret: Secret, *, societies: Iterable[Society]) -> SecretExposureResult:
    """Fire the reputation consequences of a secret becoming known to ``societies`` (#1429).

    The reveal→reputation bridge. A secret is just an unrevealed fact; exposing it to a society
    feeds the existing renown engine:

    - **Diffuse channel** — each newly-exposed society reads the secret's ``archetypes`` through
      its own principles (so an ambition-prizing society and a pious one net opposite signs).
      Fired one-shot per society via ``societies_exposed`` (re-exposure never double-fires).
    - **Relational channel** — on the *first* exposure, each victim takes a direct hit
      **independent of their philosophy**: organization victims get an ``OrganizationReputation``
      delta (``severity`` or, if null, the level default); persona victims are recorded only
      (their personal-grudge effect is deferred — see ``SecretVictim``).

    Reputation is attributed to the face the secret is about (``Secret.subject_face``, #5403;
    only established/primary identities accrue reputation, enforced downstream). Idempotent
    across re-exposure.
    """
    from world.societies.renown import (  # noqa: PLC0415 — cross-app, avoid import cycle at load
        apply_archetype_society_reputation,
    )

    persona = secret.subject_face
    already_exposed = set(secret.societies_exposed.values_list("pk", flat=True))
    newly = [society for society in societies if society.pk not in already_exposed]
    first_exposure = not already_exposed and bool(newly)

    society_deltas: dict[int, int] = {}
    if newly:
        secret.societies_exposed.add(*newly)
        society_deltas = apply_archetype_society_reputation(persona, newly, secret.archetypes.all())

    org_deltas: dict[int, int] = {}
    notified_persona_ids: list[int] = []
    if first_exposure:
        org_deltas, notified_persona_ids = _apply_relational_exposure(secret, persona)

    return SecretExposureResult(
        newly_exposed_society_ids=tuple(society.pk for society in newly),
        society_reputation_deltas=society_deltas,
        organization_victim_deltas=org_deltas,
        notified_persona_victim_ids=tuple(notified_persona_ids),
    )


def reverse_secret_exposure(secret: Secret, *, numerator: int = 1, denominator: int = 1) -> None:
    """Apply compensating reputation bumps for a secret's prior exposure (#1825).

    The disprove seam refutation (partial) and nullification (full) share: re-derives
    what ``expose_secret`` applied — the diffuse archetype deltas against every society
    in ``societies_exposed`` and the relational hits on organization victims — and bumps
    the negation, scaled by ``numerator/denominator`` (integer floor). ``societies_exposed``
    is left untouched: the secret *was* exposed; the world just stops believing it.

    NOT idempotent — a re-run compensates again. Callers own the once-only guard
    (``AccusationRebuttal`` uniqueness; the nullification record).
    """
    from world.societies.constants import OrganizationReputationCause  # noqa: PLC0415
    from world.societies.renown import (  # noqa: PLC0415 — cross-app, avoid cycle at load
        bump_organization_reputation,
        bump_society_reputation,
        compute_archetype_society_delta,
    )

    persona = secret.subject_face
    societies = list(secret.societies_exposed.all())
    if not societies:
        return
    archetypes = list(secret.archetypes.all())
    if archetypes:
        for society in societies:
            delta = compute_archetype_society_delta(archetypes, society)
            if delta:
                bump_society_reputation(persona, society, -(delta * numerator // denominator))
    default_severity = DEFAULT_VICTIM_SEVERITY_BY_LEVEL.get(secret.level, 0)
    for victim in secret.victims.select_related("organization"):
        if victim.organization_id:
            severity = victim.severity if victim.severity is not None else default_severity
            bump_organization_reputation(
                persona,
                victim.organization,
                severity * numerator // denominator,
                cause=OrganizationReputationCause.SECRET_REVERSED,
                secret=secret,
            )


# --- Listing (shared by the web viewset + the telnet +secrets command) -------------------
# Sort keys, mapped to ordering tuples. Same keys for both shelves; the field paths differ
# because "your own" lists Secret rows and "known about others" lists SecretKnowledge rows.
_OWN_SORTS: dict[str, tuple[str, ...]] = {
    "level": ("-level", "-created_date"),
    "recent": ("-created_date",),
    "category": ("category__name", "-level"),
}
#: The known-shelf sort that orders by the name a reader sees for the subject.
_SUBJECT_SORT = "subject"
_KNOWN_SORTS: dict[str, tuple[str, ...]] = {
    "level": ("-secret__level", "-found_at"),
    "recent": ("-found_at",),
    "category": ("secret__category__name", "-secret__level"),
    # Ordered by the name a reader sees (``subject_face_name``, annotated below), never the
    # real name behind a mask (#5403).
    _SUBJECT_SORT: ("subject_face_name", "-secret__level"),
}
SECRET_SORT_KEYS: tuple[str, ...] = tuple(_KNOWN_SORTS)


def about_face_q(persona: Persona, *, prefix: str = "") -> Q:
    """Rows whose secret is about ``persona``'s face (#5403); ``prefix`` reaches the secret.

    The query form of ``Secret.subject_face``: a secret names ``subject_persona`` when set,
    and its subject's PRIMARY face when not. So a person's tab never lists what was said
    about one of their masks.
    """
    from django.db.models import Q  # noqa: PLC0415

    from world.scenes.constants import PersonaType  # noqa: PLC0415

    about = Q(**{f"{prefix}subject_persona": persona})
    if persona.persona_type == PersonaType.PRIMARY:
        about |= Q(
            **{
                f"{prefix}subject_persona__isnull": True,
                f"{prefix}subject_sheet_id": persona.character_sheet_id,
            }
        )
    return about


def _subject_face_name(prefix: str) -> Coalesce:
    """The name ``Secret.subject_name`` reads, as a query expression (for ordering only)."""
    from django.db.models import CharField, OuterRef, Subquery  # noqa: PLC0415
    from django.db.models.functions import Coalesce  # noqa: PLC0415

    from world.scenes.constants import PersonaType  # noqa: PLC0415
    from world.scenes.models import Persona  # noqa: PLC0415

    primary_name = Persona.objects.filter(
        character_sheet_id=OuterRef(f"{prefix}subject_sheet_id"),
        persona_type=PersonaType.PRIMARY,
    ).values("name")[:1]
    return Coalesce(
        f"{prefix}subject_persona__name",
        Subquery(primary_name),
        output_field=CharField(),
    )


def secrets_owned_by(sheet: CharacterSheet, *, sort: str = "level") -> QuerySet[Secret]:
    """The secrets a character **owns** — its own shelf (#1334).

    Single-owner: ``subject_sheet`` is the sole owner, and the owner knows their own secrets in
    full (no Unknown layers). ``sort`` is one of ``_OWN_SORTS`` (defaults to most-dangerous-first).
    """
    from django.db.models import Q  # noqa: PLC0415

    order = _OWN_SORTS.get(sort, _OWN_SORTS["level"])
    # subject_aware=False rows (#2062 subject-unaware truths, e.g. hidden parentage)
    # stay off the owner's shelf until a SecretKnowledge row grants the fact.
    aware = Q(subject_aware=True)
    entry = _current_roster_entry_for(sheet)
    if entry is not None:
        aware |= Q(known_by__roster_entry=entry)
    return (
        Secret.objects.filter(Q(subject_sheet=sheet) & aware)
        .distinct()
        .select_related(
            "category",
            "author_persona",
            "subject_persona",
            "subject_sheet",
            "legend_deed",
            "mission_deed",
            "scene",
        )
        .order_by(*order)
    )


def _current_roster_entry_for(sheet: CharacterSheet) -> RosterEntry | None:
    """The sheet's RosterEntry, or None (test/NPC sheets outside the roster flow)."""
    from world.roster.models import RosterEntry  # noqa: PLC0415

    try:
        return sheet.roster_entry
    except RosterEntry.DoesNotExist:
        return None


def known_secrets_for(
    roster_entry: RosterEntry,
    *,
    subject_persona: Persona | None = None,
    sort: str = "recent",
) -> QuerySet[SecretKnowledge]:
    """The secrets a character has **learned about others** — held records (#1334).

    Optionally scoped to one face, ``subject_persona`` (a single person's tab, #5403: the
    secrets about that face, never the ones about another face of the same character).
    Partial-knowledge layers
    stay locked per the held row; the serializer/command renders locked layers as "Unknown".
    Query-free downstream: pulls the subject name + category + author. ``sort`` ∈ ``_KNOWN_SORTS``.
    """
    qs = SecretKnowledge.objects.filter(roster_entry=roster_entry).select_related(
        "secret",
        "secret__category",
        "secret__author_persona",
        "secret__subject_persona",
        "secret__subject_sheet",
        "secret__legend_deed",
        "secret__mission_deed",
        "secret__scene",
    )
    if subject_persona is not None:
        qs = qs.filter(about_face_q(subject_persona, prefix="secret__"))
    order = _KNOWN_SORTS.get(sort, _KNOWN_SORTS["recent"])
    if sort == _SUBJECT_SORT:
        qs = qs.annotate(subject_face_name=_subject_face_name("secret__"))
    return qs.order_by(*order)


def secrets_explaining(
    *,
    roster_entry: RosterEntry,
    legend_deed: LegendEntry | None = None,
    mission_deed: MissionDeedRecord | None = None,
    scene: Scene | None = None,
) -> QuerySet[SecretKnowledge]:
    """The secrets a viewer KNOWS that are the hidden truth behind a given act (#1573).

    The "vice-versa" direction of the cross-link: from a public record (a legend deed, a mission
    deed, or a scene), the secrets *this character has already learned* that explain it. Gated by
    ``SecretKnowledge`` — you only see the truth behind a deed if you already hold that secret, so
    the backlink never leaks a secret's existence to someone who hasn't earned it. Pass exactly one
    record; passing none returns an empty queryset.
    """
    if legend_deed is not None:
        anchor_filter = {"secret__legend_deed": legend_deed}
    elif mission_deed is not None:
        anchor_filter = {"secret__mission_deed": mission_deed}
    elif scene is not None:
        anchor_filter = {"secret__scene": scene}
    else:
        return SecretKnowledge.objects.none()
    return (
        SecretKnowledge.objects.filter(roster_entry=roster_entry, **anchor_filter)
        .select_related(
            "secret", "secret__category", "secret__subject_persona", "secret__subject_sheet"
        )
        .order_by("-found_at")
    )


def mint_leverage(
    *,
    holder_sheet: CharacterSheet,
    subject_sheet: CharacterSheet,
    founded_on: Secret,
) -> Leverage:
    """Record standing leverage ``holder_sheet`` holds over ``subject_sheet`` (#1680).

    Called when a blackmail action succeeds. Idempotent — one row per
    ``(holder, subject, secret)`` (the unique constraint) — so re-pressing the same
    secret doesn't stack. A standing marker; the per-time throttle on spending it as a
    favor is the consumer's ``OfferCooldown``, not consumption here.
    """
    leverage, _ = Leverage.objects.get_or_create(
        holder_sheet=holder_sheet,
        subject_sheet=subject_sheet,
        founded_on=founded_on,
    )
    return leverage


def has_leverage(*, holder_sheet: CharacterSheet, subject_persona: Persona) -> bool:
    """True if ``holder_sheet`` holds standing leverage over the face ``subject_persona`` (#1680).

    Leverage is over the face its secret is about (``Secret.subject_face``, #5403): leverage
    from a secret about Alice reaches Alice's own face and not her Grey Fox mask, unless the
    holder has discovered that the two faces are one person (``same_face_for``). So coercing a
    mask never succeeds because of what is held over the person under it.
    """
    from world.scenes.services import same_face_for  # noqa: PLC0415

    held = Leverage.objects.filter(
        holder_sheet=holder_sheet, subject_sheet_id=subject_persona.character_sheet_id
    ).select_related("founded_on__subject_persona", "founded_on__subject_sheet")
    return any(
        same_face_for(holder_sheet, row.founded_on.subject_face, subject_persona) for row in held
    )


def reveal_leveraged_secret(*, revealer_sheet: CharacterSheet, secret: Secret) -> bool:
    """Play the blackmail card: expose ``secret`` and spend the leverage founded on it (#1680).

    Guarded to a holder — you can only reveal a secret you actually hold leverage from.
    Fires the exposure→renown bridge (``expose_secret``) against the societies of the **face
    the secret is about** (#5403: a mask's secret never reaches the circles of the face under
    it; they judge the archetypes by their principles; victim-org hits
    fire regardless via the relational channel). Once public it is no longer *secret*
    leverage, so every ``Leverage`` founded on it clears — a one-time card. Already-coerced
    ``NPCAsset`` relationships persist (they're a separate, standing consequence).

    Returns True if the reveal fired; False if the revealer holds no leverage on the secret.
    """
    from world.societies.models import OrganizationMembership, Society  # noqa: PLC0415

    if not Leverage.objects.filter(holder_sheet=revealer_sheet, founded_on=secret).exists():
        return False
    society_ids = OrganizationMembership.objects.filter(persona=secret.subject_face).values_list(
        "organization__society_id", flat=True
    )
    societies = Society.objects.filter(pk__in=set(society_ids))
    expose_secret(secret, societies=societies)
    # The secret is out — leverage founded on it is spent (coerced assets stay).
    Leverage.objects.filter(founded_on=secret).delete()
    return True


def character_knows_secret(*, knower_sheet: CharacterSheet, secret: Secret) -> bool:
    """True if the character (by current tenure) holds knowledge of ``secret`` (#1680).

    The ammo gate behind ``BlackmailAmmoPrerequisite`` — you can only press a secret you
    actually know. ``SecretKnowledge`` is roster-scoped, so this resolves the sheet to its
    current ``RosterEntry`` first (a sheet with no current tenure knows nothing).
    """
    roster_entry = _current_roster_entry_for(knower_sheet)
    if roster_entry is None:
        return False
    return SecretKnowledge.objects.filter(roster_entry=roster_entry, secret=secret).exists()
