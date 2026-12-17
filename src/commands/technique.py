"""Telnet ``gm technique`` command, the staff technique-authoring workbench (#1496).

Staff-locked (``cmd:perm(Builder)``) namespace that drives the draft, set, payloads, price,
author flow. Every sub-verb reads its line through a form and reaches an action in
``actions/definitions/gm_technique.py`` over the draft services in
``world.magic.services.technique_draft`` (#5350); ``author`` runs ``AuthorTechniqueAction``.
"""

from __future__ import annotations

from actions.definitions.gm_technique import (
    TechniqueDraftAuthorAction,
    TechniqueDraftConditionAddAction,
    TechniqueDraftConditionRemoveAction,
    TechniqueDraftDamageAddAction,
    TechniqueDraftDamageRemoveAction,
    TechniqueDraftDiscardAction,
    TechniqueDraftDispelAddAction,
    TechniqueDraftDispelRemoveAction,
    TechniqueDraftGrantAddAction,
    TechniqueDraftGrantRemoveAction,
    TechniqueDraftPriceAction,
    TechniqueDraftRestrictAddAction,
    TechniqueDraftRestrictRemoveAction,
    TechniqueDraftSetAction,
    TechniqueDraftShowAction,
    TechniqueDraftStartAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form

_RESTRICT = "restrict"
_GRANT = "grant"
_DAMAGE = "damage"
_CONDITION = "condition"
_DISPEL = "dispel"


class CmdTechnique(ArxCommand):
    """Staff and GM technique authoring workbench.

    ``draft`` starts a draft, replacing yours. ``show`` prints it with its live price. ``set``
    gives it fields: ``name=`` and ``description=`` take words, ``gift=``, ``effect=`` and
    ``pool=`` a name or number, ``category=`` physical, social or mental, and ``tier=``,
    ``intensity=``, ``control=`` and ``anima=`` a whole number. ``restrict``, ``grant``,
    ``damage``, ``condition`` and ``dispel`` add or remove the draft's payload rows; a row is
    removed by the number ``show`` and the add line printed. ``price`` is a dry-run budget
    check, ``author`` makes the technique by the staff path and ``discard`` drops the draft.
    """

    key = "gm technique"
    locks = "cmd:perm(Builder)"
    help_category = "Staff"
    forms = (
        Form("<name>", TechniqueDraftStartAction, sub_verb="draft"),
        Form("", TechniqueDraftShowAction, sub_verb="show"),
        Form(
            "[name=<name>] [description=<description>] [gift=<gift>] [effect=<effect>]"
            " [category=<category>] [tier=<tier>] [intensity=<intensity>] [control=<control>]"
            " [anima=<anima>] [pool=<pool>]",
            TechniqueDraftSetAction,
            sub_verb="set",
        ),
        Form("add <restriction>", TechniqueDraftRestrictAddAction, sub_verb=_RESTRICT),
        Form("remove <restriction>", TechniqueDraftRestrictRemoveAction, sub_verb=_RESTRICT),
        Form(
            "add capability=<capability> [base=<base>] [mult=<mult>]",
            TechniqueDraftGrantAddAction,
            sub_verb=_GRANT,
        ),
        Form("remove <row>", TechniqueDraftGrantRemoveAction, sub_verb=_GRANT),
        Form(
            "add type=<type> size=<size>",
            TechniqueDraftDamageAddAction,
            sub_verb=_DAMAGE,
        ),
        Form("remove <row>", TechniqueDraftDamageRemoveAction, sub_verb=_DAMAGE),
        Form(
            "add template=<template> [severity=<severity>] [duration=<duration>]",
            TechniqueDraftConditionAddAction,
            sub_verb=_CONDITION,
        ),
        Form("remove <row>", TechniqueDraftConditionRemoveAction, sub_verb=_CONDITION),
        Form(
            "add template=<template> [target=<target>] [minsl=<minsl>] [allstacks=<allstacks>]",
            TechniqueDraftDispelAddAction,
            sub_verb=_DISPEL,
        ),
        Form("remove <row>", TechniqueDraftDispelRemoveAction, sub_verb=_DISPEL),
        Form("", TechniqueDraftPriceAction, sub_verb="price"),
        Form("", TechniqueDraftAuthorAction, sub_verb="author"),
        Form("", TechniqueDraftDiscardAction, sub_verb="discard"),
    )
