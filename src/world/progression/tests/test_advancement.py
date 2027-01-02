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

        session, officiant, inductee, character_class = _build_durance_session(
            officiant_level=10, inductee_level=2, testament="I have earned this."
        )
        unlock = ClassLevelUnlock.objects.create(character_class=character_class, target_level=3)
        _purchase_unlock(inductee, unlock)
        room_profile = RoomProfileFactory(is_public=False)
        for sheet in (officiant, inductee):
            sheet.character.location = room_profile.objectdb
        SceneFactory(location=room_profile, is_active=True, privacy_mode=ScenePrivacyMode.EPHEMERAL)

        with mock.patch(_CHECK_PATH, return_value=(True, [])):
            (receipt,) = advance_class_level_via_session(session=session)

        assert receipt.scene is not None
        assert receipt.declaration_interaction is None
        assert not Interaction.objects.filter(content__startswith="I have earned this.").exists()


class LegendRequirementWiredIntoUnlockCheckTests(TestCase):
    """`check_requirements_for_unlock` must actually enforce `LegendRequirement`.

    Regression guard: `LegendRequirement` was omitted from the requirement_types list in
    `check_requirements_for_unlock`, so the legend gate was silently bypassed (only the
    PG matview integration test caught it). This runs on the SQLite fast tier by mocking
    the PG-only legend total, so the wiring can't regress without PG.
    """

    def _make_unlock_with_legend_req(self):
        from world.progression.models import ClassLevelUnlock, LegendRequirement

        cc = CharacterClassFactory()
        unlock = ClassLevelUnlock.objects.create(character_class=cc, target_level=3)
        LegendRequirement.objects.create(
            class_level_unlock=unlock, minimum_legend=50, is_active=True
        )
        return unlock

    @staticmethod
    def _deed(sheet, *, value: int, station: int):
        """A LegendEntry on this sheet's primary persona at a given station."""
        from world.societies.models import LegendEntry, LegendSourceType

        source_type, _ = LegendSourceType.objects.get_or_create(name="Test Deeds")
        return LegendEntry.objects.create(
            persona=sheet.primary_persona,
            title="A deed",
            source_type=source_type,
            base_value=value,
            earned_at_level=station,
        )

    def test_legend_requirement_blocks_when_banded_total_below_minimum(self) -> None:
        from world.progression.services.spends import check_requirements_for_unlock

        sheet = CharacterSheetFactory()
        unlock = self._make_unlock_with_legend_req()  # target_level 3, offset 1 -> band >= 2
        self._deed(sheet, value=10, station=2)
        met, failed = check_requirements_for_unlock(sheet.character, unlock)
        assert met is False
        assert failed

    def test_legend_requirement_passes_on_banded_deeds(self) -> None:
        from world.progression.services.spends import check_requirements_for_unlock

        sheet = CharacterSheetFactory()
        unlock = self._make_unlock_with_legend_req()
        # station 3 -> counted, and multiplied by station on read: 30 * 3 = 90 >= 50.
        self._deed(sheet, value=30, station=3)
        met, failed = check_requirements_for_unlock(sheet.character, unlock)
        assert met is True
        assert failed == []

    def test_station_zero_never_qualifies_however_large(self) -> None:
        """Safe play cannot advance you, at any level, at any value.

        Station 0 marks a deed won outside a perilous stakes contract — a
        masterwork, a feast, a lockpick. Real Legend for fame and spread;
        qualifies nothing.
        """
        from world.progression.services.spends import check_requirements_for_unlock

        sheet = CharacterSheetFactory()
        unlock = self._make_unlock_with_legend_req()
        self._deed(sheet, value=1_000_000, station=0)
        met, failed = check_requirements_for_unlock(sheet.character, unlock)
        assert met is False
        assert failed
