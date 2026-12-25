"""Fuzz: where a character lives, through any order of renting, buying, visiting and leaving.

The rules, in the words that state them:

- "The first room a character rents or acquires becomes both their Evennia home and their
  declared residence", and it "never overwrites a residence the player has already chosen"
  (``maybe_default_residence``, #1514, #2036). A grant over a whole area, or to an
  organization, names no room of one person's.
- A GUEST grant is "a key to the front door and nothing else" (ADR-0305), and "a guest key is
  not a claim to live somewhere" (``set_primary_home``). #3902 gives "set primary home" to a
  tenant and above.
- One room at a time is marked as the home (``set_primary_home``).
- "A character shouldn't keep trickling resonance from a room they no longer have any standing
  in", and the home they recall to survives an eviction (``end_tenancy``). A lease her house
  house holds is standing of her own, though it names nobody's home.
- A home she claimed through somebody else's standing lasts no longer than that standing
  (``end_lapsed_home_claims``), and the residence goes with it unless something else holds it.
- The residence is the character's, so a room that either of her faces may live in stays hers.
- "A trustee may hold real authority over a keep they have never slept in" (#3902), so the
  trusteeship gives no home. A trustee can still choose the room.
- The daily trickle pays for a residence she may live in that day, and for no other.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta

from django.test import tag
from django.utils import timezone
from evennia.objects.models import ObjectDB
from hypothesis import example, given, settings, strategies as st

from evennia_extensions.factories import RoomProfileFactory
from evennia_extensions.models import RoomProfile
from integration_tests.fuzz.test_location_cascade_properties import (
    CHAMBER,
    WARD,
    YSMAY,
    HoldersCase,
)
from world.locations.constants import LocationRole
from world.locations.models import LocationTenancy
from world.locations.services import (
    RoomEditError,
    end_tenancy,
    grant_tenancy,
    set_primary_home,
    transfer_ownership,
)
from world.magic.factories import CharacterResonanceFactory, ResonanceFactory
from world.magic.services.gain import residence_trickle_tick, tag_room_resonance
from world.scenes.models import Persona
from world.societies.factories import OrganizationFactory, OrganizationMembershipFactory
from world.societies.models import Organization

YARD = "yard"
#: What can happen to Ysmay and one of the two rooms, each a method of the test case.
ACTS = (
    "rent",
    "key",
    "buy",
    "guild_rents",
    "ward_grant",
    "choose",
    "leave",
    "give_notice",
    "lose_home",
    "trust",
    "sell",
    "guild_moves_out",
    "face_rents",
    "face_key",
    "face_leaves",
)
#: The second face of Ysmay's character, as ``HoldersCase`` names it.
SECOND_FACE = "member"
acts = st.lists(st.tuples(st.sampled_from(ACTS), st.sampled_from([CHAMBER, YARD])), max_size=7)


@dataclass
class Life:
    """What the rules say of Ysmay so far."""

    home: str | None = None
    residence: str | None = None
    #: The room marked as the primary home.
    chosen: str | None = None
    #: Her running grants, oldest first, as ``(room, may live there, row)``.
    grants: list[tuple[str, bool, int]] = field(default_factory=list)
    #: The running grants of her second face, in the same form.
    face_grants: list[tuple[str, bool, int]] = field(default_factory=list)
    #: The grants in ``grants`` that are claims: made by choosing a home she could only
    #: live in through somebody else.
    claims: set[int] = field(default_factory=set)
    owned: set[str] = field(default_factory=set)
    guild_rooms: set[str] = field(default_factory=set)
    whole_ward: bool = False

    def rents(self, room: str) -> bool:
        return any(may_live for held, may_live, _pk in self.grants if held == room)

    def may_live_in(self, room: str) -> bool:
        return self.rents(room) or room in self.owned | self.guild_rooms or self.whole_ward

    def lives_in(self, room: str) -> bool:
        """Whether either face may live there."""
        return self.may_live_in(room) or any(
            may_live for held, may_live, _pk in self.face_grants if held == room
        )

    def stands_without_a_claim(self, room: str) -> bool:
        """Whether something besides a claim of hers lets her live in the room."""
        return (
            any(
                may_live and pk not in self.claims
                for held, may_live, pk in self.grants
                if held == room
            )
            or room in self.owned | self.guild_rooms
            or self.whole_ward
        )

    def drop_lapsed_claims(self) -> None:
        """A claim ends with the standing it was made from, and takes the residence along."""
        for row in list(self.grants):
            room, _may_live, pk = row
            if pk in self.claims and not self.stands_without_a_claim(room):
                self.grants.remove(row)
                if self.residence == room and not self.lives_in(room):
                    self.residence = None

    def takes(self, room: str) -> None:
        """A room of her own is home unless she has one, and her residence the same way."""
        self.home, self.residence = self.home or room, self.residence or room


class WhereAPersonLives(HoldersCase):
    @classmethod
    def make_more(cls) -> None:
        super().make_more()
        cls.limbo_pk = RoomProfileFactory().pk
        guild = OrganizationFactory()
        OrganizationMembershipFactory(
            organization=guild, persona=Persona.objects.get(pk=cls.people_pks[YSMAY])
        )
        cls.guild_pk = guild.pk
        copperi = ResonanceFactory(name="Copperi")
        CharacterResonanceFactory(
            character_sheet=Persona.objects.get(pk=cls.people_pks[YSMAY]).character_sheet,
            resonance=copperi,
        )
        for room in (CHAMBER, YARD):
            tag_room_resonance(RoomProfile.objects.get(pk=cls.room_pks[room]), copperi)

    def setUp(self) -> None:
        super().setUp()
        # Everybody starts at the home nobody chose, which reads as having none.
        self.enterContext(self.settings(DEFAULT_HOME=f"#{self.limbo_pk}"))

    def profile(self, room: str) -> RoomProfile:
        return RoomProfile.objects.get(pk=self.room_pks[room])

    def grant_a(self, kind: str, room: str, face: str = YSMAY) -> int:
        return grant_tenancy(
            kind=kind, room_profile=self.profile(room), tenant_persona=self.persona(face)
        ).pk

    def rent(self, life: Life, room: str) -> None:
        life.takes(room)
        life.grants.append((room, True, self.grant_a(LocationRole.TENANT, room)))

    def key(self, life: Life, room: str) -> None:
        life.grants.append((room, False, self.grant_a(LocationRole.GUEST, room)))

    def buy(self, life: Life, room: str) -> None:
        life.takes(room)
        life.owned.add(room)
        transfer_ownership(room_profile=self.profile(room), to_persona=self.persona(YSMAY))

    def trust(self, life: Life, room: str) -> None:
        life.grants.append((room, True, self.grant_a(LocationRole.TRUSTEE, room)))

    def sell(self, life: Life, room: str) -> None:
        if room in life.owned:
            life.owned.remove(room)
            transfer_ownership(room_profile=self.profile(room), to_persona=self.persona("stranger"))

    def face_rents(self, life: Life, room: str) -> None:
        life.takes(room)
        life.face_grants.append((room, True, self.grant_a(LocationRole.TENANT, room, SECOND_FACE)))

    def face_key(self, life: Life, room: str) -> None:
        life.face_grants.append((room, False, self.grant_a(LocationRole.GUEST, room, SECOND_FACE)))

    def face_leaves(self, life: Life, room: str) -> None:
        self.end_first(life, life.face_grants, room)

    def guild_moves_out(self, life: Life, room: str) -> None:
        life.guild_rooms.discard(room)
        for lease in LocationTenancy.objects.filter(
            tenant_organization_id=self.guild_pk, room_profile=self.profile(room)
        ):
            end_tenancy(lease)

    def guild_rents(self, life: Life, room: str) -> None:
        life.guild_rooms.add(room)
        grant_tenancy(
            kind=LocationRole.TENANT,
            room_profile=self.profile(room),
            tenant_organization=Organization.objects.get(pk=self.guild_pk),
        )

    def ward_grant(self, life: Life, _room: str) -> None:
        life.whole_ward = True
        grant_tenancy(
            kind=LocationRole.TENANT,
            area=self.at(WARD)["area"],
            tenant_persona=self.persona(YSMAY),
        )

    def choose(self, life: Life, room: str) -> None:
        if not life.may_live_in(room):
            with self.assertRaises(RoomEditError):
                set_primary_home(persona=self.persona(YSMAY), room=self.room(room))
            return
        marked = set_primary_home(persona=self.persona(YSMAY), room=self.room(room))
        life.home = life.residence = life.chosen = room
        if not life.rents(room):
            life.grants.append((room, True, marked.pk))
            if room not in life.owned:
                life.claims.add(marked.pk)

    def leave(self, life: Life, room: str) -> None:
        self.end_first(life, life.grants, room)

    def end_first(self, life: Life, grants: list[tuple[str, bool, int]], room: str) -> None:
        ended = next((row for row in grants if row[0] == room), None)
        if ended is None:
            return
        grants.remove(ended)
        end_tenancy(LocationTenancy.objects.get(pk=ended[2]))
        if life.residence == room and not life.lives_in(room):
            life.residence = None

    def give_notice(self, life: Life, room: str) -> None:
        """A planned end: the residence goes at once, and the grant runs until its day."""
        planned = next((row for row in life.grants if row[0] == room), None)
        if planned is None:
            return
        end_tenancy(
            LocationTenancy.objects.get(pk=planned[2]),
            ended_at=timezone.now() + timedelta(days=30),
        )
        life.grants.remove(planned)
        if life.residence == room and not life.lives_in(room):
            life.residence = None
        life.grants.insert(0, planned)

    def lose_home(self, life: Life, _room: str) -> None:
        """The room she recalls to is torn down. The residence she declared is still hers."""
        life.home = None
        character = self.persona(YSMAY).character_sheet.character
        character.home = ObjectDB.objects.get(pk=self.limbo_pk)

    @tag("regression")
    @settings(max_examples=30, deadline=None)
    @given(acts=acts)
    @example(acts=[("key", CHAMBER)])
    @example(acts=[("rent", YARD), ("key", CHAMBER), ("choose", CHAMBER)])
    @example(acts=[("rent", CHAMBER), ("key", CHAMBER), ("leave", CHAMBER), ("leave", CHAMBER)])
    @example(acts=[("key", CHAMBER), ("rent", CHAMBER), ("leave", CHAMBER)])
    @example(acts=[("rent", CHAMBER), ("buy", YARD), ("leave", CHAMBER), ("choose", YARD)])
    @example(acts=[("ward_grant", YARD), ("guild_rents", CHAMBER), ("choose", CHAMBER)])
    @example(acts=[("guild_rents", CHAMBER), ("rent", CHAMBER), ("leave", CHAMBER)])
    @example(acts=[("rent", CHAMBER), ("lose_home", CHAMBER), ("rent", YARD)])
    @example(acts=[("rent", CHAMBER), ("give_notice", CHAMBER), ("choose", CHAMBER)])
    @example(acts=[("rent", CHAMBER), ("face_key", CHAMBER), ("face_leaves", CHAMBER)])
    @example(acts=[("face_rents", CHAMBER), ("rent", CHAMBER), ("leave", CHAMBER)])
    @example(acts=[("trust", CHAMBER)])
    @example(acts=[("trust", CHAMBER), ("choose", CHAMBER)])
    @example(acts=[("buy", CHAMBER), ("sell", CHAMBER)])
    @example(
        acts=[
            ("rent", CHAMBER),
            ("guild_rents", CHAMBER),
            ("leave", CHAMBER),
            ("guild_moves_out", CHAMBER),
        ]
    )
    @example(acts=[("guild_rents", CHAMBER), ("choose", CHAMBER), ("guild_moves_out", CHAMBER)])
    @example(acts=[("buy", CHAMBER), ("choose", CHAMBER), ("sell", CHAMBER)])
    @example(
        acts=[
            ("guild_rents", CHAMBER),
            ("choose", CHAMBER),
            ("buy", CHAMBER),
            ("guild_moves_out", CHAMBER),
            ("sell", CHAMBER),
        ]
    )
    def test_a_first_room_or_a_chosen_one_is_home_and_a_key_never_is(
        self, acts: list[tuple[str, str]]
    ) -> None:
        """Regression for #5677. A guest key became its holder's home and declared residence,
        could be marked as their primary home, and cleared a tenant's residence when it ended.
        So did a key that the character's second face gave back. A trusteeship became a home, and
        a residence that was sold went on paying each day."""
        self.persona(YSMAY).character_sheet.character.home = ObjectDB.objects.get(pk=self.limbo_pk)
        life = Life()
        for act, room in acts:
            getattr(self, act)(life, room)
            life.drop_lapsed_claims()
            sheet = self.persona(YSMAY).character_sheet
            self.assertEqual(
                (sheet.character.db_home_id, sheet.current_residence_id),
                (self.room_pks.get(life.home, self.limbo_pk), self.room_pks.get(life.residence)),
                (act, room),
            )
        pays = life.residence is not None and life.lives_in(life.residence)
        self.assertEqual(residence_trickle_tick().residence_grants_issued, int(pays))
        marked = LocationTenancy.objects.filter(is_primary_home=True)
        self.assertEqual(
            [
                (row.room_profile_id, row.kind == LocationRole.GUEST, row.tenant_persona)
                for row in marked
            ],
            [(self.room_pks[life.chosen], False, self.persona(YSMAY))] if life.chosen else [],
        )
