"""Evaluate an Upbringing's questionnaire against a draft (#3660).

Pure reads: which questions are shown, which groups a group question offers,
what influence prices an answer, and which Distinctions the picked answers bundle.
Models, validators, serializers and finalize all call this rather than
re-deriving the rules. A hidden question's stored answers are ignored
everywhere (the same rule the family-path switch has followed since #3617).

``anchor_for`` is the one resolver every caller uses to find the organization
behind a question's answer. A GROUP question sourced from the player's own
family or the house they served needs no ``origin_anchors`` entry at all: the
frontend cannot know the family's org id ahead of time, so ``anchor_for``
derives it from the draft itself. Validation, pricing and finalize all call
through here so the three never drift apart (#3660 controller ruling A).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, TypedDict

from world.character_creation.constants import AnchorSource, FamilyPath, QuestionKind

if TYPE_CHECKING:
    from collections.abc import Iterable

    from world.character_creation.models import (
        CharacterDraft,
        OriginTemplateSlot,
        OriginTemplateSlotChoice,
    )
    from world.societies.models import Organization


@dataclass(frozen=True)
class DraftAnswers:
    """The Lineage answers held in ``draft_data``, keyed by slot id (int)."""

    texts: dict[int, str] = field(default_factory=dict)
    picks: dict[int, int] = field(default_factory=dict)
    anchors: dict[int, int] = field(default_factory=dict)
    figures: dict[int, str] = field(default_factory=dict)

    @classmethod
    def from_draft(cls, draft: CharacterDraft) -> DraftAnswers:
        data = draft.draft_data

        def ints(key: str) -> dict[int, int]:
            return {int(k): int(v) for k, v in (data.get(key) or {}).items() if v is not None}

        def strs(key: str) -> dict[int, str]:
            return {int(k): str(v).strip() for k, v in (data.get(key) or {}).items()}

        return cls(
            texts=strs("origin_slots"),
            picks=ints("origin_choices"),
            anchors=ints("origin_anchors"),
            figures=strs("origin_figures"),
        )


class DerivedAnchor(TypedDict):
    """One OWN_FAMILY/SERVED_HOUSE GROUP question's resolved organization (#3660 ruling L)."""

    id: int
    name: str
    influence: int | None


class BundledDistinction(TypedDict):
    distinction_id: int
    name: str
    cost_per_rank: int
    secret_by_default: bool
    slot_id: int
    slot_name: str
    choice_id: int
    choice_name: str
    organization_id: int | None
    organization_name: str


def _resolve_pool_groups(slot: OriginTemplateSlot) -> list[Organization]:
    """POOL source: every active org matching the slot's type/society filters."""
    from world.societies.models import Organization  # noqa: PLC0415

    qs = Organization.objects.all()
    if slot.anchor_org_type_id:
        qs = qs.filter(org_type_id=slot.anchor_org_type_id)
    if slot.anchor_society_id:
        qs = qs.filter(society_id=slot.anchor_society_id)
    if slot.exclude_covert:
        qs = qs.exclude(is_covert=True)
    return list(qs.select_related("family").order_by("name"))


def _resolve_same_as_group(slot: OriginTemplateSlot, answers: DraftAnswers) -> list[Organization]:
    """SAME_AS source: the org answered on the earlier group question, if any."""
    from world.societies.models import Organization  # noqa: PLC0415

    org_id = answers.anchors.get(slot.same_anchor_as_id or -1)
    if org_id is None:
        return []
    org = Organization.objects.filter(pk=org_id).select_related("family").first()
    return [org] if org else []


def resolve_groups(
    slot: OriginTemplateSlot, draft: CharacterDraft, answers: DraftAnswers
) -> list[Organization]:
    """The groups a GROUP question offers this draft, in name order.

    Stays the draft-time resolver only (validation, pricing, finalize; #3660
    ruling D). The template read API (``CGOriginTemplateSerializer.get_slots``)
    lists a POOL/LISTED slot's offered groups before any draft exists, with its
    own batched queries (``_batch_pool_groups``/``_batch_listed_groups`` in
    ``serializers.py``) rather than calling this once per slot.
    """
    from world.societies.houses.services import house_for_family  # noqa: PLC0415

    if slot.kind != QuestionKind.GROUP:
        return []
    source = slot.anchor_source
    if source == AnchorSource.POOL:
        return _resolve_pool_groups(slot)
    if source == AnchorSource.LISTED:
        return list(slot.anchor_orgs.select_related("family").order_by("name"))
    if source == AnchorSource.SAME_AS:
        return _resolve_same_as_group(slot, answers)
    if source == AnchorSource.SERVED_HOUSE:
        return [draft.served_house] if draft.served_house_id else []
    if source == AnchorSource.OWN_FAMILY:
        org = house_for_family(draft.family)
        if org is None:
            # A house the player defines sits on its title once approval has built it (#5773).
            claim = draft.defined_house()
            org = claim.title.house if claim is not None else None
        return [org] if org else []
    return []


