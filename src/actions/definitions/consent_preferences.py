"""Consent preference management actions (#1487)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Any, ClassVar

from django.core.exceptions import ObjectDoesNotExist
from django.db.models import Model

from actions.base import Action
from actions.inputs.kinds import Choice, InputKind, Record, Target
from actions.inputs.shapes import FaceScope, KnownFace, Shape, best_named
from actions.kwarg_parsing import id_kwarg
from actions.types import ActionResult, PersonInput, TargetType
from world.consent.models import SocialConsentCategory

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext


_MSG_NO_IDENTITY = "You have no character identity to manage consent for."
_MSG_NOT_YOUR_TENURE = "You can only manage consent for your own characters."
_MSG_NO_TENURE = "You have no active character tenure."
_MSG_OWNER_INACTIVE = "Your character is not currently active."
_MSG_ALLOWED_INACTIVE = "That character is not currently active."
_MSG_ADD_NOT_FOUND = "That character cannot be whitelisted."
_MSG_REMOVE_NOT_FOUND = "That character is not on the list."
_MSG_BLACKLIST_ADD_NOT_FOUND = "That character cannot be blacklisted."
_MSG_BLACKLIST_REMOVE_NOT_FOUND = "That character is not on the blacklist."

_MODE_DEFAULT = "default"
# The field prefix of a whitelist row (a blacklist row's is "blocked").
_ALLOWED_SIDE = "allowed"

# Player-facing tokens for the internal ConsentMode values (accepted on input and shown
# on output). EVERYONE is the default and shown verbatim.
_MODE_DISPLAY: dict[str, str] = {
    "allowlist": "whitelist",
    "all_but_blacklist": "all-but-blacklist",
    "friends_whitelist": "friends",
}


def _display_mode(mode: str | None) -> str | None:
    """Map internal consent-mode values to player-facing vocabulary."""
    if mode is None:
        return None
    return _MODE_DISPLAY.get(mode, mode)


class ConsentModeWord(StrEnum):
    """What a player types for a category's mode, and what the web sends: the player-facing
    words and the stored values name the same modes."""

    EVERYONE = "everyone"
    ASK = "ask"
    ALLOWLIST = "allowlist"
    WHITELIST = "whitelist"
    ALL_BUT_BLACKLIST = "all_but_blacklist"
    BLACKLIST = "blacklist"
    FRIENDS_WHITELIST = "friends_whitelist"
    FRIENDS = "friends"
    RIVALS = "rivals"
    DEFAULT = "default"


# The player-facing word for a mode, as the stored value.
_STORED_MODE: dict[str, str] = {
    ConsentModeWord.WHITELIST: "allowlist",
    ConsentModeWord.BLACKLIST: "all_but_blacklist",
    ConsentModeWord.FRIENDS: "friends_whitelist",
}


@dataclass(frozen=True)
class ConsentCategory(Shape):
    """A social-consent category, by its key or its name. The value is the row; the web sends
    the key as ``<name>_key``."""

    web_suffixes: ClassVar[tuple[str, ...]] = ("key",)

    @staticmethod
    def _all() -> list[SocialConsentCategory]:
        return list(SocialConsentCategory.objects.all())

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        return isinstance(value, SocialConsentCategory) and value.pk is not None

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        return best_named(text, self._all(), lambda each: [each.key, each.name])

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        return self._all()

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        return SocialConsentCategory.objects.filter(key=str(raw_id)).first()


def _active_tenure(actor: ObjectDB) -> Any:
    """The actor's own open tenure, or None."""
    from world.roster.models import RosterTenure  # noqa: PLC0415

    sheet = actor.character_sheet
    if sheet is None:
        return None
    return RosterTenure.objects.filter(
        roster_entry__character_sheet=sheet, end_date__isnull=True
    ).first()


