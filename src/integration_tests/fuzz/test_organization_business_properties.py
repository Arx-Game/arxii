"""Fuzz: when an organization thread works without a pull, and the Court's matching rule (#2731).

The owner's rulings of 2026-12-10 (``tmp/grill-2731-transcript.md``) are the source of every
expected value here, never what the code returns.

Rule 1: "the free boost would just be the thread without pulling it right? every thread should
work that way and it shouldn't require new code."

Rule 2: "whenever you're in a place tied to an organization, fighting an organization's enemies,
or doing a mission/story on behalf of an organization."

Rule 3: "Functionally, this would be identical to a Covenant of the Court: doing something on
behalf of your master means it's on."

Rule 4: "anyone your organization has an opinion of, friend or foe, so 'helping organization's
allies' would also count. so anyone it cares about." The spec reads an opinion as the
organization's reputation of the person outside the Unknown band (-99 to +99, the table in
``world/societies/CLAUDE.md``).

Rule 5 (2026-12-11), for a story: "Any named org counts". Every organization a story names as a
subject (an active ``StoryProtectedSubject``) counts, however many it names.

Every example builds its own world. A Hypothesis example is rolled back when it ends, so the
identity map is emptied before the next one is built.
"""

from __future__ import annotations

from dataclasses import dataclass

from evennia.utils.idmapper.models import flush_cache
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import ObjectDBFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.covenants.constants import CovenantType
from world.covenants.factories import (
    CharacterCovenantRoleFactory,
    CovenantFactory,
    CovenantRoleFactory,
)
from world.covenants.handlers import can_engage_membership
from world.locations.constants import HolderType, LocationParentType, LocationRole
from world.locations.factories import LocationOwnershipFactory, LocationTenancyFactory
from world.magic.constants import EffectKind, TargetKind
from world.magic.factories import ThreadFactory, ThreadPullEffectFactory
from world.magic.handlers import CharacterThreadHandler
from world.magic.services.resonance import _anchor_ambiently_active
from world.magic.types.pull import PullActionContext
from world.missions.constants import MissionStatus
from world.missions.factories import MissionInstanceFactory, MissionParticipantFactory
from world.npc_services.factories import NpcRegardFactory, NPCRoleFactory, NPCServiceOfferFactory
from world.scenes.constants import PersonaType
from world.scenes.factories import PersonaFactory, SceneFactory
from world.scenes.services import set_active_persona
from world.societies.factories import OrganizationFactory, OrganizationReputationFactory
from world.societies.on_business import is_on_organization_business
from world.stories.constants import StakeSubjectKind
from world.stories.factories import (
    StoryFactory,
    StoryParticipationFactory,
    StoryProtectedSubjectFactory,
)
from world.stories.types import StoryStatus

#: The Unknown band of the reputation table: a value inside it is no opinion at all.
_UNKNOWN_BAND = range(-99, 100)

_PLACES = ("none", "owned", "rented", "guest key")
#: A mission or story that counts, and each shape that the spec says does not: a run that has
#: ended, a run with no offering NPC (a room trigger, an item or a staff seed), a story that
#: names no organization, a story that names only another organization, and a story whose
#: naming of the organization has been withdrawn. Rule 5: a story that names two organizations
#: counts for each.
_COUNTING_COMMISSIONS = ("mission", "story", "story naming two")
_COMMISSIONS = (
    "none",
    *_COUNTING_COMMISSIONS,
    "abandoned mission",
    "mission without an offer",
    "finished story",
    "story naming nobody",
    "story naming another",
    "story naming it no longer",
)


@dataclass(frozen=True)
class Situation:
    """What a character is doing, drawn at random."""

    place: str
    scene: bool
    #: The reputation of a person who is present, or None for nobody present.
    person_reputation: int | None
    commission: str


@st.composite
def situations(draw: st.DrawFn) -> Situation:
    return Situation(
        place=draw(st.sampled_from(_PLACES)),
        scene=draw(st.booleans()),
        person_reputation=draw(st.one_of(st.none(), st.integers(-1000, 1000))),
        commission=draw(st.sampled_from(_COMMISSIONS)),
    )


