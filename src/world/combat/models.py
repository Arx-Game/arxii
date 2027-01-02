"""Models for the combat system."""

from decimal import Decimal
from typing import TYPE_CHECKING, ClassVar

from django.contrib.contenttypes.fields import GenericForeignKey
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import F, Q
from django.utils import timezone
from django.utils.functional import cached_property
from django.utils.html import escape

from core.managers import ArxSharedMemoryManager
from core.models import ArxSharedMemoryModel as SharedMemoryModel
from core.natural_keys import NaturalKeyManager, NaturalKeyMixin
from core.table_cache import TableCachedModel
from evennia_extensions.cached_property import (
    PopsParentRowsMixin,
    PrunedCachedProperty,
    pop_cached_rows,
)
from evennia_extensions.mixins import RelatedCacheClearingMixin
from world.achievements.models import DiscoverableContent
from world.areas.positioning.constants import NPC_TRAVERSAL_CHOICES

if TYPE_CHECKING:
    from django.db.models import QuerySet

    from world.areas.positioning.models import Position
    from world.combat.handlers import EncounterCombatHandler
    from world.combat.types import MovementProfile
    from world.companions.models import CompanionOrder
    from world.magic.models import Kindling
    from world.magic.services.cast_observation import CastNotice

from world.checks.constants import CRITICAL_SUCCESS_TIER_MIN_LEVEL, ModifierSize
from world.checks.models import OutcomeTierAward
from world.combat.constants import (
    BASH_ROUNDS_LIMIT,
    COMBO_MIN_SLOTS,
    DEFAULT_OPPONENT_MORALE,
    DEFAULT_PACE_TIMER_MINUTES,
    FLEE_BASE_DIFFICULTY_LEVEL,
    MAX_HOPS_PER_ROUND,
    MAX_OPPONENT_MORALE,
    NPC_DEFAULT_HOPS,
    NPC_DEFAULT_TACTICS,
    NPC_DEFAULT_TRAVERSAL,
    RETREAT_ROUNDS_LIMIT,
    ROLLED_SURGE_TRIGGER_KINDS,
    SCALING_CONFIG_BASELINE_PARTY_SIZE,
    SCALING_CONFIG_PER_AVG_LEVEL_PCT,
    SCALING_CONFIG_PER_EXTRA_MEMBER_PCT,
    UNANSWERED_HIT_MORALE,
    ActionCategory,
    AttackShape,
    BreakContributionKind,
    CauseKind,
    ClashActionSlot,
    ClashFlavor,
    ClashResolution,
    ClashStatus,
    CombatAllegiance,
    CombatManeuver,
    ComboLearningMethod,
    CreatureTactics,
    DuelChallengeStatus,
    EncounterOutcome,
    EncounterType,
    EngagementLockStatus,
    FightKind,
    LockBreakReason,
    LockInitiator,
    LockPcRole,
    OpponentMoveKind,
    OpponentStatus,
    OpponentTier,
    PaceMode,
    ParticipantStatus,
    PullBurnAction,
    RiskLevel,
    SelectionType,
    SpectacleKind,
    SpectacleReaction,
    StakesLevel,
    StrikeDelivery,
    SurgeTriggerKind,
    SustainedKind,
    TargetingMode,
    TargetSelection,
)
from world.conditions.constants import BreakFreeMode
from world.contributors.models import CreditedContent
from world.covenants.constants import RoleArchetype
from world.fatigue.constants import EffortLevel
from world.gm.constants import GMLevel
from world.magic.constants import EffectKind, VitalBonusTarget
from world.magic.models.commitments import CommittingDeclaration
from world.scenes.action_constants import MAX_CHALLENGE_LEVEL
from world.scenes.constants import PersonaType, RoundStatus
from world.scenes.round_models import AbstractRound

# Lazy model references (Django app_label.ModelName), extracted to satisfy S1192.
ACCOUNT_DB_MODEL = "accounts.AccountDB"
CHECK_TYPE_MODEL = "arxii.CheckType"
CHECK_OUTCOME_MODEL = "arxii.CheckOutcome"
CONSEQUENCE_POOL_MODEL = "arxii.ConsequencePool"
CHARACTER_SHEET_MODEL = "arxii.CharacterSheet"
TECHNIQUE_MODEL = "arxii.Technique"
COMBAT_PARTICIPANT_MODEL = "arxii.CombatParticipant"
COMBAT_ENCOUNTER_MODEL = "arxii.CombatEncounter"
OBJECTS_OBJECTDB_MODEL = "objects.ObjectDB"

_MUST_BE_NULL_FOR_KIND = "Must be null for this kind."
POSITION_MODEL = "arxii.Position"
_MUST_BE_NULL_FOR_NARRATIVE_ONLY = "Must be null for NARRATIVE_ONLY."


class CombatEncounter(AbstractRound):
    """Top-level container for a combat encounter."""

    encounter_type = models.CharField(
        max_length=30,
        choices=EncounterType.choices,
        default=EncounterType.PARTY_COMBAT,
    )
    scene = models.ForeignKey(
        "arxii.Scene",
        on_delete=models.PROTECT,
        related_name="combat_encounters",
    )
    room = models.ForeignKey(
        OBJECTS_OBJECTDB_MODEL,
        on_delete=models.PROTECT,
        related_name="combat_encounters",
        null=True,
        blank=True,
        help_text="Room where the encounter takes place. Ephemeral CombatNPC "
        "ObjectDBs are placed here at creation.",
    )
    outcome = models.CharField(
        max_length=20,
        choices=EncounterOutcome.choices,
        blank=True,
        default="",
        help_text="Typed result recorded at completion (#876); empty until completed.",
    )
    risk_level = models.CharField(
        max_length=20,
        choices=RiskLevel.choices,
        default=RiskLevel.MODERATE,
    )
    stakes_level = models.CharField(
        max_length=20,
        choices=StakesLevel.choices,
        default=StakesLevel.LOCAL,
    )
    intensity = models.PositiveIntegerField(
        default=0,
        editable=False,
        help_text="How intense the fight is for everyone in it (escalation.raise_intensity).",
    )
    pace_mode = models.CharField(
        max_length=20,
        choices=PaceMode.choices,
        default=PaceMode.TIMED,
    )
    pace_timer_minutes = models.PositiveIntegerField(
        default=DEFAULT_PACE_TIMER_MINUTES,
        help_text="Minutes before auto-resolving in timed mode.",
    )
    is_paused = models.BooleanField(default=False)
    paused_for_absence = models.BooleanField(
        default=False,
        db_default=False,
        help_text=(
            "The pause waits for a player who lost the connection and ends when they are "
            "back (#5770). Clear on a pause a GM set, which only a GM ends."
        ),
    )
    timer_restarted_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text=(
            "When a pause for a lost connection last ended (#5770). The timer of the round "
            "counts from here, while the round itself still began at round_started_at."
        ),
    )
    escalation_curve = models.ForeignKey(
        "arxii.EscalationCurve",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="encounters",
        help_text="The curve a GM picked for this fight; blank = the one suggested for it.",
    )
    duel_winner = models.ForeignKey(
        CHARACTER_SHEET_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="duels_won",
        help_text="Recorded duel victor; null while ongoing or for an abandoned/mutual stop.",
    )
    is_champion_duel = models.BooleanField(
        default=False,
        help_text=(
            "True iff this DUEL encounter was opened by "
            "world.battles.services.open_champion_duel (#2536 slice 3 Battle wiring) — a "
            "PC Champion's duel against an enemy boss. Stamped exclusively there; every "
            "other DUEL creation path (world.combat.duels.create_lethal_duel's other "
            "callers, world.battles.services.open_siege_engine_encounter) leaves this "
            "False. Read by the Situation.CHAMPION_DUEL evaluator "
            "(world.covenants.perks.evaluators) for per-vow situational perk scoping."
        ),
    )
    # A standoff either side breaks stamps it too (``end_standoff_into_fight``, #4808, #5671).
    opened_from_parley = models.BooleanField(
        default=False,
        help_text=(
            "True iff world.combat.cast_seed.seed_or_feed_encounter_from_cast CREATED "
            "this encounter from a hostile cast landing inside an active, non-Battle-"
            "backed Scene (#2536 slice 3, Task 4) — the same active-Scene classification "
            "the Situation.DURING_NEGOTIATION evaluator documents. Stamped only at "
            "CREATE time; feeding an existing encounter never flips it. v1 approximation "
            "(PR-body judgment call): stays True for the encounter's entire lifetime, not "
            "just its opening moment. Read by the Situation.COMBAT_OPENED_FROM_PARLEY and "
            "Situation.AMBUSH_UNDERWAY evaluators (world.covenants.perks.evaluators) for "
            "per-vow situational perk scoping."
        ),
    )
    on_chosen_ground = models.BooleanField(
        default=False,
        help_text=(
            "True iff, at CREATE time, this encounter's room held a "
            "world.room_features.models.PreparedGround whose preparer was physically "
            "present (#2646) — see world.combat.chosen_ground.compute_on_chosen_ground. "
            "Stamped exclusively at creation in the PC-vs-NPC seams "
            "(world.combat.cast_seed.seed_or_feed_encounter_from_cast, "
            "world.combat.duels.create_lethal_duel, "
            "world.battles.services.open_place_encounter); never mutated afterward. "
            "world.combat.duels.create_pvp_duel deliberately leaves this False (PvP is "
            "never lethal, so 'chosen ground' does not apply). Read by the "
            "Situation.ON_CHOSEN_GROUND evaluator (world.covenants.perks.evaluators) for "
            "per-vow situational perk scoping."
        ),
    )
    initiated_by_pc_side = models.BooleanField(
        null=True,
        blank=True,
        help_text=(
            "Who sprang this fight (#2623): True = a PC participant's action "
            "opened it, False = the opposing side did, NULL = unknown/undirected "
            "(duels, battles, staff-opened). Read by origin_side-parameterized "
            "situations. False is stamped when a creature's cause (Predation) "
            "breaks a standoff; staff/admin can also stamp it."
        ),
    )
    story_beat = models.ForeignKey(
        "arxii.Beat",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="resolving_encounters",
        help_text=(
            "The one Beat this specific encounter resolves (#1760; #3559 "
            "beat_for_scene_conclusion). When set (and still UNSATISFIED "
            "OUTCOME_TIER), the ENCOUNTER_COMPLETED beat-wiring handler grades "
            "only this beat with this encounter's own outcome. When unset, the "
            "encounter's scene's running beat grades instead if it is itself "
            "the objective (kind ENCOUNTER); otherwise nothing grades."
        ),
    )
    scenario_deed = models.ForeignKey(
        "arxii.MissionDeedRecord",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="encounters",
        help_text=(
            "The pending scenario deed this fight resolves (#3565): an ENCOUNTER "
            "option picked inside a story scenario. The ENCOUNTER_COMPLETED "
            "handler grades the deed's option route, never a beat."
        ),
    )

    #: The declarations with which this round last failed to resolve, in memory only: the
    #: round is tried again when they change (``maybe_resolve_on_ready``, #5753).
    declarations_that_failed: tuple[object, ...] | None = None

    @cached_property
    def combat(self) -> "EncounterCombatHandler":
        """Handler for encounter-scoped combat state (clashes, actions, etc.).

        Single prefetched cache + list-comp subsets. Service-function bodies
        read from this rather than running their own raw queries. Mutation
        services call ``encounter.combat.invalidate()`` afterwards.
        """
        from world.combat.handlers import EncounterCombatHandler  # noqa: PLC0415

        return EncounterCombatHandler(self)

    @PrunedCachedProperty
    def companion_orders_all_cached(self) -> list["CompanionOrder"]:
        """All companion directives for this encounter, across every round.

        The raw relation is cached without a round predicate so advancing the
        identity-mapped encounter's round cannot leave a stale membership list.
        ``companion_orders_cached`` applies the current-round view in Python.
        """
        from world.companions.models import CompanionOrder  # noqa: PLC0415

        return list(
            CompanionOrder.objects.filter(encounter=self)
            .select_related("companion")
            .order_by("companion_id", "id")
        )

    @property
    def curve(self) -> "EscalationCurve | None":
        """The curve this fight climbs by: the GM's pick, else the one suggested for it."""
        if self.escalation_curve_id is not None:
            return self.escalation_curve
        from world.combat.escalation import suggested_curve  # noqa: PLC0415

        return suggested_curve(self)

    @property
    def companion_orders_cached(self) -> list["CompanionOrder"]:
        """Current-round companion directives for this encounter."""
        return [
            order
            for order in self.companion_orders_all_cached
            if order.round_number == self.round_number
        ]

    @cached_property
    def is_lethal(self) -> bool:
        """Lethal iff the encounter's risk level is LETHAL. Derived, never stored."""
        return self.risk_level == RiskLevel.LETHAL

    def __str__(self) -> str:
        return (
            f"{self.get_encounter_type_display()} "
            f"(Round {self.round_number}, {self.get_status_display()})"
        )

    # The payload lists (#4784). The encounter viewset pre-fills each with a
    # Prefetch onto this name; any other caller gets the same rows lazily. Each row
    # model pops its own list on save()/delete() (EncounterPayloadRowMixin), so the
    # identity-mapped encounter never serves one request's rows to the next.

    @PrunedCachedProperty
    def participants_cached(self) -> list["CombatParticipant"]:
        """The participants the encounter payload lists.

        Also popped by this encounter's own ``save()``: a COMPLETED encounter lists
        FLED and beaten rows too, so the list depends on the encounter's status.
        """
        return list(participant_payload_queryset().filter(encounter=self))

    def seat_of(self, character_sheet_id: int) -> "CombatParticipant | None":
        """The listed participant who is this character, or None."""
        return next(
            (p for p in self.participants_cached if p.character_sheet_id == character_sheet_id),
            None,
        )

    @PrunedCachedProperty
    def opponents_cached(self) -> list["CombatOpponent"]:
        """Every opponent on this encounter, whatever its status."""
        return list(opponent_payload_queryset().filter(encounter=self))

    @PrunedCachedProperty
    def clashes_cached(self) -> list["Clash"]:
        """This encounter's ACTIVE clashes."""
        return list(clash_payload_queryset().filter(encounter=self))

    @PrunedCachedProperty
    def cached_kindlings(self) -> list["Kindling"]:
        """The Rally, GM and moment kindlings of this fight, on everyone in it (#5642). Cleared
        by any ``Kindling`` save or delete, and by a rollback that takes one back."""
        from world.magic.models.kindling import read_kindlings_of  # noqa: PLC0415

        return read_kindlings_of(self)

    @PrunedCachedProperty
    def engagement_locks_cached(self) -> list["EngagementLock"]:
        """This encounter's ACTIVE engagement locks."""
        return list(engagement_lock_payload_queryset().filter(encounter=self))

    # What the players declared besides a round action, across every round: the reader picks
    # the round. Any save or delete of a row drops its list (``PopsParentRowsMixin``).

    @PrunedCachedProperty
    def cached_sustained_actions(self) -> list["SustainedAction"]:
        """The commitments that take several rounds, a ritual's or a technique's."""
        return list(
            self.sustained_actions.select_related(
                "participant__character_sheet__character", "ritual", "technique"
            )
        )

    @PrunedCachedProperty
    def cached_challenge_declarations(self) -> list["RoundChallengeDeclaration"]:
        """The declared actions on an object."""
        return list(self.challenge_declarations.all())

    @PrunedCachedProperty
    def cached_clash_declarations(self) -> list["ClashContributionDeclaration"]:
        """The declared parts in a clash."""
        return list(self.clash_declarations.all())

    def save(self, *args: object, **kwargs: object) -> None:
        super().save(*args, **kwargs)
        del self.participants_cached

    @property
    def forced_escape(self) -> bool:
        """True when an unbeatable Hero Killer is on the field (#875).

        Drives the "you must run" UI — victory is impossible; the party must
        flee. Reads ``opponents_cached``, so the detail serializer adds no query.
        """
        return any(
            o.tier == OpponentTier.HERO_KILLER and o.status == OpponentStatus.ACTIVE
            for o in self.opponents_cached
        )


def participant_payload_queryset() -> "QuerySet[CombatParticipant]":
    """The rows ``CombatEncounter.participants_cached`` holds, joined for the payload."""
    from django.db.models import Exists, OuterRef, Prefetch  # noqa: PLC0415

    from world.scenes.models import Persona  # noqa: PLC0415

    # ``services.encounter.participant.is_beaten``, asked of every row at once.
    beaten = Exists(
        CombatOpponent.objects.filter(
            encounter=OuterRef("encounter"),
            objectdb=OuterRef("character_sheet"),
            status=OpponentStatus.DEFEATED,
        )
    )
    return (
        CombatParticipant.objects.select_related(
            "character_sheet__character",
            "character_sheet__character__display_data",
            "character_sheet__active_alternate_self",
            "character_sheet__active_alternate_self__alternate_self",
            "character_sheet__form_state__active_fake_overlay",
            "character_sheet__character__object_position__position",
            "character_sheet__vitals",
            "character_sheet__fatigue",
            "covenant_role",
        )
        .filter(
            # Live fights only ever list ACTIVE rows; a COMPLETED encounter
            # also lists FLED and beaten rows, so ParticipantSerializer.aftermath
            # can reach the participant's own digest (#3551 minor 3, #5770) -
            # deliver_aftermath_digests already sends that participant one.
            Q(status=ParticipantStatus.ACTIVE)
            | Q(encounter__status=RoundStatus.COMPLETED)
            & (Q(status=ParticipantStatus.FLED) | beaten)
        )
        .prefetch_related(
            # Pre-fill CharacterSheet.cached_payload_personas (a
            # PrunedCachedProperty doubling as this to_attr target) with the
            # thumbnail joined, so ParticipantSerializer resolves the PC
            # portrait with zero per-row queries (#630). Queryset shape
            # mirrors the property's documented fallback.
            Prefetch(
                "character_sheet__personas",
                queryset=Persona.objects.filter(
                    persona_type__in=[PersonaType.PRIMARY, PersonaType.ESTABLISHED]
                )
                .order_by("-persona_type", "created_at", "id")
                .select_related("thumbnail"),
                to_attr="cached_payload_personas",
            ),
        )
    )


def opponent_payload_queryset() -> "QuerySet[CombatOpponent]":
    """The opponent rows ``CombatEncounter.opponents_cached`` holds."""
    return CombatOpponent.objects.select_related(
        "persona__thumbnail",
        "objectdb__object_position__position",
    )


def clash_payload_queryset() -> "QuerySet[Clash]":
    """The clash rows ``CombatEncounter.clashes_cached`` holds."""
    return Clash.objects.filter(status=ClashStatus.ACTIVE).select_related("npc_opponent")


def engagement_lock_payload_queryset() -> "QuerySet[EngagementLock]":
    """The lock rows ``CombatEncounter.engagement_locks_cached`` holds."""
    return EngagementLock.objects.filter(status=EngagementLockStatus.ACTIVE).select_related(
        "opponent", "participant"
    )


class EncounterPayloadRowMixin:
    """Pops the encounter's cached list of this kind of row on every save and delete.

    ``encounter_cache_name`` names the ``CombatEncounter`` property that lists these
    rows. A row whose status moves it into or out of that list changes the list, and
    the identity-mapped encounter would otherwise keep serving the old one (#4784).
    """

    encounter_cache_name: ClassVar[str]
    encounter_id: int

    def save(self, *args: object, **kwargs: object) -> None:
        super().save(*args, **kwargs)
        pop_cached_rows(CombatEncounter, self.encounter_id, self.encounter_cache_name)

    def delete(self, *args: object, **kwargs: object) -> tuple[int, dict[str, int]]:
        encounter_id = self.encounter_id
        result = super().delete(*args, **kwargs)
        pop_cached_rows(CombatEncounter, encounter_id, self.encounter_cache_name)
        return result


class ThreatPool(NaturalKeyMixin, CreditedContent, SharedMemoryModel):
    """Named collection of NPC actions."""

    class NaturalKeyConfig:
        # Keyed by name, not pk: this model is in ``CONTENT_MODELS``, and the
        # whole point of a natural key there is identity that survives database
        # wipes and pk churn (see ``core_management.content_fixtures``). A
        # pk-based key defeats that, and ``ThreatPoolEntry`` resolves its parent
        # through this key — exported fixtures carry ``"pool": ["<name>"]``.
        fields = ["name"]

    objects = NaturalKeyManager()

    name = models.CharField(max_length=200, unique=True)
    description = models.TextField(blank=True)

    def __str__(self) -> str:
        return self.name


