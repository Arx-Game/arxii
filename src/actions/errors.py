from collections.abc import Sequence
from enum import StrEnum
import math

from evennia.utils.utils import iter_to_str

from world.magic.exceptions import (
    ResonanceBurnInvalid,
    ResonanceBurnNeedsPull,
    ResonanceBurnUnavailable,
    ResonanceNotOnGiftThread,
)

# The shared refusal lines for a target that cannot be used (#5436). They are generic engine
# failure modes, worded once here: a command, an action or a treatment names the situation by
# raising one of these, never with a line of its own. Module-level so the treatment layer
# (``world.conditions.exceptions``) can reuse them without importing the error class.
# A part of a target (a wound) named without the target.
TARGET_MISSING_MESSAGE = "Choose a target first."
# An unknown id, an out-of-range number, or a part that is not the aimed-at target's.
TARGET_INVALID_MESSAGE = "That is not a valid target."
# The target exists and is the actor's to aim at, but cannot be used now, or an act tried again
# too soon.
TARGET_UNAVAILABLE_MESSAGE = "That cannot be done now."
# A typed name or web id that finds nothing the rule for that target or tool allows (#5350).
# ``{typed}`` is what the player typed, or on the web the label the picker showed, never a name
# the server looked up.
NOT_FOUND_TEMPLATE = "'{typed}' not found."
# The actor lacks a capability the act needs, or has it below the level needed.
NOT_ABLE_MESSAGE = "You are not able to do that."
# The actor is not in a room.
NOT_IN_ROOM_MESSAGE = "You must be in a room to do that."


class RefusalReason(StrEnum):
    """A reason a refusal may add after its shared line. A new reason is a new member here
    and its template in ``REASON_TEMPLATES``, never a line written at the raise site."""

    COOLDOWN = "cooldown"
    SPENT_THIS_TURN = "spent_this_turn"
    NEEDS_CAPABILITY = "needs_capability"
    LACKS_PROPERTY = "lacks_property"
    CLOSED = "closed"
    NOT_IN_BATTLE = "not_in_battle"
    NO_HAZARD = "no_hazard"
    NO_SHELTER = "no_shelter"
    NO_SCENE = "no_scene"
    NO_FUNCTIONARY = "no_functionary"
    NO_INTERACTION = "no_interaction"
    INTERACTION_ENDED = "interaction_ended"
    ALREADY_IN_INTERACTION = "already_in_interaction"
    NO_FENCE = "no_fence"
    NO_QUEUE = "no_queue"
    NOT_IN_QUEUE = "not_in_queue"
    NO_SERVANT = "no_servant"
    NO_SHIP = "no_ship"
    NO_CIVIC_HUB = "no_civic_hub"
    NO_SOUL_TETHER = "no_soul_tether"
    NO_PENDING_OFFER = "no_pending_offer"
    NO_PENDING_SELECTION = "no_pending_selection"
    NO_PLACE = "no_place"
    NO_OPEN_GAME = "no_open_game"
    NO_AREA = "no_area"
    CHOICES = "choices"
    NO_STANDOFF = "no_standoff"
    NO_STORY_ROOM = "no_story_room"
    NO_SANCTUM = "no_sanctum"
    NO_VAULT = "no_vault"
    NOT_ON_VOYAGE = "not_on_voyage"
    NO_TRAVEL_METHOD = "no_travel_method"
    PROPERTY_BELOW = "property_below"
    NEEDS_AWARENESS = "needs_awareness"
    NEEDS_MOVEMENT = "needs_movement"
    NEEDS_HANDS = "needs_hands"
    NEEDS_VOICE = "needs_voice"
    NEEDS_SIGHT = "needs_sight"
    NEEDS_HEARING = "needs_hearing"
    NO_CITY = "no_city"
    NO_CROWN_VOTE = "no_crown_vote"
    NO_DOMAIN = "no_domain"
    REPAIR_UNDER_WAY = "repair_under_way"
    NOT_SET_UP = "not_set_up"
    MISSION_ALREADY_HELD = "mission_already_held"
    NEEDS_OTHERS = "needs_others"