def expected_on_business(situation: Situation) -> bool:
    """Rule 2: any one of the three is enough. A guest key is no tie to the place."""
    in_place = situation.place in ("owned", "rented")
    with_person = (
        situation.scene
        and situation.person_reputation is not None
        and situation.person_reputation not in _UNKNOWN_BAND
    )
    commissioned = situation.commission in _COUNTING_COMMISSIONS
    return in_place or with_person or commissioned


def _arrive(organization, situation: Situation):
    """A character standing in a room, living out ``situation`` for ``organization``."""
    flush_cache()
    room = ObjectDBFactory(db_key="Hall", db_typeclass_path="typeclasses.rooms.Room")
    sheet = CharacterSheetFactory()
    sheet.character.db_location = room
    sheet.character.save(update_fields=["db_location"])
    profile = room.room_profile
    if situation.place == "owned":
        LocationOwnershipFactory(
            parent_type=LocationParentType.ROOM,
            area=None,
            room_profile=profile,
            holder_type=HolderType.ORGANIZATION,
            holder_persona=None,
            holder_organization=organization,
        )
    elif situation.place in ("rented", "guest key"):
        LocationTenancyFactory(
            room_profile=profile,
            tenant_type=HolderType.ORGANIZATION,
            tenant_persona=None,
            tenant_organization=organization,
            kind=LocationRole.TENANT if situation.place == "rented" else LocationRole.GUEST,
        )
    if situation.scene:
        SceneFactory(room=room, is_active=True)
    if situation.person_reputation is not None:
        person = CharacterSheetFactory()
        person.character.db_location = room
        person.character.save(update_fields=["db_location"])
        OrganizationReputationFactory(
            persona=person.primary_persona,
            organization=organization,
            value=situation.person_reputation,
        )
    if (
        situation.commission.endswith("mission")
        or situation.commission == "mission without an offer"
    ):
        _take_part_in_a_mission(sheet, organization, situation.commission)
    elif "story" in situation.commission:
        _take_part_in_a_story(sheet, organization, situation.commission)
    return sheet


def _take_part_in_a_mission(sheet, organization, kind: str) -> None:
    if kind == "mission without an offer":
        instance = MissionInstanceFactory(status=MissionStatus.ACTIVE, source_offer=None)
    else:
        offer = NPCServiceOfferFactory(role=NPCRoleFactory(faction_affiliation=organization))
        status = MissionStatus.ABANDONED if kind == "abandoned mission" else MissionStatus.ACTIVE
        instance = MissionInstanceFactory(status=status, source_offer=offer)
    MissionParticipantFactory(instance=instance, character=sheet)


def _name_as_subject(story, organization, *, is_active: bool = True) -> None:
    StoryProtectedSubjectFactory(
        story=story,
        subject_kind=StakeSubjectKind.FACTION,
        subject_sheet=None,
        subject_organization=organization,
        is_active=is_active,
    )


def _take_part_in_a_story(sheet, organization, kind: str) -> None:
    story = StoryFactory(
        status=StoryStatus.COMPLETED if kind == "finished story" else StoryStatus.ACTIVE
    )
    StoryParticipationFactory(story=story, character=sheet)
    if kind == "story naming nobody":
        StoryProtectedSubjectFactory(story=story)  # an NPC's fate: a subject, no organization
    elif kind == "story naming another":
        _name_as_subject(story, OrganizationFactory())
    elif kind == "story naming it no longer":
        _name_as_subject(story, organization, is_active=False)
    else:
        if kind == "story naming two":
            _name_as_subject(story, OrganizationFactory())
        _name_as_subject(story, organization)


