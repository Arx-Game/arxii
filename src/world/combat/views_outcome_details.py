"""Outcome details API for the pose-log expand/collapse UX.

GET /api/combat/action-outcome-details/?action_interaction_ids=N,M,...

Returns structured per-action effects (combo, conditions applied, check
outcome, target status) derived from existing models — no audit tables.
The outcome panel renders these rows directly.

Phase 5 — combat-resolution-loop PR.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from django.db.models import Max, Q
from django.utils.functional import cached_property
from drf_spectacular.utils import extend_schema
from evennia.accounts.models import AccountDB
from rest_framework import serializers, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from web.api.permissions import readable_sheet_ids
from world.checks.exceptions import ModifierConfigError, log_missing_row
from world.combat.constants import OpponentStatus
from world.combat.models import ClashContribution, CombatRoundAction
from world.combat.permissions import can_view_encounter_effects
from world.conditions.control_loss import display_name_of
from world.scenes.action_serializers import PowerLedgerSerializer, PowerPartSerializer

if TYPE_CHECKING:
    from datetime import datetime

    from django.db.models import QuerySet

    from world.character_sheets.models import CharacterSheet
    from world.conditions.models import ConditionInstance
    from world.magic.types.power_ledger import PowerLedger
    from world.magic.types.pull import PowerPart
    from world.scenes.models import Interaction

_ERR_NON_INTEGER_IDS = "action_interaction_ids must be comma-separated integers."


# ---------------------------------------------------------------------------
# Domain types
# ---------------------------------------------------------------------------


#: What an outcome row says of an ally whose state needs a level row nobody has authored.
_STATE_NOT_WORKED_OUT = "has a state that could not be worked out"
_STATE_DEAD = "dead"
_STATE_INCAPACITATED = "incapacitated"


@dataclass(frozen=True)
class DeepLinkRef:
    """A typed reference to a modal detail view."""

    modal: str
    id: int


@dataclass
class EffectRow:
    """A single effect entry in an action's outcome detail."""

    kind: str
    label: str
    deep_link: DeepLinkRef | None
    # True for load-bearing outcomes (KO/death/defeat) the UI highlights and
    # auto-expands on. Defaults False; set on the target-status rows. (#996)
    is_critical: bool = False


@dataclass
class ActionOutcomeDetail:
    """All effects for one ACTION Interaction."""

    action_interaction_id: int
    effects: list[EffectRow] = field(default_factory=list)
    power_ledger: PowerLedger | None = None
    #: The cast's power as rows (#5347), the same rows the scene cast panel shows, and their
    #: sum; empty and None when the viewer cannot see the cast's power or it has none.
    power_parts: list[PowerPart] = field(default_factory=list)
    power_total: int | None = None
    # Clash-contribution fields — None on non-clash details.
    strain_committed: int | None = None
    strain_effective: int | None = None
    strain_power_bonus: int | None = None
    power: int | None = None
    progress_delta: int | None = None


# ---------------------------------------------------------------------------
# Serializers
# ---------------------------------------------------------------------------


class OutcomeDetailsQuerySerializer(serializers.Serializer):
    """Validates the ``action_interaction_ids`` query parameter."""

    action_interaction_ids = serializers.CharField(default="")

    def validate_action_interaction_ids(self, value: str) -> list[int]:
        if not value:
            return []
        parts = [p.strip() for p in value.split(",") if p.strip()]
        try:
            return [int(p) for p in parts]
        except ValueError as exc:
            raise serializers.ValidationError(_ERR_NON_INTEGER_IDS) from exc


class DeepLinkRefSerializer(serializers.Serializer):
    modal = serializers.CharField()
    id = serializers.IntegerField()


class EffectRowSerializer(serializers.Serializer):
    kind = serializers.CharField()
    label = serializers.CharField()
    is_critical = serializers.BooleanField()
    deep_link = serializers.SerializerMethodField()

    def get_deep_link(self, obj: EffectRow) -> dict[str, int | str] | None:
        if obj.deep_link is None:
            return None
        return {"modal": obj.deep_link.modal, "id": obj.deep_link.id}