REASON_TEMPLATES: dict[RefusalReason, str] = {
    RefusalReason.COOLDOWN: "{name} is still on cooldown for {seconds} seconds.",
    RefusalReason.SPENT_THIS_TURN: "{name} has already been tried this turn.",
    RefusalReason.NEEDS_CAPABILITY: "{act} needs {capability}.",
    RefusalReason.LACKS_PROPERTY: "{target} is not {property}.",
    RefusalReason.CLOSED: "{target} is closed.",
    RefusalReason.NOT_IN_BATTLE: "You are not in a battle.",
    RefusalReason.NO_HAZARD: "No hazard is threatening you.",
    RefusalReason.NO_SHELTER: "There is no shelter you can reach.",
    RefusalReason.NO_SCENE: "No scene is running here.",
    RefusalReason.NO_FUNCTIONARY: "No {role} functionary is here.",
    RefusalReason.NO_INTERACTION: "You are not speaking with anyone.",
    RefusalReason.INTERACTION_ENDED: "That conversation has ended.",
    RefusalReason.NO_FENCE: "Nobody here buys stolen goods.",
    RefusalReason.ALREADY_IN_INTERACTION: "You are already speaking with someone; end that first.",
    RefusalReason.NO_QUEUE: "No speaker queue is open here.",
    RefusalReason.NOT_IN_QUEUE: "You are not in the speaker queue.",
    RefusalReason.NO_SERVANT: "No servant is here to ask.",
    RefusalReason.NO_SHIP: "There is no ship here.",
    RefusalReason.NO_CIVIC_HUB: "No notice board or town crier is here.",
    RefusalReason.NO_SOUL_TETHER: "No Soul Tether binds you.",
    RefusalReason.NO_PENDING_OFFER: "Nothing is waiting for your answer.",
    RefusalReason.NO_PENDING_SELECTION: "You have no pending selection.",
    RefusalReason.NO_PLACE: "You are not at a place.",
    RefusalReason.NO_OPEN_GAME: "No game is open here.",
    RefusalReason.NO_AREA: "This ground belongs to no neighborhood.",
    RefusalReason.CHOICES: "Choices: {choices}.",
    RefusalReason.NO_STANDOFF: "You are not in a standoff.",
    RefusalReason.NO_STORY_ROOM: "You are not in a story room.",
    RefusalReason.NO_SANCTUM: "There is no Sanctum in this room.",
    RefusalReason.NO_VAULT: "There is no vault here.",
    RefusalReason.NOT_ON_VOYAGE: "You are not on a voyage.",
    RefusalReason.NO_TRAVEL_METHOD: "No travel method is set. Choose one with 'voyage method'.",
    RefusalReason.PROPERTY_BELOW: "{target} is not {property} enough.",
    RefusalReason.NEEDS_AWARENESS: "Doing that needs awareness.",
    RefusalReason.NEEDS_MOVEMENT: "Moving needs mobility.",
    RefusalReason.NEEDS_HANDS: "Handling things needs working hands.",
    RefusalReason.NEEDS_VOICE: "Speaking needs a voice.",
    RefusalReason.NEEDS_SIGHT: "Looking needs sight.",
    RefusalReason.NEEDS_HEARING: "Following speech needs hearing.",
    RefusalReason.NO_CITY: "No city claims this ground.",
    RefusalReason.NO_CROWN_VOTE: "No vote is open.",
    RefusalReason.NO_DOMAIN: "You don't run any domains.",
    RefusalReason.REPAIR_UNDER_WAY: "{target} is already being repaired.",
    RefusalReason.NOT_SET_UP: "Staff have not finished setting this up.",
    RefusalReason.MISSION_ALREADY_HELD: "You have already been on {mission}.",
    RefusalReason.NEEDS_OTHERS: (
        "This ritual takes more than one person. Invite someone to perform it with you."
    ),
}


class InputRefused(Exception):
    """A refusal of a typed or sent input: one shared line, and optionally a reason.

    ``values`` fill the reason's template and hold only what the actor can see.
    """

    def __init__(
        self,
        line: str,
        reason: RefusalReason | None = None,
        values: dict[str, str] | None = None,
    ) -> None:
        super().__init__(line)
        self.line = line
        self.reason = reason
        self.values = values if values is not None else {}

    @property
    def user_message(self) -> str:
        if self.reason is None:
            return self.line
        return f"{self.line} {REASON_TEMPLATES[self.reason].format(**self.values)}"


