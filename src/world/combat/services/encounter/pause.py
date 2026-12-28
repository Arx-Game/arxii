"""Pausing a fight, and letting it go on when a lost connection is back (#1899, #5770).

A paused fight resolves no round, on any pace (``resolve_round``).
``paused_for_absence`` says whose pause it is: set, the fight waits for a player who lost the
connection and goes on by itself; clear, a GM paused it and a GM ends it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from world.combat.constants import OpponentStatus, ParticipantStatus
from world.combat.models import CombatEncounter, CombatOpponent, CombatParticipant
from world.combat.services.encounter.state_ping import (
    notify_encounter_changed_on_commit,
    watchers_of,
)
from world.roster.services.activity import story_npc_sheet_ids
from world.roster.services.npc_lending import current_player_of
from world.roster.services.presence import pause_line, players_away

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet

THE_FIGHT = "fight"


class FightPausedError(ValueError):
    """A paused fight resolves no round. ``user_message`` is what a GM reads."""

    user_message = "The fight is paused."


FIGHT_GOES_ON = "The fight goes on."


def _away_from(encounter: CombatEncounter) -> dict[int, list[CharacterSheet]]:
    seats = (
        CombatParticipant.objects.filter(encounter=encounter, status=ParticipantStatus.ACTIVE)
        .select_related("character_sheet__character")
        .order_by("pk")
    )
    return players_away([*(seat.character_sheet for seat in seats), *_npc_foes(encounter)])


def _npc_foes(encounter: CombatEncounter) -> list[CharacterSheet]:
    """The story NPCs fought against here, whom a player may be playing (#6006).

    A duelist's body is an opponent too, and is left out: its seat already counts.
    """
    foes = (
        encounter.opponents.filter(status=OpponentStatus.ACTIVE, persona__isnull=False)
        .select_related("persona__character_sheet__character")
        .order_by("pk")
    )
    sheets = {foe.persona.character_sheet_id: foe.persona.character_sheet for foe in foes}
    if not sheets:
        return []
    story_npcs = story_npc_sheet_ids(sheets)
    return [sheet for pk, sheet in sheets.items() if pk in story_npcs]


def waiting_for(encounter: CombatEncounter) -> list[str]:
    """The names of the fighters a paused fight waits for; none for a GM's own pause."""
    if not (encounter.is_paused and encounter.paused_for_absence):
        return []
    from world.scenes.services import persona_names_for_sheets  # noqa: PLC0415

    sheets = [sheet.pk for away in _away_from(encounter).values() for sheet in away]
    names = persona_names_for_sheets(sheets)
    return [names[pk] for pk in sheets if pk in names]


def pause_status_line(encounter: CombatEncounter) -> str:
    """What telnet reads of the pause; empty while the fight is not paused."""
    return pause_line(THE_FIGHT, waiting_for(encounter)) if encounter.is_paused else ""


def _announce(encounter: CombatEncounter) -> None:
    """The web pages read the fight again, and telnet clients read a line."""
    from world.scenes.interaction_services import send_text_to_non_web  # noqa: PLC0415

    notify_encounter_changed_on_commit(encounter)
    line = pause_status_line(encounter) or FIGHT_GOES_ON

    def tell() -> None:
        for watcher in watchers_of(encounter):
            send_text_to_non_web(watcher, line)

    transaction.on_commit(tell)


def _pause(encounter: CombatEncounter, *, for_absence: bool) -> None:
    encounter.is_paused = True
    encounter.paused_for_absence = for_absence
    encounter.save(update_fields=["is_paused", "paused_for_absence"])
    _announce(encounter)


def _resume(encounter: CombatEncounter) -> None:
    """End the pause. After one for a lost connection the round's timer starts again."""
    fields = ["is_paused", "paused_for_absence"]
    if encounter.paused_for_absence:
        # Not ``round_started_at``: one Break Free a round, and what is new in it, go by that.
        encounter.timer_restarted_at = timezone.now()
        fields.append("timer_restarted_at")
    encounter.is_paused = False
    encounter.paused_for_absence = False
    encounter.save(update_fields=fields)
    _announce(encounter)
    # On Ready pace everybody may have chosen before the pause or during it.
    from world.combat.services.encounter.readiness import ask_on_commit  # noqa: PLC0415

    ask_on_commit(encounter)


def toggle_pause(encounter: CombatEncounter) -> None:
    """A GM pauses the fight, or ends whatever pause it is in."""
    if encounter.is_paused:
        _resume(encounter)
    else:
        _pause(encounter, for_absence=False)


def go_on_if_everyone_is_back(encounter: CombatEncounter) -> None:
    """Resume a fight that waited for somebody, once nobody who is still in it is away.

    Asked when a player arrives and when a fighter is taken out of the fight. The timer sweep
    asks too, for what no hook tells: a character whose player gave them up, or who fell. A
    GM's own pause is left alone.
    """
    if encounter.is_paused and encounter.paused_for_absence and not _away_from(encounter):
        _resume(encounter)


def wait_for_the_players_of_old_pauses() -> None:
    """Let the fights that an older release paused go on once their players are back.

    Before #5770 a lost connection paused a fight and kept no reason, and that server also paused
    every open fight as it stopped for the deploy. Read as a GM's pause, those would wait for
    ever, some with no GM to end them. A GM's own pause from that release cannot be told apart
    and waits for the players too. Runs once, from ``at_server_start``: a migration would come
    too early, since the old server is still running then.
    """
    for encounter in CombatEncounter.objects.filter(
        is_paused=True, paused_for_absence=False, completed_at__isnull=True
    ):
        encounter.paused_for_absence = True
        encounter.save(update_fields=["paused_for_absence"])


def settle_fight_pause(character_sheet: CharacterSheet, *, leaving: bool = False) -> None:
    """A connection to ``character_sheet`` was lost for good, or came back.

    Runs from the character's last unpuppet and first puppet hooks. Only somebody leaving
    starts a pause: an arrival never does, so a GM who let the fight go on without an absent
    player is not overruled when a third one reconnects.
    """
    seats = CombatParticipant.objects.filter(
        character_sheet=character_sheet, status=ParticipantStatus.ACTIVE
    )
    foes = CombatOpponent.objects.filter(
        persona__character_sheet=character_sheet, status=OpponentStatus.ACTIVE
    )
    encounters = CombatEncounter.objects.filter(
        Q(pk__in=seats.values("encounter_id")) | Q(pk__in=foes.values("encounter_id")),
        completed_at__isnull=True,
    )
    for encounter in encounters:
        if not leaving:
            was_waiting = encounter.paused_for_absence
            go_on_if_everyone_is_back(encounter)
            if was_waiting and encounter.is_paused:
                _announce(encounter)  # one is back, and the fight waits for another
            continue
        if encounter.is_paused and not encounter.paused_for_absence:
            continue
        player = current_player_of(character_sheet)
        if player is not None and player.pk in _away_from(encounter):
            _pause(encounter, for_absence=True)
