"""
Account

The Account represents the game "account" and each login has only one
Account object. An Account is what chats on default channels but has no
other in-game-world existence. Rather the Account puppets Objects (such
as Characters) in order to actually participate in the game world.


Guest

Guest accounts are simple low-level accounts that are created/deleted
on the fly and allows users to test the game without the commitment
of a full registration. Guest accounts are deactivated by default; to
activate them, add the following line to your settings file:

    GUEST_ENABLED = True

You will also need to modify the connection screen to reflect the
possibility to connect with a guest account. The setting file accepts
several more options for customizing the Guest account system.

"""

import contextlib
from functools import partial
from typing import Any

from django.conf import settings
from django.utils.functional import cached_property
import evennia
from evennia.accounts.accounts import DefaultAccount, DefaultGuest
from evennia.typeclasses.attributes import ModelAttributeBackend
from evennia.utils import logger
from evennia.utils.utils import lazy_property, make_iter

from commands.utils import commands_frame
from core.descriptors import ReverseOneToOneOrNone
from core.outgoing import send
from core.wire_options import LifecycleEvent, TextFrameType
from evennia_extensions.account_setup import heal_account_setup
from evennia_extensions.ban_list import REFUSED_LINE, is_banned
from evennia_extensions.nicks import NickHandler

TELNET_BLOCKED_BY_2FA_MESSAGE = (
    "This account refuses telnet sign-in while two-factor authentication is on. "
    "Sign in through the web client."
)


class CharacterList:
    """
    A list wrapper that provides Django manager-like interface for account.characters.

    This is needed because Evennia's object creation code expects account.characters
    to have an add() method, but we want to return a list of available characters.
    """

    def __init__(self, account):
        self.account = account

    def add(self, _character):
        """
        Django manager-style add method.

        In our case, we don't actually maintain a list of characters on the account
        since characters are managed through the roster system. This method is
        mainly called during character creation and we handle the association
        through PlayerData and roster entries.
        """
        # Clear any cached characters to force refresh
        if hasattr(self.account, "_characters_cache"):
            delattr(self.account, "_characters_cache")

    def all(self):
        """Return all available characters as a QuerySet-like interface."""
        return self.account.get_available_characters()

    def __iter__(self):
        """Allow iteration over characters."""
        return iter(self.account.get_available_characters())

    def __len__(self):
        """Return count of available characters."""
        return len(self.account.get_available_characters())

    def __contains__(self, character):
        """Check if character is in available characters."""
        return character in self.account.get_available_characters()

    def __eq__(self, other):
        """Allow comparison with lists and other CharacterList objects."""
        if isinstance(other, CharacterList):
            return (
                self.account.get_available_characters() == other.account.get_available_characters()
            )
        if isinstance(other, list):
            return self.account.get_available_characters() == other
        return False

    __hash__ = None


