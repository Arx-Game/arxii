"""Standoff verbs: read, press, terms, fight and share an angle."""

from dataclasses import replace
from unittest.mock import patch

from django.test import TestCase

from world.checks.factories import CheckTypeFactory
from world.checks.social_target import SocialDifficulty
from world.checks.test_helpers import make_check_result
from world.checks.types import CheckResult
from world.combat.constants import CauseKind, OpponentStatus, OpponentTier
from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
    CreatureTemplateFactory,
    seed_scaling_defaults,
)
from world.conditions.factories import ConditionTemplateFactory
from world.conditions.models import ConditionInstance
from world.mechanics.factories import ApplicationFactory
from world.species.factories import make_language_with_target
from world.standoffs.constants import DriveStrength, RevealKind, StandoffGroupState, TermsEffect
from world.standoffs.factories import (
    CreatureDriveFactory,
    FactionRuleFactory,
    StandoffApproachFactory,
    StandoffRevealFactory,
    StandoffTermsFactory,
    restamp_from_templates,
)
from world.standoffs.models import StandoffAngleShare, StandoffConfig, StandoffReveal
from world.standoffs.services.force import evaluate_causes
from world.standoffs.services.state import is_in_standoff, open_standoff
from world.standoffs.services.verbs import (
    press_difficulty,
    standoff_fight,
    standoff_press,
    standoff_read,
    standoff_share_angle,
    standoff_terms,
)
from world.traits.factories import CharacterTraitValueFactory, CheckOutcomeFactory

CHECK = "world.standoffs.services.verbs.perform_check"
SOCIAL = "world.standoffs.services.verbs.social_target_difficulty"


def forced(level: int) -> CheckResult:
    """A roll landing at ``level``, with the check it rolled, as ``perform_check`` returns."""
    outcome = CheckOutcomeFactory(name=f"Forced tier {level}", success_level=level)
    return replace(make_check_result(level), outcome=outcome)


def win(group, outcome=None):
    """Set up earned terms for tests of selection alone."""
    group.progress = 2
    group.winning_outcome = outcome or forced(1).outcome
    group.save(update_fields=["progress", "winning_outcome"])


def later(steps=1):
    """Move the next attempt beyond the initial cooldown."""
    from datetime import timedelta

    from django.utils import timezone

    return patch(
        "django.utils.timezone.now", return_value=timezone.now() + timedelta(seconds=61 * steps)
    )


class VerbBase(TestCase):
    def setUp(self) -> None:
        # setUp, not setUpTestData: tests mutate groups, opponents and the config.
        seed_scaling_defaults()
        self.encounter = CombatEncounterFactory()
        self.participant = CombatParticipantFactory(encounter=self.encounter)
        self.template = CreatureTemplateFactory(tier=OpponentTier.MOOK, cause=CauseKind.NONE)
        self.members = [
            CombatOpponentFactory(
                encounter=self.encounter, creature_template=self.template, level=2
            )
            for _ in range(2)
        ]
        self.config = StandoffConfig.load()
        self.config.read_check_type = CheckTypeFactory()
        self.config.terms_check_type = CheckTypeFactory()
        self.config.pass_condition = ConditionTemplateFactory()
        self.config.turn_condition = ConditionTemplateFactory()
        self.config.save()
        self.group = open_standoff(self.encounter)[0]


