from django.test import TestCase, tag
from django.utils import timezone
from rest_framework.test import APIClient

from world.character_sheets.factories import CharacterSheetFactory
from world.covenants.constants import BattleBinding, CovenantType
from world.covenants.factories import (
    CharacterCovenantRoleFactory,
    CovenantFactory,
    CovenantRoleFactory,
)
from world.covenants.services import rise_battle_covenant_via_session, stand_down_battle_covenant
from world.magic.constants import ParticipantState, ReferenceKind
from world.magic.factories import (
    BattleCovenantRiseRitualFactory,
    RitualSessionFactory,
    RitualSessionParticipantFactory,
)
from world.magic.models.sessions import RitualSessionReference
from world.roster.factories import RosterTenureFactory
from world.roster.services.selection import set_selected_entry


class BattleRiseServiceTests(TestCase):
    def setUp(self):
        self.cov = CovenantFactory(
            covenant_type=CovenantType.BATTLE,
            battle_binding=BattleBinding.STANDING,
            is_dormant=True,
        )
        self.role = CovenantRoleFactory(covenant_type=CovenantType.BATTLE)
        self.sheet = CharacterSheetFactory()
        self.membership = CharacterCovenantRoleFactory(
            character_sheet=self.sheet, covenant=self.cov, covenant_role=self.role
        )

    def _rise_session(self):
        session = RitualSessionFactory(initiator=self.sheet)
        RitualSessionReference.objects.create(
            session=session, kind=ReferenceKind.COVENANT, ref_covenant=self.cov
        )
        RitualSessionParticipantFactory(
            session=session, character_sheet=self.sheet, state=ParticipantState.ACCEPTED
        )
        return session

    def test_rise_flips_dormant_and_engages_participants(self):
        result = rise_battle_covenant_via_session(session=self._rise_session())
        self.cov.refresh_from_db()
        self.membership.refresh_from_db()
        self.assertFalse(self.cov.is_dormant)
        self.assertTrue(self.membership.engaged)
        self.assertEqual(result, self.cov)

    def _chosen_by(self, sheet):
        """The account of a new player of ``sheet``, who has that character chosen."""
        tenure = RosterTenureFactory(roster_entry__character_sheet=sheet)
        set_selected_entry(tenure.player_data, tenure.roster_entry)
        return tenure.player_data.account

    def _raise_by_api(self, initiator, friend):
        """Draft, join and fire the rite through the API, as the website does."""
        account, other = (self._chosen_by(sheet) for sheet in (initiator, friend))
        client = APIClient()
        client.force_authenticate(user=account)
        drafted = client.post(
            "/api/magic/rituals/sessions/",
            {
                "ritual_id": BattleCovenantRiseRitualFactory().pk,
                "invitee_ids": [friend.pk],
                "session_references": [
                    {"kind": ReferenceKind.COVENANT, "ref_covenant_id": self.cov.pk}
                ],
            },
            format="json",
        )
        self.assertEqual(drafted.status_code, 201, drafted.content)
        session_url = f"/api/magic/rituals/sessions/{drafted.json()['id']}/"
        client.force_authenticate(user=other)
        joined = client.post(f"{session_url}accept/", {}, format="json")
        self.assertEqual(joined.status_code, 200, joined.content)
        client.force_authenticate(user=account)
        fired = client.post(f"{session_url}fire/", {}, format="json")
        self.cov.refresh_from_db()
        return fired

    @tag("regression")
    def test_an_outsider_cannot_call_another_covenants_banners(self):
        """Regression for #5034. Two strangers could raise any dormant battle covenant."""
        fired = self._raise_by_api(CharacterSheetFactory(), CharacterSheetFactory())
        self.assertEqual(fired.status_code, 400, fired.content)
        self.assertTrue(self.cov.is_dormant)

    @tag("regression")
    def test_a_former_member_cannot_call_the_banners(self):
        """Regression for #5034. A membership that has ended gives no say."""
        self.membership.left_at = timezone.now()
        self.membership.save(update_fields=["left_at"])
        fired = self._raise_by_api(self.sheet, CharacterSheetFactory())
        self.assertEqual(fired.status_code, 400, fired.content)
        self.assertTrue(self.cov.is_dormant)

    def test_a_member_calls_the_banners(self):
        fired = self._raise_by_api(self.sheet, CharacterSheetFactory())
        self.assertEqual(fired.status_code, 200, fired.content)
        self.assertFalse(self.cov.is_dormant)

    def test_stand_down_makes_dormant_and_clears_engagement(self):
        self.cov.is_dormant = False
        self.cov.save(update_fields=["is_dormant"])
        from world.covenants.services import set_engaged_membership

        set_engaged_membership(membership=self.membership)
        stand_down_battle_covenant(covenant=self.cov)
        self.cov.refresh_from_db()
        self.membership.refresh_from_db()
        self.assertTrue(self.cov.is_dormant)
        self.assertFalse(self.membership.engaged)

    def test_rise_sets_provisioning_ratio(self):
        """Rising a battle covenant calls provision_army and sets provisioning_ratio."""
        from world.agriculture.models import FoodStockpile
        from world.areas.factories import AreaFactory
        from world.societies.houses.models import Domain

        # Give the covenant's org a domain with food so provisioning is > 0
        domain = Domain.objects.create(
            area=AreaFactory(), name="ProvDomain", owner_org=self.cov.organization, population=100
        )
        FoodStockpile.objects.create(domain=domain, stored=100)

        result = rise_battle_covenant_via_session(session=self._rise_session())
        result.refresh_from_db()

        assert result.provisioning_ratio is not None

    def test_stand_down_clears_provisioning_ratio(self):
        """Standing down clears provisioning_ratio back to None."""
        from world.agriculture.models import FoodStockpile
        from world.areas.factories import AreaFactory
        from world.societies.houses.models import Domain

        domain = Domain.objects.create(
            area=AreaFactory(), name="ProvDomain2", owner_org=self.cov.organization, population=100
        )
        FoodStockpile.objects.create(domain=domain, stored=100)

        rise_battle_covenant_via_session(session=self._rise_session())
        self.cov.refresh_from_db()
        assert self.cov.provisioning_ratio is not None

        stand_down_battle_covenant(covenant=self.cov)
        self.cov.refresh_from_db()
        assert self.cov.provisioning_ratio is None
