"""
Tests for Codex API views.
"""

from django.test import TestCase, tag
from rest_framework import status
from rest_framework.test import APIClient

from evennia_extensions.factories import AccountFactory
from world.codex.constants import CodexKnowledgeStatus
from world.codex.factories import (
    CharacterCodexKnowledgeFactory,
    CodexCategoryFactory,
    CodexEntryFactory,
    CodexSubjectFactory,
)
from world.roster.factories import RosterTenureFactory


class CodexAPITestCase(TestCase):
    """Base test case with codex data setup."""

    @classmethod
    def setUpTestData(cls):
        """Set up test data."""
        cls.account = AccountFactory(username="testuser")

        # Create category and subjects
        cls.category = CodexCategoryFactory(name="Test Category", description="Test description")
        cls.subject = CodexSubjectFactory(category=cls.category, name="Test Subject")

        # Create public entry
        cls.public_entry = CodexEntryFactory(
            subject=cls.subject,
            name="Public Entry",
            summary="Public summary",
            lore_content="Public lore content",
            mechanics_content="Public mechanics content",
            is_public=True,
        )

        # Create featured public entry
        cls.featured_entry = CodexEntryFactory(
            subject=cls.subject,
            name="Featured Entry",
            summary="Featured summary",
            lore_content="Featured lore content",
            mechanics_content="Featured mechanics content",
            is_public=True,
            is_featured=True,
            featured_order=1,
        )

        # Create restricted entry
        cls.restricted_entry = CodexEntryFactory(
            subject=cls.subject,
            name="Restricted Entry",
            summary="Restricted summary",
            lore_content="Secret lore content",
            mechanics_content="Secret mechanics content",
            is_public=False,
        )

        # Create user and character
        cls.tenure = RosterTenureFactory(player_data__account=cls.account)
        cls.roster_entry = cls.tenure.roster_entry

    def setUp(self):
        """Set up test client."""
        self.client = APIClient()


class TestCodexCategoryAPI(CodexAPITestCase):
    """Tests for CodexCategoryViewSet."""

    def test_list_categories_anonymous(self):
        """Anonymous users can list categories."""
        response = self.client.get("/api/codex/categories/")
        assert response.status_code == status.HTTP_200_OK
        # Should include our test category
        names = [c["name"] for c in response.data]
        assert "Test Category" in names

    def test_retrieve_category(self):
        """Can retrieve a single category."""
        response = self.client.get(f"/api/codex/categories/{self.category.id}/")
        assert response.status_code == status.HTTP_200_OK
        assert response.data["name"] == "Test Category"
        assert response.data["description"] == "Test description"

    def test_tree_endpoint(self):
        """Tree endpoint returns hierarchical structure."""
        response = self.client.get("/api/codex/categories/tree/")
        assert response.status_code == status.HTTP_200_OK
        data = response.data
        # Find our test category in the response
        test_category = next((c for c in data if c["name"] == "Test Category"), None)
        assert test_category is not None
        assert len(test_category["subjects"]) >= 1


class TestCodexSubjectAPI(CodexAPITestCase):
    """Tests for CodexSubjectViewSet."""

    def test_list_subjects_anonymous(self):
        """Anonymous users can list subjects."""
        response = self.client.get("/api/codex/subjects/")
        assert response.status_code == status.HTTP_200_OK
        names = [s["name"] for s in response.data]
        assert "Test Subject" in names

    def test_retrieve_subject(self):
        """Can retrieve a single subject."""
        response = self.client.get(f"/api/codex/subjects/{self.subject.id}/")
        assert response.status_code == status.HTTP_200_OK
        assert response.data["name"] == "Test Subject"

    def test_filter_subjects_by_category(self):
        """Can filter subjects by category."""
        other_category = CodexCategoryFactory(name="Other Category")
        other_subject = CodexSubjectFactory(category=other_category, name="Other Subject")

        response = self.client.get(f"/api/codex/subjects/?category={self.category.id}")
        assert response.status_code == status.HTTP_200_OK
        names = [s["name"] for s in response.data]
        assert "Test Subject" in names
        assert other_subject.name not in names


