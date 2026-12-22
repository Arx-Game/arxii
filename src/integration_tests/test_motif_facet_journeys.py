"""Journeys: tying imagery (facets) to your magic (#5021).

Ysmay holds the Wildfire resonance. She ties Wolf to it with ``motif bindfacet``, and
the game starts counting it: a thread perk staff gated on Wolf is offered
to her technique thread, and a carried item bearing Wolf becomes an offering for Wildfire. She
cannot untie Wolf while a perk she holds needs it; once she refunds the perk she
can. The web does the same through ``/api/magic/motif-styles/bind-facet/``, and staff set
or fix the same rows on the Motif Resonance admin page.

Every expected line comes from the issue's spec and the owner's rulings: up to five
facets on one resonance, a facet may sit on several resonances, the resonance must be
claimed, an alias reaches its facet, and removing a facet a held perk needs is
refused until the perk is refunded.
"""

from __future__ import annotations

from django.utils import timezone
from evennia.accounts.models import AccountDB

from integration_tests.harness import JourneyCase
from world.character_creation.factories import single_resonance_weights
from world.checks.constants import ModifierLane
from world.checks.modifier_models import ModifierLevelBaseline
from world.items.factories import ItemFacetFactory, ItemInstanceFactory
from world.magic.constants import ComponentMode, TargetKind
from world.magic.factories import (
    CharacterResonanceFactory,
    CharacterTechniqueFactory,
    FacetFactory,
    ResonanceFactory,
    TechniqueFactory,
    ThreadPerkFactory,
    ThreadPerkHoldingFactory,
    primal_resonance,
)
from world.magic.models import (
    FacetAlias,
    MotifResonance,
    MotifResonanceAssociation,
    Thread,
    ThreadPerkHolding,
)
from world.magic.services.drift import qualifying_components

BIND_FACET_URL = "/api/magic/motif-styles/bind-facet/"
UNBIND_FACET_URL = "/api/magic/motif-styles/unbind-facet/"
LIST_URL = "/api/magic/motif-styles/"


class _FacetCase(JourneyCase):
    """Ysmay, who holds Wildfire and knows Frost Lash on a level-3 thread."""

    def setUp(self) -> None:
        super().setUp()
        self.room = self.make_room("The Loom Room")
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.sheet = self.ysmay.sheet_data
        self.wildfire = ResonanceFactory(name="Wildfire")
        self.tidewater = ResonanceFactory(name="Tidewater")
        CharacterResonanceFactory(character_sheet=self.sheet, resonance=self.wildfire)
        self.wolf = FacetFactory(name="Wolf")
        FacetAlias.objects.create(facet=self.wolf, name="Wolves")

    def facets_on(self, resonance) -> list[str]:
        return sorted(
            MotifResonanceAssociation.objects.filter(
                motif_resonance__motif__character=self.sheet,
                motif_resonance__resonance=resonance,
            ).values_list("facet__name", flat=True)
        )