def not_found(typed: str, choices: Sequence[str] = ()) -> InputRefused:
    """The not-found refusal. It quotes only what was typed.

    ``choices`` are the names the input could have been, for an input that lists them
    (``Shape.lists_choices``, #5614): the line then ends "Choices: A, B, and C." Every other
    not-found line carries no reason, so it never says what else is there.
    """
    line = NOT_FOUND_TEMPLATE.format(typed=typed)
    if not choices:
        return InputRefused(line)
    listed = iter_to_str(list(choices), endsep=", and")
    return InputRefused(line, RefusalReason.CHOICES, {"choices": listed})


def not_found_by_id(sent: object | None) -> InputRefused:
    """The not-found refusal for a thing a client named by its id and the actor may not use.

    It quotes the id the client itself sent, never a name the server looked up, so a thing out
    of sight gives nothing away. With no id sent there is nothing to quote, and the line is
    the invalid-target one."""
    if sent is None:
        return InputRefused(TARGET_INVALID_MESSAGE)
    return not_found(str(sent))


def cooldown_refusal(name: str, seconds_left: float) -> InputRefused:
    """The refusal for an act tried again before its wait is over: the shared "cannot be done
    now" line with the cooldown reason. ``name`` is the act's name; a part of a second left
    reads as one second."""
    values = {"name": name, "seconds": str(max(1, math.ceil(seconds_left)))}
    return InputRefused(TARGET_UNAVAILABLE_MESSAGE, RefusalReason.COOLDOWN, values)


def spent_this_turn_refusal(name: str) -> InputRefused:
    """The refusal for an act limited to one try a turn, when the turn has no clock to count."""
    return InputRefused(TARGET_UNAVAILABLE_MESSAGE, RefusalReason.SPENT_THIS_TURN, {"name": name})


def property_refusal(
    target: str, prop: str, minimum: int, value: int, *, shows: bool
) -> tuple[RefusalReason, dict[str, str]]:
    """The reason and values for a target that holds a property below the level needed.

    One place words it for the picker, the typed refusal and a challenge's prerequisite. A
    holder with none, or only a hidden source of it (``shows`` False), is "not <property>",
    so a value that is not shown never reaches a player; one that shows below the level is
    "not <property> enough".
    """
    values = {"target": target, "property": prop, "minimum": str(minimum)}
    if value > 0 and shows:
        return RefusalReason.PROPERTY_BELOW, values
    return RefusalReason.LACKS_PROPERTY, values


