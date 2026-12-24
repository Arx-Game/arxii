"""The Durance rite in an ephemeral scene (#5373).

The rite itself is ``integration_tests/test_walking_the_durance_journeys`` and who may lead it is
``integration_tests/fuzz/test_durance_path_properties``.
"""

from unittest import mock

from django.test import TestCase, tag

from world.character_sheets.factories import CharacterSheetFactory
from world.classes.factories import (
    CharacterClassFactory,
    CharacterClassLevelFactory,
    PathFactory,
)
from world.classes.models import PathStage
from world.magic.factories import RitualFactory
from world.progression.models import CharacterUnlock
from world.progression.services.advancement import (
    advance_class_level_via_session,
)

# The service imports check_requirements_for_unlock lazily from spends (deferred to
# avoid the progression↔magic import cycle), so patch it at its source module.
_CHECK_PATH = "world.progression.services.spends.check_requirements_for_unlock"


# ---------------------------------------------------------------------------
# Durance: shared fixture helpers
# ---------------------------------------------------------------------------


def _wire_path(sheet, path) -> None:
    """Record ``path`` as the character's current path via CharacterPathHistory."""
    from world.progression.models import CharacterPathHistory

    CharacterPathHistory.objects.create(character=sheet, path=path)


def _purchase_unlock(sheet, unlock) -> None:
    """Record the XP-unlock purchase gate as satisfied for ``sheet`` (#2116)."""
    CharacterUnlock.objects.create(
        character=sheet,
        character_class=unlock.character_class,
        target_level=unlock.target_level,
    )


def _build_durance_session(  # noqa: PLR0913
    *,
    officiant_level: int,
    inductee_level: int,
    character_class=None,
    officiant_path=None,
    inductee_path=None,
    testament: str = "",
):
    """Build a Durance RitualSession: initiator = officiant, one ACCEPTED inductee.

    Returns (session, officiant_sheet, inductee_sheet, character_class).
    """
    from world.magic.constants import ParticipantState
    from world.magic.factories import (
        RitualSessionFactory,
        RitualSessionParticipantFactory,
    )

    character_class = character_class or CharacterClassFactory()
    officiant = CharacterSheetFactory()
    inductee = CharacterSheetFactory()
    CharacterClassLevelFactory(
        character=officiant,
        character_class=CharacterClassFactory(),
        level=officiant_level,
        is_primary=True,
    )
    CharacterClassLevelFactory(
        character=inductee,
        character_class=character_class,
        level=inductee_level,
        is_primary=True,
    )
    # Same-path lineage by default: both on the same path.
    shared_path = PathFactory(stage=PathStage.PROSPECT)
    _wire_path(officiant, officiant_path or shared_path)
    _wire_path(inductee, inductee_path or shared_path)

    ritual = RitualFactory(
        service_function_path=(
            "world.progression.services.advancement.advance_class_level_via_session"
        )
    )
    session = RitualSessionFactory(ritual=ritual, initiator=officiant)
    RitualSessionParticipantFactory(
        session=session,
        character_sheet=officiant,
        state=ParticipantState.ACCEPTED,
    )
    RitualSessionParticipantFactory(
        session=session,
        character_sheet=inductee,
        state=ParticipantState.ACCEPTED,
        participant_kwargs={"testament": testament} if testament else {},
    )
    return session, officiant, inductee, character_class


@tag("regression")
class AdvanceViaSessionEphemeralSceneTests(TestCase):
    """An ephemeral scene stores no testament row, so the receipt names none."""

    def test_the_receipt_names_no_declaration_row(self) -> None:
        """Regression for #5373."""
        from evennia_extensions.factories import RoomProfileFactory
        from world.progression.models import ClassLevelUnlock
        from world.scenes.constants import ScenePrivacyMode
        from world.scenes.factories import SceneFactory
        from world.scenes.models import Interaction

        session, _officiant, inductee, character_class = _build_durance_session(
            officiant_level=10, inductee_level=2, testament="I have earned this."
        )
        unlock = ClassLevelUnlock.objects.create(character_class=character_class, target_level=3)
        _purchase_unlock(inductee, unlock)
        room_profile = RoomProfileFactory(is_public=False)
        inductee.character.location = room_profile.objectdb
        SceneFactory(location=room_profile, is_active=True, privacy_mode=ScenePrivacyMode.EPHEMERAL)

        with mock.patch(_CHECK_PATH, return_value=(True, [])):
            (receipt,) = advance_class_level_via_session(session=session)

        assert receipt.scene is not None
        assert receipt.declaration_interaction is None
        assert not Interaction.objects.filter(content__startswith="I have earned this.").exists()
