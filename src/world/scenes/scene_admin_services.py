"""Scene administration permission helpers.

Seven public surfaces:
  - ``actor_can_administer_scene`` — permission gate for admin actions.
  - ``actor_owns_scene`` — the narrower gate, without the scene's GM.
  - ``resolve_actor_account`` — controlling account for a character actor.
  - ``add_present_as_co_owners`` — co-ownership grant for all present PCs.
  - ``enroll_present_table_gms`` — auto is_gm grant for a present table-owning GM (#2113).
  - ``tell_telnet_of_scene`` — the telnet line for a scene that begins or ends here.
  - ``finish_scene_full`` — full scene-finish orchestration (finish, rewards, fatigue, broadcast).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.core.exceptions import ObjectDoesNotExist
from django.db import transaction

from world.progression.services.scene_rewards import on_scene_finished
from world.scenes.clock_services import close_scene_clocks
from world.scenes.constants import SceneAction, SceneClockClosedReason
from world.scenes.models import Scene, SceneParticipation
from world.scenes.services import broadcast_scene_message

if TYPE_CHECKING:
    from evennia.accounts.models import AccountDB
    from evennia.objects.models import ObjectDB


def resolve_actor_account(actor: ObjectDB) -> AccountDB | None:
    """Return the controlling account for ``actor`` (PC tenure path).

    Returns None for GM/Staff/NPC characters that have no roster tenure
    linking them to a player account.
    """
    return actor.active_account


def actor_owns_scene(actor: ObjectDB, scene: Scene) -> bool:
    """Return True if ``actor`` may do what only a scene's owner or staff may.

    Authorization tiers (first match wins):
    1. ``actor.is_story_runner`` — GM/Staff characters gate as True with no
       account lookup.
    2. The actor's controlling account is a staff user.
    3. The actor's controlling account is a scene co-owner (``is_owner=True``
       on their ``SceneParticipation`` row).
    """
    if actor.is_story_runner:
        return True
    account = resolve_actor_account(actor)
    if account is None:
        return False
    if account.is_staff:
        return True
    return scene.is_owner(account)


def actor_can_administer_scene(actor: ObjectDB, scene: Scene) -> bool:
    """Return True if ``actor`` may run ``scene``: whoever owns it (above), or its GM."""
    return actor_owns_scene(actor, scene) or scene.is_gm(resolve_actor_account(actor))


def add_present_as_co_owners(scene: Scene, room: ObjectDB) -> None:
    """Mark every present character with a controlling account as a scene co-owner.

    Walks ``room.contents`` for objects with a ``sheet_data`` attribute (i.e.
    characters with a CharacterSheet), resolves their controlling account via
    ``character.active_account``, and ``update_or_create``s a
    ``SceneParticipation`` row with ``is_owner=True``.  Objects without a
    sheet (NPCs, props, etc.) and characters without a controlling account
    (GM/Staff characters, bare NPCs) are silently skipped.
    """
    for obj in room.contents:
        try:
            obj.sheet_data  # noqa: B018 — attribute access guards NPC/prop skip
        except (AttributeError, ObjectDoesNotExist):
            continue
        account = obj.active_account
        if account is None:
            continue
        SceneParticipation.objects.update_or_create(
            scene=scene,
            account=account,
            defaults={"is_owner": True},
        )


def enroll_present_table_gms(scene: Scene, room: ObjectDB) -> None:
    """Auto-flag ``is_gm=True`` for a present GM running their own table (#2113).

    Walks ``room.contents`` once (mirrors ``add_present_as_co_owners``'s object/account
    resolution) to build the present-accounts and present-personas sets, keyed by which
    account controls which persona. For each present account holding a ``GMProfile``,
    checks whether any of their ACTIVE ``GMTable`` rows has an active
    ``GMTableMembership`` (``left_at__isnull=True``) whose persona belongs to a
    *different* present character — bare table ownership is not enough: a GM merely
    passing through a stranger's room must not auto-become that scene's adjudicator.

    Called right after ``add_present_as_co_owners`` in ``StartSceneAction.execute`` and
    again from the mid-scene join branch, so a table-owning GM arriving after scene
    start still gets flagged. Idempotent (``update_or_create``); never flips ``is_gm``
    back to False — only ever grants.

    No query-in-loop concern: one combined ``GMTableMembership`` query per present-GM
    account, bounded by room occupancy (matches ``add_present_as_co_owners``'s cost
    profile).
    """
    from world.gm.constants import GMTableStatus  # noqa: PLC0415
    from world.gm.models import GMProfile, GMTableMembership  # noqa: PLC0415
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    accounts_present: dict[int, AccountDB] = {}
    persona_account_ids: dict[int, int] = {}
    for obj in room.contents:
        try:
            sheet = obj.sheet_data
        except (AttributeError, ObjectDoesNotExist):
            continue
        account = obj.active_account
        if account is None:
            continue
        accounts_present[account.id] = account
        persona = active_persona_for_sheet(sheet)
        persona_account_ids[persona.id] = account.id

    for account_id, account in accounts_present.items():
        try:
            profile = account.gm_profile
        except GMProfile.DoesNotExist:
            continue

        other_present_persona_ids = [
            persona_id
            for persona_id, owning_account_id in persona_account_ids.items()
            if owning_account_id != account_id
        ]
        if not other_present_persona_ids:
            continue

        member_present = GMTableMembership.objects.filter(
            table__gm=profile,
            table__status=GMTableStatus.ACTIVE,
            left_at__isnull=True,
            persona_id__in=other_present_persona_ids,
        ).exists()
        if not member_present:
            continue

        SceneParticipation.objects.update_or_create(
            scene=scene,
            account=account,
            defaults={"is_gm": True},
        )


def tell_telnet_of_scene(
    room: ObjectDB | None,  # noqa: OBJECTDB_PARAM - the room the scene is in
    line: str,
    *,
    by_account: AccountDB | None,
) -> None:
    """Tell the players in ``room`` ``line`` on telnet, when the transaction commits.

    The page draws a scene that begins or ends from the ``scene`` frame, which telnet never
    gets. A scene in no room has nobody to tell. ``by_account`` is left out: the answer to
    their own command tells them.
    """
    from world.scenes.interaction_services import send_text_to_non_web  # noqa: PLC0415

    def _tell() -> None:
        for obj in room.contents if room is not None else ():
            if by_account is None or obj.account != by_account:
                send_text_to_non_web(obj, line)

    transaction.on_commit(_tell)


def finish_scene_full(scene: Scene, by_account: AccountDB | None = None) -> None:
    """Run the full scene-finish orchestration.

    Idempotent: returns immediately if the scene is already finished
    (``scene.is_finished`` is True), so calling twice is safe.

    Steps (in order):
    1. ``expire_scene_prompts(scene)`` (#4101) — dismisses any pending narration
       GMPrompt for this scene while it is still active, so a room-text release
       still has a live scene to broadcast into.
    2. ``scene.finish_scene()`` — sets ``date_finished`` + ``is_active=False``, and
       ends the loans made for the scene (``end_scene_loans``, #4418): NPCs lent for
       the scene go back.
    3. ``close_scene_clocks(scene, SceneClockClosedReason.SCENE_ENDED)`` (#3567) —
       clocks opened in this scene stop with it; a battle scene running the same
       beat has its own row and keeps the GM scene's clock alive.
    4. Clear ``scene.running_beat`` if set (#3425) — the session-prep run pointer
       ``RunBeatAction`` wrote only lives for the scene's duration.
    5. ``on_scene_finished(scene)`` — awards scene-completion progression rewards.
    6. Teardowns, when ``scene.location`` is set (#2019/#2209/#3002):
       ``teardown_conjured_obstacles``, ``teardown_ramparts``, and
       ``teardown_conjured_hazards`` (disarms any Trap the scene's room holds
       whose ``created_by_sheet`` is set, i.e. a GM-placed trap rather than a
       staff-authored one).
    7. Engagement revalidation, when ``scene.location`` is set (#2051):
       ``invalidate_active_scene_cache`` busts the room's in-memory active-scene
       cache, then ``revalidate_engagements`` re-checks each occupant's engaged
       covenant roles (Durance vows tied to co-presence may dim once the scene
       is gone).
    8. ``clear_queue_on_scene_finish(scene)`` (#2356), when ``scene.location`` is
       set — closes any active speaker queue for the room.
    9. ``expire_scene_scoped_conditions`` (#2514) — clears scene-scoped
       conditions (social moods, etc.) for all participants. Then
       ``end_feelings_with_scene`` (#5614) ends every declared feeling and clears every
       mood, for the participants, for whoever declared a feeling here without posing and
       for the played characters in the room.
    10. ``release_won_over_npcs_in_room(scene.location)`` (Decision 19), when
        ``scene.location`` is set — a still-open charmed-nameless bind window
        closes at scene end (R3).
    11. ``broadcast_scene_message(scene, SceneAction.END)`` - tells the pages, when the
        transaction commits, as ``create_scene_in_room`` does for the start (#5774). Then
        ``tell_telnet_of_scene`` tells the telnet players.

    Every way a room's scene ends comes here: the End Scene button, ``scene finish``, an
    event that is completed and the last person leaving. A fight or a duel does not end the
    scene it is in; a battle ends its own backing scene, which is never a room's scene.

    ``by_account`` is whoever ended it with a command that answers them, so they are not
    told a second time on telnet. Leave it out when nobody was answered.
    """
    if scene.is_finished:
        return

    # #4101 fix round 1: a pending narration prompt left when the scene finishes
    # releases its authored defaults the unprompted way rather than being silently
    # lost. Must run BEFORE scene.finish_scene() below -- release_prompt_defaults's
    # room-text leg (broadcast_scene_emit) still resolves this scene as the active
    # one at the character's location while it's intact; finishing it first would
    # make the room announcement find nothing to broadcast into.
    from world.gm.prompt_services import expire_scene_prompts  # noqa: PLC0415

    expire_scene_prompts(scene)

    scene.finish_scene()

    # #3567: clocks opened in this scene stop with it; a battle scene running the
    # same beat has its own row and keeps the GM scene's clock alive.
    close_scene_clocks(scene, SceneClockClosedReason.SCENE_ENDED)

    if scene.running_beat_id is not None:
        # #3425: a beat's session-prep run pointer only lives for the scene's
        # duration -- clear it so a later ``story beats`` listing / #3433 header
        # badge don't keep reporting a finished scene as still running the beat.
        scene.running_beat = None
        scene.save(update_fields=["running_beat"])
    on_scene_finished(scene)

    # #2019/#2209/#3002: scene end tears down conjured obstacles, living-barrier
    # ramparts and conjured or GM-placed zone hazards in the scene's room. All
    # three are cast-for-the-scene constructs with no other teardown trigger
    # (each previously had no production call site; this closes that gap).
    if scene.room is not None:
        from world.areas.positioning.services import (  # noqa: PLC0415
            teardown_conjured_obstacles,
            teardown_ramparts,
        )
        from world.room_features.trap_services import (  # noqa: PLC0415
            teardown_conjured_hazards,
        )

        teardown_conjured_obstacles(scene.room)
        teardown_ramparts(scene.room)
        teardown_conjured_hazards(scene.room)

    # #2051: when a scene ends, Durance vows tied to co-presence in that
    # scene's room may dim — can_engage_membership checks for an active scene,
    # which is now gone. Revalidate remaining occupants' engaged covenant roles.
    # COURT vows re-validate by their own arm (master's business), so only
    # Durance vows are affected. Hot-path short-circuit: skip occupants with no
    # engaged covenant role (cached handler — no DB query for the common case).
    if scene.room is not None:
        from world.covenants.services import revalidate_engagements  # noqa: PLC0415
        from world.scenes.interaction_services import (  # noqa: PLC0415
            invalidate_active_scene_cache,
        )

        # finish_scene() set is_active=False but the room's in-memory
        # _active_scene_cache still holds this scene — bust it so
        # can_engage_membership sees no active scene.
        invalidate_active_scene_cache(scene.room)

        for obj in scene.room.contents:
            sheet = obj.character_sheet
            if sheet is None:
                continue
            roles = sheet.character.covenant_roles
            if not any(m.engaged for m in roles.active_memberships):
                continue
            revalidate_engagements(character_sheet=sheet, room=scene.room, company_in=scene.room)

    # #2356: close any active speaker queue for this scene's room.
    if scene.room is not None:
        from world.scenes.speaker_queue_services import clear_queue_on_scene_finish  # noqa: PLC0415

        clear_queue_on_scene_finish(scene)

    # #2514: clear scene-scoped conditions (social moods, etc.) for all
    # participants. Mirrors the UNTIL_END_OF_COMBAT sweep in combat cleanup
    # (expire_end_of_combat_conditions). Participant resolution mirrors the
    # clear_very_attracted pattern in Scene.finish_scene: the characters who took part,
    # never every character on a participating account (#5288).
    from world.conditions.services import expire_scene_scoped_conditions  # noqa: PLC0415

    took_part = scene.persona_handler.took_part_sheets()
    participant_targets = [sheet.character for sheet in took_part if sheet.character is not None]
    expire_scene_scoped_conditions(participant_targets)

    # #5614: every feeling ends with the scene, and so does the mood. ``feel`` is silent, so
    # this also reaches a character who declared a feeling here and never posed.
    from world.magic.services.moods import end_feelings_with_scene  # noqa: PLC0415

    end_feelings_with_scene(scene, took_part)

    # Decision 19: a charmed nameless enemy's bind window stays open only while its
    # charmer is in the room. The scene ending closes it regardless, so sweep this
    # room's still-open WON_OVER ephemeral bodies rather than leaving them for the
    # periodic release_closed_bind_windows() sweep to eventually catch.
    if scene.room is not None:
        from world.combat.won_over import release_won_over_npcs_in_room  # noqa: PLC0415

        release_won_over_npcs_in_room(scene.room)

    transaction.on_commit(lambda: broadcast_scene_message(scene, SceneAction.END))
    tell_telnet_of_scene(scene.room, "The scene here has ended.", by_account=by_account)
