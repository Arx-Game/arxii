"""Enhancement query functions for the action system."""

from __future__ import annotations

from typing import TYPE_CHECKING

from actions.models import ActionEnhancement

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB


def get_involuntary_enhancements(
    action_key: str,
    actor: ObjectDB,
) -> list[ActionEnhancement]:
    """Return involuntary enhancements that apply to this actor for the given action.

    Reads all involuntary ActionEnhancements matching the action key, then
    filters to those whose source confirms applicability via
    ``should_apply_enhancement(actor, enhancement)``.
    """
    # The whole authored table, loaded once and kept in the identity map: a row saved or
    # deleted later is seen at once, so a repeat action reads nothing (#5403).
    enhancements = sorted(
        (
            row
            for row in ActionEnhancement.objects.cached_all("distinction", "condition", "technique")
            if row.base_action_key == action_key and row.is_involuntary
        ),
        key=lambda row: row.pk,
    )

    results = []
    for enh in enhancements:
        source = enh.source
        if (
            source
            and hasattr(source, "should_apply_enhancement")
            and source.should_apply_enhancement(actor, enh)
        ):
            results.append(enh)
    return results
