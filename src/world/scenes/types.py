"""TypedDict definitions for scene interaction payloads."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal, NotRequired, TypedDict

from actions.types import PendingActionResolution
from world.magic.types import TechniqueUseResult

if TYPE_CHECKING:
    from world.combat.models import CombatEncounter
    from world.magic.models import FuryTier
    from world.magic.types import SoulfrayWarning
    from world.magic.types.place_conditions import PlaceResist
    from world.magic.types.power_ledger import PowerLedger
    from world.scenes.action_models import SceneActionRequest
    from world.scenes.models import Interaction, Persona


@dataclass
class SceneLog:
    """What a scene's list or detail payload reads from its poses and moment tags."""

    # One face per writer, in the order of each one's first pose.
    personas: list[Persona] = field(default_factory=list)
    # Dramatic moment tags in the scene, counted by character sheet id.
    dramatic_moment_counts: dict[int, int] = field(default_factory=dict)


@dataclass
class EmptySceneWait:
    """The mark on a room whose scene somebody left by leaving the game. Kept in memory.

    It stays when the wait is over and the scene goes on, because ``left`` holds for as long
    as the scene runs.
    """

    scene_id: int
    # The accounts of the players who left the game in the room while this scene ran.
    left: frozenset[int]
    # Then only somebody with a session holds the scene: a server that was killed took
    # nobody off the grid, so a character can stand there with nobody playing it.
    after_server_start: bool
    # The two minutes are not over yet.
    running: bool = True
    # Somebody walked out of the room during them.
    walked_out: bool = False


class PersonaPayload(TypedDict):
    """Persona data embedded in interaction payloads."""

    id: int
    name: str
    thumbnail_url: str


class ReplyParentPayload(TypedDict):
    """The row a reply answered, as the parent chip needs it.

    Exactly the shape ``InteractionSerializer.get_reply_to`` returns over REST (a
    stringified id and an ISO timestamp), so the frontend reads one type on both
    channels: the id plus the parent's timestamp is a thread selector, never the
    parent's content or author.
    """

    id: str
    timestamp: str


class NarratedEventPayload(TypedDict):
    """The event a GM narration row belongs to (#4101) -- "part of X's Crossing".

    ``subject_name``/``subject_persona_id`` are omitted entirely (``NotRequired``),
    never sent as ``""``/``None``, when no presented persona can be resolved for the
    subject (#4101 fix round 2, ruling R9-1) -- a player-facing payload with no
    identity to show carries ``kind``/``kind_label`` only.
    """

    prompt_id: int
    kind: str
    kind_label: str
    subject_name: NotRequired[str]
    subject_persona_id: NotRequired[int]


class ActMarkPayload(TypedDict):
    """One mark a pose carries (#5327): the resonance it marked and the act it pointed at.

    ``undone`` is true once staff or the scene's GM undid the reward, and ``undone_by`` says
    which: ``"staff"`` or ``"gm"`` (never an account name), null while the mark stands.
    ``can_undo`` is true only for staff and the scene's GM, and only while the mark stands.
    """

    grant_id: int
    resonance_id: int
    resonance_name: str
    act_label: str
    undone: bool
    undone_by: Literal["gm", "staff"] | None
    can_undo: bool


class PendingPickPayload(TypedDict):
    """A resonance a witness picked on a pose that named none, waiting for the poser (#5327).

    Sent only to the endorser (``mine``) and to whoever may answer it (``can_answer``: the
    poser, the scene's GM and staff). Nobody else gets the row.
    """

    endorsement_id: int
    resonance_id: int
    resonance_name: str
    endorser_name: str
    mine: bool
    can_answer: bool


class PendingActionPayload(TypedDict):
    """An action an interaction's writer is trying on someone, waiting for the target's
    answer (#5381).

    The action's name and the target as this viewer knows them, and ``line``, the sentence
    a reader is shown ("<Actor> is trying to <act> <target>[ <aim>]."), which the server
    composes and no client rebuilds. Nothing else of the request is here: no difficulty
    and nothing of its check context. Built by
    ``world.scenes.pending_actions.pending_actions_payload``.
    """

    action_name: str
    target_name: str
    line: str


class FeedFieldsPayload(TypedDict):
    """The room-wide REST feed fields a live frame carries (#4508).

    Each is the value ``InteractionListSerializer`` gives it with NO viewer: the same for
    everyone in the room, so one frame serves them all. The per-viewer ones (``my_*``,
    ``is_favorited``, ``is_unread``) stay REST-only. A push built without a
    row (ephemeral pushes) carries the defaults.
    """

    visibility: str
    pose_kind: str
    endorsee_sheet_id: int | None
    endorsable_resonances: list[dict[str, Any]]
    conversation: dict[str, str]
    availability: str
    pose_endorsers: list[dict[str, Any]]
    entry_endorsers: list[dict[str, Any]]
    reactions: list[dict[str, Any]]
    reaction_windows: list[dict[str, Any]]
    dramatic_moment_tags: list[dict[str, Any]]
    check_lines: list[dict[str, Any]]
    act_marks: list[ActMarkPayload]
    pending_picks: list[PendingPickPayload]
    # Always empty on a frame: the target is named per viewer, so each page reads the
    # pose again when a request is made or answered (#5381).
    pending_actions: list[PendingActionPayload]