class ThreatPoolEntry(NaturalKeyMixin, CreditedContent, SharedMemoryModel):
    """One possible action an NPC can take."""

    class NaturalKeyConfig:
        fields = ["pool", "name"]
        dependencies = ["arxii.ThreatPool"]

    objects = NaturalKeyManager()

    pool = models.ForeignKey(
        ThreatPool,
        on_delete=models.CASCADE,
        related_name="entries",
    )
    name = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    hit_narration = models.TextField(
        blank=True,
        default="",
        help_text=(
            "Player-facing line for when this NPC attack lands on a target (#3554). Use "
            "{actor} and {target}; both are required. The machine appends the damage "
            "figure and any wound, knockout or defeat clause after it, so write the blow, "
            "not the ledger: '{actor} rakes {target} with its claws'. Blank falls back to "
            "the standard sentence. Plain register."
        ),
    )
    miss_narration = models.TextField(
        blank=True,
        default="",
        help_text=(
            "Player-facing line for when this NPC attack misses its target (#3554). Use "
            "{actor} and {target}; both are required. Blank falls back to the standard "
            "sentence. Plain register."
        ),
    )
    attack_category = models.CharField(
        max_length=20,
        choices=ActionCategory.choices,
    )
    attack_size = models.PositiveSmallIntegerField(
        choices=ModifierSize.choices,
        null=True,
        blank=True,
        help_text=(
            "How strong this attack is, as a share of a level at the opponent's level (#5424). "
            "Blank means the blow is the opponent's level alone."
        ),
    )
    attack_shape = models.CharField(
        max_length=10,
        choices=AttackShape.choices,
        blank=True,
        help_text=(
            "A swarm lands many small hits and a blow lands one big one (#5424). Blank: no shape."
        ),
    )
    damage_type = models.ForeignKey(
        "arxii.DamageType",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="threat_pool_entries",
        help_text="Damage type for resistance lookup. Null = untyped attack.",
    )
    weight = models.PositiveIntegerField(
        default=10,
        help_text="Selection weight",
    )
    targeting_mode = models.CharField(
        max_length=20,
        choices=TargetingMode.choices,
        default=TargetingMode.SINGLE,
    )
    delivery = models.CharField(
        max_length=10,
        choices=StrikeDelivery.choices,
        default=StrikeDelivery.MELEE,
        help_text="How this strike reaches its target — drives rampart interception (#2209).",
    )
    target_count = models.PositiveIntegerField(null=True, blank=True)
    target_selection = models.CharField(
        max_length=30,
        choices=TargetSelection.choices,
        default=TargetSelection.SPECIFIC_ROLE,
    )
    conditions_applied = models.ManyToManyField(
        "arxii.ConditionTemplate",
        blank=True,
        related_name="threat_pool_entries",
    )
    effect_properties = models.ManyToManyField(
        "arxii.Property",
        blank=True,
        related_name="threat_pool_entries",
        help_text=(
            "Effect Properties this NPC attack carries. Drives clash-opposition "
            "matching against PC techniques' effect properties. Empty = attack "
            "cannot trigger or assist clashes."
        ),
    )
    on_hit_consequence_pool = models.ForeignKey(
        CONSEQUENCE_POOL_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "Consequence pool fired unconditionally (no roll) whenever this attack "
            "lands with damage > 0 surviving Interpose. Distinct from clash_resolution_pool "
            "(clash-specific) — this fires on every successful hit. A MOVE_TO_POSITION/"
            "AWAY_FROM_ACTOR effect here is how a GM authors 'this attack knocks back.'"
        ),
    )
    defense_check_type = models.ForeignKey(
        "arxii.CheckType",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="threat_pool_entries",
        help_text=(
            "CheckType the targeted PC rolls to evade/mitigate this attack. "
            "Null = an undefended hit: no defense roll is made."
        ),
    )
    taunt_potency = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text=(
            "Makes this entry a taunt (#4737). Set by staff on the pool entry; read when the "
            "opponent uses it. A taunt does no damage (leave the attack size blank): the targeted "
            "player character rolls the Taunt Received check against this potency, and the "
            "degree of the roll picks the surge band. A taunt applies nothing but the surge, "
            "so leave the defense check, the on-hit pool and the applied conditions empty. "
            "The delivery decides who is in reach (melee reaches nobody at range). A taunt "
            "acts on player characters only. Blank = an ordinary attack."
        ),
    )
    minimum_phase = models.PositiveIntegerField(null=True, blank=True)
    cooldown_rounds = models.PositiveIntegerField(null=True, blank=True)
    windup_rounds = models.PositiveSmallIntegerField(
        default=0,
        help_text=(
            "Rounds this attack telegraphs before it lands (#2637). 0 (default) is "
            "today's same-round behavior. > 0 creates a PendingOpponentAttack at "
            "declaration instead of a same-round CombatOpponentAction; the attack "
            "matures resolves_round rounds later, and can be interrupted/downgraded "
            "by PC hits on the opponent in the meantime."
        ),
    )
    covers_place = models.BooleanField(
        default=False,
        help_text=(
            "The attack covers the target's whole place: everyone there is hit, and only "
            "leaving the place escapes it (#4676). Off: a single target, as before."
        ),
    )
    windup_telegraph = models.CharField(
        max_length=300,
        blank=True,
        default="",
        help_text=(
            "Telegraph text broadcast when this wind-up is declared (#2637). Blank "
            "falls back to a generic line ('The {opponent} begins something "
            "enormous...') at broadcast time."
        ),
    )
    requires_steady = models.BooleanField(
        default=False,
        help_text="If True, this entry is skipped when the opponent is faltering "
        "(morale_state FALTER). Lets designers author 'weakened' entries (#2015).",
    )
    sends_flying = models.BooleanField(
        default=False,
        help_text=(
            "Big attacks that launch their victim on a damaging hit (#2638). "
            "Pairs naturally with windup_rounds — a telegraphed haymaker that "
            "connects sends the victim flying. Applies the seeded 'Sent Flying' "
            "marker condition (world.combat.sent_flying_content) whenever this "
            "entry's attack deals damage > 0; the marker is then reactable "
            "(an armed guardian INTERPOSE may catch it mid-air) or resolves "
            "explicitly at end of round — see world.combat.services."
            "_resolve_sent_flying_markers."
        ),
    )

    # === Clash fields (Task 1.5) ===
    clash_capable = models.BooleanField(
        default=False,
        help_text="When True, this entry can initiate or sustain a Clash.",
    )
    is_lock_applying = models.BooleanField(
        default=False,
        help_text=(
            "When this attack lands on a PC, it opens a LOCK-flavor Clash — the PC must win "
            "a Break Free clash to escape."
        ),
    )
    is_sustained_attack = models.BooleanField(
        default=False,
        help_text=(
            "This attack is a sustained multi-round barrage that opens a WARD-flavor Clash — "
            "PCs endure it for `sustained_duration_rounds`. Distinct from `is_lock_applying`."
        ),
    )
    sustained_duration_rounds = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="How many rounds a sustained attack persists before the NPC must re-use it.",
    )
    clash_resolution_pool = models.ForeignKey(
        CONSEQUENCE_POOL_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        help_text="Consequence pool fired when a Clash initiated by this entry resolves.",
    )
    clash_per_round_pool = models.ForeignKey(
        CONSEQUENCE_POOL_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "Optional per-round consequence pool fired each round of a Clash "
            "initiated by this entry."
        ),
    )

    def _taunt_extra_errors(self) -> dict[str, str]:
        """Report effects that a taunt cannot carry."""
        extras = {
            "defense_check_type": self.defense_check_type_id is not None,
            "on_hit_consequence_pool": self.on_hit_consequence_pool_id is not None,
            "conditions_applied": self.pk is not None and self.conditions_applied.exists(),
        }
        message = "A taunt applies nothing but the surge: clear this or clear taunt_potency."
        return {field_name: message for field_name, is_set in extras.items() if is_set}

    def clean(self) -> None:
        """Validate clash prerequisites and the authored outcome lines (#3554)."""
        from world.magic.narration import validate_outcome_narration  # noqa: PLC0415

        super().clean()
        errors: dict[str, str | list[str]] = {}
        if self.is_sustained_attack and self.sustained_duration_rounds is None:
            errors["sustained_duration_rounds"] = (
                "sustained_duration_rounds is required when is_sustained_attack=True."
            )
        if self.taunt_potency is not None and self.attack_size is not None:
            errors["taunt_potency"] = (
                "A taunt does no damage: clear the attack size or clear taunt_potency."
            )
        if self.taunt_potency is not None:
            errors.update(self._taunt_extra_errors())
        try:
            validate_outcome_narration(self.hit_narration, "hit_narration")
        except ValidationError as exc:
            errors.update(exc.message_dict)
        try:
            validate_outcome_narration(self.miss_narration, "miss_narration")
        except ValidationError as exc:
            errors.update(exc.message_dict)
        if errors:
            raise ValidationError(errors)

    class Meta:
        # Backs ``NaturalKeyConfig.fields = ["pool", "name"]`` — without it the
        # natural key is not actually unique and ``update_or_create`` on a
        # content load can match more than one row.
        unique_together = ("pool", "name")

    def __str__(self) -> str:
        return f"{self.pool.name}: {self.name}"


class CombatOpponent(PopsParentRowsMixin, EncounterPayloadRowMixin, SharedMemoryModel):
    """An NPC entity in a combat encounter."""

    encounter_cache_name = "opponents_cached"
    # The body's ``cached_opponent_rows`` list (#5998).
    parent_cached_rows: ClassVar[list[tuple[str, str]]] = [("objectdb", "cached_opponent_rows")]

    encounter = models.ForeignKey(
        CombatEncounter,
        on_delete=models.CASCADE,
        related_name="opponents",
    )
    tier = models.CharField(max_length=20, choices=OpponentTier.choices)
    level = models.PositiveSmallIntegerField(
        default=1,
        validators=[MinValueValidator(1), MaxValueValidator(30)],
        help_text=(
            "Power level from 1 to 30, separate from tier. Left blank at creation, it "
            "takes the named character's level, else the creature's or companion's, "
            "else the scene's. A GM setting it low is how a soloable boss is authored."
        ),
    )
    name = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    health = models.IntegerField()
    max_health = models.PositiveIntegerField()
    soak_value = models.PositiveIntegerField(
        default=0,
        help_text=(
            "How tough this opponent is on top of its level: toughness, as points converted "
            "to a share of a level at its level (#5424). A walled opponent adds it against "
            "every damage type, any other against Physical only."
        ),
    )
    probing_current = models.PositiveIntegerField(default=0)
    probing_threshold = models.PositiveIntegerField(null=True, blank=True)
    current_phase = models.PositiveIntegerField(default=1)
    threat_pool = models.ForeignKey(
        ThreatPool,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="opponents",
    )
    creature_template = models.ForeignKey(
        "arxii.CreatureTemplate",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="spawned_opponents",
        help_text=(
            "The bestiary template this opponent was spawned from (#2665). "
            "Stamped in spawn_from_creature_template so the weakness-reading "
            "rider can look up the boss's WeaknessPoolEntry rows."
        ),
    )
    primum_harvested_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text=(
            "When this slain creature's Primum was harvested (#5125). A slain creature is "
            "harvested once; null means it has not been."
        ),
    )
    status = models.CharField(
        max_length=20,
        choices=OpponentStatus.choices,
        default=OpponentStatus.ACTIVE,
    )
    persona = models.ForeignKey(
        "arxii.Persona",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="combat_opponents",
        help_text="Links to a persistent NPC identity for story NPCs.",
    )
    voice_persona = models.ForeignKey(
        "arxii.Persona",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="voiced_opponents",
        help_text="Who this row poses as in the scene; no combat identity (unlike persona).",
    )
    portrait = models.ForeignKey(
        "arxii.Media",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="combat_opponent_portraits",
        help_text="Direct portrait for persona-less (generic/ephemeral) NPCs. "
        "Persona-backed opponents resolve their portrait through the persona "
        "instead; this is the fallback when persona is None.",
    )
    # noqa: OBJECTDB_FIELD
    # ObjectDB by design (#2608): the opponent's own spawned object. A generic or
    # ephemeral NPC has no CharacterSheet (persona-less by design, see the portrait
    # fallback above), so the sheet is not a target it can point at.
    objectdb = models.ForeignKey(
        OBJECTS_OBJECTDB_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="combat_opponent_rows",
        help_text="The in-world ObjectDB representation. Set at creation; "
        "nulled if the ObjectDB is destroyed externally.",
    )
    # === Standoff profile snapshot (#4361) ===
    # Stamped at spawn from the template and the placement's edits, so a live encounter
    # never reads the template's standoff fields again. Drives are stamped as
    # ObjectProperty rows on ``objectdb``.
    cause = models.CharField(
        max_length=20,
        choices=CauseKind.choices,
        default=CauseKind.NONE,
        help_text="Why this opponent would start a fight on its own (stamped at spawn).",
    )
    cause_margin_percent = models.SmallIntegerField(
        default=0,
        help_text="How far the party must outweigh it before its cause stops firing.",
    )
    organization = models.ForeignKey(
        "arxii.Organization",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="The affiliation whose faction rules this opponent carries (stamped).",
    )
    suppressed_faction_rules = models.ManyToManyField(
        "arxii.FactionRule",
        blank=True,
        related_name="+",
        help_text="Inherited faction rules the placement switched off for this opponent.",
    )
    objectdb_is_ephemeral = models.BooleanField(
        default=False,
        help_text="If True, the ObjectDB was created for this encounter only "
        "and will be cleaned up at encounter completion. Persona-bearing "
        "or pre-existing ObjectDBs MUST NOT be flagged ephemeral.",
    )

    # === Swarm fields (#875) — populated only for SWARM tier, null elsewhere ===
    swarm_count = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="SWARM tier only: bodies remaining. Damage clears bodies; "
        "DEFEATED at 0. Null for non-swarm tiers.",
    )
    max_swarm_count = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="SWARM tier only: bodies at encounter start.",
    )
    body_toughness = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="SWARM tier only: damage needed to kill one body. A landing "
        "attack clears max(1, raw_damage // body_toughness) bodies.",
    )
    bodies_per_attack = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="SWARM tier only: remaining-count → outgoing-attack ratio. The "
        "swarm makes ceil(swarm_count / bodies_per_attack) attacks/round, capped "
        "at the number of acting PCs.",
    )

    # === Duel fields (Task 2) ===
    mirrors_participant = models.ForeignKey(
        COMBAT_PARTICIPANT_MODEL,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="mirror_surface",
        help_text="If set, this opponent is a passive duel mirror of that PC participant.",
    )

    # === Foil duel fields (#2020) ===
    has_foil_behavior = models.BooleanField(
        default=False,
        help_text="Marks named NPCs that should pair off in foil duels. "
        "Informational; designers set a lower auto_lock_threshold for these.",
    )
    auto_lock_threshold = models.PositiveIntegerField(
        default=100,
        help_text="Threat value at which an autonomous engagement lock forms "
        "for this opponent. Lower for foils (e.g. 20); high default for mooks.",
    )

    # === Allegiance + summon fields (Task 1 / #1584) ===
    allegiance = models.CharField(
        max_length=10,
        choices=CombatAllegiance.choices,
        default=CombatAllegiance.ENEMY,
        help_text=(
            "Which side this combatant fights on. ENEMY (default) is hostile to "
            "PCs; ALLY fights for them (summons, charmed/switched-sides foes). "
            "Set for summons and companions. A charm never flips it; charm is derived "
            "from the bearer's allegiance conditions (#4091, D4)."
        ),
    )
    summoned_by = models.ForeignKey(
        "arxii.CharacterSheet",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="summoned_combatants",
        help_text="The character who summoned this ally; null for non-summons.",
    )
    bond_expires_round = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="Encounter round_number at which a summon's bond lapses and it "
        "is dismissed; null = lasts until encounter end.",
    )

    # === Clash fields (Task 1.5) ===
    barrier_strength = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text=(
            "The BREAK-clash MAX threshold source; governs how hard it is for PCs "
            "to break through this opponent's barrier. PCs must accumulate this much "
            "progress in a BREAK Clash to breach the barrier (e.g. 10 = ten progress)."
        ),
    )
    barrier_break_pool = models.ForeignKey(
        CONSEQUENCE_POOL_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        help_text=("Consequence pool fired when PCs successfully break this opponent's barrier."),
    )
    aftermath_pool = models.ForeignKey(
        CONSEQUENCE_POOL_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "Fired deterministically when the encounter completes in PC victory and "
            "this opponent is DEFEATED (#876). Author non-character-targeted effects."
        ),
    )
    wall_breaker_combo = models.ForeignKey(
        "arxii.ComboDefinition",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="wall_breaker_for_opponents",
        help_text=(
            "#2051: the authored declaration of the combo intended to break this "
            "BOSS-tier opponent's wall. Required when aftermath_pool pays legend at "
            "risk ≥ LEGEND_REWARD_MIN_TIER. Null for non-BOSS tiers or non-legend "
            "aftermath."
        ),
    )

    # === Morale fields (#2015) ===
    morale = models.PositiveSmallIntegerField(
        default=DEFAULT_OPPONENT_MORALE,
        help_text="Depletable resolve pool (#2015). Falter/break thresholds drive "
        "select_npc_actions; mindless opponents (tier template has_morale=False) "
        "resist morale checks, not immune to them.",
    )
    max_morale = models.PositiveSmallIntegerField(
        default=MAX_OPPONENT_MORALE,
        help_text="Ceiling for morale; RALLY restores toward it.",
    )

    # === Boss anatomy fields (#2016) ===
    actions_per_round = models.PositiveIntegerField(
        default=1,
        help_text="Runtime: stamped from tier template, updated on phase transition.",
    )
    damage_multiplier = models.DecimalField(
        max_digits=4,
        decimal_places=2,
        default=Decimal("1.0"),
        help_text="Runtime: stamped from phase template at transition.",
    )
    break_bar_threshold = models.PositiveIntegerField(
        default=0,
        help_text="0 = no break bar; scaled by party_mult at spawn time.",
    )
    break_bar_current = models.PositiveIntegerField(
        default=0,
        help_text="Current bar progress (counts down toward 0 = broken).",
    )
    vulnerability_rounds_remaining = models.PositiveIntegerField(
        default=0,
        help_text="0 = not vulnerable; >0 = vulnerability window active.",
    )
    vulnerability_rounds = models.PositiveIntegerField(
        default=0,
        help_text="Authored window duration; stamped from BreakBarConfig at spawn.",
    )
    vulnerability_intensity_bonus = models.PositiveIntegerField(
        default=0,
        help_text=(
            "Intensity bonus during vulnerability window; from BreakBarConfig. "
            "Power-ledger term (feeds power_intensity_bonus), NOT the engagement's "
            "intensity_modifier."
        ),
    )

    # === Boss-fight structure: lieutenant gate (#2642) ===
    reinforces = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reinforced_by",
        help_text=(
            "Lieutenant->boss edge (#2642): set on a lieutenant opponent to the "
            "BOSS-tier opponent it reinforces. Read by assess_break_bar's "
            "lieutenant gate — an active, unsuppressed lieutenant slows the "
            "boss's break-bar depletion proportionally. Null for non-lieutenant "
            "opponents (including the boss itself)."
        ),
    )

    # === Affinity field (#2536 slice 3 Task 6) ===
    affinity = models.ForeignKey(
        "arxii.Affinity",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "Authored magical affinity for non-persona NPCs (generic/ephemeral "
            "opponents carry no CharacterAura row to infer from). Null = "
            "untyped/unauthored: the ATTACKER_AFFINITY situational-perk evaluator "
            "(world.covenants.perks.evaluators) falls back to a reachable "
            "ObjectDB's aura when this is null."
        ),
    )

    class Meta:
        constraints = [
            models.CheckConstraint(
                check=Q(persona__isnull=True) | Q(objectdb_is_ephemeral=False),
                name="persona_bearing_opponent_not_ephemeral",
            ),
            models.UniqueConstraint(
                fields=["encounter", "objectdb"],
                condition=Q(objectdb__isnull=False),
                name="combatopponent_unique_objectdb_per_encounter",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        self._validate_wall_breaker_combo()
        if not self.objectdb_is_ephemeral:
            return
        from world.combat.services import (  # noqa: PLC0415
            has_persistent_identity_references,
            is_combat_npc_typeclass,
        )

        if self.objectdb is None:
            raise ValidationError({"objectdb": "Ephemeral CombatOpponent must have an ObjectDB."})
        if self.persona is not None:
            raise ValidationError(
                {"objectdb_is_ephemeral": ("Persona-bearing CombatOpponent cannot be ephemeral.")}
            )
        if not is_combat_npc_typeclass(self.objectdb):
            raise ValidationError(
                {
                    "objectdb_is_ephemeral": (
                        "Only CombatNPC-typeclass ObjectDBs can be marked ephemeral."
                    )
                }
            )
        if has_persistent_identity_references(self.objectdb):
            raise ValidationError(
                {
                    "objectdb_is_ephemeral": (
                        "ObjectDB has persistent identity references; cannot be marked ephemeral."
                    )
                }
            )

    def _aftermath_pays_legend(self) -> bool:
        """Return True if this opponent's aftermath_pool contains a LEGEND_AWARD effect (#2051)."""
        if self.aftermath_pool_id is None:
            return False
        from world.checks.constants import EffectType  # noqa: PLC0415
        from world.checks.models import ConsequenceEffect  # noqa: PLC0415

        return ConsequenceEffect.objects.filter(
            consequence__pool_entries__pool=self.aftermath_pool,
            effect_type=EffectType.LEGEND_AWARD,
        ).exists()

    def _validate_wall_breaker_combo(self) -> None:
        """Boss wall-breaker guard (#2051).

        A BOSS-tier opponent whose aftermath_pool pays legend requires a
        ``wall_breaker_combo`` that is set, active (not hidden or has at least
        one learning), and has ≥ COMBO_MIN_SLOTS slots. HERO_KILLER is
        unbeatable by design and not combo-gated.
        """
        if self.tier != OpponentTier.BOSS:
            return
        if not self._aftermath_pays_legend():
            return
        if self.wall_breaker_combo_id is None:
            msg = (
                "A BOSS-tier opponent with a legend-paying aftermath_pool requires "
                "a wall_breaker_combo (#2051)."
            )
            raise ValidationError({"wall_breaker_combo": msg})
        combo = self.wall_breaker_combo
        if combo is not None and combo.slots.count() < COMBO_MIN_SLOTS:
            msg = (
                f"wall_breaker_combo '{combo.name}' has fewer than {COMBO_MIN_SLOTS} "
                "slots — a wall-breaker must be a real multi-PC combo (#2051)."
            )
            raise ValidationError({"wall_breaker_combo": msg})

    @property
    def is_duel_mirror(self) -> bool:
        """True when this opponent is a passive duel-mirror surface for a PC participant."""
        return self.mirrors_participant_id is not None

    def still_active(self) -> bool:
        """Re-read the row and say whether this opponent is still in the fight.

        False once it was defeated, fled or was removed, also by an earlier hit this round.
        """
        self.refresh_from_db()
        return self.status == OpponentStatus.ACTIVE

    @property
    def health_percentage(self) -> float:
        if self.max_health == 0:
            return 0.0
        return max(0.0, self.health / self.max_health)

    @cached_property
    def current_position(self) -> "Position | None":
        """Return the Position this opponent's ObjectDB currently occupies, or None.

        Derived — never stored. Returns None if objectdb is null (ephemeral NPC
        whose ObjectDB was destroyed externally) or if the ObjectDB has no
        ObjectPosition row.
        """
        from world.areas.positioning.services import position_of  # noqa: PLC0415

        if self.objectdb_id is None:
            return None
        return position_of(self.objectdb)

    @property
    def movement_profile(self) -> "MovementProfile":
        """How this opponent moves and thinks, read live from its CreatureTemplate (#4607).

        An opponent with no template uses the NPC defaults (NPC_DEFAULT_TACTICS,
        NPC_DEFAULT_HOPS, NPC_DEFAULT_TRAVERSAL). Nothing is copied onto the opponent.
        """
        from world.combat.types import MovementProfile  # noqa: PLC0415

        template = self.creature_template
        if template is None:
            return MovementProfile(
                tactics=NPC_DEFAULT_TACTICS,
                speed_hops=NPC_DEFAULT_HOPS,
                traversal=NPC_DEFAULT_TRAVERSAL,
            )
        return MovementProfile(
            tactics=template.tactics,
            speed_hops=template.speed_hops,
            traversal=template.traversal,
        )

    def __str__(self) -> str:
        return f"{self.name} ({self.get_tier_display()})"


class AbstractPhaseConfig(SharedMemoryModel):
    """Shared phase fields used by both BossPhase (runtime) and
    CreaturePhaseTemplate (authored bestiary).

    Concrete subclasses add their own owner FK (opponent or creature_template)
    and any runtime-only fields.
    """

    class Meta:
        abstract = True

    phase_number = models.PositiveIntegerField()
    threat_pool = models.ForeignKey(
        ThreatPool,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
    )
    soak_value = models.PositiveIntegerField(
        default=0,
        help_text=(
            "How tough the opponent is in this phase on top of its level: toughness, as points "
            "converted to a share of a level (#5424)."
        ),
    )
    probing_threshold = models.PositiveIntegerField(null=True, blank=True)
    health_trigger_percentage = models.FloatField(null=True, blank=True)
    description = models.TextField(blank=True)
    actions_per_round = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="Phase override; null = inherit tier template default.",
    )
    damage_multiplier = models.DecimalField(
        max_digits=4,
        decimal_places=2,
        default=Decimal("1.0"),
        help_text="Enrage damage multiplier for this phase.",
    )
    extra_actions = models.PositiveIntegerField(
        default=0,
        help_text="Additional actions beyond actions_per_round.",
    )
    reinforcement_template = models.ForeignKey(
        "CreatureTemplate",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        help_text="CreatureTemplate to spawn as adds on phase entry.",
    )
    reinforcement_count = models.PositiveIntegerField(default=0)


class BossPhase(AbstractPhaseConfig):
    """One stage of a boss fight (runtime row on a CombatOpponent)."""

    opponent = models.ForeignKey(
        CombatOpponent,
        on_delete=models.CASCADE,
        related_name="phases",
    )
    # Runtime break-bar fields — stamped from BreakBarConfig at spawn time.
    break_bar_threshold = models.PositiveIntegerField(
        default=0,
        help_text="Break-bar threshold; 0 = no bar for this phase.",
    )
    vulnerability_rounds = models.PositiveIntegerField(
        default=0,
        help_text="Window duration; stamped from BreakBarConfig at spawn.",
    )
    vulnerability_intensity_bonus = models.PositiveIntegerField(
        default=0,
        help_text=(
            "Intensity bonus during window; from BreakBarConfig. "
            "Power-ledger term (feeds power_intensity_bonus), NOT the engagement's "
            "intensity_modifier."
        ),
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["opponent", "phase_number"],
                name="unique_phase_per_opponent",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.opponent.name} Phase {self.phase_number}"


class ComboDefinition(DiscoverableContent, SharedMemoryModel):
    """Staff-authored combo that multiple PCs can trigger together."""

    name = models.CharField(max_length=200)
    slug = models.SlugField(max_length=200, unique=True)
    description = models.TextField(blank=True)
    hidden = models.BooleanField(
        default=True,
        help_text="Hidden until learned by at least one PC.",
    )
    discoverable_via_training = models.BooleanField(default=True)
    discoverable_via_combat = models.BooleanField(default=True)
    discoverable_via_research = models.BooleanField(default=False)
    minimum_probing = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="Probing counter required on target before this combo is available.",
    )
    bypass_soak = models.BooleanField(
        default=True,
        help_text=(
            "Whether the combo's damage ignores the target's toughness mitigation: the share "
            "of the damage that toughness would take off is not taken off."
        ),
    )
    bonus_damage = models.PositiveIntegerField(
        default=0,
        help_text="Flat bonus damage added when the combo fires.",
    )
    discovery_first_body = models.TextField(
        blank=True,
        help_text=(
            "Gamewide announcement body for first-ever discovery. Must NOT name the "
            "discoverer. Example: 'For the first time, a covenant has unleashed "
            "Firestorm Fusion in battle.'"
        ),
    )
    discovery_personal_body = models.TextField(
        blank=True,
        help_text=(
            "Personal announcement body for repeat discovery. Example: "
            "'Your covenant has discovered Firestorm Fusion.'"
        ),
    )

    # === Clash fields (Task 1.5) ===
    required_clash_flavor = models.CharField(
        max_length=10,
        choices=ClashFlavor.choices,
        null=True,
        blank=True,
        help_text=(
            "If set, this combo is only available during a Clash of the specified flavor. "
            "Null means the combo is not clash-gated."
        ),
    )
    required_clash_window_condition = models.ForeignKey(
        "arxii.ConditionTemplate",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "Clash-window gate: the target must have an active instance of this condition "
            "for the combo to be available. Null means no window condition is required."
        ),
    )

    # === Finisher fields (#5424): a combo with a required progress condition is a finisher ===
    required_progress_condition = models.ForeignKey(
        "arxii.ConditionTemplate",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="finisher_combos",
        help_text=(
            "Makes this combo a finisher (#5424). Each contributor carries this build-up "
            "condition, and the finisher is available once the contributors have built it up. "
            "Blank means the combo needs no build-up."
        ),
    )
    required_progress_stage = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        help_text="The stage the build-up condition must have reached (#5424). Blank: any.",
    )

    def clean(self) -> None:
        """Validate the combo invariant: minimum 2 slots (#2051).

        Combos are structurally multi-PC — a solo player cannot fill 2+ distinct
        action slots. This check catches programmatic edits and raw ORM saves
        once slots exist. Admin creation is guarded separately by
        ``ComboSlotInline.min_num``.

        At creation time (before slots are saved), this is a no-op: Django's
        admin ``save_model`` → ``save_related`` ordering means slots are written
        after the definition, so ``self.pk`` may be set but ``slots`` is empty.
        The admin inline's ``min_num=2, validate_min=True`` is the creation-time
        guard; this ``clean()`` is the post-creation belt.
        """
        super().clean()
        if self.pk is not None:
            slot_count = self.slots.count()
            if slot_count < COMBO_MIN_SLOTS:
                msg = (
                    f"Combo '{self.name}' has {slot_count} slot(s); combos require "
                    "at least 2 slots (they are never solo — #2051)."
                )
                raise ValidationError({"slots": msg})

    def __str__(self) -> str:
        return self.name