class OutcomeDetailSerializer(serializers.Serializer):
    action_interaction_id = serializers.IntegerField()
    effects = EffectRowSerializer(many=True)
    power_ledger = PowerLedgerSerializer(allow_null=True, required=False)
    power_parts = PowerPartSerializer(many=True)
    power_total = serializers.IntegerField(allow_null=True, required=False)
    # Clash-only fields; None when the detail is for a CombatRoundAction.
    strain_committed = serializers.IntegerField(allow_null=True, required=False)
    strain_effective = serializers.IntegerField(allow_null=True, required=False)
    strain_power_bonus = serializers.IntegerField(allow_null=True, required=False)
    power = serializers.IntegerField(allow_null=True, required=False)
    progress_delta = serializers.IntegerField(allow_null=True, required=False)


# ---------------------------------------------------------------------------
# Effect derivation
# ---------------------------------------------------------------------------


class _RoundActionEffects:
    """Per-action lazy collector — derives effect rows from existing models."""

    def __init__(
        self, action: CombatRoundAction, interaction: Interaction, bearer_ids: frozenset[int] | None
    ) -> None:
        self.action = action
        self.interaction = interaction
        #: The characters a player reads as, or None for staff and the encounter's GM, who
        #: read every condition.
        self.bearer_ids = bearer_ids

    @cached_property
    def rows(self) -> list[EffectRow]:
        result: list[EffectRow] = []
        self._add_combo_row(result)
        self._add_target_status_row(result)
        self._add_condition_rows(result)
        self._add_synergy_rows(result)
        return result

    @cached_property
    def _round_began(self) -> datetime:
        """The earliest time a condition of this action's round can have been applied.

        Resolving a round clears the encounter's ``round_started_at``, and the next round
        sets a new one, so that time is only right while this action's round is open. After
        that, the round is taken to begin at the last action an earlier round recorded, or
        when the fight was made if there is none (#5700).
        """
        encounter = self.action.participant.encounter
        round_number = self.action.round_number
        if encounter.round_number == round_number and encounter.round_started_at is not None:
            return encounter.round_started_at
        earlier = (
            CombatRoundAction.objects.filter(
                participant__encounter=encounter, round_number__lt=round_number
            ).aggregate(last=Max("interaction_timestamp"))["last"],
            ClashContribution.objects.filter(
                clash_round__clash__encounter=encounter,
                clash_round__round_number__lt=round_number,
            ).aggregate(last=Max("interaction_timestamp"))["last"],
        )
        return max((at for at in earlier if at is not None), default=encounter.created_at)

    def _shown(self, instances: QuerySet[ConditionInstance]) -> QuerySet[ConditionInstance]:
        """The ones this reader may know of, as on the fight's roster (#5700).

        A condition hidden from others is named to its bearer, and one its bearer does not
        know of is not named to them.
        """
        if self.bearer_ids is None:
            return instances
        return instances.filter(
            Q(condition__is_visible_to_others=True) | Q(target_id__in=self.bearer_ids)
        ).exclude(target_id__in=self.bearer_ids, is_aware=False)

    @cached_property
    def _recorded_names(self) -> dict[int, str]:
        """The names of the fight's enemies and the faces recorded on the action's line, by
        character sheet id. An enemy keeps the name it joined the fight with."""
        enemies = self.action.participant.encounter.opponents_cached
        targets = self.interaction.interaction_targets.select_related("persona")
        personas = [self.interaction.persona, *(target.persona for target in targets)]
        return {
            **{enemy.objectdb_id: enemy.name for enemy in enemies},
            **{persona.character_sheet_id: persona.name for persona in personas},
        }

    def _name_in_action(self, instance: ConditionInstance) -> str | None:
        """The name the bearer had in the action, or None when the action recorded no face.

        A creature with no sheet wears no face, so its own name is read.
        """
        sheet = instance.target.character_sheet
        return instance.target.key if sheet is None else self._recorded_names.get(sheet.pk)

    def _add_combo_row(self, result: list[EffectRow]) -> None:
        if self.action.combo_upgrade_id:
            combo = self.action.combo_upgrade
            result.append(
                EffectRow(
                    kind="combo",
                    label=f"Combo: {combo.name}",
                    deep_link=DeepLinkRef(modal="combo", id=combo.pk),
                )
            )

    def _add_target_status_row(self, result: list[EffectRow]) -> None:
        # A cast at a volatile object (#4154) adds no status row on purpose: it has no one
        # target, and the combat list shows each enemy its blast caught.
        target_opponent = self.action.focused_opponent_target
        if target_opponent is not None and target_opponent.status == OpponentStatus.DEFEATED:
            result.append(
                EffectRow(
                    kind="status",
                    label=f"{target_opponent.name} defeated",
                    deep_link=DeepLinkRef(modal="opponent", id=target_opponent.pk),
                    is_critical=True,
                )
            )
        self._add_ally_status_row(result)

    def _add_ally_status_row(self, result: list[EffectRow]) -> None:
        target_ally = self.action.focused_ally_target
        if target_ally is None:
            return
        ally_character_sheet = target_ally.character_sheet
        status_word = self._ally_status_word(ally_character_sheet)
        if status_word is not None:
            name = self._recorded_names.get(ally_character_sheet.pk) or display_name_of(
                ally_character_sheet.character
            )
            result.append(
                EffectRow(
                    kind="status",
                    label=f"{name} {status_word}",
                    deep_link=DeepLinkRef(modal="participant", id=target_ally.pk),
                    is_critical=status_word != _STATE_NOT_WORKED_OUT,
                )
            )

    @staticmethod
    def _ally_status_word(ally_character_sheet: CharacterSheet) -> str | None:
        """What the ally's state reads as: dead, incapacitated, a state that could not be worked
        out, or None for an ally who can act."""
        from world.vitals.services import (  # noqa: PLC0415
            can_act,
            is_dead,
        )

        if is_dead(ally_character_sheet):
            return _STATE_DEAD
        try:
            acts = can_act(ally_character_sheet)
        except ModifierConfigError:
            # A page is not an action: log the missing level row and say the state
            # could not be worked out, never guess it (#5350).
            log_missing_row("the outcome details", ally_character_sheet)
            return _STATE_NOT_WORKED_OUT
        # Not dead but cannot act → incapacitated (Unconscious condition).
        return None if acts else _STATE_INCAPACITATED

    def _add_condition_rows(self, result: list[EffectRow]) -> None:
        """Conditions applied around this action's resolution.

        Correlated via source_technique + applied_at window matching the
        round-resolve span. Adequate for v1; over-attribution on the
        same-technique-twice edge case is documented as a known limit.
        """
        if self.action.focused_action_id is None:
            return
        # Window: from the round's start to the action's interaction_timestamp, set when
        # it resolved. An action that has not resolved reports no conditions.
        upper = self.action.interaction_timestamp
        if upper is None:
            return

        from world.conditions.models import ConditionInstance  # noqa: PLC0415

        source_character = self.action.participant.character_sheet.character
        condition_instances = self._shown(
            ConditionInstance.objects.filter(
                source_character=source_character,
                source_technique_id=self.action.focused_action_id,
                applied_at__gte=self._round_began,
                applied_at__lte=upper,
            )
        ).select_related("condition", "target")

        for ci in condition_instances:
            name = self._name_in_action(ci)
            result.append(
                EffectRow(
                    kind="condition",
                    label=f"Applied {ci.condition.name}" + (f" to {name}" if name else ""),
                    deep_link=DeepLinkRef(modal="condition", id=ci.pk),
                )
            )

    def _add_synergy_rows(self, result: list[EffectRow]) -> None:
        """Synergy beats from condition-damage interactions (#2018).

        Derived from ``ConditionInstance`` rows applied by
        ``process_damage_interactions`` (source_description starts with
        "Triggered by"). Only transition interactions (condition consumed or
        transformed) produce a row — pure modifiers are silent.

        These rows carry no source, so the fight is read off the target: only this
        encounter's participants and opponents are named (#5700).
        """
        if self.action.focused_action_id is None:
            return
        encounter = self.action.participant.encounter
        upper = self.action.interaction_timestamp
        if upper is None:
            return

        from world.conditions.models import ConditionInstance  # noqa: PLC0415

        interaction_conditions = self._shown(
            ConditionInstance.objects.filter(
                Q(target__in=encounter.participants.values("character_sheet_id"))
                | Q(target__in=encounter.opponents.values("objectdb_id")),
                applied_at__gte=self._round_began,
                applied_at__lte=upper,
                source_description__startswith="Triggered by",
            )
        ).select_related("condition", "target")

        for ci in interaction_conditions:
            name = self._name_in_action(ci)
            result.append(
                EffectRow(
                    kind="synergy",
                    label=f"Synergy: {ci.condition.name}" + (f" on {name}" if name else ""),
                    deep_link=None,
                )
            )


