"""Spec A magic-app exceptions. Each carries a user_message allowlist
per the project's no-str(exc)-in-API rule (CLAUDE.md)."""

from typing import ClassVar

from world.magic.constants import InapplicabilityReason
from world.magic.perk_text import counted


class MagicError(Exception):
    """Base for player-surfaceable magic failures.

    ``user_message`` is what reaches the player. Raise-sites that pass an
    explicit message are authoring player-facing text (e.g. "Unknown
    resonance.") and it becomes the user_message; raising with no args keeps
    the subclass's class-level message. Never surface ``str(exc)`` of other
    exception types (#2386 tranche 4).
    """

    user_message = "That did not work."

    def __init__(self, *args: object) -> None:
        super().__init__(*args)
        # Only bare MagicError treats its message as player text (the pull
        # paths author these). Subclasses raise with INTERNAL detail ("Need
        # 100 XP … trait_258") and keep their curated class-level
        # user_message — never leak the internals.
        if type(self) is MagicError and args and isinstance(args[0], str) and args[0]:
            self.user_message = args[0]


class AnimaCheckChangeError(MagicError):
    """A change to an anima ritual's statistic or skill was refused (#5222).

    ``field`` names the request field the refusal belongs to (``stat_id`` or
    ``skill_id``), so a serializer can put the player-facing ``user_message`` on it.
    """

    user_message = "That is not a valid choice for your anima check."

    def __init__(self, user_message: str, *, field: str) -> None:
        super().__init__(user_message)
        self.field = field
        self.user_message = user_message


class ResonanceNotOnGiftThread(MagicError):
    """A cast named a resonance that the Gift's thread holds no row for (#5231)."""

    user_message = "That resonance is not part of this Gift's thread."


class ResonanceInsufficient(MagicError):
    user_message = "You do not have enough resonance for this."


class AnchorCapExceeded(MagicError):
    user_message = "This thread cannot grow any stronger than what it is tied to."


class LevelCapExceeded(AnchorCapExceeded):
    """The character-level cap, not the anchor, is what stops this thread (#4585).

    Subclasses ``AnchorCapExceeded`` so every caller that already catches the cap
    refusal keeps catching it; only the message changes, naming the binding cap.
    Replaces the never-raised ``PathCapExceeded`` (threads are no longer capped by
    Path stage).
    """

    user_message = "This thread cannot grow any further at your character level."


class CreationThreadLevelTooHigh(MagicError):
    """A creation pick tried to start a thread at or past the first crossing (#4099)."""

    user_message = "A thread cannot start at that high a level in character creation."


class XPInsufficient(MagicError):
    user_message = "You do not have enough XP for this."


class GiftUnlockMissing(MagicError):
    user_message = "You must unlock this gift before learning its techniques."


class TechniqueCapExceeded(MagicError):
    user_message = (
        "You have reached the maximum techniques for this gift at your current thread level."
    )


class TechniqueAlreadyInTraining(MagicError):
    """A second offer for a technique whose training is already open (#5828)."""

    user_message = "You are already training that technique."

    def __init__(self, name: str) -> None:
        self.user_message = f"You are already training {name}."
        super().__init__(self.user_message)


class TechniqueGrantRefused(MagicError):
    """A book or a rite that teaches a technique cannot teach it to this character."""

    def __init__(self, user_message: str) -> None:
        self.user_message = user_message
        super().__init__(user_message)


class TechniqueRequirementsNotMet(MagicError):
    """Raised when a technique-acquisition route finds an unmet active requirement
    (``charge_and_learn``, ``learn_technique`` — #4097).

    ``failed`` carries the per-requirement messages (e.g. "Need to know
    Thornweave"); ``user_message`` lists them, mirroring
    ``PathRequirementsNotMet`` (``world.progression.exceptions``).
    """

    user_message = "You have not yet met what this technique requires."

    def __init__(self, failed: list[str]) -> None:
        super().__init__("; ".join(failed))
        self.failed = failed
        self.user_message = "You have not yet met what this technique requires: " + "; ".join(
            failed
        )


class TrainingFundsInsufficient(MagicError):
    """The learner's purse cannot cover a technique's coin price (#4523).

    Raised by ``charge_and_learn`` before anything is charged, so a short purse is
    told apart from a lost Golden Hare race by its cause (the Academy TRAIN handler
    maps ``ValidationError`` to the Hare race and this to the purse).
    """

    user_message = "You cannot afford this training."

    def __init__(self, cost: int, balance: int) -> None:
        from world.currency.constants import format_coppers  # noqa: PLC0415

        super().__init__(f"cost={cost} balance={balance}")
        self.cost = cost
        self.balance = balance
        self.user_message = (
            f"This training costs {format_coppers(cost)} and you have {format_coppers(balance)}."
        )


class UltimateNotLearnable(MagicError):
    """An ultimate is only reachable at Audere, never learned (#4098)."""

    user_message = "That technique can only be used in Audere."


class UltimateChoiceError(MagicError):
    """Base for ultimate reveal choices (#4098)."""

    user_message = "That choice is not available."


class UltimateRevealClosed(UltimateChoiceError):
    """Raised when there is no open Audere/Audere Majora reveal to choose from (#4098)."""

    user_message = "There is no ultimate to choose right now."


class UltimateChoiceUnavailable(UltimateChoiceError):
    """Raised when a choice_key does not resolve against the current reveal (#4098)."""

    user_message = "That choice is not among your ultimates."


