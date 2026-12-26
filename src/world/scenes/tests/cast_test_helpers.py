"""Shared FactoryBoy helpers for standalone-cast test suites.

These helpers are imported by ``test_cast_services.py``, ``test_cast_integration.py``,
and ``test_action_views.py`` to avoid copy-pasting technique factories and the
"CheckSystem + room + scene + two personas + anima + vitals" fixture that every
cast test needs.

Rule: keep this module to pure setup helpers. Assertions belong in the test files.
"""

from __future__ import annotations

from unittest.mock import patch

from django.test import TestCase
from evennia import create_object

from actions.factories import ActionTemplateFactory
from world.character_sheets.models import CharacterSheet
from world.conditions.factories import ConditionCategoryFactory, ConditionTemplateFactory
from world.magic.constants import TargetKind
from world.magic.factories import (
    BinaryEffectTypeFactory,
    CharacterAnimaFactory,
    CharacterResonanceFactory,
    CharacterTechniqueFactory,
    ResonanceFactory,
    TechniqueAppliedConditionFactory,
    TechniqueFactory,
    ThreadFactory,
    ThreadPullCostFactory,
    ThreadPullEffectFactory,
)
from world.magic.models import CharacterResonance, Resonance, Technique, Thread
from world.magic.models.techniques import ConditionTargetKind
from world.scenes.factories import PersonaFactory, SceneFactory
from world.scenes.models import Persona
from world.scenes.types import EnhancedSceneActionResult
from world.traits.factories import CheckSystemSetupFactory
from world.vitals.models import CharacterVitals

# ---------------------------------------------------------------------------
# Resolution-result fixture
# ---------------------------------------------------------------------------


def make_enhanced_result(action_key: str = "persuade") -> EnhancedSceneActionResult:
    """Build a minimal EnhancedSceneActionResult for mocking resolution outcomes."""
    from unittest.mock import MagicMock  # noqa: PLC0415

    from actions.constants import ResolutionPhase  # noqa: PLC0415
    from actions.types import PendingActionResolution, StepResult  # noqa: PLC0415
    from world.checks.test_helpers import make_check_double_recordable  # noqa: PLC0415

    check_result = MagicMock()
    check_result.outcome_name = "Success"
    check_result.success_level = 1
    check_result.outcome = None
    make_check_double_recordable(check_result)
    main_result = StepResult(
        step_label="main",
        check_result=check_result,
        consequence_id=None,
    )
    action_resolution = PendingActionResolution(
        template_id=1,
        character_id=1,
        target_difficulty=45,
        resolution_context_data={"character_id": 1, "challenge_instance_id": None},
        current_phase=ResolutionPhase.COMPLETE,
        main_result=main_result,
    )
    return EnhancedSceneActionResult(
        action_resolution=action_resolution,
        action_key=action_key,
    )


# ---------------------------------------------------------------------------
# Technique factories
# ---------------------------------------------------------------------------


def make_benign_castable_technique() -> Technique:
    """A non-hostile, standalone-castable technique (binary effect, no damage, has template).

    Readable as seed data: "a technique with a binary (on/off) effect and no
    damage — safe to cast at any target, including another PC."
    """
    return TechniqueFactory(
        effect_type=BinaryEffectTypeFactory(),
        damage_profile=False,
        action_template=ActionTemplateFactory(),
    )


def attach_behavior_altering_condition(technique: Technique) -> None:
    """Attach a behavior-altering ALLY condition to *technique*.

    The technique can then target another PC (its relationship is ALLY). A cast of it at
    another PC still resolves at once; the condition lands held on her until she answers
    (#5347, ``world.conditions.consent``).
    """
    behavior_cat = ConditionCategoryFactory(alters_behavior=True)
    behavior_cond = ConditionTemplateFactory(category=behavior_cat)
    TechniqueAppliedConditionFactory(
        technique=technique,
        condition=behavior_cond,
        target_kind=ConditionTargetKind.ALLY,
        minimum_success_level=1,
    )