class TestCodexEntryAPI(CodexAPITestCase):
    """Tests for CodexEntryViewSet."""

    def test_list_entries_anonymous_sees_public_only(self):
        """Anonymous users see only public entries."""
        response = self.client.get("/api/codex/entries/")
        assert response.status_code == status.HTTP_200_OK
        data = response.data
        names = [e["name"] for e in data]
        assert "Public Entry" in names
        assert "Restricted Entry" not in names

    def test_featured_filter_returns_only_featured_public(self):
        """?featured=true returns only featured public entries, ordered by featured_order."""
        response = self.client.get("/api/codex/entries/?featured=true")
        assert response.status_code == status.HTTP_200_OK
        names = [e["name"] for e in response.data]
        assert "Featured Entry" in names
        assert "Public Entry" not in names  # public but not featured

    def test_featured_field_in_list_serializer(self):
        """List serializer includes is_featured and featured_order."""
        response = self.client.get("/api/codex/entries/")
        featured = next(e for e in response.data if e["name"] == "Featured Entry")
        assert featured["is_featured"] is True
        assert featured["featured_order"] == 1

    def test_retrieve_public_entry_anonymous(self):
        """Anonymous users can retrieve public entry with content."""
        response = self.client.get(f"/api/codex/entries/{self.public_entry.id}/")
        assert response.status_code == status.HTTP_200_OK
        data = response.data
        assert data["lore_content"] == "Public lore content"
        assert data["mechanics_content"] == "Public mechanics content"
        assert data["summary"] == "Public summary"

    def test_retrieve_restricted_entry_anonymous_404(self):
        """Anonymous users get 404 for restricted entries."""
        response = self.client.get(f"/api/codex/entries/{self.restricted_entry.id}/")
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_authenticated_without_knowledge_sees_public_only(self):
        """Authenticated user without knowledge sees only public entries."""
        self.client.force_authenticate(user=self.account)
        response = self.client.get("/api/codex/entries/")
        data = response.data
        names = [e["name"] for e in data]
        assert "Public Entry" in names
        assert "Restricted Entry" not in names

    def test_authenticated_with_knowledge_sees_restricted(self):
        """Authenticated user with knowledge sees restricted entry."""
        CharacterCodexKnowledgeFactory(
            roster_entry=self.roster_entry,
            entry=self.restricted_entry,
            status=CodexKnowledgeStatus.KNOWN,
        )
        self.client.force_authenticate(user=self.account)
        response = self.client.get("/api/codex/entries/")
        data = response.data
        names = [e["name"] for e in data]
        assert "Restricted Entry" in names

    def test_uncovered_entry_visible_in_list(self):
        """UNCOVERED status allows seeing entry in list."""
        CharacterCodexKnowledgeFactory(
            roster_entry=self.roster_entry,
            entry=self.restricted_entry,
            status=CodexKnowledgeStatus.UNCOVERED,
        )
        self.client.force_authenticate(user=self.account)
        response = self.client.get("/api/codex/entries/")
        data = response.data
        names = [e["name"] for e in data]
        assert "Restricted Entry" in names

    def test_uncovered_entry_hides_content(self):
        """UNCOVERED status shows summary but not content."""
        CharacterCodexKnowledgeFactory(
            roster_entry=self.roster_entry,
            entry=self.restricted_entry,
            status=CodexKnowledgeStatus.UNCOVERED,
        )
        self.client.force_authenticate(user=self.account)
        response = self.client.get(f"/api/codex/entries/{self.restricted_entry.id}/")
        assert response.status_code == status.HTTP_200_OK
        data = response.data
        assert data["lore_content"] is None
        assert data["mechanics_content"] is None
        assert data["summary"] == "Restricted summary"

    def test_known_entry_shows_content(self):
        """KNOWN status shows full content."""
        CharacterCodexKnowledgeFactory(
            roster_entry=self.roster_entry,
            entry=self.restricted_entry,
            status=CodexKnowledgeStatus.KNOWN,
        )
        self.client.force_authenticate(user=self.account)
        response = self.client.get(f"/api/codex/entries/{self.restricted_entry.id}/")
        assert response.status_code == status.HTTP_200_OK
        data = response.data
        assert data["lore_content"] == "Secret lore content"
        assert data["mechanics_content"] == "Secret mechanics content"
        assert data["summary"] == "Restricted summary"

    def test_search_filter(self):
        """Search filter returns matching entries."""
        response = self.client.get("/api/codex/entries/?search=Public")
        assert response.status_code == status.HTTP_200_OK
        data = response.data
        assert len(data) == 1
        assert data[0]["name"] == "Public Entry"

    def test_search_filter_respects_visibility(self):
        """Search filter doesn't return hidden restricted entries."""
        response = self.client.get("/api/codex/entries/?search=Restricted")
        assert response.status_code == status.HTTP_200_OK
        data = response.data
        assert len(data) == 0

    def test_search_filter_authenticated_with_knowledge(self):
        """Search filter returns restricted entries for users with knowledge."""
        CharacterCodexKnowledgeFactory(
            roster_entry=self.roster_entry,
            entry=self.restricted_entry,
            status=CodexKnowledgeStatus.KNOWN,
        )
        self.client.force_authenticate(user=self.account)
        response = self.client.get("/api/codex/entries/?search=Restricted")
        assert response.status_code == status.HTTP_200_OK
        data = response.data
        assert len(data) == 1
        assert data[0]["name"] == "Restricted Entry"

    def test_search_filter_minimum_length(self):
        """Search filter requires minimum query length."""
        response = self.client.get("/api/codex/entries/?search=P")
        assert response.status_code == status.HTTP_200_OK
        data = response.data
        assert len(data) == 0  # Too short, returns empty

    def test_filter_by_subject(self):
        """Can filter entries by subject."""
        other_subject = CodexSubjectFactory(category=self.category, name="Other Subject")
        other_entry = CodexEntryFactory(subject=other_subject, name="Other Entry", is_public=True)

        response = self.client.get(f"/api/codex/entries/?subject={self.subject.id}")
        assert response.status_code == status.HTTP_200_OK
        names = [e["name"] for e in response.data]
        assert "Public Entry" in names
        assert other_entry.name not in names

    def test_filter_by_category(self):
        """Can filter entries by category."""
        other_category = CodexCategoryFactory(name="Other Category")
        other_subject = CodexSubjectFactory(category=other_category, name="Other Subject")
        other_entry = CodexEntryFactory(subject=other_subject, name="Other Entry", is_public=True)

        response = self.client.get(f"/api/codex/entries/?category={self.category.id}")
        assert response.status_code == status.HTTP_200_OK
        names = [e["name"] for e in response.data]
        assert "Public Entry" in names
        assert other_entry.name not in names

    def test_knowledge_status_in_response(self):
        """Knowledge status is included in entry response."""
        CharacterCodexKnowledgeFactory(
            roster_entry=self.roster_entry,
            entry=self.public_entry,
            status=CodexKnowledgeStatus.KNOWN,
        )
        self.client.force_authenticate(user=self.account)
        response = self.client.get(f"/api/codex/entries/{self.public_entry.id}/")
        assert response.status_code == status.HTTP_200_OK
        data = response.data
        assert data["knowledge_status"] == CodexKnowledgeStatus.KNOWN

    def test_research_progress_in_response(self):
        """Research progress is included for uncovered entries."""
        CharacterCodexKnowledgeFactory(
            roster_entry=self.roster_entry,
            entry=self.restricted_entry,
            status=CodexKnowledgeStatus.UNCOVERED,
            learning_progress=5,
        )
        self.client.force_authenticate(user=self.account)
        response = self.client.get(f"/api/codex/entries/{self.restricted_entry.id}/")
        assert response.status_code == status.HTTP_200_OK
        data = response.data
        assert data["research_progress"] == 5
        assert data["learn_threshold"] == self.restricted_entry.learn_threshold

    def test_lore_links_in_response_for_public_entry(self):
        """lore_links field is present and resolved for public entries."""
        linked_entry = CodexEntryFactory(
            subject=self.subject,
            name="Linked Public Entry",
            lore_content="Linked lore",
            is_public=True,
        )
        entry_with_link = CodexEntryFactory(
            subject=self.subject,
            name="Entry With Link",
            lore_content="See [[Linked Public Entry]] for details.",
            is_public=True,
        )
        response = self.client.get(f"/api/codex/entries/{entry_with_link.id}/")
        assert response.status_code == status.HTTP_200_OK
        data = response.data
        assert "lore_links" in data
        assert "mechanics_links" in data
        assert len(data["lore_links"]) == 1
        assert data["lore_links"][0]["entry_id"] == linked_entry.id
        assert data["lore_links"][0]["accessible"] is True

    def test_links_empty_when_content_gated(self):
        """lore_links is empty list when content is not visible."""
        CharacterCodexKnowledgeFactory(
            roster_entry=self.roster_entry,
            entry=self.restricted_entry,
            status=CodexKnowledgeStatus.UNCOVERED,
        )
        # Create a new restricted entry with a link (can't .save() existing
        # entries due to the breadcrumb REFRESH MATERIALIZED VIEW on SQLite)
        entry_with_link = CodexEntryFactory(
            subject=self.subject,
            name="Gated Entry With Link",
            lore_content="See [[Public Entry]].",
            is_public=False,
        )
        CharacterCodexKnowledgeFactory(
            roster_entry=self.roster_entry,
            entry=entry_with_link,
            status=CodexKnowledgeStatus.UNCOVERED,
        )
        self.client.force_authenticate(user=self.account)
        response = self.client.get(f"/api/codex/entries/{entry_with_link.id}/")
        assert response.status_code == status.HTTP_200_OK
        data = response.data
        assert data["lore_content"] is None
        assert data["lore_links"] == []

    def test_inaccessible_link_does_not_leak_name(self):
        """Inaccessible link in content returns ??? and no entry_id."""
        # Public entry links to a restricted entry the reader can't see
        entry_with_link = CodexEntryFactory(
            subject=self.subject,
            name="Entry With Inaccessible Link",
            lore_content="See [[Restricted Entry]] if you dare.",
            is_public=True,
        )
        response = self.client.get(f"/api/codex/entries/{entry_with_link.id}/")
        assert response.status_code == status.HTTP_200_OK
        data = response.data
        assert len(data["lore_links"]) == 1
        link = data["lore_links"][0]
        assert link["entry_id"] is None
        assert link["display_text"] == "???"
        assert link["accessible"] is False
        # The real entry name must not appear
        assert "Restricted Entry" not in link["display_text"]


