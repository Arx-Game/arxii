from django.db import models


class SceneStatus(models.TextChoices):
    """Filter-level status values derived from Scene's is_active and date_finished fields."""

    ACTIVE = "active", "Active"
    COMPLETED = "completed", "Completed"
    UPCOMING = "upcoming", "Upcoming"


class SceneAction(models.TextChoices):
    """Action types for scene broadcast messages."""

    START = "start", "Start"
    UPDATE = "update", "Update"
    END = "end", "End"


class InteractionMode(models.TextChoices):
    """The type of IC interaction."""

    POSE = "pose", "Pose"
    EMIT = "emit", "Emit"
    SAY = "say", "Say"
    WHISPER = "whisper", "Whisper"
    MUTTER = "mutter", "Mutter"
    SHOUT = "shout", "Shout"
    ACTION = "action", "Action"
    OUTCOME = "outcome", "Outcome"


# What a listener follows by ear (#5350): her hearing grades these through ``render_speech``.
# A pose or an emit is read, not heard.
FOLLOWED_BY_EAR_MODES: frozenset[str] = frozenset(
    {InteractionMode.SAY, InteractionMode.WHISPER, InteractionMode.MUTTER}
)


class InteractionVisibility(models.TextChoices):
    """Per-interaction privacy override. Can only escalate, never reduce.

    ``PERCEIVED_ONLY`` (#2710) restricts an interaction to its writer and the
    personas recorded as ``InteractionReceiver`` rows — the characters who actually
    perceived the event — while STILL admitting staff and the scene's GM, so a scene
    stays runnable. The GM exception is a scene-log read guarantee only
    (``InteractionQuerySet.visible_to``'s ``gm_visible`` branch), which the REST list,
    search, context and detail all share; the reaction-witness gate
    (``can_view_interaction``) still refuses a non-staff GM. ``VERY_PRIVATE`` is the stricter tier
    and admits no exception, staff included; the two are not interchangeable.
    """

    DEFAULT = "default", "Default"
    PERCEIVED_ONLY = "perceived_only", "Perceived Only"
    VERY_PRIVATE = "very_private", "Very Private"


class ScenePrivacyMode(models.TextChoices):
    """Scene-level privacy floor. Ephemeral is immutable after creation."""

    PUBLIC = "public", "Public"
    PRIVATE = "private", "Private"
    EPHEMERAL = "ephemeral", "Ephemeral"


class SummaryAction(models.TextChoices):
    """Actions in the collaborative ephemeral scene summary flow."""

    SUBMIT = "submit", "Submit"
    EDIT = "edit", "Edit"
    AGREE = "agree", "Agree"


class SummaryStatus(models.TextChoices):
    """Status of an ephemeral scene's collaborative summary."""

    DRAFT = "draft", "Draft"
    PENDING_REVIEW = "pending_review", "Pending Review"
    AGREED = "agreed", "Agreed"


class PersonaType(models.TextChoices):
    """The permanence level of a persona."""

    PRIMARY = "primary", "Primary"
    ESTABLISHED = "established", "Established"
    TEMPORARY = "temporary", "Temporary"
    ALTERNATE = "alternate", "Alternate"


class PlaceStatus(models.TextChoices):
    """Status of a Place within a room."""

    ACTIVE = "active", "Active"
    REMOVED = "removed", "Removed"
    HIDDEN = "hidden", "Hidden"


class PoseKind(models.TextChoices):
    """Classifies an Interaction pose for scene-entry endorsement filtering (Spec C)."""

    STANDARD = "standard", "Standard"
    ENTRY = "entry", "Entry"
    DEPARTURE = "departure", "Departure"  # reserved — future departure mechanic


class ReactionWindowKind(models.TextChoices):
    """Kinds of reaction windows on scene events (#904).

    Each kind registers a ReactionKindConfig (choices provider + handlers)
    via world.scenes.reaction_services.register_reaction_kind — usually from
    the owning app's AppConfig.ready(). Future consumers (spread-assist,
    fashion) add values here with their handlers.
    """

    ENTRANCE = "entrance", "Make an Entrance"
    KUDOS = "kudos", "Kudos"
    SPREAD_ASSIST = "spread_assist", "Acclaim the Telling"  # PLACEHOLDER label
    WITNESS = "witness", "Witness a Public Act"