def make_hostile_castable_technique() -> Technique:
    """A hostile (damage-profile) standalone-castable technique.

    Readable as seed data: "a technique that deals damage — triggers combat
    seeding when aimed at another PC."

    Default TechniqueFactory has base_power=10 which auto-seeds a damage
    profile → is_technique_hostile() returns True.
    """
    return TechniqueFactory(action_template=ActionTemplateFactory())


def make_castable_technique(*, hostile: bool = False) -> Technique:
    """Return a castable technique, hostile or benign per the *hostile* flag.

    Convenience wrapper used by the API-layer tests that need a single call site.
    """
    if hostile:
        return make_hostile_castable_technique()
    return make_benign_castable_technique()


def grant_technique(persona: Persona, technique: Technique) -> None:
    """Grant *technique* to *persona*'s CharacterSheet so the knows-check passes."""
    CharacterTechniqueFactory(character=persona.character_sheet, technique=technique)


def _put_on_subtle_path(persona: Persona, *, cast_concealment: int, level: int = 1) -> None:
    """Put *persona* on a fresh Path whose style carries the given concealment.

    Mirrors ``world.magic.tests.services.test_cast_observation
    ._caster_on_path_with_style``'s Path/TechniqueStyle/CharacterPathHistory
    construction, adapted to attach to an existing ``Persona`` (built by
    ``CastScenarioMixin``) rather than a fresh character.

    Calling this twice for the same persona (e.g. to flip a caster from subtle
    back to overt mid-test) replaces the prior ``CharacterPathHistory`` row
    rather than adding a second one — ``current_path_for_character`` orders by
    ``-selected_at`` with no tiebreaker, and two rows minted microseconds apart
    could otherwise resolve to either one.

    Also ensures the ``DETECT_CAST_CHECK_NAME`` CheckType exists — without it
    ``resolve_cast_audience`` fails closed (ADR-0033) and a "concealed"
    assertion would pass for the wrong reason.
    """
    from world.checks.factories import CheckTypeFactory  # noqa: PLC0415
    from world.checks.models import CheckType  # noqa: PLC0415
    from world.classes.factories import CharacterClassLevelFactory, PathFactory  # noqa: PLC0415
    from world.classes.models import CharacterClassLevel  # noqa: PLC0415
    from world.magic.constants import DETECT_CAST_CHECK_NAME  # noqa: PLC0415
    from world.magic.factories import TechniqueStyleFactory  # noqa: PLC0415
    from world.progression.models import CharacterPathHistory  # noqa: PLC0415

    sheet = persona.character_sheet
    style = TechniqueStyleFactory(cast_concealment=cast_concealment)
    path = PathFactory(style=style)
    CharacterPathHistory.objects.filter(character=sheet).delete()
    CharacterPathHistory.objects.create(character=sheet, path=path)
    if not CharacterClassLevel.objects.filter(character=sheet, is_primary=True).exists():
        CharacterClassLevelFactory(character=sheet, level=level, is_primary=True)
    if not CheckType.objects.filter(name=DETECT_CAST_CHECK_NAME).exists():
        CheckTypeFactory(name=DETECT_CAST_CHECK_NAME)


