"""What every staff builder page has in common, for the journeys that drive one.

A builder page is one admin page that writes a thing and everything that hangs off it (an
Upbringing with its questions and answers, a vow with its perks) in a single save. Its rules
are in ``web/admin/REFERENCE.md``. ``BuilderPageCase`` signs in a staff member whose saves are
credited, and gives a journey its verbs:

    page = self.open(self.url)
    page.fields["name"] = ["Born to a Household"]
    page.add_row("q", name="House")
    saved = self.save(page)       # the page the save lands on
    self.assertIn("Saved and credited to you.", saved.text)

    self.assert_refused(page, "Name the earlier question.")   # and nothing is stored

The post is always the page's own form as rendered, with the staff member's changes on top, so
a field the page forgets to draw is a field the save loses.

The ``...PageRules`` classes are journeys the pages share: superusers only, the contributor
gate, an untouched save, and Mark reviewed. A page's class lists the one that fits it.
"""

from __future__ import annotations

from html import unescape
import re
from typing import TYPE_CHECKING, Any

from django.contrib.auth import get_user_model
from django.templatetags.static import static
from django.utils.html import strip_tags
from evennia.utils.idmapper.models import flush_cache

from evennia_extensions.models import PlayerData
from integration_tests.harness import JourneyCase, form_fields, new_row_fields
from world.contributors.factories import ContentContributorFactory

if TYPE_CHECKING:
    from collections.abc import Iterable

    from django.db.models import Model, QuerySet
    from django.test.client import _MonkeyPatchedWSGIResponse
    from evennia.accounts.models import AccountDB

    from world.contributors.models import ContentContributor

_UNSEEN = re.compile(r"<(script|style|template)\b.*?</\1>", re.DOTALL | re.IGNORECASE)

#: Columns a save or a review stamps on a row by design.
_CREDIT = ("written_by_id", "written_on", "reviewed_by_id", "reviewed_on")


def page_text(html: str) -> str:
    """The words on a page as a reader sees them, on one line."""
    return " ".join(unescape(strip_tags(_UNSEEN.sub(" ", html).replace("<", " <"))).split())


class StaffPage:
    """One page a staff member has open: its words, and its form as they are filling it in."""

    def __init__(self, url: str, html: str, form_id: str | None = None) -> None:
        self.url = url
        self.html = html
        self.text = page_text(html)
        self.form_id = form_id

    @property
    def has_form(self) -> bool:
        """Whether this page draws the builder's form."""
        return self.form_id is None or f'id="{self.form_id}"' in self.html

    @property
    def fields(self) -> dict[str, list[str]]:
        """The form's fields by name. Read once, so an edit stays."""
        if "_fields" not in self.__dict__:
            self._fields = form_fields(self.html, self.form_id)
        return self._fields

    def fill(self, prefix: str = "", /, **values: Any) -> StaffPage:
        """Type ``values`` into the fields under ``prefix`` (a formset row, ``"q-0"``).

        A list fills a multi-select, ``None`` unticks a box or empties a select. A field the
        page does not draw cannot be typed into; put it in ``fields`` to post it by hand.
        """
        for name, value in values.items():
            field = f"{prefix}-{name}" if prefix else name
            drawn = (field, re.sub(r"-\d+-", "-__prefix__-", field))
            if not any(f'name="{one}"' in self.html for one in drawn):
                msg = f"the page draws no {field!r} field"
                raise AssertionError(msg)
            if value is None:
                self.fields.pop(field, None)
            else:
                many = value if isinstance(value, list) else [value]
                self.fields[field] = [str(item) for item in many]
        return self

    def add_row(self, prefix: str, **values: Any) -> StaffPage:
        """Press the "+ Add" button of the formset ``prefix`` and fill the row it adds."""
        index = int(self.fields[f"{prefix}-TOTAL_FORMS"][0])
        self.fields.update(new_row_fields(self.html, prefix, index))
        self.fields[f"{prefix}-TOTAL_FORMS"] = [str(index + 1)]
        return self.fill(f"{prefix}-{index}", **values)

    def row_of(self, prefix: str, field: str, value: object) -> str:
        """The prefix of the formset row whose ``field`` holds ``value`` (``"q-2"``)."""
        pattern = re.compile(rf"({re.escape(prefix)}-\d+)-{re.escape(field)}")
        for name, values in self.fields.items():
            found = pattern.fullmatch(name)
            if found and values == [str(value)]:
                return found.group(1)
        msg = f"no {prefix!r} row on the page has {field} = {value!r}"
        raise AssertionError(msg)


