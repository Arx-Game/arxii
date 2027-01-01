"""Typed exceptions for the covenants app."""

from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar

from world.covenants.constants import STYLE_SETTLES_AT_LEVEL, CovenantType

if TYPE_CHECKING:
    from world.covenants.models import Covenant


class CovenantError(Exception):
    """Base for covenant typed exceptions."""

    user_message: str = "That did not work for this covenant."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {
            "That did not work for this covenant.",
        }
    )


class CovenantRoleNeverHeldError(CovenantError):
    """Raised when weaving a COVENANT_ROLE thread for a role never held."""

    user_message = "You must have held this role before you can weave a thread to it."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {
            "You must have held this role before you can weave a thread to it.",
        }
    )


class SwornFaceError(CovenantError):
    """Raised when a vow would be sworn under a face that cannot carry it (#4208):
    another character's persona, or a temporary mask the character will drop."""

    user_message = "Swear a vow as yourself or as an established persona."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {
            "Swear a vow as yourself or as an established persona.",
        }
    )


class CovenantMemberBlockError(CovenantError):
    """Raised when joining is blocked because a member has blocked the would-be member (#1278).

    Deliberately generic — the joiner is never told *which* member, preserving the anti-derivation
    symmetry (they don't learn the blocker's identity).
    """

    user_message = "This covenant has a member who has blocked you."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {
            "This covenant has a member who has blocked you.",
        }
    )


class CovenantFormationError(CovenantError):
    """Base for covenant formation failures."""

    user_message = "The covenant was not formed."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {
            "The covenant was not formed.",
        }
    )


class InsufficientFoundersError(CovenantFormationError):
    """Raised when covenant formation is attempted with fewer than two founders.

    Covenants are inherently group structures; collaborative play is the
    point. See `feedback_covenants_are_group_only.md`.
    """

    user_message = "A covenant must be founded by at least two characters."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {
            "A covenant must be founded by at least two characters.",
        }
    )


class DuplicateFounderError(CovenantFormationError):
    """Raised when the founder list names the same character more than once."""

    user_message = "Each founder must be a distinct character."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {
            "Each founder must be a distinct character.",
        }
    )


class BattleBindingRequiredError(CovenantFormationError):
    """Raised when a BATTLE covenant is created without specifying a battle_binding."""

    user_message = "Choose whether the Battle covenant is standing or for a campaign."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {
            "Choose whether the Battle covenant is standing or for a campaign.",
        }
    )


class BattleBindingNotAllowedError(CovenantFormationError):
    """Raised when a non-BATTLE covenant is created with a battle_binding set."""

    user_message = "Only a Battle covenant can be set as standing or campaign."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {
            "Only a Battle covenant can be set as standing or campaign.",
        }
    )


class CampaignStoryNotAllowedError(CovenantFormationError):
    """Raised when a non-CAMPAIGN covenant is given a campaign_story link."""

    user_message = "Only a campaign Battle covenant can have a campaign story."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {
            "Only a campaign Battle covenant can have a campaign story.",
        }
    )


class CourtLeaderRequiredError(CovenantFormationError):
    """Raised when a COURT covenant is created without specifying a leader."""

    user_message = "Choose a leader for the Court covenant."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {
            "Choose a leader for the Court covenant.",
        }
    )


class CourtLeaderNotAllowedError(CovenantFormationError):
    """Raised when a non-COURT covenant is created with a leader set."""

    user_message = "Only a Court covenant can have a leader."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {
            "Only a Court covenant can have a leader.",
        }
    )


class CovenantEngagementPrerequisiteNotMetError(CovenantError):
    """A vow asked to engage where its covenant does not hold it."""

    user_message = "You can engage this vow only in a scene with another member of the covenant."
    court_message = "You can engage this vow only while you are on your Court's business."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset({user_message, court_message})

    @classmethod
    def message_for(cls, covenant: Covenant) -> str:
        """What this kind of covenant asks for, the same wherever its member stands."""
        if covenant.covenant_type == CovenantType.COURT:
            return cls.court_message
        return cls.user_message


class CovenantNameConflictError(CovenantError):
    """Raised when covenant name already exists."""

    user_message = "A covenant with that name already exists."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {
            "A covenant with that name already exists.",
        }
    )


class CovenantNameTooLongError(CovenantError):
    """Raised when a covenant is founded with a name longer than the column holds (#5765)."""

    user_message = "A covenant's name can have up to 120 characters. Choose a shorter one."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset({user_message})


class AlreadyCovenantMemberError(CovenantError):
    """Raised when somebody who is already a full member is inducted again (#5765)."""

    user_message = (
        "Only someone who is not yet a full member can be inducted. "
        "Invite someone else, or wait until they accept."
    )
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset({user_message})


class OneInductionAtATimeError(CovenantError):
    """Raised when an induction invites two people who are not full members (#5765)."""

    user_message = (
        "An induction takes in one new member. "
        "Invite each of the others to an induction of their own."
    )
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset({user_message})


