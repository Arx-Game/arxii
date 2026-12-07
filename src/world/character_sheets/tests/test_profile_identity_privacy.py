"""Fail-closed identity gating on the character-sheet profile endpoint (#1109).

GET /api/character-sheets/{pk}/ is the "click a name -> profile" surface, reachable for any
character. It must not de-anonymize: a non-privileged viewer of a character presenting a
non-primary face (an anonymous mask, or a named alt with a hidden link) never sees the real
name / bio, and only the owner / staff ever see the full secret alt list.
"""

from django.test import tag
from rest_framework.test import APITestCase

from evennia_extensions.factories import AccountFactory
from evennia_extensions.models import PlayerData
from world.character_sheets.models import Gender
from world.covenants.factories import CharacterCovenantRoleFactory
from world.distinctions.factories import CharacterDistinctionFactory, DistinctionFactory
from world.distinctions.services import mint_distinction_secret
from world.forms.models import DetailsBox
from world.roster.factories import RosterEntryFactory, RosterTenureFactory
from world.roster.services.selection import set_selected_entry
from world.scenes.constants import PersonaType
from world.scenes.factories import PersonaDiscoveryFactory, PersonaFactory
from world.societies.factories import OrganizationMembershipFactory, VacancyFactory
from world.traits.factories import CharacterTraitValueFactory, StatTraitFactory


def _gender(key):
    return Gender.objects.get_or_create(key=key, defaults={"display_name": key.title()})[0]


