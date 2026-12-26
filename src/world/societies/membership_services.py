"""Organization membership lifecycle services (#1511).

All state mutations for generic (non-covenant) organization membership live
here. Actions are thin wrappers that call these functions.
"""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING

from django.db import transaction
from django.utils import timezone

from world.scenes.block_services import org_join_blocked
from world.societies.exceptions import (
    AlreadyOrganizationMemberError,
    CannotDemoteError,
    CannotPromoteError,
    CrossOrganizationRankError,
    InvalidOrganizationPersonaError,
    InvalidOrganizationRankError,
    InviteeNotReceptiveError,
    NotAGenericOrganizationError,
    NotAuthorizedToInviteError,
    NotAuthorizedToKickError,
    NotAuthorizedToLeadOrgRitualError,
    NotAuthorizedToManageOrganizationError,
    NotAuthorizedToManageRanksError,
    NotOrganizationMemberError,
    OrganizationMemberBlockError,
    OrganizationOfferNotForYouError,
    OrganizationOfferPendingError,
    OrganizationOfferResolvedError,
)

if TYPE_CHECKING:
    from world.magic.models.sessions import RitualSession
    from world.scenes.models import Persona
    from world.societies.models import (
        Organization,
        OrganizationMembership,
        OrganizationMembershipOffer,
        OrganizationRank,
        Vacancy,
    )

# Organization type name used to detect covenant-style organizations.
_COVENANT_TYPE_NAME = "covenant"


def _assert_generic_organization(organization: Organization) -> None:
    """Raise if the organization is a covenant, which has its own lifecycle."""
    if organization.org_type and organization.org_type.name == _COVENANT_TYPE_NAME:
        raise NotAGenericOrganizationError


def ensure_default_rank_ladder(organization: Organization) -> list[OrganizationRank]:
    """Create the default five-rank ladder for a generic organization if absent.

    Covenants are skipped — their rank ladder lives in the covenants app.
    """
    if organization.ranks.exists():
        return list(organization.ranks.order_by("tier"))

    if organization.org_type and organization.org_type.name == _COVENANT_TYPE_NAME:
        return []

    ranks = []
    for tier in range(1, 6):
        title = organization.get_rank_title(tier)
        is_top = tier == 1
        ranks.append(
            organization.ranks.create(
                name=title,
                tier=tier,
                can_invite=is_top,
                can_kick=is_top,
                can_manage_ranks=is_top,
                can_lead_rituals=is_top,
                can_declare_standing=is_top,
                # #3286: every default rank can post to the org's own board (rank
                # and file coordination is the point); moderation is leadership-only,
                # mirroring can_manage_ranks.
                can_post_to_board=True,
                can_moderate_board=is_top,
                can_resolve_appeals=is_top,
            )
        )
    return ranks


def base_rank_for_organization(organization: Organization) -> OrganizationRank:
    """Return the lowest (tier 5) rank for an organization, creating the ladder if needed."""
    ensure_default_rank_ladder(organization)
    return organization.ranks.order_by("-tier").first()


def active_membership_for_persona(
    organization: Organization,
    persona: Persona,
) -> OrganizationMembership | None:
    """Return the active membership for a persona in an organization, or None."""
    from world.societies.models import OrganizationMembership  # noqa: PLC0415

    return (
        OrganizationMembership.objects.active()
        .filter(organization=organization, persona=persona)
        .select_related("rank")
        .first()
    )


def _assert_higher_rank(
    actor_membership: OrganizationMembership,
    target_membership: OrganizationMembership,
) -> None:
    if actor_membership.rank.tier >= target_membership.rank.tier:
        raise NotAuthorizedToManageOrganizationError