class ComboSlot(SharedMemoryModel):
    """One required participant slot in a combo definition."""

    combo = models.ForeignKey(
        ComboDefinition,
        on_delete=models.CASCADE,
        related_name="slots",
    )
    slot_number = models.PositiveIntegerField()
    required_action_type = models.ForeignKey(
        "arxii.EffectType",
        on_delete=models.PROTECT,
        related_name="combo_slots",
        help_text="The EffectType the PC's focused action must match.",
    )
    resonance_requirement = models.ForeignKey(
        "arxii.Resonance",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="combo_slots",
        help_text="Required resonance on the technique's gift. Null means any.",
    )
    required_archetype = models.CharField(
        max_length=20,
        choices=RoleArchetype.choices,
        blank=True,
        default="",
        help_text=(
            "#2022: Required covenant role archetype for this slot's participant. "
            "Blank means any archetype. Lets authored combos require specific role "
            "composition (e.g. Slot 1: SWORD, Slot 2: SHIELD)."
        ),
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["combo", "slot_number"],
                name="unique_slot_per_combo",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.combo.name} Slot {self.slot_number}"

    @property
    def requirement_label(self) -> str:
        """What this slot asks of a declared action, as a player reads it (#3553).

        ``"Attack"``, ``"Attack (Fire)"``, ``"Attack (Fire, Shield role)"``.
        """
        qualifiers: list[str] = []
        if self.resonance_requirement_id is not None:
            qualifiers.append(self.resonance_requirement.name)
        if self.required_archetype:
            qualifiers.append(f"{RoleArchetype(self.required_archetype).label} role")
        label = self.required_action_type.name
        if qualifiers:
            label = f"{label} ({', '.join(qualifiers)})"
        return label


class ComboLearning(SharedMemoryModel):
    """Record that a PC knows a particular combo."""

    combo = models.ForeignKey(
        ComboDefinition,
        on_delete=models.CASCADE,
        related_name="learnings",
    )
    character_sheet = models.ForeignKey(
        CHARACTER_SHEET_MODEL,
        on_delete=models.CASCADE,
        related_name="combo_learnings",
    )
    learned_via = models.CharField(
        max_length=20,
        choices=ComboLearningMethod.choices,
    )
    learned_at = models.DateTimeField(auto_now_add=True)
    use_count = models.PositiveIntegerField(
        default=0,
        help_text="Times this combo has fired for this character.",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["combo", "character_sheet"],
                name="unique_combo_per_character",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.character_sheet} knows {self.combo.name}"


class ComboSignature(SharedMemoryModel):
    """Authored narrative flourish for a covenant's repeated use of a combo.

    One row per (covenant, combo). Unlocks when the covenant's total member
    use_count meets unlock_threshold. Pure narrative — no mechanical rider.
    """

    covenant = models.ForeignKey(
        "arxii.Covenant",
        on_delete=models.CASCADE,
        related_name="combo_signatures",
    )
    combo = models.ForeignKey(
        ComboDefinition,
        on_delete=models.CASCADE,
        related_name="signatures",
    )
    signature_name = models.CharField(max_length=200)
    flourish_narrative = models.TextField(
        blank=True,
        help_text="Cosmetic clause appended to the finisher beat.",
    )
    unlock_threshold = models.PositiveIntegerField(
        default=3,
        help_text="Total covenant-member use_count required to unlock.",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["covenant", "combo"],
                name="unique_signature_per_covenant_combo",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.signature_name} ({self.covenant} / {self.combo})"


class CombatParticipant(PopsParentRowsMixin, EncounterPayloadRowMixin, SharedMemoryModel):
    """A PC in a combat encounter."""

    encounter_cache_name = "participants_cached"
    # The sheet's ``cached_combat_participations`` list (#5403).
    parent_cached_rows: ClassVar[list[tuple[str, str]]] = [
        ("character_sheet", "cached_combat_participations")
    ]

    encounter = models.ForeignKey(
        CombatEncounter,
        on_delete=models.CASCADE,
        related_name="participants",
    )
    character_sheet = models.ForeignKey(
        CHARACTER_SHEET_MODEL,
        on_delete=models.CASCADE,
        related_name="combat_participations",
    )
    covenant_role = models.ForeignKey(
        "arxii.CovenantRole",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="combat_participations",
    )
    status = models.CharField(
        max_length=20,
        choices=ParticipantStatus.choices,
        default=ParticipantStatus.ACTIVE,
    )
    reactions_used = models.PositiveSmallIntegerField(
        default=0,
        help_text=(
            "Reactions (dodges, interposes, catches) this participant has made this round "
            "(#2639, #4676). Reset to 0 in begin_declaration_phase. No cap: each one makes "
            "the next reaction's roll harder by MovementConfig.reaction_difficulty_step."
        ),
    )
    dodges_used = models.PositiveSmallIntegerField(
        default=0,
        db_default=0,
        help_text=(
            "Dodges (only dodges, never interposes or catches) this participant has made this "
            "round (#5424). Reset to 0 in begin_declaration_phase. Each one after the first "
            "makes the next dodge cost more anima (``ramp_surcharge``)."
        ),
    )
    dodge_enabled = models.BooleanField(
        default=True,
        help_text=(
            "Magic helps her defend (#4676). Off drops only magic from a defense: techniques, "
            "the Phase Step ward and gear that costs anima per use. Trained movement and "
            "plain gear still move her. Held across the fight until she changes it (#5424)."
        ),
    )
    compulsion_attempt_round = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text=(
            "The round in which she last failed to leave or change back against a "
            "compulsion (#4802). She may try again from the next round. Written by the "
            "leave and revert roll; nobody edits it."
        ),
    )
    dodge_landing = models.ForeignKey(
        "arxii.Position",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "Where she lands if she dodges this round, when her capability reaches it (#4676). "
            "Null dodges in place. Private to her; reset each round."
        ),
    )
    dodge_technique = models.ForeignKey(
        "arxii.Technique",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "Which of her techniques answers her automatic dodges in this fight (#5066). "
            "Null: her saved default (CharacterTechnique.default_dodge), else her strongest "
            "matching source. Set from her dodge plan; private to her."
        ),
    )
    dodge_into_soulfray = models.BooleanField(
        default=True,
        help_text=(
            "Keep dodging with a technique when the cast would overspend her anima into "
            "Soulfray or deepen it (#5066). Off: such a dodge is skipped and costs nothing. "
            "Set from her dodge plan and the Soulfray check-in on her turn."
        ),
    )
    auto_pull_defense = models.BooleanField(
        default=False,
        help_text=(
            "Pull threads for defense the first time she is attacked in a round with no pull "
            "of her own (#5066): every related thread, of any resonance, not already "
            "working for her, at her saved tier. Set from her dodge plan."
        ),
    )
    defense_pull_tier = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        help_text="The tier (1 to 3) of her automatic defensive pull (#5066).",
    )
    hops_used = models.PositiveSmallIntegerField(
        default=0,
        help_text=(
            "Hops this participant has moved on the battle map this round (#4607). "
            "Reset to 0 in begin_declaration_phase. A move during declaration is "
            "allowed while this is below the character's hop budget "
            "(world.combat.services.movement_budget.hops_for)."
        ),
    )
    insight_used = models.BooleanField(
        default=False,
        help_text=(
            "#2645: True once this participant has produced their once-per-encounter "
            "Insight (the Know need's ace). A per-encounter row needs no reset "
            "machinery — a fresh encounter mints a fresh CombatParticipant."
        ),
    )
    weakness_reading_used = models.BooleanField(
        default=False,
        help_text=(
            "#2665: True once this participant has produced their once-per-encounter "
            "weakness reading (the Sage vow's boss-reading rider). A per-encounter "
            "row needs no reset machinery — a fresh encounter mints a fresh "
            "CombatParticipant."
        ),
    )
    sent_flying_damage = models.PositiveIntegerField(
        default=0,
        help_text=(
            "The triggering hit's damage, stamped when a `sends_flying` "
            "ThreatPoolEntry's attack applies the Sent Flying marker condition "
            "to this participant (#2638). v1 carrier choice: rather than a new "
            "model, the amount rides this single field (only one Sent Flying "
            "marker can be active on a participant at a time — the condition "
            "is non-stackable) so world.combat.services._resolve_sent_flying_markers "
            "can compute the unanswered-impact debit "
            "(floor(sent_flying_damage * SENT_FLYING_IMPACT_FRACTION)) at end of "
            "round without threading extra state through the condition system. "
            "0 = not currently marked; cleared back to 0 on catch or landing."
        ),
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["encounter", "character_sheet"],
                name="unique_participant_per_encounter",
            ),
        ]

    @cached_property
    def current_position(self) -> "Position | None":
        """Return the Position this participant's character currently occupies, or None.

        Derived — never stored. Returns None if the character has no ObjectPosition row.
        """
        from world.areas.positioning.services import position_of  # noqa: PLC0415

        obj = self.character_sheet.character
        return position_of(obj) if obj is not None else None

    def __str__(self) -> str:
        if self.covenant_role_id:
            return f"{self.character_sheet} ({self.covenant_role.name})"
        return f"{self.character_sheet}"

    @PrunedCachedProperty
    def cached_declared_actions(self) -> list["CombatRoundAction"]:
        """What this fighter declared, across every round (#5642). The reader picks the round,
        so the list outlives a round's end. Cleared by any ``CombatRoundAction`` save or
        delete (``PopsParentRowsMixin``)."""
        return list(self.round_actions.select_related("focused_opponent_target"))


class VowAddedEffectFiring(SharedMemoryModel):
    """One combat firing of a limited-frequency ``VowAddedEffect`` (#4581).

    Play state: the ledger behind ``VowEffectFrequency.ONCE_PER_ROUND`` and
    ``ONCE_PER_FIGHT``. ``participant`` is the HOLDER whose vow fired (not
    necessarily the caster, for an ally-beneficiary row), ``round_number`` the
    encounter round it fired in. Written only when the cast succeeds, so a
    failed cast never spends the effect. Each participant row is per
    encounter, so a new fight starts with an empty ledger.
    """

    participant = models.ForeignKey(
        CombatParticipant,
        on_delete=models.CASCADE,
        related_name="vow_effect_firings",
    )
    effect = models.ForeignKey(
        "arxii.VowAddedEffect",
        on_delete=models.CASCADE,
        related_name="firings",
    )
    round_number = models.PositiveIntegerField()

    class Meta:
        ordering = ["pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["participant", "effect", "round_number"],
                name="vow_added_effect_firing_unique",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.participant} fired effect {self.effect_id} in round {self.round_number}"


class CombatRoundAction(
    PopsParentRowsMixin, RelatedCacheClearingMixin, CommittingDeclaration, SharedMemoryModel
):
    """A PC's declared actions for a round.

    ``related_cache_fields = ["interaction"]`` is the PRIMARY invalidation for
    ``Interaction.cached_round_actions`` — not a fallback behind direct
    write-site mutation. Combat resolution writes ``interaction``/resolves this
    row from 16 scattered call sites across ``services.py``/``simulation.py``,
    too many to mutate individually (#3816 Decision 5), so every save routes
    through ``RelatedCacheClearingMixin`` instead.
    """

    # The participant's ``cached_declared_actions`` list (#5642).
    parent_cached_rows: ClassVar[list[tuple[str, str]]] = [
        ("participant", "cached_declared_actions")
    ]

    related_cache_fields: ClassVar[list[str]] = ["interaction"]
    #: Interaction.cached_round_actions filters solely via the interaction FK
    #: (both the view Prefetch and the model fallback) -- safe to skip the
    #: clear on the ~16 scattered saves that touch round_number/is_ready/etc.
    #: without touching interaction. The ONE save that legitimately needs the
    #: clear is the interaction transition itself (None -> set, an UPDATE
    #: here since interaction is nullable and set later, not at creation) --
    #: the snapshot-diff mechanism still catches that, since it compares the
    #: FK's raw id, not whether this is a create (#3816 final review; see the
    #: flag's docstring on the mixin).
    skip_related_cache_clear_when_fk_unchanged: ClassVar[bool] = True

    confirm_soulfray_risk = models.BooleanField(
        default=False,
        help_text="Player accepted the soulfray risk for this declared cast.",
    )
    from_entrance = models.BooleanField(
        default=False,
        help_text="True when this declared action originated as a dramatic technique "
        "entrance cast (#2183), stamped by seed_or_feed_encounter_from_cast so a later "
        "task can fire recognition when the declared cast resolves.",
    )
    participant = models.ForeignKey(
        CombatParticipant,
        on_delete=models.CASCADE,
        related_name="round_actions",
    )
    round_number = models.PositiveIntegerField()
    focused_category = models.CharField(
        max_length=20,
        choices=ActionCategory.choices,
        null=True,
        blank=True,
    )
    effort_level = models.CharField(
        max_length=20,
        choices=EffortLevel.choices,
        default=EffortLevel.MEDIUM,
    )
    declared_by_compulsion = models.BooleanField(
        default=False,
        help_text=(
            "True when compulsion resolution declared this strike in place of the player's "
            "own declaration (#4802). Set once at the round lock; the cast-stopped line reads "
            "it so a compelled strike is not told to accept a risk it never chose."
        ),
    )
    compulsion_penalty = models.PositiveSmallIntegerField(
        default=0,
        help_text=(
            "Penalty in points on this action's roll from an ACTS_STRAINED compulsion resist "
            "(#4802). Set by compulsion resolution when the round locks; the action roll reads it."
        ),
    )
    focused_action = models.ForeignKey(
        TECHNIQUE_MODEL,
        on_delete=models.CASCADE,
        related_name="+",
        null=True,
        blank=True,
        help_text="Null when player did not declare (passives only).",
    )
    is_ready = models.BooleanField(
        default=False,
        help_text="Player signals they are done with declaration and combo decisions.",
    )
    focused_opponent_target = models.ForeignKey(
        CombatOpponent,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    focused_ally_target = models.ForeignKey(
        "CombatParticipant",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    focused_wound = models.ForeignKey(
        "arxii.Wound",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="The wound of the ally a declared heal names (#5436); null mends the largest.",
    )
    rally_resonance = models.ForeignKey(
        "arxii.Resonance",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        help_text="The ally's resonance a Rally names (#5124); null for any other action.",
    )
    rally_target = models.ForeignKey(
        "CombatParticipant",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="The ally this round's social Rally aims at",
    )
    # Every writer of this action row must set or clear this field. The row is rewritten whole
    # by each declaration kind (``declare_action``'s update_or_create and the per-kind writers
    # in ``declarations/``), so a writer that leaves it out would carry the previous
    # declaration's pick into a cast that never named it (#5231). The cast kinds set it; every
    # other kind writes None, and a passive-slot call keeps the focused cast's own pick.
    cast_resonance = models.ForeignKey(
        "arxii.Resonance",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "The resonance the declared cast is worked in (#5231); null works it in the "
            "default one."
        ),
    )
    maneuver = models.CharField(
        max_length=20,
        choices=CombatManeuver.choices,
        null=True,
        blank=True,
        help_text=(
            "Special maneuver this declaration is "
            "(flee/cover/yield/interpose/use_item); null = normal action."
        ),
    )
    item_instance = models.ForeignKey(
        "arxii.ItemInstance",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "Item to use when maneuver == USE_ITEM; the chosen weapon when maneuver == "
            "STRIKE (empty means bare hands)."
        ),
    )
    strike_thrown = models.BooleanField(
        default=False,
        help_text=(
            "A Strike made by throwing its weapon (#5026): only a weapon its template marks "
            "as able to be thrown. Rewritten with each declaration."
        ),
    )
    succor_resolution = models.FloatField(
        null=True,
        blank=True,
        help_text=(
            "Cached graded outcome (0.0/0.5/1.0) of this round's Succor resolution, set on "
            "first dispatch and reused for every subsequent hazard row the same round (#1744)."
        ),
    )

    physical_passive = models.ForeignKey(
        TECHNIQUE_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    social_passive = models.ForeignKey(
        TECHNIQUE_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    mental_passive = models.ForeignKey(
        TECHNIQUE_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    combo_upgrade = models.ForeignKey(
        ComboDefinition,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="round_actions",
        help_text="If this action was upgraded to a combo, which combo.",
    )
    cast_destination = models.ForeignKey(
        POSITION_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "Declared cast destination for single-position techniques "
            "(Phase Jump / Force Grip / zone hazards). Null when the cast "
            "targets no position. (#2206)"
        ),
    )
    cast_position_a = models.ForeignKey(
        POSITION_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="First endpoint of a declared position pair (Barricade). (#2206)",
    )
    cast_position_b = models.ForeignKey(
        POSITION_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="Second endpoint of a declared position pair (Barricade). (#2206)",
    )
    redirect_opponent_target = models.ForeignKey(
        CombatOpponent,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "Declared redirect destination — a chosen-enemy CombatOpponent (#2210). "
            "Mutually exclusive with redirect_object_target; both null means 'away' "
            "(the universal fallback)."
        ),
    )
    # noqa: OBJECTDB_FIELD
    # ObjectDB by design (#2608): any object in the room may be volatile (the help
    # text below says the same); a narrower model would exclude the prop case.
    redirect_object_target = models.ForeignKey(
        OBJECTS_OBJECTDB_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "Declared redirect destination — a volatile object in the encounter room "
            "(#2210). ObjectDB is correct here (any object may be volatile), not a "
            "narrower model. Mutually exclusive with redirect_opponent_target; both "
            "null means 'away' (the universal fallback)."
        ),
    )
    # noqa: OBJECTDB_FIELD
    # ObjectDB by design (#4154): a volatile object can be any object a GM stages a
    # property on, so a narrower model would exclude the prop case.
    volatile_object_target = models.ForeignKey(
        OBJECTS_OBJECTDB_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "The volatile object this action sets off, for a technique cast or a "
            "capability attempt aimed at it (#4154). Null when the action sets off nothing."
        ),
    )
    interaction = models.ForeignKey(
        "arxii.Interaction",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="combat_round_actions",
        db_constraint=False,
        help_text=(
            "The ACTION-mode Interaction created when this round-action "
            "resolved. Null for unresolved declarations and for legacy rows "
            "predating this PR."
        ),
    )
    interaction_timestamp = models.DateTimeField(
        null=True,
        blank=True,
        db_index=True,
        help_text=(
            "Denormalized from interaction.timestamp. Required because "
            "arxii_interaction is range-partitioned by timestamp — the composite "
            "FK constraint targets (interaction_id, interaction_timestamp). "
            "Populated atomically with interaction_id by create_action_interaction."
        ),
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["participant", "round_number"],
                name="unique_action_per_participant_per_round",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        # A cast names at most one target: an opponent, an ally or a volatile object (#4154).
        targets = [
            self.focused_opponent_target_id,
            self.focused_ally_target_id,
            self.volatile_object_target_id,
        ]
        if sum(target is not None for target in targets) > 1:
            msg = "Action can target only one of an opponent, an ally or an object."
            raise ValidationError(msg)
        if self.redirect_opponent_target_id and self.redirect_object_target_id:
            msg = "A redirect declaration cannot target both an enemy and an object."
            raise ValidationError(msg)

    @property
    def cast_notice(self) -> "CastNotice":
        """Who noticed this action's technique: rolled once, for all of it (#5659).

        A guard by technique can answer a blow before its turn, and more than one. Every line
        of it reads the same answer. Kept in memory: the cast's stored row keeps it for later
        rounds. An action declared again with another technique asks again. A contact-range
        technique, or a caster whose style hides nothing, is never hidden and costs no roll.

        Combat has no ``cast_openly``: a deliberate reveal in a fight is its own surface (#2734).
        """
        from world.magic.services.cast_observation import CastNotice  # noqa: PLC0415

        notice = self.__dict__.get("_cast_notice")
        if notice is None or notice.technique != self.focused_action:
            notice = CastNotice(self.participant.character_sheet.character, self.focused_action)
            self.__dict__["_cast_notice"] = notice
        return notice

    def __str__(self) -> str:
        action_name = self.focused_action.name if self.focused_action else "passives only"
        return f"{self.participant} Round {self.round_number}: {action_name}"


class CombatRoundActionTarget(SharedMemoryModel):
    """Extra-target join table for AoE / multi-target CombatRoundActions (#1321).

    For AREA and FILTERED_GROUP techniques, every targeted ``CombatOpponent``
    gets one row here.  SINGLE and SELF techniques leave this table empty and
    read ``CombatRoundAction.focused_opponent_target`` directly (backward-compat).

    The primary opponent is ALSO stored here alongside the secondary targets so
    that AoE loops can iterate a single queryset without a union.

    No FK to ObjectDB — always FK to the typed ``CombatOpponent`` model.
    """

    action = models.ForeignKey(
        CombatRoundAction,
        on_delete=models.CASCADE,
        related_name="extra_targets",
        help_text="The round action that owns this target list.",
    )
    opponent = models.ForeignKey(
        CombatOpponent,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="action_targets",
        help_text="Targeted opponent; null is reserved for future ally-AoE rows.",
    )

    class Meta:
        ordering = ["pk"]

    def __str__(self) -> str:
        return f"CombatRoundActionTarget(action={self.action_id}, opponent={self.opponent_id})"


class CombatOpponentAction(SharedMemoryModel):
    """NPC action for a round."""

    opponent = models.ForeignKey(
        CombatOpponent,
        on_delete=models.CASCADE,
        related_name="round_actions",
    )
    round_number = models.PositiveIntegerField()
    threat_entry = models.ForeignKey(
        ThreatPoolEntry,
        on_delete=models.CASCADE,
        related_name="+",
    )
    targets = models.ManyToManyField(
        CombatParticipant,
        related_name="incoming_attacks",
    )
    opponent_targets = models.ManyToManyField(
        CombatOpponent,
        related_name="incoming_opponent_attacks",
        help_text="Opponent targets (#1584): an ALLY summon attacks ENEMY "
        "opponents. Exactly one of targets / opponent_targets is populated per "
        "action — the participant pool when it has hostile PCs, else this.",
    )
    damage_scale = models.FloatField(
        default=1.0,
        help_text=(
            "Multiplier applied to this opponent's attack damage on resolution (#2637). "
            "1.0 (default) is today's unscaled behavior. A matured wind-up "
            "(PendingOpponentAttack) sets this from its downgrade ladder — "
            "x(1 - 0.25*downgrades), floored at x0.25 — so a wrecked telegraph "
            "lands weaker without touching the authored ThreatPoolEntry row."
        ),
    )
    matured_from_called_out_windup = models.BooleanField(
        default=False,
        help_text=(
            "Stamped True at wind-up maturation (#2638) when the "
            "PendingOpponentAttack this action was synthesized from carried "
            "called_out=True (#2637 design 6). PendingOpponentAttack is deleted "
            "at maturation, so this is the only surviving record of whether the "
            "attack that lands was called out — read by a sends_flying "
            "consequence's celebration broadcast to credit the auto-caller "
            "alongside the catcher. False (the default) for every non-wind-up "
            "same-round action."
        ),
    )
    covered_position = models.ForeignKey(
        "arxii.Position",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "The place a place-covering attack lands on, copied from its wind-up at "
            "maturation (#4676). Null for any other attack: a place-covering attack "
            "with no wind-up covers its target's place when it resolves."
        ),
    )

    def __str__(self) -> str:
        return f"{self.opponent.name} Round {self.round_number}: {self.threat_entry.name}"


