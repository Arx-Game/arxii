"""A command names a masked character the way the one typing it knows them (#5403).

Rook wears a mask called the Stag in the Lantern. Wren and Ash have not seen through it, so
nothing the game tells either of them may say "Rook": not a command's own reply to a line
that named the Stag, not a line the whole room hears, and not the Stag's own mutter.
"""

from django.test import tag
from evennia.utils.ansi import strip_ansi

from evennia_extensions.factories import ObjectDBFactory
from evennia_extensions.models import RoomProfile
from integration_tests.test_look_and_glance_journeys import _LookCase
from world.assets.factories import NPCAssetFactory
from world.consent.factories import SocialConsentCategoryFactory
from world.locations.factories import LocationOwnershipFactory
from world.scenes.factories import PersonaFactory, SceneFactory
from world.scenes.services import active_persona_for_sheet, create_mask


class _StagCase(_LookCase):
    """The shared scene: Rook is the Stag, Wren types, Ash watches."""

    def setUp(self) -> None:
        super().setUp()
        self.stag = create_mask(self.rook_sheet, name="Stag")
        self.ash = self.make_player("Ash", room=self.room)
        self.watch(self.ash)
        self.watch(self.wren)

    def assertNamesOnlyTheMask(self, told: str, line: str) -> None:  # noqa: N802
        self.assertTrue(told.strip(), line)
        self.assertNotIn("Could not find", told, line)
        self.assertNotIn("Rook", told, line)


@tag("regression")
class MaskedTargetNamingJourneyTests(_StagCase):
    """Regression for #5403. A line typed at the Stag is answered about the Stag."""

    def test_ties_friends_and_consent_name_the_mask(self) -> None:
        SocialConsentCategoryFactory(key="hugging", name="Hugging")
        for line in (
            "friend Stag",
            "unfriend Stag",
            "consent whitelist add Stag to hugging",
            "consent whitelist remove Stag from hugging",
            "consent blacklist add Stag to hugging",
            "consent blacklist remove Stag from hugging",
            "relationship ap Stag=1",
            "carry Stag",
            "tether dissolve Stag",
            "sineater brace Stag",
        ):
            self.assertNamesOnlyTheMask(self.told(line), line)

    def test_poses_bumps_and_a_mutter_name_the_mask(self) -> None:
        SceneFactory(room=self.room)
        self.telnet(self.rook, "pose waves.")
        self.telnet(self.rook, "pose waves again.")
        for line in (
            "poses Stag",
            "relationship plus Stag",
            "relationship neg Stag",
            "mutter Stag=over here",
        ):
            self.assertNamesOnlyTheMask(self.told(line), line)

    def test_a_rally_and_a_duel_challenge_name_the_mask(self) -> None:
        self.assertNamesOnlyTheMask(self.told("rally Stag"), "rally")
        self.assertNamesOnlyTheMask(self.told("duel challenge Stag"), "duel challenge")
        self.assertNamesOnlyTheMask(self.told("duel"), "duel")

    def test_a_block_and_a_mute_keep_the_face_that_was_seen(self) -> None:
        self.assertNamesOnlyTheMask(self.told("+block Stag=too loud"), "+block")
        self.assertNamesOnlyTheMask(self.told("+blocklist"), "+blocklist")
        # The mask comes off: the row made against it is still lifted by its name.
        own = self.rook_sheet.primary_persona
        self.web(self.rook, "set_active_persona", persona_id=own.pk)
        self.assertNamesOnlyTheMask(self.told("+unblock Stag"), "+unblock")

    def test_an_introduction_names_the_mask(self) -> None:
        owner = active_persona_for_sheet(self.wren.sheet_data)
        NPCAssetFactory(promoter_persona=owner, asset_persona=PersonaFactory(name="Fingers"))
        self.assertNamesOnlyTheMask(self.told("introduce Fingers=Stag"), "introduce")

    def test_the_mask_mutters_and_speaks_under_its_own_name(self) -> None:
        self.telnet(self.rook, "mutter Wren=over here")
        for listener in (self.wren, self.ash):
            heard = strip_ansi(self.said(listener))
            self.assertIn("Stag", heard, listener.key)
            self.assertNotIn("Rook", heard, listener.key)


@tag("regression")
class ShowingTheMaskOutJourneyTests(_StagCase):
    """Regression for #5403. Expel and its lift read the face, and so does the room."""

    def setUp(self) -> None:
        super().setUp()
        LocationOwnershipFactory(
            on_room=True,
            room_profile=RoomProfile.objects.get_or_create(objectdb=self.room)[0],
            holder_persona=active_persona_for_sheet(self.wren.sheet_data),
        )
        self.alley = self.make_room("The Alley")
        ObjectDBFactory(
            db_key="door",
            db_typeclass_path="typeclasses.exits.Exit",
            location=self.room,
            destination=self.alley,
        )

    def test_the_room_hears_the_mask_shown_out(self) -> None:
        told = self.told("expel Stag")
        self.assertNamesOnlyTheMask(told, "expel")
        self.assertIn("Stag", strip_ansi(self.said(self.ash)))
        self.assertNotIn("Rook", strip_ansi(self.said(self.ash)))

    def test_the_bar_is_lifted_by_the_face_and_not_by_the_real_name(self) -> None:
        self.told("expel Stag")
        self.assertEqual(self.told("expel/lift Rook"), "No active bar on 'Rook' here.")
        self.assertNamesOnlyTheMask(self.told("expel/lift Stag"), "expel/lift")

    def test_lifting_the_bar_of_someone_gone_offline_names_the_mask(self) -> None:
        self.told("expel Stag")
        self.rook.location = None
        told = self.told("expel/lift Stag")
        self.assertNamesOnlyTheMask(told, "expel/lift")
        self.assertIn("lifted", told)
