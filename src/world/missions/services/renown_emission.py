"""#735 — Mission terminal-route renown award emission.

Parallel to ``rewards.emit_terminal_rewards`` (the flat-reward emitter),
this module walks ``route.renown_awards`` (``MissionRenownAward`` rows)
and fires ``fire_renown_award`` for each award × recipient pair.

Recipient resolution mirrors the flat-reward side:

* ``contract_holder_only=True`` → exactly one fire, on the contract
  holder's persona. Prefer ``MissionInstance.accepted_as_persona`` when
  set (the persona the holder presented when accepting the mission);
  fall back to the holder character's PRIMARY persona.
* ``contract_holder_only=False`` → fire on every participant's PRIMARY
  persona. Same ALL_EQUAL distribution as the flat-reward path; BY_ROLE
  / BY_PARTICIPATION rules remain stub-sealed.

Renown awards are independent of flat-reward emission — failing one
does not block the other. They run inside the same atomic resolution
block in ``services.resolution``, so partial failures roll back together.
"""

from __future__ import annotations

from collections import defaultdict
from typing import TYPE_CHECKING

from world.missions.constants import RewardGroupRule
from world.missions.models import MissionParticipant, MissionRenownAward
from world.missions.services.legend_pricing import mission_settlement_context
from world.scenes.name_search import worn_persona_of_sheet
from world.societies.named_organizations import mission_reactions, named_organization_bases

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.missions.models import (
        MissionDeedRecord,
        MissionInstance,
        MissionOptionRoute,
    )
    from world.scenes.models import Persona
    from world.societies.named_organizations import NamedReaction
    from world.societies.renown import RenownAwardResult


_ERR_UNIMPLEMENTED_RULE = (
    "reward_group_rule={rule!r} is not implemented for renown emission; "
    "missions authored against it must wait for the broader BY_ROLE / "
    "BY_PARTICIPATION support that the flat-reward path also stub-seals."
)


def emit_terminal_renown_awards(
    instance: MissionInstance,
    route: MissionOptionRoute,
    deed: MissionDeedRecord,
) -> list[RenownAwardResult]:
    """Fire ``fire_renown_award`` for each MissionRenownAward on ``route``.

    Returns the list of ``RenownAwardResult`` objects, useful for tests
    and downstream notification.

    No-ops when the route has no authored renown awards.

    Raises ``NotImplementedError`` when a broadcast renown award is
    authored on an instance with BY_ROLE / BY_PARTICIPATION distribution
    (stub-sealed parallel to the flat-reward side).
    """
    from world.societies.models import NamedOrganization  # noqa: PLC0415

    # A plain list: a row that two owners share goes to each of them (ADR-5789).
    awards = list(route.renown_awards.prefetch_related("archetypes"))  # noqa: PREFETCH_STRING
    if not awards:
        return []

    from world.missions.services.rewards import _ordered_participants  # noqa: PLC0415

    rule = instance.template.reward_group_rule
    participants = _ordered_participants(instance)

    results: list[RenownAwardResult] = []
    holder_persona_cache: Persona | None = None
    # #4473: the organizations every award names, in one query, and the sizes in another.
    named_by_award: dict[int, list[NamedOrganization]] = defaultdict(list)
    for named in NamedOrganization.objects.filter(
        mission_award__in=[award.pk for award in awards]
    ).select_related("organization__society"):
        named_by_award[named.mission_award_id].append(named)
    bases = named_organization_bases()
    for award in awards:
        archetypes = list(award.archetypes.all())
        reactions = mission_reactions(named_by_award[award.pk], award.magnitude, bases)
        if award.contract_holder_only:
            holder_persona_cache = holder_persona_cache or _resolve_holder_persona(
                instance, participants
            )
            if holder_persona_cache is None:
                continue
            results.append(_fire_award(award, holder_persona_cache, archetypes, reactions, deed))
            continue
        # Broadcast — distribute per reward_group_rule.
        if rule != RewardGroupRule.ALL_EQUAL:
            raise NotImplementedError(_ERR_UNIMPLEMENTED_RULE.format(rule=rule))
        results.extend(
            _fire_award(
                award, _resolve_participant_persona(participant), archetypes, reactions, deed
            )
            for participant in participants
        )
    # #1765 — criminality belongs to the RUN (user-ratified): tag every legend
    # entry born of it BEFORE knowledge grants, so any later spread mints heat.
    _tag_criminal_entries(deed, results)
    _grant_party_witness_knowledge(results, participants)
    # #2047 — link the minted LegendEntry rows to the deed so tale-time
    # LegendDeedStory seeding can find them.
    _link_legend_entries(deed, results)
    return results


def _link_legend_entries(deed: MissionDeedRecord, results: list[RenownAwardResult]) -> None:
    """#2047 — populate ``deed.legend_entries`` from the minted entries."""
    entry_ids = [r.legend_entry_id for r in results if r.legend_entry_id is not None]
    if not entry_ids:
        return
    from world.societies.models import LegendEntry  # noqa: PLC0415

    deed.legend_entries.set(LegendEntry.objects.filter(pk__in=entry_ids))