class Account(DefaultAccount):
    """
    ArxII Account implementation that uses PlayerData model instead of attributes.

    This Account represents one real player who can control multiple characters
    simultaneously through different sessions, and whose sessions share a
    character: two windows on the same character are two views of one object,
    and it does not matter which one the player types in (``MULTISESSION_MODE
    = 3``, #3812).

    Key differences from ArxI:
    - One account per real player (not per character)
    - Multisession support - sessions may puppet different characters, or the same one
    - All data stored in PlayerData model (no self.db usage of our own; Evennia's
      ``_last_puppet`` attribute is read at login as a fallback)
    - Player anonymity maintained across characters
    """

    @classmethod
    def is_banned(cls, **kwargs) -> bool:
        """Evennia asks here before it makes an account on telnet; the one ban check answers."""
        return is_banned(kwargs.get("username", ""), kwargs.get("ip", ""))

    @classmethod
    def authenticate(cls, username, password, ip="", **kwargs):
        """Telnet password sign-in, with the opt-in 2FA block (#3591, ADR-0266).

        2FA is opt-in and never required, and enrolling changes nothing here on
        its own. Only when the player has ALSO switched on
        ``PlayerData.block_telnet_login_with_2fa`` does a correct password get
        refused, because telnet cannot ask for a second factor. The refusal
        happens after the parent has matched the password, so a wrong password
        gets the same answer as today and the switch is never an oracle. The
        React client signs in through allauth headless and the game socket
        authenticates by Django session; neither passes through this method.

        ``account.player_data`` (below) get-or-creates the row for any typeclassed
        ``Account``, so it is never ``None`` here; the guard below only matters if
        ``account`` is a bare ``AccountDB`` without the typeclass property.
        """
        from allauth.mfa.utils import is_mfa_enabled

        if cls.is_banned(username=username, ip=ip):
            # Evennia would count this as a failed password, and after a few of those it turns
            # the address away for five minutes, which ``unban`` could not lift (#5679).
            logger.log_sec(f"Sign-in refused (banned): {username} (IP: {ip}).")
            return None, [REFUSED_LINE]
        account, errors = super().authenticate(username, password, ip=ip, **kwargs)
        if account is None:
            return account, errors
        player_data = account.player_data if isinstance(account, Account) else None
        blocked = player_data is not None and player_data.block_telnet_login_with_2fa
        if blocked and is_mfa_enabled(account):
            session = kwargs.get("session")
            if session:
                account.at_failed_login(session)
            return None, [TELNET_BLOCKED_BY_2FA_MESSAGE]
        return account, errors

    def msg(self, *args: Any, **kwargs: Any) -> None:
        """Send a message to the account's sessions, on commit inside ``sent_on_commit``."""
        send(partial(super().msg, *args, **kwargs))

    @lazy_property
    def nicks(self) -> NickHandler:
        """Evennia's nicks, held to our limits (#5699)."""
        return NickHandler(self, ModelAttributeBackend)

    @property
    def player_data(self):
        """Get or create the PlayerData associated with this account."""
        from evennia_extensions.models import PlayerData

        # Use get_or_create to handle both existing and new accounts
        player_data, _ = PlayerData.objects.get_or_create(account=self)
        if not player_data.display_name:
            # Sign-up makes the row before anything reads it here, with no name.
            player_data.display_name = self.username[:100]
            player_data.save()
        return player_data

    # Reverse-OneToOne safe accessor (#2386): the GMProfile row, or None for
    # non-GM accounts. Use ``account.gm_profile`` directly where a missing
    # profile is a hard bug; callers holding ``request.user`` must still guard
    # ``is_authenticated`` — AnonymousUser has no typeclass properties at all.
    gm_profile_or_none = ReverseOneToOneOrNone("gm_profile")

    @cached_property
    def characters(self):
        """Return characters actively played by this account."""
        return CharacterList(self)

    @cached_property
    def played_character_sheet_ids(self) -> frozenset[int]:
        """Set of CharacterSheet pks for every character this account currently plays.

        Cached on the AccountDB instance — Evennia's identity map shares
        the same Account object across requests in a process, so this set
        survives the request boundary. Used by ViewSets and permission
        classes that need to scope querysets to "characters the user
        plays" without re-running the RosterEntry join on every request.

        CharacterSheet shares its pk with its underlying ObjectDB
        (``primary_key=True`` on the OneToOneField), so these values also
        serve as character ObjectDB pks for callers that need either.

        Invalidation: any ``RosterTenure`` save (create, ``end_date``
        change, etc.) clears this cache automatically via
        ``RosterTenure.related_cache_fields`` → ``clear_cached_properties``.
        """
        from world.roster.models import RosterEntry

        return frozenset(RosterEntry.objects.for_account(self).character_ids())

    @cached_property
    def cached_roster_entries(self) -> list:
        """RosterEntries this account holds a current tenure on (#3597).

        Cached on the Account instance (identity-mapped, so it outlives the
        request). Cleared by any ``RosterTenure`` save through
        ``RosterTenure.related_cache_fields``. The web helpers
        ``world.scenes.interaction_permissions.get_account_roster_entries`` /
        ``get_account_personas`` read this and ``cached_persona_ids``.

        #4418: NPC loans join here, so persona ownership for posting and consent
        follows who plays the NPC (the ``npc_lending.playable_entries`` rule, read
        in one query by ``RosterEntry.objects.playable_by``). ``NPCLoan`` saves
        clear it through ``NPCLoan.related_cache_fields``.
        """
        from world.roster.models import RosterEntry

        # ``roster`` and the sheet's vitals ride along: "can this account act as her"
        # (``get_available_roster_entries``) reads both for every entry.
        return list(
            RosterEntry.objects.playable_by(self).select_related(
                "roster", "character_sheet__vitals"
            )
        )

    @cached_property
    def cached_selected_entry(self):
        """The durable character selection (#3412): the ``RosterEntry`` this account has
        taken up, with its sheet and character loaded, or None.

        One query per account per process, like ``cached_roster_entries``; every web read
        that asks "who am I acting as" with no tab header (``selected_character``, which
        ``ActingPersonaMixin.acting_persona`` falls back to) reads this. Cleared by any
        ``PlayerData`` save (``PlayerData.related_cache_fields``), which is how
        ``set_selected_entry`` invalidates it, and by tenure saves.
        """
        from evennia_extensions.models import PlayerData

        player_data = (
            PlayerData.objects.filter(account=self)
            .select_related("selected_entry__character_sheet__character")
            .first()
        )
        return player_data.selected_entry if player_data is not None else None

    @cached_property
    def cached_blocks(self) -> list:
        """Every ``Block`` this account made or is named in, ended ones included.

        Read on every live line and room list, so it is one query per account per process.
        A new or deleted row clears it (``Block.related_cache_fields``); a lift or a widening
        changes the shared row in place, so check ``is_active`` when reading.
        """
        from django.db.models import Q

        from world.scenes.models import Block

        return list(Block.objects.filter(Q(owner_id=self.pk) | Q(blocked_player_id=self.pk)))

    @cached_property
    def cached_persona_ids(self) -> list[int]:
        """Every persona id, of any ``PersonaType``, on a sheet this account plays.

        Interaction visibility and event hosting have to recognise a mask or
        established persona as the viewer's own. Cleared by
        tenure saves and by ``Persona`` save/delete
        (``Persona.related_cache_fields``).
        """
        from world.scenes.models import Persona

        sheet_ids = [entry.character_sheet_id for entry in self.cached_roster_entries]
        if not sheet_ids:
            return []
        return list(
            Persona.objects.filter(character_sheet_id__in=sheet_ids)
            .order_by("pk")
            .values_list("id", flat=True)
        )

    @cached_property
    def cached_codex_knowledge(self) -> dict:
        """``roster_entry_id -> entry_id -> CharacterKnowledge`` for the account's
        current roster entries (#3597).

        One query, then free for the process. Cleared by tenure saves and by
        ``CharacterCodexKnowledge`` save/delete
        (``CharacterCodexKnowledge.related_cache_fields``). ``character_name`` is
        the name at compute time; a rename is not a knowledge write and shows on
        the next tenure change.
        """
        from world.codex.models import CharacterCodexKnowledge
        from world.codex.types import CharacterKnowledge

        entries = self.cached_roster_entries
        if not entries:
            return {}
        knowledge: dict[int, dict[int, CharacterKnowledge]] = {}
        rows = CharacterCodexKnowledge.objects.filter(roster_entry__in=entries).select_related(
            "roster_entry__character_sheet__character"
        )
        for row in rows:
            knowledge.setdefault(row.roster_entry_id, {})[row.entry_id] = CharacterKnowledge(
                roster_entry_id=row.roster_entry_id,
                character_name=row.roster_entry.character_sheet.character.name,
                status=row.status,
                learning_progress=row.learning_progress,
            )
        return knowledge

    def clear_cached_properties(self) -> None:
        """Drop every ``@cached_property`` entry from the instance ``__dict__``.

        Called by ``RelatedCacheClearingMixin.clear_related_caches`` on
        related models (e.g. ``RosterTenure``) so account-level caches stay
        in sync with persona/tenure mutations. Delegates to the shared
        generic implementation — no hand-kept name list to forget entries in.
        """
        from evennia_extensions.mixins import clear_django_cached_properties

        clear_django_cached_properties(self)

    def get_available_characters(self):
        """Returns characters this player can currently control."""
        return self.player_data.get_available_characters()

    def get_available_roster_entries(self):
        """Roster entries this account can currently control (active roster, not retired).

        Filters ``cached_roster_entries`` (#3597) rather than going through
        ``player_data.get_available_roster_entries()``: ``player_data`` is a plain
        property that ``get_or_create``s on every access, so routing through it would
        cost one query per call even with the tenure cache warm. Zero queries after
        the first per process; ``is_available_roster_entry`` is evaluated per call
        against the live, identity-mapped rows (a roster/retirement change on one of
        them is reflected immediately, with no separate cache to invalidate).
        """
        from evennia_extensions.models import is_available_roster_entry

        return [entry for entry in self.cached_roster_entries if is_available_roster_entry(entry)]

    def get_seance_manifestable_characters(self):
        """Retired characters this account can manifest via an accepted, open seance (#2393)."""
        return self.player_data.get_seance_manifestable_characters()

    def get_puppeted_characters(self):
        """Returns list of characters currently being puppeted by any session."""
        return [session.puppet for session in self.sessions.all() if session.puppet]

    def get_available_sessions(self):
        """Returns sessions not currently puppeting any character."""
        return [session for session in self.sessions.all() if not session.puppet]

    def can_puppet_character(self, character):
        """Check if this account can puppet the given character.

        Sessions share a character (#3812): another of this account's sessions
        already puppeting it is the phone-and-laptop case, not a refusal. Only
        the retired gate and availability say no.
        """
        # #2287 — a retired (released) dead character can never be puppeted
        # again. Checked before availability for the specific, gentler message.
        from django.core.exceptions import ObjectDoesNotExist

        from world.vitals.services import is_retired

        try:
            sheet = character.sheet_data
        except (AttributeError, ObjectDoesNotExist):
            sheet = None
        if is_retired(sheet):
            return False, "That character has been laid to rest."

        # Must be one of their available characters
        if character not in self.get_available_characters():
            return False, "You don't have access to that character."

        return True, ""

    def can_puppet_for_seance(self, character):
        """Narrow bypass of the retired-login gate for an accepted seance offer (#2393).

        True only when the character is retired, THIS account is their own
        controlling account (resolved via ``account_for_sheet``'s current-tenure
        walk — ``tenure.end_date IS NULL`` — not "currently available"; retiring
        a character does not end their tenure, so this still resolves correctly
        for a retired honoree, unlike ``get_available_characters()``, which
        additionally filters out anything ``is_retired``), and an ACCEPTED
        SeanceManifestationOffer exists for them whose ceremony is still OPEN.
        Deliberately separate from can_puppet_character — the general login
        gate never learns about seances.
        """
        from django.core.exceptions import ObjectDoesNotExist

        from world.ceremonies.constants import CeremonyStatus, SeanceOfferStatus
        from world.ceremonies.models import SeanceManifestationOffer
        from world.magic.services.gain import account_for_sheet
        from world.vitals.services import is_retired

        try:
            sheet = character.sheet_data
        except (AttributeError, ObjectDoesNotExist):
            return False, "That character has no sheet."
        if not is_retired(sheet):
            return False, "That character isn't retired."
        if account_for_sheet(sheet) != self:
            return False, "That isn't your character."
        has_offer = SeanceManifestationOffer.objects.filter(
            ceremony_honoree__honoree_sheet=sheet,
            status=SeanceOfferStatus.ACCEPTED,
            ceremony_honoree__ceremony__status=CeremonyStatus.OPEN,
        ).exists()
        if not has_offer:
            return False, "There is no open seance for this character."
        return True, ""

    def _broadcast_puppet_changed(self, session, character) -> None:
        """Notify all of this account's sessions that a puppet swap occurred.

        Other tabs/sessions use this to update their portrait-grid indicators
        (e.g., "currently puppeted in another session" badge).
        """
        payload = {
            "session_id": session.sessid,
            "character_id": character.id if character else None,
            "character_name": character.key if character else None,
        }
        for sess in self.sessions.all():
            sess.msg(puppet_changed=((), payload))

    def puppet_object(self, session, obj):
        """Puppet a character on a session, then broadcast puppet_changed.

        Overrides Evennia's puppet_object so the broadcast covers all paths
        that lead to a puppet change — not just `puppet_character_in_session`.
        Multisession takeover, session reuse, and any direct callers all
        flow through here.

        Evennia's puppet_object can early-return without puppeting (permission
        denied, already-puppeted-by-other-account, max-puppets). We check
        session.puppet to confirm success before broadcasting. The temporary
        marker lets ``Character.at_post_puppet`` address the session that
        actually initiated this hook; Evennia does not pass it to the hook.
        """
        # Evennia calls at_post_puppet() without its session argument. Keep the
        # initiating session on the object only for the duration of that call;
        # this avoids treating arbitrary sessions.all() ordering as a routing
        # contract when multisession mode is enabled.
        obj.ndb.puppet_entry_session = session
        try:
            super().puppet_object(session, obj)
        finally:
            with contextlib.suppress(AttributeError):
                del obj.ndb.puppet_entry_session
        if session.puppet is obj:
            self._sync_puppet_to_portal(session)
            self._offer_public_speaker(obj)
            self._broadcast_puppet_changed(session, obj)
            self._record_selection(obj)

    def _sync_puppet_to_portal(self, session) -> None:
        """Tell the Portal now which character this session holds, or none (#4999).

        Evennia copies a session's character to the Portal only during a graceful
        reload. A Server that crashes or is killed never gets that far, so its
        replacement restores sessions from whatever the Portal last heard: without
        this, a player came back logged in but out of character, on a socket that
        never closed, so the web client had no reason to take the character up
        again. Unpuppeting is synced too, so a session that lost a character (a lent
        NPC returned, a retired character, a takeover by another session) is not put
        back on it. A reload never unpuppets, so this cannot erase what it restores.
        """
        service = evennia.EVENNIA_SERVER_SERVICE
        # No Portal connection in a test process, or while the Server is coming up.
        if service and service.amp_protocol:
            evennia.SESSION_HANDLER.session_portal_sync(session)

    def _record_selection(self, character) -> None:
        """Puppeting records the durable selection (#3812; amends ADR-0241).

        Selecting never puppets — that guarantee is untouched — but taking a
        character up IS the most explicit choice a player makes, so it becomes
        the ``selected_entry`` the website shows and the next login resolves.
        Goes through ``set_selected_entry``, the field's sole mutator. An
        object with no roster entry (a prop a staff member puppets) records
        nothing; a character that is not one of this account's own entries is
        refused by the service and likewise records nothing.
        """
        from django.core.exceptions import ObjectDoesNotExist

        from world.roster.services.selection import SelectionError, set_selected_entry

        try:
            entry = character.sheet_data.roster_entry
        except (AttributeError, ObjectDoesNotExist):
            return
        if entry is None:
            return
        player_data = self.player_data
        if player_data.selected_entry_id == entry.pk:
            return
        try:
            set_selected_entry(player_data, entry)
        except SelectionError:
            return

    def puppet_character_in_session(self, character, session):
        """Puppet ``character`` in ``session``; ``@ic`` and login both come through here.

        Idempotent for the session's own puppet: the web client sends a
        structured ``puppet`` request on every socket open rather than
        ``@ic <name>``, so the same-puppet repeat is the common case and stays
        a no-op. Telnet's ``@ic`` comes through the same path (#3812).
        """
        if session.puppet is character:
            return True, f"Already controlling {character.name}."
        can_puppet, reason = self.can_puppet_character(character)
        if not can_puppet:
            can_puppet, reason = self.can_puppet_for_seance(character)
            if not can_puppet:
                return False, reason

        # If session is already puppeting something, unpuppet first
        if session.puppet:
            session.msg(
                (
                    f"Switching from {session.puppet.name} to {character.name}.",
                    {
                        "type": TextFrameType.LIFECYCLE.value,
                        "event": LifecycleEvent.SWITCH.value,
                        # This session alone is told whom it now plays (#5844).
                        "character_name": character.key,
                    },
                )
            )
            self.unpuppet_object(session)

        # Puppet the new character — broadcast handled by puppet_object override.
        # Evennia can refuse without raising (for example a lock race or puppet
        # limit), so the session is the only trustworthy success signal.
        self.puppet_object(session, character)
        if session.puppet is not character:
            return False, f"You can't control {character.name}."
        return True, f"Now controlling {character.name}."

    def unpuppet_object(self, session) -> None:
        """Unpuppet a character from one session, or from a list of sessions.

        Triggered both by explicit @ic swaps (which call this internally before
        re-puppeting) and by session disconnects (browser tab close, telnet quit).
        Broadcasting on every unpuppet keeps other tabs' portrait-grid state
        consistent without requiring a refresh.

        `session` takes a Session OR a list of them, matching the base method's
        documented contract. Honouring the list form is not optional: Evennia's
        own `unpuppet_all` calls `self.unpuppet_object(self.sessions.all())`,
        and the Server calls `unpuppet_all` on every cached account during
        reload and shutdown. An override that assumed a single session raised
        AttributeError there, which killed the shutdown Deferred and left
        `evennia reload` hanging on AMP until systemd timed it out (#3195).
        """
        super().unpuppet_object(session)
        for sess in make_iter(session):
            self._sync_puppet_to_portal(sess)
            self._broadcast_puppet_changed(sess, character=None)

    def at_account_creation(self):
        """Called when account is first created."""
        super().at_account_creation()
        # PlayerData will be created automatically via the property
        self._join_public_channel()

    def at_pre_login(self, **kwargs):
        """Heal a row that skipped first-save setup before its cmdsets matter (#3812).

        ``createsuperuser`` and pre-adapter signup made accounts with no cmdset
        storage, which log in and can run no command. The server-start sweep
        fixes those in bulk; this guard catches any that appear later.
        ``basetype_setup`` rebuilds the live cmdset as it writes the storage, so
        the login in progress gets it. This hook only ever sees the
        missing-cmdset shape: a row whose typeclass path is still the base
        model loads as plain ``AccountDB``, on which this method does not
        exist, so that shape is the sweep's alone.
        """
        heal_account_setup(self)
        super().at_pre_login(**kwargs)

    def resolve_login_character(self, available):
        """The character a fresh session should puppet, or ``None`` (#3812).

        In order: the durable selection (``PlayerData.selected_entry``, which
        puppeting also records), Evennia's ``_last_puppet``, then a sole
        character. Several characters and nothing recorded is ``None`` — never
        a silent first pick.

        ``_last_puppet`` is NOT written on every puppet:
        ``DefaultCharacter.at_post_puppet`` does not call ``super()``, so the
        write in ``DefaultObject.at_post_puppet`` never ran on our MRO. Its only
        writers are ``DefaultAccount.at_post_create_character`` (the account's
        first character) and Evennia's own ``CmdIC``, which we do not use. The
        tier therefore mostly covers accounts created before selection existed.
        Kept as a fallback: dropping it is a behaviour decision for a human.
        """
        by_pk = {character.pk: character for character in available}
        entry = self.player_data.selected_entry
        if entry is not None and (chosen := by_pk.get(entry.character_sheet_id)) is not None:
            return chosen
        # Evennia's own attribute (see the docstring for who actually writes it);
        # read through the handler rather than `self.db._last_puppet` so the
        # private-name access is explicit about whose name it is.
        last = self.attributes.get("_last_puppet")
        if last is not None and (chosen := by_pk.get(last.pk)) is not None:
            return chosen
        if len(available) == 1:
            return available[0]
        return None

    def _wake_dormant_houses(self) -> None:
        """A login is presence (#5069): every dormant house a character of this account
        is a live member of wakes and accrues again. Guarded, so a failure is logged
        and never stops the login."""
        from world.player_submissions.services import run_safely
        from world.societies.houses.dormancy import wake_houses_for

        run_safely("wake dormant houses", lambda: wake_houses_for(self))

    def _join_public_channel(self) -> None:
        """Every account starts in Public (#6266). Guarded: ``heal_account_setup`` runs
        account creation again during a login, which a channel must never stop."""
        from world.channels.services import join_public_channel
        from world.player_submissions.services import run_safely

        run_safely("join the Public channel", lambda: join_public_channel(self))

    def _offer_public_speaker(self, character) -> None:
        """A player can talk in Public as soon as they enter the world (#6266). Guarded,
        so a failure is logged and never stops them entering."""
        from world.channels.services import offer_public_speaker
        from world.player_submissions.services import run_safely

        run_safely("offer a Public speaker", lambda: offer_public_speaker(self, character))

    def at_post_login(self, session=None, **kwargs):
        """Finish login by puppeting the account's character (#3812, ADR-0294).

        Evennia's hook does three things this keeps — restore saved protocol
        flags, send the ``logged_in`` OOB, announce on the connect channel — and
        then, with ``AUTO_PUPPET_ON_LOGIN`` off, renders its stock OOC screen
        (``charcreate``, ``ic <name>`` ...) and waits for ``@ic``. Nobody should
        see that step: who a player is playing is decided before they connect,
        so this resolves it (``resolve_login_character``) and puppets. ``@ic``
        remains for switching. The three side effects are reproduced here rather
        than reached through ``super()`` because the base hook renders the OOC
        screen unconditionally on this path.

        Deliberately does NOT touch the webclient's autologin state. It used to
        (``session.uid = self.id; session.at_login()``), which raised TypeError on
        every login and took the rest of this method down with it (the 2026-09-09
        Sentry quota incident; digest #3736): ``at_post_login`` runs on the Server,
        where ``session`` is a ``ServerSession`` whose ``at_login(self, account)``
        takes an argument, while the no-argument Portal-side
        ``SecureWebSocketClient.at_login()`` the call was aimed at is already
        invoked by the Portal after the ``SLOGIN`` AMP op. Autologin is Evennia's job.
        """
        del kwargs  # Evennia passes none today; the base signature accepts them.
        protocol_flags = self.attributes.get("_saved_protocol_flags", {})
        if session and protocol_flags:
            session.update_flags(**protocol_flags)
        if session:
            session.msg(logged_in={})
        self._send_to_connect_channel(f"|G{self.key} connected|n")
        self._wake_dormant_houses()

        if session is None:
            return
        # Only the window that just logged in (#4346): the account's own frame
        # lacks every character command, and a sibling tab playing a character
        # would lose its command names (and the composer would hold its
        # `@desc` lines) until its next puppet. The puppet below sends this
        # window the character's full frame.
        session.msg(commands=commands_frame(self))

        available = self.get_available_characters()
        if not available:
            session.msg(
                "You have no available characters. Visit "
                f"{settings.FRONTEND_URL} to browse the roster and apply for a "
                "character, or contact staff for access.",
            )
            return
        character = self.resolve_login_character(available)
        if character is None:
            names = ", ".join(char.name for char in available)
            session.msg(f"Which character? {names}. Type @ic <name> to play.")
            return
        puppeted, message = self.puppet_character_in_session(character, session)
        if not puppeted:
            # A refusal (retired, locked, a lock failure) is the reason login
            # stopped, so it goes out as the error frame the web client surfaces;
            # a lifecycle frame is dropped there as a milestone note (#3933).
            # Named, because a window opened for another character is still asking for it (#5759).
            session.msg(
                command_error={
                    "error": message,
                    "command": "puppet",
                    "character_name": character.key,
                }
            )
            return
        session.msg(
            (
                message,
                {"type": TextFrameType.LIFECYCLE.value, "event": LifecycleEvent.PUPPET.value},
            )
        )

    def at_post_create_character(self, character, **kwargs):
        """
        Handle character creation completion.

        Override the base method because our characters property returns a list,
        not a manager with an add() method.
        """
        # The base implementation tries to call self.characters.add(character)
        # but our characters property returns a list, so we need to handle this
        # differently

        # Clear the cached characters property to force refresh
        if hasattr(self, "_characters_cache"):
            delattr(self, "_characters_cache")

        # Set up locks (copied from base implementation)
        character.locks.add(
            f"puppet:id({character.id}) or pid({self.id}) or perm(Developer) or"
            f" pperm(Developer);delete:id({self.id}) or perm(Admin)",
        )

        # Log the creation (copied from base implementation)
        logger.log_sec(
            f"Character Created: {character} (Caller: {self}, IP: {kwargs.get('ip')}).",
        )

    def at_disconnect(self, reason=None):
        """Called when account disconnects."""
        # Update last seen information
        from django.utils import timezone

        self.player_data.account.last_login = timezone.now()
        self.player_data.account.save()
        super().at_disconnect(reason)


class Guest(DefaultGuest):
    """
    This class is used for guest logins. Unlike Accounts, Guests and their
    characters are deleted after disconnection.
    """

    @lazy_property
    def nicks(self) -> NickHandler:
        """Evennia's nicks, held to our limits (#5699)."""
        return NickHandler(self, ModelAttributeBackend)
