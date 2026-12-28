from dataclasses import replace
from typing import TYPE_CHECKING

from evennia.utils.utils import iter_to_str

from flows.consts import GLANCE_MODE
from flows.object_states.base_state import NO_DESCRIPTION_LINE, BaseState
from flows.object_states.character_look import (
    UNHURT,
    CharacterLookParts,
    format_character_look,
    markings_line,
    read_details,
)
from world.forms.types import NOTHING_REVEALED, AppearanceReveal, OddityLine
from world.items.services.appearance import visible_worn_items_for

if TYPE_CHECKING:
    from collections.abc import Iterable

    from evennia.objects.models import ObjectDB

    from commands.types import Kwargs
    from world.character_sheets.models import CharacterSheet
    from world.conditions.models import ConditionInstance
    from world.forms.services.appearance import FaceRead


class CharacterState(BaseState):
    """CharacterState represents the state for character objects."""

    def get_categories(self) -> dict:
        # For now, no extra character-specific categories.
        return {}

    # ------------------------------------------------------------------
    # Identity rendering (#1109) — the look / room-contents / examine name
    # ------------------------------------------------------------------

    def _base_display_name(self, looker_state: "BaseState | None") -> str:
        """Render this character's presented persona, resolved per viewer (#1109).

        The active face renders by real name to its owner and for any named-public face; a viewer
        who has discovered an anonymous face sees the reveal ("Mask (Real)"); otherwise an
        anonymous face renders as a composed sdesc ("a man wearing a stag mask"). Falls back to the
        default name when there is no sheet/persona (NPCs, objects mid-setup).
        """
        resolved = self._presented_persona_name(looker_state)
        if resolved is not None:
            return resolved
        return super()._base_display_name(looker_state)

    def _presented_persona_name(self, looker_state: "BaseState | None") -> str | None:
        from world.scenes.models import Persona  # noqa: PLC0415
        from world.scenes.persona_display import resolve_display_for_viewer  # noqa: PLC0415
        from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

        sheet = self.obj.character_sheet
        if sheet is None:
            return None
        try:
            persona = active_persona_for_sheet(sheet)
        except Persona.DoesNotExist:
            return None
        is_looker = isinstance(looker_state, CharacterState)
        name, _is_discovered = resolve_display_for_viewer(
            persona,
            viewer_sheet=looker_state._viewer_sheet() if is_looker else None,  # noqa: SLF001
            is_staff=looker_state._viewer_is_staff() if is_looker else False,  # noqa: SLF001
        )
        return name

    def _viewer_sheet(self) -> "CharacterSheet | None":
        """The looker's own sheet: the one character whose discoveries and sight count (#4413).

        Never the account's other characters. ``sheet_data`` is a reverse one-to-one Django
        caches on the object, so a room listing reads it once per look, not once per occupant.
        """
        return self.obj.character_sheet

    def _viewer_is_staff(self) -> bool:
        """Whether the looker's account is staff (#1279 — universal identity-sight)."""
        account = self.obj.db_account
        return bool(account and account.is_staff)

    def get_display_desc(
        self,
        mode: str = "look",
        looker: "BaseState | object | None" = None,
        **kwargs: "Kwargs",
    ) -> str:
        """The description, or nothing when the looker hasn't seen through the face (#4030).

        A mask or a kit disguise must not leak prose that names height, scars or hair;
        ``look`` and the character sheet follow the same rule
        (``written_description_revealed_to_viewer``, #1325, #5403). ``looker`` is typed like
        the sibling ``get_display_worn``/``get_display_markings`` display components — it
        arrives via ``return_appearance``'s ``**kwargs`` and isn't always a ``BaseState``.

        A viewer who hasn't seen through the face reads the mask's own description in its
        place (#4033), empty when its player wrote none; the worn items and markings are
        separate display components and stay appended.
        """
        if mode == GLANCE_MODE:
            return ""
        if not self._written_description_revealed_to(looker):
            return self._mask_description()
        return super().get_display_desc(mode=mode, **kwargs)

    def _mask_description(self) -> str:
        from world.scenes.models import Persona  # noqa: PLC0415
        from world.scenes.persona_display import mask_description  # noqa: PLC0415
        from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

        sheet = self.obj.character_sheet
        if sheet is None:
            return ""
        try:
            return mask_description(active_persona_for_sheet(sheet))
        except Persona.DoesNotExist:
            return ""

    def _written_description_revealed_to(self, looker: "BaseState | object | None") -> bool:
        from world.scenes.models import Persona  # noqa: PLC0415
        from world.scenes.persona_display import (  # noqa: PLC0415
            written_description_revealed_to_viewer,
        )
        from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

        if looker is not None and hasattr(looker, "obj") and looker.obj == self.obj:
            return True
        sheet = self.obj.character_sheet
        if sheet is None:
            return True
        try:
            persona = active_persona_for_sheet(sheet)
        except Persona.DoesNotExist:
            # A sheet with no persona at all has no mask to protect -- reveal, matching
            # ``_presented_persona_name`` above, which falls back the same way (#4030 review).
            return True
        is_looker = isinstance(looker, CharacterState)
        return written_description_revealed_to_viewer(
            persona,
            viewer_sheet=looker._viewer_sheet() if is_looker else None,  # noqa: SLF001
            is_staff=looker._viewer_is_staff() if is_looker else False,  # noqa: SLF001
        )

    # ------------------------------------------------------------------
    # Permission helpers
    # ------------------------------------------------------------------

    def can_move(
        self,
        actor: "BaseState | None" = None,
        dest: "BaseState | None" = None,
    ) -> bool:
        """Return True only if ``actor`` is moving themselves to ``dest``."""

        if actor is not self:
            return False
        return super().can_move(actor=actor, dest=dest)

    # ------------------------------------------------------------------
    # Appearance display components
    # ------------------------------------------------------------------

    def get_display_worn(
        self,
        looker: "BaseState | object | None" = None,
        **kwargs: "Kwargs",
    ) -> str:
        """Return the visible worn equipment as look-output text.

        Empty string when nothing visible is worn — the appearance template
        omits the section in that case.
        """
        observer = looker.obj if looker is not None and hasattr(looker, "obj") else None
        visible = visible_worn_items_for(self.obj, observer=observer)
        if not visible:
            return ""
        # A robe covers the torso and both arms: one row for each, one item to name.
        worn = {v.item_instance.pk: v.item_instance.display_name for v in visible}
        names = iter_to_str(list(worn.values()), endsep=", and")
        return f"|wWearing:|n {names}."

    def marking_lines(
        self,
        looker: "BaseState | object | None" = None,
        reveal: AppearanceReveal = NOTHING_REVEALED,
        face: "FaceRead | None" = None,
    ) -> list[OddityLine]:
        """The visible body markings (#2985), each saying whether it was seen through.

        Visibility (coverage, hiding, disguise/overlay resolution) is entirely
        ``visible_markings_for``'s contract. A marking is ``revealed`` when it is a
        hidden one ``reveal`` found (#5403). ``face`` is the face worn now, from a caller
        that has read it.
        """
        from world.forms.services.markings import (  # noqa: PLC0415
            marking_detail_key,
            visible_markings_for,
        )

        observer = looker.obj if looker is not None and hasattr(looker, "obj") else None
        visible = visible_markings_for(
            self.obj,
            observer=observer,
            reveal=reveal,
            markings=face.markings if face is not None else None,
        )
        lines: list[OddityLine] = []
        for marking in visible:
            key = marking_detail_key(marking.pk)
            text = f"{marking.name} ({marking.get_body_region_display().lower()})"
            lines.append(OddityLine(key, text, revealed=key in reveal.keys))
        return lines

    def get_display_markings(
        self,
        looker: "BaseState | object | None" = None,
        reveal: AppearanceReveal = NOTHING_REVEALED,
        **kwargs: "Kwargs",
    ) -> str:
        """Return the visible body markings as look-output text (#2985).

        Empty string when nothing is visible, so the look leaves the section out,
        matching ``get_display_worn``. A hidden marking ``reveal`` found is drawn
        in parentheses, as every detail seen through is (#5403).
        """
        return markings_line(self.marking_lines(looker=looker, reveal=reveal))

    def get_display_health(self) -> str:
        """How hurt the character looks: the wound band, or unhurt (#5403)."""
        from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

        from world.vitals.constants import WOUND_DESCRIPTIONS  # noqa: PLC0415

        sheet = self.obj.character_sheet
        if sheet is None:
            return UNHURT
        try:
            vitals = sheet.vitals
        except ObjectDoesNotExist:
            return UNHURT
        # The top WOUND_DESCRIPTIONS band is the unhurt one; only a lower band is named.
        if vitals.health_percentage >= WOUND_DESCRIPTIONS[0][0]:
            return UNHURT
        return vitals.wound_description

    def get_display_status(
        self,
        looker: "BaseState | object | None" = None,
        reveal: AppearanceReveal | None = None,
        face: "FaceRead | None" = None,
        **kwargs: "Kwargs",
    ) -> str:
        """Return a narrative status line from fatigue and conditions.

        Composes, in order: the worst non-FRESH fatigue zone across the three
        pools, and the observer text of each visible active condition
        (priority-ordered). Wounds are the health line (``get_display_health``).
        A Mage Scar is never listed here: its line sits under Oddities, where
        clothing and a persona can hide it (#5403). How corruption looks on the body
        follows the same concealment, until ``reveal`` (left None, what an earlier look
        found) turns it up; a trigger the corruption sets off is not hidden. ``face`` is the face a
        caller has already read for this look, whose conditions are reused. Returns
        ``""`` when there is nothing to report — the look then leaves the section out, matching
        ``get_display_worn``.

        All reads go through the character's identity-mapped ``CharacterSheet``
        and its cached relations; no rows are created on look. A character looking
        at themselves is not told of a condition they do not know of.
        """
        from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

        from actions.constants import ActionCategory  # noqa: PLC0415
        from world.fatigue.constants import FatigueZone  # noqa: PLC0415
        from world.fatigue.services import get_fatigue_zone  # noqa: PLC0415
        from world.magic.services.sight_reading import corruption_kept_from  # noqa: PLC0415

        try:
            sheet = self.obj.sheet_data
        except ObjectDoesNotExist:
            return ""

        clauses: list[str] = []

        # Depletion — ONE clause for the whole tired/hungry family, worst-wins
        # (#2853 ruling: one wounds line + one depletion line, never a clause
        # per condition — per-condition listing reads as spam). Candidates:
        # the worst fatigue zone across the three pools, and Ravenous hunger.
        # Fatigue reads only an existing pool (never create one on look).
        zone_order = [
            FatigueZone.FRESH,
            FatigueZone.STRAINED,
            FatigueZone.TIRED,
            FatigueZone.OVEREXERTED,
            FatigueZone.EXHAUSTED,
        ]
        worst_rank = 0
        fatigue_pool = sheet.fatigue_or_none
        if fatigue_pool is not None:
            for category in ActionCategory.values:
                worst_rank = max(worst_rank, zone_order.index(get_fatigue_zone(sheet, category)))
        depletion_clause = str(zone_order[worst_rank].label).lower() if worst_rank > 0 else ""

        # Visible conditions, most prominent first. Ravenous folds into the
        # depletion pick instead of listing separately: deep hunger (severity
        # 3+, PLACEHOLDER) outranks any tiredness wording.
        looking_at_self = looker is not None and hasattr(looker, "obj") and looker.obj == self.obj
        active = _without_mage_scars(self.obj.conditions.current(), face)
        reveal = reveal if reveal is not None else self._viewer_reveal(looker, sheet)
        if face is not None:
            unseen = corruption_kept_from(
                sheet,
                reveal,
                persona=face.persona,
                active=face.conditions,
                read_hidden=lambda: face.hidden_rows,
            )
        else:
            unseen = corruption_kept_from(sheet, reveal)
        visible = sorted(
            (
                c
                for c in active
                if c.condition.is_visible_to_others
                and (c.is_aware or not looking_at_self)
                and c.condition_id not in unseen
            ),
            key=lambda c: c.condition.display_priority,
            reverse=True,
        )
        depletion_clause = _fold_ravenous_into_depletion(visible, depletion_clause)
        if depletion_clause:
            clauses.append(depletion_clause)
        # Each condition's clause is its current stage's own line where staff wrote one
        # (#5563), and the condition's line otherwise.
        clauses.extend(
            c.observer_clause
            for c in visible
            if not _is_ravenous_condition(c) and c.observer_clause
        )

        if not clauses:
            return ""
        # A condition's own text often ends in a full stop; the line adds the one it needs.
        clauses = [clause.rstrip(".") for clause in clauses]
        return f"|wStatus:|n {iter_to_str(clauses, endsep=', and')}."

    def get_display_allegiance(
        self,
        looker: "BaseState | object | None" = None,
        **kwargs: "Kwargs",
    ) -> str:
        """The active hold on this NPC, its fade, and what the looker can do about it (#4091).

        PLACEHOLDER system prose: ``<Condition> (<stage>), from <source>: <time left>.``,
        then, when the looker can act on it, a second line: ``You can: <verb>, <verb>,
        ...``. Returns ``""`` when there is no active allegiance hold
        (``allegiance_instance_on``), or when the hold's condition is not
        ``is_visible_to_others`` and the looker is not the hold's own source.

        Every verb reuses the SAME predicate that gates the live command, never a
        parallel check: ``settle`` shows for persona-backed targets only (ruling
        R2); ``sway dismiss`` and ``sway retain``/``companion promote`` show only for the
        looker who sourced the hold, gated by ``actor_holds_sway_present`` (the
        shared predicate the ``sway dismiss``/``sway retain`` telnet verbs and the
        ``send_away``/``charm_asset`` action prerequisites consult) and, for a
        nameless charmed NPC, ``bind_window_open`` (the same predicate
        ``companion promote`` and ``promote_summon_to_companion`` consult).
        ``cast <technique> at`` is offered to anyone who can see the hold at all —
        the placeholder stands in for whichever technique the looker would pick.
        Names come from personas (``get_display_name`` / ``persona_names_for_sheets``),
        never ``str(participant)``.
        """
        from world.npc_services.allegiance import designating_instance  # noqa: PLC0415

        # The character's own condition rows, so a repeat look reads nothing (#5403).
        instance = designating_instance(self.obj.conditions.current())
        if instance is None:
            return ""

        looker_obj = looker.obj if looker is not None and hasattr(looker, "obj") else None
        is_source = looker_obj is not None and instance.source_character_id == looker_obj.pk
        if not instance.condition.is_visible_to_others and not is_source:
            return ""
        if looker_obj == self.obj and not instance.is_aware:
            return ""

        line = _allegiance_hold_line(instance)
        if looker_obj is None:
            return line

        target_name = self.get_display_name(looker=looker, **kwargs).lower()
        # BaseState.obj type-hints ArxTypeclass (the typeclasses), not ObjectDB, though
        # every real instance is ObjectDB-backed -- same known gap as ItemState's
        # constructor call in service_functions/outfits.py.
        verb_prefixes = _allegiance_verb_prefixes(
            self.obj,
            instance,
            looker_obj,  # ty: ignore[invalid-argument-type]
            is_source=is_source,
        )
        verb_prefixes.append("cast <technique> at")
        verbs_text = ", ".join(f"{prefix} {target_name}" for prefix in verb_prefixes)
        return f"{line}\nYou can: {verbs_text}"

    def _viewer_reveal(
        self,
        looker: "BaseState | object | None",
        sheet: "CharacterSheet",
        *,
        face: "FaceRead | None" = None,
    ) -> AppearanceReveal:
        """What an earlier look found for ``looker`` about this face; never rolls (#5403)."""
        from world.forms.services.looks import glance_reveal  # noqa: PLC0415

        viewer = looker.obj.character_sheet if isinstance(looker, BaseState) else None
        if viewer is None:
            return NOTHING_REVEALED
        return glance_reveal(viewer, sheet, face=face)

    def appearance_parts(
        self,
        looker: "BaseState | object | None" = None,
        *,
        mode: str = "look",
        reveal: AppearanceReveal | None = None,
        face: "FaceRead | None" = None,
    ) -> CharacterLookParts | None:
        """What ``looker`` is shown of this character, or None for one with no sheet.

        ``reveal`` is what this viewer turned up. Left None, it is what an earlier look
        found, so reading a character here never rolls (#5403). A glance (``GLANCE_MODE``)
        holds the name, the details box and health alone. ``face`` is the face a caller has
        already read for this look.
        """
        from world.forms.services.appearance import FaceRead  # noqa: PLC0415

        sheet = self.obj.character_sheet
        if sheet is None:
            return None
        face = face or FaceRead(sheet)
        if reveal is None:
            reveal = self._viewer_reveal(looker, sheet, face=face)
        box, oddities = read_details(sheet, reveal=reveal, face=face)
        name = self.get_display_name(looker=looker)
        health = self.get_display_health()
        if mode == GLANCE_MODE:
            return CharacterLookParts(name=name, box=box, oddities=oddities, health=health)
        description = self.get_display_desc(mode=mode, looker=looker)
        return CharacterLookParts(
            name=name,
            box=box,
            oddities=oddities,
            health=health,
            description=description,
            description_written=bool(description) and description != NO_DESCRIPTION_LINE,
            status=self.get_display_status(looker=looker, reveal=reveal, face=face),
            allegiance=self.get_display_allegiance(looker=looker),
            wearing=self.get_display_worn(looker=looker),
            markings=self.marking_lines(looker=looker, reveal=reveal, face=face),
        )

    def return_appearance(
        self,
        mode: str = "look",
        **kwargs: "Kwargs",
    ) -> str:
        """Render the character as ``looker`` (in ``**kwargs``) is shown it.

        A character with a sheet reads as ``appearance_parts``. One without a sheet has no
        body to describe: it reads as its name, description and the sections that need no
        sheet, and a glance reads its name alone.
        """
        from world.combat.services.encounter.participant import (  # noqa: PLC0415
            FALLEN_MARK,
            fallen_opponents,
        )

        mark = FALLEN_MARK if fallen_opponents([self.obj]) else ""
        parts = self.appearance_parts(kwargs.get("looker"), mode=mode)
        if parts is not None:
            parts = replace(parts, name=f"{parts.name}{mark}")
            return self.format_appearance(format_character_look(parts), **kwargs)
        sections = [f"{self.get_display_name(**kwargs)}{mark}"]
        if mode != GLANCE_MODE:
            sections += [
                self.get_display_desc(mode=mode, **kwargs),
                self.get_display_status(looker=kwargs.get("looker")),
                self.get_display_allegiance(**kwargs),
                self.get_display_worn(**kwargs),
                self.get_display_markings(looker=kwargs.get("looker")),
            ]
        appearance = "\n".join(section for section in sections if section)
        return self.format_appearance(appearance, **kwargs)


