"""
Characters

Characters are (by default) Objects setup to be puppeted by Accounts.
They are what you "see" in game. The Character class in this module
is setup to be the "default" character type created by the default
creation commands.

"""

import contextlib
import logging
import uuid

from django.core.exceptions import ObjectDoesNotExist
from django.utils import timezone
from django.utils.functional import cached_property
from evennia.objects.objects import DefaultCharacter

from commands.utils import commands_frame
from core.wire_options import LifecycleEvent, TextFrameOption, TextFrameType
from evennia_extensions.cached_property import PoppedCachedProperty
from flows.constants import EventName
from flows.emit import emit_event
from flows.events.payloads import AttackLandedPayload, MovedPayload, MovePreDepartPayload
from flows.object_states.character_state import CharacterState
from flows.service_functions.perception_registry import resolve_broadcast_exclusions
from flows.service_functions.serializers import build_room_state_payload
from flows.types import RoomStateSendResult
from typeclasses.mixins import ObjectParent
from world.magic.services.resonance_environment import (
    clear_resonance_alignment,
    refresh_resonance_alignment,
)
from world.roster.models import RosterEntry

logger = logging.getLogger(__name__)
_DREAMSPACE_UNAVAILABLE = "dreamspace_unavailable"
# Move kwargs read by the announce hooks (#5534). ``move_to`` sets QUIET_MOVE_KWARG for a
# quiet move; a caller that sends its own named arrival line (portal travel) passes
# ARRIVAL_ANNOUNCED_KWARG.
QUIET_MOVE_KWARG = "quiet_move"
# Set on the move of a carried body: the carrier's arrival settles the vows of both.
WITH_CARRIER_KWARG = "with_carrier"
ARRIVAL_ANNOUNCED_KWARG = "arrival_announced"
_STATE_UNAVAILABLE = "state_unavailable"
# Process epoch distinguishes revision counters after a server restart.
ROOM_STATE_EPOCH = uuid.uuid4().hex


def _session_is_bound(character: "Character", session) -> bool:
    """Return whether a session still targets this character."""
    return session.puppet is character and session in character.sessions.all()


def _room_state_payload(character: "Character", room, build_payload, leaving=None) -> dict:
    """Resolve viewer-relative state and build its payload, without whoever is ``leaving``."""
    from world.dreams.services import dreamspace_for
    from world.vitals.services import perceives_dreamside

    try:
        sheet = character.sheet_data
    except ObjectDoesNotExist:
        sheet = None
    if perceives_dreamside(sheet):
        room = dreamspace_for(sheet)
        if room is None:
            raise LookupError(_DREAMSPACE_UNAVAILABLE)
    try:
        return build_payload(character.scene_state, room.scene_state, leaving=leaving)
    except (AttributeError, TypeError, ValueError, ObjectDoesNotExist) as exc:
        raise LookupError(_STATE_UNAVAILABLE) from exc


def _room_result_ids(payload: dict) -> tuple[str | None, int | None, int | None]:
    """Extract stable room and scene identifiers from a room-state payload."""
    room_payload = payload["room"]
    room_dbref = room_payload.get("dbref") if isinstance(room_payload, dict) else None
    room_id = None
    if isinstance(room_dbref, str) and room_dbref.startswith("#"):
        with contextlib.suppress(ValueError):
            room_id = int(room_dbref[1:])
    scene = payload.get("scene")
    scene_id = scene.get("id") if isinstance(scene, dict) else None
    return (
        room_dbref if isinstance(room_dbref, str) else None,
        room_id,
        scene_id if isinstance(scene_id, int) else None,
    )


