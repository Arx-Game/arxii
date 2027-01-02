"""Journey for striking features (#5283): from a row on the Appearance stage to the
modifier a finished character carries.

The owner's rules behind it: the qualities are the allure, menace and majesty modifiers
themselves, with nothing authored to stand for them; a character gets one striking
feature free and each one after it costs 1 CG point; the same feature can be picked more
than once; and on the sheet a feature keeps its value with the description after it in
brackets.

A second journey follows a striking feature onto a roll. Corvin has a Menacing burn scar
and stares down the toll-keeper in Ravenna's scene while Maren watches. Menace counts on
the roll, and the roll's line says "Striking feature": everyone who sees a roll reads its
lines, and the name of a scar would let a stranger match two faces of one character.
"""

from __future__ import annotations

from decimal import Decimal
import json

from actions.constants import ActionBackend
from evennia_extensions.factories import AccountFactory, ObjectDBFactory
from evennia_extensions.models import PlayerData
from integration_tests.harness import JourneyCase
from world.character_creation.services import finalize_character
from world.character_creation.tests.finalization_fixtures import (
    DEFAULT_STATS,
    FinalizationTestMixin,
)
from world.checks.factories import CheckTypeFactory, ConsequenceFactory
from world.checks.test_helpers import force_check_outcome
from world.conditions.factories import CapabilityTypeFactory
from world.forms.constants import MarkingKind, StrikingQuality
from world.forms.factories import FormTraitFactory, FormTraitOptionFactory
from world.forms.models import FormMarking, SpeciesFormTrait
from world.forms.services.markings import grant_marking
from world.forms.services.striking import add_striking_feature, striking_features
from world.forms.tests.test_striking import make_quality_targets
from world.gm.factories import GMProfileFactory, GMTableFactory
from world.items.constants import BodyRegion, EquipmentLayer
from world.items.factories import (
    EquippedItemFactory,
    ItemInstanceFactory,
    ItemTemplateFactory,
    TemplateSlotFactory,
)
from world.magic.factories import (
    CharacterAnimaFactory,
    TechniqueCapabilityGrantFactory,
    TechniqueFactory,
)
from world.mechanics.factories import (
    ApplicationFactory,
    ChallengeApproachFactory,
    ChallengeTemplateConsequenceFactory,
    ChallengeTemplateFactory,
    PropertyFactory,
    SituationInstanceFactory,
)
from world.mechanics.models import ChallengeInstance, ModifierTarget
from world.mechanics.services import get_modifier_breakdown, get_modifier_total
from world.roster.factories import RosterTenureFactory
from world.roster.models import RosterEntry
from world.scenes.interaction_services import get_active_scene
from world.scenes.tests.cast_test_helpers import grant_technique
from world.seeds.checks import seed_check_resolution_tables
from world.traits.models import CheckOutcome, ResultChart

ROWS_URL = "/api/character-creation/draft-striking-features/"
MARKINGS_URL = "/api/character-creation/draft-markings/"


