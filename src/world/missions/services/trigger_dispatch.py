"""Trigger-based mission dispatch (#729 Phase 2).

When a character enters a ``ROOM_TRIGGER`` room or examines an
``ENVIRONMENTAL_DETAIL`` object, the giver bound to that object may hand the
character a mission drawn from its ``templates`` pool. Each template self-gates
via the unified visibility gate (``template_visible_to`` — OPEN/RESTRICTED +
``availability_rule`` + staff bypass, #870), so dispatch just filters the pool
to what the character is eligible for and draws one at uniform weight.

Guards (the anti-nag layer): the giver must be active; the character must not
already hold an active trigger-sourced mission; and a per-(giver, character)
``MissionGiverCooldown`` blocks re-dispatch for a while after a grant.

Entry points are called directly from the movement / examine hooks (the
reactive Trigger-row system is anchored to ConditionInstances and doesn't fit a
room-bound giver), wrapped so a dispatch hiccup never breaks movement/look.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from django.db.models import Q
from django.utils import timezone

from world.checks.outcome_utils import select_weighted
from world.missions.constants import GiverKind, MissionStatus
from world.missions.models import MissionGiver, MissionGiverCooldown, MissionInstance
from world.missions.services.boards import waits_for_board
from world.missions.services.visibility import template_visible_to
from world.narrative.constants import NarrativeCategory
from world.narrative.services import send_narrative_message
from world.scenes.services import MissingPrimaryPersonaError, persona_for_character

if TYPE_CHECKING:
    from datetime import datetime

    from evennia.objects.models import ObjectDB

    from typeclasses.characters import Character
    from world.missions.models import MissionTemplate
    from world.scenes.models import Persona


def maybe_dispatch_on_enter(character: ObjectDB, room: ObjectDB) -> MissionInstance | None:
    """ROOM_TRIGGER entry point — call from ``Character.at_post_move``."""
    return _dispatch_for_target(character, room, GiverKind.ROOM_TRIGGER)


def maybe_dispatch_on_examine(character: ObjectDB, obj: ObjectDB) -> MissionInstance | None:
    """ENVIRONMENTAL_DETAIL entry point — call from the examine path."""
    return _dispatch_for_target(character, obj, GiverKind.ENVIRONMENTAL_DETAIL)


def _dispatch_for_target(
    character: ObjectDB, target: ObjectDB, giver_kind: str
) -> MissionInstance | None:
    """Fast path: is ``target`` an active giver of this kind? If so, dispatch.

    A body with no sheet, such as an opponent a GM adds to a fight, holds no missions.

    BOARD givers are handled separately (examine renders postings, not
    auto-grant) — return None here so the examine hook falls through to
    the board-rendering path in the typeclass mixin (#2044).
    """
    if character is None or target is None:
        return None
    giver = target.active_mission_giver(giver_kind)
    if giver is None:
        return None
    if giver.giver_kind == GiverKind.BOARD:
        # Boards don't auto-grant on examine — postings render via
        # _maybe_render_board_postings in actions.definitions.examine_extras (#2044).
        return None
    if character.character_sheet is None:
        return None
    return _dispatch_from_giver(giver, character)


def _dispatch_from_giver(giver: MissionGiver, character: ObjectDB) -> MissionInstance | None:
    """Eligibility-filter the giver's pool, draw one, grant + announce.

    Returns the started ``MissionInstance``, or ``None`` when nothing is offered
    (cooldown active, already holding a trigger mission, or no eligible template).
    """
    if waits_for_board(giver, character):
        return None
    if _holds_active_trigger_mission(character):
        return None

    # Mission givers gate on the persona the character presents (#870).
    # Today "presented" resolves to the PRIMARY persona — the same
    # convention the NPC-offer path uses (npc_services views call
    # persona_for_character at interaction start); there is no ambient
    # worn-mask state yet, so when one lands, swap this resolver and both
    # paths follow. Resolved defensively: a sheet-less character (no
    # PRIMARY persona) gets None, so persona-keyed leaves fail closed
    # rather than dispatch blowing up movement/look.
    try:
        # The movement/examine hooks pass the puppet, which is always a
        # Character typeclass at runtime; the param stays ObjectDB-typed
        # to match the hook signatures.
        persona = persona_for_character(cast("Character", character))
    except MissingPrimaryPersonaError:
        persona = None
    eligible = [
        template
        for template in giver.templates.all()
        if template.is_active and template_visible_to(template, character, persona=persona)
    ]
    if not eligible:
        return None

    # Uniform draw: MissionTemplate has no ``.weight`` attribute, so select_weighted
    # falls back to weight 1 for every entry. (Delegates the RNG to the codebase's
    # reviewed selection helper rather than a fresh random.* call.)
    template = select_weighted(eligible)
    instance = _grant(template, character, persona)
    _write_cooldown(giver, character, template, timezone.now())
    _announce(character, template)
    return instance


def _holds_active_trigger_mission(character: ObjectDB) -> bool:
    """True if the character already holds a contract on an active mission that a place
    can give: one in the pool of a room or detail giver, and not from an NPC.

    ``source_offer`` alone is not enough: the mission the game hands out at the start has
    none either.
    """
    return MissionInstance.objects.filter(
        Q(participants__character_id=character.pk)
        & Q(participants__is_contract_holder=True)
        & Q(status=MissionStatus.ACTIVE)
        & Q(source_offer__isnull=True)
        & Q(
            template__givers__giver_kind__in=[
                GiverKind.ROOM_TRIGGER,
                GiverKind.ENVIRONMENTAL_DETAIL,
            ]
        )
    ).exists()


def _grant(
    template: MissionTemplate, character: ObjectDB, persona: Persona | None
) -> MissionInstance:
    """Start the run via the canonical no-context primitive, stamping the
    persona already resolved for the visibility gate (#870/#1035) so
    ``has_completed_mission`` can find this run later."""
    from world.missions.services.run import staff_assign_mission  # noqa: PLC0415

    return staff_assign_mission(template, character, persona=persona)


def _write_cooldown(
    giver: MissionGiver, character: ObjectDB, template: MissionTemplate, now: datetime
) -> None:
    available_at = now + template.cooldown
    MissionGiverCooldown.objects.update_or_create(
        giver=giver, character=character.sheet_data, defaults={"available_at": available_at}
    )


def _announce(character: ObjectDB, template: MissionTemplate) -> None:
    """Tell the player a mission hook found them (best-effort; never fatal)."""
    try:
        send_narrative_message(
            recipients=[character.sheet_data],
            body=f"Something here draws you toward a task: {template.name}.",
            category=NarrativeCategory.HAPPENSTANCE,
            ooc_note=f"Surfaced by a trigger giver (template #{template.pk}).",
        )
    except Exception as exc:  # noqa: BLE001 — best-effort notify; capture, don't propagate
        from world.player_submissions.services import report_error  # noqa: PLC0415

        report_error(exc, label="mission_trigger_announce")
