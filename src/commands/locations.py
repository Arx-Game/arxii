"""Telnet ``room`` command family: the room editor (#1470) + Room Builder (#670).

One namespace command (key ``room``, aliases ``build`` + the legacy ``manageroom``) reads the
line through forms and runs the matching action, the same seam the web action-dispatch uses.
Permissions are per-operation by *relationship* (owner structural / tenant redescribe), gated
in the actions and services; no business logic lives here.
"""

from __future__ import annotations

from actions.definitions.apartments import RestoreRoomTemplateAction
from actions.definitions.locations import (
    AssignRoomKeyAction,
    AssignRoomTenantAction,
    AssignRoomTrusteeAction,
    CommissionDecorationAction,
    DescribeRoomAction,
    DigRoomAction,
    DropRoomAction,
    EvictFromRoomAction,
    LinkRoomsAction,
    PlaceFixtureAction,
    PrepareBuildingAction,
    RefurbishBuildingAction,
    RemoveFixtureAction,
    RenameExitAction,
    RenameRoomAction,
    ResizeRoomAction,
    RoomEditAction,
    RoomMapAction,
    SetBuildingStyleAction,
    SetPrimaryHomeAction,
    SetRoomListingAction,
    SettleBuildingArrearsAction,
    StartBuildingRenovationAction,
    StartExtensionAction,
    TagRoomResonanceAction,
    ToggleUltraUpkeepAction,
    UnlinkRoomsAction,
    UntagRoomResonanceAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdRoom(ArxCommand):
    """Shape and manage rooms: dig, describe, resize, connect, and call one home.

    An owner can change how rooms are built. A tenant can
    change the description of the room they live in. A room, exit, size, style,
    fixture, template or character is found by its name (or the start of it).

    Switches: dig, name, desc, public, size, drop, addexit, removeexit, renameexit, map,
    home, restore, tenant, key, trustee, evict, extend, decorate, style, fixture, removefixture,
    renovate, settle, refurbish, prepare, ultraupkeep, aura. `drop`, `settle`, `refurbish`
    and `prepare` do nothing but show the cost until you add the `/confirm` switch
    (`room/drop/confirm`). `room/aura clear <resonance>` takes an aura off.
    """

    key = "room"
    takes_switches = True
    aliases = ("build", "manageroom")
    locks = "cmd:all()"
    help_category = "Building"
    action = RoomEditAction()
    forms = (
        Form("<direction>=<name> [like=<like>] [size=<size>]", DigRoomAction, sub_verb="dig"),
        Form("<name>", RenameRoomAction, sub_verb="name"),
        Form("<description>", DescribeRoomAction, sub_verb="desc"),
        Form("<description>", DescribeRoomAction, sub_verb="description"),
        Form("<listing>", SetRoomListingAction, sub_verb="public"),
        Form("<size>", ResizeRoomAction, sub_verb="size"),
        Form("", DropRoomAction, sub_verb="drop"),
        Form(
            "<to> [there=<there>] [back=<back>]",
            LinkRoomsAction,
            sub_verb="addexit",
        ),
        Form("<exit>", UnlinkRoomsAction, sub_verb="removeexit"),
        Form("<exit>=<name>", RenameExitAction, sub_verb="renameexit"),
        Form("", RoomMapAction, sub_verb="map"),
        Form("", SetPrimaryHomeAction, sub_verb="home"),
        Form("", RestoreRoomTemplateAction, sub_verb="restore"),
        Form("<tenant>", AssignRoomTenantAction, sub_verb="tenant"),
        Form("<tenant>", AssignRoomKeyAction, sub_verb="key"),
        Form("<tenant>", AssignRoomTrusteeAction, sub_verb="trustee"),
        Form("<person>", EvictFromRoomAction, sub_verb="evict"),
        Form("<units>", StartExtensionAction, sub_verb="extend"),
        Form("<template>", CommissionDecorationAction, sub_verb="decorate"),
        Form("<style>", SetBuildingStyleAction, sub_verb="style"),
        Form("<kind>", PlaceFixtureAction, sub_verb="fixture"),
        Form("<kind>", RemoveFixtureAction, sub_verb="removefixture"),
        Form("<target_kind>", StartBuildingRenovationAction, sub_verb="renovate"),
        Form("", SettleBuildingArrearsAction, sub_verb="settle"),
        Form("", RefurbishBuildingAction, sub_verb="refurbish"),
        Form("", PrepareBuildingAction, sub_verb="prepare"),
        Form("", ToggleUltraUpkeepAction, sub_verb="ultraupkeep"),
        Form("clear <resonance>", UntagRoomResonanceAction, sub_verb="aura"),
        Form("<resonance>", TagRoomResonanceAction, sub_verb="aura"),
    )


# Back-compat import target: older cmdset registrations referenced CmdManageRoom.
CmdManageRoom = CmdRoom
