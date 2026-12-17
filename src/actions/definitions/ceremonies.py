"""Ceremony actions (#2289): open, offering, speech, finish, abandon.

Thin wrappers over ``world.ceremonies.services`` — telnet (``ceremony``
command family) and web endpoints converge here via ``action.run()``. Also
includes the #2393 seance-offer response pair, account-authorized so a
retired honoree's player (who may have no puppeted character at all) can
answer.
"""

from dataclasses import dataclass
from typing import Any, ClassVar

from evennia.objects.models import ObjectDB

from actions.base import Action, ActionResult
from actions.errors import not_found
from actions.inputs.kinds import InputKind, Record, Target, Tool
from actions.inputs.shapes import FaceScope, ItemSeen, KnownFace, NamedRow, Shape
from actions.kwarg_parsing import id_kwarg
from actions.prerequisites import Prerequisite
from actions.types import ActionContext, TargetType
from world.ceremonies.constants import CeremonyTypeKey
from world.societies.houses.models import Title
from world.worship.models import WorshippedBeing, WorshipRite

_ERR_WHICH_OFFER = "Which offer? Provide an offer id."
_ERR_NO_ACCOUNT = "No account to answer for."


def _actor_sheet(actor: ObjectDB):
    from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

    try:
        return actor.sheet_data
    except (AttributeError, ObjectDoesNotExist):
        return None


def _actor_persona(actor: ObjectDB):
    from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    sheet = _actor_sheet(actor)
    if sheet is None:
        return None
    try:
        return active_persona_for_sheet(sheet)
    except ObjectDoesNotExist:
        return None


def _room_profile(actor: ObjectDB):
    from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

    location = actor.location
    if location is None:
        return None
    try:
        return location.room_profile
    except (AttributeError, ObjectDoesNotExist):
        return None


def _open_ceremony_here(actor: ObjectDB):
    from world.ceremonies.constants import CeremonyStatus  # noqa: PLC0415
    from world.ceremonies.models import Ceremony  # noqa: PLC0415

    profile = _room_profile(actor)
    if profile is None:
        return None
    return Ceremony.objects.filter(location=profile, status=CeremonyStatus.OPEN).first()


def _require_officiant(actor: ObjectDB):
    """The OPEN ceremony here, if the actor officiates it; else (None, error)."""
    ceremony = _open_ceremony_here(actor)
    if ceremony is None:
        return None, ActionResult(success=False, message="No ceremony is underway here.")
    persona = _actor_persona(actor)
    if persona is None or persona.pk != ceremony.officiant_id:
        return None, ActionResult(
            success=False, message="Only the officiant may direct the ceremony."
        )
    return ceremony, None


def _resolve_sheet_by_name(actor: ObjectDB, name: str):
    from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

    from world.scenes.known_faces import person_named_anywhere  # noqa: PLC0415

    target, _face = person_named_anywhere(actor, name, quiet=True)
    if target is None:
        return None
    try:
        return target.sheet_data
    except (AttributeError, ObjectDoesNotExist):
        return None


def _resolve_open_actor(actor: ObjectDB):
    """(persona, profile, error) — the officiant's persona + the room they stand in."""
    persona = _actor_persona(actor)
    if persona is None:
        return (
            None,
            None,
            ActionResult(success=False, message="You have no persona to officiate as."),
        )
    profile = _room_profile(actor)
    if profile is None:
        return None, None, ActionResult(success=False, message="This place cannot host a ceremony.")
    return persona, profile, None


def _own_face_named(name: str):
    """The PRIMARY face called ``name``, whatever its character wears: a known face (#5403)."""
    from world.scenes.constants import PersonaType  # noqa: PLC0415
    from world.scenes.known_faces import listed_faces_named  # noqa: PLC0415

    return next(
        (f for f in listed_faces_named(name) if f.persona_type == PersonaType.PRIMARY), None
    )


