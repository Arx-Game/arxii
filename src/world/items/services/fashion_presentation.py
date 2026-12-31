"""Service: fashion presentation + peer judging (Outfits Phase C, #514).

A character ``present_outfit`` at an event hosted by a society; the society's
*taste* (its current FashionStyle's in-vogue facets) shapes the difficulty, and
the character's worn items feed a perception-relative fashion bonus into a
graded check. The graded outcome floors the presentation's ``base_score``.

Peers then ``judge_presentation``; each endorsement is heavily weighted into the
presentation's ``acclaim``, which rolls up into the presenter's primary
persona's ``prestige_from_fashion`` (and thence ``total_prestige``).

Deferred (YAGNI): the presentation outcome is a single graded grade, not a
ConsequencePool resolution. Masquerade-aware attribution credits the presenter's
PRIMARY persona for now; crediting the *presented* persona is a future
follow-up.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.db import IntegrityError, transaction

from world.checks.constants import ModifierSourceKind
from world.checks.gm_words import normal_plus_tenths
from world.checks.models import CheckType
from world.checks.services import own_level_points, perform_check_with_modifiers
from world.checks.types import ModifierContribution
from world.items.constants import (
    FASHION_PRESENTATION_CHECK_TYPE_NAME,
    FASHION_PRESENTATION_ENDORSEMENT_WEIGHT,
    FASHION_PRESENTATION_TENTHS_PER_FACET,
    SETTLEMENT_ENGAGEMENT_BONUS,
    SETTLEMENT_OVERWHELMING_THRESHOLD,
    get_fashion_modifier_target,
)
from world.items.exceptions import FashionPresentationError
from world.items.models import FashionPresentation
from world.items.services.outfit_acclaim import grant_outfit_acclaim, record_outfit_shown
from world.items.services.trendsetter import bump_vogue_momentum
from world.items.services.worn_conditions import quality_level
from world.magic.models.endorsement import PresentationEndorsement
from world.magic.services.gain import account_for_sheet
from world.mechanics.services import fashion_outfit_bonus
from world.scenes.level_services import level_for_character_scene
from world.scenes.models import Scene
from world.scenes.name_search import worn_persona_of_sheet
from world.scenes.services import active_persona_for_sheet

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.checks.types import CheckResult
    from world.events.models import Event
    from world.items.models import Outfit
    from world.scenes.models import Persona
    from world.societies.models import Society


def _score_from_outcome(check_result: CheckResult) -> int:
    """Floor a graded check outcome at zero.

    ``success_level`` is the graded tier (e.g. 3/2/1/0/-1/-2). A botch must not
    produce negative acclaim, so the floor is zero. (YAGNI: a richer
    ConsequencePool resolution is deferred.)
    """
    return max(0, check_result.success_level)


def _worn_accent_bonus(presenter: CharacterSheet, scene_level: int) -> int:
    """Points the accents on the presenter's worn pieces add (#2878).

    Each accent rung is a tenth of a rank at the level of its piece's quality, never the
    presenter's. A piece whose quality has no level counts at ``scene_level``.

    The worn outfit's acclaim adds its bonus once for each accent on it, to the piece with the
    strongest one (#6160).

    Reads the cached equipment handler (whose prefetch covers
    ``cached_item_accents``), so this is query-free in the presentation path.
    """
    total = 0
    # Accent target pk: its strongest rung on the outfit, what acclaim adds, and that piece's level.
    lifted: dict[int, tuple[int, int, int]] = {}
    worn = presenter.character.equipped_items
    for equipped in worn:
        item = equipped.item_instance
        level = quality_level(item) or scene_level
        accents = item.cached_item_accents
        total += own_level_points(sum(accent.level.level for accent in accents), level)
        if bonus := worn.outfit_accent_bonus_on(item):
            for accent in accents:
                rung = accent.level.level
                if rung > lifted.get(accent.target_id, (0, 0, 0))[0]:
                    lifted[accent.target_id] = (rung, bonus, level)
    return total + sum(own_level_points(bonus, level) for _rung, bonus, level in lifted.values())


def _difficulty_from_taste(society: Society, level: int) -> int:
    """Derive the presentation difficulty from the society's current taste.

    Normal at ``level``, the presenter's scene's (#5405), harder by a small part of a level
    for each in-vogue facet in the society's current fashion style - a richer, more
    saturated trend is harder to impress. With no current style it is Normal alone.
    """
    style = society.current_fashion_style
    facets = 0 if style is None else style.in_vogue_facets.count()
    return normal_plus_tenths(FASHION_PRESENTATION_TENTHS_PER_FACET * facets, level)


@transaction.atomic
def present_outfit(
    presenter: CharacterSheet,
    event: Event,
    outfit: Outfit | None = None,
) -> FashionPresentation:
    """Record ``presenter`` modelling an outfit at ``event``, judged by its host.

    The host society's taste shapes the difficulty; the presenter's worn items
    feed a perception-relative fashion bonus into the graded presentation check.
    The graded outcome floors ``base_score`` (== initial ``acclaim``).

    Args:
        presenter: The CharacterSheet presenting.
        event: The Event being presented at; its ``host_society`` judges.
        outfit: The outfit presented, which must be the one worn. The one worn when
            left out. It is remembered as shown with its pieces of now (#6160).

    Returns:
        The created FashionPresentation row.

    Raises:
        FashionPresentationError: The event has no host society to judge, or the
            outfit is not worn.
    """
    society = event.host_society
    if society is None:
        msg = "This event has no host society to judge fashion."
        raise FashionPresentationError(msg)
    worn = presenter.character.equipped_items.outfit_in_effect()
    if outfit is not None and outfit != worn:
        msg = "You are not wearing that outfit."
        raise FashionPresentationError(msg)

    target = get_fashion_modifier_target()
    scene_level = level_for_character_scene(presenter.character)
    difficulty = _difficulty_from_taste(society, scene_level)
    check_type = CheckType.objects.get(name=FASHION_PRESENTATION_CHECK_TYPE_NAME)
    scene = Scene.objects.filter(event=event, is_active=True).first()

    # Host-society fashion bonus — preserves the event's declared judging society
    # (semantically distinct from the aggregator's location-derived societies_for_scene).
    # Passed via extra_contributions; skip_fashion=True suppresses the aggregator's
    # own FASHION path to avoid double-counting (#2758).
    fashion_bonus = fashion_outfit_bonus(presenter, target, society) if society else 0
    extra_contributions = []
    if fashion_bonus != 0:
        extra_contributions.append(
            ModifierContribution(
                source_kind=ModifierSourceKind.FASHION,
                source_label="Fashion (host society)",
                value=fashion_bonus,
            )
        )
    # Accents worked into the worn pieces flatter the presentation (#2878):
    # a very menacing gown SHOWS.
    accent_bonus = _worn_accent_bonus(presenter, scene_level)
    if accent_bonus:
        extra_contributions.append(
            ModifierContribution(
                source_kind=ModifierSourceKind.EQUIPMENT,
                source_label="Accents",
                value=accent_bonus,
            )
        )

    result = perform_check_with_modifiers(
        presenter.character,
        check_type,
        target_difficulty=difficulty,
        scene=scene,
        skip_fashion=True,
        extra_contributions=extra_contributions or None,
    )
    base = _score_from_outcome(result)
    if worn is not None:
        record_outfit_shown(worn)

    return FashionPresentation.objects.create(
        event=event,
        presenter=presenter,
        presenter_persona=worn_persona_of_sheet(presenter),
        outfit=worn,
        perceiving_society=society,
        base_score=base,
        acclaim=base,
    )


@transaction.atomic
def judge_presentation(
    judge: CharacterSheet,
    presentation: FashionPresentation,
) -> PresentationEndorsement:
    """Record ``judge`` endorsing ``presentation`` and roll up the effects.

    Creates a ``PresentationEndorsement``, recomputes the presentation's
    ``acclaim`` (heavily weighted by peer endorsements), and folds the result
    into the presenter's primary persona's fashion prestige.

    Args:
        judge: The CharacterSheet doing the judging.
        presentation: The presentation being judged.

    Returns:
        The created PresentationEndorsement.

    Raises:
        FashionPresentationError: Self-judging, alt-judging, or a duplicate.
    """
    # One judge at a time, so that each step of the outfit's acclaim is counted once.
    FashionPresentation.objects.select_for_update().get(pk=presentation.pk)
    presenter = presentation.presenter
    if judge == presenter:
        msg = "You cannot judge your own presentation."
        raise FashionPresentationError(msg)

    judge_account = account_for_sheet(judge)
    presenter_account = account_for_sheet(presenter)
    if judge_account is not None and judge_account == presenter_account:
        msg = "You cannot judge a presentation by your own character."
        raise FashionPresentationError(msg)

    persona = presentation.presenter_persona or presenter.primary_persona
    try:
        with transaction.atomic():
            endorsement = PresentationEndorsement.objects.create(
                presentation=presentation,
                endorser_sheet=judge,
                endorsee_sheet=presenter,
                persona_snapshot=persona,
                endorser_persona=active_persona_for_sheet(judge),
            )
    except IntegrityError as exc:
        msg = "You have already judged this presentation."
        raise FashionPresentationError(msg) from exc

    recompute_acclaim(presentation)
    recompute_persona_prestige_from_fashion(persona)
    _give_outfit_acclaim(presentation)
    bump_vogue_momentum(presentation)
    return endorsement


def _give_outfit_acclaim(presentation: FashionPresentation) -> None:
    """Acclaim for the outfit at its first judge and at its third (#6160).

    The same two steps as a showcase's settlement. Only the outfit's first presentation at an
    event counts, so presenting it again there earns nothing more.
    """
    outfit = presentation.outfit
    if outfit is None:
        return
    first = outfit.presentations.filter(event_id=presentation.event_id).order_by("pk").first()
    steps = (1, SETTLEMENT_OVERWHELMING_THRESHOLD)
    if first == presentation and presentation.endorsements.count() in steps:
        grant_outfit_acclaim(outfit, SETTLEMENT_ENGAGEMENT_BONUS)


def recompute_acclaim(presentation: FashionPresentation) -> int:
    """Recompute and persist ``presentation.acclaim``.

    ``acclaim = base_score + WEIGHT * sum(endorsement weights)``. Returns the
    new value.
    """
    endorsement_weight = sum(e.weight for e in presentation.endorsements.all())
    presentation.acclaim = (
        presentation.base_score + FASHION_PRESENTATION_ENDORSEMENT_WEIGHT * endorsement_weight
    )
    presentation.save(update_fields=["acclaim"])
    return presentation.acclaim


def recompute_persona_prestige_from_fashion(persona: Persona) -> int:
    """Sum acclaim across the persona's presentations into its fashion prestige.

    Mirrors ``recompute_persona_prestige_from_items``: sets the axis field then
    re-sums ``total_prestige`` from all five prestige axes. Returns the new
    ``prestige_from_fashion`` value.
    """
    sheet = persona.character_sheet
    if sheet is None:
        return persona.prestige_from_fashion

    total = 0
    for presentation in FashionPresentation.objects.filter(presenter_persona=persona):
        total += presentation.acclaim

    if total == persona.prestige_from_fashion:
        return total

    persona.prestige_from_fashion = total
    persona.total_prestige = (
        persona.prestige_from_dwellings
        + persona.prestige_from_items
        + persona.prestige_from_orgs
        + persona.prestige_from_deeds
        + persona.prestige_from_fashion
    )
    persona.save(update_fields=["prestige_from_fashion", "total_prestige"])
    return total