class TyingAFacetOverTelnet(_FacetCase):
    def test_she_ties_wolf_by_its_alias_and_sees_it_listed(self) -> None:
        told = self.telnet(self.ysmay, "motif bindfacet Wolves=Wildfire")

        self.assertIn("Wolf is now tied to your Wildfire resonance.", told)
        self.assertEqual(self.facets_on(self.wildfire), ["Wolf"])
        listing = self.telnet(self.ysmay, "motif")
        self.assertIn("Your facets:", listing)
        self.assertIn("Wildfire: Wolf", listing)

    def test_tying_it_twice_changes_nothing(self) -> None:
        self.telnet(self.ysmay, "motif bindfacet Wolf=Wildfire")
        told = self.telnet(self.ysmay, "motif bindfacet Wolf=Wildfire")

        self.assertIn("Wolf is now tied to your Wildfire resonance.", told)
        self.assertEqual(self.facets_on(self.wildfire), ["Wolf"])

    def test_one_facet_sits_on_two_resonances(self) -> None:
        CharacterResonanceFactory(character_sheet=self.sheet, resonance=self.tidewater)
        self.telnet(self.ysmay, "motif bindfacet Wolf=Wildfire")
        self.telnet(self.ysmay, "motif bindfacet Wolf=Tidewater")

        self.assertEqual(self.facets_on(self.wildfire), ["Wolf"])
        self.assertEqual(self.facets_on(self.tidewater), ["Wolf"])

    def test_a_sixth_facet_is_refused(self) -> None:
        for name in ("Silk", "Scythe", "Red", "Moon", "Ash"):
            FacetFactory(name=name)
            self.telnet(self.ysmay, f"motif bindfacet {name}=Wildfire")

        told = self.telnet(self.ysmay, "motif bindfacet Wolf=Wildfire")

        self.assertIn("You cannot tie any more facets to that resonance.", told)
        self.assertEqual(len(self.facets_on(self.wildfire)), 5)
        self.assertNotIn("Wolf", self.facets_on(self.wildfire))

    def test_an_unclaimed_resonance_is_refused(self) -> None:
        told = self.telnet(self.ysmay, "motif bindfacet Wolf=Tidewater")

        self.assertIn("You have not claimed that resonance.", told)
        self.assertFalse(MotifResonanceAssociation.objects.exists())

    def test_an_unknown_facet_is_refused(self) -> None:
        told = self.telnet(self.ysmay, "motif bindfacet Griffon=Wildfire")

        self.assertIn("'Griffon' not found.", told)
        self.assertFalse(MotifResonanceAssociation.objects.exists())

    def test_untying_a_facet_she_never_tied_is_refused(self) -> None:
        told = self.telnet(self.ysmay, "motif unbindfacet Wolf=Wildfire")

        self.assertIn("That facet is not tied to that resonance.", told)

    def test_she_unties_it_again(self) -> None:
        self.telnet(self.ysmay, "motif bindfacet Wolf=Wildfire")

        told = self.telnet(self.ysmay, "motif unbindfacet Wolf=Wildfire")

        self.assertIn("Wolf is no longer tied to your Wildfire resonance.", told)
        self.assertEqual(self.facets_on(self.wildfire), [])


class AFacetGatedFlourishBecomesReachable(_FacetCase):
    """A flourish gated on Wolf appears once Wolf is tied, and holds Wolf while signed."""

    def setUp(self) -> None:
        super().setUp()
        # A level 30 thread earns 12 perk points here; the perk below costs 4.
        ModifierLevelBaseline.objects.update_or_create(
            lane=ModifierLane.THREAD_PERK_POINTS, level=30, defaults={"baseline": 12}
        )
        technique = TechniqueFactory(name="Frost Lash", level=1, damage_profile=False)
        CharacterTechniqueFactory(character=self.sheet, technique=technique)
        self.howl = ThreadPerkFactory(
            name="Howl of the Pack",
            required_facet=self.wolf,
            target_kind=TargetKind.TECHNIQUE,
            min_thread_level=30,
        )
        self.thread = Thread.objects.create(
            owner=self.sheet,
            resonance=self.wildfire,
            target_kind=TargetKind.TECHNIQUE,
            target_technique=technique,
            name=technique.name,
            level=30,  # the perk's minimum
        )
        self.ysmay.threads.invalidate()

    def offered(self) -> list[str]:
        from world.magic.services.perks import perks_open_to

        return [row.perk.name for row in perks_open_to(self.thread) if row.can_buy]

    def test_the_perk_is_buyable_only_once_wolf_is_tied(self) -> None:
        self.assertNotIn("Howl of the Pack", self.offered())

        self.telnet(self.ysmay, "motif bindfacet Wolf=Wildfire")

        self.assertIn("Howl of the Pack", self.offered())

    def test_wolf_cannot_be_untied_while_a_held_perk_needs_it(self) -> None:
        self.telnet(self.ysmay, "motif bindfacet Wolf=Wildfire")
        holding = ThreadPerkHoldingFactory(thread=self.thread, perk=self.howl)

        told = self.telnet(self.ysmay, "motif unbindfacet Wolf=Wildfire")

        self.assertIn("The perk Howl of the Pack needs that facet. Refund the perk first.", told)
        self.assertEqual(self.facets_on(self.wildfire), ["Wolf"])

        holding.refunded_at = timezone.now()
        holding.save(update_fields=["refunded_at"])
        told = self.telnet(self.ysmay, "motif unbindfacet Wolf=Wildfire")
        self.assertIn("Wolf is no longer tied to your Wildfire resonance.", told)
        self.assertEqual(self.facets_on(self.wildfire), [])

    def test_wolf_can_leave_one_resonance_while_another_still_carries_it(self) -> None:
        CharacterResonanceFactory(character_sheet=self.sheet, resonance=self.tidewater)
        self.telnet(self.ysmay, "motif bindfacet Wolf=Wildfire")
        self.telnet(self.ysmay, "motif bindfacet Wolf=Tidewater")
        ThreadPerkHoldingFactory(thread=self.thread, perk=self.howl)

        told = self.telnet(self.ysmay, "motif unbindfacet Wolf=Tidewater")

        self.assertIn("Wolf is no longer tied to your Tidewater resonance.", told)
        self.assertEqual(self.facets_on(self.wildfire), ["Wolf"])


