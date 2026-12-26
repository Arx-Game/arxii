"""Org pacts & betrothal services (#2999): diplomacy with teeth.

OrgPact is the signed-paper instrument (proposed by one leadership, ratified
by the other, terms as levers); betrayal is a stamped world event with a
permanent prestige cost, never untracked prose. Betrothal is the promised
union — a fraction of the eventual alliance's weight now, the wedding rite
as the payoff (union + marriage pact + tier prestige in one stroke).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.db import models, transaction
from django.utils import timezone

from world.societies.houses.constants import (
    BETROTHAL_BREAK_PRESTIGE_PENALTY,
    SCANDAL_PRESTIGE_PENALTY,
    OrgPactDissolutionReason,
    PactDissolutionReason,
    StatureShiftCause,
)
from world.societies.houses.models import Betrothal, BetrothalTerm, MarriagePact, OrgPact, PactKind
from world.societies.houses.services import (
    CommitmentSpec,
    HousesServiceError,
    dissolve_pact,
    is_org_leader,
    sign_marriage_pact,
)

if TYPE_CHECKING:
    from collections.abc import Iterable

    from world.character_sheets.models import CharacterSheet
    from world.roster.models import Kinsperson, Union
    from world.scenes.models import Persona
    from world.societies.models import Organization


def _require_leader(persona: Persona, org: Organization, action: str) -> None:
    if not is_org_leader(persona, org):
        msg = f"{persona} may not {action} for org {org.pk}"
        raise HousesServiceError(msg, user_message="Only the org's leadership may do that.")


def _reprice(orgs, *, cause: str) -> None:
    """Both parties reprice immediately: diplomacy is news."""
    from world.societies.houses.models import HouseStature  # noqa: PLC0415
    from world.societies.houses.stature_services import (  # noqa: PLC0415
        recompute_stature,
        record_shift,
    )

    for org in orgs:
        stature = HouseStature.objects.filter(organization=org).first()
        before = stature.true_total if stature is not None else 0
        stature = recompute_stature(org)
        delta = stature.true_total - before
        stature.perceived_total = max(0, stature.perceived_total + delta)
        stature.save(update_fields=["perceived_total", "updated_at"])
        record_shift(org, cause=cause, delta_true=delta, delta_perceived=delta)


def _refuse_closed_leaders(proposer: Persona, org: Organization) -> None:
    """A block or mute with anybody who leads ``org`` refuses the proposal (#5846).

    Judged by the face that holds the rank, so a refusal never says who wears a mask now.
    """
    from world.scenes.action_services import NOT_RECEPTIVE_REFUSAL  # noqa: PLC0415
    from world.scenes.block_services import closed_request_faces  # noqa: PLC0415
    from world.societies.models import OrganizationMembership  # noqa: PLC0415

    leaders = OrganizationMembership.objects.filter(
        organization=org,
        left_at__isnull=True,
        exiled_at__isnull=True,
        rank__can_manage_ranks=True,
    ).exclude(persona__character_sheet=proposer.character_sheet)
    if closed_request_faces(
        sender_sheet=proposer.character_sheet,
        faces=[row.persona for row in leaders.select_related("persona")],
        flag=True,
    ):
        msg = f"a block or mute closes a pact proposal to org {org.pk}"
        raise HousesServiceError(msg, user_message=NOT_RECEPTIVE_REFUSAL.format(target=org.name))


def propose_org_pact(
    *, kind: PactKind, proposer: Persona, party_a: Organization, party_b: Organization
) -> OrgPact:
    """One leadership offers terms; nothing binds until the other ratifies."""
    if party_a.pk == party_b.pk:
        msg = "a pact needs two orgs"
        raise HousesServiceError(msg, user_message="An org cannot ally with itself.")
    _require_leader(proposer, party_a, "propose a pact")
    if OrgPact.objects.filter(
        models.Q(party_a=party_a, party_b=party_b) | models.Q(party_a=party_b, party_b=party_a),
        kind=kind,
        dissolved_at__isnull=True,
    ).exists():
        msg = f"pact of kind {kind.pk} already live between {party_a.pk}/{party_b.pk}"
        raise HousesServiceError(
            msg, user_message="Such a pact already stands (or awaits an answer)."
        )
    _refuse_closed_leaders(proposer, party_b)
    return OrgPact.objects.create(kind=kind, party_a=party_a, party_b=party_b, proposed_by=proposer)


@transaction.atomic
def ratify_org_pact(pact: OrgPact, *, ratifier: Persona) -> OrgPact:
    """The counterparty's leadership signs: levers arm, both houses reprice."""
    if pact.ratified_at is not None or pact.dissolved_at is not None:
        msg = f"pact {pact.pk} is not awaiting ratification"
        raise HousesServiceError(msg, user_message="That pact is not awaiting an answer.")
    _require_leader(ratifier, pact.party_b, "ratify a pact")
    pact.ratified_at = timezone.now()
    if pact.kind.income_share_pct:
        from world.currency.models import OrgObligation  # noqa: PLC0415

        pact.obligation = OrgObligation.objects.create(
            from_organization=pact.party_a,
            to_organization=pact.party_b,
            name=f"{pact.kind.name}: {pact.party_a.name} to {pact.party_b.name}",
            percent=pact.kind.income_share_pct,
        )
    pact.save(update_fields=["ratified_at", "obligation"])
    _reprice((pact.party_a, pact.party_b), cause=StatureShiftCause.PACT_SIGNED)
    return pact


@transaction.atomic
def dissolve_org_pact(
    pact: OrgPact, *, reason: str, betrayer: Organization | None = None
) -> OrgPact:
    """End the pact. BETRAYAL costs the betrayer standing, permanently."""
    if pact.dissolved_at is not None:
        return pact
    pact.dissolved_at = timezone.now()
    pact.dissolution_reason = reason
    pact.save(update_fields=["dissolved_at", "dissolution_reason"])
    if pact.obligation is not None and pact.obligation.active:
        pact.obligation.active = False
        pact.obligation.save(update_fields=["active"])
    if reason == OrgPactDissolutionReason.BETRAYAL and betrayer is not None:
        betrayer.accumulated_prestige -= SCANDAL_PRESTIGE_PENALTY
        betrayer.save(update_fields=["accumulated_prestige"])
    _reprice((pact.party_a, pact.party_b), cause=StatureShiftCause.PACT_DISSOLVED)
    return pact


def flag_betrayal_between(attacker: Organization, victim: Organization) -> int:
    """A hostile act between pact partners stamps BETRAYAL on every live pact.

    Called from offensive spy-task resolution; future war declarations use
    the same seam. Returns how many pacts were betrayed.
    """
    pacts = OrgPact.objects.filter(
        models.Q(party_a=attacker, party_b=victim) | models.Q(party_a=victim, party_b=attacker),
        ratified_at__isnull=False,
        dissolved_at__isnull=True,
    )
    count = 0
    for pact in pacts:
        dissolve_org_pact(pact, reason=OrgPactDissolutionReason.BETRAYAL, betrayer=attacker)
        count += 1
    return count


def standing_org_pacts(org: Organization):
    return OrgPact.objects.filter(
        models.Q(party_a=org) | models.Q(party_b=org),
        ratified_at__isnull=False,
        dissolved_at__isnull=True,
    ).select_related("kind", "party_a", "party_b")


# ---------------------------------------------------------------------------
# Betrothal → wedding
# ---------------------------------------------------------------------------


def propose_betrothal(  # noqa: PLR0913 — two people, two houses, a proposer, terms
    *,
    proposer: Persona,
    kinsperson_a: Kinsperson,
    kinsperson_b: Kinsperson,
    senior_house: Organization,
    junior_house: Organization,
    terms: list[CommitmentSpec] | None = None,
    expires_at=None,
) -> Betrothal:
    """Record the promised union with its negotiated terms held in draft."""
    _require_leader(proposer, senior_house, "propose a betrothal")
    if kinsperson_a.pk == kinsperson_b.pk:
        msg = "a betrothal needs two people"
        raise HousesServiceError(msg, user_message="A betrothal needs two people.")
    for kin in (kinsperson_a, kinsperson_b):
        if kin.is_deceased:
            msg = f"kinsperson {kin.pk} is deceased"
            raise HousesServiceError(msg, user_message="The dead are past betrothal.")
        if Betrothal.objects.filter(
            models.Q(kinsperson_a=kin) | models.Q(kinsperson_b=kin),
            broken_at__isnull=True,
            wed_at__isnull=True,
        ).exists():
            msg = f"kinsperson {kin.pk} is already promised"
            raise HousesServiceError(msg, user_message="One of them is already promised.")
    betrothal = Betrothal.objects.create(
        kinsperson_a=kinsperson_a,
        kinsperson_b=kinsperson_b,
        senior_house=senior_house,
        junior_house=junior_house,
        expires_at=expires_at,
    )
    for spec in terms or []:
        BetrothalTerm.objects.create(
            betrothal=betrothal,
            kind=spec.kind,
            owed_by_senior=spec.owed_by_senior,
            committed_person=spec.committed_person,
            amount=spec.amount,
            percent=spec.percent,
            notes=spec.notes,
        )
    _reprice((betrothal.senior_house, betrothal.junior_house), cause=StatureShiftCause.PACT_SIGNED)
    return betrothal


def break_betrothal(betrothal: Betrothal, *, breaking_house: Organization) -> Betrothal:
    """A broken promise is a scandal: flat permanent standing cost."""
    if not betrothal.is_active:
        msg = f"betrothal {betrothal.pk} is not active"
        raise HousesServiceError(msg, user_message="That promise no longer stands.")
    betrothal.broken_at = timezone.now()
    betrothal.save(update_fields=["broken_at"])
    breaking_house.accumulated_prestige -= BETROTHAL_BREAK_PRESTIGE_PENALTY
    breaking_house.save(update_fields=["accumulated_prestige"])
    _reprice(
        (betrothal.senior_house, betrothal.junior_house), cause=StatureShiftCause.PACT_DISSOLVED
    )
    return betrothal


@transaction.atomic
def solemnize_wedding(betrothal: Betrothal):
    """The rite lands everything at once (#2999): union, pact, tier prestige.

    What a betrothal adds to a wedding (#4232): the union a pactless wedding
    also records, plus the marriage pact with the negotiated BetrothalTerms
    (executed as PactCommitments through ``sign_marriage_pact``), the tier
    prestige, and ``wed_at`` on the promise itself.
    """
    from world.roster.services.kinship import (  # noqa: PLC0415
        KinshipServiceError,
        record_union,
        wedlock_union_kind,
    )
    from world.societies.houses.stature_services import (  # noqa: PLC0415
        award_marriage_tier_prestige,
    )

    if not betrothal.is_active:
        msg = f"betrothal {betrothal.pk} is not active"
        raise HousesServiceError(msg, user_message="That promise no longer stands.")
    try:
        marriage_kind = wedlock_union_kind()
    except KinshipServiceError as exc:
        raise HousesServiceError(str(exc), user_message=exc.user_message) from exc
    union = record_union(
        kind=marriage_kind,
        members=[betrothal.kinsperson_a, betrothal.kinsperson_b],
        started_at=timezone.now(),
    )
    specs = [
        CommitmentSpec(
            kind=term.kind,
            owed_by_senior=term.owed_by_senior,
            committed_person=term.committed_person,
            amount=term.amount,
            percent=term.percent,
            notes=term.notes,
        )
        for term in betrothal.terms.all()
    ]
    pact = sign_marriage_pact(
        union=union,
        senior_house=betrothal.senior_house,
        junior_house=betrothal.junior_house,
        commitments=specs,
    )
    award_marriage_tier_prestige(
        union, senior_house=betrothal.senior_house, junior_house=betrothal.junior_house
    )
    betrothal.wed_at = timezone.now()
    betrothal.save(update_fields=["wed_at"])
    return pact


def vows_read_as_standing(
    vows: Iterable[Betrothal], viewer_sheet: CharacterSheet | None
) -> list[Betrothal]:
    """The unbroken ``vows`` that still read as a promise to ``viewer_sheet``.

    An unwed vow, and one wed under a face this reader may not read (#5403): a promise
    that dropped off the list would say which two the masked wedding married.
    """
    from world.roster.services.kinship import union_faces_known  # noqa: PLC0415

    hidden = [
        set(pact.union.members.values_list("pk", flat=True))
        for pact in MarriagePact.objects.filter(
            dissolved_at__isnull=True, union__made_under_faces=True
        ).select_related("union")
        if not union_faces_known(pact.union, viewer_sheet)
    ]
    return [
        vow
        for vow in vows
        if vow.wed_at is None or {vow.kinsperson_a_id, vow.kinsperson_b_id} in hidden
    ]


@transaction.atomic
def initiate_divorce(initiator_sheet: CharacterSheet, union: Union) -> Union:
    """Either spouse may end a living union unilaterally (#2358 overnight ruling).

    Writes ``Union.ended_at`` (``end_union``, the field's first writer since
    #2062), dissolves the bound ``MarriagePact`` under
    ``PactDissolutionReason.DIVORCE`` if one still stands — this already fires
    ``apply_pact_shift``'s house-level alliance reprice, the pre-existing,
    non-punitive consequence of any dissolution — then applies a personal
    deed-prestige hit to BOTH spouses through the same channel
    ``award_marriage_tier_prestige`` uses. The initiator's hit is steeper
    (PLACEHOLDER magnitudes, ``DIVORCE_INITIATOR_PRESTIGE_PENALTY``/
    ``DIVORCE_OTHER_SPOUSE_PRESTIGE_PENALTY``).
    """
    from world.roster.models import Kinsperson  # noqa: PLC0415
    from world.roster.services.kinship import end_union  # noqa: PLC0415
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415
    from world.societies.houses.constants import (  # noqa: PLC0415
        DIVORCE_INITIATOR_PRESTIGE_PENALTY,
        DIVORCE_OTHER_SPOUSE_PRESTIGE_PENALTY,
    )
    from world.societies.renown import award_deed_prestige  # noqa: PLC0415

    initiator_kin = Kinsperson.objects.filter(sheet=initiator_sheet).first()
    if initiator_kin is None or not union.members.filter(pk=initiator_kin.pk).exists():
        msg = f"sheet {initiator_sheet.pk} is not a party to union {union.pk}"
        raise HousesServiceError(msg, user_message="You are not a party to that union.")
    if union.ended_at is not None:
        msg = f"union {union.pk} has already ended"
        raise HousesServiceError(msg, user_message="That marriage has already ended.")

    end_union(union)
    pact = MarriagePact.objects.filter(union=union, dissolved_at__isnull=True).first()
    if pact is not None:
        dissolve_pact(pact, reason=PactDissolutionReason.DIVORCE)

    for member in union.members.select_related("sheet"):
        if member.sheet is None:
            continue
        persona = active_persona_for_sheet(member.sheet)
        if persona is None:
            continue
        penalty = (
            DIVORCE_INITIATOR_PRESTIGE_PENALTY
            if member.pk == initiator_kin.pk
            else DIVORCE_OTHER_SPOUSE_PRESTIGE_PENALTY
        )
        award_deed_prestige(persona, -penalty)
    return union


__all__ = [
    "PactDissolutionReason",
    "break_betrothal",
    "dissolve_org_pact",
    "flag_betrayal_between",
    "initiate_divorce",
    "propose_betrothal",
    "propose_org_pact",
    "ratify_org_pact",
    "solemnize_wedding",
    "standing_org_pacts",
]
