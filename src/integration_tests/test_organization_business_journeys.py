"""Journeys for #2731: an organization thread works free while she is on its business.

Ysmay is a member of the Lantern Guild and has woven a thread onto it. She knows a climbing
technique, so her climbing capability grows with her power, and the thread adds a tier-0
bump to that power while the guild's business is hers. The owner's rulings of 2026-12-10:

- "whenever you're in a place tied to an organization, fighting an organization's enemies, or
  doing a mission/story on behalf of an organization"
- for a story, 2026-12-11: "Any named org counts", meaning every organization the story names
  as a subject
- "Functionally, this would be identical to a Covenant of the Court: doing something on behalf
  of your master means it's on"
- "anyone your organization has an opinion of, friend or foe, so 'helping organization's
  allies' would also count. so anyone it cares about"

One scenario is built once: the guild's hall (owned) and a street (nobody's), the guild's
rival (Despised), its friend (Liked) and a stranger, and a Court with its own hall and a
master who holds a regard of the guild's friend. Each test moves one piece inside its own
savepoint. Expected values come from the rulings and the climbing curve the grant states
(``value = base * 2 ** (sensitivity * power / power_per_doubling)``), never from the code's own
output.
"""

from __future__ import annotations

from decimal import Decimal

from django.urls import reverse
from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache

from evennia_extensions.factories import AccountFactory
from integration_tests.harness import JourneyCase
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.test_helpers import SeededLevelLadderMixin
from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
)
from world.conditions.factories import CapabilityTypeFactory
from world.covenants.constants import CovenantType
from world.covenants.factories import (
    CharacterCovenantRoleFactory,
    CovenantFactory,
    CovenantRoleFactory,
)
from world.covenants.models import Covenant
from world.locations.constants import HolderType, LocationParentType, LocationRole
from world.locations.factories import LocationOwnershipFactory
from world.locations.services import end_tenancy, grant_tenancy
from world.magic.constants import EffectKind, TargetKind
from world.magic.factories import (
    CharacterTechniqueFactory,
    ResonanceFactory,
    TechniqueCapabilityGrantFactory,
    TechniqueFactory,
    ThreadFactory,
    ThreadPullEffectFactory,
)
from world.magic.models import CapabilityPowerConfig
from world.magic.types.pull import PullActionContext
from world.mechanics.services import get_capability_sources_for_character
from world.missions.constants import MissionStatus
from world.missions.factories import MissionInstanceFactory, MissionParticipantFactory
from world.missions.models import MissionInstance
from world.npc_services.factories import NpcRegardFactory, NPCRoleFactory, NPCServiceOfferFactory
from world.scenes.constants import PersonaType
from world.scenes.factories import PersonaFactory, SceneFactory
from world.scenes.services import set_active_persona
from world.societies.factories import OrganizationFactory, OrganizationReputationFactory
from world.societies.models import Organization
from world.stories.constants import StakeSubjectKind
from world.stories.factories import (
    StoryFactory,
    StoryParticipationFactory,
    StoryProtectedSubjectFactory,
)
from world.stories.models import Story
from world.stories.types import StoryStatus
from world.vitals.models import CharacterVitals

CLIMBING = "climbing"
# The thread's tier-0 bump, 10 at thread level 10 (one bucket of ten levels), and the grant:
# 5 check points on a technique of intensity 10, every 10 points of power adding one level.
BUMP = 10
BASE = 5
INTENSITY = 10
PER_LEVEL = 10
# The seeded check ladder: level 1 starts at 18 points and every level after it is 8 wide, and
# level 0 is 0 points, so the 5 points of the grant are 5/18 of the way to level 1.
FIRST_LEVEL_POINTS = 18
LEVEL_WIDTH = 8
ENGAGED = "You engage your covenant role."
REFUSED = "You can engage this vow only while you are on your Court's business."