@transaction.atomic
def join_organization(
    organization: Organization,
    persona: Persona,
    *,
    rank: OrganizationRank | None = None,
    vacancy: Vacancy | None = None,
) -> OrganizationMembership:
    """Create a new active membership; base rank unless ``rank`` names a rung of this org."""
    from world.societies.models import OrganizationMembership  # noqa: PLC0415

    _assert_generic_organization(organization)

    if active_membership_for_persona(organization, persona) is not None:
        raise AlreadyOrganizationMemberError

    if not persona.is_established_or_primary:
        raise InvalidOrganizationPersonaError

    joining_sheet = persona.character_sheet
    member_sheets = [
        m.persona.character_sheet
        for m in OrganizationMembership.objects.active()
        .filter(organization=organization)
        .select_related("persona__character_sheet")
    ]
    if org_join_blocked(joining_sheet=joining_sheet, member_sheets=member_sheets):
        raise OrganizationMemberBlockError

    if rank is not None and rank.organization_id != organization.pk:
        raise InvalidOrganizationRankError
    if rank is None:
        rank = base_rank_for_organization(organization)
    membership = OrganizationMembership.objects.create(
        organization=organization, persona=persona, rank=rank, vacancy=vacancy
    )
    sync_covert_membership_secret(membership)
    # #3780: what the organization knows, its new member now knows.
    from world.codex.services import apply_organization_codex_grants  # noqa: PLC0415

    apply_organization_codex_grants(membership)
    return membership


def covert_membership_secret_level(rank: OrganizationRank | None) -> int:
    """The level a covert membership's Secret holds, by the rank's tier (#2820)."""
    from world.societies.constants import (  # noqa: PLC0415
        COVERT_SECRET_DEFAULT_LEVEL,
        COVERT_SECRET_LEVEL_BY_TIER,
    )

    tier = rank.tier if rank is not None else None
    return COVERT_SECRET_LEVEL_BY_TIER.get(tier, COVERT_SECRET_DEFAULT_LEVEL)


def covert_membership_secret_words(
    persona_name: str, organization: Organization
) -> tuple[str, str]:
    """The content and consequences a covert membership's Secret is minted with (#2820).
    Shared by ``sync_covert_membership_secret`` and the character-creation waiting sheet,
    which lists the secret before it exists (#5206)."""
    return (
        f"{persona_name} is secretly a member of {organization.name}.",
        (
            "If this comes out they would be linked to the organization's deeds. "
            "Its enemies would target them."
        ),
    )


def sync_covert_membership_secret(membership: OrganizationMembership) -> None:
    """Mint/level the covert-membership Secret (#2820).

    Covert orgs only. First call mints a subject-anchored, GM-provenance
    Secret ("X is secretly a member of Y") and back-links it on the
    membership; later calls (promote/demote) re-level it to the rank tier —
    the spymaster's identity is a far more dangerous secret than a courier's.
    Idempotent; the secret survives leaving (having been one stays secret).
    """
    from world.secrets.services import author_secret  # noqa: PLC0415

    org = membership.organization
    if not org.is_covert:
        return
    level = covert_membership_secret_level(membership.rank if membership.rank_id else None)

    if membership.covert_secret_id is not None:
        secret = membership.covert_secret
        if secret.level != level:
            secret.level = level
            secret.save(update_fields=["level"])
        return

    from world.secrets.constants import SecretProvenance  # noqa: PLC0415

    content, consequences = covert_membership_secret_words(membership.persona.name, org)
    secret = author_secret(
        subject_sheet=membership.persona.character_sheet,
        provenance=SecretProvenance.GM_AUTHORED,
        level=level,
        content=content,
        consequences=consequences,
    )
    # subject_aware: they know they joined. author_secret defaults leave it
    # False; flip it — this is the one field the service doesn't take.
    secret.subject_aware = True
    secret.save(update_fields=["subject_aware"])
    membership.covert_secret = secret
    membership.save(update_fields=["covert_secret"])


@transaction.atomic
def leave_organization(membership: OrganizationMembership) -> None:
    """Record a voluntary departure from an organization."""
    if membership.left_at is not None:
        return
    membership.left_at = timezone.now()
    membership.save(update_fields=["left_at"])


