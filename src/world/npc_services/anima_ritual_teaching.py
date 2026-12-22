"""Learning a first anima ritual from an NPC (#5603).

Staff place an NPC whose role has an ``ANIMA_RITUAL`` offer. From then on a player character
who has no ritual learns it in that NPC's room: she fills in the ritual form, the ritual is
hers whatever happens next, and a roll draws a side effect or a bonus from the offer's pool.
Until an NPC can teach her, the sheet's button makes the ritual with no roll (#5210).

``create_first_ritual`` is the one way a first ritual is made from the form, so the sheet's
button, the NPC and staff cannot disagree about when the roll happens. Placing the NPC is the
switch: there is no setting to turn (TehomCD, 2026-12-21).
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from django.db import transaction

from actions.errors import TARGET_UNAVAILABLE_MESSAGE, InputRefused, RefusalReason
from world.checks.constants import EffectType
from world.npc_services.constants import OfferKind
from world.npc_services.types import AnimaRitualTeacher, FirstAnimaRitual

if TYPE_CHECKING:
    from collections.abc import Collection

    from django.db.models import QuerySet
    from evennia.accounts.models import AccountDB

    from actions.models import ConsequencePool
    from world.character_sheets.models import CharacterSheet
    from world.checks.types import ExtraTraitTerm
    from world.magic.models import Resonance, Ritual
    from world.npc_services.models import Functionary, NPCServiceOffer
    from world.skills.models import Skill
    from world.traits.models import Trait

logger = logging.getLogger(__name__)


def anima_ritual_offer_problems(offer: NPCServiceOffer) -> list[str]:
    """What on a teaching offer would charge for the lesson, or hide it from someone the
    sheet sends to it, one sentence for each."""
    problems = []
    if offer.ap_cost:
        problems.append("The first ritual is free. Set the action point cost to 0.")
    if offer.rapport_requirement > offer.role.default_rapport_starting_value:
        problems.append(
            "The sheet sends every character without a ritual to this NPC. Set the rapport "
            "requirement no higher than the role's starting rapport."
        )
    if offer.cooldown is not None:
        problems.append("A character learns one ritual only. Leave the cooldown blank.")
    return problems


def anima_ritual_pool_problems(pool: ConsequencePool) -> list[str]:
    """What in ``pool`` is worse than learning a ritual may be, one sentence for each outcome.

    Side effects are "essentially cosmetic" (TehomCD, 2026-12-19). An outcome that can kill,
    and a Mage Scar that is not cosmetic, which stops a new character spending XP until it is
    described, are the two the code can recognise. How mild anything else is stays staff's
    judgment.
    """
    from actions.services import get_effective_consequences  # noqa: PLC0415
    from world.checks.models import ConsequenceEffect  # noqa: PLC0415

    rows = [outcome.consequence for outcome in get_effective_consequences(pool)]
    scarring = set(
        ConsequenceEffect.objects.filter(
            consequence__in=rows, effect_type=EffectType.MAGICAL_SCARS, scar_is_cosmetic=False
        ).values_list("consequence_id", flat=True)
    )
    problems = [f"{row.label} can kill the character." for row in rows if row.character_loss]
    problems += [
        f"{row.label} gives a Mage Scar that is not cosmetic, which holds back advancement."
        for row in rows
        if row.pk in scarring
    ]
    return problems


def can_learn_anima_ritual(sheet: CharacterSheet) -> bool:
    """Whether an NPC may teach this character: one on the roster with no anima ritual yet.

    A Story NPC is never taught. A GM who plays one makes its ritual on its sheet.
    """
    from world.magic.services.anima import get_character_anima_ritual  # noqa: PLC0415
    from world.roster.services.activity import (  # noqa: PLC0415
        current_roster_entry,
        entry_is_story_npc,
    )

    entry = current_roster_entry(sheet)
    return (
        entry is not None
        and not entry_is_story_npc(entry)
        and get_character_anima_ritual(sheet.character) is None
    )


def _teaching_offers() -> QuerySet[NPCServiceOffer]:
    """Every anima ritual offer on a role that is switched on, oldest first."""
    from world.npc_services.models import NPCServiceOffer  # noqa: PLC0415

    return (
        NPCServiceOffer.objects.filter(kind=OfferKind.ANIMA_RITUAL, role__is_active=True)
        .select_related("role", "anima_ritual_offer_details__consequence_pool")
        .order_by("pk")
    )


def _placements_of(role_ids: Collection[int]) -> list[Functionary]:
    """The NPCs of these roles a character can go to, placed longest ago first: the
    placement is switched on and the room is published."""
    from world.npc_services.models import Functionary  # noqa: PLC0415

    return list(
        Functionary.objects.filter(
            is_active=True, role_id__in=role_ids, room__published_at__isnull=False
        )
        .select_related("role", "room__objectdb")
        .order_by("pk")
    )


def anima_ritual_teaching_gaps() -> list[str]:
    """What stops an NPC teaching the first anima ritual, one line for each, for staff. The
    panel joins the lines with commas, so none ends with a full stop.

    Reads the same offers and placements ``teacher_for`` does. An offer's own rule is left
    out, because it is about one character: whoever fails it keeps the sheet's button.
    """
    gaps = []
    ready = set()
    for offer in _teaching_offers():
        problems = anima_ritual_offer_problems(offer)
        details = offer.anima_ritual_offer_details_or_none
        if details is None:
            problems.append("The offer has no outcome pool, so nobody is offered the lesson.")
        else:
            ready.add(offer.role_id)
            problems += anima_ritual_pool_problems(details.consequence_pool)
        gaps += [f"{offer.role.name}: {problem.removesuffix('.')}" for problem in problems]
    if not _placements_of(ready):
        gaps.append("No NPC who teaches the anima ritual stands in a published room")
    return gaps


def _offers_open_to(sheet: CharacterSheet) -> dict[int, NPCServiceOffer]:
    """The teaching offers whose own rule this character passes, by role."""
    from world.predicates.predicates import CharacterPredicateContext, evaluate  # noqa: PLC0415
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    offers = list(_teaching_offers().filter(anima_ritual_offer_details__isnull=False))
    if not offers:
        return {}
    context = CharacterPredicateContext(
        sheet.character, presented_persona=active_persona_for_sheet(sheet)
    )
    open_offers: dict[int, NPCServiceOffer] = {}
    for offer in offers:
        if offer.role_id not in open_offers and evaluate(offer.eligibility_rule or {}, context):
            open_offers[offer.role_id] = offer
    return open_offers


def teacher_for(sheet: CharacterSheet, account: AccountDB) -> AnimaRitualTeacher | None:
    """The NPC ``account`` must take this character to for her first ritual, or None.

    An NPC in her own room comes first, then the one placed longest ago. An NPC counts only
    if she can learn from them: the role and the placement are switched on, the room is
    published and the offer's rule lets her in. None means the sheet's button makes the
    ritual with no roll. It is also the answer for a character who has a ritual, for a Story
    NPC, and for a staff account that does not play the character.
    """
    if not can_learn_anima_ritual(sheet) or (account.is_staff and not _plays(account, sheet)):
        return None
    offers = _offers_open_to(sheet)
    if not offers:
        return None
    placements = _placements_of(offers.keys())
    if not placements:
        return None
    location = sheet.character.location
    here = [row for row in placements if location is not None and row.room_id == location.pk]
    chosen = (here or placements)[0]
    return AnimaRitualTeacher(functionary=chosen, offer=offers[chosen.role_id], here=bool(here))


def _plays(account: AccountDB, sheet: CharacterSheet) -> bool:
    from world.roster.models import RosterEntry  # noqa: PLC0415

    return RosterEntry.objects.playable_by(account).filter(character_sheet=sheet).exists()


def create_first_ritual(  # noqa: PLR0913 - define_anima_ritual's picks, passed through
    sheet: CharacterSheet,
    account: AccountDB,
    *,
    name: str,
    description: str,
    stat: Trait,
    skill: Skill,
    primal: Resonance | None = None,
    outward: Resonance | None = None,
) -> FirstAnimaRitual:
    """Make a character's first anima ritual from the form, and roll when an NPC teaches it.

    - No NPC has to teach her (``teacher_for``): the ritual is made and nothing is rolled.
    - The NPC is somewhere else: refused, and nothing is made.
    - The NPC is in her room: the ritual is made, then the roll draws from the offer's pool.

    Raises:
        InputRefused: an NPC teaches it and is not in her room.
        AnimaRitualDefineError, AnimaCheckChangeError, AnimaRitualPickError: see
            ``define_anima_ritual``.
    """
    from world.magic.services.anima import define_anima_ritual  # noqa: PLC0415

    teacher = teacher_for(sheet, account)
    if teacher is not None and not teacher.here:
        raise InputRefused(
            TARGET_UNAVAILABLE_MESSAGE,
            RefusalReason.NO_FUNCTIONARY,
            {"role": teacher.functionary.role.name},
        )
    ritual = define_anima_ritual(
        sheet,
        account,
        name=name,
        description=description,
        stat=stat,
        skill=skill,
        primal=primal,
        outward=outward,
    )
    if teacher is None:
        return FirstAnimaRitual(ritual=ritual)
    return FirstAnimaRitual(ritual=ritual, message=_roll_for_extras(sheet, ritual, teacher.offer))


def _learning_terms(sheet: CharacterSheet) -> tuple[ExtraTraitTerm, ...]:
    """What the roll adds to the ritual's own stat and skill: the Path's magic skill and the
    Primal affinity's skill (TehomCD, 2026-12-19). The outward pick adds none."""
    from world.magic.constants import AFFINITY_PRIMAL  # noqa: PLC0415
    from world.magic.models import Affinity  # noqa: PLC0415
    from world.magic.services.magic_skills import path_skill_terms  # noqa: PLC0415
    from world.magic.services.resonance_checks import affinity_skill_terms  # noqa: PLC0415
    from world.progression.selectors import current_path_for_character  # noqa: PLC0415

    primal = Affinity.objects.filter(name=AFFINITY_PRIMAL).first()
    return (
        *path_skill_terms(current_path_for_character(sheet.character)),
        *(affinity_skill_terms(primal) if primal is not None else ()),
    )