class PendingOpponentAttack(SharedMemoryModel):
    """A telegraphed NPC attack winding up before it lands (#2637).

    Created by ``world.combat.services.plan_opponent_round`` at NPC
    declaration when the chosen ``ThreatPoolEntry.windup_rounds > 0``, INSTEAD
    of a same-round ``CombatOpponentAction``. Matured by
    ``world.combat.services._mature_pending_opponent_attacks`` at the top of
    ``resolve_round`` once ``resolves_round`` is reached: fizzles outright at
    ``downgrades >= 3`` (the "perfect chain" — F-6c), else synthesizes a real
    ``CombatOpponentAction`` (``damage_scale`` carrying the downgrade ladder)
    that the normal NPC-resolution pipeline resolves unmodified, then deletes
    this row either way.

    Clones the deferred-then-reactive shape of ``world.scenes.models.
    PendingSuddenHarm`` (#1316) rather than importing it — that model is a
    single-round out-of-combat bystander harm; this one is a multi-round,
    combat-native, interceptible telegraph with its own maturation and
    downgrade bookkeeping.
    """

    encounter = models.ForeignKey(
        CombatEncounter,
        on_delete=models.CASCADE,
        related_name="pending_opponent_attacks",
    )
    opponent = models.ForeignKey(
        CombatOpponent,
        on_delete=models.CASCADE,
        related_name="pending_attacks",
    )
    threat_entry = models.ForeignKey(
        ThreatPoolEntry,
        on_delete=models.PROTECT,
        related_name="+",
    )
    target = models.ForeignKey(
        CombatParticipant,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="+",
        help_text="v1 single-target. Null when the entry is room-targeting.",
    )
    covered_position = models.ForeignKey(
        "arxii.Position",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "For a place-covering attack, the place it lands on, fixed when it was "
            "telegraphed (#4676)."
        ),
    )
    declared_round = models.PositiveIntegerField(
        help_text="The round this wind-up was declared/telegraphed.",
    )
    resolves_round = models.PositiveIntegerField(
        help_text="The round this wind-up matures and resolves. Always > declared_round.",
    )
    called_out = models.BooleanField(
        default=False,
        help_text=(
            "Auto-called by a flagged CovenantRole.calls_out_windups engaged "
            "member at most once per round per encounter (#2637 design 6). A "
            "called-out wind-up's interception downgrade is +2 instead of +1."
        ),
    )
    downgrades = models.PositiveSmallIntegerField(
        default=0,
        help_text=(
            "Interception hits landed on the winding-up opponent before maturation. "
            ">= 3 fully cancels the attack; otherwise scales its damage down."
        ),
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["resolves_round", "pk"]
        constraints = [
            models.CheckConstraint(
                check=Q(resolves_round__gt=F("declared_round")),
                name="pendingopponentattack_resolves_after_declared",
            ),
        ]

    def __str__(self) -> str:
        return (
            f"PendingOpponentAttack({self.opponent.name}: {self.threat_entry.name}, "
            f"resolves round {self.resolves_round})"
        )


class CombatOpponentMove(SharedMemoryModel):
    """One opponent's movement plan for one round (#4607, slice 2 of #4576).

    Written at NPC selection beside the opponent's attack rows (CombatOpponentAction),
    and read in the opponent's resolution slot, where it moves before its first attack.
    The plan is advisory: the path is re-planned against live positions when it runs,
    so ``goal_position`` is only a hint. A separate table from CombatOpponentAction
    because an attack row always has a threat entry and an opponent can have several;
    a move plan is one per opponent per round and usually has no entry.
    """

    opponent = models.ForeignKey(
        CombatOpponent,
        on_delete=models.CASCADE,
        related_name="round_moves",
    )
    round_number = models.PositiveIntegerField()
    kind = models.CharField(
        max_length=20,
        choices=OpponentMoveKind.choices,
    )
    goal_position = models.ForeignKey(
        POSITION_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "Where the opponent was heading when the plan was made. A hint only: "
            "the move is re-planned from live positions in its resolution slot."
        ),
    )
    # CASCADE, not SET_NULL: a Bash plan must name its wall (check constraint below), so
    # nulling it on an edge delete would make the database refuse the delete. A plan
    # for a wall that no longer exists is meaningless; it goes with the wall.
    barrier_edge = models.ForeignKey(
        "arxii.PositionEdge",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="+",
        help_text="The wall this opponent attacks. Required for Bash a barrier.",
    )
    threat_entry = models.ForeignKey(
        ThreatPoolEntry,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "The attack used to bash the wall, or the strike held for Wait for an "
            "opening. Required for both."
        ),
    )
    fired = models.BooleanField(
        default=False,
        help_text="For Wait for an opening: True once the held strike has gone off this round.",
    )

    class Meta:
        ordering = ["round_number", "pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["opponent", "round_number"],
                name="combatopponentmove_one_per_opponent_round",
            ),
            models.CheckConstraint(
                check=~Q(kind=OpponentMoveKind.BASH)
                | Q(barrier_edge__isnull=False, threat_entry__isnull=False),
                name="combatopponentmove_bash_needs_edge_and_entry",
            ),
            models.CheckConstraint(
                check=~Q(kind=OpponentMoveKind.WAIT) | Q(threat_entry__isnull=False),
                name="combatopponentmove_wait_needs_entry",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.opponent.name} Round {self.round_number}: {self.get_kind_display()}"


class SustainedAction(PopsParentRowsMixin, SharedMemoryModel):
    """A PC's multi-round commitment: a ritual under fire, or a winding-up technique (#2705).

    The PC-side mirror of ``PendingOpponentAttack``. Declared in one round,
    matures ``resolves_round - declared_round`` rounds later. ``absorption_budget``
    is written once at declaration from a ``Concentration`` check; every landing
    hit on the participant wears ``downgrades`` up by its damage, and the commitment breaks
    when ``downgrades >= absorption_budget`` (a pool of damage sized by the commitment's
    level, #5424).

    Extends ADR-0161's pre-armed shape rather than reopening it: Concentration is
    rolled ONCE, at declaration — there is still no mid-round check inserted into
    the resolution loop. Unlike the NPC row there is no damage ramp; a held action
    resolves at full effect or not at all (ADR-0188).
    """

    parent_cached_rows: ClassVar[list[tuple[str, str]]] = [
        ("encounter", "cached_sustained_actions")
    ]

    encounter = models.ForeignKey(
        CombatEncounter,
        on_delete=models.CASCADE,
        related_name="sustained_actions",
    )
    participant = models.ForeignKey(
        CombatParticipant,
        on_delete=models.CASCADE,
        related_name="sustained_actions",
    )
    sustained_kind = models.CharField(max_length=16, choices=SustainedKind.choices)
    ritual = models.ForeignKey(
        "arxii.Ritual",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        help_text="Set for SustainedKind.RITUAL; null otherwise.",
    )
    technique = models.ForeignKey(
        TECHNIQUE_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        help_text="Set for SustainedKind.TECHNIQUE; null otherwise.",
    )
    declared_action = models.ForeignKey(
        CombatRoundAction,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "The declaring round action, cloned into the maturation round when the "
            "commitment holds. Set for TECHNIQUE; null for RITUAL (a ritual is "
            "declared through PerformRitualAction, not the combat declaration seam)."
        ),
    )
    declared_round = models.PositiveIntegerField()
    resolves_round = models.PositiveIntegerField()
    absorption_budget = models.PositiveSmallIntegerField(
        help_text=(
            "The pool of damage this commitment holds through: how much landing hits "
            "can take before it breaks. Written once at declaration from the "
            "technique's level and the Concentration roll; never recomputed."
        ),
    )
    outcome_snapshot = models.ForeignKey(
        CHECK_OUTCOME_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "The declaration-time Concentration outcome, so logs and UI can say WHY "
            "the budget is what it is instead of showing a bare number. Null only "
            "when the check produced no outcome row."
        ),
    )
    downgrades = models.PositiveSmallIntegerField(
        default=0,
        help_text="How much of the damage pool landing hits have worn down so far.",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["resolves_round", "pk"]
        constraints = [
            models.CheckConstraint(
                check=Q(resolves_round__gt=F("declared_round")),
                name="sustainedaction_resolves_after_declared",
            ),
            # Exactly-one payload per kind — the ThreadPullEffect shape
            # (world/magic/models/threads.py:203+), mirrored from clean().
            models.CheckConstraint(
                check=(
                    ~Q(sustained_kind="RITUAL")
                    | (Q(ritual__isnull=False) & Q(technique__isnull=True))
                ),
                name="sustainedaction_ritual_payload",
            ),
            models.CheckConstraint(
                check=(
                    ~Q(sustained_kind="TECHNIQUE")
                    | (Q(technique__isnull=False) & Q(ritual__isnull=True))
                ),
                name="sustainedaction_technique_payload",
            ),
        ]

    def clean(self) -> None:
        """Mirror the DB payload CheckConstraints so form/admin validation fails early."""
        super().clean()
        if self.sustained_kind == SustainedKind.RITUAL:
            if self.ritual_id is None or self.technique_id is not None:
                msg = "A RITUAL SustainedAction must set ritual and leave technique null."
                raise ValidationError(msg)
        elif self.sustained_kind == SustainedKind.TECHNIQUE and (
            self.technique_id is None or self.ritual_id is not None
        ):
            msg = "A TECHNIQUE SustainedAction must set technique and leave ritual null."
            raise ValidationError(msg)

    @property
    def subject_name(self) -> str:
        """The name of whatever this commitment is holding together.

        Used by the broadcast helpers so they never branch on ``sustained_kind``.
        """
        if self.sustained_kind == SustainedKind.RITUAL:
            return self.ritual.name
        return self.technique.name

    def __str__(self) -> str:
        return (
            f"SustainedAction({self.participant}: {self.subject_name}, "
            f"resolves round {self.resolves_round})"
        )


# =============================================================================
# Resonance Pivot Spec A — Phase 6: CombatPull + CombatPullResolvedEffect
# Spec §2.1 lines 459-540, §3.8 lines 1016-1104.
# =============================================================================


class CombatPull(SharedMemoryModel):
    """Per-(participant, round) commit envelope for a thread pull in combat.

    Captures the tier/threads spent for a participant's pull in a specific round. A pull
    may mix threads of several resonances; each thread is paid from its own resonance
    at the tier's cost (maintainer ruling 2026-11-11, #5066), so what each resonance
    paid is derived from the threads, not stored. Resolved effects are snapshotted into
    CombatPullResolvedEffect rows so that mid-round edits to authoring (or Thread.level)
    cannot retroactively change a committed pull. Spec §2.1 lines 459-466.
    """

    participant = models.ForeignKey(
        COMBAT_PARTICIPANT_MODEL,
        on_delete=models.CASCADE,
        related_name="combat_pulls",
    )
    encounter = models.ForeignKey(
        COMBAT_ENCOUNTER_MODEL,
        on_delete=models.CASCADE,
        related_name="combat_pulls",
    )
    round_number = models.PositiveIntegerField()
    tier = models.PositiveSmallIntegerField()  # 1, 2, or 3
    threads = models.ManyToManyField(
        "arxii.Thread",
        through="arxii.CombatPullThread",
        related_name="combat_pulls",
    )
    resonance_spent = models.PositiveIntegerField()
    anima_spent = models.PositiveIntegerField()
    burned_for = models.CharField(
        max_length=8,
        choices=PullBurnAction.choices,
        blank=True,
        default="",
        help_text=(
            "The declared action the burn strains (a focused cast or a clash "
            "contribution); blank when no burn was asked for."
        ),
    )
    committed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = (("participant", "round_number"),)
        indexes = [
            models.Index(fields=["encounter", "round_number"]),
        ]

    def __str__(self) -> str:
        return (
            f"CombatPull(participant={self.participant_id} "
            f"round={self.round_number} tier={self.tier})"
        )


class CombatPullThread(SharedMemoryModel):
    """One thread in a committed combat pull, with the resonance that pays for it (#5123).

    The payer is a fact about a (pull, thread) pair, and may be a resonance the thread
    holds no row for (the character holds it, so it can pay; it just brings no perks).
    """

    pull = models.ForeignKey(
        CombatPull,
        on_delete=models.CASCADE,
        related_name="pull_threads",
    )
    thread = models.ForeignKey(
        "arxii.Thread",
        on_delete=models.CASCADE,
        related_name="+",
    )
    paying_resonance = models.ForeignKey(
        "arxii.Resonance",
        on_delete=models.PROTECT,
        related_name="+",
        help_text="The resonance this pull charges for the thread, and whose perks apply.",
    )
    kindled_strength = models.PositiveSmallIntegerField(
        default=0,
        help_text="The kindled strength rank the payer had when the pull was committed; 0 = none.",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["pull", "thread"], name="uniq_combat_pull_thread"),
        ]

    def __str__(self) -> str:
        return f"CombatPullThread(pull={self.pull_id} thread={self.thread_id})"


class CombatPullResolvedEffect(SharedMemoryModel):
    """Frozen runtime snapshot of one resolved pull effect.

    Captured at pull-commit time. ``scaled_value`` is already multiplied by
    ``level_multiplier`` so subsequent changes to authoring rows or
    ``Thread.level`` cannot retroactively alter what a committed pull granted.

    Per spec §2.1 lines 530-533: clean() and CheckConstraints enforce that
    exactly one of scaled_value / granted_capability / narrative_snippet is
    populated per kind, mirroring ThreadPullEffect.clean().
    """

    pull = models.ForeignKey(
        CombatPull,
        on_delete=models.CASCADE,
        related_name="resolved_effects",
    )
    kind = models.CharField(max_length=32, choices=EffectKind.choices)
    authored_value = models.IntegerField(null=True, blank=True)
    level_multiplier = models.PositiveSmallIntegerField()
    scaled_value = models.IntegerField(null=True, blank=True)
    vital_target = models.CharField(
        max_length=32,
        choices=VitalBonusTarget.choices,
        null=True,
        blank=True,
    )
    source_thread = models.ForeignKey(
        "arxii.Thread",
        on_delete=models.PROTECT,
        related_name="resolved_pull_effects",
    )
    source_thread_level = models.PositiveSmallIntegerField()
    source_tier = models.PositiveSmallIntegerField()  # 0..pull.tier
    granted_capability = models.ForeignKey(
        "arxii.CapabilityType",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="combat_pull_grants",
    )
    capability_grant_value = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text=(
            "Frozen curved magnitude for CAPABILITY_GRANT rows (#2730). "
            "Computed at pull-commit time via grant_points_from_power with "
            "context_free_power. Null for every other effect_kind."
        ),
    )
    narrative_snippet = models.TextField(blank=True)
    resistance_damage_type = models.ForeignKey(
        "arxii.DamageType",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="combat_pull_resistances",
        help_text="Damage type a RESISTANCE effect mitigates. Null = all damage types (#1580).",
    )

    class Meta:
        # String literals match EffectKind.choices values; constraint coverage in
        # CombatPullResolvedEffectCheckConstraintTests guards against drift. Mirrors
        # ThreadPullEffect's pattern for consistency across pull-effect models.
        constraints = [
            # FLAT_BONUS: requires scaled_value, forbids capability/narrative/vital_target.
            models.CheckConstraint(
                check=(
                    ~models.Q(kind="FLAT_BONUS")
                    | (
                        models.Q(scaled_value__isnull=False)
                        & models.Q(granted_capability__isnull=True)
                        & models.Q(capability_grant_value__isnull=True)
                        & models.Q(narrative_snippet="")
                        & models.Q(vital_target__isnull=True)
                    )
                ),
                name="combatpullresolvedeffect_flat_bonus_payload",
            ),
            # INTENSITY_BUMP: same shape as FLAT_BONUS.
            models.CheckConstraint(
                check=(
                    ~models.Q(kind="INTENSITY_BUMP")
                    | (
                        models.Q(scaled_value__isnull=False)
                        & models.Q(granted_capability__isnull=True)
                        & models.Q(capability_grant_value__isnull=True)
                        & models.Q(narrative_snippet="")
                        & models.Q(vital_target__isnull=True)
                    )
                ),
                name="combatpullresolvedeffect_intensity_bump_payload",
            ),
            # VITAL_BONUS: requires scaled_value AND vital_target,
            # forbids capability/narrative.
            models.CheckConstraint(
                check=(
                    ~models.Q(kind="VITAL_BONUS")
                    | (
                        models.Q(scaled_value__isnull=False)
                        & models.Q(vital_target__isnull=False)
                        & models.Q(granted_capability__isnull=True)
                        & models.Q(capability_grant_value__isnull=True)
                        & models.Q(narrative_snippet="")
                    )
                ),
                name="combatpullresolvedeffect_vital_bonus_payload",
            ),
            # CAPABILITY_GRANT: requires granted_capability AND capability_grant_value,
            # forbids scaled_value / narrative / vital_target.
            models.CheckConstraint(
                check=(
                    ~models.Q(kind="CAPABILITY_GRANT")
                    | (
                        models.Q(granted_capability__isnull=False)
                        & models.Q(capability_grant_value__isnull=False)
                        & models.Q(scaled_value__isnull=True)
                        & models.Q(narrative_snippet="")
                        & models.Q(vital_target__isnull=True)
                    )
                ),
                name="combatpullresolvedeffect_capability_grant_payload",
            ),
            # NARRATIVE_ONLY: requires non-empty snippet, forbids all other payloads.
            models.CheckConstraint(
                check=(
                    ~models.Q(kind="NARRATIVE_ONLY")
                    | (
                        ~models.Q(narrative_snippet="")
                        & models.Q(scaled_value__isnull=True)
                        & models.Q(granted_capability__isnull=True)
                        & models.Q(capability_grant_value__isnull=True)
                        & models.Q(vital_target__isnull=True)
                    )
                ),
                name="combatpullresolvedeffect_narrative_only_payload",
            ),
            # RESISTANCE: requires scaled_value (resistance_amount × level_multiplier),
            # forbids capability/narrative/vital_target. resistance_damage_type is
            # optional (null = all damage types) (#1580).
            models.CheckConstraint(
                check=(
                    ~models.Q(kind="RESISTANCE")
                    | (
                        models.Q(scaled_value__isnull=False)
                        & models.Q(granted_capability__isnull=True)
                        & models.Q(capability_grant_value__isnull=True)
                        & models.Q(narrative_snippet="")
                        & models.Q(vital_target__isnull=True)
                    )
                ),
                name="combatpullresolvedeffect_resistance_payload",
            ),
        ]

    def __str__(self) -> str:
        return (
            f"CombatPullResolvedEffect(pull={self.pull_id} "
            f"kind={self.kind} src_tier={self.source_tier})"
        )

    def clean(self) -> None:
        super().clean()
        validators = {
            EffectKind.FLAT_BONUS: self._clean_flat_bonus,
            EffectKind.INTENSITY_BUMP: self._clean_intensity_bump,
            EffectKind.VITAL_BONUS: self._clean_vital_bonus,
            EffectKind.CAPABILITY_GRANT: self._clean_capability_grant,
            EffectKind.NARRATIVE_ONLY: self._clean_narrative_only,
            EffectKind.RESISTANCE: self._clean_resistance,
        }
        validator = validators.get(self.kind)
        if validator is not None:
            validator()

    def _require_scaled_value_only(self) -> None:
        """FLAT_BONUS / INTENSITY_BUMP shape: scaled_value populated; others empty."""
        if self.scaled_value is None:
            raise ValidationError({"scaled_value": "Required for this kind."})
        if self.granted_capability is not None:
            raise ValidationError({"granted_capability": _MUST_BE_NULL_FOR_KIND})
        if self.capability_grant_value is not None:
            raise ValidationError({"capability_grant_value": _MUST_BE_NULL_FOR_KIND})
        if self.narrative_snippet:
            raise ValidationError({"narrative_snippet": "Must be empty for this kind."})
        if self.vital_target:
            raise ValidationError({"vital_target": _MUST_BE_NULL_FOR_KIND})

    def _clean_flat_bonus(self) -> None:
        self._require_scaled_value_only()

    def _clean_intensity_bump(self) -> None:
        self._require_scaled_value_only()

    def _clean_vital_bonus(self) -> None:
        if self.scaled_value is None:
            raise ValidationError({"scaled_value": "Required for VITAL_BONUS."})
        if not self.vital_target:
            raise ValidationError({"vital_target": "VITAL_BONUS requires vital_target."})
        if self.granted_capability is not None:
            raise ValidationError({"granted_capability": "Must be null for VITAL_BONUS."})
        if self.capability_grant_value is not None:
            raise ValidationError({"capability_grant_value": "Must be null for VITAL_BONUS."})
        if self.narrative_snippet:
            raise ValidationError({"narrative_snippet": "Must be empty for VITAL_BONUS."})

    def _clean_capability_grant(self) -> None:
        if self.granted_capability is None:
            raise ValidationError(
                {"granted_capability": "CAPABILITY_GRANT requires granted_capability."}
            )
        if self.capability_grant_value is None:
            raise ValidationError(
                {"capability_grant_value": "CAPABILITY_GRANT requires capability_grant_value."}
            )
        if self.scaled_value is not None:
            raise ValidationError({"scaled_value": "Must be null for CAPABILITY_GRANT."})
        if self.narrative_snippet:
            raise ValidationError({"narrative_snippet": "Must be empty for CAPABILITY_GRANT."})
        if self.vital_target:
            raise ValidationError({"vital_target": "Must be null for CAPABILITY_GRANT."})

    def _clean_narrative_only(self) -> None:
        # DB constraint only checks != "". clean() is stricter; bypassing clean() can
        # persist whitespace-only snippets.
        if not self.narrative_snippet.strip():
            raise ValidationError({"narrative_snippet": "NARRATIVE_ONLY requires snippet."})
        if self.scaled_value is not None:
            raise ValidationError({"scaled_value": _MUST_BE_NULL_FOR_NARRATIVE_ONLY})
        if self.granted_capability is not None:
            raise ValidationError({"granted_capability": _MUST_BE_NULL_FOR_NARRATIVE_ONLY})
        if self.capability_grant_value is not None:
            raise ValidationError({"capability_grant_value": _MUST_BE_NULL_FOR_NARRATIVE_ONLY})
        if self.vital_target:
            raise ValidationError({"vital_target": _MUST_BE_NULL_FOR_NARRATIVE_ONLY})

    def _clean_resistance(self) -> None:
        # RESISTANCE shape mirrors FLAT_BONUS (scaled_value only); resistance_damage_type
        # is optional (null = all damage types) so it is not validated here (#1580).
        self._require_scaled_value_only()


