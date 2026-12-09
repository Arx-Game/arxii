"""Telnet soul-tether journey E2E (#1343).

Full PC-to-PC bond lifecycle driven by telnet commands — no HTTP client.
Proves CmdTether and CmdSineater converge on the same service seam as the
8 web APIViews.

Journey:
  1. Sinner runs ``tether burden Sineater resonance=...``, the Sineater joins the ritual
     session and the Sinner fires it
     → CharacterRelationship.is_soul_tether=True + RELATIONSHIP_CAPSTONE Thread created
  2. Stage-advance offer seeded directly → Sineater runs ``sineater brace Sinner sins=2``
     → PendingStageAdvanceOffer row deleted, Strain added
  3. Sinner at corruption stage 3 → Sineater runs ``sineater rescue Sinner``
     → RescueOutcome returned, Sineater msg sent
  4. Sinner runs ``tether dissolve Sineater``
     → is_soul_tether=False

Sineating itself is a pose (``pose/entreat``, ``pose/sineat``); its journeys are in
``integration_tests/test_sineating_journeys.py``.

``perform_check`` and ``emit_event`` are patched — same boundary as
``test_soul_tether_flow.py`` — so the test is reproducible without a running Twisted
reactor. Both characters stand in one room that holds an active scene.

Tagged ``@tag("postgres")`` because step 5's rescue calls ``apply_condition``
which uses ``DISTINCT ON`` (unsupported on SQLite).
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from unittest.mock import MagicMock, patch

from django.test import TestCase, override_settings, tag
from django.utils import timezone

from commands.ritual import CmdRitual
from commands.social.soul_tether import CmdSineater, CmdTether
from evennia_extensions.factories import ObjectDBFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.magic.constants import SoulTetherRole, TargetKind
from world.magic.factories import (
    AffinityFactory,
    CharacterAuraFactory,
    CharacterResonanceFactory,
    CharacterThreadWeavingUnlockFactory,
    ResonanceFactory,
    ThreadWeavingUnlockFactory,
    ensure_canonical_affinities,
    wire_soul_tether_content,
    with_corruption_at_stage,
)
from world.magic.models import Thread
from world.magic.models.sessions import RitualSession
from world.magic.models.soul_tether import PendingStageAdvanceOffer
from world.relationships.factories import CharacterRelationshipFactory, RelationshipTypeFactory
from world.relationships.models import CharacterRelationship
from world.scenes.factories import SceneFactory

_PERFORM_CHECK_PATH = "world.checks.services.perform_check"
_EMIT_EVENT_PATH = "world.magic.services.soul_tether.emit_event"


# ---------------------------------------------------------------------------
# Test helpers
# ---------------------------------------------------------------------------


def _set_aura_split(sheet: object, *, celestial: str, primal: str, abyssal: str) -> None:
    from world.magic.models import CharacterAura
    from world.magic.services.aura import set_aura_shares
    from world.magic.types import AffinityShare

    char = sheet.character  # type: ignore[union-attr]
    aura = CharacterAura.objects.filter(character=char.sheet_data).first()
    if aura is None:
        CharacterAuraFactory(
            character=char.sheet_data,
            celestial=Decimal(celestial),
            primal=Decimal(primal),
            abyssal=Decimal(abyssal),
        )
        return
    rows = ensure_canonical_affinities()
    set_aura_shares(
        aura,
        [
            AffinityShare(affinity=row, percent=Decimal(percent))
            for row, percent in zip(rows, (celestial, primal, abyssal), strict=True)
        ],
    )


def _set_abyssal_primary(sheet: object) -> None:
    _set_aura_split(sheet, celestial="10.00", primal="10.00", abyssal="80.00")


def _set_primal_primary(sheet: object) -> None:
    _set_aura_split(sheet, celestial="10.00", primal="80.00", abyssal="10.00")


def _grant_track_unlock(sheet: object, track: object) -> object:
    unlock = ThreadWeavingUnlockFactory(
        target_kind=TargetKind.RELATIONSHIP_TRACK,
        unlock_type=track,
        unlock_trait=None,
    )
    return CharacterThreadWeavingUnlockFactory(character=sheet, unlock=unlock)


def _mock_check_result(success_level: int = 2) -> MagicMock:
    from world.traits.factories import CheckOutcomeFactory

    outcome = CheckOutcomeFactory(
        name=f"JourneyOutcome_{success_level}_{id(object())}",
        success_level=success_level,
    )
    result = MagicMock()
    result.outcome = outcome
    result.success_level = success_level
    return result


# ---------------------------------------------------------------------------
# Test class
# ---------------------------------------------------------------------------


@tag("postgres")
@override_settings(SEED_SAMPLE_CONTENT=True)
class SoulTetherJourneyTests(TestCase):
    """Full bond lifecycle via telnet commands: burden→brace→rescue→dissolve."""

    def setUp(self) -> None:
        # DbHolder trap: build all Evennia ObjectDB fixtures in setUp (not setUpTestData).
        wire_soul_tether_content()

        self.room = ObjectDBFactory(
            db_key="TetherJourneyRoom",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        self.sinner_char = ObjectDBFactory(
            db_key="Sinner",
            db_typeclass_path="typeclasses.characters.Character",
            location=self.room,
        )
        self.sineater_char = ObjectDBFactory(
            db_key="Sineater",
            db_typeclass_path="typeclasses.characters.Character",
            location=self.room,
        )
        self.sinner_sheet = CharacterSheetFactory(character=self.sinner_char)
        self.sineater_sheet = CharacterSheetFactory(character=self.sineater_char)

        _set_abyssal_primary(self.sinner_sheet)
        _set_primal_primary(self.sineater_sheet)

        abyssal_affinity = AffinityFactory(name="Abyssal")
        self.resonance = ResonanceFactory(affinity=abyssal_affinity)
        # Sinner needs a CharacterResonance row for request_sineating validation.
        CharacterResonanceFactory(character_sheet=self.sinner_sheet, resonance=self.resonance)

        track = RelationshipTypeFactory()
        _grant_track_unlock(self.sinner_sheet, track)

        # Both directional relationship rows must pre-exist before formation.
        CharacterRelationshipFactory(
            source=self.sinner_sheet,
            target=self.sineater_sheet,
        )
        CharacterRelationshipFactory(
            source=self.sineater_sheet,
            target=self.sinner_sheet,
        )

        self.scene = SceneFactory(is_active=True, room=self.room)
        if hasattr(self.room, "_active_scene_cache"):
            del self.room._active_scene_cache

        # Both characters stand in self.room, which now has an active scene, so the real
        # presence check (shared_active_scene) finds it.

        # Patch perform_check — no real check infrastructure needed for rescue.
        check_patcher = patch(_PERFORM_CHECK_PATH, return_value=_mock_check_result(2))
        check_patcher.start()
        self.addCleanup(check_patcher.stop)

        # Patch emit_event — suppress the reactive pipeline (redirect/stage-advance).
        emit_patcher = patch(_EMIT_EVENT_PATH)
        emit_patcher.start()
        self.addCleanup(emit_patcher.stop)

    def _run(self, cmd_cls: type, caller: object, args: str = "") -> object:
        cmd = cmd_cls()
        cmd.caller = caller
        cmd.args = args
        cmd.raw_string = f"{cmd_cls.key} {args}".strip()
        caller.msg = MagicMock()

        def _search(name: str, **_: object) -> list[object]:
            # The quiet search `search_or_raise` makes returns a list of matches.
            if name == self.sinner_char.db_key:
                return [self.sinner_char]
            if name == self.sineater_char.db_key:
                return [self.sineater_char]
            return []

        caller.search = MagicMock(side_effect=_search)
        cmd.func()
        return cmd

    # ------------------------------------------------------------------
    # Happy-path lifecycle
    # ------------------------------------------------------------------

    def test_full_lifecycle(self) -> None:
        """Burden → brace → rescue → dissolve."""
        # 1. Sinner forms the tether (burden = Sinner-initiated).
        self._run(
            CmdTether,
            self.sinner_char,
            (f"burden {self.sineater_char.db_key} resonance={self.resonance.name}"),
        )
        session_pk = RitualSession.objects.get().pk
        self._run(CmdRitual, self.sineater_char, f"join {session_pk} role=sineater")
        self._run(CmdRitual, self.sinner_char, f"fire {session_pk}")
        rel = CharacterRelationship.objects.get(
            source=self.sinner_sheet,
            target=self.sineater_sheet,
            is_soul_tether=True,
        )
        self.assertEqual(rel.soul_tether_role, SoulTetherRole.SINNER)
        thread = Thread.objects.get(
            owner=self.sinner_sheet,
            target_kind=TargetKind.RELATIONSHIP_CAPSTONE,
            retired_at__isnull=True,
        )
        self.assertEqual(thread.resonance, self.resonance)

        # 2. Seed a PendingStageAdvanceOffer directly; Sineater braces against it.
        PendingStageAdvanceOffer.objects.create(
            sinner_sheet=self.sinner_sheet,
            sineater_sheet=self.sineater_sheet,
            relationship=rel,
            scene=self.scene,
            resonance=self.resonance,
            sinner_corruption_stage=2,
            commit_units_max=5,
            strain_cost_per_unit=1,
            expires_at=timezone.now() + timedelta(minutes=5),
        )
        self._run(
            CmdSineater,
            self.sineater_char,
            f"brace {self.sinner_char.db_key} sins=2",
        )
        self.assertFalse(
            PendingStageAdvanceOffer.objects.filter(
                sinner_sheet=self.sinner_sheet,
                sineater_sheet=self.sineater_sheet,
            ).exists()
        )

        # 3. Push Sinner to corruption stage 3; Sineater rescues.
        with_corruption_at_stage(self.sinner_sheet, self.resonance, stage=3)
        self._run(
            CmdSineater,
            self.sineater_char,
            f"rescue {self.sinner_char.db_key}",
        )
        self.sineater_char.msg.assert_called()

        # 4. Sinner dissolves the tether.
        self._run(
            CmdTether,
            self.sinner_char,
            f"dissolve {self.sineater_char.db_key}",
        )
        rel.refresh_from_db()
        self.assertFalse(rel.is_soul_tether)
