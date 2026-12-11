"""Progression telnet commands — training allocation and unlock purchase.

``train skill`` and ``progression`` are thin telnet shells over the same
``dispatch_player_action`` seam the web ViewSets use. All business logic lives in
``ManageTrainingAction``, ``PurchaseUnlockAction``, and the read-only service
functions they call.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from actions.constants import ActionBackend
from commands.command import DispatchCommand
from commands.exceptions import CommandError

if TYPE_CHECKING:
    from actions.types import ActionRef
    from world.progression.types import DetailedUnlockEntry

# Telnet argument keys used by both commands.
_KEY_SKILL = "skill"
_KEY_SPEC = "spec"
_KEY_SPECIALIZATION = "specialization"
_KEY_AP = "ap"
_KEY_MENTOR = "mentor"
_KEY_ID = "id"
_KEY_CLASS = "class"
_KEY_THREAD = "thread"
_KEY_LEVEL = "level"
_KEY_LANGUAGE = "language"

# Number of recent XPTransaction rows shown on the ``progression unlocks`` listing (#2122).
_RECENT_XP_TRANSACTION_COUNT = 5

# Subverbs
_SUBVERB_LIST = "list"
_SUBVERB_ADD = "add"
_SUBVERB_UPDATE = "update"
_SUBVERB_REMOVE = "remove"
_SUBVERB_REQUESTS = "requests"
_SUBVERB_ACCEPT = "accept"
_SUBVERB_DECLINE = "decline"
_SUBVERB_STOP = "stop"
_SUBVERB_UNLOCKS = "unlocks"
_SUBVERB_UNLOCK = "unlock"

# ManageTrainingAction operation identifiers.
_OPERATION_ADD = "add"
_OPERATION_UPDATE = "update"
_OPERATION_REMOVE = "remove"

# PurchaseUnlockAction unlock types.
_UNLOCK_TYPE_CLASS_LEVEL = "class_level"
_UNLOCK_TYPE_THREAD_XP_LOCK = "thread_xp_lock"
_UNLOCK_TYPE_SKILL_BREAKTHROUGH = "skill_breakthrough"
_UNLOCK_TYPE_LANGUAGE_BREAKTHROUGH = "language_breakthrough"

# Keys returned by get_available_unlocks_for_character.
_AVAILABLE_KEY = "available"
_LOCKED_KEY = "locked"
_UNLOCK_KEY = "unlock"
_XP_COST_KEY = "xp_cost"
_REQUIREMENTS_MET_KEY = "requirements_met"
_FAILED_REQUIREMENTS_KEY = "failed_requirements"


# -- parsing helpers ------------------------------------------------------------


def _parse_assignment_args(args: str) -> dict[str, str | None]:
    """Parse ``key=value`` tokens into a dict.

    Values may be empty (``mentor=``), in which case the value is ``None``.
    """
    result: dict[str, str | None] = {}
    for token in args.split():
        if "=" not in token:
            msg = f"Expected key=value, got: {token}"
            raise CommandError(msg)
        key, value = token.split("=", 1)
        result[key] = value if value else None
    return result


def _require_positive_int(value: str | None, name: str) -> int:
    """Return *value* as a positive int, or raise CommandError."""
    if value is None or not value.isdigit() or int(value) <= 0:
        msg = f"{name} must be a positive integer."
        raise CommandError(msg)
    return int(value)


class CmdTraining(DispatchCommand):
    """Manage your weekly skill-training allocations.

    Usage:
        train skill                       - list current allocations and AP budget
        train skill list                  - same as bare ``train skill``
        train skill add skill=<id> ap=<n> [mentor=<id>]
        train skill add spec=<id> ap=<n> [mentor=<id>]
        train skill update id=<id> ap=<n> [mentor=<id>]
        train skill remove id=<id>
        train skill requests              - who asked you to teach, and who you teach
        train skill accept <n>            - agree to teach request number <n>
        train skill decline <n>           - decline request number <n>
        train skill stop <name>[/<skill>] - stop teaching a student

    ``spec`` is an alias for ``specialization``. Omitting ``mentor`` on update
    leaves the mentor unchanged; ``mentor=`` (empty) clears it. Naming a mentor only
    asks her: the training counts as unmentored until she agrees.
    """

    key = "train skill"
    locks = "cmd:all()"

    _VALID_SUBVERBS = {
        _SUBVERB_LIST,
        _SUBVERB_ADD,
        _SUBVERB_UPDATE,
        _SUBVERB_REMOVE,
        _SUBVERB_REQUESTS,
        _SUBVERB_ACCEPT,
        _SUBVERB_DECLINE,
        _SUBVERB_STOP,
    }
    _ANSWER_SUBVERBS = {_SUBVERB_ACCEPT, _SUBVERB_DECLINE, _SUBVERB_STOP}

    _subverb: str = ""
    _rest: str = ""

    def func(self) -> None:
        """Route: bare/list → listing; subverb → dispatch."""
        raw = (self.args or "").strip()
        if not raw or raw.lower() == _SUBVERB_LIST:
            self._show_listing()
            return

        parts = raw.split(maxsplit=1)
        self._subverb = parts[0].lower()
        self._rest = parts[1].strip() if len(parts) > 1 else ""

        if self._subverb not in self._VALID_SUBVERBS:
            options = ", ".join(sorted(self._VALID_SUBVERBS))
            self.msg(f"Unknown train skill command '{self._subverb}'. Try: {options}.")
            return

        if self._subverb == _SUBVERB_REQUESTS:
            self._show_requests()
            return

        super().func()  # resolve_action_ref + resolve_action_args + dispatch

    def resolve_action_ref(self) -> ActionRef:
        """Build a REGISTRY ActionRef for ``manage_training``."""
        from actions.types import ActionRef  # noqa: PLC0415

        key = "answer_mentoring" if self._subverb in self._ANSWER_SUBVERBS else "manage_training"
        return ActionRef(backend=ActionBackend.REGISTRY, registry_key=key)

    def resolve_action_args(self) -> dict[str, Any]:
        """Translate parsed telnet tokens into ``ManageTrainingAction`` kwargs."""
        if self._subverb in self._ANSWER_SUBVERBS:
            return self._resolve_answer_args()
        parsed = _parse_assignment_args(self._rest)
        resolvers = {
            _SUBVERB_ADD: self._resolve_add_args,
            _SUBVERB_UPDATE: self._resolve_update_args,
            _SUBVERB_REMOVE: self._resolve_remove_args,
        }
        resolver = resolvers.get(self._subverb)
        return resolver(parsed) if resolver is not None else {}

    # -- helpers ------------------------------------------------------------------

    def _resolve_add_args(self, parsed: dict[str, str | None]) -> dict[str, Any]:
        """Build kwargs for operation="add"."""
        kwargs: dict[str, Any] = {"operation": _OPERATION_ADD}

        skill_id = parsed.get(_KEY_SKILL)
        spec_id = parsed.get(_KEY_SPEC) or parsed.get(_KEY_SPECIALIZATION)

        has_skill = skill_id is not None
        has_spec = spec_id is not None
        if has_skill and has_spec:
            msg = "Provide either skill=<id> or spec=<id>, not both."
            raise CommandError(msg)
        if not has_skill and not has_spec:
            msg = "Provide either skill=<id> or spec=<id>."
            raise CommandError(msg)

        if has_skill:
            kwargs["skill_id"] = _require_positive_int(skill_id, _KEY_SKILL)
        else:
            kwargs["specialization_id"] = _require_positive_int(spec_id, _KEY_SPEC)

        ap_amount = parsed.get(_KEY_AP)
        kwargs["ap_amount"] = _require_positive_int(ap_amount, _KEY_AP)

        mentor = parsed.get(_KEY_MENTOR)
        if mentor is not None:
            kwargs["mentor_persona_id"] = self._parse_optional_id(mentor, _KEY_MENTOR)

        return kwargs

    def _resolve_update_args(self, parsed: dict[str, str | None]) -> dict[str, Any]:
        """Build kwargs for operation="update"."""
        kwargs: dict[str, Any] = {"operation": _OPERATION_UPDATE}

        allocation_id = parsed.get(_KEY_ID)
        kwargs["allocation_id"] = _require_positive_int(allocation_id, _KEY_ID)

        ap_amount = parsed.get(_KEY_AP)
        if ap_amount is not None:
            kwargs["ap_amount"] = _require_positive_int(ap_amount, _KEY_AP)

        if _KEY_MENTOR in parsed:
            kwargs["mentor_persona_id"] = self._parse_optional_id(parsed[_KEY_MENTOR], _KEY_MENTOR)

        return kwargs

    def _resolve_remove_args(self, parsed: dict[str, str | None]) -> dict[str, Any]:
        """Build kwargs for operation="remove"."""
        allocation_id = parsed.get(_KEY_ID)
        return {
            "operation": _OPERATION_REMOVE,
            "allocation_id": _require_positive_int(allocation_id, _KEY_ID),
        }

    def _mentoring_rows(self) -> Any:
        """The caller's account's mentoring lists, or a command error with no account."""
        from commands.utils.gm_resolution import resolve_account_or_none  # noqa: PLC0415
        from world.skills.mentoring import mentoring_for_account  # noqa: PLC0415

        account = resolve_account_or_none(self.caller)
        if account is None:
            msg = "You must be logged in to answer mentoring requests."
            raise CommandError(msg)
        return mentoring_for_account(account)

    def _show_requests(self) -> None:
        """List who asked the caller's account to teach, and who it teaches."""
        rows = self._mentoring_rows()
        lines: list[str] = []
        if rows.requests:
            lines.append("Asked to teach:")
            lines.extend(
                f"  {number}. {row.student_name} asks {row.mentor_name} to teach "
                f"{row.student_pronoun} {row.skill_name}"
                for number, row in enumerate(rows.requests, start=1)
            )
        if rows.students:
            lines.append("Teaching:")
            lines.extend(
                f"  {row.mentor_name} teaches {row.student_name} {row.skill_name}"
                for row in rows.students
            )
        if not lines:
            lines.append("Nobody has asked you to teach, and you teach nobody.")
        self.msg("\n".join(lines))

    def _resolve_answer_args(self) -> dict[str, Any]:
        """Build kwargs for accept, decline and stop: the allocation the line names."""
        rows = self._mentoring_rows()
        if self._subverb == _SUBVERB_STOP:
            row = self._student_row(rows.students)
        else:
            number = _require_positive_int(self._rest.strip() or None, "request number")
            if number > len(rows.requests):
                msg = f"No request number {number}. Type train skill requests to see them."
                raise CommandError(msg)
            row = rows.requests[number - 1]
        return {"answer": self._subverb, "allocation_id": row.allocation_id}

    def _student_row(self, students: list[Any]) -> Any:
        """The one student a ``train skill stop <name>[/<skill>]`` line names."""
        name, _, skill = self._rest.partition("/")
        name, skill = name.strip().lower(), skill.strip().lower()
        if not name:
            msg = "Usage: train skill stop <name>[/<skill>]"
            raise CommandError(msg)
        matches = [
            row
            for row in students
            if row.student_name.lower() == name and (not skill or row.skill_name.lower() == skill)
        ]
        if not matches:
            msg = f"You are not teaching anyone called {self._rest.strip()}."
            raise CommandError(msg)
        if len(matches) > 1:
            skills = ", ".join(row.skill_name for row in matches)
            msg = (
                f"You teach {matches[0].student_name} more than one skill ({skills}). "
                f"Type train skill stop {matches[0].student_name}/<skill>."
            )
            raise CommandError(msg)
        return matches[0]

    def _show_listing(self) -> None:
        """Render the caller's training allocations and weekly AP budget."""
        from world.action_points.models import ActionPointConfig  # noqa: PLC0415
        from world.skills.models import TrainingAllocation  # noqa: PLC0415
        from world.skills.services import skills_at_boundary  # noqa: PLC0415

        allocations = TrainingAllocation.objects.filter(character_id=self.caller.pk).select_related(
            "skill",
            "specialization",
            "mentor",
        )
        gated_skill_ids = {prospect.skill.pk for prospect in skills_at_boundary(self.caller)}

        total_ap = sum(allocation.ap_amount for allocation in allocations)
        weekly_budget = ActionPointConfig.get_weekly_regen()
        remaining = max(0, weekly_budget - total_ap)

        lines = [f"Weekly training budget: {total_ap}/{weekly_budget} AP used ({remaining} left)"]
        if not allocations:
            lines.append("No training allocations set.")
        else:
            lines.extend(
                self._allocation_line(allocation, gated_skill_ids) for allocation in allocations
            )

        self.msg("\n".join(lines))

    @staticmethod
    def _allocation_line(allocation: Any, gated_skill_ids: set[int]) -> str:
        """One allocation's listing line: target, AP, mentor, and a plateau note."""
        plateau = ""
        if allocation.skill is not None:
            target = allocation.skill.name
            if allocation.skill.pk in gated_skill_ids:
                plateau = " [at threshold: breakthrough required]"
        else:
            target = allocation.specialization.name
        mentor = CmdTraining._mentor_phrase(allocation)
        return f"[{allocation.pk}] {target}: {allocation.ap_amount} AP{mentor}{plateau}"

    @staticmethod
    def _mentor_phrase(allocation: Any) -> str:
        """The listing's mentor note: empty, the mentor's name, or that she has not agreed."""
        from world.skills.mentoring import mentor_is_waiting  # noqa: PLC0415

        if allocation.mentor is None:
            return ""
        name = allocation.mentor.name
        if mentor_is_waiting(allocation):
            return f" (mentor: {name}, waiting for {name} to agree)"
        return f" (mentor: {name})"

    def _parse_optional_id(self, value: str | None, name: str) -> int | None:
        """Return an int id, None for empty, or raise CommandError for bad input."""
        if value is None or value == "":
            return None
        if not value.isdigit() or int(value) <= 0:
            msg = f"{name} must be a positive integer or empty."
            raise CommandError(msg)
        return int(value)


