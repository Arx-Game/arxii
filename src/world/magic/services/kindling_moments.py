"""Clear moments (#5614, #5618): the one writer of a ``MOMENT`` kindling.

A moment is something that just happened: a roll at long odds, a weakness found, a goal
completed. It cannot be read back from the scene, so the call site says it happened
(``kindle_situation``) and the kindling is stored. Each character is kindled in the resonances
in their aura that have an active ``KindlingSituation`` row for that moment, and the stored
``Kindling`` names the row, which is where the player's reason comes from.

A moment only raises a kindling. ``take_back_moments`` undoes a moment's own change when the
act that raised it turns out not to stand.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from functools import partial
from typing import TYPE_CHECKING

from django.db.models import Q

from world.checks.constants import BOTCH_SUCCESS_LEVEL_MAX, CRITICAL_SUCCESS_TIER_MIN_LEVEL
from world.checks.outcome_tiers import nearest_tier_row
from world.covenants.perks.constants import Situation
from world.magic.constants import KindlingSource
from world.magic.models import (
    KindledStrengthTier,
    Kindling,
    KindlingSituation,
    RallyKindlingStrength,
    Resonance,
)
from world.magic.types.kindling import MomentChange

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.checks.models import CheckOutcome
    from world.checks.types import CheckResult
    from world.combat.models import CombatEncounter
    from world.magic.services.cast_observation import CastAudience
    from world.scenes.models import Interaction, Scene


def read_uncached(rows: Iterable[Kindling]) -> list[Kindling]:
    """Read ``rows`` and drop each from the identity map.

    A moment is written inside the act's transaction. A copy cached there would go on showing
    what a rollback undoes, so the next read loads the row again.
    """
    kindlings = list(rows)
    for kindling in kindlings:
        kindling.flush_from_cache(force=True)
    return kindlings


def _moment_scopes(
    sheets: Iterable[CharacterSheet],
) -> dict[CharacterSheet, tuple[Scene | None, int | None]]:
    """Where each sheet's moment kindling lives: the active scene there, else the open fight.

    A sheet's value is (scene, None) or (None, encounter id); a sheet in neither is left out.
    ``get_active_scene`` keeps its answer on the room, and the fights are read in one query.
    """
    from world.combat.constants import ParticipantStatus  # noqa: PLC0415
    from world.combat.models import CombatParticipant  # noqa: PLC0415
    from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415

    scopes: dict[CharacterSheet, tuple[Scene | None, int | None]] = {}
    unstaged: list[CharacterSheet] = []
    for sheet in sheets:
        character = sheet.character
        scene = get_active_scene(character.location) if character is not None else None
        if scene is None:
            unstaged.append(sheet)
        else:
            scopes[sheet] = (scene, None)
    if unstaged:
        # Ascending, so the newest fight is the one the dict keeps.
        fights = dict(
            CombatParticipant.objects.filter(
                character_sheet__in=unstaged,
                status=ParticipantStatus.ACTIVE,
                encounter__completed_at__isnull=True,
            )
            .order_by("encounter_id")
            .values_list("character_sheet_id", "encounter_id")
        )
        scopes.update({sheet: (None, fights[sheet.pk]) for sheet in unstaged if sheet.pk in fights})
    return scopes


def _raise_moment(
    kindling: Kindling, wanted: int, situation_row: KindlingSituation
) -> MomentChange | None:
    """Raise a stored moment to ``wanted``; it is never lowered.

    The strength and the row that gives the reason change together. A moment as strong as the
    kindling, asked for by a different row, takes the reason over and counts as a change, so
    that taking back the earlier one leaves it (#5618). The same row again at the same
    strength, and any weaker moment, write nothing. Returns the change, or None when nothing
    changed.
    """
    if wanted < kindling.strength or (
        wanted == kindling.strength and situation_row.pk == kindling.situation_row_id
    ):
        return None
    change = MomentChange(
        kindling_id=kindling.pk,
        strength_before=kindling.strength,
        row_before_id=kindling.situation_row_id,
        strength_after=wanted,
        row_after_id=situation_row.pk,
    )
    kindling.strength = wanted
    kindling.situation_row = situation_row
    _save_moment(kindling)
    return change


def _save_moment(kindling: Kindling) -> None:
    """Save a moment's new strength and row, and drop the cached copy."""
    kindling.save(update_fields=["strength", "situation_row"])
    read_uncached([kindling])


def _make_moment(  # noqa: PLR0913 - the parts of the row
    sheet: CharacterSheet,
    resonance: Resonance,
    wanted: int,
    situation_row: KindlingSituation,
    scene: Scene | None,
    encounter_id: int | None,
) -> MomentChange:
    """Store the first moment of ``resonance`` on ``sheet`` in this scene or fight."""
    kindling = Kindling.objects.create(
        character_sheet=sheet,
        resonance=resonance,
        strength=wanted,
        source=KindlingSource.MOMENT,
        scene=scene,
        encounter_id=encounter_id,
        situation_row=situation_row,
    )
    read_uncached([kindling])
    return MomentChange(
        kindling_id=kindling.pk,
        strength_before=None,
        row_before_id=None,
        strength_after=wanted,
        row_after_id=situation_row.pk,
    )


def _stored_moments(
    scopes: Mapping[CharacterSheet, tuple[Scene | None, int | None]],
    resonances: Iterable[Resonance],
) -> dict[tuple[int, int, int | None, int | None], Kindling]:
    """The moment kindlings already in ``scopes``, by sheet, resonance, scene and fight."""
    rows = read_uncached(
        Kindling.objects.filter(
            Q(scene__in=[scene for scene, _ in scopes.values() if scene is not None])
            | Q(encounter_id__in=[fight for _, fight in scopes.values() if fight is not None]),
            character_sheet__in=list(scopes),
            resonance__in=resonances,
            source=KindlingSource.MOMENT,
        )
    )
    return {
        (row.character_sheet_id, row.resonance_id, row.scene_id, row.encounter_id): row
        for row in rows
    }


def kindle_moments(
    moments: Mapping[CharacterSheet, Mapping[Resonance, tuple[int, KindlingSituation]]],
) -> list[MomentChange]:
    """Kindle resonances on characters as moments (#5614): the one writer of the rows.

    ``moments`` gives each character's resonances the strength asked for and the row that asks
    for it. A kindling lives where the character is: the active scene of the location, else
    the open fight. With neither, or with no strength tier written at all, nothing is written.
    One row of source ``MOMENT`` is kept per character, resonance and scope. It is made at the
    larger of the lowest written rank and the strength asked for. A later moment raises it when
    that strength is higher, takes over its reason when another row asks for the same
    strength, and never lowers it.

    The tiers, the fights and the rows already there are each read once for everyone.
    Returns what changed, and nothing for a resonance left as it was.
    """
    moments = {sheet: asked for sheet, asked in moments.items() if asked}
    if not moments:
        return []
    lowest = KindledStrengthTier.objects.order_by("rank").values_list("rank", flat=True).first()
    if lowest is None:
        return []
    scopes = _moment_scopes(moments)
    if not scopes:
        return []
    stored = _stored_moments(scopes, {row for asked in moments.values() for row in asked})
    changes: list[MomentChange | None] = []
    for sheet, (scene, encounter_id) in scopes.items():
        scene_id = scene.pk if scene is not None else None
        for resonance, (strength, situation_row) in moments[sheet].items():
            wanted = max(lowest, strength)
            kindling = stored.get((sheet.pk, resonance.pk, scene_id, encounter_id))
            changes.append(
                _raise_moment(kindling, wanted, situation_row)
                if kindling is not None
                else _make_moment(sheet, resonance, wanted, situation_row, scene, encounter_id)
            )
    return [change for change in changes if change is not None]


def _moment_table_strength(outcome: CheckOutcome | None) -> int | None:
    """What a roll's result gives in the Rally strength table, or None when it has no row.

    A result with no row of its own gives None, so it adds nothing to the moment row's
    strength: the tier rule (``nearest_tier_row``) reads a lower row only for a tier above
    Critical Success.
    """
    if outcome is None:
        return None
    row = nearest_tier_row(RallyKindlingStrength.objects.all(), outcome)
    return row.strength if row is not None else None


def _rows_reached(
    sheet: CharacterSheet, happened: Mapping[str, float | None]
) -> dict[Resonance, KindlingSituation]:
    """For each resonance in the aura, the strongest row of what ``happened`` that counts.

    ``happened`` gives each situation the chance of its roll, or None. A row with a
    ``threshold_percent`` counts only for a chance at or under it. The first of the strongest
    rows wins a tie.
    """
    reached: dict[Resonance, KindlingSituation] = {}
    for held in sheet.cached_resonances:
        resonance = held.resonance
        rows = []
        for row in resonance.cached_moment_rows:
            if row.situation not in happened:
                continue
            chance = happened[row.situation]
            if row.threshold_percent is None or (
                chance is not None and chance <= row.threshold_percent
            ):
                rows.append(row)
        if rows:
            reached[resonance] = max(rows, key=lambda row: row.strength or 0)
    return reached


def _kindle(
    sheets: Iterable[CharacterSheet],
    happened: Mapping[str, float | None],
    outcome: CheckOutcome | None = None,
) -> list[MomentChange]:
    """Kindle what the situations that ``happened`` together reach, one write per resonance."""
    reached = {sheet: rows for sheet in sheets if (rows := _rows_reached(sheet, happened))}
    if not reached:
        return []
    table_strength = _moment_table_strength(outcome) or 0
    return kindle_moments(
        {
            sheet: {
                resonance: (max(row.strength or 0, table_strength), row)
                for resonance, row in rows.items()
            }
            for sheet, rows in reached.items()
        }
    )


def kindle_situation(
    sheets: Iterable[CharacterSheet],
    situation: str,
    *,
    outcome: CheckOutcome | None = None,
    chance_percent: float | None = None,
) -> list[MomentChange]:
    """A clear moment happened to these characters: kindle what it reaches (#5618).

    ``situation`` is one of ``MOMENT_SITUATIONS``. ``outcome`` is the result of the roll the
    moment came from, when there was one: the resonance is kindled at the higher of the row's
    ``strength`` and what that result gives in the Rally table. ``chance_percent`` is that
    roll's chance, 0 to 100, for a row that sets a ``threshold_percent``.

    A character none of whose resonances has a row for the situation costs no query once the
    cached lists are warm. A character with no scene and no fight is skipped.
    """
    return _kindle(sheets, {situation: chance_percent}, outcome)


def take_back_moments(changes: Sequence[MomentChange]) -> None:
    """Undo what these moments changed, newest first (#5618).

    A kindling is touched only while it still has the strength and the row this change gave
    it, so a later moment's work stays. A kindling the moment made is deleted; a raised or
    taken-over one gets its earlier strength and row back.

    A moment that changed nothing is not remembered, so it cannot hold the kindling up: a
    weaker one, or the same row again, that lands between a change and its taking back goes
    with it. A goal lit at 2, then another moment asking for 1 during the same roll, then a
    failure, loses the 1.
    """
    for change in reversed(changes):
        found = read_uncached(Kindling.objects.filter(pk=change.kindling_id))
        kindling = found[0] if found else None
        if (
            kindling is None
            or kindling.strength != change.strength_after
            or kindling.situation_row_id != change.row_after_id
        ):
            continue
        if change.strength_before is None:
            kindling.delete()
            continue
        kindling.strength = change.strength_before
        # Read the earlier row, so one deleted since leaves the column empty.
        kindling.situation_row = KindlingSituation.objects.filter(pk=change.row_before_id).first()
        _save_moment(kindling)


def sheets_in_room(room: ObjectDB | None) -> list[CharacterSheet]:  # noqa: OBJECTDB_PARAM
    """The sheet of every character in ``room``, played or not. No room, no sheets.

    A room is any game object that holds others, so the parameter is the object itself. No
    query for an object whose sheet, or lack of one, is already cached on it.
    """
    if room is None:
        return []
    return _sheets_of(room.contents)


def _sheets_of(characters: Iterable[ObjectDB]) -> list[CharacterSheet]:
    """The sheets among these game objects."""
    return [sheet for obj in characters if (sheet := obj.character_sheet) is not None]


def sheets_in_fight(encounter: CombatEncounter) -> list[CharacterSheet]:
    """Everyone in the fight's room, or its active participants when it has no room."""
    from world.combat.constants import ParticipantStatus  # noqa: PLC0415

    if encounter.room is not None:
        return sheets_in_room(encounter.room)
    return [
        participant.character_sheet
        for participant in encounter.participants_cached
        if participant.status == ParticipantStatus.ACTIVE
    ]


def sheets_who_noticed(
    audience: CastAudience,
    room: ObjectDB | None,  # noqa: OBJECTDB_PARAM - a room is any object holding others
) -> list[CharacterSheet]:
    """Who noticed a cast (#5618): the reach of the spectacle it made.

    An overt cast is noticed by everyone in ``room``. A concealed one by ``full``, which holds
    the caster, and ``vague``, who know that a working happened and not whose. ``effect_only``
    has no sense that anything was worked, so a panel naming a botch or stray magic would tell
    them the thing they failed to notice.
    """
    if not audience.concealed:
        return sheets_in_room(room)
    personas = [*audience.full, *audience.vague]
    return list({p.character_sheet_id: p.character_sheet for p in personas}.values())


def sheets_who_noticed_in_fight(
    encounter: CombatEncounter, audience: CastAudience | None
) -> list[CharacterSheet]:
    """``sheets_who_noticed`` for a fight: an overt act, or one with no cast (``None``), is
    noticed by everyone in the fight."""
    if audience is not None and audience.concealed:
        return sheets_who_noticed(audience, encounter.room)
    return sheets_in_fight(encounter)


def roll_onlookers(interaction: Interaction, roller: CharacterSheet) -> list[CharacterSheet]:
    """Whoever the line a roll is recorded on reached (#5618).

    A receiver-scoped line (a whisper, table talk, a perceived-only row) reaches its writer
    and receivers. Any other line reaches the room of its scene, or the roller's room when
    there is no scene room. A row that is never stored answers the same way.
    """
    from world.scenes.interaction_services import (  # noqa: PLC0415
        _delivery_audience,
        _query_receivers,
    )

    receiver_ids, receiver_characters = _query_receivers(interaction)
    _scoped, audience = _delivery_audience(
        interaction, receiver_characters=receiver_characters, receiver_ids=receiver_ids
    )
    if audience is not None:
        return _sheets_of(audience)
    room = interaction.scene.room if interaction.scene_id is not None else None
    if room is None:
        room = roller.character.location
    return sheets_in_room(room)


def spectacle_of_roll(result: CheckResult) -> tuple[str, float | None] | None:
    """The spectacle a roll's result is, with the roll's chance of it, or None (#5618).

    An extreme botch needs no chance. A critical success comes with its chance, 0 to 100,
    read off the slid chart the roll used, for the row's ``threshold_percent`` to judge; a
    result with no chart has no chance and is no spectacle.
    """
    if result.success_level <= BOTCH_SUCCESS_LEVEL_MAX:
        return Situation.EXTREME_BOTCH, None
    if result.success_level < CRITICAL_SUCCESS_TIER_MIN_LEVEL:
        return None
    standing = result.standing
    if standing is None or not standing.slid.bands:
        return None
    chance_percent = standing.slid.at_least(CRITICAL_SUCCESS_TIER_MIN_LEVEL) * 100
    return Situation.UNLIKELY_CRITICAL, chance_percent


def kindle_roll_spectacle(reached: Callable[[], list[CharacterSheet]], result: CheckResult) -> None:
    """Kindle those a roll reached, when its result is a spectacle (#5618).

    ``reached`` is called only for a spectacle. The strength is the row's alone, as for every
    moment told to onlookers.
    """
    spectacle = spectacle_of_roll(result)
    if spectacle is None:
        return
    situation, chance_percent = spectacle
    kindle_situation(reached(), situation, chance_percent=chance_percent)


def kindle_room_roll(
    room: ObjectDB | None,  # noqa: OBJECTDB_PARAM - a room is any object holding others
    result: CheckResult,
) -> None:
    """``kindle_roll_spectacle`` for a line told to a room that no row holds (#5618).

    An ephemeral scene stores no line, so nothing records the roll; those who saw it are
    still kindled, and only the ``Kindling`` rows are written.
    """
    kindle_roll_spectacle(partial(sheets_in_room, room), result)


def kindle_cast_spectacle(
    noticed: Callable[[], list[CharacterSheet]],
    result: CheckResult | None,
    *,
    was_mishap: bool,
) -> None:
    """The spectacle a resolved cast made, told to those who noticed the cast (#5618).

    ``noticed`` is called only when there is something to tell: an extreme botch, a critical
    success, or magic that got away from its caster. Two of these at once are one moment, so
    each resonance takes its strongest row and is written once.
    """
    spectacle = None if result is None else spectacle_of_roll(result)
    happened = {} if spectacle is None else dict([spectacle])
    if was_mishap:
        happened[Situation.MAGIC_GOT_AWAY] = None
    if happened:
        _kindle(noticed(), happened)