def _roll_for_extras(sheet: CharacterSheet, ritual: Ritual, offer: NPCServiceOffer) -> str:
    """Roll the new ritual's own check and apply what the pool gives. Returns the roll's line
    when no fight or scene showed it.

    The ritual is already made and nothing here reaches it, so a roll cannot fail the lesson
    or change the ritual. An outcome that raises is logged and leaves her with the ritual.
    """
    from actions.services import get_effective_consequences  # noqa: PLC0415
    from world.checks.announce import roll_and_announce, unread_roll_line  # noqa: PLC0415
    from world.checks.consequence_resolution import apply_resolution  # noqa: PLC0415
    from world.checks.services import difficulty_points  # noqa: PLC0415
    from world.checks.types import ResolutionContext  # noqa: PLC0415

    character = sheet.character
    pool = offer.anima_ritual_offer_details.consequence_pool
    try:
        with transaction.atomic():
            pending, announced = roll_and_announce(
                character,
                ritual.check_config.check_type,
                difficulty_points(offer.check_difficulty_level),
                get_effective_consequences(pool),
                pool=pool,
                extra_traits=_learning_terms(sheet),
            )
            apply_resolution(pending, ResolutionContext(character=character, target=character))
    except Exception:  # log-and-continue by design: learning never fails (#5603)
        logger.exception("anima ritual lesson: the roll failed for sheet=%s", sheet.pk)
        return ""
    return unread_roll_line(announced)