class TestCodexTreeQueryCount(TestCase):
    """Lock the query count on the codex tree endpoint.

    Regression guard for the previous N+1 in
    ``CodexSubjectTreeSerializer.get_entry_count`` — a
    ``filter(...).count()`` per subject. With the queryset annotation,
    the count is folded into the subjects prefetch and grows O(1) in the
    number of subjects (not O(N)).
    """

    @classmethod
    def setUpTestData(cls):
        # Two categories with several top-level subjects each. Each subject
        # has a mix of public and (for some) restricted entries.
        cls.category_a = CodexCategoryFactory(name="QC Cat A")
        cls.category_b = CodexCategoryFactory(name="QC Cat B")

        cls.subjects = []
        for category in (cls.category_a, cls.category_b):
            for index in range(4):  # 8 subjects total
                subject = CodexSubjectFactory(
                    category=category, name=f"QC {category.name} Subject {index}"
                )
                cls.subjects.append(subject)
                # Two public entries per subject so entry_count > 0.
                for entry_index in range(2):
                    CodexEntryFactory(
                        subject=subject,
                        name=f"{subject.name} entry {entry_index}",
                        is_public=True,
                    )
                # One restricted entry that anonymous users won't count.
                CodexEntryFactory(
                    subject=subject,
                    name=f"{subject.name} restricted",
                    is_public=False,
                )

    def setUp(self):
        self.client = APIClient()

    def _count_relevant(self, response_data):
        """Return {subject_name: entry_count} for our QC-prefixed test rows."""
        subjects = [subject for category in response_data for subject in category["subjects"]]
        return {s["name"]: s["entry_count"] for s in subjects if s["name"].startswith("QC ")}

    def test_anonymous_tree_query_count_constant_with_subjects(self):
        """Anonymous tree fetch is O(1) in subject count, not O(N)."""
        # Warmup: prime any per-process caches (content type lookups, etc.)
        # so the assertNumQueries below sees only the steady-state queries.
        warmup = self.client.get("/api/codex/categories/tree/")
        assert warmup.status_code == status.HTTP_200_OK

        # Steady-state queries for the anonymous tree endpoint:
        #   1. SELECT django_session
        #   2. SELECT public CodexEntry ids (visibility set)
        #   3. SELECT all CodexSubjects (subtree-visibility ancestor walk)
        #   4. SELECT subject ids of the visible entries (canonical UNION filed)
        #   5. SELECT top-level CodexSubjects (with has_children + entry_count)
        #   6. SELECT CodexCategory list
        # The prior N+1 added one COUNT per subject (8 here). The count must
        # stay constant in the number of subjects.
        with self.assertNumQueries(6):
            response = self.client.get("/api/codex/categories/tree/")
        assert response.status_code == status.HTTP_200_OK

        # Sanity check: entry_count is populated from the annotation and
        # only counts visible (public) entries — 2 per subject for anon.
        relevant = self._count_relevant(response.data)
        assert len(relevant) == 8
        for value in relevant.values():
            assert value == 2

    def test_authenticated_tree_query_count_constant_with_subjects(self):
        """Authenticated tree fetch is O(1) in subject count, not O(N)."""
        account = AccountFactory(username="qcuser")
        tenure = RosterTenureFactory(player_data__account=account)
        # Mark one restricted entry as known so the visibility set differs
        # from the public-only set (exercises the union path).
        restricted = self.subjects[0].entries.filter(is_public=False).first()
        CharacterCodexKnowledgeFactory(
            roster_entry=tenure.roster_entry,
            entry=restricted,
            status=CodexKnowledgeStatus.KNOWN,
        )

        self.client.force_authenticate(user=account)
        warmup = self.client.get("/api/codex/categories/tree/")
        assert warmup.status_code == status.HTTP_200_OK

        # Steady-state queries for the authenticated tree endpoint (#3597: the
        # account's roster entries and codex knowledge are cache hits after the
        # warm-up above - Account.get_available_roster_entries() filters
        # cached_roster_entries directly and never touches player_data, so
        # neither RosterEntry, PlayerData, nor CharacterCodexKnowledge is
        # queried here - identical in shape to the anonymous composition below):
        #   1. SELECT django_session
        #   2. SELECT public CodexEntry ids
        #   3. SELECT all CodexSubjects (subtree-visibility ancestor walk)
        #   4. SELECT subject ids of the visible entries (canonical UNION filed)
        #   5. SELECT top-level CodexSubjects (with has_children + entry_count)
        #   6. SELECT CodexCategory list
        # Prior to the N+1 fix this also fired one COUNT per subject; the
        # count must stay constant in the number of subjects and characters.
        with self.assertNumQueries(6):
            response = self.client.get("/api/codex/categories/tree/")
        assert response.status_code == status.HTTP_200_OK

        # The subject whose restricted entry is now visible should report
        # 3; all other subjects should still report 2.
        relevant = self._count_relevant(response.data)
        assert relevant[self.subjects[0].name] == 3
        for subject in self.subjects[1:]:
            assert relevant[subject.name] == 2

    def test_authenticated_entry_list_query_count_no_player_data_refetch(self):
        """Entry list stays O(1) though selected_roster_entries() reads three times.

        CodexEntryViewSet.get_queryset() and get_serializer_context() each call
        selected_roster_entries() (three calls total per request), so this pins
        that Account.get_available_roster_entries() being a cache read - never a
        PlayerData.get_or_create() - keeps the query count flat (#3597).
        """
        account = AccountFactory(username="qcentries")
        tenure = RosterTenureFactory(player_data__account=account)
        restricted = self.subjects[0].entries.filter(is_public=False).first()
        CharacterCodexKnowledgeFactory(
            roster_entry=tenure.roster_entry,
            entry=restricted,
            status=CodexKnowledgeStatus.KNOWN,
        )

        self.client.force_authenticate(user=account)
        warmup = self.client.get("/api/codex/entries/")
        assert warmup.status_code == status.HTTP_200_OK

        # Steady-state queries for the authenticated entry list endpoint (#3597):
        # roster entries and knowledge are cache hits after the warm-up above, and
        # Account.get_available_roster_entries() never touches player_data, so no
        # PlayerData query appears despite selected_roster_entries() being read
        # three times in this one request.
        #   1. SELECT django_session
        #   2. SELECT public CodexEntry ids (visibility set, for get_queryset)
        #   3. SELECT public CodexEntry ids again (visibility set, for the
        #      filings map built in get_serializer_context - #2896: the
        #      public-entry set is deliberately uncached and may repeat within
        #      a request, per _visible_entry_ids' docstring, so this repeats
        #      the same cheap query rather than memoizing it on the view)
        #   4. SELECT CodexEntryFiling rows for those entries, joined to their
        #      subject and that subject's breadcrumb cache (#2896, one query
        #      regardless of entry count - see also_filed_under below)
        #   5. SELECT visible CodexEntry list (with perspective_of annotation)
        with self.assertNumQueries(5):
            response = self.client.get("/api/codex/entries/")
        assert response.status_code == status.HTTP_200_OK
        names = [e["name"] for e in response.data]
        assert restricted.name in names

    def test_knowledge_granted_after_a_request_is_visible_on_the_next(self):
        """The Account cache clears on a knowledge write, never on a request boundary."""
        account = AccountFactory(username="qclate")
        tenure = RosterTenureFactory(player_data__account=account)
        restricted = self.subjects[1].entries.filter(is_public=False).first()
        self.client.force_authenticate(user=account)
        before = self.client.get("/api/codex/categories/tree/")
        assert self._count_relevant(before.data)[self.subjects[1].name] == 2

        CharacterCodexKnowledgeFactory(
            roster_entry=tenure.roster_entry, entry=restricted, status=CodexKnowledgeStatus.KNOWN
        )

        after = self.client.get("/api/codex/categories/tree/")
        assert self._count_relevant(after.data)[self.subjects[1].name] == 3