class OnOrganizationBusiness(HypothesisTestCase):
    """The check is true exactly when one of the three holds."""

    @given(situations())
    # The owner's own three cases, one at a time.
    @example(Situation("owned", False, None, "none"))
    @example(Situation("none", True, -800, "none"))
    @example(Situation("none", False, None, "story"))
    @example(Situation("none", False, None, "story naming two"))
    @example(Situation("none", False, None, "story naming nobody"))
    @example(Situation("none", False, None, "abandoned mission"))
    @example(Situation("none", False, None, "mission without an offer"))
    # Nothing at all, and a guest key beside a stranger.
    @example(Situation("none", False, None, "none"))
    @example(Situation("guest key", True, 40, "none"))
    @settings(max_examples=30, deadline=None)
    def test_any_one_of_the_three_is_enough(self, situation: Situation) -> None:
        """Rule 2: "whenever you're in a place tied to an organization, fighting an
        organization's enemies, or doing a mission/story on behalf of an organization."
        """
        organization = OrganizationFactory()
        sheet = _arrive(organization, situation)

        self.assertEqual(
            is_on_organization_business(sheet, organization), expected_on_business(situation)
        )


class FriendOrFoeAlike(HypothesisTestCase):
    """A person counts by whether the organization has an opinion, not by which way."""

    @given(st.integers(-1000, 1000))
    @example(-99)
    @example(99)
    @example(-100)
    @example(100)
    @settings(max_examples=30, deadline=None)
    def test_a_person_present_counts_when_the_reputation_is_outside_unknown(
        self, reputation: int
    ) -> None:
        """Rule 4: "anyone your organization has an opinion of, friend or foe". The answer for
        a reputation and for its opposite is the same: Disliked counts as Liked does."""
        results = []
        for value in (reputation, -reputation):
            organization = OrganizationFactory()
            sheet = _arrive(organization, Situation("none", True, value, "none"))
            results.append(is_on_organization_business(sheet, organization))

        self.assertEqual(results[0], reputation not in _UNKNOWN_BAND)
        self.assertEqual(results[0], results[1])


class TheHeadsRegardCounts(HypothesisTestCase):
    """A Court's leader is its head: a person the leader holds a regard of counts too."""

    @given(
        regard=st.integers(-1000, 1000),
        in_scene=st.booleans(),
        masked=st.booleans(),
        has_leader=st.booleans(),
    )
    @example(regard=-800, in_scene=True, masked=False, has_leader=True)
    @example(regard=600, in_scene=True, masked=False, has_leader=True)
    @example(regard=0, in_scene=True, masked=False, has_leader=True)
    @example(regard=-800, in_scene=True, masked=True, has_leader=True)
    @example(regard=-800, in_scene=False, masked=False, has_leader=True)
    @example(regard=-800, in_scene=True, masked=False, has_leader=False)
    @settings(max_examples=30, deadline=None)
    def test_any_nonzero_regard_of_a_person_showing_their_own_face_counts(
        self, regard: int, in_scene: bool, masked: bool, has_leader: bool
    ) -> None:
        """Rule 4: "anyone your organization has an opinion of, friend or foe, so 'helping
        organization's allies' would also count." The master's own opinion is the Court's
        (#1717): positive or negative counts, a zero does not, nobody present or a mask worn
        over the face the opinion names counts for nothing, and a Court with no leader has
        no master to hold one."""
        flush_cache()
        leader = CharacterSheetFactory()
        covenant = CovenantFactory(
            covenant_type=CovenantType.COURT, leader=leader if has_leader else None
        )
        room = ObjectDBFactory(db_key="Hall", db_typeclass_path="typeclasses.rooms.Room")
        sheet = CharacterSheetFactory()
        sheet.character.db_location = room
        sheet.character.save(update_fields=["db_location"])
        if in_scene:
            SceneFactory(room=room, is_active=True)
        person = CharacterSheetFactory()
        person.character.db_location = room
        person.character.save(update_fields=["db_location"])
        NpcRegardFactory(
            holder_persona=leader.primary_persona,
            target_persona=person.primary_persona,
            value=regard,
        )
        if masked:
            set_active_persona(
                person, PersonaFactory(character_sheet=person, persona_type=PersonaType.TEMPORARY)
            )

        on_business = is_on_organization_business(sheet, covenant.organization)

        self.assertEqual(on_business, has_leader and in_scene and not masked and regard != 0)


