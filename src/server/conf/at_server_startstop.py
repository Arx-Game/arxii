"""
Server startstop hooks

This module contains functions called by Evennia at various
points during its startup, reload and shutdown sequence. It
allows for customizing the server operation as desired.

This module must contain at least these global functions:

at_server_init()
at_server_start()
at_server_stop()
at_server_reload_start()
at_server_reload_stop()
at_server_cold_start()
at_server_cold_stop()

"""

import evennia
from evennia.utils import logger


def at_server_init():
    """
    This is called first as the server is starting up, regardless of how.
    """


def at_server_start():
    """
    This is called every time the server starts up, regardless of
    how it was shut down.
    """
    from evennia_extensions.account_setup import heal_bare_accounts
    from world.combat.services.encounter.pause import wait_for_the_players_of_old_pauses
    from world.game_clock.scripts import ensure_game_tick_script, ticked_five_minutes_apart
    from world.game_clock.tasks import register_all_tasks
    from world.narrative.ambient_triggers import resync_stale_species_triggers
    from world.scenes.round_services import wait_on_scenes_left_running

    # Accounts made by `createsuperuser` or pre-adapter signup skipped Evennia's
    # first-save setup and could log in but run no command (#3812). Healing
    # here means a deploy fixes every such row at once, with no shell access.
    heal_bare_accounts()
    register_all_tasks()
    # Before the tick is brought up to date: its old interval is what tells the first start.
    if ticked_five_minutes_apart():
        wait_for_the_players_of_old_pauses()
    ensure_game_tick_script()
    # Timers of the server that stopped are gone: a scene left in an empty room still ends.
    wait_on_scenes_left_running()
    # A room's species trigger stores its compiled filter. Rows stored before #5403 read a
    # masked character's real species, so a deploy rewrites them here.
    for report in resync_stale_species_triggers():
        logger.log_warn(report)


def at_server_stop():
    """
    This is called just before the server is shut down, regardless
    of it is for a reload, reset or shutdown.
    """


def at_server_reload_start():
    """
    This is called only when server starts back up after a reload.
    """


def at_server_reload_stop():
    """
    This is called only time the server stops before a reload.
    """


def at_server_cold_start():
    """
    This is called only when the server starts "cold", i.e. after a
    shutdown or a reset.
    """
    # The Portal's sessions come back next; see ``ServerSessionHandler.portal_sessions_sync``.
    evennia.SESSION_HANDLER.started_cold = True


def at_server_cold_stop():
    """
    This is called only when the server goes down due to a shutdown or
    reset.
    """