class PerspectiveOfFieldTests(TestCase):
    """perspective_of names the flagged holder; null on plain entries (#3277)."""

    @classmethod
    def setUpTestData(cls):
        from world.codex.factories import BeginningsCodexGrantFactory, CodexEntryFactory

        cls.plain = CodexEntryFactory(is_public=True)
        cls.opinion = CodexEntryFactory(is_public=True, subject=cls.plain.subject)
        grant = BeginningsCodexGrantFactory(entry=cls.opinion, is_perspective=True)
        cls.holder_name = grant.beginnings.name

    def test_list_and_detail_expose_perspective_of(self):
        listed = {e["id"]: e for e in self.client.get("/api/codex/entries/").json()}
        assert listed[self.opinion.pk]["perspective_of"] == self.holder_name
        assert listed[self.plain.pk]["perspective_of"] is None

        detail = self.client.get(f"/api/codex/entries/{self.opinion.pk}/").json()
        assert detail["perspective_of"] == self.holder_name


class TraditionPerspectiveAttributionTests(TestCase):
    """perspective_of surfaces a tradition holder's name too (#3281)."""

    @classmethod
    def setUpTestData(cls):
        from world.codex.factories import CodexEntryFactory, TraditionCodexGrantFactory
        from world.magic.factories import TraditionFactory

        cls.tradition = TraditionFactory(name="Emberwrights")
        cls.entry = CodexEntryFactory(is_public=True)
        TraditionCodexGrantFactory(tradition=cls.tradition, entry=cls.entry, is_perspective=True)

    def test_detail_shows_tradition_holder(self):
        response = self.client.get(f"/api/codex/entries/{self.entry.id}/")
        assert response.status_code == 200
        assert response.json()["perspective_of"] == "Emberwrights"


