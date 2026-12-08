"""Telnet consent preference management namespace (#1487)."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from actions.constants import ActionBackend
from commands.command import DispatchCommand
from commands.exceptions import CommandError

if TYPE_CHECKING:
    from actions.types import ActionRef
    from world.roster.models import RosterTenure
    from world.scenes.models import Persona


_MSG_USAGE = (
    "Usage:\n"
    "  consent                          - show your consent settings\n"
    "  consent modes                    - explain what each mode means\n"
    "  consent on|off                   - allow or block all social actions\n"
    "  consent category <key>=<mode> - everyone|whitelist|blacklist|friends|rivals|default\n"
    "  consent whitelist add <name> to <category>       (people you always allow)\n"
    "  consent whitelist remove <name> from <category>\n"
    "  consent whitelist list [category]\n"
    # PLACEHOLDER (agent-drafted player-facing copy - Apostate to rewrite, #5412).
    "  consent blacklist add <name> to <category>       (people barred in every mode)\n"
    "  consent blacklist remove <name> from <category>\n"
    "  consent blacklist list [category]"
)

# Subverb -> registry action key. The "whitelist"/"blacklist" subverbs are resolved in
# func() once the second token (add/remove) is known; "list" is handled locally.
_SUBVERBS: dict[str, str] = {
    "on": "set_social_consent_preference",
    "off": "set_social_consent_preference",
    "category": "set_social_consent_category_rule",
}

# Player-facing mode tokens -> internal ConsentMode value. "blacklist" is the friendly
# name for ALL_BUT_BLACKLIST (allow everyone except the blacklist); "friends" for
# FRIENDS_WHITELIST; "whitelist" for the strict ALLOWLIST.
_PLAYER_FACING_MODE_MAP = {
    "everyone": "everyone",
    "allowlist": "allowlist",
    "whitelist": "allowlist",
    "all-but-blacklist": "all_but_blacklist",
    "all_but_blacklist": "all_but_blacklist",
    "blacklist": "all_but_blacklist",
    "friends": "friends_whitelist",
    "friends-whitelist": "friends_whitelist",
    "friends_whitelist": "friends_whitelist",
    "rivals": "rivals",
    "default": "default",
}

# Internal ConsentMode value -> player-facing token shown in the summary.
_MODE_DISPLAY_MAP = {
    "allowlist": "whitelist",
    "all_but_blacklist": "blacklist",
    "friends_whitelist": "friends",
    "rivals": "rivals",
}


class CmdConsent(DispatchCommand):
    """Manage your social-consent preferences.

    Usage:
        consent                          - show your consent settings
        consent on|off                   - allow or block all social actions
        consent category <key>=<mode>    - set a category to everyone|allowlist|whitelist|default
        consent whitelist add <name> to <category>
        consent whitelist remove <name> from <category>
        consent whitelist list [category]
    """

    key = "consent"
    locks = "cmd:all()"

    _subverb: str = ""
    _rest: str = ""
    _registry_key: str = ""

    def func(self) -> None:
        """Route the subverb; the summary and list paths answer their own refusals.

        A ``CommandError`` from the summary (a character with no sheet or no open
        tenure) is outside ``DispatchCommand.func``'s handling, and the handler had
        answered a bare ``consent`` with "there was an error" and a logged traceback
        (#3657 tranche 18).
        """
        try:
            self._route()
        except CommandError as err:
            self.msg(str(err))
            self.msg(command_error={"error": str(err), "command": self.raw_string or ""})

    def _route(self) -> None:
        raw = (self.args or "").strip()
        if not raw:
            self._show_summary()
            return

        parts = raw.split(maxsplit=1)
        self._subverb = parts[0].lower()
        self._rest = parts[1].strip() if len(parts) > 1 else ""

        if self._subverb == "modes":  # noqa: STRING_LITERAL — #2170 mode guidance
            self._show_mode_guidance()
            return

        if self._subverb in _SUBVERBS:
            self._registry_key = _SUBVERBS[self._subverb]
            if self._subverb == "category" and "=" not in self._rest:  # noqa: STRING_LITERAL
                self.msg(_MSG_USAGE)
                return
        elif self._subverb in ("whitelist", "blacklist"):  # noqa: STRING_LITERAL
            if not self._handle_list_op(self._subverb):
                return
        else:
            self.msg(_MSG_USAGE)
            return

        super().func()

    def resolve_action_ref(self) -> ActionRef:
        from actions.types import ActionRef  # noqa: PLC0415

        return ActionRef(backend=ActionBackend.REGISTRY, registry_key=self._registry_key)

    def resolve_action_args(self) -> dict[str, Any]:
        tenure = self._active_tenure()
        if self._registry_key == "set_social_consent_preference":  # noqa: STRING_LITERAL
            return {
                "tenure_id": tenure.pk,
                "allow_social_actions": self._subverb == "on",  # noqa: STRING_LITERAL
            }
        if self._registry_key == "set_social_consent_category_rule":  # noqa: STRING_LITERAL
            key, _, mode = self._rest.partition("=")
            return {
                "tenure_id": tenure.pk,
                "category_key": key.strip(),
                "mode": _PLAYER_FACING_MODE_MAP.get(mode.strip().lower(), mode.strip().lower()),
            }
        if self._registry_key in (
            "add_social_consent_whitelist",  # noqa: STRING_LITERAL
            "remove_social_consent_whitelist",  # noqa: STRING_LITERAL
            "add_social_consent_blacklist",  # noqa: STRING_LITERAL
            "remove_social_consent_blacklist",  # noqa: STRING_LITERAL
        ):
            adding = self._registry_key.startswith("add_")  # noqa: STRING_LITERAL
            name, category_key = self._parse_list_name_and_category("to" if adding else "from")
            args = {"tenure_id": tenure.pk, "category_key": category_key}
            entry_id = None if adding else self._listed_entry_id(tenure, name, category_key)
            if entry_id is not None:
                args["entry_id"] = entry_id
            else:
                args["persona_id"] = self._resolve_target_face(name).pk
            return args
        _unknown_cmd_msg = "Unknown consent command."
        raise CommandError(_unknown_cmd_msg)

    # -----------------------------------------------------------------------
    # Parsing helpers
    # -----------------------------------------------------------------------

    def _handle_list_op(self, list_name: str) -> bool:
        """Parse ``consent whitelist|blacklist <op> ...`` (*list_name* is which list).

        Returns True when the command should continue to dispatch (add/remove).
        Returns False when the command has already produced output (list / error).
        """
        parts = self._rest.split(maxsplit=1)
        if not parts:
            self.msg(_MSG_USAGE)
            return False
        op = parts[0].lower()
        rest = parts[1].strip() if len(parts) > 1 else ""

        if op == "list":  # noqa: STRING_LITERAL
            category_key = rest if rest else None
            self._show_summary(category_key)
            return False

        if op in ("add", "remove"):  # noqa: STRING_LITERAL
            self._registry_key = f"{op}_social_consent_{list_name}"
            self._rest = rest
            return True

        self.msg(_MSG_USAGE)
        return False

    def _parse_list_name_and_category(self, connector: str) -> tuple[str, str]:
        """Parse ``<name> <connector> <category>`` from ``self._rest``.

        Raises CommandError with usage guidance on malformed input.
        """
        args = self._rest.strip()
        op = "add" if self._registry_key.startswith("add_") else "remove"  # noqa: STRING_LITERAL
        list_name = "blacklist" if "blacklist" in self._registry_key else "whitelist"  # noqa: STRING_LITERAL
        usage = f"Usage: consent {list_name} {op} <name> {connector} <category>."
        if not args:
            raise CommandError(usage)
        match = re.match(
            rf"^(.+?)\s+{re.escape(connector)}\s+(.+)$",
            args,
            flags=re.IGNORECASE,
        )
        if not match:
            raise CommandError(usage)
        return match.group(1).strip(), match.group(2).strip()

    def _listed_entry_id(self, tenure: RosterTenure, name: str, category_key: str) -> int | None:
        """The row on the caller's own list that shows ``name``, wherever that face is now."""
        from world.scenes.known_faces import rows_with_face_named  # noqa: PLC0415

        blacklist = "blacklist" in self._registry_key  # noqa: STRING_LITERAL
        rows = tenure.cached_consent_blacklist if blacklist else tenure.cached_consent_whitelist
        wanted = category_key.strip().lower()
        rows = [row for row in rows if row.category.key.lower() == wanted]
        named = rows_with_face_named(
            rows,
            name,
            face=lambda row: row.blocked_persona if blacklist else row.allowed_persona,
        )
        return named[0].pk if named else None

    def _resolve_target_face(self, name: str) -> Persona:
        """The face worn by the character ``name`` finds here; it must be someone's character."""
        from world.scenes.name_search import worn_persona  # noqa: PLC0415
        from world.scenes.real_person import player_tenure_behind  # noqa: PLC0415

        target = self.search_or_raise(name)
        face = worn_persona(target)
        if face is None:
            _no_identity_msg = f"{target.get_display_name(self.caller)} has no character identity."
            raise CommandError(_no_identity_msg)
        if player_tenure_behind(face) is None:
            _no_tenure_msg = (
                f"{target.get_display_name(self.caller)} has no active character tenure."
            )
            raise CommandError(_no_tenure_msg)
        return face

    def _active_tenure(self) -> RosterTenure:
        """Return the caller's active RosterTenure."""
        from world.roster.models import RosterTenure  # noqa: PLC0415

        sheet = self.caller.character_sheet
        if sheet is None:
            _no_identity_msg = "You have no character identity."
            raise CommandError(_no_identity_msg)
        tenure = RosterTenure.objects.filter(
            roster_entry__character_sheet=sheet,
            end_date__isnull=True,
        ).first()
        if tenure is None:
            _no_tenure_msg = "You have no active character tenure."
            raise CommandError(_no_tenure_msg)
        return tenure

    # -----------------------------------------------------------------------
    # Summary display
    # -----------------------------------------------------------------------

    def _show_mode_guidance(self) -> None:
        """Print each consent mode with its pros/cons (`consent modes`, #2170).

        Telnet parity for the web ``/api/consent-categories/modes/`` endpoint — the
        "explain each mode before you choose" surface.
        """
        from world.consent.constants import consent_mode_guidance  # noqa: PLC0415

        lines = ["|wConsent modes|n (set with |wconsent category <key>=<mode>|n):"]
        lines.extend(f"  |w{row['label']}|n — {row['guidance']}" for row in consent_mode_guidance())
        self.msg("\n".join(lines))

    def _show_summary(self, category_key: str | None = None) -> None:
        """Render the caller's social-consent summary."""
        from world.consent.services import get_social_consent_summary  # noqa: PLC0415

        tenure = self._active_tenure()
        summary = get_social_consent_summary(tenure)
        lines: list[str] = ["|wConsent settings:|n"]

        pref = summary["preference"]
        master = "allowed" if pref is None or pref.allow_social_actions else "blocked"
        lines.append(f"  Social actions: {master}")

        rules = summary["rules"]
        if rules:
            lines.append("  |wCategory rules:|n")
            for rule in rules:
                display_mode = _MODE_DISPLAY_MAP.get(rule.mode, rule.mode)
                lines.append(f"    {rule.category.name}: {display_mode}")
        else:
            lines.append("  No per-category rules set (all categories use the global preference).")

        self._append_list_summary(
            lines,
            summary["whitelist"],
            category_key,
            label="Whitelist",
            tenure_attr="allowed_tenure",
        )
        self._append_list_summary(
            lines,
            summary["blacklist"],
            category_key,
            label="Blacklist",
            tenure_attr="blocked_tenure",
        )
        self.msg("\n".join(lines))

    def _append_list_summary(
        self,
        lines: list[str],
        entries: Any,
        category_key: str | None,
        *,
        label: str,
        tenure_attr: str,
    ) -> None:
        """Append a whitelist/blacklist section (optionally scoped to one category).

        *label* is the section heading ("Whitelist"/"Blacklist"); *tenure_attr* names the
        entry field holding the other tenure ("allowed_tenure"/"blocked_tenure").
        """
        from world.consent.models import SocialConsentCategory  # noqa: PLC0415

        if category_key:
            try:
                category = SocialConsentCategory.objects.get_by_natural_key(category_key)
            except SocialConsentCategory.DoesNotExist:
                lines.append(f"  No category named '{category_key}'.")
                return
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