def make_cast_pull_fixture(
    owner_sheet: CharacterSheet,
    *,
    hostile: bool = False,
    tier: int = 2,
    resonance_cost: int = 3,
    starting_balance: int = 10,
) -> tuple[Technique, CharacterResonance, Resonance, Thread]:
    """Technique + TECHNIQUE-anchored thread + resonance balance + pull tier cost.

    Returns (technique, character_resonance, resonance, thread). Rows are
    fresh per call so balance mutations cannot leak via the identity map.
    The caller binds the technique to its caster (CharacterTechnique row).
    """
    technique = make_hostile_castable_technique() if hostile else make_benign_castable_technique()
    if not hostile:
        # An ALLY condition lets a benign cast target another PC.
        attach_behavior_altering_condition(technique)
    resonance = ResonanceFactory()
    thread = ThreadFactory(
        owner=owner_sheet,
        resonance=resonance,
        target_kind=TargetKind.TECHNIQUE,
        target_trait=None,
        target_technique=technique,
        level=0,
    )
    character_resonance = CharacterResonanceFactory(
        character_sheet=owner_sheet,
        resonance=resonance,
        balance=starting_balance,
        lifetime_earned=starting_balance,
    )
    ThreadPullCostFactory(
        tier=tier,
        resonance_cost=resonance_cost,
        anima_per_thread=1,
        label="firm",
    )
    # A FLAT_BONUS effect for this (target_kind, resonance, tier) is required so that
    # spend_resonance_for_pull finds at least one applicable (non-inactive) effect.
    # Without this row the guard introduced in a60283db raises InvalidImbueAmount.
    ThreadPullEffectFactory(
        target_kind=TargetKind.TECHNIQUE,
        resonance=resonance,
        tier=tier,
        flat_bonus_amount=1,
    )
    return technique, character_resonance, resonance, thread


# ---------------------------------------------------------------------------
# Shared base class — CheckSystem + room + scene + two personas + anima + vitals
# ---------------------------------------------------------------------------


def stand_in_room(persona, room):
    """Put the persona's character in ``room``, where others can see the face it wears."""
    persona.character_sheet.active_persona = persona
    persona.character_sheet.save(update_fields=["active_persona"])
    persona.character_sheet.character.location = room


class CastScenarioMixin(TestCase):
    """Shared fixture: check system, room, scene, two personas with anima + vitals.

    Subclasses must call ``super().setUpTestData()`` (or call
    ``_setup_cast_scenario(cls, room_key=...)`` from their own
    ``setUpTestData``).  The ``setUp`` / ``tearDown`` pair patches
    ``award_kudos`` for the duration of each test method.

    Both personas stand in the scene's room, because a cast reaches only somebody the caster
    can see there (#5774).

    Class attributes set:
        cls.scene        — SceneFactory instance in the cast room
        cls.caster       — PersonaFactory instance (has anima + vitals)
        cls.target       — PersonaFactory instance (has vitals)
    """

    scene: object
    caster: Persona
    target: Persona

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()  # type: ignore[misc]
        cls._setup_cast_scenario(room_key="Cast Test Room")

    @classmethod
    def _setup_cast_scenario(cls, *, room_key: str = "Cast Test Room") -> None:
        CheckSystemSetupFactory.create()
        room = create_object("typeclasses.rooms.Room", key=room_key, nohome=True)
        cls.scene = SceneFactory(room=room)

        cls.caster = PersonaFactory()
        cls.target = PersonaFactory()
        for persona in (cls.caster, cls.target):
            stand_in_room(persona, room)

        # Anima so use_technique can deduct costs without crashing.
        CharacterAnimaFactory(
            character=cls.caster.character_sheet,
            current=20,
            maximum=30,
        )
        # Vitals for both personas — combat seeding reads max_health.
        for persona in (cls.caster, cls.target):
            CharacterVitals.objects.create(
                character_sheet=persona.character_sheet,
                health=50,
                max_health=50,
                base_max_health=50,
            )

    def setUp(self) -> None:
        # accrue would hit the DB for KudosSourceCategory + GameWeek which may not be
        # seeded in the fast tier. Patch it for all cast tests.
        self.accrue_patcher = patch("world.scenes.action_services.accrue")
        self.mock_accrue = self.accrue_patcher.start()
        # Invalidate the caster's threads handler between tests. The Character
        # instance is shared across test methods via setUpTestData + the idmapper
        # identity map; without this, a prior test's cast re-populates the
        # handler's _all cached_property with Thread rows that are rolled back
        # by the savepoint, leaving stale instances visible to the next test (#2718).
        self.caster.character_sheet.character.threads.invalidate()

    def tearDown(self) -> None:
        self.accrue_patcher.stop()