def invite_to_organization(
    organization: Organization,
    from_persona: Persona,
    to_persona: Persona,
) -> OrganizationMembershipOffer:
    """Create an INVITE offer from one member to another persona.

    Not atomic as a whole: the staff flag of a refusal across a block has to stay (#5846).
    A waiting invitation that a block or mute keeps out of the invitee's lists gives way to
    this one, since nobody but its sender knows of it.
    """
    from world.scenes.block_services import (  # noqa: PLC0415
        closed_request_faces,
        closed_waiting_ids,
    )
    from world.societies.models import OrganizationMembershipOffer  # noqa: PLC0415

    _assert_generic_organization(organization)

    actor_membership = active_membership_for_persona(organization, from_persona)
    if actor_membership is None or not actor_membership.rank.can_invite:
        raise NotAuthorizedToInviteError

    if not to_persona.is_established_or_primary:
        raise InvalidOrganizationPersonaError

    if active_membership_for_persona(organization, to_persona) is not None:
        raise AlreadyOrganizationMemberError

    if closed_request_faces(
        sender_sheet=from_persona.character_sheet, faces=[to_persona], flag=True
    ):
        raise InviteeNotReceptiveError(to_persona.name)

    waiting = (
        OrganizationMembershipOffer.objects.filter(
            organization=organization,
            to_persona=to_persona,
            kind=OrganizationMembershipOffer.Kind.INVITE,
            status=OrganizationMembershipOffer.Status.PENDING,
        )
        .select_related("from_persona")
        .first()
    )
    if waiting is not None and not closed_waiting_ids(
        [(waiting.pk, waiting.from_persona, to_persona)]
    ):
        raise OrganizationOfferPendingError

    with transaction.atomic():
        if waiting is not None:
            waiting.status = OrganizationMembershipOffer.Status.CANCELLED
            waiting.resolved_at = timezone.now()
            waiting.save(update_fields=["status", "resolved_at"])
        return OrganizationMembershipOffer.objects.create(
            organization=organization,
            from_persona=from_persona,
            to_persona=to_persona,
            kind=OrganizationMembershipOffer.Kind.INVITE,
        )


@transaction.atomic
def apply_to_organization(
    organization: Organization,
    from_persona: Persona,
) -> OrganizationMembershipOffer:
    """Create an APPLICATION offer from a persona to an organization."""
    from world.societies.models import OrganizationMembershipOffer  # noqa: PLC0415

    _assert_generic_organization(organization)

    if not from_persona.is_established_or_primary:
        raise InvalidOrganizationPersonaError

    if active_membership_for_persona(organization, from_persona) is not None:
        raise AlreadyOrganizationMemberError

    if OrganizationMembershipOffer.objects.filter(
        organization=organization,
        from_persona=from_persona,
        kind=OrganizationMembershipOffer.Kind.APPLICATION,
        status=OrganizationMembershipOffer.Status.PENDING,
    ).exists():
        raise OrganizationOfferPendingError

    return OrganizationMembershipOffer.objects.create(
        organization=organization,
        from_persona=from_persona,
        kind=OrganizationMembershipOffer.Kind.APPLICATION,
    )


def _maybe_join_tradition(membership: OrganizationMembership) -> None:
    """Trigger the tradition-join lifecycle when the org is a tradition's teaching org.

    Ruling 1 on #2441: accepting membership in a tradition's teaching org
    (``Organization.tradition`` set) triggers ``world.magic.services.
    tradition_membership.join_tradition``. ``societies`` importing a ``magic``
    service here is the dependent flow calling the domain service — mirrors
    several existing ``world.magic`` -> ``world.societies`` imports elsewhere in
    the codebase (e.g. ``magic/audere_majora.py``, ``magic/services/gain.py``);
    a lazy cross-app service call in either direction is an established pattern
    here, not a layering violation. No-op when the org isn't a tradition org.

    Catches ``AlreadyInTraditionError`` and swallows it: re-accepting membership
    in an org for a tradition the character is already actively in (e.g.
    rejoining after being kicked, tradition membership never left) must not fail
    the org-membership accept — the tradition side is already in the target
    state, which is exactly what "idempotent" means for this trigger.
    """
    organization = membership.organization
    if organization.tradition_id is None:
        return

    from world.magic.exceptions import AlreadyInTraditionError  # noqa: PLC0415
    from world.magic.services.tradition_membership import join_tradition  # noqa: PLC0415

    with contextlib.suppress(AlreadyInTraditionError):
        join_tradition(
            membership.persona.character_sheet,
            organization.tradition,
            via_membership=membership,
        )


