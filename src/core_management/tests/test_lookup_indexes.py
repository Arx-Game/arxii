"""Finding a name, or a place's poses, goes through an index (#5802).

These tables grow with players, so a lookup that reads the whole table gets slower for
good. A plain index on the column cannot answer ``__iexact`` or ``__icontains``, which
PostgreSQL sees as ``UPPER(col)``; ``world/scenes/sql/lookup_indexes_forward.sql`` holds
the indexes that can. A new lookup by name on a table that grows gets a line here.
"""

from allauth.account.models import EmailAddress
from django.db import connection
from django.db.models import QuerySet
from django.test import TestCase, tag
from evennia.accounts.models import AccountDB
from evennia.objects.models import ObjectDB

from core.plain_names import plain
from world.roster.models import Kinsperson
from world.scenes.models import Interaction, Persona
from world.scenes.play_views import _apply_conversation_bound
from world.societies.models import Organization


@tag("postgres")
class LookupIndexTests(TestCase):
    """Each lookup's plan names the looked-up column in an index condition."""

    def _assert_indexed(self, queryset: QuerySet, column: str) -> None:
        with connection.cursor() as cursor:
            # An empty table is cheapest read whole; this asks what the plan is when it is not.
            cursor.execute("SET LOCAL enable_seqscan = off")
        plan = queryset.order_by().explain()
        conditions = [line for line in plan.splitlines() if "Index Cond" in line]
        assert any(column in line for line in conditions), plan

    @tag("regression")
    def test_a_name_in_any_capitals(self) -> None:
        """Regression for #5802."""
        lookups = [
            (Persona.objects.filter(name__iexact="Bob"), "upper((name)::text)"),
            (Organization.objects.filter(name__iexact="Bob"), "upper((name)::text)"),
            (ObjectDB.objects.filter(db_key__iexact="Bob"), "upper((db_key)::text)"),
            (AccountDB.objects.filter(username__iexact="Bob"), "upper((username)::text)"),
            (AccountDB.objects.filter(email__iexact="b@example.com"), "upper((email)::text)"),
            (EmailAddress.objects.filter(email__iexact="b@example.com"), "upper((email)::text)"),
        ]
        for queryset, column in lookups:
            with self.subTest(model=queryset.model.__name__, column=column):
                self._assert_indexed(queryset, column)

    @tag("regression")
    def test_a_word_inside_a_name(self) -> None:
        """Regression for #5802."""
        lookups = [
            (Persona.objects.filter(name__icontains="quarters"), "upper((name)::text)"),
            (Kinsperson.objects.filter(name__icontains="quarters"), "upper((name)::text)"),
            (ObjectDB.objects.filter(db_key__icontains="quarters"), "upper((db_key)::text)"),
        ]
        for queryset, column in lookups:
            with self.subTest(model=queryset.model.__name__):
                self._assert_indexed(queryset, column)

    @tag("regression")
    def test_a_name_typed_without_its_accents(self) -> None:
        """Regression for #6285."""
        lookups = [
            Persona.objects.filter(name__plain_iexact="Elodie"),
            Persona.objects.filter(name__plain_icontains="elodie"),
            Kinsperson.objects.filter(name__plain_icontains="elodie"),
            ObjectDB.objects.filter(db_key__plain_iexact="Elodie"),
            ObjectDB.objects.filter(db_key__plain_icontains="elodie"),
        ]
        for queryset in lookups:
            with self.subTest(query=str(queryset.query)[-80:]):
                # PostgreSQL writes the function out in the plan.
                self._assert_indexed(queryset, "translate(upper((")

    @tag("regression")
    def test_the_database_drops_the_accents_python_drops(self) -> None:
        """Regression for #6285. Every accented Latin letter, and letters that keep theirs.

        ẞ is left out: PostgreSQL has no capital for ß, with or without this.
        """
        letters = [chr(code) for code in (*range(0x00C0, 0x0250), *range(0x1E00, 0x1F00))]
        letters.remove("ẞ")
        letters += ["й", "が", "%", "_"]
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT letter, arxii_plain_name(letter) = arxii_plain_name(plain)"
                " FROM unnest(%s::text[], %s::text[]) AS pair(letter, plain)",
                [letters, [plain(letter) for letter in letters]],
            )
            differ = [letter for letter, same in cursor.fetchall() if not same]
        self.assertEqual(differ, [])

    @tag("regression")
    def test_one_places_poses(self) -> None:
        """Regression for #5802."""
        self._assert_indexed(
            _apply_conversation_bound(Interaction.objects.all(), "place:1"), "place_id"
        )
