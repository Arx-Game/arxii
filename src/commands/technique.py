"""Telnet ``gm technique`` command — staff/GM technique authoring workbench (#1496).

Staff-locked (``cmd:perm(Builder)``) subcommand namespace that drives the
draft → set → payloads → price → author flow.  Each subcommand is a thin shell
over the Task-3 draft services (``world.magic.services.technique_draft``) and
the Task-2 ``AuthorTechniqueAction``.

Grammar::

    gm technique draft <name>
    gm technique show
    gm technique set <field>=<value> [<field>=<value> …]
    gm technique restrict add|remove <name or id>
    gm technique grant add capability=<n> base=<n> mult=<f>
    gm technique grant remove <row-id>
    gm technique damage add type=<n> base=<n> mult=<f>
    gm technique damage remove <row-id>
    gm technique condition add template=<n> severity=<n> [duration=<n>]
    gm technique condition remove <row-id>
    gm technique dispel add template=<n> [target=self|ally|enemy] [minsl=<n>] [allstacks=yes|no]
    gm technique dispel remove <row-id>
    gm technique price
    gm technique author
    gm technique discard
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from commands.command import ArxCommand
from commands.exceptions import CommandError
from commands.parsing import parse_choice

if TYPE_CHECKING:
    from actions.models import ConsequencePool
    from world.character_sheets.models import CharacterSheet
    from world.magic.models import TechniqueDraft

_USAGE = (
    "gm technique draft <name>          - start/replace draft\n"
    "  gm technique show                  - show current draft + live price\n"
    "  gm technique set <field>=<v> ...   - set one or more draft fields\n"
    "    (fields: name, description, gift, effect_type,\n"
    "             action_category, tier, intensity, control, anima_cost,\n"
    "             consequence_pool)\n"
    "    (put name= / description= LAST; they consume the rest of the line)\n"
    "  gm technique restrict add|remove <name>\n"
    "  gm technique grant add capability=<n> base=<n> mult=<f>\n"
    "  gm technique grant remove <row-id>\n"
    "  gm technique damage add type=<n> base=<n> mult=<f>\n"
    "  gm technique damage remove <row-id>\n"
    "  gm technique condition add template=<n> severity=<n> [duration=<n>]\n"
    "  gm technique condition remove <row-id>\n"
    "  gm technique dispel add template=<n> [target=self|ally|enemy] [minsl=<n>]"
    " [allstacks=yes|no]\n"
    "  gm technique dispel remove <row-id>\n"
    "  gm technique price                 - dry-run budget check\n"
    "  gm technique author                - author the technique (staff path)\n"
    "  gm technique discard               - discard current draft"
)

_SET_FIELDS = frozenset(
    {
        "name",
        "description",
        "gift",
        "effect_type",
        "action_category",
        "tier",
        "intensity",
        "control",
        "anima_cost",
        "consequence_pool",
    }
)

# Subcommands that forward their rest-of-line argument to the handler.
_REST_SUBCMDS = frozenset({"draft", "set", "restrict", "grant", "damage", "condition", "dispel"})
# Subcommands that take no argument.
_NO_ARG_SUBCMDS = frozenset({"show", "price", "author", "discard"})


class CmdTechnique(ArxCommand):  # noqa: COMMAND_FORMS - no action yet: 10 draft sub-verbs call draft services directly
    """Staff/GM technique authoring workbench.

    Routes a leading subcommand (``draft``, ``show``, ``set``, ``restrict``,
    ``grant``, ``damage``, ``condition``, ``price``, ``author``, ``discard``) to
    the matching handler.  Each handler delegates to the draft services in
    ``world.magic.services.technique_draft`` or to ``AuthorTechniqueAction``
    for the ``author`` step.
    """

    key = "gm technique"
    locks = "cmd:perm(Builder)"
    help_category = "Staff"
    action = None  # multi-subcommand; no single backing Action

    def func(self) -> None:
        """Route subcommands; emit ``CommandError`` as a player message."""
        args = (self.args or "").strip()
        first = args.split()[0].lower() if args.strip() else ""
        rest = args[len(first) :].strip() if first else ""
        try:
            self._route(first, rest)
        except CommandError as err:
            self.caller.msg(str(err))

    def _route(self, first: str, rest: str) -> None:
        """Dispatch to the subcommand handler for *first*.

        Splits to two helpers to keep McCabe complexity below the project
        ceiling: ``_route_rest`` covers subcommands that forward *rest*;
        ``_route_no_arg`` covers the argument-free ones.
        """
        if first in _REST_SUBCMDS:
            self._route_rest(first, rest)
        elif first in _NO_ARG_SUBCMDS:
            self._route_no_arg(first)
        else:
            self.caller.msg(_USAGE)

    def _route_rest(self, first: str, rest: str) -> None:
        """Handle subcommands that forward a *rest* argument."""
        if first == "draft":  # noqa: STRING_LITERAL
            self._handle_draft(rest)
        elif first == "set":  # noqa: STRING_LITERAL
            self._handle_set(rest)
        elif first == "restrict":  # noqa: STRING_LITERAL
            self._handle_restrict(rest)
        elif first == "grant":  # noqa: STRING_LITERAL
            self._handle_grant(rest)
        elif first == "damage":  # noqa: STRING_LITERAL
            self._handle_damage(rest)
        elif first == "condition":  # noqa: STRING_LITERAL
            self._handle_condition(rest)
        elif first == "dispel":  # noqa: STRING_LITERAL
            self._handle_dispel(rest)

    def _route_no_arg(self, first: str) -> None:
        """Handle subcommands that take no argument."""
        if first == "show":  # noqa: STRING_LITERAL
            self._handle_show()
        elif first == "price":  # noqa: STRING_LITERAL
            self._handle_price()
        elif first == "author":  # noqa: STRING_LITERAL
            self._handle_author()
        elif first == "discard":  # noqa: STRING_LITERAL
            self._handle_discard()

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _get_sheet(self) -> CharacterSheet:
        """Return the caller's CharacterSheet."""
        return self.caller.sheet_data

    def _get_draft(self) -> TechniqueDraft:
        """Return the caller's active TechniqueDraft or raise CommandError."""
        from world.magic.exceptions import NoActiveTechniqueDraft  # noqa: PLC0415
        from world.magic.services.technique_draft import get_active_draft  # noqa: PLC0415

        try:
            return get_active_draft(self._get_sheet())
        except NoActiveTechniqueDraft as exc:
            raise CommandError(exc.user_message) from exc

    @staticmethod
    def _parse_simple_kwargs(args: str) -> dict[str, str]:
        """Parse space-delimited ``key=value`` tokens into a string dict."""
        out: dict[str, str] = {}
        for token in args.split():
            if "=" in token:
                key, _, value = token.partition("=")
                out[key.lower()] = value
        return out

    @staticmethod
    def _int_required(value: str, label: str) -> int:
        """Parse *value* as int; raise ``CommandError`` on failure."""
        try:
            return int(value)
        except (ValueError, TypeError) as exc:
            msg = f"'{label}' must be an integer."
            raise CommandError(msg) from exc

    @staticmethod
    def _damage_size_required(value: str) -> int:
        """Parse *value* as the name of a damage size (``large``); raise ``CommandError`` if not.

        Only the sizes staff may author are accepted (a size above Major is reached through a
        vow's size step, never authored).
        """
        from world.checks.constants import AUTHORABLE_SIZE_CEILING, ModifierSize  # noqa: PLC0415

        sizes = {
            size.label.lower(): size.value
            for size in ModifierSize
            if size <= AUTHORABLE_SIZE_CEILING
        }
        return sizes[parse_choice("size", value, list(sizes))]

    def _split_payload_action(self, rest: str, usage: str) -> tuple[str, str]:
        """Split a ``<subverb> add|remove …`` payload command into (action, args).

        The payload handlers (grant/damage/condition/dispel) share an identical
        skeleton: tokenize the first word as ``add``/``remove``, keep the remainder
        as args, and raise ``CommandError`` with *usage* when empty. Centralizing
        it keeps the four handlers from duplicating the split + usage guard.
        """
        tokens = rest.split(None, 1)
        if not tokens:
            raise CommandError(usage)
        action = tokens[0].lower()
        args = tokens[1].strip() if len(tokens) > 1 else ""
        return action, args

    def _remove_payload_row(
        self, rest: str, *, remove_fn: Callable[[int], None], label: str
    ) -> None:
        """Handle the ``<subverb> remove <row-id>`` branch for a payload handler.

        Shared by every payload add/remove handler: parse the row id, call the
        per-kind *remove_fn*, and confirm to the caller. *label* names the row
        kind in the confirmation message (e.g. "Applied condition", "Dispel row").
        """
        row_id = self._int_required(rest.strip(), "row-id")
        remove_fn(row_id)
        self.caller.msg(f"{label} #{row_id} removed.")

    @staticmethod
    def _float_required(value: str, label: str) -> float:
        """Parse *value* as float; raise ``CommandError`` on failure."""
        try:
            return float(value)
        except (ValueError, TypeError) as exc:
            msg = f"'{label}' must be a number."
            raise CommandError(msg) from exc

    # ------------------------------------------------------------------
    # Subcommand handlers
    # ------------------------------------------------------------------

    def _handle_draft(self, rest: str) -> None:
        """Start or replace the caller's draft."""
        from world.magic.services.technique_draft import start_technique_draft  # noqa: PLC0415

        name = rest.strip()
        if not name:
            msg = "Usage: gm technique draft <name>"
            raise CommandError(msg)
        draft = start_technique_draft(self._get_sheet(), name=name)
        self.caller.msg(f"Draft started: '{draft.name}'. Use |wgm technique set|n to configure it.")

    @staticmethod
    def _draft_grant_lines(draft: TechniqueDraft) -> list[str]:
        """Render one status line per capability-grant row on *draft*."""
        return [
            f"  Grant [{idx}]: {g.capability}  base={g.base_value}  mult={g.intensity_multiplier}"
            for idx, g in enumerate(draft.capability_grants.all().select_related("capability"), 1)
        ]

    @staticmethod
    def _draft_damage_lines(draft: TechniqueDraft) -> list[str]:
        """Render one status line per damage-profile row on *draft*."""
        return [
            f"  Damage [{idx}]: {p.damage_type}  size={p.damage_size_label}"
            for idx, p in enumerate(draft.damage_profiles.all().select_related("damage_type"), 1)
        ]

    @staticmethod
    def _draft_condition_lines(draft: TechniqueDraft) -> list[str]:
        """Render one status line per applied-condition row on *draft*."""
        lines = []
        for idx, c in enumerate(draft.applied_conditions.all().select_related("condition"), 1):
            dur_text = f"  duration={c.base_duration_rounds}" if c.base_duration_rounds else ""
            lines.append(
                f"  Condition [{idx}]: {c.condition}  severity={c.base_severity}{dur_text}"
            )
        return lines

    @staticmethod
    def _draft_dispel_lines(draft: TechniqueDraft) -> list[str]:
        """Render one status line per removed-condition (dispel) row on *draft*."""
        lines = []
        for idx, d in enumerate(draft.removed_conditions.all().select_related("condition"), 1):
            stacks_text = "all" if d.remove_all_stacks else "one"
            lines.append(
                f"  Dispel [{idx}]: removes {d.condition}  target={d.target_kind}"
                f"  minsl={d.minimum_success_level}  stacks={stacks_text}"
            )
        return lines

    def _draft_price_line(self, draft: TechniqueDraft) -> str:
        """Render the live price line, or an incomplete-draft notice when it can't price yet."""
        from world.magic.exceptions import TechniqueDraftIncomplete  # noqa: PLC0415
        from world.magic.services.technique_builder import (  # noqa: PLC0415
            StaffPolicy,
            enforce_policy,
        )
        from world.magic.services.technique_draft import draft_to_design  # noqa: PLC0415

        try:
            design = draft_to_design(draft)
            breakdown = enforce_policy(design, StaffPolicy(), self._get_sheet())
            budget_label = "|gwithin budget|n" if breakdown.within_budget else "|rover budget|n"
            return f"  |wPrice:|n {breakdown.total_cost}/{breakdown.budget} ({budget_label})"
        except TechniqueDraftIncomplete:
            return "  |wPrice:|n (incomplete: set all required fields to preview)"

    def _handle_show(self) -> None:
        """Render the caller's current draft plus a live price line."""
        draft = self._get_draft()
        tier_text = str(draft.tier) if draft.tier is not None else "(unset)"
        lines = [
            f"|wTechnique Draft:|n {draft.name or '(unnamed)'}",
            f"  Description : {draft.description or '(none)'}",
            f"  Gift        : {draft.gift or '(unset)'}",
            f"  Effect type : {draft.effect_type or '(unset)'}",
            f"  Category    : {draft.action_category or '(unset)'}",
            f"  Tier        : {tier_text}",
            f"  Intensity   : {draft.intensity}",
            f"  Control     : {draft.control}",
            f"  Anima cost  : {draft.anima_cost}",
        ]
        restrictions = list(draft.restrictions.all())
        if restrictions:
            lines.append(f"  Restrictions: {', '.join(str(r) for r in restrictions)}")
        lines.extend(self._draft_grant_lines(draft))
        lines.extend(self._draft_damage_lines(draft))
        lines.extend(self._draft_condition_lines(draft))
        lines.extend(self._draft_dispel_lines(draft))
        lines.append(self._draft_price_line(draft))
        self.caller.msg("\n".join(lines))

    def _handle_set(self, rest: str) -> None:
        """Set one or more draft fields via ``key=value`` tokens."""
        from world.magic.services.technique_draft import set_draft_fields  # noqa: PLC0415

        if not rest:
            msg = "Usage: gm technique set <field>=<value> [<field>=<value> …]"
            raise CommandError(msg)
        parsed = self._parse_set_kwargs(rest)
        fields = self._resolve_set_fields(parsed)
        draft = self._get_draft()
        set_draft_fields(draft, **fields)
        self.caller.msg(f"Draft updated: {', '.join(sorted(fields))}.")

    def _parse_set_kwargs(self, args: str) -> dict[str, str]:
        """Parse the ``set`` arg string.

        ``name`` and ``description`` consume the remainder of the line (so
        they may contain spaces).  All other fields are single whitespace-delimited
        tokens.
        """
        out: dict[str, str] = {}
        tokens = args.split()
        idx = 0
        while idx < len(tokens):
            token = tokens[idx]
            if "=" not in token:
                idx += 1
                continue
            key, _, value = token.partition("=")
            key = key.lower()
            if key in ("name", "description"):
                # Consume the rest of the line so values may contain spaces.
                out[key] = " ".join([value, *tokens[idx + 1 :]]).strip()
                break
            out[key] = value
            idx += 1
        return out

    def _simple_fk_fields(self) -> dict:
        """Field name -> (model, human label) for the plain name-or-id lookups."""
        from world.magic.models import EffectType, Gift  # noqa: PLC0415

        return {
            "gift": (Gift, "gift"),
            "effect_type": (EffectType, "effect type"),
        }

    def _resolve_set_fields(self, parsed: dict[str, str]) -> dict:
        """Translate string-keyed tokens into typed model field kwargs."""
        simple_fk_fields = self._simple_fk_fields()

        fields: dict = {}
        for key, value in parsed.items():
            if key not in _SET_FIELDS:
                msg = f"Unknown field '{key}'. Valid fields: {', '.join(sorted(_SET_FIELDS))}"
                raise CommandError(msg)
            if key in ("name", "description"):
                fields[key] = value
            elif key in simple_fk_fields:
                model, label = simple_fk_fields[key]
                fields[key] = self.resolve_by_name_or_id(
                    model, value, not_found_msg=f"No {label} found for '{value}'."
                )
            elif key == "consequence_pool":  # noqa: STRING_LITERAL
                fields["consequence_pool"] = self._resolve_consequence_pool_field(value)
            elif key == "action_category":  # noqa: STRING_LITERAL
                fields["action_category"] = self._resolve_action_category(value)
            elif key in ("tier", "intensity", "control", "anima_cost"):
                fields[key] = self._int_required(value, key)
        if not fields:
            msg = "No valid fields found. Usage: gm technique set <field>=<value> …"
            raise CommandError(msg)
        return fields

    def _resolve_consequence_pool_field(self, value: str) -> ConsequencePool:
        """Resolve a `set consequence_pool=<name or id>` token to a catalog ConsequencePool.

        Matches against the union of the magic AND combat catalogs (#1995) — the
        `set` command doesn't know the draft's action_category ordering (it may be
        set before or after this call), so it mirrors the listing endpoint's flat,
        category-agnostic list. `resolve_cast_action_template` is the seam that
        enforces the chosen flavor matches the technique's action_category, at
        `author` time.
        """
        from actions.models import ConsequencePool  # noqa: PLC0415
        from world.magic.services.technique_builder import (  # noqa: PLC0415
            get_combat_offense_catalog,
            get_technique_cast_catalog,
        )

        magic_catalog_ids = list(get_technique_cast_catalog().values_list("pk", flat=True))
        combat_catalog_ids = list(get_combat_offense_catalog().values_list("pk", flat=True))
        catalog_ids = magic_catalog_ids + combat_catalog_ids
        return self.resolve_by_name_or_id(
            ConsequencePool,
            value,
            not_found_msg=f"No catalog consequence pool found for '{value}'.",
            pk__in=catalog_ids,
        )

    def _resolve_action_category(self, value: str) -> str:
        """Validate and return a normalised ActionCategory string."""
        from actions.constants import ActionCategory  # noqa: PLC0415

        valid = {c.value for c in ActionCategory}
        if value.lower() not in valid:
            msg = f"Invalid action_category '{value}'. Valid: {', '.join(sorted(valid))}"
            raise CommandError(msg)
        return value.lower()

    def _handle_restrict(self, rest: str) -> None:
        """Add or remove a Restriction from the draft."""
        from world.magic.models import Restriction  # noqa: PLC0415
        from world.magic.services.technique_draft import (  # noqa: PLC0415
            add_draft_restriction,
            remove_draft_restriction,
        )

        tokens = rest.split(None, 1)
        action_part = tokens[0].lower() if tokens else ""
        name_part = tokens[1].strip() if len(tokens) > 1 else ""
        if not action_part or not name_part:
            msg = "Usage: gm technique restrict add|remove <name or id>"
            raise CommandError(msg)
        action, name = action_part, name_part
        if action not in ("add", "remove"):
            msg = "Usage: gm technique restrict add|remove <name or id>"
            raise CommandError(msg)
        draft = self._get_draft()
        restriction = self.resolve_by_name_or_id(
            Restriction, name, not_found_msg=f"No restriction found for '{name}'."
        )
        if action == "add":  # noqa: STRING_LITERAL
            add_draft_restriction(draft, restriction)
            self.caller.msg(f"Restriction '{restriction}' added.")
        else:
            remove_draft_restriction(draft, restriction)
            self.caller.msg(f"Restriction '{restriction}' removed.")

    def _handle_grant(self, rest: str) -> None:
        """Add or remove a capability grant from the draft."""
        from world.conditions.models import CapabilityType  # noqa: PLC0415
        from world.magic.services.technique_draft import (  # noqa: PLC0415
            add_draft_capability_grant,
            remove_draft_capability_grant,
        )

        usage = (
            "Usage: gm technique grant add capability=<n> base=<n> mult=<f>"
            " | gm technique grant remove <row-id>"
        )
        action, args = self._split_payload_action(rest, usage)
        draft = self._get_draft()

        if action == "add":  # noqa: STRING_LITERAL
            kw = self._parse_simple_kwargs(args)
            if "capability" not in kw:  # noqa: STRING_LITERAL
                msg = "Missing 'capability=<name or id>'."
                raise CommandError(msg)
            capability = self.resolve_by_name_or_id(
                CapabilityType,
                kw["capability"],
                not_found_msg=f"No capability type found for '{kw['capability']}'.",
            )
            base = self._int_required(kw.get("base", "0"), "base")
            mult = self._float_required(kw.get("mult", "0"), "mult")
            row = add_draft_capability_grant(
                draft,
                capability=capability,
                base_value=base,
                intensity_multiplier=mult,
            )
            self.caller.msg(
                f"Capability grant added [#{row.pk}]: {capability}  base={base}  mult={mult}"
            )
        elif action == "remove":  # noqa: STRING_LITERAL
            self._remove_payload_row(
                args, remove_fn=remove_draft_capability_grant, label="Capability grant"
            )
        else:
            msg = "Usage: gm technique grant add|remove …"
            raise CommandError(msg)

    def _handle_damage(self, rest: str) -> None:
        """Add or remove a damage profile from the draft."""
        from world.conditions.models import DamageType  # noqa: PLC0415
        from world.magic.services.technique_draft import (  # noqa: PLC0415
            add_draft_damage_profile,
            remove_draft_damage_profile,
        )

        usage = (
            "Usage: gm technique damage add type=<n> size=<size name>"
            " | gm technique damage remove <row-id>"
        )
        action, args = self._split_payload_action(rest, usage)
        draft = self._get_draft()

        if action == "add":  # noqa: STRING_LITERAL
            kw = self._parse_simple_kwargs(args)
            if "type" not in kw:  # noqa: STRING_LITERAL
                msg = "Missing 'type=<name or id>'."
                raise CommandError(msg)
            damage_type = self.resolve_by_name_or_id(
                DamageType,
                kw["type"],
                not_found_msg=f"No damage type found for '{kw['type']}'.",
            )
            size = self._damage_size_required(kw.get("size", ""))
            row = add_draft_damage_profile(draft, damage_type=damage_type, damage_size=size)
            self.caller.msg(
                f"Damage profile added [#{row.pk}]: {damage_type}  size={row.damage_size_label}"
            )
        elif action == "remove":  # noqa: STRING_LITERAL
            self._remove_payload_row(
                args, remove_fn=remove_draft_damage_profile, label="Damage profile"
            )
        else:
            msg = "Usage: gm technique damage add|remove …"
            raise CommandError(msg)

    def _handle_condition(self, rest: str) -> None:
        """Add or remove an applied condition from the draft."""
        from world.conditions.models import ConditionTemplate  # noqa: PLC0415
        from world.magic.services.technique_draft import (  # noqa: PLC0415
            add_draft_applied_condition,
            remove_draft_applied_condition,
        )

        usage = (
            "Usage: gm technique condition add template=<n> severity=<n> [duration=<n>]"
            " | gm technique condition remove <row-id>"
        )
        action, args = self._split_payload_action(rest, usage)
        draft = self._get_draft()

        if action == "add":  # noqa: STRING_LITERAL
            kw = self._parse_simple_kwargs(args)
            if "template" not in kw:  # noqa: STRING_LITERAL
                msg = "Missing 'template=<name or id>'."
                raise CommandError(msg)
            condition = self.resolve_by_name_or_id(
                ConditionTemplate,
                kw["template"],
                not_found_msg=f"No condition template found for '{kw['template']}'.",
            )
            severity = self._int_required(kw.get("severity", "1"), "severity")
            duration: int | None = None
            if "duration" in kw:  # noqa: STRING_LITERAL
                duration = self._int_required(kw["duration"], "duration")
            row = add_draft_applied_condition(
                draft,
                condition=condition,
                base_severity=severity,
                base_duration_rounds=duration,
            )
            self.caller.msg(
                f"Applied condition added [#{row.pk}]: {condition}  severity={severity}"
            )
        elif action == "remove":  # noqa: STRING_LITERAL
            self._remove_payload_row(
                args, remove_fn=remove_draft_applied_condition, label="Applied condition"
            )
        else:
            msg = "Usage: gm technique condition add|remove …"
            raise CommandError(msg)

    def _handle_dispel(self, rest: str) -> None:
        """Add or remove a removed-condition (dispel) row from the draft (#1585)."""
        from world.conditions.models import ConditionTemplate  # noqa: PLC0415
        from world.magic.models.techniques import ConditionTargetKind  # noqa: PLC0415
        from world.magic.services.technique_draft import (  # noqa: PLC0415
            add_draft_removed_condition,
            remove_draft_removed_condition,
        )

        usage = (
            "Usage: gm technique dispel add template=<n> [target=self|ally|enemy]"
            " [minsl=<n>] [allstacks=yes|no] | gm technique dispel remove <row-id>"
        )
        action, args = self._split_payload_action(rest, usage)
        draft = self._get_draft()

        if action == "add":  # noqa: STRING_LITERAL
            kw = self._parse_simple_kwargs(args)
            if "template" not in kw:  # noqa: STRING_LITERAL
                msg = "Missing 'template=<name or id>'."
                raise CommandError(msg)
            condition = self.resolve_by_name_or_id(
                ConditionTemplate,
                kw["template"],
                not_found_msg=f"No condition template found for '{kw['template']}'.",
            )
            target_map = {
                "self": ConditionTargetKind.SELF,
                "ally": ConditionTargetKind.ALLY,
                "enemy": ConditionTargetKind.ENEMY,
            }
            target_str = kw.get("target", "self").lower()  # noqa: STRING_LITERAL
            if target_str not in target_map:
                msg = f"Invalid target='{target_str}' (use self|ally|enemy)."
                raise CommandError(msg)
            target_kind = target_map[target_str]
            min_sl = self._int_required(kw.get("minsl", "1"), "minsl")  # noqa: STRING_LITERAL
            allstacks_str = kw.get("allstacks", "yes").lower()  # noqa: STRING_LITERAL
            if allstacks_str not in {"yes", "no"}:
                msg = f"Invalid allstacks='{allstacks_str}' (use yes|no)."
                raise CommandError(msg)
            remove_all_stacks = allstacks_str == "yes"  # noqa: STRING_LITERAL
            row = add_draft_removed_condition(
                draft,
                condition=condition,
                target_kind=target_kind,
                minimum_success_level=min_sl,
                remove_all_stacks=remove_all_stacks,
            )
            self.caller.msg(
                f"Dispel row added [#{row.pk}]: removes {condition}  target={target_str}"
                f"  minsl={min_sl}  allstacks={allstacks_str}"
            )
        elif action == "remove":  # noqa: STRING_LITERAL
            self._remove_payload_row(
                args, remove_fn=remove_draft_removed_condition, label="Dispel row"
            )
        else:
            msg = "Usage: gm technique dispel add|remove …"
            raise CommandError(msg)

    def _handle_price(self) -> None:
        """Show a live budget breakdown for the current draft."""
        from world.magic.exceptions import TechniqueDraftIncomplete  # noqa: PLC0415
        from world.magic.services.technique_builder import (  # noqa: PLC0415
            StaffPolicy,
            enforce_policy,
        )
        from world.magic.services.technique_draft import draft_to_design  # noqa: PLC0415

        draft = self._get_draft()
        try:
            design = draft_to_design(draft)
        except TechniqueDraftIncomplete as exc:
            raise CommandError(exc.user_message) from exc

        breakdown = enforce_policy(design, StaffPolicy(), self._get_sheet())
        lines = [f"|wPrice breakdown for '{design.name}' (Tier {design.tier}):|n"]
        lines.extend(f"  {line.label}: {line.power_cost}" for line in breakdown.lines)
        lines.append(f"  Gross: {breakdown.gross_cost}")
        if breakdown.refund:
            lines.append(f"  Restriction refund: -{breakdown.refund}")
        budget_label = "|gwithin budget|n" if breakdown.within_budget else "|rover budget|n"
        lines.append(f"  |wTotal: {breakdown.total_cost}/{breakdown.budget}|n ({budget_label})")
        self.caller.msg("\n".join(lines))

    def _handle_author(self) -> None:
        """Author the technique via the staff path; discard draft on success."""
        from actions.definitions.technique_authoring import AuthorTechniqueAction  # noqa: PLC0415
        from world.magic.exceptions import TechniqueDraftIncomplete  # noqa: PLC0415
        from world.magic.services.technique_draft import (  # noqa: PLC0415
            discard_draft,
            draft_to_design,
        )

        draft = self._get_draft()
        try:
            design = draft_to_design(draft)
        except TechniqueDraftIncomplete as exc:
            raise CommandError(exc.user_message) from exc

        result = AuthorTechniqueAction().run(actor=self.caller, design=design, as_staff=True)
        if result.message:
            self.caller.msg(result.message)
        if result.success:
            discard_draft(self._get_sheet())

    def _handle_discard(self) -> None:
        """Delete the caller's current draft."""
        from world.magic.services.technique_draft import discard_draft  # noqa: PLC0415

        discard_draft(self._get_sheet())
        self.caller.msg("Draft discarded.")
