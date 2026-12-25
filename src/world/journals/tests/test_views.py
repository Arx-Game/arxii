"""Tests for journal API views."""

from unittest.mock import PropertyMock, patch

from django.test import TestCase, tag
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from evennia_extensions.factories import AccountFactory, CharacterFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.types import RetortConsent
from world.estates.factories import EstateSettlementFactory
from world.journals.constants import PosthumousOverride, ResponseType
from world.journals.factories import (
    JournalBequestGrantFactory,
    JournalEntryFactory,
)
from world.journals.services import annotate_can_retort, base_entries_queryset, can_retort
from world.relationships.constants import LabelAwareness, TypeValence
from world.relationships.factories import RelationshipTypeFactory
from world.relationships.services import declare_label, get_or_create_side
from world.roster.factories import PlayerDataFactory, RosterTenureFactory, grant_test_tenure
from world.scenes.factories import PersonaFactory
from world.scenes.models import Block, Mute
from world.scenes.services import active_persona_for_sheet


def _persona_of(character):
    """What ``acting_persona`` answers for a character: the face it presents now."""
    return None if character is None else active_persona_for_sheet(character.sheet_data)


class JournalEntryListTests(TestCase):
    """Tests for listing public journal entries."""

    @classmethod
    def setUpTestData(cls) -> None:
        """Set up test data."""
        cls.user = AccountFactory()
        cls.sheet1 = CharacterSheetFactory()
        cls.sheet2 = CharacterSheetFactory()
        cls.public_entry = JournalEntryFactory(
            author=cls.sheet1, title="Public Post", is_public=True
        )
        cls.private_entry = JournalEntryFactory(
            author=cls.sheet1, title="Private Post", is_public=False
        )
        cls.other_public = JournalEntryFactory(
            author=cls.sheet2, title="Other Public", is_public=True
        )

    def setUp(self) -> None:
        """Set up test client."""
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    def test_list_returns_only_public(self) -> None:
        """Public listing excludes private entries."""
        response = self.client.get("/api/journals/entries/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        titles = [e["title"] for e in response.data["results"]]
        self.assertIn("Public Post", titles)
        self.assertIn("Other Public", titles)
        self.assertNotIn("Private Post", titles)


class JournalEntryFeedBlockMuteTests(TestCase):
    """#2996 Decision 2 — journal feed visibility: block hides both directions, mute one-way."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.viewer_player = PlayerDataFactory()
        cls.viewer_tenure = RosterTenureFactory(player_data=cls.viewer_player)

        cls.blocked_player = PlayerDataFactory()
        cls.blocked_tenure = RosterTenureFactory(player_data=cls.blocked_player)
        cls.blocked_entry = JournalEntryFactory(
            author=cls.blocked_tenure.roster_entry.character_sheet,
            title="From Blocked",
            is_public=True,
        )

        cls.muted_player = PlayerDataFactory()
        cls.muted_tenure = RosterTenureFactory(player_data=cls.muted_player)
        cls.muted_entry = JournalEntryFactory(
            author=cls.muted_tenure.roster_entry.character_sheet,
            title="From Muted",
            is_public=True,
        )

        cls.control_player = PlayerDataFactory()
        cls.control_tenure = RosterTenureFactory(player_data=cls.control_player)
        cls.control_entry = JournalEntryFactory(
            author=cls.control_tenure.roster_entry.character_sheet,
            title="From Control",
            is_public=True,
        )

    def setUp(self) -> None:
        self.client = APIClient()

    def _titles(self) -> list[str]:
        response = self.client.get("/api/journals/entries/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        return [e["title"] for e in response.data["results"]]

    def test_no_block_or_mute_shows_everything(self) -> None:
        self.client.force_authenticate(user=self.viewer_player.account)
        titles = self._titles()
        self.assertIn("From Blocked", titles)
        self.assertIn("From Muted", titles)
        self.assertIn("From Control", titles)

    def test_blocked_authors_entry_hidden_from_viewer(self) -> None:
        Block.objects.create(
            owner=self.viewer_player, blocked_player=self.blocked_player, account_level=True
        )
        self.client.force_authenticate(user=self.viewer_player.account)
        titles = self._titles()
        self.assertNotIn("From Blocked", titles)
        self.assertIn("From Control", titles)

    @tag("regression")
    def test_blocking_a_former_player_leaves_the_current_players_entries(self) -> None:
        """Regression for #5585. A block on a character's former player also hid the entries
        of the player who has the character now."""
        RosterTenureFactory(
            player_data=self.blocked_player,
            roster_entry=self.control_tenure.roster_entry,
            end_date=timezone.now(),
        )
        Block.objects.create(
            owner=self.viewer_player, blocked_player=self.blocked_player, account_level=True
        )
        self.client.force_authenticate(user=self.viewer_player.account)
        titles = self._titles()
        self.assertNotIn(self.blocked_entry.title, titles)
        self.assertIn(self.control_entry.title, titles)

    def test_block_hides_the_viewers_own_entries_from_the_blocked_author_too(self) -> None:
        """Both directions (#2996): the blocked account also loses the viewer's entries."""
        Block.objects.create(
            owner=self.viewer_player, blocked_player=self.blocked_player, account_level=True
        )
        viewer_entry = JournalEntryFactory(
            author=self.viewer_tenure.roster_entry.character_sheet,
            title="From Viewer",
            is_public=True,
        )
        self.client.force_authenticate(user=self.blocked_player.account)
        titles = self._titles()
        self.assertNotIn(viewer_entry.title, titles)
        self.assertIn("From Control", titles)

    def test_mute_hides_only_from_the_muters_own_feed(self) -> None:
        Mute.objects.create(
            owner=self.viewer_player,
            muted_persona=PersonaFactory(),
            muted_player=self.muted_player,
            account_level=True,
        )
        self.client.force_authenticate(user=self.viewer_player.account)
        titles = self._titles()
        self.assertNotIn("From Muted", titles)
        self.assertIn("From Control", titles)

        # The muted author's own feed (and any other viewer's) is unaffected -- one-way.
        self.client.force_authenticate(user=self.muted_player.account)
        other_titles = self._titles()
        self.assertIn("From Muted", other_titles)


class JournalEntryRetrieveTests(TestCase):
    """Tests for retrieving a single journal entry."""

    @classmethod
    def setUpTestData(cls) -> None:
        """Set up test data."""
        cls.user = AccountFactory()
        cls.character = CharacterFactory()
        cls.sheet = CharacterSheetFactory(character=cls.character)
        cls.other_sheet = CharacterSheetFactory()
        cls.public_entry = JournalEntryFactory(author=cls.sheet, title="Viewable", is_public=True)
        cls.private_entry = JournalEntryFactory(author=cls.sheet, title="Secret", is_public=False)
        cls.other_private = JournalEntryFactory(
            author=cls.other_sheet, title="Other Secret", is_public=False
        )

    def setUp(self) -> None:
        """Set up test client."""
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    @patch("world.journals.views.JournalEntryViewSet.acting_persona", new_callable=PropertyMock)
    def test_retrieve_own_private_entry(self, mock_persona: object) -> None:
        """Author can retrieve their own private entry."""
        mock_persona.return_value = _persona_of(self.character)
        response = self.client.get(f"/api/journals/entries/{self.private_entry.pk}/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["title"], "Secret")

    @patch("world.journals.views.JournalEntryViewSet.acting_persona", new_callable=PropertyMock)
    def test_cannot_retrieve_other_private_entry(self, mock_persona: object) -> None:
        """Cannot retrieve another character's private entry."""
        mock_persona.return_value = _persona_of(self.character)
        response = self.client.get(f"/api/journals/entries/{self.other_private.pk}/")
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)


class JournalResponseMuteViewTests(TestCase):
    """#2996 Decision 2 — mute excludes a response from the entry AUTHOR's own read.

    The response persists normally (write-then-filter, covered in
    ``test_services.JournalResponseBlockMuteTest``); this covers the read-side exclusion at
    ``JournalEntryViewSet.retrieve``, scoped to the entry's own author reading their own entry.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        cls.author_account = AccountFactory()
        cls.author_character = CharacterFactory()
        cls.author_character.db_account = cls.author_account
        cls.author_character.save()
        cls.author_sheet = CharacterSheetFactory(character=cls.author_character)
        cls.author_tenure = RosterTenureFactory(
            roster_entry__character_sheet__character=cls.author_character,
            player_data__account=cls.author_account,
        )

        cls.muted_account = AccountFactory()
        cls.muted_character = CharacterFactory()
        cls.muted_character.db_account = cls.muted_account
        cls.muted_character.save()
        cls.muted_sheet = CharacterSheetFactory(character=cls.muted_character)
        cls.muted_tenure = RosterTenureFactory(
            roster_entry__character_sheet__character=cls.muted_character,
            player_data__account=cls.muted_account,
        )

        cls.control_account = AccountFactory()
        cls.control_character = CharacterFactory()
        cls.control_character.db_account = cls.control_account
        cls.control_character.save()
        cls.control_sheet = CharacterSheetFactory(character=cls.control_character)
        cls.control_tenure = RosterTenureFactory(
            roster_entry__character_sheet__character=cls.control_character,
            player_data__account=cls.control_account,
        )

        cls.entry = JournalEntryFactory(author=cls.author_sheet, title="My Entry", is_public=True)
        cls.muted_response = JournalEntryFactory(
            author=cls.muted_sheet,
            parent=cls.entry,
            response_type=ResponseType.PRAISE,
            title="From Muted",
            is_public=True,
        )
        cls.control_response = JournalEntryFactory(
            author=cls.control_sheet,
            parent=cls.entry,
            response_type=ResponseType.PRAISE,
            title="From Control",
            is_public=True,
        )

    def setUp(self) -> None:
        self.client = APIClient()

    @patch("world.journals.views.JournalEntryViewSet.acting_persona", new_callable=PropertyMock)
    def test_author_view_excludes_muted_responder(self, mock_persona: object) -> None:
        Mute.objects.create(
            owner=self.author_tenure.player_data,
            muted_persona=PersonaFactory(),
            muted_player=self.muted_tenure.player_data,
            account_level=True,
        )
        self.client.force_authenticate(user=self.author_account)
        mock_persona.return_value = _persona_of(self.author_character)

        response = self.client.get(f"/api/journals/entries/{self.entry.pk}/")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        titles = [r["title"] for r in response.data["responses"]]
        self.assertNotIn("From Muted", titles)
        self.assertIn("From Control", titles)

    @patch("world.journals.views.JournalEntryViewSet.acting_persona", new_callable=PropertyMock)
    def test_non_author_view_is_unaffected_by_authors_mute(self, mock_persona: object) -> None:
        """Only the entry AUTHOR's own read is filtered -- any other viewer sees everything."""
        Mute.objects.create(
            owner=self.author_tenure.player_data,
            muted_persona=PersonaFactory(),
            muted_player=self.muted_tenure.player_data,
            account_level=True,
        )
        self.client.force_authenticate(user=self.control_account)
        mock_persona.return_value = _persona_of(self.control_character)

        response = self.client.get(f"/api/journals/entries/{self.entry.pk}/")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        titles = [r["title"] for r in response.data["responses"]]
        self.assertIn("From Muted", titles)
        self.assertIn("From Control", titles)

    @patch("world.journals.views.JournalEntryViewSet.acting_persona", new_callable=PropertyMock)
    def test_no_mute_shows_all_responses(self, mock_persona: object) -> None:
        self.client.force_authenticate(user=self.author_account)
        mock_persona.return_value = _persona_of(self.author_character)

        response = self.client.get(f"/api/journals/entries/{self.entry.pk}/")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        titles = [r["title"] for r in response.data["responses"]]
        self.assertIn("From Muted", titles)
        self.assertIn("From Control", titles)


class JournalPosthumousLeakTableTests(TestCase):
    """Viewset visibility tests for the #3287 spec's leak table.

    Rows covered: public feed pre-death (private stays hidden), SEALED entries post-death
    (never readable by anyone, feed or bequest), bequest read (recipient-only, no grant = no
    access), and revealed entries riding the same block/mute gate as ordinary public entries.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        cls.user = AccountFactory()
        cls.viewer_character = CharacterFactory()
        cls.viewer_sheet = CharacterSheetFactory(character=cls.viewer_character)

        cls.deceased_sheet = CharacterSheetFactory()
        cls.settlement = EstateSettlementFactory(character_sheet=cls.deceased_sheet)

        cls.unrevealed_private = JournalEntryFactory(
            author=cls.deceased_sheet, title="Still Private", is_public=False
        )
        cls.revealed_entry = JournalEntryFactory(
            author=cls.deceased_sheet,
            title="Revealed After Death",
            is_public=False,
            revealed_at=timezone.now(),
            revealed_by_settlement=cls.settlement,
        )
        cls.sealed_entry = JournalEntryFactory(
            author=cls.deceased_sheet,
            title="Sealed Forever",
            is_public=False,
            posthumous_override=PosthumousOverride.SEAL,
        )

    def setUp(self) -> None:
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    def test_public_feed_excludes_unrevealed_private(self) -> None:
        """Pre-death privacy unchanged: an unrevealed private entry never hits the feed."""
        response = self.client.get("/api/journals/entries/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        titles = [e["title"] for e in response.data["results"]]
        self.assertNotIn("Still Private", titles)
        self.assertNotIn("Sealed Forever", titles)

    def test_public_feed_includes_revealed_entry(self) -> None:
        """A revealed private entry surfaces in the public feed, still marked private."""
        response = self.client.get("/api/journals/entries/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        results = {e["title"]: e for e in response.data["results"]}
        self.assertIn("Revealed After Death", results)
        entry = results["Revealed After Death"]
        self.assertFalse(entry["is_public"])
        self.assertTrue(entry["is_posthumous"])

    @patch("world.journals.views.JournalEntryViewSet.acting_persona", new_callable=PropertyMock)
    def test_sealed_entry_never_retrievable_by_anyone(self, mock_persona: object) -> None:
        """SEAL beats everything -- not even a granted bequest recipient can read it."""
        JournalBequestGrantFactory(
            recipient_sheet=self.viewer_sheet,
            deceased_sheet=self.deceased_sheet,
            created_by_settlement=self.settlement,
        )
        mock_persona.return_value = _persona_of(self.viewer_character)
        response = self.client.get(f"/api/journals/entries/{self.sealed_entry.pk}/")
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    @patch("world.journals.views.JournalEntryViewSet.acting_persona", new_callable=PropertyMock)
    def test_deceased_corpus_without_grant_is_empty(self, mock_persona: object) -> None:
        """No JournalBequestGrant -- browsing the deceased's corpus returns nothing."""
        mock_persona.return_value = _persona_of(self.viewer_character)
        response = self.client.get(f"/api/journals/entries/?deceased={self.deceased_sheet.pk}")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["results"], [])

    @patch("world.journals.views.JournalEntryViewSet.acting_persona", new_callable=PropertyMock)
    def test_granted_recipient_browses_non_sealed_corpus(self, mock_persona: object) -> None:
        """A grant surfaces the non-sealed private entries, excluding the sealed one."""
        JournalBequestGrantFactory(
            recipient_sheet=self.viewer_sheet,
            deceased_sheet=self.deceased_sheet,
            created_by_settlement=self.settlement,
        )
        mock_persona.return_value = _persona_of(self.viewer_character)
        response = self.client.get(f"/api/journals/entries/?deceased={self.deceased_sheet.pk}")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        titles = [e["title"] for e in response.data["results"]]
        self.assertIn("Still Private", titles)
        self.assertIn("Revealed After Death", titles)
        self.assertNotIn("Sealed Forever", titles)

    @patch("world.journals.views.JournalEntryViewSet.acting_persona", new_callable=PropertyMock)
    def test_deceased_listing_shape_is_unchanged(self, mock_persona: object) -> None:
        """#3941 regression: ``?deceased=`` must keep its pre-#3941 response shape.

        No ``since_visit_count`` and no ``visited_at`` key (the bequest corpus isn't the
        viewer's own stream), and ``mark_visit=1`` must not stamp the viewer's
        ``journals_visited_at`` -- covers both the no-grant (empty) and granted
        (non-empty) cases.
        """
        mock_persona.return_value = _persona_of(self.viewer_character)
        self.assertIsNone(self.viewer_sheet.journals_visited_at)

        no_grant = self.client.get(
            f"/api/journals/entries/?deceased={self.deceased_sheet.pk}&mark_visit=1"
        )
        self.assertEqual(no_grant.status_code, status.HTTP_200_OK)
        self.assertNotIn("since_visit_count", no_grant.data)
        self.assertNotIn("visited_at", no_grant.data)
        self.viewer_sheet.refresh_from_db()
        self.assertIsNone(self.viewer_sheet.journals_visited_at)

        JournalBequestGrantFactory(
            recipient_sheet=self.viewer_sheet,
            deceased_sheet=self.deceased_sheet,
            created_by_settlement=self.settlement,
        )
        granted = self.client.get(
            f"/api/journals/entries/?deceased={self.deceased_sheet.pk}&mark_visit=1"
        )
        self.assertEqual(granted.status_code, status.HTTP_200_OK)
        self.assertNotIn("since_visit_count", granted.data)
        self.assertNotIn("visited_at", granted.data)
        self.viewer_sheet.refresh_from_db()
        self.assertIsNone(self.viewer_sheet.journals_visited_at)

    @patch("world.journals.views.JournalEntryViewSet.acting_persona", new_callable=PropertyMock)
    def test_granted_recipient_can_retrieve_non_sealed_entry(self, mock_persona: object) -> None:
        JournalBequestGrantFactory(
            recipient_sheet=self.viewer_sheet,
            deceased_sheet=self.deceased_sheet,
            created_by_settlement=self.settlement,
        )
        mock_persona.return_value = _persona_of(self.viewer_character)
        response = self.client.get(f"/api/journals/entries/{self.unrevealed_private.pk}/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    @patch("world.journals.views.JournalEntryViewSet.acting_persona", new_callable=PropertyMock)
    def test_non_recipient_cannot_retrieve_private_entry(self, mock_persona: object) -> None:
        """No grant at all -- the entry stays 404, same as any other private entry."""
        mock_persona.return_value = _persona_of(self.viewer_character)
        response = self.client.get(f"/api/journals/entries/{self.unrevealed_private.pk}/")
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)


class VisibilityRuleTests(TestCase):
    """#3941 Decision 1 — the one visibility rule, exercised through the list/retrieve API."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.user = AccountFactory()
        cls.staff = AccountFactory(is_staff=True)
        cls.writer = CharacterSheetFactory()
        cls.reader = CharacterSheetFactory()
        cls.white = JournalEntryFactory(author=cls.writer, title="White", is_public=True)
        cls.black = JournalEntryFactory(author=cls.writer, title="Black", is_public=False)

    def setUp(self) -> None:
        self.client = APIClient()

    def _titles(self, user, character, **params):
        self.client.force_authenticate(user=user)
        with patch(
            "world.journals.views.JournalEntryViewSet.acting_persona",
            new_callable=PropertyMock,
            return_value=_persona_of(character),
        ):
            response = self.client.get("/api/journals/entries/", params)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        return {e["title"] for e in response.data["results"]}

    def test_reader_sees_white_only(self) -> None:
        self.assertEqual(self._titles(self.user, self.reader.character), {"White"})

    def test_author_sees_own_black_in_the_stream(self) -> None:
        self.assertEqual(self._titles(self.user, self.writer.character), {"White", "Black"})

    def test_staff_sees_black(self) -> None:
        self.assertEqual(self._titles(self.staff, self.reader.character), {"White", "Black"})

    def test_black_only_is_staff_only(self) -> None:
        self.assertEqual(self._titles(self.staff, self.reader.character, black_only=1), {"Black"})
        self.assertEqual(self._titles(self.user, self.reader.character, black_only=1), {"White"})

    def test_staff_retrieves_a_black_entry(self) -> None:
        self.client.force_authenticate(user=self.staff)
        with patch(
            "world.journals.views.JournalEntryViewSet.acting_persona",
            new_callable=PropertyMock,
            return_value=_persona_of(self.reader.character),
        ):
            response = self.client.get(f"/api/journals/entries/{self.black.pk}/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_reader_cannot_retrieve_a_black_entry(self) -> None:
        self.client.force_authenticate(user=self.user)
        with patch(
            "world.journals.views.JournalEntryViewSet.acting_persona",
            new_callable=PropertyMock,
            return_value=_persona_of(self.reader.character),
        ):
            response = self.client.get(f"/api/journals/entries/{self.black.pk}/")
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)


class CanRetortAnnotationTests(TestCase):
    """#3941/#3957 — the ``viewer_can_retort`` annotation is ``services.can_retort`` in SQL.

    Two spellings of one rule (ADR-0307), so they are held against each other on every
    case the rule distinguishes: no viewer, the viewer's own entry, a writer open to
    anyone, a mutual hostile relationship label held with the viewer (#3957 — each side
    must have declared the other hostile), and a one-sided hostile label (never enough).
    """

    @classmethod
    def setUpTestData(cls) -> None:
        cls.viewer = CharacterSheetFactory()
        cls.viewer_tenure = grant_test_tenure(cls.viewer)
        cls.rival = RelationshipTypeFactory(name="Rival", valence=TypeValence.HOSTILE)

        stranger = CharacterSheetFactory()
        open_writer = CharacterSheetFactory()
        open_writer.retort_consent = RetortConsent.ANYONE
        open_writer.save(update_fields=["retort_consent"])

        mutual_rival = CharacterSheetFactory()
        mutual_rival_tenure = grant_test_tenure(mutual_rival)
        declare_label(
            side=get_or_create_side(
                source=cls.viewer.primary_persona, target=mutual_rival.primary_persona
            ),
            type=cls.rival,
            awareness=LabelAwareness.PUBLIC,
            tenure=cls.viewer_tenure,
        )
        declare_label(
            side=get_or_create_side(
                source=mutual_rival.primary_persona, target=cls.viewer.primary_persona
            ),
            type=cls.rival,
            awareness=LabelAwareness.PUBLIC,
            tenure=mutual_rival_tenure,
        )

        one_sided_rival = CharacterSheetFactory()
        one_sided_rival_tenure = grant_test_tenure(one_sided_rival)
        # Only ONE direction declares hostile — #3957's mutual_hostile requires both.
        declare_label(
            side=get_or_create_side(
                source=one_sided_rival.primary_persona, target=cls.viewer.primary_persona
            ),
            type=cls.rival,
            awareness=LabelAwareness.PUBLIC,
            tenure=one_sided_rival_tenure,
        )

        cls.expected = {
            JournalEntryFactory(author=stranger, is_public=True).pk: False,
            JournalEntryFactory(author=open_writer, is_public=True).pk: True,
            JournalEntryFactory(author=mutual_rival, is_public=True).pk: True,
            JournalEntryFactory(author=one_sided_rival, is_public=True).pk: False,
            # Own entry: never retortable, whatever the consent or the labels say.
            JournalEntryFactory(author=cls.viewer, is_public=True).pk: False,
        }

    def _annotated(self, viewer: object) -> dict:
        rows = annotate_can_retort(base_entries_queryset(), viewer)
        return {entry.pk: bool(entry.viewer_can_retort) for entry in rows}

    def _predicate(self, viewer: object) -> dict:
        return {
            entry.pk: can_retort(viewer_sheet=viewer, author=entry.author)
            for entry in base_entries_queryset()
        }

    def test_annotation_and_service_agree_for_a_viewer(self) -> None:
        self.assertEqual(self._annotated(self.viewer), self.expected)
        self.assertEqual(self._predicate(self.viewer), self.expected)

    def test_annotation_and_service_agree_without_a_viewer(self) -> None:
        closed = dict.fromkeys(self.expected, False)
        self.assertEqual(self._annotated(None), closed)
        self.assertEqual(self._predicate(None), closed)
