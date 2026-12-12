"""The per-viewer standoff payload: what each participant may see, and nothing more."""

from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from evennia_extensions.factories import CharacterFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.constants import ModifierLane, ModifierSourceKind
from world.checks.factories import CheckTypeFactory
from world.checks.modifier_models import ModifierTaper
from world.checks.services import _compute_check_breakdown, collect_check_modifiers
from world.checks.types import ModifierBreakdown, ModifierContribution
from world.combat.constants import CauseKind, OpponentTier
from world.combat.factories import (
    CombatOpponentFactory,
    CombatParticipantFactory,
    CreatureTemplateFactory,
    seed_scaling_defaults,
)
from world.combat.tests.test_views import CombatEncounterViewSetTestBase
from world.conditions.factories import (
    ConditionCheckModifierFactory,
    ConditionInstanceFactory,
    ConditionTemplateFactory,
)
from world.mechanics.factories import ApplicationFactory, ModifierTargetFactory
from world.species.factories import SpeciesFactory
from world.standoffs.constants import DriveStrength, RevealKind
from world.standoffs.factories import (
    CreatureDriveFactory,
    FactionRuleFactory,
    StandoffApproachFactory,
    StandoffCauseGlossFactory,
    StandoffGroupFactory,
    StandoffRevealFactory,
    StandoffTermsFactory,
    restamp_from_templates,
)
from world.standoffs.models import (
    StandoffAngleShare,
    StandoffApproach,
    StandoffConfig,
    StandoffGroup,
    StandoffTerms,
)
from world.standoffs.services.describe import HIDDEN_FACTION_RULE_LINE
from world.standoffs.services.state import open_standoff
from world.standoffs.services.view import build_standoff_view
from world.standoffs.tests.test_verbs import VerbBase

PREVIEW = "world.checks.display._compute_check_breakdown"


def points_at(rank_gap: int, word: str = "Normal") -> SimpleNamespace:
    """What the card's roll math returns for a check the chart ``word`` reads at ``rank_gap``."""
    standing = SimpleNamespace(
        chart=SimpleNamespace(name=word),
        chart_difference=rank_gap,
        slid=SimpleNamespace(bands=[]),
    )
    return SimpleNamespace(standing=standing)


class ViewBase(VerbBase):
    def setUp(self) -> None:
        super().setUp()
        self.species = SpeciesFactory()
        self.sheet_a = CharacterSheetFactory(character=CharacterFactory(), species=self.species)
        self.sheet_b = CharacterSheetFactory(character=CharacterFactory(), species=SpeciesFactory())
        self.part_a = CombatParticipantFactory(
            encounter=self.encounter, character_sheet=self.sheet_a
        )
        self.part_b = CombatParticipantFactory(
            encounter=self.encounter, character_sheet=self.sheet_b
        )
        self.rule = FactionRuleFactory(
            creature_template=self.template,
            rule={"leaf": "has_species", "params": {"species_id": self.species.pk}},
            angle_text="PLACEHOLDER angle A",
            revealed_text="PLACEHOLDER detail A",
        )

    def view_for(self, sheet):
        return build_standoff_view(self.encounter, sheet)


class AnglePrivacyTests(ViewBase):
    def test_own_angle_shown_to_its_owner_only(self) -> None:
        view_a = self.view_for(self.sheet_a)
        view_b = self.view_for(self.sheet_b)
        self.assertEqual([s.text for s in view_a.angles], ["PLACEHOLDER angle A"])
        self.assertFalse(view_a.angles[0].shared)
        self.assertEqual(view_b.angles, [])
        self.assertEqual(view_b.shared_angles, [])

    def test_shared_angle_reaches_the_other_participant_as_angle_text_only(self) -> None:
        StandoffAngleShare.objects.create(
            group=self.group, character_sheet=self.sheet_a, faction_rule=self.rule
        )
        view_a = self.view_for(self.sheet_a)
        view_b = self.view_for(self.sheet_b)
        self.assertTrue(view_a.angles[0].shared)
        self.assertEqual(view_a.shared_angles, [])
        self.assertEqual([s.text for s in view_b.shared_angles], ["PLACEHOLDER angle A"])
        self.assertNotIn("detail", repr(view_b))

    def test_none_after_the_fight_starts(self) -> None:
        self.encounter.round_number = 1
        self.encounter.save(update_fields=["round_number"])
        self.assertIsNone(self.view_for(self.sheet_a))