def _resolve_face_by_name(actor: ObjectDB, name: str, *, type_key: str):
    """The face ``name`` calls up: the one of that name, else the face worn (#5403).

    A rite for the dead also reaches a character by their own face's name when no one is
    seen by it: the dead may lie masked.
    """
    from world.ceremonies.constants import CeremonyTypeKey  # noqa: PLC0415
    from world.scenes.known_faces import faces_named  # noqa: PLC0415
    from world.scenes.name_search import worn_persona_of_sheet  # noqa: PLC0415

    sheet = _resolve_sheet_by_name(actor, name)
    if sheet is None:
        if type_key in (CeremonyTypeKey.FUNERAL, CeremonyTypeKey.SEANCE):
            return _own_face_named(name)
        return None
    named = (face for face in faces_named(name) if face.character_sheet_id == sheet.pk)
    return next(named, None) or worn_persona_of_sheet(sheet)


@dataclass(frozen=True)
class CeremonyHonoree(Shape):
    """A face a ceremony honors, by the name it is called (#5403).

    A name finds whom the actor's own game-wide search finds, else a listed face, and the
    face is the one called so, else the face worn. A rite for the dead also reaches a character
    by their own face's name when no one is seen by it: the dead may lie masked. ``type_key``
    is the rite's type; None reads the type of the ceremony open where the actor stands, for a
    speech that names an honoree. The value is the ``Persona``.
    """

    type_key: str | None = None
    web_suffixes: ClassVar[tuple[str, ...]] = ("persona_id",)

    def _type(self, actor: ObjectDB) -> str:
        if self.type_key is not None:
            return self.type_key
        ceremony = _open_ceremony_here(actor)
        return "" if ceremony is None else ceremony.ceremony_type.key

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        from world.scenes.known_faces import known_persona  # noqa: PLC0415
        from world.scenes.models import Persona  # noqa: PLC0415

        return isinstance(value, Persona) and known_persona(value.pk) is not None

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        if not text.strip():
            return []
        face = _resolve_face_by_name(actor, text.strip(), type_key=self._type(actor))
        return [] if face is None else [face]

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        from world.scenes.known_faces import known_persona  # noqa: PLC0415

        return known_persona(id_kwarg(raw_id))


def _active_beings(_actor: ObjectDB) -> Any:
    return WorshippedBeing.objects.filter(is_active=True)


def _active_rites(_actor: ObjectDB) -> Any:
    return WorshipRite.objects.filter(is_active=True)


def _all_titles(_actor: ObjectDB) -> Any:
    return Title.objects.all()


def _being_input() -> Record:
    """``=<being>``: whom the rite is performed in the name of, else the public worship."""
    return Record(NamedRow(WorshippedBeing, _active_beings), optional=True)


def _honoree_inputs(type_key: str, *, optional: bool = True) -> dict[str, InputKind]:
    """The honorees a rite of ``type_key`` names, and the being it is performed for."""
    return {
        "honorees": Target(CeremonyHonoree(type_key), optional=optional, many=True),
        "being": _being_input(),
    }


@dataclass
class OpenCeremonyAction(Action):
    """Open a ceremony recognizing honorees (``ceremony/<type> names[=<being>]``).

    Kwargs: ``type_key`` (the rite's type, which each per-type subclass sets), ``honorees``
    (the faces honored), ``being`` (the being it is performed for, else the public worship),
    ``title`` (a coronation's title) and ``rite`` (a tier 3 rite's row).
    """

    key: str = "ceremony_open"
    name: str = "Open Ceremony"
    icon: str = "candle"
    category: str = "ceremonies"
    target_type: TargetType = TargetType.SELF
    type_key: str = ""

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from core_management.permissions import is_staff_observer  # noqa: PLC0415
        from world.ceremonies.services import CeremonyError, open_ceremony  # noqa: PLC0415

        persona, profile, error = _resolve_open_actor(actor)
        if error is not None:
            return error

        being = kwargs.get("being")
        rite = kwargs.get("rite")
        if rite is not None and being is not None and rite.being_id != being.pk:
            return ActionResult(success=False, message=not_found(rite.name))
        try:
            ceremony = open_ceremony(
                officiant_persona=persona,
                type_key=kwargs.get("type_key") or self.type_key,
                honoree_faces=list(kwargs.get("honorees") or []),
                location_profile=profile,
                being=being,
                title=kwargs.get("title"),
                is_staff_fiat=is_staff_observer(actor),
                worship_rite=rite,
            )
        except CeremonyError as exc:
            return ActionResult(success=False, message=exc.user_message)
        what = (
            ceremony.worship_rite.name
            if ceremony.worship_rite_id is not None
            else f"a {ceremony.ceremony_type.name.lower()}"
        )
        return ActionResult(
            success=True,
            message=f"You open {what} in the name of {ceremony.presented_being.name}.",
        )


