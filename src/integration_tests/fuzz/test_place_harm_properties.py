"""Fuzz: a place's harm never kills, and one event never moves more than one level (#3771).

Rule 7 of #3771, in the maintainer's words: "knock out, but not kill, most likely". The spec's
sixth accepted assumption and fourteenth say how: "The place's harm uses the normal damage rules
with the death step skipped" and "It stops at 1 health, so it can knock a character out and
never kill them." The result table gives a Failure the step's failure harm and a Critical
Failure the step's botch harm.

A later ruling says how the harm is dealt, in the maintainer's words: "it should be a condition
that inflicts abyssal damage". The pairing names a harm condition, the step's harm is the
severity it is applied at, and its trigger deals that severity once. A pairing with no harm
condition, a blank step harm and an unknown damage type name each deal nothing. "The normal damage
rules" are ``mitigate_flat_damage``, the one place a flat amount meets toughness (#5424): these
properties read what an amount comes to from it, and the journeys pin its numbers.

Rule 8, in the maintainer's words: "probably only move one level up with a spectacular success
or a rally." The levels are the second stage, the first stage and Fortified. The spec's result
table says which resist moves which way; every other result holds the stage.

Every example builds its own world. A Hypothesis example is rolled back when it ends, so the
identity map and the cached pairing table are emptied before the next one is built.

The harm property runs on both tiers. The stage property is PostgreSQL-only: a place condition
is a staged condition, and applying one reads its first stage with ``DISTINCT ON``.
"""

from __future__ import annotations

from django.test import override_settings, tag
from evennia.utils.idmapper.models import flush_cache
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import ObjectDBFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import force_check_outcome, force_every_check_outcome
from world.combat.services.damage_level import mitigate_flat_damage
from world.conditions.constants import (
    BLEED_OUT_SEED_TEMPLATE_NAME,
    UNCONSCIOUS_CONDITION_NAME,
    ConditionInteractionOutcome,
    ConditionInteractionTrigger,
    DurationType,
)
from world.conditions.factories import (
    ConditionConditionInteractionFactory,
    ConditionStageFactory,
    ConditionTemplateFactory,
    HarmConditionFactory,
)
from world.conditions.models import ConditionInstance, ConditionTemplate
from world.magic.constants import (
    AffinityInteractionKind,
    PlaceStage,
    ResistResult,
    ResonanceValence,
)
from world.magic.factories import (
    AffinityInteractionFactory,
    CharacterAuraFactory,
    ResonanceChargeStepFactory,
    ResonanceFactory,
    ensure_canonical_affinities,
)
from world.magic.models import (
    Affinity,
    AffinityInteraction,
    ResonanceAlignmentBoonTier,
    SceneConditionStage,
)
from world.magic.services.gain import tag_room_resonance
from world.magic.services.place_conditions import (
    harm_from_place,
    move_one_level,
    place_tests,
    reconcile_place_conditions,
    resist,
    worsen,
)
from world.magic.services.resonance_environment import get_resonance_environment_config
from world.magic.types.place_conditions import PlaceResist, PlaceTest
from world.scenes.factories import SceneFactory
from world.scenes.interaction_services import invalidate_active_scene_cache
from world.traits.constants import CANONICAL_OUTCOME_LEVELS
from world.traits.factories import ensure_level_ladder
from world.traits.services import ensure_canonical_check_outcome
from world.vitals.constants import CharacterLifeState
from world.vitals.factories import CharacterVitalsFactory
from world.vitals.seeds import seed_survivability_content
from world.vitals.services import is_dead

#: The largest harm a charge step's column can hold.
_MOST_HARM = 32767

#: The levels of rule 8 in order: "from the second stage to the first, then from the first to
#: Fortified".
_LEVELS = {PlaceStage.SECOND: 0, PlaceStage.FIRST: 1, PlaceStage.FORTIFIED: 2}


def _empty_caches() -> None:
    """Drop every cached row, so nothing an earlier, rolled-back example wrote is read."""
    flush_cache()
    Affinity.objects.clear_cache()
    AffinityInteraction.objects.clear_cache()
    ResonanceAlignmentBoonTier.objects.clear_cache()


def _outcome(level: int):
    """The canonical check outcome with this success level."""
    name = next(name for name, value in CANONICAL_OUTCOME_LEVELS.items() if value == level)
    return ensure_canonical_check_outcome(name)