@dataclass(frozen=True)
class ListedEntry(Shape):
    """A row of the actor's own whitelist or blacklist, by the name of the face listed in it
    (``rows_with_face_named``, so a face that is gone can still be taken off). It reads the
    category: the rows are that category's. The web sends the row's number as ``<name>_id``."""

    blacklist: bool = False

    @property
    def reads(self) -> tuple[str, ...]:
        return ("category",)

    def _rows(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any]:
        tenure = _active_tenure(actor)
        category = bound.get("category")
        if tenure is None or category is None:
            return []
        rows = (
            tenure.cached_consent_blacklist if self.blacklist else tenure.cached_consent_whitelist
        )
        return [row for row in rows if row.category_id == category.pk]

    def _face(self, row: Any) -> Any:
        return row.blocked_persona if self.blacklist else row.allowed_persona

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        return isinstance(value, Model) and any(
            row.pk == value.pk for row in self._rows(actor, bound)
        )

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        from world.scenes.known_faces import rows_with_face_named  # noqa: PLC0415

        return rows_with_face_named(self._rows(actor, bound), text, face=self._face)

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        return self._rows(actor, bound)

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        row_id = id_kwarg(raw_id)
        tenure = _active_tenure(actor)
        if tenure is None:
            return None
        rows = [*tenure.cached_consent_blacklist, *tenure.cached_consent_whitelist]
        return next((row for row in rows if row.pk == row_id), None)


def _listed_as(tenure: Any, face: Any) -> str:
    """The listed face as the list shows it (#5403): the roster label for a character's own
    face, else the face's name."""
    if face.pk == tenure.roster_entry.character_sheet.primary_persona.pk:
        return str(tenure)
    return face.name


def _resolve_owner_tenure(actor: ObjectDB, tenure_id: int | None):
    sheet = actor.character_sheet
    if sheet is None:
        return None, _MSG_NO_IDENTITY
    if tenure_id is None:
        # Typed on telnet: her own open tenure. The web names the tenure it means.
        tenure = _active_tenure(actor)
        return (tenure, "") if tenure is not None else (None, _MSG_NO_TENURE)
    try:
        actor_player = actor.account.player_data
    except (AttributeError, ObjectDoesNotExist):
        return None, _MSG_NO_IDENTITY
    from world.roster.models import RosterTenure  # noqa: PLC0415

    try:
        tenure = RosterTenure.objects.select_related("player_data").get(pk=tenure_id)
    except RosterTenure.DoesNotExist:
        return None, _MSG_NOT_YOUR_TENURE
    if tenure.player_data_id != actor_player.pk:
        return None, _MSG_NOT_YOUR_TENURE
    return tenure, ""


def _resolve_owner_and_category(actor: ObjectDB, kwargs: dict[str, Any]):
    """The owner tenure and category of a list op, as ``(tenure, category, error)``."""
    tenure, err = _resolve_owner_tenure(actor, kwargs.get("tenure_id"))
    if tenure is None:
        return None, None, ActionResult(success=False, message=err)
    if tenure.end_date is not None:
        return None, None, ActionResult(success=False, message=_MSG_OWNER_INACTIVE)
    return tenure, kwargs["category"], None


def _named_face(kwargs: dict[str, Any]):
    """The face a list op names, as ``(tenure, face)``; ``(None, None)`` for nobody.

    ``persona_id`` is a face the actor was shown; the tenure is the run of the player behind
    it. ``allowed_tenure_id`` is a pick from the public roster and names that character's own
    face.
    """
    from world.roster.models import RosterTenure  # noqa: PLC0415
    from world.scenes.known_faces import known_persona  # noqa: PLC0415
    from world.scenes.real_person import player_tenure_behind  # noqa: PLC0415

    named = kwargs.get("persona")
    if isinstance(named, PersonInput):
        tenure = player_tenure_behind(named.persona)
        return (tenure, named.persona) if tenure is not None else (None, None)
    if kwargs.get("persona_id") is not None:
        face = known_persona(kwargs["persona_id"])
        tenure = player_tenure_behind(face)
        return (tenure, face) if tenure is not None else (None, None)
    try:
        tenure = RosterTenure.objects.get(pk=kwargs.get("allowed_tenure_id"))
    except RosterTenure.DoesNotExist:
        return None, None
    return tenure, tenure.roster_entry.character_sheet.primary_persona


def _resolve_consent_targets(
    actor: ObjectDB,
    kwargs: dict[str, Any],
    *,
    require_allowed_active: bool,
    not_found_message: str,
):
    """Resolve the owner tenure, category, and listed face for a whitelist/blacklist add.

    Returns ``(targets, error)``: on success ``targets`` is
    ``(tenure, category, other_tenure, face)`` and ``error`` is ``None``; on failure
    ``targets`` is ``None`` and ``error`` is a failing ``ActionResult`` the caller returns
    verbatim.
    """
    tenure, category, error = _resolve_owner_and_category(actor, kwargs)
    if error is not None:
        return None, error
    other_tenure, face = _named_face(kwargs)
    if other_tenure is None:
        return None, ActionResult(success=False, message=not_found_message)
    if require_allowed_active and other_tenure.end_date is not None:
        return None, ActionResult(success=False, message=_MSG_ALLOWED_INACTIVE)
    return (tenure, category, other_tenure, face), None