@dataclass
class OpenFuneralAction(OpenCeremonyAction):
    """Open a funeral for the dead (``ceremony/funeral``)."""

    key: str = "ceremony_funeral"
    name: str = "Open Funeral"
    type_key: str = CeremonyTypeKey.FUNERAL
    inputs: ClassVar[dict[str, InputKind]] = _honoree_inputs(CeremonyTypeKey.FUNERAL)


@dataclass
class OpenBlessingAction(OpenCeremonyAction):
    """Open a blessing (``ceremony/blessing``)."""

    key: str = "ceremony_blessing"
    name: str = "Open Blessing"
    type_key: str = CeremonyTypeKey.BLESSING
    inputs: ClassVar[dict[str, InputKind]] = _honoree_inputs(CeremonyTypeKey.BLESSING)


@dataclass
class OpenSermonAction(OpenCeremonyAction):
    """Open a sermon (``ceremony/sermon``)."""

    key: str = "ceremony_sermon"
    name: str = "Open Sermon"
    type_key: str = CeremonyTypeKey.SERMON
    inputs: ClassVar[dict[str, InputKind]] = _honoree_inputs(CeremonyTypeKey.SERMON)


@dataclass
class OpenWeddingAction(OpenCeremonyAction):
    """Open a wedding: both spouses must consent (``ceremony/wedding``)."""

    key: str = "ceremony_wedding"
    name: str = "Open Wedding"
    type_key: str = CeremonyTypeKey.WEDDING
    inputs: ClassVar[dict[str, InputKind]] = _honoree_inputs(CeremonyTypeKey.WEDDING)


@dataclass
class OpenConversionAction(OpenCeremonyAction):
    """Open a conversion rite: the convert must accept (``ceremony/conversion``)."""

    key: str = "ceremony_conversion"
    name: str = "Open Conversion"
    type_key: str = CeremonyTypeKey.CONVERSION
    inputs: ClassVar[dict[str, InputKind]] = _honoree_inputs(CeremonyTypeKey.CONVERSION)


@dataclass
class OpenCoronationAction(OpenCeremonyAction):
    """Solemnize an already-held title (``ceremony/coronation``). The ``=`` names the title."""

    key: str = "ceremony_coronation"
    name: str = "Open Coronation"
    type_key: str = CeremonyTypeKey.CORONATION
    inputs: ClassVar[dict[str, InputKind]] = {
        "honorees": Target(CeremonyHonoree(CeremonyTypeKey.CORONATION), many=True),
        "title": Record(NamedRow(Title, _all_titles)),
    }


@dataclass
class OpenRiteAction(OpenCeremonyAction):
    """Hold a tier 3 worship rite (``ceremony/rite``). Its name comes first, then honorees."""

    key: str = "ceremony_rite"
    name: str = "Open Rite"
    type_key: str = CeremonyTypeKey.RITE
    inputs: ClassVar[dict[str, InputKind]] = {
        "rite": Record(NamedRow(WorshipRite, _active_rites)),
        **_honoree_inputs(CeremonyTypeKey.RITE),
    }


@dataclass
class CeremonyOfferingAction(Action):
    """Sacrifice items to the rite (``ceremony/offering <item>[,…]``)."""

    key: str = "ceremony_offering"
    name: str = "Make Offering"
    icon: str = "flame"
    category: str = "ceremonies"
    target_type: TargetType = TargetType.SELF

    # What the officiant gives up: items in her hands or on the ground, by name or number.
    inputs: ClassVar[dict[str, InputKind]] = {"items": Tool(ItemSeen("", None), many=True)}

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.ceremonies.services import CeremonyError, record_offering  # noqa: PLC0415

        ceremony, error = _require_officiant(actor)
        if error is not None:
            return error
        try:
            offerings = record_offering(ceremony=ceremony, item_instances=kwargs["items"])
        except CeremonyError as exc:
            return ActionResult(success=False, message=exc.user_message)
        names = ", ".join(o.item_name for o in offerings)
        return ActionResult(success=True, message=f"The offering is consumed: {names}.")


