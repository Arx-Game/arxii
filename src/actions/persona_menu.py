"""The persona menu (#4030): what a viewer can do to one persona, and why not.

Composed server-side from each action's own prerequisites (``Action.check_availability``)
so the menu and ``run()`` share one check and the menu never offers what the action then
refuses. Replaces the unfinished 2025 per-entity command list (``BaseState.dispatcher_tags``
and the room-state ``commands`` field). See ADR-4030.

Privacy: every reason is the action's own refusal text, which never names a masked
target's real key; Look's reason is the same for an absent and a concealed target.
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from django.core.exceptions import ObjectDoesNotExist

from actions.constants import ActionCategory, PersonaMenuGroupKey
from actions.definitions.perception import LOOK_NOT_VISIBLE_MESSAGE, look_target_visible
from actions.registry import get_action
from actions.target_resolution import persona_answers_for
from actions.types import (
    PersonaMenu,
    PersonaMenuCondition,
    PersonaMenuGroup,
    PersonaMenuItem,
    PlayerAction,
)

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.scenes.models import Persona, Scene

LOOK_UNAVAILABLE = LOOK_NOT_VISIBLE_MESSAGE
TREAT_UNAVAILABLE = "Nothing you can treat on them right now."
BLOCK_UNAVAILABLE = "You need a face in play to block someone."
SCENE_EMPTY_STATE = (
    "Scene actions (Treat, Succor, Interpose, techniques) show here once a scene is running."
)
REVEAL_LABEL = "Let them see you"
SELF_NOTICE = "Nothing here targets yourself. Your own actions are in the Actions panel."


def build_persona_menu(actor: ObjectDB, persona: Persona) -> PersonaMenu:
    """Compose the menu ``actor`` sees for ``persona``."""
    target = persona.character_sheet.character
    viewer_persona = _viewer_persona(actor)
    look = _look_item(actor, target, persona)
    if target.pk == actor.pk:
        return PersonaMenu(
            persona=persona,
            is_self=True,
            scene=None,
            viewer_persona=viewer_persona,
            items=[look],
            groups=[PersonaMenuGroup(key=PersonaMenuGroupKey.PERCEPTION)],
            scene_actions=[],
            notice=SELF_NOTICE,
        )

    if not look.available:
        # #4030 fix wave (controller ruling): an unseen target — concealed, not
        # co-located, or a face not being worn, worded identically — must be
        # indistinguishable from an absent one. Every other item's own prerequisite
        # checks room equality, not perception, so composing them here would leak
        # "this persona pk exists and is nearby" through Challenge/Identify/scene
        # availability even when Look itself refuses. Return the same shape a
        # genuinely-elsewhere target gets.
        return PersonaMenu(
            persona=persona,
            is_self=False,
            scene=None,
            viewer_persona=viewer_persona,
            items=[look, *_social_items(viewer_persona)],
            groups=[
                PersonaMenuGroup(key=PersonaMenuGroupKey.PERCEPTION),
                PersonaMenuGroup(key=PersonaMenuGroupKey.SOCIAL),
            ],
            scene_actions=[],
        )

    scene = _shared_scene(actor, target)
    # A block or mute leaves out the rows that ask something of them (#5846).
    closed = _requests_closed(actor, persona)
    anima_ritual_available = scene is not None and not closed and _anima_ritual_open(actor, scene)
    items = [
        look,
        # #5423: Study sits with Look in the perception group; its purposes (identity,
        # mood, a finding) are chosen in the client's Study menu. Its availability is the
        # general study's: someone seen here.
        _registry_item(
            actor,
            "study",
            "Study",
            PersonaMenuGroupKey.PERCEPTION,
            {"target_persona_id": persona.pk},
        ),
        *_reveal_items(actor, persona),
        *_challenge_items(actor, persona),
    ]
    scene_actions = []
    if scene is not None:
        items += [
            _registry_item(
                actor,
                "scene_succor",
                "Succor (shelter from hazards)",
                PersonaMenuGroupKey.SCENE,
                {"target_persona_id": persona.pk},
            ),
            _registry_item(
                actor,
                "scene_interpose",
                "Interpose (guard from harm)",
                PersonaMenuGroupKey.SCENE,
                {"target_persona_id": persona.pk},
            ),
            *([] if closed else [_treat_item(actor, persona, scene)]),
            *_rally_items(actor, persona),
            *_allegiance_items(actor, persona),
        ]
        if _viewer_can_gm(actor, scene):
            items.append(
                PersonaMenuItem(
                    key="give_mission",
                    label="Give mission…",
                    group=PersonaMenuGroupKey.SCENE,
                    available=True,
                )
            )
        scene_actions = _targeted_scene_actions(actor, viewer_persona, persona)
    items += [
        *_trade_items(actor, persona),
        *_follow_items(actor, persona, closed=closed),
        *_social_items(viewer_persona),
    ]
    groups = [
        PersonaMenuGroup(key=PersonaMenuGroupKey.PERCEPTION),
        PersonaMenuGroup(key=PersonaMenuGroupKey.CONFLICT),
        PersonaMenuGroup(
            key=PersonaMenuGroupKey.SCENE,
            empty_state="" if scene is not None else SCENE_EMPTY_STATE,
        ),
        PersonaMenuGroup(key=PersonaMenuGroupKey.SOCIAL),
    ]
    return PersonaMenu(
        persona=persona,
        is_self=False,
        scene=scene,
        viewer_persona=viewer_persona,
        items=items,
        groups=groups,
        scene_actions=scene_actions,
        anima_ritual_available=anima_ritual_available,
    )


def _reveal_items(actor: ObjectDB, persona: Persona) -> list[PersonaMenuItem]:
    """Let them see you (#5534), offered only while the viewer is hidden.

    A viewer who is not hiding has nothing to reveal, so the row is left out rather than
    greyed with a reason on every menu in the game.
    """
    from world.conditions.services import is_concealed  # noqa: PLC0415

    if not is_concealed(actor):
        return []
    return [
        _registry_item(
            actor,
            "reveal_to",
            REVEAL_LABEL,
            PersonaMenuGroupKey.PERCEPTION,
            {"target_persona_id": persona.pk},
        )
    ]


def _challenge_items(actor: ObjectDB, persona: Persona) -> list[PersonaMenuItem]:
    """The Challenge row, absent when the target's master switch or a block closes it (#5412).

    Every other reason a challenge cannot be sent (another room, yourself) keeps its row
    with its reason. The two closed causes get no row at all, so the sender cannot tell
    them apart from the menu any more than from the refusal sentence.
    """
    from actions.definitions.duels import challenge_is_closed  # noqa: PLC0415

    if challenge_is_closed(actor, persona.character_sheet.character):
        return []
    return [
        _registry_item(
            actor,
            "challenge",
            "Challenge to a duel",
            PersonaMenuGroupKey.CONFLICT,
            {"target_persona_id": persona.pk},
        )
    ]


def _trade_items(actor: ObjectDB, persona: Persona) -> list[PersonaMenuItem]:
    """The Trade row, absent when a block closes it or nobody is there to answer (#5758)."""
    from actions.definitions.trade import trade_is_closed  # noqa: PLC0415

    if trade_is_closed(actor, persona.character_sheet):
        return []
    return [
        _registry_item(
            actor,
            "propose_trade",
            "Trade",
            PersonaMenuGroupKey.SOCIAL,
            {"target_persona_id": persona.pk},
        )
    ]


def _follow_items(actor: ObjectDB, persona: Persona, *, closed: bool) -> list[PersonaMenuItem]:
    """Follow or Stop following, and Ditch for somebody who follows the viewer (#6004)."""
    from world.scenes.follow_services import is_following  # noqa: PLC0415

    target = persona.character_sheet.character
    named = {"target_persona_id": persona.pk}
    social = PersonaMenuGroupKey.SOCIAL
    items = []
    if is_following(actor, target):
        items.append(_registry_item(actor, "unfollow", "Stop following", social, {}))
    elif not closed:
        items.append(_registry_item(actor, "follow", "Follow", social, named))
    if is_following(target, actor):
        items.append(_registry_item(actor, "ditch", "Ditch", social, named))
    return items


def _registry_item(
    actor: ObjectDB, key: str, label: str, group: str, kwargs: dict[str, object]
) -> PersonaMenuItem:
    availability = get_action(key).check_availability(actor, context={"kwargs": kwargs})
    return PersonaMenuItem(
        key=key,
        label=label,
        group=group,
        available=availability.available,
        reason="" if availability.available else availability.reasons[0],
    )


def _look_item(actor: ObjectDB, target: ObjectDB, persona: Persona) -> PersonaMenuItem:
    """Look, and the client's Glance beside it, which takes this item's availability.

    A face that is not the one worn reads like a target that is not there (#5403).
    """
    visible = look_target_visible(actor, target) and persona_answers_for(actor, persona.pk)
    return PersonaMenuItem(
        key="look",
        label="Look",
        group=PersonaMenuGroupKey.PERCEPTION,
        available=visible,
        reason="" if visible else LOOK_UNAVAILABLE,
    )


def _social_items(viewer_persona: Persona | None) -> list[PersonaMenuItem]:
    """``mute``/``block`` — always offered on a visible-or-absent-alike target."""
    return [
        PersonaMenuItem(key="mute", label="Mute", group=PersonaMenuGroupKey.SOCIAL, available=True),
        PersonaMenuItem(
            key="block",
            label="Block…",
            group=PersonaMenuGroupKey.SOCIAL,
            available=viewer_persona is not None,
            reason="" if viewer_persona is not None else BLOCK_UNAVAILABLE,
        ),
    ]


def _shared_scene(actor: ObjectDB, target: ObjectDB) -> Scene | None:
    from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415

    room = actor.db_location
    if room is None or target.db_location != room:
        return None
    return get_active_scene(room)


def _allegiance_items(actor: ObjectDB, persona: Persona) -> list[PersonaMenuItem]:
    """Send away and Take into service; none for a character that answers for itself (#6123)."""
    from world.roster.services.activity import answers_for_itself  # noqa: PLC0415

    if answers_for_itself(persona.character_sheet):
        return []
    return [
        _registry_item(
            actor,
            "send_away",
            "Send away",
            PersonaMenuGroupKey.SCENE,
            {"target_persona_id": persona.pk},
        ),
        _registry_item(
            actor,
            "charm_asset",
            "Take into service",
            PersonaMenuGroupKey.SCENE,
            {"target_persona_id": persona.pk, "role_context": "contact"},
        ),
    ]


def _requests_closed(actor: ObjectDB, persona: Persona) -> bool:
    """True when a block or mute closes treatment and the anima ritual to the viewer (#5846)."""
    from world.roster.services.activity import answers_for_itself  # noqa: PLC0415
    from world.scenes.block_services import closed_request_targets  # noqa: PLC0415

    sheet = _sheet(actor)
    return (
        sheet is not None
        and answers_for_itself(persona.character_sheet)
        and bool(
            closed_request_targets(sender_sheet=sheet, target_sheets=[persona.character_sheet])
        )
    )


def _anima_ritual_open(actor: ObjectDB, scene: Scene) -> bool:
    from world.magic.services.anima import anima_ritual_open_in_scene  # noqa: PLC0415

    return anima_ritual_open_in_scene(actor, scene)


def _treat_item(actor: ObjectDB, persona: Persona, scene: Scene) -> PersonaMenuItem:
    from world.conditions.services import get_treatment_candidates  # noqa: PLC0415

    helper_sheet = _sheet(actor)
    candidates = (
        get_treatment_candidates(helper_sheet, persona.character_sheet, scene)
        if helper_sheet is not None
        else []
    )
    return PersonaMenuItem(
        key="treat",
        label="Treat…",
        group=PersonaMenuGroupKey.SCENE,
        available=bool(candidates),
        reason="" if candidates else TREAT_UNAVAILABLE,
    )


def _rally_items(actor: ObjectDB, persona: Persona) -> list[PersonaMenuItem]:
    """The Rally item, only while the target visibly carries something a Rally reaches (#3771).

    The conditions listed are those an observer already sees (visible to others), under the
    name and stage observers read, that the ``rally`` action can also aim at: breakable and
    known to their bearer. The combat Rally takes no condition, so where the Rally would be
    that one the item lists none and the client sends it without asking.
    """
    from actions.definitions.conditions import rally_fight_contexts  # noqa: PLC0415
    from world.conditions.constants import BreakFreeMode  # noqa: PLC0415
    from world.conditions.serializers import condition_display_name  # noqa: PLC0415
    from world.conditions.services import (  # noqa: PLC0415
        breakable_condition_filter,
        get_active_conditions,
    )

    carried = (
        get_active_conditions(persona.character_sheet.character)
        .filter(
            breakable_condition_filter(),
            condition__is_visible_to_others=True,
            is_aware=True,
        )
        .exclude(condition__break_free_mode=BreakFreeMode.NONE)
        .order_by("-condition__display_priority", "condition__name")
    )
    conditions = tuple(
        PersonaMenuCondition(
            id=instance.condition_id,
            name=condition_display_name(instance),
            stage_name=instance.current_stage.name if instance.current_stage else None,
        )
        for instance in carried
    )
    if not conditions:
        return []
    item = _registry_item(
        actor,
        "rally",
        "Rally",
        PersonaMenuGroupKey.SCENE,
        {"target_persona_id": persona.pk},
    )
    if any(rally_fight_contexts(actor, persona.character_sheet.character)):
        return [item]
    return [replace(item, conditions=conditions)]


def _viewer_can_gm(actor: ObjectDB, scene: Scene) -> bool:
    """The rule behind the scene payload's ``viewer_can_gm`` (world.scenes.serializers)."""
    account = actor.account
    if account is None:
        return False
    return bool(account.is_staff or scene.is_gm(account) or scene.is_owner(account))


def _targeted_scene_actions(
    actor: ObjectDB, viewer_persona: Persona | None, persona: Persona
) -> list:
    """The viewer's own targeted actions (the list the scene menu has always shown).

    The menu draws no check card, so none is built. A social template action that the
    target's consent settings close to the viewer is dropped without a word, and so are the
    four Boon asks, which the menu cannot send (#5412). The settings are read once per consent
    group. A viewer with no face in play can send no social action, so none is listed.
    """
    from actions.player_interface import get_player_actions  # noqa: PLC0415
    from actions.target_resolution import named_by_face  # noqa: PLC0415
    from world.scenes.action_services import social_actions_closed_to_sender  # noqa: PLC0415
    from world.scenes.boon_services import BOON_ACTION_KEYS  # noqa: PLC0415

    # Sent to a browser, so no character under another face goes out by number (#5403).
    listed = named_by_face(actor, get_player_actions(actor, with_cards=False))
    actions = [a for a in listed if a.target_spec is not None]
    social = [a for a in actions if _is_social_template_action(a)]
    if not social:
        return actions
    closed: set[int] = set()
    if viewer_persona is not None:
        closed = social_actions_closed_to_sender(
            initiator_persona=viewer_persona,
            target_persona=persona,
            action_templates=[t for t in (a.action_template for a in social) if t is not None],
        )
    dropped = {
        id(a)
        for a in social
        if viewer_persona is None
        or a.ref.registry_key in BOON_ACTION_KEYS
        or (a.action_template is not None and a.action_template.pk in closed)
    }
    return [a for a in actions if id(a) not in dropped]


def _is_social_template_action(action: PlayerAction) -> bool:
    """True for an action driven by a social ActionTemplate (Flirt, Intimidate, a Boon ask)."""
    template = action.action_template
    return template is not None and template.category == ActionCategory.SOCIAL


def _viewer_persona(actor: ObjectDB) -> Persona | None:
    from world.scenes.models import Persona  # noqa: PLC0415
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    sheet = _sheet(actor)
    if sheet is None:
        return None
    try:
        return active_persona_for_sheet(sheet)
    except Persona.DoesNotExist:
        return None


def _sheet(actor: ObjectDB) -> CharacterSheet | None:
    try:
        return actor.sheet_data
    except (AttributeError, ObjectDoesNotExist):
        return None