class CmdProgressionUnlock(DispatchCommand):
    """Browse and purchase progression unlocks with XP.

    Usage:
        progression unlocks             - list available class-level, thread XP-lock,
                                           skill-breakthrough, and language-breakthrough unlocks
        progression unlock class=<id>   - purchase a class-level unlock
        progression unlock thread=<id> level=<n>
                                        - purchase a thread XP-lock boundary
        progression unlock skill=<id>   - purchase a skill breakthrough (clears an XP-boundary
                                           plateau so training resumes; #2115)
        progression unlock language=<id>   - purchase a language breakthrough (#4090)
    """

    key = "progression"
    locks = "cmd:all()"

    _subverb: str = ""
    _rest: str = ""

    def func(self) -> None:
        """Route: bare/unlocks/list → listing; unlock → dispatch."""
        raw = (self.args or "").strip()
        if not raw or raw.lower() in {_SUBVERB_UNLOCKS, _SUBVERB_LIST}:
            self._show_listing()
            return

        parts = raw.split(maxsplit=1)
        self._subverb = parts[0].lower()
        self._rest = parts[1].strip() if len(parts) > 1 else ""

        if self._subverb != _SUBVERB_UNLOCK:
            self.msg(
                "Unknown progression command. Try: unlocks, unlock class=<id>, "
                "unlock thread=<id> level=<n>, unlock skill=<id>, unlock language=<id>."
            )
            return

        super().func()

    def resolve_action_ref(self) -> ActionRef:
        """Build a REGISTRY ActionRef for ``purchase_unlock``."""
        from actions.types import ActionRef  # noqa: PLC0415

        return ActionRef(backend=ActionBackend.REGISTRY, registry_key="purchase_unlock")

    def resolve_action_args(self) -> dict[str, Any]:
        """Translate parsed telnet tokens into ``PurchaseUnlockAction`` kwargs."""
        parsed = _parse_assignment_args(self._rest)
        class_id = parsed.get(_KEY_CLASS)
        thread_id = parsed.get(_KEY_THREAD)
        skill_id = parsed.get(_KEY_SKILL)
        language_id = parsed.get(_KEY_LANGUAGE)
        level = parsed.get(_KEY_LEVEL)

        provided_count = sum(x is not None for x in (class_id, thread_id, skill_id, language_id))
        if provided_count > 1:
            msg = "Provide exactly one of class=<id>, thread=<id>, skill=<id>, or language=<id>."
            raise CommandError(msg)

        if class_id is not None:
            return {
                "unlock_type": _UNLOCK_TYPE_CLASS_LEVEL,
                "class_level_unlock_id": _require_positive_int(class_id, _KEY_CLASS),
            }
        if thread_id is not None:
            return {
                "unlock_type": _UNLOCK_TYPE_THREAD_XP_LOCK,
                "thread_id": _require_positive_int(thread_id, _KEY_THREAD),
                "boundary_level": _require_positive_int(level, _KEY_LEVEL),
            }
        if skill_id is not None:
            return {
                "unlock_type": _UNLOCK_TYPE_SKILL_BREAKTHROUGH,
                "skill_id": _require_positive_int(skill_id, _KEY_SKILL),
            }
        if language_id is not None:
            return {
                "unlock_type": _UNLOCK_TYPE_LANGUAGE_BREAKTHROUGH,
                "language_id": _require_positive_int(language_id, _KEY_LANGUAGE),
            }
        msg = "Provide class=<id>, thread=<id> level=<n>, skill=<id>, or language=<id>."
        raise CommandError(msg)

    def _show_listing(self) -> None:
        """Render the caller's XP balance/history, then available unlocks."""
        from world.progression.services.spends import (  # noqa: PLC0415
            get_available_unlocks_for_character,
        )

        character = self.caller
        try:
            sheet = character.sheet_data
        except AttributeError:
            sheet = None

        available = get_available_unlocks_for_character(character)
        entries = list(available[_AVAILABLE_KEY]) + list(available[_LOCKED_KEY])

        lines = self._render_xp_balance(character)
        lines.append("Available progression unlocks:")
        lines.extend(self._render_class_unlock_entries(entries))
        if sheet is not None:
            lines.extend(self._render_thread_unlocks(sheet, has_entries=bool(entries)))
        lines.extend(self._render_skill_breakthroughs(character, has_entries=bool(entries)))
        if sheet is not None:
            lines.extend(self._render_language_breakthroughs(sheet))

        self.msg("\n".join(lines))

    def _render_xp_balance(self, character: Any) -> list[str]:
        """Return the caller's XP balance + last-5 XPTransaction lines (#2122).

        Mirrors ``CmdKudos._show_balance``'s account-scoped lookup pattern so telnet
        players don't have to trigger a failed purchase just to see what they have.
        """
        from world.progression.models import (  # noqa: PLC0415
            ExperiencePointsData,
            XPTransaction,
        )
        from world.roster.selectors import get_account_for_character  # noqa: PLC0415

        account = get_account_for_character(character)
        if account is None:
            return ["XP available: 0 (no active character on the roster)", ""]

        points = ExperiencePointsData.objects.filter(account=account).first()
        available = points.current_available if points else 0
        lines = [f"XP available: {available}"]

        recent = XPTransaction.objects.filter(account=account)[:_RECENT_XP_TRANSACTION_COUNT]
        if recent:
            lines.append("Recent XP transactions:")
            lines.extend(
                f"  {'+' if txn.amount >= 0 else ''}{txn.amount} XP — "
                f"{txn.get_reason_display()} ({txn.transaction_date:%Y-%m-%d})"
                for txn in recent
            )
        lines.append("")
        return lines

    def _render_class_unlock_entries(self, entries: list[DetailedUnlockEntry]) -> list[str]:
        """Return rendered lines for class-level unlocks."""
        if not entries:
            return ["No class-level unlocks available."]
        lines: list[str] = []
        for entry in entries:
            unlock = entry[_UNLOCK_KEY]
            failed = entry.get(_FAILED_REQUIREMENTS_KEY, [])
            status = "" if entry[_REQUIREMENTS_MET_KEY] else " (locked)"
            reason = "; ".join(failed) if failed else ""
            lines.append(
                f"[class] {unlock.character_class.name} level {unlock.target_level}: "
                f"{entry[_XP_COST_KEY]} XP{status}"
            )
            if reason:
                lines.append(f"        {reason}")
        return lines

    def _render_thread_unlocks(
        self,
        sheet: Any,
        *,
        has_entries: bool,
    ) -> list[str]:
        """Return rendered lines for thread XP-lock boundaries."""
        from world.magic.services.threads import near_xp_lock_threads  # noqa: PLC0415

        thread_prospects = near_xp_lock_threads(sheet)
        if not thread_prospects:
            if has_entries:
                return []
            return ["No thread XP-lock boundaries available."]
        lines = ["", "Thread XP-lock boundaries:"]
        for prospect in thread_prospects:
            thread = prospect.thread
            thread_name = thread.name or "Unnamed Thread"
            lines.append(
                f"[thread] {thread_name} level {prospect.boundary_level}: {prospect.xp_cost} XP"
            )
        return lines

    def _render_skill_breakthroughs(
        self,
        character: Any,
        *,
        has_entries: bool,
    ) -> list[str]:
        """Return rendered lines for skill XP-boundary breakthroughs (#2115)."""
        from world.skills.services import skills_at_boundary  # noqa: PLC0415

        prospects = skills_at_boundary(character)
        if not prospects:
            if has_entries:
                return []
            return ["No skill breakthroughs available."]
        lines = ["", "Skill breakthroughs:"]
        for prospect in prospects:
            # Skills display their true stored value (ADR-0193): rung 20 reads 20.
            rating = prospect.next_rating
            if prospect.authored:
                lines.append(
                    f"[skill] {prospect.skill.name} breakthrough to {rating}: {prospect.xp_cost} XP"
                )
            else:
                lines.append(
                    f"[skill] {prospect.skill.name} at threshold {rating}: not yet authored"
                )
        return lines

    def _render_language_breakthroughs(self, sheet: Any) -> list[str]:
        """Rendered lines for languages parked at an XP lock (#4090)."""
        from world.species.language_progression import languages_at_lock  # noqa: PLC0415

        prospects = languages_at_lock(sheet)
        if not prospects:
            return []
        lines = ["", "Language breakthroughs:"]
        for prospect in prospects:
            language_name = prospect.language.name
            lines.append(
                f"[language] {language_name} breakthrough to "
                f"{prospect.next_rating}: {prospect.xp_cost} XP"
            )
        return lines