def _remove_listed_face(
    actor: ObjectDB, kwargs: dict[str, Any], *, side: str, not_found_message: str
) -> ActionResult:
    """Take a face off one of the actor's own consent lists (#5403).

    The row is picked from the list itself, by ``entry_id`` or by the face or tenure named, so
    a face that is gone or no longer worn can still be removed. ``side`` is the row's field
    prefix (``allowed`` or ``blocked``).
    """
    list_name = "whitelist" if side == _ALLOWED_SIDE else "blacklist"
    rows_attr = f"cached_consent_{list_name}"
    tenure, category, error = _resolve_owner_and_category(actor, kwargs)
    if error is not None:
        return error
    rows = [row for row in getattr(tenure, rows_attr) if row.category_id == category.pk]
    entry = kwargs.get("entry")
    named = kwargs.get("persona")
    if entry is not None:
        rows = [row for row in rows if row.pk == entry.pk]
    elif isinstance(named, PersonInput):
        rows = [row for row in rows if getattr(row, f"{side}_persona_id") == named.persona.pk]
    else:
        other_tenure, face = _named_face(kwargs)
        rows = [
            row
            for row in rows
            if other_tenure is not None
            and getattr(row, f"{side}_tenure_id") == other_tenure.pk
            and getattr(row, f"{side}_persona_id") == face.pk
        ]
    if not rows:
        return ActionResult(success=False, message=not_found_message)
    name = rows[0].shown_as(str(getattr(rows[0], f"{side}_tenure")))
    for row in rows:
        row.delete()
    return ActionResult(success=True, message=f"{name} removed from {category.name} {list_name}.")


@dataclass
class SetSocialConsentPreferenceAction(Action):
    """Toggle the master social-consent opt-out switch for a tenure."""

    key: str = "set_social_consent_preference"
    name: str = "Set Social Consent Preference"
    icon: str = "shield"
    category: str = "consent"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.consent.services import set_social_consent_preference  # noqa: PLC0415

        tenure, err = _resolve_owner_tenure(actor, kwargs.get("tenure_id"))
        if tenure is None:
            return ActionResult(success=False, message=err)
        allow = kwargs.get("allow_social_actions")
        if not isinstance(allow, bool):
            return ActionResult(
                success=False,
                message="allow_social_actions must be a boolean.",
            )
        set_social_consent_preference(tenure, allow)
        state = "allowed" if allow else "blocked"
        return ActionResult(success=True, message=f"Social actions are now {state}.")


@dataclass
class AllowSocialActionsAction(SetSocialConsentPreferenceAction):
    """Allow social actions toward the actor's own character: ``consent on``."""

    key: str = "allow_social_actions"
    name: str = "Allow Social Actions"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        return super().execute(actor, context, **{**kwargs, "allow_social_actions": True})


@dataclass
class BlockSocialActionsAction(SetSocialConsentPreferenceAction):
    """Block social actions toward the actor's own character: ``consent off``."""

    key: str = "block_social_actions"
    name: str = "Block Social Actions"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        return super().execute(actor, context, **{**kwargs, "allow_social_actions": False})


@dataclass
class SetSocialConsentCategoryRuleAction(Action):
    """Set or clear a per-category consent mode."""

    # The category by its key or name (the web sends ``category_key``) and the mode, as the
    # words a player types or the stored values the web sends.
    inputs: ClassVar[dict[str, InputKind]] = {
        "category": Record(ConsentCategory()),
        "mode": Choice(ConsentModeWord),
    }

    key: str = "set_social_consent_category_rule"
    name: str = "Set Consent Category Rule"
    icon: str = "shield"
    category: str = "consent"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.consent.services import (  # noqa: PLC0415
            ModeNotOfferedError,
            effective_consent_mode,
            remove_social_consent_category_rule,
            set_social_consent_category_rule,
        )

        tenure, err = _resolve_owner_tenure(actor, kwargs.get("tenure_id"))
        if tenure is None:
            return ActionResult(success=False, message=err)
        category = kwargs["category"]
        mode = _STORED_MODE.get(kwargs["mode"], str(kwargs["mode"]))
        try:
            preference = tenure.social_consent_preference
        except ObjectDoesNotExist:
            from world.consent.services import set_social_consent_preference  # noqa: PLC0415

            preference = set_social_consent_preference(tenure, True)
        if mode == _MODE_DEFAULT or mode is None:
            remove_social_consent_category_rule(preference, category)
            now = _display_mode(effective_consent_mode(preference, category))
            return ActionResult(
                success=True,
                message=f"{category.name} reverted to default ({now}).",
            )
        try:
            set_social_consent_category_rule(preference, category, mode)
        except ModeNotOfferedError as exc:
            return ActionResult(success=False, message=exc.user_message)
        except ValueError as exc:
            return ActionResult(success=False, message=str(exc))
        return ActionResult(
            success=True,
            message=f"{category.name} set to {_display_mode(mode)}.",
        )