class GiftAlreadyOwnedError(MagicError):
    user_message = "You already have this gift."


class InvalidImbueAmount(MagicError):
    user_message = "You cannot do that with this thread."


class PullTierNotAvailable(InvalidImbueAmount):
    """A pull at a tier staff have not authored a cost row for.

    Raised by ``get_pull_cost``, the one place every pull path (preview, cast, commit)
    resolves the cost, so each refuses with the same sentence instead of a server error.
    """

    user_message = "That pull tier is not available yet."


class PullValidationError(InvalidImbueAmount):
    """A pull declaration that names a payer or burn the pull cannot use (#5123).

    The raise site authors the player-facing text, so a message passed in becomes the
    ``user_message``.
    """

    user_message = "This pull cannot be paid that way."

    def __init__(self, *args: object) -> None:
        super().__init__(*args)
        if args and isinstance(args[0], str) and args[0]:
            self.user_message = args[0]


class CovenantRoleNotEngagedError(InvalidImbueAmount):
    """A COVENANT_ROLE Thread pull was attempted while no engaged membership matches."""

    # The one sentence, shared with the pull picker's reason for the same thread.
    user_message = InapplicabilityReason.COVENANT_ROLE_NOT_ENGAGED.label


class WeavingUnlockMissing(MagicError):
    user_message = "You have not learned to weave threads of this kind."


class MantleNotClearedError(MagicError):
    """Raised when weaving a MANTLE thread for a mantle whose level 1 isn't cleared."""

    user_message = "You must clear this mantle's first rank before you can weave a thread to it."


class NoMatchingWornFacetItemsError(MagicError):
    user_message = "You aren't wearing anything bearing this facet."


class RitualComponentError(MagicError):
    user_message = "You do not have the required components for this ritual."


class RitualPoolError(MagicError):
    user_message = "You cannot contribute that to this ritual."


class HedgeInaccessibleError(MagicError):
    """#3001: a non-hedge ritual reached by a character with no magical profile."""

    user_message = "The deeper mysteries of this rite are closed to you."


class NoRitualConfigured(MagicError):
    user_message = "You have not created an anima ritual yet."


class RitualCheckConfigMissing(MagicError):
    user_message = "This ritual has no check set up yet."


class RitualAlreadyPerformedThisScene(MagicError):
    user_message = "You've already performed your ritual in this scene."


class CharacterEngagedForRitual(MagicError):
    user_message = "You cannot perform a ritual during combat."


class AnimaRitualPickError(MagicError):
    """A choice of the anima ritual's resonances the ritual cannot take (#5280).

    Every raise-site authors the sentence the player reads, so it becomes ``user_message``.
    """

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.user_message = message


class AnimaRitualDefineError(MagicError):
    """A player's first anima ritual could not be created (#5210).

    Every raise-site authors the sentence the player reads, so it becomes ``user_message``.
    """

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.user_message = message


class AnimaRitualAnswerError(MagicError):
    """An answer to an anima ritual that cannot be taken (#5280).

    Every raise-site authors the sentence the player reads, so it becomes ``user_message``.
    """

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.user_message = message


class AnimaPoolAtMaximum(MagicError):
    user_message = "Your anima pool is already full."


class RitualScenePrerequisiteFailed(MagicError):
    user_message = "You cannot perform a ritual right now."


class EndorsementValidationError(Exception):
    """Raised when endorsement preconditions fail."""

    def __init__(self, reason: str, user_message: str | None = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.user_message = user_message or reason


# =============================================================================
# Corruption exceptions (Scope #7)
# =============================================================================


class CorruptionError(Exception):
    """Base for corruption-related typed exceptions."""

    user_message: str = "Corruption operation failed."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {"Corruption operation failed."},
    )

    def __init__(self, user_message: str | None = None) -> None:
        if user_message is not None:
            self.user_message = user_message
        super().__init__(self.user_message)


class ProtagonismLockedError(CorruptionError):
    """Raised when a service is invoked on a sheet that is mechanically locked from protagonism."""

    user_message = "Corruption has overtaken this character, so they cannot do that."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {"Corruption has overtaken this character, so they cannot do that."},
    )


#: What can refuse a declared pull when it is charged: a magic refusal (an anchor not in the
#: action, a drained balance) or a character locked from protagonism.
PULL_REFUSALS: tuple[type[MagicError] | type[ProtagonismLockedError], ...] = (
    MagicError,
    ProtagonismLockedError,
)


def pull_fizzle_note(refusal: MagicError | ProtagonismLockedError) -> str:
    """The line a cast or action tells when its declared pull was refused at the charge: the
    refusal's own player message, which every ``PULL_REFUSALS`` member carries (#5363)."""
    return refusal.user_message or "The thread pull fizzled."


# =============================================================================
# Soul Tether exceptions (Spec B)
# =============================================================================


class SoulTetherError(Exception):
    """Base exception for Soul Tether errors.

    Carries user_message + SAFE_MESSAGES allowlist per project rule
    (CLAUDE.md: never use str(exc) in API responses).
    """

    user_message: str = "Soul Tether operation failed."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset()

    def __init__(self, user_message: str | None = None) -> None:
        if user_message is not None:
            self.user_message = user_message
        super().__init__(self.user_message)


