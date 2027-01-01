"""Shared constants and choices for the Missions system.

TextChoices live here (not as nested model classes) so serializers and the
resolution service can reference them without circular imports.
"""

from django.db import models

# Upper bound for MissionTemplate.percent_replace (a percentage).
MAX_PERCENT_REPLACE = 100

# #1770 PR4 — the mission-accept risk gate. A MissionTemplate whose risk_tier
# is at or above this threshold requires an on-record
# MissionRiskAcknowledgement from the accepting persona before issue_mission
# will create the run (the mission sibling of combat's
# EncounterRiskAcknowledgement / #777 gate). Tiers below it accept without
# ceremony — tier 1 is routine work. Designer-tunable by code change only,
# like the stakes-engine ladder constants (a moved gate is an invariant
# shift, not content).
MISSION_RISK_ACK_TIER = 3


# #2051 — the solo darkness warning. Appended to the risk-ack wager text when
# a solo player accepts a legend-risk mission with no engaged covenant vow.
SOLO_DARKNESS_WARNING = "You are alone. Your threads are quiet. This will very likely kill you."


# #2051, #4599 — the minimum risk_tier a MissionTemplate must carry before any reward
# line may pay into the LEGEND_POINTS sink. Any real chance of death qualifies now (rule 10),
# so the guard sits at Low (tier 2, see risk_tier_to_renown_risk) where it used to sit at High.
# Designer-tunable by code change only, like MISSION_RISK_ACK_TIER.
LEGEND_REWARD_MIN_TIER = 2

# #2051 — the risk_tier at which the solo darkness warning is appended to the risk
# acknowledgement. Tier 4 maps to RenownRisk.HIGH. It used to share the Legend guard's
# constant; the guard moved down (#4599) and the warning stayed here.
SOLO_WARNING_RISK_TIER = 4


def risk_tier_to_renown_risk(risk_tier: int) -> str:
    """Map a MissionTemplate's integer risk_tier (1-5) to a RenownRisk string.

    Mirrors the five-tier RenownRisk ladder (societies.constants). Tier 1 is
    routine (NONE); tier 5 is extreme (EXTREME). Shared between the mission
    legend guard (#2051) and the stakes risk bridge (#2048).

    Args:
        risk_tier: The MissionTemplate.risk_tier integer (1-5).

    Returns:
        The corresponding RenownRisk string value. Unknown tiers default to
        NONE (safest — pays no legend).
    """
    from world.societies.constants import RenownRisk  # noqa: PLC0415

    mapping: dict[int, str] = {
        1: str(RenownRisk.NONE.value),
        2: str(RenownRisk.LOW.value),
        3: str(RenownRisk.MODERATE.value),
        4: str(RenownRisk.HIGH.value),
        5: str(RenownRisk.EXTREME.value),
    }
    return mapping.get(risk_tier, str(RenownRisk.NONE.value))


# ---------------------------------------------------------------------------
# Phase 2 — mission graph data model choices
# ---------------------------------------------------------------------------


class ArcScope(models.TextChoices):
    """Where a :class:`~world.missions.models.MissionTemplate` is offered.

    GLOBAL — available game-wide; ORG — scoped to an organization's givers;
    GIVER — bound to a single mission-giver.
    """

    GLOBAL = "global", "Global"
    ORG = "org", "Organization"
    GIVER = "giver", "Giver"


class ConflictMode(models.TextChoices):
    """How a multi-participant :class:`~world.missions.models.MissionNode`
    resolves option choices — two distinct *kinds* of beat (#1036).

    GROUP_VOTE — the party converges on ONE option they all commit to; one
    roll/actor resolves it. The player flow is two-stage: each participant
    PICKS their own option, then the group VOTES (any member, any surfaced
    option); plurality wins, ties break at random. Absorbs the former
    COINFLIP (random tiebreak) + VOTE (plurality) modes.
    JOINT — every participant performs their OWN pick in parallel; results
    combine via ``joint_combine``/``joint_count``.
    """

    GROUP_VOTE = "group_vote", "Group Vote"
    JOINT = "joint", "Joint"


# #1036 — seconds the group-vote window stays open from the first pick before
# it auto-resolves from whatever's in (random tiebreak). Tunable.
GROUP_VOTE_TIMEOUT_SECONDS = 120


class GroupAnswer(models.TextChoices):
    """What a player on a shared mission has done at the current beat (#5786).

    The last thing counts: a vote comes after a pick, and help stands for both.
    """

    NONE = "none", "Not yet"
    PICKED = "picked", "Picked"
    VOTED = "voted", "Voted"
    HELPED = "helped", "Helped"


class JointCombine(models.TextChoices):
    """How a JOINT-mode node combines participant check results.

    ANY — one success suffices; ALL — every participant must succeed;
    COUNT — at least ``joint_count`` participants must succeed.
    """

    ANY = "any", "Any"
    ALL = "all", "All"
    COUNT = "count", "Count"


