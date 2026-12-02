"""Changing an anima ritual's statistic and skill changes what she rolls (#5222).

Ysmay's anima ritual was made with willpower and Ritualism. Her casts and her ritual both roll
her own check type (the ritual's ``check_config.check_type``), so the roll is those two traits.
She edits the ritual through the web (``PATCH /api/magic/rituals/<id>/``) to presence and
Persuasion, and the very next cast rolls presence and Persuasion, and neither of the old pair.

* A Magic skill is refused with a 400 on ``skill_id``, and the next cast still rolls the old pair.
* ``check_type_id`` in the body is ignored: the ritual keeps rolling her own check type.
"""

from __future__ import annotations

from actions.factories import ActionTemplateFactory
from integration_tests.harness import JourneyCase
from world.checks.models import CheckType, CheckTypeTrait
from world.checks.test_helpers import force_check_outcome
from world.magic.factories import (
    BinaryEffectTypeFactory,
    CharacterAnimaFactory,
    CharacterAuraFactory,
    CharacterResonanceFactory,
    GiftFactory,
    ResonanceFactory,
    TechniqueFactory,
    ensure_canonical_affinities,
)
from world.magic.models import Affinity
from world.magic.services.anima import provision_player_anima_ritual
from world.magic.specialization.services import provision_latent_gift_thread
from world.scenes.factories import SceneFactory
from world.scenes.tests.cast_test_helpers import grant_technique
from world.skills.factories import MagicSkillFactory, SkillFactory
from world.traits.factories import CheckSystemSetupFactory, StatTraitFactory
from world.traits.models import CheckOutcome
from world.vitals.models import CharacterVitals

CAST_URL = "/api/action-requests/cast/"
RITUAL_URL = "/api/magic/rituals/{pk}/"


class _YsmaysAnimaCheck(JourneyCase):
    """Ysmay, her anima ritual (willpower and Ritualism) and a technique she can cast on herself."""

    def setUp(self) -> None:
        super().setUp()
        CheckSystemSetupFactory.create()
        Affinity.objects.clear_cache()
        _celestial, primal, _abyssal = ensure_canonical_affinities()
        warmth = ResonanceFactory(name="Warmth", affinity=primal)
        self.willpower = StatTraitFactory(name="willpower")
        self.presence = StatTraitFactory(name="presence")
        self.ritualism = SkillFactory(name="Ritualism")
        self.persuasion = SkillFactory(name="Persuasion")
        self.weft = MagicSkillFactory(name="Weaving the Weft")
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
        self.scene = SceneFactory(room=room)
        self.ysmay = self.make_player("Ysmay", room=room)
        sheet = self.ysmay.sheet_data
        CharacterAnimaFactory(character=sheet, current=50, maximum=50)
        CharacterVitals.objects.create(
            character_sheet=sheet, health=50, max_health=50, base_max_health=50
        )
        CharacterAuraFactory(character=sheet, celestial="0", primal="100", abyssal="0")
        CharacterResonanceFactory(character_sheet=sheet, resonance=warmth, balance=10)
        provision_latent_gift_thread(sheet, gift, resonances=[warmth])
        grant_technique(sheet.primary_persona, self.technique)
        self.ritual = provision_player_anima_ritual(
            self.account_of(self.ysmay),
            sheet,
            sheet.roster_entry,
            ritual_name="Ysmay's Anima Ritual",
            stat=self.willpower,
            skill=self.ritualism,
        )

    def roll_terms(self) -> set[str]:
        """The traits her check type weights when she casts: what the roll is made of."""
        sheet = self.ysmay.sheet_data
        with (
            force_check_outcome(CheckOutcome.objects.get(name="Success")) as capture,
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
        # The cast rolls her own check type, which is also the one her ritual rolls.
        own = [call.check_type for call in capture.calls if call.check_type.owner_sheet_id]
        self.assertTrue(own, "the cast did not roll her own check type")
        self.assertEqual(own[0].pk, self.ritual.check_config.check_type_id)
        return {row.trait.name for row in CheckTypeTrait.objects.filter(check_type=own[0])}

    def edit(self, check_config: dict):
        return self.api(self.account_of(self.ysmay)).patch(
            RITUAL_URL.format(pk=self.ritual.pk), {"check_config": check_config}, format="json"
        )


class EditingTheAnimaCheck(_YsmaysAnimaCheck):
    def test_the_next_cast_rolls_the_new_statistic_and_skill(self) -> None:
        self.assertEqual(self.roll_terms(), {"willpower", "Ritualism"})

        response = self.edit({"stat_id": self.presence.pk, "skill_id": self.persuasion.pk})

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(self.roll_terms(), {"presence", "Persuasion"})

    def test_a_magic_skill_is_refused_and_the_roll_stays(self) -> None:
        response = self.edit({"skill_id": self.weft.pk})

        self.assertEqual(response.status_code, 400, response.content)
        self.assertIn("skill_id", response.json()["check_config"])
        self.assertEqual(self.roll_terms(), {"willpower", "Ritualism"})

    def test_a_check_type_in_the_body_is_ignored(self) -> None:
        other = CheckType.objects.create(
            name="Some Other Check", category=self.ritual.check_config.check_type.category
        )

        response = self.edit({"check_type_id": other.pk, "skill_id": self.persuasion.pk})

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(self.roll_terms(), {"willpower", "Persuasion"})
