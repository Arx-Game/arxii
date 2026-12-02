"""Changing an anima ritual's statistic and skill changes what the ritual rolls (#5222),
and never what her magic check rolls (#5394).

Ysmay is on the Path of Steel, whose stat is Stamina and whose skill is Manifestation. Her
anima ritual was made with willpower and Ritualism. The ritual rolls her own check type
(the ritual's ``check_config.check_type``), which weighs those two traits. Her magic check
rolls the shared Magic Check with Manifestation and Stamina as its terms: Stamina 30 plus
Manifestation 10 is 40 trait points, with one check point per rating point.

She edits the ritual through the web (``PATCH /api/magic/rituals/<id>/``) to presence and
Persuasion. The next time she performs the ritual with Hobb it rolls presence and
Persuasion, and neither of the old pair. Her next cast still rolls Manifestation and
Stamina for 40.

* A Magic skill is refused with a 400 on ``skill_id``, and the ritual still rolls the old pair.
* ``check_type_id`` in the body is ignored: the ritual keeps rolling her own check type.

Every roll is read from the game's own seams: the cast through the scene's cast endpoint,
the ritual through the scene action request Hobb accepts.
"""

from __future__ import annotations

from decimal import Decimal
from unittest.mock import patch

from actions.factories import ActionTemplateFactory
from evennia_extensions.factories import RoomProfileFactory
from integration_tests.harness import JourneyCase
from world.checks.models import CheckType, CheckTypeTrait
from world.checks.services import perform_check
from world.checks.test_helpers import force_check_outcome
from world.checks.types import CheckResult
from world.classes.factories import PathFactory
from world.magic.factories import (
    BinaryEffectTypeFactory,
    CharacterAnimaFactory,
    CharacterAuraFactory,
    CharacterResonanceFactory,
    GiftFactory,
    ResonanceFactory,
    SoulfrayConfigFactory,
    TechniqueFactory,
    TechniqueStyleFactory,
    ensure_canonical_affinities,
)
from world.magic.models import Affinity
from world.magic.models.soulfray import AnimaRitualBudgetAward
from world.magic.seeds_cast import get_magic_check_type
from world.magic.services.anima import provision_player_anima_ritual
from world.magic.specialization.services import provision_latent_gift_thread
from world.progression.factories import CharacterPathHistoryFactory
from world.scenes.factories import SceneFactory
from world.scenes.interaction_services import invalidate_active_scene_cache
from world.scenes.tests.cast_test_helpers import grant_technique
from world.skills.factories import MagicSkillFactory, SkillFactory
from world.traits.factories import (
    CharacterTraitValueFactory,
    CheckSystemSetupFactory,
    StatTraitFactory,
    ensure_level_ladder,
)
from world.traits.models import CheckOutcome, PointConversionRange, TraitType
from world.vitals.models import CharacterVitals

CAST_URL = "/api/action-requests/cast/"
ACTION_REQUESTS = "/api/action-requests/"
RITUAL_URL = "/api/magic/rituals/{pk}/"
# What Ysmay holds: her Path's stat and skill, and both pairs her ritual is given.
YSMAYS_RATINGS = {
    "stamina": 30,
    "Manifestation": 10,
    "willpower": 20,
    "Ritualism": 20,
    "presence": 50,
    "Persuasion": 40,
}


