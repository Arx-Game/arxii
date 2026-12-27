"""Tests for active_conditions on Participant + Opponent serializers (#553)."""

from __future__ import annotations

from django.test import TestCase, tag
from rest_framework.test import APIClient, APIRequestFactory

from evennia_extensions.factories import AccountFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
)
from world.combat.serializers import OpponentSerializer, ParticipantSerializer
from world.conditions.factories import (
    ConditionInstanceFactory,
    ConditionTemplateFactory,
)
from world.forms.models import DetailsBox, HiddenFeature, LookOutcomeAward
from world.forms.services.looks import look_key
from world.items.constants import BodyRegion, EquipmentLayer
from world.items.factories import (
    EquippedItemFactory,
    ItemInstanceFactory,
    ItemTemplateFactory,
    TemplateSlotFactory,
)
from world.magic.factories import (
    CorruptionConditionTemplateFactory,
    MagicalAlterationTemplateFactory,
)
from world.roster.factories import RosterTenureFactory
from world.traits.factories import CheckOutcomeFactory


class ParticipantActiveConditionsTests(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.sheet = CharacterSheetFactory()
        self.encounter = CombatEncounterFactory()
        self.participant = CombatParticipantFactory(
            encounter=self.encounter, character_sheet=self.sheet
        )
        self.encounter.participants_cached = [self.participant]
        self.character = self.sheet.character

    def _staff_request(self):
        factory = APIRequestFactory()
        request = factory.get("/")
        staff = AccountFactory()
        staff.is_staff = True
        staff.save()
        request.user = staff
        return request

    def _outsider_request(self):
        factory = APIRequestFactory()
        request = factory.get("/")
        request.user = AccountFactory()
        return request

    def test_active_conditions_serialized_shape(self) -> None:
        public = ConditionTemplateFactory(
            name="PublicCondition",
            is_visible_to_others=True,
            display_priority=5,
            icon="skull",
            color_hex="#ff0000",
        )
        ConditionInstanceFactory(target=self.character, condition=public)
        request = self._staff_request()
        data = ParticipantSerializer(self.participant, context={"request": request}).data

        conditions = data["active_conditions"]
        self.assertEqual(len(conditions), 1)
        entry = conditions[0]
        for key in ("id", "name", "icon", "color_hex", "display_priority"):
            self.assertIn(key, entry)
        self.assertEqual(entry["name"], "PublicCondition")
        self.assertEqual(entry["display_priority"], 5)

    def test_hidden_condition_visible_to_staff(self) -> None:
        hidden = ConditionTemplateFactory(name="HiddenCondition", is_visible_to_others=False)
        ConditionInstanceFactory(target=self.character, condition=hidden)
        request = self._staff_request()
        data = ParticipantSerializer(self.participant, context={"request": request}).data
        names = [c["name"] for c in data["active_conditions"]]
        self.assertIn("HiddenCondition", names)

    def test_hidden_condition_excluded_for_outsider(self) -> None:
        public = ConditionTemplateFactory(name="PublicCondition", is_visible_to_others=True)
        hidden = ConditionTemplateFactory(name="HiddenCondition", is_visible_to_others=False)
        ConditionInstanceFactory(target=self.character, condition=public)
        ConditionInstanceFactory(target=self.character, condition=hidden)
        request = self._outsider_request()
        data = ParticipantSerializer(self.participant, context={"request": request}).data
        names = [c["name"] for c in data["active_conditions"]]
        self.assertIn("PublicCondition", names)
        self.assertNotIn("HiddenCondition", names)

    def test_ordered_by_display_priority(self) -> None:
        low = ConditionTemplateFactory(
            name="LowPriority", is_visible_to_others=True, display_priority=1
        )
        high = ConditionTemplateFactory(
            name="HighPriority", is_visible_to_others=True, display_priority=9
        )
        ConditionInstanceFactory(target=self.character, condition=low)
        ConditionInstanceFactory(target=self.character, condition=high)
        request = self._staff_request()
        data = ParticipantSerializer(self.participant, context={"request": request}).data
        names = [c["name"] for c in data["active_conditions"]]
        self.assertEqual(names, ["HighPriority", "LowPriority"])

    def test_empty_when_no_conditions(self) -> None:
        request = self._staff_request()
        data = ParticipantSerializer(self.participant, context={"request": request}).data
        self.assertEqual(data["active_conditions"], [])


class OpponentActiveConditionsTests(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.encounter = CombatEncounterFactory()
        self.opponent = CombatOpponentFactory(encounter=self.encounter)
        self.target = self.opponent.objectdb

    def _staff_request(self):
        factory = APIRequestFactory()
        request = factory.get("/")
        staff = AccountFactory()
        staff.is_staff = True
        staff.save()
        request.user = staff
        return request

    def _outsider_request(self):
        factory = APIRequestFactory()
        request = factory.get("/")
        request.user = AccountFactory()
        return request

    def test_opponent_public_condition_serialized(self) -> None:
        public = ConditionTemplateFactory(
            name="OppPublic", is_visible_to_others=True, display_priority=3
        )
        ConditionInstanceFactory(target=self.target, condition=public)
        request = self._outsider_request()
        data = OpponentSerializer(self.opponent, context={"request": request}).data
        conditions = data["active_conditions"]
        self.assertEqual(len(conditions), 1)
        for key in ("id", "name", "icon", "color_hex", "display_priority"):
            self.assertIn(key, conditions[0])
        self.assertEqual(conditions[0]["name"], "OppPublic")

    def test_opponent_hidden_condition_excluded_for_outsider(self) -> None:
        hidden = ConditionTemplateFactory(name="OppHidden", is_visible_to_others=False)
        ConditionInstanceFactory(target=self.target, condition=hidden)
        request = self._outsider_request()
        data = OpponentSerializer(self.opponent, context={"request": request}).data
        self.assertEqual(data["active_conditions"], [])

    def test_opponent_hidden_condition_visible_to_staff(self) -> None:
        hidden = ConditionTemplateFactory(name="OppHidden", is_visible_to_others=False)
        ConditionInstanceFactory(target=self.target, condition=hidden)
        request = self._staff_request()
        data = OpponentSerializer(self.opponent, context={"request": request}).data
        names = [c["name"] for c in data["active_conditions"]]
        self.assertIn("OppHidden", names)

    def test_opponent_empty_when_no_conditions(self) -> None:
        request = self._staff_request()
        data = OpponentSerializer(self.opponent, context={"request": request}).data
        self.assertEqual(data["active_conditions"], [])


class ParticipantAudereStateTests(TestCase):
    """``audere_state`` follows the AudereThreshold's designations, not names (#4739)."""

    def setUp(self) -> None:
        from world.magic.factories import AudereThresholdFactory

        super().setUp()
        self.sheet = CharacterSheetFactory()
        self.participant = CombatParticipantFactory(character_sheet=self.sheet)
        self.audere = ConditionTemplateFactory(name="Breakthrough", is_visible_to_others=True)
        self.majora = ConditionTemplateFactory(name="Over the Edge", is_visible_to_others=True)
        AudereThresholdFactory(audere_condition=self.audere, audere_majora_condition=self.majora)
        request = APIRequestFactory().get("/")
        request.user = AccountFactory()
        self.context = {"request": request}

    def _state(self):
        return ParticipantSerializer(self.participant, context=self.context).data["audere_state"]

    def test_none_without_either_condition(self) -> None:
        self.assertIsNone(self._state())

    def test_renamed_audere_condition_reads_as_audere(self) -> None:
        ConditionInstanceFactory(target=self.sheet.character, condition=self.audere)
        self.assertEqual(self._state(), "audere")

    def test_majora_wins_when_both_hold(self) -> None:
        ConditionInstanceFactory(target=self.sheet.character, condition=self.audere)
        ConditionInstanceFactory(target=self.sheet.character, condition=self.majora)
        self.assertEqual(self._state(), "audere_majora")

    def test_a_template_named_audere_is_not_audere(self) -> None:
        impostor = ConditionTemplateFactory(name="Audere", is_visible_to_others=True)
        ConditionInstanceFactory(target=self.sheet.character, condition=impostor)
        self.assertIsNone(self._state())


def _scar(target, name: str, **kwargs):
    """A Mage Scar on ``target`` with its owner's text, name, icon and colour."""
    template = ConditionTemplateFactory(
        name=name,
        is_visible_to_others=True,
        player_description="<what its bearer reads>",
        observer_description="<what the eye sees>",
        icon="flame",
        color_hex="#112233",
    )
    MagicalAlterationTemplateFactory(condition_template=template, **kwargs)
    ConditionInstanceFactory(target=target, condition=template)


@tag("regression")
class OtherFightersScarTests(TestCase):
    """Regression for #5403.

    A fight sent the others a Mage Scar's name and its bearer's text, though a collar
    covered it.
    """

    def setUp(self) -> None:
        self.owner_account, self.sheet = self._player()
        self.other_account, self.other_sheet = self._player()
        self.encounter = CombatEncounterFactory()
        for sheet in (self.sheet, self.other_sheet):
            CombatParticipantFactory(encounter=self.encounter, character_sheet=sheet)
        _scar(self.sheet.character, "<covered scar>", body_region=BodyRegion.NECK)
        _scar(self.sheet.character, "<bare scar>", body_region=BodyRegion.FACE)
        collar = ItemTemplateFactory(is_revealing=False)
        TemplateSlotFactory(
            template=collar, body_region=BodyRegion.NECK, equipment_layer=EquipmentLayer.BASE
        )
        EquippedItemFactory(
            character=self.sheet,
            item_instance=ItemInstanceFactory(template=collar, holder_character_sheet=self.sheet),
            body_region=BodyRegion.NECK,
            equipment_layer=EquipmentLayer.BASE,
        )
        self.sheet.character.equipped_items.invalidate()

    def _player(self):
        account = AccountFactory()
        sheet = CharacterSheetFactory()
        RosterTenureFactory(
            roster_entry__character_sheet__character=sheet.character,
            player_data__account=account,
        )
        return account, sheet

    def _rows(self, account) -> list[dict]:
        client = APIClient()
        client.force_authenticate(user=account)
        response = client.get(f"/api/combat/{self.encounter.pk}/")
        self.assertEqual(response.status_code, 200)
        [row] = [
            row
            for row in response.data["participants"]
            if row["character_name"] == self.sheet.primary_persona.name
        ]
        return row["active_conditions"]

    def test_another_fighter_reads_only_what_the_eye_reads_and_no_name(self) -> None:
        [row] = self._rows(self.other_account)

        self.assertEqual(row["description"], "<what the eye sees>")
        told = ("name", "condition_name", "icon", "color_hex", "category_name")
        self.assertEqual([row[key] for key in told], [""] * len(told))

    def test_its_bearer_reads_both_by_name(self) -> None:
        self.assertEqual(
            sorted(row["name"] for row in self._rows(self.owner_account)),
            ["<bare scar>", "<covered scar>"],
        )

    def test_a_serializer_built_outside_the_viewset_keeps_the_rule(self) -> None:
        participant = self.encounter.participants.get(character_sheet=self.sheet)
        request = APIRequestFactory().get("/")
        request.user = AccountFactory()

        data = ParticipantSerializer(participant, context={"request": request}).data

        self.assertEqual([row["name"] for row in data["active_conditions"]], [""])


@tag("regression")
class OtherFightersCorruptionTests(TestCase):
    """Regression for #5403.

    A fighter bearing a corruption condition and no Mage Scar showed it to the other
    fighters, though her persona's details box says it is hidden.
    """

    def setUp(self) -> None:
        self.other_account = AccountFactory()
        self.sheet = CharacterSheetFactory()
        self.encounter = CombatEncounterFactory()
        CombatParticipantFactory(encounter=self.encounter, character_sheet=self.sheet)
        self.other_sheet = self._fighter_of_the_other_account()
        self.corruption = CorruptionConditionTemplateFactory(is_visible_to_others=True)
        ConditionInstanceFactory(target=self.sheet.character, condition=self.corruption)

    def _fighter_of_the_other_account(self) -> CharacterSheet:
        sheet = CharacterSheetFactory()
        RosterTenureFactory(
            roster_entry__character_sheet__character=sheet.character,
            player_data=self.other_account.player_data,
        )
        CombatParticipantFactory(encounter=self.encounter, character_sheet=sheet)
        return sheet

    def _hide_it(self) -> None:
        box = DetailsBox.objects.create(persona=self.sheet.primary_persona)
        HiddenFeature.objects.create(
            box=box, corruption_condition=self.corruption, how="<under paint>"
        )

    def _rows_read_by_the_other_fighter(self, tab: CharacterSheet | None = None) -> list[dict]:
        client = APIClient()
        client.force_authenticate(user=self.other_account)
        tab = tab or self.other_sheet
        response = client.get(
            f"/api/combat/{self.encounter.pk}/", headers={"X-Character-ID": str(tab.pk)}
        )
        self.assertEqual(response.status_code, 200)
        [row] = [
            row
            for row in response.data["participants"]
            if row["character_name"] == self.sheet.primary_persona.name
        ]
        return row["active_conditions"]

    def test_a_corruption_condition_her_persona_hides_is_not_sent_to_another_fighter(
        self,
    ) -> None:
        self.assertEqual(len(self._rows_read_by_the_other_fighter()), 1)

        self._hide_it()

        self.assertEqual(self._rows_read_by_the_other_fighter(), [])

    def test_what_a_look_found_shows_in_the_tab_of_the_one_who_looked(self) -> None:
        """Regression for a found mark gone from the page once a second fighter of the same
        player had joined."""
        self._hide_it()
        great = CheckOutcomeFactory(name="Great", success_level=3)
        LookOutcomeAward.objects.create(outcome_tier=great, detail_chance_percent=100)
        look_key(self.other_sheet, self.sheet).store(3)
        second = self._fighter_of_the_other_account()

        self.assertEqual(len(self._rows_read_by_the_other_fighter(self.other_sheet)), 1)
        self.assertEqual(self._rows_read_by_the_other_fighter(second), [])
