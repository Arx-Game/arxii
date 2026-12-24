"""Fuzz: the guards and the ledger arithmetic of the beta reset (#3055, ADR-0206, ADR-0207).

From ``docs/systems/beta_reset.md``: ``--execute`` is "gated by four independent guards that
must all pass": the hardcoded constant, the one-way release latch, the typed phrase
``wipe the alpha world`` "compared exactly", and a verified backup "within 24h".

From the module docstring of ``world.beta_reset.progress``: "The baseline is the current
value minus the sum of [the play-time] deltas, which stays right when play-time and
authoring changes interleave", "a row that play created (baseline zero, no authoring change)
is removed", "a second run finds nothing to reverse", and a character whose rows do not
chain, do not end at the current value, or have lost their value row "is refused unless the
caller passes allow_incomplete_ledger=True". Class level goes back to the lowest
``level_before`` among the receipts.

The guards are driven through the management command, the only way staff reach the reset.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.core.management.base import CommandError
from django.utils import timezone
from hypothesis import assume, example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import AccountFactory
from world.beta_reset.cutover import execute_cutover, plan_cutover
from world.beta_reset.exceptions import (
    BackupNotVerifiedError,
    BetaResetDisabledError,
    ConfirmationPhraseMismatchError,
    IncompleteLedgerError,
    ReleaseLatchedError,
)
from world.beta_reset.models import ReleaseLatch
from world.beta_reset.progress import ledger_problems, plan_progress_reset, reset_character_progress
from world.beta_reset.services import wipe_pristine_world
from world.character_sheets.factories import CharacterSheetFactory
from world.classes.factories import CharacterClassFactory, CharacterClassLevelFactory
from world.magic.constants import AcquisitionOrigin
from world.magic.factories import CharacterTechniqueFactory, TechniqueFactory
from world.magic.models import CharacterTechnique
from world.npc_services.factories import NPCStandingFactory
from world.npc_services.models import NPCStanding
from world.progression.models import ClassLevelAdvancement
from world.traits.factories import CharacterTraitValueFactory, StatTraitFactory
from world.traits.models import CharacterTraitChange, CharacterTraitValue, TraitChangeSource

PHRASE = "wipe the alpha world"
FRESH_FOR = timedelta(hours=24)

GUARDS = ("disabled", "latched", "phrase", "backup")
guard_faults = st.sets(st.sampled_from(GUARDS), min_size=1)
wrong_phrases = st.none() | st.text(max_size=40) | st.sampled_from([PHRASE.upper(), f"{PHRASE} "])
#: No timestamp, one that is not a time, or one from before the last 24 hours.
stale_minutes = st.none() | st.just("not-a-timestamp") | st.integers(1, 60 * 24 * 365)


def _enabled(faults: set[str]) -> mock._patch:
    return mock.patch("world.beta_reset.services.BETA_RESET_ENABLED", "disabled" not in faults)


class TheFourGuards(HypothesisTestCase):
    @settings(max_examples=30)
    @given(faults=guard_faults, phrase=wrong_phrases, stale=stale_minutes)
    @example(faults={"disabled"}, phrase=None, stale=None)
    @example(faults={"latched"}, phrase=None, stale=None)
    @example(faults={"phrase"}, phrase=None, stale=None)
    @example(faults={"phrase"}, phrase="close enough", stale=None)
    @example(faults={"phrase"}, phrase="Wipe the alpha world", stale=None)
    @example(faults={"backup"}, phrase=None, stale=None)
    @example(faults={"backup"}, phrase=None, stale="not-a-timestamp")
    @example(faults={"backup"}, phrase=None, stale=1)
    def test_any_one_failed_guard_refuses_the_command_and_nothing_is_deleted(
        self, faults: set[str], phrase: str | None, stale: int | str | None
    ) -> None:
        assume(phrase != PHRASE)
        standing = NPCStandingFactory()
        if "latched" in faults:
            ReleaseLatch.objects.create(released_by=AccountFactory())
        backup: datetime | str | None = timezone.now() - timedelta(hours=23)
        if "backup" in faults:
            backup = (
                timezone.now() - FRESH_FOR - timedelta(minutes=stale)
                if isinstance(stale, int)
                else stale
            )
        arguments = {
            "confirm": phrase if "phrase" in faults else PHRASE,
            "backup_verified_at": backup.isoformat() if isinstance(backup, datetime) else backup,
        }

        with _enabled(faults), self.assertRaises(CommandError):
            call_command(
                "beta_reset",
                "--execute",
                stdout=StringIO(),
                **{name: value for name, value in arguments.items() if value is not None},
            )

        self.assertTrue(NPCStanding.objects.filter(pk=standing.pk).exists())

    def test_with_all_four_passed_it_deletes_and_says_so(self) -> None:
        standing = NPCStandingFactory()
        out = StringIO()

        call_command(
            "beta_reset",
            "--execute",
            confirm=PHRASE,
            backup_verified_at=(timezone.now() - timedelta(hours=23)).isoformat(),
            stdout=out,
        )

        self.assertIn("Deleted", out.getvalue())
        self.assertFalse(NPCStanding.objects.filter(pk=standing.pk).exists())

    def test_no_direct_call_runs_once_disabled_or_released(self) -> None:
        """ "Both the enabled constant and the release latch are checked on every call"."""
        sheet = CharacterSheetFactory()
        technique = CharacterTechniqueFactory(
            character=sheet, technique=TechniqueFactory(), origin=AcquisitionOrigin.TRAINED
        )
        plan = plan_cutover()
        calls = (
            lambda: reset_character_progress(sheet),
            lambda: execute_cutover(plan),
            lambda: wipe_pristine_world(
                execute=True, confirm=PHRASE, backup_verified_at=timezone.now()
            ),
        )
        for call in calls:
            with _enabled({"disabled"}), self.assertRaises(BetaResetDisabledError):
                call()
        ReleaseLatch.objects.create(released_by=AccountFactory())
        for call in calls:
            with self.assertRaises(ReleaseLatchedError):
                call()

        self.assertTrue(CharacterTechnique.objects.filter(pk=technique.pk).exists())

    def test_the_wipe_itself_asks_for_the_phrase_and_a_fresh_backup(self) -> None:
        """All four guards are the service's own, whoever calls it."""
        standing = NPCStandingFactory()
        now = timezone.now()
        for confirm, backup, refusal in (
            (None, now, ConfirmationPhraseMismatchError),
            ("close enough", now, ConfirmationPhraseMismatchError),
            ("Wipe the alpha world", now, ConfirmationPhraseMismatchError),
            (PHRASE, None, BackupNotVerifiedError),
            (PHRASE, now - timedelta(hours=48), BackupNotVerifiedError),
        ):
            with self.subTest(confirm=confirm, backup=backup), self.assertRaises(refusal):
                wipe_pristine_world(execute=True, confirm=confirm, backup_verified_at=backup)
        self.assertTrue(NPCStanding.objects.filter(pk=standing.pk).exists())


