"""Shared capability-reaction dispatch helper (#1273).

A "capability reaction" is the pattern where a character responds to an event
(a falling ally, an incoming blow) by locating an active :class:`ChallengeInstance`
bound to a target object, selecting the right approach from their available
actions, resolving the challenge, and applying an outcome function.

This module extracts that pattern from ``plummet.dispatch_catch`` so both the
catch and interpose resolution paths share one spine.  Converging
``dispatch_catch`` itself onto this helper is deferred to a follow-up task (Task
9) to avoid destabilising the already-merged plummet work.

Public surface:

- :func:`dispatch_capability_reaction` — the shared spine.
- :func:`tell_roller_non_web` — a caller that rolls a challenge outside an action
  response hands the roller's telnet sessions the roll's text.
- :func:`tell_roll_lines_to_non_web` — a roll's text lines, sent on commit to the telnet
  sessions of everyone an Interaction reaches.
- :func:`tell_recorded_rolls_to_non_web` — the same for every roll recorded on an Interaction,
  each read back as its line.
- :func:`ephemeral_scene_in` and :func:`tell_room_non_web` — a roll made in an ephemeral
  scene keeps no row, so its text goes straight to the telnet sessions in the room.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from django.db import transaction

if TYPE_CHECKING:
    from collections.abc import Iterable

    from evennia.objects.models import ObjectDB

    from world.covenants.style_fit import StyleFit
    from world.mechanics.models import ChallengeInstance
    from world.mechanics.types import AvailableAction, ChallengeResolutionResult
    from world.scenes.models import Interaction, Scene


def tell_roller_non_web(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - the rolling character, any typeclass
    text: str,
) -> None:
    """Send ``text`` to the non-web sessions of ``character`` on commit.

    The web roller reads a roll in the feed, and everyone else who is not on the web is
    sent the feed line on commit with the roller left out, so this is how a telnet roller
    of a challenge that no action response carries reads the roll's line. Nothing is sent
    for an empty ``text``.
    """
    if not text:
        return

    def _send() -> None:
        from world.scenes.interaction_services import non_web_sessions  # noqa: PLC0415

        non_web = non_web_sessions(character)
        if non_web:
            character.msg(text, session=non_web)

    transaction.on_commit(_send)


def tell_roll_lines_to_non_web(
    interaction: Interaction,
    *,
    location: ObjectDB | None,  # noqa: OBJECTDB_PARAM - any room may host the delivery
    lines: list[str],
    exclude: Iterable[ObjectDB] = (),  # noqa: OBJECTDB_PARAM - characters told in their own words
    immediate: bool = False,
) -> None:
    """On commit, send each of ``lines`` as text to the telnet sessions ``interaction`` reaches.

    The web shows the same rolls as the row's ``check_lines``, so web sessions are skipped.
    Call it before the row's own text is delivered and the lines arrive ahead of it.
    ``exclude`` leaves out characters who are sent the lines another way. ``immediate`` sends
    them now instead of on commit, for a caller whose own text is sent now (a fight's round
    narration is), so the lines still arrive first.
    """
    if not lines:
        return
    excluded = {obj.pk for obj in exclude}

    def _send() -> None:
        from world.scenes.interaction_services import (  # noqa: PLC0415
            non_web_sessions,
            outcome_recipients,
        )

        for obj in outcome_recipients(interaction, location=location):
            sessions = [] if obj.pk in excluded else non_web_sessions(obj)
            for line in lines if sessions else ():
                obj.msg(line, session=sessions)

    if immediate:
        _send()
    else:
        transaction.on_commit(_send)


def tell_recorded_rolls_to_non_web(
    interaction: Interaction,
    *,
    location: ObjectDB | None,  # noqa: OBJECTDB_PARAM - any room may host the delivery
    exclude: Iterable[ObjectDB] = (),  # noqa: OBJECTDB_PARAM - characters told in their own words
    immediate: bool = False,
) -> None:
    """Send the line of every roll recorded on ``interaction`` to the telnet sessions it reaches.

    The text form of the row's ``check_lines``: each roll is read back as the line it was
    rolled with (``recorded_roll_text``), named by the face it was rolled under, and sent
    through ``tell_roll_lines_to_non_web``. A caller records the rolls on the row first. A
    roll with no stored outcome has no line.
    """
    from world.checks.serializers import roller_personas  # noqa: PLC0415
    from world.checks.text import recorded_roll_text  # noqa: PLC0415

    rows = sorted(
        [*interaction.cached_combat_check_outcomes, *interaction.cached_action_check_outcomes],
        key=lambda row: row.pk,
    )
    if not rows:
        return
    faces = roller_personas(rows, interaction)
    lines = []
    for row in rows:
        face = faces.get(row.pk)
        line = recorded_roll_text(row, who="" if face is None else str(face.name))
        if line:
            lines.append(line)
    tell_roll_lines_to_non_web(
        interaction, location=location, lines=lines, exclude=exclude, immediate=immediate
    )


def ephemeral_scene_in(
    room: ObjectDB | None,  # noqa: OBJECTDB_PARAM - any room may host a scene
) -> Scene | None:
    """The room's active scene when it is ephemeral, else None.

    An ephemeral scene persists nothing, so ``record_interaction`` returns no row for a
    roll made there and the roll's text and wheel have to reach the room another way.
    """
    if room is None:
        return None
    from world.scenes.constants import ScenePrivacyMode  # noqa: PLC0415
    from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415

    scene = get_active_scene(room)
    if scene is not None and scene.privacy_mode == ScenePrivacyMode.EPHEMERAL:
        return scene
    return None


def tell_room_non_web(
    room: ObjectDB,  # noqa: OBJECTDB_PARAM - any room may host the delivery
    lines: list[str],
    *,
    exclude: Iterable[ObjectDB] = (),  # noqa: OBJECTDB_PARAM - characters told another way
) -> None:
    """On commit, send each of ``lines`` as text to the telnet sessions in ``room``.

    The roll's text for an ephemeral scene, which has no Interaction to name its audience.
    Web sessions read the room's ephemeral frame instead. ``exclude`` leaves out characters
    who are sent the lines another way.
    """
    if not lines:
        return
    excluded = {obj.pk for obj in exclude}

    def _send() -> None:
        from world.scenes.interaction_services import non_web_sessions  # noqa: PLC0415

        for obj in room.contents:
            sessions = [] if obj.pk in excluded else non_web_sessions(obj)
            for line in lines if sessions else ():
                obj.msg(line, session=sessions)

    transaction.on_commit(_send)


def _select_reaction_action(
    actor: ObjectDB,
    actions: list[AvailableAction],
    approach: str | None,
    *,
    select_best_check_rating: bool = False,
) -> AvailableAction:
    """Pick the :class:`~world.mechanics.types.AvailableAction` matching *approach*.

    Iterates *actions* looking for one whose approach rests on the capability named
    *approach* (``resolved_challenge_approach.application.capability.name``, always
    set), not on ``capability_source.capability_name``, which a condition source
    leaves empty (#4663). Falls back to ``actions[0]`` when:

    - *approach* is ``None`` and *select_best_check_rating* is ``False``;
    - no action's capability name matches.

    When *select_best_check_rating* is ``True`` and *approach* is ``None``,
    delegates to :func:`_select_best_rated_action` instead of the naive
    first-match fallback (#2207) — string-matching on the source's ``capability_name`` is
    dead on the condition-sourced path (``capability_name=""``, see
    ``world.mechanics.services._get_condition_sources``), so a caller comparing
    two mechanically-equivalent approaches (e.g. interpose's Reflexes vs.
    Melee-Defense twins) needs a rating-based pick instead. An explicit
    *approach* always wins — this only engages the naive fallback's ``None``
    case.

    Mirrors ``_select_catch_action`` in ``plummet.py`` but is parameterised on the
    approach name rather than hard-coding the catch capability.
    """
    if approach is None and select_best_check_rating:
        return _select_best_rated_action(actor, actions)

    if approach is not None:
        for action in actions:
            approach_row = action.resolved_challenge_approach
            if approach_row is not None and approach_row.application.capability.name == approach:
                return action
    # No match — fall back to the first available reaction action.
    return actions[0]


def _select_best_rated_action(
    actor: ObjectDB,
    actions: list[AvailableAction],
) -> AvailableAction:
    """Pick the action whose resolved ``check_type`` rates highest for *actor* (#2207).

    Groups *actions* by their resolved approach's ``check_type`` and calls
    :func:`~world.checks.services.compute_check_rating` once per DISTINCT check
    type (never per action — capability-source duplicates of the same check
    type reuse the cached rating), then returns the action backed by the
    higher-rated check type. Deterministic — no dice roll (ADR-0019 keeps the
    one roll inside ``resolve_challenge``/``perform_check``) — and never
    invents an action outside *actions* (ADR-0032): every candidate already
    came from ``get_available_actions``. Ties keep the first action encountered
    (``actions[0]`` order preference).
    """
    from world.checks.services import compute_check_rating  # noqa: PLC0415

    ratings_by_check_type_id: dict[int, int] = {}
    best_action = actions[0]
    best_rating: int | None = None

    for action in actions:
        check_type = action.resolved_check_type
        if check_type is None:
            continue
        if check_type.id not in ratings_by_check_type_id:
            ratings_by_check_type_id[check_type.id] = compute_check_rating(actor, check_type)
        rating = ratings_by_check_type_id[check_type.id]
        if best_rating is None or rating > best_rating:
            best_rating = rating
            best_action = action

    return best_action


def dispatch_capability_reaction(  # noqa: PLR0913
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM
    target_object: ObjectDB,  # noqa: OBJECTDB_PARAM
    *,
    challenge_name: str,
    approach: str | None,
    error_msg: str,  # noqa: ARG001 — reserved for callers that raise on no-match
    outcome_fn: Callable[[ChallengeResolutionResult], None],
    extra_modifiers: int = 0,
    select_best_check_rating: bool = False,
    target_difficulty: int | None = None,
    style_fit: StyleFit | None = None,
) -> ChallengeResolutionResult | None:
    """Resolve *actor*'s capability reaction against *target_object* and apply the outcome.

    ``target_difficulty`` (#5424) is the points the reaction rolls against, in place of the bound
    instance's own band: a blow's or a hazard's level. ``style_fit`` is the reactor's combat
    style, whose skill joins the roll while it counts.

    Shared spine for catch-a-faller and interpose-a-blow (and any future reactive
    capability resolution):

    1. :func:`~world.mechanics.services.get_available_actions` surfaces only the
       reaction approaches *actor*'s capabilities qualify for at their current
       location.
    2. The available actions are filtered to those matching *challenge_name* and
       bound to *target_object* via
       ``resolved_challenge_instance.target_object_id``.
    3. If none match, returns ``None`` (interpose policy: "no challenge — skip").
       Callers that prefer a ``LookupError`` on absence should inspect the result
       and raise themselves.
    4. :func:`_select_reaction_action` picks the action matching *approach*
       (falls back to the first action when *approach* is absent or has no
       exact match) — or, when *select_best_check_rating* is ``True`` and
       *approach* is ``None``, the action whose resolved check type rates
       highest for *actor* (:func:`_select_best_rated_action`, #2207). Opt-in
       and backward compatible: existing callers (Succor, the scene-cover path)
       leave it ``False`` and keep today's first-match behavior.
    5. :func:`~world.mechanics.challenge_resolution.resolve_challenge` resolves
       the chosen approach against the bound instance — the same synchronous
       immediate-challenge path a DANGER round drives.
    6. *outcome_fn* receives the :class:`~world.mechanics.types.ChallengeResolutionResult`
       and applies whatever state change the caller needs.
    7. Returns the result.

    Returns ``None`` when no reaction action is available for this
    *challenge_name* + *target_object* combination.
    """
    from world.mechanics.challenge_resolution import resolve_challenge  # noqa: PLC0415
    from world.mechanics.services import get_available_actions  # noqa: PLC0415

    location = actor.location
    # Only the listed actions are matched here. No card is built (nothing shows a reaction's
    # card), so the points the roll adds go to ``resolve_challenge`` alone.
    available = get_available_actions(actor, location)

    reaction_actions = [
        action
        for action in available
        if action.challenge_name == challenge_name
        and action.resolved_challenge_instance is not None
        and action.resolved_challenge_instance.target_object_id == target_object.id
    ]

    if not reaction_actions:
        return None

    chosen = _select_reaction_action(
        actor,
        reaction_actions,
        approach,
        select_best_check_rating=select_best_check_rating,
    )

    # A repeat answer this round gets a fresh instance (#4676).
    instance = _fresh_reaction_instance(
        actor,
        chosen.resolved_challenge_instance,  # type: ignore[arg-type] — filtered non-None above
    )
    result = resolve_challenge(
        actor,
        instance,
        chosen.resolved_challenge_approach,  # type: ignore[arg-type] — set whenever instance is
        chosen.capability_source,
        extra_modifiers=extra_modifiers,
        target_difficulty=target_difficulty,
        style_fit=style_fit,
    )
    tell_roller_non_web(actor, result.roll_line)
    outcome_fn(result)
    _award_reaction_deed(actor, target_object, result, challenge_name)
    return result


def _award_reaction_deed(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the reacting character, any typeclass
    target_object: ObjectDB,  # noqa: OBJECTDB_PARAM - whoever or whatever she answered for
    result: ChallengeResolutionResult,
    challenge_name: str,
) -> None:
    """Earn what a PC's reaction feeds (#5124): catching, interposing, succoring and covering
    aid the one answered for, scaled by the reaction's own roll. The deed is labelled by the
    challenge she answered."""
    from world.character_sheets.models import CharacterSheet  # noqa: PLC0415
    from world.magic.constants import KindlingActKind  # noqa: PLC0415
    from world.magic.services.kindling import (  # noqa: PLC0415
        act_label,
        award_kindled_deeds,
        sheet_name,
    )
    from world.magic.types.kindling import KindlingAct  # noqa: PLC0415

    # A character sheet shares its character's primary key.
    helper = CharacterSheet.objects.filter(pk=actor.pk).first()
    if helper is None:
        return
    aided = CharacterSheet.objects.filter(pk=target_object.pk).first()
    award_kindled_deeds(
        helper,
        # A reaction aimed at something that is not a character aids nobody.
        act=KindlingAct(
            kind=KindlingActKind.AID,
            target=aided,
            aids=aided is not None,
            label=act_label(challenge_name, sheet_name(helper, aided)),
        ),
        outcome=result.check_result.outcome,
        act_check_type=result.check_result.check_type,
    )


def _fresh_reaction_instance(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the reacting character, any typeclass
    instance: ChallengeInstance,
) -> ChallengeInstance:
    """The instance to resolve this reaction against: a new one if she already answered it.

    A reaction has no per-round cap (#4676), but a character resolves a challenge
    instance once (``character_challenge_record_unique``). When she already has a
    record on this round's bound instance, it is retired and a replacement bound to
    the same target is minted, so her next reaction is a fresh roll.
    """
    from world.mechanics.models import (  # noqa: PLC0415
        ChallengeInstance as Instance,
        CharacterChallengeRecord,
    )

    if not CharacterChallengeRecord.objects.filter(
        character_id=actor.pk, challenge_instance=instance
    ).exists():
        return instance
    instance.is_active = False
    instance.save(update_fields=["is_active"])
    return Instance.objects.create(
        template=instance.template,
        location=instance.location,
        target_object=instance.target_object,
        situation_instance=instance.situation_instance,
        severity_adjustment_tenths=instance.severity_adjustment_tenths,
        adjustment_reason=instance.adjustment_reason,
        is_active=True,
        is_revealed=True,
    )
