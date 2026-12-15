"""Craft telnet command: the ``craft <subverb>`` namespace (#1866).

Routes ``facet``/``removefacet``/``style``/``quote``/``create``/``cut`` through the crafting
Actions (``actions/definitions/crafting.py``), the same seam the web ItemFacetViewSet and
ItemStyleCraftViewSet use. No business logic here: each sub-verb is one form of the command.
"""

from __future__ import annotations

import re

from actions.definitions.crafting import (
    AttachFacetAction,
    AttachStyleAction,
    CraftQuoteAction,
    CreateItemAction,
    CutGemAction,
    DetachFacetAction,
)
from commands.command import ArxCommand
from commands.exceptions import CommandError
from commands.syntax.forms import Form

_CREATE_WORD = "create"


class CmdCraft(ArxCommand):  # noqa: COMMAND_FORMS - waits for named text (#5350)
    """Attach a facet or style to an item you're holding, or detach a facet.

    ``craft create`` makes a new piece from a template and reads its line as it always has:

        craft create <template>=<name>, <description> [for=<persona>] [from=<item id>]
    """

    key = "craft"
    locks = "cmd:all()"
    forms = (
        Form("<facet> on <item_instance>", AttachFacetAction, sub_verb="facet"),
        Form("<item_facet>", DetachFacetAction, sub_verb="removefacet"),
        Form("<style> on <item_instance>", AttachStyleAction, sub_verb="style"),
        Form(
            "[facet=<facet>] [style=<style>] [item=<item_instance>]",
            CraftQuoteAction,
            sub_verb="quote",
        ),
        Form("<item_instance>", CutGemAction, sub_verb="cut"),
    )

    def _execute(self) -> None:
        words = (self.args or "").strip().split(maxsplit=1)
        if words and words[0].lower() == _CREATE_WORD:
            self._create(words[1] if len(words) > 1 else "")
            return
        super()._execute()

    def _create(self, rest: str) -> None:
        """``craft create``: the template, then ``=<name>, <description>``, with ``for=`` and
        ``from=`` anywhere. Named free text is not yet something a form can read."""
        from world.items.models import ItemInstance, ItemTemplate  # noqa: PLC0415
        from world.scenes.known_faces import faces_named  # noqa: PLC0415

        dedicate_to = None
        worked_from = None
        made_for = re.search(r'\bfor=("[^"]+"|\S+)', rest)
        if made_for:
            rest = rest.replace(made_for.group(0), "").strip()
            persona_name = made_for.group(1).strip('"')
            dedicate_to = next(iter(faces_named(persona_name)), None)
            if dedicate_to is None:
                msg = f"No one called '{persona_name}'."
                raise CommandError(msg)
        from_item = re.search(r"\bfrom=(\d+)", rest)
        if from_item:
            rest = rest.replace(from_item.group(0), "").strip()
            worked_from = ItemInstance.objects.filter(pk=int(from_item.group(1))).first()
            if worked_from is None:
                msg = "No such item to work in."
                raise CommandError(msg)
        name_part, _, after = rest.partition("=")
        custom_name, _, custom_description = after.partition(",")
        template = ItemTemplate.objects.filter(
            name__iexact=name_part.strip(), is_active=True
        ).first()
        if template is None:
            msg = f"No craftable template called '{name_part.strip()}'."
            raise CommandError(msg)
        result = CreateItemAction().run(
            actor=self.caller,
            output_template=template,
            custom_name=custom_name.strip(),
            custom_description=custom_description.strip(),
            dedicate_to=dedicate_to,
            worked_from=worked_from,
        )
        if result.message:
            self.msg(result.message)