# A blank harm, no harm, small harm near a small health, and anything the column can hold.
harms = st.one_of(st.none(), st.integers(0, 20), st.integers(0, 600), st.integers(0, _MOST_HARM))


@st.composite
def wounded_characters(draw: st.DrawFn) -> tuple[int, int]:
    """A health of 1 or more and a maximum health at or above it."""
    health = draw(st.one_of(st.integers(1, 3), st.integers(1, 500)))
    return health, draw(st.integers(health, 600))


@override_settings(SEED_SAMPLE_CONTENT=True)
class PlaceHarmNeverKills(HypothesisTestCase):
    """Rules 7: whatever the health and the harm, a place can knock out and cannot kill."""

    @settings(max_examples=30, deadline=None)
    @given(
        body=wounded_characters(),
        failure_harm=harms,
        botch_harm=harms,
        results=st.lists(
            st.sampled_from((ResistResult.FAILURE, ResistResult.CRITICAL_FAILURE)),
            min_size=1,
            max_size=3,
        ),
        named=st.booleans(),
        known_type=st.booleans(),
    )
    # Harm at 1 health, and harm larger than the health left.
    @example(
        body=(1, 100),
        failure_harm=1,
        botch_harm=_MOST_HARM,
        results=[ResistResult.FAILURE, ResistResult.CRITICAL_FAILURE],
        named=True,
        known_type=True,
    )
    @example(
        body=(40, 100),
        failure_harm=40,
        botch_harm=None,
        results=[ResistResult.FAILURE],
        named=True,
        known_type=True,
    )
    # A flow step that names no damage type deals nothing.
    @example(
        body=(40, 100),
        failure_harm=40,
        botch_harm=None,
        results=[ResistResult.FAILURE],
        named=True,
        known_type=False,
    )
    def test_health_stops_at_one_and_nobody_dies(  # noqa: PLR0913 - one drawn value each
        self,
        body: tuple[int, int],
        failure_harm: int | None,
        botch_harm: int | None,
        results: list[ResistResult],
        named: bool,
        known_type: bool,
    ) -> None:
        """Rule 7: "knock out, but not kill, most likely".

        Every check the harm leads to is forced to fail, the worst the dice can do. Health loses
        what the step's harm for the result comes to through toughness and stops at 1, death is
        never marked and nobody starts bleeding out, and harm that reaches the floor still knocks
        the character out. The harm condition never stays on the character.
        """
        _empty_caches()
        seed_survivability_content()
        ensure_level_ladder()
        health, max_health = body
        sheet = CharacterSheetFactory()
        # A condition's applied trigger fires where its bearer stands.
        sheet.character.location = ObjectDBFactory(
            db_key="Reliquary", db_typeclass_path="typeclasses.rooms.Room"
        )
        sheet.character.save()
        vitals = CharacterVitalsFactory(
            character_sheet=sheet,
            health=health,
            max_health=max_health,
            base_max_health=max_health,
        )
        harm_condition = None
        if named:
            harm_condition = HarmConditionFactory(
                damage_type_name=None if known_type else "No such damage"
            )
        deals = named and known_type
        step = ResonanceChargeStepFactory(
            rank=1, starts_at=1, failure_harm=failure_harm, botch_harm=botch_harm
        )
        test = PlaceTest(
            pairing=AffinityInteractionFactory(harm_condition=harm_condition),
            step=step,
            instance=None,
            stage=PlaceStage.SECOND,
        )

        expected_health = health
        for result in results:
            amount = botch_harm if result == ResistResult.CRITICAL_FAILURE else failure_harm
            resisted = PlaceResist(
                test=test,
                result=result,
                stage_before=PlaceStage.SECOND,
                stage_after=PlaceStage.SECOND,
                severe=True,
                fatigue_charged=0,
            )
            landed = mitigate_flat_damage(amount or 0, sheet, damage_type=None)
            with force_every_check_outcome(_outcome(-1)):
                lost = harm_from_place(sheet.character, resisted)
            before = expected_health
            if deals:
                expected_health = max(before - landed, 1)

            vitals.refresh_from_db()
            # What the place reports is the health actually lost, which the stop at 1 health
            # can cut. Nothing in this world resists one type of damage more than another.
            self.assertEqual(lost, before - expected_health)
            self.assertEqual(vitals.health, expected_health)
            self.assertGreaterEqual(vitals.health, 1)
            self.assertEqual(vitals.life_state, CharacterLifeState.ALIVE)
            self.assertIsNone(vitals.died_at)
            self.assertFalse(is_dead(sheet))
            carried = set(
                ConditionInstance.objects.filter(
                    target=sheet.character, resolved_at__isnull=True
                ).values_list("condition__name", flat=True)
            )
            self.assertNotIn(BLEED_OUT_SEED_TEMPLATE_NAME, carried)
            if harm_condition is not None:
                self.assertNotIn(harm_condition.name, carried)
            # At 1 health of 10 or more she is deep in the knockout band.
            if deals and amount and expected_health == 1 and max_health >= 10:
                self.assertIn(UNCONSCIOUS_CONDITION_NAME, carried)