class RewardGroupRule(models.TextChoices):
    """How a multi-participant mission's rewards are split (authoring knob).

    ALL_EQUAL — every participant gets the same payout; BY_ROLE — payout
    varies by the participant's authored role; BY_PARTICIPATION — payout
    scales with each participant's recorded contribution.

    Only the rules in ``BUILT_REWARD_GROUP_RULES`` have a payout. The others
    are planned and stay storable, but the API and the admin refuse to save
    one (``MissionTemplate.validate_reward_group_rule_is_built``), because
    ``services/rewards.py`` raises on them when a run pays the party.
    """

    ALL_EQUAL = "all_equal", "All Equal"
    BY_ROLE = "by_role", "By Role"
    BY_PARTICIPATION = "by_participation", "By Participation"


# The reward rules the payout can split by. Add a rule here in the change that builds it.
BUILT_REWARD_GROUP_RULES = frozenset({RewardGroupRule.ALL_EQUAL})


class OptionKind(models.TextChoices):
    """Whether a :class:`~world.missions.models.MissionOption` branches the
    graph directly or resolves a dice check first.

    An authored option declares its kind explicitly; a CHALLENGE-sourced
    option is always CHECK (every ``ChallengeApproach`` resolves a check or
    auto-succeeds).

    ENCOUNTER: the node resolves by a combat encounter spawned from the
    option's opponent lines; its routes key on the CheckOutcome tier that
    EncounterOutcomeMapping assigns to (encounter outcome, encounter_risk_level)
    (#3565).

    CONTEST (#3568): a CHECK whose difficulty adds the opposition's
    level baseline (`compute_obstacle_rating`: an NPC sheet is a level and never rolls, ADR-0265;
    a player character's sheet counts as her full total) for `opposition_sheet` at
    `effective_combat_level`; tiers and routes are a CHECK's.
    """

    BRANCH = "branch", "Branch"
    CHECK = "check", "Check"
    EXTERNAL_ACT = "external_act", "External Act"
    ENCOUNTER = "encounter", "Encounter"
    CONTEST = "contest", "Contest"


class ExternalAct(models.TextChoices):
    """Non-mission acts that resolve an EXTERNAL_ACT option (#1035).

    TECHNIQUE_CAST is transient (never fast-forwards — a fresh cast is the
    point); THREAD_WOVEN, COVENANT_SWORN and ANIMA_RITUAL_LEARNED are durable (auto-resolve
    on node entry when already true).
    """

    TECHNIQUE_CAST = "technique_cast", "Technique Cast"
    THREAD_WOVEN = "thread_woven", "Thread Woven"
    COVENANT_SWORN = "covenant_sworn", "Covenant Sworn"
    ANIMA_RITUAL_LEARNED = "anima_ritual_learned", "Anima Ritual Learned"


#: The acts that can already be true when a run begins, so the option resolves on entry. One
#: may only be authored on an entry node (``MissionOption.clean``): ``fast_forward_external_acts``
#: runs from ``enter_node`` on the run's true entry, and a later node never re-checks.
DURABLE_EXTERNAL_ACTS = frozenset(
    {ExternalAct.THREAD_WOVEN, ExternalAct.COVENANT_SWORN, ExternalAct.ANIMA_RITUAL_LEARNED}
)


class OptionSource(models.TextChoices):
    """Where a :class:`~world.missions.models.MissionOption` comes from.

    AUTHORED — hand-written by the mission author on this node;
    CHALLENGE — references a ``mechanics.ChallengeTemplate`` whose approaches
    fan out into challenge-contributed options at runtime.
    """

    AUTHORED = "authored", "Authored"
    CHALLENGE = "challenge", "Challenge"


class MissionStatus(models.TextChoices):
    """Lifecycle of a :class:`~world.missions.models.MissionInstance`."""

    ACTIVE = "active", "Active"
    # #1753 — the run reached its terminal node but is awaiting the player's report
    # to an NPC giver/Functionary (which delivers money + fame/prestige by style).
    # Only NPC-giver (report-eligible) missions pass through RESOLVED; trigger-based
    # runs with no one to report to go straight to COMPLETE.
    RESOLVED = "resolved", "Resolved (awaiting report)"
    COMPLETE = "complete", "Complete"
    ABANDONED = "abandoned", "Abandoned"
    EXPIRED = "expired", "Expired"


class ReportStyle(models.TextChoices):
    """How a player reports a resolved mission's outcome to the NPC giver (#1753)."""

    HUMBLE = "humble", "Humble"
    ACCURATE = "accurate", "Accurate"
    MOSTLY_ACCURATE = "mostly_accurate", "Mostly accurate"
    EMBELLISHED = "embellished", "Embellished"