class OneRuleForBoth(HypothesisTestCase):
    """The Court's engagement and an organization thread's free boost give one answer."""

    @given(situations())
    @example(Situation("owned", False, None, "none"))
    @example(Situation("none", True, 600, "mission"))
    @example(Situation("none", False, None, "abandoned mission"))
    @example(Situation("none", False, None, "mission without an offer"))
    @example(Situation("none", False, None, "none"))
    @settings(max_examples=30, deadline=None)
    def test_court_engagement_equals_the_free_boost(self, situation: Situation) -> None:
        """Rule 3: "Functionally, this would be identical to a Covenant of the Court: doing
        something on behalf of your master means it's on."
        """
        covenant = CovenantFactory(covenant_type=CovenantType.COURT)
        sheet = _arrive(covenant.organization, situation)
        membership = CharacterCovenantRoleFactory(
            covenant=covenant,
            covenant_role=CovenantRoleFactory(covenant_type=CovenantType.COURT),
            character_sheet=sheet,
        )
        thread = ThreadFactory(
            owner=sheet,
            target_kind=TargetKind.ORGANIZATION,
            target_organization=covenant.organization,
            target_trait=None,
        )

        boost = _anchor_ambiently_active(thread, PullActionContext(), character=sheet.character)

        self.assertEqual(can_engage_membership(membership), boost)
        self.assertEqual(boost, expected_on_business(situation))


class OnlyItsOwnOrganization(HypothesisTestCase):
    """Business for one organization is nobody else's business."""

    @given(situations())
    @example(Situation("owned", True, 900, "mission"))
    @settings(max_examples=30, deadline=None)
    def test_a_thread_on_another_organization_stays_off(self, situation: Situation) -> None:
        """Every state built around organization A leaves a thread woven on organization B
        off, whatever she is doing for A. The pyromancer rule of #2708, for organizations."""
        organization = OrganizationFactory()
        other = OrganizationFactory()
        sheet = _arrive(organization, situation)
        thread = ThreadFactory(
            owner=sheet,
            target_kind=TargetKind.ORGANIZATION,
            target_organization=other,
            target_trait=None,
        )

        self.assertFalse(
            _anchor_ambiently_active(thread, PullActionContext(), character=sheet.character)
        )
        self.assertFalse(is_on_organization_business(sheet, other))


class TheBoostIsTheThreadWithoutAPull(HypothesisTestCase):
    """When the check holds, the thread adds what any other kind adds when its rule holds."""

    @given(situations(), st.integers(1, 9))
    @example(Situation("owned", False, None, "none"), 3)
    @example(Situation("none", False, None, "none"), 3)
    @settings(max_examples=30, deadline=None)
    def test_an_organization_thread_adds_its_tier_zero_bump_for_free(
        self, situation: Situation, bump: int
    ) -> None:
        """Rule 1: "the free boost would just be the thread without pulling it right? every
        thread should work that way." A trait thread whose trait the action uses is the
        reference: the organization thread adds the same tier-0 bump while the character is on
        the organization's business and nothing otherwise. No pull is spent: the handler is
        asked for the ambient power only."""
        organization = OrganizationFactory()
        sheet = _arrive(organization, situation)
        reference = ThreadFactory(owner=sheet, level=10)
        ThreadFactory(
            owner=sheet,
            resonance=reference.resonance,
            level=10,
            target_kind=TargetKind.ORGANIZATION,
            target_organization=organization,
            target_trait=None,
        )
        for kind in (TargetKind.TRAIT, TargetKind.ORGANIZATION):
            ThreadPullEffectFactory(
                target_kind=kind,
                resonance=reference.resonance,
                tier=0,
                effect_kind=EffectKind.INTENSITY_BUMP,
                intensity_bump_amount=bump,
                flat_bonus_amount=None,
            )
        handler = CharacterThreadHandler(sheet.character)

        with_trait_action = handler.contextual_thread_power(
            PullActionContext(involved_traits=(reference.target_trait_id,))
        )
        without = handler.contextual_thread_power(PullActionContext())

        trait_thread_adds = with_trait_action - without
        self.assertGreater(trait_thread_adds, 0)
        self.assertEqual(without, trait_thread_adds * expected_on_business(situation))