def _allegiance_hold_line(instance: "ConditionInstance") -> str:
    """``<Condition> (<stage>), from <source>: <time left>.`` (#4091).

    The stage parenthetical is omitted for a hold with no ``current_stage``
    (Charmed/Calm have no progression); the source clause is omitted for a
    hold with no ``source_character`` (never expected in practice, but the
    FK is nullable).
    """
    condition = instance.condition
    stage = instance.current_stage
    stage_part = ""
    if stage is not None:
        stage_text = f"{stage.name}, stage {stage.stage_order} of {len(condition.cached_stages)}"
        stage_part = f" ({stage_text})"
    source_name = _allegiance_source_name(instance)
    from_part = f", from {source_name}" if source_name else ""
    time_text = _allegiance_time_text(instance)
    return f"{condition.name}{stage_part}{from_part}: {time_text}."


def _allegiance_verb_prefixes(
    obj: "ObjectDB",  # noqa: OBJECTDB_PARAM - the live NPC body being looked at
    instance: "ConditionInstance",
    looker_obj: "ObjectDB",  # noqa: OBJECTDB_PARAM - the looker's own character
    *,
    is_source: bool,
) -> list[str]:
    """Bare verb prefixes (no target name yet) the looker can act on this hold with.

    Every prefix reuses the SAME predicate that gates the live command, never a
    parallel check: ``sway settle`` shows for a persona-backed target only (ruling R2);
    ``sway retain``/``companion promote`` and ``sway dismiss`` show only for the looker who
    sourced the hold, gated by ``actor_holds_sway_present`` (the shared predicate
    the ``sway dismiss``/``sway retain`` telnet verbs and the ``send_away``/``charm_asset``
    action prerequisites consult) and, for a nameless charmed NPC,
    ``bind_window_open`` (the same predicate ``companion promote`` and
    ``promote_summon_to_companion`` consult). The caller appends ``cast
    <technique> at`` itself -- offered to anyone who can see the hold at all.
    """
    from world.conditions.constants import Allegiance  # noqa: PLC0415
    from world.npc_services.allegiance import (  # noqa: PLC0415
        ALLEGIANCE_HOLD_KINDS,
        actor_holds_sway_present,
    )

    prefixes: list[str] = []
    sheet = obj.character_sheet
    if sheet is not None:
        prefixes.append("sway settle")
    if is_source and instance.condition.sets_allegiance == Allegiance.ALLY_OF_CASTER:
        if sheet is not None:
            if actor_holds_sway_present(
                looker_obj,
                obj,
                kinds=frozenset({Allegiance.ALLY_OF_CASTER}),
                instances=[instance],
            ):
                prefixes.append("sway retain")
        elif _bind_window_open_for(obj):
            prefixes.append("companion promote")
    # No ``instances=``: the same query the ``send_away`` action prerequisite runs,
    # so a looker whose own hold is outranked by someone else's (a calmer under
    # another PC's charm) still sees the verb the action would accept (#4091 final
    # review).
    if actor_holds_sway_present(looker_obj, obj, kinds=ALLEGIANCE_HOLD_KINDS):
        prefixes.append("sway dismiss")
    return prefixes