class HiddenInformationTests(ViewBase):
    def setUp(self) -> None:
        super().setUp()
        self.template.cause = CauseKind.PREDATION
        self.template.save(update_fields=["cause"])
        restamp_from_templates(self.encounter)
        self.drive = CreatureDriveFactory(
            creature_template=self.template, strength=DriveStrength.MAJOR
        )
        restamp_from_templates(self.encounter)

    def test_unrevealed_things_count_but_are_never_named(self) -> None:
        group = self.view_for(self.sheet_a).groups[0]
        self.assertIsNone(group.cause)
        self.assertEqual(group.drives, [])
        self.assertEqual(group.revealed_faction_rules, [])
        # cause + drive + A's matching faction rule
        self.assertEqual(group.hidden_count, 3)
        # relevant to the party, so B's count includes A's rule but never names it
        self.assertEqual(self.view_for(self.sheet_b).groups[0].hidden_count, 3)

    def test_revealed_cause_and_drive_are_named(self) -> None:
        StandoffRevealFactory(group=self.group, kind=RevealKind.CAUSE)
        StandoffRevealFactory(group=self.group, kind=RevealKind.DRIVE, drive=self.drive.property)
        group = self.view_for(self.sheet_b).groups[0]
        self.assertEqual(group.cause, "Predation")
        self.assertEqual(
            [(d.label, d.strength) for d in group.drives], [(self.drive.property.name, "Major")]
        )
        self.assertEqual(group.hidden_count, 1)  # A's unread faction rule

    def test_faction_rule_detail_goes_to_the_matched_viewer_until_shared(self) -> None:
        StandoffRevealFactory(
            group=self.group, kind=RevealKind.FACTION_RULE, faction_rule=self.rule
        )
        self.assertEqual(
            self.view_for(self.sheet_a).groups[0].revealed_faction_rules, ["PLACEHOLDER detail A"]
        )
        self.assertEqual(
            self.view_for(self.sheet_b).groups[0].revealed_faction_rules, [HIDDEN_FACTION_RULE_LINE]
        )
        StandoffAngleShare.objects.create(
            group=self.group, character_sheet=self.sheet_a, faction_rule=self.rule
        )
        self.assertEqual(
            self.view_for(self.sheet_b).groups[0].revealed_faction_rules, ["PLACEHOLDER detail A"]
        )

    def test_hidden_drive_is_never_named_in_levers_but_still_counts_in_the_grade(self) -> None:
        approach = StandoffApproachFactory()
        ApplicationFactory(capability=approach.capability, target_property=self.drive.property)
        with patch(PREVIEW, return_value=points_at(0)) as preview:
            hidden = self.view_for(self.sheet_b).approaches[0]
            self.assertEqual(hidden.levers, [])
            self.assertFalse(hidden.hits_revealed_drive)
            self.assertTrue(preview.called)
        StandoffRevealFactory(group=self.group, kind=RevealKind.DRIVE, drive=self.drive.property)
        with patch(PREVIEW, return_value=points_at(0)):
            revealed = self.view_for(self.sheet_b).approaches[0]
        self.assertEqual(
            [(lever.text, lever.is_angle) for lever in revealed.levers],
            [(f"hits {self.drive.property.name} (Major)", False)],
        )
        self.assertTrue(revealed.hits_revealed_drive)


class LeverLeakTests(ViewBase):
    def test_a_shared_angle_without_a_read_does_not_expose_detail_in_levers(self) -> None:
        self.rule.difficulty_shift_bands = 1
        self.rule.save(update_fields=["difficulty_shift_bands"])
        StandoffApproachFactory()
        # What a press does after it shifts: share the angle. No FACTION_RULE reveal exists.
        StandoffAngleShare.objects.create(
            group=self.group, character_sheet=self.sheet_a, faction_rule=self.rule
        )
        with patch(PREVIEW, return_value=points_at(0)):
            before = self.view_for(self.sheet_a).approaches[0].levers
        self.assertNotIn("PLACEHOLDER detail A", [lever.text for lever in before])
        StandoffRevealFactory(
            group=self.group, kind=RevealKind.FACTION_RULE, faction_rule=self.rule
        )
        with patch(PREVIEW, return_value=points_at(0)):
            after = self.view_for(self.sheet_a).approaches[0].levers
        self.assertEqual(
            [(lever.text, lever.is_angle) for lever in after],
            [("your angle: PLACEHOLDER detail A", True)],
        )


