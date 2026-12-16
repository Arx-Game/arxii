"""Tests for challenge_options_for_character (Phase A, Task A4).

A CHALLENGE-sourced MissionOption references one ChallengeTemplate; the
challenge's ChallengeApproaches contribute options: one per approach the
acting character qualifies for (they hold the approach's
Application.capability) plus every is_default approach (offered to everyone,
capability-independent). Capability ownership is granted the standard way —
an active condition carrying a ConditionCapabilityEffect — mirroring
test_resolvers.ConditionCapabilityResolverTests.
"""

from django.test import TestCase

from evennia_extensions.factories import CharacterFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.conditions.factories import (
    CapabilityTypeFactory,
    ConditionCapabilityEffectFactory,
    ConditionInstanceFactory,
    ConditionTemplateFactory,
)
from world.magic.factories import (
    CharacterTechniqueFactory,
    TechniqueCapabilityGrantFactory,
    TechniqueFactory,
)
from world.mechanics.factories import (
    ApplicationFactory,
    ChallengeApproachFactory,
    ChallengeTemplateFactory,
    ChallengeTemplatePropertyFactory,
)
from world.missions.services.challenge_options import challenge_options_for_character
from world.traits.factories import ensure_level_ladder


def approach_on(challenge, **kwargs):
    """An approach of ``challenge`` whose application aims at a property the challenge carries."""
    approach = ChallengeApproachFactory(challenge_template=challenge, **kwargs)
    ChallengeTemplatePropertyFactory(
        challenge_template=challenge, property=approach.application.target_property
    )
    return approach


class ChallengeOptionsForCharacterTests(TestCase):
    """Capability gating, is_default inclusion, and carried flags."""

    @classmethod
    def setUpTestData(cls) -> None:
        ensure_level_ladder()
        cls.challenge = ChallengeTemplateFactory(name="The Pit", severity_level=2)

        # char_with holds two capabilities, each granted by an active
        # condition; char_without holds none.
        cls.char_with = CharacterFactory()
        CharacterSheetFactory(character=cls.char_with)
        cls.cap_climb = CapabilityTypeFactory(name="co-climbing")
        climb_condition = ConditionTemplateFactory(name="co-Wall Crawler")
        ConditionCapabilityEffectFactory(
            condition=climb_condition, capability=cls.cap_climb, level_tenths=10
        )
        ConditionInstanceFactory(target=cls.char_with, condition=climb_condition)
        cls.cap_fly = CapabilityTypeFactory(name="co-flight")
        fly_condition = ConditionTemplateFactory(name="co-Winged")
        ConditionCapabilityEffectFactory(
            condition=fly_condition, capability=cls.cap_fly, level_tenths=10
        )
        ConditionInstanceFactory(target=cls.char_with, condition=fly_condition)

        cls.char_without = CharacterFactory()
        CharacterSheetFactory(character=cls.char_without)

        # Three approaches: capability-keyed, capability-keyed + auto-success,
        # and an is_default fallback anyone may attempt.
        cls.approach_climb = approach_on(
            cls.challenge,
            application=ApplicationFactory(name="co-app-climb", capability=cls.cap_climb),
            display_name="Scale the wall",
        )
        cls.approach_fly = approach_on(
            cls.challenge,
            application=ApplicationFactory(name="co-app-fly", capability=cls.cap_fly),
            auto_succeeds=True,
            display_name="Fly out",
        )
        cls.approach_default = approach_on(
            cls.challenge,
            is_default=True,
            display_name="Climb bare-handed",
        )

    def test_character_with_capabilities_gets_every_approach(self) -> None:
        options = challenge_options_for_character(self.challenge, self.char_with)
        self.assertEqual(
            {o.approach.pk for o in options},
            {self.approach_climb.pk, self.approach_fly.pk, self.approach_default.pk},
        )

    def test_character_without_capabilities_gets_only_default(self) -> None:
        options = challenge_options_for_character(self.challenge, self.char_without)
        self.assertEqual([o.approach.pk for o in options], [self.approach_default.pk])

    def test_qualifies_via_non_condition_capability_source(self) -> None:
        """#1010: qualification uses the effective capability value, so a
        capability possessed via a non-condition source (here an innate
        baseline; also covers distinction/equipment/role-passive grants)
        qualifies an approach — not only condition-granted capabilities."""
        cap_swim = CapabilityTypeFactory(name="co-swim", innate_level_tenths=10)
        approach_swim = approach_on(
            self.challenge,
            application=ApplicationFactory(name="co-app-swim", capability=cap_swim),
            display_name="Swim across",
        )
        # char_without holds no conditions; the innate baseline qualifies it.
        options = challenge_options_for_character(self.challenge, self.char_without)
        self.assertIn(approach_swim.pk, {o.approach.pk for o in options})

    def test_auto_succeeds_is_carried_and_gated_by_capability(self) -> None:
        # auto_succeeds rides onto the option; it does NOT bypass the
        # capability gate — only is_default does.
        with_options = {
            o.approach.pk: o
            for o in challenge_options_for_character(self.challenge, self.char_with)
        }
        self.assertTrue(with_options[self.approach_fly.pk].auto_succeeds)
        self.assertFalse(with_options[self.approach_climb.pk].auto_succeeds)
        without = challenge_options_for_character(self.challenge, self.char_without)
        self.assertNotIn(self.approach_fly.pk, {o.approach.pk for o in without})

    def test_difficulty_is_the_challenge_severity_levels_baseline(self) -> None:
        options = challenge_options_for_character(self.challenge, self.char_with)
        self.assertTrue(options)
        # level 2's baseline
        self.assertTrue(all(o.difficulty == 26 for o in options))

    def test_option_carries_check_type_and_owner(self) -> None:
        [option] = challenge_options_for_character(self.challenge, self.char_without)
        self.assertEqual(option.approach, self.approach_default)
        self.assertEqual(option.check_type, self.approach_default.check_type)
        self.assertEqual(option.owner, self.char_without)

    def test_empty_when_no_default_and_no_capability_match(self) -> None:
        bare_challenge = ChallengeTemplateFactory(name="Sealed Vault")
        approach_on(
            bare_challenge,
            application=ApplicationFactory(
                name="co-app-locked",
                capability=CapabilityTypeFactory(name="co-lockpicking"),
            ),
        )
        self.assertEqual(challenge_options_for_character(bare_challenge, self.char_without), [])

    def test_challenge_with_no_approaches_yields_no_options(self) -> None:
        empty_challenge = ChallengeTemplateFactory(name="Featureless Wall")
        self.assertEqual(challenge_options_for_character(empty_challenge, self.char_with), [])

    def test_is_default_combined_with_auto_succeeds(self) -> None:
        # The two flags are orthogonal: a is_default + auto_succeeds approach
        # reaches everyone (capability gate skipped via is_default) AND
        # carries the auto_succeeds flag forward to the resolver.
        miracle = approach_on(
            self.challenge,
            is_default=True,
            auto_succeeds=True,
            display_name="Miracle",
        )
        options = challenge_options_for_character(self.challenge, self.char_without)
        by_approach = {o.approach.pk: o for o in options}
        self.assertIn(miracle.pk, by_approach)
        self.assertTrue(by_approach[miracle.pk].auto_succeeds)