#: One recorded change: (how much it added, whether play made it).
type Change = tuple[int, bool]
changes = st.lists(st.tuples(st.integers(0, 9), st.booleans()), min_size=1, max_size=5)
#: What can be wrong with a ledger: a gap before its last row, a value past its last row, or
#: a value row that is gone.
FAULTS = ("gap", "short", "gone")
SAYS = {"gap": "the ledger breaks", "short": "ends at", "gone": "trait value row is gone"}


class _Ledger:
    """One character with one trait, its recorded changes and its value now."""

    def __init__(self, changes: list[Change], fault: str = "", off_by: int = 0) -> None:
        CharacterTraitValue.flush_instance_cache(force=True)
        self.sheet = CharacterSheetFactory()
        self.stat = StatTraitFactory()
        self.level = 0
        for index, (delta, play) in enumerate(changes):
            if fault == "gap" and index == len(changes) - 1:
                self.level += off_by
            CharacterTraitChange.objects.create(
                character_sheet=self.sheet,
                trait=self.stat,
                old_value=self.level,
                new_value=self.level + delta,
                source=(
                    TraitChangeSource.DEVELOPMENT_LEVEL_UP
                    if play
                    else TraitChangeSource.CHARACTER_CREATION
                ),
            )
            self.level += delta
        self.value = self.level + (off_by if fault == "short" else 0)
        if fault != "gone":
            CharacterTraitValueFactory(character=self.sheet, trait=self.stat, value=self.value)
        played = sum(delta for delta, play in changes if play)
        authored = [delta for delta, play in changes if not play]
        self.authored_rows = len(authored)
        #: What the reset leaves: the value less what play added, or no row at all when play
        #: made the whole of it.
        self.baseline: int | None = self.value - played
        if fault == "gone" or (not authored and self.value == played):
            self.baseline = None

    def value_now(self) -> int | None:
        rows = CharacterTraitValue.objects.filter(character=self.sheet, trait=self.stat)
        return rows.values_list("value", flat=True).first()

    def rows_left(self) -> int:
        return CharacterTraitChange.objects.filter(character_sheet=self.sheet).count()


