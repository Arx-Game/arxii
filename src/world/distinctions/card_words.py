"""Staff saves of a card's name and description (#5654).

A card on a character creation page shows its distinction's name and description. Staff
reword them from the card itself or on the admin page. Both go through here, so the text
a save replaces is kept with the account that saved. The words of a card's effects belong
to their modifier targets (``world.mechanics.target_words``).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.db import transaction
from django.utils import timezone

from world.distinctions.models import Distinction, DistinctionEffect, DistinctionTextVersion
from world.distinctions.types import DistinctionTextField

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from evennia.accounts.models import AccountDB

    from world.contributors.models import ContentContributor
    from world.mechanics.models import ModifierTarget


@transaction.atomic
def save_card_words(
    distinction: Distinction,
    *,
    name: str,
    description: str,
    account: AccountDB | None,
    contributor: ContentContributor | None,
) -> Distinction:
    """Change a distinction's name and description, keeping what each replaced.

    Writes those two texts and nothing else: never the slug, a cost or a setting. A
    character creation page shows the new name at once (``DistinctionOffer.shown_name``).
    """
    new = {DistinctionTextField.NAME: name.strip(), DistinctionTextField.DESCRIPTION: description}
    changed = [field for field, text in new.items() if getattr(distinction, field) != text]
    if not changed:
        return distinction
    for field in changed:
        DistinctionTextVersion.keep(
            distinction.pk, field, getattr(distinction, field), saved_by=account
        )
        setattr(distinction, field, new[field])
    if contributor is not None:
        distinction.written_by = contributor
        distinction.written_on = timezone.now().date()
    distinction.save()
    return distinction


def restore_card_text(
    version: DistinctionTextVersion,
    *,
    account: AccountDB | None,
    contributor: ContentContributor | None,
) -> Distinction:
    """Put an earlier version of one text back. The text it replaces is kept too."""
    distinction = version.distinction
    texts = {field: getattr(distinction, field) for field in DistinctionTextField.values}
    texts[version.field] = version.text
    return save_card_words(distinction, account=account, contributor=contributor, **texts)


def current_card_names(entries: Iterable[Mapping[str, object]]) -> dict[int, str]:
    """Each picked card's name as it stands now, by the card's id (#5654).

    A draft's pick stores a copy of the card's name. A reader that prints a pick looks the
    name up here, so a card renamed after it was picked reads under its new name. One
    query for all the picks.
    """
    ids = [entry.get("distinction_id") for entry in entries]
    return dict(
        Distinction.objects.filter(pk__in=[pk for pk in ids if isinstance(pk, int)]).values_list(
            "pk", "name"
        )
    )


def card_effect_targets(
    distinction: Distinction, relations: tuple[str, ...]
) -> list[ModifierTarget]:
    """The modifier targets of a card's effects, in the order the card lists them, each once.

    ``relations`` are the target's relations the caller will read, selected here so the
    list costs one query.
    """
    effects = (
        DistinctionEffect.objects.filter(distinction=distinction)
        .select_related("target", *(f"target__{relation}" for relation in relations))
        .order_by("id")
    )
    targets: dict[int, ModifierTarget] = {}
    for effect in effects:
        targets.setdefault(effect.target_id, effect.target)
    return list(targets.values())
