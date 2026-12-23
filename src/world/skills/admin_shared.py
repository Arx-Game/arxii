"""Skill admin pieces the Skill, Trait and Combat style admin pages use (#4820, #5008, #5669).

Here rather than in any of those admin modules, so none imports another's (the
``world/societies/admin_inlines.py`` precedent). Nothing here registers an admin.
"""

from django import forms
from django.contrib import messages
from django.http import HttpRequest

from world.mechanics.services import ensure_skill_target, rename_skill_target
from world.traits.models import Trait


def name_before_save(form: forms.ModelForm) -> str:
    """The name the page showed before staff edited it; blank on an add page.

    Read from the form, because the row itself already holds the posted name.
    """
    return form.initial.get("name") or ""


def update_skill_target(request: HttpRequest, skill: Trait, *, old_name: str) -> None:
    """Make sure a modifier target points at ``skill`` and has its name (#4820, #5669).

    A skill rolls a distinction's bonus only through a stat-category ``ModifierTarget``
    whose ``target_trait`` is the skill; without one a pasted ``+10 <skill>`` is refused.
    Staff are warned when the row cannot be made or renamed. An explicit call, not a signal
    (ADR-0009).
    """
    if ensure_skill_target(skill) is None:
        messages.warning(
            request,
            f"No modifier target was made for {skill.name}: another category already "
            "has a target of that name. Retarget that row to this skill on the "
            "Modifier targets admin.",
        )
        return
    unrenamed = rename_skill_target(skill, old_name)
    if unrenamed is not None:
        messages.warning(
            request,
            f"The modifier target of {skill.name} is still called {unrenamed.name}: another "
            "target already has the new name. Rename one of them on the Modifier targets admin.",
        )


def rename_style_skill(request: HttpRequest, style_name: str, skill: Trait, old_name: str) -> None:
    """Give a renamed fighting style's skill the style's new name (#5669).

    A style and its skill share a name. A skill staff named themselves is left alone.
    """
    if skill.name != old_name or style_name == old_name:
        return
    if Trait.objects.filter(name__iexact=style_name).exclude(pk=skill.pk).exists():
        messages.warning(
            request,
            f"The skill of {style_name} is still called {old_name}: another trait already has "
            "the new name. Rename the skill on the Skills admin.",
        )
        return
    skill.name = style_name
    skill.save()
    update_skill_target(request, skill, old_name=old_name)
