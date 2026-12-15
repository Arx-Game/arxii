"""The OOC friends list (#1727): a trusted-RP-partner list, Block's positive twin.

Thin over ``world.scenes.friend_services``. A friendship binds the actor's character's tenure to
the friend's tenure and names the face that was shown when it was added (#5403), so each act
here names a face, and an act about a face the actor does not know yet is refused no
differently from one about a person who is not there.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from django.core.exceptions import ObjectDoesNotExist, ValidationError

from actions.base import Action
from actions.definitions.social_inputs import FaceRow, OwnFaceRow
from actions.errors import TARGET_INVALID_MESSAGE
from actions.inputs.kinds import Flag, InputKind, Record, Target
from actions.inputs.shapes import PersonSeen
from actions.prerequisites import (
    NO_ACTIVE_CHARACTER_MESSAGE,
    HasCharacterSheetPrerequisite,
    Prerequisite,
)
from actions.types import ActionResult, PersonInput, TargetType

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext
    from world.roster.models import RosterTenure
    from world.scenes.models import Friendship, Persona


def _tenure_of(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - a character, or the one a friend names
) -> RosterTenure | None:
    """The run of the character the player now holds, or None for none."""
    try:
        entry = character.sheet_data.roster_entry
    except (AttributeError, ObjectDoesNotExist):
        return None
    return entry.current_tenure if entry is not None else None


def _friendships_of(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> list[Friendship]:
    tenure = _tenure_of(actor)
    return [] if tenure is None else list(tenure.cached_friendships_made)


def _friend_face(row: Friendship) -> Persona:
    return row.friend_persona


# A friend she has listed, named by the face she added.
LISTED_FRIEND = OwnFaceRow(_friendships_of, _friend_face)


@dataclass
class AddFriendAction(Action):
    """Add an OOC friend from this character, or with the all switch from all of them."""

    key: str = "add_friend"
    name: str = "Add Friend"
    icon: str = "user-plus"
    category: str = "social"
    target_type: TargetType = TargetType.SINGLE
    # The friend is the face she named, worn now or not (#5403).
    persona_target_kwargs: ClassVar[frozenset[str]] = frozenset()

    inputs: ClassVar[dict[str, InputKind]] = {
        "target": Target(PersonSeen()),
        "all": Flag(),
    }

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from evennia_extensions.models import PlayerData  # noqa: PLC0415
        from world.scenes.friend_services import (  # noqa: PLC0415
            add_friend,
            add_friend_all_characters,
        )

        person: PersonInput = kwargs["target"]
        friend_tenure = _tenure_of(person.character)
        if friend_tenure is None:
            return ActionResult(success=False, message=TARGET_INVALID_MESSAGE)
        name = person.persona.name
        try:
            if kwargs.get("all"):
                player_data, _ = PlayerData.objects.get_or_create(account=actor.account)
                add_friend_all_characters(
                    player_data=player_data, friend_tenure=friend_tenure, face=person.persona
                )
                return ActionResult(
                    success=True, message=f"All your characters now count {name} as a friend."
                )
            friender_tenure = _tenure_of(actor)
            if friender_tenure is None:
                return ActionResult(success=False, message=NO_ACTIVE_CHARACTER_MESSAGE)
            add_friend(
                friender_tenure=friender_tenure, friend_tenure=friend_tenure, face=person.persona
            )
        except ValidationError as exc:
            return ActionResult(success=False, message=exc.messages[0])
        return ActionResult(
            success=True, message=f"You added {name} as a friend (from this character)."
        )


@dataclass
class RemoveFriendAction(Action):
    """Remove an OOC friend from THIS character (the other characters keep theirs)."""

    key: str = "remove_friend"
    name: str = "Remove Friend"
    icon: str = "user-minus"
    category: str = "social"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {"friend": Record(LISTED_FRIEND)}

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.scenes.friend_services import remove_friend  # noqa: PLC0415

        found: FaceRow = kwargs["friend"]
        friender_tenure = _tenure_of(actor)
        if friender_tenure is None:
            return ActionResult(success=False, message=NO_ACTIVE_CHARACTER_MESSAGE)
        remove_friend(
            friender_tenure=friender_tenure,
            friend_tenure=found.row.friend_tenure,
            face=found.persona,
        )
        return ActionResult(
            success=True,
            message=f"You removed {found.persona.name} as a friend (from this character).",
        )


@dataclass
class ListFriendsAction(Action):
    """List the friends of the actor's current character."""

    key: str = "list_friends"
    name: str = "Friends"
    icon: str = "list"
    category: str = "social"
    target_type: TargetType = TargetType.SELF

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        if _tenure_of(actor) is None:
            return ActionResult(success=False, message=NO_ACTIVE_CHARACTER_MESSAGE)
        names = [row.shown_name for row in _friendships_of(actor)]
        if not names:
            return ActionResult(success=True, message="This character has no friends listed.")
        return ActionResult(
            success=True, message="|wYour friends (this character):|n " + ", ".join(sorted(names))
        )