# ---------------------------------------------------------------------------
# View
# ---------------------------------------------------------------------------


def _empty_outcome_detail(
    action_interaction_id: int, ledger: PowerLedger | None = None
) -> ActionOutcomeDetail:
    """Return a detail object with no visible effects."""
    return ActionOutcomeDetail(
        action_interaction_id=action_interaction_id, effects=[], power_ledger=ledger
    )


def _build_round_action_detail(
    action: CombatRoundAction,
    action_interaction_id: int,
    ledger: PowerLedger | None,
    interaction: Interaction,
    bearer_ids: frozenset[int] | None,
) -> ActionOutcomeDetail:
    """Build the detail for a regular combat-round action."""
    return ActionOutcomeDetail(
        action_interaction_id=action_interaction_id,
        effects=_RoundActionEffects(action, interaction, bearer_ids).rows,
        power_ledger=ledger,
        strain_committed=interaction.strain_committed,
        strain_effective=interaction.strain_effective,
        strain_power_bonus=interaction.strain_power_bonus,
    )


def _outcome_interaction(
    action_interaction_id: int,
    account: AccountDB | None,
    viewer: object,
    persona_ids: list[int] | None,
) -> tuple[Interaction | None, PowerLedger | None]:
    """Load the visible interaction and its optional power ledger."""
    from world.scenes.models import Interaction  # noqa: PLC0415
    from world.scenes.power_ledger_services import (  # noqa: PLC0415
        load_persisted_ledger,
        viewer_can_see_ledger,
    )

    interaction_qs = Interaction.objects.filter(pk=action_interaction_id)
    if not interaction_qs.readable_by(account, persona_ids=persona_ids or []).exists():
        return None, None
    interaction = interaction_qs.first()
    ledger = (
        load_persisted_ledger(action_interaction_id)
        if interaction is not None and viewer_can_see_ledger(interaction, viewer)
        else None
    )
    return interaction, ledger