def climbing_at(power: int) -> int:
    """The climbing capability the grant states at ``power``, worked by hand on the ladder.

    The grant's level is 5/18 plus one level per 10 power; at level 1 and above a point on the
    ladder is 18 + 8 x (level - 1).
    """
    level = Decimal(BASE) / FIRST_LEVEL_POINTS + Decimal(power) / PER_LEVEL
    return round(FIRST_LEVEL_POINTS + LEVEL_WIDTH * (level - 1))


class WorkingForTheGuild(SeededLevelLadderMixin, JourneyCase):
    """The Lantern Guild's member climbs a little better on the guild's business."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        guild = OrganizationFactory(name="Lantern Guild")
        cls.guild_id = guild.pk
        hall = cls.make_room("The Guild Hall")
        street = cls.make_room("The Street")
        LocationOwnershipFactory(
            parent_type=LocationParentType.ROOM,
            area=None,
            room_profile=hall.room_profile,
            holder_type=HolderType.ORGANIZATION,
            holder_persona=None,
            holder_organization=guild,
        )
        SceneFactory(room=street, is_active=True)
        cls.hall_id, cls.street_id = hall.pk, street.pk

        tavern = cls.make_room("The Tavern")
        ysmay = cls.make_player("Ysmay", room=street)
        rival = cls.make_player("Brask", room=tavern)
        friend = cls.make_player("Dunmore", room=tavern)
        stranger = cls.make_player("Wren", room=street)
        for who in (ysmay, rival, friend, stranger):
            CharacterVitals.objects.create(
                character_sheet=who.sheet_data, health=50, max_health=50, base_max_health=50
            )
        # The guild's sworn enemy (Despised) and its friend (Liked); a stranger has no row.
        OrganizationReputationFactory(
            persona=rival.sheet_data.primary_persona, organization=guild, value=-600
        )
        OrganizationReputationFactory(
            persona=friend.sheet_data.primary_persona, organization=guild, value=300
        )

        CapabilityPowerConfig.objects.create(pk=1, power_per_level=PER_LEVEL)
        technique = TechniqueFactory(intensity=INTENSITY, damage_profile=False)
        TechniqueCapabilityGrantFactory(
            technique=technique,
            capability=CapabilityTypeFactory(name=CLIMBING),
            base_value=BASE,
            intensity_multiplier=Decimal("1.0"),
        )
        CharacterTechniqueFactory(character=ysmay.sheet_data, technique=technique)
        resonance = ResonanceFactory()
        ThreadFactory(
            owner=ysmay.sheet_data,
            resonance=resonance,
            level=10,
            target_kind=TargetKind.ORGANIZATION,
            target_organization=guild,
            target_trait=None,
        )
        ThreadPullEffectFactory(
            target_kind=TargetKind.ORGANIZATION,
            resonance=resonance,
            tier=0,
            effect_kind=EffectKind.INTENSITY_BUMP,
            intensity_bump_amount=BUMP,
            flat_bonus_amount=None,
        )

        # The Court: its own hall, and a master who holds a regard of the guild's friend.
        master = CharacterSheetFactory()
        court = CovenantFactory(covenant_type=CovenantType.COURT, leader=master)
        cls.court_id = court.pk
        court_hall = cls.make_room("The Court Hall")
        LocationOwnershipFactory(
            parent_type=LocationParentType.ROOM,
            area=None,
            room_profile=court_hall.room_profile,
            holder_type=HolderType.ORGANIZATION,
            holder_persona=None,
            holder_organization=court.organization,
        )
        cls.court_hall_id = court_hall.pk
        CharacterCovenantRoleFactory(
            covenant=court,
            covenant_role=CovenantRoleFactory(covenant_type=CovenantType.COURT),
            character_sheet=ysmay.sheet_data,
        )
        NpcRegardFactory(
            holder_persona=master.primary_persona,
            target_persona=friend.sheet_data.primary_persona,
            value=600,
        )
        cls.ysmay_id, cls.rival_id = ysmay.pk, rival.pk
        cls.friend_id, cls.stranger_id = friend.pk, stranger.pk
        # Every row above is on the identity map; each test reads it again by key.
        flush_cache()

    # -- the scenario's pieces, found again by key -----------------------------------------

    @property
    def guild(self):
        return Organization.objects.get(pk=self.guild_id)

    @property
    def court(self):
        return Covenant.objects.get(pk=self.court_id)

    def character(self, pk: int):
        return ObjectDB.objects.get(pk=pk)

    @property
    def ysmay(self):
        return self.character(self.ysmay_id)

    def room(self, pk: int):
        return self.character(pk)

    def go(self, character, room) -> None:
        self.assertTrue(character.move_to(room, quiet=True))

    def climbing(self) -> int:
        """The climbing capability on her sheet right now: the sweep her action list reads."""
        sources = get_capability_sources_for_character(self.ysmay)
        return next(s.value for s in sources if s.capability_name == CLIMBING)

    @property
    def unboosted(self) -> int:
        free = self.ysmay.threads.context_free_power
        return climbing_at(INTENSITY + free)

    @property
    def boosted(self) -> int:
        free = self.ysmay.threads.context_free_power
        return climbing_at(INTENSITY + free + BUMP)

    def assertOn(self) -> None:  # noqa: N802
        self.assertEqual(self.climbing(), self.boosted)

    def assertOff(self) -> None:  # noqa: N802
        self.assertEqual(self.climbing(), self.unboosted)

    # -- journey 1: the hall and the street -----------------------------------------------

    def test_the_hall_lends_strength_and_the_street_does_not(self) -> None:
        self.assertGreater(self.boosted, self.unboosted)
        self.assertOff()

        self.go(self.ysmay, self.room(self.hall_id))
        self.assertOn()

        self.go(self.ysmay, self.room(self.street_id))
        self.assertOff()

    def test_a_shop_the_guild_leases_lends_strength_in_the_same_session(self) -> None:
        shop = self.make_room("The Guild Shop")
        self.go(self.ysmay, shop)
        self.assertOff()

        lease = grant_tenancy(
            kind=LocationRole.TENANT,
            room_profile=shop.room_profile,
            tenant_organization=self.guild,
        )
        self.assertOn()

        end_tenancy(lease)
        self.assertOff()

    def test_a_guest_key_the_guild_holds_is_no_tie_to_the_place(self) -> None:
        annex = self.make_room("The Annex")
        grant_tenancy(
            kind=LocationRole.GUEST,
            room_profile=annex.room_profile,
            tenant_organization=self.guild,
        )
        self.go(self.ysmay, annex)

        self.assertOff()

    # -- journey 2: friend and foe --------------------------------------------------------

    def test_the_guilds_enemy_and_friend_lend_strength_and_a_stranger_does_not(self) -> None:
        street = self.room(self.street_id)
        rival = self.character(self.rival_id)
        friend = self.character(self.friend_id)
        tavern = rival.location
        self.assertOff()  # only a stranger shares her scene

        self.go(rival, street)
        self.assertOn()  # a sworn enemy, Despised
        self.go(rival, tavern)
        self.assertOff()

        self.go(friend, street)
        self.assertOn()  # an ally, Liked

    def test_an_enemy_wearing_a_mask_counts_as_nobody_and_her_own_mask_changes_nothing(
        self,
    ) -> None:
        rival = self.character(self.rival_id)
        self.go(rival, self.room(self.street_id))
        rival_sheet = rival.sheet_data
        self.assertOn()  # the Despised enemy shows his own face

        set_active_persona(
            rival_sheet,
            PersonaFactory(character_sheet=rival_sheet, persona_type=PersonaType.TEMPORARY),
        )
        self.assertOff()

        set_active_persona(rival_sheet, rival_sheet.primary_persona)
        ysmay_sheet = self.ysmay.sheet_data
        set_active_persona(
            ysmay_sheet,
            PersonaFactory(character_sheet=ysmay_sheet, persona_type=PersonaType.TEMPORARY),
        )
        self.assertOn()  # the thread is hers, whatever face she wears

    def test_fighting_the_guilds_enemy_lends_strength_without_a_shared_room(self) -> None:
        street = self.room(self.street_id)
        rival = self.character(self.rival_id)
        self.assertOff()

        encounter = CombatEncounterFactory(room=street)
        CombatParticipantFactory(encounter=encounter, character_sheet=self.ysmay.sheet_data)
        self.assertOff()  # alone in the fight

        CombatOpponentFactory(encounter=encounter, persona=rival.sheet_data.primary_persona)
        self.assertOn()

    # -- journey 3: a mission or a story --------------------------------------------------

    def guild_mission(self) -> MissionInstance:
        offer = NPCServiceOfferFactory(role=NPCRoleFactory(faction_affiliation=self.guild))
        mission = MissionInstanceFactory(status=MissionStatus.ACTIVE, source_offer=offer)
        MissionParticipantFactory(instance=mission, character=self.ysmay.sheet_data)
        return mission

    def test_the_guilds_mission_lends_strength_until_it_ends(self) -> None:
        mission = self.guild_mission()
        self.assertOn()

        mission.status = MissionStatus.COMPLETE
        mission.save()
        self.assertOff()

    def test_a_mission_from_a_room_trigger_has_no_organization(self) -> None:
        mission = MissionInstanceFactory(status=MissionStatus.ACTIVE, source_offer=None)
        MissionParticipantFactory(instance=mission, character=self.ysmay.sheet_data)

        self.assertOff()

    # A story touches an organization by naming it as a subject (``StoryProtectedSubject``).
    # The owner's ruling of 2026-12-11: "Any named org counts". A GM names it through the
    # protected-subjects API, the same seam the story page writes through.

    def name_as_subject(self, story: Story, organization: Organization) -> int:
        """A staff GM names ``organization`` as a subject of ``story``; returns the row id."""
        response = self.api(self.staff).post(
            reverse("storyprotectedsubject-list"),
            {
                "story": story.pk,
                "subject_kind": StakeSubjectKind.FACTION,
                "subject_organization": organization.pk,
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()["id"]

    @property
    def staff(self):
        return AccountFactory(is_staff=True)

    def story_she_is_in(self) -> Story:
        story = StoryFactory(status=StoryStatus.ACTIVE)
        StoryParticipationFactory(story=story, character=self.ysmay.sheet_data)
        return story

    def test_a_story_naming_the_guild_lends_strength_while_it_is_active(self) -> None:
        story = self.story_she_is_in()
        self.assertOff()  # a story that names nobody

        self.name_as_subject(story, self.guild)
        self.assertOn()  # same session: the write clears her cached commissions

        story.status = StoryStatus.COMPLETED
        story.save()
        self.assertOff()

    def test_a_story_that_stops_naming_the_guild_stops_lending_strength(self) -> None:
        story = self.story_she_is_in()
        subject_id = self.name_as_subject(story, self.guild)
        self.assertOn()

        url = reverse("storyprotectedsubject-detail", kwargs={"pk": subject_id})
        self.assertEqual(self.api(self.staff).delete(url).status_code, 204)
        self.assertOff()

    def test_a_story_naming_two_organizations_puts_her_on_the_business_of_both(self) -> None:
        story = self.story_she_is_in()
        self.name_as_subject(story, self.guild)
        self.name_as_subject(story, self.court.organization)

        self.assertOn()
        self.assertIn(ENGAGED, self.telnet(self.ysmay, "covenant engage"))

    def test_a_story_naming_no_organization_does_nothing(self) -> None:
        story = self.story_she_is_in()
        # An NPC's fate and a society: subjects, but no organization among them.
        StoryProtectedSubjectFactory(story=story)
        StoryProtectedSubjectFactory(
            story=story,
            subject_kind=StakeSubjectKind.FACTION,
            subject_sheet=None,
            subject_society=self.guild.society,
        )

        self.assertOff()
        self.assertIn(REFUSED, self.telnet(self.ysmay, "covenant engage"))

    def test_a_story_she_left_names_the_guild_for_nobody(self) -> None:
        story = StoryFactory(status=StoryStatus.ACTIVE)
        participation = StoryParticipationFactory(story=story, character=self.ysmay.sheet_data)
        self.name_as_subject(story, self.guild)
        self.assertOn()

        participation.is_active = False
        participation.save()
        self.assertOff()

    # -- journey 4: a repeat read costs nothing -------------------------------------------

    def assertSecondReadRunsNoQuery(self) -> None:  # noqa: N802
        handler = self.ysmay.threads
        ctx = PullActionContext()
        handler.contextual_thread_power(ctx)  # the first read loads what it reads

        with self.assertNumQueries(0):
            self.assertEqual(handler.contextual_thread_power(ctx), BUMP)

    def test_a_second_read_in_the_hall_runs_no_query(self) -> None:
        self.go(self.ysmay, self.room(self.hall_id))

        self.assertSecondReadRunsNoQuery()

    def test_a_second_read_beside_the_enemy_runs_no_query(self) -> None:
        self.go(self.character(self.rival_id), self.room(self.street_id))

        self.assertSecondReadRunsNoQuery()

    def test_a_second_read_on_a_mission_runs_no_query(self) -> None:
        self.guild_mission()

        self.assertSecondReadRunsNoQuery()

    # -- journey 5: the Court servant, same rule ------------------------------------------

    def test_the_court_servant_engages_in_the_courts_own_hall(self) -> None:
        self.go(self.ysmay, self.room(self.court_hall_id))

        self.assertIn(ENGAGED, self.telnet(self.ysmay, "covenant engage"))

    def test_the_court_servant_is_refused_in_the_street_beside_a_stranger(self) -> None:
        self.assertIn(REFUSED, self.telnet(self.ysmay, "covenant engage"))

    def test_the_court_servant_engages_beside_a_person_the_masters_regard_names(self) -> None:
        # Dunmore walks into the street scene; the master holds a regard of him.
        self.go(self.character(self.friend_id), self.room(self.street_id))

        self.assertIn(ENGAGED, self.telnet(self.ysmay, "covenant engage"))

    def test_the_court_servant_engages_on_a_mission_from_the_court(self) -> None:
        offer = NPCServiceOfferFactory(
            role=NPCRoleFactory(faction_affiliation=self.court.organization)
        )
        mission = MissionInstanceFactory(status=MissionStatus.ACTIVE, source_offer=offer)
        MissionParticipantFactory(instance=mission, character=self.ysmay.sheet_data)

        self.assertIn(ENGAGED, self.telnet(self.ysmay, "covenant engage"))

    def engaged(self) -> bool:
        from world.covenants.models import CharacterCovenantRole

        return CharacterCovenantRole.objects.get(
            character_sheet=self.ysmay.sheet_data, covenant_id=self.court_id
        ).engaged

    def test_the_court_servant_engages_by_herself_when_she_goes_on_the_courts_business(
        self,
    ) -> None:
        from world.covenants.services import evaluate_scene_engagement

        street = self.room(self.street_id)
        evaluate_scene_engagement(character_sheet=self.ysmay.sheet_data, room=street)
        self.assertFalse(self.engaged())  # a stranger's company is no business of the Court

        offer = NPCServiceOfferFactory(
            role=NPCRoleFactory(faction_affiliation=self.court.organization)
        )
        mission = MissionInstanceFactory(status=MissionStatus.ACTIVE, source_offer=offer)
        MissionParticipantFactory(instance=mission, character=self.ysmay.sheet_data)
        evaluate_scene_engagement(character_sheet=self.ysmay.sheet_data, room=street)

        self.assertTrue(self.engaged())

    def test_the_court_servant_engages_by_herself_on_walking_into_the_courts_hall(self) -> None:
        from world.covenants.services import evaluate_scene_engagement

        hall = self.room(self.court_hall_id)
        self.go(self.ysmay, hall)
        evaluate_scene_engagement(character_sheet=self.ysmay.sheet_data, room=hall)

        self.assertTrue(self.engaged())
