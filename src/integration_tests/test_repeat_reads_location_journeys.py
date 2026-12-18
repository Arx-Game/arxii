"""What a repeat step reads about the room it enters is kept in memory, and a write reaches it
(#5557).

Journey row: "A repeat say and step read nothing" in ``docs/testing/journeys.md``. A room's
deed, its grants of use and its values are kept in lists on the room and on each area it sits
in. Each test walks the loop so those lists are read, makes one write through the service or
model the game uses, and shows that the next read answers with the new row, and with the old
answer again once the write is undone.
"""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import patch

from django.utils import timezone

from evennia_extensions.models import RoomProfile
from integration_tests.test_repeat_reads_journeys import RepeatReadsCase
from world.areas.constants import AreaLevel
from world.areas.factories import AreaFactory
from world.areas.models import Area
from world.areas.services import get_ancestry
from world.locations.constants import STAT_DEFAULTS, LocationRole, StatKey
from world.locations.factories import LocationValueModifierFactory, LocationValueOverrideFactory
from world.locations.services import (
    effective_owner,
    effective_value,
    end_tenancy,
    grant_tenancy,
    has_standing,
    is_owner,
    set_primary_home,
    tenancies_for,
    transfer_ownership,
)
from world.magic.factories import ResonanceFactory
from world.magic.services.resonance_environment import room_resonance_values
from world.scenes.models import Persona
from world.societies.factories import OrganizationFactory, OrganizationMembershipFactory

CRIME_DEFAULT = STAT_DEFAULTS[StatKey.CRIME]


