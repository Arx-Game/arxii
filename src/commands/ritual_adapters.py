"""Per-ritual draft/join adapter registry.

Translates flat ``key=value`` tokens (parsed generically by ``CmdRitual._handle_draft``
/ ``_handle_join``) into the typed ``DraftParse``/``JoinParse`` structures that the
session services expect. Adapters are keyed on the ritual's ``service_function_path``.

The base ``RitualDraftAdapter`` returns empty parses — non-adapted rituals draft and
join with no extra kwargs or references, exactly as the generic path did before.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from commands.exceptions import CommandError
from world.magic.types.sessions import RitualSessionReferenceSpec

if TYPE_CHECKING:
    from world.covenants.models import Covenant
    from world.magic.models.rituals import Ritual
    from world.magic.models.sessions import RitualSession


# ---------------------------------------------------------------------------
# Parse result dataclasses
# ---------------------------------------------------------------------------


@dataclass
class DraftParse:
    """Parsed draft tokens ready for ``draft_session(...)``."""

    session_kwargs: dict[str, Any] = field(default_factory=dict)
    session_references: list[RitualSessionReferenceSpec] = field(default_factory=list)
    initiator_participant_kwargs: dict[str, Any] = field(default_factory=dict)
    initiator_references: list[RitualSessionReferenceSpec] = field(default_factory=list)


@dataclass
class JoinParse:
    """Parsed join tokens ready for ``accept_session(...)``."""

    participant_kwargs: dict[str, Any] = field(default_factory=dict)
    references: list[RitualSessionReferenceSpec] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Adapter base class
# ---------------------------------------------------------------------------


class RitualDraftAdapter:
    """Base adapter — returns empty parses for unregistered rituals.

    Non-adapted rituals draft and join with no extra kwargs or references.
    """

    def parse_draft(self, *, kwargs: dict[str, str], caller: Any) -> DraftParse:
        """Translate flat kwargs into a ``DraftParse``. Default: empty."""
        return DraftParse()

    def parse_join(
        self, *, kwargs: dict[str, str], caller: Any, session: RitualSession | None = None
    ) -> JoinParse:
        """Translate flat kwargs into a ``JoinParse``. Default: empty."""
        return JoinParse()

    def should_auto_fire(self, *, session: Any) -> bool:
        """Return True iff the session should fire immediately without a manual ``ritual fire``.

        Default: False (all sessions require an explicit fire command).
        Subclasses may override to enable auto-fire for specific ritual types.
        """
        return False


# ---------------------------------------------------------------------------
# Soul-tether adapter
# ---------------------------------------------------------------------------

_SOUL_TETHER_SERVICE_PATH = "world.magic.services.soul_tether.accept_soul_tether_via_session"
_PARTICIPANT_ROLE_KEY = "soul_tether_role"
_SESSION_RESONANCE_ID_KEY = "resonance_id"
_SESSION_SINEATER_RESONANCE_ID_KEY = "sineater_resonance_id"


def _resolve_soul_tether_role(token: str) -> str:
    """Map a telnet ``role=`` token to a SoulTetherRole value.

    Returns the canonical uppercase enum value (``"SINNER"`` / ``"SINEATER"``)
    that the fire handler ``accept_soul_tether_via_session`` compares against.
    Raises ``CommandError`` for unknown roles.
    """
    from world.magic.types.soul_tether import SoulTetherRole  # noqa: PLC0415

    normalized = token.strip().upper()
    for role in SoulTetherRole:
        if normalized == role.value:
            return role.value
    msg = f"Unknown role '{token}'. Use role=sinner or role=sineater."
    raise CommandError(msg)


def _resolve_resonance_id(token: str) -> int:
    """The number of the resonance a telnet token names. Raises ``CommandError`` for none."""
    from world.magic.models.affinity import Resonance  # noqa: PLC0415

    name = token.strip()
    resonance = Resonance.objects.filter(name__iexact=name).first()
    if resonance is None:
        msg = f"No resonance named '{name}'."
        raise CommandError(msg)
    return resonance.pk


class SoulTetherAdapter(RitualDraftAdapter):
    """Adapter for the soul-tether BILATERAL session ritual.

    Translates ``role=``, ``resonance=`` (the resonance of the Sinner's half) and ``channel=``
    (that of the Sineater's) into the kwargs that ``accept_soul_tether_via_session`` expects.
    A Sinner who joins may name the resonance of their own half.
    """

    def parse_draft(self, *, kwargs: dict[str, str], caller: Any) -> DraftParse:
        """Resolve role/resonance into session- and participant-level dicts."""
        from world.magic.services.soul_tether import SINNER_RESONANCE_KEY  # noqa: PLC0415
        from world.magic.types.soul_tether import SoulTetherRole  # noqa: PLC0415

        session_kwargs: dict[str, Any] = {}
        initiator_participant_kwargs: dict[str, Any] = {}

        role_token = kwargs.get("role", "")
        resonance_token = kwargs.get("resonance", "")

        if role_token:
            initiator_participant_kwargs[_PARTICIPANT_ROLE_KEY] = _resolve_soul_tether_role(
                role_token
            )
        if resonance_token:
            role = initiator_participant_kwargs.get(_PARTICIPANT_ROLE_KEY)
            key = (
                SINNER_RESONANCE_KEY
                if role == SoulTetherRole.SINEATER
                else _SESSION_RESONANCE_ID_KEY
            )
            session_kwargs[key] = _resolve_resonance_id(resonance_token)
        sineater_resonance_token = kwargs.get("channel", "")
        if sineater_resonance_token:
            session_kwargs[_SESSION_SINEATER_RESONANCE_ID_KEY] = _resolve_resonance_id(
                sineater_resonance_token
            )

        return DraftParse(
            session_kwargs=session_kwargs,
            session_references=[],
            initiator_participant_kwargs=initiator_participant_kwargs,
            initiator_references=[],
        )

    def parse_join(
        self, *, kwargs: dict[str, str], caller: Any, session: RitualSession | None = None
    ) -> JoinParse:
        """Resolve role and the Sinner's resonance into a participant-level dict."""
        from world.magic.services.soul_tether import SINNER_RESONANCE_KEY  # noqa: PLC0415

        participant_kwargs: dict[str, Any] = {}
        role_token = kwargs.get("role", "")
        if role_token:
            participant_kwargs[_PARTICIPANT_ROLE_KEY] = _resolve_soul_tether_role(role_token)
        if kwargs.get("resonance"):
            participant_kwargs[SINNER_RESONANCE_KEY] = _resolve_resonance_id(kwargs["resonance"])
        return JoinParse(participant_kwargs=participant_kwargs, references=[])


# ---------------------------------------------------------------------------
# Covenant induction adapter
# ---------------------------------------------------------------------------

_COVENANT_FORMATION_SERVICE_PATH = "world.covenants.services.create_covenant_via_session"
_COVENANT_INDUCTION_SERVICE_PATH = "world.covenants.services.induct_member_via_session"


def _covenant_session_reference_draft(kwargs: dict[str, str]) -> DraftParse:
    """Build a session-level COVENANT reference from the ``covenant=`` token.

    Shared by the induction and banner-call draft paths — both attach the same
    session-level COVENANT reference for their fire handler to read."""
    from world.covenants.models import Covenant  # noqa: PLC0415
    from world.magic.constants import ReferenceKind  # noqa: PLC0415

    covenant_name = kwargs.get("covenant", "").strip()
    covenant = Covenant.objects.filter(name__iexact=covenant_name).first()
    if covenant is None:
        msg = f"No covenant named '{covenant_name}'."
        raise CommandError(msg)
    return DraftParse(
        session_references=[
            RitualSessionReferenceSpec(kind=ReferenceKind.COVENANT, ref_covenant=covenant)
        ],
    )


def _vow_reference(name: str, covenant_type: str | None) -> RitualSessionReferenceSpec:
    """The COVENANT_ROLE reference for the vow ``name``, refused with the vows to pick from."""
    from world.covenants.models import CovenantRole  # noqa: PLC0415
    from world.magic.constants import ReferenceKind  # noqa: PLC0415

    vows = CovenantRole.objects.order_by("name")
    if covenant_type:
        vows = vows.filter(covenant_type=covenant_type)
    vow = vows.filter(name__iexact=name.strip()).first()
    if vow is None:
        options = ", ".join(vows.values_list("name", flat=True)) or "none yet"
        asked = f"No vow is named '{name}'." if name.strip() else "Pick your vow with role=<vow>."
        msg = f"{asked} Vows: {options}."
        raise CommandError(msg)
    return RitualSessionReferenceSpec(kind=ReferenceKind.COVENANT_ROLE, ref_covenant_role=vow)


def _pick(word: str, typed: str, choices: list[str]) -> str:
    """``typed`` as one of the stored values ``choices``, refused with the values there are."""
    value = typed.strip().lower()
    if value not in choices:
        msg = f"{word}= must be one of: {', '.join(choices)}."
        raise CommandError(msg)
    return value


class CovenantFormationAdapter(RitualDraftAdapter):
    """Adapter for founding a covenant.

    Draft takes ``name=``, ``type=``, ``oath=``, ``binding=`` (a battle covenant only) and the
    founder's own ``role=``. Each person who joins takes ``role=``. The same answers the web
    form sends for ``create_covenant_via_session`` to read.
    """

    def parse_draft(self, *, kwargs: dict[str, str], caller: Any) -> DraftParse:
        from world.covenants.constants import BattleBinding, CovenantType  # noqa: PLC0415

        missing = [word for word in ("name", "type", "oath") if not kwargs.get(word, "").strip()]
        if missing:
            msg = f"A new covenant also needs {', '.join(f'{word}=' for word in missing)}."
            raise CommandError(msg)
        # A court is not founded this way: it needs a leader (``create_covenant``).
        founded_here = [kind for kind in CovenantType.values if kind != CovenantType.COURT]
        covenant_type = _pick("type", kwargs["type"], founded_here)
        session_kwargs = {
            "name": kwargs["name"].strip(),
            "covenant_type": covenant_type,
            "sworn_objective": kwargs["oath"].strip(),
        }
        if covenant_type == CovenantType.BATTLE:
            session_kwargs["battle_binding"] = _pick(
                "binding", kwargs.get("binding", ""), BattleBinding.values
            )
        return DraftParse(
            session_kwargs=session_kwargs,
            initiator_references=[_vow_reference(kwargs.get("role", ""), covenant_type)],
        )

    def parse_join(
        self, *, kwargs: dict[str, str], caller: Any, session: RitualSession | None = None
    ) -> JoinParse:
        covenant_type = session.session_kwargs.get("covenant_type") if session else None
        return JoinParse(references=[_vow_reference(kwargs.get("role", ""), covenant_type)])


class CovenantInductionAdapter(RitualDraftAdapter):
    """Adapter for the covenant INDUCTION session ritual.

    Translates ``covenant=`` (draft) and ``role=`` (join) tokens into the
    ``RitualSessionReferenceSpec`` rows that ``induct_member_via_session`` and
    ``assert_initiator_can_induct`` expect. A full member who vouches names no vow.
    """

    def parse_draft(self, *, kwargs: dict[str, str], caller: Any) -> DraftParse:
        """Resolve ``covenant=`` into a session-level COVENANT reference."""
        return _covenant_session_reference_draft(kwargs)

    def parse_join(
        self, *, kwargs: dict[str, str], caller: Any, session: RitualSession | None = None
    ) -> JoinParse:
        """Resolve ``role=`` into a participant-level COVENANT_ROLE reference."""
        from world.covenants.services import (  # noqa: PLC0415
            session_covenant,
            vouches_in_session,
        )

        if session is not None and vouches_in_session(session, caller.character_sheet):
            return JoinParse()
        covenant: Covenant | None = session_covenant(session) if session is not None else None
        covenant_type = covenant.covenant_type if covenant is not None else None
        return JoinParse(references=[_vow_reference(kwargs.get("role", ""), covenant_type)])


# ---------------------------------------------------------------------------
# Generic organization induction adapter (#1868)
# ---------------------------------------------------------------------------

_ORGANIZATION_INDUCTION_SERVICE_PATH = (
    "world.societies.membership_services.induct_organization_member_via_session"
)


class OrganizationInductionAdapter(RitualDraftAdapter):
    """Adapter for the generic (non-Covenant) organization induction ritual.

    Translates ``organization=`` (draft) into the session-level ORGANIZATION
    reference that ``induct_organization_member_via_session`` and
    ``assert_initiator_can_lead_org_ritual`` expect. No join tokens needed — the
    candidate carries no role/reference, they simply accept (BILATERAL
    participation_rule; unlike Covenant Induction there is no rank to choose).
    """

    def parse_draft(self, *, kwargs: dict[str, str], caller: Any) -> DraftParse:
        """Resolve ``organization=`` into a session-level ORGANIZATION reference."""
        from world.magic.constants import ReferenceKind  # noqa: PLC0415
        from world.societies.models import Organization  # noqa: PLC0415

        organization_name = kwargs.get("organization", "").strip()
        organization = Organization.objects.filter(name__iexact=organization_name).first()
        if organization is None:
            msg = f"No organization named '{organization_name}'."
            raise CommandError(msg)
        return DraftParse(
            session_references=[
                RitualSessionReferenceSpec(
                    kind=ReferenceKind.ORGANIZATION, ref_organization=organization
                )
            ],
        )


# ---------------------------------------------------------------------------
# Durance (class-level advancement) adapter
# ---------------------------------------------------------------------------

_DURANCE_SERVICE_PATH = "world.progression.services.advancement.advance_class_level_via_session"
_DURANCE_REGISTRATION_SERVICE_PATH = (
    "world.progression.services.durance_registration.register_durance_via_session"
)


class DuranceAdapter(RitualDraftAdapter):
    """Adapter for the two Rituals of the Durance: registration and gaining a level.

    parse_join translates the inductee's ``testament=`` (oration) and ``path=<name>``
    (the level-3 Potential semi-crossing target, #1579) into participant_kwargs the
    services read. The officiant supplies nothing at draft.
    """

    def parse_join(
        self, *, kwargs: dict[str, str], caller: Any, session: RitualSession | None = None
    ) -> JoinParse:
        from world.progression.selectors import resolve_advanced_path_by_name  # noqa: PLC0415

        participant_kwargs: dict[str, Any] = {}
        testament = kwargs.get("testament", "").strip()
        if testament:
            participant_kwargs["testament"] = testament
        path_token = kwargs.get("path", "").strip()
        if path_token:
            sheet = caller.character_sheet
            path = resolve_advanced_path_by_name(sheet, path_token) if sheet else None
            if path is None:
                from world.progression.selectors import eligible_advanced_paths_for  # noqa: PLC0415

                options = (
                    ", ".join(p.name for p in eligible_advanced_paths_for(sheet)) if sheet else ""
                )
                fallback = "You have no eligible paths right now."
                suffix = f"Options: {options}." if options else fallback
                msg = f"'{path_token}' is not an eligible Potential path. " + suffix
                raise CommandError(msg)
            participant_kwargs["path_id"] = path.pk
        return JoinParse(participant_kwargs=participant_kwargs, references=[])

    def should_auto_fire(self, *, session: Any) -> bool:
        """Return True only for genuinely site-convened sessions.

        A site-convened session carries ``session_kwargs["site_convened"] == "1"`` stamped
        by ``convene_durance_at_site`` at draft time.  A live-officiant ceremony drafted via
        ``ritual draft`` (where the officiant fires manually) does **not** set that key, so
        this returns False even when the officiant happens to be a ``DuranceTrainingSite``
        trainer-of-record at another room.
        """
        return bool(session.session_kwargs.get("site_convened"))


# ---------------------------------------------------------------------------
# Rites that only name their covenant
# ---------------------------------------------------------------------------

_BANNER_CALL_SERVICE_PATH = "world.covenants.services.rise_battle_covenant_via_session"
_COVENANT_RITE_SERVICE_PATH = "world.covenants.services.perform_covenant_rite"
_MENTORS_VOW_SERVICE_PATH = "world.covenants.services.establish_mentor_bond_via_session"


class CovenantNamedAdapter(RitualDraftAdapter):
    """Adapter for the rites that need only to know which covenant they are for.

    Calling the banners, renewing the oath and the Mentor's Vow. Translates ``covenant=``
    (draft) into a session-level COVENANT reference. Join requires no additional tokens:
    members simply accept.
    """

    def parse_draft(self, *, kwargs: dict[str, str], caller: Any) -> DraftParse:
        """Resolve ``covenant=`` into a session-level COVENANT reference."""
        return _covenant_session_reference_draft(kwargs)


# ---------------------------------------------------------------------------
# Registry and lookup
# ---------------------------------------------------------------------------

_REGISTRY: dict[str, RitualDraftAdapter] = {
    _SOUL_TETHER_SERVICE_PATH: SoulTetherAdapter(),
    _COVENANT_INDUCTION_SERVICE_PATH: CovenantInductionAdapter(),
    _COVENANT_FORMATION_SERVICE_PATH: CovenantFormationAdapter(),
    _BANNER_CALL_SERVICE_PATH: CovenantNamedAdapter(),
    _COVENANT_RITE_SERVICE_PATH: CovenantNamedAdapter(),
    _MENTORS_VOW_SERVICE_PATH: CovenantNamedAdapter(),
    _DURANCE_SERVICE_PATH: DuranceAdapter(),
    _DURANCE_REGISTRATION_SERVICE_PATH: DuranceAdapter(),
    _ORGANIZATION_INDUCTION_SERVICE_PATH: OrganizationInductionAdapter(),
}
_DEFAULT_ADAPTER = RitualDraftAdapter()


def get_adapter(ritual: Ritual) -> RitualDraftAdapter:
    """Return the draft/join adapter for the given ritual.

    Keys on ``ritual.service_function_path``; returns the base no-op adapter
    when the ritual is not registered.
    """
    return _REGISTRY.get(ritual.service_function_path, _DEFAULT_ADAPTER)