def anchor_for(
    slot: OriginTemplateSlot, draft: CharacterDraft, answers: DraftAnswers
) -> int | None:
    """The organization id this question's answer is about, by kind (#3660 ruling A).

    A GROUP question sourced from the family or the served house has no stored
    anchor to look up: it is derived fresh from the draft each time, through
    ``resolve_groups``, so it stays correct across a family-path switch. Every
    other GROUP source (POOL, LISTED, SAME_AS) still stores the player's pick in
    ``origin_anchors``. A PERSON question that names someone inside an earlier
    group question's anchor defers to that question's own resolution.
    """
    if slot.kind == QuestionKind.GROUP:
        if slot.anchor_source in (AnchorSource.OWN_FAMILY, AnchorSource.SERVED_HOUSE):
            groups = resolve_groups(slot, draft, answers)
            return groups[0].pk if groups else None
        return answers.anchors.get(slot.id)
    if slot.kind == QuestionKind.PERSON and slot.same_anchor_as_id is not None:
        return anchor_for(slot.same_anchor_as, draft, answers)
    return None


def is_answered(
    slot: OriginTemplateSlot,
    draft: CharacterDraft,
    answers: DraftAnswers,
    choice_ids_by_slot: dict[int, set[int]],
) -> bool:
    """Whether the draft has answered ``slot`` in the way its kind needs."""
    picked = answers.picks.get(slot.id)
    valid_pick = picked is not None and picked in choice_ids_by_slot.get(slot.id, set())
    text = bool(answers.texts.get(slot.id))
    if slot.kind == QuestionKind.TEXT:
        return text
    if slot.kind == QuestionKind.PICK:
        return valid_pick or (slot.allows_text and text)
    if slot.kind == QuestionKind.PERSON:
        return bool(answers.figures.get(slot.id))
    # GROUP: an anchor, plus a stance when the question offers any
    has_anchor = anchor_for(slot, draft, answers) is not None or (
        # A house the player defines is their family before it is built (#5773).
        slot.anchor_source == AnchorSource.OWN_FAMILY and draft.defined_house() is not None
    )
    if not choice_ids_by_slot.get(slot.id):
        return has_anchor
    return has_anchor and valid_pick


def is_general_write_in(slot: OriginTemplateSlot, *, has_choices: bool) -> bool:
    """A free-text question asked on every family path (#4395): retired from creation.

    ``applies_to`` ANY, a write-in (``allows_text``) with nothing to pick: the shape of
    every one of production's general prompts. A pick-list on every path, or any
    path-scoped prompt, is not one.
    """
    return (
        slot.applies_to == FamilyPath.ANY
        and slot.kind == QuestionKind.TEXT
        and slot.allows_text
        and not has_choices
    )


def is_shown(  # noqa: PLR0913 - each arg is a distinct piece of evaluation state
    slot: OriginTemplateSlot,
    path: str,
    draft: CharacterDraft,
    answers: DraftAnswers,
    shown_so_far: set[int],
    choice_ids_by_slot: dict[int, set[int]],
    branch_choice_ids: dict[int, set[int]],
    slots_by_id: dict[int, OriginTemplateSlot],
) -> bool:
    """Path scope AND (no follow-up, or its target is shown and answered, and branch matches).

    A general write-in never shows (#4395): the life is picked from the grids, and a
    free-text question on every path was the lore question creation no longer asks.
    Path-scoped prompts and pick-lists (a choice to pick, on any path) stay.
    """
    if is_general_write_in(slot, has_choices=bool(choice_ids_by_slot.get(slot.id))):
        return False
    if slot.applies_to not in (FamilyPath.ANY, path):
        return False
    if slot.follow_up_to_id is None:
        return True
    target = slots_by_id.get(slot.follow_up_to_id)
    if target is None or target.id not in shown_so_far:
        return False
    if not is_answered(target, draft, answers, choice_ids_by_slot):
        return False
    wanted = branch_choice_ids.get(slot.id)
    if not wanted:
        return True
    return answers.picks.get(target.id) in wanted