class ReadTests(VerbBase):
    def setUp(self) -> None:
        super().setUp()
        self.template.cause = CauseKind.PREDATION
        self.template.save(update_fields=["cause"])
        restamp_from_templates(self.encounter)
        self.drive = CreatureDriveFactory(
            creature_template=self.template, strength=DriveStrength.MAJOR
        )
        restamp_from_templates(self.encounter)

    def test_success_reveals_the_focus(self) -> None:
        with patch(CHECK, return_value=forced(1)):
            result = standoff_read(self.participant, self.group, focus_kind=RevealKind.CAUSE)
        self.assertTrue(result.success)
        self.assertEqual([r.kind for r in result.revealed], [RevealKind.CAUSE])

    def test_success_focus_on_a_drive(self) -> None:
        with patch(CHECK, return_value=forced(1)):
            result = standoff_read(
                self.participant,
                self.group,
                focus_kind=RevealKind.DRIVE,
                focus_property_id=self.drive.property_id,
            )
        self.assertEqual([r.drive_id for r in result.revealed], [self.drive.property_id])

    def test_success_drive_focus_without_an_id_reveals_the_strongest_drive(self) -> None:
        CreatureDriveFactory(creature_template=self.template, strength=DriveStrength.MINOR)
        restamp_from_templates(self.encounter)
        with patch(CHECK, return_value=forced(1)):
            result = standoff_read(self.participant, self.group, focus_kind=RevealKind.DRIVE)
        self.assertEqual([r.drive_id for r in result.revealed], [self.drive.property_id])

    def test_partial_reveals_exactly_one(self) -> None:
        with patch(CHECK, return_value=forced(0)):
            result = standoff_read(self.participant, self.group)
        self.assertEqual(len(result.revealed), 1)

    def test_critical_reveals_everything(self) -> None:
        with patch(CHECK, return_value=forced(2)):
            result = standoff_read(self.participant, self.group)
        self.assertEqual({r.kind for r in result.revealed}, {RevealKind.CAUSE, RevealKind.DRIVE})

    def test_failure_reveals_nothing(self) -> None:
        with patch(CHECK, return_value=forced(-1)):
            result = standoff_read(self.participant, self.group)
        self.assertFalse(result.success)
        self.assertFalse(StandoffReveal.objects.exists())

    def test_nothing_hidden_is_refused_without_a_roll(self) -> None:
        StandoffRevealFactory(group=self.group, kind=RevealKind.CAUSE)
        StandoffRevealFactory(group=self.group, kind=RevealKind.DRIVE, drive=self.drive.property)
        with patch(CHECK) as roll:
            result = standoff_read(self.participant, self.group)
        self.assertFalse(result.success)
        roll.assert_not_called()

    def test_unmatched_faction_rule_is_not_hidden_for_the_party(self) -> None:
        # A rule needing a species no participant has never shows up as readable.
        FactionRuleFactory(
            creature_template=self.template,
            rule={"leaf": "has_species", "params": {"species_id": 999999}},
        )
        with patch(CHECK, return_value=forced(2)):
            result = standoff_read(self.participant, self.group)
        self.assertNotIn(RevealKind.FACTION_RULE, {r.kind for r in result.revealed})