@dataclass
class CeremonySpeechAction(Action):
    """Recognize a speaker (``ceremony/speech <name>[=<honoree>]``)."""

    key: str = "ceremony_speech"
    name: str = "Recognize Speaker"
    icon: str = "scroll"
    category: str = "ceremonies"
    target_type: TargetType = TargetType.SELF

    # The speaker, wherever she is, and optionally the honoree the speech is for.
    inputs: ClassVar[dict[str, InputKind]] = {
        "speaker": Target(KnownFace(FaceScope.ANYWHERE)),
        "honoree": Target(CeremonyHonoree(), optional=True),
    }

    @staticmethod
    def _resolve_speech_parts(actor: ObjectDB, ceremony, kwargs: dict):
        """Resolve (speaker_persona, target_honoree, error) for the speech."""
        from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

        from world.scenes.services import (  # noqa: PLC0415
            active_persona_for_sheet,
            faces_known_as,
        )

        try:
            speaker_persona = active_persona_for_sheet(kwargs["speaker"].character.sheet_data)
        except (AttributeError, ObjectDoesNotExist):
            return (
                None,
                None,
                ActionResult(success=False, message="They have no persona to speak as."),
            )
        target_honoree = None
        face = kwargs.get("honoree")
        if face is not None:
            # By face (#5403), or one the officiant has linked to it.
            target_honoree = ceremony.honorees.filter(
                honoree_persona_id__in=faces_known_as(_actor_sheet(actor), face)
            ).first()
            if target_honoree is None:
                return (
                    None,
                    None,
                    ActionResult(
                        success=False,
                        message=f"'{face.name}' is not honored by this rite.",
                    ),
                )
        return speaker_persona, target_honoree, None

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.ceremonies.services import CeremonyError, record_speech  # noqa: PLC0415

        ceremony, error = _require_officiant(actor)
        if error is not None:
            return error

        speaker_persona, target_honoree, error = self._resolve_speech_parts(actor, ceremony, kwargs)
        if error is not None:
            return error
        try:
            speech = record_speech(
                ceremony=ceremony,
                speaker_persona=speaker_persona,
                target_honoree=target_honoree,
            )
        except CeremonyError as exc:
            return ActionResult(success=False, message=exc.user_message)
        # ``speech.speaker.name``, never ``str(persona)`` ("Marrow (Primary)").
        return ActionResult(
            success=True,
            message=f"{speech.speaker.name} is recognized before the gathering.",
        )


@dataclass
class FinishCeremonyAction(Action):
    """Conclude the rite and tally its honors (``ceremony/finish``)."""

    key: str = "ceremony_finish"
    name: str = "Conclude Ceremony"
    icon: str = "bell"
    category: str = "ceremonies"
    target_type: TargetType = TargetType.SELF

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.ceremonies.services import CeremonyError, finish_ceremony  # noqa: PLC0415

        ceremony, error = _require_officiant(actor)
        if error is not None:
            return error
        # #2361 — a self-officiated CONVERSION's heart-vs-lip-service choice
        # (Ratified amendment #2). Ignored for every other ceremony type, and
        # ignored for a PC-officiated conversion (the convert's own accept
        # already recorded it). Defaults to sincere when unspecified.
        sincere = kwargs.get("sincere")
        try:
            finished = finish_ceremony(
                ceremony=ceremony, sincere=None if sincere is None else bool(sincere)
            )
        except CeremonyError as exc:
            return ActionResult(success=False, message=exc.user_message)
        message = "The rite concludes; its honors are spoken and recorded."
        favor = finished.officiant_favor
        data: dict[str, Any] = {"officiant_favor": 0, "owed_paid": 0}
        if favor is not None:
            data = {"officiant_favor": favor.credited, "owed_paid": favor.owed_paid}
            earned = f"+{favor.credited} favor with {ceremony.being.name}"
            if favor.owed_paid:
                earned += f", and {favor.owed_paid} base favor paid what you owe"
            message += f" As officiant you earn {earned}."
        return ActionResult(success=True, message=message, data=data)


