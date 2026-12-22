"""Staff saves of a modifier target's words for a player (#5654).

A target has two texts a player reads: its player words (the words on a card's effect line
and on a sheet's bonus) and its description (the text shown on hover). Staff reword them
from a card on the web or on the admin page. Both go through here, so the text a save
replaces is kept with the account that saved.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.db import transaction
from django.utils import timezone

from world.mechanics.constants import TargetTextField
from world.mechanics.models import ModifierTarget, ModifierTargetTextVersion

if TYPE_CHECKING:
    from evennia.accounts.models import AccountDB

    from world.contributors.models import ContentContributor


@transaction.atomic
def save_target_words(
    target: ModifierTarget,
    *,
    player_words: str,
    description: str | None = None,
    account: AccountDB | None,
    contributor: ContentContributor | None,
) -> ModifierTarget:
    """Change a target's player words and description, keeping what each replaced.

    Writes those two texts and nothing else. A blank ``player_words`` makes the target read
    as the words in code again (``world.mechanics.levers.target_words``). A ``description``
    of None leaves the description as it is.
    """
    new: dict[str, str] = {TargetTextField.PLAYER_WORDS: player_words.strip()}
    if description is not None:
        new[TargetTextField.DESCRIPTION] = description
    changed = [field for field, text in new.items() if getattr(target, field) != text]
    if not changed:
        return target
    for field in changed:
        ModifierTargetTextVersion.keep(target.pk, field, getattr(target, field), saved_by=account)
        setattr(target, field, new[field])
    if contributor is not None:
        target.written_by = contributor
        target.written_on = timezone.now().date()
    target.save()
    return target


def restore_target_text(
    version: ModifierTargetTextVersion,
    *,
    account: AccountDB | None,
    contributor: ContentContributor | None,
) -> ModifierTarget:
    """Put an earlier version of one text back. The text it replaces is kept too."""
    target = version.target
    texts = {field: getattr(target, field) for field in TargetTextField.values}
    texts[version.field] = version.text
    return save_target_words(target, account=account, contributor=contributor, **texts)
