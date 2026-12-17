"""Journey: a mission's challenge option gates an approach as a challenge in a room does (#5350).

Owner ruling on the #5350 review: "Missions don't count trained ability and never check an
approach's property. Should this PR fix that?" -> yes. A mission beat offers an approach only
when its application aims at a property the challenge carries and a capability source of the
character opens it (``world.mechanics.services.approach_sources``, the gate
``get_available_actions`` uses). Trained ability (``TraitCapabilityDerivation``) is one of those
sources.

The pool is built once in ``setUpTestData``; the class keeps only primary keys and flushes the
identity map on its last line.
"""

from __future__ import annotations

from django.test import tag
from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache

from integration_tests.harness import JourneyCase
from world.checks.factories import CheckTypeFactory
from world.conditions.factories import (
    CapabilityTypeFactory,
    ConditionCapabilityEffectFactory,
    ConditionInstanceFactory,
    ConditionTemplateFactory,
)
from world.mechanics.factories import (
    ApplicationFactory,
    ChallengeApproachFactory,
    ChallengeTemplateFactory,
    ChallengeTemplatePropertyFactory,
    PropertyFactory,
    TraitCapabilityDerivationFactory,
)
from world.missions.constants import OptionKind, OptionSource
from world.missions.factories import (
    MissionNodeFactory,
    MissionOptionFactory,
    MissionOptionRouteFactory,
    MissionTemplateFactory,
)
from world.missions.services.run import staff_assign_mission
from world.seeds.checks import seed_check_resolution_tables
from world.traits.factories import CharacterTraitValueFactory, TraitFactory
from world.traits.models import CheckOutcome

TRAINED = 3


class _TheDrownedBell(JourneyCase):
    """Wren is trained to swim, Cato has the lid-prying gift, Dov has neither."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_check_resolution_tables()
        room = cls.make_room("<The Drowned Bell>")
        wren = cls.make_player("Wren", room=room)
        cato = cls.make_player("Cato", room=room)
        dov = cls.make_player("Dov", room=room)

        swimming = CapabilityTypeFactory(name="<mg swimming>")
        prying = CapabilityTypeFactory(name="<mg prying>")
        swim_skill = TraitFactory(name="<mg swim skill>")
        TraitCapabilityDerivationFactory(trait=swim_skill, capability=swimming, base_value=TRAINED)
        CharacterTraitValueFactory(character=wren.sheet_data, trait=swim_skill, value=1)

        strong = ConditionTemplateFactory(name="<mg Strong Hands>")
        ConditionCapabilityEffectFactory(condition=strong, capability=prying, level_tenths=10)
        ConditionInstanceFactory(target=cato, condition=strong)

        pool = ChallengeTemplateFactory(name="<mg Deep Pool>", severity_level=1)
        pool_mark = PropertyFactory(name="<mg pool mark>")
        lid_mark = PropertyFactory(name="<mg lid mark>")
        ChallengeTemplatePropertyFactory(challenge_template=pool, property=pool_mark)
        # The pool carries the pool mark only; the lid mark is on no part of it.
        swim = ChallengeApproachFactory(
            challenge_template=pool,
            application=ApplicationFactory(
                name="<mg swim way>", capability=swimming, target_property=pool_mark
            ),
            check_type=CheckTypeFactory(name="<mg swim check>"),
            display_name="<Swim down>",
        )
        pry = ChallengeApproachFactory(
            challenge_template=pool,
            application=ApplicationFactory(
                name="<mg pry way>", capability=prying, target_property=lid_mark
            ),
            check_type=CheckTypeFactory(name="<mg pry check>"),
            display_name="<Pry the lid>",
        )

        template = MissionTemplateFactory(name="<The Bell Below>")
        entry = MissionNodeFactory(template=template, key="entry", is_entry=True)
        dest = MissionNodeFactory(template=template, key="dest")
        option = MissionOptionFactory(
            node=entry,
            order=0,
            option_kind=OptionKind.CHECK,
            source_kind=OptionSource.CHALLENGE,
            challenge=pool,
        )
        for outcome in CheckOutcome.objects.all():
            MissionOptionRouteFactory(option=option, outcome_tier=outcome, target_node=dest)

        cls.pks = {"wren": wren.pk, "cato": cato.pk, "dov": dov.pk, "template": template.pk}
        cls.swim_name = swim.display_name
        cls.pry_name = pry.display_name
        flush_cache()

    def beat_for(self, key: str) -> str:
        from world.missions.models import MissionTemplate

        character = ObjectDB.objects.get(pk=self.pks[key])
        template = MissionTemplate.objects.get(pk=self.pks["template"])
        instance = staff_assign_mission(template, character)
        return self.telnet(character, f"mission beat {instance.pk}")


class ATrainedSwimmerIsOfferedTheSwim(_TheDrownedBell):
    @tag("regression")
    def test_regression_trained_ability_opens_the_approach(self) -> None:
        """Regression for #5350. Wren's training in a skill that derives swimming opens the
        swim approach; before, a mission read only her standing capability value, which
        leaves trained ability out, so the beat offered her nothing."""
        beat = self.beat_for("wren")
        self.assertIn(self.swim_name, beat)

    def test_an_untrained_diver_is_not_offered_it(self) -> None:
        beat = self.beat_for("dov")
        self.assertNotIn(self.swim_name, beat)


class AnApproachAimedAtAMissingPropertyIsNotOffered(_TheDrownedBell):
    @tag("regression")
    def test_regression_cato_holds_the_capability_but_the_pool_lacks_the_property(self) -> None:
        """Regression for #5350. Cato's Strong Hands give him the prying capability, but the
        pry approach aims at a property the pool does not carry; a challenge in a room never
        lists it, and neither does a mission beat now. Before, it was offered to him."""
        beat = self.beat_for("cato")
        self.assertNotIn(self.pry_name, beat)
