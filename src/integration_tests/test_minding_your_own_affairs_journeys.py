"""Journeys for the commands ledger (#3657, tranche 18): minding your own affairs. A
character manufactures a scandal against someone who let her, and names a crime; tells
the tale of a deed and another writes down what he heard; sets the terms on which others
may act on her; searches a room and opens an investigation from the lead it turns up;
opens and closes a window in the room she keeps; gathers what her own crime left behind
and disposes of it (tranche 21). Each types what the person types through the real
command handler and asserts what they were told and what the rows now hold."""

from __future__ import annotations

from django.db import connection
from django.test import override_settings
from django.test.utils import CaptureQueriesContext
from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache

from actions.constants import ActionBackend
from actions.definitions.world_builder import StaffSetExitDetailAction
from actions.player_interface import dispatch_player_action
from actions.types import ActionRef, ActionResult
from commands import pending_actions
from evennia_extensions.constants import ExitKind
from evennia_extensions.factories import CharacterFactory, ObjectDBFactory, RoomProfileFactory
from evennia_extensions.models import ExitProfile
from evennia_extensions.services.exits import exit_kind_of, is_locked
from integration_tests.harness import JourneyCase
from world.action_points.models import ActionPointPool
from world.areas.constants import AreaLevel
from world.areas.factories import AreaFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.test_helpers import force_check_outcome
from world.clues.constants import ClueResolution
from world.clues.factories import ClueFactory, RoomClueFactory
from world.clues.models import CharacterClue
from world.consent.constants import ConsentMode
from world.consent.factories import SocialConsentCategoryFactory
from world.consent.models import (
    SocialConsentBlacklist,
    SocialConsentCategoryRule,
    SocialConsentPreference,
    SocialConsentWhitelist,
)
from world.items.models import ItemInstance
from world.justice.constants import EvidenceState
from world.justice.factories import CrimeKindFactory
from world.justice.models import AccusationCrimeClaim, CrimeEvidence
from world.justice.services import tag_deed_crimes
from world.locations.constants import LocationRole
from world.locations.factories import LocationTenancyFactory
from world.projects.constants import ProjectKind, ProjectStatus
from world.projects.models import Project
from world.room_features.factories import RoomFeatureInstanceFactory
from world.room_features.seeds import ensure_lab_kind
from world.scenes.factories import SceneFactory
from world.scenes.models import Interaction
from world.secrets.constants import SecretProvenance
from world.secrets.models import Secret
from world.secrets.services import grant_secret_knowledge
from world.seeds.checks import seed_check_resolution_tables
from world.seeds.investigation_checks import seed_investigation_check_content
from world.seeds.security_checks import seed_security_check_content
from world.societies.factories import LegendEntryFactory
from world.societies.models import LegendDeedStory, LegendSpread, PersonaDeedKnowledge
from world.traits.factories import CheckOutcomeFactory, ensure_level_ladder


def persona_of(character):
    return character.sheet_data.primary_persona


def tenure_of(character):
    return character.sheet_data.roster_entry.tenures.get(end_date__isnull=True)


def fill_action_points(character) -> None:
    pool = ActionPointPool.get_or_create_for_character(character)
    pool.current = 200
    pool.save()


class ManufacturingAScandal(JourneyCase):
    """Ysmay has it in for Hobb. Whether she may frame him is his consent to give, a
    named crime draws the law's eye, and the scandal is his to dispute."""

    def setUp(self) -> None:
        super().setUp()
        self.tavern = self.make_room("The Gilded Cup")
        self.ysmay = self.make_player("Ysmay", room=self.tavern)
        self.hobb = self.make_player("Hobb", room=self.tavern)
        # Antagonism is opt-in: the seeded category admits friends and the whitelist only.
        SocialConsentCategoryFactory(
            key="antagonism", name="All Antagonism", default_mode=ConsentMode.FRIENDS_WHITELIST
        )
        CrimeKindFactory(slug="theft", name="Theft")

    def test_a_scandal_and_then_a_crime(self) -> None:
        usage = "accuse <target>=<content>"
        self.assertIn(usage, self.telnet(self.ysmay, "accuse"))
        self.assertIn(usage, self.telnet(self.ysmay, "accuse Hobb ="))
        self.assertIn(usage, self.telnet(self.ysmay, "accuse = he waters the wine"))
        self.assertIn(
            "'Nobody' not found.",
            self.telnet(self.ysmay, "accuse Nobody = he waters the wine"),
        )

        told = self.telnet(self.ysmay, "accuse Hobb = he waters the wine")
        self.assertIn(
            "Hobb has not agreed to be antagonised. You cannot make up a scandal about them.",
            told,
        )
        self.assertFalse(Secret.objects.filter(subject_sheet=self.hobb.sheet_data).exists())

        self.assertIn(
            "All Antagonism set to everyone.",
            self.telnet(self.hobb, "consent category antagonism=everyone"),
        )
        told = self.telnet(self.ysmay, "accuse Hobb = he waters the wine")
        self.assertIn("You make up a scandal about Hobb.", told)
        scandal = Secret.objects.get(subject_sheet=self.hobb.sheet_data)
        self.assertEqual(scandal.provenance, SecretProvenance.ACCUSATION)
        self.assertEqual(scandal.content, "he waters the wine")

        crime_usage = "accuse crime <target>=<crime>"
        self.assertIn(
            "'he stole it' not found.", self.telnet(self.ysmay, "accuse/crime Hobb = he stole it")
        )
        self.assertIn(
            "Say what you accuse them of.",
            self.telnet(self.ysmay, "accuse/crime Hobb = theft :"),
        )
        self.assertIn(crime_usage, self.telnet(self.ysmay, "accuse/crime = theft : he stole it"))
        self.assertIn(
            "'arson' not found.",
            self.telnet(self.ysmay, "accuse/crime Hobb = arson : he burned the mill"),
        )
        told = self.telnet(self.ysmay, "accuse/crime Hobb = theft : he stole the chalice")
        self.assertIn(
            "You accuse Hobb of Theft. Where that's a crime, the law will suspect them "
            "until someone disproves it.",
            told,
        )
        claim = AccusationCrimeClaim.objects.get(secret__content="he stole the chalice")
        self.assertEqual(claim.crime_kind.slug, "theft")
        self.assertEqual(claim.secret.subject_sheet_id, self.hobb.sheet_data.pk)

    def test_the_scandal_is_his_to_dispute(self) -> None:
        self.assertIn(
            "You know of no made-up scandals that you can refute.",
            self.telnet(self.hobb, "accuse/refute"),
        )
        self.assertIn("'first' not found.", self.telnet(self.hobb, "accuse/refute first"))
        self.assertIn("'3' not found.", self.telnet(self.hobb, "accuse/refute 3"))
        self.assertIn(
            "You have no proof that anyone made up a scandal.",
            self.telnet(self.hobb, "accuse/denounce"),
        )
        self.assertIn("'x' not found.", self.telnet(self.hobb, "accuse/denounce x"))
        self.assertIn("'2' not found.", self.telnet(self.hobb, "accuse/denounce 2"))

        self.telnet(self.hobb, "consent category antagonism=everyone")
        self.telnet(self.ysmay, "accuse Hobb = he waters the wine")
        scandal = Secret.objects.get(subject_sheet=self.hobb.sheet_data)
        grant_secret_knowledge(roster_entry=self.hobb.sheet_data.roster_entry, secret=scandal)

        told = self.telnet(self.hobb, "accuse/refute")
        self.assertIn("Scandals you could refute:", told)
        self.assertIn("  1. he waters the wine", told)
        # The Gilded Cup is no social hub, so the defense cannot be made here.
        self.assertIn(
            "You can only work the rumor mill at a social hub.",
            self.telnet(self.hobb, "accuse/refute 1"),
        )