# =============================================================================
# Consumer-owned bridge: one declared action per (encounter, round, participant)
# =============================================================================


class RoundChallengeDeclaration(PopsParentRowsMixin, SharedMemoryModel):
    """Consumer-owned bridge recording a participant's challenge declaration for a round.

    Mutually exclusive with CombatRoundAction for the same (encounter, round,
    participant) — ``CombatRoundContext.record_declaration`` enforces the invariant
    by deleting the competing row before writing this one, and vice versa.

    The combat app owns this bridge; the mechanics app gets no FK back into combat
    (project rule: bridge tables over cross-system FKs).
    """

    parent_cached_rows: ClassVar[list[tuple[str, str]]] = [
        ("encounter", "cached_challenge_declarations")
    ]

    encounter = models.ForeignKey(
        COMBAT_ENCOUNTER_MODEL,
        on_delete=models.CASCADE,
        related_name="challenge_declarations",
    )
    round_number = models.PositiveIntegerField()
    participant = models.ForeignKey(
        COMBAT_PARTICIPANT_MODEL,
        on_delete=models.CASCADE,
        related_name="challenge_declarations",
    )
    challenge_instance = models.ForeignKey(
        "arxii.ChallengeInstance",
        on_delete=models.CASCADE,
        related_name="combat_declarations",
    )
    challenge_approach = models.ForeignKey(
        "arxii.ChallengeApproach",
        on_delete=models.CASCADE,
        related_name="combat_declarations",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["encounter", "round_number", "participant"],
                name="one_challenge_declaration_per_round",
            ),
        ]

    def __str__(self) -> str:
        return (
            f"RoundChallengeDeclaration("
            f"encounter={self.encounter_id} "
            f"round={self.round_number} "
            f"participant={self.participant_id})"
        )


# =============================================================================
# Clash tuning singletons (Task 1.2)
# =============================================================================


class StrainConfig(SharedMemoryModel):
    """Singleton tuning surface (pk=1) for fatigue from anima and for resonance burning.

    The anima-to-power curve (``conversion_base``, ``diminishing_step`` and
    ``diminishing_floor``) was removed by #5424 with the player's extra anima commitment.
    """

    objects = ArxSharedMemoryManager()

    base_anima_fatigue_ratio = models.PositiveIntegerField(
        default=25,
        help_text=(
            "Percentage of anima spent that converts to fatigue "
            "(e.g. 25 = 25% = 0.25×). 0 = no fatigue from base casts."
        ),
    )
    burn_per_intensity = models.DecimalField(
        max_digits=4,
        decimal_places=2,
        default=Decimal("0.50"),
        help_text=(
            "Resonance a character may burn per point of her runtime intensity when she "
            "strains with a thread pull (the burn ceiling = floor(intensity x this)). "
            "Higher lets stronger casts burn more."
        ),
    )
    safe_burn_per_spare_control = models.PositiveSmallIntegerField(
        default=1,
        help_text="Burned points that become safe for each point of control above intensity.",
    )
    engagement_share_percent = models.PositiveSmallIntegerField(
        default=50,
        validators=[MaxValueValidator(100)],
        help_text=(
            "Percentage (0-100) of the strain bonus a cast earns that is also added to "
            "the caster's engagement intensity modifier, so strained intensity feeds back "
            "into her engagement."
        ),
    )
    dig_deep_fatigue_category = models.CharField(
        max_length=20,
        choices=ActionCategory.choices,
        default=ActionCategory.MENTAL,
        help_text=(
            "Which fatigue pool a character pays from when she digs deep in combat "
            "and holds no free dig deep. Staff set it; the dig deep service reads it."
        ),
    )
    dig_deep_fatigue_cost = models.PositiveSmallIntegerField(
        default=3,
        help_text=(
            "Fatigue a character pays each time she digs deep without a free dig deep, "
            "whatever the roll gives. Staff set it; the dig deep service reads it."
        ),
    )
    free_dig_deeps_per_encouragement = models.PositiveSmallIntegerField(
        default=1,
        help_text=(
            "Free dig deeps an ally gains for each successful Rally aimed at her. Staff set "
            "it; the Rally resolution reads it. 0 means a Rally grants none."
        ),
    )
    intensity_per_control_surrendered = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("0.00"),
        help_text=(
            "Intensity bought per point of control surrendered to Fury, before the roll's "
            "share and the anchor's scaling."
        ),
    )
    strain_check_difficulty_level = models.PositiveSmallIntegerField(
        default=0,
        help_text=(
            "Target difficulty of the strain check a character rolls to push hard when "
            "she burns resonance. Higher makes reaching the burn harder. Authored as a "
            "level (0 = no difficulty): the roll meets that level's baseline."
        ),
    )
    strain_check_type = models.ForeignKey(
        "arxii.CheckType",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="strain_configs",
        help_text=(
            "The check a character rolls to push hard when she burns resonance. Unset "
            "means a burn is refused with a message; the Required content page lists it."
        ),
    )

    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(
        ACCOUNT_DB_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="strain_config_updates",
    )

    def __str__(self) -> str:
        return f"StrainConfig(pk={self.pk})"


class StrainBurnReach(OutcomeTierAward):
    """How much of the resonance a character asked to burn she reaches, per outcome tier.

    The strain check's outcome tier selects one row; ``reach_percent`` of the requested
    (ceiling- and balance-capped) burn is what she reaches and is debited. A better tier
    never reaches less than a worse one. Every canonical CheckOutcome tier needs a row:
    the Required content page lists any that are missing.
    """

    reach_percent = models.PositiveSmallIntegerField(
        validators=[MaxValueValidator(100)],
        help_text=(
            "Percentage (0-100) of the requested burn that is reached at this outcome "
            "tier. A better tier never reaches a lower percentage than a worse one."
        ),
    )

    def clean(self) -> None:
        super().clean()
        if self.outcome_tier_id is None or self.reach_percent is None:
            return
        level = self.outcome_tier.success_level
        others = StrainBurnReach.objects.exclude(pk=self.pk).select_related("outcome_tier")
        for other in others:
            other_level = other.outcome_tier.success_level
            if other_level < level and other.reach_percent > self.reach_percent:
                msg = (
                    f"A better outcome tier cannot reach less: {other.outcome_tier} "
                    f"(worse) already reaches {other.reach_percent}%."
                )
                raise ValidationError({"reach_percent": msg})
            if other_level > level and other.reach_percent < self.reach_percent:
                msg = (
                    f"A worse outcome tier cannot reach more: {other.outcome_tier} "
                    f"(better) only reaches {other.reach_percent}%."
                )
                raise ValidationError({"reach_percent": msg})

    def save(self, *args: object, **kwargs: object) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.outcome_tier}: {self.reach_percent}%"


class ClashConfig(SharedMemoryModel):
    """Singleton tuning surface (pk=1) for clash contest math.

    ``break_abandon_idle_rounds`` controls how many
    consecutive zero-contribution rounds a BREAK clash tolerates before it
    auto-resolves as ABANDONED.  ``max_round_cap`` is the hard upper limit after
    which any CLASH resolves as MUTUAL.

    Power-formula knobs (used by ``outcome_to_delta`` in clash.py):
    - ``power_scale``: overall scalar applied to power before multiplying by quality.
    - ``quality_multiplier_*``: per-tier quality coefficients; use
      ``quality_multiplier_for(success_level)`` to look up the right one.
    - ``botch_backfire_fraction``: fraction of power fed back as a negative delta
      on a botch (handled by the caller, not by ``quality_multiplier_for``).
    """

    objects = ArxSharedMemoryManager()

    break_abandon_idle_rounds = models.PositiveIntegerField(
        default=2,
        help_text=(
            "Consecutive zero-contribution rounds before a BREAK clash resolves as ABANDONED."
        ),
    )
    max_round_cap = models.PositiveIntegerField(
        default=12,
        help_text="Round cap after which a CLASH auto-resolves as MUTUAL.",
    )
    decisive_overshoot = models.PositiveIntegerField(
        default=3,
        help_text=(
            "Minimum overshoot past a threshold for a resolution to be DECISIVE (vs MARGINAL). "
            "E.g. with default 3, crossing pc_win_threshold by 0-2 progress is MARGINAL; "
            "by 3+ is DECISIVE."
        ),
    )
    clash_min_intensity = models.PositiveIntegerField(
        default=0,
        help_text=(
            "Minimum effective intensity for a clash to open. Prevents trivial "
            "round-1 clashes. Default 0 = no gate (legacy-permissive); seed "
            "content sets a real value (e.g. 4) once Properties are authored."
        ),
    )

    # Power-formula scaling knob.
    power_scale = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("0.5"),
        help_text="Overall scalar applied to power when computing progress delta.",
    )

    # Per-tier quality multipliers — looked up via quality_multiplier_for().
    quality_multiplier_critical = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("1.5"),
        help_text="Quality multiplier for success_level >= 3 (critical success).",
    )
    quality_multiplier_success = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("1.0"),
        help_text="Quality multiplier for success_level == 1 (success).",
    )
    quality_multiplier_partial = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("0.5"),
        help_text="Quality multiplier for success_level == 0 (partial success).",
    )
    quality_multiplier_failure = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("0.0"),
        help_text="Quality multiplier for success_level <= -1 (failure/botch).",
    )

    # Botch backfire fraction — how much power feeds back negatively on a botch.
    # The caller (outcome_to_delta) applies this; quality_multiplier_for() is not called for botch.
    botch_backfire_fraction = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("0.5"),
        help_text="Fraction of power returned as a negative delta on a botch.",
    )

    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(
        ACCOUNT_DB_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="clash_config_updates",
    )

    def quality_multiplier_for(self, success_level: int) -> Decimal:
        """Return the quality multiplier for the given success-level band.

        Banding, on the canonical outcome levels (Critical Success is 2, #5424):
          >= 2  → critical
          == 1  → success
          == 0  → partial
          <= -1 → failure (botch backfire is handled by the caller separately)

        No canonical outcome sits between Success and Critical Success, so there is no band
        between them.
        """
        if success_level >= CRITICAL_SUCCESS_TIER_MIN_LEVEL:
            return self.quality_multiplier_critical
        if success_level == 1:
            return self.quality_multiplier_success
        if success_level == 0:
            return self.quality_multiplier_partial
        return self.quality_multiplier_failure

    def __str__(self) -> str:
        return f"ClashConfig(pk={self.pk})"


class FleeConfig(SharedMemoryModel):
    """Singleton (pk=1): authored flee-check wiring (#878).

    Seeded authored content — services use cached_singleton() and let DoesNotExist
    propagate loudly (no fabrication of an authored row).
    """

    objects = ArxSharedMemoryManager()

    check_type = models.ForeignKey(
        CHECK_TYPE_MODEL,
        on_delete=models.PROTECT,
        related_name="+",
        help_text="CheckType rolled for flee attempts.",
    )
    base_difficulty_level = models.PositiveSmallIntegerField(
        default=FLEE_BASE_DIFFICULTY_LEVEL,
        verbose_name="Levels above the strongest opponent",
        help_text="0 means the strongest opponent's level.",
    )
    consequence_pool = models.ForeignKey(
        CONSEQUENCE_POOL_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="Pool for PARTIAL/FAILURE/BOTCH flee outcomes; null degrades to outcome-only.",
    )
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(
        ACCOUNT_DB_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="flee_config_updates",
    )

    def __str__(self) -> str:
        return f"FleeConfig(pk={self.pk})"


class MovementConfig(SharedMemoryModel):
    """Singleton (pk=1): authored movement wiring and reaction and defense tuning.

    #4663, #4676; the mitigation level gap and leak are #4759.

    The pass is optional content: read with cached_singleton() and treat DoesNotExist
    as "no pass offered", not an error. The dodge costs and the reaction step fall back
    to their field defaults when no row exists (``world.combat.services.reactions``).
    """

    objects = ArxSharedMemoryManager()

    held_ground_challenge = models.ForeignKey(
        "arxii.ChallengeTemplate",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "Challenge rolled to get past ground a ready enemy holds. Unset: no pass is offered."
        ),
    )
    dodge_anima_cost = models.PositiveSmallIntegerField(
        default=2,
        help_text=(
            "Anima the first reactive save costs (#4676). A dodge or a move with a technique "
            "costs that technique's own cast instead (#5066)."
        ),
    )
    dodge_fatigue_cost = models.PositiveSmallIntegerField(
        default=1,
        help_text=(
            "Base physical fatigue each dodge or move costs when it comes from anything but "
            "a technique: training, gear, a condition, species or a distinction (#4676, #5066)."
        ),
    )
    reach_neighbour_at = models.PositiveSmallIntegerField(
        default=1,
        help_text=(
            "The strength a dodge or a move needs to reach a neighbouring place (#5066). "
            "Below it she stays in place. One set of bands for every movement power."
        ),
    )
    reach_two_places_at = models.PositiveSmallIntegerField(
        default=5,
        help_text="The strength a dodge or a move needs to reach two places away (#5066).",
    )
    reach_anywhere_at = models.PositiveSmallIntegerField(
        default=10,
        help_text="The strength a dodge or a move needs to reach anywhere in the room (#5066).",
    )
    strength_per_success_level_percent = models.PositiveSmallIntegerField(
        default=50,
        help_text=(
            "For a dodge or a move with a technique: how much stronger each success level "
            "above a bare success makes it, in percent of the technique's grant (#5066). A "
            "failed roll gives no strength."
        ),
    )
    reaction_difficulty_step = models.PositiveSmallIntegerField(
        default=2,
        help_text=(
            "Roll penalty per reaction already made this round, for dodges, guarding and "
            "catches (#4676), in tenths of a rank at the character's own level. The same number "
            "raises what each later reaction costs. No cap: many reactions in one round become "
            "very hard."
        ),
    )
    wound_cap_shrink_per_round = models.PositiveSmallIntegerField(
        default=5,
        validators=[MaxValueValidator(100)],
        help_text=(
            "Percent (0 to 100) of a wound's healable cap lost for each round since the "
            "wound landed, so a mend closes less of an old wound (#4759)."
        ),
    )
    reactive_save_max_cut = models.PositiveSmallIntegerField(
        default=50,
        validators=[MaxValueValidator(100)],
        help_text=(
            "The most of one blow, in percent (0 to 100), that a healer's reactive save "
            "can remove (#4759)."
        ),
    )
    steadying_capability = models.ForeignKey(
        "arxii.CapabilityType",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "The capability that lets a character steady an ally against a compulsion "
            "(#4802). Staff pick it; compulsion resolution reads it. Unset: nobody steadies."
        ),
    )
    steady_anima_cost = models.PositiveIntegerField(
        default=0,
        help_text=(
            "Anima the steadier pays each time she steadies an ally (#4802). Staff set it; "
            "compulsion resolution reads it."
        ),
    )
    steady_bonus_per_depth = models.PositiveIntegerField(
        default=0,
        help_text=(
            "Bonus to the steadied ally's reroll per point of bond depth with the steadier "
            "(#4802). Staff set it; compulsion resolution reads it."
        ),
    )
    rally_ease_per_depth = models.PositiveIntegerField(
        default=0,
        help_text=(
            "Severity a landed Rally takes off its condition per point of relationship "
            "depth the rallier has with her, on top of the outcome row's ease (#5354)."
        ),
    )
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(
        ACCOUNT_DB_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="movement_config_updates",
    )

    def __str__(self) -> str:
        return f"MovementConfig(pk={self.pk})"


class SocialManeuverConfig(SharedMemoryModel):
    """Singleton (pk=1): which rows the social combat maneuvers use (#4739).

    Taunt, Demoralize and Parley roll the check types set here, a successful Rally
    applies ``rally_success_condition``, and a successful Taunt applies
    ``taunt_success_condition`` (#5328). Taunt and Rally each work in a scene or in a
    fight, and a taunt's Taunted lands at the roll's success level, which an outcome
    row's fixed severity cannot follow, so the designation lives here where both paths
    reach it. Code finds these rows through this
    config, never by name, so renaming them in admin changes nothing. Rally's own
    check is the Rallied surge tuning's check type, not a field here. Each field may
    be blank only before it is authored; the Required content dashboard lists an
    unset field. Read through ``get_social_maneuver_config()``.
    """

    objects = ArxSharedMemoryManager()

    taunt_check_type = models.ForeignKey(
        CHECK_TYPE_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "The check the taunter rolls. The target's composure roll is the Taunt "
            "Received surge tuning's check, not this one."
        ),
    )
    demoralize_check_type = models.ForeignKey(
        CHECK_TYPE_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        help_text="The check a character rolls to demoralize an opponent.",
    )
    parley_check_type = models.ForeignKey(
        CHECK_TYPE_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        help_text="The check a character rolls to parley with an opponent.",
    )
    rally_success_condition = models.ForeignKey(
        "arxii.ConditionTemplate",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        help_text="The condition a successful Rally gives the rallied ally (Inspired).",
    )
    taunt_success_condition = models.ForeignKey(
        "arxii.ConditionTemplate",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "The condition a successful Taunt leaves on its target (Taunted), in a scene "
            "and in a fight (#5328). It lands at once, so it must be self-shakeable, "
            "breakable, in a category that does not alter behaviour, and have no stage "
            "that feeds intensity."
        ),
    )

    class Meta:
        verbose_name = "Social Maneuver Configuration"
        verbose_name_plural = "Social Maneuver Configuration"

    def __str__(self) -> str:
        return f"SocialManeuverConfig(pk={self.pk})"

    def clean(self) -> None:
        """Refuse a Taunted that breaks the emotional-condition rules (#5328, #4739).

        Taunted lands the moment a taunt succeeds, never held for an answer, so it may
        not be a condition that changes how she behaves, one she cannot break free of,
        or one whose stage feeds intensity (an emotional condition that comes from
        losing a roll).
        """
        super().clean()
        condition = self.taunt_success_condition
        if condition is None:
            return
        problems: list[str] = []
        if condition.category.alters_behavior:
            problems.append("its category alters behaviour")
        if not condition.category.self_shakeable:
            problems.append("its category is not self-shakeable")
        if condition.break_free_mode == BreakFreeMode.NONE:
            problems.append("it cannot be broken free of")
        if condition.stages.filter(intensity_per_round__gt=0).exists():
            problems.append("a stage of it feeds intensity")
        if problems:
            raise ValidationError(
                {
                    "taunt_success_condition": (
                        "Taunted lands at once, so it cannot be this condition: "
                        + "; ".join(problems)
                        + "."
                    )
                }
            )


class FleeTierModifier(SharedMemoryModel):
    """Authored flee-difficulty modifier per opponent tier (#878).

    Encounter flee difficulty = the baseline of FleeConfig.base_difficulty_level plus the max
    modifier over active opponents' tiers (tenths of one level's width); zero active
    opponents → base difficulty alone.
    """

    tier = models.CharField(max_length=20, choices=OpponentTier.choices, unique=True)
    difficulty_modifier_tenths = models.IntegerField(
        default=0,
        help_text=("Authored in tenths of one level's width."),
    )

    class Meta:
        ordering = ["tier"]

    def __str__(self) -> str:
        return f"FleeTierModifier({self.tier}: {self.difficulty_modifier_tenths:+d})"


class EncounterAftermathRule(SharedMemoryModel):
    """Authored aftermath wiring per (outcome, risk_level) cell (#876).

    Mirrors FleeConfig's authored-wiring pattern: check_type + base_difficulty_level
    (levels above the scene's level, #5405) drive a graded per-participant roll against
    consequence_pool. A missing cell means no aftermath for that combination; a null pool
    means the cell rolls nothing (outcome-only). Never an XP source — Legend awards are
    authored LEGEND_AWARD consequences inside the pool.
    """

    outcome = models.CharField(max_length=20, choices=EncounterOutcome.choices)
    risk_level = models.CharField(max_length=20, choices=RiskLevel.choices)
    check_type = models.ForeignKey(
        CHECK_TYPE_MODEL,
        on_delete=models.PROTECT,
        related_name="+",
        help_text="CheckType rolled per affected participant.",
    )
    base_difficulty_level = models.PositiveSmallIntegerField(
        help_text="0 means the scene's level.",
    )
    consequence_pool = models.ForeignKey(
        CONSEQUENCE_POOL_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="Pool for graded aftermath outcomes; null degrades to outcome-only.",
    )

    class Meta:
        ordering = ["outcome", "risk_level"]
        constraints = [
            models.UniqueConstraint(
                fields=["outcome", "risk_level"],
                name="unique_aftermath_rule_per_outcome_risk",
            ),
        ]

    def __str__(self) -> str:
        return f"AftermathRule({self.outcome} @ {self.risk_level})"


class EncounterOutcomeMapping(SharedMemoryModel):
    """Designer-tunable map from an encounter's (outcome, risk_level) to a graded CheckOutcome.

    Used by ``classify_battle_outcome`` to select the CheckOutcome tier for beat
    completion when an encounter resolves. VICTORY/DEFEAT rows map to
    success/failure CheckOutcomes (``success_level`` sign drives the derived
    BeatOutcome). FLED/ABANDONED never consult this table - the withdrawal path
    (resolve_stakes_for_withdrawal) handles them structurally, regardless of any
    row authored here. A missing row for any other outcome x risk pair is
    required content, not an alternate resolution path (#3559): the handler logs
    an error and leaves the beat open, surfaced on the admin sentinel (#3444).
    Seeded with canonical tiers; GMs retune by editing rows.
    """

    outcome = models.CharField(max_length=20, choices=EncounterOutcome.choices)
    risk_level = models.CharField(max_length=20, choices=RiskLevel.choices)
    check_outcome = models.ForeignKey(
        CHECK_OUTCOME_MODEL,
        on_delete=models.PROTECT,
        related_name="encounter_outcome_mappings",
        help_text=(
            "CheckOutcome tier for this outcome×risk (required content: a missing "
            "row is reported on the admin sentinel)."
        ),
    )

    class Meta:
        ordering = ["outcome", "risk_level"]
        constraints = [
            models.UniqueConstraint(
                fields=["outcome", "risk_level"],
                name="unique_encounter_outcome_mapping",
            ),
        ]

    def __str__(self) -> str:
        tier = str(self.check_outcome) if self.check_outcome_id else "(review)"
        return f"{self.outcome} @ {self.risk_level} -> {tier}"


