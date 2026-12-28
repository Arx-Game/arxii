"""Journey: a GM finds a check to call, on the web and at the command line (#5697).

The catalog a GM browses holds the checks staff wrote and still use. A check staff retired is
not in it, and neither is a character's own signature magic check (#3070). The web picker's
search reads names, descriptions and traits as ``gm check find`` does, so one search finds the
same checks on either.
"""

from __future__ import annotations

from decimal import Decimal

from integration_tests.harness import JourneyCase
from world.checks.factories import CheckCategoryFactory, CheckTypeFactory, CheckTypeTraitFactory
from world.gm.constants import GMLevel
from world.gm.factories import GMProfileFactory
from world.traits.constants import TraitCategory, TraitType
from world.traits.factories import TraitFactory

CATALOG = "/api/checks/check-types/"


class AGMLooksUpACheckToCall(JourneyCase):
    def setUp(self) -> None:
        super().setUp()
        hall = self.make_room("The Long Hall")
        self.ravenna = self.make_player("Ravenna", room=hall)
        GMProfileFactory(account=self.account_of(self.ravenna), level=GMLevel.SENIOR)
        ysmay = self.make_player("Ysmay", room=hall)

        combat = CheckCategoryFactory(name="Feats of Arms")
        grit = TraitFactory(name="Grit", trait_type=TraitType.STAT, category=TraitCategory.PHYSICAL)
        self.strike = CheckTypeFactory(
            name="Power Strike", category=combat, description="Bring it down on them."
        )
        CheckTypeTraitFactory(check_type=self.strike, trait=grit, weight=Decimal("1.0"))
        self.vigil = CheckTypeFactory(
            name="Long Vigil", category=combat, description="Stay awake until dawn."
        )
        # The factory's own description is random words, and "power" is one of them.
        CheckTypeFactory(
            name="Slow Waltz",
            category=CheckCategoryFactory(name="Court Graces"),
            description="Three beats and a turn.",
        )
        # Both of these would answer every search below if the catalog held them.
        for name, hidden in (
            ("Power Strike (retired)", {"is_active": False}),
            ("Power Strike of Ysmay's own", {"owner_sheet": ysmay.sheet_data}),
        ):
            check = CheckTypeFactory(
                name=name, category=combat, description="Stay down until dawn.", **hidden
            )
            CheckTypeTraitFactory(check_type=check, trait=grit, weight=Decimal("1.0"))

    def on_the_web(self, **query: str) -> dict[str, str]:
        """The checks the picker lists for ``query``: each name with what it rolls."""
        response = self.api(self.account_of(self.ravenna)).get(CATALOG, query)
        self.assertEqual(response.status_code, 200, response.content)
        return {row["name"]: row["trait_summary"] for row in response.json()["results"]}

    def test_the_catalog_lists_the_checks_staff_wrote_and_still_use(self) -> None:
        listed = self.on_the_web()
        self.assertEqual(set(listed), {"Power Strike", "Long Vigil", "Slow Waltz"})
        in_arms = self.on_the_web(category="feats of arms")
        self.assertEqual(set(in_arms), {"Power Strike", "Long Vigil"})
        self.assertIn("Grit", listed["Power Strike"])

    def test_one_search_finds_the_same_checks_on_the_web_and_at_the_command_line(self) -> None:
        for search, found in (
            ("power", self.strike),
            ("grit", self.strike),
            ("dawn", self.vigil),
        ):
            with self.subTest(search=search):
                self.assertEqual(set(self.on_the_web(search=search)), {found.name})
                told = self.telnet(self.ravenna, f"gm check find {search}")
                self.assertIn(f"[{found.pk}] {found.name}", told)
                self.assertNotIn("(retired)", told)
                self.assertNotIn("Ysmay's own", told)

        self.assertEqual(self.on_the_web(search="flying"), {})
        self.assertIn(
            "No checks matched 'flying'.", self.telnet(self.ravenna, "gm check find flying")
        )