class SpreadingATale(JourneyCase):
    """Ysmay sank the Argent. She tells the tale in the Long Hall's scene; Hobb, who had
    never heard of it, writes down what he heard."""

    def setUp(self) -> None:
        super().setUp()
        self.hall = self.make_room("The Long Hall")
        self.ysmay = self.make_player("Ysmay", room=self.hall)
        self.hobb = self.make_player("Hobb", room=self.hall)
        self.scene = SceneFactory(
            room=self.hall,
            participants=[self.account_of(self.ysmay), self.account_of(self.hobb)],
        )
        self.deed = LegendEntryFactory(
            persona=persona_of(self.ysmay), title="The Sinking of the Argent", base_value=50
        )
        fill_action_points(self.ysmay)
        fill_action_points(self.hobb)
        self.watch(self.hobb)

    def test_a_tale_told_and_written_down(self) -> None:  # noqa: PLR0915 - one tale, read top to bottom
        for line in ("deed spread <deed>", "deed story <deed>=<text>"):
            self.assertIn(line, self.telnet(self.ysmay, "deed"))
            self.assertIn(line, self.telnet(self.ysmay, "deed dance"))
        self.assertIn("deed spread <deed>", self.telnet(self.ysmay, "deed spread"))
        self.assertIn(
            "'The Fall of Nowhere' not found.",
            self.telnet(self.ysmay, "deed spread The Fall of Nowhere"),
        )
        self.assertIn(
            "'effort' must be one of: very_low, low, medium, high, extreme.",
            self.telnet(self.ysmay, "deed spread The Sinking of the Argent effort=heroic"),
        )
        self.assertIn(
            "'Juggling' not found.",
            self.telnet(
                self.ysmay, "deed spread The Sinking of the Argent specialization=Juggling"
            ),
        )
        self.assertIn(
            "'The Sinking of the Argent' not found.",
            self.telnet(self.hobb, "deed story The Sinking of the Argent=I heard it sung."),
        )

        # The web's spread names the deed and the form by id; the face and the scene are the
        # ones she wears and stands in, and the action answers each thing not hers to tell.
        spread = ActionRef(backend=ActionBackend.SCENE_ADAPTIVE, registry_key="spread_tale")

        def sent(**kwargs):
            return dispatch_player_action(self.ysmay, spread, kwargs).detail.message

        self.assertEqual(sent(), "Choose a target first.")
        his = LegendEntryFactory(persona=persona_of(self.hobb), title="The Sack of Hob's Mill")
        self.assertEqual(sent(deed_id=his.pk), f"'{his.pk}' not found.")
        self.assertEqual(
            sent(deed_id=self.deed.pk, specialization_id=999999), "'999999' not found."
        )
        self.assertFalse(LegendSpread.objects.exists())

        with force_check_outcome(CheckOutcomeFactory(name="Told well", success_level=2)) as roll:
            told = self.telnet(
                self.ysmay,
                "deed spread The Sinking of the Argent effort=high specialization=Singing "
                "pose=She sings of the Argent going down.",
            )
        self.assertEqual(roll.check_type.name, "Spread a Tale")
        self.assertIn("You spread the tale of The Sinking of the Argent.", told)
        spread = LegendSpread.objects.get(legend_entry=self.deed)
        self.assertGreater(spread.value_added, 0)
        self.assertEqual(spread.spreader_persona_id, persona_of(self.ysmay).pk)
        # The telling is the scene's record; a journey character has no session for the push.
        self.assertTrue(
            Interaction.objects.filter(
                scene=self.scene, content__icontains="Argent going down"
            ).exists()
        )
        self.assertTrue(
            PersonaDeedKnowledge.objects.filter(
                deed=self.deed, persona=persona_of(self.hobb)
            ).exists()
        )
        # A second telling straight after the first waits out the scene's cooldown; once it
        # has passed, the tale is told again by id, in no particular form.
        self.assertRegex(
            self.telnet(self.ysmay, f"deed spread {self.deed.pk}"),
            r"That cannot be done now\. Spread a Tale is still on cooldown for (4|5) seconds\.",
        )
        pending_actions._LAST_ACTED.pop(self.ysmay.sheet_data.pk, None)
        with force_check_outcome(CheckOutcomeFactory(name="Told plainly", success_level=1)):
            told = self.telnet(self.ysmay, f"deed spread {self.deed.pk} effort=low")
        self.assertIn("You spread the tale of The Sinking of the Argent.", told)
        self.assertEqual(LegendSpread.objects.filter(legend_entry=self.deed).count(), 2)

        self.assertIn("deed story <deed>=<text>", self.telnet(self.hobb, "deed story"))
        self.assertIn(
            "deed story <deed>=<text>",
            self.telnet(self.hobb, "deed story The Sinking of the Argent"),
        )
        self.assertIn(
            "deed story <deed>=<text>", self.telnet(self.hobb, "deed story =I heard it sung.")
        )
        self.assertIn(
            "deed story <deed>=<text>",
            self.telnet(self.hobb, "deed story The Sinking of the Argent="),
        )
        told = self.telnet(
            self.hobb, "deed story The Sinking of the Argent=I heard it sung in the Long Hall."
        )
        self.assertIn("You record your account of the deed.", told)
        story = LegendDeedStory.objects.get(deed=self.deed, author=persona_of(self.hobb))
        self.assertEqual(story.text, "I heard it sung in the Long Hall.")

        # The web's story is the same action, by the deed's id; the cooldown has passed.
        pending_actions._LAST_ACTED.pop(self.hobb.sheet_data.pk, None)
        result = dispatch_player_action(
            self.hobb,
            ActionRef(backend=ActionBackend.SCENE_ADAPTIVE, registry_key="save_deed_story"),
            {"deed_id": self.deed.pk, "text": "Rewritten."},
        )
        self.assertTrue(result.detail.success, result.detail.message)
        story.refresh_from_db()
        self.assertEqual(story.text, "Rewritten.")
        # The story's own refusals, each thing the web may leave out or get wrong.
        save = ActionRef(backend=ActionBackend.SCENE_ADAPTIVE, registry_key="save_deed_story")

        def saved(**kwargs):
            pending_actions._LAST_ACTED.pop(self.hobb.sheet_data.pk, None)
            return dispatch_player_action(self.hobb, save, kwargs).detail.message

        self.assertEqual(saved(text="Mine."), "Choose a target first.")
        untold = LegendEntryFactory(persona=persona_of(self.ysmay), title="The Fall of Nowhere")
        self.assertEqual(saved(deed_id=untold.pk, text="Mine."), f"'{untold.pk}' not found.")
        self.assertEqual(saved(deed_id=self.deed.pk, text="   "), "Choose a target first.")
        self.assertEqual(LegendDeedStory.objects.get(pk=story.pk).text, "Rewritten.")
        self.assertEqual(LegendDeedStory.objects.count(), 1)

    def test_a_tale_needs_a_scene_she_is_part_of(self) -> None:
        yard = self.make_room("The Yard")
        orla = self.make_player("Orla", room=yard)
        SceneFactory(room=yard, participants=[self.account_of(orla)])
        quiet = self.make_room("The Back Stair")
        self.ysmay.move_to(quiet, quiet=True)
        self.assertIn(
            "There is no active scene here.",
            self.telnet(self.ysmay, "deed spread The Sinking of the Argent"),
        )
        self.ysmay.move_to(yard, quiet=True)
        self.assertIn(
            "You are not a participant in this scene.",
            self.telnet(self.ysmay, "deed spread The Sinking of the Argent"),
        )
        # The web names the deed; the scene is the one her room holds, so it refuses the same.
        result = dispatch_player_action(
            self.ysmay,
            ActionRef(backend=ActionBackend.SCENE_ADAPTIVE, registry_key="spread_tale"),
            {"deed_id": self.deed.pk},
        )
        self.assertEqual(result.detail.message, "You are not a participant in this scene.")
        self.assertFalse(LegendSpread.objects.exists())


