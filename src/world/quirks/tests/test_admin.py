"""The admin list of tagged checks (#5381): staff read the record, and write none of it.

The rule for which records staff read is call 89: "A VERY_PRIVATE interaction is stored,
so its record is kept, for the player alone (not staff)."
"""

from django.contrib import admin
from django.test import RequestFactory, TestCase, tag
from django.urls import reverse

from evennia_extensions.factories import AccountFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.goals.factories import CharacterGoalFactory
from world.goals.models import CharacterGoal
from world.quirks.constants import QuirkKind
from world.quirks.factories import QuirkFactory, TaggedCheckFactory
from world.quirks.models import Quirk, TaggedCheck
from world.quirks.services import create_quirk
from world.quirks.tests.test_services import QuirkCase, rumor_at
from world.scenes.constants import InteractionVisibility
from world.scenes.factories import InteractionFactory, PersonaFactory, SceneFactory
from world.secrets.constants import SecretLevel
from world.secrets.entry_visibility import set_entry_visibility
from world.secrets.models import Secret

CHANGELIST = reverse("admin:arxii_taggedcheck_changelist")


def _change_url(record: TaggedCheck) -> str:
    return reverse("admin:arxii_taggedcheck_change", args=(record.pk,))


class TaggedCheckAdminTests(TestCase):
    def setUp(self) -> None:
        self.staff = AccountFactory(username="warden", is_staff=True, is_superuser=True)
        self.client.force_login(self.staff)
        self.sheet = CharacterSheetFactory(character__db_key="Kathryn")
        persona = PersonaFactory(character_sheet=self.sheet)
        scene = SceneFactory()
        self.like = QuirkFactory(character=self.sheet, kind=QuirkKind.LIKE, name="Fine wine")
        self.struggle = QuirkFactory(
            character=self.sheet, kind=QuirkKind.STRUGGLE, name="Taking the bait"
        )
        self.rolled = TaggedCheckFactory(
            character=self.sheet,
            quirk=self.like,
            interaction=InteractionFactory(persona=persona, scene=scene),
            check_type=CheckTypeFactory(name="Intimidation"),
            note="She did not flinch.",
        )
        self.posed = TaggedCheckFactory(character=self.sheet, quirk=self.struggle, outcome=None)
        self.very_private = TaggedCheckFactory(
            character=self.sheet,
            quirk=self.like,
            interaction=InteractionFactory(
                persona=persona, scene=scene, visibility=InteractionVisibility.VERY_PRIVATE
            ),
        )
        self.pose_deleted = TaggedCheckFactory(
            character=self.sheet,
            quirk=self.like,
            interaction=InteractionFactory(persona=persona, scene=scene),
        )
        self.pose_deleted.interaction = None
        self.pose_deleted.save(update_fields=["interaction"])

    def _listed(self, **params: str) -> set[int]:
        response = self.client.get(CHANGELIST, params)
        self.assertEqual(response.status_code, 200)
        return {record.pk for record in response.context["cl"].result_list}

    def test_the_list_holds_the_records_staff_may_read_and_no_others(self) -> None:
        self.assertEqual(self._listed(), {self.rolled.pk, self.posed.pk})

    def test_the_list_names_the_entry_and_the_check(self) -> None:
        body = self.client.get(CHANGELIST).content.decode()

        self.assertIn("Fine wine", body)
        self.assertIn("Intimidation", body)
        # The player's note is not a list column.
        self.assertNotIn("She did not flinch.", body)

    def test_the_list_filters_by_kind_and_searches_by_character_and_entry(self) -> None:
        self.assertEqual(self._listed(quirk__kind__exact=QuirkKind.STRUGGLE), {self.posed.pk})
        self.assertEqual(self._listed(q="Taking the bait"), {self.posed.pk})
        self.assertEqual(self._listed(q="Kathryn"), {self.rolled.pk, self.posed.pk})
        self.assertEqual(self._listed(q="She did not flinch"), set())

    def test_a_record_opens_read_only_with_its_note(self) -> None:
        response = self.client.get(_change_url(self.rolled))

        self.assertEqual(response.status_code, 200)
        self.assertIn("She did not flinch.", response.content.decode())
        self.assertFalse(response.context["has_change_permission"])
        self.assertFalse(response.context["has_delete_permission"])

    def test_a_record_that_is_its_players_alone_does_not_open(self) -> None:
        for record in (self.very_private, self.pose_deleted):
            response = self.client.get(_change_url(record))
            # Django's admin answers a row outside the queryset with a redirect to the index.
            self.assertEqual(response.status_code, 302)

    def test_nobody_adds_edits_or_deletes_a_record_by_hand(self) -> None:
        add = self.client.get(reverse("admin:arxii_taggedcheck_add"))
        edit = self.client.post(_change_url(self.rolled), {"note": "Staff ink."})
        delete = self.client.post(
            reverse("admin:arxii_taggedcheck_delete", args=(self.rolled.pk,)), {"post": "yes"}
        )

        self.assertEqual((add.status_code, edit.status_code, delete.status_code), (403, 403, 403))
        self.rolled.refresh_from_db()
        self.assertEqual(self.rolled.note, "She did not flinch.")


@tag("regression")
class AdminEditOfARumorEntry(QuirkCase):
    """Regression for #5381. A staff edit of a rumor entry's words rewrites the secret's
    copy of them, as a player's edit does (call 94)."""

    def _save_in_admin(self, entry: Quirk | CharacterGoal, **changes: str) -> None:
        for field, value in changes.items():
            setattr(entry, field, value)
        entry_admin = admin.site._registry[type(entry)]
        request = RequestFactory().post("/")
        entry_admin.save_model(request, entry, form=None, change=True)

    def test_a_quirk_saved_in_the_admin_keeps_its_rumor_in_step(self) -> None:
        quirk = create_quirk(character=self.sheet, kind=QuirkKind.LIKE, name="Fine wine")
        set_entry_visibility(quirk, rumor_at(SecretLevel.UNCOMMON_KNOWLEDGE))

        self._save_in_admin(quirk, name="Old brandy", description="Never watered.")

        assert Secret.objects.get(pk=quirk.rumor_secret_id).content == (
            f"{self.name}: Old brandy. Never watered."
        )

    def test_a_goal_saved_in_the_admin_keeps_its_rumor_in_step(self) -> None:
        goal = CharacterGoalFactory(character=self.sheet, ordinal=1, title="Keep the door")
        set_entry_visibility(goal, rumor_at(SecretLevel.UNCOMMON_KNOWLEDGE))

        self._save_in_admin(goal, title="Bar the door", description="Nobody passes.")

        assert Secret.objects.get(pk=goal.rumor_secret_id).content == (
            f"{self.name}: Bar the door. Nobody passes."
        )