def _tag_criminal_entries(deed: MissionDeedRecord, results: list[RenownAwardResult]) -> None:
    """#1765 — declare each minted legend entry an account of the run's crimes.

    A run with a deed that carries ``PROPAGATION/CRIME_WATCH`` reward lines
    (``ref`` = CrimeKind slug; ``emit_terminal_rewards`` persists them just
    before this runs) was a crime, and every participant's legend entry is an
    account of it — so each participant soaks their own heat as word of their
    part spreads (``accrue_for_deed_knowledge``). Unknown slugs are dropped
    here silently; the report-time writer logs them loudly.
    """
    from world.justice.models import CrimeKind  # noqa: PLC0415
    from world.justice.services import tag_deed_crimes  # noqa: PLC0415
    from world.missions.constants import DeedRewardKind, DeedRewardSink  # noqa: PLC0415
    from world.missions.models import MissionDeedRewardLine  # noqa: PLC0415
    from world.societies.models import LegendEntry  # noqa: PLC0415

    refs = set(
        MissionDeedRewardLine.objects.filter(
            deed__instance=deed.instance,
            kind=DeedRewardKind.PROPAGATION,
            sink=DeedRewardSink.CRIME_WATCH,
        ).values_list("ref", flat=True)
    )
    if not refs:
        return
    kinds = list(CrimeKind.objects.filter(slug__in=refs))
    if not kinds:
        return
    entry_ids = [r.legend_entry_id for r in results if r.legend_entry_id is not None]
    for entry in LegendEntry.objects.filter(pk__in=entry_ids):
        tag_deed_crimes(entry, kinds)


def _grant_party_witness_knowledge(
    results: list[RenownAwardResult],
    participants: list,
) -> None:
    """#902 — the mission party witnessed each deed born from this run.

    Bystanders in the final room deliberately get nothing (assumption of
    ignorance — mission endings can be obscured); only MissionParticipants
    learn what was done.
    """
    entry_ids = [r.legend_entry_id for r in results if r.legend_entry_id is not None]
    if not entry_ids:
        return
    from world.societies.constants import DeedKnowledgeSource  # noqa: PLC0415
    from world.societies.knowledge_services import grant_deed_knowledge  # noqa: PLC0415
    from world.societies.models import LegendEntry  # noqa: PLC0415

    party = [
        persona
        for persona in (_resolve_participant_persona(p) for p in participants)
        if persona is not None
    ]
    for entry in LegendEntry.objects.filter(pk__in=entry_ids):
        grant_deed_knowledge(deed=entry, personas=party, source=DeedKnowledgeSource.WITNESSED)


def _fire_award(
    award: MissionRenownAward,
    persona: Persona,
    archetypes: list,
    reactions: list[NamedReaction],
    deed: MissionDeedRecord,
) -> RenownAwardResult:
    """Fire one award on one persona, with the organizations it names (#4473)."""
    from world.societies.renown import fire_renown_award  # noqa: PLC0415
    from world.stories.services.lethality import beat_is_non_lethal  # noqa: PLC0415

    # #3468: the pricing rule is shared with the deferred POST_CRON grant and
    # lives in one place now (missions.services.legend_pricing). A mission is
    # its own settled context — its template's risk_tier IS what was at stake.
    template = award.route.option.node.template
    settled_risk, station = mission_settlement_context(template, persona.character_sheet)
    if beat_is_non_lethal(deed.instance.source_beat):
        settled_risk = None  # it still brings renown, never Legend (#6146)
    return fire_renown_award(
        persona=persona,
        magnitude=award.magnitude or None,
        risk=award.risk or None,
        archetypes=archetypes,
        reach=award.reach_override or None,
        title=_award_title(award),
        settled_risk=settled_risk,
        station=station,
        scope=template.scope,
        named_reactions=reactions,
        mission_deed=deed,
    )


def _award_title(award: MissionRenownAward) -> str:
    """Human-readable title for the LegendEntry this award produces."""
    template = award.route.option.node.template
    return f"Mission deed: {template.name}"


def _resolve_holder_persona(
    instance: MissionInstance,
    participants: list,
) -> Persona | None:
    """Pick the persona to credit for a contract_holder_only award.

    Prefer ``MissionInstance.accepted_as_persona`` when set; fall back
    to the face the contract-holding participant wears (#5403).
    Returns None when neither path resolves a persona.
    """
    if instance.accepted_as_persona_id is not None:
        return instance.accepted_as_persona
    holder = next((p for p in participants if p.is_contract_holder), None)
    if holder is None:
        return None
    return _resolve_participant_persona(holder)


def _resolve_participant_persona(participant: object) -> Persona:
    """Each broadcast recipient is credited as the face invited, else the one worn (#5403).

    Broadcast renown distribution doesn't carry per-participant persona
    choice the way ``accepted_as_persona`` does for the holder.
    """
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    return participant.persona or active_persona_for_sheet(participant.character)


def invited_face(instance: MissionInstance, sheet: CharacterSheet) -> Persona | None:
    """The face ``sheet`` was invited to this run as, or None for one not invited (#5403)."""
    row = MissionParticipant.objects.filter(instance=instance, character_id=sheet.pk).first()
    return None if row is None else row.persona


def run_face(
    instance: MissionInstance,
    sheet: CharacterSheet,
    participant: MissionParticipant | None = None,
) -> Persona | None:
    """The face ``sheet`` goes by on this run (#5403).

    The one who accepted the run keeps the face they accepted it as, and somebody invited
    keeps the face they were invited as; everyone else goes by the face they wear.
    ``participant`` is their row when the caller holds it.
    """
    accepted = instance.accepted_as_persona
    if accepted is not None and accepted.character_sheet_id == sheet.pk:
        return accepted
    invited = participant.persona if participant is not None else invited_face(instance, sheet)
    return invited or worn_persona_of_sheet(sheet)
