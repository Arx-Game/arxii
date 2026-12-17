"""Journeys for ``pact`` between organizations and for promised unions (#5350).

Two houses make a pact, ratify it and dissolve it. A betrothal is promised and broken, and a
marriage is ended. Each types what a player types and asserts what the player was told. The
pact with a being is proven in ``test_pact_card_journeys``.
"""

from __future__ import annotations

from integration_tests.harness import JourneyCase
from world.roster.factories import KinspersonFactory, UnionFactory
from world.roster.models import Union
from world.societies.factories import OrganizationFactory, OrganizationMembershipFactory
from world.societies.houses.models import Betrothal, OrgPact, PactKind

LANTERN_TO_MOTH = "pact propose The Lantern Guild to The Moth Club kind=Alliance"


def persona_of(character):
    return character.sheet_data.primary_persona


class PactsBetweenHouses(JourneyCase):
    """Ysmay leads the Lantern Guild and Hobb leads the Moth Club."""

    def setUp(self) -> None:
        super().setUp()
        self.room = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.hobb = self.make_player("Hobb", room=self.room)
        self.lantern = OrganizationFactory(name="The Lantern Guild")
        self.moth = OrganizationFactory(name="The Moth Club")
        OrganizationMembershipFactory(
            organization=self.lantern, persona=persona_of(self.ysmay), rank=1
        )
        OrganizationMembershipFactory(organization=self.moth, persona=persona_of(self.hobb), rank=1)
        self.alliance = PactKind.objects.create(name="Alliance", allied_share_pct=0)

    def test_a_pact_is_proposed_ratified_listed_and_dissolved(self) -> None:
        told = self.telnet(self.ysmay, LANTERN_TO_MOTH)
        pact = OrgPact.objects.get()
        self.assertIn(f"Proposed: #{pact.pk} Alliance to The Moth Club. They must ratify.", told)

        told = self.telnet(self.hobb, "pact")
        self.assertIn(f"#{pact.pk} Alliance: The Lantern Guild & The Moth Club", told)
        self.assertIn("awaiting ratification", told)

        told = self.telnet(self.hobb, f"pact ratify {pact.pk}")
        self.assertIn("The alliance is news.", told)
        self.assertIn("(standing)", self.telnet(self.hobb, "pact list"))

        told = self.telnet(self.hobb, f"pact ratify {pact.pk}")
        self.assertIn(f"'{pact.pk}' not found.", told)

        told = self.telnet(self.hobb, f"pact dissolve {pact.pk}")
        self.assertIn("Dissolved:", told)
        self.assertIn("No pacts stand.", self.telnet(self.hobb, "pact"))

    def test_an_unknown_house_kind_or_pact_is_not_found(self) -> None:
        told = self.telnet(
            self.ysmay, "pact propose The Lantern Guild to The Owl Club kind=Alliance"
        )
        self.assertIn("'The Owl Club' not found.", told)
        told = self.telnet(self.ysmay, "pact propose The Lantern Guild to The Moth Club kind=Truce")
        self.assertIn("'Truce' not found.", told)
        told = self.telnet(self.ysmay, "pact ratify 99")
        self.assertIn("'99' not found.", told)
        self.assertIn("pact ratify <pact>", self.telnet(self.ysmay, "pact ratify"))

    def test_only_leadership_may_propose(self) -> None:
        told = self.telnet(
            self.hobb, "pact propose The Lantern Guild to The Moth Club kind=Alliance"
        )
        self.assertFalse(OrgPact.objects.exists(), told)

    def test_a_betrothal_is_promised_and_broken(self) -> None:
        KinspersonFactory(name="Aldric Vale")
        KinspersonFactory(name="Maren Thorne")
        told = self.telnet(
            self.ysmay,
            "pact betroth a=Aldric Vale b=Maren Thorne senior=The Lantern Guild "
            "junior=The Moth Club",
        )
        vow = Betrothal.objects.get()
        self.assertIn(f"Promised: vow #{vow.pk}. A wedding rite will solemnize it.", told)
        self.assertIn(
            f"vow #{vow.pk}: Aldric Vale to Maren Thorne", self.telnet(self.ysmay, "pact")
        )

        told = self.telnet(self.hobb, f"pact breakvow {vow.pk} house=The Lantern Guild")
        self.assertIn("Only your house's leadership may break its word.", told)
        told = self.telnet(self.ysmay, f"pact breakvow {vow.pk} house=The Lantern Guild")
        self.assertIn("The promise is broken. The realm will hear of it.", told)

        told = self.telnet(
            self.ysmay, "pact betroth a=Nobody Known b=Maren Thorne senior=The Lantern Guild"
        )
        self.assertIn("'Nobody Known' not found.", told)

    def test_a_marriage_is_ended_by_either_spouse(self) -> None:
        mine = KinspersonFactory(name="Ysmay Kin", sheet=self.ysmay.sheet_data)
        union = UnionFactory(members=[mine, KinspersonFactory(name="Spouse Kin")])

        told = self.telnet(self.hobb, f"pact divorce {union.pk}")
        self.assertIn(f"'{union.pk}' not found.", told)

        told = self.telnet(self.ysmay, f"pact divorce {union.pk}")
        self.assertIn("The marriage is ended. Word of it will spread.", told)
        self.assertIsNotNone(Union.objects.get(pk=union.pk).ended_at)
        told = self.telnet(self.ysmay, f"pact divorce {union.pk}")
        self.assertIn("That marriage has already ended.", told)