class AffinityGateError(SoulTetherError):
    """Raised when the proposed pairing fails the §3 affinity gates."""

    user_message: str = "These two characters' affinities do not allow a Soul Tether."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {
            "These two characters' affinities do not allow a Soul Tether.",
            "The Sineater's strongest affinity must be Celestial or Primal.",
            "A Sinner needs some Abyss in her aura or corruption on a resonance.",
        },
    )


class NoSoulTetherUnlockError(SoulTetherError):
    """Raised when the Sinner has not purchased the RELATIONSHIP_CAPSTONE ThreadWeavingUnlock."""

    user_message: str = "The Sinner has not learned to weave relationship threads yet."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {"The Sinner has not learned to weave relationship threads yet."},
    )


class SoulTetherFormationError(SoulTetherError):
    """Raised when formation prerequisites fail (consent, role, etc.)."""

    user_message: str = "Soul Tether formation failed."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {
            "Soul Tether formation failed.",
            "Both characters must consent to forming a Soul Tether.",
            "These two characters already have a Soul Tether.",
            "You cannot form a Soul Tether between two characters you play.",
            "The Sinner's half of the tether needs a resonance that is in the Sinner's aura. "
            "Cancel this ritual and begin again with one that is.",
        },
    )


class SineatingValidationError(SoulTetherError):
    """Raised when a Sineating request fails validation."""

    user_message: str = "That Sineating cannot happen."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {
            "That Sineating cannot happen.",
            "These two characters have no Soul Tether.",
            "Both characters must be in the same scene to perform Sineating.",
            "That resonance is not in the Sinner's aura.",
            "You cannot take on any more from this Sinner in this scene.",
            "No pending Sineating offer found.",
            "This offer expired because you are no longer in the same scene.",
            "Sineating has not been set up yet.",
            "You carry too much of the Mire to take on more. Settle some of it first.",
            "The Soul Tether is missing its resonance thread.",
            "That character cannot be found.",
            "Sineating needs a role, a partner and a number of units.",
            "A pose can carry a reflection or a Sineating, not both.",
            "You cannot perform Sineating between two characters you play.",
        },
    )


class RescueValidationError(SoulTetherError):
    """Raised when rescue ritual gates fail."""

    user_message: str = "That rescue ritual cannot be performed."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {
            "That rescue ritual cannot be performed.",
            "Only a Sinner at corruption stage 3 or higher can be rescued.",
            "This Soul Tether is not complete yet.",
            "The Soul Tether is missing its resonance thread.",
            "Both characters must be in the same scene for the rescue ritual.",
            "A rescue ritual has already been performed for this Sinner in this scene.",
            "The Sineater does not have enough resonance to pay for the ritual.",
        },
    )


class SineaterFallenError(SineatingValidationError, RescueValidationError):
    """Raised when a fallen Sineater (predominantly Abyssal) is asked to carry a Sinner (#5177).

    Both a Sineating and a rescue refuse a fallen Sineater, so callers that catch either
    validation error catch this one. The message names the Sineater, so it is not a fixed
    string and ``SAFE_MESSAGES`` stays empty.
    """

    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset()

    def __init__(self, sineater_name: str) -> None:
        super().__init__(
            f"{sineater_name} has fallen too far into the Abyss to carry anyone's sins."
        )


class StageAdvanceBonusError(SoulTetherError):
    """Raised when a stage-advance bonus offer resolution fails (Spec B §8.1)."""

    user_message: str = "Your help was not added."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {
            "Your help was not added.",
            "There is no request for help with that ID.",
            "You cannot commit more Hollow units than you have available.",
            "There is no request for your help waiting.",
            "That request for help expired before you answered.",
            "That request for help expired because you are no longer in the same scene.",
        },
    )


# =============================================================================
# Ritual Session exceptions (Covenants Slice B)
# =============================================================================


class RitualSessionError(Exception):
    """Base for ritual session lifecycle errors."""

    user_message: str = "That did not work for this ritual."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset()

    def __init__(self, user_message: str | None = None) -> None:
        if user_message is not None:
            self.user_message = user_message
        super().__init__(self.user_message)


class SessionInviteClosedError(RitualSessionError):
    """A block or mute closes the invitation (#5846). Built with the refusal sentence."""


class SessionNotInPendingError(RitualSessionError):
    user_message = "This ritual session is no longer accepting responses."
    SAFE_MESSAGES = frozenset({user_message})


class SessionExpiredError(RitualSessionError):
    user_message = "This ritual invitation has run out."
    SAFE_MESSAGES = frozenset({user_message})


class ThresholdNotMetError(RitualSessionError):
    user_message = "Not enough participants have accepted yet."
    SAFE_MESSAGES = frozenset({user_message})


class RitualFizzledError(RitualSessionError):
    """#3001: the pool never met the anima requirement and the deficit check failed.

    The session and its pool are consumed — the rite happened, and it died.
    """

    user_message = "The rite fails because its pool never held enough anima."
    SAFE_MESSAGES = frozenset({user_message})


class RequiredReferenceMissingError(RitualSessionError):
    user_message = "You have not made a choice that this ritual requires."
    SAFE_MESSAGES = frozenset({user_message})


class SessionTargetMissingError(RitualSessionError):
    user_message = "The target of this ritual is no longer available."
    SAFE_MESSAGES = frozenset({user_message})