def _filled(page: StaffPage) -> dict[str, list[str]]:
    """What the page's form holds, without the token every request draws anew."""
    return {name: value for name, value in page.fields.items() if name != "csrfmiddlewaretoken"}


class BuilderPageCase(JourneyCase):
    """Staff at a builder page. ``writer`` is the contributor their saves are credited to."""

    #: The id of the page's form, for a page that gives it one.
    form_id: str | None = None
    #: Every table the page writes, many-to-many link tables included.
    tables: tuple[type[Model], ...] = ()
    #: The ones whose rows a save deletes and makes again, so a new id is no change.
    remade_tables: tuple[type[Model], ...] = ()

    def setUp(self) -> None:
        super().setUp()
        self.staff = self.make_staff("builder_writer")
        self.writer = self.link_contributor(self.staff, "Builder Writer")
        self.client.force_login(self.staff)

    @staticmethod
    def make_staff(username: str, *, superuser: bool = True) -> AccountDB:
        """A staff account, a superuser unless told otherwise, with no contributor linked."""
        return get_user_model().objects.create_user(
            username=username,
            password="pw",  # noqa: S106 - a throwaway password for a test account
            is_staff=True,
            is_superuser=superuser,
        )

    @staticmethod
    def link_contributor(account: AccountDB, name: str) -> ContentContributor:
        """Link ``account`` to a contributor, so its saves can be credited."""
        contributor = ContentContributorFactory(name=name)
        PlayerData.objects.create(account=account, contributor=contributor)
        return contributor

    def open(self, url: str) -> StaffPage:
        """Open a builder page. It links ``forms.css`` itself: Django links that only from its
        own change form, and without it every form row falls back to browser defaults (#3667)."""
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        page = StaffPage(url, response.content.decode(), self.form_id)
        self.assertIn(f'href="{static("admin/css/forms.css")}"', page.html)
        return page

    def submit(self, page: StaffPage, **pressed: str) -> _MonkeyPatchedWSGIResponse:
        """Post the page's form as filled in. ``pressed`` names a button that posts a value."""
        return self.client.post(page.url, {**page.fields, **pressed})

    def save(self, page: StaffPage, **pressed: str) -> StaffPage:
        """Save, and return the page the save lands on.

        The form writes the posted values onto the one shared copy of a row before they are
        stored, and that copy outlives the request. A page can therefore show a value the
        database never got. So the page is read twice: as the save left it, and again with
        every shared copy dropped, and both must show the same form. What a journey reads
        after a save also comes from the database. A plain Save may land on Django's own
        change page, which has no builder form to compare.
        """
        response = self.submit(page, **pressed)
        if response.status_code != 302:
            self.fail(f"the save was refused: {page_text(response.content.decode())}")
        saved = self.open(response.url)
        flush_cache()
        if saved.has_form:
            self.assertEqual(self._shown(response.url), _filled(saved))
        return saved

    def refuse(self, page: StaffPage, **pressed: str) -> StaffPage:
        """Save a form the page must turn down, and return the page it shows again."""
        response = self.submit(page, **pressed)
        self.assertEqual(response.status_code, 200, "the save went through")
        return StaffPage(page.url, response.content.decode(), self.form_id)

    def assert_refused(self, page: StaffPage, *messages: str, **pressed: str) -> None:
        """The page turns the save down in these words and nothing it was sent outlives it.

        Validating a form writes the posted values onto the one shared copy of the row every
        reader in the process has, so the database staying as it was is only half the rule:
        the page opened again, and the game, must read the stored values too.
        """
        before, shown = self.stored(self.tables), self._shown(page.url)

        refused = self.refuse(page, **pressed)

        for message in messages:
            self.assertIn(message, refused.text)
        self.assertEqual(self.stored(self.tables), before)
        self.assertEqual(self._shown(page.url), shown)

    def _shown(self, url: str) -> dict[str, list[str]]:
        return _filled(self.open(url))

    def stored(self, models: Iterable[type[Model]]) -> dict[str, list[dict[str, Any]]]:
        """Every row the database holds for ``models``, without the credit columns."""
        return {model.__name__: self._rows(model) for model in models}

    def _rows(self, model: type[Model]) -> list[dict[str, Any]]:
        remade = model in self.remade_tables
        left_out = (*_CREDIT, "id") if remade else _CREDIT
        rows = [
            {name: value for name, value in row.items() if name not in left_out}
            for row in model._base_manager.order_by("pk").values()  # noqa: SLF001
        ]
        return sorted(rows, key=str) if remade else rows


