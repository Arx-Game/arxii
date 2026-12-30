"""Player-facing worship failures (#3777). ``user_message`` is safe to display."""


class WorshipRiteError(Exception):
    """Base: a rite could not be performed. ``user_message`` is player-safe."""

    user_message = "That rite cannot be performed now."

    def __init__(self, user_message: str | None = None) -> None:
        if user_message is not None:
            self.user_message = user_message
        super().__init__(self.user_message)


class RiteNotAvailable(WorshipRiteError):
    """The rite or its being is inactive, or the rite is a ceremony-only tier."""

    user_message = "That rite is not open to you here."


class RiteIsCeremony(RiteNotAvailable):
    """A tier 3 rite is performed as a Ceremony, never as a solo act."""

    user_message = "That rite is a ceremony. Open a ceremony in the being's name."


class RiteGiftIsPartOfTheBody(WorshipRiteError):
    """A natural weapon (#4898) offered during a rite: it is part of the body."""

    user_message = "That is part of the body and cannot be removed."


class RiteScenePrerequisiteFailed(WorshipRiteError):
    """A rite is a scene act: it needs an active scene the performer is in."""

    user_message = "You can perform a rite only in a live scene that you have joined."


class RiteActionPointsInsufficient(WorshipRiteError):
    """The tier's AP cost could not be paid."""

    user_message = "You don't have enough action points for that rite."


class RiteAwardMissing(WorshipRiteError):
    """No WorshipRiteTierAward row for this tier and outcome: a content gap,
    raised rather than paying 0 (the AnimaRitualBudgetAward convention)."""

    user_message = "That rite's rewards are not set up yet. Tell staff."


class ConsecrationError(Exception):
    """A shrine or temple could not be founded, grown or dissolved; player-safe."""

    user_message = "That cannot be consecrated."

    def __init__(self, user_message: str | None = None) -> None:
        if user_message is not None:
            self.user_message = user_message
        super().__init__(self.user_message)


class SiteNotHeld(ConsecrationError):
    user_message = "You do not hold this place."


class SiteAlreadyTaken(ConsecrationError):
    user_message = "This place already has a feature or a dedication."


class SiteNotFound(ConsecrationError):
    user_message = "There is no such holy site here."


class PrayerError(Exception):
    """A prayer could not be made. ``user_message`` is player-safe (#3779)."""

    user_message = "You cannot pray now."

    def __init__(self, user_message: str | None = None) -> None:
        if user_message is not None:
            self.user_message = user_message
        super().__init__(self.user_message)


class PrayerEmpty(PrayerError):
    user_message = "A prayer needs words."


class PrayerTooLong(PrayerError):
    user_message = "That prayer is too long."


class PrayerBeingInactive(PrayerError):
    user_message = "No one answers to that name."


class PrayerForOwnCharacter(PrayerError):
    user_message = "You cannot pray for another of your own characters."


class PrayerTargetUnavailable(PrayerError):
    """One refusal for every reason a prayer for another cannot be made (not here, not seen,
    not in danger), so neither a disguise nor a danger state can be probed (#4349)."""

    user_message = "You can pray for another only while they are here and in danger."


class PrayerApInsufficient(PrayerError):
    user_message = "You do not have the action points to pray that long."


class PrayerApLimit(PrayerError):
    """A holy-site prayer would pass the week's action point limit for one being."""

    def __init__(self, being_name: str, left: int) -> None:
        if left > 0:
            message = f"You can spend {left} more action points praying to {being_name} this week."
        else:
            message = f"You have prayed to {being_name} as long as you can this week."
        super().__init__(message)


class VisionError(Exception):
    """A vision could not be sent. ``user_message`` is safe to show the GM (#3779)."""

    user_message = "That vision cannot be sent."

    def __init__(self, user_message: str | None = None) -> None:
        if user_message is not None:
            self.user_message = user_message
        super().__init__(self.user_message)


class VisionPoolInsufficient(VisionError):
    """The being's resonance pool cannot pay for a vision."""

    user_message = "That being's pool cannot pay for a vision."


class VisionAttachmentInvalid(VisionError):
    """An attachment (prayer, clue, episode) does not fit the recipient."""

    user_message = "That attachment does not fit this recipient."


class VisionEmpty(VisionError):
    user_message = "A vision needs its prose."


class VisionPrayerMismatch(VisionAttachmentInvalid):
    user_message = "That prayer was not this character's."


class VisionClueNotFact(VisionAttachmentInvalid):
    """A vision's clue states a fact: a Codex entry or a secret (#4333 widened it from Codex)."""

    user_message = "A vision can only carry a Codex or secret clue."


class VisionEpisodeNotShared(VisionAttachmentInvalid):
    user_message = "The recipient is not in that episode's story."


class VisionRecipientUnrostered(VisionAttachmentInvalid):
    user_message = "A clue needs a rostered recipient."


class EditorError(Exception):
    """The Deity Editor could not save a page. ``user_message`` is safe to show staff (#3780)."""

    user_message = "That page cannot be saved."

    def __init__(self, user_message: str | None = None) -> None:
        if user_message is not None:
            self.user_message = user_message
        super().__init__(self.user_message)


class BeingNameTaken(EditorError):
    user_message = "Another being already bears that name."


class CodexPageNameTaken(EditorError):
    user_message = (
        "A Codex page with this name already exists under The Pantheon; rename the being "
        "or link that page from the admin."
    )


class FavorInvocationRefused(Exception):
    """A character cannot call on a being's favor now (#4333). ``user_message`` is
    player-safe and names the reason."""

    user_message = "You cannot call on that being's favor now."

    def __init__(self, user_message: str | None = None) -> None:
        if user_message is not None:
            self.user_message = user_message
        super().__init__(self.user_message)


class PledgeError(Exception):
    """A pledge or a sacrifice could not go ahead (#4333 slice 2). ``user_message``
    is player-safe and names the reason."""

    user_message = "That cannot be done with a pledge now."

    def __init__(self, user_message: str | None = None) -> None:
        if user_message is not None:
            self.user_message = user_message
        super().__init__(self.user_message)


class PledgeUnavailable(PledgeError):
    user_message = "That pledge is not offered."


class PledgeAlreadyOpen(PledgeError):
    user_message = "You already hold an open pledge. Close it or let it lapse first."


class NoOpenPledge(PledgeError):
    user_message = "You hold no open pledge."


class PledgeNotReady(PledgeError):
    user_message = "Your pledge has not reached its favor target yet."


class PledgeSpanEnded(PledgeError):
    user_message = "Your pledge has run out of time."


class SacrificeRefused(PledgeError):
    user_message = "You cannot sacrifice that here."


class StewardedBeingClosed(PledgeError):
    """A stewarded being is served only by its table's members (#4333 slice 4)."""

    user_message = "That being answers only to the members of one GM table."


class StewardAnswerError(Exception):
    """A steward's answer to a closed pledge could not be sent (#4333 slice 4).

    ``user_message`` is safe to show the GM.
    """

    user_message = "That answer cannot be sent."

    def __init__(self, user_message: str | None = None) -> None:
        if user_message is not None:
            self.user_message = user_message
        super().__init__(self.user_message)