class NotInvitedError(RitualSessionError):
    user_message = "You are not invited to this ritual session."
    SAFE_MESSAGES = frozenset({user_message})


class NotInitiatorError(RitualSessionError):
    user_message = "Only the character who began this ritual can do that."
    SAFE_MESSAGES = frozenset({user_message})


class BilateralRoleConflictError(RitualSessionError):
    user_message = "Both of you chose the same role. Each participant must take a different role."
    SAFE_MESSAGES = frozenset({user_message})


class ParticipantCountError(RitualSessionError):
    user_message = "This ritual needs a different number of participants."
    SAFE_MESSAGES = frozenset({user_message})


# =============================================================================
# Audere offer exceptions (#873)
# =============================================================================


class AudereOfferError(Exception):
    """Base for Audere offer-surface errors. Carries user_message per
    the no-str(exc)-in-API rule (CLAUDE.md)."""

    user_message: str = "Audere offer operation failed."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset()

    def __init__(self, user_message: str | None = None) -> None:
        if user_message is not None:
            self.user_message = user_message
        super().__init__(self.user_message)


class AudereOfferNotFoundError(AudereOfferError):
    user_message = "No pending Audere offer found."
    SAFE_MESSAGES = frozenset({user_message})


class AudereOfferStaleError(AudereOfferError):
    user_message = "The Audere gate has closed; this offer is no longer valid."
    SAFE_MESSAGES = frozenset({user_message})


# =============================================================================
# Audere Majora offer exceptions (#543)
# =============================================================================


class AudereMajoraOfferError(AudereOfferError):
    """Base for Audere Majora offer-surface errors.

    Subclasses AudereOfferError so callers can catch the whole offer-surface
    family in one clause; user_message semantics inherited.
    """

    user_message: str = "Audere Majora offer operation failed."


class AudereMajoraOfferNotFoundError(AudereMajoraOfferError):
    user_message = "No pending Crossing offer found."
    SAFE_MESSAGES = frozenset({user_message})


class AudereMajoraOfferStaleError(AudereMajoraOfferError):
    user_message = "The moment has passed — the threshold no longer answers."
    SAFE_MESSAGES = frozenset({user_message})


class AudereMajoraPathError(AudereMajoraOfferError):
    user_message = "That path is not open to you at this crossing."
    SAFE_MESSAGES = frozenset({user_message})


# =============================================================================
# Entry flourish offer exceptions (#1140)
# =============================================================================


class EntryFlourishOfferError(Exception):
    """Base for entry-flourish offer resolution failures."""

    user_message: str = "Your entry flourish did not happen."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset()


class EntryFlourishOfferNotFoundError(EntryFlourishOfferError):
    user_message = "You have no entry flourish waiting."
    SAFE_MESSAGES = frozenset({user_message})


# =============================================================================
# Dramatic moment exceptions (#544)
# =============================================================================


class DramaticMomentCapExceeded(Exception):
    """Raised when a dramatic moment tag would exceed the per_scene_cap for the type."""

    user_message = "This dramatic moment has already been awarded its maximum times this scene."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset({user_message})


class DramaticMomentSuggestionAlreadyResolved(MagicError):
    """Raised when resolving a DramaticMomentSuggestion that is no longer PENDING (#2183)."""

    user_message = "That suggestion has already been resolved."


class DramaticMomentSuggestionWrongKind(MagicError):
    """Raised when resolving a GMPrompt whose kind isn't dramatic_moment (#4101).

    Defense in depth: the web/telnet call sites already filter to
    ``kind=GMPromptKind.DRAMATIC_MOMENT`` before reaching this service, but the
    service itself must refuse a narration-kind prompt too, since it is the one
    place that could mint a stray DramaticMomentTag for an event that was never
    a dramatic moment at all.
    """

    user_message = "That isn't a dramatic-moment suggestion."


# =============================================================================
# Technique Builder exceptions (#537)
# =============================================================================


class GiftResonanceUnresolvable(MagicError):
    """Raised when granting a gift (#2971) cannot resolve ANY resonance for its
    latent GIFT thread — no explicit pick, no supported-set member, no existing
    GIFT thread, no claimed resonance, and no anima-ritual resonance. A granted
    gift must always get a thread; this is the fail-loud case where nothing was
    available to weave it at."""

    user_message = "You have no resonance to grant this gift a thread with yet."


class TechniqueAuthoringNotPermitted(MagicError):
    user_message = "You are not permitted to author a technique at that tier."


class TechniqueBudgetExceeded(MagicError):
    user_message = "This design exceeds the power budget for its tier."

    def __init__(self, breakdown=None):
        super().__init__(self.user_message)
        self.breakdown = breakdown


class DuplicateTechniqueName(MagicError):
    """Raised when authoring a Technique whose (gift, name) collides with an existing
    row — pre-checked ahead of the INSERT so a name collision fails clean instead of
    an unhandled IntegrityError against the ``unique_technique_name_per_gift`` DB
    constraint (#2486)."""

    user_message = "A technique with that name already exists for this gift."


# =============================================================================
# Technique Draft exceptions (#1496)
# =============================================================================


class NoActiveTechniqueDraft(MagicError):
    user_message = "You have no technique draft. Start one with `gm technique draft <name>`."