@transaction.atomic
def accept_invitation(
    offer: OrganizationMembershipOffer,
    as_persona: Persona,
) -> OrganizationMembership:
    """Accept an INVITE offer and create a membership."""
    if offer.status != offer.Status.PENDING:
        raise OrganizationOfferResolvedError
    if offer.kind != offer.Kind.INVITE:
        raise OrganizationOfferResolvedError
    if offer.to_persona_id != as_persona.pk:
        raise OrganizationOfferNotForYouError

    membership = join_organization(offer.organization, as_persona)
    _maybe_join_tradition(membership)
    offer.status = offer.Status.ACCEPTED
    offer.resolved_at = timezone.now()
    offer.save(update_fields=["status", "resolved_at"])
    return membership


@transaction.atomic
def decline_invitation(
    offer: OrganizationMembershipOffer,
    as_persona: Persona,
) -> None:
    """Decline an INVITE offer."""
    if offer.status != offer.Status.PENDING:
        raise OrganizationOfferResolvedError
    if offer.to_persona_id != as_persona.pk:
        raise OrganizationOfferNotForYouError

    offer.status = offer.Status.DECLINED
    offer.resolved_at = timezone.now()
    offer.save(update_fields=["status", "resolved_at"])


@transaction.atomic
def accept_application(
    offer: OrganizationMembershipOffer,
    actor_persona: Persona,
) -> OrganizationMembership:
    """Accept an APPLICATION offer on behalf of the organization."""
    if offer.status != offer.Status.PENDING or offer.kind != offer.Kind.APPLICATION:
        raise OrganizationOfferResolvedError

    actor_membership = active_membership_for_persona(offer.organization, actor_persona)
    if actor_membership is None or not actor_membership.rank.can_invite:
        raise NotAuthorizedToInviteError

    membership = join_organization(offer.organization, offer.from_persona)
    _maybe_join_tradition(membership)
    offer.status = offer.Status.ACCEPTED
    offer.resolved_at = timezone.now()
    offer.save(update_fields=["status", "resolved_at"])
    return membership


@transaction.atomic
def decline_application(
    offer: OrganizationMembershipOffer,
    actor_persona: Persona,
) -> None:
    """Decline an APPLICATION offer on behalf of the organization."""
    if offer.status != offer.Status.PENDING or offer.kind != offer.Kind.APPLICATION:
        raise OrganizationOfferResolvedError

    actor_membership = active_membership_for_persona(offer.organization, actor_persona)
    if actor_membership is None or not actor_membership.rank.can_invite:
        raise NotAuthorizedToInviteError

    offer.status = offer.Status.DECLINED
    offer.resolved_at = timezone.now()
    offer.save(update_fields=["status", "resolved_at"])


@transaction.atomic
def promote_member(
    target_membership: OrganizationMembership,
    actor_membership: OrganizationMembership,
) -> OrganizationMembership:
    """Move a member one tier higher (lower tier number)."""
    if actor_membership.left_at is not None or not actor_membership.rank.can_manage_ranks:
        raise NotAuthorizedToManageRanksError

    if target_membership.organization_id != actor_membership.organization_id:
        raise CrossOrganizationRankError

    if target_membership.left_at is not None or target_membership.exiled_at is not None:
        raise NotOrganizationMemberError

    _assert_higher_rank(actor_membership, target_membership)

    current_tier = target_membership.rank.tier
    if current_tier <= 1:
        raise CannotPromoteError

    new_rank = actor_membership.organization.ranks.filter(tier=current_tier - 1).first()
    if new_rank is None:
        raise CannotPromoteError

    target_membership.rank = new_rank
    target_membership.save(update_fields=["rank"])
    sync_covert_membership_secret(target_membership)
    return target_membership