#: One thing that can happen to a character who carries place conditions, and, for a resist,
#: the success level of its roll.
events = st.one_of(
    st.tuples(st.just("move"), st.just(0)),
    st.tuples(st.just("worsen"), st.just(0)),
    st.tuples(st.just("resist"), st.integers(-2, 2)),
)


def _stage_the_spec_names(
    event: str, level: int, before: PlaceStage, *, in_scene: bool
) -> PlaceStage:
    """The stage the spec says one event leaves a character at.

    A one-level move goes "from the second stage to the first, then from the first to
    Fortified", and nobody earns Fortified with no scene running. A bad failure "worsens the
    condition to a second stage". On a resist, a Critical Success moves one level, a Critical
    Failure in the first stage worsens, and every other result holds. Fortified is immunity,
    so nothing moves a character who holds it.
    """
    if before == PlaceStage.FORTIFIED:
        return before
    up = event == "move" or (event == "resist" and level >= 2)
    down = event == "worsen" or (event == "resist" and level <= -2)
    if up and before == PlaceStage.SECOND:
        return PlaceStage.FIRST
    if up:
        return PlaceStage.FORTIFIED if in_scene else before
    if down:
        return PlaceStage.SECOND
    return before


@tag("postgres")
class OneEventMovesAtMostOneLevel(HypothesisTestCase):
    """Rule 8: a move, a worsening and a resist each change a stage by one level at most."""

    @staticmethod
    def _place_condition(name: str) -> tuple[ConditionTemplate, ConditionTemplate]:
        """A two-stage place condition and the Fortified condition that removes and prevents
        it, written the way staff author them."""
        place = ConditionTemplateFactory(
            name=f"{name} strain",
            can_be_dispelled=False,
            default_duration_type=DurationType.PERMANENT,
        )
        for order in (1, 2):
            ConditionStageFactory(
                condition=place,
                stage_order=order,
                name=f"{name} stage {order}",
                severity_threshold=order,
                rounds_to_next=None,
            )
        fortified = ConditionTemplateFactory(
            name=f"{name} Fortified",
            can_be_dispelled=False,
            default_duration_type=DurationType.PERMANENT,
        )
        for trigger, outcome in (
            (ConditionInteractionTrigger.ON_SELF_APPLIED, ConditionInteractionOutcome.REMOVE_OTHER),
            (
                ConditionInteractionTrigger.ON_OTHER_APPLIED,
                ConditionInteractionOutcome.PREVENT_OTHER,
            ),
        ):
            ConditionConditionInteractionFactory(
                condition=fortified, other_condition=place, trigger=trigger, outcome=outcome
            )
        return place, fortified

    def _arrive(self, *, scene_running: bool):
        """A character with Primal and Celestial in her aura, standing in an Abyssal place that
        tests both. Returns her sheet and the two pairings."""
        _empty_caches()
        ensure_level_ladder()
        celestial, primal, abyssal = ensure_canonical_affinities()
        pairings = []
        for source, kind in (
            (primal, AffinityInteractionKind.CORRUPT),
            (celestial, AffinityInteractionKind.REJECT),
        ):
            place, fortified = self._place_condition(source.name)
            pairings.append(
                AffinityInteractionFactory(
                    source_affinity=source,
                    environment_affinity=abyssal,
                    valence=ResonanceValence.OPPOSED,
                    kind=kind,
                    place_condition=place,
                    fortified_condition=fortified,
                )
            )
        ResonanceChargeStepFactory(rank=1, starts_at=1, resist_difficulty_level=1)
        config = get_resonance_environment_config()
        config.resist_check_type = CheckTypeFactory()
        config.save(update_fields=["resist_check_type"])
        room = ObjectDBFactory(db_key="Reliquary", db_typeclass_path="typeclasses.rooms.Room")
        row = tag_room_resonance(room.room_profile, ResonanceFactory(affinity=abyssal))
        row.value = 100
        row.save(update_fields=["value"])
        sheet = CharacterSheetFactory()
        CharacterAuraFactory(character=sheet, celestial=30, primal=50, abyssal=20)
        sheet.character.location = room
        sheet.character.save()
        scene = SceneFactory(location=room.room_profile, is_active=True) if scene_running else None
        invalidate_active_scene_cache(room)
        reconcile_place_conditions(sheet, scene=scene)
        return sheet, pairings

    def _stage(self, sheet, pairing: AffinityInteraction) -> PlaceStage:
        """The stage the character stands at, read from the conditions she carries."""
        carried = {
            instance.condition_id: instance.severity
            for instance in ConditionInstance.objects.filter(
                target=sheet.character,
                condition_id__in=(pairing.place_condition_id, pairing.fortified_condition_id),
                resolved_at__isnull=True,
            )
        }
        self.assertEqual(len(carried), 1, "she holds the place condition or Fortified, not both")
        if pairing.fortified_condition_id in carried:
            return PlaceStage.FORTIFIED
        severity = carried[pairing.place_condition_id]
        self.assertIn(severity, (1, 2))
        return PlaceStage.SECOND if severity == 2 else PlaceStage.FIRST

    def _happen(self, sheet, pairing: AffinityInteraction, event: str, level: int) -> None:
        if event == "move":
            move_one_level(sheet, pairing.place_condition)
        elif event == "worsen":
            worsen(sheet, pairing.place_condition)
        else:
            test = next(row for row in place_tests(sheet.character) if row.pairing.pk == pairing.pk)
            with force_check_outcome(_outcome(level)):
                resist(sheet.character, test)

    @settings(max_examples=30, deadline=None)
    @given(
        scene_running=st.booleans(),
        history=st.lists(st.tuples(st.integers(0, 1), events), min_size=1, max_size=6),
    )
    # Down to the second stage, then up to the first, then up to Fortified, then a botch.
    @example(
        scene_running=True,
        history=[
            (0, ("resist", -2)),
            (0, ("resist", 2)),
            (0, ("resist", 2)),
            (0, ("resist", -2)),
        ],
    )
    # With no scene a second stage still eases to the first, and no further.
    @example(
        scene_running=False,
        history=[(1, ("worsen", 0)), (1, ("move", 0)), (1, ("move", 0))],
    )
    def test_each_event_moves_one_condition_one_level_at_most(
        self, scene_running: bool, history: list[tuple[int, tuple[str, int]]]
    ) -> None:
        """Rule 8: "probably only move one level up with a spectacular success or a rally."

        Over any history of one-level moves, worsenings and resists against either condition,
        each event leaves the condition it names where the spec says, never more than one
        level away, and leaves the other condition where it was. A running scene remembers
        the same stage: a condition that has changed during it has its row.
        """
        sheet, pairings = self._arrive(scene_running=scene_running)
        changed: set[int] = set()

        for which, (event, level) in history:
            before = [self._stage(sheet, pairing) for pairing in pairings]
            self._happen(sheet, pairings[which], event, level)
            after = [self._stage(sheet, pairing) for pairing in pairings]

            expected = list(before)
            expected[which] = _stage_the_spec_names(
                event, level, before[which], in_scene=scene_running
            )
            self.assertLessEqual(abs(_LEVELS[after[which]] - _LEVELS[before[which]]), 1)
            self.assertEqual(after, expected, f"{event} {level} from {before}")
            if not scene_running:
                continue
            if after[which] != before[which]:
                changed.add(which)
            for index, pairing in enumerate(pairings):
                remembered = list(
                    SceneConditionStage.objects.filter(
                        character_sheet=sheet,
                        condition_id=pairing.place_condition_id,
                    ).values_list("stage", flat=True)
                )
                if index in changed:
                    self.assertEqual(remembered, [after[index]], f"{event} {level} from {before}")
                else:
                    self.assertIn(remembered, ([], [after[index]]))