class TechniqueDraftIncomplete(MagicError):
    """Raised when a required draft field is unset at draft_to_design time."""

    user_message = "Some required fields in the draft are still empty."

    def __init__(self, missing_fields: list[str]) -> None:
        self.missing_fields = list(missing_fields)
        msg = f"Draft is incomplete. Missing: {', '.join(self.missing_fields)}."
        self.user_message = msg
        super().__init__(msg)


class TechniqueDraftMoraleRemovesNothing(TechniqueDraftIncomplete):
    """Raised at draft_to_design time when the draft's morale row removes no morale (#4619).

    A subclass of ``TechniqueDraftIncomplete`` so every surface that already refuses an
    incomplete draft (the telnet workbench, ``AuthorTechniqueAction``) refuses this too.
    """

    def __init__(self) -> None:
        super().__init__(["morale amount"])
        self.user_message = (
            "The draft's morale effect removes no morale. Set a base amount, a power "
            "multiplier or an amount per extra success level."
        )


class UnknownTechniqueVocab(MagicError):
    user_message = "That gift, style, effect type, or restriction does not exist."


class UnknownGift(UnknownTechniqueVocab):
    """Raised when a gift_id does not resolve to a known Gift."""

    user_message = "Unknown gift."


class InvalidConsequencePoolChoice(MagicError):
    user_message = "That outcome flavor isn't available. Choose one from the catalog."


class GiftNotOwned(MagicError):
    user_message = "You do not know that gift."


class TechniqueNotCastable(MagicError):
    """Raised when a cast names a technique with no cast template (#5647).

    Staff have not given it one yet, so it has no roll to make. A ``MagicError``, so every
    way of casting refuses it with this line.
    """

    user_message = "That cannot be done now."


class TechniqueNotOwned(MagicError):
    """Raised when weaving a TECHNIQUE thread on a technique the
    character does not know (no CharacterTechnique row)."""

    user_message = "You do not know this technique."


class RelationshipBondNotOwned(MagicError):
    """Raised when weaving a RELATIONSHIP_TRACK/RELATIONSHIP_CAPSTONE thread on a
    ``CharacterRelationship`` side (or a ``RelationshipCapstone`` receipt hanging off
    one) the weaving character does not itself hold — i.e. the side's/capstone's
    ``relationship.source`` is a different CharacterSheet (#2033, redrawn for the
    side-row/label model in #3957). Protects both the telnet and web
    (``ThreadSerializer``) weave paths — the two relationship-kind anchors are the
    only ones whose owning row can belong to someone else's relationship."""

    user_message = "You can only weave a thread on your own side of a relationship."


class RelationshipTierTooLow(MagicError):
    """Raised when weaving a RELATIONSHIP_TRACK thread on a side that has not
    claimed the tier ``RelationshipGrowthConfig.thread_min_tier`` requires (#3957)."""

    def __init__(self, needed: int, held: int) -> None:
        self.user_message = (
            f"A thread needs relationship tier {needed}. This relationship is at tier {held}. "
            "Advance it on the relationship's page."
        )
        super().__init__(self.user_message)


# =============================================================================
# Player-facing Motif style-binding exceptions (#2030)
# =============================================================================


class StyleResonanceUnclaimed(MagicError):
    user_message = "You have not claimed that resonance."


class StyleBindingCapExceeded(MagicError):
    user_message = "You cannot bind any more styles to that resonance."


class StyleNotBound(MagicError):
    user_message = "That style is not bound to any of your resonances."


# =============================================================================
# Player-facing Motif facet-binding exceptions (#5021)
# =============================================================================


class FacetBindingCapExceeded(MagicError):
    user_message = "You cannot tie any more facets to that resonance."


class FacetNotBound(MagicError):
    user_message = "That facet is not tied to that resonance."


class FacetNeededByFlourish(MagicError):
    """Raised when unbinding would take away the last tie of a facet a held perk needs."""

    user_message = "A perk you hold needs that facet. Refund the perk first."

    def __init__(self, perk_name: str = "") -> None:
        super().__init__(perk_name)
        if perk_name:
            self.user_message = f"The perk {perk_name} needs that facet. Refund the perk first."


# =============================================================================
# Portal travel — anchor install/dissolve exceptions (#2222)
# =============================================================================


class PortalAnchorStandingRequired(MagicError):
    """Raised when installing an anchor without owner or tenant standing."""

    user_message = "Only the owner or a tenant can install a portal anchor here."


class PortalAnchorKindAlreadyInstalled(MagicError):
    """Raised when the room already has an active anchor of the requested kind."""

    user_message = "An anchor of that kind is already installed here."


class PortalAnchorFundsInsufficient(MagicError):
    """Raised when the installer's purse can't cover ``PORTAL_ANCHOR_INSTALL_COST``."""

    user_message = "You cannot afford to install a portal anchor here."


class PortalAnchorDissolveNotAllowed(MagicError):
    """Raised when dissolving an anchor without owner standing (owner-gated, #2222)."""

    user_message = "Only the owner can dissolve this anchor."


# ---------------------------------------------------------------------------
# #1583 — Fall / Redemption
# ---------------------------------------------------------------------------


class FallRedemptionError(MagicError):
    """Base for all Fall/Redemption conversion refusals.

    Carries a ``user_message`` safe for display; callers surface this to the
    player rather than the raw exception string.
    """

    user_message: str

    def __init__(self, user_message: str) -> None:
        super().__init__(user_message)
        self.user_message = user_message