class PressTests(VerbBase):
    def setUp(self) -> None:
        super().setUp()
        self.approach = StandoffApproachFactory()

    def test_success_moves_toward_agreement(self) -> None:
        with patch(CHECK, return_value=forced(1)):
            result = standoff_press(self.participant, self.group, self.approach)
        self.assertTrue(result.success)
        self.group.refresh_from_db()
        self.assertEqual(self.group.progress, 1)

    def test_a_critical_press_freezes_at_agreement(self) -> None:
        with patch(CHECK, return_value=forced(2)) as check:
            first = standoff_press(self.participant, self.group, self.approach)
            with later():
                second = standoff_press(self.participant, self.group, self.approach)
        self.assertIn("Read the group", first.message)
        self.assertFalse(second.success)
        check.assert_called_once()
        self.group.refresh_from_db()
        self.assertEqual(self.group.progress, 2)
        self.assertEqual(self.group.winning_outcome, check.return_value.outcome)

    def test_attempt_clock_and_signed_progress(self) -> None:
        with patch(CHECK, side_effect=[forced(1), forced(-1)]) as check:
            standoff_press(self.participant, self.group, self.approach)
            denied = standoff_press(self.participant, self.group, self.approach)
            self.assertFalse(denied.success)
            with later():
                standoff_press(self.participant, self.group, self.approach)
        self.assertEqual(check.call_count, 2)
        self.group.refresh_from_db()
        self.assertEqual(self.group.progress, 0)

    def test_refusal_resets_only_on_next_legal_press(self) -> None:
        with patch(CHECK, side_effect=[forced(-2), forced(1)]) as check:
            first = standoff_press(self.participant, self.group, self.approach)
            self.assertIn("refuse", first.message)
            self.assertEqual(self.group.progress, -2)
            standoff_press(self.participant, self.group, self.approach)
            self.assertEqual(self.group.progress, -2)
            with later():
                standoff_press(self.participant, self.group, self.approach)
        self.assertEqual(check.call_count, 2)
        self.assertEqual(self.group.progress, 1)

    def test_last_group_emptied_completes_the_standoff(self) -> None:
        for member in self.members:
            member.status = OpponentStatus.FLED
            member.save(update_fields=["status"])
        with patch("world.standoffs.services.routing.complete_standoff") as complete:
            self.assertFalse(evaluate_causes(self.encounter))
        complete.assert_called_once_with(self.encounter)
        self.group.refresh_from_db()
        self.assertEqual(self.group.state, StandoffGroupState.SETTLED)

    def test_botch_emboldens(self) -> None:
        with patch(CHECK, return_value=forced(-2)):
            standoff_press(self.participant, self.group, self.approach)
        self.group.refresh_from_db()
        self.assertEqual(self.group.emboldened_bands, self.config.botch_force_bands)

    def test_morale_damaging_approach_wears_down_members(self) -> None:
        self.approach.damages_morale = True
        self.approach.save(update_fields=["damages_morale"])
        before = self.members[0].morale
        with patch(CHECK, return_value=forced(1)):
            standoff_press(self.participant, self.group, self.approach)
        self.members[0].refresh_from_db()
        self.assertLess(self.members[0].morale, before)

    def test_refused_after_the_fight_began_without_a_roll(self) -> None:
        standoff_fight(self.participant, self.encounter)
        with patch(CHECK) as roll:
            result = standoff_press(self.participant, self.group, self.approach)
        self.assertFalse(result.success)
        roll.assert_not_called()

    def test_refused_on_a_settled_group_without_a_roll(self) -> None:
        self.group.state = StandoffGroupState.SETTLED
        self.group.save(update_fields=["state"])
        with patch(CHECK) as roll:
            result = standoff_press(self.participant, self.group, self.approach)
        self.assertFalse(result.success)
        roll.assert_not_called()

    def test_a_drive_the_approach_targets_is_passed_as_a_hit(self) -> None:
        drive = CreatureDriveFactory(creature_template=self.template, strength=DriveStrength.MAJOR)
        restamp_from_templates(self.encounter)
        ApplicationFactory(capability=self.approach.capability, target_property=drive.property)
        with (
            patch(CHECK, return_value=forced(0)),
            patch(SOCIAL, return_value=SocialDifficulty(difficulty=5)) as graded,
        ):
            standoff_press(self.participant, self.group, self.approach)
        hits = graded.call_args.kwargs["drive_hits"]
        self.assertEqual([(h.label, h.strength) for h in hits], [(drive.property.name, 2)])

    def test_hidden_drive_still_eases_but_is_not_named(self) -> None:
        drive = CreatureDriveFactory(creature_template=self.template, strength=DriveStrength.MAJOR)
        restamp_from_templates(self.encounter)
        ApplicationFactory(capability=self.approach.capability, target_property=drive.property)
        with patch(CHECK, return_value=forced(1)):
            hidden = standoff_press(self.participant, self.group, self.approach)
        self.assertNotIn(drive.property.name, hidden.message)
        self.assertEqual(
            press_difficulty(
                self.group, self.participant.character_sheet, self.approach
            ).eased_bands,
            2,
        )
        StandoffRevealFactory(group=self.group, kind=RevealKind.DRIVE, drive=drive.property)
        with later(), patch(CHECK, return_value=forced(1)):
            shown = standoff_press(self.participant, self.group, self.approach)
        self.assertIn(drive.property.name, shown.message)

    def test_botch_can_tip_a_predator_into_a_fight(self) -> None:
        self.template.cause = CauseKind.PREDATION
        self.template.save(update_fields=["cause"])
        restamp_from_templates(self.encounter)
        with (
            patch(CHECK, return_value=forced(-2)),
            patch("world.standoffs.services.verbs.evaluate_causes", return_value=True),
        ):
            result = standoff_press(self.participant, self.group, self.approach)
        self.assertTrue(result.fight_started)