class AFacetedItemBecomesAnOffering(_FacetCase):
    def test_a_wolf_pelt_counts_for_wildfire_once_wolf_is_tied(self) -> None:
        pelt = ItemInstanceFactory()
        ItemFacetFactory(item_instance=pelt, facet=self.wolf)
        self.assertEqual(qualifying_components(self.sheet, self.wildfire, [pelt]), [])

        self.telnet(self.ysmay, "motif bindfacet Wolf=Wildfire")

        offered = qualifying_components(self.sheet, self.wildfire, [pelt])
        self.assertEqual([(c.item, c.mode) for c in offered], [(pelt, ComponentMode.FACET)])


class TyingAFacetFromTheBrowser(_FacetCase):
    def client_for_ysmay(self):
        return self.api(self.account_of(self.ysmay))

    def page(self, url: str) -> str:
        """The spellbook route, naming the character the sheet page is about."""
        return f"{url}?character_sheet={self.sheet.pk}"

    def test_bind_list_and_unbind_over_rest(self) -> None:
        client = self.client_for_ysmay()
        body = {"facet_id": self.wolf.pk, "resonance_id": self.wildfire.pk}

        bound = client.post(self.page(BIND_FACET_URL), body, format="json")
        self.assertEqual(bound.status_code, 200, bound.content)
        listed = client.get(self.page(LIST_URL)).json()
        self.assertEqual(
            listed["facet_bindings"],
            [
                {
                    "facet_id": self.wolf.pk,
                    "facet_name": "Wolf",
                    "resonance_id": self.wildfire.pk,
                    "resonance_name": "Wildfire",
                }
            ],
        )
        sheet_motif = client.get(f"/api/character-sheets/{self.sheet.pk}/").json()["magic"]
        self.assertIn("Wolf", str(sheet_motif))

        unbound = client.post(self.page(UNBIND_FACET_URL), body, format="json")
        self.assertEqual(unbound.status_code, 200, unbound.content)
        self.assertEqual(client.get(self.page(LIST_URL)).json()["facet_bindings"], [])

    def test_refusals_are_clean_400s(self) -> None:
        client = self.client_for_ysmay()

        unclaimed = client.post(
            self.page(BIND_FACET_URL),
            {"facet_id": self.wolf.pk, "resonance_id": self.tidewater.pk},
            format="json",
        )
        self.assertEqual(unclaimed.status_code, 400)
        self.assertEqual(unclaimed.json()["detail"], "You have not claimed that resonance.")
        no_facet = client.post(
            self.page(BIND_FACET_URL),
            {"facet_id": 999999, "resonance_id": self.wildfire.pk},
            format="json",
        )
        self.assertEqual(no_facet.status_code, 400)
        self.assertEqual(no_facet.json()["detail"], "No such facet.")
        self.assertFalse(MotifResonanceAssociation.objects.exists())

    def test_another_players_character_is_out_of_reach(self) -> None:
        hobb = self.make_player("Hobb", room=self.room)
        client = self.api(self.account_of(hobb))

        response = client.post(
            self.page(BIND_FACET_URL),
            {"facet_id": self.wolf.pk, "resonance_id": self.wildfire.pk},
            format="json",
        )

        self.assertEqual(response.status_code, 404)
        self.assertFalse(MotifResonanceAssociation.objects.exists())