# =============================================================================
# Encounter scaling config models (#566)
# =============================================================================


class OpponentTierTemplate(TableCachedModel, SharedMemoryModel):
    """Authored baseline stats for each OpponentTier (#566).

    One row per tier (unique constraint). The scaling formula multiplies these
    values by the active RiskScalingModifier and party-size/level adjustments
    from EncounterScalingConfig. Null optional fields mean the stat is unused
    for that tier (e.g. swarm mechanics are off for MOOK/ELITE/BOSS).
    """

    tier = models.CharField(max_length=20, choices=OpponentTier.choices, unique=True)
    base_health = models.PositiveIntegerField(
        help_text="Base HP budget before scaling.",
    )
    base_soak = models.PositiveIntegerField(
        default=0,
        help_text=(
            "No longer affects combat toughness: the tier's toughness is its level offset "
            "(toughness_levels), so this is not stamped onto opponents (#5424)."
        ),
    )
    toughness_levels = models.DecimalField(
        max_digits=4,
        decimal_places=2,
        default=0,
        db_default=0,
        help_text=(
            "Levels this tier adds to an opponent's toughness: a boss is extremely hard to "
            "damage outside a vulnerability window, though no harder to hit (#5424). A "
            "placeholder staff tune; 0 adds nothing."
        ),
    )
    base_probing_threshold = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="Probing threshold; null = tier does not use probing.",
    )
    base_swarm_count = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="Number of swarm bodies; null = tier is not a swarm.",
    )
    body_toughness = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="HP per individual swarm body; null = tier is not a swarm.",
    )
    bodies_per_attack = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="Bodies lost per outgoing swarm attack; null = tier is not a swarm.",
    )
    barrier_strength = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="Ward barrier strength; null = authored per-fight, not template-driven.",
    )
    boss_phase_count = models.PositiveIntegerField(
        default=1,
        help_text="Number of boss phases; 1 = single-phase (non-boss tiers).",
    )
    has_morale = models.BooleanField(
        default=True,
        help_text="False for mindless tiers (constructs). Adds "
        "MINDLESS_MORALE_RESISTANCE to morale checks against this opponent — "
        "not an immunity; a powerful enough roll breaks through.",
    )
    base_actions_per_round = models.PositiveIntegerField(
        default=1,
        help_text="Tier-level action economy. MOOK/ELITE=1; BOSS=2 or 3.",
    )
    force_weight_percent = models.PositiveSmallIntegerField(
        default=100,
        help_text=(
            "Percent weight of one opponent of this tier when a standoff compares the "
            "group's force with the party's (100 = counts as its level once)."
        ),
    )
    assess_prose = models.TextField(
        blank=True,
        default="",
        help_text=(
            "#2716: designer-authored narrative prose for this tier in a "
            "consider reading (e.g. 'a commanding presence' for BOSS). "
            "Blank = the tier clause is omitted from the reading."
        ),
    )

    class Meta:
        ordering = ["tier"]

    def __str__(self) -> str:
        return f"OpponentTierTemplate({self.tier})"


class CreatureTemplateManager(NaturalKeyManager):
    """Manager for CreatureTemplate with natural key support."""


class CreatureTemplate(NaturalKeyMixin, CreditedContent, SharedMemoryModel):
    """Bestiary entry for a spawnable creature (#2016).

    Thin — does not duplicate stat blocks (those come from OpponentTierTemplate
    via the scaling formula). Authored phase data lives on CreaturePhaseTemplate.

    Lore-repo content (natural key ``name``, registered in
    ``core_management.content_export.CONTENT_MODELS``) — authored in the
    companion lore repo, never seeded in arxii.
    """

    name = models.CharField(max_length=200, unique=True)
    description = models.TextField(blank=True)
    tier = models.CharField(max_length=20, choices=OpponentTier.choices)
    level = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(MAX_CHALLENGE_LEVEL)],
        help_text="Blank takes the scene's level.",
    )
    threat_pool = models.ForeignKey(
        ThreatPool,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="creature_templates",
    )
    soak_override = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text=(
            "Override toughness, as points converted to a share of a level (#5424); "
            "null = use tier template scaling."
        ),
    )
    probing_override = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="Override probing threshold; null = use tier template scaling.",
    )

    cause = models.CharField(
        max_length=20,
        choices=CauseKind.choices,
        default=CauseKind.NONE,
        help_text=(
            "Why this creature picks a fight on its own (Predation: it hunts the weak; "
            "Orders: it holds what it was told to hold, and fires when provoked or outmatched)."
        ),
    )
    cause_margin_percent = models.SmallIntegerField(
        default=0,
        validators=[MinValueValidator(-99)],
        help_text=(
            "How far, as a percent of its own force, the party must outweigh the creature "
            "before its cause stops firing."
        ),
    )
    organization = models.ForeignKey(
        "arxii.Organization",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="affiliated_creature_templates",
        help_text=(
            "Default affiliation. Its faction rules, its parent organizations' and its "
            "society's apply to every placement unless a placement changes it (#4361)."
        ),
    )
    language = models.ForeignKey(
        "arxii.Language",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "The language these creatures understand (#4373). Blank means no language: "
            "verbal approaches never work on them."
        ),
    )
    tactics = models.CharField(
        max_length=20,
        choices=CreatureTactics.choices,
        default=NPC_DEFAULT_TACTICS,
        help_text=(
            "How cleverly these creatures fight: Mindless, Cunning or Tactical. Every "
            "opponent spawned from this template uses it."
        ),
    )
    speed_hops = models.PositiveSmallIntegerField(
        default=NPC_DEFAULT_HOPS,
        validators=[MinValueValidator(1), MaxValueValidator(MAX_HOPS_PER_ROUND)],
        help_text=(
            "How many positions these creatures can move in one combat round, "
            f"from 1 to {MAX_HOPS_PER_ROUND}."
        ),
    )
    traversal = models.CharField(
        max_length=20,
        choices=NPC_TRAVERSAL_CHOICES,
        default=NPC_DEFAULT_TRAVERSAL,
        help_text=(
            "How these creatures get past walls. Walks: open ways only. Climbs or "
            "Leaps: also over a wall that can be climbed, at one extra move. Flies: "
            "through the air, over any wall that does not block flight."
        ),
    )
    resistance_profile = models.ForeignKey(
        "arxii.ResistanceProfile",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="creature_templates",
        help_text="The levels this creature adds to its toughness per damage type (#5424).",
    )

    objects = CreatureTemplateManager()

    class Meta:
        ordering = ["name"]

    class NaturalKeyConfig:
        fields = ["name"]

    def __str__(self) -> str:
        return self.name

    @PrunedCachedProperty
    def cached_phase_templates(self) -> list["CreaturePhaseTemplate"]:
        """This template's authored phases.

        The bestiary viewset pre-fills it with a ``Prefetch`` onto this name; a
        ``CreaturePhaseTemplate`` save or delete pops it (#4784).
        """
        return list(self.phase_templates.all())


class CreaturePhaseTemplate(AbstractPhaseConfig):
    """Authored phase specification for a CreatureTemplate (#2016).

    Inherits shared phase fields from AbstractPhaseConfig. Adds
    creature_template FK instead of opponent. Cloned into BossPhase rows
    at spawn time via spawn_from_creature_template.
    """

    creature_template = models.ForeignKey(
        CreatureTemplate,
        on_delete=models.CASCADE,
        related_name="phase_templates",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["creature_template", "phase_number"],
                name="unique_phase_per_creature_template",
            ),
        ]
        ordering = ["creature_template", "phase_number"]

    def __str__(self) -> str:
        return f"{self.creature_template.name} Phase {self.phase_number}"

    def save(self, *args: object, **kwargs: object) -> None:
        super().save(*args, **kwargs)
        pop_cached_rows(CreatureTemplate, self.creature_template_id, "cached_phase_templates")

    def delete(self, *args: object, **kwargs: object) -> tuple[int, dict[str, int]]:
        template_id = self.creature_template_id
        result = super().delete(*args, **kwargs)
        pop_cached_rows(CreatureTemplate, template_id, "cached_phase_templates")
        return result


class BreakBarConfig(SharedMemoryModel):
    """Authored break-bar configuration for a CreaturePhaseTemplate (#2016).

    When present, the boss has a break bar. When absent, no bar (MOOK/ELITE).
    """

    boss_phase = models.OneToOneField(
        CreaturePhaseTemplate,
        on_delete=models.CASCADE,
        related_name="break_bar",
    )
    max_threshold = models.PositiveIntegerField(
        help_text="Bar capacity; scaled by party_mult at spawn time.",
    )
    vulnerability_rounds = models.PositiveIntegerField(default=2)
    intensity_bonus = models.PositiveIntegerField(
        default=2,
        help_text=(
            "Flat intensity bonus to PC techniques during the window. "
            "Power-ledger term (feeds power_intensity_bonus), NOT the engagement's "
            "intensity_modifier."
        ),
    )

    def __str__(self) -> str:
        return f"BreakBar({self.boss_phase})"


class RiskScalingModifier(SharedMemoryModel):
    """Authored multiplier per RiskLevel for the scaling formula (#566).

    One row per risk level (unique constraint). A multiplier of 1.00 is
    baseline; values below 1 reduce scaled stats, values above 1 increase them.
    """

    risk_level = models.CharField(max_length=20, choices=RiskLevel.choices, unique=True)
    multiplier = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("1.00"),
        help_text="Scaling multiplier applied to opponent stat budgets at this risk.",
    )

    class Meta:
        ordering = ["risk_level"]

    def __str__(self) -> str:
        return f"RiskScalingModifier({self.risk_level}: ×{self.multiplier})"


class StakesLevelRequirement(SharedMemoryModel):
    """Authored access requirements per StakesLevel (#566).

    One row per stakes level (unique constraint). The minimum_party_average_level
    and minimum_gm_level gate which GMs can run which stakes-level encounters.
    """

    stakes_level = models.CharField(max_length=20, choices=StakesLevel.choices, unique=True)
    minimum_party_average_level = models.PositiveSmallIntegerField(
        default=0,
        help_text="Minimum average character level across the party.",
    )
    minimum_gm_level = models.CharField(
        max_length=20,
        choices=GMLevel.choices,
        default=GMLevel.STARTING,
        help_text="Minimum GMProfile.level required to run this stakes level.",
    )

    class Meta:
        ordering = ["stakes_level"]

    def __str__(self) -> str:
        return f"StakesLevelRequirement({self.stakes_level})"


class StakesEscalationModifier(SharedMemoryModel):
    """Authored stakes→escalation coupling (#2013).

    One row per StakesLevel (unique). Read by ``apply_escalation_tick`` (step
    bonus + one-shot initial surge) and by ``suggested_curve``.
    """

    stakes_level = models.CharField(max_length=20, choices=StakesLevel.choices, unique=True)
    intensity_step_bonus = models.PositiveIntegerField(
        default=0,
        help_text="Added to the curve's intensity_step during each escalation tick.",
    )
    initial_surge = models.PositiveIntegerField(
        default=0,
        help_text=(
            "HIGH_STAKES-kind surge amount granted once to every ACTIVE PC "
            "participant. 0 = no initial surge."
        ),
    )
    default_curve = models.ForeignKey(
        "arxii.EscalationCurve",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "Curve of a fight at these stakes while no GM picked one and no curve is "
            "suggested for that kind of fight."
        ),
    )

    class Meta:
        ordering = ["stakes_level"]

    def __str__(self) -> str:
        return f"StakesEscalationModifier({self.stakes_level})"


class EncounterScalingConfig(SharedMemoryModel):
    """Singleton (pk=1): global scaling parameters for encounter budgets (#566).

    Seeded by seed_scaling_defaults() in factories.py. Services use get(pk=1)
    and let DoesNotExist propagate loudly (mirrors FleeConfig's no-fabrication
    rule). Updated via Django admin.
    """

    baseline_party_size = models.PositiveIntegerField(
        default=SCALING_CONFIG_BASELINE_PARTY_SIZE,
        help_text="Party size at which no per-member adjustment is applied.",
    )
    per_extra_member_pct = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal(SCALING_CONFIG_PER_EXTRA_MEMBER_PCT),
        help_text="Fractional budget increase per party member above baseline.",
    )
    per_avg_level_pct = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal(SCALING_CONFIG_PER_AVG_LEVEL_PCT),
        help_text="Fractional budget increase per point of average party level.",
    )
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(
        ACCOUNT_DB_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="encounter_scaling_config_updates",
    )

    def __str__(self) -> str:
        return f"EncounterScalingConfig(pk={self.pk})"


# =============================================================================
# Clash model (Task 1.3) — discriminator model for multi-round contested struggles
# =============================================================================


class Clash(EncounterPayloadRowMixin, SharedMemoryModel):
    """Central primitive for a Clash multi-round contest between PCs and an NPC opponent.

    ``flavor`` is the discriminator (CLASH / LOCK / WARD / BREAK). Three flavored
    fields have an iff coupling enforced at the application layer (``clean()``) and
    at the DB layer (``CheckConstraint``):

    - ``lock_pc_role`` is non-null iff ``flavor == LOCK``
    - ``npc_win_threshold`` is non-null iff ``flavor == CLASH``
    - ``ward_ends_on_round`` is non-null iff ``flavor == WARD``

    Mirrors the Thread discriminator pattern from world/magic/models/threads.py.
    """

    encounter_cache_name = "clashes_cached"

    encounter = models.ForeignKey(
        CombatEncounter,
        on_delete=models.CASCADE,
        related_name="clashes",
    )
    npc_opponent = models.ForeignKey(
        CombatOpponent,
        on_delete=models.PROTECT,
        related_name="clashes",
    )
    initiator = models.ForeignKey(
        CHARACTER_SHEET_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    resolution_consequence_pool = models.ForeignKey(
        CONSEQUENCE_POOL_MODEL,
        on_delete=models.PROTECT,
        related_name="+",
    )
    per_round_consequence_pool = models.ForeignKey(
        CONSEQUENCE_POOL_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        help_text="Optional per-round consequence pool fired each round for incremental feedback; "
        "omit for flavors with no per-round effects.",
    )

    flavor = models.CharField(
        max_length=10,
        choices=ClashFlavor.choices,
    )
    lock_pc_role = models.CharField(
        max_length=12,
        choices=LockPcRole.choices,
        null=True,
        blank=True,
        help_text="Set iff flavor=LOCK; null otherwise.",
    )
    grip = models.ForeignKey(
        "arxii.ConditionInstance",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="lock_contexts",
    )
    meter_preset = models.CharField(max_length=100, blank=True)
    progress = models.IntegerField(default=0)
    pc_win_threshold = models.IntegerField()
    npc_win_threshold = models.IntegerField(
        null=True,
        blank=True,
        help_text="Set iff flavor=CLASH; null otherwise.",
    )
    status = models.CharField(
        max_length=10,
        choices=ClashStatus.choices,
        default=ClashStatus.ACTIVE,
    )
    started_round = models.PositiveIntegerField()
    resolved_round = models.PositiveIntegerField(null=True, blank=True)
    resolution = models.CharField(
        max_length=15,
        choices=ClashResolution.choices,
        null=True,
        blank=True,
    )
    ward_ends_on_round = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="Set iff flavor=WARD; null otherwise.",
    )
    triggering_threat_entry = models.ForeignKey(
        "arxii.ThreatPoolEntry",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "The ThreatPoolEntry that opened this clash and is the NPC side of its contest "
            "(the sustained-attack entry for WARD, the lock-applying entry for LOCK, the "
            "big-attack entry for CLASH). Null for BREAK (NPC contributes nothing to the "
            "meter). Set at clash creation in Phase 5; Phase 3 reads it for the NPC "
            "per-round contribution."
        ),
    )
    rampart = models.ForeignKey(
        "arxii.Rampart",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "Set iff flavor=WARD and the sustained attack's PC target stands at a "
            "rampart-covered position (#2209) — the rampart drains alongside progress "
            "instead of the PC taking the strike directly."
        ),
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["grip"],
                condition=Q(status=ClashStatus.ACTIVE, grip__isnull=False),
                name="one_active_clash_per_grip",
            ),
            # lock_pc_role is non-null iff flavor == LOCK
            models.CheckConstraint(
                name="clash_lock_role_iff_lock_flavor",
                check=(~Q(flavor=ClashFlavor.LOCK) | Q(lock_pc_role__isnull=False))
                & (Q(flavor=ClashFlavor.LOCK) | Q(lock_pc_role__isnull=True)),
            ),
            # npc_win_threshold is non-null iff flavor == CLASH
            models.CheckConstraint(
                name="clash_npc_threshold_iff_clash_flavor",
                check=(~Q(flavor=ClashFlavor.CLASH) | Q(npc_win_threshold__isnull=False))
                & (Q(flavor=ClashFlavor.CLASH) | Q(npc_win_threshold__isnull=True)),
            ),
            # ward_ends_on_round is non-null iff flavor == WARD
            models.CheckConstraint(
                name="clash_ward_round_iff_ward_flavor",
                check=(~Q(flavor=ClashFlavor.WARD) | Q(ward_ends_on_round__isnull=False))
                & (Q(flavor=ClashFlavor.WARD) | Q(ward_ends_on_round__isnull=True)),
            ),
        ]

    def __str__(self) -> str:
        return (
            f"Clash<{self.flavor}>(encounter={self.encounter_id} "
            f"opponent={self.npc_opponent_id} status={self.status})"
        )

    def clean(self) -> None:
        """Validate the three iff couplings between flavor and flavored fields."""
        errors: dict[str, str] = {}

        # lock_pc_role iff LOCK
        if self.flavor == ClashFlavor.LOCK and self.lock_pc_role is None:
            errors["lock_pc_role"] = "flavor=LOCK requires lock_pc_role."
        elif self.flavor != ClashFlavor.LOCK and self.lock_pc_role is not None:
            errors["lock_pc_role"] = "lock_pc_role must be null for non-LOCK flavors."

        # npc_win_threshold iff CLASH
        if self.flavor == ClashFlavor.CLASH and self.npc_win_threshold is None:
            errors["npc_win_threshold"] = "flavor=CLASH requires npc_win_threshold."
        elif self.flavor != ClashFlavor.CLASH and self.npc_win_threshold is not None:
            errors["npc_win_threshold"] = "npc_win_threshold must be null for non-CLASH flavors."

        # ward_ends_on_round iff WARD
        if self.flavor == ClashFlavor.WARD and self.ward_ends_on_round is None:
            errors["ward_ends_on_round"] = "flavor=WARD requires ward_ends_on_round."
        elif self.flavor != ClashFlavor.WARD and self.ward_ends_on_round is not None:
            errors["ward_ends_on_round"] = "ward_ends_on_round must be null for non-WARD flavors."

        if errors:
            raise ValidationError(errors)


# =============================================================================
# ClashRound model (Task 1.4) — per-round record for a Clash contest
# =============================================================================


class ClashRound(SharedMemoryModel):
    """Per-round record of a Clash multi-round contest.

    One row is written at the end of each round of a ``Clash``.  The deltas
    record how much each side moved the progress meter this round, and
    ``progress_after`` snapshots the meter value after the round resolves so
    that the history is self-contained and does not depend on replaying all
    prior rounds.

    ``ClashContribution`` (Task 1.5) will hang off this model — one row per PC
    per round.
    """

    clash = models.ForeignKey(
        Clash,
        on_delete=models.CASCADE,
        related_name="rounds",
        help_text="The Clash this round belongs to.",
    )
    round_number = models.PositiveIntegerField(
        help_text="Which round of the Clash this row records (1-indexed, matches encounter round).",
    )
    pc_progress_delta = models.IntegerField(
        help_text="Net signed progress contribution from all PCs this round. "
        "Positive moves the meter toward the PC win threshold.",
    )
    progress_after = models.IntegerField(
        help_text="Clash progress meter value after this round's deltas are applied. "
        "Snapshot so history is self-contained without replaying all prior rounds.",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["clash", "round_number"],
                name="unique_round_per_clash",
            ),
        ]

    def __str__(self) -> str:
        return (
            f"ClashRound(clash={self.clash_id} "
            f"round={self.round_number} progress={self.progress_after})"
        )


# =============================================================================
# ClashContribution model (Task 1.5) — per-PC-per-round audit record
# =============================================================================


class ClashContribution(SharedMemoryModel):
    """Per-PC per-round audit record of a single contribution to a Clash.

    One row is written for each PC each round that a ``ClashRound`` resolves.
    Captures what the PC committed, what technique was used, what the check
    produced, and how that translated into progress delta and any soulfray cost.
    The ``UniqueConstraint`` on ``(clash_round, character)`` enforces at most
    one contribution per character per round.
    """

    clash_round = models.ForeignKey(
        ClashRound,
        on_delete=models.CASCADE,
        related_name="contributions",
        help_text="The ClashRound this contribution belongs to.",
    )
    character = models.ForeignKey(
        CHARACTER_SHEET_MODEL,
        on_delete=models.CASCADE,
        related_name="+",
        help_text="The PC whose contribution this row records.",
    )
    action_slot = models.CharField(
        max_length=10,
        choices=ClashActionSlot.choices,
        help_text="Whether the PC committed their focused or passive action slot to this Clash.",
    )
    anima_committed = models.PositiveIntegerField(
        help_text="Anima the PC committed to the Clash this round.",
    )
    technique = models.ForeignKey(
        TECHNIQUE_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "Technique the PC used in the focused action slot. "
            "Null when the PC contributed from the passive slot."
        ),
    )
    check_outcome = models.ForeignKey(
        CHECK_OUTCOME_MODEL,
        on_delete=models.PROTECT,
        related_name="+",
        help_text="The check outcome tier the PC rolled this round.",
    )
    progress_delta = models.IntegerField(
        help_text=(
            "Signed progress contribution from this PC this round. "
            "Positive moves the meter toward the PC win threshold."
        ),
    )
    was_overburn = models.BooleanField(
        default=False,
        help_text="True if the PC overburned their anima commitment this round.",
    )
    was_audere = models.BooleanField(
        default=False,
        help_text="True if the PC triggered an Audere escalation this round.",
    )
    soulfray_severity_accrued = models.PositiveIntegerField(
        default=0,
        help_text="Soulfray severity the PC accrued as a result of this contribution.",
    )
    interaction = models.ForeignKey(
        "arxii.Interaction",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="clash_contributions",
        db_constraint=False,
        help_text=(
            "The ACTION-mode Interaction created when this clash contribution "
            "resolved. Null for legacy rows predating this PR."
        ),
    )
    interaction_timestamp = models.DateTimeField(
        null=True,
        blank=True,
        db_index=True,
        help_text=(
            "Denormalized from interaction.timestamp. Required because "
            "arxii_interaction is range-partitioned by timestamp — the composite "
            "FK constraint targets (interaction_id, interaction_timestamp). "
            "Populated atomically with interaction_id by create_action_interaction."
        ),
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["clash_round", "character"],
                name="unique_contribution_per_character_per_round",
            ),
        ]

    def __str__(self) -> str:
        return (
            f"ClashContribution(round={self.clash_round_id} "
            f"character={self.character_id} slot={self.action_slot})"
        )


# =============================================================================
# BreakBarContribution model (#2642) — per-round audit record of a boss
# break-bar feed. Mirrors ClashContribution's shape: one row per qualifying
# feed event, persisted where assess_break_bar previously discarded its
# ephemeral participant/effect_type sets.
# =============================================================================


