from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional


class WebsocketMessageType(str, Enum):
    """Supported websocket message types."""

    TEXT = "text"
    LOGGED_IN = "logged_in"
    VN_MESSAGE = "vn_message"
    MESSAGE_REACTION = "message_reaction"
    COMMANDS = "commands"
    ROOM_STATE = "room_state"
    SCENE = "scene"
    COMMAND_ERROR = "command_error"
    PUPPET_CHANGED = "puppet_changed"
    ACTION_RESULT = "action_result"
    INTERACTION = "interaction"
    ROULETTE_RESULT = "roulette_result"
    BATTLE_STATE = "battle_state"
    COMBAT_ENCOUNTER_STATE = "combat_encounter_state"
    KUDOS_RECEIVED = "kudos_received"
    MAIL_ARRIVED = "mail_arrived"
    MISSIVE_ARRIVED = "missive_arrived"
    HAZARD_PROMPT = "hazard_prompt"
    REQUEST_ROOM_STATE = "request_room_state"
    STATE_RESYNC = "state_resync"
    STATE_RESYNC_ERROR = "state_resync_error"
    PUPPET = "puppet"
    CHARACTER_DIED = "character_died"
    ESTATE_SETTLEMENT_OPENED = "estate_settlement_opened"
    OOB = "oob"
    GM_PROMPT = "gm_prompt"
    INTERACTION_CHANGED = "interaction_changed"
    CHANNEL_MESSAGE = "channel_message"
    CHANNEL_MESSAGE_REMOVED = "channel_message_removed"
    SESSION_ENDED = "session_ended"
    TRADE_STATE = "trade_state"
    STORY_MESSAGES_CHANGED = "story_messages_changed"


@dataclass
class WebsocketMessage:
    """Message transmitted over the websocket.

    Attributes:
        type: Message type identifier.
        args: Positional message arguments.
        kwargs: Keyword payload.
    """

    type: WebsocketMessageType
    args: list[Any] = field(default_factory=list)
    kwargs: dict[str, Any] = field(default_factory=dict)


@dataclass
class VnMessagePayload:
    """Payload for ``vn_message`` messages.

    Attributes:
        text: Message content.
        speaker: Speaker metadata.
        presentation: Visual presentation options.
        interaction: Interaction metadata for the message.
        timing: Timing information for display.
    """

    text: str
    speaker: dict[str, Any]
    presentation: dict[str, Any]
    interaction: dict[str, Any]
    timing: dict[str, Any]


@dataclass
class MessageReactionPayload:
    """Payload for ``message_reaction`` messages.

    Attributes:
        message_id: Identifier of the message receiving the reaction.
        reaction: Reaction value, such as an emoji.
        actor: Metadata about the actor reacting.
        counts: Updated reaction counts.
    """

    message_id: str
    reaction: str
    actor: dict[str, Any]
    counts: dict[str, int] | None = None


@dataclass
class RoomStateObject:
    """Object within a ``room_state`` message."""

    dbref: str
    name: str
    thumbnail_url: str | None
    commands: list[str] = field(default_factory=list)
    description: str = ""


@dataclass
class RoomStatePayload:
    """Payload for ``room_state`` messages."""

    room: RoomStateObject
    characters: list[RoomStateObject] = field(default_factory=list)
    objects: list[RoomStateObject] = field(default_factory=list)
    exits: list[RoomStateObject] = field(default_factory=list)
    scene: Optional["SceneSummary"] = None
    # #5125: what this viewer senses here and can extract; see ``PrimumBlockSerializer``.
    primum: dict[str, Any] = field(default_factory=dict)
    # #3771: the charge this viewer senses here, as band words; see ``ChargeBlockSerializer``.
    charge: dict[str, Any] = field(default_factory=dict)


@dataclass
class SceneSummary:
    """Minimal scene information for websocket messages."""

    id: int
    name: str
    description: str
    # Whom the server lets run the scene and end it: staff, its GM and its owner (#5778).
    viewer_can_gm: bool
    # Whether the player may open the scene's page and finds its lines there (#6123).
    viewer_has_log: bool


@dataclass
class ScenePayload:
    """Payload for ``scene`` messages."""

    action: str
    scene: SceneSummary


@dataclass
class CommandErrorPayload:
    """Payload for ``command_error`` messages."""

    command: str
    error: str


