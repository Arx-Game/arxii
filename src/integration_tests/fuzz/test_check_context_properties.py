"""Fuzz: who is sent the check context of an interaction (#5381).

The maintainer's rules, from the issue (rulings 27 and 42, call 89 as extended on
2026-12-05) and its verified leak analysis:

    27. "Staff and the characters an entry is shared with see the tag on the interaction.
        Nobody else sees it, even when the entry is public."
    42. "Three kinds of viewer see that a reverie was spent: the player who spent it, a GM
        running a scene in the room where it was spent, and staff who are in the room or
        viewing the scene. Nobody else sees it."
    89. "A VERY_PRIVATE interaction is stored, so its record is kept, for the player alone
        (not staff)."

    The tag on an interaction: "The serializer sends the tag to the writer and to staff
    only. The room-wide live frame carries none."

Sharing an entry with chosen others is #4113 and is not built, so nobody else is ever
shown a tag here. The oracle below is written from those sentences, never read back from
the code, and every payload is the row the scene feed serializes for that reader and the
frame the room is pushed.
"""

from __future__ import annotations

from dataclasses import dataclass
import json

from hypothesis import given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase
from rest_framework.test import APIRequestFactory

from evennia_extensions.factories import AccountFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.test_helpers import make_check_result
from world.goals.factories import CharacterGoalFactory
from world.quirks.check_context import open_check_context, settle_check_context, tag_interaction
from world.quirks.constants import QuirkKind
from world.quirks.factories import QuirkFactory
from world.quirks.models import ReveriePool
from world.quirks.types import CheckContext
from world.scenes.constants import InteractionVisibility
from world.scenes.factories import (
    InteractionFactory,
    PersonaFactory,
    SceneFactory,
    SceneGMParticipationFactory,
)
from world.scenes.interaction_serializers import InteractionListSerializer
from world.scenes.interaction_services import _feed_fields_payload
from world.secrets.constants import EntryVisibility, PublicReach
from world.secrets.entry_visibility import VisibilityChoice, set_entry_visibility

GOAL_TITLE = "goaltitlezq7"
QUIRK_NAME = "quirknamezq7"

WELL_KNOWN = VisibilityChoice(
    visibility=EntryVisibility.PUBLIC, public_reach=PublicReach.WELL_KNOWN
)

PLAYER, OTHER_PLAYER, SCENE_GM, STAFF = "player", "other player", "scene gm", "staff"


@dataclass(frozen=True)
class Drawn:
    """One interaction's check context as a player might have made it."""

    with_goal: bool
    quirk_kind: str | None
    rolled: bool
    spend_reverie: bool
    holds_a_reverie: bool
    success_level: int
    very_private: bool
    entries_well_known: bool


drawn = st.builds(
    Drawn,
    with_goal=st.booleans(),
    quirk_kind=st.sampled_from([None, QuirkKind.LIKE, QuirkKind.STRUGGLE]),
    rolled=st.booleans(),
    spend_reverie=st.booleans(),
    holds_a_reverie=st.booleans(),
    success_level=st.integers(-2, 4),
    very_private=st.booleans(),
    entries_well_known=st.booleans(),
)


def _reverie_was_spent(case: Drawn) -> bool:
    """A reverie is spent on a roll, when one was asked for and one was held."""
    return case.rolled and case.spend_reverie and case.holds_a_reverie


def _may_read_tags(reader: str, case: Drawn) -> bool:
    if reader == PLAYER:
        return True
    return reader == STAFF and not case.very_private


def _may_read_reverie(reader: str, case: Drawn) -> bool:
    if reader == PLAYER:
        return True
    return reader in (STAFF, SCENE_GM) and not case.very_private


class NoOtherPlayerIsSentATag(HypothesisTestCase):
    def _row_for(self, interaction, account, sheets, *, staff: bool) -> dict:
        request = APIRequestFactory().get("/")
        request.user = account
        context = {
            "request": request,
            "character_sheet_ids": {sheet.pk for sheet in sheets},
            "viewer_sheet_ids": {sheet.pk for sheet in sheets},
            "viewer_sheet": sheets[0] if sheets else None,
            "roster_entry_ids": set(),
            "persona_ids": set(),
            "is_staff": staff,
        }
        return dict(InteractionListSerializer(interaction, context=context).data)

    @settings(max_examples=60, deadline=None)
    @given(case=drawn)
    def test_each_reader_is_sent_what_the_rules_allow_and_nothing_more(self, case: Drawn) -> None:
        sheet = CharacterSheetFactory()
        persona = PersonaFactory(character_sheet=sheet)
        goal = (
            CharacterGoalFactory(character=sheet, title=GOAL_TITLE, points=5)
            if case.with_goal
            else None
        )
        quirk = (
            QuirkFactory(character=sheet, kind=case.quirk_kind, name=QUIRK_NAME)
            if case.quirk_kind is not None
            else None
        )
        if case.entries_well_known:
            # A public entry's tag is no more public than a private one's (ruling 27).
            for entry in (goal, quirk):
                if entry is not None:
                    set_entry_visibility(entry, WELL_KNOWN)
        if case.holds_a_reverie:
            ReveriePool.objects.update_or_create(character=sheet, defaults={"held": 1})

        scene = SceneFactory()
        gm_account = AccountFactory()
        SceneGMParticipationFactory(scene=scene, account=gm_account)
        interaction = InteractionFactory(
            persona=persona,
            scene=scene,
            visibility=(
                InteractionVisibility.VERY_PRIVATE
                if case.very_private
                else InteractionVisibility.DEFAULT
            ),
        )
        context = CheckContext(goal=goal, quirk=quirk, spend_reverie=case.spend_reverie)
        if case.rolled:
            if not context.is_empty:
                settle_check_context(
                    open_check_context(sheet, context, check_type=None),
                    make_check_result(case.success_level),
                    interaction=interaction,
                )
        else:
            tag_interaction(sheet, context, interaction)

        tagged = goal is not None or quirk is not None
        other = CharacterSheetFactory()
        readers = {
            PLAYER: (AccountFactory(), [sheet], False),
            OTHER_PLAYER: (AccountFactory(), [other], False),
            SCENE_GM: (gm_account, [], False),
            STAFF: (AccountFactory(is_staff=True), [], True),
        }
        for reader, (account, sheets, staff) in readers.items():
            row = self._row_for(interaction, account, sheets, staff=staff)
            sent = json.dumps(row, default=str)
            payload = row["check_context"]

            reads_tags = tagged and _may_read_tags(reader, case)
            reads_reverie = _reverie_was_spent(case) and _may_read_reverie(reader, case)

            # The names of the entries are nowhere in a row their reader may not have.
            assert (GOAL_TITLE in sent) == (reads_tags and goal is not None), (reader, case)
            assert (QUIRK_NAME in sent) == (reads_tags and quirk is not None), (reader, case)
            if not reads_tags and not reads_reverie:
                # Nothing at all: a payload's presence would say "this was tagged".
                assert payload is None, (reader, case, payload)
                continue
            assert payload is not None, (reader, case)
            assert bool(payload["tags"]) == reads_tags, (reader, case, payload)
            assert payload["reverie_spent"] == reads_reverie, (reader, case, payload)
            # Only the player is handed the record to annotate.
            assert (payload["tagged_check_id"] is not None) == (reader == PLAYER)

        # The frame pushed to everyone in the room carries none of it.
        frame = json.dumps(
            _feed_fields_payload(interaction, scene_id=scene.pk, scene=scene), default=str
        )
        assert GOAL_TITLE not in frame
        assert QUIRK_NAME not in frame
        assert "check_context" not in frame
        assert "reverie" not in frame