class TermsTests(VerbBase):
    def setUp(self) -> None:
        super().setUp()
        self.terms = StandoffTermsFactory(effect=TermsEffect.PASS)

        win(self.group)

    def test_success_settles_and_applies_the_pass_condition(self) -> None:
        other = CreatureTemplateFactory(cause=CauseKind.NONE)
        CombatOpponentFactory(encounter=self.encounter, creature_template=other)
        self.group.refresh_from_db()
        from world.standoffs.models import StandoffGroup

        StandoffGroup.objects.create(encounter=self.encounter, creature_template=other)
        with patch(CHECK, return_value=forced(1)):
            result = standoff_terms(self.participant, self.group, self.terms)
        self.assertTrue(result.settled)
        self.group.refresh_from_db()
        self.assertEqual(self.group.state, StandoffGroupState.SETTLED)
        self.assertEqual(self.group.settled_outcome.success_level, 1)
        for member in self.members:
            self.assertTrue(
                ConditionInstance.objects.filter(
                    target=member.objectdb, condition=self.config.pass_condition
                ).exists()
            )
        self.assertTrue(is_in_standoff(self.encounter))

    def test_only_a_winning_group_can_select(self) -> None:
        self.group.winning_outcome = None
        self.group.save()
        with patch(CHECK) as check:
            result = standoff_terms(self.participant, self.group, self.terms)
        check.assert_not_called()
        self.assertFalse(result.success)
        self.assertEqual(self.group.state, StandoffGroupState.OPEN)

    def test_flee_sends_members_away(self) -> None:
        terms = StandoffTermsFactory(effect=TermsEffect.FLEE)
        with patch(CHECK, return_value=forced(1)):
            standoff_terms(self.participant, self.group, terms)
        for member in self.members:
            member.refresh_from_db()
            self.assertEqual(member.status, OpponentStatus.FLED)

    def test_required_unrevealed_drive_is_refused_without_a_roll(self) -> None:
        drive = CreatureDriveFactory(creature_template=self.template)
        restamp_from_templates(self.encounter)
        terms = StandoffTermsFactory(required_drive=drive.property)
        with patch(CHECK) as roll:
            result = standoff_terms(self.participant, self.group, terms)
        self.assertFalse(result.success)
        roll.assert_not_called()
        StandoffRevealFactory(group=self.group, kind=RevealKind.DRIVE, drive=drive.property)
        with patch(CHECK, return_value=forced(1)):
            self.assertTrue(standoff_terms(self.participant, self.group, terms).success)

    def test_second_terms_on_a_settled_group_is_refused(self) -> None:
        other = CreatureTemplateFactory(cause=CauseKind.NONE)
        CombatOpponentFactory(encounter=self.encounter, creature_template=other)
        from world.standoffs.models import StandoffGroup

        StandoffGroup.objects.create(encounter=self.encounter, creature_template=other)
        with patch(CHECK, return_value=forced(1)):
            standoff_terms(self.participant, self.group, self.terms)
        with patch(CHECK) as roll:
            second = standoff_terms(self.participant, self.group, self.terms)
        self.assertFalse(second.success)
        roll.assert_not_called()

    def test_combat_clears_selection(self) -> None:
        standoff_fight(self.participant, self.encounter)
        self.group.refresh_from_db()
        self.assertIsNone(self.group.winning_outcome)
        self.assertFalse(standoff_terms(self.participant, self.group, self.terms).settled)

    def test_settling_every_group_completes_as_a_victory(self) -> None:
        with patch(CHECK, return_value=forced(1)):
            result = standoff_terms(self.participant, self.group, self.terms)
        self.assertTrue(result.settled)
        self.encounter.refresh_from_db()
        from world.combat.constants import EncounterOutcome

        self.assertEqual(self.encounter.outcome, EncounterOutcome.VICTORY)


class FightTests(VerbBase):
    def test_fight_breaks_the_standoff(self) -> None:
        result = standoff_fight(self.participant, self.encounter)
        self.assertTrue(result.fight_started)
        self.encounter.refresh_from_db()
        self.assertFalse(is_in_standoff(self.encounter))
        self.assertIs(self.encounter.initiated_by_pc_side, True)

    def test_second_fight_is_refused(self) -> None:
        standoff_fight(self.participant, self.encounter)
        self.assertFalse(standoff_fight(self.participant, self.encounter).success)

    def test_terms_after_the_fight_are_refused(self) -> None:
        standoff_fight(self.participant, self.encounter)
        with patch(CHECK) as roll:
            result = standoff_terms(
                self.participant, self.group, StandoffTermsFactory(effect=TermsEffect.PASS)
            )
        self.assertFalse(result.success)
        roll.assert_not_called()