@dataclass
class BattleStatePayload:
    """Slim ping for ``battle_state`` messages.

    Battles are location-less (their backing scene has no ``location``), so the
    existing scene/room broadcast paths never reach participants — this is the
    dedicated seam. Carries no battle data itself; clients refetch the REST
    aggregate on receipt.
    """

    battle_id: int
    round_number: int | None


@dataclass
class CombatEncounterStatePayload:
    """Slim ping for ``combat_encounter_state`` messages (#4644).

    Sent after a combat change commits (a round resolved, someone moved), so a
    client that refetches on receipt reads the committed encounter. Carries no
    encounter data itself; clients refetch the REST encounter.
    """

    encounter_id: int
    round_number: int


@dataclass
class KudosReceivedPayload:
    """Payload for ``kudos_received`` messages — anonymous by design (ADR-0033).

    Carries no giver identity: the description string is the audited,
    already-anonymized text from the KudosTransaction.
    """

    amount: int
    source_category: str
    description: str


@dataclass
class CharacterDiedPayload:
    """Payload for ``character_died`` messages (#2287).

    The death-moment OOC condolence delivered to the dead character's player.
    ``body`` is the staff-authored condolence paragraph from
    ``VitalsConsequenceConfig.death_condolence_body``.
    """

    character: str
    body: str


@dataclass
class MailArrivedPayload:
    """Payload for ``mail_arrived`` messages.

    Anonymity boundary (#2160): tenure-display-only. ``sender_display`` is the sender tenure's
    display name (e.g. "1st player of Ariel"), never an account id or username -- carrying either
    would let the recipient unmask the sender's real player. Clients refetch the mail list /
    unread count on receipt; this is a slim arrival ping, not the mail body.
    """

    mail_id: int
    sender_display: str
    subject: str


@dataclass
class MissiveArrivedPayload:
    """Payload for ``missive_arrived`` messages (#3289).

    Sent to the recipient persona's character when an IC missive comes due. Persona-voiced
    only: ``recipient_persona_name`` is the face the letter was addressed to (so a player with
    several faces knows which one was written to) and ``sender_display`` is the sender persona
    as this recipient sees it (``resolve_display_for_viewer``). Never a character, tenure or
    account. Clients refetch the missive list / unread count on receipt.
    """

    missive_id: int
    recipient_persona_name: str
    sender_display: str


@dataclass
class ChannelMessagePayload:
    """Payload for ``channel_message`` messages (#3299).

    Anonymity boundary: ``speaker`` is the author tenure's ``speaker_name`` (the bare
    character name, or "2nd player of Ariel"); never an account id, username or tenure id.
    ``notification_level`` is the RECIPIENT's subscription level, so the client decides
    whether to toast or only bump the unread badge.
    """

    message_id: int
    channel_id: int
    channel_name: str
    speaker: str
    body: str
    created_at: str
    is_own: bool
    notification_level: str


@dataclass
class ChannelMessageRemovedPayload:
    """Payload for ``channel_message_removed`` messages (#3299): staff deleted a channel
    message; open readers drop the row. Ids only."""

    message_id: int
    channel_id: int


@dataclass
class TradeStatePayload:
    """Slim ping for ``trade_state`` messages (#5758).

    Sent to both sides after a trade changed and committed; clients refetch the trade.
    ``offered_by`` is set only on a new proposal, for the invited side: the name of the face
    the proposer trades as, never the character behind a mask.
    """

    session_id: int
    status: str
    offered_by: str


@dataclass
class HazardPromptPayload:
    """Payload for ``hazard_prompt`` messages (#2846).

    An environmental-hazard condition (sunlight bane/allergy today) crossed
    into a damaging stage: the client surfaces an interactive card with the
    character's real options. ``endure_action``/``retreat_action`` are the
    action keys the client dispatches through the normal action-dispatch
    endpoint; cover-up and seek-shade route to existing wardrobe/room UI.
    """

    character_id: int
    condition_name: str
    stage_name: str
    severity: int
    player_text: str
    endure_action: str
    retreat_action: str


@dataclass
class SessionEndedPayload:
    """Payload for ``session_ended`` messages (#5679): staff ended this session with ``boot``
    or ``ban``. The close frame follows at once, so the client shows the line on the page it
    leaves for."""

    message: str