class CodexEntryFilingListingTests(CodexAPITestCase):
    """A filed entry appears in the filed subject's listing too (#2896)."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        from world.codex.services import file_entry_under

        cls.other_subject = CodexSubjectFactory(category=cls.category, name="Filing Other Subject")
        cls.filed_entry = CodexEntryFactory(subject=cls.subject, name="Filed Entry", is_public=True)
        cls.canonical_in_other = CodexEntryFactory(
            subject=cls.other_subject, name="Canonical In Other", is_public=True
        )
        cls.filing = file_entry_under(cls.filed_entry, cls.other_subject, sort_order=1)

    def test_filed_subject_listing_includes_the_filed_entry_once(self):
        """The filed subject's listing gains the entry, without duplicating it."""
        response = self.client.get(f"/api/codex/entries/?subject={self.other_subject.id}")
        assert response.status_code == status.HTTP_200_OK
        names = [e["name"] for e in response.data]
        assert names.count("Filed Entry") == 1
        assert "Canonical In Other" in names

    def test_filed_subject_listing_orders_canonical_entries_first(self):
        """Canonical entries sort ahead of filed ones in the filed subject's listing."""
        response = self.client.get(f"/api/codex/entries/?subject={self.other_subject.id}")
        names = [e["name"] for e in response.data]
        assert names.index("Canonical In Other") < names.index("Filed Entry")

    def test_home_subject_listing_still_shows_the_entry_once(self):
        """The entry's own (canonical) subject listing is unaffected by the filing."""
        response = self.client.get(f"/api/codex/entries/?subject={self.subject.id}")
        names = [e["name"] for e in response.data]
        assert names.count("Filed Entry") == 1

    def test_detail_carries_also_filed_under(self):
        """An entry's detail response lists every subject it is filed under."""
        response = self.client.get(f"/api/codex/entries/{self.filed_entry.id}/")
        assert response.status_code == status.HTTP_200_OK
        also_filed = response.data["also_filed_under"]
        assert len(also_filed) == 1
        item = also_filed[0]
        assert item["subject_id"] == self.other_subject.id
        assert item["name"] == "Filing Other Subject"
        assert item["breadcrumb_path"][-1]["name"] == "Filing Other Subject"

    def test_list_serializer_also_carries_also_filed_under(self):
        """The lighter list serializer exposes also_filed_under too, empty when unfiled."""
        response = self.client.get("/api/codex/entries/")
        listed = {e["id"]: e for e in response.data}
        assert listed[self.filed_entry.id]["also_filed_under"][0]["subject_id"] == (
            self.other_subject.id
        )
        assert listed[self.canonical_in_other.id]["also_filed_under"] == []

    def test_reader_who_cannot_see_the_entry_does_not_see_it_via_the_filing(self):
        """Knowledge gating applies to a filed entry the same as a canonical one."""
        from world.codex.services import file_entry_under

        restricted_entry = CodexEntryFactory(
            subject=self.subject, name="Restricted Filed Entry", is_public=False
        )
        file_entry_under(restricted_entry, self.other_subject)

        response = self.client.get(f"/api/codex/entries/?subject={self.other_subject.id}")
        names = [e["name"] for e in response.data]
        assert "Restricted Filed Entry" not in names