class ChallengeOptionsTechniqueGrantTests(TestCase):
    """#2504: journey B — an approach's capability requirement can be met by
    a technique-granted capability (folded into
    ``get_effective_capability_value`` by the agency oracle), not only
    conditions/innate baseline (see
    ``test_qualifies_via_non_condition_capability_source`` above for the
    innate-baseline direction). Exercises the real
    ``challenge_options_for_character`` service path."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.challenge = ChallengeTemplateFactory(name="tf-The Vault")
        cls.cap = CapabilityTypeFactory(name="tf-lockpicking", innate_level_tenths=0)
        cls.technique = TechniqueFactory(name="tf-Arcane Unlock", intensity=1)
        cls.grant = TechniqueCapabilityGrantFactory(
            technique=cls.technique, capability=cls.cap, base_value=5, intensity_multiplier=0
        )
        cls.approach = approach_on(
            cls.challenge,
            application=ApplicationFactory(name="tf-app-unlock", capability=cls.cap),
            display_name="Unlock arcanely",
        )
        cls.character = CharacterSheetFactory().character
        CharacterSheetFactory(character=cls.character)

    def test_ineligible_for_bare_character(self) -> None:
        options = challenge_options_for_character(self.challenge, self.character)
        self.assertNotIn(self.approach.pk, {o.approach.pk for o in options})

    def test_eligible_once_granting_technique_is_known(self) -> None:
        CharacterTechniqueFactory(character=self.character.sheet_data, technique=self.technique)
        options = challenge_options_for_character(self.challenge, self.character)
        self.assertIn(self.approach.pk, {o.approach.pk for o in options})