class InteractionPayload(FeedFieldsPayload):
    """Structured interaction payload for WebSocket delivery."""

    id: int
    persona: PersonaPayload
    content: str
    # The whole sentence for this viewer (#3858): the actor in the line, rendered
    # at display time by ``line_rendering.render_line`` from ``content``, the
    # display name and ``mode``. Readers show this; everything else reads ``content``.
    line: str
    mode: str
    timestamp: str
    thread_id: str | None
    root_thread_id: str | None
    scene_id: int | None
    place_id: int | None
    place_name: str | None
    receiver_persona_ids: list[int]
    target_persona_ids: list[int]
    language_id: int | None
    language_name: str | None
    attributed_companion_id: int | None
    attributed_companion_name: str | None
    reply_to: ReplyParentPayload | None
    narrates: NarratedEventPayload | None
    # The actions this POSE carries (#4418 real-testing bug I), the same rows the
    # REST feed's ``action_links`` field serializes (``InteractionActionLinkSerializer``).
    # Empty for every other mode. Without it a live pose never named its action, so
    # a reader keyed on the link (the NPC response card) never found the pose.
    action_links: list[dict[str, Any]]
    # Only on the frame of a listener who muted the face; ``content`` and ``line`` are blank.
    is_muted: NotRequired[bool]


class ReactionAggregation(TypedDict):
    """Aggregated emoji reaction with current-user flag."""

    emoji: str
    count: int
    reacted: bool


@dataclass
class SocialPullRolls:
    """What a social thread pull rolled as it was paid (#3771); empty when nothing was paid.

    The action the pull rides hands both to its cast, so the cast rolls neither again.
    """

    #: Its resists of a place that tests a paying affinity.
    place_resists: list[PlaceResist] = field(default_factory=list)
    #: Affinity id -> the worth in percent its affinity check rolled (#5308).
    worth_by_affinity: dict[int, int] = field(default_factory=dict)


@dataclass
class EnhancedSceneActionResult:
    """Combined result of a social action, optionally technique-enhanced."""

    action_resolution: PendingActionResolution
    action_key: str
    technique_result: TechniqueUseResult | None = None
    power_ledger: PowerLedger | None = None
    fury_committed: FuryTier | None = None
    fizzle_note: str | None = None
    """When a thread pull was declared but failed at charge time (#1919), this
    carries the player-facing explanation so the OUTCOME pose can note the
    fizzle. ``None`` when no pull was declared or the pull succeeded."""
    disposition_message: str | None = None
    progress: dict | None = None
    """Set when this action's resolution moved a persona-bearing NPC's
    NPCStanding.affection (#1591) — a ready-to-toast qualitative message
    (#2158). None when no NPC-affection movement occurred."""
    sight_applied: bool = False
    """Whether a cast put a sight up on its caster (#5403). A cast can resolve and
    still apply no sight: a roll below the sight row's minimum success level."""


@dataclass(frozen=True)
class CastResult:
    """Outcome of routing a standalone technique cast.

    Exactly one of the optional payloads is populated per the routing matrix:
    - immediate self/room/no-target cast → ``result`` + ``outcome_interaction`` + ``power_ledger``,
    - benign cast at another PC → only ``request`` (PENDING; resolves on accept),
    - hostile cast at another PC → ``encounter`` (combat seeded/fed).
    - soulfray gate not confirmed → ``soulfray_warning`` set, ``result`` is None.

    ``power_ledger`` is present only on the immediate path (BASE + ENVIRONMENT stages).
    It is None on benign-PENDING and hostile paths (no resolution has occurred yet).

    ``soulfray_warning`` is set when ``use_technique`` returned ``confirmed=False``
    (the cast was halted for soulfray consent). The caller should prompt the actor
    to confirm or decline before re-dispatching with ``confirm_soulfray_risk=True``.

    ``combat_seated`` is True when a benign cast at an embattled ally seated the
    caster in that ally's encounter (#2226). Callers append a notification when
    True so the caster knows they've been drawn into the fight.
    """

    request: SceneActionRequest | None = None
    result: EnhancedSceneActionResult | None = None
    encounter: CombatEncounter | None = None
    outcome_interaction: Interaction | None = None
    power_ledger: PowerLedger | None = None
    soulfray_warning: SoulfrayWarning | None = None
    combat_seated: bool = False


@dataclass(frozen=True)
class CharacterAttention:
    """What is waiting for one character (#3774).

    `direct` is a count of poses aimed at this character's personas and not yet
    read. `ambient` is whether a scene this character is still in has moved
    without them. Two tiers rather than one number because the badge answers
    two different questions: did someone speak to me, or did something happen
    near me.
    """

    direct: int
    ambient: bool


@dataclass(frozen=True)
class AccountAttention:
    """One account's attention across all of its characters (#3774).

    `by_character` is keyed by `character_sheet_id`. `as_of_id` is the largest
    `Interaction.id` the service considered; the client drops session
    interactions at or below it so a live WebSocket delta and this server
    baseline cannot count the same pose twice.
    """

    by_character: dict[int, CharacterAttention]
    as_of_id: int