class FilingSubjectVisibilityTests(CodexAPITestCase):
    """A visible filing makes its subject visible everywhere (#2896).

    Same one-predicate rule as canonical entries (visibility = eligibility):
    if also_filed_under can name a subject, that subject's retrieve, listing,
    and tree presence must all agree - never a dead link.
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.secret_subject = CodexSubjectFactory(category=cls.category, name="All Secret Subject")
        cls.secret_entry = CodexEntryFactory(
            subject=cls.secret_subject, name="Secret Canonical Entry", is_public=False
        )

    def _tree_subject_names(self) -> list[str]:
        tree = self.client.get("/api/codex/categories/tree/")
        assert tree.status_code == status.HTTP_200_OK
        category = next(c for c in tree.data if c["name"] == "Test Category")
        return [s["name"] for s in category["subjects"]]

    def test_visible_filing_makes_an_all_secret_subject_visible(self):
        """One visible filed entry lights up the subject's retrieve/list/tree."""
        from world.codex.services import file_entry_under

        file_entry_under(self.public_entry, self.secret_subject)

        retrieve = self.client.get(f"/api/codex/subjects/{self.secret_subject.id}/")
        assert retrieve.status_code == status.HTTP_200_OK

        listing = self.client.get("/api/codex/subjects/")
        assert "All Secret Subject" in [s["name"] for s in listing.data]

        tree_names = self._tree_subject_names()
        assert "All Secret Subject" in tree_names

        # Badge agreement (#2896 finding 5): the tree badge counts the one
        # visible filed entry, matching the subject's listing.
        tree = self.client.get("/api/codex/categories/tree/")
        category = next(c for c in tree.data if c["name"] == "Test Category")
        secret = next(s for s in category["subjects"] if s["name"] == "All Secret Subject")
        assert secret["entry_count"] == 1

    def test_subject_with_no_visible_filing_stays_hidden(self):
        """A filing of a restricted entry does not surface the subject to anon."""
        from world.codex.services import file_entry_under

        file_entry_under(self.restricted_entry, self.secret_subject)

        retrieve = self.client.get(f"/api/codex/subjects/{self.secret_subject.id}/")
        assert retrieve.status_code == status.HTTP_404_NOT_FOUND

        listing = self.client.get("/api/codex/subjects/")
        assert "All Secret Subject" not in [s["name"] for s in listing.data]

        assert "All Secret Subject" not in self._tree_subject_names()