class BreakBarContribution(SharedMemoryModel):
    """Per-round audit record of a single feed that chipped a boss's break bar.

    One row per qualifying feed event assessed by ``assess_break_bar`` each
    round: a damaging hit (DAMAGE), a landed combo (COMBO), a PC-side LOCK-clash
    win against the boss (HOLD), a new behavior-altering condition landed on the
    boss (DEBUFF), or a reinforcing lieutenant becoming suppressed (SUPPRESSION).
    Feeds the diversity-weighted depletion formula (distinct actor x kind pairs
    this round, novelty-doubled on each pair's first appearance in the
    encounter) and the break celebration's contributor naming.
    """

    opponent = models.ForeignKey(
        CombatOpponent,
        on_delete=models.CASCADE,
        related_name="break_contributions",
        help_text="The BOSS-tier opponent whose break bar this contribution chipped.",
    )
    participant = models.ForeignKey(
        COMBAT_PARTICIPANT_MODEL,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="break_contributions",
        help_text=(
            "The PC credited with this contribution. Null for SUPPRESSION/DEBUFF "
            "rows whose triggering event has no single attributable actor — "
            "prefer non-null whenever the feed can be traced to one PC."
        ),
    )
    round_number = models.PositiveIntegerField(
        help_text="The encounter round this contribution was assessed in.",
    )
    kind = models.CharField(
        max_length=15,
        choices=BreakContributionKind.choices,
        help_text="Which feed produced this contribution.",
    )
    effect_type = models.ForeignKey(
        "arxii.EffectType",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="The technique's effect type, when the feed carries one (DAMAGE/COMBO).",
    )
    amount = models.PositiveSmallIntegerField(
        default=1,
        help_text="This row's unit weight toward the round's depletion total.",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["round_number", "created_at"]
        indexes = [
            models.Index(fields=["opponent", "round_number"]),
        ]

    def __str__(self) -> str:
        return (
            f"BreakBarContribution(opponent={self.opponent_id} "
            f"round={self.round_number} kind={self.kind})"
        )


# =============================================================================
# ClashContributionDeclaration model (Task 5.3a) — per-round bridge for the
# clash post-pass
# =============================================================================


class ClashContributionDeclaration(PopsParentRowsMixin, CommittingDeclaration, SharedMemoryModel):
    """A PC's declared clash contribution for one round, awaiting resolve_round's post-pass.

    Written by Task 7.1's player-facing surface (``declare_clash_contribution``)
    and consumed by ``_resolve_clashes`` in services.py after all combat-action
    resolution for the round.  Deleted atomically after all clashes are processed.

    One PC can declare to multiple distinct Clashes in a round (e.g., participating
    in both a BREAK and a CLASH), but may only make ONE contribution per
    (clash, round) — enforced by the UniqueConstraint.

    ``npc_attack_affinity`` is NOT stored here — it is resolved at post-pass time
    from ``clash.triggering_threat_entry`` so the declaration is agnostic to the
    affinity resolution strategy.
    """

    parent_cached_rows: ClassVar[list[tuple[str, str]]] = [
        ("encounter", "cached_clash_declarations")
    ]

    encounter = models.ForeignKey(
        COMBAT_ENCOUNTER_MODEL,
        on_delete=models.CASCADE,
        related_name="clash_declarations",
        help_text="The encounter this declaration belongs to.",
    )
    round_number = models.PositiveIntegerField(
        help_text="The encounter round this declaration is for (1-indexed).",
    )
    participant = models.ForeignKey(
        COMBAT_PARTICIPANT_MODEL,
        on_delete=models.CASCADE,
        related_name="clash_declarations",
        help_text="The PC participant making this contribution.",
    )
    clash = models.ForeignKey(
        "arxii.Clash",
        on_delete=models.CASCADE,
        related_name="declarations",
        help_text="The active Clash this contribution is directed at.",
    )
    action_slot = models.CharField(
        max_length=16,
        choices=ClashActionSlot.choices,
        help_text="Which action slot the PC commits: FOCUSED (primary) or PASSIVE (secondary).",
    )
    technique = models.ForeignKey(
        TECHNIQUE_MODEL,
        on_delete=models.PROTECT,
        related_name="+",
        help_text="The Technique the PC is using for this clash contribution.",
    )
    effort_level = models.PositiveSmallIntegerField(
        default=0,
        db_default=0,
        help_text="The level of effort the PC puts into this contribution (#5424). 0: none.",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["encounter", "round_number", "participant", "clash"],
                name="unique_clash_declaration_per_round_per_participant",
            ),
        ]

    def __str__(self) -> str:
        return (
            f"ClashContributionDeclaration("
            f"encounter={self.encounter_id} "
            f"round={self.round_number} "
            f"participant={self.participant_id} "
            f"clash={self.clash_id})"
        )


class EncounterRiskAcknowledgement(SharedMemoryModel):
    """A character's on-record acknowledgement of an encounter's risk level.

    Recorded idempotently at voluntary entry points (self-join, hostile-cast
    initiation, consent-accept) — at most one row per character per encounter.
    Suppresses the #777 gate for that character in that encounter. GM placement
    via add_participant does NOT create one.
    """

    encounter = models.ForeignKey(
        CombatEncounter,
        on_delete=models.CASCADE,
        related_name="risk_acknowledgements",
    )
    character_sheet = models.ForeignKey(
        CHARACTER_SHEET_MODEL,
        on_delete=models.CASCADE,
        related_name="combat_risk_acknowledgements",
    )
    acknowledged_risk_level = models.CharField(
        max_length=20,
        choices=RiskLevel.choices,
        help_text="The encounter's risk level at acknowledgement time.",
    )
    acknowledged_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["acknowledged_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["encounter", "character_sheet"],
                name="unique_risk_acknowledgement_per_encounter",
            ),
        ]

    def __str__(self) -> str:
        return (
            f"{self.character_sheet_id} acknowledged {self.acknowledged_risk_level} "
            f"in encounter {self.encounter_id}"
        )


# =============================================================================
# Escalation Curve authored model (Task 3, #872)
# =============================================================================


class EscalationCurve(SharedMemoryModel):
    """How intense one kind of fight gets (#872): its climb each round and its moments.

    ``CombatEncounter.curve`` is the one a fight has: the GM's pick, or the row whose
    ``suggested_for`` is the kind of fight it is.
    """

    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True)
    suggested_for = models.CharField(
        max_length=20,
        choices=FightKind.choices,
        blank=True,
        default="",
        help_text=(
            "The kind of fight that uses this curve until its GM picks another. Blank: only "
            "when a GM picks it, or as the default curve of a stakes level."
        ),
    )
    ceiling = models.PositiveIntegerField(
        default=5,
        help_text=(
            "How intense the fight gets from its rounds, knockouts and boss moments. Three "
            "things go past it and raise it by as much: a blow that could kill a character, "
            "a character starting to bleed out, and a GM's dramatic beat."
        ),
    )
    start_round = models.PositiveIntegerField(
        default=2,
        help_text="First round the escalation tick fires (>=2 keeps round one calm).",
    )
    intensity_step = models.PositiveIntegerField(
        default=1,
        help_text="Intensity the whole fight gains per tick.",
    )
    pace_check_type = models.ForeignKey(
        CHECK_TYPE_MODEL,
        on_delete=models.PROTECT,
        related_name="escalation_curves",
        help_text="Check rolled each tick to keep control in pace with intensity.",
    )
    pace_difficulty_base_level = models.PositiveSmallIntegerField(
        default=0,
        help_text="0 means the scene's level.",
    )
    pace_difficulty_per_level_tenths = models.PositiveIntegerField(
        default=0,
        help_text=(
            "Difficulty added per accumulated escalation level. Authored in tenths of "
            "one level's width."
        ),
    )
    control_step_on_success = models.PositiveIntegerField(
        default=1,
        help_text="Control modifier gained on a pace-check success (success_level >= 1).",
    )
    control_step_on_partial = models.PositiveIntegerField(
        default=0,
        help_text="Control modifier gained on a partial success (success_level == 0).",
    )
    control_step_on_botch = models.IntegerField(
        default=-1,
        help_text="Control modifier change on a botch (success_level <= -2); author negative.",
    )
    max_escalation_level = models.PositiveIntegerField(
        default=0,
        help_text="Tick stops raising pressure past this level. 0 = uncapped.",
    )
    spike_intensity_amount = models.PositiveIntegerField(
        default=2,
        help_text=(
            "Intensity the whole fight gains when a character or companion in it falls, when a "
            "blow could kill a character, and when a GM calls a dramatic beat."
        ),
    )
    spike_minimum_track_points = models.PositiveIntegerField(
        default=1,
        help_text=(
            "Pair depth (scene + invested) a bonded side needs before a hurt ally makes them roll."
        ),
    )
    tick_narration = models.TextField(
        blank=True,
        help_text="Narrative line surfaced to the combat panel on each tick.",
    )
    peril_spike_intensity_amount = models.PositiveIntegerField(
        default=3,
        help_text=(
            "Intensity the whole fight gains when a character in it enters mortal peril (#2013)."
        ),
    )
    hated_foe_spike_intensity_amount = models.PositiveIntegerField(
        default=3,
        help_text="Intensity the whole fight gains when a hated NPC foe enters it (#2013).",
    )
    interference_spike_intensity_amount = models.PositiveIntegerField(
        default=0,
        help_text="Intensity spike for the locked duelist when a non-locked PC "
        "interferes with the duel (#2020).",
    )
    boss_phase_spike_intensity_amount = models.PositiveIntegerField(
        default=2,
        help_text=(
            "Intensity spike for every ACTIVE PC when a boss crosses into a new phase "
            "without hitting harder (#3445). 0 disables this beat for the curve."
        ),
    )
    boss_enrage_spike_intensity_amount = models.PositiveIntegerField(
        default=4,
        help_text=(
            "Intensity spike for every ACTIVE PC when a phase transition raises the "
            "boss's damage_multiplier (#3445). 0 disables this beat for the curve."
        ),
    )
    boss_break_spike_intensity_amount = models.PositiveIntegerField(
        default=4,
        help_text=(
            "Intensity spike for every ACTIVE PC when a boss's break bar reaches zero "
            "(#3445). Fires once per boss per phase, so the re-break loop cannot repeat "
            "it. 0 disables this beat for the curve."
        ),
    )
    surge_narration = models.TextField(
        blank=True,
        help_text=(
            "Generic dramatic-surge narration template. Only the literal substring "
            "'{character}' is substituted (the surging PC's name) — never the bond, "
            "track, or subject, per the leak rule (#2013). Blank uses a built-in "
            "generic line."
        ),
    )

    class Meta:
        verbose_name = "Escalation Curve"
        verbose_name_plural = "Escalation Curves"
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["suggested_for"],
                condition=~models.Q(suggested_for=""),
                name="one_curve_per_fight_kind",
                violation_error_message="Another curve is suggested for that kind of fight.",
            )
        ]

    def __str__(self) -> str:
        return self.name


class SurgeTuning(SharedMemoryModel):
    """Authored tuning for one rolled surge kind (#4737).

    One row per rolled ``SurgeTriggerKind`` (taunt received, rallied, ally hurt).
    Staff set it in the admin; ``world.combat.surge_rolls`` reads it when a beat
    fires, rolls ``check_type`` for the player character, and looks the outcome up
    in this row's ``bands``. No row for a kind means that beat does not surge.
    """

    trigger_kind = models.CharField(
        max_length=20,
        choices=[
            (kind.value, kind.label)
            for kind in SurgeTriggerKind
            if kind.value in ROLLED_SURGE_TRIGGER_KINDS
        ],
        unique=True,
        help_text="Which beat this tuning is for. Staff pick it once; one row per beat.",
    )
    check_type = models.ForeignKey(
        CHECK_TYPE_MODEL,
        on_delete=models.PROTECT,
        related_name="surge_tunings",
        help_text=(
            "The check rolled when this beat fires. Staff pick it; the surge service rolls "
            "it for the surged player character (Taunt Received, Ally Hurt), for the "
            "player character doing the rallying (Rallied) and for the player character "
            "digging deep (Dug deep)."
        ),
    )
    potency_base = models.PositiveIntegerField(
        default=0,
        help_text=(
            "Ally Hurt and Dug deep: base difficulty of the roll. Staff set it; the surge "
            "service reads it. A taunt takes its potency from the pool entry or the "
            "taunter's check rating, and Rally uses its fixed difficulty, so leave this "
            "at 0 for those."
        ),
    )
    potency_per_depth = models.PositiveIntegerField(
        default=0,
        help_text=(
            "Ally Hurt only: difficulty added per point of relationship depth, so difficulty "
            "= potency_base + potency_per_depth * depth. Staff set it; the surge service "
            "reads it. Leave at 0 for the other beats, which never read it."
        ),
    )

    class Meta:
        verbose_name = "Surge Tuning"
        verbose_name_plural = "Surge Tunings"
        ordering = ["trigger_kind"]

    def clean(self) -> None:
        """Reject potency numbers on a beat that never reads them.

        Ally Hurt reads both; Dug deep reads the base only.
        """
        super().clean()
        if self.trigger_kind == SurgeTriggerKind.ALLY_HURT:
            return
        errors: dict[str, str] = {}
        if self.potency_base and self.trigger_kind != SurgeTriggerKind.DUG_DEEP:
            errors["potency_base"] = (
                "Only the Ally Hurt and Dug deep beats read this number; leave it at 0 "
                "for this beat."
            )
        if self.potency_per_depth:
            errors["potency_per_depth"] = (
                "Only the Ally Hurt beat reads this number; leave it at 0 for this beat."
            )
        if errors:
            raise ValidationError(errors)

    def __str__(self) -> str:
        return self.get_trigger_kind_display()


class SurgeDegreeBand(SharedMemoryModel):
    """What one roll outcome does to intensity, control and conditions (#4737).

    One row per (tuning, outcome). A better outcome never gives a lower beneficial
    number, so ``validate_surge_bands`` rejects a set where it would. ``intensity`` is
    unsigned (a surge only ever adds intensity); ``control_change`` may be negative (a
    loss of control) and positive is a gain. A band's ``condition`` is a cost (a
    debuff), which is what that validator assumes, unless the condition feeds intensity
    (an emotional condition, #4739): that one is a benefit, and a band on a failed roll
    (success level below 1) may not carry it.
    """

    tuning = models.ForeignKey(
        SurgeTuning,
        on_delete=models.CASCADE,
        related_name="bands",
        help_text="The surge tuning this band belongs to. Set by staff in the tuning's inline.",
    )
    outcome = models.ForeignKey(
        CHECK_OUTCOME_MODEL,
        on_delete=models.PROTECT,
        related_name="+",
        help_text=(
            "The roll outcome this band answers. Staff pick it; the surge service looks the "
            "rolled outcome up here."
        ),
    )
    intensity = models.PositiveIntegerField(
        help_text=(
            "Intensity the surged player character gains at this outcome. Staff set it; the "
            "surge service applies it."
        ),
    )
    control_change = models.SmallIntegerField(
        default=0,
        help_text=(
            "Control change at this outcome; negative loses control, positive gains it. Staff "
            "set it; the surge service applies it."
        ),
    )
    condition = models.ForeignKey(
        "arxii.ConditionTemplate",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "Condition applied to the surged player character at this outcome (a compulsion "
            "is just a condition with ordinary effects). It is a cost, a "
            "debuff: a better outcome must never carry a heavier one. Staff attach it; the "
            "surge service applies it. Blank = none."
        ),
    )

    class Meta:
        verbose_name = "Surge Degree Band"
        verbose_name_plural = "Surge Degree Bands"
        ordering = ["tuning", "outcome__success_level"]
        constraints = [
            models.UniqueConstraint(
                fields=["tuning", "outcome"],
                name="unique_surge_band_per_tuning_outcome",
            ),
        ]

    # The admin inline's form turns this off for the length of its own validation: the
    # inline formset checks the whole in-flight set, and comparing one edited row to the
    # still-stored values of its siblings would refuse a valid edit of two rows at once.
    validate_against_stored_siblings: bool = True

    def clean(self) -> None:
        """Reject a band that breaks monotonic order against its tuning's other bands."""
        from world.combat.surge_bands import validate_surge_bands  # noqa: PLC0415

        super().clean()
        if not self.validate_against_stored_siblings:
            return
        if self.tuning_id is None or self.outcome_id is None:
            return
        siblings = [
            band
            for band in SurgeDegreeBand.objects.filter(tuning_id=self.tuning_id).select_related(
                "outcome"
            )
            if band.pk is None or band.pk != self.pk
        ]
        problems = validate_surge_bands([*siblings, self])
        if problems:
            raise ValidationError(problems)

    def __str__(self) -> str:
        return f"{self.tuning}: {self.outcome.name}"


class DramaticSurgeRecord(SharedMemoryModel):
    """Audit + dedup record for one dramatic-surge event (#2013).

    Created by ``apply_dramatic_surge``; a given (encounter, participant,
    trigger_kind, subject_sheet) tuple surges at most once — an ally's
    peril surges you once per encounter; their later fall is a different
    trigger_kind and surges again. The exception is a rolled kind (#4737,
    ADR-4737), which sets ``repeat_round`` and so surges once per round per
    subject instead; the once-per-encounter constraints below apply only where
    ``repeat_round`` is null. Two partial UniqueConstraints (mirroring
    the ``NpcRegard`` precedent, ``world/npc_services/models.py``) because
    Postgres never matches NULL=NULL — a single constraint spanning the
    nullable subject_sheet column would let subjectless (HIGH_STAKES)
    duplicates through.

    A boss beat (subject_opponent set) dedups differently: on
    ``(encounter, participant, trigger_kind, subject_opponent,
    subject_phase_number)`` instead, so a multi-phase boss surges once per
    phase rather than once per encounter (#3445). A companion fall
    (subject_companion set) dedups on (encounter, participant, trigger_kind,
    subject_companion) (#3575).
    """

    encounter = models.ForeignKey(
        COMBAT_ENCOUNTER_MODEL,
        on_delete=models.CASCADE,
        related_name="dramatic_surges",
    )
    participant = models.ForeignKey(
        COMBAT_PARTICIPANT_MODEL,
        on_delete=models.CASCADE,
        related_name="dramatic_surges",
    )
    trigger_kind = models.CharField(max_length=20, choices=SurgeTriggerKind.choices)
    subject_sheet = models.ForeignKey(
        CHARACTER_SHEET_MODEL,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "The ally / hated foe this surge is about; null for HIGH_STAKES. "
            "CASCADE for the same reason as subject_opponent (#4464): nulling it would "
            "drop the row into the subject-less slice of the unique index, so two surges "
            "about two different allies would collide on delete."
        ),
    )
    subject_opponent = models.ForeignKey(
        CombatOpponent,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "The boss whose beat produced this surge (#3445); null for every "
            "non-boss trigger_kind. CASCADE rather than SET_NULL: nulling it would "
            "drop the row into the subject-less slice of the unique index and could "
            "raise IntegrityError on delete. Nothing deletes a CombatOpponent in "
            "production, so no audit history is lost in practice."
        ),
    )
    subject_phase_number = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text=(
            "The boss's current_phase at the moment of the beat (#3445) - the "
            "discriminator that lets phase 2 and phase 3 each surge while the #2642 "
            "re-break loop (bar stays at zero, window re-opens each round) cannot. "
            "Set exactly when subject_opponent is set."
        ),
    )
    subject_companion = models.ForeignKey(
        "arxii.Companion",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "The bonded companion whose fall produced this ALLY_FALLEN surge (#3575); "
            "null for every other subject kind. CASCADE for the same reason as "
            "subject_opponent: nulling would drop the row into the subject-less slice of "
            "the unique index. A Companion row is never hard-deleted, so nothing is lost."
        ),
    )
    amount = models.PositiveIntegerField()
    round_number = models.PositiveIntegerField()
    outcome = models.ForeignKey(
        CHECK_OUTCOME_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "The roll outcome that picked this surge's band (#4737); null for a fixed-amount "
            "kind. Written by the surge service. PROTECT: a null outcome means a "
            "fixed-amount record, so deleting an outcome row must not silently turn a "
            "rolled record into one."
        ),
    )
    potency = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text=(
            "The difficulty the roll was made against (#4737); null for a fixed-amount kind. "
            "Written by the surge service so the roll line can be reproduced."
        ),
    )
    rank_gap = models.SmallIntegerField(
        null=True,
        blank=True,
        help_text="The whole rank gap of the surge's roll. Null when it had no chart.",
    )
    control_change = models.SmallIntegerField(
        default=0,
        db_default=0,
        help_text=(
            "Control change this surge applied (#4737); 0 for every fixed-amount kind. "
            "Written by the surge service from the band."
        ),
    )
    condition = models.ForeignKey(
        "arxii.ConditionTemplate",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "The condition this surge actually applied to the participant (#4737); null when "
            "the band carried none or it did not take hold. Written by the surge service. "
            "SET_NULL: the record is history, so it outlives the template."
        ),
    )
    vow_scaling = models.PositiveSmallIntegerField(
        default=0,
        db_default=0,
        help_text=(
            "The intensity the rallier's Rally surge intensity added to this surge above "
            "100% (#4783): the written amount minus the band's unscaled intensity; 0 at or "
            "below 100%. Written by the surge service so the roll line can be reproduced."
        ),
    )
    cause = models.TextField(
        blank=True,
        default="",
        help_text=(
            "The line the surged player, GMs and staff read for this surge (#4737), written "
            "when the surge happened (who taunted or rallied, or the wound). Written by the "
            "surge service; never shown to other viewers, who get the generic line."
        ),
    )
    repeat_round = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text=(
            "Null for the once-per-encounter kinds. Set to the round number for a rolled "
            "kind (#4737), which may surge again each round; it is the dedup discriminator "
            "so the same beat cannot surge twice in one round. Written by the surge service."
        ),
    )
    reason = models.TextField(
        blank=True,
        default="",
        help_text=(
            "GM-stated provenance for a GM_MANUAL surge (#3387) — mirrors "
            "ConditionInstance.source_description / FavorToken.provenance_note. Blank "
            "for every automatic trigger_kind; no backfill needed (ADR-0013)."
        ),
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Dramatic Surge Record"
        verbose_name_plural = "Dramatic Surge Records"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["encounter", "participant", "trigger_kind", "subject_sheet"],
                condition=models.Q(subject_sheet__isnull=False, repeat_round__isnull=True),
                name="unique_surge_with_subject",
            ),
            models.UniqueConstraint(
                fields=["encounter", "participant", "trigger_kind"],
                condition=models.Q(
                    subject_sheet__isnull=True,
                    subject_opponent__isnull=True,
                    subject_companion__isnull=True,
                    repeat_round__isnull=True,
                ),
                name="unique_surge_without_subject",
            ),
            models.UniqueConstraint(
                fields=[
                    "encounter",
                    "participant",
                    "trigger_kind",
                    "subject_opponent",
                    "subject_phase_number",
                ],
                condition=models.Q(subject_opponent__isnull=False),
                name="unique_surge_boss_beat",
            ),
            models.UniqueConstraint(
                fields=["encounter", "participant", "trigger_kind", "subject_companion"],
                condition=models.Q(subject_companion__isnull=False),
                name="unique_surge_companion_subject",
            ),
            # A rolled kind may recur each round (#4737): one per round per subject. One
            # constraint; nulls_distinct=False makes two subject-less rows collide.
            models.UniqueConstraint(
                fields=[
                    "encounter",
                    "participant",
                    "trigger_kind",
                    "repeat_round",
                    "subject_sheet",
                ],
                condition=models.Q(repeat_round__isnull=False),
                nulls_distinct=False,
                name="unique_surge_rolled_per_round",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(repeat_round__isnull=True) | models.Q(repeat_round=F("round_number"))
                ),
                name="surge_repeat_round_is_round_number",
            ),
            # A rolled record has both a repeat_round and an outcome; an old-kind has neither.
            # The exceptions recur each round but roll nothing, so they have a repeat_round
            # and no outcome: an emotional condition's per-round feed (#4739) and a missed
            # attack (#4858).
            models.CheckConstraint(
                condition=(
                    models.Q(repeat_round__isnull=True, outcome__isnull=True)
                    | models.Q(repeat_round__isnull=False, outcome__isnull=False)
                    | models.Q(
                        repeat_round__isnull=False,
                        outcome__isnull=True,
                        trigger_kind__in=[SurgeTriggerKind.CONDITION_FED, SurgeTriggerKind.MISSED],
                    )
                ),
                name="surge_rolled_has_round_and_outcome",
            ),
            models.CheckConstraint(
                condition=models.Q(repeat_round__isnull=True)
                | models.Q(subject_opponent__isnull=True, subject_companion__isnull=True),
                name="surge_rolled_has_no_boss_or_companion_subject",
            ),
            # At most one subject kind (#2013 sheet, #3445 opponent, #3575 companion).
            models.CheckConstraint(
                condition=~(
                    models.Q(subject_sheet__isnull=False) & models.Q(subject_opponent__isnull=False)
                )
                & ~(
                    models.Q(subject_sheet__isnull=False)
                    & models.Q(subject_companion__isnull=False)
                )
                & ~(
                    models.Q(subject_opponent__isnull=False)
                    & models.Q(subject_companion__isnull=False)
                ),
                name="surge_subject_sheet_xor_opponent",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(subject_opponent__isnull=True, subject_phase_number__isnull=True)
                    | models.Q(subject_opponent__isnull=False, subject_phase_number__isnull=False)
                ),
                name="surge_boss_beat_needs_phase_number",
            ),
        ]

    def __str__(self) -> str:
        return f"DramaticSurgeRecord({self.trigger_kind}, +{self.amount})"