class SettingHerTerms(JourneyCase):
    """Ysmay reads her consent settings, learns what the modes mean, sets a category and
    keeps her lists. The categories' effect on a carry is the body-handling journey's."""

    def setUp(self) -> None:
        super().setUp()
        self.parlor = self.make_room("The Parlor")
        self.ysmay = self.make_player("Ysmay", room=self.parlor)
        self.hobb = self.make_player("Hobb", room=self.parlor)
        self.romantic = SocialConsentCategoryFactory(key="romantic", name="Romantic")
        self.menace = SocialConsentCategoryFactory(key="menace", name="Menace")

    def test_reading_the_terms_and_the_usages(self) -> None:
        told = self.telnet(self.ysmay, "consent")
        self.assertIn("Consent settings:", told)
        self.assertIn("  Social actions: allowed", told)
        self.assertIn(
            "  No per-category rules set (all categories use the global preference).", told
        )
        self.assertIn("  No whitelist entries.", told)
        self.assertIn("  No blacklist entries.", told)

        told = self.telnet(self.ysmay, "consent modes")
        self.assertIn("Consent modes", told)
        for mode in ConsentMode:
            self.assertIn(mode.label, told)

        usage = "consent whitelist add <persona> to <category>"
        self.assertIn(usage, self.telnet(self.ysmay, "consent nonsense"))
        self.assertIn(
            "consent category <category>=<everyone|",
            self.telnet(self.ysmay, "consent category romantic"),
        )
        self.assertIn(usage, self.telnet(self.ysmay, "consent whitelist"))
        self.assertIn(
            "consent blacklist add <persona> to <category>",
            self.telnet(self.ysmay, "consent blacklist frobnicate Hobb"),
        )
        self.assertIn(usage, self.telnet(self.ysmay, "consent whitelist add Hobb"))
        self.assertIn(
            "consent blacklist remove <entry> from <category>",
            self.telnet(self.ysmay, "consent blacklist remove Hobb"),
        )
        self.assertIn(
            "'Nobody' not found.",
            self.telnet(self.ysmay, "consent whitelist add Nobody to romantic"),
        )
        cleo = CharacterFactory(db_key="Cleo", location=self.parlor)
        CharacterSheetFactory(character=cleo)
        self.assertIn(
            "That character cannot be whitelisted.",
            self.telnet(self.ysmay, "consent whitelist add Cleo to romantic"),
        )
        self.assertIn("You are not playing a character right now.", self.telnet(cleo, "consent on"))
        shade = CharacterFactory(db_key="Shade", location=self.parlor)
        self.assertIn("You need a character to manage consent.", self.telnet(shade, "consent"))
        self.assertFalse(SocialConsentWhitelist.objects.exists())

    def test_a_rule_and_the_lists(self) -> None:
        self.assertIn(
            "Romantic set to whitelist.",
            self.telnet(self.ysmay, "consent category romantic=whitelist"),
        )
        rule = SocialConsentCategoryRule.objects.get(
            preference__tenure=tenure_of(self.ysmay), category=self.romantic
        )
        self.assertEqual(rule.mode, ConsentMode.ALLOWLIST)
        self.assertIn("    Romantic: whitelist", self.telnet(self.ysmay, "consent"))

        self.telnet(self.ysmay, "consent whitelist add Hobb to romantic")
        self.telnet(self.ysmay, "consent blacklist add Hobb to menace")
        self.assertTrue(
            SocialConsentWhitelist.objects.filter(
                owner_tenure=tenure_of(self.ysmay),
                allowed_tenure=tenure_of(self.hobb),
                category=self.romantic,
            ).exists()
        )
        self.assertTrue(
            SocialConsentBlacklist.objects.filter(
                owner_tenure=tenure_of(self.ysmay),
                blocked_tenure=tenure_of(self.hobb),
                category=self.menace,
            ).exists()
        )

        told = self.telnet(self.ysmay, "consent whitelist list")
        self.assertIn("Whitelist entries:", told)
        self.assertIn("Blacklist entries:", told)
        self.assertIn("Hobb", told)
        self.assertIn(" - Romantic", told)
        self.assertIn(" - Menace", told)
        told = self.telnet(self.ysmay, "consent blacklist list romantic")
        self.assertIn("Whitelist for Romantic:", told)
        self.assertIn("  No blacklist entries for Romantic.", told)
        self.assertNotIn("Menace", told)
        self.assertIn(
            "'hugging' not found.",
            self.telnet(self.ysmay, "consent whitelist list hugging"),
        )

        self.assertIn(
            "Romantic reverted to default (everyone).",
            self.telnet(self.ysmay, "consent category romantic=default"),
        )
        self.assertFalse(SocialConsentCategoryRule.objects.filter(category=self.romantic).exists())

        self.assertIn("Social actions are now blocked.", self.telnet(self.ysmay, "consent off"))
        self.assertIn("  Social actions: blocked", self.telnet(self.ysmay, "consent"))
        self.assertIn("Social actions are now allowed.", self.telnet(self.ysmay, "consent on"))

    def test_the_privacy_page_shows_the_groups_and_what_each_mode_means(self) -> None:
        self.menace.default_mode = ConsentMode.FRIENDS_WHITELIST
        self.menace.save(update_fields=["default_mode"])
        SocialConsentCategoryFactory(key="theft", name="Theft", parent=self.menace)
        SocialConsentCategoryFactory(
            key="makeover", name="Makeovers", default_mode=ConsentMode.ASK, asks_before_acting=True
        )
        page = self.api(self.account_of(self.ysmay))

        rows = {row["key"]: row for row in page.get("/api/consent/categories/").data["results"]}
        self.assertEqual(rows["menace"]["default_mode"], ConsentMode.FRIENDS_WHITELIST)
        self.assertIsNone(rows["menace"]["parent"])
        self.assertEqual(rows["theft"]["parent"], self.menace.pk)
        self.assertTrue(rows["makeover"]["asks_before_acting"])
        self.assertFalse(rows["romantic"]["asks_before_acting"])
        self.assertEqual(
            page.post(
                "/api/consent/categories/", {"key": "new", "name": "New"}, format="json"
            ).status_code,
            405,
        )

        modes = page.get("/api/consent/categories/modes/").data
        self.assertEqual({row["value"] for row in modes}, set(ConsentMode.values))
        self.assertTrue(all(row["label"] and row["guidance"] for row in modes))

    def save_first_terms(self, page, *, allowed: bool = True):
        """The page's first save, which makes her preference row; returns the response."""
        return page.post(
            "/api/consent/preferences/",
            {"tenure": tenure_of(self.ysmay).pk, "allow_social_actions": allowed},
            format="json",
        )

    def test_the_privacy_page_reads_open_terms_until_she_saves_her_own(self) -> None:
        hers = tenure_of(self.ysmay)
        address = f"/api/consent/preferences/for-tenure/{hers.pk}/"
        page = self.api(self.account_of(self.ysmay))
        self.assertIs(page.get(address).data["allow_social_actions"], True)
        self.assertFalse(SocialConsentPreference.objects.filter(tenure=hers).exists())

        made = self.save_first_terms(page, allowed=False)
        self.assertEqual(made.status_code, 201, made.data)
        row = SocialConsentPreference.objects.get(tenure=hers)
        self.assertEqual(
            made.data, {"id": row.pk, "tenure": hers.pk, "allow_social_actions": False}
        )
        self.assertIn("  Social actions: blocked", self.telnet(self.ysmay, "consent"))
        self.assertEqual(page.get(address).data, made.data)

        # A stale page that saves "for the first time" again changes nothing.
        self.assertEqual(self.save_first_terms(page).status_code, 400)
        self.assertIn("  Social actions: blocked", self.telnet(self.ysmay, "consent"))

    def test_the_privacy_page_turns_social_actions_off_and_on(self) -> None:
        page = self.api(self.account_of(self.ysmay))
        saved = self.save_first_terms(page).data
        for allowed, told in ((False, "blocked"), (True, "allowed")):
            with self.subTest(told):
                changed = page.patch(
                    f"/api/consent/preferences/{saved['id']}/",
                    {"allow_social_actions": allowed},
                    format="json",
                )
                self.assertEqual(changed.status_code, 200, changed.data)
                self.assertEqual(changed.data, {**saved, "allow_social_actions": allowed})
                self.assertIn(f"  Social actions: {told}", self.telnet(self.ysmay, "consent"))

    def save_rule(self, page, preference: int, category, mode: str):
        return page.post(
            "/api/consent/category-rules/",
            {"preference": preference, "category": category.pk, "mode": mode},
            format="json",
        )

    def test_the_privacy_page_sets_and_changes_a_rule(self) -> None:
        page = self.api(self.account_of(self.ysmay))
        preference = self.save_first_terms(page).data["id"]

        made = self.save_rule(page, preference, self.romantic, ConsentMode.ALLOWLIST)
        self.assertEqual(made.status_code, 201, made.data)
        row = SocialConsentCategoryRule.objects.get(preference_id=preference)
        rule = {"id": row.pk, "preference": preference, "category": self.romantic.pk}
        self.assertEqual(made.data, {**rule, "mode": ConsentMode.ALLOWLIST})
        self.assertIn("    Romantic: whitelist", self.telnet(self.ysmay, "consent"))

        changed = page.patch(
            f"/api/consent/category-rules/{row.pk}/", {"mode": ConsentMode.EVERYONE}, format="json"
        )
        self.assertEqual(changed.status_code, 200, changed.data)
        self.assertEqual(changed.data, {**rule, "mode": ConsentMode.EVERYONE})
        self.assertIn("    Romantic: everyone", self.telnet(self.ysmay, "consent"))

    def test_the_privacy_page_offers_ask_me_only_where_the_group_asks(self) -> None:
        makeover = SocialConsentCategoryFactory(
            key="makeover", name="Makeovers", default_mode=ConsentMode.ASK, asks_before_acting=True
        )
        page = self.api(self.account_of(self.ysmay))
        preference = self.save_first_terms(page).data["id"]

        refused = self.save_rule(page, preference, self.menace, ConsentMode.ASK)
        self.assertEqual(refused.status_code, 400)
        self.assertIn("mode", refused.data)
        allowed = self.save_rule(page, preference, makeover, ConsentMode.ASK)
        self.assertEqual(allowed.status_code, 201, allowed.data)
        self.assertEqual(allowed.data["mode"], ConsentMode.ASK)

    def test_the_privacy_page_keeps_her_two_lists(self) -> None:
        hers, his = tenure_of(self.ysmay), tenure_of(self.hobb)
        page = self.api(self.account_of(self.ysmay))
        for address, named, model in (
            ("whitelist", "allowed_tenure", SocialConsentWhitelist),
            ("blacklist", "blocked_tenure", SocialConsentBlacklist),
        ):
            with self.subTest(address):
                entry = {"owner_tenure": hers.pk, named: his.pk, "category": self.menace.pk}
                added = page.post(f"/api/consent/{address}/", entry, format="json")
                self.assertEqual(added.status_code, 201, added.data)
                row = model.objects.get(owner_tenure=hers)
                self.assertEqual(
                    added.data,
                    {**added.data, **entry, "id": row.pk, f"{named}_name": his.display_name},
                )
                self.assertIn("Hobb", self.telnet(self.ysmay, f"consent {address} list menace"))
                # Adding him again is the same entry, by either door.
                self.assertEqual(
                    page.post(f"/api/consent/{address}/", entry, format="json").data["id"], row.pk
                )
                self.telnet(self.ysmay, f"consent {address} add Hobb to menace")
                self.assertEqual(model.objects.filter(owner_tenure=hers).count(), 1)
                gone = page.delete(f"/api/consent/{address}/{row.pk}/")
                self.assertEqual(gone.status_code, 204)
                self.assertFalse(model.objects.filter(owner_tenure=hers).exists())