class StaffFixFacetsInAdmin(_FacetCase):
    def setUp(self) -> None:
        super().setUp()
        self.telnet(self.ysmay, "motif bindfacet Wolf=Wildfire")
        self.motif_resonance = MotifResonance.objects.get(
            motif__character=self.sheet, resonance=self.wildfire
        )
        staff = AccountDB.objects.create_superuser("facet_staff", "fs@example.com", "pw-123456")
        self.client.force_login(staff)
        self.url = f"/admin/arxii/motifresonance/{self.motif_resonance.pk}/change/"

    def _post(self, facet_rows: list[tuple[int | None, int, bool]]) -> object:
        """Post the change form with the facet inline holding ``(pk, facet_id, delete)``."""
        page = self.client.get(self.url)
        self.assertEqual(page.status_code, 200)
        data = {
            "motif": self.motif_resonance.motif_id,
            "resonance": self.wildfire.pk,
            "is_from_gift": "",
        }
        for inline in page.context["inline_admin_formsets"]:
            formset = inline.formset
            prefix = formset.prefix
            rows = facet_rows if formset.model is MotifResonanceAssociation else []
            data[f"{prefix}-TOTAL_FORMS"] = str(len(rows))
            data[f"{prefix}-INITIAL_FORMS"] = str(sum(1 for pk, _, _ in rows if pk))
            data[f"{prefix}-MIN_NUM_FORMS"] = "0"
            data[f"{prefix}-MAX_NUM_FORMS"] = "1000"
            for index, (pk, facet_id, delete) in enumerate(rows):
                data[f"{prefix}-{index}-id"] = str(pk or "")
                data[f"{prefix}-{index}-motif_resonance"] = str(self.motif_resonance.pk)
                data[f"{prefix}-{index}-facet"] = str(facet_id)
                if delete:
                    data[f"{prefix}-{index}-DELETE"] = "on"
        return self.client.post(self.url, data)

    def test_staff_add_red_and_remove_wolf(self) -> None:
        red = FacetFactory(name="Red")
        wolf_row = MotifResonanceAssociation.objects.get(facet=self.wolf)

        response = self._post([(wolf_row.pk, self.wolf.pk, True), (None, red.pk, False)])

        self.assertEqual(response.status_code, 302, response.content[:2000])
        self.assertEqual(self.facets_on(self.wildfire), ["Red"])

    def test_a_sixth_row_is_refused_with_the_cap(self) -> None:
        wolf_row = MotifResonanceAssociation.objects.get(facet=self.wolf)
        others = [FacetFactory(name=n) for n in ("Silk", "Scythe", "Red", "Moon", "Ash")]

        response = self._post(
            [(wolf_row.pk, self.wolf.pk, False)] + [(None, f.pk, False) for f in others]
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Maximum 5 facets per resonance.")
        self.assertEqual(self.facets_on(self.wildfire), ["Wolf"])


class AFlourishThatNeedsAFacetWaitsForPlay(JourneyCase):
    """Creation offers no flourish that needs a facet, and ties no facets (#5204).

    The owner ruled on 2026-11-18 that the motif leaves character creation, and on
    2026-12-12 that its facets are defined after creation. A facet is tied on the sheet
    (``TyingAFacetOverTelnet``, ``TyingAFacetFromTheBrowser``), and the flourish that needs
    it is bought in play (``AFacetGatedFlourishBecomesReachable``). Over the REST seam the
    browser uses, then the finalize step that writes the new character's magic.
    """

    DRAFTS = "/api/character-creation/drafts/"

    def setUp(self) -> None:
        super().setUp()
        from evennia_extensions.factories import AccountFactory
        from world.character_creation.factories import CharacterDraftFactory
        from world.magic.factories import GiftFactory, ensure_canonical_affinities

        ensure_canonical_affinities()
        self.frost = primal_resonance(name="Frost")
        self.wolf = FacetFactory(name="Wolf")
        gift = GiftFactory(name="Ember")
        self.technique = TechniqueFactory(gift=gift, name="Scorch Lash", level=1)
        self.howl = ThreadPerkFactory(
            name="Howl of the Pack",
            required_facet=self.wolf,
            min_thread_level=10,
            creation_point_cost=3,
        )
        self.ember = ThreadPerkFactory(
            name="Ember Trail", min_thread_level=10, creation_point_cost=3
        )
        self.account = AccountFactory()
        self.client_api = self.api(self.account)
        self.draft = CharacterDraftFactory(
            account=self.account,
            draft_data={
                "selected_gift_id": gift.pk,
                "selected_technique_ids": [self.technique.pk],
                "gift_resonance_weights": single_resonance_weights(self.frost),
            },
        )

    def offered_flourishes(self) -> list[str]:
        response = self.client_api.get(f"{self.DRAFTS}{self.draft.pk}/personalization-options/")
        self.assertEqual(response.status_code, 200, response.content)
        return [f["name"] for f in response.json()[0]["flourishes"]]

    def patch_draft(self, draft_data: dict):
        return self.client_api.patch(
            f"{self.DRAFTS}{self.draft.pk}/", {"draft_data": draft_data}, format="json"
        )

    def test_the_flourish_that_needs_no_facet_is_offered_and_finalize_holds_it(self) -> None:
        from world.character_creation.constants import TECHNIQUE_PERSONALIZATIONS_KEY
        from world.character_creation.services import finalize_magic_data
        from world.character_sheets.factories import CharacterSheetFactory
        from world.magic.factories import TraditionFactory
        from world.roster.factories import RosterEntryFactory

        self.assertEqual(self.offered_flourishes(), ["Ember Trail"])

        pick = {str(self.technique.pk): {"perk_id": self.ember.pk}}
        response = self.patch_draft({TECHNIQUE_PERSONALIZATIONS_KEY: pick})
        self.assertEqual(response.status_code, 200, response.content)
        # The text the Motif box saved until #5204. Finalize does not read it.
        self.patch_draft({"motif_description": "A wolf seen through silk."})
        self.draft.refresh_from_db()

        self.draft.selected_tradition = TraditionFactory()
        self.draft.save()
        sheet = CharacterSheetFactory()
        finalize_magic_data(self.draft, sheet)
        # The sheet page reads the roster entry a finished character always has.
        RosterEntryFactory(character_sheet=sheet)

        # The new character's Motif holds the gift resonance, no text and no facets.
        self.assertEqual(
            list(
                MotifResonance.objects.filter(motif__character=sheet).values_list(
                    "resonance__name", "motif__description"
                )
            ),
            [("Frost", "")],
        )
        self.assertFalse(
            MotifResonanceAssociation.objects.filter(
                motif_resonance__motif__character=sheet
            ).exists()
        )
        thread = Thread.objects.get(owner=sheet, target_technique=self.technique)
        holding = ThreadPerkHolding.objects.filter(thread=thread, perk=self.ember).held().get()
        # Creation points paid for it, so the thread spent no perk points.
        self.assertEqual(holding.points_spent, 0)
        # The character sheet lists the perk on the technique, under the perk's own name.
        from evennia_extensions.factories import AccountFactory

        staff = self.api(AccountFactory(is_staff=True))
        response = staff.get(f"/api/character-sheets/{sheet.pk}/")
        self.assertEqual(response.status_code, 200, response.content)
        (technique_entry,) = response.json()["magic"]["gifts"][0]["techniques"]
        self.assertEqual([p["name"] for p in technique_entry["perks"]], ["Ember Trail"])

    def test_a_facet_pick_sent_by_a_client_opens_nothing(self) -> None:
        from world.character_creation.constants import TECHNIQUE_PERSONALIZATIONS_KEY
        from world.magic.services.creation_personalization import (
            parse_personalization_picks,
            personalization_pick_errors,
        )

        # The key the Gift stage wrote until #5204. The server no longer reads it.
        self.patch_draft({"selected_gift_facet_ids": [self.wolf.pk]})
        self.assertEqual(self.offered_flourishes(), ["Ember Trail"])

        # A pick of the Wolf flourish is refused as a perk that is not on offer.
        pick = {str(self.technique.pk): {"perk_id": self.howl.pk}}
        self.patch_draft({TECHNIQUE_PERSONALIZATIONS_KEY: pick})
        self.draft.refresh_from_db()
        picks = parse_personalization_picks(
            self.draft.draft_data.get(TECHNIQUE_PERSONALIZATIONS_KEY),
            technique_ids=[self.technique.pk],
        )
        self.assertEqual(
            personalization_pick_errors(
                picks, techniques=[self.technique], resonance_id=self.frost.pk
            ),
            ["A chosen perk is no longer available."],
        )