class FallEligibilityError(FallRedemptionError):
    """Raised when a character's aura has not drifted enough for a Fall/Redemption,
    or when they have already undergone an irreversible conversion."""


class ConversionMappingError(FallRedemptionError):
    """Raised when no ResonanceConversion row exists for a
    (source_resonance, target_affinity) pair."""


class AlreadyInTraditionError(MagicError):
    """Raised when ``join_tradition`` is called with the character's own currently
    active tradition (#2441) — a no-op re-join is refused rather than silently
    swapping the row for itself."""

    user_message = "You are already a member of this tradition."


class NoActiveTraditionError(MagicError):
    """Raised when ``leave_tradition`` is called on a character with no active
    ``CharacterTradition`` row (#2441) — already traditionless, nothing to leave."""

    user_message = "You have no tradition to leave."


class GhostTutorError(MagicError):
    """Base for ghost-tutor summoning failures (#2460)."""

    user_message = "The summoning fails."


class NotTraditionMemberError(GhostTutorError):
    """Raised when the summoner is not an active member of the target tradition.

    You can only summon a tutor for *your* tradition — the tutelage substitutes
    for the dead-trainer side, it doesn't bypass membership.
    """

    user_message = "You are not a member of that tradition."


class GhostTutelageAlreadyExistsError(GhostTutorError):
    """Raised when a GhostTutelage already exists for (character, tradition).

    Raised (not silently succeeded) so the transaction rolls back and the
    consumed ritual components are refunded — the player loses nothing and
    gets a clear 'already summoned' message.
    """

    user_message = "You have already summoned a tutor for that tradition."


class TechniqueProgressError(Exception):
    """Base for technique-progress-meter failures (#2711).

    ``user_message`` is what reaches the player. Raise-sites that pass an
    explicit message are authoring player-facing text; raising with no args
    keeps the class-level default.
    """

    user_message = "An error occurred with technique training."

    def __init__(self, *args: object) -> None:
        super().__init__(*args)
        if args:
            self.user_message = str(args[0])


class WeeklyTrainingCapExceeded(TechniqueProgressError):
    """Raised when a learner tries to contribute past the weekly training cap."""

    user_message = "You've trained as much as you can this week."


class TechniqueTrainingNotConfigured(MagicError):
    """Raised when the "Technique Training" CheckType has not been authored (#3043).

    ``resolve_training_check`` (``services/technique_training.py``) used to fall back
    to ``CheckType.objects.first()`` on a missing row — an arbitrary, unrelated check
    silently rolled in place of training. Subclasses ``MagicError`` (not
    ``TechniqueProgressError``) so it is caught by ``TrainTechniqueAction``'s existing
    ``except (WeeklyTrainingCapExceeded, MagicError)`` clause without widening it.
    """

    user_message = "Technique training is not configured on this server yet."


class InvalidPersonalText(MagicError):
    """A player's own technique name or description breaks a hygiene rule (#4099).

    Carries the specific rule as ``user_message`` (authored at the raise site).
    """

    user_message = "That text cannot be used."

    def __init__(self, user_message: str) -> None:
        super().__init__(user_message)
        self.user_message = user_message


class UnmergedFacetRelation(MagicError):
    """A merge found a relation onto Facet it has no handler for (#4197).

    Raised before anything moves, so a binding added later can never be stranded on
    a deleted facet; the fix is a handler in ``services.facets``, never a skip.
    """

    user_message = "These facets cannot be merged yet."


class UnknownAffinity(MagicError):
    """No Affinity row has the id a ritual was given (telnet and web share this refusal)."""

    def __init__(self, affinity_id: object) -> None:
        super().__init__(affinity_id)
        self.user_message = f"No affinity with id {affinity_id}."


class AffinityNotConfigured(MagicError):
    user_message = "This affinity has not been set up yet."


class ResonanceBurnUnavailable(MagicError):
    """A burn was asked for but no strain check type is designated (#4736).

    The Required content page lists the missing designation; the player asked for
    something, so the burn is refused with a message rather than silently dropped.
    """

    user_message = "No check is set up for pushing hard yet, so you cannot burn resonance."


class ResonanceBurnNeedsPull(MagicError):
    """A burn was asked for without a thread pull in the same action (#4736)."""

    user_message = "Burning resonance needs a thread pull in the same action."


class ResonanceBurnInvalid(MagicError):
    """A burn amount that is not a whole number from 0 up (#4736)."""

    user_message = "What you burn must be a whole number of resonance, 0 or more."


class DriftCorrectionError(MagicError):
    """Base for refusals of the drift correction rite (#4733, slice 4 of #4672)."""

    user_message = "The rite of settling cannot be performed."


class DriftCorrectionNotConfiguredError(DriftCorrectionError):
    """The rite, its check type, or the outcome share for the rolled tier is unauthored."""

    user_message = "The rite of settling is not set up yet; tell staff."


class NoWaitingReflectionError(DriftCorrectionError):
    """The rite of settling needs at least one waiting reflection (#5124)."""

    user_message = (
        "You have no reflections waiting. Reflect on a deed, or on what is unsettling you, "
        "in a pose or a journal entry first."
    )


class NotUnsettledError(MagicError):
    """Accepting the changes to the aura was asked of a character who is not unsettled (#5123)."""

    user_message = "You are not unsettled, so there is nothing to accept."