@override_settings(SEED_SAMPLE_CONTENT=True)
class SearchingTheRoom(JourneyCase):
    """Ysmay searches the study, finds a ledger that wants researching, and opens the
    investigation once she has a lab to run it from. The Search check is sample content."""

    def setUp(self) -> None:
        super().setUp()
        ensure_level_ladder()
        seed_investigation_check_content()
        self.study = self.make_room("The Study")
        self.profile = RoomProfileFactory(objectdb=self.study)
        self.ysmay = self.make_player("Ysmay", room=self.study)
        fill_action_points(self.ysmay)
        self.clue = ClueFactory(
            name="A ledger in a false drawer",
            description="Accounts kept in two hands.",
            resolution_mode=ClueResolution.RESEARCH,
        )
        RoomClueFactory(room_profile=self.profile, clue=self.clue, detect_difficulty_level=1)
        self.lab = ensure_lab_kind()

    def held(self) -> bool:
        return CharacterClue.objects.filter(
            roster_entry=self.ysmay.sheet_data.roster_entry, clue=self.clue
        ).exists()

    def test_a_search_and_the_lead_it_turns_up(self) -> None:
        with force_check_outcome(CheckOutcomeFactory(name="Missed", success_level=-1)) as roll:
            told = self.telnet(self.ysmay, "search")
        self.assertEqual(roll.check_type.name, "Search")
        self.assertEqual(roll.target_difficulty, 18)  # level 1's baseline
        self.assertIn("You search but turn up nothing.", told)
        self.assertFalse(self.held())
        self.assertIn("You have no leads to research.", self.telnet(self.ysmay, "search start"))

        with force_check_outcome(CheckOutcomeFactory(name="Found", success_level=1)):
            told = self.telnet(self.ysmay, "investigate")
        self.assertIn("You uncover something:", told)
        self.assertIn("  A ledger in a false drawer - Accounts kept in two hands.", told)
        self.assertTrue(self.held())
        # Held already: there is nothing left in the study to find, by telnet or the web.
        self.assertIn("You search but turn up nothing.", self.telnet(self.ysmay, "search"))
        self.assertIn(
            "You search but turn up nothing.", self.web(self.ysmay, "search").detail.message
        )

        told = self.telnet(self.ysmay, "search start")
        self.assertIn("Leads you could research:", told)
        self.assertIn("  1. A ledger in a false drawer", told)
        self.assertIn("'first' not found.", self.telnet(self.ysmay, "search start first"))
        self.assertIn("'4' not found.", self.telnet(self.ysmay, "search start 4"))
        self.assertIn(
            "You need to be in a research lab to start an investigation.",
            self.telnet(self.ysmay, "search start 1"),
        )

        RoomFeatureInstanceFactory(room_profile=self.profile, feature_kind=self.lab)
        told = self.telnet(self.ysmay, "search start 1")
        self.assertIn("You open an investigation: A ledger in a false drawer.", told)
        project = Project.objects.get(kind=ProjectKind.RESEARCH, research_details__clue=self.clue)
        self.assertEqual(project.status, ProjectStatus.ACTIVE)
        self.assertEqual(project.owner_persona_id, persona_of(self.ysmay).pk)
        self.assertIn(f"project/check {project.pk}", told)
        self.assertIn(
            "That trail is already being investigated. Help with that investigation instead.",
            self.telnet(self.ysmay, "search start 1"),
        )