class TheProgressLedger(HypothesisTestCase):
    def _assert_play_is_gone(self, ledger: _Ledger) -> None:
        self.assertEqual(ledger.value_now(), ledger.baseline)
        self.assertEqual(ledger.rows_left(), ledger.authored_rows)

    @settings(max_examples=30)
    @given(changes=changes)
    @example(changes=[(3, False), (2, True)])
    @example(changes=[(3, False), (1, True), (2, False), (4, True)])
    @example(changes=[(20, True)])
    @example(changes=[(0, False), (5, True)])
    @example(changes=[(3, False)])
    def test_what_play_added_is_taken_back_once(self, changes: list[Change]) -> None:
        ledger = _Ledger(changes)
        self.assertEqual(ledger_problems(ledger.sheet), ())

        plan = reset_character_progress(ledger.sheet)

        self.assertEqual(plan.changes_anything, any(play for _delta, play in changes))
        self._assert_play_is_gone(ledger)
        # "a second run finds nothing to reverse"
        self.assertFalse(plan_progress_reset(ledger.sheet).changes_anything)
        self.assertFalse(reset_character_progress(ledger.sheet).changes_anything)
        self._assert_play_is_gone(ledger)

    @settings(max_examples=30)
    @given(changes=changes, fault=st.sampled_from(FAULTS), off_by=st.integers(1, 9))
    @example(changes=[(3, False), (1, True)], fault="gap", off_by=1)
    @example(changes=[(3, False), (1, True)], fault="short", off_by=2)
    @example(changes=[(4, True)], fault="gone", off_by=1)
    @example(changes=[(4, False), (1, True)], fault="short", off_by=4)
    @example(changes=[(1, True)], fault="short", off_by=4)
    def test_a_ledger_that_does_not_add_up_is_refused_unless_told_to_go_on(
        self, changes: list[Change], fault: str, off_by: int
    ) -> None:
        # Only a trait play changed is reversed, so only its ledger is checked.
        assume(any(play for _delta, play in changes))
        assume(fault != "gap" or len(changes) > 1)
        ledger = _Ledger(changes, fault, off_by)

        (problem,) = ledger_problems(ledger.sheet)
        self.assertIn(f"{ledger.stat.name}: ", problem)
        self.assertIn(SAYS[fault], problem)
        if fault == "short":
            self.assertIn(f"ends at {ledger.level} but the value is {ledger.value}", problem)

        before = (ledger.value_now(), ledger.rows_left())
        with self.assertRaises(IncompleteLedgerError) as refused:
            reset_character_progress(ledger.sheet)
        self.assertIn(ledger.stat.name, str(refused.exception))
        self.assertEqual((ledger.value_now(), ledger.rows_left()), before)

        reset_character_progress(ledger.sheet, allow_incomplete_ledger=True)
        self._assert_play_is_gone(ledger)

    @settings(max_examples=30)
    @given(started=st.integers(1, 5), advances=st.integers(1, 5), extra=st.integers(0, 3))
    @example(started=1, advances=3, extra=0)
    @example(started=1, advances=1, extra=3)
    def test_class_level_goes_back_to_where_its_receipts_start(
        self, started: int, advances: int, extra: int
    ) -> None:
        sheet = CharacterSheetFactory()
        klass = CharacterClassFactory()
        row = CharacterClassLevelFactory(
            character=sheet,
            character_class=klass,
            level=started + advances + extra,
            is_primary=True,
        )
        for before in range(started, started + advances):
            ClassLevelAdvancement.objects.create(
                character_sheet=sheet,
                character_class=klass,
                level_before=before,
                level_after=before + 1,
            )

        if extra:
            # Levels no receipt records: the reset cannot tell what she began with.
            (problem,) = ledger_problems(sheet)
            self.assertIn("a rise with no advancement receipt", problem)
            with self.assertRaises(IncompleteLedgerError):
                reset_character_progress(sheet)
            return
        reset_character_progress(sheet)

        row.refresh_from_db()
        self.assertEqual(row.level, started)
        self.assertFalse(plan_progress_reset(sheet).changes_anything)