class ShareAngleTests(VerbBase):
    def test_matching_rule_is_shared_once(self) -> None:
        rule = FactionRuleFactory(creature_template=self.template, rule={})
        self.assertTrue(standoff_share_angle(self.participant, self.group, rule).success)
        standoff_share_angle(self.participant, self.group, rule)
        self.assertEqual(StandoffAngleShare.objects.count(), 1)

    def test_rule_that_does_not_match_is_refused(self) -> None:
        rule = FactionRuleFactory(
            creature_template=self.template,
            rule={"leaf": "has_species", "params": {"species_id": 999999}},
        )
        self.assertFalse(standoff_share_angle(self.participant, self.group, rule).success)
        self.assertFalse(StandoffAngleShare.objects.exists())


class ActingOnAnAngleRevealsItTests(VerbBase):
    """A press or terms that a faction rule shifted shares that angle with the group."""

    def setUp(self) -> None:
        super().setUp()
        self.approach = StandoffApproachFactory()
        self.terms = StandoffTermsFactory(effect=TermsEffect.PASS)

    def _shares(self) -> int:
        return StandoffAngleShare.objects.filter(group=self.group).count()

    def test_press_shifted_by_a_rule_shares_it(self) -> None:
        rule = FactionRuleFactory(
            creature_template=self.template, rule={}, difficulty_shift_bands=-1
        )
        with patch(CHECK, return_value=forced(1)):
            standoff_press(self.participant, self.group, self.approach)
        share = StandoffAngleShare.objects.get(group=self.group)
        self.assertEqual(share.faction_rule, rule)
        self.assertEqual(share.character_sheet, self.participant.character_sheet)

    def test_press_with_an_inert_rule_shares_nothing(self) -> None:
        FactionRuleFactory(creature_template=self.template, rule={})
        with patch(CHECK, return_value=forced(1)):
            standoff_press(self.participant, self.group, self.approach)
        self.assertEqual(self._shares(), 0)

    def test_press_hitting_a_rules_drive_shares_it(self) -> None:
        drive = CreatureDriveFactory(creature_template=self.template, strength=DriveStrength.MINOR)
        restamp_from_templates(self.encounter)
        ApplicationFactory(capability=self.approach.capability, target_property=drive.property)
        rule = FactionRuleFactory(
            creature_template=self.template, rule={}, drive=drive.property, drive_shift=1
        )
        with patch(CHECK, return_value=forced(1)):
            standoff_press(self.participant, self.group, self.approach)
        shared = list(StandoffAngleShare.objects.values_list("faction_rule", flat=True))
        self.assertEqual(shared, [rule.pk])

    def test_press_aimed_at_a_drive_the_rule_weakened_to_zero_still_shares(self) -> None:
        drive = CreatureDriveFactory(creature_template=self.template, strength=DriveStrength.MINOR)
        restamp_from_templates(self.encounter)
        ApplicationFactory(capability=self.approach.capability, target_property=drive.property)
        rule = FactionRuleFactory(
            creature_template=self.template, rule={}, drive=drive.property, drive_shift=-1
        )
        with patch(CHECK, return_value=forced(1)):
            standoff_press(self.participant, self.group, self.approach)
        shared = list(StandoffAngleShare.objects.values_list("faction_rule", flat=True))
        self.assertEqual(shared, [rule.pk])

    def test_a_rule_naming_a_drive_with_no_shift_shares_nothing(self) -> None:
        drive = CreatureDriveFactory(creature_template=self.template, strength=DriveStrength.MINOR)
        restamp_from_templates(self.encounter)
        ApplicationFactory(capability=self.approach.capability, target_property=drive.property)
        FactionRuleFactory(
            creature_template=self.template, rule={}, drive=drive.property, drive_shift=0
        )
        with patch(CHECK, return_value=forced(1)):
            standoff_press(self.participant, self.group, self.approach)
        self.assertEqual(self._shares(), 0)

    def test_press_missing_a_rules_drive_shares_nothing(self) -> None:
        drive = CreatureDriveFactory(creature_template=self.template, strength=DriveStrength.MINOR)
        restamp_from_templates(self.encounter)
        FactionRuleFactory(
            creature_template=self.template, rule={}, drive=drive.property, drive_shift=1
        )
        with patch(CHECK, return_value=forced(1)):
            standoff_press(self.participant, self.group, self.approach)
        self.assertEqual(self._shares(), 0)

    def test_no_terms_roll_shares_a_new_angle(self) -> None:
        FactionRuleFactory(creature_template=self.template, rule={}, difficulty_shift_bands=1)
        with patch(CHECK, return_value=forced(-1)):
            standoff_terms(self.participant, self.group, self.terms)
        self.assertEqual(self._shares(), 0)

    def test_a_refused_verb_shares_nothing(self) -> None:
        FactionRuleFactory(creature_template=self.template, rule={}, difficulty_shift_bands=1)
        standoff_fight(self.participant, self.encounter)
        standoff_press(self.participant, self.group, self.approach)
        self.assertEqual(self._shares(), 0)