class OpeningAWindow(JourneyCase):
    """Ysmay keeps the parlor; its window opens and closes at her word and not at Hobb's."""

    def setUp(self) -> None:
        super().setUp()
        self.parlor = self.make_room("The Parlor")
        self.garden = self.make_room("The Garden")
        self.profile = RoomProfileFactory(objectdb=self.parlor)
        self.ysmay = self.make_player("Ysmay", room=self.parlor)
        self.hobb = self.make_player("Hobb", room=self.parlor)
        LocationTenancyFactory(
            room_profile=self.profile,
            tenant_persona=persona_of(self.ysmay),
            kind=LocationRole.TENANT,
        )
        self.window = self._exit("window", kind=ExitKind.WINDOW)
        self.door = self._exit("door", kind=ExitKind.DOOR)

    def _exit(self, name: str, *, kind: str):
        exit_obj = ObjectDBFactory(db_key=name, db_typeclass_path="typeclasses.exits.Exit")
        exit_obj.location = self.parlor
        exit_obj.destination = self.garden
        exit_obj.save()
        profile = ExitProfile.get_or_create_for_exit(exit_obj)
        profile.exit_kind = kind
        profile.save(update_fields=["exit_kind"])
        return exit_obj

    def window_open(self) -> bool:
        return ExitProfile.objects.get(objectdb=self.window).is_open

    def test_the_tenant_opens_and_closes_it(self) -> None:
        self.assertIn("window open <exit>", self.telnet(self.ysmay, "window open"))
        self.assertIn("window close <exit>", self.telnet(self.ysmay, "window close"))
        self.assertIn("'gate' not found.", self.telnet(self.ysmay, "window open gate"))
        self.assertIn(
            "That is not a valid target. The door is not a window.",
            self.telnet(self.ysmay, "window open door"),
        )
        self.assertIn(
            "You don't have standing in that room.", self.telnet(self.hobb, "window open window")
        )
        self.assertFalse(self.window_open())

        self.assertIn("You open window.", self.telnet(self.ysmay, "window open window"))
        self.assertTrue(self.window_open())
        self.assertIn("You close window.", self.telnet(self.ysmay, "window close window"))
        self.assertFalse(self.window_open())

        result = self.web(self.ysmay, "open_window", exit=self.window)
        self.assertTrue(result.detail.success, result.detail.message)
        self.assertTrue(self.window_open())
        result = self.web(self.hobb, "close_window", exit=self.window)
        self.assertFalse(result.detail.success)
        self.assertIn("You don't have standing in that room.", result.detail.message)
        self.assertTrue(self.window_open())