class ActionDispatchError(Exception):
    """User-safe error from action-dispatch / combat-resolution operations.

    Always raised with one of the class-level code constants. Use
    ``exc.user_message`` in API responses instead of ``str(exc)`` to avoid
    leaking internal details. Unlike EventError/ProgressionError (which raise
    the message string itself), this class raises an opaque *code* string and
    resolves it to a safe message in ``user_message`` — an intentional, cleaner
    variation, not an accidental divergence.
    """

    TECHNIQUE_NOT_COMBAT_READY = "technique_not_combat_ready"
    UNKNOWN_ACTION_REF = "unknown_action_ref"
    ROUND_DECLARATION_CLOSED = "round_declaration_closed"
    TARGET_OUT_OF_REACH = "target_out_of_reach"
    ANTI_SPAM_COOLDOWN = "anti_spam_cooldown"
    ROUND_REPEAT_BLOCKED = "round_repeat_blocked"
    PULL_ALREADY_COMMITTED = "pull_already_committed"
    PULL_INVALID = "pull_invalid"
    PARTICIPANT_MID_CROSSING = "participant_mid_crossing"
    BURN_NEEDS_PULL = "burn_needs_pull"
    BURN_UNAVAILABLE = "burn_unavailable"
    BURN_NO_FALL_RATE = "burn_no_fall_rate"
    BURN_INVALID = "burn_invalid"
    PULL_NEEDS_SOULFRAY_CONSENT = "pull_needs_soulfray_consent"
    FURY_OVER_CAP = "fury_over_cap"
    FURY_NOT_KINDLED = "fury_not_kindled"
    TARGET_REQUIRED = "target_required"
    TARGET_KIND_MISMATCH = "target_kind_mismatch"
    TARGET_DEFEATED = "target_defeated"
    TARGET_CONFLICT = "target_conflict"
    STILL_SUSTAINING = "still_sustaining"
    CANNOT_ACT = "cannot_act"
    PASSIVE_WRONG_CATEGORY = "passive_wrong_category"
    LETHAL_RISK_UNACKNOWLEDGED = "lethal_risk_unacknowledged"
    CAST_INTO_STRIKE = "cast_into_strike"
    RESONANCE_NOT_ON_GIFT_THREAD = "resonance_not_on_gift_thread"
    RESONANCE_NOT_FOUND = "resonance_not_found"
    VOLATILE_TARGET_INVALID = "volatile_target_invalid"
    VOLATILE_TARGET_CONFLICT = "volatile_target_conflict"
    CLASH_EFFORT_OUT_OF_RANGE = "clash_effort_out_of_range"
    # Shared target failures (#5436), worded once in the module constants above.
    TARGET_MISSING = "target_missing"
    TARGET_INVALID = "target_invalid"
    TARGET_UNAVAILABLE = "target_unavailable"
    # A goal, like or struggle named on a declaration is not the roller's own, or is not
    # active (#5381). Always raised with the refusal's own line from ``world.quirks``.
    CHECK_CONTEXT_REFUSED = "check_context_refused"

    _SAFE_MESSAGES = {
        TECHNIQUE_NOT_COMBAT_READY: "That technique cannot be used in combat.",
        UNKNOWN_ACTION_REF: "That action is no longer available.",
        ROUND_DECLARATION_CLOSED: "The declaration window for this round is closed.",
        TARGET_OUT_OF_REACH: "Target is out of reach for this technique.",
        ANTI_SPAM_COOLDOWN: TARGET_UNAVAILABLE_MESSAGE,
        ROUND_REPEAT_BLOCKED: "You have already acted this round.",
        PULL_ALREADY_COMMITTED: "You have already pulled a thread this round.",
        PULL_INVALID: "That pull cannot be applied to this action.",
        PARTICIPANT_MID_CROSSING: "Someone involved needs a moment. Try again shortly.",
        BURN_NEEDS_PULL: ResonanceBurnNeedsPull.user_message,
        BURN_UNAVAILABLE: ResonanceBurnUnavailable.user_message,
        BURN_NO_FALL_RATE: "No Fall rate is set up for burning that resonance.",
        BURN_INVALID: ResonanceBurnInvalid.user_message,
        PULL_NEEDS_SOULFRAY_CONSENT: (
            "Accept the Soulfray risk before pulling a thread on this cast."
        ),
        FURY_OVER_CAP: "That resonance is not kindled enough to give in that far.",
        FURY_NOT_KINDLED: "That resonance is not kindled right now, so you cannot give in to it.",
        TARGET_REQUIRED: "That technique needs an opponent to target.",
        TARGET_KIND_MISMATCH: "That technique cannot target them.",
        TARGET_DEFEATED: "That opponent is already defeated.",
        TARGET_CONFLICT: "An action cannot target both an opponent and an ally.",
        STILL_SUSTAINING: "You are still holding a working together and cannot act.",
        CANNOT_ACT: "You are in no state to act.",
        PASSIVE_WRONG_CATEGORY: "That technique does not belong in that passive slot.",
        LETHAL_RISK_UNACKNOWLEDGED: ("Acknowledge the lethal risk of this duel before acting."),
        CAST_INTO_STRIKE: "That technique enchants a Strike: pick Strike, then enchant with it.",
        RESONANCE_NOT_ON_GIFT_THREAD: ResonanceNotOnGiftThread.user_message,
        RESONANCE_NOT_FOUND: "Resonance not found.",
        VOLATILE_TARGET_INVALID: "That technique cannot be used to set that off.",
        VOLATILE_TARGET_CONFLICT: "Pick one: an opponent, or an object to set off.",
        TARGET_MISSING: TARGET_MISSING_MESSAGE,
        TARGET_INVALID: TARGET_INVALID_MESSAGE,
        TARGET_UNAVAILABLE: TARGET_UNAVAILABLE_MESSAGE,
    }
    _FALLBACK = "That action could not be completed."

    def __init__(self, code: str, *, user_message: str | None = None) -> None:
        """*user_message* is a player-safe line the raiser composed from names it knows
        (a technique, an object); without one the code's fixed line is used."""
        super().__init__(code)
        self.code = code
        self._user_message = user_message

    @property
    def user_message(self) -> str:
        if self._user_message is not None:
            return self._user_message
        return self._SAFE_MESSAGES.get(self.code, self._FALLBACK)