def _load_choice_maps(
    template_id: int,
) -> tuple[dict[int, set[int]], dict[int, set[int]]]:
    """Two flat queries: active choice ids per slot, and branch choice ids per slot."""
    from world.character_creation.models import (  # noqa: PLC0415
        OriginTemplateSlot,
        OriginTemplateSlotChoice,
    )

    choice_ids_by_slot: dict[int, set[int]] = {}
    for slot_id, choice_id in OriginTemplateSlotChoice.objects.filter(
        slot__template_id=template_id, is_active=True
    ).values_list("slot_id", "id"):
        choice_ids_by_slot.setdefault(slot_id, set()).add(choice_id)
    branch: dict[int, set[int]] = {}
    for slot_id, choice_id in OriginTemplateSlot.shown_for_choices.through.objects.filter(
        origintemplateslot__template_id=template_id
    ).values_list("origintemplateslot_id", "origintemplateslotchoice_id"):
        branch.setdefault(slot_id, set()).add(choice_id)
    return choice_ids_by_slot, branch


def visible_slot_ids(draft: CharacterDraft) -> set[int]:
    """Ids of the questions shown to this draft, evaluated in sort order (#3660)."""
    template = draft.selected_origin_template
    if template is None:
        return set()
    path = draft.resolve_family_path()
    answers = DraftAnswers.from_draft(draft)
    slots = template.questions
    slots_by_id = {s.id: s for s in slots}
    choice_ids_by_slot, branch = _load_choice_maps(template.id)
    shown: set[int] = set()
    for slot in slots:
        if is_shown(slot, path, draft, answers, shown, choice_ids_by_slot, branch, slots_by_id):
            shown.add(slot.id)
    return shown


def _slot_influence(
    slot: OriginTemplateSlot,
    draft: CharacterDraft,
    path: str,
    orgs_by_id: dict[int, Organization],
    org_id: int | None,
) -> int:
    """Influence for one slot's answer, given a prefetched org-id to Organization map."""
    if slot.kind == QuestionKind.GROUP:
        org = orgs_by_id.get(org_id) if org_id is not None else None
        return org.family.influence if org and org.family_id else 0
    if path == FamilyPath.CLAIMED and draft.family_id:
        return draft.family.influence
    return 0


def question_influences(
    choices: Iterable[OriginTemplateSlotChoice],
    draft: CharacterDraft,
    answers: DraftAnswers,
    path: str,
) -> dict[int, int]:
    """Influence per choice id, batched: one Organization query total (#3660 ruling B).

    ``question_influence`` issues one Organization query per GROUP choice; when
    pricing several picked choices at once (``calculate_upbringing_cost``) that
    becomes a query per choice. This resolves every choice's anchor id first,
    then fetches every needed Organization in a single ``filter(pk__in=...)``
    call.
    """
    from world.societies.models import Organization  # noqa: PLC0415

    choices = list(choices)
    anchor_by_choice_id = {
        choice.id: anchor_for(choice.slot, draft, answers)
        for choice in choices
        if choice.slot.kind == QuestionKind.GROUP
    }
    org_ids = {org_id for org_id in anchor_by_choice_id.values() if org_id is not None}
    orgs_by_id = {
        o.pk: o for o in Organization.objects.filter(pk__in=org_ids).select_related("family")
    }
    return {
        choice.id: _slot_influence(
            choice.slot, draft, path, orgs_by_id, anchor_by_choice_id.get(choice.id)
        )
        for choice in choices
    }


def question_influence(
    slot: OriginTemplateSlot, draft: CharacterDraft, answers: DraftAnswers, path: str
) -> int:
    """Influence that multiplies ``cost_per_influence`` for one question's answer.

    Thin wrapper around the ``_slot_influence`` rule for a caller that only has a
    slot in hand (no choice row to batch). Pricing several choices at once
    (``calculate_upbringing_cost``) calls ``question_influences`` directly instead,
    to avoid a query per picked GROUP answer (#3660 ruling B).
    """
    from world.societies.models import Organization  # noqa: PLC0415

    if slot.kind != QuestionKind.GROUP:
        return _slot_influence(slot, draft, path, {}, None)
    org_id = anchor_for(slot, draft, answers)
    if org_id is None:
        return 0
    orgs_by_id = {o.pk: o for o in Organization.objects.filter(pk=org_id).select_related("family")}
    return _slot_influence(slot, draft, path, orgs_by_id, org_id)