class ALocationListReadsWhatWasWritten(RepeatReadsCase):
    @property
    def hall_profile(self) -> RoomProfile:
        return self.hall.room_profile

    @property
    def keep(self) -> Area:
        return Area.objects.get(pk=self.area_pk)

    @property
    def ysmay_persona(self) -> Persona:
        return self.ysmay.character_sheet.primary_persona

    @property
    def hobb_persona(self) -> Persona:
        return self.hobb.character_sheet.primary_persona

    def test_a_deed_on_the_room_beats_the_areas_and_ends_with_a_transfer(self) -> None:
        self.walk_the_loop()
        self.assertIsNone(effective_owner(self.hall))

        keep_deed = transfer_ownership(area=self.keep, to_persona=self.hobb_persona)
        self.assertEqual(effective_owner(self.hall), keep_deed)
        self.assertEqual(effective_owner(self.yard), keep_deed)
        self.assertTrue(is_owner(self.hobb_persona, self.hall))

        hall_deed = transfer_ownership(
            room_profile=self.hall_profile, to_persona=self.ysmay_persona
        )
        self.assertEqual(effective_owner(self.hall), hall_deed)
        self.assertEqual(effective_owner(self.yard), keep_deed)
        self.assertFalse(is_owner(self.hobb_persona, self.hall))

        newer_deed = transfer_ownership(
            room_profile=self.hall_profile, to_persona=self.hobb_persona
        )
        self.assertEqual(effective_owner(self.hall), newer_deed)
        self.assertFalse(is_owner(self.ysmay_persona, self.hall))

    def test_a_grant_gives_standing_until_it_is_ended(self) -> None:
        self.walk_the_loop()
        self.assertFalse(has_standing(self.ysmay_persona, self.hall))

        lease = grant_tenancy(
            kind=LocationRole.TENANT,
            room_profile=self.hall_profile,
            tenant_persona=self.ysmay_persona,
        )
        self.assertTrue(has_standing(self.ysmay_persona, self.hall, at_least=LocationRole.TENANT))
        self.assertFalse(has_standing(self.ysmay_persona, self.yard))

        end_tenancy(lease)
        self.assertFalse(has_standing(self.ysmay_persona, self.hall))

    def test_a_home_moved_to_another_room_is_no_longer_marked_on_the_first(self) -> None:
        self.walk_the_loop()
        persona = self.ysmay_persona
        for profile in (self.hall_profile, RoomProfile.objects.get(pk=self.yard_pk)):
            grant_tenancy(kind=LocationRole.TENANT, room_profile=profile, tenant_persona=persona)

        set_primary_home(persona=persona, room=self.hall)
        self.assertEqual([t.is_primary_home for t in tenancies_for(persona, self.hall)], [True])

        set_primary_home(persona=persona, room=self.yard)

        self.assertEqual([t.is_primary_home for t in tenancies_for(persona, self.hall)], [False])
        self.assertEqual([t.is_primary_home for t in tenancies_for(persona, self.yard)], [True])

    def test_a_grant_that_runs_out_is_gone_with_no_write(self) -> None:
        self.walk_the_loop()
        grant_tenancy(
            kind=LocationRole.GUEST,
            area=self.keep,
            tenant_persona=self.ysmay_persona,
            ends_at=timezone.now() + timedelta(hours=1),
        )
        self.assertTrue(has_standing(self.ysmay_persona, self.hall))

        later = timezone.now() + timedelta(hours=2)
        with patch("world.locations.services.timezone.now", return_value=later):
            self.assertFalse(has_standing(self.ysmay_persona, self.hall))

    def test_an_organizations_grant_reaches_a_member_until_they_leave(self) -> None:
        self.walk_the_loop()
        guild = OrganizationFactory()
        grant_tenancy(kind=LocationRole.TENANT, area=self.keep, tenant_organization=guild)
        self.assertFalse(has_standing(self.ysmay_persona, self.hall))

        membership = OrganizationMembershipFactory(persona=self.ysmay_persona, organization=guild)
        self.assertTrue(has_standing(self.ysmay_persona, self.hall))

        membership.left_at = timezone.now()
        membership.save()
        self.assertFalse(has_standing(self.ysmay_persona, self.hall))

    def test_a_modifier_adds_to_a_value_and_an_override_replaces_it(self) -> None:
        self.walk_the_loop()
        self.assertEqual(effective_value(self.hall, stat_key=StatKey.CRIME), CRIME_DEFAULT)

        on_keep = LocationValueModifierFactory(area=self.keep, stat_key=StatKey.CRIME, value=10)
        self.assertEqual(effective_value(self.hall, stat_key=StatKey.CRIME), CRIME_DEFAULT + 10)

        on_hall = LocationValueModifierFactory(
            on_room=True, room_profile=self.hall_profile, stat_key=StatKey.CRIME, value=5
        )
        self.assertEqual(effective_value(self.hall, stat_key=StatKey.CRIME), CRIME_DEFAULT + 15)
        self.assertEqual(effective_value(self.yard, stat_key=StatKey.CRIME), CRIME_DEFAULT + 10)

        fixed = LocationValueOverrideFactory(
            on_room=True, room_profile=self.hall_profile, stat_key=StatKey.CRIME, value=40
        )
        self.assertEqual(effective_value(self.hall, stat_key=StatKey.CRIME), 40)

        fixed.delete()
        on_hall.value = 7
        on_hall.save()
        self.assertEqual(effective_value(self.hall, stat_key=StatKey.CRIME), CRIME_DEFAULT + 17)

        on_hall.delete()
        on_keep.delete()
        self.assertEqual(effective_value(self.hall, stat_key=StatKey.CRIME), CRIME_DEFAULT)

    def test_a_resonance_laid_on_the_area_is_in_the_room_until_it_is_lifted(self) -> None:
        self.walk_the_loop()
        self.assertEqual(room_resonance_values(self.hall), {})

        grief = ResonanceFactory()
        laid = LocationValueModifierFactory(
            resonance_axis=True, area=self.keep, resonance=grief, value=30
        )
        self.assertEqual(room_resonance_values(self.hall), {grief: 30})

        laid.delete()
        self.assertEqual(room_resonance_values(self.hall), {})

    def test_an_area_moved_under_a_parent_takes_the_parents_values(self) -> None:
        self.walk_the_loop()
        duchy = AreaFactory(name="The Reach", level=AreaLevel.DUCHY)
        LocationValueModifierFactory(area=duchy, stat_key=StatKey.CRIME, value=20)
        self.assertEqual(effective_value(self.hall, stat_key=StatKey.CRIME), CRIME_DEFAULT)
        self.assertEqual(get_ancestry(self.keep), [self.keep])

        keep = self.keep
        keep.parent = duchy
        keep.save()
        self.assertEqual(effective_value(self.hall, stat_key=StatKey.CRIME), CRIME_DEFAULT + 20)
        self.assertEqual(get_ancestry(self.keep), [duchy, self.keep])
