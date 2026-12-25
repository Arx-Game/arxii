"""TextChoices for the clues app (#1144)."""

from django.db import models


class ClueTargetKind(models.TextChoices):
    """What a clue points at — selects the active per-kind target FK on ``Clue``.

    Extend for a new kind by adding the value here, a nullable FK on ``Clue``, and a
    ``DISCRIMINATOR_MAP`` entry. SCANDAL targets remain planned (#1143).
    """

    CODEX = "codex", "Codex Entry"
    MISSION = "mission", "Mission"
    RESCUE = "rescue", "Rescue (a held captive)"
    SECRET = "secret", "Character Secret"
    PERSONA_LINK = "persona_link", "Persona Link (mask piercing)"
    ITEM = "item", "Item (exact pointer)"


class ClueResolution(models.TextChoices):
    """How holding a clue becomes having its target.

    AUTOMATIC: the target is granted on acquisition (rescue clues, simple lore).
    RESEARCH:  the target is won through a collaborative research project (#1146).
    """

    AUTOMATIC = "automatic", "Automatic (granted on acquisition)"
    RESEARCH = "research", "Research project"


# The target kinds a finished research project pays out (``research.resolve_research``). A
# lead to any other kind cannot be researched, so ``search start`` neither lists nor takes it.
RESEARCHABLE_CLUE_TARGET_KINDS = frozenset(
    {ClueTargetKind.CODEX, ClueTargetKind.SECRET, ClueTargetKind.MISSION}
)


# The seeded CheckType the search action rolls (Perception + Investigation, #1145).
# A name reference into staff-editable check data, resolved at action time.
SEARCH_CHECK_TYPE_NAME = "Search"