def _allegiance_source_name(instance: "ConditionInstance") -> str:
    """The hold's source, by persona (never ``str(participant)``) -- same
    fallback convention as ``world.combat.won_over._source_label``: a source
    with no persona-mapped entry falls back to its own ``ObjectDB.key``."""
    from world.conditions.control_loss import condition_source_name  # noqa: PLC0415

    return condition_source_name(instance) or ""


_SECONDS_PER_HOUR = 3600
_SECONDS_PER_MINUTE = 60


def _allegiance_time_text(instance: "ConditionInstance") -> str:
    """``holds until settled`` for a rounds-measured hold, else ``about N
    hours left`` (or minutes, under an hour) rounded up from
    ``instance.expires_at - timezone.now()``."""
    import math  # noqa: PLC0415

    from django.utils import timezone  # noqa: PLC0415

    from world.conditions.constants import DurationType  # noqa: PLC0415

    condition = instance.condition
    if condition.default_duration_type == DurationType.ROUNDS or instance.expires_at is None:
        return "holds until settled"
    total_seconds = max((instance.expires_at - timezone.now()).total_seconds(), 0)
    if total_seconds < _SECONDS_PER_HOUR:
        minutes = math.ceil(total_seconds / _SECONDS_PER_MINUTE)
        unit = "minute" if minutes == 1 else "minutes"
        return f"about {minutes} {unit} left"
    hours = math.ceil(total_seconds / _SECONDS_PER_HOUR)
    unit = "hour" if hours == 1 else "hours"
    return f"about {hours} {unit} left"