class MissionVisibility(models.TextChoices):
    """Who can see / be offered a :class:`~world.missions.models.MissionTemplate` (#870).

    Visibility IS eligibility (one predicate, no two-predicate split):

    OPEN — everyone; the ``availability_rule`` predicate is not consulted.
    RESTRICTED — eligibility = the ``availability_rule`` predicate; whoever
    passes it sees the template. A RESTRICTED template with an empty rule
    admits no PC at all — the emergent "staff-only / in testing" state and
    the production-safe default for new templates.

    Staff (``is_staff_observer``) always bypass both modes. There is
    deliberately no STAFF_ONLY value — staff-only is the degenerate case of
    "no PC is eligible", not a separate audience tier.
    """

    OPEN = "open", "Open"
    RESTRICTED = "restricted", "Restricted"


class NodeLocationMode(models.TextChoices):
    """Where a :class:`~world.missions.models.MissionNode`'s options are live (#885).

    The node value is the DEFAULT for its options; an option with its own
    ``locations`` rows overrides it. Location is a conjunct of the single
    eligibility rule (visibility predicate ∧ "am I there"), never a second
    visibility layer.

    ANYWHERE — options live in whatever room the character is in (default;
    introspective beats, wrap-ups).
    ANCHOR — options live only in the instance's ``anchor_room`` (recorded
    at grant time) — keeps reusable trigger-pool templates location-flavored
    without authored rooms.
    ROOMS — options live in the node's authored ``locations`` set.
    INSTANCE — options live only in the instanced room this run spawned
    (#886); before anything spawns, they are nowhere.
    HOME — options live in the acting character's own home; a character with no home
    finds them in the node's ``locations`` instead (#5819).
    """

    ANYWHERE = "anywhere", "Anywhere"
    ANCHOR = "anchor", "Anchor Room"
    ROOMS = "rooms", "Authored Rooms"
    INSTANCE = "instance", "Spawned Instance"
    AREA = "area", "Target Area"
    HOME = "home", "Character's Home"


class GiverKind(models.TextChoices):
    """How a :class:`~world.missions.models.MissionGiver` reaches the player.

    NPC-mediated givers migrated to ``NPCRole`` + ``NPCServiceOffer`` per
    #686. ``MissionGiver`` survives for the trigger-based kinds whose
    dispatch is different from "player talks to an NPC":

    ROOM_TRIGGER — entering ``target`` (a Room) rolls the offer;
    ENVIRONMENTAL_DETAIL — examining ``target`` (an item/detail) emits
    the offer (auto-grants one);
    BOARD — examining ``target`` lists many eligible postings the viewer
    may choose from (preview-then-take, #2044).
    """

    ENVIRONMENTAL_DETAIL = "environmental_detail", "Environmental Detail"
    ROOM_TRIGGER = "room_trigger", "Room Trigger"
    BOARD = "board", "Notice Board"


class DeedRewardKind(models.TextChoices):
    """When a :class:`~world.missions.models.MissionDeedRewardLine` pays out.

    IMMEDIATE — applied at deed time; POST_CRON — deferred to the rewards
    cron (Phase 5); PROPAGATION — fans out to rumor/crime-watch/beat seams.
    """

    IMMEDIATE = "immediate", "Immediate"
    POST_CRON = "post_cron", "Post Cron"
    PROPAGATION = "propagation", "Propagation"


class DeedRewardSink(models.TextChoices):
    """What ledger a :class:`~world.missions.models.MissionDeedRewardLine`
    pays into."""

    MONEY = "money", "Money"
    LEGEND_POINTS = "legend_points", "Legend Points"
    RESONANCE = "resonance", "Resonance"
    RUMOR = "rumor", "Rumor"
    CRIME_WATCH = "crime_watch", "Crime Watch"
    BEAT = "beat", "Beat"
    ITEM = "item", "Item"
    FOLLOW_ON_SUMMONS = "summons", "Follow-On Summons"
    PROJECT = "project", "Project"


# #2047 — max length for a player-authored mission tale.
TALE_MAX_LENGTH = 5000


# A check outcome tier with ``success_level`` at or above this is a clear
# success; below it is a partial result or failure. JOINT nodes combine
# participant results on this line (``multiplayer._combined_route``) and the
# Mission Studio graph check uses the same line to find a missing bucket.
# A BRANCH attempt (no dice, deed outcome None) is never a dice success.
SUCCESS_TIER_LEVEL = 1


class GraphProblemKind(models.TextChoices):
    """What the Mission Studio graph check found wrong with a mission (#4558)."""

    NO_ENTRY = "no_entry", "No entry node"
    UNREACHABLE_NODE = "unreachable_node", "Unreachable node"
    MISSING_TIERS = "missing_tiers", "Missing tiers"
    JOINT_MISSING_BUCKET = "joint_missing_bucket", "Joint node missing a success or failure route"
    NO_RISK_LEVEL = "no_risk_level", "Encounter without a risk level"
    EMPTY_RANDOM_SET = "empty_random_set", "Random route without candidates"