@override_settings(SEED_SAMPLE_CONTENT=True)
class GatheringTheLeavings(JourneyCase):
    """Ysmay cut a purse in the alley, and the theft left traces where it happened. She
    gathers them before anyone else can and makes them disappear. The Gather Evidence
    check is sample content; nothing on the web sends these verbs yet, so the dispatch
    seam is sent directly."""

    def setUp(self) -> None:
        super().setUp()
        seed_check_resolution_tables()
        seed_security_check_content()
        self.alley = self.make_room("The Back Alley")
        self.profile = RoomProfileFactory(objectdb=self.alley)
        self.street = self.make_room("Tanner's Row")
        self.ysmay = self.make_player("Ysmay", room=self.alley)
        self.hobb = self.make_player("Hobb", room=self.alley)
        fill_action_points(self.ysmay)
        fill_action_points(self.hobb)
        self.theft = CrimeKindFactory(slug="theft", name="Theft")

    def crime(self, title: str) -> CrimeEvidence:
        """A theft of Ysmay's done in the alley's scene, its evidence left there."""
        deed = LegendEntryFactory(
            persona=persona_of(self.ysmay), title=title, scene=SceneFactory(room=self.alley)
        )
        tag_deed_crimes(deed, [self.theft])
        return CrimeEvidence.objects.get(deed=deed)

    def roll(self, name: str, level: int):
        return force_check_outcome(CheckOutcomeFactory(name=name, success_level=level))

    def held_objects(self) -> list[str]:
        return sorted(obj.key for obj in self.ysmay.contents)

    def test_the_leavings_gathered_and_disposed_of(self) -> None:  # noqa: PLR0915 - one crime, read top to bottom
        usage = "evidence dispose <evidence>"
        self.assertIn(
            "No evidence of yours lies here. You hold none.",
            self.telnet(self.ysmay, "evidence"),
        )
        self.assertIn(usage, self.telnet(self.ysmay, "evidence frob"))
        self.assertIn("'x' not found.", self.telnet(self.ysmay, "evidence gather x"))
        self.assertIn(usage, self.telnet(self.ysmay, "evidence dispose"))
        self.assertIn("'999999' not found.", self.telnet(self.ysmay, "evidence gather 999999"))
        self.assertIn(
            "Choose a target first.",
            self.telnet(self.ysmay, "evidence gather"),
        )

        evidence = self.crime("The Alley Purse")
        self.assertEqual(evidence.state, EvidenceState.AT_SCENE)
        told = self.telnet(self.ysmay, "evidence")
        self.assertIn("Traces of your crimes here:", told)
        self.assertIn(f"  {evidence.pk}. traces of: The Alley Purse", told)
        self.assertNotIn("Evidence you hold:", told)
        # Hobb's crime it was not: he sees nothing of it and cannot be handed it by name.
        self.assertIn(
            "No evidence of yours lies here. You hold none.", self.telnet(self.hobb, "evidence")
        )
        self.assertIn("Choose a target first.", self.telnet(self.hobb, "evidence gather"))

        # Gathering is done where the crime happened, on a Gather Evidence roll.
        self.ysmay.move_to(self.street, quiet=True)
        # The listing and the gather name only what her crime left in the room she is in.
        self.assertIn(
            f"'{evidence.pk}' not found.",
            self.telnet(self.ysmay, f"evidence gather {evidence.pk}"),
        )
        self.ysmay.move_to(self.alley, quiet=True)
        with self.roll("Fumbled", -1) as capture:
            told = self.telnet(self.ysmay, "evidence gather")
        self.assertEqual(capture.check_type.name, "Gather Evidence")
        self.assertIn("You search but find no evidence you can use.", told)
        self.assertEqual(CrimeEvidence.objects.get(pk=evidence.pk).state, EvidenceState.AT_SCENE)
        self.assertEqual(self.held_objects(), [])
        with self.roll("Pocketed", 1):
            told = self.telnet(self.ysmay, "evidence gather")
        self.assertIn("You quietly take the evidence.", told)
        evidence = CrimeEvidence.objects.get(pk=evidence.pk)
        self.assertEqual(evidence.state, EvidenceState.GATHERED)
        self.assertEqual(evidence.item_instance.holder_character_sheet_id, self.ysmay.sheet_data.pk)
        self.assertEqual(self.held_objects(), ["Incriminating evidence"])
        told = self.telnet(self.ysmay, "evidence")
        self.assertIn("Evidence you hold:", told)
        self.assertIn(f"  {evidence.pk}. The Alley Purse (Gathered)", told)
        self.assertNotIn("leavings", told)
        self.assertIn(
            f"'{evidence.pk}' not found.",
            self.telnet(self.ysmay, f"evidence gather {evidence.pk}"),
        )
        self.assertIn(
            "There's nothing produced to examine.",
            self.telnet(self.ysmay, f"evidence examine {evidence.pk}"),
        )
        self.assertIn(
            "You know of no filed cases with evidence to produce.",
            self.telnet(self.ysmay, "evidence produce"),
        )
        self.assertIn("'1' not found.", self.telnet(self.ysmay, "evidence produce 1"))

        # Disposing of it is the holder's, on the same roll.
        self.assertIn(
            f"'{evidence.pk}' not found.",
            self.telnet(self.hobb, f"evidence dispose {evidence.pk}"),
        )
        self.assertIn("'999999' not found.", self.telnet(self.ysmay, "evidence dispose 999999"))
        with self.roll("Shaken", -1):
            told = self.telnet(self.ysmay, f"evidence dispose {evidence.pk}")
        self.assertIn("You fail to destroy the evidence.", told)
        self.assertEqual(CrimeEvidence.objects.get(pk=evidence.pk).state, EvidenceState.GATHERED)
        item_pk = evidence.item_instance_id
        with self.roll("Burned", 1):
            told = self.telnet(self.ysmay, f"evidence dispose {evidence.pk}")
        self.assertIn("You destroy the evidence.", told)
        evidence = CrimeEvidence.objects.get(pk=evidence.pk)
        self.assertEqual(
            (evidence.state, evidence.item_instance_id), (EvidenceState.DISPOSED, None)
        )
        self.assertFalse(ItemInstance.objects.filter(pk=item_pk).exists())
        self.assertEqual(self.held_objects(), [])
        self.assertIn(
            f"'{evidence.pk}' not found.",
            self.telnet(self.ysmay, f"evidence dispose {evidence.pk}"),
        )
        self.assertIn(
            "No evidence of yours lies here. You hold none.",
            self.telnet(self.ysmay, "evidence"),
        )

    def test_the_web_sends_the_evidence_by_id(self) -> None:
        evidence = self.crime("The Tanner's Strongbox")
        # An id that is none of hers is not found; so is evidence she does not yet hold.
        self.assertEqual(
            self.web(self.ysmay, "gather_evidence", evidence_id=999999).detail.message,
            "'999999' not found.",
        )
        self.assertEqual(
            self.web(self.ysmay, "dispose_evidence", evidence_id=evidence.pk).detail.message,
            f"'{evidence.pk}' not found.",
        )
        with self.roll("Pocketed", 1):
            result = self.web(self.ysmay, "gather_evidence", evidence_id=evidence.pk)
        self.assertEqual(result.detail.message, "You quietly take the evidence.")
        self.assertEqual(result.detail.data, {"evidence_id": evidence.pk})
        self.assertEqual(CrimeEvidence.objects.get(pk=evidence.pk).state, EvidenceState.GATHERED)
        self.assertEqual(
            self.web(self.hobb, "dispose_evidence", evidence_id=evidence.pk).detail.message,
            f"'{evidence.pk}' not found.",
        )
        self.assertEqual(
            self.web(self.ysmay, "examine_evidence", evidence_id=evidence.pk).detail.message,
            "There's nothing produced to examine.",
        )
        with self.roll("Burned", 1):
            result = self.web(self.ysmay, "dispose_evidence", evidence_id=evidence.pk)
        self.assertEqual(result.detail.message, "You destroy the evidence.")
        self.assertEqual(CrimeEvidence.objects.get(pk=evidence.pk).state, EvidenceState.DISPOSED)
        self.assertEqual(self.held_objects(), [])