class RoundStatus(models.TextChoices):
    """Lifecycle status of a scene or combat encounter round."""

    DECLARING = "declaring", "Declaring"
    RESOLVING = "resolving", "Resolving"
    BETWEEN_ROUNDS = "between_rounds", "Between Rounds"
    COMPLETED = "completed", "Completed"


class SceneRoundParticipantStatus(models.TextChoices):
    """Whether a character is currently taking turns in a scene round."""

    ACTIVE = "active", "Active"
    LEFT = "left", "Left"


# Scene-round statuses that represent an ongoing (non-completed) round.
ACTIVE_SCENE_ROUND_STATUSES = frozenset(
    {RoundStatus.DECLARING, RoundStatus.RESOLVING, RoundStatus.BETWEEN_ROUNDS}
)


class SceneRoundStartReason(models.TextChoices):
    OPT_IN = "opt_in", "Player opt-in"
    GM = "gm", "GM-started"
    DANGER = "danger", "Danger (auto-started)"


class SceneRoundMode(models.TextChoices):
    """How a scene round gates player actions (orthogonal to start_reason)."""

    OPEN = "open", "Open (immediate, unbounded)"
    POSE_ORDER = "pose_order", "Pose order (immediate, quota-gated)"
    STRICT = "strict", "Strict (declare, batch-resolved)"


class ReactionValence(models.IntegerChoices):
    """Relationship effect of a catalog reaction emoji (#1699).

    NEUTRAL emoji are cosmetic only (today's behavior); nonzero valence
    additionally fires an ambient relationship bump at the pose's author.
    """

    POSITIVE = 1, "Positive"
    NEUTRAL = 0, "Neutral"
    NEGATIVE = -1, "Negative"


class DecisiveCheckMarkerStatus(models.TextChoices):
    """Lifecycle status of a DecisiveCheckMarker (#1748)."""

    PENDING = "pending", "Pending"
    RESOLVED = "resolved", "Resolved"
    CANCELLED = "cancelled", "Cancelled"


class SceneClockClosedReason(models.TextChoices):
    """Why a SceneClock stopped accepting ticks (#3567)."""

    FILLED = "filled", "Filled"
    COMPLETED = "completed", "Beat completed"
    SCENE_ENDED = "scene_ended", "Scene ended"


# Conversation-kind derivation constants (#3759), shared between
# `play_views._conversation()` and `interaction_filters.InteractionFilter.filter_kind`.
# The two functions MUST stay in lockstep -- one classifies a served row, the other
# filters a queryset to the same classification -- so both import these single
# definitions rather than keeping independent copies of the literals they key on.
#
# Channel and OOC lines never enter `Interaction`: channels live in `ChannelMessage` (#5095)
# and a table talk is a pose with a `place`, so neither has a conversation kind of its own.
WHISPER_MODE = InteractionMode.WHISPER

KIND_WHISPER = "whisper"
KIND_PLACE = "place"
KIND_ROOM = "room"

# The general (no scene, no room recorded) conversation's `kind` and `key` coincide by construction
# (see `_conversation()`'s room-fallback branch) -- this alias exists purely for
# legibility at `_queryset`'s `conversation` comparison and `_conversation()`'s
# own room-fallback return, both in `play_views.py`, so neither reads like a
# kind/key mismatch (#3759 review finding 7a).
GENERAL_CONVERSATION_KEY = KIND_ROOM

# Directed unread (#3774) counts only the recent past. Read receipts did not
# exist before the narrative reader shipped (#3759), so with no floor every
# account's first load after this deploys would count its entire whisper
# history at once. Ambient needs no equivalent floor: it is scoped to a scene
# that is still running, which is inherently recent.
DIRECTED_UNREAD_DAYS = 14


class PlayedByRole(models.TextChoices):
    """The role in which someone plays a cast-list row (#4418): read off the account's
    GM, Guide or staff standing, so a GM who borrowed an NPC is never called a Guide."""

    GM = "gm", "GM"
    GUIDE = "guide", "Guide"
    STAFF = "staff", "Staff"


class MuteScope(models.TextChoices):
    """What a mute filters out of the muter's feed (#1278): in-character, out-of-character, or
    both."""

    IC = "ic", "IC"
    OOC = "ooc", "OOC"
    BOTH = "both", "Both"