@dataclass
class AbandonCeremonyAction(Action):
    """Abandon the rite unfinished — awards nothing (``ceremony/abandon``)."""

    key: str = "ceremony_abandon"
    name: str = "Abandon Ceremony"
    icon: str = "candle-off"
    category: str = "ceremonies"
    target_type: TargetType = TargetType.SELF

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from core_management.permissions import is_staff_observer  # noqa: PLC0415
        from world.ceremonies.services import CeremonyError, abandon_ceremony  # noqa: PLC0415

        ceremony = _open_ceremony_here(actor)
        if ceremony is None:
            return ActionResult(success=False, message="No ceremony is underway here.")
        persona = _actor_persona(actor)
        is_officiant = persona is not None and persona.pk == ceremony.officiant_id
        if not is_officiant and not is_staff_observer(actor):
            return ActionResult(
                success=False, message="Only the officiant or staff may abandon the ceremony."
            )
        try:
            abandon_ceremony(ceremony=ceremony)
        except CeremonyError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(success=True, message="The rite is left unfinished.")


@dataclass
class ShowCeremonyAction(Action):
    """Show the rite underway here (``ceremony``): its type, being, officiant and tallies."""

    key: str = "ceremony_show"
    name: str = "Show Ceremony"
    icon: str = "candle"
    category: str = "ceremonies"
    target_type: TargetType = TargetType.SELF

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        ceremony = _open_ceremony_here(actor)
        if ceremony is None:
            return ActionResult(success=True, message="No ceremony is underway here.")
        # Names, never ``str()``: a sheet reads "Sheet for Hobb" and a persona
        # "Ysmay (Primary)" (#3657 tranche 16).
        honorees = ", ".join(
            h.shown_name for h in ceremony.honorees.select_related("honoree_persona")
        )
        lines = [
            f"{ceremony.ceremony_type.name} — in the name of {ceremony.presented_being.name}",
            f"Officiant: {ceremony.officiant.name}",
        ]
        if honorees:
            lines.append(f"Honoring: {honorees}")
        lines.append(f"Offerings: {ceremony.offerings.count()}")
        lines.append(f"Speeches: {ceremony.speeches.count()}")
        return ActionResult(success=True, message="\n".join(lines))


@dataclass
class _SeanceOfferActionBase(Action):
    """Shared account-authorized shape for seance-offer accept/decline (#2393).

    Mirrors ``actions/definitions/dramatic_moments.py``'s account-authorized
    pattern — the offer's own player may have no puppeted character at all (a
    retired honoree), so this takes an ``account`` kwarg and accepts
    ``actor=None`` through ``run()``.
    """

    category: str = "ceremonies"
    target_type: TargetType = TargetType.SELF

    def get_prerequisites(self) -> list["Prerequisite"]:
        return []


def _seance_offer_or_none(offer_id: Any):
    from world.ceremonies.models import SeanceManifestationOffer  # noqa: PLC0415

    if offer_id is None:
        return None
    try:
        return SeanceManifestationOffer.objects.select_related(
            "ceremony_honoree__ceremony", "ceremony_honoree__honoree_sheet"
        ).get(pk=int(offer_id))
    except (SeanceManifestationOffer.DoesNotExist, ValueError, TypeError):
        return None