# =============================================================================
# DuelChallenge model (Task 4) — PC-vs-PC duel handshake
# =============================================================================


class DuelChallenge(SharedMemoryModel):
    """A duel challenge handshake record — PC-vs-PC, or GM-initiated lethal (#3068).

    Created when a challenger issues a duel request. Tracks the lifecycle
    from PENDING (awaiting response) through ACCEPTED/DECLINED/WITHDRAWN/EXPIRED.
    The partial unique constraint ensures at most one PENDING challenge exists
    per (challenger_sheet, challenged_sheet) pair at any time.

    Two shapes share this one row:

    - PC-vs-PC (``is_lethal=False``): ``challenger_sheet`` is set; accepting
      opens a ``create_pvp_duel`` encounter between the two PCs.
    - GM-initiated lethal (``is_lethal=True``, #3068): ``challenger_sheet`` is
      null — the challenger is a significant NPC, not a PC — and
      ``opponent_name``/``opponent_tier``/``threat_pool`` describe it.
      Accepting opens a ``create_lethal_duel`` encounter for the challenged
      PC against that NPC. The GM proposes; only the targeted player's own
      accept ever creates the encounter — a GM can never force this open.
    """

    challenger_sheet = models.ForeignKey(
        CHARACTER_SHEET_MODEL,
        on_delete=models.CASCADE,
        related_name="duel_challenges_issued",
        null=True,
        blank=True,
        help_text=(
            "The PC who issued the challenge. Null for a GM-initiated lethal "
            "challenge (is_lethal=True) — the challenger is a significant NPC, "
            "described by opponent_name/opponent_tier/threat_pool instead."
        ),
    )
    challenged_sheet = models.ForeignKey(
        CHARACTER_SHEET_MODEL,
        on_delete=models.CASCADE,
        related_name="duel_challenges_received",
        help_text="The PC who was challenged.",
    )
    challenger_persona = models.ForeignKey(
        "arxii.Persona",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="The face that issued the challenge (#5403): the inbox names this face.",
    )
    challenged_persona = models.ForeignKey(
        "arxii.Persona",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="The face that was challenged (#5403): the challenger reads this face.",
    )
    room = models.ForeignKey(
        OBJECTS_OBJECTDB_MODEL,
        on_delete=models.PROTECT,
        related_name="duel_challenges",
        null=True,
        blank=True,
        help_text="Room where the duel was challenged.",
    )
    status = models.CharField(
        max_length=20,
        choices=DuelChallengeStatus.choices,
        default=DuelChallengeStatus.PENDING,
    )
    is_lethal = models.BooleanField(
        default=False,
        help_text=(
            "True iff this is a GM-initiated lethal duel proposal (#3068) — a "
            "climactic PC-vs-significant-NPC confrontation. Accepting routes "
            "through create_lethal_duel instead of create_pvp_duel."
        ),
    )
    opponent_name = models.CharField(
        max_length=200,
        blank=True,
        default="",
        help_text="Name of the significant NPC antagonist. Set only when is_lethal.",
    )
    opponent_tier = models.CharField(
        max_length=20,
        choices=OpponentTier.choices,
        blank=True,
        default="",
        help_text=(
            "Opponent tier for the lethal duel; must be a significant-NPC tier "
            "(ELITE/BOSS/HERO_KILLER — enforced by create_lethal_duel_challenge). "
            "Set only when is_lethal."
        ),
    )
    threat_pool = models.ForeignKey(
        "arxii.ThreatPool",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="lethal_duel_challenges",
        help_text="The NPC's move-set. Set only when is_lethal.",
    )
    created_at = models.DateTimeField(default=timezone.now)
    resolved_at = models.DateTimeField(null=True, blank=True)
    resulting_encounter = models.ForeignKey(
        COMBAT_ENCOUNTER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="duel_challenge",
        help_text="The CombatEncounter opened when the challenge was accepted.",
    )

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["challenger_sheet", "challenged_sheet"],
                condition=Q(status=DuelChallengeStatus.PENDING),
                name="unique_pending_duel_challenge_per_pair",
            ),
        ]

    def __str__(self) -> str:
        challenger_label = self.opponent_name if self.is_lethal else str(self.challenger_sheet_id)
        return f"DuelChallenge({challenger_label} → {self.challenged_sheet_id} [{self.status}])"


class ThreatRecord(SharedMemoryModel):
    """Per-(opponent, participant) threat score accumulated from real events (#2020).

    The substrate for NPC target selection: damage dealt by a PC to an opponent
    increments this, taunts (#2015) add to it, and the ``HIGHEST_THREAT`` /
    ``SPECIFIC_ROLE`` target-selection modes read it. An active
    ``EngagementLock`` overrides the locked pairing's threat to max.

    One row per (NPC, PC) pairing within an encounter.
    """

    encounter = models.ForeignKey(
        CombatEncounter,
        on_delete=models.CASCADE,
        related_name="threat_records",
    )
    opponent = models.ForeignKey(
        CombatOpponent,
        on_delete=models.CASCADE,
        related_name="threat_records",
    )
    participant = models.ForeignKey(
        CombatParticipant,
        on_delete=models.CASCADE,
        related_name="threat_records",
    )
    threat_value = models.PositiveIntegerField(default=0)

    class Meta:
        verbose_name = "Threat Record"
        verbose_name_plural = "Threat Records"
        constraints = [
            models.UniqueConstraint(
                fields=["encounter", "opponent", "participant"],
                name="unique_threat_record_per_pairing",
            ),
        ]

    def __str__(self) -> str:
        return (
            f"ThreatRecord(opp={self.opponent_id}, pc={self.participant_id}: {self.threat_value})"
        )


class EngagementLock(EncounterPayloadRowMixin, SharedMemoryModel):
    """A declarable foil pairing between one PC and one opponent (#2020).

    While ACTIVE, the locked NPC's targeting is narrowed to just the locked PC
    (the provable-targeting guarantee). Lock formation/breaking emit flow events
    for narration. An optional ``clash`` FK links to the metered contest
    (Clash) when one opens between the locked pair — the lock orchestrates the
    pairing, the Clash is the struggle.

    Interference by a non-locked PC is a narrative payoff: the
    ``break_in_consequence_pool`` fires dramatic effects and a
    ``SurgeTriggerKind.INTERFERENCE`` surge fires for the locked duelist.
    """

    encounter_cache_name = "engagement_locks_cached"

    encounter = models.ForeignKey(
        CombatEncounter,
        on_delete=models.CASCADE,
        related_name="engagement_locks",
    )
    opponent = models.ForeignKey(
        CombatOpponent,
        on_delete=models.CASCADE,
        related_name="engagement_locks",
    )
    participant = models.ForeignKey(
        CombatParticipant,
        on_delete=models.CASCADE,
        related_name="engagement_locks",
    )
    status = models.CharField(
        max_length=10,
        choices=EngagementLockStatus.choices,
        default=EngagementLockStatus.ACTIVE,
    )
    initiated_by = models.CharField(
        max_length=20,
        choices=LockInitiator.choices,
        default=LockInitiator.THREAT,
    )
    started_round = models.PositiveIntegerField()
    ended_round = models.PositiveIntegerField(null=True, blank=True)
    break_reason = models.CharField(
        max_length=15,
        choices=LockBreakReason.choices,
        null=True,
        blank=True,
    )
    clash = models.ForeignKey(
        "Clash",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="engagement_locks",
        help_text="Set when a metered contest (Clash) opens between the locked pair.",
    )
    break_in_consequence_pool = models.ForeignKey(
        CONSEQUENCE_POOL_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        help_text="GM-authored dramatic effects fired when a non-locked PC interferes.",
    )

    class Meta:
        verbose_name = "Engagement Lock"
        verbose_name_plural = "Engagement Locks"
        constraints = [
            models.UniqueConstraint(
                fields=["encounter", "opponent"],
                condition=Q(status="active"),
                name="one_active_lock_per_opponent",
            ),
        ]

    def __str__(self) -> str:
        return f"EngagementLock(opp={self.opponent_id}→pc={self.participant_id} [{self.status}])"


# =============================================================================
# PendingSelection model (#2665) — generic deferred player choice in combat.
# The combat round is synchronous; a rider creates a PendingSelection and the
# player resolves it out-of-band via the ``select`` command. First consumer:
# the Sage's weakness reading. Future consumers: tarot mage, etc.
# =============================================================================


class PendingSelection(SharedMemoryModel):
    """A deferred player choice created during combat resolution (#2665).

    The combat round is synchronous — it cannot pause for a player prompt.
    Instead, a rider creates a PendingSelection; the player resolves it
    out-of-band via the ``select`` command (telnet) or web endpoint.

    The first consumer is the Sage's weakness reading: on a successful
    PERCEPTION cast against a boss, the rider creates a PendingSelection
    whose options are the boss's active WeaknessPoolEntry rows. The player
    chooses one; ``resolve_weakness_selection`` applies the chosen entry's
    condition to the boss.
    """

    participant = models.ForeignKey(
        COMBAT_PARTICIPANT_MODEL,
        on_delete=models.CASCADE,
        related_name="pending_selections",
    )
    encounter = models.ForeignKey(
        COMBAT_ENCOUNTER_MODEL,
        on_delete=models.CASCADE,
        related_name="pending_selections",
    )
    selection_type = models.CharField(
        max_length=30,
        choices=SelectionType.choices,
        help_text="Discriminates which resolver handles this selection.",
    )
    options_json = models.JSONField(
        help_text=(
            "Array of option objects: [{id, label, description}]. "
            "The id is the value the player passes to ``select``."
        ),
    )
    selected_option_id = models.CharField(
        max_length=100,
        null=True,
        blank=True,
        help_text="The chosen option's id, set when the player resolves.",
    )
    source_content_type = models.ForeignKey(
        "contenttypes.ContentType",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
    )
    source_object_id = models.PositiveIntegerField(null=True, blank=True)
    source_object = GenericForeignKey("source_content_type", "source_object_id")
    target_opponent = models.ForeignKey(
        "arxii.CombatOpponent",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="pending_selections",
        help_text="The boss opponent this selection targets (weakness reading).",
    )
    round_action = models.ForeignKey(
        "arxii.CombatRoundAction",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="The round action whose cast offered this choice; its log row says who saw.",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    resolved_at = models.DateTimeField(null=True, blank=True)

    @property
    def is_resolved(self) -> bool:
        return self.resolved_at is not None

    def __str__(self) -> str:
        return f"PendingSelection({self.selection_type}, resolved={self.is_resolved})"


class CombatMark(SharedMemoryModel):
    """A directed, round-scoped combatant reference — the Fulmination mark (#2664).

    Created by ``declare_mark`` during the DECLARING phase. Persists for the
    round; old marks are ignored (query-scoped by ``round_number``). The mark
    is a generic combat primitive: a participant declares a target for
    covenant-mates to focus. Vow content (perks, rungs) is lore-repo data that
    reads the mark via the ``TARGET_IS_MARKED_BY_ALLY`` situation evaluator.

    EngagementLock, Clash, and CombatMark remain separate models — they are
    three distinct concepts (pairing, struggle, mark), not parallel
    implementations of one. See ADR-0178.
    """

    encounter = models.ForeignKey(
        CombatEncounter,
        on_delete=models.CASCADE,
        related_name="marks",
    )
    participant = models.ForeignKey(
        CombatParticipant,
        on_delete=models.CASCADE,
        related_name="marks",
    )
    opponent = models.ForeignKey(
        CombatOpponent,
        on_delete=models.CASCADE,
        related_name="marks",
    )
    round_number = models.PositiveIntegerField()
    source_technique = models.ForeignKey(
        "arxii.Technique",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="Technique that created the mark (provenance).",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["participant", "round_number"],
                name="combat_mark_unique_per_participant_round",
            ),
        ]

    def __str__(self) -> str:
        return f"CombatMark({self.participant} → {self.opponent}, round {self.round_number})"


class ConsiderReading(SharedMemoryModel):
    """A cached threat assessment of one opponent by one participant (#2716).

    One reading per (participant, opponent) — the first consider sticks; you
    can't reroll. Stores the check result and true band server-side (never
    serialized to the client); the client only sees ``prose``.
    """

    participant = models.ForeignKey(
        CombatParticipant,
        on_delete=models.CASCADE,
        related_name="consider_readings",
    )
    opponent = models.ForeignKey(
        CombatOpponent,
        on_delete=models.CASCADE,
        related_name="consider_readings",
    )
    success_level = models.SmallIntegerField(
        help_text="The check's success_level (-10 to +10). Server-only.",
    )
    true_band_index = models.SmallIntegerField(
        help_text="The correct band index. Server-only.",
    )
    reported_band_index = models.SmallIntegerField(
        help_text="The band index the player was told (may differ on failure).",
    )
    prose = models.TextField(help_text="The assembled narrative reading.")
    is_enhanced = models.BooleanField(
        default=False,
        help_text="Whether the enhancement capability was active for this reading.",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["participant", "opponent"],
                name="unique_consider_reading_per_participant_opponent",
            ),
        ]

    def __str__(self) -> str:
        return f"ConsiderReading({self.participant} → {self.opponent})"


class SpectacleConfig(SharedMemoryModel):
    """Staff tuning for how hard earned displays shake witnesses (#4147). One row."""

    audere_entry_hit = models.PositiveSmallIntegerField(
        default=25,
        help_text="Morale removed from each witness when a character enters Audere.",
    )
    ultimate_hit = models.PositiveSmallIntegerField(
        default=30,
        help_text="Base hit for an ultimate. An ultimate never fails.",
    )
    ultimate_hit_per_success_level = models.PositiveSmallIntegerField(default=8)
    crossing_hit = models.PositiveSmallIntegerField(default=60)
    critical_technique_hit = models.PositiveSmallIntegerField(default=10)
    critical_technique_hit_per_success_level = models.PositiveSmallIntegerField(default=4)
    devastating_action_hit = models.PositiveSmallIntegerField(default=20)
    critical_technique_min_intensity = models.PositiveSmallIntegerField(
        default=6,
        help_text="Runtime intensity a technique must reach to count.",
    )
    critical_technique_min_success_level = models.PositiveSmallIntegerField(default=5)
    devastating_action_force_percent = models.PositiveSmallIntegerField(
        default=40,
        help_text=(
            "One action that removes this share of the enemy side's current health "
            "counts, however it was done."
        ),
    )
    levels_per_step = models.PositiveSmallIntegerField(default=2)
    percent_per_step = models.PositiveSmallIntegerField(
        default=25,
        help_text=(
            "Hit changes by this much for every full step the caster sits above or "
            "below the opponent's level."
        ),
    )
    minimum_percent = models.PositiveSmallIntegerField(default=25)
    mindless_percent = models.PositiveSmallIntegerField(
        default=50,
        help_text="Share of the hit a tier without morale still takes. Never zero.",
    )
    ally_gain_percent = models.PositiveSmallIntegerField(
        default=50,
        help_text="Allied NPCs regain this share of the hit.",
    )

    objects = ArxSharedMemoryManager()

    class Meta:
        verbose_name = "spectacle config"

    @classmethod
    def load(cls) -> "SpectacleConfig":
        """Fetch (or lazily create) the singleton row."""
        obj = cls.objects.cached_singleton()
        if obj is None:
            obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    def __str__(self) -> str:
        return "Spectacle settings"


class NpcTacticsConfig(SharedMemoryModel):
    """Staff tuning for how opponents fight on the battle map (#4609). One row.

    Read by the NPC tactics ladder (``combat/services/npc/npc_tactics.py``): when a
    group of opponents bashes a wall instead of going around, how long a broken
    opponent backs away before it leaves, and how much an attacker it cannot answer
    shakes it.
    """

    bash_rounds_limit = models.PositiveSmallIntegerField(
        default=BASH_ROUNDS_LIMIT,
        validators=[MinValueValidator(1)],
        help_text=(
            "Opponents bash a wall when, together, they can bring it down in this many "
            "rounds. A sturdier wall sends a cunning or tactical opponent around it."
        ),
    )
    retreat_rounds_limit = models.PositiveSmallIntegerField(
        default=RETREAT_ROUNDS_LIMIT,
        validators=[MinValueValidator(1)],
        help_text=(
            "A broken opponent leaves the fight after backing away this many rounds in "
            "a row, even when an enemy can still reach it."
        ),
    )
    unanswered_hit_morale = models.PositiveSmallIntegerField(
        default=UNANSWERED_HIT_MORALE,
        help_text=(
            "Morale an opponent loses each time it is hit by an attacker it cannot hit "
            "back. 0 switches this off. A tier without morale takes the mindless percent "
            "share of it set in the spectacle settings, never less than 1."
        ),
    )

    objects = ArxSharedMemoryManager()

    class Meta:
        verbose_name = "NPC tactics config"

    @classmethod
    def load(cls) -> "NpcTacticsConfig":
        """Fetch (or lazily create) the singleton row."""
        obj = cls.objects.cached_singleton()
        if obj is None:
            obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    def __str__(self) -> str:
        return "NPC tactics settings"


class SpectacleRecord(SharedMemoryModel):
    """One caster's move already shook this opponent in this encounter (#4147).

    The move is the technique when there is one, else the display kind. Play state:
    it goes with the encounter.
    """

    opponent = models.ForeignKey(
        "arxii.CombatOpponent",
        on_delete=models.CASCADE,
        related_name="spectacle_records",
    )
    caster = models.ForeignKey(
        "arxii.CharacterSheet",
        on_delete=models.CASCADE,
        related_name="+",
    )
    kind = models.CharField(max_length=24, choices=SpectacleKind.choices)
    technique = models.ForeignKey(
        "arxii.Technique",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="+",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["opponent", "caster", "technique"],
                condition=models.Q(technique__isnull=False),
                name="spectacle_once_per_technique",
            ),
            models.UniqueConstraint(
                fields=["opponent", "caster", "kind"],
                condition=models.Q(technique__isnull=True),
                name="spectacle_once_per_kind",
            ),
        ]

    def __str__(self) -> str:
        return f"Spectacle {self.kind} on opponent {self.opponent_id}"


class SpectacleReactionLine(SharedMemoryModel):
    """Authored flavour for how witnesses react to a display (#4147).

    Plays only when no GM runs the scene. The most specific row wins: a creature
    match beats a kind match, which beats a generic row. ``<actor>`` is the presented
    name, ``<group>`` the creature kind, ``<display>`` the display's name (the same
    placeholder style as ``StandoffReactionLine``).
    """

    reaction = models.CharField(max_length=12, choices=SpectacleReaction.choices)
    creature_template = models.ForeignKey(
        "arxii.CreatureTemplate",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="+",
        help_text="Blank applies to any creature without its own line.",
    )
    kind = models.CharField(
        max_length=24,
        choices=SpectacleKind.choices,
        blank=True,
        default="",
        help_text="Blank applies to any display.",
    )
    text = models.TextField(
        help_text=escape("Shown to the room when no GM runs the scene. <actor> <group> <display>."),
    )

    class Meta:
        ordering = ["reaction", "pk"]

    def __str__(self) -> str:
        return f"{self.get_reaction_display()} line #{self.pk}"


class ImpactGradeShare(NaturalKeyMixin, TableCachedModel, SharedMemoryModel):
    """The share of a level an impact roll's success level adds to the damage level (#5424).

    One row per success level, read on every hit. The resolver picks the row at the
    impact roll's success level, or the highest row below it.
    """

    success_level = models.SmallIntegerField(
        unique=True,
        help_text="The impact roll's success level this row covers.",
    )
    share = models.DecimalField(
        max_digits=4,
        decimal_places=2,
        validators=[MinValueValidator(Decimal(0))],
        help_text="The share of one level this success level adds to the damage level.",
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["success_level"]

    class Meta:
        ordering = ["success_level"]

    def __str__(self) -> str:
        return f"Success level {self.success_level}: {self.share} of a level"


class MitigationByGap(NaturalKeyMixin, TableCachedModel, SharedMemoryModel):
    """The percent of a hit's damage taken off for each gap between damage and toughness (#5424).

    The gap is the damage level minus the target's toughness level, so a hit well above the
    toughness has a large gap and little taken off. The resolver reads the table between rows
    and holds the bottom and top rows beyond the ends.
    """

    gap = models.DecimalField(
        max_digits=4,
        decimal_places=1,
        unique=True,
        help_text="Damage level minus toughness level.",
    )
    percent = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        validators=[MinValueValidator(Decimal(0)), MaxValueValidator(Decimal(100))],
        help_text="The percent of the damage that mitigation takes off at this gap.",
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["gap"]

    class Meta:
        ordering = ["gap"]
        verbose_name_plural = "Mitigation by gap"

    def __str__(self) -> str:
        return f"Gap {self.gap}: {self.percent}% mitigated"


class ResistanceProfile(NaturalKeyMixin, SharedMemoryModel):
    """A named set of toughness levels per damage type that many creatures share (#5424).

    A creature template points at one, and a spawned opponent copies the pointer. Many
    NPCs share one profile, which a per-instance condition cannot do.
    """

    name = models.CharField(max_length=100, unique=True)
    area_extra_levels = models.DecimalField(
        max_digits=4,
        decimal_places=2,
        default=0,
        db_default=0,
        help_text=(
            "Levels added to the toughness level against an area strike. "
            "A negative value is a weakness to area attacks."
        ),
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["name"]

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class ResistanceProfileEntry(NaturalKeyMixin, SharedMemoryModel):
    """The levels a profile adds to toughness against one damage type (#5424).

    A negative value is a vulnerability.
    """

    profile = models.ForeignKey(
        ResistanceProfile,
        on_delete=models.CASCADE,
        related_name="entries",
    )
    damage_type = models.ForeignKey(
        "arxii.DamageType",
        on_delete=models.PROTECT,
        related_name="resistance_profile_entries",
    )
    extra_levels = models.DecimalField(
        max_digits=4,
        decimal_places=2,
        help_text="Levels added to the toughness level against this damage type.",
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["profile", "damage_type"]
        dependencies = ["arxii.ResistanceProfile", "arxii.DamageType"]

    class Meta:
        ordering = ["profile", "damage_type"]
        constraints = [
            models.UniqueConstraint(
                fields=["profile", "damage_type"],
                name="unique_resistance_profile_entry_per_damage_type",
            ),
        ]
        verbose_name_plural = "Resistance profile entries"

    def __str__(self) -> str:
        return f"{self.profile.name}: {self.damage_type.name} {self.extra_levels:+}"