class ReflectionError(MagicError):
    """A reflection cannot be recorded (#5124); the raise site names which rule it broke."""

    user_message = "You cannot reflect on that."

    def __init__(self, user_message: str | None = None) -> None:
        super().__init__(user_message)
        if user_message:
            self.user_message = user_message


class ReachError(MagicError):
    """A pose's reach for a resonance cannot be made (#5308); the raise site says why."""

    user_message = "You cannot reach for that."

    def __init__(self, user_message: str | None = None) -> None:
        super().__init__(user_message)
        if user_message:
            self.user_message = user_message


class MarkError(MagicError):
    """A pose or journal entry cannot mark an act (#5327); the raise site says why."""

    user_message = "You cannot mark that act."

    def __init__(self, user_message: str | None = None) -> None:
        super().__init__(user_message)
        if user_message:
            self.user_message = user_message


class ResonanceUndoError(MagicError):
    """A resonance reward cannot be undone (#5327); the raise site says why."""

    user_message = "That reward cannot be undone."

    def __init__(self, user_message: str | None = None) -> None:
        super().__init__(user_message)
        if user_message:
            self.user_message = user_message


class DeedAlreadyReflectedError(ReflectionError):
    """A deed can be reflected on only once (#5124)."""

    user_message = "You have already reflected on that deed."


class ResonanceNotUnsettlingError(ReflectionError):
    """Only the resonance that is unsettling the character can be reflected on (#5124)."""

    user_message = "That resonance is not what is unsettling you."


class NotABurdenError(ReflectionError):
    """Only Mire a Sineater carries for a Sinner can be reflected on as a burden (#5177)."""

    user_message = "That is not Mire you carry."


class ThreadResonanceChangeError(MagicError):
    """A thread cannot be moved to the asked-for resonance (slice 6 of #4672).

    The raise site names the reason (no such thread, no target named, a target that is
    not one of the thread's options).
    """

    user_message = "That thread cannot be moved to that resonance."

    def __init__(self, user_message: str | None = None) -> None:
        super().__init__(user_message)
        if user_message:
            self.user_message = user_message


ANCHOR_ALREADY_WOVEN_MESSAGE = "You already have a thread on that. Imbue it instead."


class ThreadAnchorTakenError(ThreadResonanceChangeError):
    """A live thread already holds the anchor, so a second one cannot be woven there.

    One thread per anchor (#5123): weaving onto a held anchor names it and
    points the player at imbuing; the partial unique index refusing a re-anchor raises it
    with the default message. Nothing moved either way.
    """

    user_message = "Another thread has just taken that place. Look at your threads again."

    def __init__(self, user_message: str | None = None) -> None:
        super().__init__(user_message or ThreadAnchorTakenError.user_message)


class ThreadCannotMove(MagicError):
    """A thread could not be moved to another facet (#6164); the message says why."""

    user_message = "Only a thread on a facet can be moved."

    def __init__(self, user_message: str | None = None) -> None:
        super().__init__(user_message or self.user_message)
        if user_message is not None:
            self.user_message = user_message


class UnknownResonance(MagicError):
    """No Resonance row has the id a ritual was given (telnet and web share this refusal)."""

    def __init__(self, resonance_id: object) -> None:
        super().__init__(resonance_id)
        self.user_message = f"No resonance with id {resonance_id}."


class UnknownOwnedThread(MagicError):
    """The id a ritual was given is not one of the performer's live threads."""

    user_message = "You have no active thread with that id."

    def __init__(self, thread_id: object = None) -> None:
        super().__init__(thread_id)
        self.user_message = UnknownOwnedThread.user_message


class CasterRemovedFromFight(MagicError):
    """A hostile cast would reseat a caster a GM removed from that fight (#4794).

    Only a GM add brings such a fighter back, so the cast is refused rather than
    quietly seating them through the cast path.
    """

    user_message = "A GM removed you from this fight."


class CasterBeaten(MagicError, ValueError):
    """A hostile cast by a player who was beaten in the scene's fight (#5770).

    Also a ``ValueError``, as ``DuelTakesNobodyElse`` is.
    """

    user_message = "You have been beaten in this fight."


class DuelTakesNobodyElse(MagicError, ValueError):
    """A hostile cast would bring a third body into a duel (#5753).

    Also a ``ValueError``, which the answer to a consent request and a berserk's rampage
    already handle.
    """

    user_message = "Only the two duelists can fight in this duel."


class TargetOutOfFight(MagicError, ValueError):
    """A hostile cast at somebody who fled, left or was beaten in the scene's fight (#5753).

    Also a ``ValueError``, as ``DuelTakesNobodyElse`` is.
    """

    user_message = "That fighter is already out of this fight."


class ManifestChoiceError(MagicError):
    """A player's pick of what a manifesting technique brings is refused (#4341).

    Carries the specific reason as ``user_message`` (authored at the raise site).
    """

    user_message = "That option cannot be chosen."

    def __init__(self, user_message: str | None = None) -> None:
        super().__init__(user_message)
        if user_message:
            self.user_message = user_message


class HarvestNotConfigured(MagicError):
    """Staff have not set up Primum harvesting: no check, no skill, or no Primum item (#5125)."""

    user_message = "Primum cannot be extracted yet."


class ThreadPerkError(MagicError):
    """Base for the refusals buying, refunding or renaming a thread perk can raise (#4458).

    Each subclass carries its own ``user_message``. A subclass that names a number or a
    thing builds the sentence in ``__init__``, so the internal arguments never reach the player.
    """

    user_message = "That perk cannot be changed."