def _build_outcome_detail(
    action_interaction_id: int,
    user: object,
    persona_ids: list[int] | None = None,
) -> ActionOutcomeDetail:
    """Derive visible effect rows and, where the viewer may see them, the power rows."""
    from world.scenes.power_ledger_services import load_power_parts  # noqa: PLC0415

    detail = _build_outcome_effects(action_interaction_id, user, persona_ids)
    # The ledger is gated to the caster and staff; the power rows follow the same gate.
    if detail.power_ledger is None:
        return detail
    parts = list(load_power_parts(action_interaction_id))
    # The detail was built for this call alone, so its power rows are filled in place.
    detail.power_parts = parts
    detail.power_total = sum(part.value for part in parts) if parts else None
    return detail


def _build_outcome_effects(
    action_interaction_id: int,
    user: object,
    persona_ids: list[int] | None = None,
) -> ActionOutcomeDetail:
    """Derive visible effect rows for one action interaction."""
    account = user if isinstance(user, AccountDB) else None
    interaction, ledger = _outcome_interaction(action_interaction_id, account, user, persona_ids)
    if interaction is None:
        return _empty_outcome_detail(action_interaction_id)
    action = (
        CombatRoundAction.objects.filter(interaction_id=action_interaction_id)
        .select_related(
            "participant__encounter__scene",
            "participant__character_sheet",
            "focused_action",
            "focused_opponent_target",
            "focused_ally_target",
            "focused_ally_target__character_sheet",
            "combo_upgrade",
        )
        .first()
    )
    if action is not None:
        if not can_view_encounter_effects(user, action.participant.encounter):
            return _empty_outcome_detail(action_interaction_id, ledger)
        encounter = action.participant.encounter
        # Staff and the encounter's GM read every row; a player reads as the bearer.
        runs_it = user.is_staff or encounter.scene.is_gm(user)
        bearer_ids = None if runs_it else readable_sheet_ids(user)
        return _build_round_action_detail(
            action, action_interaction_id, ledger, interaction, bearer_ids
        )
    contribution = (
        ClashContribution.objects.filter(interaction_id=action_interaction_id)
        .select_related(
            "clash_round__clash__encounter__scene",
            "clash_round__clash__npc_opponent",
            "technique",
            "check_outcome",
            "character",
        )
        .first()
    )
    if contribution is None:
        return _empty_outcome_detail(action_interaction_id, ledger)
    encounter = contribution.clash_round.clash.encounter
    if not can_view_encounter_effects(user, encounter):
        return _empty_outcome_detail(action_interaction_id, ledger)
    return _build_clash_contribution_detail(
        contribution, action_interaction_id, ledger, interaction=interaction
    )