class StrikingFeatureJourney(FinalizationTestMixin, JourneyCase):
    """A player makes features striking in creation and the finished character has them."""

    def setUp(self) -> None:
        super().setUp()
        self._flush_common_caches()
        self.account = AccountFactory()
        self._setup_finalization_base(self, prefix="Striking", height_min=1100, height_max=1200)
        # Nothing is authored for a quality: only the three modifier targets exist.
        self.targets = make_quality_targets()
        self.eyes = FormTraitFactory(name="eye_color", display_name="Eye Color")
        self.grey = FormTraitOptionFactory(trait=self.eyes, name="grey", display_name="Grey")
        SpeciesFormTrait.objects.create(
            species=self.species, trait=self.eyes, is_available_in_cg=True
        ).allowed_options.set([self.grey])
        self.client = self.api(self.account)

    def _draft(self):
        return self._create_base_draft(
            first_name="Sable",
            stats=DEFAULT_STATS,
            form_traits={"eye_color": self.grey.id},
            form_trait_descriptors={"eye_color": "grey as a winter sea"},
        )

    def _spent(self, draft) -> int:
        response = self.client.get(f"/api/character-creation/drafts/{draft.id}/")
        self.assertEqual(response.status_code, 200)
        return response.data["cg_points_spent"]

    def _add_row(self, **body):
        response = self.client.post(ROWS_URL, body, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        return response.data

    def _add_marking(self, name: str, region: str) -> int:
        response = self.client.post(
            MARKINGS_URL,
            {"body_region": region, "kind": "scar", "name": name, "description": ""},
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)
        return response.data["id"]

    def _wear(self, sheet, region) -> None:
        template = ItemTemplateFactory(is_revealing=False)
        TemplateSlotFactory(
            template=template, body_region=region, equipment_layer=EquipmentLayer.BASE
        )
        instance = ItemInstanceFactory(template=template, holder_character_sheet=sheet)
        EquippedItemFactory(
            character=sheet,
            item_instance=instance,
            body_region=region,
            equipment_layer=EquipmentLayer.BASE,
        )
        sheet.character.equipped_items.invalidate()

    def test_rows_in_creation_become_the_characters_modifiers(self) -> None:
        draft = self._draft()
        face_scar = self._add_marking("Burn scar", BodyRegion.FACE)
        arm_scar = self._add_marking("Rope scar", BodyRegion.LEFT_ARM)
        start = self._spent(draft)

        # The first striking feature is free.
        self._add_row(trait=self.eyes.id, quality="allure")
        self.assertEqual(self._spent(draft), start)

        # The same feature again, with another quality: one point.
        self._add_row(trait=self.eyes.id, quality="menace")
        self.assertEqual(self._spent(draft), start + 1)

        # One on each marking: a point each.
        self._add_row(marking=face_scar, quality="menace")
        self.assertEqual(self._spent(draft), start + 2)
        self._add_row(marking=arm_scar, quality="majesty")
        self.assertEqual(self._spent(draft), start + 3)

        # The same feature and quality twice is refused, and no point moves.
        repeat = self.client.post(
            ROWS_URL, {"trait": self.eyes.id, "quality": "allure"}, format="json"
        )
        self.assertEqual(repeat.status_code, 400)
        self.assertEqual(self._spent(draft), start + 3)

        # Removing a marking takes its row and the row's point at once.
        removed = self.client.delete(f"{MARKINGS_URL}{arm_scar}/")
        self.assertEqual(removed.status_code, 204)
        self.assertEqual(self._spent(draft), start + 2)
        rows = self.client.get(ROWS_URL).data
        self.assertEqual(
            sorted((row["trait_name"], row["marking"], row["quality"]) for row in rows),
            sorted(
                [
                    ("eye_color", None, "allure"),
                    ("eye_color", None, "menace"),
                    ("", face_scar, "menace"),
                ]
            ),
        )

        draft.refresh_from_db()
        sheet = finalize_character(draft, add_to_roster=True).sheet_data

        # Each row is +2 on its target, with the feature as the source.
        self.assertEqual(get_modifier_total(sheet, self.targets["allure"]), 2)
        self.assertEqual(get_modifier_total(sheet, self.targets["menace"]), 4)
        self.assertEqual(get_modifier_total(sheet, self.targets["majesty"]), 0)
        menace = get_modifier_breakdown(sheet, self.targets["menace"])
        # A roll's line says what kind of source it is, never which feature.
        self.assertEqual(
            [source.source_name for source in menace.sources],
            ["Striking feature", "Striking feature"],
        )

        # A covered marking gives nothing; the eyes still count.
        scar = FormMarking.objects.get(form__character=sheet, name="Burn scar")
        self._wear(sheet, scar.body_region)
        self.assertEqual(get_modifier_total(sheet, self.targets["menace"]), 2)
        self.assertEqual(get_modifier_total(sheet, self.targets["allure"]), 2)

        # The sheet reads the value, then the description, and lists the striking features.
        entry = RosterEntry.objects.get(character_sheet=sheet)
        RosterTenureFactory(
            player_data=PlayerData.objects.get_or_create(account=self.account)[0],
            roster_entry=entry,
        )
        # A factory row is not a tenure service: the entry's memoised tenures are the
        # ones finalize read, so they are dropped by hand.
        entry.invalidate_tenure_cache()
        response = self.client.get(f"/api/character-sheets/{sheet.pk}/")
        self.assertEqual(response.status_code, 200)
        appearance = response.data["appearance"]
        self.assertEqual(
            appearance["form_traits"],
            [
                {
                    "trait": "Eye Color",
                    "value": "Grey (grey as a winter sea)",
                    "plain": "Grey",
                    "pattern": "",
                    "colors": [],
                    "eye": False,
                }
            ],
        )
        self.assertEqual(
            appearance["striking_features"],
            [
                {"feature": "Burn scar (face)", "qualities": ["Menacing"]},
                {"feature": "Eye Color", "qualities": ["Alluring", "Menacing"]},
            ],
        )

        # Telnet's sheet reads the feature the same way, typed as the character.
        character = sheet.character
        character.db_account = self.account
        character.save()
        told = self.telnet(character, "sheet")
        self.assertIn("Eye Color: Grey (grey as a winter sea)", told)

    def test_a_gm_made_character_keeps_a_feature_on_a_trait_and_not_on_a_marking(self) -> None:
        """The GM finalize route makes no markings, so a row on one has nothing to name."""
        gm = GMProfileFactory()
        table = GMTableFactory(gm=gm)
        self.account = gm.account
        self.client = self.api(self.account)
        draft = self._draft()
        scar = self._add_marking("Burn scar", BodyRegion.FACE)
        self._add_row(trait=self.eyes.id, quality="allure")
        self._add_row(marking=scar, quality="menace")

        with self.assertLogs("world.character_creation.services", level="WARNING") as logs:
            response = self.client.post(
                f"/api/character-creation/drafts/{draft.pk}/finalize-gm/",
                {"target_table": table.pk, "story_title": "The Toll Road"},
                format="json",
            )
        self.assertEqual(response.status_code, 201, response.content)

        sheet = RosterEntry.objects.get(pk=response.data["roster_entry_id"]).character_sheet
        self.assertEqual(get_modifier_total(sheet, self.targets["allure"]), 2)
        self.assertEqual(get_modifier_total(sheet, self.targets["menace"]), 0)
        self.assertEqual(
            [(line.feature, line.qualities) for line in striking_features(sheet)],
            [("Eye Color", ["Alluring"])],
        )
        self.assertTrue(
            any("names a marking that was not created" in line for line in logs.output),
            logs.output,
        )


class AStrikingFeatureOnARollIsNotNamed(JourneyCase):
    """Corvin stares the toll-keeper down in Ravenna's scene; Maren watches."""

    def setUp(self) -> None:
        super().setUp()
        seed_check_resolution_tables()
        ResultChart.clear_cache()
        ModifierTarget.clear_trait_cache()
        # Staff point the menace modifier at the check it plays into.
        self.intimidation = CheckTypeFactory(name="Intimidation")
        menace = make_quality_targets()["menace"]
        menace.target_check_type = self.intimidation
        menace.save(update_fields=["target_check_type"])
        self.room = self.make_room("The Toll Gate")
        self.corvin = self.make_player("Corvin", room=self.room)
        self.maren = self.make_player("Maren", room=self.room)
        self.ravenna = self.make_player("Ravenna", room=self.room)
        self.telnet(self.ravenna, "scene start")
        self.telnet(self.maren, "pose settles in to watch.")
        scar = grant_marking(
            self.corvin.sheet_data,
            body_region=BodyRegion.FACE,
            kind=MarkingKind.SCAR,
            name="Burn scar",
        )
        add_striking_feature(self.corvin.sheet_data, quality=StrikingQuality.MENACING, marking=scar)
        looming = CapabilityTypeFactory(name="Looming")
        prop = PropertyFactory(name="cowed")
        template = ChallengeTemplateFactory(name="The Toll-keeper", severity_level=1)
        template.properties.add(prop)
        ChallengeTemplateConsequenceFactory(
            challenge_template=template,
            consequence=ConsequenceFactory(
                outcome_tier=CheckOutcome.objects.get(name="Failure"),
                label="He does not blink.",
            ),
        )
        self.approach = ChallengeApproachFactory(
            challenge_template=template,
            application=ApplicationFactory(
                name="Stare Him Down", capability=looming, target_property=prop
            ),
            check_type=self.intimidation,
            display_name="Stare him down",
            action_template=None,
        )
        self.toll_keeper = ChallengeInstance.objects.create(
            template=template,
            location=self.room,
            target_object=ObjectDBFactory(db_key="the toll-keeper", location=self.room),
            situation_instance=SituationInstanceFactory(
                location=self.room, scene=get_active_scene(self.room)
            ),
            is_active=True,
            is_revealed=True,
        )
        presence = TechniqueFactory(name="Heavy Silence", damage_profile=False)
        TechniqueCapabilityGrantFactory(
            technique=presence,
            capability=looming,
            base_value=5,
            intensity_multiplier=Decimal(0),
        )
        grant_technique(self.corvin.sheet_data.primary_persona, presence)
        # Looming by Heavy Silence casts it (#5503), paid from his anima.
        CharacterAnimaFactory(character=self.corvin.sheet_data, current=20, maximum=20)

    def tearDown(self) -> None:
        ModifierTarget.clear_trait_cache()
        super().tearDown()

    def _roll_as_read_by(self, character) -> dict:
        """The stored roll, as ``character``'s player reads it over REST."""
        response = self.api(self.account_of(character)).get("/api/checks/consequence-outcomes/")
        self.assertEqual(response.status_code, 200, response.content)
        (outcome,) = response.json()["results"]
        return outcome

    def test_the_rolls_line_says_striking_feature_to_the_roller(self) -> None:
        with force_check_outcome(CheckOutcome.objects.get(name="Failure")):
            response = self.api(self.account_of(self.corvin)).post(
                f"/api/actions/characters/{self.corvin.pk}/dispatch/",
                {
                    "ref": {
                        "backend": ActionBackend.CHALLENGE,
                        "challenge_instance_id": self.toll_keeper.pk,
                        "approach_id": self.approach.pk,
                    },
                    "kwargs": {},
                },
                format="json",
            )
        self.assertEqual(response.status_code, 200, response.content)

        his = self._roll_as_read_by(self.corvin)
        hers = self._roll_as_read_by(self.maren)
        # Menace counted on the roll; only the roller's list names it.
        self.assertIn("Striking feature", [m["label"] for m in his["modifiers"]])
        self.assertEqual(hers["modifiers"], [])
        for reader in (his, hers):
            # The scar's name is nowhere in what the roll's readers are sent.
            self.assertNotIn("Burn scar", json.dumps(reader))
