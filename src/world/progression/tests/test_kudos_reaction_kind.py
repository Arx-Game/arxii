"""Kudos as a reaction-window kind (#911)."""

from django.core.exceptions import ValidationError
from django.test import TestCase, tag

from evennia_extensions.factories import AccountFactory, CharacterFactory
from world.magic.services.gain import account_for_sheet
from world.progression.models import KudosPointsData, KudosTransaction
from world.progression.reaction_kinds import KUDOS_KIND, POSE_KUDOS_CATEGORY
from world.roster.factories import PlayerDataFactory, RosterEntryFactory, RosterTenureFactory
from world.scenes.constants import ReactionWindowKind, ScenePrivacyMode
from world.scenes.factories import (
    InteractionFactory,
    SceneFactory,
    SceneParticipationFactory,
)
from world.scenes.reaction_services import (
    get_reaction_kind,
    react_to_interaction,
)


def make_participant(scene, *, played=True):
    """A persona participating in ``scene``, played through a roster tenure.

    Nobody is logged in as the character (``db_account`` stays None), which is how
    Evennia leaves a character between sessions. ``played=False`` leaves the roster
    entry with no tenure, as a story NPC has none.
    """
    account = AccountFactory()
    character = CharacterFactory()
    roster_entry = RosterEntryFactory(character_sheet__character=character)
    if played:
        player_data = PlayerDataFactory(account=account)
        RosterTenureFactory(player_data=player_data, roster_entry=roster_entry)
    SceneParticipationFactory(scene=scene, account=account)
    return roster_entry.character_sheet.primary_persona


class KudosReactionKindTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.scene = SceneFactory(privacy_mode=ScenePrivacyMode.PUBLIC)
        cls.writer = make_participant(cls.scene)
        cls.reactor = make_participant(cls.scene)
        cls.interaction = InteractionFactory(persona=cls.writer, scene=cls.scene)

    def test_kind_is_registered_and_lazy(self) -> None:
        config = get_reaction_kind(ReactionWindowKind.KUDOS)
        assert config is KUDOS_KIND
        assert config.lazy_open is True
        assert config.public is True

    @tag("regression")
    def test_kudos_reaction_awards_to_poser_account_anonymously(self) -> None:
        """Regression for #5288. The poser's account comes from the roster tenure, so a
        poser nobody is logged in as (``db_account`` None) still receives the kudos."""
        assert self.writer.character_sheet.character.db_account is None
        poser_account = account_for_sheet(self.writer.character_sheet)

        reaction = react_to_interaction(
            interaction=self.interaction,
            kind=ReactionWindowKind.KUDOS,
            reactor_persona=self.reactor,
            choice="kudos",
        )

        assert reaction.window.kind == ReactionWindowKind.KUDOS
        points = KudosPointsData.objects.get(account=poser_account)
        assert points.total_earned == 1
        txn = KudosTransaction.objects.get(account=poser_account)
        assert txn.source_category.name == POSE_KUDOS_CATEGORY
        # ADR-0033: the reactor's account must never be attributed on a pose-kudos
        # transaction — that would leak the IC↔OOC identity link to the poser.
        assert txn.awarded_by is None

    def test_lazy_open_is_idempotent_across_reactors(self) -> None:
        second_reactor = make_participant(self.scene)

        first = react_to_interaction(
            interaction=self.interaction,
            kind=ReactionWindowKind.KUDOS,
            reactor_persona=self.reactor,
            choice="kudos",
        )
        second = react_to_interaction(
            interaction=self.interaction,
            kind=ReactionWindowKind.KUDOS,
            reactor_persona=second_reactor,
            choice="kudos",
        )

        assert first.window_id == second.window_id
        poser_account = account_for_sheet(self.writer.character_sheet)
        assert KudosPointsData.objects.get(account=poser_account).total_earned == 2

    def test_duplicate_kudos_from_same_reactor_rejected(self) -> None:
        react_to_interaction(
            interaction=self.interaction,
            kind=ReactionWindowKind.KUDOS,
            reactor_persona=self.reactor,
            choice="kudos",
        )
        with self.assertRaises(ValidationError):
            react_to_interaction(
                interaction=self.interaction,
                kind=ReactionWindowKind.KUDOS,
                reactor_persona=self.reactor,
                choice="kudos",
            )

    def test_poser_without_account_rejected_and_rolls_back(self) -> None:
        accountless_writer = make_participant(self.scene, played=False)
        interaction = InteractionFactory(persona=accountless_writer, scene=self.scene)

        with self.assertRaises(ValidationError):
            react_to_interaction(
                interaction=interaction,
                kind=ReactionWindowKind.KUDOS,
                reactor_persona=self.reactor,
                choice="kudos",
            )
        assert not KudosTransaction.objects.exists()

    def test_entrance_kind_cannot_lazy_open(self) -> None:
        with self.assertRaises(ValidationError):
            react_to_interaction(
                interaction=self.interaction,
                kind=ReactionWindowKind.ENTRANCE,
                reactor_persona=self.reactor,
                choice="anything",
            )