class _YsmaysAnimaCheck(JourneyCase):
    """Ysmay on the Path of Steel, her anima ritual (willpower and Ritualism), a technique she
    can cast on herself, and Hobb, who takes part in her ritual."""

    def setUp(self) -> None:
        super().setUp()
        CheckSystemSetupFactory.create()
        ensure_level_ladder()
        self.seed_social_engagement()
        # One check point per rating point, for stats and for skills.
        for trait_type in (TraitType.STAT, TraitType.SKILL):
            PointConversionRange.objects.get_or_create(
                trait_type=trait_type,
                min_value=1,
                defaults={"max_value": 100, "points_per_level": 1},
            )
        Affinity.objects.clear_cache()
        _celestial, primal, _abyssal = ensure_canonical_affinities()
        warmth = ResonanceFactory(name="Warmth", affinity=primal)
        self.traits = {
            "stamina": StatTraitFactory(name="stamina"),
            "willpower": StatTraitFactory(name="willpower"),
            "presence": StatTraitFactory(name="presence"),
            "Ritualism": SkillFactory(name="Ritualism"),
            "Persuasion": SkillFactory(name="Persuasion"),
            "Manifestation": MagicSkillFactory(name="Manifestation"),
        }
        self.willpower, self.presence = self.traits["willpower"], self.traits["presence"]
        self.ritualism, self.persuasion = self.traits["Ritualism"], self.traits["Persuasion"]
        self.weft = MagicSkillFactory(name="Weaving the Weft")
        steel = PathFactory(
            name="Path of Steel",
            style=TechniqueStyleFactory(
                name="Manifestation style", skill=self.traits["Manifestation"]
            ),
            stats=[self.traits["stamina"]],
        )
        gift = GiftFactory()
        self.technique = TechniqueFactory(
            gift=gift,
            intensity=20,
            control=40,
            anima_cost=1,
            effect_type=BinaryEffectTypeFactory(),
            damage_profile=False,
            action_template=ActionTemplateFactory(),
        )
        room = self.make_room("The Lantern")
        self.scene = SceneFactory(location=RoomProfileFactory(objectdb=room), is_active=True)
        invalidate_active_scene_cache(room)
        self.ysmay = self.make_player("Ysmay", room=room)
        self.hobb = self.make_player("Hobb", room=room)
        sheet = self.ysmay.sheet_data
        CharacterPathHistoryFactory(character=sheet, path=steel)
        for name, value in YSMAYS_RATINGS.items():
            CharacterTraitValueFactory(character=sheet, trait=self.traits[name], value=value)
        CharacterAnimaFactory(character=sheet, current=50, maximum=50)
        CharacterVitals.objects.create(
            character_sheet=sheet, health=50, max_health=50, base_max_health=50
        )
        CharacterAuraFactory(character=sheet, celestial="0", primal="100", abyssal="0")
        CharacterResonanceFactory(character_sheet=sheet, resonance=warmth, balance=10)
        provision_latent_gift_thread(sheet, gift, resonances=[warmth])
        grant_technique(sheet.primary_persona, self.technique)
        self.success = CheckOutcome.objects.get(name="Success")
        AnimaRitualBudgetAward.objects.create(outcome_tier=self.success, budget=1)
        SoulfrayConfigFactory(ritual_severity_cost_per_point=1)
        # The ritual is defined after creation (#5210); this is the service that writes one.
        self.ritual = provision_player_anima_ritual(
            self.account_of(self.ysmay),
            sheet,
            sheet.roster_entry,
            ritual_name="Ysmay's Anima Ritual",
            stat=self.willpower,
            skill=self.ritualism,
        )

    def ritual_roll_terms(self) -> set[str]:
        """Ysmay performs her ritual with Hobb, who accepts; the traits its roll weighed."""
        asked = self.api(self.account_of(self.ysmay)).post(
            ACTION_REQUESTS,
            {
                "scene": self.scene.pk,
                "initiator_persona": self.ysmay.sheet_data.primary_persona.pk,
                "target_persona": self.hobb.sheet_data.primary_persona.pk,
                "action_key": "anima_ritual",
            },
            format="json",
        )
        self.assertEqual(asked.status_code, 201, asked.content)
        with (
            force_check_outcome(self.success) as capture,
            self.captureOnCommitCallbacks(execute=True),
        ):
            accepted = self.api(self.account_of(self.hobb)).post(
                f"{ACTION_REQUESTS}{asked.json()['id']}/respond/",
                {"decision": "accept"},
                format="json",
            )
        self.assertEqual(accepted.status_code, 200, accepted.content)
        # The ritual rolls her own check type, never the shared Magic Check.
        rolled = capture.calls[0].check_type
        self.assertEqual(rolled.pk, self.ritual.check_config.check_type_id)
        self.assertEqual(rolled.owner_sheet_id, self.ysmay.sheet_data.pk)
        self.assertNotEqual(rolled, get_magic_check_type())
        return {row.trait.name for row in CheckTypeTrait.objects.filter(check_type=rolled)}

    def cast_roll(self) -> tuple[list[tuple[str, Decimal]], int]:
        """Ysmay casts on herself; the terms her magic check added and its trait points."""
        sheet = self.ysmay.sheet_data
        rolled: list[CheckResult] = []

        def spy(*args, **kwargs) -> CheckResult:
            result = perform_check(*args, **kwargs)
            rolled.append(result)
            return result

        with (
            force_check_outcome(self.success) as capture,
            patch("actions.services.perform_check", side_effect=spy),
            self.captureOnCommitCallbacks(execute=True),
        ):
            response = self.api(self.account_of(self.ysmay)).post(
                CAST_URL,
                {
                    "scene": self.scene.pk,
                    "initiator_persona": sheet.primary_persona.pk,
                    "technique_id": self.technique.pk,
                },
                format="json",
            )
        self.assertEqual(response.status_code, 201, response.data)
        # The cast rolls the shared Magic Check and no check type of her own.
        self.assertEqual(len(rolled), 1)
        self.assertEqual(rolled[0].check_type, get_magic_check_type())
        self.assertFalse([call for call in capture.calls if call.check_type.owner_sheet_id])
        terms = [(term.trait.name, term.weight) for term in capture.calls[0].extra_traits]
        return terms, rolled[0].trait_points

    def assert_the_cast_rolls_the_path(self) -> None:
        """Her magic check: Manifestation and Stamina in full, Stamina 30 plus Manifestation 10."""
        terms, trait_points = self.cast_roll()
        self.assertEqual(terms, [("Manifestation", Decimal("1.00")), ("stamina", Decimal("1.00"))])
        self.assertEqual(trait_points, 40)

    def edit(self, check_config: dict):
        return self.api(self.account_of(self.ysmay)).patch(
            RITUAL_URL.format(pk=self.ritual.pk), {"check_config": check_config}, format="json"
        )