class ProfileIdentityPrivacyTests(APITestCase):
    def _character_sheet(self, account, *, fake_active=False, extra_alt=False, gender_key="male"):
        roster_entry = RosterEntryFactory()
        player_data, _ = PlayerData.objects.get_or_create(account=account)
        RosterTenureFactory(player_data=player_data, roster_entry=roster_entry)
        # The viewer is the character the account is on (#4413), as login leaves it.
        set_selected_entry(player_data, roster_entry)
        sheet = roster_entry.character_sheet
        sheet.gender = _gender(gender_key)
        sheet.concept = "A secret villain"
        sheet.quote = "Mwahaha"
        sheet.background = "Born in the undercity"
        if fake_active:
            mask = PersonaFactory(
                character_sheet=sheet,
                is_fake_name=True,
                name="stag mask",
            )
            sheet.active_persona = mask
            # The noun is the gender the mask presents (#5403).
            DetailsBox.objects.create(persona=mask, shown_gender=sheet.gender)
        if extra_alt:
            PersonaFactory(
                character_sheet=sheet, name="Robert", persona_type=PersonaType.ESTABLISHED
            )
        sheet.save()
        return sheet

    def _get(self, sheet, viewer):
        self.client.force_authenticate(user=viewer)
        return self.client.get(f"/api/character-sheets/{sheet.pk}/")

    def test_non_owner_of_an_anonymous_character_sees_sdesc_and_redacted_bio(self) -> None:
        sheet = self._character_sheet(AccountFactory(), fake_active=True, extra_alt=True)
        viewer = AccountFactory()
        self._character_sheet(viewer)  # the viewer needs to be a player

        data = self._get(sheet, viewer).data
        assert data["identity"]["name"] == "a man wearing a stag mask"
        assert data["identity"]["concept"] == ""  # bio withheld
        assert data["identity"]["family"] is None
        # Only the presented face — never the secret alt list.
        assert len(data["personas"]) == 1
        assert data["personas"][0]["name"] == "a man wearing a stag mask"

    def test_owner_sees_their_full_sheet_including_every_persona(self) -> None:
        owner = AccountFactory()
        sheet = self._character_sheet(owner, fake_active=True, extra_alt=True)

        data = self._get(sheet, owner).data
        assert data["identity"]["concept"] == "A secret villain"  # revealed to the owner
        # mask + primary + Robert
        assert len(data["personas"]) == 3

    def test_staff_sees_the_full_sheet(self) -> None:
        sheet = self._character_sheet(AccountFactory(), fake_active=True, extra_alt=True)
        staff = AccountFactory(is_staff=True)
        data = self._get(sheet, staff).data
        assert data["identity"]["concept"] == "A secret villain"
        assert len(data["personas"]) == 3

    def test_non_owner_sees_presumed_importance_but_not_real_importance(self) -> None:
        """A held vacancy shows what outsiders assume; the family's real reckoning stays

        owner/staff-only, mirroring the age-axes leak-table pattern (#3648).
        """
        sheet = self._character_sheet(AccountFactory(), fake_active=False)
        vacancy = VacancyFactory(name="Low thug", importance=1, presumed_importance=7)
        OrganizationMembershipFactory(persona=sheet.primary_persona, vacancy=vacancy)
        viewer = AccountFactory()
        self._character_sheet(viewer)

        data = self._get(sheet, viewer).data
        assert data["identity"]["vacancy"]["name"] == "Low thug"
        assert data["identity"]["vacancy"]["presumed_importance"] == 7
        assert data["identity"]["vacancy"]["importance"] is None

    def test_owner_sees_the_real_importance_of_their_held_vacancy(self) -> None:
        owner = AccountFactory()
        sheet = self._character_sheet(owner, fake_active=False)
        vacancy = VacancyFactory(name="Low thug", importance=1, presumed_importance=7)
        OrganizationMembershipFactory(persona=sheet.primary_persona, vacancy=vacancy)

        data = self._get(sheet, owner).data
        assert data["identity"]["vacancy"]["importance"] == 1

    def test_no_held_vacancy_shows_null(self) -> None:
        owner = AccountFactory()
        sheet = self._character_sheet(owner, fake_active=False)

        data = self._get(sheet, owner).data
        assert data["identity"]["vacancy"] is None

    def test_non_owner_of_a_public_named_character_sees_bio_but_not_the_alt_list(self) -> None:
        sheet = self._character_sheet(AccountFactory(), fake_active=False, extra_alt=True)
        viewer = AccountFactory()
        self._character_sheet(viewer)

        data = self._get(sheet, viewer).data
        # Roster transparency: the public primary identity's bio is visible...
        assert data["identity"]["concept"] == "A secret villain"
        # ...but the secret alt list is NOT — only the presented (primary) face.
        assert len(data["personas"]) == 1

    def _set_body(self, sheet, *, inches=70, desc="a tall auburn-haired woman with a birthmark"):
        """Give a sheet an exact height + identifying free-text description."""
        sheet.true_height_inches = inches
        sheet.additional_desc = desc
        sheet.save(update_fields=["true_height_inches", "additional_desc"])

    def test_non_owner_of_an_anonymous_face_gets_band_not_exact_height_and_no_description(
        self,
    ) -> None:
        """A masked character leaks neither exact height nor identifying prose (#1325).

        The band is the one the mask claims (#5403), never the real body's.
        """
        from world.forms.factories import HeightBandFactory

        HeightBandFactory(name="average", display_name="Average", min_inches=66, max_inches=72)
        claimed = HeightBandFactory(
            name="towering", display_name="Towering", min_inches=80, max_inches=90
        )
        sheet = self._character_sheet(AccountFactory(), fake_active=True)
        self._set_body(sheet)
        box = DetailsBox.objects.get(persona=sheet.active_persona)
        box.shown_height_band = claimed
        box.save(update_fields=["shown_height_band"])
        viewer = AccountFactory()
        self._character_sheet(viewer)

        appearance = self._get(sheet, viewer).data["appearance"]
        # Exact inches are owner/staff-only; the observer sees only the coarse band.
        assert appearance["height_inches"] is None
        assert appearance["height_band"] == "Towering"
        # The free-text description must not leak through the mask.
        assert appearance["description"] == ""

    def test_owner_sees_exact_height_and_description(self) -> None:
        """The owner's own sheet shows the precise height + their description (#1325)."""
        from world.forms.factories import HeightBandFactory

        HeightBandFactory(name="average", display_name="Average", min_inches=66, max_inches=72)
        owner = AccountFactory()
        sheet = self._character_sheet(owner, fake_active=True)
        self._set_body(sheet)

        appearance = self._get(sheet, owner).data["appearance"]
        assert appearance["height_inches"] == 70
        assert appearance["height_band"] == "Average"
        assert appearance["description"] == "a tall auburn-haired woman with a birthmark"

    def test_non_owner_of_a_public_face_gets_band_but_keeps_public_description(self) -> None:
        """A public (non-masked) face still bands height for observers, but its desc is public.

        You can't measure exact inches by looking — but a public character's description is
        meant to be read, so only height is coarsened (#1325).
        """
        from world.forms.factories import HeightBandFactory

        HeightBandFactory(name="average", display_name="Average", min_inches=66, max_inches=72)
        sheet = self._character_sheet(AccountFactory(), fake_active=False)
        self._set_body(sheet, desc="an imposing figure")
        viewer = AccountFactory()
        self._character_sheet(viewer)

        appearance = self._get(sheet, viewer).data["appearance"]
        assert appearance["height_inches"] is None
        assert appearance["height_band"] == "Average"
        assert appearance["description"] == "an imposing figure"

    def test_a_discoverer_sees_the_revealed_identity(self) -> None:
        owner = AccountFactory()
        sheet = self._character_sheet(owner, fake_active=True)
        viewer = AccountFactory()
        viewer_sheet = self._character_sheet(viewer)
        PersonaDiscoveryFactory(
            persona=sheet.active_persona,
            linked_to=sheet.primary_persona,
            discovered_by=viewer_sheet,
        )

        data = self._get(sheet, viewer).data
        assert data["identity"]["name"] == f"stag mask ({sheet.primary_persona.name})"
        assert data["identity"]["concept"] == "A secret villain"  # discovery reveals the bio

    def test_mechanical_sections_are_private_from_a_non_owner(self) -> None:
        # A fully public, named character: roster transparency reveals the bio + story, but the
        # mechanical sheet (stats/skills/magic/goals) is private regardless — not browsable by a
        # passer-by, even of a non-anonymous character.
        sheet = self._character_sheet(AccountFactory(), fake_active=False)
        CharacterTraitValueFactory(
            character=sheet, trait=StatTraitFactory(name="strength"), value=5
        )
        viewer = AccountFactory()
        self._character_sheet(viewer)

        data = self._get(sheet, viewer).data
        # Story is public (roster transparency) for the revealed public face...
        assert data["story"]["background"] == "Born in the undercity"
        # ...but the stat block is private, even when there is data to show.
        assert data["stats"] == {}
        assert data["skills"] == []
        assert data["magic"] is None
        assert data["goals"] == []

    def test_owner_sees_their_private_mechanical_sections(self) -> None:
        owner = AccountFactory()
        sheet = self._character_sheet(owner, fake_active=False)
        # value=50 stores as internal ×10 (ADR-0193); the sheet shows the display value (5).
        CharacterTraitValueFactory(
            character=sheet, trait=StatTraitFactory(name="strength"), value=50
        )
        data = self._get(sheet, owner).data
        assert data["stats"] == {"strength": 50}
        assert data["story"]["background"] == "Born in the undercity"

    def test_covenant_roles_are_withheld_from_a_non_revealed_anonymous_figure(self) -> None:
        """#4207: the covenant block is public, but it belongs to the real identity.

        A covenant role is keyed on the sheet, so for a masked face it names the real
        character's covenant - and anyone who knows that covenant's roster then knows who
        is behind the mask. It follows the same reveal flag as the bio and appearance.
        """
        sheet = self._character_sheet(AccountFactory(), fake_active=True)
        CharacterCovenantRoleFactory(character_sheet=sheet)
        viewer = AccountFactory()
        self._character_sheet(viewer)

        data = self._get(sheet, viewer).data
        assert data["covenants"] == []

    def test_covenant_roles_are_withheld_behind_a_named_alt_with_a_hidden_link(self) -> None:
        """A named ESTABLISHED alt keeps its link to the primary hidden, covenant included."""
        sheet = self._character_sheet(AccountFactory(), extra_alt=True)
        sheet.active_persona = sheet.personas.get(name="Robert")
        sheet.save()
        CharacterCovenantRoleFactory(character_sheet=sheet)
        viewer = AccountFactory()
        self._character_sheet(viewer)

        data = self._get(sheet, viewer).data
        assert data["identity"]["name"] == "Robert"
        assert data["covenants"] == []

    @tag("regression")
    def test_a_face_made_after_the_sheet_was_read_still_hides_the_character(self) -> None:
        """Regression for #5381. A face made after a first read showed the real character.

        The list of a character's faces is kept on the shared sheet instance and is not
        read again on a later request, so a face made since was missing from it. A worn
        face the list lacked was read as no face at all, which shows the real name and bio.
        """
        sheet = self._character_sheet(AccountFactory())
        viewer = AccountFactory()
        self._character_sheet(viewer)
        # A first read, which leaves the list of faces on the sheet.
        assert self._get(sheet, viewer).data["identity"]["concept"] == "A secret villain"

        sheet.active_persona = PersonaFactory(
            character_sheet=sheet, name="The Grey Lady", persona_type=PersonaType.ESTABLISHED
        )
        sheet.save()

        data = self._get(sheet, viewer).data
        assert data["identity"]["name"] == "The Grey Lady"
        assert data["identity"]["concept"] == ""
        assert data["known_for"] == []
        assert [face["name"] for face in data["personas"]] == ["The Grey Lady"]

    def test_covenant_roles_show_once_the_mask_is_discovered(self) -> None:
        sheet = self._character_sheet(AccountFactory(), fake_active=True)
        role = CharacterCovenantRoleFactory(character_sheet=sheet)
        viewer = AccountFactory()
        viewer_sheet = self._character_sheet(viewer)
        PersonaDiscoveryFactory(
            persona=sheet.active_persona,
            linked_to=sheet.primary_persona,
            discovered_by=viewer_sheet,
        )

        data = self._get(sheet, viewer).data
        assert [row["covenant"] for row in data["covenants"]] == [role.covenant.name]

    def test_owner_sees_covenant_roles_behind_their_own_mask(self) -> None:
        owner = AccountFactory()
        sheet = self._character_sheet(owner, fake_active=True)
        role = CharacterCovenantRoleFactory(character_sheet=sheet)

        data = self._get(sheet, owner).data
        assert [row["covenant"] for row in data["covenants"]] == [role.covenant.name]

    def test_a_vow_sworn_under_an_alt_shows_on_the_alt_and_not_on_the_primary(self) -> None:
        """#4208: the block follows the face that swore. An unrevealed viewer of Robert
        sees Robert's covenant and nothing of the primary's; the same viewer of the
        primary face sees the primary's covenant and nothing of Robert's."""
        owner = AccountFactory()
        sheet = self._character_sheet(owner, extra_alt=True)
        robert = sheet.personas.get(name="Robert")
        as_primary = CharacterCovenantRoleFactory(character_sheet=sheet)
        as_robert = CharacterCovenantRoleFactory(character_sheet=sheet, sworn_as=robert)
        viewer = AccountFactory()
        self._character_sheet(viewer)

        sheet.active_persona = robert
        sheet.save()
        data = self._get(sheet, viewer).data
        assert data["identity"]["name"] == "Robert"
        assert [(row["covenant"], row["sworn_as"]) for row in data["covenants"]] == [
            (as_robert.covenant.name, "")
        ]

        sheet.active_persona = None
        sheet.save()
        data = self._get(sheet, viewer).data
        assert [(row["covenant"], row["sworn_as"]) for row in data["covenants"]] == [
            (as_primary.covenant.name, "")
        ]

    def test_a_revealed_viewer_sees_every_vow_each_naming_its_face(self) -> None:
        """The owner (or staff, or a discoverer) reads both rows on either face; a row
        sworn under a face other than the one presented says which."""
        owner = AccountFactory()
        sheet = self._character_sheet(owner, extra_alt=True)
        robert = sheet.personas.get(name="Robert")
        as_primary = CharacterCovenantRoleFactory(character_sheet=sheet)
        as_robert = CharacterCovenantRoleFactory(character_sheet=sheet, sworn_as=robert)

        data = self._get(sheet, owner).data
        rows = {row["covenant"]: row["sworn_as"] for row in data["covenants"]}
        assert rows == {as_primary.covenant.name: "", as_robert.covenant.name: "Robert"}

        sheet.active_persona = robert
        sheet.save()
        data = self._get(sheet, owner).data
        rows = {row["covenant"]: row["sworn_as"] for row in data["covenants"]}
        assert rows == {
            as_primary.covenant.name: sheet.primary_persona.name,
            as_robert.covenant.name: "",
        }

    def test_story_is_withheld_from_a_non_revealed_anonymous_figure(self) -> None:
        sheet = self._character_sheet(AccountFactory(), fake_active=True)
        viewer = AccountFactory()
        self._character_sheet(viewer)

        data = self._get(sheet, viewer).data
        # Anonymous and undiscovered: even the (otherwise public) story is withheld, because a
        # masked figure's real background would de-anonymize them.
        assert data["story"]["background"] == ""

    def test_owner_viewing_a_non_primary_face_sees_the_primary_in_parens(self) -> None:
        owner = AccountFactory()
        sheet = self._character_sheet(owner, fake_active=True)

        data = self._get(sheet, owner).data
        # The owner is never restricted, and a non-primary active face shows the real (primary)
        # identity in parens so it is never ambiguous which character the mask belongs to.
        assert data["identity"]["name"] == f"stag mask ({sheet.primary_persona.name})"

    def test_cover_persona_with_its_own_profile_shows_the_cover_bio(self) -> None:
        # #1270 slice 2 — a cover face that has authored its own profile reads as a real person:
        # its fabricated bio shows, NOT the real one, NOT blank. With no fabricated family on the
        # cover profile, family reads as None (the real one is never substituted in).
        from world.character_sheets.factories import ProfileFactory

        sheet = self._character_sheet(AccountFactory(), fake_active=True)  # presents "stag mask"
        cover = sheet.active_persona
        cover.profile = ProfileFactory(concept="A kindly merchant", background="Sells fine silks.")
        cover.save()
        viewer = AccountFactory()
        self._character_sheet(viewer)

        data = self._get(sheet, viewer).data
        assert data["identity"]["concept"] == "A kindly merchant"  # the cover's own bio
        assert data["story"]["background"] == "Sells fine silks."
        assert data["identity"]["family"] is None  # no fabricated family → none, never the real

    def test_cover_persona_presents_its_own_fabricated_lineage(self) -> None:
        # #1270 slice 3 — a cover with a fabricated family/heritage shows THAT lineage to an
        # outsider (so the cover reads as a real person), while the real lineage stays hidden.
        from world.character_sheets.factories import ProfileFactory
        from world.roster.factories import FamilyFactory

        real_family = FamilyFactory(name="Blackmoor")
        cover_family = FamilyFactory(name="Greenvale")
        sheet = self._character_sheet(AccountFactory(), fake_active=True)
        sheet.family = real_family  # the real lineage on true_profile
        sheet.save()
        cover = sheet.active_persona
        cover.profile = ProfileFactory(concept="A kindly merchant", family=cover_family)
        cover.save()
        viewer = AccountFactory()
        self._character_sheet(viewer)

        data = self._get(sheet, viewer).data
        # The outsider sees the cover's fabricated family, never the real "Blackmoor".
        assert data["identity"]["family"]["name"] == "Greenvale"

    def test_owner_of_a_cover_sees_their_real_lineage_not_the_cover(self) -> None:
        # The owner is revealed → sees the REAL family on true_profile, not the cover's fake one.
        from world.character_sheets.factories import ProfileFactory
        from world.roster.factories import FamilyFactory

        real_family = FamilyFactory(name="Blackmoor")
        cover_family = FamilyFactory(name="Greenvale")
        owner = AccountFactory()
        sheet = self._character_sheet(owner, fake_active=True)
        sheet.family = real_family
        sheet.save()
        cover = sheet.active_persona
        cover.profile = ProfileFactory(family=cover_family)
        cover.save()

        data = self._get(sheet, owner).data
        assert data["identity"]["family"]["name"] == "Blackmoor"  # the real lineage

    def test_anonymous_face_without_a_cover_profile_withholds_lineage(self) -> None:
        # No cover profile → an outsider sees no lineage at all (never the real one).
        from world.roster.factories import FamilyFactory

        sheet = self._character_sheet(AccountFactory(), fake_active=True)
        sheet.family = FamilyFactory(name="Blackmoor")
        sheet.save()
        viewer = AccountFactory()
        self._character_sheet(viewer)

        data = self._get(sheet, viewer).data
        assert data["identity"]["family"] is None

    def test_anonymous_face_without_a_cover_profile_still_redacts_bio(self) -> None:
        # No authored cover profile → the real bio is never shown to a non-owner (no de-anon).
        sheet = self._character_sheet(AccountFactory(), fake_active=True)  # mask, no own profile
        viewer = AccountFactory()
        self._character_sheet(viewer)
        data = self._get(sheet, viewer).data
        assert data["identity"]["concept"] == ""
        assert data["story"]["background"] == ""

    def _distinction_names(self, data) -> set[str]:
        return {d["name"] for d in data["distinctions"]}

    def test_a_secret_distinction_is_relocated_off_the_public_list(self) -> None:
        # A scandalous/criminal distinction is relocated into a Secret (#1334): it drops off the
        # public distinctions list so it can't out a passer-by — while the owner / staff still see
        # it. It surfaces for a learner on the secret tab, not here.
        sheet = self._character_sheet(AccountFactory(), fake_active=False)
        CharacterDistinctionFactory(
            character=sheet,
            distinction=DistinctionFactory(name="Renowned Duelist"),
        )
        secret_cd = CharacterDistinctionFactory(
            character=sheet,
            distinction=DistinctionFactory(name="Wanted Criminal"),
        )
        mint_distinction_secret(secret_cd)
        viewer = AccountFactory()
        self._character_sheet(viewer)

        assert self._distinction_names(self._get(sheet, viewer).data) == {"Renowned Duelist"}
        assert self._distinction_names(self._get(sheet, AccountFactory(is_staff=True)).data) == {
            "Renowned Duelist",
            "Wanted Criminal",
        }

    def test_owner_sees_every_distinction_including_secret(self) -> None:
        owner = AccountFactory()
        sheet = self._character_sheet(owner, fake_active=False)
        secret_cd = CharacterDistinctionFactory(
            character=sheet,
            distinction=DistinctionFactory(name="Wanted Criminal"),
        )
        mint_distinction_secret(secret_cd)
        data = self._get(sheet, owner).data["distinctions"]
        assert {(d["name"], d["is_secret"]) for d in data} == {("Wanted Criminal", True)}

    def test_player_gate_relocates_an_otherwise_public_distinction(self) -> None:
        # A player self-gating a normally-public distinction mints a Secret on that grant, so a
        # non-owner no longer sees it on the public list.
        sheet = self._character_sheet(AccountFactory(), fake_active=False)
        gated = CharacterDistinctionFactory(
            character=sheet,
            distinction=DistinctionFactory(name="Secret Affair"),
        )
        mint_distinction_secret(gated)
        viewer = AccountFactory()
        self._character_sheet(viewer)

        assert self._distinction_names(self._get(sheet, viewer).data) == set()
