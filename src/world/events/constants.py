from django.db import models


class EventStatus(models.TextChoices):
    DRAFT = "draft", "Draft"
    SCHEDULED = "scheduled", "Scheduled"
    ACTIVE = "active", "Active"
    COMPLETED = "completed", "Completed"
    CANCELLED = "cancelled", "Cancelled"


class InvitationTargetType(models.TextChoices):
    PERSONA = "persona", "Persona"
    ORGANIZATION = "organization", "Organization"
    SOCIETY = "society", "Society"


class GrandeurCategory(models.TextChoices):
    """What a grandeur contribution paid for at a once-in-a-lifetime event (#2357).

    Deliberately excludes food — ``EventCatering``/``CateringRole.PROVISION``
    already owns that spend+prestige lane (the Hospitality deed); a grandeur
    category for food would double-mint prestige off the same table.
    PLACEHOLDER category list/count — Apostate's call on final naming.
    """

    VENUE = "venue", "Venue"
    ENTERTAINMENT = "entertainment", "Entertainment"
    FAVORS = "favors", "Favors"
    DECOR = "decor", "Decor"


#: An invitation can be answered while its event is in one of these states.
RSVP_OPEN_STATUSES = (EventStatus.DRAFT, EventStatus.SCHEDULED)


class InvitationResponse(models.TextChoices):
    """An invitee's RSVP to a persona-targeted event invitation.

    Group (org/society) invitations have no per-member response row — only
    PERSONA invitations carry an RSVP. PENDING is the default until the invitee
    responds; the host can then distinguish a real DECLINE from mere silence.
    """

    PENDING = "pending", "Pending"
    ACCEPTED = "accepted", "Accepted"
    DECLINED = "declined", "Declined"


class RsvpAnswer(models.TextChoices):
    """The words a player types to answer an invitation: ``event rsvp <id> answer=accept``."""

    ACCEPT = "accept", "Accept"
    DECLINE = "decline", "Decline"


class EventVisibility(models.TextChoices):
    """Who may see an event, as ``event create ... visibility=private`` types it."""

    PUBLIC = "public", "Public"
    PRIVATE = "private", "Private"


# Player-facing RSVP verbs (the short ``accept`` / ``decline`` input forms the
# telnet command and the web ``respond`` endpoint accept) → InvitationResponse.
# Distinct from the enum *values* ("accepted"/"declined") so the verbs stay a
# stable player surface even if the stored value changes.
RSVP_VERB_TO_RESPONSE: dict[str, str] = {
    "accept": InvitationResponse.ACCEPTED,
    "decline": InvitationResponse.DECLINED,
}