class PresentationTests(ViewBase):
    """The labels, captions and glosses the card draws from the payload (#4145 demo)."""

    def test_only_approaches_carry_the_check_card(self) -> None:
        StandoffApproachFactory()
        StandoffTermsFactory()
        with patch(PREVIEW, return_value=points_at(-4, "Daunting")):
            view = self.view_for(self.sheet_b)
        card = view.approaches[0].card
        self.assertEqual((card.difficulty_word, card.rank_gap), ("Daunting", -4))
        self.assertNotIn("card", vars(view.terms[0]))

    def test_approach_caption_names_the_check_and_the_sway_modifier(self) -> None:
        plain = StandoffApproachFactory(sway_target=None)
        swayed = StandoffApproachFactory(sway_target=ModifierTargetFactory(name="Menace"))
        with patch(PREVIEW, return_value=points_at(0)):
            by_id = {a.approach_id: a for a in self.view_for(self.sheet_b).approaches}
        self.assertEqual(by_id[plain.pk].check_caption, plain.check_type.name)
        self.assertEqual(by_id[swayed.pk].check_caption, f"{swayed.check_type.name} + Menace")

    def test_unmatched_approach_hits_no_revealed_drive(self) -> None:
        StandoffApproachFactory()
        with patch(PREVIEW, return_value=points_at(0)):
            approach = self.view_for(self.sheet_b).approaches[0]
        self.assertFalse(approach.hits_revealed_drive)
        self.assertEqual(approach.levers, [])

    def test_read_grade_previews_the_read_check_against_the_group_level(self) -> None:
        with (
            patch(PREVIEW, return_value=points_at(4, "Easy")) as preview,
            patch("world.standoffs.services.view.level_opposition", return_value=9) as opposition,
        ):
            group = self.view_for(self.sheet_b).groups[0]
        self.assertEqual((group.read_card.difficulty_word, group.read_card.rank_gap), ("Easy", 4))
        self.assertEqual(group.read_check, self.config.read_check_type.name)
        self.assertEqual(opposition.call_args.kwargs["level"], 2)
        self.assertEqual(preview.call_args.kwargs["target_difficulty"], 9)

    def test_cause_gloss_only_once_the_cause_is_revealed(self) -> None:
        self.template.cause = CauseKind.PREDATION
        self.template.save(update_fields=["cause"])
        restamp_from_templates(self.encounter)
        StandoffCauseGlossFactory(cause=CauseKind.PREDATION, text="PLACEHOLDER predation gloss")
        self.assertIsNone(self.view_for(self.sheet_b).groups[0].cause_gloss)
        StandoffRevealFactory(group=self.group, kind=RevealKind.CAUSE)
        self.assertEqual(
            self.view_for(self.sheet_b).groups[0].cause_gloss, "PLACEHOLDER predation gloss"
        )

    def test_a_revealed_cause_with_no_authored_gloss_shows_none(self) -> None:
        self.template.cause = CauseKind.PREDATION
        self.template.save(update_fields=["cause"])
        restamp_from_templates(self.encounter)
        StandoffRevealFactory(group=self.group, kind=RevealKind.CAUSE)
        group = self.view_for(self.sheet_b).groups[0]
        self.assertEqual(group.cause, "Predation")
        self.assertIsNone(group.cause_gloss)

    def test_terms_carry_their_authored_description(self) -> None:
        StandoffTermsFactory(description="PLACEHOLDER what happens")
        with patch(PREVIEW, return_value=points_at(0)):
            terms = self.view_for(self.sheet_b).terms[0]
        self.assertEqual(terms.description, "PLACEHOLDER what happens")

    def test_place_is_the_encounter_room_name(self) -> None:
        self.assertEqual(self.view_for(self.sheet_b).place, self.encounter.room.db_key)


class QueryBoundTests(ViewBase):
    """Queries follow the number of groups, never the number of approaches or terms."""

    def setUp(self) -> None:
        super().setUp()
        self.check_type = CheckTypeFactory()
        template2 = CreatureTemplateFactory(tier=OpponentTier.MOOK, cause=CauseKind.NONE)
        CombatOpponentFactory(encounter=self.encounter, creature_template=template2, level=2)
        StandoffGroupFactory(encounter=self.encounter, creature_template=template2)
        self.config.terms_check_type = self.check_type
        self.config.save()
        for _ in range(2):
            StandoffApproachFactory(check_type=self.check_type)
            StandoffTermsFactory()

    def _count(self) -> int:
        self.view_for(self.sheet_a)  # warm caches
        with CaptureQueriesContext(connection) as ctx:
            view = self.view_for(self.sheet_a)
        self.assertEqual(len(view.approaches), 2 * StandoffApproach.objects.count())
        self.assertEqual(len(view.terms), 2 * StandoffTerms.objects.count())
        return len(ctx)

    def test_more_approaches_and_terms_add_no_queries(self) -> None:
        self.assertEqual(StandoffGroup.objects.filter(encounter=self.encounter).count(), 2)
        base = self._count()
        StandoffApproachFactory(check_type=self.check_type)
        StandoffTermsFactory()
        self.assertEqual(self._count(), base)