def _bind_window_open_for(obj: "ObjectDB") -> bool:  # noqa: OBJECTDB_PARAM - the live NPC body
    """``bind_window_open`` (Decision 19) for whichever won-over ``CombatOpponent``
    this nameless body currently has, if any -- the same predicate ``companion
    promote`` and ``promote_summon_to_companion`` consult (#4091 fix round 1)."""
    from world.combat.constants import OpponentStatus  # noqa: PLC0415
    from world.combat.models import CombatOpponent  # noqa: PLC0415
    from world.combat.won_over import bind_window_open  # noqa: PLC0415

    opponent = (
        CombatOpponent.objects.filter(objectdb=obj, status=OpponentStatus.WON_OVER)
        .order_by("-pk")
        .first()
    )
    return opponent is not None and bind_window_open(opponent)


def _without_mage_scars(
    active: "list[ConditionInstance]", face: "FaceRead | None"
) -> "list[ConditionInstance]":
    """``active`` less the Mage Scars, whose lines sit under Oddities (#5403).

    ``face`` has already read which of the character's conditions are scars; only a
    condition it did not read is asked about here.
    """
    from world.magic.services.sight_reading import mage_scar_ids  # noqa: PLC0415

    condition_ids = {instance.condition_id for instance in active}
    scars: set[int] = set()
    if face is not None:
        scars = set(face.scar_templates)
        condition_ids -= {instance.condition_id for instance in face.conditions}
    if condition_ids:
        scars |= set(mage_scar_ids(condition_ids))
    return [instance for instance in active if instance.condition_id not in scars]


def _is_ravenous_condition(instance: "ConditionInstance") -> bool:
    from world.species.appetites import RAVENOUS_NAME  # noqa: PLC0415

    return instance.condition.name == RAVENOUS_NAME


def _fold_ravenous_into_depletion(
    visible: "Iterable[ConditionInstance]", depletion_clause: str
) -> str:
    """One depletion clause, worst-wins (#2853): deep hunger outranks tiredness."""
    ravenous_deep_severity = 3
    for instance in visible:
        if not _is_ravenous_condition(instance):
            continue
        observer_text = instance.observer_clause
        deep_enough = not depletion_clause or instance.severity >= ravenous_deep_severity
        if observer_text and deep_enough:
            depletion_clause = observer_text
    return depletion_clause