class EditingTheAnimaCheck(_YsmaysAnimaCheck):
    def test_the_ritual_rolls_the_pair_it_was_made_with_and_the_cast_rolls_her_path(self) -> None:
        self.assert_the_cast_rolls_the_path()

        self.assertEqual(self.ritual_roll_terms(), {"willpower", "Ritualism"})

    def test_the_edit_changes_the_rituals_roll_and_not_her_magic_check(self) -> None:
        self.assert_the_cast_rolls_the_path()

        response = self.edit({"stat_id": self.presence.pk, "skill_id": self.persuasion.pk})

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(self.ritual_roll_terms(), {"presence", "Persuasion"})
        self.assert_the_cast_rolls_the_path()

    def test_a_magic_skill_is_refused_and_the_rituals_roll_stays(self) -> None:
        response = self.edit({"skill_id": self.weft.pk})

        self.assertEqual(response.status_code, 400, response.content)
        self.assertIn("skill_id", response.json()["check_config"])
        self.assertEqual(self.ritual_roll_terms(), {"willpower", "Ritualism"})
        self.assert_the_cast_rolls_the_path()

    def test_a_check_type_in_the_body_is_ignored(self) -> None:
        other = CheckType.objects.create(
            name="Some Other Check", category=self.ritual.check_config.check_type.category
        )

        response = self.edit({"check_type_id": other.pk, "skill_id": self.persuasion.pk})

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(self.ritual_roll_terms(), {"willpower", "Persuasion"})