class GradeAndTermsTests(ViewBase):
    def test_grade_uses_the_roll_modifiers_and_the_shared_banding(self) -> None:
        approach = StandoffApproachFactory()
        with (
            patch(PREVIEW, return_value=points_at(4, "Easy")) as preview,
            patch(
                "world.standoffs.services.view.collect_check_modifiers",
                return_value=ModifierBreakdown(
                    contributions=[
                        ModifierContribution(
                            source_kind=ModifierSourceKind.CONDITION,
                            source_label="Steady",
                            value=7,
                        )
                    ]
                ),
            ),
        ):
            view = self.view_for(self.sheet_b)
        self.assertEqual(view.approaches[0].card.difficulty_word, "Easy")
        self.assertEqual(preview.call_args.kwargs["extra_modifiers"], 7)  # the roll's own total
        self.assertEqual(view.approaches[0].approach_id, approach.pk)

    def test_the_preview_tapers_a_buff_pile_like_the_roll(self) -> None:
        """#4594: ten +10 condition buffs on the viewer reach the preview tapered (73)."""
        approach = StandoffApproachFactory()
        ModifierTaper.objects.create(
            lane=ModifierLane.CHECK,
            source_kind=ModifierSourceKind.CONDITION,
            ratio=Decimal("0.8750"),
            floor=Decimal("0.6667"),
        )
        for index in range(10):
            condition = ConditionTemplateFactory(name=f"Steeled Nerve {index}")
            ConditionCheckModifierFactory(
                condition=condition, check_type=approach.check_type, modifier_value=10
            )
            ConditionInstanceFactory(target=self.sheet_b.character, condition=condition)
        rolled = collect_check_modifiers(self.sheet_b, approach.check_type)

        with patch(PREVIEW, wraps=_compute_check_breakdown) as preview:
            self.view_for(self.sheet_b)

        self.assertEqual(rolled.extra_modifiers_total, 73)
        self.assertEqual(preview.call_args.kwargs["extra_modifiers"], 73)

    def test_terms_listed_only_when_their_required_drive_is_revealed(self) -> None:
        drive = CreatureDriveFactory(creature_template=self.template)
        restamp_from_templates(self.encounter)
        open_terms = StandoffTermsFactory()
        gated = StandoffTermsFactory(required_drive=drive.property)
        with patch(PREVIEW, return_value=points_at(0)):
            names = [t.name for t in self.view_for(self.sheet_b).terms]
            self.assertEqual(names, [open_terms.name])
            StandoffRevealFactory(group=self.group, kind=RevealKind.DRIVE, drive=drive.property)
            names = [t.name for t in self.view_for(self.sheet_b).terms]
        self.assertEqual(set(names), {open_terms.name, gated.name})


class EncounterApiTests(CombatEncounterViewSetTestBase):
    def setUp(self) -> None:
        seed_scaling_defaults()
        self.template = CreatureTemplateFactory(tier=OpponentTier.MOOK, cause=CauseKind.NONE)
        CombatOpponentFactory(encounter=self.encounter, creature_template=self.template, level=2)
        StandoffConfig.load()
        open_standoff(self.encounter)

    def _get(self, account):
        client = APIClient()
        client.force_authenticate(user=account)
        return client.get(f"/api/combat/{self.encounter.pk}/")

    def test_a_participant_gets_their_standoff_block(self) -> None:
        response = self._get(self.player_account)
        self.assertEqual(response.status_code, 200)
        standoff = response.data["standoff"]
        self.assertEqual(len(standoff["groups"]), 1)
        self.assertNotIn("owner_options", standoff)

    def test_a_non_participant_gets_none(self) -> None:
        self.assertIsNone(self._get(self.gm_account).data["standoff"])

    def test_none_once_the_fight_has_started(self) -> None:
        self.encounter.round_number = 1
        self.encounter.save(update_fields=["round_number"])
        self.assertIsNone(self._get(self.player_account).data["standoff"])