@dataclass
class RespondSeanceOfferAction(_SeanceOfferActionBase):
    """Accept or decline a pending seance manifestation offer (#2393).

    Expects kwargs: ``offer_id`` (int), ``account`` (AccountDB), ``accept`` (bool).
    """

    key: str = "seance_offer_respond"
    name: str = "Respond to Seance Offer"
    icon: str = "ghost"

    def execute(
        self, actor: ObjectDB | None, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.ceremonies.services import (  # noqa: PLC0415
            SeanceOfferError,
            respond_to_seance_offer,
        )

        offer = _seance_offer_or_none(kwargs.get("offer_id"))
        if offer is None:
            return ActionResult(success=False, message=_ERR_WHICH_OFFER)
        account = kwargs.get("account")
        if account is None:
            return ActionResult(success=False, message=_ERR_NO_ACCOUNT)
        accept = bool(kwargs.get("accept"))
        try:
            respond_to_seance_offer(offer, account=account, accept=accept)
        except SeanceOfferError as exc:
            return ActionResult(success=False, message=exc.user_message)
        verb = "answer" if accept else "decline"
        return ActionResult(
            success=True,
            message=f"You {verb} the seance's call.",
            data={"offer_id": offer.pk, "status": offer.status},
        )


def _conversion_offer_or_none(offer_id: Any):
    from world.ceremonies.models import WorshipConversionOffer  # noqa: PLC0415

    if offer_id is None:
        return None
    try:
        return WorshipConversionOffer.objects.select_related(
            "ceremony_honoree__ceremony", "ceremony_honoree__honoree_sheet"
        ).get(pk=int(offer_id))
    except (WorshipConversionOffer.DoesNotExist, ValueError, TypeError):
        return None


@dataclass
class RespondConversionOfferAction(_SeanceOfferActionBase):
    """Accept or decline a pending public-conversion offer (#2361, Ratified amendment #1a).

    Expects kwargs: ``offer_id`` (int), ``account`` (AccountDB), ``accept`` (bool),
    and — only meaningful when ``accept`` is True — ``sincere`` (bool, the
    heart-vs-lip-service choice, Ratified amendment #2; defaults True).
    """

    key: str = "conversion_offer_respond"
    name: str = "Respond to Conversion Offer"
    icon: str = "candle"

    def execute(
        self, actor: ObjectDB | None, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.ceremonies.services import (  # noqa: PLC0415
            ConversionOfferError,
            respond_to_conversion_offer,
        )

        offer = _conversion_offer_or_none(kwargs.get("offer_id"))
        if offer is None:
            return ActionResult(success=False, message=_ERR_WHICH_OFFER)
        account = kwargs.get("account")
        if account is None:
            return ActionResult(success=False, message=_ERR_NO_ACCOUNT)
        accept = bool(kwargs.get("accept"))
        sincere = kwargs.get("sincere")
        try:
            respond_to_conversion_offer(
                offer,
                account=account,
                accept=accept,
                sincere=True if sincere is None else bool(sincere),
            )
        except ConversionOfferError as exc:
            return ActionResult(success=False, message=exc.user_message)
        verb = "accept" if accept else "decline"
        return ActionResult(
            success=True,
            message=f"You {verb} the offered conversion.",
            data={"offer_id": offer.pk, "status": offer.status},
        )


def _wedding_consent_offer_or_none(offer_id: Any):
    from world.ceremonies.models import WeddingConsentOffer  # noqa: PLC0415

    if offer_id is None:
        return None
    try:
        return WeddingConsentOffer.objects.select_related(
            "ceremony_honoree__ceremony", "ceremony_honoree__honoree_sheet"
        ).get(pk=int(offer_id))
    except (WeddingConsentOffer.DoesNotExist, ValueError, TypeError):
        return None


@dataclass
class RespondWeddingConsentOfferAction(_SeanceOfferActionBase):
    """Accept or decline a pending wedding consent offer (#2358).

    Expects kwargs: ``offer_id`` (int), ``account`` (AccountDB), ``accept`` (bool).
    Mirrors ``RespondSeanceOfferAction`` — account-authorized, since the
    consenting spouse may not be the officiant nor even co-located.
    """

    key: str = "wedding_consent_respond"
    name: str = "Respond to Wedding Consent"
    icon: str = "rings"

    def execute(
        self, actor: ObjectDB | None, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.ceremonies.services import (  # noqa: PLC0415
            SeanceOfferError,
            respond_to_wedding_consent_offer,
        )

        offer = _wedding_consent_offer_or_none(kwargs.get("offer_id"))
        if offer is None:
            return ActionResult(success=False, message=_ERR_WHICH_OFFER)
        account = kwargs.get("account")
        if account is None:
            return ActionResult(success=False, message=_ERR_NO_ACCOUNT)
        accept = bool(kwargs.get("accept"))
        try:
            respond_to_wedding_consent_offer(offer, account=account, accept=accept)
        except SeanceOfferError as exc:
            return ActionResult(success=False, message=exc.user_message)
        verb = "accept" if accept else "decline"
        return ActionResult(
            success=True,
            message=f"You {verb} the wedding.",
            data={"offer_id": offer.pk, "status": offer.status},
        )