class ResultMessageTests(VerbBase):
    """Messages name the outcome word, and a press names the new terms ease."""

    def setUp(self) -> None:
        super().setUp()
        self.approach = StandoffApproachFactory()
        self.terms = StandoffTermsFactory(effect=TermsEffect.PASS)

    def test_press_names_both_endpoints(self) -> None:
        with patch(CHECK, return_value=forced(1)):
            first = standoff_press(self.participant, self.group, self.approach)
        self.assertIn("Refusal 1 Agreement", first.message)

    def test_a_failed_verbal_press_speaks_of_words(self) -> None:
        verbal = StandoffApproachFactory(is_verbal=True)
        self.template.language = make_language_with_target("Verb test tongue")[0]
        self.template.save(update_fields=["language"])
        CharacterTraitValueFactory(
            character=self.participant.character_sheet,
            trait=self.template.language.trait,
            value=30,
        )
        with patch(CHECK, return_value=forced(-1)):
            failed = standoff_press(self.participant, self.group, verbal)
        self.assertIn("Failure. Your words do not move them.", failed.message)

    def test_press_failure_and_botch_name_the_outcome(self) -> None:
        with patch(CHECK, return_value=forced(-1)):
            failed = standoff_press(self.participant, self.group, self.approach)
        with later(), patch(CHECK, return_value=forced(-2)):
            botched = standoff_press(self.participant, self.group, self.approach)
        self.assertIn("Failure. It does not move them.", failed.message)
        self.assertIn("Critical failure. It goes badly; they grow bolder.", botched.message)

    def test_read_names_the_outcome(self) -> None:
        # A cause to read, which the party outweighs: a read also tests the cause.
        self.template.cause = CauseKind.PREDATION
        self.template.cause_margin_percent = -99
        self.template.save(update_fields=["cause", "cause_margin_percent"])
        restamp_from_templates(self.encounter)
        with patch(CHECK, return_value=forced(-1)):
            missed = standoff_read(self.participant, self.group)
        self.assertEqual(missed.message, "You study them. Failure. You learn nothing.")
        with patch(CHECK, return_value=forced(1)):
            result = standoff_read(self.participant, self.group)
        self.assertEqual(result.message, "You study them. Success.")

    def test_terms_name_the_choice_without_repeating_the_roll(self) -> None:
        win(self.group)
        with patch(CHECK) as check:
            accepted = standoff_terms(self.participant, self.group, self.terms)
        check.assert_not_called()
        self.assertEqual(accepted.message, "They accept.")


class TermsDescriptionMessageTests(VerbBase):
    def test_success_message_uses_the_terms_description_when_set(self) -> None:
        win(self.group)
        terms = StandoffTermsFactory(effect=TermsEffect.PASS, description="PLACEHOLDER they go")
        with patch(CHECK, return_value=forced(1)):
            result = standoff_terms(self.participant, self.group, terms)
        self.assertEqual(result.message, "PLACEHOLDER they go")


class TermsTheaterTests(VerbBase):
    def setUp(self) -> None:
        super().setUp()
        self.terms = StandoffTermsFactory(effect=TermsEffect.PASS)

    def test_selection_does_not_roll_or_spend_again(self) -> None:
        win(self.group)
        with (
            patch(CHECK) as roll,
            patch("world.standoffs.services.verbs.spend_contributing_conditions") as spend,
        ):
            accepted = standoff_terms(self.participant, self.group, self.terms)
        self.assertTrue(accepted.settled)
        self.assertIsNone(accepted.check_result)
        roll.assert_not_called()
        spend.assert_not_called()