def _build_clash_contribution_detail(
    contribution: ClashContribution,
    action_interaction_id: int,
    ledger: PowerLedger | None,
    *,
    interaction: Interaction | None = None,
) -> ActionOutcomeDetail:
    """Render rows directly from ClashContribution fields.

    ``ledger`` is already visibility-gated by the caller: it is ``None`` when the
    viewer cannot see power numbers, so we propagate ``power=None`` in that case
    without re-checking the gate here.
    """
    effects: list[EffectRow] = []
    clash = contribution.clash_round.clash
    opponent_name = clash.npc_opponent.name if clash.npc_opponent_id else "?"

    effects.append(
        EffectRow(
            kind="clash_progress",
            label=(
                f"Progress {'+' if contribution.progress_delta >= 0 else ''}"
                f"{contribution.progress_delta} on {clash.get_flavor_display()} "
                f"vs {opponent_name}"
            ),
            deep_link=DeepLinkRef(modal="clash", id=clash.pk),
        )
    )
    if contribution.anima_committed > 0:
        effects.append(
            EffectRow(
                kind="anima",
                label=f"Anima committed: {contribution.anima_committed}",
                deep_link=None,
            )
        )
    if contribution.was_audere:
        effects.append(
            EffectRow(
                kind="audere",
                label="Audere fired",
                deep_link=None,
            )
        )
    if contribution.soulfray_severity_accrued > 0:
        effects.append(
            EffectRow(
                kind="soulfray",
                label=f"Soulfray severity +{contribution.soulfray_severity_accrued}",
                deep_link=None,
            )
        )
    # Derive power from the already-loaded (and already gated) ledger total.
    power: int | None = ledger.total if ledger is not None else None
    return ActionOutcomeDetail(
        action_interaction_id=action_interaction_id,
        effects=effects,
        power_ledger=ledger,
        strain_committed=(
            interaction.strain_committed
            if interaction is not None and interaction.strain_committed
            else contribution.anima_committed
        ),
        strain_effective=(
            interaction.strain_effective
            if interaction is not None and interaction.strain_effective
            else contribution.anima_committed
        ),
        strain_power_bonus=(interaction.strain_power_bonus if interaction is not None else 0),
        power=power,
        progress_delta=contribution.progress_delta,
    )


class ActionOutcomeDetailsView(APIView):
    """Return outcome details for a list of ACTION Interaction IDs.

    Query parameter: ``action_interaction_ids`` — comma-separated list of IDs.

    Example: GET /api/combat/action-outcome-details/?action_interaction_ids=1,2,3

    Effects derived from existing model state — combo upgrade, ConditionInstance
    correlation by source_technique + applied_at window, target status from
    CombatOpponent.status / CharacterVitals.life_state. No new audit tables.
    """

    permission_classes = [IsAuthenticated]

    @extend_schema(responses=OutcomeDetailSerializer(many=True))
    def get(self, request: Request) -> Response:
        query = OutcomeDetailsQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        ids: list[int] = query.validated_data["action_interaction_ids"]

        if not ids:
            return Response([], status=status.HTTP_200_OK)

        from world.scenes.interaction_permissions import (  # noqa: PLC0415
            get_account_personas,
        )

        persona_ids = get_account_personas(request) if request.user.is_authenticated else []
        details = [_build_outcome_detail(action_id, request.user, persona_ids) for action_id in ids]
        return Response(OutcomeDetailSerializer(details, many=True).data, status=status.HTTP_200_OK)
