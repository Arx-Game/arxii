"""Telnet command for performing magical rituals.

Thin telnet face of ``actions.definitions.ritual.PerformRitualAction`` (single-actor
path) and the session services in ``world.magic.services.sessions`` (multi-participant
session path).

Single-actor path (SERVICE/CEREMONY kind):
    ``ritual <name>``                       — perform a ritual by name
    ``ritual anima <partner>``              - ask someone in the scene to take part in your
        personal anima ritual; it is never done alone (#5280). Bare ``ritual anima`` is refused
        with the usage line, and so is ``ritual <its name>`` with the same refusal.
    ``ritual attune primal=<name|none> outward=<name|none>`` - pay to change the two resonances
        your anima ritual grows, after its free first setup (#5280)
    ``ritual <name> key=value [key=value]``  — with ritual parameters (numeric only,
        e.g. ``thread=<id>``/``tradition_id=<id>``/``target_affinity=<id>``/
        ``resonance=<id>``; ``resonance=`` (alias ``target_resonance=``) names the
        resonance to move part of a thread to, ``from=<id>`` the resonance it takes from
        (default: its leading one) and ``amount=<n>`` how much (default: all of it):
        ``ritual <rite> thread=5 from=3 amount=5 resonance=12``)
    ``ritual Rite of Honors honoree=<name> deed=<id> title=<text> body=<text>``
        — amplify a witnessed deed; free-text grammar special-cased for the Rite
        of Honors (#3466); see ``_resolve_honors_args`` below for why this one
        ritual gets its own parser.
    ``ritual Rite of Honors honoree=<name> event=<id> deed_title=<text> title=<text> body=<text>``
        — establish a new deed under an event instead of amplifying an existing
        one; exactly one of ``deed=``/``event=`` must be given.

Multi-participant session path:
    ``ritual sessions``                              — list pending sessions
    ``ritual draft <name> invite=<char>[,<char>]``  — draft a session
        (add ``role=sinner|sineater resonance=<name>`` for rituals
        that carry setup info, e.g. the soul-tether BILATERAL)
    ``ritual join <id> [role=sinner|sineater]``      — accept your invitation
    ``ritual decline <id>``                          — decline your invitation
    ``ritual fire <id>``                             — fire the session (initiator only)
    ``ritual cancel <id>``                           — cancel a pending session (initiator only)

The web path uses ``RitualSessionViewSet`` for sessions and ``RitualPerformView``
for single-actor rituals — both converge on the same service functions.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from django.db.models import Q

from actions.definitions.ritual import PerformRitualAction
from commands.command import ArxCommand
from commands.exceptions import CommandError
from commands.parsing import parse_kv_and_flags

if TYPE_CHECKING:
    from world.magic.models import Ritual

_THREAD_KWARG = "thread"
_THREAD_ID_KEY = "thread_id"
# ``resonance=<id>`` (alias ``target_resonance=<id>``) names the resonance a ritual works
# toward, e.g. the thread retune (slice 6 of #4672); it reaches the action as a Resonance.
_RESONANCE_KWARG = "resonance"
_TARGET_RESONANCE_KWARG = "target_resonance"
# ``from=<id>`` (alias ``from_resonance=<id>``) names the resonance of the thread the retune
# takes from, and ``amount=<n>`` how much (#5123); each defaults to the leading resonance and
# all of it.
_FROM_RESONANCE_KWARG = "from_resonance"
_FROM_ALIAS_KWARG = "from"
_AMOUNT_KWARG = "amount"
#: ``ritual anima <partner>`` asks a partner to take part in the caller's own personal anima
#: ritual (#5181), whatever its authored name is.
_ANIMA_SHORTHAND = "anima"
_ANIMA_USAGE = "Name someone else to take part in your ritual. Usage: ritual anima <partner>"
#: ``ritual attune primal=<name|none> outward=<name|none>`` changes the ritual's two picks (#5280).
_ATTUNE_SUBCMD = "attune"
_ATTUNE_USAGE = "Usage: ritual attune primal=<name|none> outward=<name|none>"
_ATTUNE_KEYS = re.compile(r"\b(primal|outward)=", re.IGNORECASE)
_NO_PICK = "none"
#: The partner's answer to an anima ritual that reached for them (#5280).
_ANSWER_SUBCMDS = frozenset({"endorse", "withhold"})

#: Rite of Honors (#3466) telnet tokens — every one may run to multiple words
#: (a persona's display name, a title, or free-prose journal body), so this
#: ritual cannot go through ``_split_name_and_kwargs``'s int-only tokenizer.
#: Two forms: amplify (deed=<id>) or establish (event=<id> deed_title=<text>) —
#: exactly one of deed=/event= must be given.
_HONORS_MULTIWORD_KEYS = frozenset({"honoree", "deed", "event", "title", "deed_title", "body"})
_HONORS_AMPLIFY_USAGE = (
    "Usage: ritual Rite of Honors honoree=<name> deed=<id> title=<text> body=<text>"
)
_HONORS_ESTABLISH_USAGE = (
    "Usage: ritual Rite of Honors honoree=<name> event=<id> deed_title=<text> "
    "title=<text> body=<text>"
)
_HONORS_BOTH_GIVEN_MSG = (
    "Give either deed=<id> (to amplify an existing deed) or event=<id> "
    "(to establish a new one), not both."
)
_HONORS_NEITHER_GIVEN_MSG = (
    "Give either deed=<id> (to amplify an existing deed) or event=<id> (to establish a new one)."
)
_HONORS_DEED_TITLE_WITHOUT_EVENT_MSG = (
    "deed_title=<text> only makes sense together with event=<id> (establishing)."
)


def _advancement_error_message(exc: Exception) -> str:
    """Return a caller-safe error string from a ``ClassLevelAdvancementError``.

    Only ``AdvancementRequirementsNotMet`` carries the per-requirement
    ``failed`` list — explicit dispatch, not a getattr default (#2386).
    """
    from world.progression.exceptions import AdvancementRequirementsNotMet  # noqa: PLC0415

    if isinstance(exc, AdvancementRequirementsNotMet) and exc.failed:
        return "; ".join(exc.failed)
    return exc.user_message


def _tokenize_draft_args(rest: str) -> tuple[str, list[str], dict[str, str]]:
    """Parse ``<name> invite=<a>[,<b>] key=value …`` into ``(name, invitee_names, kwargs)``.

    Processes tokens left-to-right:
    - ``invite=<csv>`` is parsed as the invitee list.
    - ``key=value`` tokens go into *kwargs*; if the next tokens contain no
      ``=`` they are consumed as the value's remainder — matching
      ``covenant=``/``organization=``-style multi-word-name trailing-text
      behaviour (consumed by the draft adapters in ``ritual_adapters.py``).
    - All other tokens are accumulated as the ritual name.
    """
    tokens = rest.split()
    name_parts: list[str] = []
    invite_names: list[str] = []
    kwargs: dict[str, str] = {}
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if token.startswith("invite="):
            invite_names = [n.strip() for n in token[7:].split(",") if n.strip()]
            index += 1
        elif "=" in token and not token.startswith("="):
            key, _, val = token.partition("=")
            # Consume any following tokens that are not themselves key=value pairs
            # (trailing-value semantics: covenant=<multi word name> spans remaining
            # tokens, same for organization=).
            j = index + 1
            trailing: list[str] = []
            while j < len(tokens) and "=" not in tokens[j]:
                trailing.append(tokens[j])
                j += 1
            if trailing:
                val = " ".join([val, *trailing]).strip()
                index = j
            else:
                index += 1
            kwargs[key] = val
        else:
            name_parts.append(token)
            index += 1
    return " ".join(name_parts).strip(), invite_names, kwargs


def _tokenize_kv_with_trailing(tokens: list[str]) -> dict[str, str]:
    """Parse ``key=value`` *tokens* into a dict, consuming trailing non-``=`` tokens.

    A value with no ``=`` in the tokens that follow it is appended to that
    value (trailing-value semantics: ``role=Iron Warden`` spans two tokens) -
    mirrors ``_tokenize_draft_args``'s per-key trailing-value rule. Tokens
    that carry no ``=`` at all and aren't consumed as trailing text are
    skipped.
    """
    kwargs: dict[str, str] = {}
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if "=" in token and not token.startswith("="):
            key, _, val = token.partition("=")
            j = index + 1
            trailing: list[str] = []
            while j < len(tokens) and "=" not in tokens[j]:
                trailing.append(tokens[j])
                j += 1
            if trailing:
                val = " ".join([val, *trailing]).strip()
                index = j
            else:
                index += 1
            kwargs[key] = val
        else:
            index += 1
    return kwargs


def session_ritual_named(name: str) -> Ritual:
    """The multi-participant ritual called *name* (any case), or ``CommandError``."""
    from world.magic.constants import ParticipationRule, RitualExecutionKind  # noqa: PLC0415
    from world.magic.models import Ritual  # noqa: PLC0415

    ritual = Ritual.objects.filter(
        name__iexact=name,
        execution_kind__in=[RitualExecutionKind.SERVICE, RitualExecutionKind.FLOW],
        participation_rule__in=[
            ParticipationRule.FORMATION,
            ParticipationRule.INDUCTION,
            ParticipationRule.BILATERAL,
        ],
    ).first()
    if ritual is None:
        msg = (
            f"No multi-participant ritual named '{name}' found. "
            "(Single-actor rituals use 'ritual <name>' without 'draft'.)"
        )
        raise CommandError(msg)
    return ritual


def draft_ritual_session(
    caller: Any, ritual: Ritual, invited: list[tuple[Any, str]], kwargs: dict[str, str]
) -> None:
    """Draft *ritual*'s session from a typed line, invite, and tell the caller.

    The one telnet drafting path: ``ritual draft`` and ``tether burden|bear`` both come here.
    *invited* pairs each character found with the name typed for it, and *kwargs* are the
    ``key=value`` tokens the ritual's adapter reads.
    """
    from datetime import timedelta  # noqa: PLC0415

    from django.utils import timezone  # noqa: PLC0415

    from commands.ritual_adapters import get_adapter  # noqa: PLC0415
    from world.magic.exceptions import RitualSessionError  # noqa: PLC0415
    from world.magic.services.sessions import draft_session  # noqa: PLC0415
    from world.scenes.name_search import face_called, worn_persona  # noqa: PLC0415

    # The invitation is for the face the name typed names (#5403).
    faces = [(target, face_called(caller, target, typed)) for target, typed in invited]
    parse = get_adapter(ritual).parse_draft(kwargs=kwargs, caller=caller)

    try:
        session = draft_session(
            ritual=ritual,
            initiator=caller.sheet_data,
            proposed_terms="",
            session_kwargs=parse.session_kwargs,
            invitee_sheets=[],
            invitee_faces=[face for _target, face in faces],
            session_references=parse.session_references,
            initiator_participant_kwargs=parse.initiator_participant_kwargs,
            initiator_references=parse.initiator_references,
            expires_at=timezone.now() + timedelta(hours=24),
        )
    except RitualSessionError as exc:
        raise CommandError(exc.user_message) from exc

    invite_list = ", ".join(
        target.get_display_name(caller) if face == worn_persona(target) else face.name
        for target, face in faces
    )
    caller.msg(
        f"Ritual session #{session.pk} drafted: {ritual.name}. "
        f"Invited: {invite_list}. "
        f"Use 'ritual fire {session.pk}' once all have joined."
    )


class CmdRitual(ArxCommand):
    """Perform a magical ritual or manage a multi-participant ritual session.

    **Single-actor rituals:**
        ``ritual <name>``
        ``ritual <name> key=value [key=value]``
        Example: ``ritual Rite of Imbuing thread=5``
        Example: ``ritual <retune rite> thread=5 resonance=12`` - move a thread
            to another resonance (leave out ``resonance=`` to list where it can go)
        ``ritual anima <partner>`` - ask someone in the scene to take part in your personal
            anima ritual, which is never done alone (once per scene). A player is told what
            it will do to their fatigue and agrees with ``accept``; an NPC is accepted at
            once when a GM runs it or the scene (#5181, #5280)
        ``ritual attune primal=<name|none> outward=<name|none>`` - change the two resonances
            your anima ritual grows, after its free first setup; it costs what staff set, may
            roll, and a failed roll keeps the cost and the old picks (#5280)
        ``ritual endorse <performer>`` / ``ritual withhold <performer>`` - answer a ritual
            that reached for your resonance: endorse it if it took hold of you (the
            performer's outward resonance grows), withhold if it did not (#5280)

    **Multi-participant session lifecycle:**
        ``ritual sessions``                              - list pending sessions
        ``ritual draft <name> invite=<char>[,<char>]``   - draft a session
            (add ``role=sinner|sineater resonance=<name>`` for
            rituals that carry setup info, e.g. the soul-tether BILATERAL)
        ``ritual join <id> [role=sinner|sineater]``       - accept your invitation
        ``ritual decline <id>``                           - decline your invitation
        ``ritual fire <id>``                              - fire the session (initiator only)
        ``ritual cancel <id>``                           - cancel a pending session (initiator only)
    """

    key = "ritual"
    locks = "cmd:all()"
    action = PerformRitualAction()

    def func(self) -> None:
        """Route session subcommands; fall through to single-actor action otherwise."""
        args = (self.args or "").strip()
        first = args.split(maxsplit=1)[0].lower() if args else ""
        if (
            self._asked_for_a_partner(first)
            or self._answered_a_ritual(first)
            or self._attuned_the_ritual(first)
        ):
            return
        handlers = {
            "sessions": self._handle_sessions,
            "draft": self._handle_draft,
            "join": self._handle_join,
            "decline": self._handle_decline,
            "fire": self._handle_fire,
            "cancel": self._handle_cancel,
        }
        handler = handlers.get(first)
        if handler is None:
            super().func()
            return
        try:
            handler(args[len(first) :].strip())
        except CommandError as err:
            self.caller.msg(str(err))

    # ------------------------------------------------------------------
    # The anima ritual with a partner (#5181)
    # ------------------------------------------------------------------

    def _asked_for_a_partner(self, first: str) -> bool:
        """Handle ``ritual anima [<partner>]`` and return True; False for any other line
        (a name with ``key=value`` after it is not a partner). A bare ``ritual anima`` is
        refused with the usage line: the ritual is never done alone."""
        partner = (self.args or "").strip()[len(first) :].strip()
        if first != _ANIMA_SHORTHAND or "=" in partner:
            return False
        if not partner:
            self.caller.msg(_ANIMA_USAGE)
            return True
        try:
            self._handle_anima_with_partner(partner)
        except CommandError as err:
            self.caller.msg(str(err))
        return True

    def _handle_anima_with_partner(self, partner_name: str) -> None:
        """``ritual anima <partner>``: ask the partner to take part in your anima ritual.

        Opens the same consent request the web scene-action menu opens, then tells the
        partner what is asked, what it will do to their fatigue, and how to answer. A partner
        who is an NPC answers at once, so is not asked.
        """
        from django.core.exceptions import (  # noqa: PLC0415
            ObjectDoesNotExist,
            ValidationError,
        )

        from world.magic.services.anima_ritual_action import (  # noqa: PLC0415
            ritual_consent_sentence,
            start_partner_ritual,
        )
        from world.magic.services.soul_tether import send_stored_notice  # noqa: PLC0415
        from world.scenes.action_constants import ActionRequestStatus  # noqa: PLC0415
        from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415
        from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

        scene = get_active_scene(self.caller.location)
        if scene is None:
            msg = "You are not in an active scene."
            raise CommandError(msg)
        partner = self.search_or_raise(partner_name)
        sheets = (self.caller.character_sheet, partner.character_sheet)
        if None in sheets:
            msg = "You and your partner both need a character identity."
            raise CommandError(msg)
        try:
            initiator_persona = active_persona_for_sheet(sheets[0])
            target_persona = active_persona_for_sheet(sheets[1])
        except ObjectDoesNotExist as err:
            msg = "You and your partner both need a character identity."
            raise CommandError(msg) from err
        try:
            request = start_partner_ritual(
                scene=scene, initiator_persona=initiator_persona, target_persona=target_persona
            )
        except ValidationError as err:
            raise CommandError("; ".join(err.messages)) from err
        if request.status != ActionRequestStatus.PENDING:
            return
        self.caller.msg(
            f"You ask {target_persona.name} to take part in your ritual. "
            f"Awaiting their response (request #{request.pk})."
        )
        sentence = ritual_consent_sentence(request)
        asked = f"{initiator_persona.name} asks you to take part in their ritual."
        how = f"Type |waccept {request.pk}|n to agree or |wdeny {request.pk}|n to refuse."
        # Stored, as the ritual's result lines are: a partner who is offline reads it at login.
        send_stored_notice(
            sheets[1],
            " ".join(part for part in (asked, sentence, how) if part),
            ooc_note="Anima ritual request",
        )

    def _answered_a_ritual(self, first: str) -> bool:
        """Handle ``ritual endorse|withhold <performer>`` and return True; False for any other
        line."""
        if first not in _ANSWER_SUBCMDS:
            return False
        performer = (self.args or "").strip()[len(first) :].strip()
        self._handle_answer(performer, endorse=first == "endorse")  # noqa: STRING_LITERAL
        return True

    def _handle_answer(self, performer_name: str, *, endorse: bool) -> None:
        """Answer the newest ritual of ``performer_name`` (any case) that is waiting for the
        caller's answer."""
        from actions.definitions.anima_ritual import EndorseAnimaRitualAction  # noqa: PLC0415
        from world.magic.services.anima_ritual_endorsement import (  # noqa: PLC0415
            pending_endorsements_for,
        )
        from world.scenes.known_faces import rows_with_face_named  # noqa: PLC0415

        sheet = self.caller.character_sheet
        waiting = (
            rows_with_face_named(
                pending_endorsements_for(sheet),
                performer_name,
                face=lambda row: row.performer_persona,
            )
            if sheet is not None and performer_name
            else []
        )
        if not waiting:
            shown = performer_name or "them"
            self.caller.msg(f"No ritual from {shown} is waiting for your answer.")
            return
        result = EndorseAnimaRitualAction().run(
            actor=self.caller, performance_id=waiting[0].pk, endorse=endorse
        )
        self.caller.msg(result.message)

    def _attuned_the_ritual(self, first: str) -> bool:
        """Handle ``ritual attune primal=<name|none> outward=<name|none>`` and return True;
        False for any other line. Both picks must be given (``none`` for an empty slot), since an
        attunement writes both."""
        if first != _ATTUNE_SUBCMD:
            return False
        from actions.definitions.anima_ritual import AttuneAnimaRitualAction  # noqa: PLC0415
        from world.magic.models import Resonance  # noqa: PLC0415

        rest = (self.args or "").strip()[len(first) :].strip()
        parts = _ATTUNE_KEYS.split(rest)
        # ``split`` with one group gives [before, key, value, key, value, ...]; anything before
        # the first key is not a pick.
        named = {
            key.lower(): value.strip() for key, value in zip(parts[1::2], parts[2::2], strict=True)
        }
        if parts[0].strip() or set(named) != {"primal", "outward"}:
            self.caller.msg(_ATTUNE_USAGE)
            return True
        ids: dict[str, int | None] = {}
        for slot, name in named.items():
            if name.lower() == _NO_PICK:
                ids[slot] = None
                continue
            resonance = Resonance.objects.filter(name__iexact=name).first()
            if resonance is None:
                self.caller.msg(f"There is no resonance called {name}.")
                return True
            ids[slot] = resonance.pk
        result = AttuneAnimaRitualAction().run(
            actor=self.caller,
            primal_resonance_id=ids["primal"],
            outward_resonance_id=ids["outward"],
        )
        self.caller.msg(result.message)
        return True

    # ------------------------------------------------------------------
    # Session handlers
    # ------------------------------------------------------------------

    def _handle_sessions(self, _rest: str = "") -> None:
        """List pending sessions where caller is initiator or participant."""
        from world.magic.models.sessions import RitualSession  # noqa: PLC0415

        sheet = self.caller.sheet_data
        qs = (
            RitualSession.objects.filter(
                Q(initiator=sheet) | Q(participants__character_sheet=sheet)
            )
            .distinct()
            .select_related("ritual", "initiator__character")
            .prefetch_related("participants__persona")  # noqa: PREFETCH_STRING
        )
        sessions = list(qs)
        if not sessions:
            self.caller.msg("You have no pending ritual sessions.")
            return
        lines = ["|wPending ritual sessions:|n"]
        for s in sessions:
            # Each is named by the face on the row, whatever is worn since (#5403).
            names = {p.character_sheet_id: p.name_shown() for p in s.participants.all()}
            participant_summary = ", ".join(
                f"{p.name_shown()}:{p.state}" for p in s.participants.all()
            )
            leader = names.get(s.initiator_id) or s.initiator.character.get_display_name(
                self.caller
            )
            lines.append(f"  [#{s.pk}] {s.ritual.name} (by {leader}): {participant_summary}")
        self.caller.msg("\n".join(lines))

    def _handle_draft(self, rest: str) -> None:
        """Draft a multi-participant session: ``draft <name> invite=<char>[,<char>]``."""
        name, invite_names, kwargs = _tokenize_draft_args(rest)

        usage = (
            "Usage: ritual draft <ritual_name> invite=<character>[,<character>]\n"
            "       [role=sinner|sineater resonance=<name>]"
        )
        if not name:
            raise CommandError(usage)
        if not invite_names:
            raise CommandError(usage)

        ritual = session_ritual_named(name)

        invited = []
        for invite_name in invite_names:
            target = self.caller.search(invite_name)
            if target is None:
                msg = f"Cannot find '{invite_name}'."
                raise CommandError(msg)
            if target.character_sheet is None:
                msg = f"'{invite_name}' has no character sheet."
                raise CommandError(msg)
            invited.append((target, invite_name))

        draft_ritual_session(self.caller, ritual, invited, kwargs)

    def _handle_join(self, rest: str) -> None:
        """Accept a session invitation: ``join <id> [role=sinner|sineater]``."""
        from commands.ritual_adapters import get_adapter  # noqa: PLC0415
        from world.magic.exceptions import SessionNotInPendingError  # noqa: PLC0415
        from world.magic.services.sessions import (  # noqa: PLC0415
            accept_session,
            invitation_to_answer,
        )

        session_id = self._parse_session_id(
            rest, "Usage: ritual join <session_id> [role=sinner|sineater]"
        )
        # Consume trailing non-key=value tokens into a key's value so that
        # multi-word names (e.g. ``role=Iron Warden``) are captured in full.
        kwargs = _tokenize_kv_with_trailing(rest.split()[1:])

        participant = invitation_to_answer(session_id, [self.caller.sheet_data.pk])
        if participant is None:
            msg = f"You are not an invited participant of session #{session_id}."
            raise CommandError(msg)
        parse = get_adapter(participant.session.ritual).parse_join(
            kwargs=kwargs, caller=self.caller
        )
        try:
            accept_session(
                participant=participant,
                participant_kwargs=parse.participant_kwargs,
                references=parse.references,
            )
        except SessionNotInPendingError:
            msg = f"You have already responded to session #{session_id}."
            raise CommandError(msg) from None
        if self._maybe_auto_fire(participant, session_id):
            return
        self.caller.msg(f"You have joined ritual session #{session_id}.")

    def _maybe_auto_fire(self, participant: Any, session_id: int) -> bool:
        """Auto-fire *participant*'s session if the adapter says to; return True if handled.

        Sends a completion or error message and returns True so ``_handle_join`` can
        return early.  Returns False when the adapter says not to auto-fire, leaving
        the normal "You have joined" message path intact.
        """
        from commands.ritual_adapters import get_adapter  # noqa: PLC0415

        adapter = get_adapter(participant.session.ritual)
        if not adapter.should_auto_fire(session=participant.session):
            return False
        from world.magic.exceptions import ThresholdNotMetError  # noqa: PLC0415
        from world.magic.services.sessions import fire_session  # noqa: PLC0415
        from world.progression.exceptions import ClassLevelAdvancementError  # noqa: PLC0415

        try:
            fire_session(session=participant.session)
        except ThresholdNotMetError:
            self.caller.msg(f"You have spoken; the rite awaits the others (session #{session_id}).")
            return True
        except ClassLevelAdvancementError as exc:
            raise CommandError(_advancement_error_message(exc)) from exc
        self.caller.msg(f"The rite is complete: session #{session_id}.")
        return True

    def _handle_decline(self, rest: str) -> None:
        """Decline a session invitation: ``decline <id>``."""
        from world.magic.exceptions import SessionNotInPendingError  # noqa: PLC0415
        from world.magic.models.sessions import RitualSession  # noqa: PLC0415
        from world.magic.services.sessions import (  # noqa: PLC0415
            decline_session,
            invitation_to_answer,
        )

        session_id = self._parse_session_id(rest, "Usage: ritual decline <session_id>")
        participant = invitation_to_answer(session_id, [self.caller.sheet_data.pk])
        if participant is None:
            msg = f"You are not an invited participant of session #{session_id}."
            raise CommandError(msg)
        try:
            decline_session(participant=participant)
        except SessionNotInPendingError:
            msg = f"You have already responded to session #{session_id}."
            raise CommandError(msg) from None
        if not RitualSession.objects.filter(pk=session_id).exists():
            self.caller.msg(
                f"You declined session #{session_id}. The session was dissolved "
                "; the threshold can no longer be met."
            )
        else:
            self.caller.msg(f"You declined ritual session #{session_id}.")

    def _handle_fire(self, rest: str) -> None:
        """Fire a session (initiator only): ``fire <id>``."""
        from world.magic.exceptions import (  # noqa: PLC0415
            RitualSessionError,
            SoulTetherError,
            ThresholdNotMetError,
        )
        from world.magic.models.sessions import RitualSession  # noqa: PLC0415
        from world.magic.services.sessions import fire_session  # noqa: PLC0415

        session_id = self._parse_session_id(rest, "Usage: ritual fire <session_id>")
        sheet = self.caller.sheet_data
        session = RitualSession.objects.filter(pk=session_id, initiator=sheet).first()
        if session is None:
            msg = f"Session #{session_id} not found or you are not its initiator."
            raise CommandError(msg)
        from world.progression.exceptions import ClassLevelAdvancementError  # noqa: PLC0415

        try:
            fire_session(session=session)
        except ThresholdNotMetError:
            msg = f"Session #{session_id} cannot fire yet, not all participants have responded."
            raise CommandError(msg) from None
        except ClassLevelAdvancementError as exc:
            raise CommandError(_advancement_error_message(exc)) from exc
        except (RitualSessionError, SoulTetherError) as exc:
            raise CommandError(exc.user_message) from exc
        self.caller.msg(f"Ritual session #{session_id} has been fired. The ritual is complete.")

    def _handle_cancel(self, rest: str) -> None:
        """Cancel a pending session (initiator only): ``cancel <id>``."""
        from world.magic.models.sessions import RitualSession  # noqa: PLC0415
        from world.magic.services.sessions import cancel_session  # noqa: PLC0415

        session_id = self._parse_session_id(rest, "Usage: ritual cancel <session_id>")
        sheet = self.caller.sheet_data
        session = RitualSession.objects.filter(pk=session_id, initiator=sheet).first()
        if session is None:
            msg = f"Session #{session_id} not found or you are not its initiator."
            raise CommandError(msg)
        cancel_session(session=session)
        self.caller.msg(f"Ritual session #{session_id} has been cancelled.")

    # ------------------------------------------------------------------
    # Single-actor helpers
    # ------------------------------------------------------------------

    def resolve_action_args(self) -> dict[str, Any]:
        """Parse ``ritual <name> [k=v ...]`` into action kwargs."""
        from world.magic.constants import RitualExecutionKind  # noqa: PLC0415
        from world.magic.models import Ritual  # noqa: PLC0415
        from world.magic.services.anima import get_character_anima_ritual  # noqa: PLC0415
        from world.societies.honors import HONORS_SERVICE_PATH  # noqa: PLC0415

        args = self.require_args("Perform which ritual?")
        name, rest = self._split_name_and_rest(args)

        # A SCENE_ACTION ritual is somebody's personal anima ritual (#4451): only the
        # character who knows it can find it here (#5280), so another character's ritual
        # name never resolves, even one the same player plays.
        ritual = Ritual.objects.filter(
            Q(execution_kind__in=[RitualExecutionKind.SERVICE, RitualExecutionKind.CEREMONY])
            | Q(
                execution_kind=RitualExecutionKind.SCENE_ACTION,
                known_by_records__roster_entry__character_sheet_id=self.caller.pk,
            ),
            name__iexact=name,
        ).first()
        if ritual is None and name.lower() == _ANIMA_SHORTHAND:
            ritual = get_character_anima_ritual(self.caller)
        if ritual is None:
            msg = f"You don't know how to perform '{name}'."
            raise CommandError(msg)

        # The Rite of Honors (#3466) is the one single-actor ritual whose kwargs
        # are not integers (a persona name, a title, free-prose journal body) —
        # special-cased here rather than through `commands.ritual_adapters`,
        # whose registry is consulted only on the session draft/join path
        # (`_handle_draft`/`_handle_join` below), never on this single-actor
        # branch. `honor_deed` itself must stay agnostic to telnet-vs-REST
        # input shape (both dispatch paths call it with already-resolved model
        # instances), so name-to-Persona / id-to-LegendEntry resolution belongs
        # here, not inside the service function.
        if ritual.service_function_path == HONORS_SERVICE_PATH:
            return self._resolve_honors_args(ritual, rest)

        raw_kwargs = self._parse_int_kwargs(rest)

        service_kwargs: dict[str, Any] = {}
        thread_id = raw_kwargs.pop(_THREAD_ID_KEY, None)
        if thread_id is not None:
            from world.magic.exceptions import UnknownOwnedThread  # noqa: PLC0415
            from world.magic.services.thread_resonance import (  # noqa: PLC0415
                resolve_owned_thread,
            )

            try:
                service_kwargs["thread"] = resolve_owned_thread(self.caller.sheet_data, thread_id)
            except UnknownOwnedThread as err:
                raise CommandError(err.user_message) from err

        tradition_id = raw_kwargs.pop("tradition_id", None)
        if tradition_id is not None:
            from world.magic.models import Tradition  # noqa: PLC0415

            tradition = Tradition.objects.filter(pk=tradition_id, is_active=True).first()
            if tradition is None:
                msg = f"No active tradition with id {tradition_id}."
                raise CommandError(msg)
            service_kwargs["tradition"] = tradition

        affinity_id = raw_kwargs.pop("target_affinity", None)
        if affinity_id is not None:
            from world.magic.exceptions import UnknownAffinity  # noqa: PLC0415
            from world.magic.services.fall_redemption import (  # noqa: PLC0415
                resolve_target_affinity,
            )

            try:
                service_kwargs["target_affinity"] = resolve_target_affinity(affinity_id)
            except UnknownAffinity as err:
                raise CommandError(err.user_message) from err

        self._move_target_resonance(raw_kwargs, service_kwargs)
        self._move_from_resonance(ritual, raw_kwargs, service_kwargs)
        self._name_imbuing_payer(ritual, service_kwargs)
        self._refuse_incomplete_retune(ritual, service_kwargs)

        service_kwargs.update(raw_kwargs)

        components = self._gather_components()
        return {"ritual": ritual, "components_provided": components, **service_kwargs}

    @staticmethod
    def _name_imbuing_payer(ritual: Any, service_kwargs: dict[str, Any]) -> None:
        """Give a SERVICE-dispatched imbuing rite the resonance that pays (#5123).

        The imbuing service takes ``resonance=``; the player's ``resonance=<id>`` was moved
        under ``target_resonance`` above for the rites that move one, so it is taken back
        here, and a thread named with none is paid from its leading resonance, as the web
        does (``RitualPerformView._resolve_imbuing_kwargs``).
        """
        from world.magic.constants import is_imbuing_ritual  # noqa: PLC0415

        thread = service_kwargs.get("thread")
        if thread is None or not is_imbuing_ritual(
            name=ritual.name, service_function_path=ritual.service_function_path
        ):
            return
        service_kwargs[_RESONANCE_KWARG] = (
            service_kwargs.pop(_TARGET_RESONANCE_KWARG, None) or thread.resonance
        )

    @staticmethod
    def _refuse_incomplete_retune(ritual: Any, service_kwargs: dict[str, Any]) -> None:
        """Give the retune rite's telnet syntax before dispatch when a thread or target is missing.

        The service's own refusals carry no syntax (the web reads them too); here a player
        who left out ``thread=`` or ``resonance=`` is told what to type, and a thread with no
        ``resonance=`` lists where it can go, with the ids. A thread its anchor holds in
        place gets that refusal instead. Nothing has been spent: this runs before the action.
        """
        from world.magic.services.thread_resonance import (  # noqa: PLC0415
            THREAD_RESONANCE_SERVICE_PATH,
            options_sentence,
            thread_resonance_options,
            thread_resonance_refusal,
        )

        if ritual.service_function_path != THREAD_RESONANCE_SERVICE_PATH:
            return
        thread = service_kwargs.get("thread")
        if thread is None:
            msg = "Name the thread to move: thread=<id>."
            raise CommandError(msg)
        if service_kwargs.get(_TARGET_RESONANCE_KWARG) is not None:
            return
        refusal = thread_resonance_refusal(thread)
        if refusal:
            raise CommandError(refusal)
        options = thread_resonance_options(
            thread, service_kwargs.get(_FROM_RESONANCE_KWARG), service_kwargs.get(_AMOUNT_KWARG)
        )
        msg = (
            "Name the resonance to move it to: resonance=<id>. "
            f"{options_sentence(options, with_ids=True)}"
        )
        raise CommandError(msg)

    @staticmethod
    def _move_from_resonance(
        ritual: Any, raw_kwargs: dict[str, int], service_kwargs: dict[str, Any]
    ) -> None:
        """Pop the retune's ``from=`` (alias ``from_resonance=``) and ``amount=`` (#5123).

        Only for the retune rite (``amount=`` means something else on the Rite of Imbuing,
        which never reaches here). ``from`` becomes a Resonance under ``from_resonance``;
        ``amount`` is checked as a whole number of at least 1. An unknown id is refused.
        """
        from world.magic.exceptions import (  # noqa: PLC0415
            ThreadResonanceChangeError,
            UnknownResonance,
        )
        from world.magic.services.thread_resonance import (  # noqa: PLC0415
            THREAD_RESONANCE_SERVICE_PATH,
            resolve_retune_amount,
            resolve_target_resonance,
        )

        if ritual.service_function_path != THREAD_RESONANCE_SERVICE_PATH:
            return
        from_id = raw_kwargs.pop(_FROM_ALIAS_KWARG, None)
        alias_id = raw_kwargs.pop(_FROM_RESONANCE_KWARG, None)
        if from_id is None:
            from_id = alias_id
        try:
            if from_id is not None:
                service_kwargs[_FROM_RESONANCE_KWARG] = resolve_target_resonance(from_id)
            amount = resolve_retune_amount(raw_kwargs.pop(_AMOUNT_KWARG, None))
        except (UnknownResonance, ThreadResonanceChangeError) as err:
            raise CommandError(err.user_message) from err
        if amount is not None:
            service_kwargs[_AMOUNT_KWARG] = amount

    def _move_target_resonance(
        self, raw_kwargs: dict[str, int], service_kwargs: dict[str, Any]
    ) -> None:
        """Pop ``resonance=`` (alias ``target_resonance=``) into ``service_kwargs`` as a Resonance.

        Under the ``target_resonance`` key; nothing when neither was given; an unknown id is
        refused.
        """
        from world.magic.exceptions import UnknownResonance  # noqa: PLC0415
        from world.magic.services.thread_resonance import (  # noqa: PLC0415
            resolve_target_resonance,
        )

        resonance_id = raw_kwargs.pop(_RESONANCE_KWARG, None)
        alias_id = raw_kwargs.pop(_TARGET_RESONANCE_KWARG, None)
        if resonance_id is None:
            resonance_id = alias_id
        if resonance_id is None:
            return
        try:
            service_kwargs[_TARGET_RESONANCE_KWARG] = resolve_target_resonance(resonance_id)
        except UnknownResonance as err:
            raise CommandError(err.user_message) from err

    def _split_name_and_rest(self, args: str) -> tuple[str, str]:
        """Split into ritual name + the raw (unparsed) trailing ``key=value`` text.

        Name resolution must happen before kwarg parsing, since which parser
        applies (int-only vs. the Rite of Honors' free-text one) depends on
        which ritual this is.
        """
        tokens = args.split()
        name_parts: list[str] = []
        rest_start = len(tokens)
        for i, token in enumerate(tokens):
            if "=" in token and not token.startswith("="):
                rest_start = i
                break
            name_parts.append(token)
        name = " ".join(name_parts).strip()
        if not name:
            msg = "Perform which ritual?"
            raise CommandError(msg)
        return name, " ".join(tokens[rest_start:])

    def _parse_int_kwargs(self, rest: str) -> dict[str, int]:
        """Parse trailing ``key=value`` int tokens (every ritual but the Rite of Honors)."""
        kwargs: dict[str, int] = {}
        for token in rest.split():
            if "=" not in token or token.startswith("="):
                msg = "Ritual parameters must come after the ritual name."
                raise CommandError(msg)
            key, _, value = token.partition("=")
            try:
                parsed = int(value)
            except ValueError as exc:
                msg = f"Ritual parameter '{key}' must be a number."
                raise CommandError(msg) from exc
            kwargs[_THREAD_ID_KEY if key == _THREAD_KWARG else key] = parsed
        return kwargs

    def _honors_establishing(self, kv: dict[str, str]) -> bool:
        """Which of the rite's two forms was given, refusing every ambiguous mix.

        Exactly one of ``deed=``/``event=`` selects the branch; giving both or
        neither is refused here, by name, before ``honor_deed`` ever runs (that
        service raises a plain ``ValueError`` for the same shape mistake, which is
        not a player-safe message).
        """
        deed_raw = kv.get("deed", "").strip()
        event_raw = kv.get("event", "").strip()
        if deed_raw and event_raw:
            raise CommandError(_HONORS_BOTH_GIVEN_MSG)
        if not deed_raw and not event_raw:
            raise CommandError(_HONORS_NEITHER_GIVEN_MSG)

        deed_title = kv.get("deed_title", "").strip()
        if deed_title and not event_raw:
            raise CommandError(_HONORS_DEED_TITLE_WITHOUT_EVENT_MSG)

        establishing = bool(event_raw)
        usage = _HONORS_ESTABLISH_USAGE if establishing else _HONORS_AMPLIFY_USAGE
        required = (
            kv.get("honoree", "").strip(),
            kv.get("title", "").strip(),
            kv.get("body", "").strip(),
        )
        if not all(required):
            raise CommandError(usage)
        if establishing and not deed_title:
            raise CommandError(usage)
        return establishing

    def _resolve_honoree(self, honoree_name: str) -> Any:
        """Resolve the honoree by exact (case-insensitive) Persona name, globally.

        Never room-scoped: honoring is explicitly unrestricted by life-state or
        presence, so a posthumous honoree may be off-scene or dead. Persona names
        are NOT globally unique (``unique_persona_name_per_character`` is
        per-character, #3466 whole-branch-review I3), so more than one match is
        refused with a disambiguation message rather than silently picking the
        first - a paid, irreversible rite is the wrong place to guess.
        """
        from world.scenes.known_faces import faces_named  # noqa: PLC0415

        matches = faces_named(honoree_name)
        if not matches:
            msg = f"No one named '{honoree_name}' is known to have any deeds."
            raise CommandError(msg)
        if len(matches) > 1:
            msg = (
                f"More than one persona is named '{honoree_name}', so a GM will need to "
                "resolve this by id."
            )
            raise CommandError(msg)
        return matches[0]

    def _honors_amplify_payload(self, deed_raw: str, honoree_persona: Any) -> dict[str, Any]:
        """Amplify-branch fields, refusing a honoree that is not the deed's own.

        The amplify service call ignores ``honoree_persona`` entirely (it honors
        whoever ``deed.persona`` is), so a mismatched ``honoree=`` would otherwise
        silently honor someone other than who was named.
        """
        fields = self._resolve_honors_amplify_fields(deed_raw)
        deed = fields["deed"]
        if deed.persona_id != honoree_persona.pk:
            msg = (
                f"Deed #{deed.pk} belongs to {deed.persona.name}, not "
                f"{honoree_persona.name}. honoree= must name the deed's own persona."
            )
            raise CommandError(msg)
        return fields

    def _resolve_honors_args(self, ritual: Ritual, rest: str) -> dict[str, Any]:
        """Parse the Rite of Honors' two forms (#3466):

        - amplify: ``honoree=<name> deed=<id> title=<text> body=<text>``
        - establish: ``honoree=<name> event=<id> deed_title=<text> title=<text>
          body=<text>``

        Exactly one of ``deed=``/``event=`` selects the branch; giving both or
        neither is refused here, by name, before ``honor_deed`` ever runs (that
        service raises a plain ``ValueError`` for the same shape mistake, which
        is not a player-safe message). Honoree resolves by exact (case-insensitive)
        Persona name, globally — never room-scoped — because honoring is explicitly
        unrestricted by life-state or presence (a posthumous honoree may be
        off-scene or dead). Persona names are NOT globally unique
        (``unique_persona_name_per_character`` is per-character, #3466
        whole-branch-review I3), so more than one match is refused with a
        disambiguation message rather than silently picking the first
        (this repo's no-implicit-first-item-selection rule) — a paid, irreversible
        rite is exactly the wrong place to guess. On the amplify branch, the
        resolved ``honoree_persona`` must match the resolved deed's own persona:
        the amplify service call ignores ``honoree_persona`` entirely (it honors
        whoever ``deed`` belongs to), so a mismatched ``honoree=`` would otherwise
        silently honor someone other than who was named — refused here instead.
        ``knows_deed``/``AlreadyHonoredError``/``NotPresentToEstablishError``/etc
        inside ``honor_deed`` itself are the real eligibility gates; this only
        resolves names/ids to rows and enforces which form was given.
        """
        kv, _flags = parse_kv_and_flags(
            rest, multiword_keys=_HONORS_MULTIWORD_KEYS, known_flags=frozenset()
        )
        establishing = self._honors_establishing(kv)
        honoree_persona = self._resolve_honoree(kv.get("honoree", "").strip())

        result: dict[str, Any] = {
            "ritual": ritual,
            "honoree_persona": honoree_persona,
            "journal_title": kv.get("title", "").strip(),
            "journal_body": kv.get("body", "").strip(),
        }
        if establishing:
            result.update(
                self._resolve_honors_establish_fields(
                    kv.get("event", "").strip(), kv.get("deed_title", "").strip()
                )
            )
        else:
            result.update(self._honors_amplify_payload(kv.get("deed", "").strip(), honoree_persona))
        return result

    def _resolve_honors_amplify_fields(self, deed_raw: str) -> dict[str, Any]:
        """Resolve ``deed=<id>`` to a ``LegendEntry`` for the amplify branch."""
        from world.societies.models import LegendEntry  # noqa: PLC0415

        try:
            deed_id = int(deed_raw)
        except ValueError as exc:
            msg = "Deed id must be a number."
            raise CommandError(msg) from exc
        deed = LegendEntry.objects.filter(pk=deed_id).first()
        if deed is None:
            msg = f"No deed found with id {deed_id}."
            raise CommandError(msg)
        return {"deed": deed}

    def _resolve_honors_establish_fields(self, event_raw: str, deed_title: str) -> dict[str, Any]:
        """Resolve ``event=<id>`` to a ``LegendEvent`` for the establish branch."""
        from world.societies.models import LegendEvent  # noqa: PLC0415

        try:
            event_id = int(event_raw)
        except ValueError as exc:
            msg = "Event id must be a number."
            raise CommandError(msg) from exc
        event = LegendEvent.objects.filter(pk=event_id).first()
        if event is None:
            msg = f"No event found with id {event_id}."
            raise CommandError(msg)
        return {"event": event, "deed_title": deed_title}

    def _gather_components(self) -> list[Any]:
        """Collect ItemInstance rows for the caller's carried items."""
        components = []
        for obj in self.caller.contents:
            instance = obj.item_instance_or_none
            if instance is not None:
                components.append(instance)
        return components

    def _parse_session_id(self, rest: str, usage_msg: str) -> int:
        """Parse the first token of ``rest`` as an integer session pk."""
        rest = rest.strip()
        if not rest:
            raise CommandError(usage_msg)
        try:
            return int(rest.split()[0])
        except ValueError as exc:
            msg = f"Session ID must be a number. {usage_msg}"
            raise CommandError(msg) from exc