@transaction.atomic
def demote_member(
    target_membership: OrganizationMembership,
    actor_membership: OrganizationMembership,
) -> OrganizationMembership:
    """Move a member one tier lower (higher tier number)."""
    if actor_membership.left_at is not None or not actor_membership.rank.can_manage_ranks:
        raise NotAuthorizedToManageRanksError

    if target_membership.organization_id != actor_membership.organization_id:
        raise CrossOrganizationRankError

    if target_membership.left_at is not None or target_membership.exiled_at is not None:
        raise NotOrganizationMemberError

    _assert_higher_rank(actor_membership, target_membership)

    current_tier = target_membership.rank.tier
    if current_tier >= 5:  # noqa: PLR2004
        raise CannotDemoteError

    new_rank = actor_membership.organization.ranks.filter(tier=current_tier + 1).first()
    if new_rank is None:
        raise CannotDemoteError

    target_membership.rank = new_rank
    target_membership.save(update_fields=["rank"])
    sync_covert_membership_secret(target_membership)
    return target_membership


@transaction.atomic
def expel_member(
    target_membership: OrganizationMembership,
    actor_membership: OrganizationMembership,
) -> None:
    """Forcibly remove a member from an organization."""
    if actor_membership.left_at is not None or not actor_membership.rank.can_kick:
        raise NotAuthorizedToKickError

    if target_membership.organization_id != actor_membership.organization_id:
        raise CrossOrganizationRankError

    if target_membership.left_at is not None or target_membership.exiled_at is not None:
        return

    _assert_higher_rank(actor_membership, target_membership)

    target_membership.exiled_at = timezone.now()
    target_membership.left_at = timezone.now()
    target_membership.save(update_fields=["exiled_at", "left_at"])


def assert_initiator_can_lead_org_ritual(*, session: RitualSession) -> None:
    """Draft-time gate for the generic org-induction ritual: the initiator must hold
    a can_lead_rituals rank in the target organization. Dispatched via
    Ritual.draft_validator_path from draft_session. Mirrors
    world.covenants.services.assert_initiator_can_induct, but keys on
    can_lead_rituals (ceremony-leadership authority) rather than can_invite
    (plain-invite authority) — these are deliberately distinct authorities for
    generic orgs (#1868).
    """
    from world.magic.constants import ReferenceKind  # noqa: PLC0415
    from world.magic.exceptions import SessionTargetMissingError  # noqa: PLC0415

    target_ref = session.references.filter(
        participant__isnull=True,
        kind=ReferenceKind.ORGANIZATION,
    ).first()
    if target_ref is None or target_ref.ref_organization is None:
        raise SessionTargetMissingError
    organization = target_ref.ref_organization

    _assert_generic_organization(organization)

    initiator_persona = session.initiator.primary_persona
    actor_membership = active_membership_for_persona(organization, initiator_persona)
    if actor_membership is None or not actor_membership.rank.can_lead_rituals:
        raise NotAuthorizedToLeadOrgRitualError


def induct_organization_member_via_session(*, session: RitualSession) -> OrganizationMembership:
    """Dispatched on fire of the generic org-induction ritual. Unpacks the session
    into join_organization args.

    Walks the session-level ORGANIZATION reference to get the target organization,
    then finds the candidate — the one ACCEPTED participant who isn't the initiator
    (guaranteed unique: the ritual's participation_rule is BILATERAL, which requires
    exactly 2 accepted participants to fire). Reuses join_organization unchanged —
    every one of its existing failure modes (AlreadyOrganizationMemberError,
    InvalidOrganizationPersonaError, OrganizationMemberBlockError) applies here too.
    """
    from world.magic.constants import ParticipantState, ReferenceKind  # noqa: PLC0415
    from world.magic.exceptions import (  # noqa: PLC0415
        RequiredReferenceMissingError,
        SessionTargetMissingError,
    )

    target_ref = session.references.filter(
        participant__isnull=True,
        kind=ReferenceKind.ORGANIZATION,
    ).first()
    if target_ref is None or target_ref.ref_organization is None:
        raise SessionTargetMissingError
    organization = target_ref.ref_organization

    candidate_sheet = None
    for p in session.participants.filter(state=ParticipantState.ACCEPTED):
        if p.character_sheet_id != session.initiator_id:
            candidate_sheet = p.character_sheet
            break
    if candidate_sheet is None:
        raise RequiredReferenceMissingError

    return join_organization(organization, candidate_sheet.primary_persona)