class CodexEntryFilingQueryCountTests(TestCase):
    """also_filed_under adds no per-row query as filings grow (#2896)."""

    @classmethod
    def setUpTestData(cls):
        from world.codex.services import file_entry_under

        cls.category = CodexCategoryFactory(name="QC Filing Category")
        cls.subject = CodexSubjectFactory(category=cls.category, name="QC Filing Subject")
        cls.other_subject = CodexSubjectFactory(category=cls.category, name="QC Filing Other")
        cls.entries = []
        for index in range(5):
            entry = CodexEntryFactory(
                subject=cls.subject, name=f"QC Filing Entry {index}", is_public=True
            )
            file_entry_under(entry, cls.other_subject, sort_order=index)
            cls.entries.append(entry)

    def setUp(self):
        self.client = APIClient()

    def test_subject_listing_query_count_constant_in_filed_entries(self):
        """The filed subject's listing query count does not grow with N filings."""
        warmup = self.client.get(f"/api/codex/entries/?subject={self.other_subject.id}")
        assert warmup.status_code == status.HTTP_200_OK

        # Steady-state queries for the filed-subject listing (#2896):
        #   1. SELECT django_session
        #   2. SELECT public CodexEntry ids (visibility set, for get_queryset)
        #   3. SELECT public CodexEntry ids again (visibility set, for the
        #      filings map built in get_serializer_context - the public-entry
        #      set is deliberately uncached and may repeat within a request,
        #      so this repeats the query rather than memoizing it on the view)
        #   4. SELECT CodexEntryFiling rows for the visible entries, joined to
        #      their subject and breadcrumb cache
        #   5. SELECT visible+subject-filtered CodexEntry list (with the
        #      canonical/filing ordering annotations)
        with self.assertNumQueries(5):
            response = self.client.get(f"/api/codex/entries/?subject={self.other_subject.id}")
        assert response.status_code == status.HTTP_200_OK
        names = [e["name"] for e in response.data]
        for entry in self.entries:
            assert entry.name in names


class StaffSeesEverythingTests(TestCase):
    """A staff account reads the whole Codex; a GM without the flag reads as a player (#3775)."""

    @classmethod
    def setUpTestData(cls):
        cls.category = CodexCategoryFactory(name="Secret Category")
        cls.subject = CodexSubjectFactory(category=cls.category, name="Secret Subject")
        cls.hidden = CodexEntryFactory(
            subject=cls.subject, name="Hidden Entry", is_public=False, lore_content="The truth."
        )
        cls.staff = AccountFactory(username="staffer", is_staff=True)
        cls.player = AccountFactory(username="player", is_staff=False)

    def _client(self, account) -> APIClient:
        client = APIClient()
        client.force_authenticate(user=account)
        return client

    def test_staff_lists_hidden_entry_with_content(self):
        client = self._client(self.staff)
        tree = client.get("/api/codex/categories/tree/")
        self.assertEqual(tree.status_code, status.HTTP_200_OK)
        self.assertIn(self.category.name, [c["name"] for c in tree.data])
        detail = client.get(f"/api/codex/entries/{self.hidden.pk}/")
        self.assertEqual(detail.status_code, status.HTTP_200_OK)
        self.assertEqual(detail.data["lore_content"], "The truth.")
        self.assertIsNone(detail.data["knowledge_status"])

    def test_player_without_the_flag_does_not(self):
        client = self._client(self.player)
        tree = client.get("/api/codex/categories/tree/")
        self.assertNotIn(self.category.name, [c["name"] for c in tree.data])
        detail = client.get(f"/api/codex/entries/{self.hidden.pk}/")
        self.assertEqual(detail.status_code, status.HTTP_404_NOT_FOUND)


