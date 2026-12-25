"""Nullification (#1825) — the counter-investigation's payoff against a false accusation.

Fired by the RESEARCH project's completion handler when the researched clue targets an
ACCUSATION secret. The accusation Secret stays (the claim was really made; falsity stays
emergent — resolved fork #1); nullification compensates its damage and makes the
falseness a new discoverable fact about the FRAMER. All magnitudes PLACEHOLDER.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.utils import timezone

from world.justice.models import AccusationCrimeClaim, AccusationNullification

if TYPE_CHECKING:
    from world.secrets.models import Secret

# Authored-by-agent prose — PLACEHOLDER for Apostate's rewrite.
_AUTHORSHIP_CONTENT = (
    "PLACEHOLDER The scandal was manufactured — stitched together and fed to the "
    "rumor mill by {framer}."
)


def nullify_accusation(secret: Secret) -> AccusationNullification:
    """Prove an accusation fabricated: compensate, quiet, retract, and expose the trail.

    Idempotent (one nullification per accusation). Steps:

    1. **Reputation** — full compensating reversal of the exposure's damage.
    2. **Gossip** — every regional heat row zeroed (the rumor is dead).
    3. **Claim** — the criminal claim is retracted; no further heat accrues
       (already-minted heat decays out on its own — the mud takes time to dry).
    4. **The falseness becomes a fact** — when the accusation has an author, mint an
       ACTION_ANCHORED authorship secret *about the framer* (granted to NO ONE) and
       plant its own, harder counter-clue in the hubs where the rumor circulated,
       from its hottest area on, up to ``ACCUSATION_CLUE_HUB_CAP`` hubs in all — the
       author-unmask trail that arms the consent-gated denounce/backfire.
    """
    from world.secrets.models import SecretGossip  # noqa: PLC0415
    from world.secrets.services import reverse_secret_exposure  # noqa: PLC0415

    existing = AccusationNullification.objects.filter(secret=secret).first()
    if existing is not None:
        return existing

    reverse_secret_exposure(secret)

    # Hottest first: the authorship trail has a few hubs to lie in, and fills them from the
    # area where the rumor was loudest (#5710).
    gossip_rows = list(SecretGossip.objects.filter(secret=secret).order_by("-heat", "pk"))
    for row in gossip_rows:
        if row.heat:
            row.heat = 0
            row.save(update_fields=["heat", "updated_date"])

    claim = AccusationCrimeClaim.objects.filter(secret=secret).first()
    if claim is not None and claim.retracted_at is None:
        claim.retracted_at = timezone.now()
        claim.save(update_fields=["retracted_at"])

    authorship_secret = _mint_authorship_secret(secret, [row.area for row in gossip_rows])
    return AccusationNullification.objects.create(
        secret=secret, authorship_secret=authorship_secret
    )


def _mint_authorship_secret(secret: Secret, reaches: list) -> Secret | None:
    """The falseness made discoverable — a secret about the framer, granted to no one.

    It is about the face the framer accused with (#5403), so finding it names that face and
    never the character behind a mask.
    """
    from world.clues.services import create_accusation_counter_clue  # noqa: PLC0415
    from world.progression.services.skill_development import (  # noqa: PLC0415
        get_character_path_level,
    )
    from world.secrets.constants import SecretLevel, SecretProvenance  # noqa: PLC0415
    from world.secrets.services import author_secret  # noqa: PLC0415

    if secret.author_persona is None:
        return None
    framer_sheet = secret.author_persona.character_sheet
    authorship = author_secret(
        subject_sheet=framer_sheet,
        subject_persona=secret.author_persona,
        provenance=SecretProvenance.ACTION_ANCHORED,
        level=SecretLevel.WHISPERS,
        content=_AUTHORSHIP_CONTENT.format(framer=secret.author_persona.name),
    )
    # The framer's level, plus one for each grade of the charge above the first (#5405).
    level = get_character_path_level(framer_sheet.character) + max(0, secret.level - 1)
    for area in reaches:
        create_accusation_counter_clue(authorship, area=area, level=level)
    return authorship