class SuperuserPageRules:
    """What every builder page keeps to. A page's class sets ``url`` and ``tables``."""

    url: str

    def edited_page(self) -> StaffPage:
        """The page open with one change in it that would save."""
        raise NotImplementedError

    def test_staff_who_are_not_superusers_can_neither_open_nor_save_the_page(self) -> None:
        page = self.edited_page()
        before = self.stored(self.tables)

        self.client.force_login(self.make_staff("ordinary_staff", superuser=False))

        self.assertEqual(self.client.get(page.url).status_code, 403)
        self.assertEqual(self.submit(page).status_code, 403)
        self.assertEqual(self.stored(self.tables), before)

    def test_saving_the_page_untouched_changes_nothing(self) -> None:
        """A field the save writes but the page never draws is cleared by every save (#5241)."""
        before = self.stored(self.tables)

        self.save(self.open(self.url))

        self.assertEqual(self.stored(self.tables), before)


class CreditedPageRules(SuperuserPageRules):
    """The contributor gate: rows are credited, so an account with no contributor saves none."""

    def test_an_account_with_no_contributor_is_told_to_link_one_and_saves_nothing(self) -> None:
        page = self.edited_page()
        before = self.stored(self.tables)
        self.client.force_login(self.make_staff("unlinked_staff"))

        opened = self.client.get(page.url).content.decode()
        refused = self.refuse(page)

        for told in (page_text(opened), refused.text):
            self.assertIn("Link a contributor first.", told)
        # It is not shown a form that it could not save.
        self.assertEqual([name for name in _filled(page) if f'name="{name}"' in opened], [])
        self.assertEqual(self.stored(self.tables), before)


class ReviewedPageRules(CreditedPageRules):
    """Mark reviewed, the rail's own form: it stamps the review and never the authorship."""

    review_url: str

    def reviewed_rows(self) -> list[QuerySet]:
        """Every row on the page that a review stamps."""
        raise NotImplementedError

    def test_mark_reviewed_credits_the_reviewer_and_leaves_the_writer_alone(self) -> None:
        before = self.stored(self.tables)
        self.assertIn(f'action="{self.review_url}"', self.open(self.url).html)
        self.assertEqual(self.client.get(self.review_url).status_code, 405)
        self.client.force_login(self.make_staff("unlinked_reviewer"))
        self.assertIn("Link a contributor before marking", self._mark_reviewed())
        self._assert_credit(reviewer=None)

        self.client.force_login(self.staff)

        self.assertIn("Marked reviewed.", self._mark_reviewed())
        self._assert_credit(reviewer=self.writer.pk)
        self.assertEqual(self.stored(self.tables), before)

    def _mark_reviewed(self) -> str:
        """Press Mark reviewed, and return what the page then says."""
        response = self.client.post(self.review_url, follow=True)
        self.assertRedirects(response, self.url)
        return page_text(response.content.decode())

    def _assert_credit(self, *, reviewer: int | None) -> None:
        for rows in self.reviewed_rows():
            credit = set(rows.values_list("reviewed_by", "written_by"))
            self.assertEqual(credit, {(reviewer, None)}, rows.model.__name__)