class CommandSeatTakenError(CovenantError):
    """Raised when two holders of a seat for one would both rise to the banners (#5765)."""

    user_message = (
        "Only one Supreme Commander and one Champion can answer the banners. "
        "Cancel this ritual and begin again without the second one."
    )
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset({user_message})


class SupremeCommanderEngagedError(CommandSeatTakenError):
    """Raised when a second Supreme Commander of a covenant engages (#5794)."""

    user_message = (
        "Only one Supreme Commander can be engaged at a time. Ask the other one to disengage first."
    )
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset({user_message})


class ChampionEngagedError(CommandSeatTakenError):
    """Raised when a second Champion of a covenant engages (#5794)."""

    user_message = (
        "Only one Champion can be engaged at a time. Ask the other one to disengage first."
    )
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset({user_message})


class CovenantRiteError(CovenantError):
    """Base for covenant rite activation failures."""

    user_message = "The rite cannot be performed right now."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {
            "The rite cannot be performed right now.",
        }
    )


class CovenantLevelTooLowError(CovenantRiteError):
    """Raised when the covenant's level is below the rite's requirement."""

    user_message = "Your covenant is not yet powerful enough to perform this rite."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {
            "Your covenant is not yet powerful enough to perform this rite.",
        }
    )


class NotEnoughMembersPresentError(CovenantRiteError):
    """Raised when too few active covenant members are present to perform the rite."""

    user_message = "Not enough covenant members are present."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {
            "Not enough covenant members are present.",
        }
    )


class NoActiveBattleError(CovenantRiteError):
    """Raised when a rite that requires a battle is attempted outside an active encounter."""

    user_message = "This rite can only be performed in battle."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {
            "This rite can only be performed in battle.",
        }
    )


class NotAStandingBattleCovenantError(CovenantError):
    """Raised when a rise/stand-down targets a non-STANDING-battle covenant."""

    user_message = "This action requires a standing battle covenant."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {
            "This action requires a standing battle covenant.",
        }
    )


class NotACovenantMemberError(CovenantError):
    """Raised when someone outside a covenant leads a rite only its members may (#5034)."""

    user_message = "You are not a member of this covenant."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {
            "You are not a member of this covenant.",
        }
    )


class CovenantNotDormantError(CovenantError):
    """Raised when a rise ritual targets a covenant that is not dormant."""

    user_message = "This covenant has already risen, so you cannot call its banners again."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {
            "This covenant has already risen, so you cannot call its banners again.",
        }
    )


class CovenantExitError(CovenantError):
    """Base for covenant exit (leave/kick) failures."""

    user_message = "You cannot do that in this covenant."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {
            "You cannot do that in this covenant.",
        }
    )


class NotAuthorizedToKickError(CovenantExitError):
    """Raised when a member without kick permission attempts to remove another member."""

    user_message = "You do not have permission to remove members."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {
            "You do not have permission to remove members.",
        }
    )


class CannotKickEqualOrHigherRankError(CovenantExitError):
    """Raised when attempting to remove a member of equal or higher rank."""

    user_message = "You can only remove members ranked below you."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {
            "You can only remove members ranked below you.",
        }
    )


class CannotKickSelfError(CovenantExitError):
    """Raised when a leader attempts to kick themselves."""

    user_message = "To leave the covenant yourself, use Leave rather than Kick."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {
            "To leave the covenant yourself, use Leave rather than Kick.",
        }
    )


class NotAuthorizedToInviteError(CovenantExitError):
    """Raised when a member without invite permission attempts to invite another member."""

    user_message = "You do not have permission to invite members."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {
            "You do not have permission to invite members.",
        }
    )


class NotAuthorizedToManageRanksError(CovenantExitError):
    """Raised when a member without rank management permission attempts to modify ranks."""

    user_message = "You do not have permission to manage covenant ranks."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {
            "You do not have permission to manage covenant ranks.",
        }
    )


class LastManagerRankError(CovenantExitError):
    """Raised when attempting to remove rank management capability from the last manager."""

    user_message = "The covenant must keep at least one member who can manage ranks."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {
            "The covenant must keep at least one member who can manage ranks.",
        }
    )


class CrossCovenantRankError(CovenantError):
    """Raised when attempting to use a rank from a different covenant."""

    user_message = "That rank does not belong to this covenant."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {
            "That rank does not belong to this covenant.",
        }
    )


class IncompleteRankReorderError(CovenantError):
    """Raised when ordered_rank_ids does not include all of a covenant's ranks."""

    user_message = "You must reorder all of the covenant's ranks at once."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {
            "You must reorder all of the covenant's ranks at once.",
        }
    )


class CannotTransferToDepartedMemberError(CovenantError):
    """Raised when attempting to transfer leadership to a member who has left."""

    user_message = "You cannot transfer leadership to a member who has left."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {
            "You cannot transfer leadership to a member who has left.",
        }
    )


class VowGateError(CovenantError):
    """Raised when a character's level places them outside the covenant band.

    A character out of the covenant's level band cannot join unless they hold
    an active Mentor's Vow bond (as mentor or sidekick) in the same covenant.
    """

    user_message = (
        "Your level is outside this covenant's range. A Mentor's Vow bond is required to join."
    )
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {
            "Your level is outside this covenant's range. A Mentor's Vow bond is required to join.",
        }
    )


