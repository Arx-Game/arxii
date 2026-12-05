"""Who can see a like, a struggle or a goal (#5381, rulings 17 to 21, call 94).

A like, a struggle (``world.quirks.models.Quirk``) and a goal
(``world.goals.models.CharacterGoal``) are each an *entry* a player writes about their
own character. An entry is Private or Public. A private entry is the player's and
staff's, and carries a flag saying whether the character shares it with chosen others
(the sharing itself is #4113 and is not built). A public entry is a rumor or is well
known: a rumor is a ``Secret`` another character has to learn, and a well known entry
shows on the sheet to everyone.

This module is the one home of that rule, in neither ``quirks`` nor ``goals`` because
both use it and it carries the link to ``Secret``:

- ``VisibleEntry``: the abstract base both models take their four columns from, so the
  two cannot drift in shape.
- ``set_entry_visibility``: the one writer. It keeps the rumor's ``Secret`` in step.
- ``sync_rumor_secret``: rewrites the secret's text after the entry is edited.
- ``entries_shown_to_others``: the one read rule for a viewer who is neither the
  entry's player nor staff.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, TypedDict

from django.db import models, transaction
from django.db.models import ProtectedError, Q

from world.secrets.constants import (
    PLAYER_RUMOR_SEED_HEAT,
    EntryVisibility,
    PublicReach,
    SecretLevel,
    SecretProvenance,
)

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.scenes.models import Persona
    from world.secrets.models import Secret

VISIBILITY_KEY = "visibility"
IS_SHAREABLE_KEY = "is_shareable"
PUBLIC_REACH_KEY = "public_reach"
SECRET_LEVEL_KEY = "secret_level"  # noqa: S105 - a field name, not a credential
#: The keys a caller sends to say who can see an entry, on the API and in a draft.
VISIBILITY_KEYS: tuple[str, ...] = (
    VISIBILITY_KEY,
    IS_SHAREABLE_KEY,
    PUBLIC_REACH_KEY,
    SECRET_LEVEL_KEY,
)


class EntryVisibilityKeys(TypedDict):
    """Who can see an entry, as the API, the sheet and a draft spell it.

    ``visibility`` is an ``EntryVisibility`` value and ``public_reach`` a ``PublicReach``
    value (blank while private). ``secret_level`` is a ``SecretLevel`` value for a rumor
    and None for anything else.
    """

    visibility: str
    is_shareable: bool
    public_reach: str
    secret_level: int | None


class EntryVisibilityError(Exception):
    """A visibility choice the rules refuse.

    Always built by one of the class methods below, so ``user_message`` is text this
    module wrote and is safe for an API response (never ``str(exc)``).
    """

    def __init__(self, user_message: str) -> None:
        super().__init__(user_message)
        self.user_message = user_message

    @classmethod
    def unknown_visibility(cls) -> EntryVisibilityError:
        return cls("Visibility must be private or public.")

    @classmethod
    def shareable_not_a_flag(cls) -> EntryVisibilityError:
        return cls("Shareable must be true or false.")

    @classmethod
    def private_with_reach(cls) -> EntryVisibilityError:
        return cls("A private entry is neither a rumor nor well known.")

    @classmethod
    def public_without_reach(cls) -> EntryVisibilityError:
        return cls("A public entry is a rumor or well known.")

    @classmethod
    def unknown_level(cls) -> EntryVisibilityError:
        return cls("A rumor's level must be one of the four secret levels.")


class VisibleEntry(models.Model):
    """The four visibility columns of a like, a struggle or a goal (#5381).

    A concrete entry has a ``character`` foreign key to ``CharacterSheet`` and implements
    ``rumor_words``. The check constraint holds the three shapes an entry can take:
    private (no reach, no secret), well known (no secret) and rumor. ``rumor_secret`` is
    cleared by the database when its secret is deleted, so a rumor may be left with no
    secret; nobody but its player and staff can then see it until it is saved again.
    """

    visibility = models.CharField(
        max_length=10,
        choices=EntryVisibility.choices,
        default=EntryVisibility.PRIVATE,
        help_text="Private (the player and staff) or public.",
    )
    is_shareable = models.BooleanField(
        default=False,
        help_text=(
            "A private entry the character shares with chosen others. A flag only: the "
            "sharing itself is #4113."
        ),
    )
    public_reach = models.CharField(
        max_length=12,
        choices=PublicReach.choices,
        blank=True,
        default="",
        help_text="A public entry is a rumor or well known. Blank while private.",
    )
    rumor_secret = models.ForeignKey(
        "arxii.Secret",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="rumor_%(class)ss",
        help_text="The secret another character learns to see this rumor.",
    )

    class Meta:
        abstract = True
        constraints = [
            models.CheckConstraint(
                check=(
                    Q(
                        visibility=EntryVisibility.PRIVATE,
                        public_reach="",
                        rumor_secret__isnull=True,
                    )
                    | Q(
                        visibility=EntryVisibility.PUBLIC,
                        public_reach=PublicReach.WELL_KNOWN,
                        rumor_secret__isnull=True,
                        is_shareable=False,
                    )
                    | Q(
                        visibility=EntryVisibility.PUBLIC,
                        public_reach=PublicReach.RUMOR,
                        is_shareable=False,
                    )
                ),
                name="%(class)s_visibility_shape",
            ),
        ]

    def rumor_words(self) -> tuple[str, str]:
        """The entry's name and its description, as its rumor repeats them."""
        raise NotImplementedError

    @property
    def is_private(self) -> bool:
        return self.visibility != EntryVisibility.PUBLIC

    @property
    def is_rumor(self) -> bool:
        return self.visibility == EntryVisibility.PUBLIC and self.public_reach == PublicReach.RUMOR

    @property
    def is_well_known(self) -> bool:
        return (
            self.visibility == EntryVisibility.PUBLIC
            and self.public_reach == PublicReach.WELL_KNOWN
        )


@dataclass(frozen=True)
class VisibilityChoice:
    """Who a player says can see an entry. ``secret_level`` counts only for a rumor."""

    visibility: str = EntryVisibility.PRIVATE
    is_shareable: bool = False
    public_reach: str = ""
    secret_level: int = SecretLevel.UNCOMMON_KNOWLEDGE

    @property
    def is_rumor(self) -> bool:
        return self.visibility == EntryVisibility.PUBLIC and self.public_reach == PublicReach.RUMOR

    def as_draft_keys(self) -> EntryVisibilityKeys:
        """The choice as the four keys a draft stores and the sheet shows
        (JSON-serializable). ``secret_level`` is None for anything but a rumor."""
        return EntryVisibilityKeys(
            visibility=str(self.visibility),
            is_shareable=self.is_shareable,
            public_reach=str(self.public_reach),
            secret_level=int(self.secret_level) if self.is_rumor else None,
        )


PRIVATE_CHOICE = VisibilityChoice()


def clean_visibility_choice(data: Mapping[str, object]) -> VisibilityChoice:
    """The four visibility keys of ``data`` as one checked choice (#5381).

    Used by the API, by telnet, by a draft's save and by finalize, so all four refuse
    the same things. Absent keys mean a private entry that is not shared. A public entry
    names its reach. A rumor names one of the four secret levels, Uncommon Knowledge
    when it names none (owner ruling 2026-12-05). ``is_shareable`` belongs to a private
    entry and is dropped from a public one, as is the level from anything but a rumor.

    Raises:
        EntryVisibilityError: an unknown value, or a public entry with no reach.
    """
    visibility = data.get(VISIBILITY_KEY) or EntryVisibility.PRIVATE
    if visibility not in EntryVisibility.values:
        raise EntryVisibilityError.unknown_visibility()
    reach = data.get(PUBLIC_REACH_KEY) or ""
    shareable = data.get(IS_SHAREABLE_KEY) or False
    if not isinstance(shareable, bool):
        raise EntryVisibilityError.shareable_not_a_flag()

    if visibility == EntryVisibility.PRIVATE:
        if reach:
            raise EntryVisibilityError.private_with_reach()
        return VisibilityChoice(is_shareable=shareable)

    if reach not in PublicReach.values:
        raise EntryVisibilityError.public_without_reach()
    if reach == PublicReach.WELL_KNOWN:
        return VisibilityChoice(
            visibility=EntryVisibility.PUBLIC, public_reach=PublicReach.WELL_KNOWN
        )

    level = data.get(SECRET_LEVEL_KEY)
    if level is None:
        level = SecretLevel.UNCOMMON_KNOWLEDGE
    # ``bool`` is an ``int`` to Python; a level is a number.
    if not isinstance(level, int) or isinstance(level, bool) or level not in SecretLevel.values:
        raise EntryVisibilityError.unknown_level()
    return VisibilityChoice(
        visibility=EntryVisibility.PUBLIC,
        public_reach=PublicReach.RUMOR,
        secret_level=level,
    )


def has_visibility_keys(data: Mapping[str, object]) -> bool:
    """Whether ``data`` says anything about who can see the entry."""
    return any(key in data for key in VISIBILITY_KEYS)


def _live_rumor_secret(entry: VisibleEntry) -> Secret | None:
    """The entry's secret as the database holds it now, or None.

    Asked of the database and not of the cached relation: a secret deleted elsewhere
    clears the column, and the identity-mapped entry can still hold the old id.
    """
    from world.secrets.models import Secret  # noqa: PLC0415

    if entry.rumor_secret_id is None:
        return None
    return Secret.objects.filter(pk=entry.rumor_secret_id).first()


def rumor_levels(entries: Iterable[VisibleEntry]) -> dict[int, int]:
    """Each rumor secret's level, keyed by the secret's id, for a list of entries.

    One query for the whole list, and none when no entry is a rumor with a secret.
    """
    from world.secrets.models import Secret  # noqa: PLC0415

    secret_ids = {
        entry.rumor_secret_id
        for entry in entries
        if entry.is_rumor and entry.rumor_secret_id is not None
    }
    if not secret_ids:
        return {}
    return dict(Secret.objects.filter(pk__in=secret_ids).values_list("pk", "level"))


def visibility_keys_of(entry: VisibleEntry, levels: Mapping[int, int]) -> EntryVisibilityKeys:
    """The entry's visibility as the API sends it to its own player.

    ``levels`` is ``rumor_levels`` of the list the entry is in. ``secret_level`` is None
    for anything but a rumor that has its secret.
    """
    level = levels.get(entry.rumor_secret_id) if entry.is_rumor else None
    return EntryVisibilityKeys(
        visibility=entry.visibility,
        is_shareable=entry.is_shareable,
        public_reach=entry.public_reach,
        secret_level=level,
    )


def _author_persona(sheet: CharacterSheet) -> Persona | None:
    """The character's primary persona, who a rumor about them is attributed to."""
    from world.scenes.constants import PersonaType  # noqa: PLC0415

    return sheet.personas.filter(persona_type=PersonaType.PRIMARY).first()


def rumor_content(entry: VisibleEntry) -> str:
    """The text of the entry's rumor: who it is about, then the player's own words.

    Gossip repeats a secret's text alone ("You overhear a rumor: ..."), so the text
    names the character. The name is the primary persona's; the words are the entry's.
    """
    name, description = entry.rumor_words()
    sheet: CharacterSheet = entry.character
    persona = _author_persona(sheet)
    subject = persona.name if persona is not None else sheet.character.db_key
    return compose_rumor_content(subject, name, description)


def compose_rumor_content(subject: str, name: str, description: str) -> str:
    """A rumor's text from the character's name and the entry's words. The one place
    the words are put together, shared with the character creation waiting sheet."""
    text = f"{subject}: {name}"
    return f"{text}. {description}" if description else text


def _match_gossip_to_level(secret: Secret, sheet: CharacterSheet) -> None:
    """Only a level 1 rumor is gossiped (owner ruling 2026-12-05, as ``_seed_whispers``).

    A level 1 rumor nobody has heard yet is seeded at the character's current area, and
    climbs from there. A rumor moved above level 1 loses its gossip rows: gossip finds
    level 1 secrets only, and a row left behind would still read as public word.
    """
    from world.secrets.gossip import seed_gossip  # noqa: PLC0415
    from world.secrets.models import SecretGossip  # noqa: PLC0415

    if secret.level == SecretLevel.UNCOMMON_KNOWLEDGE:
        seed_gossip(secret, room=sheet.character.location, heat=PLAYER_RUMOR_SEED_HEAT)
        return
    for row in SecretGossip.objects.filter(secret=secret):
        row.delete()


def release_rumor_secret(secret: Secret) -> bool:
    """Delete a rumor's secret once its entry has let go of it; True when deleted.

    The secrets package has no general retirement, so this follows the one precedent,
    ``world.distinctions.services.clear_distinction_secret``: the secret goes only when
    nothing else stands on it. A held distinction relocated into it, a GM's truth under
    it, another character's leverage founded on it, or a clue that leads to it each keep
    the row, which then stays as a secret about the character with no entry attached.
    Deleting takes its knowledge rows and gossip rows with it.
    """
    if (
        secret.distinctions.exists()
        or secret.truths.exists()
        or secret.leverage.exists()
        or secret.clues.exists()
    ):
        return False
    try:
        with transaction.atomic():
            secret.delete()
    except ProtectedError:
        return False
    return True


def set_entry_visibility(entry: VisibleEntry, choice: VisibilityChoice) -> None:
    """Set who can see ``entry`` and keep its rumor's secret in step (#5381).

    The one writer of the four visibility columns. A rumor gets a ``Secret`` about the
    character at the level the player chose, with its gossip row when that is level 1; a
    rumor that already has one keeps it, so those who learned it still know it, and only
    its level and text follow. An entry made private or well known lets go of its secret
    (``release_rumor_secret``). Saves the entry.
    """
    from world.secrets.services import author_secret  # noqa: PLC0415

    sheet: CharacterSheet = entry.character
    with transaction.atomic():
        held = _live_rumor_secret(entry)
        secret: Secret | None = None
        if choice.is_rumor:
            content = rumor_content(entry)
            if held is None:
                secret = author_secret(
                    subject_sheet=sheet,
                    provenance=SecretProvenance.PERSONAL_ENTRY,
                    level=choice.secret_level,
                    content=content,
                    subject_aware=True,
                    author_persona=_author_persona(sheet),
                )
            else:
                secret = held
                if secret.level != choice.secret_level or secret.content != content:
                    secret.level = choice.secret_level
                    secret.content = content
                    secret.save(update_fields=["level", "content", "updated_date"])
            _match_gossip_to_level(secret, sheet)

        entry.visibility = choice.visibility
        entry.is_shareable = choice.is_shareable
        entry.public_reach = choice.public_reach
        entry.rumor_secret = secret
        entry.save()

        if held is not None and secret is None:
            release_rumor_secret(held)


def sync_rumor_secret(entry: VisibleEntry) -> None:
    """Rewrite the rumor's text after its entry was edited (call 94). No-op otherwise."""
    secret = _live_rumor_secret(entry) if entry.is_rumor else None
    if secret is None:
        return
    content = rumor_content(entry)
    if secret.content != content:
        secret.content = content
        secret.save(update_fields=["content", "updated_date"])


def retire_entry_secret(entry: VisibleEntry) -> None:
    """Let go of the entry's secret before the entry itself is deleted."""
    held = _live_rumor_secret(entry)
    if held is None:
        return
    entry.rumor_secret = None
    entry.save()
    release_rumor_secret(held)


def entries_shown_to_others[EntryT: VisibleEntry](
    entries: Iterable[EntryT], *, viewer_sheet: CharacterSheet | None
) -> list[EntryT]:
    """The entries a viewer who is neither their player nor staff may read (#5381).

    A well known entry is everyone's. A rumor is shown only to a viewer whose own
    character (``viewer_sheet``, the one the viewer is on) holds ``SecretKnowledge`` of
    its secret; a viewer on no character knows none. A private entry is never returned,
    shareable or not: sharing with chosen others is #4113. One query, and none when no
    entry is a rumor.
    """
    from world.secrets.models import SecretKnowledge  # noqa: PLC0415

    rows = list(entries)
    rumor_secret_ids = {
        row.rumor_secret_id for row in rows if row.is_rumor and row.rumor_secret_id is not None
    }
    known: set[int] = set()
    viewer_entry = viewer_sheet.roster_entry_or_none if viewer_sheet is not None else None
    if rumor_secret_ids and viewer_entry is not None:
        known = set(
            SecretKnowledge.objects.filter(
                roster_entry=viewer_entry, secret_id__in=rumor_secret_ids
            ).values_list("secret_id", flat=True)
        )
    return [
        row for row in rows if row.is_well_known or (row.is_rumor and row.rumor_secret_id in known)
    ]