class TestOnlyReadableTextIsServed(CodexAPITestCase):
    """A public entry links to ``Restricted Entry``, which this reader is still learning."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.linking_entry = CodexEntryFactory(
            subject=cls.subject,
            name="Old Roads",
            summary="Where they lead.",
            lore_content="All of them end at [[Restricted Entry]], past [[Public Entry]].",
            mechanics_content="See [[Restricted Entry]] and [[Not Written Yet]].",
            is_public=True,
        )
        cls.knowledge = CharacterCodexKnowledgeFactory(
            roster_entry=cls.roster_entry,
            entry=cls.restricted_entry,
            status=CodexKnowledgeStatus.UNCOVERED,
        )

    def _read(self, *, account=None) -> dict:
        self.client.force_authenticate(user=account)
        return self.client.get(f"/api/codex/entries/{self.linking_entry.id}/").json()

    def _found(self, search: str) -> list[str]:
        self.client.force_authenticate(user=self.account)
        rows = self.client.get("/api/codex/entries/", {"search": search}).json()
        return [row["name"] for row in rows]

    def _learn_it(self) -> None:
        self.knowledge.status = CodexKnowledgeStatus.KNOWN
        self.knowledge.save()

    @tag("regression")
    def test_a_link_to_an_entry_the_reader_cannot_open_hides_the_name(self):
        """Regression for #5700. The name is in neither the text nor the list of links."""
        for account in (None, self.account):
            data = self._read(account=account)
            self.assertEqual(
                data["lore_content"], "All of them end at [[???]], past [[Public Entry]]."
            )
            self.assertEqual(data["mechanics_content"], "See [[???]] and [[Not Written Yet]].")
            self.assertEqual(
                data["lore_links"],
                [
                    {
                        "match_text": "[[???]]",
                        "entry_id": None,
                        "display_text": "???",
                        "accessible": False,
                    },
                    {
                        "match_text": "[[Public Entry]]",
                        "entry_id": self.public_entry.id,
                        "display_text": "Public Entry",
                        "accessible": True,
                    },
                ],
            )
            self.assertNotIn("Restricted Entry", str(data))

    def test_a_link_the_reader_can_open_keeps_its_name(self):
        """The one who knows the entry, and staff, read the text as it was written."""
        self._learn_it()
        for account in (self.account, AccountFactory(is_staff=True)):
            data = self._read(account=account)
            self.assertEqual(data["lore_content"], self.linking_entry.lore_content)
            self.assertEqual(data["mechanics_content"], self.linking_entry.mechanics_content)
            self.assertEqual(data["lore_links"][0]["entry_id"], self.restricted_entry.id)

    @tag("regression")
    def test_a_summary_and_a_quote_hide_the_name_too(self):
        """Regression for #5700. The list of entries, one entry and the search all agree."""
        self.linking_entry.summary = "The road to [[Restricted Entry]]."
        self.linking_entry.quote = "I have seen [[Restricted Entry]]."
        self.linking_entry.save()

        data = self._read(account=self.account)
        self.assertEqual(data["summary"], "The road to [[???]].")
        self.assertEqual(data["quote"], "I have seen [[???]].")
        rows = self.client.get("/api/codex/entries/").json()
        summaries = {row["name"]: row["summary"] for row in rows}
        self.assertEqual(summaries["Old Roads"], "The road to [[???]].")
        self.assertEqual(self._found("Restricted Entry"), ["Restricted Entry"])
        self.assertEqual(self._found("the road to"), ["Old Roads"])

    @tag("regression")
    def test_an_unfinished_link_at_the_end_of_a_text_is_left_out(self):
        """Regression for #5700. A summary cut to its length can end inside a link."""
        self.linking_entry.summary = "The road to [[Restricted En"
        self.linking_entry.quote = "I have seen [[Restricted Entry]"
        self.linking_entry.save()

        for account in (None, self.account):
            with self.subTest("page", signed_in=account is not None):
                data = self._read(account=account)
                self.assertEqual(data["summary"], "The road to ")
                self.assertEqual(data["quote"], "I have seen ")
            with self.subTest("list", signed_in=account is not None):
                self.client.force_authenticate(user=account)
                rows = self.client.get("/api/codex/entries/").json()
                summaries = {row["name"]: row["summary"] for row in rows}
                self.assertEqual(summaries["Old Roads"], "The road to ")
        with self.subTest("search"):
            self.assertEqual(self._found("Restricted En"), ["Restricted Entry"])
            self.assertEqual(self._found("the road to"), ["Old Roads"])

    @tag("regression")
    def test_a_shared_name_leads_to_the_entry_the_reader_can_open(self):
        """Regression for #5700. Hidden entries of the same name do not hide the open one."""
        _before, opened, _after = (
            CodexEntryFactory(
                subject=CodexSubjectFactory(category=self.category, name=subject),
                name="The Compact",
                is_public=is_public,
                display_order=order,
            )
            for order, (subject, is_public) in enumerate(
                (("Oaths", False), ("Law", True), ("Vows", False))
            )
        )
        self.linking_entry.lore_content = "Signed under [[The Compact]]."
        self.linking_entry.save()

        data = self._read(account=self.account)
        self.assertEqual(data["lore_content"], "Signed under [[The Compact]].")
        self.assertEqual(data["lore_links"][0]["entry_id"], opened.id)

    @tag("regression")
    def test_search_reads_only_what_the_reader_can_read(self):
        """Regression for #5700. An entry still being learned is not found by its text."""
        self.assertEqual(self._found("Restricted summary"), ["Restricted Entry"])
        self.assertEqual(self._found("Secret lore"), [])
        self.assertEqual(self._found("Secret mechanics"), [])
        # The name is on the entry itself, never on the page that only links to it.
        self.assertEqual(self._found("Restricted Entry"), ["Restricted Entry"])
        self.assertEqual(self._found("all of them end"), ["Old Roads"])

        self._learn_it()
        self.assertEqual(self._found("Secret lore"), ["Restricted Entry"])
        self.assertCountEqual(self._found("Restricted Entry"), ["Old Roads", "Restricted Entry"])