class AStreetIsNotADoor(JourneyCase):
    """Two squares joined by a street, and a house whose door is on the first (#6091)."""

    def setUp(self) -> None:
        super().setUp()
        ward = AreaFactory(level=AreaLevel.WARD)
        self.square = self.make_room("The Square")
        self.lane = self.make_room("The Lane")
        self.house = self.make_room("The House")
        for room, outdoors in ((self.square, True), (self.lane, True), (self.house, False)):
            RoomProfileFactory(objectdb=room, area=ward, is_outdoor=outdoors)
        self.ysmay = self.make_player("Ysmay", room=self.square)
        for room in (self.square, self.house):
            LocationTenancyFactory(
                room_profile=room.room_profile,
                tenant_persona=persona_of(self.ysmay),
                kind=LocationRole.TENANT,
            )
        self.staff = self.make_player("Warden", room=self.square)
        self.staff.db_account.is_staff = True
        self.staff.db_account.save(update_fields=["is_staff"])
        self.east = self._exit("east", self.square, self.lane)
        self.west = self._exit("west", self.lane, self.square)
        self.door = self._exit("house", self.square, self.house)
        self.out = self._exit("out", self.house, self.square)

    def _exit(self, name: str, here: ObjectDB, there: ObjectDB) -> ObjectDB:
        exit_obj = ObjectDBFactory(db_key=name, db_typeclass_path="typeclasses.exits.Exit")
        exit_obj.location, exit_obj.destination = here, there
        exit_obj.save()
        return exit_obj

    def _set_kind(self, exit_obj: ObjectDB, kind: str) -> ActionResult:
        return StaffSetExitDetailAction().run(self.staff, exit_id=exit_obj.pk, kind=kind)

    def test_nobody_knocks_on_or_locks_a_street(self) -> None:
        for typed in ("knock east", "lock east"):
            self.assertIn("There is no door there.", self.telnet(self.ysmay, typed))
        self.assertFalse(is_locked(self.east))
        menu = {"menu_target": {"kind": "exits", "target_id": self.east.pk}}
        self.assertFalse(self.web(self.ysmay, "knock", **menu).detail.success)

        told = self.telnet(self.ysmay, "defense install bars exit=east")
        self.assertIn("There is no door there.", told)

        # The house beside it has a door still.
        self.assertIn("You knock at the door (house).", self.telnet(self.ysmay, "knock house"))
        self.assertIn("You lock house.", self.telnet(self.ysmay, "lock house"))

    def test_staff_put_a_gate_across_the_street_and_take_it_away(self) -> None:
        self.assertTrue(self._set_kind(self.east, "door").success)
        self.assertEqual([exit_kind_of(e) for e in (self.east, self.west)], ["door", "door"])
        self.assertIn("You lock east.", self.telnet(self.ysmay, "lock east"))

        self.assertIn("locked or barred", self._set_kind(self.west, "open_way").message)
        self.assertIn("You unlock east.", self.telnet(self.ysmay, "unlock east"))
        self.assertTrue(self._set_kind(self.west, "open_way").success)
        self.assertEqual(
            [exit_kind_of(e) for e in (self.east, self.west)], ["open_way", "open_way"]
        )
        self.assertIn("There is no door there.", self.telnet(self.ysmay, "lock east"))

        self.assertTrue(self._set_kind(self.door, "window").success)
        window = ExitProfile.objects.get(objectdb=self.door)
        self.assertEqual((window.exit_kind, window.is_open), ("window", True))

    def test_the_exit_menu_offers_a_knock_only_where_there_is_a_door(self) -> None:
        offered = {}
        for each in (self.east, self.door):
            page = self.api(self.account_of(self.ysmay)).get(
                f"/api/actions/characters/{self.ysmay.pk}/exits/{each.pk}/menu/"
            )
            self.assertEqual(page.status_code, 200, page.content)
            offered[each.key] = "Knock" in page.content.decode()
        self.assertEqual(offered, {"east": False, "house": True})

    def test_a_street_whose_way_back_has_a_door_has_that_door(self) -> None:
        """An owner locked one side before streets were open ways; the other has no row."""
        ExitProfile.objects.create(objectdb=self.east, exit_kind=ExitKind.DOOR, is_locked=True)
        self.assertEqual(exit_kind_of(self.west), "door")
        hobb = self.make_player("Hobb", room=self.lane)
        self.assertIn("You knock at the door (west).", self.telnet(hobb, "knock west"))

    def test_the_atlas_reads_the_kinds_with_no_query_for_each_exit(self) -> None:
        def kinds() -> tuple[dict[str, str], int]:
            flush_cache()
            client = self.api(self.account_of(self.staff))
            with CaptureQueriesContext(connection) as queries:
                page = client.get(
                    "/api/world-builder/areas/room-detail/", {"room_id": self.square.pk}
                )
            return {row["name"]: row["kind"] for row in page.json()["exits"]}, len(queries)

        kinds()
        shown, few = kinds()
        self.assertEqual(shown, {"east": "open_way", "house": "door"})
        ward = self.square.room_profile.area
        for name in ("north", "south", "northwest"):
            far = self.make_room(f"The {name} Lane")
            RoomProfileFactory(objectdb=far, area=ward, is_outdoor=True)
            self._exit(name, self.square, far)
            self._exit("back", far, self.square)
        shown, many = kinds()
        self.assertEqual([shown[n] for n in ("north", "south", "northwest")], ["open_way"] * 3)
        self.assertEqual(many - few, 3)  # the aliases of the three new exits, and no more

    def test_a_garden_gate_in_a_building_is_a_door(self) -> None:
        profile = self.lane.room_profile
        profile.area = AreaFactory(level=AreaLevel.BUILDING)
        profile.save(update_fields=["area"])
        self.assertEqual(exit_kind_of(self.east), "door")