class PerkDoesNotFit(ThreadPerkError):
    """The perk is not offered to this thread (its kind, target, tie or resonance differs)."""

    user_message = "This perk does not fit this thread."


class PerkNeedsFacet(ThreadPerkError):
    """The Motif does not hold the facet the perk requires."""

    user_message = "The Motif needs a facet for this perk."

    def __init__(self, facet_name: str = "") -> None:
        super().__init__(facet_name)
        if facet_name:
            self.user_message = f"The Motif needs the {facet_name} facet for this perk."


class PerkLevelTooLow(ThreadPerkError):
    """The thread is below the perk's ``min_thread_level``."""

    user_message = "This thread is not at the level this perk needs."

    def __init__(self, level_needed: int = 0) -> None:
        super().__init__(str(level_needed))
        if level_needed:
            self.user_message = f"This perk needs thread level {level_needed}."


class PerkNeedsResonance(ThreadPerkError):
    """The thread has fewer points of the perk's resonance than the perk needs."""

    user_message = "This thread has too few points of the perk's resonance."

    def __init__(self, needed: int = 0, have: int = 0, resonance_name: str = "") -> None:
        super().__init__(f"needed={needed} have={have}")
        if resonance_name:
            self.user_message = (
                f"This perk needs {counted(needed, 'point')} of {resonance_name}. "
                f"This thread has {counted(have, 'point')}."
            )


class PerkPointsShort(ThreadPerkError):
    """The thread's free perk points do not cover the perk's cost."""

    user_message = "This thread has too few perk points."

    def __init__(self, short: int = 0) -> None:
        super().__init__(str(short))
        if short:
            self.user_message = f"{counted(short, 'perk point')} short."


class PerkAlreadyHeld(ThreadPerkError):
    """The thread already holds this perk."""

    user_message = "This thread already holds this perk."


class PerkHeldOnAnotherThread(ThreadPerkError):
    """Another of the character's threads already holds this perk."""

    user_message = "Another thread already holds this perk."


class PerkNeedsPrimaryVow(ThreadPerkError):
    """A perk on a vow thread is bought on a primary vow only."""

    user_message = "Perks on a vow thread are bought on a primary vow only."


class PerkNeedsRequiredPerk(ThreadPerkError):
    """The thread does not hold the perk this one requires."""

    user_message = "The thread must hold another perk first."

    def __init__(self, required_name: str = "") -> None:
        super().__init__(required_name)
        if required_name:
            self.user_message = f"Requires {required_name}."


class PerkRequirementsUnmet(ThreadPerkError):
    """A requirement row on the perk is not met; ``failed`` holds each unmet requirement."""

    user_message = "This perk's requirements are not met."

    def __init__(self, failed: list[str] | None = None) -> None:
        super().__init__("; ".join(failed or []))
        self.failed = failed or []
        if self.failed:
            self.user_message = "This perk's requirements are not met: " + "; ".join(self.failed)


class PerkTextTooLong(ThreadPerkError):
    """The name or description a player gave a perk is longer than a held perk keeps."""

    user_message = "That perk text is too long."

    def __init__(self, field: str = "", limit: int = 0) -> None:
        super().__init__(f"{field} limit={limit}")
        if field and limit:
            self.user_message = f"A perk {field} holds at most {limit} characters."


class PerkLineRefused(ThreadPerkError):
    """A look or sight text holds something in braces that cannot be filled (#5403)."""

    user_message = "That perk text cannot be saved."

    def __init__(self, problem: str = "") -> None:
        super().__init__(problem)
        if problem:
            self.user_message = problem


class PerkPersonaNotOwn(ThreadPerkError):
    """The persona a perk was switched for is not one of the perk holder's (#5403)."""

    user_message = "That isn't one of this character's identities."


class ScarLookRefused(MagicError):
    """A Mage Scar's spot or sight text cannot be kept (#5403)."""

    user_message = "That Mage Scar cannot be changed."

    def __init__(self, problem: str = "") -> None:
        super().__init__(problem)
        if problem:
            self.user_message = problem


class PerkNotHeld(ThreadPerkError):
    """The holding was refunded, so there is nothing to refund or rename."""

    user_message = "This perk is not held."


class PerkRefundInScene(ThreadPerkError):
    """A perk is never refunded while a scene runs in the room or the character is in a fight."""

    user_message = "A perk cannot be refunded during a scene."


class PerkRefundBlockedByUpgrade(ThreadPerkError):
    """A held perk on the thread requires the perk being refunded."""

    user_message = "An upgrade requires this perk. Refund the upgrade first."

    def __init__(self, upgrade_name: str = "") -> None:
        super().__init__(upgrade_name)
        if upgrade_name:
            self.user_message = f"{upgrade_name} requires this perk. Refund {upgrade_name} first."


class PerkRefundNeedsActionPoints(ThreadPerkError):
    """The character has fewer action points than a refund takes."""

    user_message = "Refunding a perk takes action points."

    def __init__(self, cost: int = 0, have: int = 0) -> None:
        super().__init__(f"cost={cost} have={have}")
        if cost:
            self.user_message = (
                f"Refunding a perk takes {counted(cost, 'action point')}. "
                f"{have} {'is' if have == 1 else 'are'} available."
            )
