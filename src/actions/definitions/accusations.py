"""Player-authored false-scandal minting — the frame-job surface (#1825).

``MintAccusationAction`` (key ``mint_accusation``) lets a player author an ACCUSATION Secret
about *another* character — a false scandal that mints heat/reputation like a true one until
disproven. It is gated by the target's ``hostile`` antagonism consent category (via the #2170
consent tree): a played target must have opted into being antagonised; an NPC is always
frameable. The mint itself reuses ``world.secrets.services.mint_accusation``; falsity stays
emergent (divergence between the alleged deed and truth, never a stored flag).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.base import Action
from actions.constants import ActionCategory
from actions.definitions.secret_shapes import NumberedSecret
from actions.errors import NOT_IN_ROOM_MESSAGE, TARGET_MISSING_MESSAGE
from actions.inputs.kinds import InputKind, Pair, PairValue, Record, Target, Text
from actions.inputs.shapes import FaceScope, KnownFace, NamedRow
from actions.types import PersonInput, TargetType

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext, ActionResult
    from world.secrets.models import Secret


@dataclass(frozen=True)
class CrimeKindNamed(NamedRow):
    """A crime kind by its name or its slug (``theft``), or by its number."""

    def _names(self, row: Any) -> list[str]:
        return [row.name, row.slug]


def crime_kinds() -> NamedRow:
    """The crime kinds a character may accuse another of: every kind the law knows."""
    from world.justice.models import CrimeKind  # noqa: PLC0415

    return CrimeKindNamed(CrimeKind, lambda _actor: CrimeKind.objects.all())


# The accused is the face named, worn now or not: a record about a person (``faces_named``).
_ACCUSED = KnownFace(FaceScope.RECORD)


def known_secrets_of(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
    **secret_filters: Any,
) -> list[Secret]:
    """The secrets this character has come into (recent first), optionally filtered."""
    from world.roster.models import RosterEntry  # noqa: PLC0415
    from world.secrets.services import known_secrets_for  # noqa: PLC0415

    sheet = actor.character_sheet
    if sheet is None:
        return []
    try:
        entry = sheet.roster_entry
    except RosterEntry.DoesNotExist:
        return []
    held = known_secrets_for(entry)
    if secret_filters:
        held = held.filter(**secret_filters)
    return [knowledge.secret for knowledge in held]


def refutable_secrets(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> list[Secret]:
    """The ACCUSATION secrets this character has come into (recent first)."""
    from world.secrets.constants import SecretProvenance  # noqa: PLC0415

    return known_secrets_of(actor, secret__provenance=SecretProvenance.ACCUSATION)


def denounceable_secrets(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> list[Secret]:
    """The proven-fabrication authorship facts this character has come into."""
    from world.justice.models import AccusationNullification  # noqa: PLC0415

    return [
        secret
        for secret in known_secrets_of(actor)
        if AccusationNullification.objects.filter(authorship_secret=secret).exists()
    ]


@dataclass
class MintAccusationAction(Action):
    """Author a false accusation (ACCUSATION Secret) about a consenting target (#1825)."""

    key: str = "mint_accusation"
    name: str = "Accuse"
    icon: str = "scroll"
    category: str = "social"
    action_category: ActionCategory = ActionCategory.SOCIAL
    target_type: TargetType = TargetType.SINGLE
    # The accusation is about the face named, worn now or not, and nothing it hands back ties
    # that face to the character behind it, so any face may be named (#5403).
    persona_target_kwargs: ClassVar[frozenset[str]] = frozenset()

    # The face accused, and the claim: the web sends the face as ``target_persona_id``.
    inputs: ClassVar[dict[str, InputKind]] = {
        "target": Target(_ACCUSED),
        "content": Text(),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from actions.types import ActionResult as _ActionResult  # noqa: PLC0415
        from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415
        from world.secrets.constants import SecretLevel  # noqa: PLC0415
        from world.secrets.services import (  # noqa: PLC0415
            SecretError,
            accusation_permitted,
            mint_accusation,
        )

        content = (kwargs.get("content") or "").strip()
        if not content:
            return _ActionResult(success=False, message="Accuse them of what? (say the claim)")

        framer_sheet = actor.character_sheet  # type: ignore[attr-defined] — typeclass property
        if framer_sheet is None:
            return _ActionResult(success=False, message="You have no character identity.")

        person = kwargs.get("target")
        if not isinstance(person, PersonInput):
            return _ActionResult(success=False, message=TARGET_MISSING_MESSAGE)
        target_persona = person.persona
        target_sheet = target_persona.character_sheet

        # The target is named by ``persona.name`` on every line here: ``str(persona)``
        # reads "Hobb (Primary)" (#3657 tranche 18).
        if not accusation_permitted(framer_sheet=framer_sheet, target_sheet=target_sheet):
            return _ActionResult(
                success=False,
                message=(
                    f"{target_persona.name} has not opened themselves to being antagonised. "
                    "You can't manufacture a scandal against them."
                ),
            )

        accuser_persona = active_persona_for_sheet(framer_sheet)
        level = kwargs.get("level") or SecretLevel.UNCOMMON_KNOWLEDGE
        try:
            secret = mint_accusation(
                accuser_persona=accuser_persona,
                subject_persona=target_persona,
                content=content,
                level=int(level),
            )
        except SecretError as exc:
            return _ActionResult(success=False, message=exc.user_message)

        return _ActionResult(
            success=True,
            message=f"You mint a scandal against {target_persona.name}. Now to make it stick.",
            data={"secret_id": secret.pk},
        )


@dataclass
class FileCriminalAccusationAction(Action):
    """Author a false accusation that names a crime kind, so the law takes an interest.

    A criminal accusation routes through the justice heat bridge; the bare accusation stays
    reputation-only. This files a *wild* accusation (no real deed underneath), the fragile,
    easily-refuted tier (#1825); anchoring a real deed (an L3 frame) is the evidence-assembly
    path. The crime kind and the claim are one input, typed ``<crime-kind> : <the claim>``.
    """

    key: str = "accuse_of_crime"
    name: str = "Accuse of a crime"
    icon: str = "scroll"
    category: str = "social"
    action_category: ActionCategory = ActionCategory.SOCIAL
    target_type: TargetType = TargetType.SINGLE
    persona_target_kwargs: ClassVar[frozenset[str]] = frozenset()

    # The web sends the crime kind's id and the claim as ``{"crime_kind_id": ..., "content": ...}``.
    inputs: ClassVar[dict[str, InputKind]] = {
        "target": Target(_ACCUSED),
        "crime": Pair(
            Record(crime_kinds(), kwarg_for_web="crime_kind_id"),
            Text(kwarg_for_web="content"),
            optional_second=True,
        ),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from actions.types import ActionResult as _ActionResult  # noqa: PLC0415
        from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415
        from world.secrets.services import accusation_permitted  # noqa: PLC0415

        crime = kwargs.get("crime")
        person = kwargs.get("target")
        if not isinstance(crime, PairValue) or not isinstance(person, PersonInput):
            return _ActionResult(success=False, message=TARGET_MISSING_MESSAGE)
        content = (crime.second or "").strip()
        if not content:
            return _ActionResult(success=False, message="Accuse them of what? (say the claim)")

        framer_sheet = actor.character_sheet  # type: ignore[attr-defined] — typeclass property
        if framer_sheet is None:
            return _ActionResult(success=False, message="You have no character identity.")
        target_persona = person.persona
        if not accusation_permitted(
            framer_sheet=framer_sheet, target_sheet=target_persona.character_sheet
        ):
            return _ActionResult(
                success=False,
                message=(
                    f"{target_persona.name} has not opened themselves to being antagonised. "
                    "You can't manufacture a scandal against them."
                ),
            )
        return _file_accusation_crime(
            actor=actor,
            kwargs=kwargs,
            crime_kind=crime.first,
            accuser_persona=active_persona_for_sheet(framer_sheet),
            target_persona=target_persona,
            content=content,
        )


def _file_accusation_crime(  # noqa: PLR0913
    *,
    actor: ObjectDB,
    kwargs: dict[str, Any],
    crime_kind: Any,
    accuser_persona: Any,
    target_persona: Any,
    content: str,
) -> ActionResult:
    """Route a criminal accusation (a named crime kind) through the justice heat bridge.

    A bare accusation stays reputation-only; this files a *wild* accusation (no real deed
    underneath) — the fragile, easily-refuted tier (#1825).
    """
    from actions.types import ActionResult as _ActionResult  # noqa: PLC0415
    from world.justice.services import (  # noqa: PLC0415
        area_for_room,
        file_criminal_accusation,
    )
    from world.secrets.constants import SecretLevel  # noqa: PLC0415
    from world.secrets.services import SecretError  # noqa: PLC0415

    location = actor.location
    area = area_for_room(location) if location is not None else None
    level = kwargs.get("level") or SecretLevel.WHISPERS
    try:
        secret = file_criminal_accusation(
            accuser_persona=accuser_persona,
            subject_persona=target_persona,
            content=content,
            crime_kind=crime_kind,
            level=int(level),
            area=area,
        )
    except SecretError as exc:
        return _ActionResult(success=False, message=exc.user_message)
    return _ActionResult(
        success=True,
        message=(
            f"You accuse {target_persona.name} of {crime_kind}. Where that's a crime, "
            "the law will start to look their way, until someone disproves it."
        ),
        data={"secret_id": secret.pk},
    )


@dataclass
class SmearAction(Action):
    """The one-move L1 smear — mint an accusation through the rumor mill (#1825).

    Thin over ``world.secrets.gossip.plant_smear``: hub + Gossip skill + the target's
    ``hostile`` consent gate live in the service; the action charges the smear's AP +
    social fatigue (finally making the light tier cost something).
    """

    key: str = "smear_accusation"
    name: str = "Smear"
    icon: str = "comment-slash"
    category: str = "social"
    action_category: ActionCategory = ActionCategory.SOCIAL
    target_type: TargetType = TargetType.SINGLE
    # The accusation is about the face named, worn now or not, and nothing it hands back ties
    # that face to the character behind it, so any face may be named (#5403).
    persona_target_kwargs: ClassVar[frozenset[str]] = frozenset()

    # PLACEHOLDER cost magnitudes — tuned in a later author pass.
    ap_cost: int = 1
    fatigue_cost: int = 1
    fatigue_category: str = ActionCategory.SOCIAL

    # The face smeared, and the claim: the web sends the face as ``target_persona_id``.
    inputs: ClassVar[dict[str, InputKind]] = {
        "target": Target(_ACCUSED),
        "content": Text(),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from actions.types import ActionResult as _ActionResult  # noqa: PLC0415
        from world.secrets.gossip import GossipError, plant_smear  # noqa: PLC0415
        from world.secrets.services import SecretError  # noqa: PLC0415

        content = (kwargs.get("content") or "").strip()
        if not content:
            return _ActionResult(success=False, message="Smear them with what? (say the claim)")
        person = kwargs.get("target")
        if not isinstance(person, PersonInput):
            return _ActionResult(success=False, message=TARGET_MISSING_MESSAGE)
        target_persona = person.persona
        room = actor.location
        if room is None:
            return _ActionResult(success=False, message=NOT_IN_ROOM_MESSAGE)
        try:
            result = plant_smear(actor, target_persona, content, room=room)
        except (GossipError, SecretError) as exc:
            return _ActionResult(success=False, message=exc.user_message)
        if not result.success:
            return _ActionResult(
                success=True,
                message="PLACEHOLDER The rumor dies on your lips; nobody bites.",
            )
        return _ActionResult(
            success=True,
            message=(
                f"PLACEHOLDER You seed a poisonous little rumor about {target_persona.name}. "
                "It's making the rounds."
            ),
            data={"secret_id": result.surfaced_secret_id},
        )


@dataclass
class RefuteAccusationAction(Action):
    """Attack an accusation's credibility at a hub — the consentless defense (#1825).

    Thin over ``world.secrets.gossip.refute_accusation``: hub gating, the knowledge
    requirement, the one-attempt rule, and the partial reputation reversal all live in
    the service. No consent gate — defending the accused is open (the Tom/Bob/Fred rule).
    """

    key: str = "refute_accusation"
    name: str = "Refute"
    icon: str = "scale-balanced"
    category: str = "social"
    action_category: ActionCategory = ActionCategory.SOCIAL
    target_type: TargetType = TargetType.SELF

    # PLACEHOLDER cost magnitudes — tuned in a later author pass.
    ap_cost: int = 1
    fatigue_cost: int = 1
    fatigue_category: str = ActionCategory.SOCIAL

    # The scandal, by its number in ``accuse/refute``'s list; the web sends ``secret_id``.
    inputs: ClassVar[dict[str, InputKind]] = {
        "secret": Record(NumberedSecret(refutable_secrets), kwarg_for_web="secret_id"),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from actions.types import ActionResult as _ActionResult  # noqa: PLC0415
        from world.secrets.gossip import GossipError, refute_accusation  # noqa: PLC0415

        secret = kwargs.get("secret")
        if secret is None:
            return _ActionResult(success=False, message=TARGET_MISSING_MESSAGE)
        room = actor.location
        if room is None:
            return _ActionResult(success=False, message=NOT_IN_ROOM_MESSAGE)
        try:
            result = refute_accusation(actor, secret, room=room)
        except GossipError as exc:
            return _ActionResult(success=False, message=exc.user_message)
        if not result.success:
            return _ActionResult(
                success=True,
                message="PLACEHOLDER Your case fails to land; the rumor keeps its teeth.",
            )
        return _ActionResult(
            success=True,
            message=(
                "PLACEHOLDER You pick the story apart in front of everyone. "
                "Some of the mud washes off its subject."
            ),
            data={"secret_id": secret.pk},
        )


mint_accusation = MintAccusationAction()


@dataclass
class DenounceFramerAction(Action):
    """Turn an unmasked frame back on its author — the consent-gated backfire (#1825).

    Thin over ``world.justice.denounce.denounce_framer``: the nullification-fact,
    knowledge, hub, once-only, and hostile-consent gates all live in the service.
    """

    key: str = "denounce_framer"
    name: str = "Denounce"
    icon: str = "gavel"
    category: str = "social"
    action_category: ActionCategory = ActionCategory.SOCIAL
    target_type: TargetType = TargetType.SELF

    # PLACEHOLDER cost magnitudes — tuned in a later author pass.
    ap_cost: int = 1
    fatigue_cost: int = 1
    fatigue_category: str = ActionCategory.SOCIAL

    # The fabrication, by its number in ``accuse/denounce``'s list; the web sends ``secret_id``.
    inputs: ClassVar[dict[str, InputKind]] = {
        "secret": Record(NumberedSecret(denounceable_secrets), kwarg_for_web="secret_id"),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from actions.types import ActionResult as _ActionResult  # noqa: PLC0415
        from world.justice.denounce import DenounceError, denounce_framer  # noqa: PLC0415

        secret = kwargs.get("secret")
        if secret is None:
            return _ActionResult(success=False, message=TARGET_MISSING_MESSAGE)
        room = actor.location
        if room is None:
            return _ActionResult(success=False, message=NOT_IN_ROOM_MESSAGE)
        try:
            denounce_framer(actor, secret, room=room)
        except DenounceError as exc:
            return _ActionResult(success=False, message=exc.user_message)
        return _ActionResult(
            success=True,
            message=(
                "PLACEHOLDER You lay the fabrication bare before the crowd, "
                "and name the hand that stitched it."
            ),
            data={"secret_id": secret.pk},
        )


@dataclass
class ListRefutableAccusationsAction(Action):
    """List the scandals the actor holds that they could dispute, numbered (#1825)."""

    key: str = "list_refutable_accusations"
    name: str = "Scandals to refute"
    icon: str = "list"
    category: str = "social"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from actions.types import ActionResult as _ActionResult  # noqa: PLC0415

        secrets = refutable_secrets(actor)
        if not secrets:
            return _ActionResult(
                success=True, message="You hold no manufactured scandals worth disputing."
            )
        lines = ["|wScandals you could refute:|n"]
        lines += [f"  {index}. {secret.content}" for index, secret in enumerate(secrets, 1)]
        lines.append("Use |waccuse/refute <#>|n at a social hub to make your case.")
        return _ActionResult(success=True, message="\n".join(lines))


@dataclass
class ListDenounceableFramesAction(Action):
    """List the proven fabrications the actor holds that they could lay at their author's feet."""

    key: str = "list_denounceable_frames"
    name: str = "Framers to denounce"
    icon: str = "list"
    category: str = "social"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from actions.types import ActionResult as _ActionResult  # noqa: PLC0415

        secrets = denounceable_secrets(actor)
        if not secrets:
            return _ActionResult(
                success=True, message="You hold no proven fabrications to lay at anyone's feet."
            )
        lines = ["|wFramers you could denounce:|n"]
        lines += [f"  {index}. {secret.content}" for index, secret in enumerate(secrets, 1)]
        lines.append("Use |waccuse/denounce <#>|n at a social hub to name them.")
        return _ActionResult(success=True, message="\n".join(lines))