class MentorBondError(CovenantError):
    """Raised when a Mentor's Vow bond cannot be established.

    Covers: neither/both parties out of band; partner not in band;
    max_sidekicks_per_mentor cap exceeded.
    """

    user_message = "The Mentor's Vow cannot be made."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {
            "The Mentor's Vow cannot be made.",
        }
    )


class SecondaryVowRequiresEngagedPrimaryError(CovenantError):
    """Raised when engaging a secondary vow with no engaged primary of the same
    covenant type (#2641) — a secondary is never available without an active
    primary of that type to sit alongside."""

    user_message = "You must have an engaged primary vow of this type before a secondary vow."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {
            "You must have an engaged primary vow of this type before a secondary vow.",
        }
    )


class SecondaryVowSameAnchorError(CovenantError):
    """Raised when a secondary vow shares its anchor role with the engaged primary
    vow of the same covenant type (#2641) — "no same-vow secondary": doubling down
    on one vow is allocation (thread investment), not a second vow."""

    user_message = "Your secondary vow cannot be the same vow as your primary."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {
            "Your secondary vow cannot be the same vow as your primary.",
        }
    )


class SecondaryVowThreadExceedsPrimaryError(CovenantError):
    """Raised when a secondary vow's COVENANT_ROLE thread level exceeds the
    engaged primary's (#2641) — a secondary is never the deeper of the two."""

    user_message = "Your secondary vow cannot be deeper than your primary vow."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {
            "Your secondary vow cannot be deeper than your primary vow.",
        }
    )


class MinorStandingRequiresSecondaryEngageError(CovenantError):
    """A MINOR-standing membership may only engage the secondary lane (#2992)."""

    user_message = "A minor member can engage a vow only as a secondary vow."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {
            "A minor member can engage a vow only as a secondary vow.",
        }
    )


class MinorStandingDuranceOnlyError(CovenantError):
    """MINOR standing is only valid on a Covenant of the Durance (#2992)."""

    user_message = "Minor membership is only possible in a Covenant of the Durance."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {
            "Minor membership is only possible in a Covenant of the Durance.",
        }
    )


class CourtPactExistsError(CovenantError):
    """Raised when swearing a Court pact that already exists (active pact for the same pair)."""

    user_message = "This servant already has a Court pact in this covenant."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {
            "This servant already has a Court pact in this covenant.",
        }
    )


class CourtGulfViolationError(CovenantError):
    """Raised when a servant joining a Court is not at least one power tier below the leader.

    Courts require a clear power gulf: the servant's tier must be strictly less than
    the leader's tier. Equal or higher tiers are rejected to preserve narrative hierarchy.
    """

    user_message = (
        "You must be at least one power tier below the Court's leader to swear fealty here."
    )
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {
            "You must be at least one power tier below the Court's leader to swear fealty here.",
        }
    )


class CourtGrantNotMonotonicError(CovenantError):
    """Raised when a grant raise would lower an existing CourtPact.granted_pull_cap.

    A master's promised power can never be revoked (#1718) — raise_court_pact_grant
    rejects any new_cap below the pact's current granted_pull_cap.
    """

    user_message = "A Court master cannot take back promised power. The grant can only go up."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {
            "A Court master cannot take back promised power. The grant can only go up.",
        }
    )


class CovenantTreasuryError(CovenantError):
    """Base for covenant treasury failures (#2992)."""

    user_message = "The covenant treasury cannot do that right now."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {
            "The covenant treasury cannot do that right now.",
        }
    )


class NotAnActiveCovenantMemberError(CovenantTreasuryError):
    """Raised when a departed membership row is used for a treasury operation."""

    user_message = "Only an active covenant member may use the covenant treasury."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {
            "Only an active covenant member may use the covenant treasury.",
        }
    )


class NotAuthorizedToSpendCovenantTreasuryError(CovenantTreasuryError):
    """Raised when the member's rank tier is above the treasury's spend_rank_max."""

    user_message = "Your rank does not carry the authority to spend from the covenant treasury."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {
            "Your rank does not carry the authority to spend from the covenant treasury.",
        }
    )


class CovenantTreasuryTransferError(CovenantTreasuryError):
    """Raised when the underlying currency transfer is rejected (e.g. insufficient funds)."""

    user_message = "The covenant treasury transfer could not be completed."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {
            "The covenant treasury transfer could not be completed.",
        }
    )


class CombatStyleChoiceError(CovenantError):
    """Base for a refused pick of a fighting style (#6214)."""


class StyleChoiceInFightError(CombatStyleChoiceError):
    """Raised when a style is picked in the middle of a fight."""

    user_message = "You can choose a fighting style only outside a fight."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset({user_message})


class StyleSettledError(CombatStyleChoiceError):
    """Raised when a character past the free level asks for another style."""

    user_message = f"You can change your fighting style only before level {STYLE_SETTLES_AT_LEVEL}."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset({user_message})