@dataclass
class AddSocialConsentWhitelistAction(Action):
    """Allow a character to target the owner in a restricted category."""

    key: str = "add_social_consent_whitelist"
    name: str = "Add Consent Whitelist Entry"
    icon: str = "shield"
    category: str = "consent"
    target_type: TargetType = TargetType.SELF

    # The face listed, by name (the web sends ``persona_id``, or ``allowed_tenure_id`` for a
    # pick from the roster) and the category (the web sends ``category_key``).
    inputs: ClassVar[dict[str, InputKind]] = {
        "category": Record(ConsentCategory()),
        "persona": Target(KnownFace(FaceScope.RECORD), optional=True, kwarg_for_web="persona_id"),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.consent.services import (  # noqa: PLC0415
            add_social_consent_whitelist,
            set_social_consent_preference,
        )

        targets, error = _resolve_consent_targets(
            actor,
            kwargs,
            require_allowed_active=True,
            not_found_message=_MSG_ADD_NOT_FOUND,
        )
        if error is not None:
            return error
        tenure, category, allowed_tenure, face = targets
        preference = tenure.social_consent_preference_or_none
        if preference is None:
            set_social_consent_preference(tenure, True)
        add_social_consent_whitelist(tenure, allowed_tenure, category, face=face)
        return ActionResult(
            success=True,
            message=(
                f"{_listed_as(allowed_tenure, face)} may target you with {category.name} actions."
            ),
        )


@dataclass
class RemoveSocialConsentWhitelistAction(Action):
    """Remove a character from a category whitelist."""

    key: str = "remove_social_consent_whitelist"
    name: str = "Remove Consent Whitelist Entry"
    icon: str = "shield"
    category: str = "consent"
    target_type: TargetType = TargetType.SELF

    # The row on her own list, by the name of the face in it (the web sends ``entry_id``, or
    # ``persona_id``), in the category (the web sends ``category_key``).
    inputs: ClassVar[dict[str, InputKind]] = {
        "category": Record(ConsentCategory()),
        "entry": Record(ListedEntry(blacklist=False), optional=True),
        "persona": Target(KnownFace(FaceScope.RECORD), optional=True, kwarg_for_web="persona_id"),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        return _remove_listed_face(
            actor, kwargs, side="allowed", not_found_message=_MSG_REMOVE_NOT_FOUND
        )


@dataclass
class AddSocialConsentBlacklistAction(Action):
    """Bar a character from antagonizing the owner in a category (#1698)."""

    key: str = "add_social_consent_blacklist"
    name: str = "Add Consent Blacklist Entry"
    icon: str = "shield"
    category: str = "consent"
    target_type: TargetType = TargetType.SELF

    # The face listed, by name (the web sends ``persona_id``, or ``allowed_tenure_id`` for a
    # pick from the roster) and the category (the web sends ``category_key``).
    inputs: ClassVar[dict[str, InputKind]] = {
        "category": Record(ConsentCategory()),
        "persona": Target(KnownFace(FaceScope.RECORD), optional=True, kwarg_for_web="persona_id"),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.consent.services import (  # noqa: PLC0415
            add_social_consent_blacklist,
            set_social_consent_preference,
        )

        targets, error = _resolve_consent_targets(
            actor,
            kwargs,
            require_allowed_active=False,
            not_found_message=_MSG_BLACKLIST_ADD_NOT_FOUND,
        )
        if error is not None:
            return error
        tenure, category, blocked_tenure, face = targets
        preference = tenure.social_consent_preference_or_none
        if preference is None:
            set_social_consent_preference(tenure, True)
        add_social_consent_blacklist(tenure, blocked_tenure, category, face=face)
        return ActionResult(
            success=True,
            message=(
                f"{_listed_as(blocked_tenure, face)} may no longer target you with "
                f"{category.name} actions."
            ),
        )


@dataclass
class RemoveSocialConsentBlacklistAction(Action):
    """Remove a character from a category antagonism blacklist (#1698)."""

    key: str = "remove_social_consent_blacklist"
    name: str = "Remove Consent Blacklist Entry"
    icon: str = "shield"
    category: str = "consent"
    target_type: TargetType = TargetType.SELF

    # The row on her own list, by the name of the face in it (the web sends ``entry_id``, or
    # ``persona_id``), in the category (the web sends ``category_key``).
    inputs: ClassVar[dict[str, InputKind]] = {
        "category": Record(ConsentCategory()),
        "entry": Record(ListedEntry(blacklist=True), optional=True),
        "persona": Target(KnownFace(FaceScope.RECORD), optional=True, kwarg_for_web="persona_id"),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        return _remove_listed_face(
            actor, kwargs, side="blocked", not_found_message=_MSG_BLACKLIST_REMOVE_NOT_FOUND
        )


_MODE_SHOWN: dict[str, str] = {
    "allowlist": "whitelist",
    "all_but_blacklist": "blacklist",
    "friends_whitelist": "friends",
    "rivals": "rivals",
}


def _list_section(
    lines: list[str],
    entries: Any,
    category: Any,
    *,
    label: str,
    tenure_attr: str,
) -> None:
    """Append a whitelist or blacklist section, scoped to one category when one is named."""
    if category is not None:
        filtered = [entry for entry in entries if entry.category_id == category.pk]
        if filtered:
            lines.append(f"  |w{label} for {category.name}:|n")
            lines.extend(
                f"    {entry.shown_as(str(getattr(entry, tenure_attr)))}" for entry in filtered
            )
        else:
            lines.append(f"  No {label.lower()} entries for {category.name}.")
    elif entries:
        lines.append(f"  |w{label} entries:|n")
        lines.extend(
            f"    {entry.shown_as(str(getattr(entry, tenure_attr)))} - {entry.category.name}"
            for entry in entries
        )
    else:
        lines.append(f"  No {label.lower()} entries.")


@dataclass
class ShowSocialConsentAction(Action):
    """The actor's social-consent settings: the master switch, the category rules and the
    lists, scoped to one category when one is named (``consent``, ``consent whitelist list``)."""

    key: str = "show_social_consent"
    name: str = "Consent Settings"
    icon: str = "shield"
    category: str = "consent"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "category": Record(ConsentCategory(), optional=True),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.consent.services import get_social_consent_summary  # noqa: PLC0415

        tenure, err = _resolve_owner_tenure(actor, None)
        if tenure is None:
            return ActionResult(success=False, message=err)
        summary = get_social_consent_summary(tenure)
        lines: list[str] = ["|wConsent settings:|n"]
        pref = summary["preference"]
        master = "allowed" if pref is None or pref.allow_social_actions else "blocked"
        lines.append(f"  Social actions: {master}")
        rules = summary["rules"]
        if rules:
            lines.append("  |wCategory rules:|n")
            lines.extend(
                f"    {rule.category.name}: {_MODE_SHOWN.get(rule.mode, rule.mode)}"
                for rule in rules
            )
        else:
            lines.append("  No per-category rules set (all categories use the global preference).")
        category = kwargs.get("category")
        _list_section(
            lines, summary["whitelist"], category, label="Whitelist", tenure_attr="allowed_tenure"
        )
        _list_section(
            lines, summary["blacklist"], category, label="Blacklist", tenure_attr="blocked_tenure"
        )
        return ActionResult(success=True, message="\n".join(lines))


@dataclass
class ShowConsentModesAction(Action):
    """What each consent mode means, before a player chooses one (#2170)."""

    key: str = "show_consent_modes"
    name: str = "Consent Modes"
    icon: str = "shield"
    category: str = "consent"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.consent.constants import consent_mode_guidance  # noqa: PLC0415

        lines = ["|wConsent modes|n (set with |wconsent category <key>=<mode>|n):"]
        lines.extend(f"  |w{row['label']}|n — {row['guidance']}" for row in consent_mode_guidance())
        return ActionResult(success=True, message="\n".join(lines))