def bundled_distinctions(draft: CharacterDraft) -> list[BundledDistinction]:
    """Distinctions the draft's visible, picked answers grant for free (#3660, #3675)."""
    from world.character_creation.constants import OfferArrival  # noqa: PLC0415
    from world.character_creation.models import DistinctionOffer  # noqa: PLC0415
    from world.societies.models import Organization  # noqa: PLC0415

    template = draft.selected_origin_template
    if template is None:
        return []
    answers = DraftAnswers.from_draft(draft)
    visible = visible_slot_ids(draft)
    choice_ids = [cid for sid, cid in answers.picks.items() if sid in visible]
    if not choice_ids:
        return []
    offers = list(
        DistinctionOffer.objects.filter(
            origin_choice_id__in=choice_ids,
            origin_choice__slot__template=template,
            origin_choice__is_active=True,
            arrives_as=OfferArrival.BUNDLED,
            is_active=True,
        )
        .select_related("origin_choice__slot", "distinction")
        .order_by("origin_choice__slot__sort_order")
    )
    anchor_by_choice_id = {
        offer.origin_choice_id: anchor_for(offer.origin_choice.slot, draft, answers)
        for offer in offers
    }
    org_ids = {org_id for org_id in anchor_by_choice_id.values() if org_id is not None}
    orgs = {o.pk: o for o in Organization.objects.filter(pk__in=org_ids)}
    out: list[BundledDistinction] = []
    for offer in offers:
        choice = offer.origin_choice
        org = orgs.get(anchor_by_choice_id[choice.id])
        dist = offer.distinction
        out.append(
            BundledDistinction(
                distinction_id=dist.id,
                name=dist.name,
                cost_per_rank=dist.cost_per_rank,
                secret_by_default=dist.secret_by_default,
                slot_id=choice.slot_id,
                slot_name=choice.slot.name,
                choice_id=choice.id,
                choice_name=choice.name,
                organization_id=org.pk if org else None,
                organization_name=org.name if org else "",
            )
        )
    return out


def derived_anchors(draft: CharacterDraft) -> dict[int, DerivedAnchor | None]:
    """OWN_FAMILY/SERVED_HOUSE GROUP questions' resolved org, keyed by slot id (#3660 ruling L).

    These two sources have no stored answer to read (``anchor_for`` derives them fresh
    from the draft every time, see its own docstring), so the frontend cannot tell
    "not yet resolved" from "resolved but I haven't fetched it" on its own - it needs
    the server to hand back what it resolved to, or ``None`` when it didn't (a
    claimable family with no house ``Organization``, or no ``served_house`` picked
    yet). One flat query lists the qualifying slots; the resolution itself touches at
    most two organizations (the draft's own family's house, and its served house),
    each shared across every slot that reads from it.
    """
    template = draft.selected_origin_template
    if template is None:
        return {}
    slots = [
        (slot.id, slot.anchor_source)
        for slot in template.questions
        if slot.kind == QuestionKind.GROUP
        and slot.anchor_source in (AnchorSource.OWN_FAMILY, AnchorSource.SERVED_HOUSE)
    ]
    if not slots:
        return {}
    from world.societies.houses.services import house_for_family  # noqa: PLC0415

    org_by_source: dict[str, Organization | None] = {
        AnchorSource.OWN_FAMILY: house_for_family(draft.family),
        AnchorSource.SERVED_HOUSE: draft.served_house,
    }
    payloads = {source: _derived_anchor_payload(org) for source, org in org_by_source.items()}
    house = draft.defined_house()
    if house is not None:
        # Named only, like the waiting sheet's family: approval makes the row (#5773).
        payloads[AnchorSource.OWN_FAMILY] = DerivedAnchor(
            id=-1, name=house.house_name, influence=None
        )
    return {slot_id: payloads[source] for slot_id, source in slots}


def _derived_anchor_payload(org: Organization | None) -> DerivedAnchor | None:
    if org is None:
        return None
    return DerivedAnchor(
        id=org.id,
        name=org.name,
        influence=org.family.influence if org.family_id else None,
    )


def picked_family_standing(draft: CharacterDraft) -> int | None:
    """The ``family_standing`` of the draft's picked answer that carries one (#4060 slice 4).

    An Upbringing asks at most one question whose answers set how the new family
    starts; the first visible picked answer with a value wins. ``None`` when no
    picked answer says anything about it, so the family keeps the default.
    """
    from world.character_creation.models import OriginTemplateSlotChoice  # noqa: PLC0415

    picks = DraftAnswers.from_draft(draft).picks
    if not picks:
        return None
    choice = (
        OriginTemplateSlotChoice.objects.filter(
            pk__in=list(picks.values()), family_standing__isnull=False
        )
        .order_by("slot__sort_order", "sort_order")
        .first()
    )
    return choice.family_standing if choice is not None else None