class Character(ObjectParent, DefaultCharacter):
    """
    The Character defaults to reimplementing some of base Object's hook methods with the
    following functionality:

    at_basetype_setup - always assigns the DefaultCmdSet to this object type
                    (important!)sets locks so character cannot be picked up
                    and its commands only be called by itself, not anyone else.
                    (to change things, use at_object_creation() instead).
    at_post_move(source_location) - Launches the "look" command after every move.
    at_post_unpuppet(account) -  when Account disconnects from the Character, we
                    store the current location in the prelogout_location Attribute and
                    move it to a None-location so the "unpuppeted" character
                    object does not need to stay on grid. Echoes "Account has
                    disconnected"
                    to the room.
    at_pre_puppet - Just before Account re-connects, retrieves the character's
                    prelogout_location Attribute and move it back on the grid.
    at_post_puppet - Sends a tagged "You become <name>" lifecycle frame on
                    every puppet, a room broadcast tagged "arrive" on the
                    first session only, and the joining session's own look
                    (tagged on_entry) (#3933); Evennia's stock output (an
                    untaggable "You become", a stock look over the Evennia
                    desc attribute, and an untyped room line) is replaced
                    rather than sent first.

    """

    #: Mechanical immunity marker. Characters with this set to True are
    #: inert to combat, targeting, conditions, and other mechanical effects.
    #: GMCharacter and StaffCharacter override this to True.
    is_mechanically_immune: bool = False

    #: True only for GM/Staff "story-runner" characters; gates scene/round admin.
    is_story_runner: bool = False

    state_class = CharacterState

    # The character-scoped OneToOne sidecars (form state, anima, aura, engagement)
    # FK the CharacterSheet (#2608); these forwarders keep the typeclass surface
    # stable for the combat/forms/serializer readers that hold the puppet.

    @property
    def form_state_or_none(self):
        """The CharacterFormState row, or None when unprovisioned/sheet-less."""
        sheet = self.character_sheet
        return sheet.form_state_or_none if sheet is not None else None

    @property
    def form_state(self):
        """The CharacterFormState row; raises where a missing row is a hard bug."""
        from world.forms.models import CharacterFormState

        sheet = self.character_sheet
        if sheet is None:
            raise CharacterFormState.DoesNotExist
        return sheet.form_state

    @property
    def anima_or_none(self):
        """The CharacterAnima row, or None."""
        sheet = self.character_sheet
        return sheet.anima_or_none if sheet is not None else None

    @property
    def anima(self):
        from world.magic.models import CharacterAnima

        sheet = self.character_sheet
        if sheet is None:
            raise CharacterAnima.DoesNotExist
        return sheet.anima

    @property
    def aura(self):
        from world.magic.models import CharacterAura

        sheet = self.character_sheet
        if sheet is None:
            raise CharacterAura.DoesNotExist
        return sheet.aura

    @property
    def engagement(self):
        from world.mechanics.engagement import CharacterEngagement

        sheet = self.character_sheet
        if sheet is None:
            raise CharacterEngagement.DoesNotExist
        return sheet.engagement

    # Example typeclass defaults for item_data fallbacks
    # These provide sensible defaults when data objects don't exist
    default_height_inches = 70  # 5'10" default height
    default_weight_pounds = 160  # Default weight
    default_build = "average"  # Default build category

    @cached_property
    def traits(self):
        """
        Handler for character traits with caching and lookups.

        This is a cached property that can be cleared by doing:
        del character.traits

        Returns:
            TraitHandler: Handler for this character's traits
        """
        from world.traits.handlers import TraitHandler

        return TraitHandler(self)

    @cached_property
    def stats(self):
        """
        Handler for primary character statistics.

        Provides access to the 8 primary stats (strength, agility, stamina,
        charm, presence, intellect, wits, willpower) with stat-specific
        methods wrapping the generic traits system.

        This is a cached property that can be cleared by doing:
        del character.stats

        Returns:
            StatHandler: Handler for this character's stats
        """
        from world.traits.stat_handler import StatHandler

        return StatHandler(self)

    @cached_property
    def item_data(self):
        """
        Comprehensive character data interface.

        This is the main data access point for characters, providing:
        - Character sheet data (age, gender, concept, family, etc.)
        - Display data (longname, descriptions)
        - Characteristics (eye_color, height, etc.)
        - Future: Classes data (levels, abilities)
        - Future: Progression data (experience, advancement)

        Replaces the old sheet_data handler - all character data should be
        accessed through item_data for consistency.

        Usage:
            character.item_data.age           # Sheet data
            character.item_data.longname      # Display data
            character.item_data.eye_color     # Characteristics
            character.item_data.quote         # Sheet data

        Returns:
            CharacterItemDataHandler: Comprehensive character data handler
        """
        from evennia_extensions.data_handlers import CharacterItemDataHandler

        return CharacterItemDataHandler(self)

    @cached_property
    def threads(self):
        """Handler for this character's owned magical threads (Spec A §3.7)."""
        from world.magic.handlers import CharacterThreadHandler

        return CharacterThreadHandler(self)

    @cached_property
    def feelings(self):
        """Cached names and reasons of the feelings this character carries (#5614)."""
        from world.magic.handlers import CharacterFeelingHandler

        return CharacterFeelingHandler(self)

    @cached_property
    def resonances(self):
        """Handler for this character's CharacterResonance rows (Spec A §3.7)."""
        from world.magic.handlers import CharacterResonanceHandler

        return CharacterResonanceHandler(self)

    @cached_property
    def combat_pulls(self):
        """Handler for this character's active CombatPull rows (Spec A §3.7)."""
        from world.combat.handlers import CharacterCombatPullHandler

        return CharacterCombatPullHandler(self)

    @cached_property
    def techniques(self):
        """Handler for this character's Techniques + effect Properties.

        Used by the clash-opposition predicate to find which of the
        character's techniques can engage in or assist a given clash.
        """
        from world.magic.handlers import CharacterTechniqueHandler

        return CharacterTechniqueHandler(self)

    @PoppedCachedProperty
    def conditions(self):
        """Handler for this character's active ConditionInstance rows."""
        from world.conditions.handlers import CharacterConditionHandler

        return CharacterConditionHandler(self)

    @cached_property
    def companions(self):
        """Handler for this character's bonded Companion rows (#672)."""
        from world.companions.handlers import CharacterCompanionHandler

        return CharacterCompanionHandler(self)

    @PoppedCachedProperty
    def equipped_items(self):
        """Cached handler for this character's equipped items and their facets (Spec D §3.3)."""
        from world.items.handlers import CharacterEquipmentHandler

        return CharacterEquipmentHandler(self)

    @cached_property
    def carried_items(self):
        """Cached handler for items located on this character (inventory)."""
        from world.items.handlers import CharacterCarriedItemsHandler

        return CharacterCarriedItemsHandler(self)

    @cached_property
    def covenant_roles(self):
        """Cached handler for this character's covenant role assignments (Spec D §3.3)."""
        from world.covenants.handlers import CharacterCovenantRoleHandler

        return CharacterCovenantRoleHandler(self)

    @cached_property
    def weaving_unlocks(self):
        """Cached handler for this character's ThreadWeavingUnlock purchases."""
        from world.magic.handlers import CharacterWeavingUnlockHandler

        return CharacterWeavingUnlockHandler(self)

    @cached_property
    def mantle_clearances(self):
        """Cached handler for this character's recorded mantle-level clearances (Spec D, #512)."""
        from world.items.handlers import CharacterMantleClearanceHandler

        return CharacterMantleClearanceHandler(self)

    @property
    def active_account(self):
        """Return the account currently linked to this character.

        While a story NPC is lent (#4418), the person playing it is the borrower, so
        the ACTIVE loan's borrower answers here, not the tenure holder: a Guide playing
        a lent NPC never inherits its owner's GM standing, and consent asks, page
        blocks and presence follow the borrower. The loan is read from the holder's
        ``PlayerData.cached_npc_loans`` (no query once warm), and only for an
        NPC-shelf entry. Every loan change clears that cache: a save through
        ``NPCLoan.related_cache_fields``, and the activation, a raw UPDATE, through
        ``npc_lending._clear_loan_caches``. So ending a loan flips this back at once.

        Returns:
            Account | None: The controlling account, if any.
        """
        from world.roster.models.choices import RosterType

        try:
            entry = self.sheet_data.roster_entry
        except ObjectDoesNotExist:
            return None
        tenure = entry.current_tenure
        if not tenure or not tenure.player_data:
            return None
        player_data = tenure.player_data
        if entry.roster.roster_type == RosterType.NPC:
            for loan in player_data.cached_npc_loans:
                if loan.roster_entry_id == entry.pk:
                    return loan.borrower
        return player_data.account

    def active_covenant_ids(self) -> frozenset[int]:
        """Return the frozenset of covenant PKs where this character is currently active.

        Delegates to the covenant-roles handler; returns empty frozenset if no sheet.
        """
        sheet = self.character_sheet
        if sheet is None:
            return frozenset()
        return self.covenant_roles.active_covenant_ids()

    def shares_covenant_with(self, other: "Character") -> bool:
        """True if self and other share at least one currently-active covenant.

        Used by the reactive-filter ``shares_covenant`` op.
        """
        mine = self.active_covenant_ids()
        if not mine:
            return False
        return bool(mine & other.active_covenant_ids())

    def has_property(self, name: str) -> bool:
        """True if this character currently carries the named Property.

        Reads through the one shared property reader
        (``world.mechanics.property_reader``): a stored ``ObjectProperty``, a tag on the
        persona this character presents as, or an active condition that grants it. A name
        no Property row has is carried by nobody. Used by the reactive-filter
        ``has_property`` op.
        """
        from world.mechanics.models import Property
        from world.mechanics.property_reader import read_property

        try:
            prop = Property.objects.get_by_natural_key(name)
        except Property.DoesNotExist:
            return False
        return read_property(self, prop).value > 0

    def has_capability(self, name: str) -> bool:
        """True if this character's effective value for the named Capability is > 0.

        The capability-typed sibling of ``has_property`` for reactive-trigger
        effect negation (e.g. "flying" modeled as an intrinsic Capability
        rather than a runtime Property). Used by the reactive-filter
        ``has_capability`` op.
        """
        from world.conditions.models import CapabilityType
        from world.conditions.services import get_effective_capability_value

        sheet = self.character_sheet
        if sheet is None:
            return False
        try:
            capability = CapabilityType.objects.get(name=name)
        except CapabilityType.DoesNotExist:
            return False
        return get_effective_capability_value(sheet, capability) > 0

    def has_resonance_at_least(self, spec: dict) -> bool:
        """True if this character's lifetime-earned value for a Resonance meets a minimum.

        ``spec = {"resonance": <name>, "minimum": <int>}``. Used by the reactive-filter
        ``has_resonance_at_least`` op (#2471 v2).
        """
        from world.magic.models import Resonance

        resonance = Resonance.objects.filter(name=spec["resonance"]).first()
        if resonance is None:
            return False
        return self.resonances.lifetime(resonance) >= spec["minimum"]

    def has_public_distinction(self, slug: str) -> bool:
        """True if this character holds the named Distinction and it isn't secret-relocated.

        A distinction relocated into a Secret (#1334) must never leak through a reactive
        filter. Used by the reactive-filter ``has_public_distinction`` op (#2471 v2).
        """
        sheet = self.character_sheet
        if sheet is None:
            return False
        return sheet.distinctions.filter(distinction__slug=slug, secret__isnull=True).exists()

    def fame_tier_at_least(self, spec: dict) -> bool:
        """True if this character's active persona's perceived fame tier meets a minimum.

        ``spec = {"min_tier": <FameTier value>, "perceiving_society": <name or None>}``.
        ``perceiving_society`` applies that society's ``fame_perception_offset`` before
        comparing (insular societies perceive less fame). Used by the reactive-filter
        ``fame_tier_at_least`` op (#2471 v2).
        """
        from world.scenes.models import Persona
        from world.scenes.services import active_persona_for_sheet
        from world.societies.constants import FAME_TIER_ORDER

        sheet = self.character_sheet
        if sheet is None:
            return False
        try:
            persona = active_persona_for_sheet(sheet)
        except Persona.DoesNotExist:
            return False
        offset = 0
        society_name = spec.get("perceiving_society")
        if society_name:
            from world.societies.models import Society

            society = Society.objects.filter(name=society_name).first()
            if society is not None:
                offset = society.fame_perception_offset or 0
        perceived_index = max(0, FAME_TIER_ORDER.index(persona.fame_tier) + offset)
        return perceived_index >= FAME_TIER_ORDER.index(spec["min_tier"])

    def has_legend_deeds(self, value=None) -> bool:
        """True if the active persona has common-knowledge, non-secret deeds (#2523).

        Backs the reactive-filter ``has_legend_deeds`` op. Used by the
        LEGEND_DEED AmbientEmoteCondition to gate legend-murmur lines.
        ``value`` is unused (the op is a presence check) but accepted to
        match the method-dispatch contract (see ``fame_tier_at_least``).
        """
        del value  # placate ARG001 — presence check takes no parameter
        from world.scenes.models import Persona
        from world.scenes.services import active_persona_for_sheet

        sheet = self.character_sheet
        if sheet is None:
            return False
        try:
            persona = active_persona_for_sheet(sheet)
        except Persona.DoesNotExist:
            return False
        if persona is None or not persona.is_established_or_primary:
            return False
        return persona.legend_murmur.has_murmurable_deeds

    def at_object_delete(self) -> bool:
        """Before the character goes, take away its natural weapons (#4898).

        The sheet and its gifts cascade away with the character while its items survive
        held by nobody; a natural weapon left that way could never be picked up and
        would keep its gift from being deleted.
        """
        if not super().at_object_delete():
            return False
        from world.items.services.natural_weapons import (
            deprovision_all_natural_weapons,
        )

        try:
            sheet = self.sheet_data
        except ObjectDoesNotExist:
            return True
        deprovision_all_natural_weapons(sheet)
        return True

    def at_pre_puppet(self, account, session=None, **kwargs):
        """Give a character with nowhere to be a home before Evennia restores them (#3818).

        Evennia's hook moves a location-less character to ``prelogout_location``
        or ``home`` and, when both are empty, leaves them nowhere with a one-line
        notice to the account. On the web that is a screen that waits forever:
        readiness is a ``room_state`` frame, and ``send_room_state`` has nothing
        to send without a location. So when neither is set, ``home`` becomes the
        canonical fallback room — resolved by fixture identity, so the staff
        rename to "City Center" is honoured — and Evennia's own restore does the
        move. Logged, because it means a character was minted without a home.
        A fallback that was never seeded degrades to Evennia's notice.
        """
        has_prelogout = self.db.prelogout_location is not None
        if self.location is None and not has_prelogout and self.home is None:
            from world.character_creation.services import resolve_fallback_starting_room

            fallback = resolve_fallback_starting_room()
            if fallback is not None:
                logger.warning(
                    "Character %s (#%s) had no location, no prelogout location and no "
                    "home; landing them in the fallback starting room %r.",
                    self.key,
                    self.pk,
                    fallback.key,
                )
                self.home = fallback
        prelogout = self.db.prelogout_location
        try:
            super().at_pre_puppet(account, session=session, **kwargs)
        except AttributeError:
            # #5314: Evennia's restore once set a truthy location and read None back.
            # The cause is unknown; this records what the restore had to work with.
            logger.exception(
                "Character %s (#%s) could not be restored on entry: prelogout %r (pk %s), "
                "home %r (pk %s), location now %r.",
                self.key,
                self.pk,
                prelogout,
                prelogout.pk if prelogout is not None else None,
                self.home,
                self.home.pk if self.home is not None else None,
                self.location,
            )
            raise

    def _entry_error(self, session, code: str) -> None:
        """Tell the joining client why entry did not become ready."""
        if session is None:
            return
        messages = {
            "no_location": "Your location could not be confirmed.",
            "dreamspace_unavailable": "Your surroundings could not be loaded.",
            "state_unavailable": "Your surroundings could not be loaded.",
            "session_rebound": "This connection changed before entry completed.",
            "not_authenticated": "This connection is no longer authenticated.",
            "serialization_failed": "Your surroundings could not be loaded.",
        }
        session.msg(
            command_error={
                "error": messages.get(code, "Entry could not be completed."),
                "command": "puppet",
                "code": code,
                # Whose entry failed, as on ``room_state`` (#5759).
                "character_name": self.key,
            }
        )

    def _run_entry_step(self, name: str, callback, session) -> None:
        """Run one non-essential entry step without stranding the session."""
        try:
            callback()
        except (AttributeError, ObjectDoesNotExist, RuntimeError, TypeError, ValueError):
            logger.exception("Character %s entry step %s failed", self, name)
            self._entry_error(session, "entry_step_failed")

    def _entry_session(self, sessions, kwargs):
        """Resolve the session that initiated this puppet hook.

        Evennia invokes ``at_post_puppet`` without the session argument. The
        account override records the initiating session briefly on ``ndb``;
        direct hook calls retain the single-session/legacy fallback for tests
        and typeclass callers that have no initiating-session context.
        """
        candidate = kwargs.get("session")
        if candidate is None:
            try:
                candidate = self.ndb.puppet_entry_session
            except AttributeError:
                candidate = None
        if candidate is not None and any(candidate is session for session in sessions):
            return candidate
        if len(sessions) == 1:
            return sessions[0]
        # There is no reliable answer for a direct, context-free invocation;
        # preserve the historical behaviour while real puppet calls use the
        # marker above.
        return sessions[-1] if sessions else None

    def at_post_puppet(self, **kwargs):
        """Handle actions after a session puppets this character.

        The room snapshot is the entry readiness signal, so it is attempted
        first and any refusal is sent to the initiating session. All other
        entry work is best effort: a story catch-up, command serialization, or
        room announcement failure must not prevent the snapshot or strand the
        newly puppeted session.
        """
        sessions = list(self.sessions.all())
        joining = self._entry_session(sessions, kwargs)
        self._end_scene_left_by_others(sessions)
        self._send_entry_room_state(joining)

        self._run_entry_step("become", self._announce_become, joining)

        def update_roster():
            try:
                entry = self.sheet_data.roster_entry
            except (RosterEntry.DoesNotExist, ObjectDoesNotExist):
                entry = None
            if entry:
                entry.last_puppeted = timezone.now()
                entry.save(update_fields=["last_puppeted"])
                from world.roster.services.activity import mark_character_active

                mark_character_active(self.sheet_data)

        self._run_entry_step("roster", update_roster, joining)

        def send_commands():
            frame = commands_frame(self)
            for session in sessions:
                session.msg(commands=frame)

        self._run_entry_step("commands", send_commands, joining)

        if len(sessions) <= 1:
            self._run_first_session_entry(joining)

        def send_entry_look():
            previous = joining.ndb.text_frame_options if joining is not None else None
            if joining is not None:
                joining.ndb.text_frame_options = {
                    **(previous or {}),
                    TextFrameOption.ON_ENTRY.value: True,
                }
            try:
                self.execute_cmd("look", session=joining)
            finally:
                if joining is not None:
                    joining.ndb.text_frame_options = previous

        self._run_entry_step("look", send_entry_look, joining)

    def _end_scene_left_by_others(self, sessions: list) -> None:
        """A private scene everybody has left does not take in a stranger who enters the game.

        Before the snapshot, which shows the room's scene. Another window of somebody who is
        already there is no arrival.
        """
        if self.location is None or len(sessions) > 1:
            return
        from world.player_submissions.services import run_safely
        from world.scenes.round_services import end_scene_left_to_a_stranger

        run_safely("end_scene_left", lambda: end_scene_left_to_a_stranger(self.location, self))

    def _send_entry_room_state(self, joining) -> None:
        """Send the required room snapshot and report a refusal to the joining session."""
        try:
            result = self.send_room_state(session=joining)
        except (AttributeError, ObjectDoesNotExist, RuntimeError, TypeError, ValueError):
            logger.exception("Character %s entry room-state send failed", self)
            result = RoomStateSendResult(sent=False, code="serialization_failed")
        if isinstance(result, RoomStateSendResult) and not result.sent:
            self._entry_error(joining, result.code or "state_unavailable")

    def _run_first_session_entry(self, joining) -> None:
        """Run best-effort work that applies only to the first session."""
        self._run_entry_step("arrival", self._announce_arrival, joining)
        self._run_entry_step("room_state_for_others", self._refresh_room_for_others, joining)
        # Logging out clears the tier condition, so logging back in lays it again. The same
        # call reconciles the place conditions, which keep their stage across a relog (#3771).
        self._run_entry_step("alignment", self._reconcile_alignment, joining)

        from world.stories.services.login import catch_up_character_stories

        self._run_entry_step("story_catchup", lambda: catch_up_character_stories(self), joining)

        from world.scenes.friend_services import notify_friends_of_status

        self._run_entry_step(
            "friends", lambda: notify_friends_of_status(self, online=True), joining
        )
        self._run_entry_step("mission_pause", self._settle_mission_pause, joining)
        self._run_entry_step("fight_pause", self._settle_fight_pauses, joining)

    def _settle_mission_pause(self) -> None:
        """A mission paused by someone being away resumes once this return makes the party whole."""
        from world.missions.services.play import settle_mission_pause

        sheet = self.character_sheet
        if sheet is not None:
            settle_mission_pause(sheet)

    def _settle_fight_pauses(self) -> None:
        """A fight or battle that waited for this character goes on (#5770)."""
        from world.battles.services import settle_battle_pause
        from world.combat.services.encounter.pause import settle_fight_pause

        sheet = self.character_sheet
        if sheet is not None:
            settle_fight_pause(sheet)
            settle_battle_pause(sheet)

    def _reconcile_alignment(self) -> None:
        """Apply the presence-tied tier condition for the place she logs in to (#3771)."""
        with contextlib.suppress(RosterEntry.DoesNotExist, ObjectDoesNotExist):
            refresh_resonance_alignment(character_sheet=self.sheet_data)

    def _announce_become(self) -> None:
        """The per-window ``You become`` line, tagged ``lifecycle`` (#3933).

        ``DefaultCharacter.at_post_puppet`` sends this and a stock look over the
        Evennia ``desc`` attribute, neither taggable. This sends the same
        information with metadata, so a structured client can decide what to
        show. Every puppet gets it: the window that just opened has not seen it.
        The look itself is the joining session's own ``look``, tagged
        ``on_entry``.
        """
        self.msg(
            (
                f"You become {self.key}.",
                {"type": TextFrameType.LIFECYCLE.value, "event": LifecycleEvent.BECOME.value},
            )
        )

    def _announce_arrival(self) -> None:
        """The room's came-online broadcast, tagged ``arrive`` (#3933).

        First session only (#3812): a second tab opening is not the character
        entering the game, so this lives inside ``at_post_puppet``'s
        ``first_session`` branch rather than firing on every puppet. Routed
        through the broadcast-exclusion seam (#2997) like every other room
        broadcast, so a dreamside occupant does not hear the waking room.
        """
        if not self.location:
            return
        from world.conditions.services import is_concealed
        from world.stealth.services import announce_unseen_arrival

        if is_concealed(self):
            # Concealment hides who, never that (#5534): a hidden login is announced, nameless.
            announce_unseen_arrival(self.location, arriver=self)
            return
        self.location.msg_contents(
            ("{name} has entered the game.", {"type": TextFrameType.ARRIVE.value}),
            exclude=[self, *resolve_broadcast_exclusions(self.location)],
            from_obj=self,
            mapping={"name": self},
        )

    def _refresh_room_for_others(self, room=None) -> None:
        """Push the room's occupants a fresh ``room_state`` when this character comes or goes.

        Coming online: Evennia moves a returning player back into the room before it
        attaches their session, so the room state pushed by that move listed them under
        objects (a character with no session is not yet a character to the serializer).
        This push comes after the session is attached and corrects it.

        Going offline: ``_leave_the_grid`` sets ``location = None``, which fires no
        ``at_object_leave``, so nothing told the room she had gone. ``room`` is the room
        she left; it is pushed after her last session is detached.

        Logged-in players keep everyone's panel true without a page reload.
        """
        room = room if room is not None else self.location
        if room is not None and hasattr(room, "_broadcast_room_state"):
            room._broadcast_room_state(exclude=self)  # noqa: SLF001

    def _stays_when_unplayed(self) -> bool:
        """Whether this character keeps its place when its last session leaves (#4418).

        A story NPC (``is_story_npc``) is meant to stand in its scene unplayed, so a
        disconnect, a loan ending or a take-back leaves it in the room and on the cast
        list. Because it never leaves, ``prelogout_location`` is not written, and
        Evennia's ``at_pre_puppet`` (which only moves a location-less character) does
        not move it on the next puppet. Player characters, and GM and Staff OOC
        characters, still leave the grid.

        Staying also skips the rest of the off-grid cleanup in ``at_post_unpuppet``,
        on purpose: the encounter, battle and mission pause-on-disconnect protects
        PCs (AFK never kills a PC), so a story NPC whose player disconnects pauses
        nothing. Its room's scene is still checked for emptiness: an unplayed story
        NPC never holds a scene open (``maybe_finish_empty_scene``), so the last
        player leaving, even one who was playing a story NPC, finishes it.
        """
        from world.roster.services.activity import is_story_npc

        sheet = self.character_sheet
        return sheet is not None and is_story_npc(sheet)

    def _leave_the_grid(self, *, reason: str = "") -> None:
        """Take the character off the grid when its last session leaves (#4336).

        Evennia's ``DefaultCharacter.at_post_unpuppet`` step, kept: the room hears
        the character go, ``prelogout_location`` remembers where it was (Evennia's
        ``at_pre_puppet`` puts it back there on the next login), and its location
        empties so nobody is left standing in a room with no player behind them.

        The line goes first, as Evennia's did, because naming the character for
        each listener reads its room. It runs through ``run_safely``: a failure
        there is reported, never allowed to leave the character on the grid or
        skip the rest of ``at_post_unpuppet``, which also runs for every account
        on a reload (#3195).
        """
        from world.player_submissions.services import run_safely

        location = self.location
        if location is None:
            return
        run_safely(
            "logout_line",
            lambda: self._announce_departure(location, reason=reason),
        )
        self.db.prelogout_location = location
        self.location = None
        # #5018: what she conjured lasts only while she is there.
        self._clear_conjured_substance(keep_room=None)

    def _clear_conjured_substance(self, *, keep_room) -> None:
        """Delete her conjured substance rows and Primum sightings outside ``keep_room``.

        What she conjured (#5018) and what she sensed (#5125) last only while she stays.
        """
        from world.magic.services.primum_perception import clear_sightings
        from world.magic.services.substance import clear_caster_substance

        sheet = self.character_sheet
        if sheet is not None:
            clear_caster_substance(sheet, keep_room=keep_room)
            clear_sightings(sheet, keep_room=keep_room)

    def _announce_departure(self, location, *, reason: str) -> None:
        """The room's went-offline line, the logout twin of ``_announce_arrival``.

        Evennia's line was untyped, so the web client filed it as a system note,
        and it went to every occupant, dreamside included. This one is typed
        ``move``, the kind every departure carries, and goes through the
        broadcast-exclusion seam (#2997). A sneaking character leaves without a
        word, as it does walking out (#3288: departures are silent). The name is
        each listener's own display name for the character, so a mask shows the
        mask. Any concealment leaves silently, not only sneaking (#5534).
        """
        from world.conditions.services import is_concealed

        if is_concealed(self):
            return
        location.msg_contents(
            ("{name} has left the game{reason}.", {"type": TextFrameType.MOVE.value}),
            exclude=[self, *resolve_broadcast_exclusions(location)],
            from_obj=self,
            mapping={"name": self, "reason": reason},
        )

    def announce_move_from(self, destination, msg=None, mapping=None, **kwargs):
        """Departure broadcast: silent while concealed, or on a quiet move (#3288, #5534).

        Disclosure is one-way: the "RP is never observed unknowingly" guarantee
        protects against unannounced watchers, not unannounced exits, so a hidden
        character slips out with no message of any kind. Any concealing condition
        counts, not only sneaking, so invisibility leaves as namelessly as a sneak.
        A quiet move (``quiet_move``, set by ``move_to``) drops the departure too.
        """
        from world.conditions.services import is_concealed

        # Read before the arrival roll can strip a sneak; ``at_post_move`` takes it.
        self.ndb.unseen_leaving = self._who_cannot_see_me()
        if kwargs.pop(QUIET_MOVE_KWARG, False) or is_concealed(self):
            return
        super().announce_move_from(destination, msg=msg, mapping=mapping, **kwargs)

    def announce_move_to(self, source_location, msg=None, mapping=None, **kwargs):
        """Arrival broadcast: nameless while concealed, never silent (#3288, #5534).

        Every arrival announces, whatever moved the character: a walk, a quiet move,
        staff ``tel/quiet``. The per-room sneak re-roll resolves first. A character
        still concealed afterwards (a passed re-roll, or concealment that is not
        sneaking, such as invisibility) is announced with the nameless line; a failed
        re-roll strips the stance and falls through to the normal, named arrival.

        ``quiet_move`` (set by ``move_to`` for ``quiet=True``) drops only the flavour:
        the named line leaves out where the character came from. ``arrival_announced``
        is passed by a caller that sends its own named arrival line (portal travel),
        and is honoured only while the character
        can be seen; a hidden arrival always gets the nameless line.

        The named line is typed ``arrive`` for the web feed (#3856). Evennia types both
        broadcasts with the ``move_type`` it was moved with (``move``, ``traverse``,
        ``expel``), which reaches the wire as the ``text`` frame's ``type`` option; the
        client shows an arrival as something to act on and a departure as a quiet line,
        so the arrival is retyped here. Nothing else reads ``move_type`` on this path.
        """
        from world.conditions.services import is_concealed
        from world.stealth.constants import SEEN_ON_ARRIVAL_LINE, SLIP_IN_LINE
        from world.stealth.services import (
            announce_unseen_arrival,
            is_sneaking,
            reroll_on_arrival,
        )

        quiet_move = kwargs.pop(QUIET_MOVE_KWARG, False)
        caller_announces = kwargs.pop(ARRIVAL_ANNOUNCED_KWARG, False)
        if source_location is not None and source_location == self.location:
            return  # Put back where she already stood: nobody arrived.
        was_sneaking = is_sneaking(self)
        still_sneaking = reroll_on_arrival(self)
        if self.location is not None and is_concealed(self):
            announce_unseen_arrival(self.location, arriver=self)
            if still_sneaking:
                self.msg(SLIP_IN_LINE)
            return
        if was_sneaking:
            self.msg(SEEN_ON_ARRIVAL_LINE)
        if caller_announces:
            return
        if quiet_move:
            source_location = None
        kwargs["move_type"] = TextFrameType.ARRIVE.value
        super().announce_move_to(source_location, msg=msg, mapping=mapping, **kwargs)

    def send_room_state(
        self,
        session=None,
        room_state=None,
        resync_request_id=None,
        leaving=None,
    ) -> RoomStateSendResult:
        """Send current room state and return the queued snapshot metadata.

        ``leaving`` is an object on its way out of the room, which the list leaves out (#5774).
        """
        if session is not None and not _session_is_bound(self, session):
            return RoomStateSendResult(sent=False, code="session_rebound")
        if not self.has_account:
            return RoomStateSendResult(sent=False, code="not_authenticated")
        if self.location is None:
            return RoomStateSendResult(sent=False, code="no_location")
        room = room_state.obj if room_state is not None else self.location
        try:
            payload = _room_state_payload(self, room, build_room_state_payload, leaving)
        except LookupError as exc:
            return RoomStateSendResult(sent=False, code=str(exc))
        if not payload.get("room"):
            return RoomStateSendResult(sent=False, code="state_unavailable")
        state_sequence = (self.ndb.room_state_sequence or 0) + 1
        self.ndb.room_state_sequence = state_sequence
        state_epoch = ROOM_STATE_EPOCH
        payload["state_epoch"] = state_epoch
        payload["state_sequence"] = state_sequence
        # Whose room this is (#5759): login puts a new socket on the remembered character
        # before the window's own, and the client ignores that other room while it waits. The
        # name is the one ``puppet_changed`` carries, and only this character's sessions read it.
        payload["character_name"] = self.key
        if resync_request_id is not None:
            payload["resync_request_id"] = resync_request_id
        if session is not None and not _session_is_bound(self, session):
            return RoomStateSendResult(sent=False, code="session_rebound")
        self.msg(room_state=((), payload), session=session)
        room_dbref, room_id, scene_id = _room_result_ids(payload)
        return RoomStateSendResult(
            sent=True,
            room_dbref=room_dbref,
            room_id=room_id,
            scene_id=scene_id,
            state_epoch=state_epoch,
            state_sequence=state_sequence,
        )

    def _send_arrival_look(self) -> None:
        """The mover's look at the room they arrived in, through our ``look`` (#4329).

        Bare ``look`` exactly as the ``look`` command runs it (``LookAction`` at the
        room, typed ``look``, or ``error`` on a refusal), so the description,
        exits and contents come from the one renderer. Called directly rather than
        through ``execute_cmd``: a typed line goes to whatever cmdset is on top,
        and inside the line editor (``desc/edit``) or a menu the word "look" would
        land in the buffer. Sent to every window, since each of them moved.
        Skipped for a character nobody is playing. Run through ``run_safely`` like
        the other arrival side effects, so a failing look never skips the room
        state and triggers that follow it.
        """
        if self.location is None or not self.has_account:
            return
        from actions.definitions.perception import LookAction
        from world.player_submissions.services import run_safely

        def look() -> None:
            result = LookAction().run(actor=self, target=self.location)
            if result.message:
                kind = TextFrameType.LOOK if result.success else TextFrameType.ERROR
                self.msg((result.message, {"type": kind.value}))

        run_safely("arrival_look", look, actor=self)

    def at_post_move(self, source_location, move_type="move", **kwargs):
        """Handle actions after moving to a new location.

        Shows the mover the room through our ``look``, then sends updated room
        state to the frontend after movement.
        Reconciles the presence-tied resonance-alignment buff for the new location.
        Emits EventName.MOVED so reactive triggers (e.g. scar-gated presence
        escalation) can respond to character arrival.

        ``DefaultCharacter.at_post_move`` is skipped on purpose (#4329): its only
        work is a stock look over Evennia's ``desc`` Attribute, which nothing of
        ours writes, so every room the builder made arrived as "This is a room."
        with Evennia's own contents list instead of the authored description.
        ``super(DefaultCharacter, self)`` resumes the MRO after
        ``DefaultCharacter``, so it also passes over ``ObjectParent``; that is safe
        only while ``ObjectParent`` defines no ``at_post_move``, which
        ``test_move_look`` pins.
        """
        super(DefaultCharacter, self).at_post_move(source_location, move_type=move_type, **kwargs)
        # Taken now, so a move made while arriving cannot overwrite it. Deleted, not blanked:
        # Evennia keeps an object with any ``ndb`` value when it flushes its cache.
        unseen_by = self.ndb.unseen_leaving or frozenset()
        del self.ndb.unseen_leaving
        carried = None
        self._send_arrival_look()

        # Send room state to frontend
        self.send_room_state()

        # #1765 — relief line when a hot persona crosses into safety (self-only).
        from world.justice.display import safe_transition_line

        relief = safe_transition_line(self, source_location, self.location)
        if relief:
            self.msg(relief)

        # #2378 — at max heat, merely arriving in a public room rolls guard
        # pressure (event-driven; never offline, never in private rooms).
        self._maybe_justice_room_arrival()

        self.settle_into_room()

        # #5018: what she conjured of her gift's substance lasts while she stays.
        self._clear_conjured_substance(keep_room=self.location)

        # Emit MOVED for reactive triggers (e.g. scar-gated presence escalation).
        # Only emit when destination is a real room; no-op if character has no location.
        if self.location is not None:
            payload = MovedPayload(
                character=self,
                origin=source_location,
                destination=self.location,
                exit_used=kwargs.get("exit_used"),
            )
            emit_event(EventName.MOVED, payload, location=self.location)

            # Optional side-effects of arriving — mission ROOM_TRIGGER dispatch (#729),
            # trap detection (#1051), passive clue triggers (#1160). Ambient room
            # reactions (species/resonance/distinction/fame-tier, #2471 — retired #881's
            # fame_reactions.py) dispatch separately via the MOVED Flows/Trigger event
            # emitted just above, not through this hardcoded list.
            # Each is wrapped by run_safely (#1164): a failure never breaks the move, but it
            # is captured as a SystemErrorReport and the player is told — not silently
            # swallowed. The cheap room-bound query in each short-circuits ordinary rooms.
            from world.clues.services import maybe_grant_clue_triggers
            from world.missions.services.trigger_dispatch import (
                maybe_dispatch_on_enter,
            )
            from world.npc_services.guard_services import (
                check_guard_detection,
            )
            from world.player_submissions.services import run_safely
            from world.room_features.trap_services import (
                check_room_traps_on_entry,
            )
            from world.species.services import reconcile_sunlight_exposure

            run_safely(
                "mission_trigger_on_enter",
                lambda: maybe_dispatch_on_enter(self, self.location),
                actor=self,
            )
            run_safely(
                "trap_detection_on_enter",
                lambda: check_room_traps_on_entry(self, self.location),
                actor=self,
            )
            run_safely(
                "clue_trigger_on_enter",
                lambda: maybe_grant_clue_triggers(self, self.location),
                actor=self,
            )
            run_safely(
                "sunlight_exposure_on_enter",
                lambda: reconcile_sunlight_exposure(self, self.location),
                actor=self,
            )

            # A Mage Scar's entry line (#5422): text on her scars, sent by the room lines'
            # delivery code, waiting in the room's memory (``Room.line_cooldowns``).
            from typeclasses.rooms import Room
            from world.narrative.ambient_content import deliver_scar_lines

            if isinstance(self.location, Room):
                room = self.location
                run_safely(
                    "scar_entry_line_on_enter",
                    lambda: deliver_scar_lines(self, room),
                    actor=self,
                )

            # Companions follow their owner (#672 spec, Decision #9).
            def _companion_follow_on_move() -> None:
                for companion in self.companions.active():
                    if companion.objectdb is not None:
                        # A quiet move still announces the companion (#5534): named, or
                        # nameless while it is hidden.
                        companion.objectdb.move_to(self.location, quiet=True)

            run_safely("companion_follow_on_move", _companion_follow_on_move, actor=self)

            # A carried unconscious body comes along (#2852).
            def _carried_body_on_move() -> None:
                from world.vitals.carry_services import carried_body_follow

                nonlocal carried
                carried = carried_body_follow(self)

            run_safely("carried_body_on_move", _carried_body_on_move, actor=self)

            # Guard detection (#2178) — post-arrival stealth check.
            run_safely(
                "guard_detection_on_enter",
                lambda: check_guard_detection(self, self.location),
                actor=self,
            )

            # Doorman announcement (#2989) — deterministic arrival echo, no check.
            from world.npc_services.doorman_services import (
                announce_arrival,
            )

            run_safely(
                "doorman_announce_on_enter",
                lambda: announce_arrival(self, self.location),
                actor=self,
            )

            # Cancel any in-progress servant fetch (#2276) — the servant
            # can't deliver to an empty room.
            from world.npc_services.servant_fetch import (
                cancel_servant_fetch,
            )

            run_safely(
                "cancel_servant_fetch_on_move",
                lambda: cancel_servant_fetch(self),
                actor=self,
            )

        # Last, once the carried body and the companions have arrived.
        if not kwargs.get(WITH_CARRIER_KWARG):
            self._settle_vows(source_location, carried=carried, unseen_by=unseen_by)

    def _who_cannot_see_me(self) -> frozenset[int]:
        """The pks of those in her room who have not seen through what hides her."""
        from world.conditions.services import is_concealed, passes_concealment_check

        if self.location is None or not is_concealed(self):
            return frozenset()
        return frozenset(
            other.pk
            for other in self.location.contents
            if other != self and not passes_concealment_check(other, self)
        )

    def _settle_vows(
        self,
        source_location,
        *,
        carried: "Character | None" = None,
        unseen_by: frozenset[int] = frozenset(),
    ) -> None:
        """Light and dim covenant vows after a change of room. A failure is reported."""
        from world.covenants.services import settle_vows
        from world.player_submissions.services import run_safely

        run_safely(
            "vows_on_move",
            lambda: settle_vows(self, source_location, carried=carried, unseen_by=unseen_by),
            actor=self,
        )

    def settle_into_room(self) -> None:
        """Bring what depends on the room she stands in up to date, after any change of room.

        The one step every arrival shares (#5774): ``at_post_move`` calls it for each
        ``move_to``, and ``place_directly_in`` for a room written directly. It lays the
        room's resonance conditions, gives up a seat in another room, and moves ``home`` out of
        a starting city she has left. A failure in the last two is reported and never undoes
        the move. Covenant vows are settled by the caller, once everyone who travels with her
        has arrived.
        """
        from world.locations.services import leave_starting_city
        from world.player_submissions.services import run_safely
        from world.scenes.place_services import leave_places_elsewhere

        # Some Character-typeclass objects have no sheet.
        with contextlib.suppress(RosterEntry.DoesNotExist, ObjectDoesNotExist):
            refresh_resonance_alignment(character_sheet=self.sheet_data)
        run_safely("leave_places_on_move", lambda: leave_places_elsewhere(self), actor=self)
        run_safely("leave_starting_city", lambda: leave_starting_city(self), actor=self)

    def place_directly_in(self, destination) -> None:
        """Put her in ``destination`` with no walk: waking elsewhere, or going deeper into a
        dream. The location is written directly, so no move hook runs; ``settle_into_room``
        does what every arrival shares, and the people in both rooms and the character are
        sent the list as it is now (#3771, #5774).
        """
        source_location = self.location
        unseen_by = self._who_cannot_see_me()
        self.location = destination
        self.save(update_fields=["db_location"])
        self.settle_into_room()
        self._settle_vows(source_location, unseen_by=unseen_by)
        self._settle_scenes_of(source_location)
        if source_location is not None:
            self._refresh_room_for_others(source_location)
        self._refresh_room_for_others()
        self.send_room_state()

    def _settle_scenes_of(self, source_location) -> None:
        """What a ``Room`` asks about scenes when somebody walks out of one and into another."""
        if source_location == self.location:
            return  # she woke in the room she slept in
        from world.player_submissions.services import run_safely
        from world.scenes.round_services import (
            end_scene_left_to_a_stranger,
            finish_scene_walked_out_of,
        )

        if source_location is not None:
            run_safely(
                "finish_empty_scene",
                lambda: finish_scene_walked_out_of(source_location, self),
                actor=self,
            )
        run_safely(
            "end_scene_left",
            lambda: end_scene_left_to_a_stranger(self.location, self),
            actor=self,
        )

    def _maybe_justice_room_arrival(self):
        """Max-tier guard pressure on public-room arrival (#2378)."""
        from world.justice.constants import GuardTrigger
        from world.justice.pipeline import (
            maybe_guard_encounter,
            public_room_profile,
            resolve_guard_encounter,
        )
        from world.justice.services import area_for_room
        from world.scenes.services import active_persona_for_sheet

        location = self.location
        if public_room_profile(location) is None:
            return
        try:
            sheet = self.sheet_data
        except (RosterEntry.DoesNotExist, ObjectDoesNotExist, AttributeError):
            return
        persona = active_persona_for_sheet(sheet) if sheet else None
        if persona is None:
            return
        encounter = maybe_guard_encounter(
            persona, area_for_room(location), GuardTrigger.ROOM_ARRIVAL
        )
        if encounter is not None:
            resolved = resolve_guard_encounter(encounter)
            self.msg(_guard_encounter_line(resolved))

    def at_attacked(self, attacker, weapon, damage_result, action) -> None:
        """Called by combat after damage calc, before damage apply.

        Emits ATTACK_LANDED and gives listeners a chance to react. Downstream
        damage application fires DAMAGE_PRE_APPLY separately (Task 28).
        """
        if self.location is None:
            return
        payload = AttackLandedPayload(
            attacker=attacker,
            target=self,
            weapon=weapon,
            damage_result=damage_result,
            action=action,
        )
        emit_event(
            EventName.ATTACK_LANDED,
            payload,
            location=self.location,
        )

    def move_to(  # noqa: PLR0913 - mirrors Evennia's move_to signature exactly
        self,
        destination,
        quiet=False,
        emit_to_obj=None,
        use_destination=True,
        to_none=False,
        move_hooks=True,
        move_type="move",
        **kwargs,
    ):
        """Move, letting an authored flow redirect where the move lands (#3416).

        Evennia binds ``destination`` as a local in ``move_to`` before calling
        ``at_pre_move``, so that hook can veto a move but can never change
        where it goes. MOVE_PRE_DEPART is therefore dispatched *here*, while
        the destination is still ours to change: a flow step can
        ``MODIFY_PAYLOAD`` the payload's ``destination`` (the dataclass is
        deliberately unfrozen, unlike ``MovedPayload``) and this honors it.

        That is the whole mechanism behind authored special movement -
        labyrinths, one-way thresholds, doors that lead elsewhere by time of
        day. None of it needs a bespoke model; see #3416.

        ``at_pre_move`` still emits for every *direct* caller, so its contract
        is unchanged. A one-shot ndb flag suppresses the duplicate emission
        that would otherwise fire when ``super().move_to`` calls the hook -
        without it every trigger would run twice per move.

        A follower walks the exit like anybody, flows included, but lands where the
        leader landed (``ndb.led_to``, #6004), so a redirect never splits them up.
        ``ndb.sent_to`` holds the room a move was sent to in place of the one asked
        for, which ``traverse_exit`` counts as an arrival.
        """
        from actions.definitions.following import settle_following_after_move
        from world.player_submissions.services import run_safely
        from world.scenes.follow_services import (
            followers_here,
            followers_who_go_along,
            stop_following,
        )

        led_to, self.ndb.led_to = self.ndb.led_to, None
        sent_to = None
        origin = self.location
        followers = followers_here(self)
        going = followers_who_go_along(self, followers)
        if move_hooks and self.location is not None:
            landing = self._landing_of_move(
                destination, led_to, use_destination=use_destination, move_type=move_type, **kwargs
            )
            if landing is None:
                return False
            destination, sent_to = landing

        if quiet:
            # #5534: a quiet move still announces the arrival, nameless while hidden, and
            # still runs the sneak re-roll. Only the flavour is dropped: the departure
            # line, and where the character came from (``announce_move_to``). Evennia's
            # own ``quiet`` would skip both announce hooks, so it is never passed on.
            kwargs[QUIET_MOVE_KWARG] = True
        self.ndb.suppress_move_pre_depart = True
        try:
            moved = super().move_to(
                destination,
                quiet=False,
                emit_to_obj=emit_to_obj,
                use_destination=use_destination,
                to_none=to_none,
                move_hooks=move_hooks,
                move_type=move_type,
                **kwargs,
            )
        finally:
            self.ndb.suppress_move_pre_depart = False
        self.ndb.sent_to = sent_to
        if moved and self.location != origin:
            if led_to is None:
                stop_following(self)  # a move of their own ends what they follow
            run_safely(
                "following_on_move",
                lambda: settle_following_after_move(
                    self,
                    followers,
                    going,
                    exit_obj=kwargs.get("exit_obj"),
                    landed=destination,
                ),
                actor=self,
            )
        return moved

    def _landing_of_move(self, destination, led_to, *, use_destination, move_type, **kwargs):
        """Where a move lands, and that room again when it is not the one asked for.

        Returns ``None`` when a reactive listener cancelled the move. ``led_to`` is the room
        a follower's leader landed in; it wins over any redirect.
        """
        target = destination
        # Mirror Evennia's own exit resolution so the payload carries the room a flow would
        # expect, not the exit object. Every ObjectDB carries `destination` (the
        # db_destination alias); it is set only on exits and None everywhere else, so this
        # leaves a room untouched.
        if use_destination and target is not None:
            target = target.destination or target
        if target is None:
            return destination, None
        resolved = self._dispatch_move_pre_depart(target, move_type=move_type, **kwargs)
        if resolved is None:
            return None
        resolved = led_to or resolved
        return resolved, resolved if resolved != target else None

    def _dispatch_move_pre_depart(self, destination, move_type="move", **kwargs):
        """Emit MOVE_PRE_DEPART; return the (possibly redirected) destination.

        Returns ``None`` when a reactive listener cancelled the move.
        """
        payload = MovePreDepartPayload(
            character=self,
            origin=self.location,
            destination=destination,
            # move_type is a named parameter here, so it is NOT in kwargs -
            # read it directly rather than kwargs.get (which is always None).
            exit_used=kwargs.get("exit_used") or kwargs.get("exit_obj") or move_type,
        )
        stack = emit_event(EventName.MOVE_PRE_DEPART, payload, location=self.location)
        if stack.was_cancelled():
            return None
        return payload.destination

    def at_pre_move(self, destination, move_type="move", **kwargs):
        """Called just before moving to destination.

        Emits MOVE_PRE_DEPART and returns False if a reactive listener
        cancels the event, allowing conditions/triggers to block movement.

        When reached through ``move_to`` the emission already happened there
        (so the destination could be redirected), and is suppressed here.
        """
        origin = self.location
        result = super().at_pre_move(destination, move_type=move_type, **kwargs)
        if result is False:
            return False  # Evennia-side cancel; skip emission
        # departure-to-no-room: explicit clear so the buff doesn't linger on a
        # character with no location (normal room→room transit is reconciled by
        # at_post_move on the destination side; only this special case needs clearing here).
        if destination is None:
            with contextlib.suppress(RosterEntry.DoesNotExist, ObjectDoesNotExist):
                clear_resonance_alignment(character_sheet=self.sheet_data)
        if origin is None:
            return True  # No location to dispatch from; allow the move.
        if self.ndb.suppress_move_pre_depart:
            return True  # move_to already dispatched this move's MOVE_PRE_DEPART.
        payload = MovePreDepartPayload(
            character=self,
            origin=origin,
            destination=destination,
            exit_used=kwargs.get("exit_used") or kwargs.get("move_type"),
        )
        stack = emit_event(
            EventName.MOVE_PRE_DEPART,
            payload,
            location=origin,
        )
        if stack.was_cancelled():
            return False
        return True

    def at_post_unpuppet(self, account=None, session=None, **kwargs):
        """Handle cleanup after a session stops puppeting this character.

        ``DefaultCharacter.at_post_unpuppet`` is skipped on purpose (#4336): its
        only work is taking the character off the grid when the last session
        leaves, and the line it sends the room is untyped and reaches dreamside
        occupants. ``_leave_the_grid`` does the same step with our line.
        ``super(DefaultCharacter, self)`` resumes the MRO after
        ``DefaultCharacter``, so it also passes over ``ObjectParent``; that is safe
        only while ``ObjectParent`` defines no ``at_post_unpuppet``, which
        ``test_logout_line`` pins.

        Args:
            account: Account associated with the unpuppeting session, if any.
            session: Session that was puppeting this character, if any.
            **kwargs: Arbitrary, optional arguments passed by Evennia; ``reason``
                (" (connection lost)") rides into the room's line.
        """
        origin = self.location
        super(DefaultCharacter, self).at_post_unpuppet(account=account, session=session, **kwargs)
        target = [session] if session else self.sessions.all()
        for sess in target:
            sess.msg(commands=([], {}))

        if self.sessions.all():
            # Another window still has this character (#3812): closing one of
            # two tabs is not going offline, and the character stays on the grid.
            return
        # Nobody is walking any more: a scheduled hop checks this token (#5774). A story NPC
        # keeps its room, and a quick return finds the walk over too.
        self.ndb.active_travel_token = None
        self.ndb.active_travel_task = None
        stays = self._stays_when_unplayed()
        if not stays:
            from world.player_submissions.services import run_safely
            from world.scenes.follow_services import end_following_at_logout

            run_safely("following_at_logout", lambda: end_following_at_logout(self))
            self._leave_the_grid(reason=kwargs.get("reason", ""))
        elif origin is not None:
            # An unplayed story NPC stays in the room but no longer holds its scene
            # open, so its player leaving may have emptied it (#4418).
            from world.scenes.round_services import finish_empty_scene_after_wait

            finish_empty_scene_after_wait(origin, account)

        if origin is not None:
            from world.player_submissions.services import run_safely

            run_safely("room_state_for_others", lambda: self._refresh_room_for_others(origin))

        # Clear presence-tied resonance buff on logout; character is no longer present.
        with contextlib.suppress(RosterEntry.DoesNotExist, ObjectDoesNotExist):
            clear_resonance_alignment(character_sheet=self.sheet_data)

        # Friends watch list (#1727): alert online players who friended this character.
        from world.scenes.friend_services import notify_friends_of_status

        notify_friends_of_status(self, online=False)

        # #1361: _leave_the_grid above took this character off the grid, since
        # that was its last session — the room's scene ends if it stays empty.
        if origin is not None and self.location is None:
            from world.scenes.round_services import finish_empty_scene_after_wait

            finish_empty_scene_after_wait(origin, account)

            # #2356: remove this character from the room's speaker queue.
            from world.scenes.models import Persona
            from world.scenes.services import active_persona_for_sheet
            from world.scenes.speaker_queue_services import (
                remove_persona_from_room_queues,
            )

            if self.character_sheet is not None:
                try:
                    persona = active_persona_for_sheet(self.character_sheet)
                    remove_persona_from_room_queues(origin, persona)
                except Persona.DoesNotExist:
                    pass

            sheet = self.character_sheet
            if sheet is not None:
                from world.battles.services import settle_battle_pause
                from world.combat.services.encounter.pause import settle_fight_pause
                from world.missions.services.play import settle_mission_pause

                settle_fight_pause(sheet, leaving=True)
                settle_battle_pause(sheet, leaving=True)
                settle_mission_pause(sheet, leaving_session=session)


def _guard_encounter_line(encounter) -> str:
    """PLACEHOLDER prose for a resolved guard encounter (#2378)."""
    from world.justice.constants import EncounterOutcome

    if encounter.outcome == EncounterOutcome.CAPTURED:
        return "|rGuards close in — you are taken into custody.|n"
    if encounter.outcome == EncounterOutcome.ESCAPED_SEEN:
        return "|yGuards give chase! You slip away, but you were seen.|n"
    return "|gYou spot the watch first and melt into the crowd.|n"
